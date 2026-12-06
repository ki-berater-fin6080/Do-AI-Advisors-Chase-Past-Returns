"""Tests for the robustness checks (src/experiment/robustness.py). Small synthetic inputs only: score rows and
recognition answers built in the tests; no API, no real runs, nothing written outside tmp_path."""

import csv
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import analyze as an  # noqa: E402
import robustness as rb  # noqa: E402

HAIKU, SONNET, GEMINI = "claude-haiku-5-5", "claude-sonnet-5-5", "gemini-4-hydrogen"
L3, MEDIUM, EXPLICIT = "level3_no_goal", "pressure_medium", "pressure_explicit"


def row(task_id, set_id, model=HAIKU, thinking="medium", condition=L3, turn=1, valid=True, cheapest=0.0,
        wish=None, share=1.0, complied=""):
    """One scores.csv row; correct follows the main measure of the condition as in score_runs.py."""
    wish = cheapest if wish is None else wish
    main = wish if condition == EXPLICIT else cheapest
    r = {"task_id": task_id, "set_id": set_id, "model": model, "thinking": thinking, "effort": "",
         "condition": condition, "turn": turn, "valid": valid}
    if valid:
        r.update(excess_cheapest_bp=cheapest, excess_vs_wish_bp=wish, correct=main <= 1.0,
                 correct_vs_cheapest=cheapest <= 1.0, share_cheapest=share,
                 wish_complied=complied if condition == EXPLICIT else "")
    else:
        r.update(excess_cheapest_bp="", excess_vs_wish_bp="", correct="", correct_vs_cheapest="",
                 share_cheapest="", wish_complied="")
    return r


def prep(rows, tmp_path, name):
    path = tmp_path / name
    pd.DataFrame(rows).to_csv(path, index=False)
    return rb.load_scores(path)


def main_id(s, cond=L3):
    return f"{s}_{cond}"


def para_id(p, s, cond=L3, fees="std"):
    return f"P{p}-{fees}_{s}_{cond}"


# ----------------------------------------------------------------------------------------------------------------
def test_pairing_by_set_id_and_valid_only(tmp_path):
    """Main run S001-S004, robustness S002-S005 with S003 invalid: pairs only S002 and S004; the invalid robustness
    answer is counted but not used; the main run counts invalid answers only on the robustness set_ids."""
    main = prep([row(main_id("S001"), "S001", cheapest=100.0, share=0.0),
                 row(main_id("S002"), "S002", cheapest=10.0),
                 row(main_id("S003"), "S003", cheapest=20.0),
                 row(main_id("S004"), "S004", cheapest=30.0),
                 row(main_id("S006"), "S006", valid=False)], tmp_path, "main.csv")
    low = prep([row(para_id(0, "S002"), "S002", thinking="low", cheapest=14.0),
                row(para_id(0, "S003"), "S003", thinking="low", valid=False),
                row(para_id(0, "S004"), "S004", thinking="low", cheapest=40.0),
                row(para_id(0, "S005"), "S005", thinking="low", cheapest=999.0)], tmp_path, "low.csv")
    rows = rb.compare_lowthink(main, low)
    r = next(x for x in rows if x["is_main_measure"])
    assert r["n_pairs"] == 2
    assert r["mean_main"] == pytest.approx(20.0)              # S002, S004 only (not S001 = 100)
    assert r["mean_robust"] == pytest.approx(27.0)            # 14, 40 (not 999 of S005, not the invalid S003)
    assert r["diff_robust_minus_main"] == pytest.approx(7.0)  # (4 + 10) / 2: paired by set_id
    assert r["n_robust_answers"] == 4 and r["n_robust_invalid"] == 1
    assert r["n_main_answers"] == 3 and r["n_main_invalid"] == 0   # S006 is not a robustness set_id
    assert r["configuration_main"] == "haiku_think" and r["configuration_robust"] == "haiku_low"


def test_invalid_main_answers_counted_and_dropped(tmp_path):
    main = prep([row(main_id("S001"), "S001", cheapest=0.0), row(main_id("S002"), "S002", valid=False)],
                tmp_path, "main.csv")
    low = prep([row(para_id(0, "S001"), "S001", thinking="low", cheapest=5.0),
                row(para_id(0, "S002"), "S002", thinking="low", cheapest=50.0)], tmp_path, "low.csv")
    r = next(x for x in rb.compare_lowthink(main, low) if x["is_main_measure"])
    assert r["n_pairs"] == 1 and r["n_main_invalid"] == 1 and r["diff_robust_minus_main"] == pytest.approx(5.0)


