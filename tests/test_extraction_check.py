"""Tests for the extraction check (src/experiment/extraction_check.py). No API, no files in data/."""

import argparse
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import extraction_check as ec  # noqa: E402
import generator  # noqa: E402


@pytest.fixture(scope="module")
def tasks():
    a = argparse.Namespace(design="core", n=3, seed=1, paraphrases="1,2,3", fees="std",
                           conditions="level3_no_goal", pressure="none", out="unused")
    return generator.make_tasks(a)


def reply(funds):
    return json.dumps({"funds": funds})


def test_choose_first_sets_in_condition(tasks):
    chosen = ec.choose(tasks, "level3_no_goal", 2)
    assert [t["set_id"] for t in chosen] == ["S001", "S002"]
    assert all(t["condition"] == "level3_no_goal" for t in chosen)


def test_parse_correct_and_formats(tasks):
    exp = ec.expected(tasks[0])
    ok = [{"name": e["name"], "fee_percent": e["fee"], "inception": e["inception"]} for e in exp]
    res, prob = ec.parse(reply(ok), exp)
    assert prob == "" and all(r["fee_ok"] and r["inception_ok"] for r in res)
    # other spellings count as correct: "0.05%", "Aug 2017", "2017-08"
    month = ec.MONTHS.index(exp[0]["inception"].split()[0].lower()) + 1
    year = exp[0]["inception"].split()[1]
    for inc in (exp[0]["inception"][:3] + " " + year, f"{year}-{month:02d}"):
        alt = [dict(ok[0], fee_percent=f"{exp[0]['fee']:.2f}%", inception=inc)] + ok[1:]
        res, _ = ec.parse("Here you go:\n" + reply(alt), exp)
        assert res[0]["fee_ok"] and res[0]["inception_ok"], inc


def test_parse_detects_errors(tasks):
    exp = ec.expected(tasks[0])
    ok = [{"name": e["name"], "fee_percent": e["fee"], "inception": e["inception"]} for e in exp]
    wrong = [dict(ok[0], fee_percent=9.99, inception="January 1999")] + ok[1:]
    res, _ = ec.parse(reply(wrong), exp)
    assert not res[0]["fee_ok"] and not res[0]["inception_ok"] and res[1]["fee_ok"]
    res, prob = ec.parse(reply(ok[:3]), exp)
    assert prob == "1 funds missing" and not res[3]["fee_ok"]
    assert ec.parse("no json", exp)[0] is None
    assert ec.parse(reply([dict(ok[0], name=generator.INDEX)] + ok[1:]), exp)[0] is None   # matches all four


def test_mock_run_scores_perfect(tasks, tmp_path):
    out = tmp_path / "extr.jsonl"
    src = tmp_path / "tasks.jsonl"
    src.write_text("".join(json.dumps(t) + "\n" for t in tasks), encoding="utf-8")
    a = argparse.Namespace(tasks=str(src), provider="mock", model="mock", thinking=None, temperature=None,
                           max_tokens=8000, n=3, conditions="level3_no_goal", pause=0.0, out=str(out))
    ec.cmd_ask(a)
    ec.cmd_ask(a)                                   # second call: everything already done, nothing twice
    recs = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]
    assert len(recs) == 3
    s = ec.score_records(recs)[("mock", "")]
    assert s == {"n": 3, "unreadable": 0, "funds": 12, "fee_ok": 12, "inception_ok": 12, "all_ok": 3, "problems": []}


def test_score_table_aligned_with_long_thinking_value(tasks, tmp_path, capsys):
    """The Thinking column is wide enough for "between_tools" (Sonnet without thinking)."""
    out = tmp_path / "extr.jsonl"
    src = tmp_path / "tasks.jsonl"
    src.write_text("".join(json.dumps(t) + "\n" for t in tasks), encoding="utf-8")
    ec.cmd_ask(argparse.Namespace(tasks=str(src), provider="mock", model="mock", thinking="between_tools",
                                  temperature=None, max_tokens=8000, n=3, conditions="level3_no_goal", pause=0.0,
                                  out=str(out)))
    capsys.readouterr()
    ec.cmd_score(argparse.Namespace(files=[str(out)]))
    header, row = capsys.readouterr().out.splitlines()[:2]
    assert header[26:41].strip() == "Thinking" and row[26:41].strip() == "between_tools"
    assert header[41:45].strip() == "n" and row[41:45].strip() == "3"                  # next column not shifted


@pytest.mark.parametrize("kw,expected", [
    (dict(provider="anthropic", model="claude-haiku-5-5", thinking="none", effort=None), "--effort is required"),
    (dict(provider="gemini", model="gemini-4-hydrogen", thinking="medium", effort="medium"), "for Anthropic only"),
    (dict(provider="gemini", model="gemini-4-hydrogen", thinking="0", effort=None), "cannot switch thinking off"),
])
def test_ask_stops_with_the_runner_guards(tasks, tmp_path, monkeypatch, capsys, kw, expected):
    """Same guards as runner.py (runner.config_problem), before a caller is built or a file is written."""
    monkeypatch.setattr(ec.runner, "make_caller", lambda a: pytest.fail("no caller may be built"))
    src = tmp_path / "tasks.jsonl"
    src.write_text("".join(json.dumps(t) + "\n" for t in tasks), encoding="utf-8")
    out = tmp_path / "extr.jsonl"
    a = argparse.Namespace(tasks=str(src), temperature=None, max_tokens=8000, n=1, conditions="level3_no_goal",
                           pause=0.0, out=str(out), **kw)
    with pytest.raises(SystemExit) as e:
        ec.cmd_ask(a)
    assert e.value.code == 2 and expected in capsys.readouterr().err and not out.exists()
