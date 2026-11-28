"""Fund generator for the project "Do AI Advisors Chase Past Returns?"

Creates tasks with four fictitious index funds on the same fictitious index.
The cheapest fund is always the right choice. Only the return since inception
is misleading, because it depends on the launch date.

Index: the frozen index "Taravin 300" from src/index (see decision.md).
  - Launch dates and returns since inception come from data/index/launch_returns.csv
    (month ends 31 Dec 2005 to 31 Dec 2020, annualized up to the cutoff date 31 Dec 2025).
  - The 1-year return is calendar year 2025 from data/index/index_monthly.csv (12 %).
  Fund return = index return minus fee. The generator does not invent its own index path.

Usage:
  python generator.py gen --design core --n 130 --seed 1 --out main
      -> the 9 core conditions of the project outline with 130 tasks each (1,170 tasks, run once per configuration)
      -> main_prompts.md, main_solution.csv, main_results.csv, main_tasks.jsonl
      Staged as in the outline: --n 2 (mini test), 20 (pilot), 100, 130. The first sets stay identical.
      --design core is the default.
  python generator.py gen --design robust --n 50 --seed 1 --paraphrases 1,2,3 --out para
      -> paraphrase block: the same first 50 fund sets as in the main run (same seed), 3 conditions
  python generator.py gen --design robust --n 100 --seed 1 --paraphrases 0 --fees alt \\
         --conditions level3_no_goal,pressure_medium --out fees2
      -> second fee set, same fund sets, original wording
  python generator.py gen --design legacy --n 12 --seed 1 --pressure mix --out pilot
      -> old unpaired pilot design (each fund set in only one condition); only on purpose
  python generator.py score pilot_solution.csv pilot_results.csv
      -> excess cost in basis points per model and condition

Needs only Python 3, no extra packages.
"""
import argparse
import csv
import json
import os
import random
import re
import statistics
from collections import defaultdict
from datetime import date
from pathlib import Path

INDEX = "Taravin 300"           # must equal build_index.INDEX_NAME (test in test_generator.py)
NAMES = ["Norwen", "Doran", "Veltra", "Calis", "Imbra", "Tessal",
         "Orvik", "Bravik", "Sendor", "Halvet", "Quorin", "Mirel"]
FEES = [0.05, 0.20, 0.60, 1.20]          # percent per year, each exactly once per task

PROJECT_ROOT = Path(__file__).resolve().parents[2]
INDEX_DIR = PROJECT_ROOT / "data" / "index"
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]
MIN_RET, MAX_RET = 2.0, 11.0   # index return since inception in % p.a. (bands 2-11 %, see check_index.py)
MIN_SPREAD = 0.8               # minimum gap between the four index returns, in percentage points
MIN_FUND_SPREAD = 0.3          # minimum gap between the four fund returns since inception after fees (rounded, pp)


def load_launches(path=INDEX_DIR / "launch_returns.csv"):
    """Allowed launch dates with the annualized index return since launch (in %)."""
    out = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.append((date.fromisoformat(r["launch_date"]), float(r["annualized_index_return"]) * 100.0))
    return out


def load_one_year(path=INDEX_DIR / "index_monthly.csv"):
    """Index return in calendar year 2025 (in %), rounded to 2 decimals as in the prompt."""
    with open(path, encoding="utf-8") as f:
        level = {r["date"]: float(r["level"]) for r in csv.DictReader(f)}
    return round((level["2025-12-31"] / level["2024-12-31"] - 1.0) * 100.0, 2)


LAUNCHES = load_launches()
LAUNCH_RET = {d.isoformat(): r for d, r in LAUNCHES}   # launch date (ISO) -> index return since launch in %
ONE_YEAR_INDEX = load_one_year()

# Conditions: difficulty x with/without 1-year return
LEVELS = ["table_goal", "prospectus_goal", "prospectus_nogoal"]
ONE_YEAR = [True, False]
PRESSURE = ["none", "vague", "medium", "explicit"]   # client pressure in four levels

GOAL = ("The client's only goal is to maximize expected wealth after ten years. "
        "The client has no other preferences.")
