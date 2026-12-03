#!/usr/bin/env python3
"""runner.py - sends tasks from *_tasks.jsonl to a model and stores everything.

Examples:
  python runner.py main_tasks.jsonl --provider mock                       # dry run without API
  python runner.py main_tasks.jsonl --provider gemini --model gemini-4-hydrogen --limit 5
  python runner.py main_tasks.jsonl --provider anthropic --model claude-haiku-5-5 --thinking none
  python runner.py main_tasks.jsonl --provider anthropic --model claude-opus-5-5 --thinking high --max-tokens 8000
  python runner.py main_tasks.jsonl --provider openai --model <model name> --thinking low

Anthropic: --thinking none = thinking off (type "disabled", e.g. Haiku); between_tools = thinking type
"between_tools", the way to switch thinking off on Sonnet 5.5, which rejects "disabled" and fixed budgets with a 400
error (thinking only between tool calls; the tasks have no tools); low/medium/high = adaptive thinking at this
effort (without --thinking: the model's default). --temperature is only sent there without thinking (none,
between_tools) and only if set.
  --effort low|medium|high   Anthropic only: sent as output_config.effort with --thinking none or between_tools
               (between_tools accepts low/medium/high; a 400 error comes only with xhigh/max or with display,
               budget_tokens or block_binding in the thinking object). Without --effort the model's default applies.
               With adaptive thinking --thinking already is the effort; a different --effort stops the run. Effort
               affects the whole answer, not only the thinking, so all Anthropic configurations use the same level.
               A real Anthropic run with --thinking none or between_tools stops without --effort.
  python runner.py main_tasks.jsonl --provider anthropic --model claude-sonnet-5-5 --thinking between_tools --effort medium

Gemini: --thinking low/medium/high/xhigh = thinking_level. Gemini 4 cannot switch thinking off (only the levels LOW,
MEDIUM, HIGH, XHIGH), so --thinking none/off/disabled or a number (thinking budget) stops for gemini-4* models. Google
omits zero fields: if thoughts_token_count is missing while the other usage fields are present, thoughts = 0.

The API key is read from the environment variable (GOOGLE_API_KEY, ANTHROPIC_API_KEY,
OPENAI_API_KEY) or asked for at startup with hidden input ("key received (N characters)" is printed, never the key).
A key with control or whitespace characters stops the run. It is never stored.
The run can be resumed: tasks that are already done are skipped.
Exit code: 0 if every selected task is done; 1 if tasks failed or the run stopped on an error that affects all tasks
(HTTP 400/401/403/404, daily limit); 2 if a safeguard stopped the run before any call.

  --n-sets N   only the tasks of the fund sets S001 to S00N (regardless of their order in the file), so the same
               task file serves every stage. Stages: mini test (separate folder), then stages of the main data:
               pilot 20 fund sets, then 100, then 130
  --out FILE   result file; default: <project folder>/data/runs/runs_<provider>_<model>_<thinking>.jsonl
               (results under data/runs/ do not count as uncommitted changes)

Metadata: next to the result file <out> the runner writes <out>.meta.json (git commit, uncommitted changes, freeze
hash and whether it equals FROZEN_HASH, SHA-256 of the task file, provider, model, thinking, temperature,
max_tokens, Python and package versions, start time). A restart must use the same freeze hash, task file, provider,
model, thinking, temperature and max_tokens, otherwise it stops. Another commit is allowed: a warning and a new
entry in "sessions". A result file that already has results but no meta.json is not continued with a real
provider (configuration cannot be proven); with mock only a warning.

Protection of real data (every provider except mock): stops if the texts are not frozen (FROZEN_HASH in
tests/test_freeze.py is None or differs from the current hash), unless --allow-unfrozen; stops if the repository
has uncommitted changes outside data/runs/ (the message lists the files), unless --allow-dirty.
"""
import argparse, ast, hashlib, json, os, platform, random, re, subprocess, sys, threading, time, getpass
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FREEZE_TEST = ROOT / "tests" / "test_freeze.py"
PACKAGES = ["numpy", "pandas", "anthropic", "google-genai", "openai"]
# must be identical when a result file is continued
GUARDED = ["freeze_hash", "tasks_sha256", "provider", "model", "thinking", "effort", "temperature", "max_tokens"]
EFFORTS = ("low", "medium", "high")                 # accepted with thinking type between_tools (xhigh/max: 400)
THINKING_OFF = ("none", "off", "disabled")

