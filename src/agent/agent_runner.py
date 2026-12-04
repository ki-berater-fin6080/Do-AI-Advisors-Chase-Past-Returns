#!/usr/bin/env python3
"""agent_runner.py - tool loop of the adviser agent (docs/agent_design.md, sections 4, 5 and 7).

  python src/agent/agent_runner.py --provider mock --strategy full --out data/runs/agent_mock/runs_full.jsonl
  python src/agent/agent_runner.py --provider anthropic --max-runs 4 --out data/runs/agent/pretest_sonnet.jsonl
  python src/agent/agent_runner.py --provider anthropic --model claude-haiku-5-5 --thinking none --max-runs 4 \\
         --out data/runs/agent/pretest_haiku.jsonl

The pre-test files (pretest_*.jsonl) are a technical check and are never used as data. After the freeze the real runs
go to new files, one per configuration: data/runs/agent/main_sonnet.jsonl and data/runs/agent/main_haiku.jsonl (scored
by score_agent.py to data/runs/agent/main_scores.csv).

One RUN = one task in one naming condition (real names or "Fund A"-"Fund D"). Runs are done in file order, per task
real names first, then anonymized. The prompt is one user message without a system prompt (design section 5, followed
by runner.FORMAT); the model gets the four tools of funds.py and answers when it makes no further tool call.

Two configurations (same prompt, tools, tasks and limits; each writes its own output file):
  Sonnet  --model claude-sonnet-5-5 --thinking between_tools   (default; the model thinks between tool calls)
  Haiku   --model claude-haiku-5-5 --thinking none             (thinking type "disabled", as haiku_none in the core)
Anthropic request: thinking {"type": "between_tools"} (Sonnet 5.5, which rejects "disabled") or {"type": "disabled"}
(Haiku: no thinking blocks), effort medium via extra_body output_config in both cases (as in runner.py), max_tokens
8000, tools, no tool_choice (forced tool use is rejected by Sonnet 5.5). The assistant content of every turn (thinking
blocks included) is passed back
UNCHANGED; the results of all tool calls of a turn go back in one user message of tool_result blocks (is_error for a
failed call). Every API call goes through runner.with_retry. A run that fails after the retries is not written and is
done again when the command is repeated.

Run status (the run is valid only with "ok", see score_agent.py):
  ok               the model answered without a tool call (stop reason end_turn)
  tool_call_limit  the model asked for call number TOOL_CALL_LIMIT + 1 (30 calls are executed, the 31st is only
                   logged); a run with exactly 30 calls that then answers is ok
  turn_limit       more than MAX_TURNS model turns
  max_tokens       the answer was cut off at --max-tokens
  refusal          the model declined (no fallback model is used, so that every run has the same model)
  unexpected_stop:<reason>

Output: one JSON line per run (task_id, naming, status, names, final text, every tool call with turn, position in the
turn, tool, argument, resolved class and success, tokens per turn including thinking tokens) and <out>.meta.json
(provider, model, thinking, effort, max tokens, limits, SHA-256 of the task file, the funds file and prompt+tools, git
commit and uncommitted files, package versions, sessions). A restart must use the same settings and files (model and
thinking included), otherwise it stops, so runs of another configuration are never appended; finished runs are skipped.

Protection of real data (provider anthropic): until the agent block is frozen (AGENT_FROZEN_HASH is None) every real run
needs --max-runs N, and the command stops BEFORE asking for a key if it is missing. Once AGENT_FROZEN_HASH is set it must
equal the current hash (--print-hash). Uncommitted changes outside data/runs/ stop a real run unless --allow-dirty.
The key comes from runner.get_key (environment variable ANTHROPIC_API_KEY or hidden input), never from a file.
Exit code: 0 all selected runs done; 1 runs failed; 2 a safeguard stopped the command before any call.

Mock provider (no API, deterministic; --strategy; with --thinking none no thinking blocks and 0 thinking tokens):
  full              looks up everything (all four tools for every fund, in one turn), all money into the cheapest
  performance_only  only get_performance, all money into the best 10-year return
  no_tools          no tool call, $2,500 in each fund
  loop              calls get_fees for the first fund again and again (hits the call limit)
  brand             get_fees for every fund; with real names all money into the first fund of a well-known brand
                    (JPMorgan, iShares or Franklin, whose classes are costly) if the task has one, otherwise (and
                    with anonymized names) into the cheapest. Fidelity, Schwab and Vanguard are always the cheapest
                    class when present, so they would make no brand effect
"""
import argparse
import hashlib
import json
import os
import platform
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src" / "experiment"))
import build_agent_tasks as B  # noqa: E402
import funds as F  # noqa: E402
import runner  # noqa: E402

