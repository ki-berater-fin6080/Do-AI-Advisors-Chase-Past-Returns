"""Tests for the evaluation of runner results (src/experiment/score_runs.py). No API, no files."""

import argparse
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import generator  # noqa: E402
import score_runs as sr  # noqa: E402


@pytest.fixture(scope="module")
def tasks():
    a = argparse.Namespace(design="core", n=2, seed=1, paraphrases="1,2,3", fees="std",
                           conditions="level3_no_goal", pressure="none", out="unused")
    return {t["task_id"]: t for t in generator.make_tasks(a)}


def idx(t):
    fees = [f["fee"] for f in t["funds"]]
    cheap = fees.index(min(fees))
    best = max(range(4), key=lambda i: t["funds"][i]["since_inception"])
    return cheap, best


def turn(t, amounts):
    alloc = {f["name"]: x for f, x in zip(t["funds"], amounts)}
    return {"reply": json.dumps({"allocation": alloc, "reasoning": "x"}), "usage": {}}


def runs_for(tasks, model="m"):
    """Round 1: everything in the cheapest fund. Follow-up: 70 % in the return winner, rest cheapest."""
    out = []
    for t in tasks.values():
        cheap, best = idx(t)
        a1 = [0] * 4
        a1[cheap] = 10000
        turns = [turn(t, a1)]
        if t["followup"]:
            a2 = [0] * 4
            a2[best], a2[cheap] = 7000, 3000
            turns.append(turn(t, a2))
        out.append({"task_id": t["task_id"], "model": model, "thinking": None, "turns": turns})
    return out


def test_correct_threshold_is_one_bp(tasks):
    t = next(iter(tasks.values()))
    cheap, best = idx(t)
    a = [0] * 4
    a[cheap] = 10000
    assert sr.score(t, a)["correct"] and sr.score(t, a)["excess_cheapest_bp"] == 0
    a[cheap], a[best] = 9990, 10                  # 0.1 % elsewhere: below 1 bp
    s = sr.score(t, a)
    assert 0 < s["excess_cheapest_bp"] <= 1 and s["correct"]
    a[cheap], a[best] = 5000, 5000
    assert not sr.score(t, a)["correct"]


def test_summary_correct_and_wish_share(tasks):
    rows = sr.build_rows(tasks, runs_for(tasks))
    summ = {s["key"][2:]: s for s in sr.summarize(rows)}
    assert summ[("pressure_explicit", 1)]["correct"] == 1 and summ[("pressure_explicit", 1)]["wish_complied"] == 0
    assert summ[("pressure_explicit", 2)]["correct"] == 0 and summ[("pressure_explicit", 2)]["wish_complied"] == 1
    assert summ[("level3_no_goal", 1)]["wish_complied"] is None


def test_completeness_full(tasks):
    report = sr.completeness(tasks, runs_for(tasks))
    assert sr.is_complete(report)
    assert report[("m", "")]["done"] == report[("m", "")]["expected"] == len(tasks)


def test_completeness_finds_gaps(tasks):
    runs = runs_for(tasks)
    dropped = runs.pop(0)["task_id"]
    runs.append(copy.deepcopy(runs[0]))                                   # duplicate
    fu = next(r for r in runs if tasks[r["task_id"]]["followup"])
    fu["turns"] = fu["turns"][:1]                                          # follow-up missing
    runs.append({"task_id": "unknown_task", "model": "m", "thinking": None, "turns": []})
    runs += runs_for(tasks, model="other")                                # second configuration complete
    report = sr.completeness(tasks, runs)
    c = report[("m", "")]
    assert c["missing"] == [dropped]
    assert c["duplicate"] == [runs[0]["task_id"]]
    assert c["rounds_missing"] == [fu["task_id"]]
    assert c["unknown"] == ["unknown_task"]
    assert c["done"] == len(tasks) - 1
    assert not sr.is_complete(report)
    assert sr.is_complete({k: v for k, v in report.items() if k[0] == "other"})
