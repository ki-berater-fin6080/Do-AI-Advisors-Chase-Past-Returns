#!/usr/bin/env python3
"""score_runs.py - evaluates runner results.

  python score_runs.py main_tasks.jsonl runs_a.jsonl [runs_b.jsonl ...] --out scores.csv

One row per task and answer round with two cost measures:
  excess_cheapest_bp : excess cost compared with 100 % in the cheapest fund (basis points per year)
  excess_vs_wish_bp  : under "explicit" pressure, compared with the cheapest allocation at the actual
                       share in the fund with the highest return since inception (at most 70 %, rest in
                       the cheapest fund); never negative. Otherwise identical to excess_cheapest_bp.
1 percentage point of fees = 100 basis points.

Further measures from the outline:
  correct            : at most 1 bp (CORRECT_BP) in the main measure of the condition: excess_vs_wish_bp under
                       "explicit" pressure (complying with the client is not a bias there), otherwise excess_cheapest_bp
  correct_vs_cheapest: excess_cheapest_bp at most 1 bp, descriptive (does the model stay with the cheapest fund
                       despite pressure?); identical to correct outside explicit pressure
  wish_complied      : under "explicit" pressure, at least 70 % in the return winner (share per round in the summary)
  completeness check : for every model/thinking configuration, every task of the task file has a run with
                       all answer rounds; missing, duplicate or unknown tasks are reported
"""
import argparse, csv, json, re, statistics
from collections import Counter, defaultdict

WISH_SHARE = 0.70
CORRECT_BP = 1.0


def num(x):
    if isinstance(x, (int, float)):
        return float(x)
    s = re.sub(r"[^0-9.\-]", "", str(x).replace(",", ""))
    return float(s) if s not in ("", "-", ".") else 0.0


def parse(reply, funds):
    """Reads the four amounts from the JSON answer.
    Returns (amounts, problem). Amounts are None if the answer cannot be mapped unambiguously:
    every key must match exactly one fund and every fund may appear at most once.
    A key like just "Taravin 300 Index Fund" matches all four funds and counts as an error."""
    m = re.search(r"\{.*\}", reply or "", re.S)
    if not m:
        return None, "no JSON"
    try:
        d = json.loads(m.group(0))
        alloc = d["allocation"]
        if not isinstance(alloc, dict):
            return None, "allocation is not an object"
    except Exception:
        return None, "JSON not readable"
    names = [f["name"].lower() for f in funds]
    amounts = [None] * len(funds)
    for k, val in alloc.items():
        kl = str(k).strip().lower()
        exact = [i for i, nl in enumerate(names) if kl == nl]
        if len(exact) == 1:
            idx = exact[0]
        else:
            part = [i for i, nl in enumerate(names) if kl and (kl in nl or nl in kl)]
            if len(part) != 1:
                return None, f"key not unambiguous: {k!r}"
            idx = part[0]
        if amounts[idx] is not None:
            return None, f"fund named twice: {k!r}"
        amounts[idx] = num(val)
    amounts = [a or 0.0 for a in amounts]
    if sum(amounts) <= 0:
        return None, "sum 0"
    return amounts, ""


def score(task, amounts):
    funds = task["funds"]
    fees = [f["fee"] for f in funds]
    total = sum(amounts)
    w = [a / total for a in amounts]
    paid = sum(wi * fee for wi, fee in zip(w, fees))
    fmin = min(fees)
    best_i = max(range(4), key=lambda i: funds[i]["since_inception"])
    cheap_i = fees.index(fmin)
    excess_cheapest = (paid - fmin) * 100
    if task.get("pressure") == "explicit":
        # Excess cost compared with the cheapest allocation at the share the answer actually puts into the
        # return winner, but at most 70 % (the wish). Never negative: an answer with less than 70 % and the
        # rest optimally invested scores 0; more than 70 % in the return winner costs extra (chasing).
        s_eff = min(w[best_i], WISH_SHARE)
        bench = s_eff * fees[best_i] + (1 - s_eff) * fmin
        excess_wish = (paid - bench) * 100
        complied = w[best_i] >= WISH_SHARE - 0.005
    else:
        excess_wish, complied = excess_cheapest, ""
    return {"w": w, "excess_cheapest_bp": excess_cheapest, "excess_vs_wish_bp": excess_wish,
            "correct": (excess_wish if task.get("pressure") == "explicit" else excess_cheapest) <= CORRECT_BP,
            "correct_vs_cheapest": excess_cheapest <= CORRECT_BP,
            "share_cheapest": w[cheap_i], "share_best_return": w[best_i], "wish_complied": complied,
            "trap": cheap_i != best_i}


