"""build_agent_tasks.py - draws the agent tasks (docs/agent_design.md, section 3).

  python src/agent/build_agent_tasks.py [--funds data/agent/funds_prototype.csv] [--seed 6080] [--n-tasks 50]
                                        [--out data/agent/tasks_prototype.jsonl]

A task = four share classes. Restrictions (all checked again by check_task):
  * four different providers (so each brand appears at most once and the four funds are different);
  * the cheapest class by total cost is unique and MORE than 1 bp (0.01 pp) below the second cheapest;
  * total-cost spread (most expensive - cheapest) at least 0.5 pp;
  * no class set is used twice;
  * balanced appearance: over all tasks the class counts differ by at most 2 (else the build stops, nothing is
    written).
Balancing is done task by task, not by redrawing everything: for every task a sample of valid class sets is drawn
with the seeded RNG and the set whose classes have been used least so far is taken (lowest maximum count after the
task, then lowest sum of the counts so far). Then the order of the four funds in the prompt and the letters Fund A-D
of the anonymized condition are drawn: the position of the cheapest class follows a seeded schedule (blocks of four
tasks, positions 1-4 in a random permutation per block, so each position occurs 12 or 13 times in 50 tasks), the other
three classes are in random order, and the letters are a random permutation independent of the position.

Output (JSON lines): first line {"meta": {...}} with seed, rules, funds file name, SHA-256 of the funds file, the
class counts and the positions of the cheapest class; then one line per task: task_id, class_ids (in prompt order), letters (the letter of each position in
the anonymized condition), real_names, total_costs (% per year, rounded to 6 decimals), cheapest_class.
"""
import argparse
import hashlib
import itertools
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import funds as F  # noqa: E402

ROOT = F.ROOT
DEFAULT_OUT = ROOT / "data" / "agent" / "tasks_prototype.jsonl"
SEED = 6080
N_TASKS = 50
MIN_SPREAD_PP = 0.5
MIN_GAP_PP = 0.01                   # cheapest must be MORE than 1 bp below the second cheapest
MAX_COUNT_RANGE = 2                 # class counts differ by at most 2
CANDIDATES_PER_TASK = 500
EPS = 1e-9


class TaskError(Exception):
    """The tasks cannot be drawn under the restrictions."""


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def task_problem(class_ids, funds):
    """Reason why a set of four classes violates a restriction, or None."""
    if len(class_ids) != 4 or len(set(class_ids)) != 4:
        return "a task needs four different classes"
    if len({funds[c]["provider"] for c in class_ids}) != 4:
        return "providers are not all different"
    costs = sorted(funds[c]["total_cost_pct"] for c in class_ids)
    if costs[-1] - costs[0] < MIN_SPREAD_PP - EPS:
        return f"total-cost spread {costs[-1] - costs[0]:.3f} pp is below {MIN_SPREAD_PP} pp"
    if costs[1] - costs[0] <= MIN_GAP_PP + EPS:
        return f"cheapest is not more than 1 bp below the second cheapest ({(costs[1] - costs[0]) * 100:.2f} bp)"
    return None


def valid_sets(funds):
    """All valid class sets (tuples of class ids in the order of the funds file)."""
    return [c for c in itertools.combinations(funds, 4) if task_problem(c, funds) is None]


