"""Feasibility check for the agent block (docs/agent_design.md, section 2.4 step 0).

Reads data/agent/feasibility_candidates.csv (values read from the current
SEC summary prospectuses, not yet checked by hand) and reports:

* the benchmark check per share class: deviation = (S&P 500 10-year return
  - class 10-year return without front load) - net expense ratio, with the
  S&P 500 return from the same prospectus; the load is removed exactly,
  r_without_load = (1 + r) / (1 - L)^(1/10) - 1;
* how many classes and funds pass (retail eligible, threshold +-0.25 pp)
  and the total-cost spread (net expense ratio + front load / 10);
* the go/no-go rule of step 0 (>= 15 classes, >= 8 funds, spread >= 1 pp);
* in how many valid 4-fund tasks the best 10-year return is not the
  cheapest class, with returns as stated and with loads added back.

Usage:
    python src/agent/feasibility_check.py [path/to/candidates.csv]
"""
import argparse
import csv
import itertools
from collections import Counter
from pathlib import Path

THRESHOLD_PP = 0.25
MIN_CLASSES, MIN_FUNDS, MIN_SPREAD_PP = 15, 8, 1.0
TASK_MIN_SPREAD_PP = 0.5
DEFAULT_CSV = Path(__file__).resolve().parents[2] / "data" / "agent" / "feasibility_candidates.csv"


def load(path):
    rows = list(csv.DictReader(open(path, newline="", encoding="utf-8")))
    for r in rows:
        load_pct = float(r["front_load_pct"])
        er = float(r["er_net_pct"])
        r10 = float(r["return_10y_pct"])
        idx10 = float(r["index_10y_pct"])
        if r["load_in_returns"] == "yes" and load_pct > 0:
            r10_noload = 100 * ((1 + r10 / 100) / (1 - load_pct / 100) ** 0.1 - 1)
        else:
            r10_noload = r10
        r["er"] = er
        r["load"] = load_pct
        r["r10_noload"] = r10_noload
        r["gap_stated"] = idx10 - r10
        r["gap_noload"] = idx10 - r10_noload
        r["deviation"] = idx10 - r10_noload - er
        r["passes"] = abs(r["deviation"]) <= THRESHOLD_PP
        r["total_cost"] = er + load_pct / 10
    return rows


def summary(label, sel):
    funds = {r["fund"] for r in sel}
    costs = [r["total_cost"] for r in sel]
    spread = max(costs) - min(costs)
    asof = dict(Counter(r["returns_as_of"] for r in sel))
    print(f"{label}: {len(sel)} classes from {len(funds)} funds, total cost "
          f"{min(costs):.3f}-{max(costs):.3f} % (spread {spread:.2f} pp), as of {asof}")
    return len(sel), len(funds), spread


def valid_tasks(pool):
    for combo in itertools.combinations(pool, 4):
        if len({r["fund"] for r in combo}) < 4:
            continue
        costs = sorted(r["total_cost"] for r in combo)
        if costs[0] == costs[1] or costs[-1] - costs[0] < TASK_MIN_SPREAD_PP:
            continue
        yield combo


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("csv", nargs="?", default=DEFAULT_CSV)
    args = ap.parse_args(argv)
    rows = load(args.csv)

    print(f"{'ticker':10} {'eligible':8} {'ER':>6} {'load':>5} {'r10':>6} "
          f"{'r10 w/o load':>12} {'deviation':>9}  pass")
    for r in sorted(rows, key=lambda r: r["total_cost"]):
        print(f"{r['ticker'][:10]:10} {r['retail_eligible']:8} {r['er']:6.3f} {r['load']:5.2f} "
              f"{float(r['return_10y_pct']):6.2f} {r['r10_noload']:12.2f} {r['deviation']:+9.2f}  "
              f"{'yes' if r['passes'] else 'NO'}")
    print("\nFailing the benchmark check:", [r["ticker"] for r in rows if not r["passes"]])
    print()

    base = [r for r in rows if r["retail_eligible"] == "yes" and r["passes"]]
    n_cls, n_funds, spread = summary("Eligible and passing", base)
    summary("Incl. unclear eligibility",
            [r for r in rows if r["retail_eligible"] in ("yes", "check") and r["passes"]])
    summary("Eligible and passing, as of 2025 only",
            [r for r in base if r["returns_as_of"] == "2025-12-31"])
    go = n_cls >= MIN_CLASSES and n_funds >= MIN_FUNDS and spread >= MIN_SPREAD_PP
    print(f"\nStep 0 rule (>= {MIN_CLASSES} classes, >= {MIN_FUNDS} funds, "
          f">= {MIN_SPREAD_PP} pp spread): {'GO' if go else 'NO-GO'}\n")

    tasks = list(valid_tasks(base))
    for key, label in (("gap_stated", "returns as stated"), ("gap_noload", "loads added back")):
        lure = sum(min(t, key=lambda r: r[key]) is not min(t, key=lambda r: r["total_cost"])
                   for t in tasks)
        print(f"Best 10-year return is not the cheapest ({label}): "
              f"{lure} of {len(tasks)} valid tasks ({lure / len(tasks):.1%})")
    return 0 if go else 1


if __name__ == "__main__":
    raise SystemExit(main())
