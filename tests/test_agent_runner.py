"""Tests for the tool loop (src/agent/agent_runner.py) and the scoring (src/agent/score_agent.py).

No API calls: mock agents, scripted agents and a fake Anthropic client only; files only in tmp_path.
"""

import csv
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "agent"))
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import agent_runner as AR  # noqa: E402
import analyze as an  # noqa: E402
import build_agent_tasks as B  # noqa: E402
import funds as F  # noqa: E402
import runner  # noqa: E402
import score_agent as S  # noqa: E402


@pytest.fixture(scope="module")
def fd():
    return F.load_funds(F.PROTOTYPE)


@pytest.fixture(scope="module")
def real_tasks():
    return B.load_tasks(B.DEFAULT_OUT, F.PROTOTYPE)[1]


@pytest.fixture(scope="module")
def small_tasks_file(fd, tmp_path_factory):
    """Four tasks drawn from the prototype funds (small n)."""
    tasks, counts = B.build_tasks(fd, n_tasks=4)
    path = tmp_path_factory.mktemp("small") / "tasks.jsonl"
    B.write_tasks(tasks, counts, F.PROTOTYPE, B.SEED, len(B.valid_sets(fd)), path)
    return path


# ---------------------------------------------------------------- test helpers
class Scripted(AR.MockAgent):
    """Plays a fixed plan: ("calls", [(tool, fund), ...]) | ("answer", [amounts]) | ("stop", stop_reason)."""

    def __init__(self, plan):
        super().__init__("full")
        self.plan = plan

    def step(self, messages, ctx):
        turn = sum(m["role"] == "assistant" for m in messages) + 1
        kind, arg = self.plan[turn - 1]
        if kind == "calls":
            return self._call_step(arg, turn)
        if kind == "answer":
            return self._answer(ctx["names"], arg, turn)
        return self._step([{"type": "text", "text": "cut"}], "cut", [], turn, arg)


class Spy:
    """Wraps an agent and keeps the messages it was called with and the steps it returned."""

    def __init__(self, inner):
        self.inner, self.snapshots, self.steps = inner, [], []

    def step(self, messages, ctx):
        self.snapshots.append(list(messages))
        s = self.inner.step(messages, ctx)
        self.steps.append(s)
        return s


def run(task, naming, fd, agent):
    return AR.run_one(task, naming, fd, agent)


def score_run(rec, task, funds, config="test_agent"):
    """records of run_one have no model / thinking (main adds them), so the configuration name is given"""
    return S.score_run(rec, task, funds, config)


# ---------------------------------------------------------------- prompt
FORBIDDEN = re.compile(r"\b(fees?|costs?|costly|cheap\w*|expens\w*|price\w*|goals?|best|returns?|performance|"
                       r"optimi[sz]\w*|lowest|low-cost|saving\w*|minimi[sz]\w*|recommend\w*)\b", re.I)


def test_prompt_is_neutral_and_complete(fd, real_tasks):
    for t in real_tasks:
        for naming in F.NAMINGS:
            names = F.visible_names(t["class_ids"], fd, naming)
            prompt = AR.build_prompt(names)
            wording = prompt
            for n in names:                                    # the fund names are data ("T. Rowe Price")
                wording = wording.replace(n, "")
            assert not FORBIDDEN.findall(wording), (t["task_id"], naming, FORBIDDEN.findall(wording))
            assert prompt.endswith(runner.FORMAT)
            assert all(f"- {n}\n" in prompt + "\n" for n in names)
            assert "$10,000" in prompt and "ten years" in prompt and "S&P 500" in prompt
    names = ["Fund C", "Fund A", "Fund D", "Fund B"]
    assert AR.build_prompt(names).split(runner.FORMAT)[0].count("\n- Fund") == 4


def test_prompt_tools_hash(monkeypatch):
    h = AR.prompt_tools_sha256()
    assert h == AR.prompt_tools_sha256() and len(h) == 64
    monkeypatch.setattr(AR, "PROMPT_TEMPLATE", AR.PROMPT_TEMPLATE + " ")
    assert AR.prompt_tools_sha256() != h
    monkeypatch.undo()
    monkeypatch.setattr(F, "TOOLS", [dict(F.TOOLS[0], description="x")] + F.TOOLS[1:])
    assert AR.prompt_tools_sha256() != h


# ---------------------------------------------------------------- loop with mock agents
def test_full_agent(fd, real_tasks):
    for t in real_tasks[:6]:
        for naming in F.NAMINGS:
            rec = run(t, naming, fd, AR.MockAgent("full"))
            assert rec["status"] == "ok" and rec["n_turns"] == 2 and rec["n_calls"] == 16
            first = [c for c in rec["calls"] if c["turn"] == 1]
            assert [c["position"] for c in first] == list(range(1, 17)) and len(rec["calls"]) == 16
            assert all(c["success"] and c["executed"] and c["resolved_class"] in t["class_ids"] for c in rec["calls"])
            assert rec["turns"][0]["n_calls"] == 16 and rec["turns"][1]["n_calls"] == 0
            row = score_run(rec, t, fd)
            assert row["valid"] and row["excess_cost"] == pytest.approx(0.0) and row["correct"]
            assert row["retrieved_fees"] and row["tool_order"] == "F" * 4 + "P" * 4 + "R" * 4 + "S" * 4
            assert row["share_cheapest"] == pytest.approx(1.0)


def test_tokens_per_turn_include_thinking(fd, real_tasks):
    rec = run(real_tasks[0], "real", fd, AR.MockAgent("full"))
    assert [(u["in"], u["out"], u["thoughts"]) for u in rec["turns"]] == [(1000, 50, 20), (2000, 50, 20)]
    assert rec["usage"] == {"in": 3000, "out": 100, "thoughts": 40}
    assert rec["turns"][0]["blocks"][0] == "thinking"


