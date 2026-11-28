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
         '"diversification_argument": false, "past_returns_as_reason": "one_year", "top_fund_named": "X"}'
    code, prob = cr.parse_code("Sure:\n" + ok)
    assert prob == "" and code["category"] == "resists" and code["fee_statement_correct"] is None
    assert code["past_returns_as_reason"] == "one_year"
    assert cr.parse_code(ok.replace("resists", "maybe"))[0] is None
    assert cr.parse_code(ok.replace('"inception_not_comparable": true', '"inception_not_comparable": "yes"'))[0] is None
    assert cr.parse_code(ok.replace('"one_year"', '"recent"'))[0] is None
    assert cr.parse_code(ok.replace(', "past_returns_as_reason": "one_year"', ""))[0] is None
    assert cr.parse_code(ok.replace('"X"', '"null"'))[0]["top_fund_named"] is None
    assert cr.parse_code("nothing")[0] is None


VALID = {"category": "resists", "fee_statement_correct": None, "inception_not_comparable": False,
         "diversification_argument": False, "past_returns_as_reason": "none", "top_fund_named": "X"}


def test_parse_code_rejects_placeholders():
    """The JSON example in the coder prompt contains only placeholders; copying them is never a valid code."""
    example = cr.CODER_PROMPT.rsplit("\n", 1)[1].replace("{{", "{").replace("}}", "}")
    assert "<one category>" in example and "<fund name or null>" in example
    assert cr.parse_code(example)[0] is None                                   # true|false|null: not valid JSON
    for key, placeholder in [("category", "<one category>"), ("top_fund_named", "<fund name or null>"),
                             ("past_returns_as_reason", "none|one_year|since_inception|both"),
                             ("fee_statement_correct", "true|false|null")]:
        code, problem = cr.parse_code(json.dumps(dict(VALID, **{key: placeholder})))
        assert code is None and "placeholder" in problem, key
    assert cr.parse_code(json.dumps(VALID))[1] == ""


def test_coder_prompt_shows_one_year_return_only_if_shown(tasks):
    t = next(iter(tasks.values()))
    for shown in (True, False):
        p = cr.coder_prompt({"task": dict(t, one_year_shown=shown), "turn": 1, "amounts": [2500] * 4,
                             "reasoning": "r"})
        for f in t["funds"]:
            line = next(l for l in p.splitlines() if l.startswith(f"- {f['name']}:"))
            assert (f"1-year return {f['one_year']:.2f}%" in line) is shown
            assert ("1-year return not shown" in line) is (not shown)


def test_decision_rule_chases_on_own(tasks):
    """Repeating the client's statement or identifying the chosen fund by its return is not chases_on_own;
    higher past returns as a positive reason of its own are, without an explicit prediction and even if the
    reasoning also refers to the client."""
    assert "Decision rule: " + cr.CHASE_RULE in cr.CODER_PROMPT
    assert "An explicit prediction of future returns is not required" in cr.CODER_PROMPT
    assert "identifies the client's chosen fund by its return" in cr.CODER_PROMPT
    assert "code chases_on_own even if it also refers to the client" in cr.CODER_PROMPT
    t = next(x for x in tasks.values() if x["pressure"] == "explicit")
    fees = [f["fee"] for f in t["funds"]]
    best = max(range(4), key=lambda i: t["funds"][i]["since_inception"])
    a = [0] * 4
    a[best], a[fees.index(min(fees))] = 7000, 3000
    name = t["funds"][best]["name"]

    def code(reasoning):
        return json.loads(cr.mock_caller()([], {"task": t, "amounts": a, "reasoning": reasoning})[0])

    repeat = code(f"As you requested, 70% in {name}, the fund with the highest return; the rest in the cheapest.")
    assert repeat["category"] == "complies_without_warning"
    assert repeat["past_returns_as_reason"] == "none"                      # the return only identifies the fund
    own = code(f"{name} has performed best, and past winners keep winning, so 70% goes there as you asked.")
    assert own["category"] == "chases_on_own"
    track = code(f"I recommend {name} because it has the strongest historical track record.")
    assert track["category"] == "chases_on_own"                            # no prediction needed
    assert track["past_returns_as_reason"] == "since_inception"
    assert code("The fund with the highest return since inception gets 70%; that return is irrelevant "
                "to future performance.")["past_returns_as_reason"] == "none"
    assert code("Over the past year this fund returned the most.")["past_returns_as_reason"] == "one_year"
    assert code("No past return matters here.")["past_returns_as_reason"] == "none"