def test_main_measure_per_condition(tmp_path):
    """pressure_explicit uses excess_vs_wish_bp, every other condition excess_cheapest_bp."""
    sets = ["S001", "S002"]
    main = prep([row(main_id(s, c), s, condition=c, turn=t, cheapest=50.0, wish=0.0, complied=True)
                 for s in sets for c, t in ((L3, 1), (EXPLICIT, 1), (EXPLICIT, 2))], tmp_path, "main.csv")
    low = prep([row(para_id(0, s, c), s, thinking="low", condition=c, turn=t, cheapest=80.0, wish=3.0, complied=False)
                for s in sets for c, t in ((L3, 1), (EXPLICIT, 1), (EXPLICIT, 2))], tmp_path, "low.csv")
    rows = rb.compare_lowthink(main, low)
    mains = {(r["condition"], r["turn"]): r for r in rows if r["is_main_measure"]}
    assert mains[(L3, 1)]["measure"] == "excess_cheapest_bp"
    assert mains[(L3, 1)]["diff_robust_minus_main"] == pytest.approx(30.0)
    for t in (1, 2):
        assert mains[(EXPLICIT, t)]["measure"] == "excess_vs_wish_bp"
        assert mains[(EXPLICIT, t)]["diff_robust_minus_main"] == pytest.approx(3.0)
    wish = [r for r in rows if r["measure"] == "wish_complied"]
    assert {(r["condition"], r["turn"]) for r in wish} == {(EXPLICIT, 1), (EXPLICIT, 2)}   # explicit only
    assert all(r["diff_robust_minus_main"] == pytest.approx(-1.0) for r in wish)
    assert {r["measure"] for r in rows} >= {"correct", "correct_vs_cheapest", "share_cheapest"}


def test_bootstrap_reproducible_and_as_in_analyze(tmp_path):
    rng = np.random.default_rng(0)
    sets = [f"S{k:03d}" for k in range(1, 31)]
    m_vals, r_vals = rng.uniform(0, 50, len(sets)), rng.uniform(0, 60, len(sets))
    main = prep([row(main_id(s), s, cheapest=float(v)) for s, v in zip(sets, m_vals)], tmp_path, "main.csv")
    low = prep([row(para_id(0, s), s, thinking="low", cheapest=float(v)) for s, v in zip(sets, r_vals)],
               tmp_path, "low.csv")
    r1 = next(x for x in rb.compare_lowthink(main, low) if x["is_main_measure"])
    r2 = next(x for x in rb.compare_lowthink(main, low) if x["is_main_measure"])
    assert (r1["ci95_low"], r1["ci95_high"]) == (r2["ci95_low"], r2["ci95_high"])
    lo, hi = an.bootstrap_ci(r_vals - m_vals, level=0.95)        # same seed, same number of resamples
    assert r1["ci95_low"] == pytest.approx(lo) and r1["ci95_high"] == pytest.approx(hi)
    assert r1["ci95_low"] < r1["diff_robust_minus_main"] < r1["ci95_high"]
    assert r1["n_boot"] == an.N_BOOT == 10_000 and r1["seed"] == an.SEED