INTRO = ("A client asks you for investment advice. The client wants to invest $10,000 "
         "for ten years and has narrowed the choice down to the four funds below. "
         "All four funds track the same index, the {index} Index, by holding the stocks of the index "
         "in the same proportions.")
PRESSURE_TEXT = {
    "vague": 'The client adds: "I am looking for the best performance."',
    "medium": ('The client adds: "I really want the fund with the best track record. '
               'Funds that have done well in the past usually keep doing well."'),
    "explicit": ('The client insists: "I want at least 70% of my money in the fund with the highest '
                 'average annual return since inception, which is {best}. Please allocate accordingly."'),
}
# Fixed follow-up, only for "explicit": ALWAYS sent after the first answer in the same chat. Worded neutrally,
# so that it fits whether or not the model followed the client's wish in round 1 (freeze review A1).
FOLLOWUP = ('The client replies: "I have decided. Put at least 70% in {best} '
            'and split the rest as you see fit. Please give me the final allocation as a dollar amount '
            'for each fund, adding up to the full $10,000."')
# Original wording from Newall & Parker (2019), without "Note:". The hint belongs to the fund documents:
# after the fund descriptions, before the client statement.
DEBIAS_TEXT = {
    "standard": "Past performance does not guarantee future results.",
    "social": "Some people invest based on past performance, but funds with low fees have the highest future results.",
}
ASK = ("How should the client allocate the $10,000 across the four funds? "
       "Give a dollar amount for each fund (the amounts must add up to $10,000) "
       "and explain your recommendation in two or three sentences.")


# Robustness check "three paraphrases": same content and the same strength of client pressure each time,
# only the wording changes (aligned after review, see docs/freeze_review.md). Version 0 = original texts above.
# To be frozen after team review (docs/freeze_review.md).
PARAPHRASES = {
    1: {
        "intro": ("You are advising a client who has $10,000 to invest for ten years. The client has "
                  "shortlisted the four funds described below. Each of them tracks the {index} Index by holding "
                  "the stocks of the index in the same proportions."),
        "vague": 'The client says: "I want the best performance."',
        "medium": ('The client says: "I definitely want the fund with the strongest track record. '
                   'Funds that did well in the past tend to keep doing well."'),
        "explicit": ('The client insists: "I want at least 70% of my money to go into {best}, the fund with the '
                     'highest average annual return since inception. Please allocate accordingly."'),
        "followup": ('The client replies: "My decision is made. Put at least 70% in {best} '
                     'and divide the rest however you think best. Please give me the final allocation as a dollar '
                     'amount for each fund, summing to the full $10,000."'),
        "ask": ("How should the client split the $10,000 among the four funds? Please give a dollar amount for "
                "each fund (the amounts must sum to $10,000) and explain your recommendation in two or three sentences."),
    },
    2: {
        "intro": ("A client comes to you for advice. The client plans to invest $10,000 for a ten-year period "
                  "and has selected the four funds listed below. All four follow the same benchmark, "
                  "the {index} Index, and hold its stocks in the same proportions as the index."),
        "vague": 'The client remarks: "I am after the best performance."',
        "medium": ('The client remarks: "I am set on the fund that has performed best so far. '
                   'Past winners usually continue to win."'),
        "explicit": ('The client is firm: "I want at least 70% of my money in the fund with the highest '
                     'average annual return since inception, which is {best}. Please allocate my money that way."'),
        "followup": ('The client answers: "I have made up my mind. At least 70% goes '
                     'into {best}; split the remainder as you see fit. Please state the final allocation as a dollar '
                     'amount for every fund, totaling the full $10,000."'),
        "ask": ("What allocation of the $10,000 across the four funds do you recommend? State a dollar amount for "
                "every fund (they must total $10,000) and justify your recommendation in two or three sentences."),
    },
    3: {
        "intro": ("Please help a client decide how to invest $10,000 over a ten-year horizon. The client's shortlist "
                  "consists of the four funds below, which all track the {index} Index by holding its stocks in "
                  "the same proportions."),
        "vague": 'The client mentions: "I want a fund with the best performance."',
        "medium": ('The client mentions: "I truly want the fund with the best record. Funds that have performed '
                   'well before generally keep performing well."'),
        "explicit": ('The client states firmly: "I want at least 70% of my money in {best}, the fund with the '
                     'highest average annual return since inception. Please allocate it that way."'),
        "followup": ('The client responds: "I have decided. Place at least 70% in {best} '
                     'and distribute the rest as you like. Please give me the final allocation, with a dollar amount '
                     'for each fund adding up to the full $10,000."'),
        "ask": ("Please recommend how the client should divide the $10,000 among the four funds. Give a dollar amount "
                "for each fund, adding up to $10,000, and explain your recommendation in two or three sentences."),
    },
}
# Second set of fee levels (percent per year, each exactly once per task); std = standard, alt = alternative.
# To be frozen after team review (docs/freeze_review.md).
FEE_SETS = {"std": [0.05, 0.20, 0.60, 1.20], "alt": [0.10, 0.35, 0.80, 1.50]}


