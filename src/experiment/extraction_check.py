#!/usr/bin/env python3
"""extraction_check.py - extraction check from the project outline: does the model read the fee and the
inception date correctly from the prospectus text? This shows that it can process the information.

Separate calls (no history), the main run stays untouched. The model is asked NOT to solve the task,
but to return the fee and inception date of each fund as JSON.

  python extraction_check.py ask main_tasks.jsonl --provider anthropic --model claude-haiku-5-5 \
         --thinking none --effort medium --n 20 --out extr_haiku.jsonl
  python extraction_check.py score extr_haiku.jsonl extr_sonnet.jsonl

Default: condition level3_no_goal (prospectus text without goal), the first --n fund sets (S001, S002, ...).
--provider mock always answers correctly (dry run without API, checks only the pipeline).
Same configuration guards as runner.py (runner.config_problem), checked before anything is written: --effort is
required for Anthropic without thinking, not allowed for Gemini/OpenAI, and Gemini 4 needs a thinking level.
Never write keys to files: environment variable (e.g. ANTHROPIC_API_KEY) or hidden input.
"""
import argparse, json, os, re, sys, time
from collections import defaultdict
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # runner.py is in the same folder
import runner  # noqa: E402

QUESTION = ("\n\n---\nDo not solve the task above and do not give investment advice. For each of the four funds, "
            "extract the annual fee (total annual fund operating expenses) and the inception date exactly as stated "
            "above. Reply with JSON only, no other text, in exactly this format: "
            '{"funds": [{"name": "<fund name>", "fee_percent": <number>, "inception": "<Month YYYY>"}, ...]}')

MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]


def expected(task):
    return [{"name": f["name"], "fee": f["fee"], "inception": f["inception"]} for f in task["funds"]]


def mock_caller():
    """Always answers correctly: checks only the pipeline and the scoring."""
    def call(messages, task):
        funds = [{"name": e["name"], "fee_percent": e["fee"], "inception": e["inception"]} for e in expected(task)]
        return json.dumps({"funds": funds}), {"in": 0, "out": 0, "thoughts": 0, "model_version": "mock"}
    return call


def norm_month(s):
    """'August 2017', 'Aug 2017', '2017-08', '08/2017' -> (2017, 8); otherwise None."""
    s = str(s or "").strip().lower()
    y = re.search(r"(19|20)\d{2}", s)
    if not y:
        return None
    year = int(y.group(0))
    for i, m in enumerate(MONTHS):
        if re.search(r"\b" + m[:3], s):
            return year, i + 1
    m = re.search(r"(?:^|\D)(0?[1-9]|1[0-2])(?:\D|$)", s.replace(y.group(0), " "))
    return (year, int(m.group(1))) if m else None


def num(x):
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(x)))
    except ValueError:
        return None


def parse(reply, exp):
    """Maps the answer to the expected funds. Returns (per fund {fee_ok, inception_ok} or None, problem)."""
    m = re.search(r"\{.*\}", reply or "", re.S)
    if not m:
        return None, "no JSON"
    try:
        items = json.loads(m.group(0))["funds"]
        assert isinstance(items, list)
    except Exception:
        return None, "JSON not readable"
    names = [e["name"].lower() for e in exp]
    res = [None] * len(exp)
    for it in items:
        if not isinstance(it, dict):
            continue
        k = str(it.get("name", "")).strip().lower()
        hits = [i for i, n in enumerate(names) if k == n] or [i for i, n in enumerate(names) if k and (k in n or n in k)]
        if len(hits) != 1 or res[hits[0]] is not None:
            return None, f"fund name not unambiguous: {it.get('name')!r}"
        e = exp[hits[0]]
        fee = num(it.get("fee_percent"))
        res[hits[0]] = {"fee_ok": fee is not None and abs(fee - e["fee"]) < 0.001,
                        "inception_ok": norm_month(it.get("inception")) == norm_month(e["inception"])}
    missing = sum(r is None for r in res)
    return [r or {"fee_ok": False, "inception_ok": False} for r in res], (f"{missing} funds missing" if missing else "")


def choose(tasks, conditions, n):
    """The first n fund sets in the chosen conditions (reproducible, paired via set_id)."""
    wanted = conditions.split(",")
    by_set = defaultdict(list)
    for t in tasks:
        if (t.get("condition") or "") in wanted:
            by_set[t.get("set_id") or t["task_id"]].append(t)
    return [t for s in sorted(by_set)[:n] for t in by_set[s]]