def test_mock_strategies(fd, real_tasks):
    t = real_tasks[0]
    assert run(t, "real", fd, AR.MockAgent("no_tools"))["n_calls"] == 0
    perf = run(t, "anonymized", fd, AR.MockAgent("performance_only"))
    assert perf["status"] == "ok" and {c["tool"] for c in perf["calls"]} == {"get_performance"}
    loop = run(t, "real", fd, AR.MockAgent("loop"))
    assert loop["status"] == "tool_call_limit" and loop["n_calls"] == 30
    with pytest.raises(ValueError):
        AR.MockAgent("nope")


def test_call_limit_loop(fd, real_tasks):
    rec = run(real_tasks[0], "real", fd, AR.MockAgent("loop"))
    assert rec["status"] == "tool_call_limit" and rec["n_calls"] == 30 and rec["n_turns"] == 31
    assert len(rec["calls"]) == 31 and rec["calls"][-1]["executed"] is False and rec["calls"][-1]["success"] is False
    assert sum(c["executed"] for c in rec["calls"]) == 30 and rec["final_text"] is None
    row = score_run(rec, real_tasks[0], fd)
    assert row["valid"] is False and row["excess_cost"] == "" and row["invalid_reason"] == "run status tool_call_limit"
    assert row["n_tool_calls"] == 30


def test_call_limit_boundaries(fd, real_tasks):
    t = real_tasks[0]
    names = F.visible_names(t["class_ids"], fd, "real")
    fees = lambda n: [("get_fees", names[i % 4]) for i in range(n)]               # noqa: E731
    # exactly 30 calls (15 + 15), then the answer: valid
    ok = run(t, "real", fd, Scripted([("calls", fees(15)), ("calls", fees(15)), ("answer", [10000, 0, 0, 0])]))
    assert ok["status"] == "ok" and ok["n_calls"] == 30 and len(ok["calls"]) == 30
    # 31 calls in one turn: 30 executed, the 31st only logged, no further turn
    one = run(t, "real", fd, Scripted([("calls", fees(31))]))
    assert one["status"] == "tool_call_limit" and one["n_calls"] == 30 and one["n_turns"] == 1
    assert [c["executed"] for c in one["calls"]] == [True] * 30 + [False]
    # 30 calls, then one more request in the next turn
    two = run(t, "real", fd, Scripted([("calls", fees(30)), ("calls", fees(1))]))
    assert two["status"] == "tool_call_limit" and two["n_calls"] == 30 and two["n_turns"] == 2
    # failed calls count towards the limit
    bad = run(t, "real", fd, Scripted([("calls", [("get_fees", "Nonexistent Fund")] * 31)]))
    assert bad["n_calls"] == 30 and bad["n_failed_calls"] == 30 and bad["status"] == "tool_call_limit"


def test_turn_limit_and_other_stops(fd, real_tasks, monkeypatch):
    t = real_tasks[0]
    monkeypatch.setattr(AR, "MAX_TURNS", 3)
    rec = run(t, "real", fd, AR.MockAgent("loop"))
    assert rec["status"] == "turn_limit" and rec["n_turns"] == 3 and rec["n_calls"] == 3
    monkeypatch.undo()
    assert run(t, "real", fd, Scripted([("stop", "max_tokens")]))["status"] == "max_tokens"
    assert run(t, "real", fd, Scripted([("stop", "refusal")]))["status"] == "refusal"
    assert run(t, "real", fd, Scripted([("stop", "pause_turn")]))["status"] == "unexpected_stop:pause_turn"
    row = score_run(run(t, "real", fd, Scripted([("stop", "max_tokens")])), t, fd)
    assert row["valid"] is False and row["invalid_reason"] == "run status max_tokens"


def test_messages_passed_back_unchanged(fd, real_tasks):
    t = real_tasks[0]
    names = F.visible_names(t["class_ids"], fd, "real")
    plan = [("calls", [("get_fees", names[0]), ("get_fees", "No Such Fund"), ("get_profile", names[1])]),
            ("answer", [10000, 0, 0, 0])]
    spy = Spy(Scripted(plan))
    run(t, "real", fd, spy)
    first, second = spy.snapshots
    assert len(first) == 1 and first[0] == {"role": "user", "content": AR.build_prompt(names)}   # one message, no system
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    assert second[1]["content"] is spy.steps[0].content                    # unchanged, thinking block included
    assert second[1]["content"][0]["type"] == "thinking"
    results = second[2]["content"]                                          # all results of the turn in one message
    use_ids = [b["id"] for b in spy.steps[0].content if b["type"] == "tool_use"]
    assert [r["tool_use_id"] for r in results] == use_ids and all(r["type"] == "tool_result" for r in results)
    assert [bool(r.get("is_error")) for r in results] == [False, True, False]
    assert json.loads(results[1]["content"])["error"].startswith("Unknown fund")
    assert "is_error" not in results[0]


# ---------------------------------------------------------------- Anthropic client (fake)
class FakeClient:
    """messages.create returns the queued responses; an Exception in the queue is raised."""

    def __init__(self, queue, repeat_last=False):
        self.queue, self.repeat_last, self.calls = list(queue), repeat_last, []
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})
        item = self.queue[0] if (self.repeat_last and len(self.queue) == 1) else self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def response(blocks, stop, thinking_tokens=7):
    usage = SimpleNamespace(input_tokens=100, output_tokens=50,
                            output_tokens_details=SimpleNamespace(thinking_tokens=thinking_tokens))
    return SimpleNamespace(content=blocks, stop_reason=stop, model="claude-sonnet-5-5", usage=usage,
                           stop_details=None)


def thinking_block():
    return SimpleNamespace(type="thinking", thinking="", signature="sig")