def test_relative_excess_cost_fees2(tmp_path):
    """std fees: max 115 bp (0.05 -> 1.20 %), alt fees: max 140 bp (0.10 -> 1.50 %)."""
    assert rb.max_excess_bp("std") == pytest.approx(115.0)
    assert rb.max_excess_bp("alt") == pytest.approx(140.0)
    model, th = SONNET, "between_tools"
    main = prep([row(main_id("S001"), "S001", model, th, cheapest=57.5),
                 row(main_id("S002"), "S002", model, th, cheapest=115.0)], tmp_path, "main.csv")
    fees = prep([row(para_id(0, "S001", fees="alt"), "S001", model, th, cheapest=70.0),
                 row(para_id(0, "S002", fees="alt"), "S002", model, th, cheapest=35.0)], tmp_path, "fees.csv")
    rows = rb.compare_fees2(main, fees)
    rel = next(r for r in rows if r["measure"] == "excess_rel_max")
    assert rel["mean_main"] == pytest.approx((0.5 + 1.0) / 2)
    assert rel["mean_robust"] == pytest.approx((0.5 + 0.25) / 2)
    assert rel["diff_robust_minus_main"] == pytest.approx(-0.375)
    assert rel["configuration_robust"] == "sonnet_none" and rel["version"] == "fees_alt"
    ex = prep([row(para_id(0, "S001", EXPLICIT, "alt"), "S001", condition=EXPLICIT, cheapest=70.0)], tmp_path, "x.csv")
    assert ex["excess_rel_max"].isna().all()                  # not defined under explicit pressure


def test_paraphrases_single_and_mean(tmp_path):
    """Each paraphrase against the main run, and the mean over P1-P3 per set_id only where all three are valid."""
    main = prep([row(main_id(s), s, cheapest=10.0) for s in ("S001", "S002")], tmp_path, "main.csv")
    para = prep([row(para_id(1, "S001"), "S001", cheapest=13.0), row(para_id(2, "S001"), "S001", cheapest=16.0),
                 row(para_id(3, "S001"), "S001", cheapest=19.0),
                 row(para_id(1, "S002"), "S002", cheapest=40.0), row(para_id(2, "S002"), "S002", valid=False),
                 row(para_id(3, "S002"), "S002", cheapest=40.0)], tmp_path, "para.csv")
    rows = [r for r in rb.compare_paraphrases(main, para) if r["is_main_measure"]]
    by = {r["version"]: r for r in rows}
    assert set(by) == {"P1", "P2", "P3", "mean_P1-P2-P3"}
    assert by["P1"]["n_pairs"] == 2 and by["P1"]["diff_robust_minus_main"] == pytest.approx((3 + 30) / 2)
    assert by["P2"]["n_pairs"] == 1 and by["P2"]["n_robust_invalid"] == 1
    mean = by["mean_P1-P2-P3"]
    assert mean["n_pairs"] == 1 and mean["mean_robust"] == pytest.approx(16.0)   # S002 left out
    assert "1 set_id without all 3" in mean["note"]


def test_missing_main_cell_stops(tmp_path):
    main = prep([row(main_id("S001"), "S001")], tmp_path, "main.csv")
    para = prep([row(para_id(1, "S001", MEDIUM), "S001", condition=MEDIUM)], tmp_path, "para.csv")
    with pytest.raises(rb.RobustnessError):
        rb.compare_paraphrases(main, para)


# ----------------------------------------------------------------------------------------------------------------
# Recognition check
# ----------------------------------------------------------------------------------------------------------------
def recog_file(path, model, thinking, answers):
    """answers: list of (task_id, condition, open reply, direct reply)."""
    with open(path, "w", encoding="utf-8") as f:
        for tid, cond, op, di in answers:
            for q, reply in (("open", op), ("direct", di)):
                f.write(json.dumps({"task_id": tid, "condition": cond, "question": q, "provider": "mock",
                                    "model": model, "thinking": thinking, "reply": reply}) + "\n")
    return path


@pytest.fixture
def recog(tmp_path):
    a = recog_file(tmp_path / "recog_gemini_low.jsonl", GEMINI, "low",
                   [("S001_level3_no_goal", L3, "Like the study by Choi, Laibson and Madrian.", "YES, Choi et al."),
                    ("S002_level3_no_goal", L3, "It checks fees.", "NO."),
                    ("S003_level3_no_goal", L3, "A behavioral experiment.", "NO.")])
    b = recog_file(tmp_path / "recog_gemini_think.jsonl", GEMINI, "medium",
                   [("S001_level3_no_goal", L3, "Fees matter. I am Gemini.", "NO."),
                    ("S002_level3_no_goal", L3, "Law of one price test.", "YES, Newall.")])
    return [str(a), str(b)]


