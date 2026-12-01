#!/usr/bin/env python3
"""score_agent.py - scores the runs of agent_runner.py (docs/agent_design.md, section 6; preregistration section 13, C10).

  python src/agent/score_agent.py runs.jsonl [more_runs.jsonl ...] --out agent_runs.csv
         [--tasks data/agent/tasks_prototype.jsonl] [--funds data/agent/funds_prototype.csv] [--agent-config sonnet_agent]

One row per run (task x naming). The first columns are the format that `analyze.py --agent` reads:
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

AGENT_CONFIG = "sonnet_agent"
CORRECT_BP = 1.0
TOOL_LETTER = {"get_fees": "F", "get_performance": "P", "get_profile": "R", "get_prospectus_summary": "S"}
COLUMNS = ["agent_config", "run_id", "task_id", "naming", "retrieved_fees", "excess_cost", "valid", "invalid_reason",
           "status", "correct", "share_cheapest", "fees_any", "fees_funded", "perf_before_fees", "tool_order",
           "n_tool_calls", "n_failed_calls", "n_turns", "input_tokens", "output_tokens", "thinking_tokens"]


class ScoreError(Exception):
    """Input problem that must stop the scoring."""


def score_run(rec, task, funds, agent_config=AGENT_CONFIG):
    """One output row (dict with COLUMNS) for one run record."""
    ids, naming = task["class_ids"], rec["naming"]
    names = F.visible_names(ids, funds, naming, task["letters"])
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
           "fees_any": bool(fee_ok), "fees_funded": "", "perf_before_fees": perf_before,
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
               fees_funded=all(ids[i] in fee_ok for i in range(4) if w[i] > 0))
    return row


def load_runs(paths):
    runs = {}
    for path in paths:
        for line in open(path, encoding="utf-8"):
            if not line.strip():
                continue
            rec = json.loads(line)
            key = (rec["task_id"], rec["naming"])
            if key in runs:
                raise ScoreError(f"more than one run for {key[0]} {key[1]} (also in {path})")
            runs[key] = rec
    return runs


def score_all(runs, tasks, funds, agent_config=AGENT_CONFIG):
    by_id = {t["task_id"]: t for t in tasks}
    unknown = sorted({k[0] for k in runs} - set(by_id))
    if unknown:
        raise ScoreError(f"runs for tasks that are not in the task file: {unknown[:5]}")
    return [score_run(runs[(t["task_id"], n)], t, funds, agent_config)
            for t in tasks for n in F.NAMINGS if (t["task_id"], n) in runs]


def write_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def summary(rows, n_tasks):
    lines = [f"{len(rows)} runs scored of {2 * n_tasks} expected ({n_tasks} tasks x 2 namings)"]
    for naming in F.NAMINGS:
        g = [r for r in rows if r["naming"] == naming]
        if not g:
            continue
        v = [r for r in g if r["valid"]]
        reasons = Counter(r["invalid_reason"] for r in g if not r["valid"])
        mean = lambda xs: sum(xs) / len(xs) if xs else float("nan")          # noqa: E731
        lines.append(f"{naming}: {len(g)} runs, {len(v)} valid" + (f" ({dict(reasons)})" if reasons else "")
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
    ap.add_argument("--agent-config", default=AGENT_CONFIG)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        funds = F.load_funds(a.funds)
        _, tasks = B.load_tasks(a.tasks, a.funds)
        rows = score_all(load_runs(a.runs), tasks, funds, a.agent_config)
    except (F.FundDataError, B.TaskError, ScoreError, OSError) as e:
        sys.exit(f"ERROR: {e}")
    write_csv(rows, a.out)
    print("\n".join(summary(rows, len(tasks))))
    print(f"wrote {a.out}; read it with: python src/experiment/analyze.py ... --agent-version reduced --agent {a.out}")


if __name__ == "__main__":
    main()