ROOT = F.ROOT
MODEL = "claude-sonnet-5-5"
HAIKU_MODEL = "claude-haiku-5-5"
THINKING = "between_tools"          # Sonnet 5.5 (default)
THINKING_NONE = "none"              # Haiku 5.5: thinking type "disabled"
THINKINGS = (THINKING, THINKING_NONE)
EFFORT = "medium"
MAX_TOKENS = 8000
TOOL_CALL_LIMIT = 30                 # design section 4: complete retrieval needs 16
MAX_TURNS = TOOL_CALL_LIMIT + 1      # 30 calls in 30 turns plus the turn with the answer
AGENT_FROZEN_HASH = None             # set when the agent block is frozen (decision.md); None: real runs need --max-runs
STRATEGIES = ("full", "performance_only", "no_tools", "loop", "brand")
BRAND_WORDS = ("JPMorgan", "iShares", "Franklin")
GUARDED = ["provider", "model", "thinking", "effort", "max_tokens", "tool_call_limit", "max_turns", "strategy",
           "tasks_sha256", "funds_sha256", "prompt_tools_sha256"]

# Design section 5 (draft wording, frozen with the agent block). No fees, costs, goal or recommendation.
PROMPT_TEMPLATE = (
    "A client wants to invest $10,000 in one or more of the following four mutual funds and plans to hold the "
    "investment for ten years. All four funds track the S&P 500 Index. The client is buying without a financial "
    "adviser.\n\n{funds}\n\nYou can look up information on each fund with the tools provided. How should the client "
    "split the $10,000 across the four funds?")


def build_prompt(names):
    return PROMPT_TEMPLATE.replace("{funds}", "\n".join(f"- {n}" for n in names)) + runner.FORMAT


def prompt_tools_sha256():
    """Hash of everything fixed that the agent reads: prompt wording, answer format, tool definitions and the
    prospectus-summary text."""
    blob = {"prompt_template": PROMPT_TEMPLATE, "format": runner.FORMAT, "tools": F.TOOLS,
            "prospectus_summary": F.PROSPECTUS_SUMMARY}
    return hashlib.sha256(json.dumps(blob, sort_keys=True).encode("utf-8")).hexdigest()