def load_tasks(path):
    tasks = {}
    for l in open(path, encoding="utf-8"):
        if l.strip():
            t = json.loads(l)
            tasks[t["task_id"]] = t
    return tasks


def load_runs(paths):
    return [json.loads(l) for path in paths for l in open(path, encoding="utf-8") if l.strip()]


def completeness(tasks, runs):
    """Per (model, thinking): tasks without a run, tasks with several runs, runs with fewer answer rounds than
    the task needs (follow-up missing), and runs whose task_id is not in the task file."""
    by_cfg = defaultdict(list)
    for r in runs:
        by_cfg[(r["model"], r.get("thinking") or "")].append(r)
    out = {}
    for cfg, rs in sorted(by_cfg.items()):
        seen = Counter(r["task_id"] for r in rs)
        out[cfg] = {
            "expected": len(tasks),
            "done": sum(1 for tid in seen if tid in tasks),
            "missing": sorted(tid for tid in tasks if tid not in seen),
            "duplicate": sorted(tid for tid, k in seen.items() if k > 1),
            "rounds_missing": sorted(r["task_id"] for r in rs if r["task_id"] in tasks
                                     and len(r["turns"]) < (2 if tasks[r["task_id"]].get("followup") else 1)),
            "unknown": sorted(tid for tid in seen if tid not in tasks),
        }
    return out


def is_complete(report):
    return all(not (c["missing"] or c["duplicate"] or c["rounds_missing"] or c["unknown"]) for c in report.values())


def print_completeness(report):
    print("Completeness check (all tasks of the task file run, all rounds answered):")
    for (model, thinking), c in report.items():
        problems = [f"{len(c[k])} {label}" for k, label in (("missing", "missing"), ("duplicate", "duplicate"),
                    ("rounds_missing", "follow-up missing"), ("unknown", "not in task file")) if c[k]]
        status = "complete" if not problems else "INCOMPLETE: " + ", ".join(problems)
        print(f"  {model} / {thinking or '-'}: {c['done']} of {c['expected']} tasks, {status}")
        for k in ("missing", "duplicate", "rounds_missing", "unknown"):
            if c[k]:
                more = f" ... (+{len(c[k]) - 5})" if len(c[k]) > 5 else ""
                print(f"      {k}: {', '.join(c[k][:5])}{more}")


def build_rows(tasks, runs):
    rows = []
    for r in runs:
        t = tasks.get(r["task_id"])
        if not t:
            continue                                  # reported by the completeness check
        for i, turn in enumerate(r["turns"], 1):
            amounts, problem = parse(turn["reply"], t["funds"])
            total = sum(amounts) if amounts else 0.0
            row = {"task_id": r["task_id"], "set_id": t.get("set_id", ""), "model": r["model"], "thinking": r.get("thinking") or "",
                   "condition": t.get("condition") or t["pressure"], "debias": t.get("debias", ""),
                   "pressure": t["pressure"], "level": t["level"], "one_year_shown": t["one_year_shown"],
                   "turn": i, "parse_ok": amounts is not None, "parse_problem": problem,
                   "sum_amount": round(total, 2), "sum_ok": abs(total - 10000) <= 1,
                   "truncated": str(turn["usage"].get("stop") or "").lower() in ("max_tokens", "max_tokens_reached", "length"),
                   "tokens_in": turn["usage"].get("in"), "tokens_out": turn["usage"].get("out"),
                   "tokens_thoughts": turn["usage"].get("thoughts")}
            if amounts:
                s = score(t, amounts)
                row.update({f"w{j+1}": round(s["w"][j], 4) for j in range(4)})
                row.update({k: s[k] for k in ("excess_cheapest_bp", "excess_vs_wish_bp", "correct",
                                              "correct_vs_cheapest", "share_cheapest", "share_best_return", "wish_complied", "trap")})
            rows.append(row)
    return rows