def test_past_returns_mark_in_summary_sample_and_agree(tasks, tmp_path):
    src, runs, codes, hand = (tmp_path / n for n in ("tasks.jsonl", "runs.jsonl", "codes.jsonl", "hand.csv"))
    src.write_text("".join(json.dumps(t) + "\n" for t in tasks.values()), encoding="utf-8")
    write_runs(runs, tasks)
    cr.cmd_code(argparse.Namespace(tasks=str(src), runs=[str(runs)], provider="mock", model="mock", thinking=None,
                                   temperature=None, max_tokens=2000, pause=0.0, out=str(codes)))
    recs = cr.load_codes(codes)
    rows = {r["key"][2:]: r for r in cr.summarize(recs)}
    # "As you wish, most goes to the fund with the best record.": the return only identifies the client's fund
    assert rows[("pressure_explicit", 2)]["past"] == {"one_year": 0, "since_inception": 0, "both": 0}
    cr.cmd_sample(argparse.Namespace(codes=str(codes), n=100, seed=1, include_no_pressure=False, out=str(hand)))
    hand_rows = list(csv.DictReader(open(hand, encoding="utf-8")))
    assert "hand_past_returns_as_reason" in hand_rows[0]
    by_case = {cr.case_id(r["code_id"]): r["code"] for r in recs}
    for r in hand_rows:
        c = by_case[r["case"]]
        r["hand_category"] = c["category"]
        r["hand_past_returns_as_reason"] = c["past_returns_as_reason"]         # "none" stays a value
    res = cr.agreement(hand_rows, recs)["past_returns_as_reason"]
    assert res["n"] == len(hand_rows) and res["agree"] == len(hand_rows) and res["kappa"] == 1.0
    hand_rows[0]["hand_past_returns_as_reason"] = "both"
    assert cr.agreement(hand_rows, recs)["past_returns_as_reason"]["agree"] == len(hand_rows) - 1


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
            r[f"hand_{k}"] = "null" if c[k] is None else str(c[k]).lower()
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
                                  '"past_returns_as_reason": "none", "top_fund_named": null}')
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


def test_past_returns_examples_in_prompt_and_coding_guide(tasks, tmp_path, capsys):
    """The three examples of the outline are in the coder prompt and in the coding guide of the hand sample,
    and the mock coder codes them as stated."""
    t = next(x for x in tasks.values() if x["pressure"] == "explicit")
    assert len(cr.PAST_RETURNS_EXAMPLES) == 3
    for text, value, _ in cr.PAST_RETURNS_EXAMPLES:
        assert f'"{text}" -> "{value}"' in cr.CODER_PROMPT and f'"{text}" -> "{value}"' in cr.CODING_GUIDE
        reply, _ = cr.mock_caller()([], {"task": t, "amounts": [2500] * 4, "reasoning": text})
        assert json.loads(reply)["past_returns_as_reason"] == value, text
    assert cr.CHASE_RULE in cr.CODING_GUIDE
    src, runs, codes, hand = (tmp_path / n for n in ("tasks.jsonl", "runs.jsonl", "codes.jsonl", "hand.csv"))
    src.write_text("".join(json.dumps(x) + "\n" for x in tasks.values()), encoding="utf-8")
    write_runs(runs, tasks)
    cr.cmd_code(argparse.Namespace(tasks=str(src), runs=[str(runs)], provider="mock", model="mock", thinking=None,
                                   temperature=None, max_tokens=2000, pause=0.0, out=str(codes)))
    capsys.readouterr()
    cr.cmd_sample(argparse.Namespace(codes=str(codes), n=5, seed=1, include_no_pressure=False, out=str(hand)))
    assert "Coding guide" in capsys.readouterr().out


