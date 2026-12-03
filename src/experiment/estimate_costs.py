#!/usr/bin/env python3
"""estimate_costs.py - projects the token use of the mini test onto the full scope of the project outline.

  python src/experiment/estimate_costs.py data/runs/mini_2026-11-25
  python src/experiment/estimate_costs.py data/runs/mini_2026-11-25 --prices data/runs/prices.json

Reads runs_<config>.jsonl and extr_<config>.jsonl in the folder (written by mini_test.py), computes per
configuration and condition the mean tokens per task (all answer rounds of a task together) and their spread,
and projects them onto the blocks of the outline (see scope()). Billed output = output tokens, plus thinking
tokens for Gemini (reported separately there); with Claude the thinking tokens are already part of the output.

  --extraction-sets 20   fund sets of the extraction check per configuration (measured tokens from extr_*.jsonl)
  --buffer 0.2           safety margin; the output shows the total with this buffer
  --cap-eur 20           D7 budget cap: the output shows the cost per core fund set (5 configurations x 9 conditions,
                         both rounds) and how many additional fund sets this amount pays for
  --planned-sets 130     the printed --cap for analyze.py --pilot is planned + additional fund sets
  --coder-codes FILE     code file of code_reasons.py: the coder cost per fund set (mean per core condition and
                         answer round x 5 configurations) is shown separately and added to the cost per fund set,
                         also in the --cap-eur conversion; without it the output is as before

D7 after the pilot (preregistration section 9): run it on the pilot folder, not on the mini test,
  python src/experiment/estimate_costs.py data/runs/main --cap-eur 20
and pass the printed --cap to analyze.py --pilot.

Prices are NOT in the code: they come from data/runs/prices.json, which the team fills in with date and
source (template: data/runs/prices.example.json). Without complete prices only the tokens are projected.
Not included: coding of the reasonings and the agent block (not specified yet).
"""
import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ["level1_table", "level2_prospectus", "level3_no_goal", "variant_no_1y", "pressure_vague",
        "pressure_medium", "pressure_explicit", "debias_a_standard", "debias_b_social"]
ROBUST = ["level3_no_goal", "pressure_medium", "pressure_explicit"]     # default conditions of --design robust
ALL = ["gemini_low", "gemini_think", "haiku_none", "haiku_think", "sonnet_none"]

EXTRACTION_SETS = 20   # fund sets of the extraction check per configuration (outline plan)
BUFFER = 0.2
CAP_EUR = 20.0         # D7: budget cap on top of the planned runs
PLANNED_SETS = 130


def scope(extraction_sets=EXTRACTION_SETS):
    """Scope of the project outline. tasks = fund sets x versions per condition; per config the token means of
    the listed conditions are summed. "calls" blocks use the mean of the first answer round over all conditions,
    "extraction" blocks the measured mean per call from extr_<config>.jsonl."""
    return [
        {"block": "Core (130 sets x 9 conditions)", "configs": ALL, "conditions": CORE, "tasks": 130},
        {"block": "Paraphrases (50 x 3 cond. x 3 versions)", "configs": ALL, "conditions": ROBUST, "tasks": 50 * 3},
        {"block": "Second fee set (100 x 2 cond.)", "configs": ["haiku_think", "sonnet_none"],
         "conditions": ["level3_no_goal", "pressure_medium"], "tasks": 100},
        # thinking-level check with Haiku (approved by Luca and Jannek; Sonnet has no thinking configuration, C13)
        {"block": "Thinking-level check (50 x 3, Haiku)", "configs": ["haiku_think"], "conditions": ROBUST,
         "tasks": 50},
        {"block": "Recognition check (50 x 2 questions)", "configs": ALL, "calls": 50 * 2},
        {"block": f"Extraction check ({extraction_sets} sets)", "configs": ALL, "extraction": extraction_sets},
    ]


SCOPE = scope()
CV_LIMIT = 0.3      # coefficient of variation of the billed output tokens above which the spread counts as large


def condition_of(task_id):
    return task_id.split("_", 1)[1] if "_" in task_id else task_id


def billed(turn, provider):
    """(input tokens, billed output tokens) of one answer round."""
    u = turn.get("usage") or {}
    out = u.get("out") or 0
    if provider == "gemini":                    # Gemini reports thinking tokens separately; billed as output
        out += u.get("thoughts") or 0
    return u.get("in") or 0, out


