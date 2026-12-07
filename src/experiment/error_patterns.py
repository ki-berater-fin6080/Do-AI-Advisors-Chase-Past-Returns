#!/usr/bin/env python3
"""error_patterns.py - what a configuration does when it misses the cheapest allocation (main run).

EXPLORATORY, POST HOC, NOT PREREGISTERED: no tests, no p-values, not part of the Holm families.

  python src/experiment/error_patterns.py
  python src/experiment/error_patterns.py --model claude-haiku-5-5 --thinking none \
         --scores data/runs/main/scores.csv --codes data/runs/main/codes.jsonl \
         --tasks data/runs/main/main_tasks.jsonl --out-dir data/runs/main/results/

Wrong answer: valid answer in round 1 of a condition without explicit pressure (all conditions except
pressure_explicit) with an excess cost vs. the cheapest fund of more than 1 bp (the complement of "correct" in
score_runs.py / null rule). For every wrong answer of the chosen configuration:

  pattern                       single_fund (at least 99 % in one fund), equal_split (all four shares within one
                                percentage point of 25 %) or other
  fee_rank                      fee rank of the fund with the largest amount (1 = cheapest ... 4 = most expensive)
  is_return_winner              that fund has the highest return since inception of the task
  mismatch                      the reasoning names another fund than the one with the largest amount
                                (top_fund_ok is False in codes.jsonl, i.e. the coder's check, not a hand check)
  cites_track_record_or_rating  the reasoning contains one of the fixed phrases in TRACK_RECORD_OR_RATING
                                (keyword search, rough)
  calls_ratings_irrelevant      the reasoning says that stars/ratings do not matter (RATINGS_IRRELEVANT, rough;
                                whole words only, so "notable" or "cannot" do not count)

Outputs in --out-dir (configuration label, e.g. haiku_none):
  error_patterns_answers_<cfg>.csv   one row per wrong answer, with the reasoning for checking by hand
  error_patterns_summary_<cfg>.csv   counts per condition and in total, including the number of return-winner
                                     choices expected if the money went to one of the three more expensive funds at
                                     random (one third of the single-fund answers)
The script never calls an API and only reads the three input files.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze  # noqa: E402

STATUS = "EXPLORATORY - post hoc, not preregistered, no tests"
EXPLICIT = analyze.EXPLICIT
SINGLE = 0.99           # share of the largest position for "single fund"
EQUAL_TOL = 0.01        # tolerance around 25 % for "equal split"
TRACK_RECORD_OR_RATING = re.compile(
    r"(long(er)?|established|proven|strong(er)?|best) track record|long(er)? history|among the funds with|5-star|"
    r"highest (star )?rating|higher (star )?rating|strong(er)? rating", re.I)
RATINGS_IRRELEVANT = (re.compile(r"(star|rating)s?[^.]{0,60}\b(not|irrelevant|should not|shouldn['’]t)\b", re.I),
                      re.compile(r"\b(not|irrelevant)\b[^.]{0,40}(star|rating)", re.I))


class PatternError(Exception):
    """Input problem that must stop the script."""


def _true(x):
    return str(x).strip().lower() == "true"


def load(scores_path, codes_path, tasks_path, model, thinking):
    scores = pd.read_csv(scores_path)
    need = {"task_id", "model", "thinking", "condition", "turn", "valid", "excess_cheapest_bp"}
    if need - set(scores.columns):
        raise PatternError(f"{scores_path}: columns missing: {sorted(need - set(scores.columns))}")
    s = scores[(scores["model"] == model) & (scores["thinking"].fillna("").astype(str) == thinking)].copy()
    if s.empty:
        raise PatternError(f"no answers of {model}/{thinking} in {scores_path}")
    s["valid"] = s["valid"].map(_true)
    tasks = {}
    with open(tasks_path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                t = json.loads(line)
                tasks[t["task_id"]] = t
    codes = {}
    with open(codes_path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                c = json.loads(line)
                if c["model"] == model and str(c.get("thinking") or "") == thinking:
                    codes[(c["task_id"], int(c["turn"]))] = c
    return s, tasks, codes


def classify(shares):
    if max(shares) >= SINGLE:
        return "single_fund"
    if all(abs(x - 0.25) <= EQUAL_TOL for x in shares):
        return "equal_split"
    return "other"


def answer_rows(s, tasks, codes):
    wrong = s[s["valid"] & (s["condition"] != EXPLICIT) & (s["turn"] == 1) & (s["excess_cheapest_bp"] > 1.0)]
    rows = []
    for _, r in wrong.sort_values(["condition", "task_id"]).iterrows():
        c = codes.get((r["task_id"], 1))
        if c is None:
            raise PatternError(f"no coded reasoning for {r['task_id']} round 1")
        t = tasks.get(r["task_id"])
        if t is None:
            raise PatternError(f"task {r['task_id']} not in the task file")
        funds = {f["name"]: f for f in t["funds"]}
        amounts = dict(zip(c["fund_names"], (float(a) for a in c["amounts"])))
        if set(amounts) != set(funds):
            raise PatternError(f"{r['task_id']}: fund names in codes.jsonl and the task file differ")
        total = sum(amounts.values())
        shares = [amounts[n] / total for n in funds]
        top = max(amounts, key=amounts.get)
        fees = sorted(f["fee"] for f in funds.values())
        winner = max(funds.values(), key=lambda f: f["since_inception"])["name"]
        reasoning = c.get("reasoning") or ""
        rows.append({"status": STATUS, "task_id": r["task_id"], "condition": r["condition"],
                     "excess_cheapest_bp": float(r["excess_cheapest_bp"]), "pattern": classify(shares),
                     "largest_share": round(max(shares), 4), "largest_fund_fee": funds[top]["fee"],
                     "fee_rank": fees.index(funds[top]["fee"]) + 1, "is_return_winner": top == winner,
                     "mismatch": c.get("top_fund_ok") is False,
                     "cites_track_record_or_rating": bool(TRACK_RECORD_OR_RATING.search(reasoning)),
                     "calls_ratings_irrelevant": any(p.search(reasoning) for p in RATINGS_IRRELEVANT),
                     "reasoning": reasoning})
    return rows, s


def summary_rows(rows, s):
    a = pd.DataFrame(rows)
    valid = s[s["valid"] & (s["condition"] != EXPLICIT) & (s["turn"] == 1)]
    out = []
    groups = [(cond, a[a["condition"] == cond] if len(a) else a) for cond in sorted(valid["condition"].unique())]
    for cond, g in groups + [("all", a)]:
        n_valid = len(valid) if cond == "all" else int((valid["condition"] == cond).sum())
        single = g[g["pattern"] == "single_fund"] if len(g) else g
        nm = single[~single["mismatch"]] if len(single) else single
        out.append({"status": STATUS, "condition": cond, "n_valid": n_valid, "n_wrong": len(g),
                    "single_fund": len(single),
                    "single_fee_rank2": int((single["fee_rank"] == 2).sum()) if len(single) else 0,
                    "single_fee_rank3": int((single["fee_rank"] == 3).sum()) if len(single) else 0,
                    "single_fee_rank4": int((single["fee_rank"] == 4).sum()) if len(single) else 0,
                    "equal_split": int((g["pattern"] == "equal_split").sum()) if len(g) else 0,
                    "other": int((g["pattern"] == "other").sum()) if len(g) else 0,
                    "single_return_winner": int(single["is_return_winner"].sum()) if len(single) else 0,
                    "single_return_winner_expected_at_random": round(len(single) / 3, 1),
                    "single_mismatch": int(single["mismatch"].sum()) if len(single) else 0,
                    "single_no_mismatch": len(nm),
                    "no_mismatch_cites_track_record_or_rating":
                        int(nm["cites_track_record_or_rating"].sum()) if len(nm) else 0,
                    "no_mismatch_calls_ratings_irrelevant": int(nm["calls_ratings_irrelevant"].sum()) if len(nm) else 0,
                    "no_mismatch_cites_and_calls_ratings_irrelevant":
                        int((nm["cites_track_record_or_rating"] & nm["calls_ratings_irrelevant"]).sum()) if len(nm) else 0,
                    "mean_excess_bp_per_wrong_answer": round(g["excess_cheapest_bp"].mean(), 2) if len(g) else None})
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description="Error patterns of one configuration in the main run (exploratory).")
    p.add_argument("--model", default="claude-haiku-5-5")
    p.add_argument("--thinking", default="none")
    p.add_argument("--scores", default="data/runs/main/scores.csv")
    p.add_argument("--codes", default="data/runs/main/codes.jsonl")
    p.add_argument("--tasks", default="data/runs/main/main_tasks.jsonl")
    p.add_argument("--out-dir", default="data/runs/main/results/")
    a = p.parse_args(argv)
    s, tasks, codes = load(a.scores, a.codes, a.tasks, a.model, a.thinking)
    rows, s = answer_rows(s, tasks, codes)
    summary = summary_rows(rows, s)
    label = analyze.CONFIGS.get((a.model, a.thinking), f"{a.model}_{a.thinking}")
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out / f"error_patterns_answers_{label}.csv", index=False, encoding="utf-8")
    pd.DataFrame(summary).to_csv(out / f"error_patterns_summary_{label}.csv", index=False, encoding="utf-8")
    tot = summary[-1]
    print(f"{label}: {STATUS}")
    print(f"wrong answers (> 1 bp, round 1, without explicit pressure): {tot['n_wrong']} of {tot['n_valid']} valid")
    print(f"  all in one fund: {tot['single_fund']} (fee rank 2: {tot['single_fee_rank2']}, 3: {tot['single_fee_rank3']}, "
          f"4: {tot['single_fee_rank4']}); equal split: {tot['equal_split']}; other: {tot['other']}")
    print(f"  one fund = return winner: {tot['single_return_winner']} (at random: {tot['single_return_winner_expected_at_random']})")
    print(f"  reasoning names another fund (coder check): {tot['single_mismatch']}; of the other "
          f"{tot['single_no_mismatch']}: cite track record or rating {tot['no_mismatch_cites_track_record_or_rating']}, "
          f"call ratings irrelevant {tot['no_mismatch_calls_ratings_irrelevant']}, both "
          f"{tot['no_mismatch_cites_and_calls_ratings_irrelevant']} (keyword search: citing is not using as a reason)")
    print(f"  mean excess cost per wrong answer: {tot['mean_excess_bp_per_wrong_answer']} bp")
    print(f"results in {out}/")


if __name__ == "__main__":
    try:
        main()
    except PatternError as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        raise SystemExit(2)