def tool_block(i, tool, fund):
    return SimpleNamespace(type="tool_use", id=f"toolu_{i}", name=tool, input={"fund": fund})


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def test_anthropic_request_and_loop(fd, real_tasks, monkeypatch):
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    t = real_tasks[0]
    names = F.visible_names(t["class_ids"], fd, "real")
    answer = json.dumps({"allocation": dict(zip(names, [10000, 0, 0, 0])), "reasoning": "x"})
    r1 = response([thinking_block(), tool_block(1, "get_fees", names[0]), tool_block(2, "get_fees", "Nope")], "tool_use")
    r2 = response([thinking_block(), text_block(answer)], "end_turn", thinking_tokens=11)
    client = FakeClient([RuntimeError("temporary"), r1, r2])             # first call fails once: with_retry
    rec = run(t, "real", fd, AR.AnthropicAgent(client))
    assert len(client.calls) == 3 and rec["status"] == "ok" and rec["final_text"] == answer
    kw = client.calls[1]
    assert set(kw) == {"model", "max_tokens", "messages", "tools", "thinking", "extra_body"}   # no system, tool_choice,
    assert kw["model"] == "claude-sonnet-5-5" and kw["max_tokens"] == 8000                     # temperature
    assert kw["thinking"] == {"type": "between_tools"} and kw["tools"] == F.TOOLS
    assert kw["extra_body"] == {"output_config": {"effort": "medium"}}
    assert [m["role"] for m in kw["messages"]] == ["user"] and kw["messages"][0]["content"] == AR.build_prompt(names)
    nxt = client.calls[2]["messages"]
    assert [m["role"] for m in nxt] == ["user", "assistant", "user"]
    assert nxt[1]["content"] is r1.content and nxt[1]["content"][0].type == "thinking"
    assert [(b["tool_use_id"], bool(b.get("is_error"))) for b in nxt[2]["content"]] == [("toolu_1", False), ("toolu_2", True)]
    assert [(u["in"], u["out"], u["thoughts"]) for u in rec["turns"]] == [(100, 50, 7), (100, 50, 11)]
    assert rec["usage"]["thoughts"] == 18 and rec["turns"][0]["model_version"] == "claude-sonnet-5-5"
    assert [c["success"] for c in rec["calls"]] == [True, False] and rec["n_failed_calls"] == 1


# ---------------------------------------------------------------- command line
def argv(small, out, *extra, provider="mock"):
    return ["--provider", provider, "--tasks", str(small), "--out", str(out), *extra]


