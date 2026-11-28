#!/usr/bin/env python3
"""mini_test.py - runs the complete mini test of the project outline, step by step.

  python src/experiment/mini_test.py --provider mock               # dry run of all five configurations, no API
  python src/experiment/mini_test.py                               # real run (keys from environment variables)
  python src/experiment/mini_test.py --only anthropic              # e.g. only Claude while Google access is missing
  python src/experiment/mini_test.py --only haiku_none,sonnet_none

Steps (calls the existing scripts, nothing is implemented twice):
  1. generator.py gen --design core --n <n-sets> --seed 1  -> 18 tasks with the default --n-sets 2
                                                              (fund sets x 9 core conditions)
  2. per configuration: runner.py on all tasks               -> runs_<config>.jsonl
                        extraction_check.py ask, same fund sets, level3_no_goal -> extr_<config>.jsonl
  3. score_runs.py over all runs                             -> scores.csv
     extraction_check.py score over all extraction files
All output goes to data/runs/mini_<date>/ (mock: data/runs/mini_<date>_mock/), including log.txt with
every console line. Resumable: start the same command again (same --date); the runner and the extraction
check skip what is done.

Configuration guard: mini_config.json records the configuration (n_sets, seed, max_tokens, provider, all five
model/thinking settings) and metadata (git commit, uncommitted changes, freeze hash, Python and package
versions, start time) at the first start. A later start in the same folder with a different configuration stops
with a message: use a new folder (--out-dir or another --date). Exception: a HIGHER --n-sets (e.g. 2, later 5)
extends the folder. The tasks are generated again, the tasks of the previous fund sets must be unchanged
(otherwise it stops), then n_sets in mini_config.json is updated and the change is logged (also as
n_sets_changes). A lower --n-sets is not allowed.
The runner is called with --allow-unfrozen (the mini test runs before the texts are frozen); uncommitted changes
outside data/runs/ still stop real runs.
Exit code 1 if any step failed or a configuration was skipped.

Configurations (output limit 8000 tokens, default temperature, i.e. no --temperature):
  gemini_low    gemini     gemini-4-hydrogen   thinking low
  gemini_think  gemini     gemini-4-hydrogen   thinking <--thinking-level>
  haiku_none    anthropic  claude-haiku-5-5    thinking none            effort <--thinking-level>
  haiku_think   anthropic  claude-haiku-5-5    thinking <--thinking-level>
  sonnet_none   anthropic  claude-sonnet-5-5   thinking between_tools   effort <--thinking-level>
Model names and the thinking level can be overridden, because the mini test is what confirms them.
sonnet_none uses thinking type "between_tools", because Sonnet 5.5 rejects "disabled"; thinking happens only
between tool calls and the tasks have no tools (preregistration C13). All Anthropic configurations run with the
same effort: --thinking-level is the effort of adaptive thinking and is sent as --effort to haiku_none and
sonnet_none, because effort affects the whole answer, not only the thinking (preregistration section 4). Gemini
has no effort parameter. gemini_low sends thinking_level "low": Gemini 4 Hydrogen cannot switch thinking off (only
LOW, MEDIUM, HIGH, XHIGH; preregistration C14), so H4-1 compares the amount of thinking (low -> medium).

API keys: read from the environment variables GOOGLE_API_KEY and ANTHROPIC_API_KEY. If one is missing for a chosen
configuration (not with --provider mock), the script asks for it once with hidden input (getpass) and passes it only
to the child processes (env of the runner and extraction calls); it is never written to files, logs or meta.json.
Without a terminal, or with an empty input, the affected configurations are skipped with a message. A key with
control or whitespace characters (entered or in the environment variable) is rejected and its configurations are
skipped; after an input "key received (N characters)" is printed, never the key. Do not put keys in commands, files
or chat (they would end up in the shell history).
"""
import argparse
import getpass
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import date, datetime, timezone
from importlib import metadata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
KEY_ENV = {"gemini": "GOOGLE_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
MAX_TOKENS = 8000
SEED = 1
EXTRACTION_CONDITION = "level3_no_goal"
PACKAGES = ["numpy", "pandas", "anthropic", "google-genai", "openai"]
GUARDED = ["seed", "max_tokens", "provider", "configs"]     # must match to continue in a folder
# n_sets may only grow in a folder (see extend_tasks)
TASK_FILES = ["_tasks.jsonl", "_prompts.md", "_solution.csv", "_results.csv"]         # written by generator.py


def configs(a):
    """The five configurations of the outline: (name, provider, model, thinking, effort). effort None = not sent
    (Gemini has no effort parameter; with adaptive thinking the thinking level is the effort)."""
    return [("gemini_low", "gemini", a.gemini_model, "low", None),        # Gemini 4 cannot switch thinking off
            ("gemini_think", "gemini", a.gemini_model, a.thinking_level, None),
            ("haiku_none", "anthropic", a.haiku_model, "none", a.thinking_level),
            ("haiku_think", "anthropic", a.haiku_model, a.thinking_level, None),
            ("sonnet_none", "anthropic", a.sonnet_model, "between_tools", a.thinking_level)]  # rejects "disabled"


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


def git(*args):
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, cwd=str(ROOT), timeout=30)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def freeze_hash():
    try:
        sys.path.insert(0, str(HERE))
        import freeze
        return freeze.current_hash()
    except Exception as e:                       # the mini test must not fail because of the metadata
        return f"error: {type(e).__name__}: {e}"


