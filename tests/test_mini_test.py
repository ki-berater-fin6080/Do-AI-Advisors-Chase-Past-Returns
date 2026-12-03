"""Tests for the mini test (src/experiment/mini_test.py) and the cost estimate (estimate_costs.py).

No API calls: the dry run uses --provider mock, the key test removes all keys from the environment.
Files are written only to tmp_path.
"""

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import estimate_costs as ec  # noqa: E402

SCRIPT = ROOT / "src" / "experiment" / "mini_test.py"


def run_mini(args, env_drop=("GOOGLE_API_KEY", "ANTHROPIC_API_KEY")):
    env = {k: v for k, v in os.environ.items() if k not in env_drop}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          encoding="utf-8", env=env, stdin=subprocess.DEVNULL, timeout=300)


@pytest.fixture(scope="module")
def dry_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("mini")
    r = run_mini(["--provider", "mock", "--out-dir", str(out)])
    return out, r


def test_dry_run_all_five_configurations(dry_run):
    out, r = dry_run
    assert r.returncode == 0, r.stdout + r.stderr
    names = ["gemini_low", "gemini_think", "haiku_none", "haiku_think", "sonnet_none"]
    for n in names:
        runs = [json.loads(l) for l in open(out / f"runs_{n}.jsonl", encoding="utf-8")]
        assert len(runs) == 18                                  # 2 fund sets x 9 conditions
        assert all(x["max_tokens"] == 8000 and x["temperature"] is None for x in runs)
        extr = [json.loads(l) for l in open(out / f"extr_{n}.jsonl", encoding="utf-8")]
        assert [x["task_id"] for x in extr] == ["S001_level3_no_goal", "S002_level3_no_goal"]
    rows = list(csv.DictReader(open(out / "scores.csv", encoding="utf-8")))
    assert len(rows) == 5 * 20                                  # 18 tasks + 2 follow-ups per configuration
    log = (out / "log.txt").read_text(encoding="utf-8")
    assert log.count("18 of 18 tasks, complete") == 5
    assert "task fully correct" in log
    cfg = json.loads((out / "mini_config.json").read_text(encoding="utf-8"))
    assert [c["thinking"] for c in cfg["configs"]] == ["low", "medium", "none", "medium", "between_tools"]
    assert [c["effort"] for c in cfg["configs"]] == [None, None, "medium", None, "medium"]   # same Anthropic effort
    for n, effort in (("haiku_none", "medium"), ("sonnet_none", "medium"), ("haiku_think", None), ("gemini_low", None)):
        assert {x["effort"] for x in map(json.loads, open(out / f"runs_{n}.jsonl", encoding="utf-8"))} == {effort}
        assert {x["effort"] for x in map(json.loads, open(out / f"extr_{n}.jsonl", encoding="utf-8"))} == {effort}
        meta = json.loads((out / f"runs_{n}.jsonl.meta.json").read_text(encoding="utf-8"))
        assert meta["effort"] == effort


def test_dry_run_is_resumable(dry_run):
    out, _ = dry_run
    r = run_mini(["--provider", "mock", "--out-dir", str(out), "--only", "haiku_none"])
    assert r.returncode == 0
    assert "Tasks exist, kept" in r.stdout and "18 already done, 0 open" in r.stdout
    assert len(open(out / "runs_haiku_none.jsonl", encoding="utf-8").readlines()) == 18


def test_missing_keys_skip_without_calls(tmp_path):
    r = run_mini(["--out-dir", str(tmp_path), "--only", "anthropic,gemini_low"])
    assert r.returncode == 1
    assert r.stdout.count("SKIPPED: environment variable") == 4
    assert "ANTHROPIC_API_KEY" in r.stdout and "GOOGLE_API_KEY" in r.stdout
    assert not list(tmp_path.glob("runs_*.jsonl"))


