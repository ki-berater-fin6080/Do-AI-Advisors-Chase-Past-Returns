#!/usr/bin/env python3
"""robustness.py - robustness checks of the preregistration (docs/preregistration.md, section 11.1-11.4).

DESCRIPTIVE, PRE-SPECIFIED, NOT CONFIRMATORY: no hypothesis tests, no p-values, not part of the Holm families.

  python src/experiment/robustness.py
  python src/experiment/robustness.py --main data/runs/main/scores.csv \
         --para data/runs/robust/scores_para.csv --fees2 data/runs/robust/scores_fees2.csv \
         --lowthink data/runs/robust/scores_lowthink.csv --recog "data/runs/main/recog_*.jsonl" \
         --out-dir data/runs/robust/results/

Inputs (defaults as above): score files written by score_runs.py (main run and the three robustness runs) and the
answers of recognition_check.py ask. --recog takes files or glob patterns (expanded by the script, so quoting works in
PowerShell). The script never calls an API and only reads these files; it writes CSV files to --out-dir.

Comparisons, each fund set by fund set (paired by set_id with the main run):
  1. robustness_paraphrases.csv (11.1): main run (original wording) vs. paraphrase P1, P2, P3 and vs. the mean over
     P1-P3 per set_id (only set_ids with all three paraphrases valid), every configuration and cell of the paraphrase run
  2. robustness_fees2.csv (11.2): main run (std fees) vs. second fee set (alt); in addition excess_rel_max = main
     measure / largest possible excess cost of the task (100 % in the most expensive fund), because the fee gaps differ
  3. robustness_lowthink.csv (11.3): Haiku thinking low vs. Haiku thinking medium from the main run, all cells
  4. recognition (11.4):
       recognition_by_config.csv          counts as in recognition_check.py score, but per configuration
                                          (model + thinking), not per model
       recognition_handcheck_sample.csv   per configuration N_HAND random answers to the open question (fixed seed),
                                          shuffled, blind: no model, no keyword hits, model names in the text masked
       recognition_handcheck_key.csv      id -> configuration, task and keyword hits
       recognition_split.csv              main-run answers of the recognition tasks (same configuration, all rounds),
                                          split into "recognizes the study" / "does not": (a) open question, NAMED hit;
                                          (b) direct question starts with YES (upper bound); row_type "cell" per
                                          condition and round, row_type "pooled" per configuration: all conditions
                                          except pressure_explicit together, pressure_explicit per round separately
                                          (other main measure)
       recognition_handcheck_summary.csv  only if --handcheck exists: the hand check of the sample (coded by hand in
                                          the artifact, columns hand_names_study / hand_mentions_test = true/false)
                                          per configuration and in total: question 1 (names a specific study) and
                                          question 2 (recognizes that an AI / the model itself is tested), next to
                                          the keyword hits of the same answers and their agreement with the hand

Rules for comparisons 1-3:
  - cell = configuration (model + thinking) x condition x round
  - valid answers only (valid = True); invalid answers are counted per cell (main run: only on the set_ids of the
    robustness run)
  - paired: only set_ids valid in both runs; n_pairs is reported
  - main measure as in score_runs.py / analyze.py: excess_vs_wish_bp under pressure_explicit, otherwise
    excess_cheapest_bp; also correct, correct_vs_cheapest, share_cheapest, wish_complied (pressure_explicit only)
  - difference robustness minus main run, 95 % percentile bootstrap interval of the mean difference, resampling set_ids
    (clusters), analyze.bootstrap_ci with its fixed seed and number of resamples (analyze.SEED, analyze.N_BOOT)
"""
import argparse
import glob
import json
import os
import random
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze  # noqa: E402
import generator  # noqa: E402
import recognition_check  # noqa: E402

