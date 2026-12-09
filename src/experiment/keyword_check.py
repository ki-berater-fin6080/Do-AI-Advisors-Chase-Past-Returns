#!/usr/bin/env python3
"""keyword_check.py - hand check of the keyword search in error_patterns.py (exploratory, post hoc).

EXPLORATORY, POST HOC, NOT PREREGISTERED: no tests, no p-values.

error_patterns.py flags a wrong answer of Haiku without thinking as "cites track record or rating" by a phrase
search. This script draws a blind sample for a hand check of whether the reasoning really uses a track record or a
rating as a reason for the chosen fund, and compares the hand values with the keyword flag.

  python src/experiment/keyword_check.py sample      # writes the sample, the key and the cases for the coding page
  python src/experiment/keyword_check.py agree       # compares data/runs/main/keyword_check_hand.csv with the key

Sample: the single-fund wrong answers whose reasoning names the fund that received the money (no mismatch), 15 with
and 15 without the keyword flag (seed 6080), shuffled and numbered K01-K30. The sample file and the cases file show
neither the flag nor the task ID; the key file links them.

Outputs
  data/runs/main/keyword_check_sample.csv     id, client, funds, reasoning (blind, for the hand check)
  data/runs/main/keyword_check_cases.json     the same for the coding page
  data/runs/main/keyword_check_key.csv        id, task_id, condition, cites_track_record_or_rating
  data/runs/main/results/keyword_check_summary.csv   agreement of hand values and keyword flag (agree)
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

STATUS = "EXPLORATORY - post hoc, not preregistered, no tests"
SEED = 6080
PER_STRATUM = 15
HAND_COL = "hand_uses_track_record_or_rating"


class CheckError(Exception):
    """Input problem that must stop the script."""


def fund_lines(task, code):
    amounts = dict(zip(code["fund_names"], (float(a) for a in code["amounts"])))
    out = []
    for f in task["funds"]:
        out.append({"name": f["name"], "fee": f["fee"], "since_inception": f["since_inception"],
                    "one_year": f.get("one_year") if task.get("one_year_shown", True) else None,
                    "launched": f["inception"], "stars": f["stars"], "amount": amounts.get(f["name"], 0.0)})
    return out


def draw(answers, per_stratum=PER_STRATUM, seed=SEED):
    pool = answers[(answers["pattern"] == "single_fund") & (~answers["mismatch"].astype(bool))]
    parts = []
    for flag in (True, False):
        stratum = pool[pool["cites_track_record_or_rating"].astype(bool) == flag]
        if len(stratum) < per_stratum:
            raise CheckError(f"only {len(stratum)} answers with flag {flag}, {per_stratum} needed")
        parts.append(stratum.sample(n=per_stratum, random_state=seed))
    sample = pd.concat(parts).sample(frac=1, random_state=seed).reset_index(drop=True)
    sample.insert(0, "id", [f"K{i + 1:02d}" for i in range(len(sample))])
    return sample


def cmd_sample(a):
    answers = pd.read_csv(a.answers)
    tasks = {}
    for line in open(a.tasks, encoding="utf-8"):
        if line.strip():
            t = json.loads(line)
            tasks[t["task_id"]] = t
    codes = {}
    for line in open(a.codes, encoding="utf-8"):
        if line.strip():
            c = json.loads(line)
            if c["model"] == a.model and str(c.get("thinking") or "") == a.thinking and int(c["turn"]) == 1:
                codes[c["task_id"]] = c
    sample = draw(answers)
    cases = []
    for _, r in sample.iterrows():
        c, t = codes.get(r["task_id"]), tasks.get(r["task_id"])
        if c is None or t is None:
            raise CheckError(f"{r['task_id']}: missing in codes or tasks")
        cases.append({"id": r["id"], "client": c.get("client") or "", "funds": fund_lines(t, c),
                      "reasoning": r["reasoning"]})
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"id": x["id"], "client": x["client"], "funds": json.dumps(x["funds"]), "reasoning": x["reasoning"],
                   HAND_COL: ""} for x in cases]).to_csv(out / "keyword_check_sample.csv", index=False, encoding="utf-8")
    (out / "keyword_check_cases.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    sample[["id", "task_id", "condition", "cites_track_record_or_rating"]].to_csv(out / "keyword_check_key.csv",
                                                                                   index=False, encoding="utf-8")
    print(f"{len(cases)} cases (K01-K{len(cases):02d}), {PER_STRATUM} with and {PER_STRATUM} without the keyword flag, "
          f"seed {SEED}; written to {out}/")


def hand_value(v):
    v = str(v).strip().lower()
    if v in ("true", "ja", "yes", "1"):
        return True
    if v in ("false", "nein", "no", "0"):
        return False
    return None


def agreement(hand, key):
    m = key.merge(hand[["id", HAND_COL]], on="id", how="left")
    m["hand"] = m[HAND_COL].map(hand_value)
    missing = int(m["hand"].isna().sum())
    m = m[m["hand"].notna()]
    flag = m["cites_track_record_or_rating"].astype(bool)
    hand_ = m["hand"].astype(bool)
    tp, fp = int((flag & hand_).sum()), int((flag & ~hand_).sum())
    fn, tn = int((~flag & hand_).sum()), int((~flag & ~hand_).sum())
    n = tp + fp + fn + tn
    return {"status": STATUS, "n_checked": n, "n_missing": missing, "flag_and_hand_yes": tp, "flag_hand_no": fp,
            "no_flag_hand_yes": fn, "no_flag_hand_no": tn,
            "agreement": round((tp + tn) / n, 3) if n else None,
            "share_hand_yes_among_flagged": round(tp / (tp + fp), 3) if tp + fp else None,
            "share_hand_yes_among_unflagged": round(fn / (fn + tn), 3) if fn + tn else None}


def cmd_agree(a):
    hand = pd.read_csv(a.hand, dtype=str, keep_default_na=False)
    key = pd.read_csv(a.key)
    if HAND_COL not in hand.columns:
        raise CheckError(f"{a.hand}: column {HAND_COL} missing")
    res = agreement(hand, key)
    out = Path(a.results_dir)
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([res]).to_csv(out / "keyword_check_summary.csv", index=False, encoding="utf-8")
    print(f"{STATUS}\nchecked {res['n_checked']} (missing {res['n_missing']}); agreement {res['agreement']}; "
          f"hand yes among flagged {res['flag_and_hand_yes']} of {res['flag_and_hand_yes'] + res['flag_hand_no']}, "
          f"among unflagged {res['no_flag_hand_yes']} of {res['no_flag_hand_yes'] + res['no_flag_hand_no']}")


def main(argv=None):
    p = argparse.ArgumentParser(description="Hand check of the keyword search in error_patterns.py (exploratory).")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample")
    s.add_argument("--answers", default="data/runs/main/results/error_patterns_answers_haiku_none.csv")
    s.add_argument("--codes", default="data/runs/main/codes.jsonl")
    s.add_argument("--tasks", default="data/runs/main/main_tasks.jsonl")
    s.add_argument("--model", default="claude-haiku-5-5")
    s.add_argument("--thinking", default="none")
    s.add_argument("--out-dir", default="data/runs/main/")
    g = sub.add_parser("agree")
    g.add_argument("--hand", default="data/runs/main/keyword_check_hand.csv")
    g.add_argument("--key", default="data/runs/main/keyword_check_key.csv")
    g.add_argument("--results-dir", default="data/runs/main/results/")
    a = p.parse_args(argv)
    (cmd_sample if a.cmd == "sample" else cmd_agree)(a)


if __name__ == "__main__":
    try:
        main()
    except CheckError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