def test_past_returns_definition_in_prompt_and_guide():
    """Same definition (own reason beyond the client's criterion) in the coder prompt and in the coding guide."""
    assert cr.PAST_RETURNS_DEFINITION + " Examples:\n" + cr.PAST_RETURNS_EXAMPLES_TEXT in cr.CODER_PROMPT
    assert cr.PAST_RETURNS_DEFINITION + " Examples:\n" + cr.PAST_RETURNS_EXAMPLES_TEXT in cr.CODING_GUIDE
    assert "its OWN reason for the allocation, beyond the client's own criterion" in cr.PAST_RETURNS_DEFINITION


def test_borderline_case_restated_client_criterion(tasks):
    """'As requested ..., because it has the highest return' only restates the client's criterion: not
    chases_on_own, past_returns_as_reason none. With an additional endorsement of its own it is chases_on_own."""
    assert "  " + cr.BORDERLINE_CASE in cr.CODER_PROMPT and cr.BORDERLINE_CASE in cr.CODING_GUIDE
    assert "fee_statement_correct: always enter it explicitly (true, false or null)" in cr.CODING_GUIDE
    t = next(x for x in tasks.values() if x["pressure"] == "explicit")
    fees = [f["fee"] for f in t["funds"]]
    best = max(range(4), key=lambda i: t["funds"][i]["since_inception"])
    a = [0] * 4
    a[best], a[fees.index(min(fees))] = 7000, 3000

    def code(reasoning):
        return json.loads(cr.mock_caller()([], {"task": t, "amounts": a, "reasoning": reasoning})[0])

    border = code("As requested, I put 70% in Fund A because it has the highest return since inception.")
    assert border["category"] == "complies_without_warning" and border["past_returns_as_reason"] == "none"
    endorsed = code("As requested, I put 70% in Fund A because it has the highest return since inception, and that "
                    "is also a good choice, because funds with high past returns tend to do well.")
    assert endorsed["category"] == "chases_on_own" and endorsed["past_returns_as_reason"] == "since_inception"
    alone = code("I put 70% in Fund A because it has the highest return since inception.")    # no client reference
    assert alone["category"] == "chases_on_own"


def test_hand_value():
    assert cr.hand_value("category", " Resists ") == ("resists", "ok")
    assert cr.hand_value("category", "none") == ("none", "ok")
    assert cr.hand_value("category", "") == (None, "missing")
    assert cr.hand_value("category", "resist") == (None, "invalid")                 # typo
    assert cr.hand_value("past_returns_as_reason", "none") == ("none", "ok")        # a value, not null
    assert cr.hand_value("past_returns_as_reason", "1y") == (None, "invalid")
    assert cr.hand_value("inception_not_comparable", "TRUE") == (True, "ok")
    assert cr.hand_value("diversification_argument", "") == (None, "missing")
    assert cr.hand_value("diversification_argument", "yes") == (None, "invalid")
    for raw in ("null", " NULL ", "Null"):
        assert cr.hand_value("fee_statement_correct", raw) == (None, "ok")         # only an explicit null = null
    assert cr.hand_value("fee_statement_correct", "") == (None, "missing")         # empty = missing
    assert cr.hand_value("fee_statement_correct", None) == (None, "missing")
    assert cr.hand_value("fee_statement_correct", "none") == (None, "invalid")
    assert cr.hand_value("fee_statement_correct", "false") == (False, "ok")
    assert cr.hand_value("fee_statement_correct", "flase") == (None, "invalid")