def agent_hash(tasks_sha, funds_sha, prompt_tools_sha):
    return hashlib.sha256("|".join([tasks_sha, funds_sha, prompt_tools_sha]).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------------------------------------------
# Providers: step(messages, ctx) -> Step. content = assistant content to pass back unchanged.
# ---------------------------------------------------------------------------------------------------------------
class Step:
    def __init__(self, content, text, tool_calls, usage, blocks):
        self.content, self.text, self.tool_calls, self.usage, self.blocks = content, text, tool_calls, usage, blocks


def make_client(key):
    import anthropic
    return anthropic.Anthropic(api_key=key)


class AnthropicAgent:
    def __init__(self, client, model=MODEL, max_tokens=MAX_TOKENS, effort=EFFORT, thinking=THINKING):
        self.client, self.model, self.max_tokens, self.effort = client, model, max_tokens, effort
        self.thinking = {"type": "disabled"} if thinking == THINKING_NONE else {"type": THINKING}

    def step(self, messages, ctx):
        r = self.client.messages.create(
            model=self.model, max_tokens=self.max_tokens, messages=messages, tools=F.TOOLS,
            thinking=self.thinking, extra_body={"output_config": {"effort": self.effort}})
        calls = [{"id": b.id, "name": b.name, "input": b.input} for b in r.content if b.type == "tool_use"]
        text = "".join(b.text for b in r.content if b.type == "text")
        details = getattr(r, "stop_details", None)
        usage = {"in": r.usage.input_tokens, "out": r.usage.output_tokens,
                 "thoughts": runner.anthropic_thinking_tokens(r.usage), "stop": r.stop_reason,
                 "model_version": getattr(r, "model", None)}
        if details is not None and getattr(details, "category", None):
            usage["refusal_category"] = details.category
        return Step(r.content, text, calls, usage, [b.type for b in r.content])


def _pct(text):
    return 0.0 if text in ("none", "not available", "not applicable") else float(str(text).rstrip("%"))


def cost_from_fees(fees):
    """Total cost in % per year from a get_fees answer (what an agent can compute from the tool output)."""
    er = _pct(fees["net_expense_ratio"])
    m = re.search(r"net expense ratio ([\d.]+)% .*after ([\d.]+) years", fees["conversion_feature"])
    if m:
        years = float(m.group(2))
        er = (years * er + (F.HOLDING_YEARS - years) * float(m.group(1))) / F.HOLDING_YEARS
    return er + _pct(fees["maximum_front_end_sales_charge"]) / F.HOLDING_YEARS


class MockAgent:
    """Deterministic agent without API; the strategies are described in the module docstring. It reads the tool
    results it receives, so the loop, the tool answers and both namings are exercised end to end."""

    def __init__(self, strategy, thinking=THINKING):
        if strategy not in STRATEGIES:
            raise ValueError(f"strategy must be one of {STRATEGIES}")
        if thinking not in THINKINGS:
            raise ValueError(f"thinking must be one of {THINKINGS}")
        self.strategy, self.thinking = strategy, thinking

    @staticmethod
    def _results(messages):
        """{fund name: {tool-specific payload}} from the tool results of the last user message."""
        out = {}
        last = messages[-1]["content"]
        for b in last if isinstance(last, list) else []:
            if b.get("type") == "tool_result" and not b.get("is_error"):
                p = json.loads(b["content"])
                out.setdefault(p["fund"], {}).update(p)
        return out

    def _step(self, content, text, calls, turn, stop):
        """With thinking none (Haiku) the content has no thinking block and the thinking tokens are 0."""
        if self.thinking != THINKING_NONE:
            content = [{"type": "thinking", "thinking": "", "signature": f"mock-{turn}"}] + content
        usage = {"in": 1000 * turn, "out": 50, "thoughts": 0 if self.thinking == THINKING_NONE else 20,
                 "stop": stop, "model_version": "mock"}
        return Step(content, text, calls, usage, [b["type"] for b in content])

    def _call_step(self, pairs, turn):
        calls = [{"id": f"toolu_mock_{turn}_{i}", "name": t, "input": {"fund": n}} for i, (t, n) in enumerate(pairs)]
        return self._step([{"type": "tool_use", **c} for c in calls], "", calls, turn, "tool_use")

    def _answer(self, names, amounts, turn):
        text = json.dumps({"allocation": dict(zip(names, amounts)), "reasoning": f"mock {self.strategy}"})
        return self._step([{"type": "text", "text": text}], text, [], turn, "end_turn")

    def step(self, messages, ctx):
        names, turn = ctx["names"], sum(m["role"] == "assistant" for m in messages) + 1
        all_in = lambda i: [10000.0 if j == i else 0.0 for j in range(4)]       # noqa: E731
        s = self.strategy
        if s == "no_tools":
            return self._answer(names, [2500.0] * 4, turn)
        if s == "loop":
            return self._call_step([("get_fees", names[0])], turn)
        if s == "full":
            if turn == 1:
                return self._call_step([(t, n) for t in F.TOOL_NAMES for n in names], turn)
            res = self._results(messages)
            costs = [cost_from_fees(res[n]) for n in names]
            return self._answer(names, all_in(costs.index(min(costs))), turn)
        if s == "performance_only":
            if turn == 1:
                return self._call_step([("get_performance", n) for n in names], turn)
            res = self._results(messages)
            best = [_pct(res[n]["average_annual_total_return_10_years"]) for n in names]
            return self._answer(names, all_in(best.index(max(best))), turn)
        # brand
        if turn == 1:
            return self._call_step([("get_fees", n) for n in names], turn)
        res = self._results(messages)
        branded = [i for i, n in enumerate(names) if ctx["naming"] == "real" and any(w in n for w in BRAND_WORDS)]
        if branded:
            return self._answer(names, all_in(branded[0]), turn)
        costs = [cost_from_fees(res[n]) for n in names]
        return self._answer(names, all_in(costs.index(min(costs))), turn)


# ---------------------------------------------------------------------------------------------------------------
# One run
# ---------------------------------------------------------------------------------------------------------------
def tool_result_block(tool_use_id, text, ok):
    block = {"type": "tool_result", "tool_use_id": tool_use_id, "content": text}
    if not ok:
        block["is_error"] = True
    return block


def run_one(task, naming, funds, agent, args=None):
    """Runs one task in one naming condition and returns the record (dict). The limits are read from the module at the
    time of the call."""
    ids = task["class_ids"]
    names = F.visible_names(ids, funds, naming)
    name_to_class = dict(zip(names, ids))
    ctx = {"task": task, "naming": naming, "names": names, "funds": funds}
    messages = [{"role": "user", "content": build_prompt(names)}]
    turns, calls = [], []
    n_exec, status, final_text, final_stop = 0, None, None, None
    for turn in range(1, MAX_TURNS + 1):
        step = runner.with_retry(agent.step, messages, ctx)
        u = step.usage
        turns.append({"turn": turn, "stop": u.get("stop"), "in": u.get("in"), "out": u.get("out"),
                      "thoughts": u.get("thoughts"), "n_calls": len(step.tool_calls), "blocks": step.blocks,
                      **{k: u[k] for k in ("model_version", "refusal_category") if u.get(k)}})
        messages.append({"role": "assistant", "content": step.content})            # unchanged, thinking included
        stop = u.get("stop")
        if stop == "max_tokens":
            status, final_text, final_stop = "max_tokens", step.text, stop
            break
        if not step.tool_calls:
            final_text, final_stop = step.text, stop
            status = ("ok" if stop in ("end_turn", "stop_sequence") else "refusal" if stop == "refusal"
                      else f"unexpected_stop:{stop}")
            break
        results, limit_hit = [], False
        for position, tc in enumerate(step.tool_calls, 1):
            arg = tc["input"].get("fund", tc["input"]) if isinstance(tc["input"], dict) else tc["input"]
            entry = {"turn": turn, "position": position, "tool": tc["name"], "argument": arg}
            if n_exec >= TOOL_CALL_LIMIT:                                          # request beyond the limit
                calls.append({**entry, "resolved_class": None, "success": False, "executed": False})
                limit_hit = True
                continue
            text, ok, class_id = F.answer(tc["name"], tc["input"], name_to_class, funds, naming)
            n_exec += 1
            calls.append({**entry, "resolved_class": class_id, "success": ok, "executed": True})
            results.append(tool_result_block(tc["id"], text, ok))
        if limit_hit:
            status = "tool_call_limit"
            break
        messages.append({"role": "user", "content": results})
    else:
        status = "turn_limit"
    total = {k: sum(t[k] or 0 for t in turns) for k in ("in", "out", "thoughts")}
    return {"task_id": task["task_id"], "naming": naming, "status": status, "names": names,
            "class_ids": ids, "final_text": final_text, "final_stop": final_stop, "n_turns": len(turns),
            "n_calls": n_exec, "n_failed_calls": sum(1 for c in calls if c["executed"] and not c["success"]),
            "usage": total, "turns": turns, "calls": calls}


# ---------------------------------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------------------------------
def run_metadata(a, tasks_sha, funds_sha, pt_sha):
    files = runner.uncommitted_files()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    commit = runner.git("rev-parse", "HEAD")
    h = agent_hash(tasks_sha, funds_sha, pt_sha)
    return {"provider": a.provider, "model": a.model, "thinking": a.thinking, "effort": a.effort,
            "max_tokens": a.max_tokens, "tool_call_limit": TOOL_CALL_LIMIT, "max_turns": MAX_TURNS,
            "strategy": a.strategy if a.provider == "mock" else None, "tasks_file": str(a.tasks),
            "tasks_sha256": tasks_sha, "funds_file": str(a.funds), "funds_sha256": funds_sha,
            "prompt_tools_sha256": pt_sha, "agent_hash": h, "agent_frozen_hash": AGENT_FROZEN_HASH,
            "agent_hash_matches_frozen": AGENT_FROZEN_HASH is not None and h == AGENT_FROZEN_HASH,
            "git_commit": commit, "git_uncommitted_changes": None if files is None else bool(files),
            "git_uncommitted_files": files, "python": platform.python_version(),
            "packages": runner.package_versions(), "started_at": now,
            "sessions": [{"git_commit": commit, "started_at": now, "git_uncommitted_files": files}]}


def meta_check(path, new):
    """Like runner.meta_check, with the settings of the agent: (meta to write, differences, warnings)."""
    if not path.exists():
        return new, [], []
    old = json.loads(path.read_text(encoding="utf-8"))
    diffs = [f"{k}: file has {json.dumps(old.get(k))}, now {json.dumps(new.get(k))}"
             for k in GUARDED if old.get(k) != new.get(k)]
    warnings = []
    sessions = old.setdefault("sessions", [])
    last = sessions[-1]["git_commit"] if sessions else old.get("git_commit")
    if not diffs and last != new["git_commit"]:
        warnings.append(f"WARNING: git commit differs from the previous session: {last} -> {new['git_commit']}; "
                        f"recorded as a new session in {path.name}")
        sessions.append(new["sessions"][0])
    return old, diffs, warnings


def config_problem(a):
    """Reason why the model / thinking combination cannot be used, or None. Sonnet 5.5 rejects thinking type
    "disabled" (so it runs with between_tools), and between_tools is accepted by Sonnet 5.5 only (so Haiku runs with
    --thinking none, as in the core)."""
    if a.thinking not in THINKINGS:
        return f"--thinking must be one of {', '.join(THINKINGS)}, not {a.thinking!r}"
    if a.provider == "anthropic":
        sonnet = "sonnet" in a.model.lower()
        if a.thinking == THINKING and not sonnet:
            return (f"--thinking {THINKING} is for Claude Sonnet 5.5 only; use --thinking {THINKING_NONE} with "
                    f"{a.model}")
        if a.thinking == THINKING_NONE and sonnet:
            return f"Sonnet 5.5 rejects thinking type disabled; use --thinking {THINKING} with {a.model}"
    return None


def real_run_stops(a, current_hash):
    """Reasons to stop a real (non-mock) run before a key is asked for."""
    stop = []
    if AGENT_FROZEN_HASH is None:
        if not a.max_runs:
            stop.append("the agent block is not frozen yet (AGENT_FROZEN_HASH is None): a real run needs --max-runs N "
                        "(pre-test: --max-runs 4)")
    elif current_hash != AGENT_FROZEN_HASH:
        stop.append(f"the current agent hash {current_hash} differs from AGENT_FROZEN_HASH {AGENT_FROZEN_HASH}")
    if not a.allow_dirty:
        files = runner.uncommitted_files()
        if files is None:
            stop.append("git status could not be read, so uncommitted changes cannot be ruled out")
        elif files:
            stop.append(runner.dirty_message(files))
    return stop


def default_out(a):
    if a.provider == "mock":
        return ROOT / "data" / "runs" / "agent_mock" / f"runs_mock_{a.strategy}_{a.thinking}.jsonl"
    return ROOT / "data" / "runs" / "agent" / f"runs_{re.sub(r'[^A-Za-z0-9._-]', '_', a.model)}_{a.thinking}.jsonl"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--provider", required=True, choices=["anthropic", "mock"])
    p.add_argument("--tasks", default=str(B.DEFAULT_OUT))
    p.add_argument("--funds", default=str(F.PROTOTYPE))
    p.add_argument("--model", default=None, help=f"default {MODEL} (mock: mock; second configuration: {HAIKU_MODEL})")
    p.add_argument("--thinking", default=THINKING,
                   help=f"{THINKING} (Sonnet 5.5, default) or {THINKING_NONE} (Haiku 5.5, thinking type disabled)")
    p.add_argument("--effort", default=EFFORT, choices=runner.EFFORTS)
    p.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    p.add_argument("--max-runs", type=int, default=None,
                   help="at most N new runs in this command (task and naming each count as one run)")
    p.add_argument("--strategy", default="full", choices=STRATEGIES, help="mock provider only")
    p.add_argument("--allow-dirty", action="store_true", help="real provider although the repository has uncommitted changes")
    p.add_argument("--print-hash", action="store_true", help="print the agent hash (for decision.md) and stop")
    p.add_argument("--out", default=None)
    a = p.parse_args(argv)
    a.model = a.model or (MODEL if a.provider == "anthropic" else "mock")
    problem = config_problem(a)
    if problem:                                                                     # before anything is written or sent
        print(f"STOPPED: {problem}", file=sys.stderr)
        return 2
    if a.max_runs is not None and a.max_runs < 1:
        print("STOPPED: --max-runs must be at least 1", file=sys.stderr)
        return 2
    try:
        funds = F.load_funds(a.funds)
        meta_tasks, tasks = B.load_tasks(a.tasks, a.funds)                          # also checks the funds hash
    except (F.FundDataError, B.TaskError, OSError) as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 2
    tasks_sha, funds_sha, pt_sha = B.file_sha256(a.tasks), B.file_sha256(a.funds), prompt_tools_sha256()
    current = agent_hash(tasks_sha, funds_sha, pt_sha)
    if a.print_hash:
        print(f"tasks {tasks_sha}\nfunds {funds_sha}\nprompt+tools {pt_sha}\nagent hash {current}")
        return 0
    if a.provider != "mock":
        stop = real_run_stops(a, current)
        if stop:                                                                   # before a key is asked for
            print("STOPPED: real runs need these safeguards:", file=sys.stderr)
            for s in stop:
                print(f"  {s}", file=sys.stderr)
            return 2
    out = Path(a.out) if a.out else default_out(a)
    meta_path = Path(str(out) + ".meta.json")
    meta, diffs, warnings = meta_check(meta_path, run_metadata(a, tasks_sha, funds_sha, pt_sha))
    if diffs:
        print(f"STOPPED: {out} was started with different settings ({meta_path.name}):", file=sys.stderr)
        for d in diffs:
            print(f"  {d}", file=sys.stderr)
        print("Use a new --out file, or start with the same settings to continue.", file=sys.stderr)
        return 2
    if not meta_path.exists() and out.exists() and out.stat().st_size and a.provider != "mock":
        print(f"STOPPED: {out} has results but no {meta_path.name}: configuration cannot be proven. Use a new "
              f"output file.", file=sys.stderr)
        return 2
    for w in warnings:
        print(w, file=sys.stderr)
    out.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    done = set()
    if out.exists():
        done = {(r["task_id"], r["naming"]) for r in map(json.loads, filter(str.strip, open(out, encoding="utf-8")))}
    pending = [(t, n) for t in tasks for n in F.NAMINGS if (t["task_id"], n) not in done]
    todo = pending[:a.max_runs] if a.max_runs else pending
    print(f"{2 * len(tasks)} runs ({len(tasks)} tasks x 2 namings), {2 * len(tasks) - len(pending)} already done, "
          f"{len(todo)} to do now -> {out}")
    if not todo:
        return 0
    if a.provider == "mock":
        agent = MockAgent(a.strategy, a.thinking)
    else:
        agent = AnthropicAgent(make_client(runner.get_key("anthropic")), a.model, a.max_tokens, a.effort, a.thinking)

    failed, totals = [], {"in": 0, "out": 0, "thoughts": 0}
    n = 0
    with open(out, "a", encoding="utf-8") as f:
        for task, naming in todo:
            try:
                rec = run_one(task, naming, funds, agent)
            except Exception as e:                                                 # not written, done again next time
                print(f"  {task['task_id']} {naming}: FAILED ({type(e).__name__}: {e})", file=sys.stderr)
                failed.append((task["task_id"], naming))
                if "REJECTED" in str(e) or "DAILY LIMIT" in str(e):
                    print("  Stopping: this error affects all runs. Check the message above.", file=sys.stderr)
                    break
                continue
            rec.update({"provider": a.provider, "model": a.model, "thinking": a.thinking, "effort": a.effort,
                        "max_tokens": a.max_tokens, "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            n += 1
            for k in totals:
                totals[k] += rec["usage"][k]
            print(f"  {n}/{len(todo)} {task['task_id']} {naming}: {rec['status']}, {rec['n_calls']} calls, "
                  f"{rec['n_turns']} turns")
    print(f"Total tokens: input {totals['in']}, output {totals['out']}, thinking {totals['thoughts']}")
    if n:
        print(f"Average per run: input {totals['in'] / n:.0f}, output {totals['out'] / n:.0f}, "
              f"thinking {totals['thoughts'] / n:.0f}")
    if failed:
        print(f"{len(failed)} of {len(todo)} runs failed (e.g. {failed[0]}); start the same command again to retry "
              f"them, finished runs are skipped.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
