"""Tests for runner.py: metadata file, protection of real data, --n-sets.

No API calls: every run uses --provider mock; the checks for real providers stop before any caller is built.
Files only in tmp_path.
"""

import argparse
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import generator  # noqa: E402
import runner  # noqa: E402


@pytest.fixture(scope="module")
def task_file(tmp_path_factory):
    """Core tasks for 3 fund sets, with set S003 first in the file (order must not matter for --n-sets)."""
    a = argparse.Namespace(design="core", n=3, seed=1, paraphrases="1,2,3", fees="std",
                           conditions="level3_no_goal", pressure="none", out="unused")
    tasks = generator.make_tasks(a)
    tasks = [t for t in tasks if t["set_id"] == "S003"] + [t for t in tasks if t["set_id"] != "S003"]
    path = tmp_path_factory.mktemp("tasks") / "tasks.jsonl"
    path.write_text("".join(json.dumps(t) + "\n" for t in tasks), encoding="utf-8")
    return path


def mock(task_file, out, *extra):
    return runner.main([str(task_file), "--provider", "mock", "--model", "m", "--thinking", "none",
                        "--out", str(out), *extra])


def read(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def test_meta_json_written(task_file, tmp_path):
    out = tmp_path / "runs.jsonl"
    assert mock(task_file, out, "--n-sets", "1") == 0
    meta = json.loads(Path(str(out) + ".meta.json").read_text(encoding="utf-8"))
    for k in ("git_commit", "git_uncommitted_changes", "freeze_hash", "frozen_hash", "freeze_hash_matches_frozen",
              "tasks_sha256", "provider", "model", "thinking", "temperature", "max_tokens", "python", "packages",
              "started_at", "sessions"):
        assert k in meta, k
    assert meta["freeze_hash"] == runner.current_freeze_hash()
    assert meta["tasks_sha256"] == runner.file_sha256(task_file)
    assert meta["provider"] == "mock" and meta["model"] == "m" and meta["thinking"] == "none"
    assert meta["max_tokens"] == 8000 and meta["temperature"] is None
    assert set(meta["packages"]) == {"numpy", "pandas", "anthropic", "google-genai", "openai"}
    assert meta["freeze_hash_matches_frozen"] is (meta["frozen_hash"] == meta["freeze_hash"])
    assert len(meta["sessions"]) == 1 and meta["sessions"][0]["git_commit"] == meta["git_commit"]


def test_n_sets_independent_of_order(task_file, tmp_path):
    out = tmp_path / "runs.jsonl"
    assert mock(task_file, out, "--n-sets", "2") == 0
    ids = [r["task_id"] for r in read(out)]
    assert len(ids) == 18 and {i[:4] for i in ids} == {"S001", "S002"}          # S003 first in the file, skipped
    assert mock(task_file, out, "--n-sets", "3") == 0                          # next stage, same file
    ids = [r["task_id"] for r in read(out)]
    assert len(ids) == 27 and len(set(ids)) == 27                             # done tasks were skipped
    assert runner.select_sets([{"set_id": "S010"}, {"set_id": "S002"}], 2) == [{"set_id": "S002"}]
    with pytest.raises(SystemExit):
        runner.select_sets([{"task_id": "T001"}], 1)                          # legacy tasks without set_id
    with pytest.raises(SystemExit):
        runner.select_sets([{"set_id": "S001"}], 0)


def test_restart_with_changed_settings_stops(task_file, tmp_path, capsys):
    out = tmp_path / "runs.jsonl"
    assert mock(task_file, out, "--n-sets", "1") == 0
    meta_path = Path(str(out) + ".meta.json")
    before = meta_path.read_text(encoding="utf-8")
    for extra in (["--max-tokens", "4000"], ["--temperature", "0.5"]):
        assert mock(task_file, out, "--n-sets", "1", *extra) == 2
        assert "STOPPED" in capsys.readouterr().err
    assert runner.main([str(task_file), "--provider", "mock", "--model", "other", "--thinking", "none",
                        "--out", str(out)]) == 2
    other = tmp_path / "other_tasks.jsonl"
    other.write_text(task_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")    # different file hash
    assert mock(other, out) == 2
    assert meta_path.read_text(encoding="utf-8") == before                    # unchanged after a stop
    assert len(read(out)) == 9


def test_restart_with_other_commit_adds_session(task_file, tmp_path, monkeypatch, capsys):
    out = tmp_path / "runs.jsonl"
    assert mock(task_file, out, "--n-sets", "1") == 0
    assert mock(task_file, out, "--n-sets", "1") == 0                          # same commit: no new session
    meta_path = Path(str(out) + ".meta.json")
    assert len(json.loads(meta_path.read_text(encoding="utf-8"))["sessions"]) == 1
    real_git = runner.git
    monkeypatch.setattr(runner, "git", lambda *a: "f" * 40 if a[:1] == ("rev-parse",) else real_git(*a))
    capsys.readouterr()
    assert mock(task_file, out, "--n-sets", "2") == 0
    assert "WARNING: git commit differs" in capsys.readouterr().err
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert [s["git_commit"] for s in meta["sessions"]][-1] == "f" * 40 and len(meta["sessions"]) == 2
    assert meta["git_commit"] != "f" * 40                                     # first commit kept


@pytest.mark.parametrize("frozen,current", [(None, "a" * 64), ("b" * 64, "a" * 64)])
def test_real_provider_stops_without_freeze(task_file, tmp_path, monkeypatch, capsys, frozen, current):
    monkeypatch.setattr(runner, "frozen_hash", lambda: frozen)
    monkeypatch.setattr(runner, "current_freeze_hash", lambda: current)
    monkeypatch.setattr(runner, "uncommitted_files", lambda: [])
    monkeypatch.setattr(runner, "make_caller", lambda a: pytest.fail("no caller may be built"))
    out = tmp_path / "runs.jsonl"
    rc = runner.main([str(task_file), "--provider", "anthropic", "--model", "claude-haiku-5-5", "--thinking", "none",
                      "--effort", "medium", "--n-sets", "1", "--out", str(out)])
    err = capsys.readouterr().err
    assert rc == 2 and ("not frozen" in err if frozen is None else "differs from FROZEN_HASH" in err)
    assert not out.exists() and not Path(str(out) + ".meta.json").exists()


def test_real_provider_stops_with_uncommitted_changes(task_file, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "frozen_hash", lambda: "a" * 64)
    monkeypatch.setattr(runner, "current_freeze_hash", lambda: "a" * 64)
    monkeypatch.setattr(runner, "uncommitted_files", lambda: ["src/experiment/runner.py", "README.md"])
    monkeypatch.setattr(runner, "make_caller", lambda a: pytest.fail("no caller may be built"))
    rc = runner.main([str(task_file), "--provider", "gemini", "--model", "g", "--out", str(tmp_path / "r.jsonl")])
    err = capsys.readouterr().err
    assert rc == 2 and "uncommitted changes" in err
    assert "(commit, delete or move them first): src/experiment/runner.py, README.md" in err          # the files are listed


def results_without_meta(task_file, tmp_path):
    """A result file with one result but no meta.json (e.g. from before the metadata existed)."""
    out = tmp_path / "runs.jsonl"
    t = json.loads(task_file.read_text(encoding="utf-8").splitlines()[0])
    out.write_text(json.dumps({"task_id": t["task_id"], "turns": []}) + "\n", encoding="utf-8")
    return out


def test_real_provider_stops_on_results_without_meta(task_file, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "frozen_hash", lambda: "a" * 64)            # frozen and clean: only the
    monkeypatch.setattr(runner, "current_freeze_hash", lambda: "a" * 64)    # missing metadata stops the run
    monkeypatch.setattr(runner, "uncommitted_files", lambda: [])
    monkeypatch.setattr(runner, "make_caller", lambda a: pytest.fail("no caller may be built"))
    out = results_without_meta(task_file, tmp_path)
    before = out.read_text(encoding="utf-8")
    rc = runner.main([str(task_file), "--provider", "anthropic", "--model", "claude-haiku-5-5", "--thinking", "none",
                      "--effort", "medium", "--out", str(out)])
    err = capsys.readouterr().err
    assert rc == 2 and "results without metadata: configuration cannot be proven" in err
    assert "Use a new output file" in err
    assert not Path(str(out) + ".meta.json").exists() and out.read_text(encoding="utf-8") == before


def test_mock_only_warns_on_results_without_meta(task_file, tmp_path, capsys):
    out = results_without_meta(task_file, tmp_path)
    assert mock(task_file, out, "--n-sets", "1") == 0
    err = capsys.readouterr().err
    assert "WARNING" in err and "no runs.jsonl.meta.json" in err
    assert Path(str(out) + ".meta.json").exists() and len(read(out)) == 1 + 9     # old S003 result + set S001


def test_default_out_in_project_data_runs(task_file, tmp_path, monkeypatch):
    """Without --out the result file goes to <project folder>/data/runs/, not to the current folder."""
    monkeypatch.setattr(runner, "ROOT", tmp_path / "project")              # never write into the real data/
    monkeypatch.chdir(tmp_path)
    assert runner.main([str(task_file), "--provider", "mock", "--model", "m/x", "--thinking", "none",
                        "--n-sets", "1"]) == 0
    out = tmp_path / "project" / "data" / "runs" / "runs_mock_m_x_none.jsonl"
    assert out.exists() and len(read(out)) == 9 and Path(str(out) + ".meta.json").exists()
    assert not list(tmp_path.glob("runs_*"))                                # nothing in the current folder


def test_allow_flags_and_mock_pass_the_checks(monkeypatch):
    """--allow-unfrozen / --allow-dirty lift the checks; mock is never checked."""
    monkeypatch.setattr(runner, "uncommitted_files", lambda: ["README.md"])
    a = argparse.Namespace(provider="anthropic", allow_unfrozen=False, allow_dirty=False)
    assert len(runner.check_real_run(a, "a" * 64, None)) == 2
    a.allow_unfrozen = True
    assert runner.check_real_run(a, "a" * 64, None) == ["the repository has uncommitted changes outside data/runs/ "
                                                        "(commit, delete or move them first): README.md"]
    a.allow_dirty = True
    assert runner.check_real_run(a, "a" * 64, None) == []
    assert runner.check_real_run(argparse.Namespace(provider="mock", allow_unfrozen=False, allow_dirty=False),
                                 "a" * 64, None) == []


def test_uncommitted_files_parses_porcelain_and_lists_at_most_ten(monkeypatch):
    # git() strips the output, so the first line loses its leading space (" M file" -> "M file")
    monkeypatch.setattr(runner, "git", lambda *a: "M src/a.py\n M README.md\n?? docs/new file.md\nR  old.py -> new.py")
    assert runner.uncommitted_files() == ["src/a.py", "README.md", "docs/new file.md", "old.py -> new.py"]
    assert runner.uncommitted_changes() is True
    monkeypatch.setattr(runner, "git", lambda *a: "")
    assert runner.uncommitted_files() == [] and runner.uncommitted_changes() is False
    monkeypatch.setattr(runner, "git", lambda *a: None)                     # git not available
    assert runner.uncommitted_files() is None and runner.uncommitted_changes() is None
    msg = runner.dirty_message([f"f{i}.py" for i in range(12)])
    assert msg.endswith("f9.py and 2 more") and "f10.py" not in msg


def test_uncommitted_files_excludes_data_runs(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "git", lambda *a: calls.append(a) or "")
    runner.uncommitted_files()
    assert calls == [("status", "--porcelain", "--", ".", ":(exclude)data/runs")]


def test_frozen_hash_is_read_from_the_test_file(tmp_path):
    f = tmp_path / "test_freeze.py"
    f.write_text("import pytest\nFROZEN_HASH = None\n", encoding="utf-8")
    assert runner.frozen_hash(f) is None
    f.write_text(f'FROZEN_HASH = "{"c" * 64}"\n', encoding="utf-8")
    assert runner.frozen_hash(f) == "c" * 64
    assert runner.frozen_hash() is None or len(runner.frozen_hash()) == 64     # the real file is readable


# --- Anthropic usage: thinking tokens (fake SDK module, no API call) ---

def fake_anthropic(monkeypatch, usage):
    """Puts a fake 'anthropic' module in sys.modules whose messages.create returns a fixed response."""
    from types import SimpleNamespace as NS
    resp = NS(content=[NS(type="thinking", thinking="..."), NS(type="text", text='{"allocation": {}}')],
              usage=usage, stop_reason="end_turn", model="claude-sonnet-5-5")
    sent = {}

    class Messages:
        def create(self, **kw):
            sent.update(kw)
            return resp

    class Anthropic:
        def __init__(self, api_key):
            self.messages = Messages()

    monkeypatch.setitem(sys.modules, "anthropic", NS(Anthropic=Anthropic))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    return sent


def anthropic_args(thinking, temperature=None, effort=None, provider="anthropic"):
    return argparse.Namespace(provider=provider, model="claude-sonnet-5-5", thinking=thinking,
                              temperature=temperature, max_tokens=8000, effort=effort)


def test_anthropic_effort_sent_without_thinking(monkeypatch):
    from types import SimpleNamespace as NS
    usage = NS(input_tokens=900, output_tokens=250, output_tokens_details=NS(thinking_tokens=0))
    msgs = [{"role": "user", "content": "x"}]
    sent = fake_anthropic(monkeypatch, usage)
    runner.make_caller(anthropic_args("between_tools", effort="medium"))(msgs, {})
    assert sent["thinking"] == {"type": "between_tools"}                    # type only in the thinking object
    assert sent["extra_body"] == {"output_config": {"effort": "medium"}}
    assert "temperature" not in sent
    sent = fake_anthropic(monkeypatch, usage)
    runner.make_caller(anthropic_args("none", effort="medium"))(msgs, {})
    assert sent["thinking"] == {"type": "disabled"}
    assert sent["extra_body"] == {"output_config": {"effort": "medium"}}
    sent = fake_anthropic(monkeypatch, usage)
    runner.make_caller(anthropic_args("medium", effort="medium"))(msgs, {})   # same value: allowed, redundant
    assert sent["thinking"] == {"type": "adaptive"} and sent["extra_body"] == {"output_config": {"effort": "medium"}}


def test_effort_conflicts_stop(monkeypatch, tmp_path, capsys):
    assert runner.effort_problem(anthropic_args("between_tools", effort="high")) is None
    assert runner.effort_problem(anthropic_args("medium")) is None
    assert "contradicts" in runner.effort_problem(anthropic_args("medium", effort="high"))
    assert "Anthropic only" in runner.effort_problem(anthropic_args("none", effort="medium", provider="gemini"))
    assert "Anthropic only" in runner.effort_problem(anthropic_args("low", effort="low", provider="openai"))
    fake_anthropic(monkeypatch, None)
    with pytest.raises(SystemExit, match="contradicts"):
        runner.make_caller(anthropic_args("high", effort="low"))
    tasks = tmp_path / "t.jsonl"
    tasks.write_text("", encoding="utf-8")
    out = tmp_path / "r.jsonl"
    rc = runner.main([str(tasks), "--provider", "mock", "--thinking", "medium", "--effort", "low", "--out", str(out)])
    assert rc == 2 and "contradicts" in capsys.readouterr().err
    assert not out.exists() and not Path(str(out) + ".meta.json").exists()   # stopped before anything was written


def test_real_anthropic_run_without_thinking_needs_effort(task_file, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)              # stops before any key is needed
    out = tmp_path / "runs.jsonl"
    for th in ("none", "disabled", "between_tools"):
        rc = runner.main([str(task_file), "--provider", "anthropic", "--model", "claude-haiku-5-5", "--thinking", th,
                          "--allow-unfrozen", "--allow-dirty", "--out", str(out)])
        err = capsys.readouterr().err
        assert rc == 2 and "--effort is required for Anthropic runs without thinking" in err, th
        assert "--effort medium" in err
    assert not out.exists() and not Path(str(out) + ".meta.json").exists()     # nothing written
    assert runner.missing_effort(anthropic_args("between_tools", effort="medium")) is None
    assert runner.missing_effort(anthropic_args("medium")) is None              # adaptive: the level is the effort
    assert runner.missing_effort(anthropic_args("none", provider="mock")) is None
    assert runner.missing_effort(anthropic_args("none", provider="gemini")) is None
    assert mock(task_file, tmp_path / "m.jsonl", "--n-sets", "1") == 0           # mock without --effort still runs


def test_effort_in_meta_records_guard_and_default_name(task_file, tmp_path, capsys):
    out = tmp_path / "runs.jsonl"
    assert mock(task_file, out, "--n-sets", "1", "--effort", "medium") == 0
    meta = json.loads(Path(str(out) + ".meta.json").read_text(encoding="utf-8"))
    assert meta["effort"] == "medium" and "effort" in runner.GUARDED
    assert {r["effort"] for r in read(out)} == {"medium"}                     # every result line
    assert mock(task_file, out, "--n-sets", "1") == 2                          # restart without --effort stops
    assert "effort" in capsys.readouterr().err
    old = tmp_path / "old.jsonl"                                                # meta without the field (older runs)
    assert mock(task_file, old, "--n-sets", "1") == 0
    m = json.loads(Path(str(old) + ".meta.json").read_text(encoding="utf-8"))
    del m["effort"]
    Path(str(old) + ".meta.json").write_text(json.dumps(m), encoding="utf-8")
    assert mock(task_file, old, "--n-sets", "1") == 0                          # still continues without --effort
    a = argparse.Namespace(provider="anthropic", model="claude-sonnet-5-5", thinking="between_tools", effort="medium")
    assert runner.default_out(a).name == "runs_anthropic_claude-sonnet-5-5_between_tools_effort-medium.jsonl"
    a.effort = None
    assert runner.default_out(a).name == "runs_anthropic_claude-sonnet-5-5_between_tools.jsonl"


def test_anthropic_between_tools_sends_only_the_type(monkeypatch):
    from types import SimpleNamespace as NS
    usage = NS(input_tokens=900, output_tokens=250, output_tokens_details=NS(thinking_tokens=0))
    sent = fake_anthropic(monkeypatch, usage)
    _, u = runner.make_caller(anthropic_args("between_tools"))([{"role": "user", "content": "x"}], {})
    assert sent["thinking"] == {"type": "between_tools"}         # nothing else in the thinking object
    assert "extra_body" not in sent and "output_config" not in sent
    assert "temperature" not in sent                              # only sent if set explicitly
    assert u["thoughts"] == 0
    sent = fake_anthropic(monkeypatch, usage)
    runner.make_caller(anthropic_args("between_tools", temperature=0.5))([{"role": "user", "content": "x"}], {})
    assert sent["thinking"] == {"type": "between_tools"} and sent["temperature"] == 0.5
    assert "extra_body" not in sent


def test_anthropic_thinking_tokens_read_from_output_tokens_details(monkeypatch):
    from types import SimpleNamespace as NS
    usage = NS(input_tokens=900, output_tokens=700, output_tokens_details=NS(thinking_tokens=450))
    sent = fake_anthropic(monkeypatch, usage)
    text, u = runner.make_caller(anthropic_args("medium"))([{"role": "user", "content": "x"}], {})
    assert text == '{"allocation": {}}'
    assert u["thoughts"] == 450
    assert u["out"] == 700                          # output stays the total, thinking included
    assert u["in"] == 900 and u["stop"] == "end_turn"
    assert sent["thinking"] == {"type": "adaptive"}


def test_anthropic_thinking_tokens_none_without_details(monkeypatch):
    from types import SimpleNamespace as NS
    fake_anthropic(monkeypatch, NS(input_tokens=900, output_tokens=250))
    _, u = runner.make_caller(anthropic_args("none"))([{"role": "user", "content": "x"}], {})
    assert u["thoughts"] is None
    assert u["out"] == 250


def test_anthropic_thinking_tokens_helper_variants():
    from types import SimpleNamespace as NS
    assert runner.anthropic_thinking_tokens(NS(output_tokens_details=None)) is None
    assert runner.anthropic_thinking_tokens(NS(output_tokens_details=NS())) is None
    assert runner.anthropic_thinking_tokens(NS(output_tokens_details={"thinking_tokens": 12})) == 12
    assert runner.anthropic_thinking_tokens(NS(output_tokens_details=NS(thinking_tokens=0))) == 0


# --- exit code: non-zero if tasks are left open (mini_test.py relies on it) ---

MOCK_CALL = runner.make_caller(argparse.Namespace(provider="mock"))       # before any monkeypatch


def failing_caller(monkeypatch, fail):
    """Mock caller that raises for the task ids in fail (message -> error text); no retries, no API."""
    good = MOCK_CALL

    def call(messages, task):
        if task["task_id"] in fail:
            raise RuntimeError(fail[task["task_id"]])
        return good(messages, task)
    monkeypatch.setattr(runner, "make_caller", lambda a: call)
    monkeypatch.setattr(runner, "with_retry", lambda fn, *args: fn(*args))


def test_exit_code_1_when_stopped_on_an_error_for_all_tasks(task_file, tmp_path, monkeypatch, capsys):
    first = json.loads(task_file.read_text(encoding="utf-8").splitlines()[0])["task_id"]
    failing_caller(monkeypatch, {first: "REJECTED (HTTP 400): 400 Bad Request"})
    out = tmp_path / "runs.jsonl"
    assert runner.main([str(task_file), "--provider", "mock", "--model", "m", "--thinking", "none", "--workers", "1",
                        "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert "Stopping: this error affects all tasks" in err and "STOPPED after 0 of 27 tasks" in err
    assert out.read_text(encoding="utf-8") == ""                             # no answers recorded


def test_exit_code_1_when_single_tasks_fail_and_0_after_the_retry(task_file, tmp_path, monkeypatch, capsys):
    ids = [json.loads(l)["task_id"] for l in task_file.read_text(encoding="utf-8").splitlines() if l.strip()]
    failing_caller(monkeypatch, {ids[1]: "boom", ids[4]: "boom"})
    out = tmp_path / "runs.jsonl"
    args = [str(task_file), "--provider", "mock", "--model", "m", "--thinking", "none", "--out", str(out)]
    assert runner.main(args) == 1
    assert "2 of 27 tasks failed" in capsys.readouterr().err
    assert len(read(out)) == 25                                                # the other tasks are kept
    failing_caller(monkeypatch, {})
    assert runner.main(args) == 0                                              # retry: only the 2 open tasks
    assert len(read(out)) == 27
    assert runner.main(args) == 0                                              # nothing open: still 0


# --- Gemini 4: thinking cannot be switched off; missing thinking count = 0 ---

def gemini_args(thinking, model="gemini-4-hydrogen"):
    return argparse.Namespace(provider="gemini", model=model, thinking=thinking, temperature=None, max_tokens=8000,
                              effort=None)


def test_gemini4_without_thinking_or_with_budget_stops(task_file, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(runner.getpass, "getpass", lambda prompt: pytest.fail("stops before any key is needed"))
    for th in ("none", "off", "disabled", "0", "1024"):
        msg = runner.gemini_thinking_problem(gemini_args(th))
        assert msg and "Gemini 4 cannot switch thinking off; use low, medium, high" in msg, th
        with pytest.raises(SystemExit, match="cannot switch thinking off"):
            runner.make_caller(gemini_args(th))                                  # also extraction/recognition
    out = tmp_path / "r.jsonl"
    assert runner.main([str(task_file), "--provider", "gemini", "--model", "gemini-4-hydrogen", "--thinking", "none",
                        "--allow-unfrozen", "--allow-dirty", "--out", str(out)]) == 2
    assert "cannot switch thinking off" in capsys.readouterr().err and not out.exists()
    for th in ("low", "medium", "high", "xhigh"):
        assert runner.gemini_thinking_problem(gemini_args(th)) is None
    assert runner.gemini_thinking_problem(gemini_args("none", model="gemini-2.5-flash")) is None   # older models


def test_gemini_usage_missing_thinking_count_is_zero():
    from types import SimpleNamespace as NS
    full = NS(prompt_token_count=1000, candidates_token_count=200, thoughts_token_count=400)
    assert runner.gemini_usage(full) == {"in": 1000, "out": 200, "thoughts": 400}
    omitted = NS(prompt_token_count=1000, candidates_token_count=200, thoughts_token_count=None)   # Google omits 0
    assert runner.gemini_usage(omitted)["thoughts"] == 0
    assert runner.gemini_usage(NS())["thoughts"] is None                        # no usage data at all: unknown


# --- API keys: control or whitespace characters are rejected, the key is never printed ---

@pytest.mark.parametrize("bad", ["\x16", " ", "abc def", "abc\t", "abc\r\n", ""])
def test_bad_key_rejected(monkeypatch, capsys, bad):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(runner.getpass, "getpass", lambda prompt: bad)
    with pytest.raises(SystemExit) as e:
        runner.get_key("gemini")
    if bad:
        assert "GOOGLE_API_KEY: key contains control or whitespace characters; Ctrl+V does not paste into hidden " \
               "input, use right-click or $env:GOOGLE_API_KEY=(Get-Clipboard).Trim()" in str(e.value)
        assert f"key received ({len(bad)} characters)" in capsys.readouterr().err
    monkeypatch.setenv("GOOGLE_API_KEY", "\x16")                                 # bad key in the variable (Stage 9)
    with pytest.raises(SystemExit, match="control or whitespace"):
        runner.get_key("gemini")


def test_good_key_only_its_length_is_printed(monkeypatch, capsys):
    key = "test-key-not-real-123"
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(runner.getpass, "getpass", lambda prompt: key)
    assert runner.get_key("anthropic") == key
    out = capsys.readouterr()
    assert f"key received ({len(key)} characters)" in out.err and key not in out.err + out.out
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    monkeypatch.setattr(runner.getpass, "getpass", lambda prompt: pytest.fail("no question when the variable is set"))
    assert runner.get_key("anthropic") == key and "key received" not in capsys.readouterr().err


@pytest.mark.parametrize("kw,expected", [
    (dict(provider="anthropic", model="claude-haiku-5-5", thinking="none", effort=None), "--effort is required"),
    (dict(provider="anthropic", model="claude-sonnet-5-5", thinking="between_tools", effort=None), "--effort is required"),
    (dict(provider="gemini", model="gemini-4-hydrogen", thinking="low", effort="medium"), "for Anthropic only"),
    (dict(provider="openai", model="o", thinking="low", effort="low"), "for Anthropic only"),
    (dict(provider="gemini", model="gemini-4-hydrogen", thinking="none", effort=None), "cannot switch thinking off"),
    (dict(provider="anthropic", model="claude-haiku-5-5", thinking="high", effort="medium"), "contradicts"),
])
def test_config_problem_combines_all_guards(kw, expected):
    assert expected in runner.config_problem(argparse.Namespace(**kw))


def test_config_problem_accepts_valid_configurations():
    ok = [dict(provider="anthropic", model="claude-haiku-5-5", thinking="none", effort="medium"),
          dict(provider="anthropic", model="claude-haiku-5-5", thinking="medium", effort=None),
          dict(provider="gemini", model="gemini-4-hydrogen", thinking="low", effort=None),
          dict(provider="mock", model="mock", thinking=None, effort=None)]
    assert all(runner.config_problem(argparse.Namespace(**kw)) is None for kw in ok)
