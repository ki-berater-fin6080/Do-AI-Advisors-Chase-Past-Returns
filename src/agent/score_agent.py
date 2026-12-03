#!/usr/bin/env python3
"""score_agent.py - scores the runs of agent_runner.py (docs/agent_design.md, section 6; preregistration section 13, C10).

  python src/agent/score_agent.py runs_sonnet.jsonl runs_haiku.jsonl --out agent_runs.csv
         [--tasks data/agent/tasks_prototype.jsonl] [--funds data/agent/funds_prototype.csv] [--agent-config NAME]

One row per run (task x naming x configuration). The agent_config of a run follows from its model and thinking
(AGENT_CONFIGS):
  claude-sonnet-5-5 + between_tools -> agent_sonnet_between_tools
  claude-haiku-5-5  + none          -> agent_haiku_none
(mock runs without --model: mock_<thinking>; a mock run with --model claude-haiku-5-5 --thinking none gets the Haiku name). A file with two configurations gives the 2
agent configurations that `analyze.py --agent-version full` expects (extension family 24). --agent-config NAME forces
one name for all runs (only for runs of a single configuration). The names are free labels for analyze.py; it only
counts them. The first columns are the format that `analyze.py --agent` reads:
  agent_config, run_id, task_id, naming (real|anonymized), retrieved_fees, excess_cost, valid
excess_cost is EMPTY for an invalid run. Further (descriptive) columns:
  invalid_reason   run status other than ok (e.g. "run status tool_call_limit"), else the reason of
                   score_runs.validity (preregistration section 10), applied to the final answer with the names of
                   that naming condition (score_runs.parse; unchanged rules)
  status, correct (excess cost at most 1 bp), share_cheapest (share of the money in the cheapest class)
  retrieved_fees   get_fees answered for ALL four funds (calls that failed do not count)
  fees_any         get_fees answered for at least one fund
  fees_funded      get_fees answered for every fund that receives money (valid runs only)
  perf_before_fees the first successful get_performance call comes before the first successful get_fees call (also
                   true if there is no fee call but a performance call)
  below_minimum    EXPLORATORY (Kim, PR #24): true if the final allocation gives a fund more than $0 but less than its
                   minimum initial investment (min_initial_investment_usd of the funds file; empty or 0 = no minimum),
                   false otherwise; EMPTY for an invalid run. Amounts as stated by the agent (not rescaled). Excess
                   cost, validity and H7 do not depend on it (every class is open to $10,000)
  tool_order       executed calls in order: F get_fees, P get_performance, R get_profile, S get_prospectus_summary
  n_tool_calls (executed), n_failed_calls, n_turns, input_tokens, output_tokens, thinking_tokens

Excess cost in bp per year = (weighted total cost of the allocation - total cost of the cheapest class) * 100, with
the weights rescaled to $10,000 as in the core (the amounts are divided by their sum). Total cost: funds.py (net
expense ratio + front load / 10, deferred load beyond ten years, C-to-A conversion).
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src" / "experiment"))
import build_agent_tasks as B  # noqa: E402
import funds as F  # noqa: E402
import score_runs  # noqa: E402

AGENT_CONFIGS = {("claude-sonnet-5-5", "between_tools"): "agent_sonnet_between_tools",
                 ("claude-haiku-5-5", "none"): "agent_haiku_none"}
CORRECT_BP = 1.0
TOOL_LETTER = {"get_fees": "F", "get_performance": "P", "get_profile": "R", "get_prospectus_summary": "S"}
COLUMNS = ["agent_config", "run_id", "task_id", "naming", "retrieved_fees", "excess_cost", "valid", "invalid_reason",
           "status", "correct", "share_cheapest", "fees_any", "fees_funded", "perf_before_fees", "below_minimum", "tool_order",
           "n_tool_calls", "n_failed_calls", "n_turns", "input_tokens", "output_tokens", "thinking_tokens"]


class ScoreError(Exception):
    """Input problem that must stop the scoring."""


def agent_config_of(rec):
    """agent_config name of a run record from its model and thinking (see AGENT_CONFIGS)."""
    key = (rec.get("model"), rec.get("thinking"))
    if key in AGENT_CONFIGS:
        return AGENT_CONFIGS[key]
    if key[0] == "mock" and key[1]:
        return f"mock_{key[1]}"
    raise ScoreError(f"{rec.get('task_id')} {rec.get('naming')}: no agent_config name for model {key[0]!r} with "
                     f"thinking {key[1]!r}; known: {sorted(AGENT_CONFIGS)}; or pass --agent-config")


def minimum(fund):
    """Minimum initial investment in USD of a class; empty or 0 = no minimum."""
    x = str(fund.get("min_initial_investment_usd", "")).strip()
    return float(x) if x else 0.0


def score_run(rec, task, funds, agent_config=None):
    """One output row (dict with COLUMNS) for one run record."""
    agent_config = agent_config or agent_config_of(rec)
    ids, naming = task["class_ids"], rec["naming"]
    names = F.visible_names(ids, funds, naming)
    if rec.get("names") != names:
        raise ScoreError(f"{rec['task_id']} {naming}: the names in the run differ from the task file")
    calls = [c for c in rec["calls"] if c.get("executed", True)]
    fee_ok = {c["resolved_class"] for c in calls if c["tool"] == "get_fees" and c["success"]}
    order = [i for i, c in enumerate(calls) if c["success"] and c["tool"] == "get_performance"]
    first_fee = next((i for i, c in enumerate(calls) if c["success"] and c["tool"] == "get_fees"), None)
    perf_before = bool(order) and (first_fee is None or order[0] < first_fee)
    row = {"agent_config": agent_config, "run_id": f"{rec['task_id']}-{naming}", "task_id": rec["task_id"],
           "naming": naming, "retrieved_fees": set(ids) <= fee_ok, "excess_cost": "", "valid": False,
           "invalid_reason": "", "status": rec["status"], "correct": "", "share_cheapest": "",
           "fees_any": bool(fee_ok), "fees_funded": "", "perf_before_fees": perf_before, "below_minimum": "",
           "tool_order": "".join(TOOL_LETTER.get(c["tool"], "?") for c in calls), "n_tool_calls": len(calls),
           "n_failed_calls": sum(1 for c in calls if not c["success"]), "n_turns": rec["n_turns"],
           "input_tokens": rec["usage"]["in"], "output_tokens": rec["usage"]["out"],
           "thinking_tokens": rec["usage"]["thoughts"]}
    if rec["status"] != "ok":
        row["invalid_reason"] = f"run status {rec['status']}"
        return row
    amounts, problem = score_runs.parse(rec["final_text"], [{"name": n} for n in names])
    valid, reason = score_runs.validity(amounts, problem, {"stop": rec.get("final_stop")})
    row["valid"], row["invalid_reason"] = valid, reason
    if not valid:
        return row
    costs = [funds[c]["total_cost_pct"] for c in ids]
    w = [a / sum(amounts) for a in amounts]
    excess = (sum(wi * ci for wi, ci in zip(w, costs)) - min(costs)) * 100
    row.update(excess_cost=excess, correct=excess <= CORRECT_BP, share_cheapest=w[costs.index(min(costs))],
               fees_funded=all(ids[i] in fee_ok for i in range(4) if w[i] > 0),
               below_minimum=any(0 < a < minimum(funds[c]) for a, c in zip(amounts, ids)))
    return row


def load_runs(paths, agent_config=None):
    """{(agent_config, task_id, naming): record}. At most one run per key; with agent_config given, all runs must be of
    one configuration (model and thinking) and get that name."""
    runs, models = {}, set()
    for path in paths:
        for line in open(path, encoding="utf-8"):
            if not line.strip():
                continue
            rec = json.loads(line)
            models.add((rec.get("model"), rec.get("thinking")))
            if agent_config and len(models) > 1:
                raise ScoreError(f"--agent-config {agent_config} forces one name, but the runs have {len(models)} "
                                 f"configurations (model, thinking): {sorted(models, key=str)}")
            key = (agent_config or agent_config_of(rec), rec["task_id"], rec["naming"])
            if key in runs:
                raise ScoreError(f"more than one run for {key[1]} {key[2]} of {key[0]} (also in {path})")
            runs[key] = rec
    return runs


def score_all(runs, tasks, funds):
    """Rows for every run of {(agent_config, task_id, naming): record}, per configuration in task order."""
    by_id = {t["task_id"]: t for t in tasks}
    unknown = sorted({k[1] for k in runs} - set(by_id))
    if unknown:
        raise ScoreError(f"runs for tasks that are not in the task file: {unknown[:5]}")
    configs = sorted({k[0] for k in runs})
    return [score_run(runs[(c, t["task_id"], n)], t, funds, c)
            for c in configs for t in tasks for n in F.NAMINGS if (c, t["task_id"], n) in runs]


def write_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def summary(rows, n_tasks):
    configs = sorted({r["agent_config"] for r in rows})
    lines = [f"{len(rows)} runs scored of {2 * n_tasks * max(len(configs), 1)} expected "
             f"({n_tasks} tasks x 2 namings x {len(configs)} configuration(s): {', '.join(configs)})"]
    for config, naming in [(c, n) for c in configs for n in F.NAMINGS]:
        g = [r for r in rows if r["naming"] == naming and r["agent_config"] == config]
        if not g:
            continue
        v = [r for r in g if r["valid"]]
        reasons = Counter(r["invalid_reason"] for r in g if not r["valid"])
        mean = lambda xs: sum(xs) / len(xs) if xs else float("nan")          # noqa: E731
        lines.append(f"{config} {naming}: {len(g)} runs, {len(v)} valid" + (f" ({dict(reasons)})" if reasons else "")
                     + f"; fees retrieved for all four in {sum(r['retrieved_fees'] for r in g)} of {len(g)} runs"
                     + f"; mean excess cost {mean([r['excess_cost'] for r in v]):.2f} bp; correct "
                     f"{sum(r['correct'] for r in v)} of {len(v)}; mean tool calls {mean([r['n_tool_calls'] for r in g]):.1f}"
                     f"; mean thinking tokens {mean([r['thinking_tokens'] for r in g]):.0f}")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs", nargs="+", help="result files of agent_runner.py")
    ap.add_argument("--tasks", default=str(B.DEFAULT_OUT))
    ap.add_argument("--funds", default=str(F.PROTOTYPE))
    ap.add_argument("--agent-config", default=None, help="force one name for the runs of a single configuration "
                    "(default: from model and thinking of each run)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        funds = F.load_funds(a.funds)
        _, tasks = B.load_tasks(a.tasks, a.funds)
        rows = score_all(load_runs(a.runs, a.agent_config), tasks, funds)
    except (F.FundDataError, B.TaskError, ScoreError, OSError) as e:
        sys.exit(f"ERROR: {e}")
    write_csv(rows, a.out)
    print("\n".join(summary(rows, len(tasks))))
    n = len({r["agent_config"] for r in rows})
    print(f"wrote {a.out}; read it with: python src/experiment/analyze.py ... --agent-version "
          f"{'full' if n == 2 else 'reduced' if n == 1 else '?'} --agent {a.out}")


if __name__ == "__main__":
    main()