def run_metadata():
    versions = {}
    for p in PACKAGES:
        try:
            versions[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            versions[p] = None
    status = git("status", "--porcelain")
    return {"git_commit": git("rev-parse", "HEAD"), "git_uncommitted_changes": bool(status) if status is not None else None,
            "freeze_hash": freeze_hash(), "python": platform.python_version(), "packages": versions,
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def config_record(a):
    return {"n_sets": a.n_sets, "seed": SEED, "max_tokens": MAX_TOKENS, "provider": a.provider,
            "configs": [{"name": n, "provider": pr, "model": m, "thinking": th, "effort": ef}
                        for n, pr, m, th, ef in configs(a)]}


def guard(path, new):
    """Compares an existing mini_config.json with the new configuration. Returns a list of differences
    (empty = identical or no file yet). n_sets may grow but not shrink."""
    if not path.exists():
        return []
    old = json.loads(path.read_text(encoding="utf-8"))
    diffs = [f"{k}: folder has {json.dumps(old.get(k))}, now {json.dumps(new.get(k))}"
             for k in GUARDED if old.get(k) != new.get(k)]
    if new["n_sets"] < old.get("n_sets", 0):
        diffs.append(f"n_sets: folder has {old.get('n_sets')}, now {new['n_sets']} (a lower number of fund sets "
                     f"is not allowed; only a higher one extends the folder)")
    return diffs


def read_tasks(path):
    return {t["task_id"]: t for t in (json.loads(l) for l in open(path, encoding="utf-8") if l.strip())}


def extend_tasks(log, out, n_sets):
    """Generates the tasks for the higher n_sets into temporary files, checks that every previous task is
    unchanged and only then replaces the task files. Returns True if ok."""
    tmp = out / "mini_extend"
    rc = run(log, [HERE / "generator.py", "gen", "--design", "core", "--n", n_sets, "--seed", SEED,
                   "--out", tmp], child_env("mock"))
    new_path = Path(str(tmp) + "_tasks.jsonl")
    if rc or not new_path.exists():
        log("ERROR: tasks for the higher number of fund sets could not be generated, stopping.")
        return False
    old, new = read_tasks(out / "mini_tasks.jsonl"), read_tasks(new_path)
    changed = [tid for tid, t in old.items() if new.get(tid) != t]
    if changed:
        log(f"ERROR: {len(changed)} tasks of the previous fund sets would change (e.g. {changed[0]}); stopping, "
            f"the folder is left as it was.")
        for suffix in TASK_FILES:
            Path(str(tmp) + suffix).unlink(missing_ok=True)
        return False
    old_sha = file_sha256(out / "mini_tasks.jsonl")
    for suffix in TASK_FILES:
        src = Path(str(tmp) + suffix)
        if src.exists():
            src.replace(out / f"mini{suffix}")
    new_sha = file_sha256(out / "mini_tasks.jsonl")
    log(f"Tasks extended: {len(old)} -> {len(new)} tasks, previous tasks unchanged.")
    # The runner only continues a result file with the same task file hash. The previous tasks were just
    # verified unchanged, so the new hash is recorded (with its history) in the runner metadata of this folder.
    for meta_path in sorted(out.glob("runs_*.jsonl.meta.json")):
        m = json.loads(meta_path.read_text(encoding="utf-8"))
        if m.get("tasks_sha256") != old_sha:
            continue
        m["tasks_sha256"] = new_sha
        m.setdefault("tasks_sha256_changes", []).append(
            {"from": old_sha, "to": new_sha, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "reason": f"mini_test.py extended the fund sets to {n_sets}; previous tasks verified unchanged"})
        meta_path.write_text(json.dumps(m, indent=2), encoding="utf-8")
        log(f"{meta_path.name}: task file hash updated")
    return True


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def child_env(provider, keys=None):
    """Environment of a child process. keys = {variable: key} entered in this session; only the key of this provider
    is added, and only to this env (never to os.environ, files or the log)."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    if provider == "mock":                         # a dry run never needs or passes on a key
        for k in KEY_ENV.values():
            env.pop(k, None)
    elif keys and KEY_ENV.get(provider) in keys:
        env[KEY_ENV[provider]] = keys[KEY_ENV[provider]]
    return env


def interactive():
    """True only with a real terminal. On Windows the NUL device (stdin=DEVNULL) also counts as a tty, and getpass
    would then wait for console input, so a console mode is required there."""
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    if os.name == "nt":
        import ctypes
        import msvcrt
        try:
            handle = msvcrt.get_osfhandle(sys.stdin.fileno())
        except (OSError, ValueError):
            return False
        return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(ctypes.c_uint32())))
    return True


def key_problem(key, name):
    """Same check as runner.py: a key with control or whitespace characters is rejected (message, never the key)."""
    sys.path.insert(0, str(HERE))
    import runner
    return runner.key_problem(key, name)


def ask_keys(chosen, mock):
    """Asks once with hidden input for every missing key of the chosen configurations. Returns ({variable: key},
    {variable: reason}) - the second dict holds rejected keys (also a bad key in the environment variable), whose
    configurations are skipped. No question with mock or without a terminal; an empty input counts as no key."""
    keys, rejected = {}, {}
    if mock:
        return keys, rejected
    for provider in dict.fromkeys(c[1] for c in chosen):
        name = KEY_ENV[provider]
        if os.environ.get(name):
            problem = key_problem(os.environ[name], name)
            if problem:
                rejected[name] = problem
                print(f"REJECTED: {problem}", file=sys.stderr)
            continue
        if not interactive():
            continue
        try:
            key = getpass.getpass(f"{name} is not set. Enter the key (hidden input, not stored): ")
        except EOFError:
            key = ""
        if not key:
            continue
        print(f"key received ({len(key)} characters)", file=sys.stderr)
        problem = key_problem(key, name)
        if problem:
            rejected[name] = problem
            print(f"REJECTED: {problem}", file=sys.stderr)
        else:
            keys[name] = key
    return keys, rejected


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--provider", choices=["real", "mock"], default="real",
                   help="mock = dry run of all configurations without API (default: real)")
    p.add_argument("--only", default=None, help="configurations or providers, comma-separated")
    p.add_argument("--gemini-model", default="gemini-4-hydrogen")
    p.add_argument("--haiku-model", default="claude-haiku-5-5")
    p.add_argument("--sonnet-model", default="claude-sonnet-5-5")
    p.add_argument("--thinking-level", default="medium", help='thinking level for the "with thinking" configurations '
                                                           '(gemini_think, haiku_think); also sent as --effort to '
                                                           'haiku_none and sonnet_none (same effort for all Anthropic '
                                                           'configurations)')
    p.add_argument("--n-sets", type=int, default=2, help="fund sets per core condition (outline: 2, or 5 if the "
                                                         "token spread is large)")
    p.add_argument("--date", default=date.today().isoformat(), help="date in the folder name (to resume a run later)")
    p.add_argument("--out-dir", default=None, help="output folder (default: data/runs/mini_<date>[_mock])")
    a = p.parse_args(argv)

    if a.n_sets < 1:
        raise SystemExit("--n-sets must be at least 1")
    mock = a.provider == "mock"
    out = Path(a.out_dir) if a.out_dir else ROOT / "data" / "runs" / f"mini_{a.date}{'_mock' if mock else ''}"
    chosen = select(configs(a), a.only)
    cfg_path = out / "mini_config.json"
    new = config_record(a)
    diffs = guard(cfg_path, new)
    if diffs:                                     # checked before anything is written to the folder
        print(f"STOPPED: {out} was started with a different configuration:", file=sys.stderr)
        for d in diffs:
            print(f"  {d}", file=sys.stderr)
        print("Use a new folder (--out-dir or another --date), or start with the same settings to continue.",
              file=sys.stderr)
        return 2
    keys, rejected = ask_keys(chosen, mock)       # only in memory, passed to the child processes
    out.mkdir(parents=True, exist_ok=True)
    log = Log(out / "log.txt")
    log(f"=== Mini test {a.date} {'(DRY RUN, provider mock)' if mock else ''} -> {out}")
    meta = run_metadata()
    extend_from = None
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        first = cfg.get("metadata", {})
        log(f"Same configuration as at the first start ({first.get('started_at')}), continuing.")
        for k in ("git_commit", "freeze_hash"):
            if first.get(k) != meta[k]:
                log(f"WARNING: {k} differs from the first start: {first.get(k)} -> {meta[k]}")
        if a.n_sets > cfg["n_sets"]:
            extend_from = cfg["n_sets"]
    else:
        cfg_path.write_text(json.dumps(dict(new, date=a.date, metadata=meta), indent=2), encoding="utf-8")
    log(f"Commit {meta['git_commit']}{' (uncommitted changes)' if meta['git_uncommitted_changes'] else ''}, "
        f"freeze hash {meta['freeze_hash']}")

    status = {}
    tasks = out / "mini_tasks.jsonl"
    if extend_from is not None and tasks.exists():
        log(f"Extending the folder from {extend_from} to {a.n_sets} fund sets.")
        if not extend_tasks(log, out, a.n_sets):
            return 1
    elif tasks.exists():
        log(f"Tasks exist, kept: {tasks.name}")
    else:
        rc = run(log, [HERE / "generator.py", "gen", "--design", "core", "--n", a.n_sets, "--seed", SEED,
                       "--out", out / "mini"], child_env("mock"))
        if rc or not tasks.exists():
            log("ERROR: tasks could not be generated, stopping.")
            return 1
    if extend_from is not None:                     # only after the tasks for the higher number exist
        cfg["n_sets"] = a.n_sets
        cfg.setdefault("n_sets_changes", []).append(
            {"from": extend_from, "to": a.n_sets, "at": meta["started_at"], "git_commit": meta["git_commit"]})
        cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        log(f"mini_config.json: n_sets {extend_from} -> {a.n_sets}")

    for name, provider, model, thinking, effort in chosen:
        log(f"\n--- {name}: {provider} {model} thinking {thinking}" + (f" effort {effort}" if effort else ""))
        used = "mock" if mock else provider
        if not mock and KEY_ENV[provider] in rejected:
            log(f"SKIPPED: {rejected[KEY_ENV[provider]]}")
            status[name] = "skipped (bad key)"
            continue
        if not mock and not (os.environ.get(KEY_ENV[provider]) or KEY_ENV[provider] in keys):
            log(f"SKIPPED: environment variable {KEY_ENV[provider]} is not set and no key was entered. "
                f"Start the same command again in a terminal and enter the key when asked.")
            status[name] = "skipped (no key)"
            continue
        env = child_env(used, keys)
        common = ["--provider", used, "--model", model, "--thinking", thinking, "--max-tokens", MAX_TOKENS]
        if effort:
            common += ["--effort", effort]
        rc1 = run(log, [HERE / "runner.py", tasks, *common, "--allow-unfrozen", "--out", out / f"runs_{name}.jsonl"],
                  env)
        rc2 = run(log, [HERE / "extraction_check.py", "ask", tasks, *common, "--n", a.n_sets,
                        "--conditions", EXTRACTION_CONDITION, "--out", out / f"extr_{name}.jsonl"], env)
        status[name] = "ok" if rc1 == 0 and rc2 == 0 else f"errors (runner {rc1}, extraction {rc2})"

    runs = sorted(out.glob("runs_*.jsonl"))
    extr = sorted(out.glob("extr_*.jsonl"))
    log("\n--- Scores")
    if runs:
        rc = run(log, [HERE / "score_runs.py", tasks, *runs, "--out", out / "scores.csv"], child_env("mock"))
        status["score_runs"] = "ok" if rc == 0 else f"errors (exit code {rc})"
    else:
        log("No runs yet.")
    log("\n--- Extraction check")
    if extr:
        rc = run(log, [HERE / "extraction_check.py", "score", *extr], child_env("mock"))
        status["extraction score"] = "ok" if rc == 0 else f"errors (exit code {rc})"
    else:
        log("No extraction runs yet.")
    log("\n=== Status")
    for n, s in status.items():
        log(f"  {n:18}{s}")
    log(f"Estimate costs: python src/experiment/estimate_costs.py {out}")
    return 0 if all(s == "ok" for s in status.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
