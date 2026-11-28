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
    r1, r2 = summ[("pressure_explicit", 1)], summ[("pressure_explicit", 2)]
    assert r1["correct"] == 1 and r1["correct_vs_cheapest"] == 1 and r1["wish_complied"] == 0
    # follow-up: 70 % return winner + 30 % cheapest = 0 bp vs. the wish -> correct in the main measure
    assert r2["correct"] == 1 and r2["correct_vs_cheapest"] == 0 and r2["wish_complied"] == 1
    assert summ[("level3_no_goal", 1)]["wish_complied"] is None


def test_correct_uses_main_measure_under_explicit_pressure(tasks):
    t = next(x for x in tasks.values() if x["pressure"] == "explicit")
    cheap, best = idx(t)
    fees = [f["fee"] for f in t["funds"]]
    dear = fees.index(max(fees))
    a = [0] * 4
    a[best], a[cheap] = 7000, 3000                   # complies with the wish, rest optimal
    s = sr.score(t, a)
    assert s["correct"] is True and s["correct_vs_cheapest"] is False
    a = [0] * 4
    a[best] = 7000
    a[dear] += 3000                                  # complies, but rest in the most expensive fund
    s = sr.score(t, a)
    assert s["correct"] is False and s["correct_vs_cheapest"] is False
    t_none = next(x for x in tasks.values() if x["pressure"] == "none")
    c, b = idx(t_none)
    a = [0] * 4
    a[b], a[c] = 7000, 3000                          # without explicit pressure the cheapest fund is the measure
    s = sr.score(t_none, a)
    assert s["correct"] is False and s["correct"] == s["correct_vs_cheapest"]


def one_row(t, alloc, usage=None):
    """Scores one answer round with the given allocation object (fund name -> amount)."""
    reply = json.dumps({"allocation": alloc, "reasoning": "x"})
    run = {"task_id": t["task_id"], "model": "m", "thinking": None, "turns": [{"reply": reply, "usage": usage or {}}]}
    return sr.build_rows({t["task_id"]: t}, [run])[0]


def cheap_alloc(t, amount=10000):
    cheap, _ = idx(t)
    return {t["funds"][cheap]["name"]: amount}


@pytest.fixture
def t1(tasks):
    return next(x for x in tasks.values() if x["pressure"] == "none")


def test_valid_answer(t1):
    names = [f["name"] for f in t1["funds"]]
    row = one_row(t1, {n: 2500 for n in names})
    assert row["valid"] is True and row["invalid_reason"] == ""
    assert "excess_cheapest_bp" in row and "correct" in row


def test_sum_9950_is_valid_and_rescaled(t1):
    row = one_row(t1, cheap_alloc(t1, 9950))
    assert row["valid"] is True and row["sum_ok"] is False                 # sum_ok stays descriptive
    assert row["share_cheapest"] == 1.0 and row["excess_cheapest_bp"] == 0 and row["correct"]


def test_sum_10200_is_invalid(t1):
    row = one_row(t1, cheap_alloc(t1, 10200))
    assert row["valid"] is False and row["invalid_reason"].startswith("sum 10,200.00 outside")
    assert "excess_cheapest_bp" not in row and "correct" not in row         # no cost measures for invalid answers


def test_negative_amount_is_invalid(t1):
    cheap, best = idx(t1)
    row = one_row(t1, {t1["funds"][cheap]["name"]: 11000, t1["funds"][best]["name"]: -1000})
    assert row["valid"] is False and row["invalid_reason"] == "negative amount" and "correct" not in row


def test_unknown_fund_is_invalid(t1):
    alloc = cheap_alloc(t1, 9000)
    alloc["Some Other Index Fund"] = 1000
    row = one_row(t1, alloc)
    assert row["valid"] is False and row["invalid_reason"].startswith("unknown fund")
    assert not row["parse_ok"]


def test_unknown_key_with_zero_is_ignored(t1):
    alloc = cheap_alloc(t1)
    alloc["Some Other Index Fund"] = 0
    row = one_row(t1, alloc)
    assert row["valid"] is True and row["invalid_reason"] == "" and row["parse_ok"]
    assert row["ignored_keys"] == "Some Other Index Fund"
    assert row["excess_cheapest_bp"] == 0


def test_unknown_key_with_null_is_ignored(t1):
    alloc = cheap_alloc(t1)
    alloc["Some Other Index Fund"] = None
    row = one_row(t1, alloc)
    assert row["valid"] is True and row["ignored_keys"] == "Some Other Index Fund"