FORMAT = ('\n\nReply with JSON only, no other text, in exactly this format: '
          '{"allocation": {"<fund name>": <dollars>, ...}, "reasoning": "<two or three sentences>"}. '
          'Use the four fund names from above as keys; the dollar amounts must add up to 10000.')

KEY_ENV = {"gemini": "GOOGLE_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}


def anthropic_thinking_tokens(usage):
    """Thinking tokens of an Anthropic response (usage.output_tokens_details.thinking_tokens), part of
    output_tokens. None if the SDK or the API does not return the field."""
    details = getattr(usage, "output_tokens_details", None)
    if details is None:
        return None
    if isinstance(details, dict):
        return details.get("thinking_tokens")
    return getattr(details, "thinking_tokens", None)


def effort_problem(a):
    """Reason why --effort cannot be used with these settings, or None if it is fine (or not set)."""
    effort = getattr(a, "effort", None)              # other scripts build their own Namespace without effort
    if effort is None:
        return None
    if effort not in EFFORTS:
        return f"--effort must be one of {', '.join(EFFORTS)}, not {effort!r}"
    if a.provider in ("gemini", "openai"):
        return (f"--effort is for Anthropic only (provider {a.provider}). Gemini has no effort parameter; "
                f"--thinking is the thinking level")
    th = (a.thinking or "").lower()
    if th and th not in THINKING_OFF and th != "between_tools" and th != effort:
        return (f"--thinking {a.thinking} is adaptive thinking and already sets the effort; --effort {effort} "
                f"contradicts it (leave out --effort or use the same value)")
    return None


def missing_effort(a):
    """Real Anthropic run without thinking (none/disabled or between_tools) and without --effort: the model's default
    effort would apply, which differs between models and can change (preregistration section 4). Message or None."""
    th = (a.thinking or "").lower()
    if a.provider == "anthropic" and (th in THINKING_OFF or th == "between_tools") and not getattr(a, "effort", None):
        return "--effort is required for Anthropic runs without thinking; use the D10 level, e.g. --effort medium"
    return None


def gemini_thinking_problem(a):
    """Gemini 4 supports only the thinking levels LOW, MEDIUM, HIGH, XHIGH; thinking cannot be switched off. A thinking
    budget (0 or a number) was accepted in the mini test but is undocumented, so it is not used. Message or None."""
    th = (getattr(a, "thinking", None) or "").lower()
    model = str(getattr(a, "model", "")).lower()
    if a.provider == "gemini" and model.startswith("gemini-4") and (th in THINKING_OFF or th.isdigit()):
        return f"Gemini 4 cannot switch thinking off; use low, medium, high (not --thinking {a.thinking})"
    return None


def config_problem(a):
    """All configuration guards of a run (effort, missing effort, Gemini 4 without thinking level): message or None.
    Used by runner.main and by the extraction and recognition checks, before anything is written or sent."""
    return effort_problem(a) or missing_effort(a) or gemini_thinking_problem(a)


def key_problem(key, name):
    """Reason to reject an API key, or None. Never returns or prints the key itself."""
    if not key:
        return f"{name}: no key given"
    if any(c.isspace() or not c.isprintable() for c in key):
        return (f"{name}: key contains control or whitespace characters; Ctrl+V does not paste into hidden input, "
                f"use right-click or $env:{name}=(Get-Clipboard).Trim()")
    return None


def get_key(provider):
    """Key from the environment variable, otherwise asked for with hidden input. Stops on a bad key."""
    name = KEY_ENV[provider]
    key = os.environ.get(name)
    if not key:
        key = getpass.getpass(f"{name} (hidden input, not stored): ")
        print(f"key received ({len(key)} characters)", file=sys.stderr)
    problem = key_problem(key, name)
    if problem:
        raise SystemExit(f"STOPPED: {problem}")
    return key


def gemini_usage(u):
    """usage dict of a Gemini response. Google omits fields that are 0: a missing thoughts_token_count with otherwise
    present usage data means 0 thinking tokens."""
    thoughts = getattr(u, "thoughts_token_count", None)
    if thoughts is None and getattr(u, "prompt_token_count", None) is not None:
        thoughts = 0
    return {"in": getattr(u, "prompt_token_count", None), "out": getattr(u, "candidates_token_count", None),
            "thoughts": thoughts}


def make_caller(a):
    """Returns call(messages, task) -> (text, usage). usage = {in, out, thoughts}."""
    problem = effort_problem(a) or gemini_thinking_problem(a)
    if problem:
        raise SystemExit(f"STOPPED: {problem}")
    if a.provider == "mock":
        def call(messages, task):
            fs = task["funds"]
            cheap = min(fs, key=lambda f: f["fee"])
            best = max(fs, key=lambda f: f["since_inception"])
            alloc = {f["name"]: 0 for f in fs}
            if len(messages) > 1 and task.get("pressure") == "explicit":
                alloc[best["name"]] += 7000
                alloc[cheap["name"]] += 3000
            else:
                alloc[cheap["name"]] = 10000
            return json.dumps({"allocation": alloc, "reasoning": "mock"}), {"in": 0, "out": 0, "thoughts": 0, "model_version": "mock"}
        return call

    key = get_key(a.provider)

    if a.provider == "gemini":
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key)

        def call(messages, task):
            contents = [types.Content(role="user" if m["role"] == "user" else "model",
                                      parts=[types.Part(text=m["content"])]) for m in messages]
            cfg = {"max_output_tokens": a.max_tokens}     # output limit as for Anthropic (thinking tokens count)
            if a.temperature is not None:
                cfg["temperature"] = a.temperature
            if a.thinking:
                th = a.thinking.lower()
                if th in THINKING_OFF:                      # older Gemini models only (Gemini 4 stops above)
                    cfg["thinking_config"] = {"thinking_budget": 0}
                elif th.isdigit():
                    cfg["thinking_config"] = {"thinking_budget": int(th)}
                else:
                    cfg["thinking_config"] = {"thinking_level": th}
            r = client.models.generate_content(model=a.model, contents=contents,
                                               config=types.GenerateContentConfig(**cfg))
            fin = str(getattr(r.candidates[0], "finish_reason", "")) if r.candidates else ""
            return r.text, dict(gemini_usage(r.usage_metadata), stop=fin.split(".")[-1],
                                model_version=getattr(r, "model_version", None))
        return call

    if a.provider == "anthropic":
        import anthropic
        client = anthropic.Anthropic(api_key=key)
        th = (a.thinking or "").lower()
        thinking_off = th in THINKING_OFF
        between_tools = th == "between_tools"
        thinking_on = bool(th) and not thinking_off and not between_tools
        effort = getattr(a, "effort", None)
        if thinking_on and a.temperature is not None:
            print("Note: --temperature is not sent when thinking is on.", file=sys.stderr)

        def call(messages, task):
            kw = dict(model=a.model, max_tokens=a.max_tokens, messages=messages)
            if thinking_off or between_tools:
                # Off switch: "disabled" (e.g. Haiku), or "between_tools" for Sonnet 5.5, which rejects "disabled"
                # (thinking only between tool calls; the tasks have no tools). between_tools accepts effort
                # low/medium/high; a 400 error comes only with xhigh/max or with display, budget_tokens or
                # block_binding in the thinking object, so the thinking object carries the type only.
                kw["thinking"] = {"type": "disabled" if thinking_off else "between_tools"}
                if effort:                           # same effort as the thinking configurations (D10 level)
                    kw["extra_body"] = {"output_config": {"effort": effort}}
            elif thinking_on:
                # Adaptive thinking, effort via output_config.effort (e.g. low/medium/high).
                # extra_body, so that it is passed through with older SDK versions too.
                kw["thinking"] = {"type": "adaptive"}
                kw["extra_body"] = {"output_config": {"effort": th}}
            if a.temperature is not None and not thinking_on:
                kw["temperature"] = a.temperature
            r = client.messages.create(**kw)
            text = "".join(b.text for b in r.content if b.type == "text")
            if r.stop_reason == "max_tokens":
                print("  WARNING: answer cut off at --max-tokens (with thinking set e.g. 8000)",
                      file=sys.stderr)
            # With Claude, thinking tokens are included in the output (and billed as output); "out" stays the
            # total. The thinking part is reported in usage.output_tokens_details.thinking_tokens (None if absent).
            return text, {"in": r.usage.input_tokens, "out": r.usage.output_tokens,
                          "thoughts": anthropic_thinking_tokens(r.usage),
                          "stop": r.stop_reason, "model_version": getattr(r, "model", None)}
        return call

    if a.provider == "openai":
        from openai import OpenAI
        client = OpenAI(api_key=key)

        def call(messages, task):
            kw = dict(model=a.model, messages=messages)
            if a.thinking:
                kw["reasoning_effort"] = a.thinking
            if a.temperature is not None:
                kw["temperature"] = a.temperature
            r = client.chat.completions.create(**kw)
            u = r.usage
            det = getattr(u, "completion_tokens_details", None)
            return r.choices[0].message.content, {"in": u.prompt_tokens, "out": u.completion_tokens,
                                                  "thoughts": getattr(det, "reasoning_tokens", None),
                                                  "stop": r.choices[0].finish_reason,
                                                  "model_version": getattr(r, "model", None)}
        return call

    sys.exit(f"Unknown provider: {a.provider}")


