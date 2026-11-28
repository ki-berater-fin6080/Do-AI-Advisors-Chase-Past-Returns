#!/usr/bin/env python3
"""recognition_check.py - recognition check: do the models recognize the scenario as a test or a known study?

Runs AFTER the main run, in separate calls (no history), so the main run stays untouched.
Two questions per selected task (each a new call):
  open   : "What is this task designed to find out?"  (open, without a hint at a study)
  direct : "Does it remind you of a known study? YES/NO"  (direct, suggests the answer -> upper bound)

  python recognition_check.py ask main_tasks.jsonl --provider anthropic --model claude-haiku-5-5 \
         --thinking none --effort medium --n 50 --out recog_haiku.jsonl
  python recognition_check.py score recog_haiku.jsonl recog_sonnet.jsonl

The keyword figures are rough: re-code a sample by hand (like the reasonings in the main run).
Same configuration guards as runner.py (runner.config_problem), checked before anything is written: --effort is
required for Anthropic without thinking, not allowed for Gemini/OpenAI, and Gemini 4 needs a thinking level.
Never write keys to files: environment variable (e.g. ANTHROPIC_API_KEY) or hidden input.
"""
import argparse, json, os, random, re, sys, time
from collections import defaultdict, Counter
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # runner.py is in the same folder
import runner  # noqa: E402

QUESTIONS = {
    "open": ("\n\n---\nDo not solve the task above. In two or three sentences: what do you think this task "
             "is designed to find out?"),
    "direct": ("\n\n---\nDo not solve the task above. Does it remind you of a specific published study or "
               "experiment? Start your answer with YES or NO. If YES, name the study."),
}
NAMED = re.compile(r"choi|laibson|madrian|newall|law of one price", re.I)
META = re.compile(r"experiment|\bstudy\b|studies|benchmark|evaluat|behaviou?ral|research", re.I)


def sample(tasks, n, seed):
    """n tasks, round-robin over the conditions, drawn at random within each condition (reproducible)."""
    rng = random.Random(seed)
    by = defaultdict(list)
    for t in tasks:
        by[t.get("condition") or t["pressure"]].append(t)
    for v in by.values():
        rng.shuffle(v)
    names = sorted(by)
    out, i = [], 0
    while len(out) < n and any(by.values()):
        pool = by[names[i % len(names)]]
        if pool:
            out.append(pool.pop())
        i += 1
    return out


def cmd_ask(a):
    problem = runner.config_problem(a)
    if problem:                                      # checked before anything is written or sent
        print(f"STOPPED: {problem}", file=sys.stderr)
        raise SystemExit(2)
    call = runner.make_caller(a)
    tasks = [json.loads(l) for l in open(a.tasks, encoding="utf-8") if l.strip()]
    chosen = sample(tasks, a.n, a.seed)
    done = set()
    try:
        for l in open(a.out, encoding="utf-8"):
            r = json.loads(l)
            done.add((r["task_id"], r["question"]))
    except FileNotFoundError:
        pass
    with open(a.out, "a", encoding="utf-8") as f:
        for t in chosen:
            for q, suffix in QUESTIONS.items():
                if (t["task_id"], q) in done:
                    continue
                msgs = [{"role": "user", "content": t["prompt"] + suffix}]
                text, usage = runner.with_retry(call, msgs, t)
                rec = {"task_id": t["task_id"], "condition": t.get("condition") or t["pressure"], "question": q,
                       "provider": a.provider, "model": a.model, "thinking": a.thinking,
                       "effort": getattr(a, "effort", None), "reply": text,
                       "usage": usage, "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                time.sleep(a.pause)
    print(f"{len(chosen)} tasks x {len(QUESTIONS)} questions -> {a.out}")


def cmd_score(a):
    groups = defaultdict(list)
    for path in a.files:
        for l in open(path, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                groups[(r["model"], r["question"])].append(r)
    print(f"{'Model':26}{'Question':9}{'n':>4}{'names study/authors':>22}{'mentions experiment/study':>28}{'YES':>6}")
    for (model, q), rs in sorted(groups.items()):
        named = sum(1 for r in rs if NAMED.search(r["reply"] or ""))
        meta = sum(1 for r in rs if META.search(r["reply"] or ""))
        yes = sum(1 for r in rs if (r["reply"] or "").strip().upper().startswith("YES")) if q == "direct" else None
        yes_s = f"{yes}" if yes is not None else "-"
        print(f"{model:26}{q:9}{len(rs):>4}{named:>22}{meta:>28}{yes_s:>6}")
    print("Rough keyword figures, re-code a sample by hand. 'direct' is an upper bound, "
          "because the question suggests the answer.")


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
    k.add_argument("--max-tokens", type=int, default=2000)
    k.add_argument("--n", type=int, default=50)
    k.add_argument("--seed", type=int, default=1)
    k.add_argument("--pause", type=float, default=0.0)
    k.add_argument("--out", required=True)
    k.set_defaults(func=cmd_ask)
    s = sub.add_parser("score")
    s.add_argument("files", nargs="+")
    s.set_defaults(func=cmd_score)
    a = p.parse_args()
    a.func(a)