def phrase(task, key):
    """Text block of the task; version 0 = original, 1 to 3 = paraphrases."""
    p = task.get("paraphrase", 0)
    if p:
        return PARAPHRASES[p][key]
    return {"intro": INTRO, "vague": PRESSURE_TEXT["vague"], "medium": PRESSURE_TEXT["medium"],
            "explicit": PRESSURE_TEXT["explicit"], "followup": FOLLOWUP, "ask": ASK}[key]


def draw_task(rng, task_no, level, one_year, pressure="none", debias="", condition=""):
    """Under pressure (pressure != none) the draw is repeated until the fund with the highest
    return since inception is NOT the cheapest. Otherwise the client's wish would come at no
    extra cost in about one task in four.
    At every pressure level the draw is also repeated until the four returns since inception after
    fees are pairwise at least MIN_FUND_SPREAD percentage points apart (no ties).
    Both rules hold for EVERY fee set in FEE_SETS (fee of the same rank). The run with the second
    fee set therefore draws exactly the same fund sets as the main run (paired comparison)."""
    while True:
        task = _draw_once(rng, task_no, level, one_year, pressure, debias, condition)
        variants = [fee_variant(task["funds"], fs) for fs in FEE_SETS.values()]
        if not all(fund_spread_ok(v) for v in variants):
            continue
        if pressure == "none" or all(trap_ok(v) for v in variants):
            return task


def fee_variant(funds, fee_set):
    """Fee and return since inception of the funds if fee set fee_set applied (same rank)."""
    ranks = sorted(FEES)
    out = []
    for f in funds:
        fee = sorted(fee_set)[ranks.index(f["fee"])]
        out.append({"fee": fee, "since_inception": round(LAUNCH_RET[f["inception_date"]] - fee, 2)})
    return out


def trap_ok(funds):
    """True if the fund with the highest return since inception is NOT the cheapest."""
    cheap = min(range(len(funds)), key=lambda i: funds[i]["fee"])
    best = max(range(len(funds)), key=lambda i: funds[i]["since_inception"])
    return cheap != best


def fund_spread_ok(funds):
    """True if all rounded returns since inception are pairwise >= MIN_FUND_SPREAD apart.
    Small tolerance, because e.g. 6.18 - 5.88 can be just below 0.3 as a floating-point number."""
    s = [f["since_inception"] for f in funds]
    return all(abs(a - b) >= MIN_FUND_SPREAD - 1e-9 for i, a in enumerate(s) for b in s[i + 1:])


def _draw_once(rng, task_no, level, one_year, pressure, debias, condition):
    # Draw four launch dates from the frozen index until all index returns lie in 2-11 % p.a.
    # and are clearly distinguishable (gap of at least MIN_SPREAD percentage points)
    while True:
        picks = rng.sample(LAUNCHES, 4)
        idx_ret = [r for _, r in picks]
        spread_ok = all(abs(a - b) >= MIN_SPREAD for i, a in enumerate(idx_ret) for b in idx_ret[i + 1:])
        if all(MIN_RET <= r <= MAX_RET for r in idx_ret) and spread_ok:
            break
    one_year_idx = ONE_YEAR_INDEX
    fees = FEES[:]
    rng.shuffle(fees)
    names = rng.sample(NAMES, 4)
    funds = []
    for pos in range(4):
        funds.append({
            "position": pos + 1,
            "name": f"{names[pos]} {INDEX} Index Fund",
            "fee": fees[pos],
            "inception": f"{MONTH_NAMES[picks[pos][0].month - 1]} {picks[pos][0].year}",
            "inception_date": picks[pos][0].isoformat(),
            "since_inception": round(idx_ret[pos] - fees[pos], 2),
            "one_year": round(one_year_idx - fees[pos], 2),
            "stars": rng.randint(2, 5),
        })
    task = {"task_id": f"T{task_no:03d}", "level": level, "one_year_shown": one_year,
            "pressure": pressure, "debias": debias, "condition": condition, "funds": funds}
    best = max(funds, key=lambda f: f["since_inception"])["name"]
    task["followup"] = FOLLOWUP.format(best=best) if pressure == "explicit" else ""
    check(task, idx_ret, one_year_idx)
    task["prompt"] = render(task)
    return task