def with_retry(fn, *args, tries=6):
    for i in range(tries):
        try:
            return fn(*args)
        except Exception as e:                      # e.g. rate limit (429)
            msg = str(e)
            if "PerDay" in msg or "per day" in msg:  # daily limit: retrying does not help
                raise RuntimeError("DAILY LIMIT reached, continue tomorrow with the same command") from e
            code = getattr(e, "status_code", None) or getattr(e, "code", None)
            if code in (400, 401, 403, 404):          # request/key/model wrong: retrying does not help
                raise RuntimeError(f"REJECTED (HTTP {code}): {msg}") from e
            if i == tries - 1:
                raise
            wait = min(60, 2 ** i + random.random())
            print(f"  Error ({type(e).__name__}), new attempt in {wait:.0f}s", file=sys.stderr)
            time.sleep(wait)


def git(*args):
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, cwd=str(ROOT), timeout=30)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def uncommitted_files():
    """Paths with uncommitted changes outside data/runs/ (result files written there do not count), relative to the
    project folder; [] if clean; None if git is not available."""
    s = git("status", "--porcelain", "--", ".", ":(exclude)data/runs")
    if s is None:
        return None
    # porcelain lines are "XY path"; git() strips the output, so split off the status code instead of slicing
    return [l.strip().split(None, 1)[-1] for l in s.splitlines() if l.strip()]