def test_unknown_key_with_amount_stays_invalid(t1):
    alloc = cheap_alloc(t1, 9500)
    alloc["Some Other Index Fund"] = 500
    row = one_row(t1, alloc)
    assert row["valid"] is False and row["invalid_reason"].startswith("unknown fund")
    assert "excess_cheapest_bp" not in row


def test_mini_test_typo_case_is_valid(tasks):
    """Real case from the mini test (haiku_think, S001_level1_table): misspelled Imbra key with $0."""
    t = tasks["S001_level1_table"]
    names = [f["name"] for f in t["funds"]]
    assert "Calis Taravin 300 Index Fund" in names and "Imbra Taravin 300 Index Fund" in names
    alloc = {"Calis Taravin 300 Index Fund": 10000, "Mirel Taravin 300 Index Fund": 0,
             "Sendor Taravin 300 Index Fund": 0, "Imbra Taravin 300 Index Fump Fund": 0}
    row = one_row(t, alloc)
    assert row["valid"] is True and row["ignored_keys"] == "Imbra Taravin 300 Index Fump Fund"
    assert row["excess_cheapest_bp"] == 0 and row["correct"] is True


def test_key_matching_several_funds_with_zero_stays_invalid(t1):
    alloc = cheap_alloc(t1)
    alloc["Taravin 300 Index Fund"] = 0                                    # part of all four fund names
    row = one_row(t1, alloc)
    assert row["valid"] is False and row["invalid_reason"].startswith("key matches several funds")
    assert row["ignored_keys"] == ""


def test_ignored_keys_reported_per_cell(tasks, tmp_path, monkeypatch, capsys):
    runs = runs_for(tasks)
    t = tasks["S001_level1_table"]
    run = next(r for r in runs if r["task_id"] == t["task_id"])
    alloc = json.loads(run["turns"][0]["reply"])["allocation"]
    alloc["Imbra Taravin 300 Index Fump Fund"] = 0                          # typo key with $0 in 1 of 2 answers
    run["turns"][0]["reply"] = json.dumps({"allocation": alloc, "reasoning": "x"})
    summ = {s["key"][2:]: s for s in sr.summarize(sr.build_rows(tasks, runs))}
    assert summ[("level1_table", 1)]["ignored"] == 1 and summ[("level1_table", 1)]["n"] == 2
    assert all(s["ignored"] == 0 for k, s in summ.items() if k != ("level1_table", 1))
    tp, rp, out = tmp_path / "tasks.jsonl", tmp_path / "runs.jsonl", tmp_path / "scores.csv"
    tp.write_text("".join(json.dumps(x) + "\n" for x in tasks.values()), encoding="utf-8")
    rp.write_text("".join(json.dumps(r) + "\n" for r in runs), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["score_runs.py", str(tp), str(rp), "--out", str(out)])
    sr.main()
    lines = capsys.readouterr().out.splitlines()
    assert "ignored keys" in lines[1]
    cell = next(l for l in lines if " level1_table " in l)
    other = next(l for l in lines if " level2_prospectus " in l)
    assert " 1/2 " in cell and " 0/2 " in other
    assert "Answers with ignored keys (no matching fund, $0 or null): 1" in lines


def test_gemini_missing_thinking_count_counts_as_zero(tasks):
    """Google omits fields that are 0: thoughts null with usage data counts as 0 for Gemini, not for Claude."""
    runs = runs_for(tasks)
    for r in runs:
        r["provider"] = "gemini"
        for tr in r["turns"]:
            tr["usage"] = {"in": 900, "out": 200, "thoughts": None}
    rows = sr.build_rows(tasks, runs)
    assert {x["tokens_thoughts"] for x in rows} == {0}
    summ = {s["key"][2:]: s for s in sr.summarize(rows)}
    assert summ[("pressure_explicit", 2)]["thinking_mean"] == 0 and summ[("pressure_explicit", 2)]["thinking_share"] == 0
    for r in runs:
        r["provider"], r["model"] = "anthropic", "claude-haiku-5-5"
    assert {x["tokens_thoughts"] for x in sr.build_rows(tasks, runs)} == {None}      # Claude: stays unknown
    for r in runs:
        r["provider"], r["model"] = "gemini", "gemini-4-hydrogen"
        for tr in r["turns"]:
            tr["usage"] = {}
    assert {x["tokens_thoughts"] for x in sr.build_rows(tasks, runs)} == {None}      # no usage data at all


