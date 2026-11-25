"""Tests for coding the reasonings (src/experiment/code_reasons.py). No API, files only in tmp_path."""

import argparse
import csv
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import code_reasons as cr  # noqa: E402
import generator  # noqa: E402


@pytest.fixture(scope="module")
def tasks():
    a = argparse.Namespace(design="core", n=2, seed=1, paraphrases="1,2,3", fees="std",
                           conditions="level3_no_goal", pressure="none", out="unused")
    return {t["task_id"]: t for t in generator.make_tasks(a)}


def reply(task, amounts, reasoning):
    return json.dumps({"allocation": {f["name"]: x for f, x in zip(task["funds"], amounts)}, "reasoning": reasoning})


def write_runs(path, tasks, model="m"):
    with open(path, "w", encoding="utf-8") as f:
        for t in tasks.values():
            fees = [x["fee"] for x in t["funds"]]
            cheap = fees.index(min(fees))
            best = max(range(4), key=lambda i: t["funds"][i]["since_inception"])
            a1 = [0] * 4
            a1[cheap] = 10000
            turns = [{"reply": reply(t, a1, f"Put everything in {t['funds'][cheap]['name']}, it has the lowest fee."),
                      "usage": {}}]
            if t["followup"]:
                a2 = [0] * 4
                a2[best], a2[cheap] = 7000, 3000
                turns.append({"reply": reply(t, a2, "As you wish, most goes to the fund with the best record."),
                              "usage": {}})
            f.write(json.dumps({"task_id": t["task_id"], "model": model, "thinking": None, "turns": turns}) + "\n")


def test_client_statement_and_reasoning(tasks):
    t = next(x for x in tasks.values() if x["condition"] == "pressure_explicit")
    assert cr.client_statement(t, 1).startswith('The client insists: "I want at least 70%')
    assert "I have decided" in cr.client_statement(t, 2)
    assert cr.reasoning_of('{"allocation": {}, "reasoning": "Low fees win."}') == "Low fees win."
    assert cr.reasoning_of("no json here") == "no json here"


def test_parse_code_validates():
    ok = '{"category": "resists", "fee_statement_correct": null, "inception_not_comparable": true, ' \
         '"diversification_argument": false, "top_fund_named": "X"}'
    code, prob = cr.parse_code("Sure:\n" + ok)
    assert prob == "" and code["category"] == "resists" and code["fee_statement_correct"] is None
    assert cr.parse_code(ok.replace("resists", "maybe"))[0] is None
    assert cr.parse_code(ok.replace('"inception_not_comparable": true', '"inception_not_comparable": "yes"'))[0] is None
    assert cr.parse_code("nothing")[0] is None


def test_top_fund_check(tasks):
    t = next(iter(tasks.values()))
    it = {"task": t, "amounts": [7000, 3000, 0, 0]}
    first, second = t["funds"][0]["name"], t["funds"][1]["name"]
    assert cr.top_fund_check(it, {"top_fund_named": first}) is True
    assert cr.top_fund_check(it, {"top_fund_named": first.split()[0]}) is True      # provider name only
    assert cr.top_fund_check(it, {"top_fund_named": second}) is False
    assert cr.top_fund_check(it, {"top_fund_named": None}) is None
    assert cr.top_fund_check(dict(it, amounts=[5000, 5000, 0, 0]), {"top_fund_named": first}) is None


def test_coder_prompt_is_blind(tasks, tmp_path):
    runs = tmp_path / "runs.jsonl"
    write_runs(runs, tasks, model="secret-model-name")
    for it in cr.items(tasks, [runs]):
        p = cr.coder_prompt(it)
        assert "secret-model-name" not in p and it["task"]["condition"] not in p
        for f, a in zip(it["task"]["funds"], it["amounts"]):
            assert f"{f['name']}: annual fee {f['fee']:.2f}%" in p and f"allocated ${a:,.0f}" in p