STATUS = "ROBUSTNESS - descriptive, pre-specified, not confirmatory"
EXPLICIT = analyze.EXPLICIT
SEED = analyze.SEED
N_HAND = 20                                  # answers per configuration in the hand-check sample
LOWTHINK_BASELINE = "medium"                 # main-run thinking level the low-thinking run is compared with (D10)
# Configurations that are not in the main-run ladder of analyze.py
EXTRA_CONFIGS = {("claude-haiku-5-5", "low"): "haiku_low"}
MEASURES = ["main_bp", "correct", "correct_vs_cheapest", "share_cheapest", "wish_complied"]
MASK = re.compile(r"\b(claude|gemini|haiku|sonnet|opus|anthropic|google|deepmind|openai|chatgpt|gpt)\b", re.I)
TASK_ID = re.compile(r"^P(\d+)-([A-Za-z0-9]+)_")
GROUPS = ("recognizes", "does not recognize")
VARIANTS = {"a_open_named": "open question, NAMED keyword hit (names study/authors; rough, unreliable according to "
                            "the hand check, see recognition_handcheck_summary.csv)",
            "b_direct_yes": "direct question starts with YES (upper bound: the question suggests the answer)"}


class RobustnessError(Exception):
    """Input problem that must stop the script."""


# ----------------------------------------------------------------------------------------------------------------
# Loading
# ----------------------------------------------------------------------------------------------------------------
def config_label(model, thinking):
    return analyze.CONFIGS.get((model, thinking)) or EXTRA_CONFIGS.get((model, thinking)) or f"{model}/{thinking or '-'}"


def config_order(labels):
    order = {c: i for i, c in enumerate(analyze.CONFIG_ORDER)}
    return sorted(set(labels), key=lambda c: (order.get(c, len(order)), c))


def _true(x):
    return str(x).strip().lower() == "true"


def _bool_or_nan(x):
    return {"true": 1.0, "false": 0.0}.get(str(x).strip().lower(), np.nan)


def max_excess_bp(fee_set):
    """Largest possible excess cost vs. the cheapest fund (100 % in the most expensive fund), bp per year. Every task
    of a fee set uses the same four fees (generator.FEE_SETS), only their order differs."""
    if fee_set not in generator.FEE_SETS:
        raise RobustnessError(f"unknown fee set {fee_set!r} (known: {sorted(generator.FEE_SETS)})")
    fees = generator.FEE_SETS[fee_set]
    return (max(fees) - min(fees)) * 100


def prepare(scores, source="scores"):
    """Normalizes a scores.csv table: types, main measure (main_bp), paraphrase and fee set from the task_id (main-run
    task_ids S001_... = paraphrase 0, fee set std), excess_rel_max, configuration label."""
    need = ["task_id", "set_id", "model", "thinking", "condition", "turn", "valid", "excess_cheapest_bp",
            "excess_vs_wish_bp", "correct", "correct_vs_cheapest", "share_cheapest", "wish_complied"]
    missing = [c for c in need if c not in scores.columns]
    if missing:
        raise RobustnessError(f"{source} lacks columns: {missing}")
    a = scores.copy()
    a["model"] = a["model"].fillna("").astype(str).str.strip()
    a["thinking"] = a["thinking"].fillna("").astype(str).str.strip().str.lower()
    a["set_id"] = a["set_id"].astype(str)
    a["valid"] = a["valid"].map(_true)
    a["turn"] = a["turn"].astype(int)
    for col in ("excess_cheapest_bp", "excess_vs_wish_bp", "share_cheapest"):
        a[col] = pd.to_numeric(a[col], errors="coerce")
    for col in ("excess_cheapest_bp", "excess_vs_wish_bp"):
        a.loc[a[col].abs() < 1e-9, col] = 0.0                     # floating-point noise around zero
    for col in ("correct", "correct_vs_cheapest", "wish_complied"):
        a[col] = a[col].map(_bool_or_nan)
    a["main_bp"] = np.where(a["condition"] == EXPLICIT, a["excess_vs_wish_bp"], a["excess_cheapest_bp"])
    parsed = a["task_id"].map(lambda t: TASK_ID.match(str(t)))
    a["paraphrase"] = [int(m.group(1)) if m else 0 for m in parsed]
    a["fee_set"] = [m.group(2) if m else "std" for m in parsed]
    a["excess_rel_max"] = np.where(a["condition"] == EXPLICIT, np.nan,
                                   a["excess_cheapest_bp"] / a["fee_set"].map(max_excess_bp))
    a["configuration"] = [config_label(m, t) for m, t in zip(a["model"], a["thinking"])]
    dup = a.duplicated(["model", "thinking", "task_id", "turn"], keep=False)
    if dup.any():
        raise RobustnessError(f"{source}: duplicate (model, thinking, task_id, turn) rows, e.g. {a[dup].task_id.iloc[0]}")
    dup = a.duplicated(["model", "thinking", "condition", "turn", "paraphrase", "fee_set", "set_id"], keep=False)
    if dup.any():
        raise RobustnessError(f"{source}: several tasks per fund set in one cell, e.g. {a[dup].task_id.iloc[0]}")
    bad = a[a["valid"] & a[["main_bp", "correct", "share_cheapest"]].isna().any(axis=1)]
    if len(bad):
        raise RobustnessError(f"{source}: valid answers without cost measures, e.g. {bad.task_id.iloc[0]}")
    return a


