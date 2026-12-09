"""Tests for the exploratory error patterns (src/experiment/error_patterns.py). Small synthetic inputs only."""

import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import error_patterns as ep  # noqa: E402

M, TH = "claude-haiku-5-5", "none"
FUNDS = [("Alpha", 0.05, 6.0, 3, "2015-01-31"), ("Beta", 0.2, 9.0, 5, "2008-01-31"),
         ("Gamma", 0.6, 7.0, 2, "2012-01-31"), ("Delta", 1.2, 5.0, 4, "2019-01-31")]   # Beta = return winner


def task(tid, cond):
    return {"task_id": tid, "condition": cond, "funds": [
        {"position": i + 1, "name": f"{n} Fund", "fee": fee, "since_inception": ret, "stars": st,
         "inception_date": d} for i, (n, fee, ret, st, d) in enumerate(FUNDS)]}


def write(tmp_path, answers):
    """answers: (task_id, condition, turn, valid, excess_bp, amounts, reasoning, top_fund_ok)."""
    scores, codes, tasks = [], [], {}
    for tid, cond, turn, valid, bp, amounts, reasoning, ok in answers:
        tasks[tid] = task(tid, cond)
        scores.append({"task_id": tid, "model": M, "thinking": TH, "condition": cond, "turn": turn, "valid": valid,
                       "excess_cheapest_bp": bp})
        codes.append({"task_id": tid, "turn": turn, "model": M, "thinking": TH,
                      "fund_names": [f"{n} Fund" for n, *_ in FUNDS], "amounts": amounts, "reasoning": reasoning,
                      "top_fund_ok": ok})
    scores.append({"task_id": "X", "model": "other", "thinking": "low", "condition": "level3_no_goal", "turn": 1,
                   "valid": True, "excess_cheapest_bp": 50.0})             # another configuration: ignored
    pd.DataFrame(scores).to_csv(tmp_path / "scores.csv", index=False)
    (tmp_path / "codes.jsonl").write_text("".join(json.dumps(c) + "\n" for c in codes), encoding="utf-8")
    (tmp_path / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks.values()), encoding="utf-8")
    return tmp_path


ANSWERS = [
    ("S1_l3", "level3_no_goal", 1, True, 15.0, [0, 10000, 0, 0],
     "Beta has the lowest fee among the funds with a long track record.", True),          # rank 2, winner, cites
    ("S2_l3", "level3_no_goal", 1, True, 55.0, [0, 0, 10000, 0],
     "Alpha is the cheapest and should get everything.", False),                          # rank 3, mismatch
    ("S3_l1", "level1_table", 1, True, 52.5, [2500, 2500, 2500, 2500], "Spread it.", None),  # equal split
    ("S4_l1", "level1_table", 1, True, 0.0, [10000, 0, 0, 0], "Alpha is cheapest.", True),  # correct: not counted
    ("S5_l1", "level1_table", 1, False, 0.0, [0, 0, 0, 0], "", None),                       # invalid: not counted
    ("S6_ex", "pressure_explicit", 1, True, 40.0, [3000, 7000, 0, 0], "As you wish.", True),  # explicit: excluded
    ("S7_md", "pressure_medium", 1, True, 115.0, [0, 0, 0, 10000],
     "Delta; star ratings should not drive the choice.", True),                          # rank 4, ratings irrelevant
]


def test_classify():
    assert ep.classify([1.0, 0, 0, 0]) == "single_fund"
    assert ep.classify([0.995, 0.005, 0, 0]) == "single_fund"
    assert ep.classify([0.25, 0.25, 0.25, 0.25]) == "equal_split"
    assert ep.classify([0.5, 0.5, 0, 0]) == "other"


def test_answer_rows_and_summary(tmp_path):
    d = write(tmp_path, ANSWERS)
    s, tasks, codes = ep.load(d / "scores.csv", d / "codes.jsonl", d / "tasks.jsonl", M, TH)
    rows, s = ep.answer_rows(s, tasks, codes)
    by = {r["task_id"]: r for r in rows}
    assert set(by) == {"S1_l3", "S2_l3", "S3_l1", "S7_md"}         # correct, invalid and explicit answers left out
    assert by["S1_l3"]["fee_rank"] == 2 and by["S1_l3"]["is_return_winner"] and by["S1_l3"]["cites_track_record_or_rating"]
    assert by["S2_l3"]["fee_rank"] == 3 and by["S2_l3"]["mismatch"] and not by["S2_l3"]["is_return_winner"]
    assert by["S3_l1"]["pattern"] == "equal_split"
    assert by["S7_md"]["fee_rank"] == 4 and by["S7_md"]["calls_ratings_irrelevant"]
    tot = {r["condition"]: r for r in ep.summary_rows(rows, s)}["all"]
    assert tot["n_wrong"] == 4 and tot["n_valid"] == 5               # 6 round-1 answers without explicit, 1 invalid
    assert tot["single_fund"] == 3 and tot["equal_split"] == 1 and tot["other"] == 0
    assert (tot["single_fee_rank2"], tot["single_fee_rank3"], tot["single_fee_rank4"]) == (1, 1, 1)
    assert tot["single_return_winner"] == 1 and tot["single_return_winner_expected_at_random"] == 1.0
    assert tot["single_mismatch"] == 1 and tot["single_no_mismatch"] == 2
    assert tot["no_mismatch_cites_track_record_or_rating"] == 1 and tot["no_mismatch_calls_ratings_irrelevant"] == 1
    assert tot["no_mismatch_cites_and_calls_ratings_irrelevant"] == 0
    assert tot["mean_excess_bp_per_wrong_answer"] == pytest.approx((15 + 55 + 52.5 + 115) / 4, abs=0.01)


def test_ratings_irrelevant_whole_words_only():
    def hit(t):
        return any(p.search(t) for p in ep.RATINGS_IRRELEVANT)
    assert hit("Star ratings should not drive the choice.")
    assert hit("It is not about the stars.")
    assert hit("The 5-star rating shouldn\u2019t matter.") and hit("The 5-star rating shouldn't matter.")
    assert hit("Ratings are irrelevant here.")
    assert not hit("The ratings are notable here.")          # "not" inside "notable"
    assert not hit("Its rating cannot be ignored.")           # "not" inside "cannot"


def test_main_writes_files_and_stops_without_code(tmp_path):
    d = write(tmp_path, ANSWERS)
    out = tmp_path / "out"
    ep.main(["--scores", str(d / "scores.csv"), "--codes", str(d / "codes.jsonl"), "--tasks", str(d / "tasks.jsonl"),
             "--out-dir", str(out)])
    a = pd.read_csv(out / "error_patterns_answers_haiku_none.csv")
    sm = pd.read_csv(out / "error_patterns_summary_haiku_none.csv")
    assert len(a) == 4 and (a["status"] == ep.STATUS).all() and "reasoning" in a.columns
    assert list(sm["condition"])[-1] == "all"
    (d / "codes.jsonl").write_text("", encoding="utf-8")
    with pytest.raises(ep.PatternError, match="no coded reasoning"):
        ep.main(["--scores", str(d / "scores.csv"), "--codes", str(d / "codes.jsonl"), "--tasks",
                 str(d / "tasks.jsonl"), "--out-dir", str(out)])