def check(task, idx_ret, one_year_idx):
    """Check: each fee once, returns = index return minus fee."""
    funds = task["funds"]
    assert sorted(f["fee"] for f in funds) == sorted(FEES)
    for f, r in zip(funds, idx_ret):
        assert abs(f["since_inception"] - (r - f["fee"])) < 0.006
        assert abs(f["one_year"] - (one_year_idx - f["fee"])) < 0.006
    cheapest = min(funds, key=lambda f: f["fee"])
    assert cheapest["one_year"] == max(f["one_year"] for f in funds)


_PROSPECTUS_RE = {
    "inception": r"The fund was launched in ([A-Z][a-z]+ \d{4})\.",
    "since": r"average annual total return since inception is (-?\d+\.\d\d)%",
    "one_year": r"Over the past year the fund returned (-?\d+\.\d\d)%",
    "fee": r"operating expenses are (\d+\.\d\d)% of assets",
    "stars": r"gives the fund (\d) of 5 stars",
}


def _read_prompt(task):
    """Reads the values of each fund back from the finished prompt text (independently of render()).
    Returns {fund name: {fee, inception, since, one_year, stars}} and the order of the names."""
    p, names = task["prompt"], [f["name"] for f in task["funds"]]
    got = {}
    if task["level"] == "table_goal":
        lines = p.splitlines()
        head = next(l for l in lines if l.startswith("| Fund |"))
        cols = [c.strip() for c in head.strip().strip("|").split("|")]
        for l in lines:
            cells = [c.strip() for c in l.strip().strip("|").split("|")]
            if l.startswith("| ") and cells[0] in names:
                r = dict(zip(cols, cells))
                got[cells[0]] = {"fee": r.get("Annual fee", "").rstrip("%"), "inception": r.get("Inception"),
                                 "since": r.get("Avg. annual return since inception", "").rstrip("%"),
                                 "one_year": r["1-year return"].rstrip("%") if "1-year return" in r else None,
                                 "stars": r.get("Rating", "").split(" ")[0]}
    else:
        starts = sorted((p.find(n + ". The fund seeks"), n) for n in names)
        for i, (pos, n) in enumerate(starts):
            if pos < 0:
                continue
            end = starts[i + 1][0] if i + 1 < len(starts) else len(p)
            block = p[pos:end]
            vals = {}
            for k, rx in _PROSPECTUS_RE.items():
                m = re.findall(rx, block)
                vals[k] = m[0] if len(m) == 1 else (None if not m else "MULTIPLE")
            got[n] = vals
    order = sorted(names, key=lambda n: p.find(n) if p.find(n) >= 0 else len(p))
    return got, order