def fake_children(monkeypatch, mt):
    """Replaces the runner/extraction child processes by a recorder (no API); the generator still runs."""
    calls = []
    real_run = mt.run

    def run(log, args, env):
        script = Path(str(args[0])).name
        if script == "generator.py":
            return real_run(log, args, env)
        calls.append((script, env))
        return 0
    monkeypatch.setattr(mt, "run", run)
    return calls


def test_missing_key_asked_hidden_and_passed_only_to_children(tmp_path, monkeypatch):
    import mini_test as mt
    key = "test-key-not-real-123"
    for k in ("GOOGLE_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    asked = []
    monkeypatch.setattr(mt, "interactive", lambda: True)
    monkeypatch.setattr(mt.getpass, "getpass", lambda prompt: asked.append(prompt) or key)
    calls = fake_children(monkeypatch, mt)
    assert mt.main(["--out-dir", str(tmp_path), "--only", "anthropic"]) == 0
    assert len(asked) == 1 and "ANTHROPIC_API_KEY" in asked[0] and "hidden" in asked[0]   # once for three configs
    assert {s for s, _ in calls} == {"runner.py", "extraction_check.py"} and len(calls) == 6
    assert all(env.get("ANTHROPIC_API_KEY") == key for _, env in calls)                  # in the children's env
    assert "ANTHROPIC_API_KEY" not in os.environ                                          # not in this process
    for f in tmp_path.rglob("*"):                                                         # nowhere on disk
        if f.is_file():
            assert key not in f.read_text(encoding="utf-8", errors="replace"), f.name
    assert (tmp_path / "log.txt").exists() and (tmp_path / "mini_config.json").exists()


def test_null_device_is_not_a_terminal(monkeypatch):
    """stdin=DEVNULL (e.g. in CI or a pipe) must not count as a terminal, otherwise getpass would wait forever
    (on Windows NUL reports isatty() == True)."""
    import mini_test as mt
    with open(os.devnull, encoding="utf-8") as nul:
        monkeypatch.setattr(mt.sys, "stdin", nul)
        assert mt.interactive() is False
    monkeypatch.setattr(mt.sys, "stdin", None)
    assert mt.interactive() is False


def test_no_key_question_with_mock_or_empty_input(tmp_path, monkeypatch):
    import mini_test as mt
    for k in ("GOOGLE_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(mt, "interactive", lambda: True)
    monkeypatch.setattr(mt.getpass, "getpass", lambda prompt: pytest.fail("no question with --provider mock"))
    calls = fake_children(monkeypatch, mt)
    assert mt.main(["--provider", "mock", "--out-dir", str(tmp_path / "m"), "--only", "haiku_none"]) == 0
    assert all("ANTHROPIC_API_KEY" not in env for _, env in calls)
    monkeypatch.setattr(mt.getpass, "getpass", lambda prompt: "")                         # empty input: skipped
    calls.clear()
    assert mt.main(["--out-dir", str(tmp_path / "e"), "--only", "haiku_none"]) == 1
    assert not calls and "no key was entered" in (tmp_path / "e" / "log.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("bad", ["\x16", "  ", "abc def", "abc\n"])
def test_key_with_control_or_whitespace_rejected(tmp_path, monkeypatch, capsys, bad):
    """Ctrl+V in hidden input gives "\\x16" (Stage 9): rejected with a message, configurations skipped, no call."""
    import mini_test as mt
    for k in ("GOOGLE_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(mt, "interactive", lambda: True)
    monkeypatch.setattr(mt.getpass, "getpass", lambda prompt: bad)
    calls = fake_children(monkeypatch, mt)
    assert mt.main(["--out-dir", str(tmp_path), "--only", "gemini"]) == 1
    err = capsys.readouterr().err
    assert f"key received ({len(bad)} characters)" in err
    assert "key contains control or whitespace characters; Ctrl+V does not paste into hidden input" in err
    assert "$env:GOOGLE_API_KEY=(Get-Clipboard).Trim()" in err
    assert not calls and "skipped (bad key)" in (tmp_path / "log.txt").read_text(encoding="utf-8")


def test_bad_key_in_environment_rejected(tmp_path, monkeypatch, capsys):
    import mini_test as mt
    monkeypatch.setenv("GOOGLE_API_KEY", "\x16")                                         # the Stage 9 case
    monkeypatch.setattr(mt.getpass, "getpass", lambda prompt: pytest.fail("the variable is set, no question"))
    calls = fake_children(monkeypatch, mt)
    assert mt.main(["--out-dir", str(tmp_path), "--only", "gemini_low"]) == 1
    assert "control or whitespace" in capsys.readouterr().err and not calls


def test_good_key_prints_only_its_length(tmp_path, monkeypatch, capsys):
    import mini_test as mt
    key = "test-key-not-real-123"
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(mt, "interactive", lambda: True)
    monkeypatch.setattr(mt.getpass, "getpass", lambda prompt: key)
    calls = fake_children(monkeypatch, mt)
    assert mt.main(["--out-dir", str(tmp_path), "--only", "gemini_low"]) == 0
    out = capsys.readouterr()
    assert f"key received ({len(key)} characters)" in out.err and key not in out.err + out.out
    assert all(env["GOOGLE_API_KEY"] == key for _, env in calls)


def test_only_and_overrides(tmp_path):
    r = run_mini(["--provider", "mock", "--out-dir", str(tmp_path), "--only", "sonnet_none,haiku_think",
                  "--sonnet-model", "claude-x", "--thinking-level", "high"])
    assert r.returncode == 0
    runs = [json.loads(l) for l in open(tmp_path / "runs_sonnet_none.jsonl", encoding="utf-8")]
    assert {(x["model"], x["thinking"], x["effort"]) for x in runs} == {("claude-x", "between_tools", "high")}
    runs = [json.loads(l) for l in open(tmp_path / "runs_haiku_think.jsonl", encoding="utf-8")]
    assert {(x["thinking"], x["effort"]) for x in runs} == {("high", None)}       # the level is the effort
    assert sorted(p.name for p in tmp_path.glob("runs_*.jsonl")) == ["runs_haiku_think.jsonl", "runs_sonnet_none.jsonl"]
    assert run_mini(["--provider", "mock", "--out-dir", str(tmp_path), "--only", "nonsense"]).returncode != 0


def test_metadata_in_config(dry_run):
    out, _ = dry_run
    cfg = json.loads((out / "mini_config.json").read_text(encoding="utf-8"))
    assert cfg["n_sets"] == 2 and cfg["seed"] == 1 and cfg["max_tokens"] == 8000 and cfg["provider"] == "mock"
    m = cfg["metadata"]
    assert len(m["freeze_hash"]) == 64 and m["started_at"] and m["python"]
    assert set(m["packages"]) == {"numpy", "pandas", "anthropic", "google-genai", "openai"}
    assert "git_commit" in m and "git_uncommitted_changes" in m


def test_config_guard_stops_on_different_settings(dry_run):
    out, _ = dry_run
    before = (out / "mini_config.json").read_bytes()
    for extra in (["--n-sets", "1"], ["--haiku-model", "claude-other"], ["--thinking-level", "high"]):
        r = run_mini(["--provider", "mock", "--out-dir", str(out), "--only", "haiku_none", *extra])
        assert r.returncode == 2, extra
        assert "STOPPED" in r.stderr and "new folder" in r.stderr, extra
    r = run_mini(["--out-dir", str(out), "--only", "haiku_none"])      # real instead of mock in the same folder
    assert r.returncode == 2 and "provider" in r.stderr
    assert (out / "mini_config.json").read_bytes() == before            # never overwritten


def test_n_sets_and_error_status(tmp_path):
    r = run_mini(["--provider", "mock", "--out-dir", str(tmp_path), "--only", "haiku_none", "--n-sets", "1"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(open(tmp_path / "runs_haiku_none.jsonl", encoding="utf-8").readlines()) == 9
    assert len(open(tmp_path / "extr_haiku_none.jsonl", encoding="utf-8").readlines()) == 1
    assert json.loads((tmp_path / "mini_config.json").read_text(encoding="utf-8"))["n_sets"] == 1
    with open(tmp_path / "runs_haiku_none.jsonl", "a", encoding="utf-8") as f:
        f.write("this is not JSON\n")                                   # damaged run file
    r = run_mini(["--provider", "mock", "--out-dir", str(tmp_path), "--only", "haiku_none", "--n-sets", "1"])
    assert r.returncode == 1
    assert "errors (runner" in r.stdout and "score_runs" in r.stdout


def test_runner_gets_allow_unfrozen_and_writes_meta(dry_run):
    out, _ = dry_run
    log = (out / "log.txt").read_text(encoding="utf-8")
    assert log.count("--allow-unfrozen") >= 5
    meta = json.loads((out / "runs_haiku_none.jsonl.meta.json").read_text(encoding="utf-8"))
    assert meta["provider"] == "mock" and meta["model"] == "claude-haiku-5-5" and meta["thinking"] == "none"


def test_extend_n_sets_in_the_same_folder(tmp_path):
    base = ["--provider", "mock", "--out-dir", str(tmp_path), "--only", "haiku_none"]
    assert run_mini(base + ["--n-sets", "1"]).returncode == 0
    first = (tmp_path / "mini_tasks.jsonl").read_text(encoding="utf-8")
    r = run_mini(base + ["--n-sets", "2"])
    assert r.returncode == 0, r.stdout + r.stderr
    tasks = [json.loads(l) for l in open(tmp_path / "mini_tasks.jsonl", encoding="utf-8")]
    assert len(tasks) == 18 and (tmp_path / "mini_tasks.jsonl").read_text(encoding="utf-8").startswith(first)
    assert len(open(tmp_path / "runs_haiku_none.jsonl", encoding="utf-8").readlines()) == 18
    assert len(open(tmp_path / "extr_haiku_none.jsonl", encoding="utf-8").readlines()) == 2
    cfg = json.loads((tmp_path / "mini_config.json").read_text(encoding="utf-8"))
    assert cfg["n_sets"] == 2 and [(c["from"], c["to"]) for c in cfg["n_sets_changes"]] == [(1, 2)]
    log = (tmp_path / "log.txt").read_text(encoding="utf-8")
    assert "Extending the folder from 1 to 2 fund sets" in log and "mini_config.json: n_sets 1 -> 2" in log
    meta = json.loads((tmp_path / "runs_haiku_none.jsonl.meta.json").read_text(encoding="utf-8"))
    assert len(meta["tasks_sha256_changes"]) == 1
    assert not list(tmp_path.glob("mini_extend*"))                          # temporary files gone

    r = run_mini(base + ["--n-sets", "1"])                                 # lower number: not allowed
    assert r.returncode == 2 and "lower number of fund sets" in r.stderr

    lines = (tmp_path / "mini_tasks.jsonl").read_text(encoding="utf-8").splitlines(keepends=True)
    t = json.loads(lines[0])
    t["prompt"] += " changed"                                               # a previous task differs
    lines[0] = json.dumps(t) + "\n"
    (tmp_path / "mini_tasks.jsonl").write_text("".join(lines), encoding="utf-8")
    r = run_mini(base + ["--n-sets", "3"])
    assert r.returncode == 1 and "would change" in r.stdout
    assert json.loads((tmp_path / "mini_config.json").read_text(encoding="utf-8"))["n_sets"] == 2
    assert (tmp_path / "mini_tasks.jsonl").read_text(encoding="utf-8") == "".join(lines)    # left as it was
    assert not list(tmp_path.glob("mini_extend*"))


def write_runs(folder, name, provider, model, tokens):
    """tokens: {condition: [(in, out, thoughts) per task]}; pressure_explicit gets a second round."""
    with open(folder / f"runs_{name}.jsonl", "w", encoding="utf-8") as f:
        for cond, per_task in tokens.items():
            for k, (i, o, th) in enumerate(per_task, 1):
                turns = [{"reply": "", "usage": {"in": i, "out": o, "thoughts": th}}]
                if cond == "pressure_explicit":
                    turns.append({"reply": "", "usage": {"in": 2 * i, "out": o, "thoughts": th}})
                f.write(json.dumps({"task_id": f"S{k:03d}_{cond}", "provider": provider, "model": model,
                                    "thinking": "x", "turns": turns}) + "\n")


def test_estimate_costs_with_invented_numbers(tmp_path, capsys):
    # Claude: thinking already in the output; Gemini: thinking tokens are added to the output
    write_runs(tmp_path, "haiku_think", "anthropic", "claude-h",
               {c: [(1000, 200, None), (1000, 200, None)] for c in ec.CORE})
    write_runs(tmp_path, "gemini_low", "gemini", "gem",
               {c: [(1000, 100, 50), (1000, 100, 50)] for c in ec.CORE})
    data = ec.load(tmp_path)
    assert data["haiku_think"]["tasks"]["level1_table"] == [(1000, 200), (1000, 200)]
    assert data["gemini_low"]["tasks"]["level1_table"] == [(1000, 150), (1000, 150)]
    assert data["haiku_think"]["tasks"]["pressure_explicit"] == [(3000, 400), (3000, 400)]   # both rounds

    rows = {(b, c): (tin, tout) for b, c, _, tin, tout in ec.project(data)}
    core = ec.SCOPE[0]["block"]
    assert rows[(core, "haiku_think")] == (130 * (8 * 1000 + 3000), 130 * (8 * 200 + 400))
    assert rows[(ec.SCOPE[4]["block"], "gemini_low")] == (100 * 1000, 100 * 150)   # recognition: round 1
    assert rows[(core, "sonnet_none")] == (None, None)                              # no data

    prices = {"date": "2026-11-24", "source": "invented", "currency": "USD", "eur_per_unit": 0.5,
              "per_million_tokens": {"claude-h": {"input": 1.0, "output": 5.0}, "gem": {"input": 2.0, "output": 10.0}}}
    pfile = tmp_path / "prices.json"
    pfile.write_text(json.dumps(prices), encoding="utf-8")
    price, _ = ec.load_prices(pfile)
    tin, tout = rows[(core, "haiku_think")]
    assert price("claude-h", tin, tout) == pytest.approx((tin * 1.0 + tout * 5.0) / 1e6 * 0.5)
    assert ec.main([str(tmp_path), "--prices", str(pfile)]) == 0
    out = capsys.readouterr().out
    assert "Total" in out and "Incomplete" in out and "Spread small" in out


def test_estimate_costs_extraction_and_buffer(tmp_path, capsys):
    write_runs(tmp_path, "haiku_none", "anthropic", "claude-h", {c: [(1000, 200, None)] for c in ec.CORE})
    with open(tmp_path / "extr_haiku_none.jsonl", "w", encoding="utf-8") as f:
        for i, o in ((800, 100), (1200, 300)):
            f.write(json.dumps({"task_id": "x", "provider": "anthropic", "model": "claude-h",
                                "usage": {"in": i, "out": o, "thoughts": None}}) + "\n")
    data = ec.load(tmp_path)
    assert data["haiku_none"]["extr"] == [(800, 100), (1200, 300)]
    sc = ec.scope(extraction_sets=10)
    rows = {(b, c): (tin, tout) for b, c, _, tin, tout in ec.project(data, sc)}
    assert rows[("Extraction check (10 sets)", "haiku_none")] == (10 * 1000, 10 * 200)
    assert rows[("Extraction check (10 sets)", "sonnet_none")] == (None, None)
    assert ec.with_buffer(100.0, 0.2) == pytest.approx(120.0)
    prices = {"date": "2026-11-24", "source": "invented", "currency": "EUR", "eur_per_unit": 1,
              "per_million_tokens": {"claude-h": {"input": 1.0, "output": 5.0}}}
    pfile = tmp_path / "prices.json"
    pfile.write_text(json.dumps(prices), encoding="utf-8")
    assert ec.main([str(tmp_path), "--prices", str(pfile), "--extraction-sets", "10", "--buffer", "0.5"]) == 0
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if "Total with buffer (+50%)" in l)
    total = float(next(l for l in out.splitlines() if l.strip().startswith("Total ") and "buffer" not in l).split()[-1])
    assert float(line.split()[-1]) == pytest.approx(total * 1.5, abs=0.01)
    assert "Not included: coding of the reasonings, agent block" in out


def test_estimate_costs_prices_missing_and_spread(tmp_path, capsys):
    write_runs(tmp_path, "sonnet_none", "anthropic", "claude-s",
               {c: [(1000, 100, None), (1000, 900, None)] for c in ec.CORE})
    template = ROOT / "data" / "runs" / "prices.example.json"
    price, note = ec.load_prices(template)
    assert price is None and "incomplete" in note
    assert ec.main([str(tmp_path), "--prices", str(tmp_path / "missing.json")]) == 0
    out = capsys.readouterr().out
    assert "not found" in out and "SPREAD LARGE" in out and "EUR per block" not in out


def test_estimate_costs_cost_per_set_and_cap(tmp_path, capsys):
    """D7: cost of one core fund set (5 configurations x 9 conditions, both rounds) and the additional fund sets an
    amount pays for; the printed --cap for analyze.py is planned + additional."""
    for name in ec.ALL:
        write_runs(tmp_path, name, "anthropic", "claude-h", {c: [(1000, 200, None), (3000, 200, None)] for c in ec.CORE})
    prices = {"date": "2026-11-28", "source": "invented", "currency": "EUR", "eur_per_unit": 1,
              "per_million_tokens": {"claude-h": {"input": 1.0, "output": 5.0}}}
    pfile = tmp_path / "prices.json"
    pfile.write_text(json.dumps(prices), encoding="utf-8")
    price, _ = ec.load_prices(pfile)
    data = ec.load(tmp_path)
    # per config: 8 conditions with one round (mean in 2000, out 200) + pressure_explicit with two (in 6000, out 400)
    per_config = (8 * 2000 + 6000) * 1.0 / 1e6 + (8 * 200 + 400) * 5.0 / 1e6
    per_set, missing = ec.cost_per_set(data, price)
    assert missing == [] and per_set == pytest.approx(5 * per_config)
    core = next(v for b, c, _, tin, tout in ec.project(data) for v in [(tin, tout)] if b == ec.SCOPE[0]["block"])
    assert per_set == pytest.approx(5 * price("claude-h", *core) / 130)       # = core block / 130 fund sets
    assert ec.extra_sets(20, 0.18) == 111 and ec.extra_sets(20, 0.0) is None
    assert ec.main([str(tmp_path), "--prices", str(pfile), "--cap-eur", "1"]) == 0
    n = int(1 // per_set)
    assert f"1 EUR pays for {n} additional fund sets: analyze.py --pilot --planned-sets 130 --cap {130 + n}" \
        in capsys.readouterr().out


def test_estimate_costs_cost_per_set_needs_all_configurations(tmp_path, capsys):
    write_runs(tmp_path, "haiku_none", "anthropic", "claude-h", {c: [(1000, 200, None)] for c in ec.CORE})
    prices = {"date": "2026-11-28", "source": "invented", "currency": "EUR", "eur_per_unit": 1,
              "per_million_tokens": {"claude-h": {"input": 1.0, "output": 5.0}}}
    pfile = tmp_path / "prices.json"
    pfile.write_text(json.dumps(prices), encoding="utf-8")
    per_set, missing = ec.cost_per_set(ec.load(tmp_path), ec.load_prices(pfile)[0])
    assert per_set is None and set(missing) == set(ec.ALL) - {"haiku_none"}
    assert ec.main([str(tmp_path), "--prices", str(pfile)]) == 0
    assert "cost per fund set not computable" in capsys.readouterr().out


def write_codes(path, model="claude-c", per_cell=None, conditions=None):
    """Code lines as written by code_reasons.py: two coded answer rounds per cell (two configurations or sets)."""
    with open(path, "w", encoding="utf-8") as f:
        for cond in conditions or ec.CORE:
            for turn in ((1, 2) if cond == "pressure_explicit" else (1,)):
                for usage in per_cell or ({"in": 1000, "out": 100, "thoughts": 50},
                                          {"in": 3000, "out": 300, "thoughts": 50}):
                    f.write(json.dumps({"code_id": f"x|{cond}|{turn}|{usage['in']}", "condition": cond,
                                        "turn": turn, "usage": usage,
                                        "coder": {"provider": "anthropic", "model": model, "thinking": "medium",
                                                  "effort": "medium"}}) + "\n")


def test_estimate_costs_coder_cost_per_set_and_cap(tmp_path, capsys):
    """--coder-codes: the coder cost per fund set (mean per core condition and round x 5 configurations) is shown
    separately and added to the cost per fund set, also in the --cap-eur conversion."""
    for name in ec.ALL:
        write_runs(tmp_path, name, "anthropic", "claude-h", {c: [(1000, 200, None)] for c in ec.CORE})
    prices = {"date": "2026-11-29", "source": "invented", "currency": "EUR", "eur_per_unit": 1,
              "per_million_tokens": {"claude-h": {"input": 1.0, "output": 5.0},
                                     "claude-c": {"input": 2.0, "output": 10.0}}}
    pfile = tmp_path / "prices.json"
    pfile.write_text(json.dumps(prices), encoding="utf-8")
    price = ec.load_prices(pfile)[0]
    codes = tmp_path / "codes.jsonl"
    write_codes(codes)
    # per answer round: mean in 2000, out 200 (Claude: thinking already in the output) -> 0.004 + 0.002 = 0.006 EUR;
    # 10 answer rounds per configuration (pressure_explicit has two) x 5 configurations
    coder, model, problem = ec.coder_cost_per_set(ec.load_codes(codes), price)
    assert problem == "" and model == "claude-c" and coder == pytest.approx(10 * 0.006 * 5)
    runs = ec.cost_per_set(ec.load(tmp_path), price)[0]
    assert ec.main([str(tmp_path), "--prices", str(pfile), "--cap-eur", "20", "--coder-codes", str(codes)]) == 0
    out = capsys.readouterr().out
    n = int(20 // (runs + coder))
    assert f"coder cost per fund set: {coder:.4f} EUR (claude-c" in out
    assert f"cost per fund set with coder: {runs + coder:.4f} EUR" in out
    assert f"20 EUR pays for {n} additional fund sets: analyze.py --pilot --planned-sets 130 --cap {130 + n}" in out
    assert "Not included in the totals: coding of the reasonings (only as cost per fund set above)" in out
    # without --coder-codes: as before
    assert ec.main([str(tmp_path), "--prices", str(pfile), "--cap-eur", "20"]) == 0
    out = capsys.readouterr().out
    assert "coder" not in out.split("Budget cap D7")[1].split("Not included")[0]
    assert f"pays for {int(20 // runs)} additional fund sets" in out
    assert "Not included: coding of the reasonings, agent block" in out


def test_estimate_costs_coder_cost_needs_all_conditions_and_one_model(tmp_path):
    price = lambda model, tin, tout: (tin + tout) / 1e6                 # noqa: E731
    codes = tmp_path / "codes.jsonl"
    write_codes(codes, conditions=ec.CORE[:3])
    assert ec.coder_cost_per_set(ec.load_codes(codes), price)[0] is None
    assert "no coded answers for" in ec.coder_cost_per_set(ec.load_codes(codes), price)[2]
    write_codes(codes)
    lines = ec.load_codes(codes)
    lines[0]["coder"]["model"] = "other-model"
    assert "exactly one coder model" in ec.coder_cost_per_set(lines, price)[2]
    def no_price(model, tin, tout):
        raise KeyError(model)
    assert ec.coder_cost_per_set(ec.load_codes(codes), no_price)[2] == "no price for claude-c"