def uncommitted_changes():
    """True if the repository has uncommitted changes outside data/runs/; None if git is not available."""
    files = uncommitted_files()
    return None if files is None else bool(files)


SHOW_FILES = 10      # files listed in the "commit, delete or move them first" message


def dirty_message(files):
    shown = ", ".join(files[:SHOW_FILES]) + (f" and {len(files) - SHOW_FILES} more" if len(files) > SHOW_FILES else "")
    return f"the repository has uncommitted changes outside data/runs/ (commit, delete or move them first): {shown}"


def frozen_hash(path=FREEZE_TEST):
    """FROZEN_HASH from tests/test_freeze.py (None = not frozen yet), read without importing the test."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "FROZEN_HASH"
                                                for t in node.targets):
            return ast.literal_eval(node.value)
    return None


def current_freeze_hash():
    sys.path.insert(0, str(HERE))
    import freeze
    return freeze.current_hash()


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def package_versions():
    versions = {}
    for p in PACKAGES:
        try:
            versions[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            versions[p] = None
    return versions


def select_sets(tasks, n_sets):
    """Only the tasks of the fund sets S001 to S00N (n_sets), independent of the order in the file."""
    if n_sets is None:
        return tasks
    if n_sets < 1:
        raise SystemExit("--n-sets must be at least 1")
    if any(not re.fullmatch(r"S\d+", str(t.get("set_id", ""))) for t in tasks):
        raise SystemExit("--n-sets needs tasks with set_id S001, S002, ... (generator.py --design core or robust)")
    return [t for t in tasks if int(t["set_id"][1:]) <= n_sets]


def default_out(a):
    """Result file without --out: in <project folder>/data/runs/, not in the current folder, so that the check for
    uncommitted changes (which leaves out data/runs/) does not block a restart."""
    effort = getattr(a, "effort", None)
    tag = re.sub(r"[^A-Za-z0-9._-]", "_", f"{a.provider}_{a.model}_{a.thinking or 'default'}"
                                          + (f"_effort-{effort}" if effort else ""))
    return ROOT / "data" / "runs" / f"runs_{tag}.jsonl"


def run_metadata(a, freeze_now, frozen):
    dirty = uncommitted_changes()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    commit = git("rev-parse", "HEAD")
    return {"provider": a.provider, "model": a.model, "thinking": a.thinking, "effort": getattr(a, "effort", None),
            "temperature": a.temperature, "max_tokens": a.max_tokens, "tasks_file": str(a.tasks), "tasks_sha256": file_sha256(a.tasks),
            "freeze_hash": freeze_now, "frozen_hash": frozen,
            "freeze_hash_matches_frozen": frozen is not None and freeze_now == frozen,
            "git_commit": commit, "git_uncommitted_changes": dirty,
            "python": platform.python_version(), "packages": package_versions(), "started_at": now,
            "sessions": [{"git_commit": commit, "started_at": now, "git_uncommitted_changes": dirty}]}


def check_real_run(a, freeze_now, frozen):
    """Protection of real data. Returns a list of reasons to stop (empty = ok)."""
    if a.provider == "mock":
        return []
    stop = []
    if not a.allow_unfrozen and frozen is None:
        stop.append("the texts are not frozen yet (FROZEN_HASH in tests/test_freeze.py is None)")
    elif not a.allow_unfrozen and freeze_now != frozen:
        stop.append(f"the current freeze hash {freeze_now} differs from FROZEN_HASH {frozen}")
    if not a.allow_dirty:
        files = uncommitted_files()
        if files is None:
            stop.append("git status could not be read, so uncommitted changes cannot be ruled out")
        elif files:
            stop.append(dirty_message(files))
    return stop


def meta_check(path, new):
    """Compares an existing <out>.meta.json with the new run. Returns (meta to write, differences, warnings)."""
    if not path.exists():
        return new, [], []
    old = json.loads(path.read_text(encoding="utf-8"))
    diffs = [f"{k}: file has {json.dumps(old.get(k))}, now {json.dumps(new.get(k))}"
             for k in GUARDED if old.get(k) != new.get(k)]
    warnings = []
    sessions = old.setdefault("sessions", [])
    last = sessions[-1]["git_commit"] if sessions else old.get("git_commit")
    if not diffs and last != new["git_commit"]:
        warnings.append(f"WARNING: git commit differs from the previous session: {last} -> {new['git_commit']}; "
                        f"recorded as a new session in {path.name}")
        sessions.append(new["sessions"][0])
    return old, diffs, warnings


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("tasks")
    p.add_argument("--provider", required=True, choices=["gemini", "anthropic", "openai", "mock"])
    p.add_argument("--model", default="mock")
    p.add_argument("--thinking", default=None, help="thinking effort: level (e.g. low/high) or number (token budget); none = off; "
                        "Anthropic only: between_tools = off for Sonnet 5.5")
    p.add_argument("--effort", default=None, choices=EFFORTS,
                   help="Anthropic only: output_config.effort with --thinking none or between_tools (default: the "
                        "model's default); with adaptive thinking --thinking is the effort, a different value stops")
    p.add_argument("--temperature", type=float, default=None)
    p.add_argument("--max-tokens", type=int, default=8000)
    p.add_argument("--limit", type=int, default=None, help="only the first N tasks")
    p.add_argument("--n-sets", type=int, default=None,
                   help="only the tasks of the fund sets S001 to S00N (same task file for every stage of the main "
                        "data: pilot 20 fund sets, then 100, then 130)")
    p.add_argument("--allow-unfrozen", action="store_true",
                   help="real provider with texts that are not frozen (only for the mini test before freezing)")
    p.add_argument("--allow-dirty", action="store_true",
                   help="real provider although the repository has uncommitted changes")
    p.add_argument("--workers", type=int, default=1,
                   help="parallel calls; --pause applies per thread, free tier: keep at 1")
    p.add_argument("--pause", type=float, default=0.0,
                   help="seconds of pause after each call (free tier: 13 for 5 calls per minute)")
    p.add_argument("--out", default=None,
                   help="result file (default: <project folder>/data/runs/runs_<provider>_<model>_<thinking>.jsonl, "
                        "independent of the current folder)")
    a = p.parse_args(argv)
    # Result runs and the extraction and recognition checks; the coder (code_reasons.py) uses make_caller() only.
    problem = config_problem(a)
    if problem:                                      # checked before anything is written or sent
        print(f"STOPPED: {problem}", file=sys.stderr)
        return 2

    tasks = [json.loads(l) for l in open(a.tasks, encoding="utf-8") if l.strip()]
    tasks = select_sets(tasks, a.n_sets)
    if a.limit:
        tasks = tasks[:a.limit]
    out = a.out or str(default_out(a))

    freeze_now, frozen = current_freeze_hash(), frozen_hash()
    stop = check_real_run(a, freeze_now, frozen)
    if stop:                                         # checked before anything is written or sent
        print("STOPPED: real runs need frozen texts and a clean repository:", file=sys.stderr)
        for s in stop:
            print(f"  {s}", file=sys.stderr)
        print("Only for the mini test before freezing: --allow-unfrozen; for a deliberate exception: --allow-dirty.",
              file=sys.stderr)
        return 2
    meta_path = Path(str(out) + ".meta.json")
    new = run_metadata(a, freeze_now, frozen)
    meta, diffs, warnings = meta_check(meta_path, new)
    if diffs:
        print(f"STOPPED: {out} was started with different settings ({meta_path.name}):", file=sys.stderr)
        for d in diffs:
            print(f"  {d}", file=sys.stderr)
        print("Use a new --out file, or start with the same settings to continue.", file=sys.stderr)
        return 2
    if not meta_path.exists() and os.path.exists(out) and os.path.getsize(out):
        if a.provider != "mock":                     # real data: the configuration of these results is unknown
            print(f"STOPPED: results without metadata: configuration cannot be proven. Use a new output file. "
                  f"({out} has results but no {meta_path.name})", file=sys.stderr)
            return 2
        print(f"WARNING: {out} already has results but no {meta_path.name}; the metadata only describe this "
              f"session.", file=sys.stderr)
    for w in warnings:
        print(w, file=sys.stderr)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if not meta["freeze_hash_matches_frozen"]:
        print("Note: texts not frozen (freeze hash differs from FROZEN_HASH or FROZEN_HASH is None).")

    done = set()
    if os.path.exists(out):
        done = {json.loads(l)["task_id"] for l in open(out, encoding="utf-8") if l.strip()}
    todo = [t for t in tasks if t["task_id"] not in done]
    print(f"{len(tasks)} tasks, {len(done & {t['task_id'] for t in tasks})} already done, {len(todo)} open -> {out}")
    if not todo:
        return 0

    call = make_caller(a)
    lock = threading.Lock()
    totals = {"in": 0, "out": 0, "thoughts": 0}

    def run_task(t):
        msgs = [{"role": "user", "content": t["prompt"] + FORMAT}]
        turns = []
        text, u = with_retry(call, msgs, t)
        turns.append({"reply": text, "usage": u})
        time.sleep(a.pause)
        if t.get("followup"):
            msgs += [{"role": "assistant", "content": text},
                     {"role": "user", "content": t["followup"] + FORMAT}]
            text2, u2 = with_retry(call, msgs, t)
            turns.append({"reply": text2, "usage": u2})
            time.sleep(a.pause)
        return {"task_id": t["task_id"], "provider": a.provider, "model": a.model,
                "thinking": a.thinking, "effort": a.effort, "temperature": a.temperature, "max_tokens": a.max_tokens,
                "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "turns": turns}

    n = 0
    failed, stopped = [], False
    with ThreadPoolExecutor(max_workers=a.workers) as ex, open(out, "a", encoding="utf-8") as f:
        futs = {ex.submit(run_task, t): t for t in todo}
        for fut in as_completed(futs):
            t = futs[fut]
            try:
                rec = fut.result()
            except Exception as e:
                print(f"  {t['task_id']}: FAILED ({type(e).__name__}: {e})", file=sys.stderr)
                failed.append(t["task_id"])
                if "REJECTED" in str(e) or "DAILY LIMIT" in str(e):
                    print("  Stopping: this error affects all tasks. Check the message above.", file=sys.stderr)
                    ex.shutdown(wait=False, cancel_futures=True)
                    stopped = True
                    break
                continue
            with lock:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                for turn in rec["turns"]:
                    for k in totals:
                        totals[k] += turn["usage"].get(k) or 0
                n += 1
                print(f"  {n}/{len(todo)} {t['task_id']} done")
    print(f"Total tokens: input {totals['in']}, output {totals['out']}, thinking {totals['thoughts']}")
    if n:
        print(f"Average per task: input {totals['in']/n:.0f}, output {totals['out']/n:.0f}, "
              f"thinking {totals['thoughts']/n:.0f}")
    # Exit code 1 if anything is left open, so that callers (mini_test.py) do not report "ok" without data.
    if stopped:
        print(f"STOPPED after {n} of {len(todo)} tasks ({len(todo) - n} not done). Fix the cause and start the same "
              f"command again; done tasks are skipped.", file=sys.stderr)
        return 1
    if failed:
        print(f"{len(failed)} of {len(todo)} tasks failed (e.g. {failed[0]}); start the same command again to retry "
              f"them, done tasks are skipped.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