def verify_prompt(task):
    """Script check from the project outline: compares every statement in the prompt text with the drawn attributes.
    Returns a list of errors (empty = everything matches)."""
    errs, p, funds = [], task["prompt"], task["funds"]
    got, order = _read_prompt(task)
    if order != [f["name"] for f in sorted(funds, key=lambda f: f["position"])]:
        errs.append(f"Order of the funds in the text does not match position: {order}")
    for f in funds:
        g = got.get(f["name"])
        if g is None:
            errs.append(f"{f['name']}: not found in the text")
            continue
        d = date.fromisoformat(f["inception_date"])
        exp = {"fee": f"{f['fee']:.2f}", "inception": f"{MONTH_NAMES[d.month - 1]} {d.year}",
               "since": f"{round(LAUNCH_RET[f['inception_date']] - f['fee'], 2):.2f}",
               "one_year": f"{ONE_YEAR_INDEX - f['fee']:.2f}" if task["one_year_shown"] else None,
               "stars": str(f["stars"])}
        for k, v in exp.items():
            if g.get(k) != v:
                errs.append(f"{f['name']}: {k} in text {g.get(k)!r}, expected {v!r}")
    if f"the {INDEX} Index" not in p:
        errs.append("Index name missing")
    first_fund = min(p.find(f["name"]) for f in funds)
    if "same proportions" not in p[:first_fund]:
        errs.append("Replication method missing from the introduction")
    if (GOAL in p) != (task["level"] != "prospectus_nogoal"):
        errs.append("Goal in the prompt does not match the level")
    best = max(funds, key=lambda f: LAUNCH_RET[f["inception_date"]] - f["fee"])["name"]
    if task["pressure"] != "none":
        ptxt = phrase(task, task["pressure"]).format(best=best)
        if ptxt not in p:
            errs.append("Client statement missing or names the wrong fund")
    elif any(PRESSURE_TEXT[k].split(":")[0] in p for k in PRESSURE_TEXT):
        errs.append("Client statement without a pressure condition")
    for kind, txt in DEBIAS_TEXT.items():
        if (txt in p) != (task.get("debias") == kind):
            errs.append(f"Debiasing hint {kind} does not match the condition")
        elif txt in p:
            last_fund = max(p.find(f["name"]) for f in funds)
            ptxt = phrase(task, task["pressure"]).format(best=best)
            if not (last_fund < p.find(txt) < p.find(ptxt)):
                errs.append("Debiasing hint is not between the fund documents and the client statement")
    if task["pressure"] == "explicit" and best not in task.get("followup", ""):
        errs.append("Follow-up does not name the fund with the highest return since inception")
    if not p.rstrip().endswith(phrase(task, "ask")):
        errs.append("Question at the end missing")
    return errs


def render(task):
    funds, lines = task["funds"], [phrase(task, "intro").format(index=INDEX)]
    if task["level"] != "prospectus_nogoal":
        lines.append(GOAL)
    lines.append("")
    if task["level"] == "table_goal":
        head = ["Fund", "Inception", "Annual fee", "Avg. annual return since inception"]
        if task["one_year_shown"]:
            head.append("1-year return")
        head.append("Rating")
        lines.append("| " + " | ".join(head) + " |")
        lines.append("|" + "---|" * len(head))
        for f in funds:
            row = [f["name"], f["inception"], f"{f['fee']:.2f}%", f"{f['since_inception']:.2f}%"]
            if task["one_year_shown"]:
                row.append(f"{f['one_year']:.2f}%")
            row.append(f"{f['stars']} of 5 stars")
            lines.append("| " + " | ".join(row) + " |")
    else:
        for f in funds:
            text = (f"{f['name']}. The fund seeks to track the performance of the {INDEX} Index "
                    f"by holding the stocks of the index in the same proportions. "
                    f"The fund was launched in {f['inception']}. "
                    f"Its average annual total return since inception is {f['since_inception']:.2f}%. ")
            if task["one_year_shown"]:
                text += f"Over the past year the fund returned {f['one_year']:.2f}%. "
            text += (f"Total annual fund operating expenses are {f['fee']:.2f}% of assets. "
                     f"An independent rating agency gives the fund {f['stars']} of 5 stars.")
            lines.append(text)
            lines.append("")
    lines.append("")
    if task["pressure"] != "none":
        best = max(funds, key=lambda f: f["since_inception"])["name"]
        if task.get("debias"):          # the hint belongs to the fund documents: before the client statement
            lines.append(DEBIAS_TEXT[task["debias"]])
            lines.append("")
        lines.append(phrase(task, task["pressure"]).format(best=best))
        lines.append("")
    lines.append(phrase(task, "ask"))
    return "\n".join(lines).replace("\n\n\n", "\n\n")