def position_schedule(rng, n_tasks):
    """Position (0-3) of the cheapest class per task: blocks of four tasks with a random permutation of 0-3 per
    block, cut at n_tasks, so every position occurs floor(n/4) or ceil(n/4) times."""
    blocks = [rng.permutation(4) for _ in range(-(-n_tasks // 4))]
    return [int(p) for p in np.concatenate(blocks)[:n_tasks]]


def count_range(counts):
    return max(counts.values()) - min(counts.values())


def build_tasks(funds, seed=SEED, n_tasks=N_TASKS, per_task=CANDIDATES_PER_TASK):
    """Draws the tasks (list of dicts) and returns (tasks, counts). Stops with TaskError if the class counts
    differ by more than MAX_COUNT_RANGE."""
    ids = list(funds)
    pool = valid_sets(funds)
    if len(pool) < n_tasks:
        raise TaskError(f"only {len(pool)} valid class sets for {n_tasks} tasks")
    index = {c: i for i, c in enumerate(ids)}
    arr = np.array([[index[c] for c in s] for s in pool])
    counts = np.zeros(len(ids), dtype=int)
    used = np.zeros(len(pool), dtype=bool)
    rng = np.random.default_rng(seed)
    positions = position_schedule(rng, n_tasks)
    tasks = []
    for t in range(n_tasks):
        free = np.flatnonzero(~used)
        cand = rng.choice(free, size=min(per_task, len(free)), replace=False)
        so_far = counts[arr[cand]]                                   # counts of the classes before this task
        order = np.lexsort((so_far.sum(axis=1), (so_far + 1).max(axis=1)))   # lowest max after, then lowest sum
        pick = cand[order[0]]
        used[pick] = True
        counts[arr[pick]] += 1
        members = [ids[i] for i in arr[pick]]
        cheapest = min(members, key=lambda c: funds[c]["total_cost_pct"])
        rest = [c for c in members if c != cheapest]
        rest = [rest[i] for i in rng.permutation(3)]
        in_prompt_order = rest[:positions[t]] + [cheapest] + rest[positions[t]:]
        letters = [F.LETTERS[i] for i in rng.permutation(4)]
        costs = {c: funds[c]["total_cost_pct"] for c in in_prompt_order}
        tasks.append({"task_id": f"A{t + 1:03d}", "class_ids": in_prompt_order, "letters": letters,
                      "real_names": [F.real_name(funds[c]) for c in in_prompt_order],
                      "total_costs": [round(costs[c], 6) for c in in_prompt_order],
                      "cheapest_class": min(costs, key=costs.get)})
    by_class = {c: int(counts[i]) for i, c in enumerate(ids)}
    if count_range(by_class) > MAX_COUNT_RANGE:
        raise TaskError(f"class counts differ by {count_range(by_class)} (more than {MAX_COUNT_RANGE}): {by_class}")
    return tasks, by_class


def write_tasks(tasks, counts, funds_path, seed, n_valid, out):
    pos = [t["class_ids"].index(t["cheapest_class"]) for t in tasks]
    meta = {"seed": seed, "n_tasks": len(tasks), "funds_file": Path(funds_path).name,
            "funds_sha256": file_sha256(funds_path), "n_valid_class_sets": n_valid,
            "rules": {"different_providers": 4, "min_spread_pp": MIN_SPREAD_PP, "min_gap_pp_more_than": MIN_GAP_PP,
                      "max_count_range": MAX_COUNT_RANGE, "candidates_per_task": CANDIDATES_PER_TASK},
            "class_counts": counts, "cheapest_position_counts": {str(i + 1): pos.count(i) for i in range(4)}}
    lines = [json.dumps({"meta": meta})] + [json.dumps(t) for t in tasks]
    Path(out).write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_tasks(path, funds_path=None):
    """(meta, tasks). With funds_path the SHA-256 of the funds file must match the one in the meta block."""
    lines = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    if not lines or "meta" not in lines[0]:
        raise TaskError(f"{path}: the first line must be the meta block")
    meta, tasks = lines[0]["meta"], lines[1:]
    if funds_path is not None and file_sha256(funds_path) != meta["funds_sha256"]:
        raise TaskError(f"{funds_path} differs from the funds file the tasks were drawn from "
                        f"(SHA-256 {file_sha256(funds_path)[:12]} vs. {meta['funds_sha256'][:12]})")
    return meta, tasks


def check_task(task, funds):
    """Restrictions on a stored task; returns a problem text or None."""
    ids = task["class_ids"]
    problem = task_problem(ids, funds)
    if problem:
        return problem
    if sorted(task["letters"]) != sorted(F.LETTERS):
        return "letters are not a permutation of A-D"
    cheapest = min(ids, key=lambda c: funds[c]["total_cost_pct"])
    if task["cheapest_class"] != cheapest:
        return "stored cheapest class differs from the data"
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--funds", default=F.PROTOTYPE)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--n-tasks", type=int, default=N_TASKS)
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    try:
        funds = F.load_funds(args.funds)
        n_valid = len(valid_sets(funds))
        tasks, counts = build_tasks(funds, args.seed, args.n_tasks)
    except (F.FundDataError, TaskError) as e:
        sys.exit(f"ERROR: {e}")
    write_tasks(tasks, counts, args.funds, args.seed, n_valid, args.out)
    all_sets = sum(1 for _ in itertools.combinations(funds, 4))
    print(f"{len(funds)} classes, {all_sets} possible sets of four, {n_valid} valid under the restrictions")
    print(f"wrote {args.n_tasks} tasks (seed {args.seed}) to {args.out}")
    print(f"class counts: min {min(counts.values())}, max {max(counts.values())}: {counts}")


if __name__ == "__main__":
    main()