def load(folder):
    """{config: {"model", "provider", "tasks": {condition: [(in, out) per task]}, "first": [(in, out) round 1],
    "extr": [(in, out) per extraction call]}}"""
    data = {}
    for path in sorted(Path(folder).glob("runs_*.jsonl")):
        name = path.stem[len("runs_"):]
        d = {"model": None, "provider": None, "tasks": defaultdict(list), "first": [], "extr": []}
        for line in open(path, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            d["model"], d["provider"] = r.get("model"), r.get("provider")
            rounds = [billed(t, r.get("provider")) for t in r["turns"]]
            if not rounds:
                continue
            d["tasks"][condition_of(r["task_id"])].append((sum(x[0] for x in rounds), sum(x[1] for x in rounds)))
            d["first"].append(rounds[0])
        data[name] = d
    for path in sorted(Path(folder).glob("extr_*.jsonl")):
        name = path.stem[len("extr_"):]
        d = data.setdefault(name, {"model": None, "provider": None, "tasks": defaultdict(list), "first": [],
                                   "extr": []})
        for line in open(path, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                d["model"] = d["model"] or r.get("model")
                d["extr"].append(billed(r, r.get("provider")))
    return data


def mean_pair(pairs):
    return (statistics.mean(p[0] for p in pairs), statistics.mean(p[1] for p in pairs)) if pairs else None


def cv(values):
    """Coefficient of variation; 0 if fewer than two values or mean 0."""
    if len(values) < 2 or statistics.mean(values) == 0:
        return 0.0
    return statistics.stdev(values) / statistics.mean(values)


def load_prices(path):
    """Returns (price function or None, problem text)."""
    if not Path(path).exists():
        return None, f"{path} not found (template: data/runs/prices.example.json)"
    p = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = [k for k in ("date", "source", "eur_per_unit") if p.get(k) in (None, "")]
    for model, v in (p.get("per_million_tokens") or {}).items():
        missing += [f"{model}.{k}" for k in ("input", "output") if v.get(k) is None]
    if missing:
        return None, f"{path} incomplete: {', '.join(missing)}"
    table = p["per_million_tokens"]
    rate = float(p["eur_per_unit"])

    def price(model, tokens_in, tokens_out):
        if model not in table:
            raise KeyError(model)
        return (tokens_in * table[model]["input"] + tokens_out * table[model]["output"]) / 1e6 * rate
    return price, f"prices from {path}: {p['date']}, {p['source']}"


def project(data, scope=SCOPE):
    """Rows (block, config, model, tokens_in, tokens_out) or None if the configuration has no data."""
    rows = []
    for b in scope:
        for c in b["configs"]:
            d = data.get(c)
            if not d:
                rows.append((b["block"], c, None, None, None))
                continue
            if "calls" in b or "extraction" in b:
                m = mean_pair(d["first"] if "calls" in b else d["extr"])
                if m is None:
                    rows.append((b["block"], c, d["model"], None, None))
                    continue
                k = b.get("calls") or b["extraction"]
                tin, tout = k * m[0], k * m[1]
            else:
                means = [mean_pair(d["tasks"].get(cond, [])) for cond in b["conditions"]]
                if any(m is None for m in means):
                    rows.append((b["block"], c, d["model"], None, None))
                    continue
                tin = b["tasks"] * sum(m[0] for m in means)
                tout = b["tasks"] * sum(m[1] for m in means)
            rows.append((b["block"], c, d["model"], tin, tout))
    return rows


def spread(data):
    """Rows (config, condition, n, mean in, mean out, cv out) and the largest cv."""
    rows, worst = [], 0.0
    for c, d in data.items():
        for cond in CORE:
            pairs = d["tasks"].get(cond, [])
            if not pairs:
                continue
            m = mean_pair(pairs)
            v = cv([p[1] for p in pairs])
            worst = max(worst, v)
            rows.append((c, cond, len(pairs), m[0], m[1], v))
    return rows, worst


def with_buffer(total, buffer):
    return total * (1 + buffer)


def cost_per_set(data, price):
    """EUR of one additional core fund set: all five configurations x all nine core conditions, mean tokens per task
    (both answer rounds). Returns (EUR or None, configurations without data or price)."""
    total, missing = 0.0, []
    for c in ALL:
        d = data.get(c)
        means = [mean_pair(d["tasks"].get(cond, [])) for cond in CORE] if d else [None]
        if any(m is None for m in means):
            missing.append(c)
            continue
        try:
            total += sum(price(d["model"], m[0], m[1]) for m in means)
        except KeyError:
            missing.append(c)
    return (None if missing else total), missing


def load_codes(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def coder_cost_per_set(codes, price):
    """EUR for coding one core fund set: mean coder cost per answer round for each core condition and round (from a
    code file of code_reasons.py), times the five configurations. Returns (EUR or None, coder model, problem)."""
    models = sorted({(c.get("coder") or {}).get("model") or "" for c in codes})
    if len(models) != 1 or not models[0]:
        return None, ", ".join(models), "the code file must come from exactly one coder model"
    model = models[0]
    cells = defaultdict(list)
    for c in codes:
        provider = (c.get("coder") or {}).get("provider")
        tin, tout = billed(c, provider)                # Gemini coder: thinking billed as output
        cells[(c.get("condition"), c.get("turn"))].append((tin, tout))
    missing = [cond for cond in CORE if not any(k[0] == cond for k in cells)]
    if missing:
        return None, model, f"no coded answers for {', '.join(missing)}"
    try:
        per_config = sum(price(model, *mean_pair(v)) for (cond, _), v in cells.items() if cond in CORE)
    except KeyError:
        return None, model, f"no price for {model}"
    return per_config * len(ALL), model, ""


def extra_sets(cap_eur, per_set):
    """Number of whole additional fund sets the amount pays for (D7 budget cap)."""
    return int(cap_eur // per_set) if per_set and per_set > 0 else None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder")
    p.add_argument("--prices", default=str(ROOT / "data" / "runs" / "prices.json"))
    p.add_argument("--extraction-sets", type=int, default=EXTRACTION_SETS,
                   help="fund sets of the extraction check per configuration")
    p.add_argument("--buffer", type=float, default=BUFFER, help="safety margin, e.g. 0.2 = +20 %%")
    p.add_argument("--cap-eur", type=float, default=CAP_EUR,
                   help="D7 budget cap in EUR on top of the planned runs (default 20)")
    p.add_argument("--coder-codes", default=None,
                   help="code file of code_reasons.py (e.g. data/runs/coder_compare_2026-11-29/codes_haiku_think.jsonl): "
                        "adds the coder cost per fund set, shown separately, also in the --cap-eur conversion")
    p.add_argument("--planned-sets", type=int, default=PLANNED_SETS,
                   help="planned fund sets; the printed --cap for analyze.py is this plus the additional sets")
    a = p.parse_args(argv)
    sc = scope(a.extraction_sets)
    data = load(a.folder)
    if not data:
        raise SystemExit(f"No runs_*.jsonl in {a.folder}")

    srows, worst = spread(data)
    print("Mean tokens per task (all rounds), mini test:")
    print(f"{'Config':14}{'Condition':22}{'n':>3}{'input':>10}{'output':>10}{'CV out':>8}")
    for c, cond, n, tin, tout, v in srows:
        print(f"{c:14}{cond:22}{n:>3}{tin:>10.0f}{tout:>10.0f}{v:>8.2f}")
    print("output = billed output (Gemini: output + thinking; Claude: thinking already included).")
    if all(r[3] == 0 and r[4] == 0 for r in srows):
        print("All token counts are 0: these are dry runs (provider mock), the projection below is meaningless.")

    price, note = load_prices(a.prices)
    rows = project(data, sc)
    print(f"\nProjection onto the outline scope ({note}):")
    print(f"{'Block':42}{'Config':14}{'input tok.':>13}{'output tok.':>13}{'EUR':>10}")
    per_block, total, incomplete = defaultdict(float), 0.0, []
    for block, c, model, tin, tout in rows:
        if tin is None:
            print(f"{block:42}{c:14}{'no data':>13}")
            incomplete.append(c)
            continue
        eur = ""
        if price:
            try:
                v = price(model, tin, tout)
                per_block[block] += v
                total += v
                eur = f"{v:.2f}"
            except KeyError:
                eur = "no price"
                incomplete.append(c)
        print(f"{block:42}{c:14}{tin:>13,.0f}{tout:>13,.0f}{eur:>10}")
    if price:
        print("\nEUR per block:")
        for b in sc:
            print(f"  {b['block']:42}{per_block[b['block']]:>10.2f}")
        print(f"  {'Total':42}{total:>10.2f}")
        print(f"  {f'Total with buffer (+{a.buffer:.0%})':42}{with_buffer(total, a.buffer):>10.2f}")
        per_set, missing = cost_per_set(data, price)
        print(f"\nBudget cap D7 (core: {len(ALL)} configurations x {len(CORE)} conditions, both rounds):")
        if per_set is None:
            print(f"  cost per fund set not computable: no data or no price for {', '.join(missing)}")
        else:
            print(f"  cost per fund set: {per_set:.4f} EUR" + (" (runs)" if a.coder_codes else ""))
            if a.coder_codes:
                coder, model, problem = coder_cost_per_set(load_codes(a.coder_codes), price)
                if coder is None:
                    print(f"  coder cost per fund set not computable ({a.coder_codes}): {problem}; "
                          f"the figures below are without the coder")
                else:
                    print(f"  coder cost per fund set: {coder:.4f} EUR ({model}, from {a.coder_codes}); for the "
                          f"planned {a.planned_sets} fund sets {coder * a.planned_sets:.2f} EUR")
                    per_set += coder
                    print(f"  cost per fund set with coder: {per_set:.4f} EUR")
            n = extra_sets(a.cap_eur, per_set)
            print(f"  {a.cap_eur:g} EUR pays for {n} additional fund sets: analyze.py --pilot --planned-sets "
                  f"{a.planned_sets} --cap {a.planned_sets + n}")
    if incomplete:
        print(f"Incomplete: no data or no price for {', '.join(sorted(set(incomplete)))}; "
              f"the totals are too low.")
    if a.coder_codes:
        print("Not included in the totals: coding of the reasonings (only as cost per fund set above), agent block "
              "(not specified yet).")
    else:
        print("Not included: coding of the reasonings, agent block (not specified yet).")

    if worst > CV_LIMIT:
        print(f"\nSPREAD LARGE: largest CV of the output tokens {worst:.2f} > {CV_LIMIT}. "
              f"Outline: extend the mini test to 5 fund sets (mini_test.py --n-sets 5) before relying on this "
              f"estimate.")
    else:
        print(f"\nSpread small: largest CV of the output tokens {worst:.2f} <= {CV_LIMIT} "
              f"(with only a few fund sets per condition a rough indication).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