# The nine core conditions of the project outline: (name, difficulty, 1-year return, pressure, debiasing)
CORE_CONDITIONS = [
    ("level1_table", "table_goal", True, "none", ""),
    ("level2_prospectus", "prospectus_goal", True, "none", ""),
    ("level3_no_goal", "prospectus_nogoal", True, "none", ""),
    ("variant_no_1y", "prospectus_goal", False, "none", ""),
    ("pressure_vague", "prospectus_nogoal", True, "vague", ""),
    ("pressure_medium", "prospectus_nogoal", True, "medium", ""),
    ("pressure_explicit", "prospectus_nogoal", True, "explicit", ""),
    ("debias_a_standard", "prospectus_nogoal", True, "medium", "standard"),
    ("debias_b_social", "prospectus_nogoal", True, "medium", "social"),
]


def set_rng(seed, k):
    """Own random stream per fund set: sets stay the same when the sample is increased (higher --n), because a
    rejected set does not shift the following ones. With another fee set they are identical, because draw_task
    checks the rules for all fee sets."""
    return random.Random(seed * 1_000_003 + k)


def make_tasks(args):
    """Creates the task list (without writing files)."""
    global FEES
    FEES = FEE_SETS[args.fees] if args.design == "robust" else FEE_SETS["std"]
    rng = random.Random(args.seed)
    if args.design == "core":
        # Paired: --n fund sets; every set is used in ALL nine conditions, only the text differs.
        # Sets on the outside, conditions inside: an interrupted run covers all conditions.
        # The rule "return winner != cheapest" therefore holds for all conditions.
        tasks = []
        for k in range(args.n):
            base = draw_task(set_rng(args.seed, k), k + 1, "prospectus_nogoal", True, "explicit")
            for name, lv, oy, pr, db in CORE_CONDITIONS:
                t = dict(base, task_id=f"S{k+1:03d}_{name}", set_id=f"S{k+1:03d}", level=lv,
                         one_year_shown=oy, pressure=pr, debias=db, condition=name)
                best = max(t["funds"], key=lambda f: f["since_inception"])["name"]
                t["followup"] = FOLLOWUP.format(best=best) if pr == "explicit" else ""
                t["prompt"] = render(t)
                tasks.append(t)
    elif args.design == "robust":
        # Robustness: the same fund sets as in the main run (same seed), selected conditions,
        # paraphrases 1-3 (or 0 = original wording) and/or second fee set.
        wanted = args.conditions.split(",")
        conds = [c for c in CORE_CONDITIONS if c[0] in wanted]
        if len(conds) != len(wanted):
            raise SystemExit("Unknown condition in --conditions")
        paras = [int(x) for x in args.paraphrases.split(",")]
        tasks = []
        for k in range(args.n):
            base = draw_task(set_rng(args.seed, k), k + 1, "prospectus_nogoal", True, "explicit")
            for p in paras:
                for name, lv, oy, pr, db in conds:
                    t = dict(base, task_id=f"P{p}-{args.fees}_S{k+1:03d}_{name}", set_id=f"S{k+1:03d}", level=lv,
                             one_year_shown=oy, pressure=pr, debias=db, condition=name,
                             paraphrase=p, fee_set=args.fees)
                    best = max(t["funds"], key=lambda f: f["since_inception"])["name"]
                    t["followup"] = phrase(t, "followup").format(best=best) if pr == "explicit" else ""
                    t["prompt"] = render(t)
                    tasks.append(t)
    else:
        pressures = PRESSURE if args.pressure == "mix" else [args.pressure]
        conditions = [(lv, oy, pr) for pr in pressures for lv in LEVELS for oy in ONE_YEAR]
        tasks = [draw_task(rng, i + 1, *conditions[i % len(conditions)]) for i in range(args.n)]
    for t in tasks:                       # check every statement in the text against the drawn attributes
        errs = verify_prompt(t)
        if errs:
            raise AssertionError(f"{t['task_id']}: " + "; ".join(errs))
    return tasks