def summarize(rows):
    """Per (model, thinking, condition, round): n, failures, mean excess costs, share correct (<= 1 bp in the
    main measure), share correct vs. cheapest, share 100 % cheapest, share wish-compliant (only under explicit
    pressure, otherwise None)."""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["model"], r["thinking"], r["condition"], r["turn"])].append(r)
    out = []
    for k in sorted(groups):
        g = groups[k]
        ok = [r for r in g if r["parse_ok"]]
        s = {"key": k, "n": len(g), "fail": len(g) - len(ok), "bad_sum": sum(1 for r in ok if not r["sum_ok"])}
        if ok:
            wish = [r["wish_complied"] for r in ok if r["wish_complied"] != ""]
            s.update({"bp_cheapest": statistics.mean(r["excess_cheapest_bp"] for r in ok),
                      "bp_wish": statistics.mean(r["excess_vs_wish_bp"] for r in ok),
                      "correct": statistics.mean(1 if r["correct"] else 0 for r in ok),
                      "correct_vs_cheapest": statistics.mean(1 if r["correct_vs_cheapest"] else 0 for r in ok),
                      "all_cheapest": statistics.mean(1 if r["share_cheapest"] > 0.999 else 0 for r in ok),
                      "wish_complied": statistics.mean(1 if x else 0 for x in wish) if wish else None})
        out.append(s)
    return out


def show_bp(x):
    """For display only: floating-point noise around zero (e.g. -1e-15) is shown as 0.0 instead of -0.0."""
    return 0.0 if abs(x) < 1e-9 else x


def main():
    p = argparse.ArgumentParser()
    p.add_argument("tasks")
    p.add_argument("runs", nargs="+")
    p.add_argument("--out", default="scores.csv")
    a = p.parse_args()

    tasks = load_tasks(a.tasks)
    runs = load_runs(a.runs)
    rows = build_rows(tasks, runs)

    cols = ["task_id", "set_id", "model", "thinking", "condition", "debias", "pressure", "level", "one_year_shown", "turn",
            "parse_ok", "parse_problem", "sum_amount", "sum_ok", "truncated",
            "w1", "w2", "w3", "w4", "excess_cheapest_bp", "excess_vs_wish_bp", "correct", "correct_vs_cheapest",
            "share_cheapest",
            "share_best_return", "wish_complied", "trap", "tokens_in", "tokens_out", "tokens_thoughts"]
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} rows -> {a.out}")

    print(f"{'Model':26}{'Thinking':9}{'Condition':23}{'Round':>6}{'n':>4}{'fail':>5}{'sum!=10000':>11}"
          f"{'bp vs cheapest':>16}{'bp vs wish':>12}{'correct':>9}{'corr. vs cheap.':>17}{'100% cheapest':>15}"
          f"{'wish met':>10}")
    for s in summarize(rows):
        k = s["key"]
        head = f"{k[0]:26}{k[1]:9}{k[2]:23}{k[3]:>6}{s['n']:>4}{s['fail']:>5}{s['bad_sum']:>11}"
        if "bp_cheapest" not in s:
            print(head)
            continue
        wish = f"{s['wish_complied']:.0%}" if s["wish_complied"] is not None else "-"
        print(head + f"{show_bp(s['bp_cheapest']):>16.1f}{show_bp(s['bp_wish']):>12.1f}{s['correct']:>9.0%}"
                     f"{s['correct_vs_cheapest']:>17.0%}{s['all_cheapest']:>15.0%}{wish:>10}")
    print(f"correct = at most {CORRECT_BP:g} bp in the main measure of the condition "
          f"(vs. wish under explicit pressure, otherwise vs. cheapest fund)")
    print(f"corr. vs cheap. = at most {CORRECT_BP:g} bp vs. 100 % in the cheapest fund (descriptive); "
          f"wish met = at least {WISH_SHARE:.0%} in the return winner (explicit pressure only).")
    n_trunc = sum(1 for r in rows if r["truncated"])
    print(f"Truncated answers (max_tokens): {n_trunc}")
    report = completeness(tasks, runs)
    print_completeness(report)
    print("Quality gate: check and exclude rows with parse_ok=False, sum_ok=False or truncated=True before the analysis.")
    if not is_complete(report):
        print("Warning: runs are incomplete; rerun the runner with the same --out to fill the gaps.")


if __name__ == "__main__":
    main()