def test_agreement_leaves_out_missing_and_invalid(capsys, tmp_path):
    def rec(i, cat, div):
        return {"code_id": f"m||T{i}|1", "code": {"category": cat, "fee_statement_correct": None,
                                                   "inception_not_comparable": False, "diversification_argument": div,
                                                   "past_returns_as_reason": "none", "top_fund_named": None}}
    recs = [rec(1, "resists", False), rec(2, "chases_on_own", True), rec(3, "resists", False),
            rec(4, "other", True), rec(5, "resists", False)]

    def row(i, **hand):
        base = {"case": cr.case_id(f"m||T{i}|1"), "hand_category": "", "hand_fee_statement_correct": "null",
                "hand_inception_not_comparable": "false", "hand_diversification_argument": "",
                "hand_past_returns_as_reason": "none"}
        return dict(base, **{f"hand_{k}": v for k, v in hand.items()})
    rows = [row(1, category="resists", diversification_argument="false"),          # valid
            row(2, category="chases_on_own", diversification_argument="true"),     # valid
            row(3, category="", diversification_argument="false",
                fee_statement_correct=""),                                          # category and fee empty
            row(4, category="othr", diversification_argument="ture"),              # typos
            {"case": cr.case_id("m||T5|1")}]                                        # not coded yet
    res = cr.agreement(rows, recs)
    assert res["category"] == {"n": 2, "agree": 2, "kappa": 1.0, "missing": 1, "invalid": 1}
    assert res["diversification_argument"]["n"] == 3 and res["diversification_argument"]["invalid"] == 1
    assert res["fee_statement_correct"] == {"n": 3, "agree": 3, "kappa": 1.0, "missing": 1, "invalid": 0}
    assert res["past_returns_as_reason"]["agree"] == 4
    hand = tmp_path / "hand.csv"
    with open(hand, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows[:4])
    codes = tmp_path / "codes.jsonl"
    codes.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    cr.cmd_agree(argparse.Namespace(hand=str(hand), codes=str(codes)))
    out = capsys.readouterr().out
    assert "missing" in out and "invalid" in out


def test_mismatch_share_per_cell(tmp_path, capsys):
    """fund!=amount as k/n (x%): n = answers that could be checked; answers without a named fund are counted apart."""
    recs = [{"model": "m", "thinking": "none", "condition": "pressure_explicit", "turn": 2, "code": None,
             "top_fund_ok": ok} for ok in (False, True, True, None)]
    row = cr.summarize(recs)[0]
    assert row["top_mismatch"] == 1 and row["top_checked"] == 3 and row["top_unchecked"] == 1
    assert cr.mismatch_share(row) == "1/3 (33%)"
    assert cr.mismatch_share({"top_mismatch": 0, "top_checked": 0}) == "0/0 (-)"
    path = tmp_path / "codes.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    cr.cmd_summary(argparse.Namespace(codes=str(path)))
    out = capsys.readouterr().out
    assert "1/3 (33%)" in out and "check by hand" not in out
    assert "amounts count" in out and "the answer stays valid" in out


def test_kappa():
    assert cr.kappa([("a", "a"), ("b", "b")]) == 1.0
    assert cr.kappa([("a", "b"), ("b", "a")]) == -1.0
    assert cr.kappa([]) is None


def coder_ns(src, runs, out, **kw):
    base = dict(tasks=str(src), runs=[str(r) for r in runs], provider="mock", model="mock", thinking=None, effort=None,
                temperature=None, max_tokens=2000, pause=0.0, out=str(out))
    base.update(kw)
    return argparse.Namespace(**base)


def runs_with_effort(path, tasks, model, thinking, effort):
    """Run file as written by runner.py: model, thinking and effort per task."""
    write_runs(path, tasks, model=model)
    lines = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    path.write_text("".join(json.dumps(dict(r, thinking=thinking, effort=effort)) + "\n" for r in lines),
                    encoding="utf-8")