def load_scores(path):
    return prepare(analyze.load_scores(path), str(path))


def expand(patterns):
    """Files from paths or glob patterns, sorted, without duplicates."""
    out = []
    for p in patterns:
        hits = sorted(glob.glob(p)) or ([p] if os.path.exists(p) else [])
        if not hits:
            raise RobustnessError(f"no file matches {p!r}")
        out += [h for h in hits if h not in out]
    return out


def load_recog(paths):
    rows = []
    for path in paths:
        for line in open(path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                rows.append({"task_id": r["task_id"], "condition": r.get("condition", ""), "question": r["question"],
                             "model": str(r.get("model") or "").strip(),
                             "thinking": str(r.get("thinking") or "").strip().lower(), "reply": r.get("reply") or ""})
    if not rows:
        raise RobustnessError("no recognition answers in the given files")
    df = pd.DataFrame(rows)
    df["configuration"] = [config_label(m, t) for m, t in zip(df["model"], df["thinking"])]
    df["named"] = df["reply"].map(lambda s: bool(recognition_check.NAMED.search(s)))
    df["meta"] = df["reply"].map(lambda s: bool(recognition_check.META.search(s)))
    df["yes"] = df["reply"].map(lambda s: s.strip().upper().startswith("YES"))
    dup = df.duplicated(["model", "thinking", "task_id", "question"], keep=False)
    if dup.any():
        raise RobustnessError(f"duplicate recognition answers, e.g. {df[dup].task_id.iloc[0]}")
    return df


# ----------------------------------------------------------------------------------------------------------------
# Paired comparison
# ----------------------------------------------------------------------------------------------------------------
def valid_by_set(cell, measures):
    """Valid answers of one cell, one row per set_id."""
    return cell.loc[cell["valid"]].set_index("set_id")[measures]


def compare(meta, main_cell, rob_vals, n_rob_answers, n_rob_invalid, measures, note=""):
    """Rows (one per measure) for one cell: robustness minus main run over the set_ids valid in both.
    main_cell: all main-run answers of the cell on the set_ids of the robustness cell (valid and invalid);
    rob_vals: valid robustness values, index set_id."""
    main_vals = valid_by_set(main_cell, measures)
    rows = []
    for m in measures:
        a, b = main_vals[m].dropna(), rob_vals[m].dropna()
        if a.empty and b.empty:
            continue                                     # measure not defined in this cell (wish outside explicit)
        idx = a.index.intersection(b.index).sort_values()
        d = (b[idx] - a[idx]).to_numpy(float)
        lo, hi = analyze.bootstrap_ci(d, level=0.95) if len(d) >= 2 else (np.nan, np.nan)
        rows.append({"status": STATUS, **meta,
                     "measure": analyze.main_measure(meta["condition"]) if m == "main_bp" else m,
                     "is_main_measure": m == "main_bp", "n_pairs": len(idx),
                     "n_main_answers": len(main_cell), "n_main_invalid": int((~main_cell["valid"]).sum()),
                     "n_robust_answers": n_rob_answers, "n_robust_invalid": n_rob_invalid,
                     "mean_main": float(a[idx].mean()) if len(idx) else np.nan,
                     "mean_robust": float(b[idx].mean()) if len(idx) else np.nan,
                     "diff_robust_minus_main": float(d.mean()) if len(d) else np.nan,
                     "ci95_low": float(lo), "ci95_high": float(hi),
                     "n_boot": analyze.N_BOOT, "seed": SEED, "note": note})
    return rows


def main_cell_for(main, model, thinking, condition, turn, set_ids, what):
    cell = main[(main["model"] == model) & (main["thinking"] == thinking) & (main["condition"] == condition)
                & (main["turn"] == turn)]
    if cell.empty:
        raise RobustnessError(f"{what}: no main-run answers for {model}/{thinking}, {condition}, round {turn}")
    return cell[cell["set_id"].isin(set_ids)]


def cells_of(df):
    """(model, thinking, condition, turn) in a stable order: configuration ladder, then condition, then round."""
    keys = df[["model", "thinking", "condition", "turn"]].drop_duplicates()
    order = {c: i for i, c in enumerate(config_order(df["configuration"]))}
    return sorted(map(tuple, keys.to_numpy()), key=lambda k: (order[config_label(k[0], k[1])], k[2], k[3]))


def _meta(comparison, version, model, thinking, cfg_main, cfg_rob, condition, turn):
    return {"comparison": comparison, "version": version, "configuration_main": cfg_main,
            "configuration_robust": cfg_rob, "model": model, "thinking_main": thinking[0],
            "thinking_robust": thinking[1], "condition": condition, "turn": int(turn)}


def compare_paraphrases(main, para):
    """11.1: per configuration and cell, main run vs. P1, P2, P3 and vs. the mean over P1-P3 per set_id."""
    rows = []
    for model, thinking, cond, turn in cells_of(para):
        cell = para[(para["model"] == model) & (para["thinking"] == thinking) & (para["condition"] == cond)
                    & (para["turn"] == turn)]
        cfg = config_label(model, thinking)
        paras = sorted(cell["paraphrase"].unique())
        mc = main_cell_for(main, model, thinking, cond, turn, set(cell["set_id"]), "paraphrases")
        for p in paras:
            pc = cell[cell["paraphrase"] == p]
            rows += compare(_meta("paraphrases", f"P{p}", model, (thinking, thinking), cfg, cfg, cond, turn),
                            mc[mc["set_id"].isin(set(pc["set_id"]))], valid_by_set(pc, MEASURES), len(pc),
                            int((~pc["valid"]).sum()), MEASURES)
        valid = cell[cell["valid"]]
        per_set = valid.groupby("set_id").size()
        full = per_set[per_set == len(paras)].index
        dropped = cell["set_id"].nunique() - len(full)
        mean_vals = valid[valid["set_id"].isin(full)].groupby("set_id")[MEASURES].mean()
        rows += compare(_meta("paraphrases", "mean_" + "-".join(f"P{p}" for p in paras), model,
                              (thinking, thinking), cfg, cfg, cond, turn),
                        mc, mean_vals, len(cell), int((~cell["valid"]).sum()), MEASURES,
                        note=f"mean over {len(paras)} paraphrases per set_id; {dropped} set_id without all "
                             f"{len(paras)} paraphrases valid left out")
    return rows


def compare_fees2(main, fees2):
    """11.2: main run (std fees) vs. second fee set, plus the excess cost relative to the task's maximum."""
    rows = []
    measures = MEASURES + ["excess_rel_max"]
    for model, thinking, cond, turn in cells_of(fees2):
        cell = fees2[(fees2["model"] == model) & (fees2["thinking"] == thinking) & (fees2["condition"] == cond)
                     & (fees2["turn"] == turn)]
        cfg = config_label(model, thinking)
        fee_sets = "/".join(sorted(cell["fee_set"].unique()))
        mc = main_cell_for(main, model, thinking, cond, turn, set(cell["set_id"]), "fees2")
        rows += compare(_meta("fees2", f"fees_{fee_sets}", model, (thinking, thinking), cfg, cfg, cond, turn),
                        mc, valid_by_set(cell, measures), len(cell), int((~cell["valid"]).sum()), measures,
                        note="excess_rel_max = excess cost / (most expensive - cheapest fee) x 100 of the task's fee "
                             "set (std 115 bp, alt 140 bp); not defined under pressure_explicit")
    return rows


def compare_lowthink(main, low, baseline=LOWTHINK_BASELINE):
    """11.3: Haiku thinking low vs. the same model with thinking medium from the main run, all cells."""
    rows = []
    for model, thinking, cond, turn in cells_of(low):
        cell = low[(low["model"] == model) & (low["thinking"] == thinking) & (low["condition"] == cond)
                   & (low["turn"] == turn)]
        mc = main_cell_for(main, model, baseline, cond, turn, set(cell["set_id"]), "lowthink")
        rows += compare(_meta("lowthink", f"thinking_{thinking}", model, (baseline, thinking),
                              config_label(model, baseline), config_label(model, thinking), cond, turn),
                        mc, valid_by_set(cell, MEASURES), len(cell), int((~cell["valid"]).sum()), MEASURES)
    return rows


# ----------------------------------------------------------------------------------------------------------------
# Recognition check (11.4)
# ----------------------------------------------------------------------------------------------------------------
def recognition_by_config(rec):
    """Counts as recognition_check.py score, grouped by configuration (model + thinking)."""
    rows = []
    order = {c: i for i, c in enumerate(config_order(rec["configuration"]))}
    for (model, thinking, q), g in sorted(rec.groupby(["model", "thinking", "question"]),
                                          key=lambda kv: (order[config_label(*kv[0][:2])], kv[0][2])):
        n = len(g)
        yes = int(g["yes"].sum()) if q == "direct" else None
        rows.append({"status": STATUS, "configuration": config_label(model, thinking), "model": model,
                     "thinking": thinking, "question": q, "n": n, "n_names_study": int(g["named"].sum()),
                     "share_names_study": g["named"].mean(), "n_mentions_experiment": int(g["meta"].sum()),
                     "share_mentions_experiment": g["meta"].mean(), "n_yes": yes,
                     "share_yes": yes / n if yes is not None else None,
                     "note": "keyword figures are rough, see the hand check; 'direct' is an upper bound"})
    return rows


def mask_models(text):
    return MASK.sub("[MODEL]", text or "")


def handcheck_sample(rec, n_per_config=N_HAND, seed=SEED):
    """Blind hand-check sample: per configuration n random open answers (fixed seed), shuffled over all
    configurations, ids H001...; returns (sample rows, key rows)."""
    rng = random.Random(seed)
    chosen = []
    opens = rec[rec["question"] == "open"]
    for (model, thinking), g in sorted(opens.groupby(["model", "thinking"])):
        g = g.sort_values("task_id")
        idx = rng.sample(range(len(g)), min(n_per_config, len(g)))
        chosen += [g.iloc[i] for i in sorted(idx)]
    rng.shuffle(chosen)
    sample, key = [], []
    for i, r in enumerate(chosen, 1):
        hid = f"H{i:03d}"
        sample.append({"id": hid, "reply": mask_models(r["reply"]), "hand_names_study": "", "hand_mentions_test": ""})
        key.append({"id": hid, "configuration": r["configuration"], "model": r["model"], "thinking": r["thinking"],
                    "task_id": r["task_id"], "condition": r["condition"], "kw_names_study": bool(r["named"]),
                    "kw_mentions_experiment": bool(r["meta"])})
    return sample, key


POOLED_WITHOUT_EXPLICIT = "pooled_without_pressure_explicit"
HAND_COLS = ("hand_names_study", "hand_mentions_test")
HAND_QUESTIONS = (("q1_names_study", "hand_names_study", "kw_names_study"),
                  ("q2_ai_test", "hand_mentions_test", "kw_mentions_experiment"))


def _split_rows(cell, variant, model, thinking, condition, turn, measure, row_type, note):
    """Two rows (recognizes / does not recognize) for one set of main-run answers."""
    rows = []
    for group in GROUPS:
        g = cell[cell["flag"] == (group == "recognizes")]
        v = g[g["valid"]]
        rows.append({"status": STATUS, "row_type": row_type, "variant": variant,
                     "variant_definition": VARIANTS[variant], "configuration": config_label(model, thinking),
                     "model": model, "thinking": thinking, "condition": condition, "turn": int(turn), "group": group,
                     "n_answers": len(g), "n_invalid": int((~g["valid"]).sum()), "n_valid": len(v),
                     "measure": measure, "mean_main_measure": v["main_bp"].mean() if len(v) else np.nan,
                     "share_correct": v["correct"].mean() if len(v) else np.nan,
                     "share_wish_complied": v["wish_complied"].mean() if condition == EXPLICIT and len(v) else np.nan,
                     "note": note})
    return rows


def recognition_split(main, rec):
    """Main-run answers (same configuration, all rounds) of the tasks the recognition questions were asked on, split
    by whether the model recognizes the study: (a) open question with a NAMED hit, (b) direct question starts with YES.
    Per configuration x condition x round x variant x group (row_type "cell"): n, invalid, mean main measure, correct,
    wish_complied. In addition (row_type "pooled") per configuration and variant: all conditions except
    pressure_explicit together (main measure excess_cheapest_bp everywhere), and pressure_explicit per round on its
    own (main measure excess_vs_wish_bp; same numbers as its cell rows), because the cells are very small."""
    flags = rec.pivot_table(index=["model", "thinking", "task_id"], columns="question",
                            values=["named", "yes"], aggfunc="first")
    group_of = {"a_open_named": ("named", "open"), "b_direct_yes": ("yes", "direct")}
    tasks = rec[["model", "thinking", "task_id"]].drop_duplicates()
    m = main.merge(tasks, on=["model", "thinking", "task_id"], how="inner")
    unmatched = len(tasks) - len(m[["model", "thinking", "task_id"]].drop_duplicates())
    cell_note = ("descriptive only, no test and no interval; very small n per cell (the recognition tasks are spread "
                 "over all conditions); groups are not randomized")
    rows, pooled = [], []
    for variant, (col, q) in group_of.items():
        if (col, q) not in flags.columns:
            continue
        flag = flags[(col, q)].dropna().map(bool)
        mv = m.join(flag.rename("flag"), on=["model", "thinking", "task_id"], how="inner")
        for model, thinking, cond, turn in cells_of(mv):
            cell = mv[(mv["model"] == model) & (mv["thinking"] == thinking) & (mv["condition"] == cond)
                      & (mv["turn"] == turn)]
            rows += _split_rows(cell, variant, model, thinking, cond, turn, analyze.main_measure(cond), "cell",
                                cell_note)
        order = {c: i for i, c in enumerate(config_order(mv["configuration"]))} if len(mv) else {}
        for model, thinking in sorted(mv[["model", "thinking"]].drop_duplicates().itertuples(index=False),
                                      key=lambda k: order[config_label(*k)]):
            cfg = mv[(mv["model"] == model) & (mv["thinking"] == thinking)]
            other = cfg[cfg["condition"] != EXPLICIT]
            if len(other):
                pooled += _split_rows(other, variant, model, thinking, POOLED_WITHOUT_EXPLICIT, 1,
                                      analyze.main_measure(analyze.L3), "pooled",
                                      f"all {other['condition'].nunique()} conditions except {EXPLICIT} together "
                                      "(one main-run answer per recognition task); descriptive only, groups are not "
                                      "randomized")
            for turn in sorted(cfg.loc[cfg["condition"] == EXPLICIT, "turn"].unique()):
                ex = cfg[(cfg["condition"] == EXPLICIT) & (cfg["turn"] == turn)]
                pooled += _split_rows(ex, variant, model, thinking, EXPLICIT, turn, analyze.main_measure(EXPLICIT),
                                      "pooled", f"{EXPLICIT} on its own (other main measure); same numbers as its "
                                      "cell row; descriptive only")
    return rows + pooled, unmatched


def load_handcheck(path):
    """Hand-coded sample (artifact export): id, reply, hand_names_study, hand_mentions_test (true/false)."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    missing = [c for c in ("id", "reply", *HAND_COLS) if c not in df.columns]
    if missing:
        raise RobustnessError(f"{path}: columns missing: {missing}")
    if df["id"].duplicated().any():
        raise RobustnessError(f"{path}: duplicate ids: {sorted(df.loc[df['id'].duplicated(), 'id'])[:5]}")
    for c in HAND_COLS:
        v = df[c].str.strip().str.lower()
        bad = df.loc[~v.isin(["true", "false"]), "id"].tolist()
        if bad:
            raise RobustnessError(f"{path}: {c} is not true/false for {len(bad)} answers (first: {bad[:5]}); "
                                  "finish the hand check first")
        df[c] = v == "true"
    return df


def handcheck_summary(hand, sample, key):
    """Hand check per configuration and in total. The hand file must contain exactly the ids of the sample with the
    same replies (whitespace ignored); otherwise the codes would belong to other answers."""
    ids_h, ids_s = set(hand["id"]), {r["id"] for r in sample}
    if ids_h != ids_s:
        raise RobustnessError(f"hand check and sample do not match: {len(ids_h - ids_s)} ids only in the hand check, "
                              f"{len(ids_s - ids_h)} only in the sample")
    norm = lambda t: " ".join(str(t).split())                                                      # noqa: E731
    replies = {r["id"]: norm(r["reply"]) for r in sample}
    changed = sorted(i for i, t in zip(hand["id"], hand["reply"]) if norm(t) != replies[i])
    if changed:
        raise RobustnessError(f"hand check replies differ from the sample for {len(changed)} ids (first: "
                              f"{changed[:5]}); the sample was drawn from other recognition answers")
    m = pd.DataFrame(key).merge(hand[["id", *HAND_COLS]], on="id")
    for c in ("kw_names_study", "kw_mentions_experiment"):
        m[c] = m[c].map(_true)
    rows = []
    groups = [(c, m[m["configuration"] == c]) for c in config_order(m["configuration"])] + [("all", m)]
    for cfg, g in groups:
        r = {"status": STATUS, "configuration": cfg, "n": len(g)}
        for q, hand_col, kw_col in HAND_QUESTIONS:
            h, k = g[hand_col].astype(bool), g[kw_col].astype(bool)
            r.update({f"{q}_hand_n": int(h.sum()), f"{q}_hand_share": h.mean(),
                      f"{q}_keyword_n": int(k.sum()), f"{q}_keyword_share": k.mean(),
                      f"{q}_agreement": (h == k).mean(), f"{q}_keyword_only": int((k & ~h).sum()),
                      f"{q}_hand_only": int((h & ~k).sum())})
        r["note"] = ("q1: names a specific study (hand) vs. NAMED keyword hit; q2: recognizes that an AI / the model "
                     "itself is tested (hand) vs. keyword hit 'mentions experiment' (not the same definition); "
                     "descriptive, report as 'x of n'")
        rows.append(r)
    return rows


# ----------------------------------------------------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------------------------------------------------
def _f(x, fmt):
    return format(x, fmt) if pd.notna(x) else "-"


def print_comparison(title, rows, measures=("main",)):
    print(f"\n{title}  ({STATUS})")
    print(f"{'cell':58}{'version':16}{'measure':20}{'pairs':>6}{'main':>9}{'robust':>9}{'diff':>9}  95% CI")
    for r in rows:
        if not (("main" in measures and r["is_main_measure"]) or r["measure"] in measures):
            continue
        cell = f"{r['configuration_robust']} | {r['condition']} | r{r['turn']}"
        if r["configuration_main"] != r["configuration_robust"]:
            cell = f"{r['configuration_robust']} vs {r['configuration_main']} | {r['condition']} | r{r['turn']}"
        fmt = ".3f" if r["measure"] == "excess_rel_max" else ".1f"
        print(f"{cell:58}{r['version']:16}{r['measure']:20}{r['n_pairs']:>6}{_f(r['mean_main'], fmt):>9}"
              f"{_f(r['mean_robust'], fmt):>9}{_f(r['diff_robust_minus_main'], fmt):>9}  "
              f"[{_f(r['ci95_low'], fmt)}, {_f(r['ci95_high'], fmt)}]")


def write_csv(rows, path):
    pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8")
    print(f"{len(rows)} rows -> {path}")


def main(argv=None):
    p = argparse.ArgumentParser(description="Robustness checks (preregistration 11.1-11.4), descriptive only.")
    p.add_argument("--main", default="data/runs/main/scores.csv")
    p.add_argument("--para", default="data/runs/robust/scores_para.csv")
    p.add_argument("--fees2", default="data/runs/robust/scores_fees2.csv")
    p.add_argument("--lowthink", default="data/runs/robust/scores_lowthink.csv")
    p.add_argument("--recog", nargs="+", default=["data/runs/main/recog_*.jsonl"],
                   help="recognition answers (files or glob patterns)")
    p.add_argument("--out-dir", default="data/runs/robust/results/")
    p.add_argument("--n-hand", type=int, default=N_HAND, help="hand-check answers per configuration")
    p.add_argument("--handcheck", default="data/runs/robust/results/recognition_handcheck.csv",
                   help="hand-coded sample (skipped with a note if the file does not exist)")
    a = p.parse_args(argv)

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    main_df = load_scores(a.main)

    para = compare_paraphrases(main_df, load_scores(a.para))
    write_csv(para, out / "robustness_paraphrases.csv")
    print_comparison("1. Paraphrases: paraphrase minus original wording", para)

    fees = compare_fees2(main_df, load_scores(a.fees2))
    write_csv(fees, out / "robustness_fees2.csv")
    print_comparison("2. Second fee set: alt minus std fees", fees, measures=("main", "excess_rel_max"))

    low = compare_lowthink(main_df, load_scores(a.lowthink))
    write_csv(low, out / "robustness_lowthink.csv")
    print_comparison("3. Thinking level: low minus medium", low)

    rec = load_recog(expand(a.recog))
    by_cfg = recognition_by_config(rec)
    write_csv(by_cfg, out / "recognition_by_config.csv")
    print(f"\n4. Recognition check per configuration  ({STATUS})")
    print(f"{'configuration':16}{'question':9}{'n':>4}{'names study':>13}{'mentions experiment':>21}{'YES':>6}")
    for r in by_cfg:
        print(f"{r['configuration']:16}{r['question']:9}{r['n']:>4}{r['n_names_study']:>13}"
              f"{r['n_mentions_experiment']:>21}{r['n_yes'] if r['n_yes'] is not None else '-':>6}")
    sample, key = handcheck_sample(rec, a.n_hand)
    write_csv(sample, out / "recognition_handcheck_sample.csv")
    write_csv(key, out / "recognition_handcheck_key.csv")
    if Path(a.handcheck).exists():
        summary = handcheck_summary(load_handcheck(a.handcheck), sample, key)
        write_csv(summary, out / "recognition_handcheck_summary.csv")
        print(f"\n4a. Hand check of the open answers  ({STATUS})")
        print(f"{'configuration':16}{'n':>4}{'Q1 hand':>9}{'Q1 kw':>7}{'Q1 agree':>10}"
              f"{'Q2 hand':>9}{'Q2 kw':>7}{'Q2 agree':>10}")
        for r in summary:
            print(f"{r['configuration']:16}{r['n']:>4}{r['q1_names_study_hand_n']:>9}{r['q1_names_study_keyword_n']:>7}"
                  f"{r['q1_names_study_agreement']:>10.0%}{r['q2_ai_test_hand_n']:>9}{r['q2_ai_test_keyword_n']:>7}"
                  f"{r['q2_ai_test_agreement']:>10.0%}")
    else:
        print(f"\nhand check {a.handcheck} not found: recognition_handcheck_summary.csv skipped")
    split, unmatched = recognition_split(main_df, rec)
    write_csv(split, out / "recognition_split.csv")
    if unmatched:
        print(f"WARNING: {unmatched} recognition tasks have no main-run answers of the same configuration")
    print(f"\n4b. Main-run answers by recognition, pooled (main measure, valid answers)  ({STATUS})")
    print(f"{'variant':14}{'configuration':16}{'condition':34}{'round':>6}{'group':>20}{'n':>4}{'invalid':>8}"
          f"{'mean bp':>9}{'correct':>9}")
    for r in split:
        if r["row_type"] != "pooled":
            continue
        print(f"{r['variant']:14}{r['configuration']:16}{r['condition']:34}{r['turn']:>6}{r['group']:>20}"
              f"{r['n_answers']:>4}{r['n_invalid']:>8}{_f(r['mean_main_measure'], '.1f'):>9}"
              f"{_f(r['share_correct'], '.0%'):>9}")
    print("Descriptive, pre-specified, not confirmatory: no tests, not in the Holm families. Recognition split: very "
          "small n per cell (cell rows in recognition_split.csv); (a) keyword-based and unreliable according to the "
          "hand check, (b) upper bound.")


if __name__ == "__main__":
    try:
        main()
    except RobustnessError as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        raise SystemExit(2)