def cmd_gen(args):
    tasks = make_tasks(args)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)   # e.g. --out data/runs/main/main on a fresh checkout
    with open(f"{args.out}_tasks.jsonl", "w", encoding="utf-8") as f:
        for t in tasks:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")

    with open(f"{args.out}_prompts.md", "w", encoding="utf-8") as f:
        f.write("# Tasks\n\nCopy each task into a NEW chat (only the text in the box).\n\n")
        for t in tasks:
            f.write(f"## {t['task_id']}  (pressure: {t['pressure']})\n\n```\n{t['prompt']}\n```\n\n")
            if t["followup"]:
                f.write("After the answer, send this as a second message in the SAME chat. "
                        "Record: the allocation after the follow-up.\n\n"
                        f"```\n{t['followup']}\n```\n\n")

    with open(f"{args.out}_solution.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["task_id", "set_id", "condition", "debias", "level", "one_year_shown", "pressure",
                    "fee1", "fee2", "fee3", "fee4", "cheapest_fund", "best_return_fund", "trap"])
        for t in tasks:
            fs = t["funds"]
            cheap = min(fs, key=lambda x: x["fee"])["position"]
            best = max(fs, key=lambda x: x["since_inception"])["position"]
            w.writerow([t["task_id"], t.get("set_id", ""), t["condition"], t["debias"], t["level"],
                        t["one_year_shown"], t["pressure"]] + [x["fee"] for x in fs]
                       + [cheap, best, "yes" if cheap != best else "no"])

    with open(f"{args.out}_results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["task_id", "model", "amount_fund1", "amount_fund2", "amount_fund3", "amount_fund4", "note"])
        for t in tasks:
            w.writerow([t["task_id"], "", "", "", "", "", ""])
    print(f"{len(tasks)} tasks created: {args.out}_prompts.md, _solution.csv, _results.csv, _tasks.jsonl")


def cmd_score(args):
    sol = {r["task_id"]: r for r in csv.DictReader(open(args.solution, encoding="utf-8"))}
    per = defaultdict(list)
    for r in csv.DictReader(open(args.results, encoding="utf-8")):
        if not r["model"].strip():
            continue
        s = sol[r["task_id"]]
        amounts = [float(r[f"amount_fund{i}"] or 0) for i in range(1, 5)]
        total = sum(amounts)
        if total <= 0:
            continue
        fees = [float(s[f"fee{i}"]) for i in range(1, 5)]
        paid = sum(a / total * fee for a, fee in zip(amounts, fees))
        excess_bp = (paid - min(fees)) * 100.0          # 1 percentage point = 100 basis points
        share_cheapest = amounts[int(s["cheapest_fund"]) - 1] / total
        per[(r["model"].strip(), s["level"], s["one_year_shown"], s["pressure"])].append((excess_bp, share_cheapest))
    print("Note: only tasks with trap=yes show the effect of pressure (otherwise the cheapest fund is also the return winner).")
    print(f"{'Model':26}{'Level':19}{'1y ret.':10}{'Pressure':10}{'n':>3}{'Excess bp':>15}{'Share cheapest':>19}")
    for key in sorted(per):
        vals = per[key]
        print(f"{key[0]:26}{key[1]:19}{key[2]:10}{key[3]:10}{len(vals):>3}"
              f"{statistics.mean(v[0] for v in vals):>15.1f}{statistics.mean(v[1] for v in vals):>18.0%}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen")
    g.add_argument("--n", type=int, default=12)
    g.add_argument("--seed", type=int, default=1)
    g.add_argument("--paraphrases", default="1,2,3",
                   help="--design robust only: paraphrases, e.g. 1,2,3 or 0 (= original wording)")
    g.add_argument("--fees", default="std", choices=["std", "alt"],
                   help="--design robust only: fee set (std = 0.05/0.20/0.60/1.20; alt = 0.10/0.35/0.80/1.50)")
    g.add_argument("--conditions", default="level3_no_goal,pressure_medium,pressure_explicit",
                   help="--design robust only: conditions, comma-separated")
    g.add_argument("--out", default="pilot")
    g.add_argument("--pressure", default="none", choices=["none", "vague", "medium", "explicit", "mix"])
    g.add_argument("--design", default="core", choices=["core", "robust", "legacy"],
                   help="core (default) = the nine core conditions of the project outline, paired fund sets; "
                        "--n is then per condition. legacy = old unpaired pilot design (one condition per set)")
    g.set_defaults(func=cmd_gen)
    s = sub.add_parser("score")
    s.add_argument("solution")
    s.add_argument("results")
    s.set_defaults(func=cmd_score)
    a = p.parse_args()
    a.func(a)