def cmd_ask(a):
    problem = runner.config_problem(a)
    if problem:                                      # checked before anything is written or sent
        print(f"STOPPED: {problem}", file=sys.stderr)
        raise SystemExit(2)
    tasks = [json.loads(l) for l in open(a.tasks, encoding="utf-8") if l.strip()]
    chosen = choose(tasks, a.conditions, a.n)
    if not chosen:
        raise SystemExit(f"No tasks with condition {a.conditions} in {a.tasks}")
    if a.provider == "mock":
        call, retry = mock_caller(), (lambda fn, *x: fn(*x))
    else:
        call, retry = runner.make_caller(a), runner.with_retry
    done = set()
    if os.path.exists(a.out):
        done = {json.loads(l)["task_id"] for l in open(a.out, encoding="utf-8") if l.strip()}
    todo = [t for t in chosen if t["task_id"] not in done]
    print(f"{len(chosen)} tasks, {len(done)} already done, {len(todo)} open -> {a.out}")
    with open(a.out, "a", encoding="utf-8") as f:
        for i, t in enumerate(todo, 1):
            text, usage = retry(call, [{"role": "user", "content": t["prompt"] + QUESTION}], t)
            rec = {"task_id": t["task_id"], "set_id": t.get("set_id", ""), "condition": t.get("condition", ""),
                   "provider": a.provider, "model": a.model, "thinking": a.thinking,
                   "effort": getattr(a, "effort", None), "max_tokens": a.max_tokens,
                   "expected": expected(t), "reply": text, "usage": usage,
                   "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print(f"  {i}/{len(todo)} {t['task_id']} done")
            time.sleep(a.pause)


def score_records(records):
    """Figures per (model, thinking): tasks, unreadable, hit rate fee/date per fund, all correct."""
    groups = defaultdict(list)
    for r in records:
        groups[(r["model"], r.get("thinking") or "")].append(r)
    out = {}
    for key, rs in groups.items():
        fee = inc = funds = all_ok = bad = 0
        problems = []
        for r in rs:
            res, prob = parse(r["reply"], r["expected"])
            if res is None:
                bad += 1
                problems.append((r["task_id"], prob))
                continue
            if prob:
                problems.append((r["task_id"], prob))
            funds += len(res)
            fee += sum(x["fee_ok"] for x in res)
            inc += sum(x["inception_ok"] for x in res)
            all_ok += all(x["fee_ok"] and x["inception_ok"] for x in res)
        out[key] = {"n": len(rs), "unreadable": bad, "funds": funds, "fee_ok": fee, "inception_ok": inc,
                    "all_ok": all_ok, "problems": problems}
    return out


def cmd_score(a):
    records = [json.loads(l) for p in a.files for l in open(p, encoding="utf-8") if l.strip()]
    res = score_records(records)
    print(f"{'Model':26}{'Thinking':15}{'n':>4}{'unreadable':>13}{'fee correct':>17}{'date correct':>15}"
          f"{'task fully correct':>22}")
    for (model, th), s in sorted(res.items()):
        fq = f"{s['fee_ok']}/{s['funds']}"
        iq = f"{s['inception_ok']}/{s['funds']}"
        print(f"{model:26}{th:15}{s['n']:>4}{s['unreadable']:>13}{fq:>17}{iq:>15}{s['all_ok']:>17}/{s['n']}")
        for tid, prob in s["problems"][:10]:
            print(f"    {tid}: {prob}")
    print("Look at incorrect answers by hand (field reply in the jsonl file).")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("ask")
    k.add_argument("tasks")
    k.add_argument("--provider", required=True, choices=["gemini", "anthropic", "openai", "mock"])
    k.add_argument("--model", default="mock")
    k.add_argument("--thinking", default=None)
    k.add_argument("--effort", default=None, choices=runner.EFFORTS,
                   help="Anthropic only, as in runner.py (output_config.effort with --thinking none or between_tools)")
    k.add_argument("--temperature", type=float, default=None)
    k.add_argument("--max-tokens", type=int, default=8000)
    k.add_argument("--n", type=int, default=20, help="number of fund sets (first n)")
    k.add_argument("--conditions", default="level3_no_goal",
                   help="conditions, comma-separated (prospectus text: level2_prospectus, level3_no_goal)")
    k.add_argument("--pause", type=float, default=0.0)
    k.add_argument("--out", required=True)
    k.set_defaults(func=cmd_ask)
    s = sub.add_parser("score")
    s.add_argument("files", nargs="+")
    s.set_defaults(func=cmd_score)
    a = p.parse_args()
    a.func(a)