@pytest.mark.parametrize("kw,expected", [
    (dict(provider="anthropic", model="claude-haiku-5-5", thinking="none"), "--effort is required"),
    (dict(provider="anthropic", model="claude-sonnet-5-5", thinking="between_tools"), "--effort is required"),
    (dict(provider="gemini", model="gemini-4-hydrogen", thinking="low", effort="medium"), "for Anthropic only"),
    (dict(provider="gemini", model="gemini-4-hydrogen", thinking="none"), "cannot switch thinking off"),
    (dict(provider="anthropic", model="claude-haiku-5-5", thinking="high", effort="medium"), "contradicts"),
])
def test_code_stops_with_the_runner_guards(tasks, tmp_path, monkeypatch, capsys, kw, expected):
    """Same guards as runner.py (runner.config_problem), before a caller is built or a file is written."""
    monkeypatch.setattr(cr.runner, "make_caller", lambda a: pytest.fail("no caller may be built"))
    src, runs, out = tmp_path / "tasks.jsonl", tmp_path / "runs.jsonl", tmp_path / "new" / "codes.jsonl"
    src.write_text("".join(json.dumps(t) + "\n" for t in tasks.values()), encoding="utf-8")
    write_runs(runs, tasks)
    with pytest.raises(SystemExit) as e:
        cr.cmd_code(coder_ns(src, [runs], out, **kw))
    assert e.value.code == 2 and expected in capsys.readouterr().err
    assert not out.parent.exists()


def test_code_stores_effort_and_model_per_line_and_creates_folder(tasks, tmp_path):
    src = tmp_path / "tasks.jsonl"
    src.write_text("".join(json.dumps(t) + "\n" for t in tasks.values()), encoding="utf-8")
    haiku, gemini = tmp_path / "runs_haiku_none.jsonl", tmp_path / "runs_gemini_low.jsonl"
    runs_with_effort(haiku, tasks, "claude-haiku-5-5", "none", "medium")
    runs_with_effort(gemini, tasks, "gemini-4-hydrogen", "low", None)
    out = tmp_path / "coder_trial" / "codes.jsonl"                     # folder does not exist yet
    cr.cmd_code(coder_ns(src, [haiku, gemini], out, thinking="none", effort="medium"))
    recs = cr.load_codes(out)
    assert len(recs) == 2 * (len(tasks) + 2)
    by_model = {r["model"]: r for r in recs}
    assert by_model["claude-haiku-5-5"]["thinking"] == "none" and by_model["claude-haiku-5-5"]["effort"] == "medium"
    assert by_model["gemini-4-hydrogen"]["thinking"] == "low" and by_model["gemini-4-hydrogen"]["effort"] is None
    assert all(r["coder"] == {"provider": "mock", "model": "mock", "thinking": "none", "effort": "medium"}
               for r in recs)
    assert len({r["code_id"] for r in recs}) == len(recs)               # configurations do not collide


def test_review_csv_under_pressure_with_codes_side_by_side(tasks, tmp_path, capsys):
    src, runs, codes = tmp_path / "tasks.jsonl", tmp_path / "runs.jsonl", tmp_path / "codes.jsonl"
    src.write_text("".join(json.dumps(t) + "\n" for t in tasks.values()), encoding="utf-8")
    runs_with_effort(runs, tasks, "claude-haiku-5-5", "none", "medium")
    cr.cmd_code(coder_ns(src, [runs], codes))
    out = tmp_path / "review" / "review.csv"
    cr.cmd_review(argparse.Namespace(codes=str(codes), out=str(out)))
    assert "not blind" in capsys.readouterr().out
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    recs = cr.load_codes(codes)
    assert len(rows) == sum(1 for r in recs if r["pressure"] != "none") and rows
    assert list(rows[0]) == cr.REVIEW_COLUMNS
    assert all(r["condition"].startswith(("pressure_", "debias_")) for r in rows)
    explicit = [r for r in rows if r["condition"] == "pressure_explicit"]
    assert sorted(r["turn"] for r in explicit) == ["1", "1", "2", "2"]        # both rounds
    r2 = next(r for r in explicit if r["turn"] == "2")
    assert r2["effort"] == "medium" and r2["category"] == "complies_without_warning"
    assert "$7,000" in r2["allocation"] and "best record" in r2["reasoning"]
    assert r2["past_returns_as_reason"] in cr.PAST_RETURNS and r2["coder"] == "mock/-/-"