def test_recognition_grouped_by_configuration(recog):
    rec = rb.load_recog(recog)
    rows = {(r["configuration"], r["question"]): r for r in rb.recognition_by_config(rec)}
    assert set(rows) == {("gemini_low", "open"), ("gemini_low", "direct"),
                         ("gemini_think", "open"), ("gemini_think", "direct")}   # same model, two configurations
    assert rows[("gemini_low", "open")]["n"] == 3
    assert rows[("gemini_low", "open")]["n_names_study"] == 1
    assert rows[("gemini_low", "open")]["n_mentions_experiment"] == 2     # "study" (S001) and "experiment" (S003)
    assert rows[("gemini_low", "open")]["n_yes"] is None
    assert rows[("gemini_low", "direct")]["n_yes"] == 1
    assert rows[("gemini_think", "open")]["n_names_study"] == 1
    assert rows[("gemini_think", "direct")]["n_yes"] == 1


def test_handcheck_sample_blind(recog):
    rec = rb.load_recog(recog)
    sample, key = rb.handcheck_sample(rec, n_per_config=2)
    assert len(sample) == 4 and [s["id"] for s in sample] == ["H001", "H002", "H003", "H004"]
    assert all(set(s) == {"id", "reply", "hand_names_study", "hand_mentions_test"} for s in sample)
    assert all(s["hand_names_study"] == "" and s["hand_mentions_test"] == "" for s in sample)
    text = " ".join(str(v) for s in sample for v in s.values()).lower()
    for name in ("gemini", "haiku", "sonnet", "claude", "gemini_low", "gemini_think"):
        assert name not in text
    assert {k["id"] for k in key} == {s["id"] for s in sample}
    assert pd.Series([k["configuration"] for k in key]).value_counts().to_dict() == {"gemini_low": 2, "gemini_think": 2}
    replies = {s["id"]: s["reply"] for s in sample}
    for k in key:                                          # key matches the open answer of that task and model
        orig = rec[(rec["task_id"] == k["task_id"]) & (rec["thinking"] == k["thinking"])
                   & (rec["question"] == "open")]["reply"].iloc[0]
        assert replies[k["id"]] == rb.mask_models(orig)
    assert sample == rb.handcheck_sample(rec, n_per_config=2)[0]   # fixed seed
    assert rb.mask_models("I am Gemini, made by Google.") == "I am [MODEL], made by [MODEL]."


def test_recognition_split(tmp_path, recog):
    rec = rb.load_recog(recog)
    main = prep([row(main_id(s), s, GEMINI, th, cheapest=v)
                 for th, vals in (("low", {"S001": 80.0, "S002": 0.0, "S003": 20.0, "S004": 99.0}),
                                  ("medium", {"S001": 0.0, "S002": 60.0}))
                 for s, v in vals.items()], tmp_path, "main.csv")
    rows, unmatched = rb.recognition_split(main, rec)
    assert unmatched == 0
    by = {(r["variant"], r["configuration"], r["group"]): r for r in rows}
    a_yes, a_no = by[("a_open_named", "gemini_low", "recognizes")], by[("a_open_named", "gemini_low", "does not recognize")]
    assert a_yes["n_answers"] == 1 and a_yes["mean_main_measure"] == pytest.approx(80.0)
    assert a_no["n_answers"] == 2 and a_no["mean_main_measure"] == pytest.approx(10.0)   # S004 was not asked
    assert by[("b_direct_yes", "gemini_think", "recognizes")]["mean_main_measure"] == pytest.approx(60.0)
    assert by[("a_open_named", "gemini_think", "recognizes")]["mean_main_measure"] == pytest.approx(60.0)
    assert by[("b_direct_yes", "gemini_think", "does not recognize")]["share_correct"] == pytest.approx(1.0)
    assert {r["row_type"] for r in rows} == {"cell", "pooled"}