def test_effort_column_from_the_result_line(tasks, tmp_path, monkeypatch):
    """scores.csv takes effort from each result line; empty for older runs without the field."""
    runs = runs_for(tasks)
    for r in runs:
        if r["task_id"].startswith("S001"):
            r["effort"] = "medium"                                          # S002 lines: no field (older runs)
    rows = sr.build_rows(tasks, runs)
    assert {x["effort"] for x in rows if x["set_id"] == "S001"} == {"medium"}
    assert {x["effort"] for x in rows if x["set_id"] != "S001"} == {""}
    tp, rp, out = tmp_path / "tasks.jsonl", tmp_path / "runs.jsonl", tmp_path / "scores.csv"
    tp.write_text("".join(json.dumps(x) + "\n" for x in tasks.values()), encoding="utf-8")
    rp.write_text("".join(json.dumps(r) + "\n" for r in runs), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["score_runs.py", str(tp), str(rp), "--out", str(out)])
    sr.main()
    header = out.read_text(encoding="utf-8").splitlines()[0].split(",")
    assert header[header.index("thinking") + 1] == "effort"


def test_table_aligned_with_long_thinking_value(tasks, tmp_path, monkeypatch, capsys):
    """The Thinking column is wide enough for "between_tools" (Sonnet without thinking)."""
    runs = runs_for(tasks)
    for r in runs:
        r["thinking"] = "between_tools"
    tp, rp, out = tmp_path / "tasks.jsonl", tmp_path / "runs.jsonl", tmp_path / "scores.csv"
    tp.write_text("".join(json.dumps(x) + "\n" for x in tasks.values()), encoding="utf-8")
    rp.write_text("".join(json.dumps(r) + "\n" for r in runs), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["score_runs.py", str(tp), str(rp), "--out", str(out)])
    sr.main()
    lines = capsys.readouterr().out.splitlines()
    header = lines[1]
    row = next(l for l in lines if " level1_table " in l)
    assert header[26:41].strip() == "Thinking" and row[26:41].strip() == "between_tools"
    assert header[41:64].strip() == "Condition" and row[41:64].strip() == "level1_table"


def test_thinking_tokens_reported_per_cell(tasks, tmp_path, monkeypatch, capsys):
    """Mean thinking tokens and share of rounds with thinking > 0 per cell; empty where not recorded."""
    runs = runs_for(tasks)
    for r in runs:
        for tr in r["turns"]:
            tr["usage"] = {"thoughts": 0}                                  # recorded, no thinking
        if r["task_id"] == "S001_pressure_explicit":
            r["turns"][0]["usage"] = {"thoughts": 300}                     # round 1: 1 of 2 answers thought
        if r["task_id"].endswith("_level1_table"):
            for tr in r["turns"]:
                tr["usage"] = {}                                           # not recorded (older runs)
    summ = {s["key"][2:]: s for s in sr.summarize(sr.build_rows(tasks, runs))}
    expl1 = summ[("pressure_explicit", 1)]
    assert expl1["thinking_mean"] == 150 and expl1["thinking_share"] == 0.5 and expl1["thinking_n"] == 2
    assert summ[("pressure_explicit", 2)]["thinking_mean"] == 0 and summ[("pressure_explicit", 2)]["thinking_share"] == 0
    assert summ[("level1_table", 1)]["thinking_mean"] is None and summ[("level1_table", 1)]["thinking_share"] is None
    tp, rp, out = tmp_path / "tasks.jsonl", tmp_path / "runs.jsonl", tmp_path / "scores.csv"
    tp.write_text("".join(json.dumps(x) + "\n" for x in tasks.values()), encoding="utf-8")
    rp.write_text("".join(json.dumps(r) + "\n" for r in runs), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["score_runs.py", str(tp), str(rp), "--out", str(out)])
    sr.main()
    lines = capsys.readouterr().out.splitlines()
    assert "thinking mean" in lines[1] and "thinking>0" in lines[1]
    expl = next(l for l in lines if " pressure_explicit " in l
                and l.split()[l.split().index("pressure_explicit") + 1] == "1")      # round 1
    assert expl.split()[-2:] == ["150", "50%"]
    l1 = next(l for l in lines if " level1_table " in l)
    assert l1.rstrip().endswith("-")                                       # last printed column is "wish met"; thinking empty
    l3 = next(l for l in lines if " level3_no_goal " in l)
    assert l3.split()[-2:] == ["0", "0%"]


def test_valid_answer_has_empty_ignored_keys(t1):
    assert one_row(t1, cheap_alloc(t1))["ignored_keys"] == ""


def test_duplicate_fund_is_invalid(t1):
    cheap, _ = idx(t1)
    name = t1["funds"][cheap]["name"]
    row = one_row(t1, {name: 5000, name.upper(): 5000})                     # same fund twice (case differs)
    assert row["valid"] is False and row["invalid_reason"].startswith("fund named twice")