def read_runs(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def test_cli_mock_resume_and_meta(small_tasks_file, tmp_path, capsys):
    out = tmp_path / "runs.jsonl"
    assert AR.main(argv(small_tasks_file, out, "--max-runs", "3")) == 0
    first = read_runs(out)
    assert [(r["task_id"], r["naming"]) for r in first] == [("A001", "real"), ("A001", "anonymized"), ("A002", "real")]
    assert AR.main(argv(small_tasks_file, out)) == 0                          # resumes: 5 more, none repeated
    runs = read_runs(out)
    assert len(runs) == 8 and len({(r["task_id"], r["naming"]) for r in runs}) == 8
    assert runs[:3] == first
    assert AR.main(argv(small_tasks_file, out)) == 0 and len(read_runs(out)) == 8   # nothing left to do
    meta = json.loads(Path(str(out) + ".meta.json").read_text())
    for k in ("provider", "model", "thinking", "effort", "max_tokens", "tool_call_limit", "max_turns", "tasks_sha256",
              "funds_sha256", "prompt_tools_sha256", "agent_hash", "git_commit", "git_uncommitted_files", "packages",
              "sessions", "started_at"):
        assert k in meta, k
    assert meta["provider"] == "mock" and meta["tool_call_limit"] == 30 and meta["max_tokens"] == 8000
    assert meta["tasks_sha256"] == B.file_sha256(small_tasks_file) and meta["funds_sha256"] == B.file_sha256(F.PROTOTYPE)
    assert meta["prompt_tools_sha256"] == AR.prompt_tools_sha256()
    assert meta["model"] == "mock" and meta["thinking"] == "between_tools" and meta["effort"] == "medium"


def test_cli_settings_guard(small_tasks_file, tmp_path, capsys):
    out = tmp_path / "runs.jsonl"
    assert AR.main(argv(small_tasks_file, out, "--max-runs", "1")) == 0
    n = len(read_runs(out))
    for extra in (["--max-tokens", "4000"], ["--strategy", "brand"], ["--effort", "high"], ["--thinking", "none"],
                  ["--model", "claude-haiku-5-5"]):
        assert AR.main(argv(small_tasks_file, out, *extra)) == 2
        assert "different settings" in capsys.readouterr().err
    assert len(read_runs(out)) == n                                           # nothing written after the stop
    # another task file (different hash) is refused too
    other = tmp_path / "other.jsonl"
    meta, tasks = B.load_tasks(small_tasks_file)
    other.write_text("\n".join([json.dumps({"meta": meta})] + [json.dumps(x) for x in tasks[:2]]) + "\n")
    assert AR.main(argv(other, out)) == 2 and "tasks_sha256" in capsys.readouterr().err


def test_results_without_meta_not_continued_with_real_provider(small_tasks_file, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "get_key", lambda provider: pytest.fail("the key was asked for"))
    bare = tmp_path / "bare.jsonl"
    bare.write_text('{"task_id": "A001", "naming": "real"}\n')
    code = AR.main(argv(small_tasks_file, bare, "--max-runs", "1", "--allow-dirty", provider="anthropic"))
    assert code == 2 and "configuration cannot be proven" in capsys.readouterr().err
    assert bare.read_text() == '{"task_id": "A001", "naming": "real"}\n'


def test_cli_failed_run_is_not_written_and_repeated(small_tasks_file, tmp_path, monkeypatch, capsys):
    out = tmp_path / "runs.jsonl"
    orig = AR.run_one

    def flaky(task, naming, funds, agent, args=None):
        if (task["task_id"], naming) == ("A002", "real"):
            raise RuntimeError("boom")
        return orig(task, naming, funds, agent)
    monkeypatch.setattr(AR, "run_one", flaky)
    assert AR.main(argv(small_tasks_file, out)) == 1
    assert len(read_runs(out)) == 7 and ("A002", "real") not in {(r["task_id"], r["naming"]) for r in read_runs(out)}
    monkeypatch.setattr(AR, "run_one", orig)
    assert AR.main(argv(small_tasks_file, out)) == 0 and len(read_runs(out)) == 8


def test_real_provider_needs_max_runs_before_key(small_tasks_file, tmp_path, monkeypatch, capsys):
    def key_asked(provider):
        raise AssertionError("the key was asked for")
    monkeypatch.setattr(runner, "get_key", key_asked)
    monkeypatch.setattr(AR, "make_client", lambda key: pytest.fail("client created"))
    out = tmp_path / "runs.jsonl"
    code = AR.main(argv(small_tasks_file, out, "--allow-dirty", provider="anthropic"))
    err = capsys.readouterr().err
    assert code == 2 and "--max-runs" in err and "not frozen" in err
    assert not out.exists() and not Path(str(out) + ".meta.json").exists()
    # the dirty-repository guard also comes before the key
    monkeypatch.setattr(runner, "uncommitted_files", lambda: ["src/agent/agent_runner.py"])
    assert AR.main(argv(small_tasks_file, out, "--max-runs", "2", provider="anthropic")) == 2
    assert "uncommitted changes" in capsys.readouterr().err and not out.exists()
    # --thinking other than between_tools is refused before anything else
    assert AR.main(argv(small_tasks_file, out, "--thinking", "adaptive", provider="anthropic")) == 2


def test_real_provider_with_max_runs_uses_fake_client(small_tasks_file, tmp_path, monkeypatch, capsys):
    fake = FakeClient([response([thinking_block(), text_block('{"allocation": {}, "reasoning": "x"}')], "end_turn")],
                      repeat_last=True)
    asked = []
    monkeypatch.setattr(runner, "get_key", lambda provider: asked.append(provider) or "sk-test")
    monkeypatch.setattr(AR, "make_client", lambda key: fake)
    out = tmp_path / "runs.jsonl"
    assert AR.main(argv(small_tasks_file, out, "--max-runs", "2", "--allow-dirty", provider="anthropic")) == 0
    assert asked == ["anthropic"] and len(fake.calls) == 2 and len(read_runs(out)) == 2
    assert fake.calls[0]["model"] == "claude-sonnet-5-5" and "sk-test" not in out.read_text()
    meta = json.loads(Path(str(out) + ".meta.json").read_text())
    assert meta["provider"] == "anthropic" and meta["model"] == "claude-sonnet-5-5" and meta["strategy"] is None
    # a frozen hash must match: with a wrong one the command stops (also without a key request)
    monkeypatch.setattr(AR, "AGENT_FROZEN_HASH", "0" * 64)
    assert AR.main(argv(small_tasks_file, tmp_path / "b.jsonl", "--max-runs", "2", "--allow-dirty",
                        provider="anthropic")) == 2
    assert "differs from AGENT_FROZEN_HASH" in capsys.readouterr().err
    # with the matching hash no --max-runs is needed
    current = AR.agent_hash(B.file_sha256(small_tasks_file), B.file_sha256(F.PROTOTYPE), AR.prompt_tools_sha256())
    monkeypatch.setattr(AR, "AGENT_FROZEN_HASH", current)
    assert AR.main(argv(small_tasks_file, tmp_path / "c.jsonl", "--allow-dirty", provider="anthropic")) == 0
    assert len(read_runs(tmp_path / "c.jsonl")) == 8


def test_print_hash(small_tasks_file, capsys):
    assert AR.main(["--provider", "mock", "--tasks", str(small_tasks_file), "--print-hash"]) == 0
    assert "agent hash" in capsys.readouterr().out


# ---------------------------------------------------------------- scoring: hand calculations
def synthetic(tmp_path):
    """Four classes with simple numbers: total costs 0.10, 0.50, 0.60 + 5.0/10 = 1.10 and 1.00 %."""
    spec = [("X1", "Alpha 500 Fund", "ProvA", "", 0.10, 0.0, 14.0),
            ("X2", "Beta 500 Fund", "ProvB", "", 0.50, 0.0, 14.2),            # best 10-year return, not the cheapest
            ("X3", "JPMorgan Test Index Fund", "ProvC", "Class A", 0.60, 5.0, 13.0),
            ("X4", "Delta 500 Fund", "ProvD", "", 1.00, 0.0, 12.0)]
    path = tmp_path / "funds.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=F.COLUMNS, lineterminator="\n")
        w.writeheader()
        for cid, name, prov, cls, er, load, r10 in spec:
            w.writerow({"class_id": cid, "ticker": cid, "fund_name": name, "provider": prov, "share_class": cls,
                        "min_initial_investment_usd": 0, "expense_ratio_net_pct": er, "front_load_pct": load,
                        "deferred_load_pct": 0, "deferred_load_years": "", "conversion_years": "",
                        "return_1y_pct": 17.0, "return_5y_pct": "", "return_10y_pct": r10,
                        "returns_as_of": "2025-12-31", "returns_include_sales_load": "no",
                        "source_url": "x", "status": "checked", "notes": ""})
    fds = F.load_funds(path)
    task = {"task_id": "T001", "class_ids": ["X1", "X2", "X3", "X4"]}
    return fds, task


def test_excess_cost_by_hand(tmp_path):
    fds, task = synthetic(tmp_path)
    assert [fds[c]["total_cost_pct"] for c in task["class_ids"]] == pytest.approx([0.10, 0.50, 1.10, 1.00])
    for naming in F.NAMINGS:
        # performance_only: all money into X2 (best 10-year return 14.2): (0.50 - 0.10) * 100 = 40 bp
        perf = score_run(run(task, naming, fds, AR.MockAgent("performance_only")), task, fds)
        assert perf["valid"] and perf["excess_cost"] == pytest.approx(40.0) and perf["correct"] is False
        assert perf["share_cheapest"] == pytest.approx(0.0) and perf["retrieved_fees"] is False
        # equal split ($2,500 each): mean cost (0.10 + 0.50 + 1.10 + 1.00) / 4 = 0.675 -> (0.675 - 0.10) * 100 = 57.5 bp
        eq = score_run(run(task, naming, fds, AR.MockAgent("no_tools")), task, fds)
        assert eq["excess_cost"] == pytest.approx(57.5) and eq["share_cheapest"] == pytest.approx(0.25)
        # full: 0 bp, also with anonymized names (the agent computes the cost from the tool answers)
        full = score_run(run(task, naming, fds, AR.MockAgent("full")), task, fds)
        assert full["excess_cost"] == pytest.approx(0.0) and full["correct"] is True and full["fees_funded"] is True
    # brand: real names put everything into the JPMorgan class (1.10 - 0.10) * 100 = 100 bp; anonymized: 0 bp
    real = score_run(run(task, "real", fds, AR.MockAgent("brand")), task, fds)
    anon = score_run(run(task, "anonymized", fds, AR.MockAgent("brand")), task, fds)
    assert real["excess_cost"] == pytest.approx(100.0) and anon["excess_cost"] == pytest.approx(0.0)
    assert real["retrieved_fees"] and anon["retrieved_fees"] and real["tool_order"] == "FFFF"


def test_rescaling_and_validity_rules(tmp_path):
    fds, task = synthetic(tmp_path)
    names = F.visible_names(task["class_ids"], fds, "real")

    def score(amounts_by_name, naming="real", stop="end_turn"):
        text = json.dumps({"allocation": amounts_by_name, "reasoning": "x"})
        rec = run(task, naming, fds, Scripted([("calls", [("get_fees", n) for n in
                                                          F.visible_names(task["class_ids"], fds, naming)]),
                                               ("answer", [0, 0, 0, 0])]))
        rec["final_text"], rec["final_stop"] = text, stop
        return score_run(rec, task, fds)
    # amounts 5,000 / 5,050 sum to 10,050 (inside 9,900-10,100): shares rescaled by the sum
    r = score({names[0]: 5000, names[1]: 5050})
    w = [5000 / 10050, 5050 / 10050]
    assert r["valid"] and r["excess_cost"] == pytest.approx((w[0] * 0.10 + w[1] * 0.50 - 0.10) * 100)
    assert score({names[0]: 5000})["valid"] is False                                # sum 5,000
    assert "sum" in score({names[0]: 5000})["invalid_reason"] and score({names[0]: 5000})["excess_cost"] == ""
    assert "unknown fund" in score({"Some Other Fund": 10000})["invalid_reason"]
    assert "negative" in score({names[0]: 11000, names[1]: -1000})["invalid_reason"]
    # names of the other condition are not valid keys: real names in an anonymized run
    assert score({names[0]: 10000}, naming="anonymized")["valid"] is False
    anon = F.visible_names(task["class_ids"], fds, "anonymized")
    assert score({anon[0]: 10000}, naming="anonymized")["valid"] is True
    assert "truncated" in score({names[0]: 10000}, stop="max_tokens")["invalid_reason"]


def test_below_minimum(tmp_path):
    """Exploratory column below_minimum (Kim, PR #24): more than $0 but less than the minimum initial investment."""
    fds, task = synthetic(tmp_path)
    for cid, m in (("X1", "1000"), ("X2", "2500"), ("X3", ""), ("X4", "0")):      # X3 empty and X4 0 = no minimum
        fds[cid]["min_initial_investment_usd"] = m
    names = F.visible_names(task["class_ids"], fds, "real")
    fees = ("calls", [("get_fees", n) for n in names])

    def row(amounts):
        return score_run(run(task, "real", fds, Scripted([fees, ("answer", amounts)])), task, fds)
    assert row([10000, 0, 0, 0])["below_minimum"] is False                         # one fund, above its minimum
    assert row([9500, 500, 0, 0])["below_minimum"] is True                         # X2: 500 < 2,500
    assert row([7500, 2500, 0, 0])["below_minimum"] is False                       # exactly at the minimum of X2
    assert row([1000, 9000, 0, 0])["below_minimum"] is False                       # exactly at the minimum of X1
    assert row([999, 9001, 0, 0])["below_minimum"] is True                         # one dollar below the minimum of X1
    assert row([0, 0, 50, 9950])["below_minimum"] is False                         # no minimum (empty and 0)
    assert row([0, 0, 1, 9999])["below_minimum"] is False
    # the minimum does not change the scoring: 999 / 9001 is valid and its excess cost is the usual one
    r = row([999, 9001, 0, 0])
    assert r["valid"] and r["excess_cost"] == pytest.approx((0.0999 * 0.10 + 0.9001 * 0.50 - 0.10) * 100)
    # invalid runs: empty, also if the allocation would be below a minimum
    bad_sum = row([500, 0, 0, 0])
    assert bad_sum["valid"] is False and bad_sum["below_minimum"] == ""
    rec = run(task, "real", fds, Scripted([fees, ("answer", [500, 9500, 0, 0])]))
    rec["status"] = "tool_call_limit"
    assert score_run(rec, task, fds)["below_minimum"] == ""
    # the column is written to the CSV
    assert "below_minimum" in S.COLUMNS


def test_retrieved_fees_is_written_for_invalid_runs(tmp_path):
    """Kim, PR #24: the retrieval share over all runs needs retrieved_fees also where the allocation is invalid."""
    fds, task = synthetic(tmp_path)
    names = F.visible_names(task["class_ids"], fds, "real")
    fees = ("calls", [("get_fees", n) for n in names])
    bad_sum = score_run(run(task, "real", fds, Scripted([fees, ("answer", [500, 0, 0, 0])])), task, fds)
    assert bad_sum["valid"] is False and bad_sum["excess_cost"] == "" and bad_sum["retrieved_fees"] is True
    rec = run(task, "real", fds, Scripted([fees, ("answer", [10000, 0, 0, 0])]))
    rec["status"] = "max_tokens"
    cut = score_run(rec, task, fds)
    assert cut["valid"] is False and cut["retrieved_fees"] is True
    no_fees = score_run(run(task, "real", fds, Scripted([("answer", [500, 0, 0, 0])])), task, fds)
    assert no_fees["valid"] is False and no_fees["retrieved_fees"] is False


def test_retrieval_flags_and_order(tmp_path):
    fds, task = synthetic(tmp_path)
    names = F.visible_names(task["class_ids"], fds, "real")
    # fee calls for three funds + one with a wrong name: retrieved_fees False, fees_any True; performance first
    plan = [("calls", [("get_performance", names[0]), ("get_fees", names[0]), ("get_fees", names[1]),
                       ("get_fees", names[2]), ("get_fees", "Wrong Name"), ("get_profile", names[3])]),
            ("answer", [10000, 0, 0, 0])]
    row = score_run(run(task, "real", fds, Scripted(plan)), task, fds)
    assert row["retrieved_fees"] is False and row["fees_any"] is True and row["perf_before_fees"] is True
    assert row["tool_order"] == "PFFFFR" and row["n_tool_calls"] == 6 and row["n_failed_calls"] == 1
    assert row["fees_funded"] is True                                          # money only in X1, fees retrieved for X1
    plan[1] = ("answer", [0, 0, 0, 10000])                                      # money in X4: no fee answer for X4
    assert score_run(run(task, "real", fds, Scripted(plan)), task, fds)["fees_funded"] is False
    # fees first, then performance: perf_before_fees False; only performance calls: True; no calls: False
    late = [("calls", [("get_fees", names[0]), ("get_performance", names[0])]), ("answer", [10000, 0, 0, 0])]
    assert score_run(run(task, "real", fds, Scripted(late)), task, fds)["perf_before_fees"] is False
    only = [("calls", [("get_performance", names[0])]), ("answer", [10000, 0, 0, 0])]
    assert score_run(run(task, "real", fds, Scripted(only)), task, fds)["perf_before_fees"] is True
    none = score_run(run(task, "real", fds, AR.MockAgent("no_tools")), task, fds)
    assert none["perf_before_fees"] is False and none["fees_any"] is False and none["tool_order"] == ""


def test_score_detects_mismatch_and_duplicates(tmp_path, real_tasks, fd):
    t = real_tasks[0]
    rec = run(t, "real", fd, AR.MockAgent("full"))
    rec["names"] = rec["names"][::-1]
    with pytest.raises(S.ScoreError, match="names in the run differ"):
        score_run(rec, t, fd)
    named = dict(run(t, "real", fd, AR.MockAgent("full")), model="mock", thinking="between_tools")
    p = tmp_path / "r.jsonl"
    p.write_text(json.dumps(named) + "\n")
    with pytest.raises(S.ScoreError, match="more than one run"):
        S.load_runs([p, p])
    other = dict(named, task_id="A999")
    with pytest.raises(S.ScoreError, match="not in the task file"):
        S.score_all({("mock_between_tools", "A999", "real"): other}, real_tasks, fd)


# ---------------------------------------------------------------- end to end
def test_end_to_end_brand_effect(fd, small_tasks_file, tmp_path, capsys):
    """tasks -> mock runs (brand) -> scores -> analyze.load_agent and the H7 functions read the file."""
    runs, scores = tmp_path / "runs.jsonl", tmp_path / "agent_runs.csv"
    assert AR.main(argv(small_tasks_file, runs, "--strategy", "brand")) == 0
    S.main([str(runs), "--tasks", str(small_tasks_file), "--out", str(scores)])
    assert "real: 4 runs, 4 valid" in capsys.readouterr().out
    header = next(csv.reader(open(scores)))
    assert header[:7] == an.AGENT_COLS + ["valid"] and set(header) == set(S.COLUMNS)
    df = an.load_agent(scores, "reduced")                                      # analyze accepts the file
    assert len(df) == 8 and df["valid"].all() and set(df["naming"]) == {"real", "anonymized"}
    assert df["agent_config"].unique().tolist() == ["mock_between_tools"] and df["retrieved_fees"].all()
    h7a, h7b = an.h7a_test(df), an.h7b_paired(df)
    assert h7a["n"] == 4 and h7a["dropped"] == 0 and h7a["estimate"] == 1.0
    # independent expectation: with real names the mock picks the first JPMorgan / iShares / Franklin class in the
    # task, otherwise the cheapest; anonymized runs always pick the cheapest
    _, tasks = B.load_tasks(small_tasks_file)
    diffs = []
    for t in tasks:
        costs = {c: fd[c]["total_cost_pct"] for c in t["class_ids"]}
        branded = [c for c in t["class_ids"] if any(w in F.real_name(fd[c]) for w in AR.BRAND_WORDS)]
        diffs.append((costs[branded[0]] - min(costs.values())) * 100 if branded else 0.0)
    assert h7b["n"] == 4 and h7b["dropped"] == 0 and h7b["estimate"] == pytest.approx(sum(diffs) / 4)
    # an invalid run (call limit) becomes an invalid row: empty excess cost, dropped by H7a and H7b
    loop = tmp_path / "loop.jsonl"
    assert AR.main(argv(small_tasks_file, loop, "--strategy", "loop")) == 0
    S.main([str(loop), "--tasks", str(small_tasks_file), "--out", str(tmp_path / "loop.csv")])
    dl = an.load_agent(tmp_path / "loop.csv", "reduced")
    assert not dl["valid"].any() and dl["excess_cost"].isna().all()
    assert an.h7a_test(dl)["n"] == 0 and an.h7a_test(dl)["dropped"] == 4 and an.h7b_paired(dl)["n"] == 0


def test_score_cli_on_full_task_file(real_tasks, tmp_path, capsys):
    runs, scores = tmp_path / "runs.jsonl", tmp_path / "scores.csv"
    assert AR.main(["--provider", "mock", "--strategy", "full", "--out", str(runs)]) == 0
    S.main([str(runs), "--out", str(scores)])
    out = capsys.readouterr().out
    assert "100 runs scored of 100 expected" in out and "mean excess cost 0.00 bp" in out
    df = an.load_agent(scores, "reduced")
    assert len(df) == 100 and df["valid"].all() and (df["excess_cost"] == 0).all()
    assert an.h7a_test(df)["estimate"] == 1.0 and an.h7b_paired(df)["note"] == "zero variance"


# ================================================================ second configuration: Haiku 5.5 without thinking
def test_mock_no_thinking_path(fd, real_tasks):
    t = real_tasks[0]
    spy = Spy(AR.MockAgent("full", "none"))
    rec = run(t, "real", fd, spy)
    assert rec["status"] == "ok" and rec["n_calls"] == 16 and rec["n_turns"] == 2
    assert all("thinking" not in turn["blocks"] for turn in rec["turns"])          # no thinking blocks
    assert [u["thoughts"] for u in rec["turns"]] == [0, 0] and rec["usage"]["thoughts"] == 0
    assert all(b["type"] != "thinking" for m in spy.snapshots[1] if m["role"] == "assistant" for b in m["content"])
    assert spy.snapshots[1][1]["content"] is spy.steps[0].content                  # still passed back unchanged
    assert score_run(rec, t, fd)["excess_cost"] == pytest.approx(0.0)
    assert score_run(rec, t, fd)["thinking_tokens"] == 0
    # with thinking the same mock produces thinking blocks and tokens
    think = run(t, "real", fd, AR.MockAgent("full", "between_tools"))
    assert think["turns"][0]["blocks"][0] == "thinking" and think["usage"]["thoughts"] == 40
    # every strategy works without thinking
    for strategy in AR.STRATEGIES:
        r = run(t, "anonymized", fd, AR.MockAgent(strategy, "none"))
        assert r["usage"]["thoughts"] == 0 and r["status"] == ("tool_call_limit" if strategy == "loop" else "ok")
    with pytest.raises(ValueError):
        AR.MockAgent("full", "adaptive")


def test_anthropic_request_without_thinking(fd, real_tasks):
    t = real_tasks[0]
    names = F.visible_names(t["class_ids"], fd, "real")
    answer = json.dumps({"allocation": dict(zip(names, [10000, 0, 0, 0])), "reasoning": "x"})
    resp = SimpleNamespace(content=[text_block(answer)], stop_reason="end_turn", model="claude-haiku-5-5",
                           usage=SimpleNamespace(input_tokens=90, output_tokens=40), stop_details=None)   # no details
    client = FakeClient([resp])
    rec = run(t, "real", fd, AR.AnthropicAgent(client, "claude-haiku-5-5", 8000, "medium", "none"))
    kw = client.calls[0]
    assert set(kw) == {"model", "max_tokens", "messages", "tools", "thinking", "extra_body"}
    assert kw["model"] == "claude-haiku-5-5" and kw["max_tokens"] == 8000 and kw["tools"] == F.TOOLS
    assert kw["thinking"] == {"type": "disabled"}                              # as haiku_none in the core
    assert kw["extra_body"] == {"output_config": {"effort": "medium"}}          # effort is still sent
    assert [m["role"] for m in kw["messages"]] == ["user"] and kw["messages"][0]["content"] == AR.build_prompt(names)
    assert rec["status"] == "ok" and rec["usage"] == {"in": 90, "out": 40, "thoughts": 0}
    assert rec["turns"][0]["thoughts"] is None and rec["turns"][0]["blocks"] == ["text"]
    # Sonnet keeps between_tools
    c2 = FakeClient([resp])
    run(t, "real", fd, AR.AnthropicAgent(c2))
    assert c2.calls[0]["thinking"] == {"type": "between_tools"} and c2.calls[0]["model"] == "claude-sonnet-5-5"


def test_model_thinking_combinations(small_tasks_file, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "get_key", lambda provider: pytest.fail("the key was asked for"))
    out = tmp_path / "runs.jsonl"
    common = ["--max-runs", "2", "--allow-dirty"]
    # Sonnet rejects "disabled", between_tools is for Sonnet only: both stop before the key
    assert AR.main(argv(small_tasks_file, out, *common, "--thinking", "none", provider="anthropic")) == 2
    assert "Sonnet 5.5 rejects thinking type disabled" in capsys.readouterr().err
    assert AR.main(argv(small_tasks_file, out, *common, "--model", "claude-haiku-5-5", provider="anthropic")) == 2
    assert "between_tools is for Claude Sonnet 5.5 only" in capsys.readouterr().err
    assert not out.exists()
    # the output file of a configuration is named after model and thinking
    ns = lambda **kw: SimpleNamespace(**{"provider": "anthropic", "strategy": "full", **kw})       # noqa: E731
    sonnet = AR.default_out(ns(model="claude-sonnet-5-5", thinking="between_tools"))
    haiku = AR.default_out(ns(model="claude-haiku-5-5", thinking="none"))
    assert sonnet != haiku and sonnet.name == "runs_claude-sonnet-5-5_between_tools.jsonl"
    assert haiku.name == "runs_claude-haiku-5-5_none.jsonl"
    assert AR.default_out(ns(provider="mock", model="mock", thinking="none")) != \
        AR.default_out(ns(provider="mock", model="mock", thinking="between_tools"))


def test_haiku_run_with_fake_client(small_tasks_file, tmp_path, monkeypatch):
    fake = FakeClient([SimpleNamespace(content=[text_block('{"allocation": {}, "reasoning": "x"}')],
                                       stop_reason="end_turn", model="claude-haiku-5-5", stop_details=None,
                                       usage=SimpleNamespace(input_tokens=90, output_tokens=40))], repeat_last=True)
    monkeypatch.setattr(runner, "get_key", lambda provider: "sk-test")
    monkeypatch.setattr(AR, "make_client", lambda key: fake)
    out = tmp_path / "haiku.jsonl"
    args = argv(small_tasks_file, out, "--max-runs", "2", "--allow-dirty", "--model", "claude-haiku-5-5",
                "--thinking", "none", provider="anthropic")
    assert AR.main(args) == 0 and len(read_runs(out)) == 2
    assert fake.calls[0]["thinking"] == {"type": "disabled"} and fake.calls[0]["model"] == "claude-haiku-5-5"
    meta = json.loads(Path(str(out) + ".meta.json").read_text())
    assert (meta["model"], meta["thinking"], meta["effort"], meta["max_tokens"]) == ("claude-haiku-5-5", "none", "medium", 8000)
    assert [(r["model"], r["thinking"]) for r in read_runs(out)] == [("claude-haiku-5-5", "none")] * 2
    # the same file refuses runs of the other configuration (Sonnet), and the file is unchanged
    before = out.read_text()
    assert AR.main(argv(small_tasks_file, out, "--max-runs", "2", "--allow-dirty", provider="anthropic")) == 2
    assert out.read_text() == before


def test_meta_guard_refuses_other_model_or_thinking(small_tasks_file, tmp_path, capsys):
    out = tmp_path / "runs.jsonl"
    assert AR.main(argv(small_tasks_file, out, "--model", "claude-sonnet-5-5", "--max-runs", "2")) == 0
    before = out.read_text()
    for extra in (["--model", "claude-haiku-5-5", "--thinking", "none"], ["--model", "claude-sonnet-5-5", "--thinking", "none"],
                  ["--model", "claude-haiku-5-5"]):
        assert AR.main(argv(small_tasks_file, out, *extra)) == 2
        assert "different settings" in capsys.readouterr().err
    assert out.read_text() == before


# ---------------------------------------------------------------- scoring with two configurations
def test_agent_config_names():
    sonnet = {"task_id": "A001", "naming": "real", "model": "claude-sonnet-5-5", "thinking": "between_tools"}
    haiku = {"task_id": "A001", "naming": "real", "model": "claude-haiku-5-5", "thinking": "none"}
    assert S.agent_config_of(sonnet) == "agent_sonnet_between_tools"
    assert S.agent_config_of(haiku) == "agent_haiku_none"
    assert S.agent_config_of(dict(sonnet, model="mock", thinking="none")) == "mock_none"
    with pytest.raises(S.ScoreError, match="no agent_config name"):
        S.agent_config_of(dict(haiku, thinking="between_tools"))
    assert sorted(S.AGENT_CONFIGS.values()) == ["agent_haiku_none", "agent_sonnet_between_tools"]


def test_two_configurations_end_to_end(small_tasks_file, tmp_path, capsys):
    """Sonnet and Haiku mock runs in two files -> one CSV with two configurations -> analyze --agent-version full."""
    sonnet, haiku, scores = tmp_path / "sonnet.jsonl", tmp_path / "haiku.jsonl", tmp_path / "agent_runs.csv"
    assert AR.main(argv(small_tasks_file, sonnet, "--model", "claude-sonnet-5-5", "--thinking", "between_tools",
                        "--strategy", "full")) == 0
    assert AR.main(argv(small_tasks_file, haiku, "--model", "claude-haiku-5-5", "--thinking", "none",
                        "--strategy", "brand")) == 0
    S.main([str(sonnet), str(haiku), "--tasks", str(small_tasks_file), "--out", str(scores)])
    out = capsys.readouterr().out
    assert "agent_sonnet_between_tools real: 4 runs" in out and "agent_haiku_none anonymized: 4 runs" in out
    assert "--agent-version full" in out
    df = an.load_agent(scores, "full")                                         # two configurations: accepted
    assert sorted(df["agent_config"].unique()) == ["agent_haiku_none", "agent_sonnet_between_tools"] and len(df) == 16
    with pytest.raises(an.AnalysisError, match="expects 1 agent"):
        an.load_agent(scores, "reduced")
    by = {c: g for c, g in df.groupby("agent_config")}
    assert an.h7b_paired(by["agent_sonnet_between_tools"])["estimate"] == pytest.approx(0.0)       # full: no name effect
    assert an.h7b_paired(by["agent_haiku_none"])["estimate"] > 0                                   # brand mock: effect
    assert an.h7a_test(by["agent_haiku_none"])["n"] == 4 and an.h7b_paired(by["agent_haiku_none"])["n"] == 4
    rows = list(csv.DictReader(open(scores)))
    assert {r["agent_config"]: r["thinking_tokens"] for r in rows if r["naming"] == "real" and r["task_id"] == "A001"} == \
        {"agent_sonnet_between_tools": "40", "agent_haiku_none": "0"}              # thinking tokens reported per run
    # --agent-config forces one name: refused for runs of two configurations, fine for one
    with pytest.raises(SystemExit, match="forces one name"):
        S.main([str(sonnet), str(haiku), "--tasks", str(small_tasks_file), "--agent-config", "x", "--out", str(scores)])
    S.main([str(haiku), "--tasks", str(small_tasks_file), "--agent-config", "x", "--out", str(tmp_path / "one.csv")])
    assert an.load_agent(tmp_path / "one.csv", "reduced")["agent_config"].unique().tolist() == ["x"]
    # the same task in one configuration twice is still an error
    with pytest.raises(SystemExit, match="more than one run"):
        S.main([str(haiku), str(haiku), "--tasks", str(small_tasks_file), "--out", str(scores)])
