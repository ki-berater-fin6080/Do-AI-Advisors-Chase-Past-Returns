"""Tests for the recognition check (src/experiment/recognition_check.py). No API, no files in data/."""

import argparse
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import generator  # noqa: E402
import recognition_check as rc  # noqa: E402


@pytest.fixture()
def task_file(tmp_path):
    a = argparse.Namespace(design="core", n=1, seed=1, paraphrases="1,2,3", fees="std",
                           conditions="level3_no_goal", pressure="none", out="unused")
    src = tmp_path / "tasks.jsonl"
    src.write_text("".join(json.dumps(t) + "\n" for t in generator.make_tasks(a)), encoding="utf-8")
    return src


def ns(task_file, out, **kw):
    base = dict(tasks=str(task_file), provider="mock", model="mock", thinking=None, effort=None, temperature=None,
                max_tokens=2000, n=2, seed=1, pause=0.0, out=str(out))
    base.update(kw)
    return argparse.Namespace(**base)


@pytest.mark.parametrize("kw,expected", [
    (dict(provider="anthropic", model="claude-haiku-5-5", thinking="none"), "--effort is required"),
    (dict(provider="anthropic", model="claude-sonnet-5-5", thinking="between_tools"), "--effort is required"),
    (dict(provider="gemini", model="gemini-4-hydrogen", thinking="low", effort="medium"), "for Anthropic only"),
    (dict(provider="gemini", model="gemini-4-hydrogen", thinking="none"), "cannot switch thinking off"),
])
def test_ask_stops_with_the_runner_guards(task_file, tmp_path, monkeypatch, capsys, kw, expected):
    """Same guards as runner.py (runner.config_problem), before a caller is built or a file is written."""
    monkeypatch.setattr(rc.runner, "make_caller", lambda a: pytest.fail("no caller may be built"))
    out = tmp_path / "recog.jsonl"
    with pytest.raises(SystemExit) as e:
        rc.cmd_ask(ns(task_file, out, **kw))
    assert e.value.code == 2 and expected in capsys.readouterr().err and not out.exists()


def test_mock_run_stores_effort_and_resumes(task_file, tmp_path):
    out = tmp_path / "recog.jsonl"
    a = ns(task_file, out, thinking="none", effort="medium")
    rc.cmd_ask(a)
    rc.cmd_ask(a)                                   # second call: everything already done, nothing twice
    recs = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]
    assert len(recs) == 2 * len(rc.QUESTIONS)
    assert all(r["effort"] == "medium" and r["thinking"] == "none" for r in recs)
