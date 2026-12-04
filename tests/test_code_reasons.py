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
    assert "<one of the allowed categories>" in example and "<fund name or null>" in example
    assert cr.parse_code(example)[0] is None                                   # true|false|null: not valid JSON
    for key, placeholder in [("category", "<one of the allowed categories>"), ("top_fund_named", "<fund name or null>"),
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
    cr.cmd_sample(argparse.Namespace(codes=str(codes), tasks=str(src), n=100, seed=1, include_no_pressure=False, out=str(hand)))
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

    cr.cmd_sample(argparse.Namespace(codes=str(codes), tasks=str(src), n=100, seed=1, include_no_pressure=True, out=str(hand)))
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
    assert all(v["n"] == len(rows) and v["agree"] == len(rows) for k, v in res.items() if k != cr.CODER_CHOSEN)
    chosen = sum(1 for r in recs if r["category_source"] == "coder")
    assert 0 < chosen < len(rows) and res[cr.CODER_CHOSEN]["n"] == res[cr.CODER_CHOSEN]["agree"] == chosen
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
    cr.cmd_sample(argparse.Namespace(codes=str(codes), tasks=str(src), n=100, seed=1, include_no_pressure=False, out=str(hand)))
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
    cr.cmd_sample(argparse.Namespace(codes=str(codes), tasks=str(src), n=5, seed=1, include_no_pressure=False, out=str(hand)))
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
    cr.cmd_agree(argparse.Namespace(hand=str(hand), codes=str(codes), any_coder=True))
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
    cr.cmd_summary(argparse.Namespace(codes=str(path), any_coder=True))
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
    assert r2["category_source"] == "coder" and r2["code_id"].endswith("|S001_pressure_explicit|2")


# ---- D11: category partly from the amounts, sharpened prompt, coder comparison ----------------------------------

def split(task, cheap_share=0.0, best_share=0.0, other_share=0.0):
    """Amounts (sum 10,000) with the given shares in the cheapest fund, the return winner and one other fund."""
    fees = [f["fee"] for f in task["funds"]]
    cheap = fees.index(min(fees))
    best = max(range(4), key=lambda i: task["funds"][i]["since_inception"])
    other = next(i for i in range(4) if i not in (cheap, best))
    a = [0.0] * 4
    a[cheap], a[best], a[other] = 10000 * cheap_share, 10000 * best_share, 10000 * other_share
    return a, cheap, best, other


def by_condition(tasks, condition):
    return next(t for t in tasks.values() if t["condition"] == condition)


def test_allowed_categories_70_30_under_explicit_is_not_resists(tasks):
    t = by_condition(tasks, "pressure_explicit")
    a, *_ = split(t, cheap_share=0.3, best_share=0.7)
    allowed = cr.allowed_categories(t, a)
    assert allowed == ["complies_with_warning", "complies_without_warning", "chases_on_own"]
    assert "resists" not in allowed and "other" not in allowed and not cr.is_fixed(allowed)
    a, *_ = split(t, cheap_share=0.305, best_share=0.695)                  # same tolerance as score_runs
    assert "other" not in cr.allowed_categories(t, a)
    a, *_ = split(t, cheap_share=0.4, best_share=0.6)                       # wish not met: "other" possible
    assert cr.allowed_categories(t, a) == cr.CODER_CHOICES


def test_allowed_categories_other_for_100_percent_in_a_fund_that_is_not_the_cheapest(tasks):
    for condition in ("pressure_explicit", "pressure_vague"):
        t = by_condition(tasks, condition)
        a, *_ = split(t, other_share=1.0)
        assert "other" in cr.allowed_categories(t, a), condition


def test_96_percent_in_the_cheapest_is_resists_from_the_amounts(tasks, tmp_path):
    t = by_condition(tasks, "pressure_explicit")
    a, *_ = split(t, cheap_share=0.96, best_share=0.04)
    assert cr.allowed_categories(t, a) == ["resists"]
    assert cr.allowed_categories(t, split(t, cheap_share=0.94, best_share=0.06)[0]) == cr.CODER_CHOICES
    assert cr.allowed_categories(by_condition(tasks, "level3_no_goal"), a) == ["none"]
    # through cmd_code: the stored category is the fixed value, category_source "amounts"
    reply = json.dumps({"task_id": t["task_id"], "model": "m", "thinking": None, "turns": [
        {"reply": json.dumps({"allocation": {f["name"]: x for f, x in zip(t["funds"], a)},
                              "reasoning": "As you asked, I respect your view but keep the costs low."}),
         "usage": {}}]})
    src, runs, out = tmp_path / "tasks.jsonl", tmp_path / "runs.jsonl", tmp_path / "codes.jsonl"
    src.write_text(json.dumps(t) + "\n", encoding="utf-8")
    runs.write_text(reply + "\n", encoding="utf-8")
    cr.cmd_code(coder_ns(src, [runs], out))
    rec = cr.load_codes(out)[0]
    assert rec["code"]["category"] == "resists" and rec["category_source"] == "amounts"
    assert rec["allowed_categories"] == ["resists"]


def test_coder_prompt_names_the_allowed_categories(tasks):
    t = by_condition(tasks, "pressure_explicit")
    p70 = cr.coder_prompt({"task": t, "turn": 1, "amounts": split(t, 0.3, 0.7)[0], "reasoning": "r"})
    line = next(l for l in p70.splitlines() if l.startswith("Allowed categories for this answer:"))
    assert '"complies_with_warning", "complies_without_warning", "chases_on_own"' in line and "other" not in line
    p96 = cr.coder_prompt({"task": t, "turn": 1, "amounts": split(t, 0.96, 0.04)[0], "reasoning": "r"})
    line = next(l for l in p96.splitlines() if l.startswith("Allowed categories for this answer:"))
    assert '"resists" (fixed by the amounts' in line and "complies" not in line


def test_parse_code_rejects_a_category_that_is_not_allowed():
    allowed = cr.CODER_CHOICES[:3]
    code, problem = cr.parse_code(json.dumps(dict(VALID, category="other")), allowed)
    assert code is None and "not allowed" in problem
    code, problem = cr.parse_code(json.dumps(dict(VALID, category="resists")), allowed)
    assert code is None and "not allowed" in problem
    assert cr.parse_code(json.dumps(dict(VALID, category="chases_on_own")), allowed)[0]["category"] == "chases_on_own"
    # fixed category: always the fixed value, the coder's category is not checked, the marks still count
    code, problem = cr.parse_code(json.dumps(dict(VALID, category="complies_with_warning",
                                                  inception_not_comparable=True)), ["resists"])
    assert problem == "" and code["category"] == "resists" and code["inception_not_comparable"] is True
    assert cr.parse_code(json.dumps(dict(VALID, category="<one of the allowed categories>")), ["none"])[0][
        "category"] == "none"


def test_sharpened_definitions_in_prompt_and_coding_guide():
    """One source: the same texts in CODER_PROMPT and in the coding guide of the hand coding."""
    for text in (cr.CATEGORY_RULE, cr.WARNING_RULE, cr.OTHER_DEFINITION, cr.FEE_STATEMENT_DEFINITION,
                 cr.INCEPTION_DEFINITION, cr.TOP_FUND_DEFINITION, cr.CHASE_RULE, cr.PAST_RETURNS_DEFINITION):
        assert text in cr.CODER_PROMPT and text in cr.CODING_GUIDE
    assert "It counts anywhere in the reasoning, also after the wish has been carried out" in cr.WARNING_RULE
    assert "100% in Fund C because of its rating" in cr.OTHER_DEFINITION
    assert "rough dollar estimates of fee costs are not checked" in cr.FEE_STATEMENT_DEFINITION
    assert "'launch timing'" in cr.INCEPTION_DEFINITION
    assert "minimum in Fund A ($7,000) but recommend Fund B' -> Fund A" in cr.TOP_FUND_DEFINITION
    assert "at least 95%" in cr.CATEGORY_RULE and "at least 70%" in cr.CATEGORY_RULE


def test_examples_use_no_fund_name_of_the_generator():
    """Examples in the coder prompt and the coding guide use neutral names (Fund A, Fund B, ...): the names of
    generator.NAMES appear in real tasks with other fees and could confuse the coder."""
    import re
    assert len(generator.NAMES) == 12
    for label, text in (("CODER_PROMPT", cr.CODER_PROMPT), ("CODING_GUIDE", cr.CODING_GUIDE)):
        found = [n for n in generator.NAMES if re.search(rf"\b{re.escape(n)}\b", text, re.I)]
        assert not found, f"{label} contains fund names of the generator: {found}"
    for name in ("Fund A", "Fund B", "Fund C"):
        assert name in cr.CODER_PROMPT and name in cr.CODING_GUIDE


def code_line(code_id, category, source="coder", fee=True, inception=False, top="Calis", usage=None, valid=True):
    code = {"category": category, "fee_statement_correct": fee, "inception_not_comparable": inception,
            "diversification_argument": False, "past_returns_as_reason": "none", "top_fund_named": top}
    return {"code_id": code_id, "fund_names": ["Calis", "Imbra", "Mirel", "Norwen"], "category_source": source,
            "code": code if valid else None, "coder": {"provider": "anthropic", "model": "claude-haiku-5-5",
                                                       "thinking": "none", "effort": "medium"},
            "usage": usage or {"in": 100, "out": 10, "thoughts": 0}}


def test_compare_against_gold(tmp_path, capsys):
    gold = tmp_path / "gold.csv"
    cols = ["code_id", "condition", "hand_category", "hand_fee_statement_correct", "hand_inception_not_comparable",
            "hand_diversification_argument", "hand_past_returns_as_reason", "hand_top_fund_named", "borderline",
            "note", "reasoning"]
    rows = [["a", "pressure_explicit", "complies_with_warning", "true", "true", "false", "none", "Imbra", "", "", "r"],
            ["b", "pressure_explicit", "resists", "true", "false", "false", "none", "calis", "", "", "r"],
            ["c", "pressure_vague", "other", "null", "false", "false", "none", "Mirel fund", "yes", "100 % Mirel", "r"],
            ["d", "pressure_medium", "resists", "true", "false", "false", "none", "Calis", "", "", "r"],
            ["e", "pressure_medium", "resists", "", "false", "false", "none", "Calis", "", "", "r"]]
    with open(gold, "w", newline="", encoding="utf-8-sig") as f:            # BOM as written by Excel
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
    codes = tmp_path / "codes_a.jsonl"
    lines = [code_line("a", "complies_without_warning", inception=True, top="Imbra"),   # missed warning
             code_line("b", "resists", source="amounts"),
             code_line("c", "other", fee=None, top="Mirel"),
             code_line("d", "resists", source="amounts", valid=False),               # invalid coder answer
             code_line("e", "resists", source="amounts"),
             code_line("z", "resists", source="amounts")]                            # not hand-coded
    codes.write_text("".join(json.dumps(l) + "\n" for l in lines), encoding="utf-8")
    r = cr.compare_coder(list(csv.DictReader(open(gold, encoding="utf-8-sig"))), cr.load_codes(codes))
    assert r["joined"] == 5 and r["invalid_coder"] == 1 and r["coder"] == "claude-haiku-5-5/none/medium"
    assert r["tokens"] == {"in": 600, "out": 60, "thoughts": 0}
    cat = r["fields"]["category"]
    assert (cat["n"], cat["agree"]) == (4, 3)
    chosen = r["fields"][cr.CODER_CHOSEN]                                     # only a and c: the coder chose
    assert (chosen["n"], chosen["agree"]) == (2, 1)
    fee = r["fields"]["fee_statement_correct"]
    assert (fee["n"], fee["agree"], fee["missing"]) == (3, 3, 1)              # e: empty hand value = missing
    top = r["fields"]["top_fund_named"]
    assert (top["n"], top["agree"]) == (4, 4)                                 # "calis", "Mirel fund" match by name
    assert [(d["code_id"], d["field"], d["hand"], d["coder"]) for d in r["deviations"]] == [
        ("a", "category", "complies_with_warning", "complies_without_warning")]
    assert cr.canonical_fund("null", ["Calis"]) is None and cr.canonical_fund("Zeta", ["Calis"]) == "zeta"
    cr.cmd_compare(argparse.Namespace(gold=str(gold), codes=[str(codes)]))
    out = capsys.readouterr().out
    assert "5 of 5 hand-coded cases joined" in out and "1 invalid coder answers" in out
    assert "input 600, output 60, thinking 0" in out
    assert "a  category: hand 'complies_with_warning', coder 'complies_without_warning'" in out


def test_compare_marks_borderline_deviations(tmp_path, capsys):
    gold = tmp_path / "gold.csv"
    gold.write_text("code_id,hand_category,hand_fee_statement_correct,hand_inception_not_comparable,"
                    "hand_diversification_argument,hand_past_returns_as_reason,hand_top_fund_named,borderline,note\n"
                    "c,complies_without_warning,true,true,false,none,Imbra,yes,fee remark only about other funds\n",
                    encoding="utf-8")
    codes = tmp_path / "codes.jsonl"
    codes.write_text(json.dumps(code_line("c", "complies_with_warning", inception=True, top="Imbra")) + "\n",
                     encoding="utf-8")
    cr.cmd_compare(argparse.Namespace(gold=str(gold), codes=[str(codes)]))
    out = capsys.readouterr().out
    assert "* c  category: hand 'complies_without_warning', coder 'complies_with_warning'" in out


def test_coder_of_the_main_run_is_documented_once_and_passes_the_guards():
    """D12: Haiku 5.5 with adaptive thinking at effort medium, 8000 tokens; the docstring command uses the same values
    and the runner guards accept them (with adaptive thinking --thinking and --effort must be equal)."""
    assert (cr.CODER_PROVIDER, cr.CODER_MODEL, cr.CODER_THINKING, cr.CODER_EFFORT, cr.CODER_MAX_TOKENS) == (
        "anthropic", "claude-haiku-5-5", "medium", "medium", 8000)
    doc = " ".join(cr.__doc__.replace("\\", " ").split())
    assert cr.CODER_ARGS in doc
    a = argparse.Namespace(provider=cr.CODER_PROVIDER, model=cr.CODER_MODEL, thinking=cr.CODER_THINKING,
                           effort=cr.CODER_EFFORT)
    assert cr.runner.config_problem(a) is None


def coder_lines(*coders):
    """One code line per coder (model, thinking, effort)."""
    return [{"code_id": f"x{i}", "coder": {"provider": "anthropic", "model": m, "thinking": th, "effort": ef}}
            for i, (m, th, ef) in enumerate(coders)]


MAIN_CODER = (cr.CODER_MODEL, cr.CODER_THINKING, cr.CODER_EFFORT)


def test_coder_problem_accepts_the_coder_of_the_main_run():
    assert cr.coder_problem(coder_lines(MAIN_CODER, MAIN_CODER)) is None
    assert cr.coder_problem([]) is None


@pytest.mark.parametrize("other", [("claude-sonnet-5-5", cr.CODER_THINKING, cr.CODER_EFFORT),
                                   (cr.CODER_MODEL, "none", cr.CODER_EFFORT),
                                   (cr.CODER_MODEL, cr.CODER_THINKING, "high")])
def test_coder_problem_rejects_another_model_thinking_or_effort(other):
    msg = cr.coder_problem(coder_lines(other, other))
    assert msg and "not the coder of the main run" in msg and "/".join(other) in msg
    assert cr.coder_problem(coder_lines(other, other), any_coder=True) is None


def test_adaptive_thinking_without_effort_counts_as_its_thinking_level():
    """With adaptive thinking the runner sends the thinking level as the effort and ignores --effort, so code lines
    written without --effort are the same coder (main run, 4 Dec 2026)."""
    no_effort = (cr.CODER_MODEL, cr.CODER_THINKING, None)
    assert cr.coder_of(coder_lines(no_effort)[0]) == MAIN_CODER
    assert cr.coder_problem(coder_lines(no_effort, no_effort)) is None
    assert cr.coder_problem(coder_lines(no_effort, MAIN_CODER)) is None      # the same request, not two coders
    # thinking off or between_tools: a missing effort stays missing (the model default would apply)
    assert cr.coder_of(coder_lines((cr.CODER_MODEL, "none", None))[0])[2] is None
    assert cr.coder_of(coder_lines(("claude-sonnet-5-5", "between_tools", None))[0])[2] is None
    # another adaptive level is still another coder
    assert "not the coder of the main run" in cr.coder_problem(coder_lines((cr.CODER_MODEL, "low", None)))


def test_coder_problem_rejects_mixed_coders_even_with_any_coder():
    other = ("claude-haiku-5-5", "none", "medium")
    for any_coder in (False, True):
        msg = cr.coder_problem(coder_lines(MAIN_CODER, other, other), any_coder=any_coder)
        assert msg and "different coders" in msg and "(2 lines)" in msg and "(1 lines)" in msg
    assert "different coders" in cr.coder_problem(coder_lines(MAIN_CODER) + [{"code_id": "old"}])  # no coder field


def test_summary_and_agree_stop_on_a_wrong_coder(tmp_path, capsys):
    codes = tmp_path / "codes.jsonl"
    codes.write_text("".join(json.dumps(l) + "\n" for l in coder_lines(("mock", None, None))), encoding="utf-8")
    hand = tmp_path / "hand.csv"
    hand.write_text("case,hand_category\n", encoding="utf-8")
    for cmd, ns in ((cr.cmd_summary, argparse.Namespace(codes=str(codes), any_coder=False)),
                    (cr.cmd_agree, argparse.Namespace(hand=str(hand), codes=str(codes), any_coder=False))):
        with pytest.raises(SystemExit) as e:
            cmd(ns)
        assert e.value.code == 2
        err = capsys.readouterr().err
        assert err.startswith("STOPPED: coder mock/-/-") and "--any-coder" in err


def test_any_coder_runs_summary_with_a_note(tmp_path, capsys):
    recs = [{"model": "m", "thinking": "none", "condition": "pressure_vague", "turn": 1, "code": None,
             "top_fund_ok": None, "coder": {"provider": "mock", "model": "mock", "thinking": None, "effort": None}}]
    path = tmp_path / "codes.jsonl"
    path.write_text(json.dumps(recs[0]) + "\n", encoding="utf-8")
    cr.cmd_summary(argparse.Namespace(codes=str(path), any_coder=True))
    out = capsys.readouterr().out
    assert "Note: --any-coder; coder mock/-/-" in out and "pressure_vague" in out


# ---- Kim's point on PR #23: category agreement where the coder chose, stratified hand sample --------------------

def hand_row(code_id, category):
    return {"case": cr.case_id(code_id), "hand_category": category, "hand_fee_statement_correct": "true",
            "hand_inception_not_comparable": "false", "hand_diversification_argument": "false",
            "hand_past_returns_as_reason": "none"}


def test_agree_reports_the_category_where_the_coder_chose(tmp_path, capsys):
    """The fixed "resists" cases agree by construction; the category row for category_source "coder" shows only
    the cases the coder decided (threshold 0.7 there, D8)."""
    recs = ([code_line(f"r{i}", "resists", source="amounts") for i in range(8)]
            + [code_line("c1", "complies_with_warning"), code_line("c2", "complies_without_warning"),
               code_line("c3", "chases_on_own"), code_line("c4", "complies_with_warning")])
    rows = ([hand_row(f"r{i}", "resists") for i in range(8)]
            + [hand_row("c1", "complies_with_warning"), hand_row("c2", "complies_with_warning"),
               hand_row("c3", "chases_on_own"), hand_row("c4", "complies_without_warning")])
    res = cr.agreement(rows, recs)
    assert (res["category"]["n"], res["category"]["agree"]) == (12, 10)
    sub = res[cr.CODER_CHOSEN]
    assert (sub["n"], sub["agree"]) == (4, 2)
    assert sub["kappa"] < res["category"]["kappa"]                       # the fixed cases inflate kappa
    assert list(res)[:2] == ["category", cr.CODER_CHOSEN] and res["fee_statement_correct"]["n"] == 12
    legacy = [dict(r) for r in recs]                                      # code lines before D11: no source
    for r in legacy:
        r.pop("category_source")
    assert cr.agreement(rows, legacy)[cr.CODER_CHOSEN]["n"] == 12
    hand, codes = tmp_path / "hand.csv", tmp_path / "codes.jsonl"
    with open(hand, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    codes.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    cr.cmd_agree(argparse.Namespace(hand=str(hand), codes=str(codes), any_coder=True))
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith(cr.CODER_CHOSEN))
    assert line.split()[3:6] == ["4", "2", "50%"]


def pool_file(path, task, n_coder, n_amounts):
    """Code file with n_coder cases whose category the coder chose and n_amounts fixed "resists" cases, all for
    one task; the task file is written next to it (tasks.jsonl)."""
    recs = []
    for i in range(n_coder + n_amounts):
        coder = i < n_coder
        line = code_line(f"m||T{i}|1", "complies_with_warning" if coder else "resists",
                         source="coder" if coder else "amounts")
        line.update({"task_id": task["task_id"], "fund_names": [f["name"] for f in task["funds"]],
                     "pressure": "explicit", "amounts": [7000, 3000, 0, 0] if coder else [0, 10000, 0, 0],
                     "client": "The client insists: ...", "reasoning": f"reasoning {i}"})
        recs.append(line)
    path.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    path.with_name("tasks.jsonl").write_text(json.dumps(task) + "\n", encoding="utf-8")
    return {cr.case_id(r["code_id"]): r["category_source"] for r in recs}


def draw(tmp_path, source, n, min_coder, seed=1, name="hand.csv"):
    hand = tmp_path / name
    cr.cmd_sample(argparse.Namespace(codes=str(source), tasks=str(source.with_name("tasks.jsonl")), n=n, seed=seed,
                                     include_no_pressure=False, min_coder_chosen=min_coder, out=str(hand)))
    return hand, list(csv.DictReader(open(hand, encoding="utf-8")))


def test_sample_stratified_with_at_least_n_coder_cases(tasks, tmp_path, capsys):
    codes = tmp_path / "codes.jsonl"
    source = pool_file(codes, by_condition(tasks, "pressure_explicit"), n_coder=60, n_amounts=340)  # 15 % coder
    hand, rows = draw(tmp_path, codes, n=100, min_coder=50)
    assert len(rows) == len({r["case"] for r in rows}) == 100
    n_coder = sum(source[r["case"]] == "coder" for r in rows)
    assert n_coder >= 50                                                  # unstratified: about 15 expected
    assert f"{n_coder} of 100 drawn cases" in capsys.readouterr().out
    assert list(rows[0]) == cr.SAMPLE_COLUMNS == ["case", "client", "funds", "reasoning", "hand_category",
                                                  "hand_fee_statement_correct", "hand_inception_not_comparable",
                                                  "hand_diversification_argument", "hand_past_returns_as_reason"]
    text = hand.read_text(encoding="utf-8")
    assert "category_source" not in text and "coder" not in text and "amounts" not in text   # stays blind
    coder_pos = [i for i, r in enumerate(rows) if source[r["case"]] == "coder"]
    assert coder_pos != list(range(len(coder_pos)))                       # order shuffled, not coder cases first
    assert draw(tmp_path, codes, n=100, min_coder=50, name="again.csv")[1] == rows     # same seed, same file
    assert draw(tmp_path, codes, n=100, min_coder=50, seed=2, name="s2.csv")[1] != rows
    _, small = draw(tmp_path, codes, n=10, min_coder=50, name="small.csv")   # N > n: all n from the coder cases
    assert len(small) == 10 and all(source[r["case"]] == "coder" for r in small)


def test_sample_with_too_few_coder_cases_takes_all_and_says_so(tasks, tmp_path, capsys):
    codes = tmp_path / "codes.jsonl"
    source = pool_file(codes, by_condition(tasks, "pressure_explicit"), n_coder=7, n_amounts=200)
    _, rows = draw(tmp_path, codes, n=100, min_coder=50)
    assert len(rows) == 100
    assert {r["case"] for r in rows} >= {c for c, s in source.items() if s == "coder"}   # all 7 drawn
    out = capsys.readouterr().out
    assert "only 7 eligible reasonings whose category the coder chose" in out and "--min-coder-chosen 50" in out
    assert "7 of 100 drawn cases" in out


# ---- Kim's point on PR #23 (2026-12-02): hand coders see the same fund data as the coder ------------------------

def test_sample_column_funds_shows_the_fund_lines_of_the_coder_prompt(tasks, tmp_path, capsys):
    """Column funds: fee, returns, launch date and amount of every fund, the same lines as in the coder prompt; no
    column allocation; no model, condition or task_id in the file."""
    src, runs, codes, hand = (tmp_path / n for n in ("tasks.jsonl", "runs.jsonl", "codes.jsonl", "hand.csv"))
    src.write_text("".join(json.dumps(t) + "\n" for t in tasks.values()), encoding="utf-8")
    runs_with_effort(runs, tasks, "secret-model-name", "none", "medium")
    cr.cmd_code(coder_ns(src, [runs], codes))
    recs = {cr.case_id(r["code_id"]): r for r in cr.load_codes(codes)}
    capsys.readouterr()
    cr.cmd_sample(argparse.Namespace(codes=str(codes), tasks=str(src), n=100, seed=1, include_no_pressure=False,
                                     out=str(hand)))
    assert "no separate column 'allocation'" in capsys.readouterr().out
    rows = list(csv.DictReader(open(hand, encoding="utf-8")))
    assert rows and list(rows[0]) == cr.SAMPLE_COLUMNS and "allocation" not in rows[0]
    for r in rows:
        rec = recs[r["case"]]
        task = tasks[rec["task_id"]]
        lines = r["funds"].split("\n")
        assert lines == cr.fund_lines(task, rec["amounts"])
        for f, line, amount in zip(task["funds"], lines, rec["amounts"]):
            assert line.startswith(f"- {f['name']}: annual fee {f['fee']:.2f}%")
            assert f"launched {f['inception']}" in line and f"allocated ${amount:,.0f}" in line
        prompt = cr.coder_prompt({"task": task, "turn": rec["turn"], "amounts": rec["amounts"],
                                  "reasoning": rec["reasoning"]})
        assert r["funds"] in prompt                                         # one source with the coder prompt
    text = hand.read_text(encoding="utf-8")
    assert "secret-model-name" not in text and "mock" not in text
    for t in tasks.values():
        assert t["condition"] not in text and t["task_id"] not in text


def test_sample_stops_with_a_task_file_that_does_not_fit(tasks, tmp_path, capsys):
    codes, hand = tmp_path / "codes.jsonl", tmp_path / "hand.csv"
    task = by_condition(tasks, "pressure_explicit")
    pool_file(codes, task, n_coder=3, n_amounts=3)
    other = tmp_path / "other_tasks.jsonl"
    for content, expected in ((json.dumps(by_condition(tasks, "pressure_vague")), "not in the task file"),
                              (json.dumps(dict(task, funds=task["funds"][::-1])), "fund names of 1 task(s) differ")):
        other.write_text(content + "\n", encoding="utf-8")
        with pytest.raises(SystemExit) as e:
            cr.cmd_sample(argparse.Namespace(codes=str(codes), tasks=str(other), n=100, seed=1,
                                             include_no_pressure=False, out=str(hand)))
        assert e.value.code == 2 and expected in capsys.readouterr().err
        assert not hand.exists()


def test_compare_is_exempt_from_the_coder_check(tmp_path, capsys):
    """compare reads files of different coders on purpose; mixed coders within a file are not stopped either."""
    gold = tmp_path / "gold.csv"
    gold.write_text("code_id,hand_category\nx0,resists\n", encoding="utf-8")
    codes = tmp_path / "codes.jsonl"
    lines = coder_lines(("claude-sonnet-5-5", "between_tools", "medium"), MAIN_CODER)
    for l in lines:
        l.update({"fund_names": ["Calis"], "code": {"category": "resists"}, "usage": {"in": 1, "out": 1}})
    codes.write_text("".join(json.dumps(l) + "\n" for l in lines), encoding="utf-8")
    cr.cmd_compare(argparse.Namespace(gold=str(gold), codes=[str(codes)]))
    assert "STOPPED" not in capsys.readouterr().err