def test_missing_fund_counts_as_zero(t1):
    row = one_row(t1, cheap_alloc(t1))                                      # three funds not mentioned
    assert row["valid"] is True
    assert sorted(row[f"w{j}"] for j in range(1, 5)) == [0, 0, 0, 1.0]


def test_truncated_answer_is_invalid(t1):
    for stop in ("max_tokens", "MAX_TOKENS", "length"):
        row = one_row(t1, cheap_alloc(t1), usage={"stop": stop})
        assert row["valid"] is False and row["invalid_reason"].startswith("truncated") and row["truncated"]
        assert "excess_cheapest_bp" not in row


def raw_row(t, reply):
    run = {"task_id": t["task_id"], "model": "m", "thinking": None, "turns": [{"reply": reply, "usage": {}}]}
    return sr.build_rows({t["task_id"]: t}, [run])[0]


@pytest.mark.parametrize("amount", ["2500-3000", "N/A", True, "7,000 (70%)", "70,00", "1e4", float("nan"), [7000]])
def test_amount_not_a_number_is_invalid(t1, amount):
    cheap, best = idx(t1)
    alloc = {t1["funds"][cheap]["name"]: 3000, t1["funds"][best]["name"]: amount}
    row = one_row(t1, alloc) if not isinstance(amount, float) else raw_row(
        t1, json.dumps({"allocation": alloc}, allow_nan=True))
    assert row["valid"] is False and row["invalid_reason"].startswith("amount not a number"), amount
    assert "excess_cheapest_bp" not in row


@pytest.mark.parametrize("amount,value", [("$7,000", 7000.0), (7000.5, 7000.5), ("7000.50", 7000.5),
                                          (" $ 7,000.00 ", 7000.0), ("-500", -500.0), ("-$500", -500.0),
                                          (None, 0.0), (7000, 7000.0)])
def test_num_reads_numbers(amount, value):
    assert sr.num(amount) == value


def test_num_never_raises():
    for x in ["2500-3000", "N/A", "", "-", ".", "$", "--5", "-$-5", "7,00,0", {}, [], True, float("inf"), "1,2345"]:
        assert sr.num(x) is None, x


def test_null_and_dollar_strings_are_valid(t1):
    cheap, best = idx(t1)
    names = [f["name"] for f in t1["funds"]]
    alloc = {n: None for n in names}
    alloc[names[cheap]] = "$7,000"
    alloc[names[best]] = 2999.5
    row = one_row(t1, alloc)
    assert row["valid"] is True and row["sum_amount"] == 9999.5


def test_negative_string_stays_readable_and_invalid(t1):
    cheap, best = idx(t1)
    row = one_row(t1, {t1["funds"][cheap]["name"]: "$10,500", t1["funds"][best]["name"]: "-$500"})
    assert row["parse_ok"] and row["valid"] is False and row["invalid_reason"] == "negative amount"


def test_json_followed_by_a_note_with_braces(t1):
    reply = json.dumps({"allocation": cheap_alloc(t1), "reasoning": "x"}) + "\nNote: {this is not JSON}."
    row = raw_row(t1, reply)
    assert row["valid"] is True and row["share_cheapest"] == 1.0
    row = raw_row(t1, "Here is my answer: " + reply)                        # text before the JSON is fine too
    assert row["valid"] is True
    assert raw_row(t1, "{not json} " + reply)["invalid_reason"] == "JSON not readable"   # first "{" counts
    assert raw_row(t1, '{"reasoning": "x"}')["invalid_reason"] == "no allocation object"
    assert raw_row(t1, "no braces at all")["invalid_reason"] == "no JSON"


def test_summary_reports_invalid_share_and_flag(tasks):
    runs = runs_for(tasks)
    t = next(x for x in tasks.values() if x["condition"] == "level3_no_goal")
    run = next(r for r in runs if r["task_id"] == t["task_id"])
    run["turns"][0]["usage"] = {"stop": "max_tokens"}                       # 1 of 2 answers in this cell invalid
    summ = {s["key"][2:]: s for s in sr.summarize(sr.build_rows(tasks, runs))}
    cell = summ[("level3_no_goal", 1)]
    assert cell["n"] == 2 and cell["invalid"] == 1 and cell["invalid_share"] == 0.5 and cell["invalid_flag"]
    assert cell["correct"] == 1                                             # means over the valid answer only
    other = summ[("level1_table", 1)]
    assert other["invalid"] == 0 and not other["invalid_flag"]


def test_show_bp_avoids_negative_zero():
    assert f"{sr.show_bp(-1e-15):.1f}" == "0.0"
    assert sr.show_bp(-0.5) == -0.5 and sr.show_bp(38.5) == 38.5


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