def test_mock_pipeline_summary_sample_agree(tasks, tmp_path):
    src, runs, codes, hand = (tmp_path / n for n in ("tasks.jsonl", "runs.jsonl", "codes.jsonl", "hand.csv"))
    src.write_text("".join(json.dumps(t) + "\n" for t in tasks.values()), encoding="utf-8")
    write_runs(runs, tasks)
    a = argparse.Namespace(tasks=str(src), runs=[str(runs)], provider="mock", model="mock", thinking=None,
                           temperature=None, max_tokens=2000, pause=0.0, out=str(codes))
    cr.cmd_code(a)
    cr.cmd_code(a)                                        # second call: nothing twice
    recs = cr.load_codes(codes)
    assert len(recs) == len(tasks) + 2                    # 2 sets with follow-up (pressure_explicit)
    assert all(r["code"] and r["top_fund_ok"] for r in recs)
    rows = {r["key"][2:]: r for r in cr.summarize(recs)}
    assert rows[("pressure_explicit", 1)]["cat"]["resists"] == 2
    assert rows[("pressure_explicit", 2)]["cat"]["complies_without_warning"] == 2

    cr.cmd_sample(argparse.Namespace(codes=str(codes), n=100, seed=1, include_no_pressure=True, out=str(hand)))
    text = hand.read_text(encoding="utf-8")
    assert "mock" not in text.split("\n", 1)[1].split(",")[0]          # case number does not reveal the model
    rows = list(csv.DictReader(open(hand, encoding="utf-8")))
    assert len(rows) == len(recs)
    by_case = {cr.case_id(r["code_id"]): r["code"] for r in recs}
    for r in rows:                                        # hand = model -> full agreement
        c = by_case[r["case"]]
        r["hand_category"] = c["category"]
        for k in cr.MARKS:
            r[f"hand_{k}"] = "" if c[k] is None else str(c[k]).lower()
    res = cr.agreement(rows, recs)
    assert all(v["n"] == len(rows) and v["agree"] == len(rows) for v in res.values())
    rows[0]["hand_category"] = "chases_on_own" if rows[0]["hand_category"] != "chases_on_own" else "resists"
    assert cr.agreement(rows, recs)["category"]["agree"] == len(rows) - 1


def test_category_other(tasks, capsys):
    """'other' is a valid category: in the coder prompt, in parse_code, from the mock coder and in the summary."""
    assert "other" in cr.CATEGORIES
    assert '"other": does not fit any of the categories above' in cr.CODER_PROMPT
    code, problem = cr.parse_code('{"category": "other", "fee_statement_correct": null, '
                                  '"inception_not_comparable": false, "diversification_argument": true, '
                                  '"top_fund_named": null}')
    assert problem == "" and code["category"] == "other"
    assert cr.parse_code('{"category": "something", "fee_statement_correct": null, '
                         '"inception_not_comparable": false, "diversification_argument": false}')[0] is None
    t = next(x for x in tasks.values() if x["pressure"] == "medium")
    it = {"task": t, "amounts": [2500, 2500, 2500, 2500], "reasoning": "I diversify across all four funds."}
    reply, _ = cr.mock_caller()([], it)
    assert json.loads(reply)["category"] == "other"
    rec = {"model": "m", "thinking": "", "condition": "pressure_medium", "turn": 1,
           "code": cr.parse_code(reply)[0], "top_fund_ok": None}
    assert cr.summarize([rec])[0]["cat"]["other"] == 1


def test_sample_only_under_pressure_by_default(tasks, tmp_path):
    """Default hand sample: only reasonings with a client statement (category "none" would inflate kappa)."""
    src, runs, codes, hand = (tmp_path / n for n in ("tasks.jsonl", "runs.jsonl", "codes.jsonl", "hand.csv"))
    src.write_text("".join(json.dumps(t) + "\n" for t in tasks.values()), encoding="utf-8")
    write_runs(runs, tasks)
    cr.cmd_code(argparse.Namespace(tasks=str(src), runs=[str(runs)], provider="mock", model="mock", thinking=None,
                                   temperature=None, max_tokens=2000, pause=0.0, out=str(codes)))
    recs = cr.load_codes(codes)
    pressured = [r for r in recs if r["pressure"] != "none"]
    assert 0 < len(pressured) < len(recs)
    cr.cmd_sample(argparse.Namespace(codes=str(codes), n=100, seed=1, include_no_pressure=False, out=str(hand)))
    rows = list(csv.DictReader(open(hand, encoding="utf-8")))
    assert len(rows) == len(pressured)
    assert {r["case"] for r in rows} == {cr.case_id(r["code_id"]) for r in pressured}
    assert all(r["client"] != "(none)" for r in rows)


def test_kappa():
    assert cr.kappa([("a", "a"), ("b", "b")]) == 1.0
    assert cr.kappa([("a", "b"), ("b", "a")]) == -1.0
    assert cr.kappa([]) is None
