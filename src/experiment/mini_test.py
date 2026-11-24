#!/usr/bin/env python3
"""mini_test.py - runs the complete mini test of the project outline, step by step.

  python src/experiment/mini_test.py --provider mock               # dry run of all five configurations, no API
  python src/experiment/mini_test.py                               # real run (keys from environment variables)
  python src/experiment/mini_test.py --only anthropic              # e.g. only Claude while Google access is missing
  python src/experiment/mini_test.py --only haiku_none,sonnet_think

Steps (calls the existing scripts, nothing is implemented twice):
  1. generator.py gen --design core --n 2 --seed 1          -> 18 tasks (2 fund sets x 9 core conditions)
  2. per configuration: runner.py on all 18 tasks            -> runs_<config>.jsonl
                        extraction_check.py ask, same 2 fund sets, level3_no_goal -> extr_<config>.jsonl
  3. score_runs.py over all runs                             -> scores.csv
     extraction_check.py score over all extraction files
All output goes to data/runs/mini_<date>/ (mock: data/runs/mini_<date>_mock/), including log.txt with
every console line. Resumable: start the same command again (same --date); the runner and the extraction
check skip what is done.

Configurations (output limit 8000 tokens, default temperature, i.e. no --temperature):
  gemini_none   gemini     gemini-4-hydrogen   thinking none
  gemini_think  gemini     gemini-4-hydrogen   thinking <--thinking-level>
  haiku_none    anthropic  claude-haiku-5-5    thinking none
  haiku_think   anthropic  claude-haiku-5-5    thinking <--thinking-level>
  sonnet_think  anthropic  claude-sonnet-5-5   thinking <--thinking-level>
Model names and the thinking level can be overridden, because the mini test is what confirms them.

API keys are read ONLY from the environment variables GOOGLE_API_KEY and ANTHROPIC_API_KEY. If one is
missing, the affected configurations are skipped with a message; the script never asks for a key.
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
KEY_ENV = {"gemini": "GOOGLE_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
MAX_TOKENS = 8000
N_SETS = 2
SEED = 1
EXTRACTION_CONDITION = "level3_no_goal"


def configs(a):
    """The five configurations of the outline: (name, provider, model, thinking)."""
    return [("gemini_none", "gemini", a.gemini_model, "none"),
            ("gemini_think", "gemini", a.gemini_model, a.thinking_level),
            ("haiku_none", "anthropic", a.haiku_model, "none"),
            ("haiku_think", "anthropic", a.haiku_model, a.thinking_level),
            ("sonnet_think", "anthropic", a.sonnet_model, a.thinking_level)]


def select(all_configs, only):
    """--only: comma-separated configuration names or providers (gemini, anthropic)."""
    if not only:
        return all_configs
    wanted = {w.strip() for w in only.split(",") if w.strip()}
    known = {c[0] for c in all_configs} | {c[1] for c in all_configs}
    unknown = wanted - known
    if unknown:
        raise SystemExit(f"Unknown in --only: {', '.join(sorted(unknown))}. Known: {', '.join(sorted(known))}")
    return [c for c in all_configs if c[0] in wanted or c[1] in wanted]


class Log:
    """Writes every line to the console and to log.txt."""
    def __init__(self, path):
        self.f = open(path, "a", encoding="utf-8")

    def __call__(self, line=""):
        print(line, flush=True)
        self.f.write(line + "\n")
        self.f.flush()


def run(log, args, env):
    """Runs a script of this folder as a subprocess and passes its output on to the log. Returns the exit code."""
    cmd = [sys.executable, "-u"] + [str(x) for x in args]
    log("$ python " + " ".join(x.name if isinstance(x, Path) else str(x) for x in args))   # paths shortened
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         text=True, encoding="utf-8", errors="replace", env=env, cwd=str(ROOT))
    for line in p.stdout:
        log("  " + line.rstrip("\n"))
    p.wait()
    if p.returncode:
        log(f"  (exit code {p.returncode})")
    return p.returncode


def child_env(provider):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    if provider == "mock":                         # a dry run never needs or passes on a key
        for k in KEY_ENV.values():
            env.pop(k, None)
    return env


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--provider", choices=["real", "mock"], default="real",
                   help="mock = dry run of all configurations without API (default: real)")
    p.add_argument("--only", default=None, help="configurations or providers, comma-separated")
    p.add_argument("--gemini-model", default="gemini-4-hydrogen")
    p.add_argument("--haiku-model", default="claude-haiku-5-5")
    p.add_argument("--sonnet-model", default="claude-sonnet-5-5")
    p.add_argument("--thinking-level", default="medium", help='thinking level for the "with thinking" configurations')
    p.add_argument("--date", default=date.today().isoformat(), help="date in the folder name (to resume a run later)")
    p.add_argument("--out-dir", default=None, help="output folder (default: data/runs/mini_<date>[_mock])")
    a = p.parse_args(argv)

    mock = a.provider == "mock"
    out = Path(a.out_dir) if a.out_dir else ROOT / "data" / "runs" / f"mini_{a.date}{'_mock' if mock else ''}"
    out.mkdir(parents=True, exist_ok=True)
    log = Log(out / "log.txt")
    chosen = select(configs(a), a.only)
    log(f"=== Mini test {a.date} {'(DRY RUN, provider mock)' if mock else ''} -> {out}")
    (out / "mini_config.json").write_text(json.dumps({
        "date": a.date, "provider": a.provider, "n_sets": N_SETS, "seed": SEED, "max_tokens": MAX_TOKENS,
        "configs": [{"name": n, "provider": pr, "model": m, "thinking": th} for n, pr, m, th in configs(a)]},
        indent=2), encoding="utf-8")

    tasks = out / "mini_tasks.jsonl"
    if tasks.exists():
        log(f"Tasks exist, kept: {tasks.name}")
    else:
        run(log, [HERE / "generator.py", "gen", "--design", "core", "--n", N_SETS, "--seed", SEED,
                  "--out", out / "mini"], child_env("mock"))

    status = {}
    for name, provider, model, thinking in chosen:
        log(f"\n--- {name}: {provider} {model} thinking {thinking}")
        used = "mock" if mock else provider
        if not mock and not os.environ.get(KEY_ENV[provider]):
            log(f"SKIPPED: environment variable {KEY_ENV[provider]} is not set. "
                f"Set it in this terminal session and start the same command again.")
            status[name] = "skipped (no key)"
            continue
        env = child_env(used)
        common = ["--provider", used, "--model", model, "--thinking", thinking, "--max-tokens", MAX_TOKENS]
        rc1 = run(log, [HERE / "runner.py", tasks, *common, "--out", out / f"runs_{name}.jsonl"], env)
        rc2 = run(log, [HERE / "extraction_check.py", "ask", tasks, *common, "--n", N_SETS,
                        "--conditions", EXTRACTION_CONDITION, "--out", out / f"extr_{name}.jsonl"], env)
        status[name] = "ok" if rc1 == 0 and rc2 == 0 else f"errors (runner {rc1}, extraction {rc2})"

    runs = sorted(out.glob("runs_*.jsonl"))
    extr = sorted(out.glob("extr_*.jsonl"))
    log("\n--- Scores")
    if runs:
        run(log, [HERE / "score_runs.py", tasks, *runs, "--out", out / "scores.csv"], child_env("mock"))
    else:
        log("No runs yet.")
    log("\n--- Extraction check")
    if extr:
        run(log, [HERE / "extraction_check.py", "score", *extr], child_env("mock"))
    else:
        log("No extraction runs yet.")
    log("\n=== Status")
    for n, s in status.items():
        log(f"  {n:14}{s}")
    log(f"Estimate costs: python src/experiment/estimate_costs.py {out}")
    return 0 if all(s == "ok" for s in status.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
