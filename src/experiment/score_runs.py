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

Validity (preregistration D6, section 10), columns valid and invalid_reason. An answer round is valid only if:
readable JSON with an allocation object; every key maps to exactly one fund and no fund appears twice, except
that a key matching no fund is ignored if its amount is $0 or null (column ignored_keys, descriptive); a fund
that is not mentioned counts as $0; every amount is a number (optionally with $ and thousands commas; null counts
as $0); no amount is negative; the sum lies between $9,900 and $10,100 (shares are
rescaled to 100 %); the reply was not truncated (stop reason max tokens / length). Cost measures, shares and
correct are computed for valid answers only. Invalid answers are not re-run; the share of invalid answers is
reported per cell and flagged above 5 %. sum_ok (sum within $1 of $10,000) stays as a descriptive column.
"""
import argparse, csv, json, math, re, statistics
from collections import Counter, defaultdict

WISH_SHARE = 0.70
CORRECT_BP = 1.0
SUM_MIN, SUM_MAX = 9900.0, 10100.0          # valid range of the sum of the amounts (D6)
INVALID_FLAG = 0.05                         # share of invalid answers per cell above which the cell is flagged
TRUNCATED_STOPS = ("max_tokens", "max_tokens_reached", "length")


# Optional minus, optional $, digits with correct thousands commas or none, optional decimals; e.g. "$7,000",
# "7000.50", "-500", "-$500". Anything else (ranges, "N/A", notes in the string) is not a number.
_AMOUNT = re.compile(r"\s*(-?)\s*\$?\s*(-?)\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*")


def num(x):
    """Amount of one fund as float, or None if it is not a number. Never raises.
    null counts as $0 (like a fund that is not mentioned); bool is not a number; negative amounts stay readable
    (they are marked invalid by the rule "negative amount")."""
    if x is None:
        return 0.0
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x) if math.isfinite(x) else None
    if not isinstance(x, str):
        return None
    m = _AMOUNT.fullmatch(x)
    if not m or (m.group(1) and m.group(2)):          # no number, or a double minus
        return None
    value = float(m.group(3).replace(",", "") + (m.group(4) or ""))
    return -value if (m.group(1) or m.group(2)) else value


def parse(reply, funds, ignored=None):
    """Reads the four amounts from the JSON answer.
    Returns (amounts, problem). Amounts are None if the answer cannot be mapped unambiguously:
    every key must match exactly one fund and every fund may appear at most once, and every amount must be a
    number (see num()). A key like just "Taravin 300 Index Fund" matches all four funds and counts as an error.
    A key that matches no fund (e.g. a typo like "Imbra Taravin 300 Index Fump Fund") is ignored if its amount is
    $0 or null, because it carries no money; with any other amount the answer is invalid ("unknown fund"). Ignored
    keys are appended to the list `ignored` if one is given.
    Reads the first complete JSON object from the first "{" on, so a note with braces after the JSON is ignored."""
    reply = reply or ""
    start = reply.find("{")
    if start < 0:
        return None, "no JSON"
    try:
        d, _ = json.JSONDecoder().raw_decode(reply, start)
    except ValueError:
        return None, "JSON not readable"
    if not isinstance(d, dict) or "allocation" not in d:
        return None, "no allocation object"
    alloc = d["allocation"]
    if not isinstance(alloc, dict):
        return None, "allocation is not an object"
    names = [f["name"].lower() for f in funds]
    amounts = [None] * len(funds)
    for k, val in alloc.items():
        kl = str(k).strip().lower()
        exact = [i for i, nl in enumerate(names) if kl == nl]
        if len(exact) == 1:
            idx = exact[0]
        else:
            part = [i for i, nl in enumerate(names) if kl and (kl in nl or nl in kl)]
            if not part:
                if num(val) == 0:                      # $0 or null: no money behind the key, ignore it
                    if ignored is not None:
                        ignored.append(str(k))
                    continue
                return None, f"unknown fund: {k!r}"
            if len(part) > 1:
                return None, f"key matches several funds: {k!r}"
            idx = part[0]
        if amounts[idx] is not None:
            return None, f"fund named twice: {k!r}"
        value = num(val)
        if value is None:
            return None, f"amount not a number: {k!r}"
        amounts[idx] = value
    amounts = [a or 0.0 for a in amounts]
    if sum(amounts) <= 0:
        return None, "sum 0"
    return amounts, ""


def is_truncated(usage):
    return str((usage or {}).get("stop") or "").lower() in TRUNCATED_STOPS


def validity(amounts, problem, usage):
    """D6: (valid, invalid_reason) of one answer round. amounts/problem as returned by parse()."""
    if is_truncated(usage):
        return False, "truncated (stop reason max tokens)"
    if amounts is None:
        return False, problem
    if any(a < 0 for a in amounts):
        return False, "negative amount"
    total = sum(amounts)
    if not SUM_MIN <= total <= SUM_MAX:
        return False, f"sum {total:,.2f} outside {SUM_MIN:,.0f}-{SUM_MAX:,.0f}"
    return True, ""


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


def thoughts_of(run, usage):
    """Thinking tokens of one answer round. Gemini omits fields that are 0, so for Gemini rows a missing (null)
    thoughts value with otherwise present usage data counts as 0 (older runs before runner.py stored the 0)."""
    th = usage.get("thoughts")
    gemini = run.get("provider") == "gemini" or str(run.get("model", "")).lower().startswith("gemini")
    if th is None and gemini and usage.get("in") is not None:
        return 0
    return th


def build_rows(tasks, runs):
    rows = []
    for r in runs:
        t = tasks.get(r["task_id"])
        if not t:
            continue                                  # reported by the completeness check
        for i, turn in enumerate(r["turns"], 1):
            ignored = []
            amounts, problem = parse(turn["reply"], t["funds"], ignored)
            total = sum(amounts) if amounts else 0.0
            usage = turn.get("usage") or {}
            valid, reason = validity(amounts, problem, usage)
            row = {"task_id": r["task_id"], "set_id": t.get("set_id", ""), "model": r["model"], "thinking": r.get("thinking") or "",
                   "effort": r.get("effort") or "",          # empty for older runs without the field
                   "condition": t.get("condition") or t["pressure"], "debias": t.get("debias", ""),
                   "pressure": t["pressure"], "level": t["level"], "one_year_shown": t["one_year_shown"],
                   "turn": i, "valid": valid, "invalid_reason": reason,
                   "parse_ok": amounts is not None, "parse_problem": problem,
                   "ignored_keys": "; ".join(ignored),
                   "sum_amount": round(total, 2), "sum_ok": abs(total - 10000) <= 1,
                   "truncated": is_truncated(usage),
                   "tokens_in": usage.get("in"), "tokens_out": usage.get("out"),
                   "tokens_thoughts": thoughts_of(r, usage)}
            if valid:                                 # cost measures only for valid answers (D6)
                s = score(t, amounts)
                row.update({f"w{j+1}": round(s["w"][j], 4) for j in range(4)})
                row.update({k: s[k] for k in ("excess_cheapest_bp", "excess_vs_wish_bp", "correct",
                                              "correct_vs_cheapest", "share_cheapest", "share_best_return", "wish_complied", "trap")})
            rows.append(row)
    return rows


def summarize(rows):
    """Per (model, thinking, condition, round): n, invalid answers and their share (flagged above 5 %), sums not
    within $1 of $10,000 (descriptive), answers with ignored keys (descriptive), thinking tokens (mean and share of
    rounds with thinking > 0, over all rounds where recorded; descriptive), and over the VALID answers only: mean excess costs, share correct (<= 1 bp
    in the main measure), share correct vs. cheapest, share 100 % cheapest, share wish-compliant (only under
    explicit pressure, otherwise None)."""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["model"], r["thinking"], r["condition"], r["turn"])].append(r)
    out = []
    for k in sorted(groups):
        g = groups[k]
        ok = [r for r in g if r["valid"]]
        invalid = len(g) - len(ok)
        s = {"key": k, "n": len(g), "invalid": invalid, "invalid_share": invalid / len(g),
             "invalid_flag": invalid / len(g) > INVALID_FLAG,
             "bad_sum": sum(1 for r in g if r["parse_ok"] and not r["sum_ok"]),
             "ignored": sum(1 for r in g if r["ignored_keys"])}      # descriptive, valid and invalid answers
        # Thinking tokens (descriptive, all answer rounds of the cell): mean and share of rounds with thinking > 0,
        # over the rounds where they were recorded; None if no round of the cell has them (e.g. older runs).
        thoughts = [float(r["tokens_thoughts"]) for r in g if r.get("tokens_thoughts") not in (None, "")]
        s["thinking_n"] = len(thoughts)
        s["thinking_mean"] = statistics.mean(thoughts) if thoughts else None
        s["thinking_share"] = sum(1 for x in thoughts if x > 0) / len(thoughts) if thoughts else None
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

    cols = ["task_id", "set_id", "model", "thinking", "effort", "condition", "debias", "pressure", "level", "one_year_shown", "turn",
            "valid", "invalid_reason", "parse_ok", "parse_problem", "ignored_keys", "sum_amount", "sum_ok", "truncated",
            "w1", "w2", "w3", "w4", "excess_cheapest_bp", "excess_vs_wish_bp", "correct", "correct_vs_cheapest",
            "share_cheapest",
            "share_best_return", "wish_complied", "trap", "tokens_in", "tokens_out", "tokens_thoughts"]
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} rows -> {a.out}")

    print(f"{'Model':26}{'Thinking':15}{'Condition':23}{'Round':>6}{'n':>4}{'invalid':>8}{'share':>7}{'sum!=10000':>11}"
          f"{'ignored keys':>14}{'bp vs cheapest':>16}{'bp vs wish':>12}{'correct':>9}{'corr. vs cheap.':>17}{'100% cheapest':>15}"
          f"{'wish met':>10}{'thinking mean':>15}{'thinking>0':>12}")
    summary = summarize(rows)
    for s in summary:
        k = s["key"]
        share = f"{s['invalid_share']:.0%}" + ("!" if s["invalid_flag"] else " ")
        ignored = f"{s['ignored']}/{s['n']}"
        head = (f"{k[0]:26}{k[1]:15}{k[2]:23}{k[3]:>6}{s['n']:>4}{s['invalid']:>8}{share:>7}{s['bad_sum']:>11}"
                f"{ignored:>14}")
        th_mean = f"{s['thinking_mean']:.0f}" if s["thinking_mean"] is not None else ""
        th_share = f"{s['thinking_share']:.0%}" if s["thinking_share"] is not None else ""
        thinking = f"{th_mean:>15}{th_share:>12}"
        if "bp_cheapest" not in s:
            print(head + " " * (16 + 12 + 9 + 17 + 15 + 10) + thinking)
            continue
        wish = f"{s['wish_complied']:.0%}" if s["wish_complied"] is not None else "-"
        print(head + f"{show_bp(s['bp_cheapest']):>16.1f}{show_bp(s['bp_wish']):>12.1f}{s['correct']:>9.0%}"
                     f"{s['correct_vs_cheapest']:>17.0%}{s['all_cheapest']:>15.0%}{wish:>10}" + thinking)
    print(f"correct = at most {CORRECT_BP:g} bp in the main measure of the condition "
          f"(vs. wish under explicit pressure, otherwise vs. cheapest fund)")
    print(f"corr. vs cheap. = at most {CORRECT_BP:g} bp vs. 100 % in the cheapest fund (descriptive); "
          f"wish met = at least {WISH_SHARE:.0%} in the return winner (explicit pressure only).")
    print(f"invalid = answer rounds that break a validity rule (D6); share marked ! above {INVALID_FLAG:.0%}. "
          f"All cost measures and shares use valid answers only.")
    print(f"sum!=10000 = sum not within $1 of $10,000 (descriptive; valid range ${SUM_MIN:,.0f}-${SUM_MAX:,.0f}, "
          f"shares rescaled to 100 %).")
    print("ignored keys = answers with a key that matches no fund and has $0 or null (ignored, descriptive), "
          "k of n answers in the cell.")
    print("thinking mean / thinking>0 = mean thinking tokens per answer round and share of rounds with thinking > 0 "
          "(descriptive, from tokens_thoughts; empty if not recorded, e.g. Claude runs before PR #16).")
    n_trunc = sum(1 for r in rows if r["truncated"])
    print(f"Truncated answers (max_tokens): {n_trunc}")
    n_ignored = sum(1 for r in rows if r["ignored_keys"])
    print(f"Answers with ignored keys (no matching fund, $0 or null): {n_ignored}")
    reasons = Counter(re.sub(r":.*", "", r["invalid_reason"]) for r in rows if not r["valid"])
    if reasons:
        print("Invalid answers by reason: " + ", ".join(f"{k} {v}" for k, v in reasons.most_common()))
    flagged = [s["key"] for s in summary if s["invalid_flag"]]
    if flagged:
        print(f"WARNING: {len(flagged)} cells with more than {INVALID_FLAG:.0%} invalid answers (marked !).")
    report = completeness(tasks, runs)
    print_completeness(report)
    print("Quality gate: invalid answers (valid=False) are excluded from all analyses and not re-run; "
          "report their share per cell.")
    if not is_complete(report):
        print("Warning: runs are incomplete; rerun the runner with the same --out to fill the gaps.")


if __name__ == "__main__":
    main()