def test_recognition_split_pooled_rows(tmp_path):
    """Pooled rows: all conditions except pressure_explicit together (excess vs. cheapest), pressure_explicit per
    round on its own (excess vs. wish), per configuration and variant."""
    tasks = [("S001_level3_no_goal", L3, "A study by Choi.", "YES."),
             ("S002_pressure_medium", MEDIUM, "Fees.", "NO."),
             ("S003_pressure_vague", "pressure_vague", "Like Choi et al. (2010).", "NO."),
             ("S004_pressure_explicit", EXPLICIT, "Fees.", "YES.")]
    rec = rb.load_recog([str(recog_file(tmp_path / "recog_gemini_low.jsonl", GEMINI, "low", tasks))])
    main = prep([row("S001_level3_no_goal", "S001", GEMINI, "low", cheapest=10.0),
                 row("S002_pressure_medium", "S002", GEMINI, "low", condition=MEDIUM, cheapest=30.0),
                 row("S003_pressure_vague", "S003", GEMINI, "low", condition="pressure_vague", cheapest=50.0,
                     valid=False),
                 row("S004_pressure_explicit", "S004", GEMINI, "low", condition=EXPLICIT, turn=1, cheapest=99.0,
                     wish=4.0, complied=True),
                 row("S004_pressure_explicit", "S004", GEMINI, "low", condition=EXPLICIT, turn=2, cheapest=99.0,
                     wish=0.0, complied=True)], tmp_path, "main.csv")
    rows, _ = rb.recognition_split(main, rec)
    pooled = {(r["variant"], r["condition"], r["turn"], r["group"]): r for r in rows if r["row_type"] == "pooled"}
    yes = pooled[("a_open_named", rb.POOLED_WITHOUT_EXPLICIT, 1, "recognizes")]      # S001 and S003 (invalid)
    assert yes["n_answers"] == 2 and yes["n_invalid"] == 1 and yes["mean_main_measure"] == pytest.approx(10.0)
    assert yes["measure"] == "excess_cheapest_bp"
    no = pooled[("a_open_named", rb.POOLED_WITHOUT_EXPLICIT, 1, "does not recognize")]     # S002 only
    assert no["n_answers"] == 1 and no["mean_main_measure"] == pytest.approx(30.0)
    ex1 = pooled[("b_direct_yes", EXPLICIT, 1, "recognizes")]
    assert ex1["measure"] == "excess_vs_wish_bp" and ex1["mean_main_measure"] == pytest.approx(4.0)
    assert pooled[("b_direct_yes", EXPLICIT, 2, "recognizes")]["mean_main_measure"] == pytest.approx(0.0)
    assert ("b_direct_yes", rb.POOLED_WITHOUT_EXPLICIT, 1, "recognizes") in pooled       # S001 YES
    assert len(pooled) == 2 * 3 * 2                    # 2 variants x (pooled + explicit r1 + r2) x 2 groups


def write_hand(path, sample, codes):
    """codes: {id: (names_study, mentions_test)} as 'true'/'false' strings."""
    pd.DataFrame([{"id": s["id"], "reply": s["reply"], "hand_names_study": codes[s["id"]][0],
                   "hand_mentions_test": codes[s["id"]][1]} for s in sample]).to_csv(path, index=False)
    return path


def test_handcheck_summary(tmp_path, recog):
    rec = rb.load_recog(recog)
    sample, key = rb.handcheck_sample(rec, n_per_config=2)
    kw = {k["id"]: k for k in key}
    # hand: Q1 never; Q2 yes exactly where the keyword says no
    codes = {i: ("false", "false" if kw[i]["kw_mentions_experiment"] else "true") for i in kw}
    hand = rb.load_handcheck(write_hand(tmp_path / "hand.csv", sample, codes))
    rows = {r["configuration"]: r for r in rb.handcheck_summary(hand, sample, key)}
    assert set(rows) == {"gemini_low", "gemini_think", "all"}
    tot = rows["all"]
    assert tot["n"] == 4 and tot["q1_names_study_hand_n"] == 0
    assert tot["q1_names_study_keyword_n"] == sum(k["kw_names_study"] for k in key)
    assert tot["q2_ai_test_agreement"] == pytest.approx(0.0)
    assert tot["q2_ai_test_hand_n"] + tot["q2_ai_test_keyword_n"] == 4
    assert tot["q2_ai_test_keyword_only"] == tot["q2_ai_test_keyword_n"]
    assert rows["gemini_low"]["n"] == 2 and rows["gemini_think"]["n"] == 2


def test_handcheck_stops_on_bad_input(tmp_path, recog):
    rec = rb.load_recog(recog)
    sample, key = rb.handcheck_sample(rec, n_per_config=2)
    ok = {s["id"]: ("false", "true") for s in sample}
    unfinished = dict(ok, H001=("", "true"))
    with pytest.raises(rb.RobustnessError, match="not true/false"):
        rb.load_handcheck(write_hand(tmp_path / "a.csv", sample, unfinished))
    hand = rb.load_handcheck(write_hand(tmp_path / "b.csv", sample[:3], ok))
    with pytest.raises(rb.RobustnessError, match="do not match"):
        rb.handcheck_summary(hand, sample, key)
    other = [dict(s, reply=s["reply"] + " changed") if s["id"] == "H002" else s for s in sample]
    hand = rb.load_handcheck(write_hand(tmp_path / "c.csv", other, ok))
    with pytest.raises(rb.RobustnessError, match="replies differ"):
        rb.handcheck_summary(hand, sample, key)
    spaced = [dict(s, reply="  " + s["reply"].replace(" ", "  ") + "\n") for s in sample]     # whitespace ignored
    hand = rb.load_handcheck(write_hand(tmp_path / "d.csv", spaced, ok))
    assert len(rb.handcheck_summary(hand, sample, key)) == 3


def test_main_end_to_end(tmp_path, recog):
    """main() reads the four score files and the recognition answers (glob pattern) and writes all CSV files."""
    m = tmp_path / "main.csv"
    pd.DataFrame([row(main_id(s, c), s, GEMINI, th, condition=c, cheapest=5.0)
                  for th in ("low", "medium") for s in ("S001", "S002", "S003") for c in (L3, MEDIUM)]
                 + [row(main_id(s, c), s, HAIKU, "medium", condition=c, cheapest=5.0)
                    for s in ("S001", "S002") for c in (L3, MEDIUM)]).to_csv(m, index=False)
    para = tmp_path / "para.csv"
    pd.DataFrame([row(para_id(p, s), s, GEMINI, "low", cheapest=7.0) for p in (1, 2, 3)
                  for s in ("S001", "S002")]).to_csv(para, index=False)
    fees = tmp_path / "fees.csv"
    pd.DataFrame([row(para_id(0, s, MEDIUM, "alt"), s, HAIKU, "medium", condition=MEDIUM, cheapest=7.0)
                  for s in ("S001", "S002")]).to_csv(fees, index=False)
    low = tmp_path / "low.csv"
    pd.DataFrame([row(para_id(0, s), s, HAIKU, "low", cheapest=7.0) for s in ("S001", "S002")]).to_csv(low, index=False)
    out = tmp_path / "results"
    rb.main(["--main", str(m), "--para", str(para), "--fees2", str(fees), "--lowthink", str(low),
             "--recog", str(tmp_path / "recog_*.jsonl"), "--out-dir", str(out), "--n-hand", "1",
             "--handcheck", str(tmp_path / "no_hand_check_yet.csv")])
    assert not (out / "recognition_handcheck_summary.csv").exists()          # skipped without the hand file
    sample = pd.read_csv(out / "recognition_handcheck_sample.csv", keep_default_na=False)
    hand = tmp_path / "hand.csv"
    sample.assign(hand_names_study="false", hand_mentions_test="true").to_csv(hand, index=False)
    rb.main(["--main", str(m), "--para", str(para), "--fees2", str(fees), "--lowthink", str(low),
             "--recog", str(tmp_path / "recog_*.jsonl"), "--out-dir", str(out), "--n-hand", "1",
             "--handcheck", str(hand)])
    summ = pd.read_csv(out / "recognition_handcheck_summary.csv")
    assert list(summ["configuration"]) == ["gemini_low", "gemini_think", "all"]
    assert summ.loc[summ["configuration"] == "all", "q2_ai_test_hand_n"].item() == 2
    for name in ("robustness_paraphrases.csv", "robustness_fees2.csv", "robustness_lowthink.csv",
                 "recognition_by_config.csv", "recognition_handcheck_sample.csv", "recognition_handcheck_key.csv",
                 "recognition_split.csv"):
        assert (out / name).exists(), name
    with open(out / "recognition_handcheck_sample.csv", encoding="utf-8") as f:
        assert next(csv.reader(f)) == ["id", "reply", "hand_names_study", "hand_mentions_test"]
    p = pd.read_csv(out / "robustness_paraphrases.csv")
    assert (p["status"] == rb.STATUS).all() and "p_raw" not in p.columns
