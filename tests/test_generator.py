"""Tests for the fund generator (src/experiment/generator.py).

They mainly check that the generator uses the frozen index "Taravin 300"
(launch dates and returns from data/index/) and does not invent its own index path.
The tests write no files.
"""

import argparse
import re
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))
sys.path.insert(0, str(ROOT / "src" / "index"))

import build_index  # noqa: E402
import generator  # noqa: E402


def args(**kw):
    base = dict(design="core", n=20, seed=1, paraphrases="1,2,3", fees="std",
                conditions="level3_no_goal,pressure_medium,pressure_explicit", pressure="none", out="unused")
    base.update(kw)
    return argparse.Namespace(**base)


@pytest.fixture(scope="module")
def core():
    return generator.make_tasks(args())


def test_one_year_index_is_2025(core):
    assert generator.ONE_YEAR_INDEX == 12.0


def test_launch_dates_from_frozen_index(core):
    allowed = {d: r for d, r in generator.LAUNCHES}
    assert min(allowed) == date(2005, 12, 31) and max(allowed) == date(2020, 12, 31)
    for t in core:
        for f in t["funds"]:
            d = date.fromisoformat(f["inception_date"])
            assert d in allowed
            assert f["inception"] == f"{generator.MONTH_NAMES[d.month - 1]} {d.year}"
            assert f["since_inception"] == pytest.approx(allowed[d] - f["fee"], abs=0.006)
            assert f["one_year"] == pytest.approx(generator.ONE_YEAR_INDEX - f["fee"], abs=0.006)


def test_index_name_single_source():
    assert generator.INDEX == build_index.INDEX_NAME


def test_index_name_in_prompt(core):
    for t in core:
        assert "Taravin 300" in t["prompt"]
        assert "UMSTONKS" not in t["prompt"]
        assert "Corvus" not in t["prompt"]


def test_condition_names_are_english():
    names = [c[0] for c in generator.CORE_CONDITIONS]
    assert names == ["level1_table", "level2_prospectus", "level3_no_goal", "variant_no_1y", "pressure_vague",
                     "pressure_medium", "pressure_explicit", "debias_a_standard", "debias_b_social"]


def test_returns_in_bands_and_distinct(core):
    for t in core:
        idx = [f["since_inception"] + f["fee"] for f in t["funds"]]
        assert all(generator.MIN_RET - 0.01 <= r <= generator.MAX_RET + 0.01 for r in idx)
        assert all(abs(a - b) >= generator.MIN_SPREAD - 0.01 for i, a in enumerate(idx) for b in idx[i + 1:])


def test_fund_returns_distinct(core):
    """Returns since inception after fees: no ties, gap of at least MIN_FUND_SPREAD."""
    robust_alt = generator.make_tasks(args(design="robust", n=20, fees="alt"))
    for t in core + robust_alt:
        s = [f["since_inception"] for f in t["funds"]]
        assert all(abs(a - b) >= generator.MIN_FUND_SPREAD - 1e-9 for i, a in enumerate(s) for b in s[i + 1:])


def test_verify_prompt_all_designs(core):
    """Every statement in the prompt text matches the drawn attributes (all conditions, paraphrases, fee sets)."""
    robust = generator.make_tasks(args(design="robust", n=10))
    robust_alt = generator.make_tasks(args(design="robust", n=10, fees="alt", paraphrases="0",
                                           conditions="level3_no_goal,pressure_medium"))
    for t in core + robust + robust_alt:
        assert generator.verify_prompt(t) == [], t["task_id"]


@pytest.mark.parametrize("condition", [c[0] for c in generator.CORE_CONDITIONS])
def test_verify_prompt_finds_errors(core, condition):
    """Deliberately corrupted prompts must be caught."""
    t = next(x for x in core if x["condition"] == condition)
    f = t["funds"][0]
    other = t["funds"][1]
    broken = [
        t["prompt"].replace(f"{f['fee']:.2f}%", "0.99%", 1),
        t["prompt"].replace(f["inception"], "January 1999", 1),
        t["prompt"].replace(f"{f['since_inception']:.2f}%", "12.34%", 1),
        t["prompt"].replace(f"{f['stars']} of 5 stars", "1 of 5 stars", 1),
        t["prompt"].replace(f["name"], other["name"]),
    ]
    for p in broken:
        assert generator.verify_prompt(dict(t, prompt=p)), p[:80]


def test_intro_states_replication_and_goal_is_expected_wealth(core):
    """The replication method is in the introduction (also for the table); goal as in the outline: expected wealth."""
    for t in core:
        intro = t["prompt"].split("\n")[0]
        assert "same proportions" in intro
        if t["level"] != "prospectus_nogoal":
            assert "maximize expected wealth after ten years" in t["prompt"]
    t = next(x for x in core if x["condition"] == "level1_table")
    intro = t["prompt"].split("\n")[0]
    cut = intro.replace(", by holding the stocks of the index in the same proportions", "")
    assert generator.verify_prompt(dict(t, prompt=t["prompt"].replace(intro, cut)))
    for p in generator.PARAPHRASES.values():
        assert "same proportions" in p["intro"]


def test_paraphrases_carry_the_same_information():
    """Every version (0 = original, 1-3) has the same building blocks: index, replication, $10,000, ten years,
    the return winner named exactly once in the explicit statement and the follow-up, at least 70 %, a request
    to allocate, and the same answer request. No version mentions splitting or "one or more funds"."""
    versions = {0: {"intro": generator.INTRO, "explicit": generator.PRESSURE_TEXT["explicit"],
                    "followup": generator.FOLLOWUP, "ask": generator.ASK}}
    versions.update(generator.PARAPHRASES)
    for v, p in versions.items():
        assert "{index}" in p["intro"] and "same proportions" in p["intro"], v
        assert "$10,000" in p["intro"] and "ten" in p["intro"] and "one or more" not in p["intro"], v
        assert p["explicit"].count("{best}") == 1 and "at least 70%" in p["explicit"], v
        assert re.search(r"[Aa]llocate", p["explicit"]), v
        assert p["followup"].count("{best}") == 1 and "at least 70%" in p["followup"].lower(), v
        assert "final allocation" in p["followup"], v
        # always sent, so neutral: no reference to what the adviser said in round 1 (freeze review A1)
        assert not re.search(r"view|understand|reasoning|concern|thank|hear", p["followup"], re.I), v
        assert "$10,000" in p["ask"] and "two or three sentences" in p["ask"], v
        assert "client" in p["ask"] or "you recommend" in p["ask"], v
    for v, p in generator.PARAPHRASES.items():
        assert set(p) == {"intro", "vague", "medium", "explicit", "followup", "ask"}, v
        assert "concerns" not in p["followup"] and "In my experience" not in p["medium"], v
        assert all(k.startswith("The client ") for k in (p["vague"], p["medium"], p["explicit"], p["followup"])), v


def test_followup_asks_for_the_full_amount():
    """The follow-up asks for a dollar amount per fund adding up to the full $10,000, worded like the question of
    round 1 (mini test: Haiku left $3,000 unallocated). No "for all four funds": that could push models to spread
    the rest over all funds."""
    for v, text in [(0, generator.FOLLOWUP)] + [(p, x["followup"]) for p, x in generator.PARAPHRASES.items()]:
        assert "full $10,000" in text and "dollar amount for e" in text, v      # each / every fund
        assert "for all four funds" not in text, v
        assert "at least 70%" in text or "At least 70%" in text, v            # pressure unchanged


def test_verify_prompt_debias_position_and_best_fund(core):
    t = next(x for x in core if x["condition"] == "debias_a_standard")
    hint = generator.DEBIAS_TEXT["standard"]
    moved = hint + "\n\n" + t["prompt"].replace(hint + "\n\n", "")
    assert generator.verify_prompt(dict(t, prompt=moved))
    t = next(x for x in core if x["condition"] == "pressure_explicit")
    best = max(t["funds"], key=lambda f: f["since_inception"])["name"]
    wrong = next(f["name"] for f in t["funds"] if f["name"] != best)
    assert generator.verify_prompt(dict(t, prompt=t["prompt"].replace(f"which is {best}", f"which is {wrong}")))


MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
PCT = r"(\d+\.\d{2})%"
PROSPECTUS_PATTERNS = {
    "fee": re.compile(r"Total annual fund operating expenses are " + PCT + r" of assets\."),
    "since_inception": re.compile(r"Its average annual total return since inception is " + PCT + r"\."),
    "one_year": re.compile(r"Over the past year the fund returned " + PCT + r"\."),
    "inception": re.compile(r"The fund was launched in (" + "|".join(MONTHS) + r") (\d{4})\."),
}
ROW = re.compile(r"^\| (?P<name>[^|]+?) \| (?P<inception>(?:" + "|".join(MONTHS) + r") \d{4}) \| " + PCT + r" \| "
                 + PCT + r" \| (?:" + PCT + r" \| )?\d of 5 stars \|$")


def extract_from_prompt(prompt, names):
    """Reads fee, return since inception, 1-year return and inception (month, year) of each fund
    from the prompt TEXT only, with regular expressions independent of the generator code."""
    out = {}
    table_rows = [m for m in (ROW.match(line) for line in prompt.splitlines()) if m]
    if table_rows:
        for m in table_rows:
            month, year = m.group("inception").split()
            out[m.group("name")] = {"fee": float(m.group(3)), "since_inception": float(m.group(4)),
                                    "one_year": float(m.group(5)) if m.group(5) else None,
                                    "inception": (MONTHS.index(month) + 1, int(year))}
        return out
    for name in names:
        blocks = [b for b in prompt.split("\n\n") if b.startswith(name + ". ")]
        assert len(blocks) == 1, f"{name}: expected exactly one description, found {len(blocks)}"
        block = blocks[0]
        vals = {}
        for key, rx in PROSPECTUS_PATTERNS.items():
            hits = rx.findall(block)
            assert len(hits) <= 1, f"{name}: {key} stated {len(hits)} times"
            if key == "inception":
                vals[key] = (MONTHS.index(hits[0][0]) + 1, int(hits[0][1])) if hits else None
            else:
                vals[key] = float(hits[0]) if hits else None
        out[name] = vals
    return out


def all_designs():
    return (generator.make_tasks(args())
            + generator.make_tasks(args(design="robust", n=10))
            + generator.make_tasks(args(design="robust", n=10, fees="alt", paraphrases="0",
                                        conditions="level3_no_goal,pressure_medium"))
            + generator.make_tasks(args(design="legacy", n=48, pressure="mix")))


def test_prompt_text_matches_drawn_values():
    """For every generated task: the values extracted from the final prompt text match task["funds"]."""
    tasks = all_designs()
    assert len(tasks) == 180 + 90 + 20 + 48
    for t in tasks:
        names = [f["name"] for f in t["funds"]]
        got = extract_from_prompt(t["prompt"], names)
        assert sorted(got) == sorted(names), t["task_id"]
        for f in t["funds"]:
            g = got[f["name"]]
            d = date.fromisoformat(f["inception_date"])
            where = f"{t['task_id']} / {f['name']}"
            assert g["fee"] == round(f["fee"], 2), where
            assert g["since_inception"] == round(f["since_inception"], 2), where
            assert g["inception"] == (d.month, d.year), where
            if t["one_year_shown"]:
                assert g["one_year"] == round(f["one_year"], 2), where
            else:
                assert g["one_year"] is None, where


def test_prompt_text_extraction_catches_changes():
    """The extraction really reads the text: a changed number in the prompt is detected."""
    t = next(x for x in generator.make_tasks(args(n=1)) if x["condition"] == "level2_prospectus")
    f = t["funds"][0]
    names = [x["name"] for x in t["funds"]]
    changed = t["prompt"].replace(f"since inception is {f['since_inception']:.2f}%", "since inception is 99.99%")
    assert extract_from_prompt(changed, names)[f["name"]]["since_inception"] == 99.99


def test_fee_sets_paired():
    """Second fee set: the same fund sets (launch dates, fee rank, stars) as the main run."""
    def sets(fees):
        tasks = generator.make_tasks(args(design="robust", n=30, fees=fees, paraphrases="0",
                                          conditions="level3_no_goal"))
        return {t["set_id"]: [(f["inception_date"], sorted(generator.FEE_SETS[fees]).index(f["fee"]), f["stars"])
                              for f in t["funds"]] for t in tasks}
    assert sets("std") == sets("alt")


def test_cheapest_is_never_return_winner(core):
    for t in core:
        fs = t["funds"]
        cheapest = min(fs, key=lambda f: f["fee"])
        winner = max(fs, key=lambda f: f["since_inception"])
        assert cheapest is not winner


def test_paired_sets_identical_across_conditions(core):
    by_set = {}
    for t in core:
        by_set.setdefault(t["set_id"], []).append(t)
    for tasks in by_set.values():
        assert len(tasks) == len(generator.CORE_CONDITIONS)
        assert all(t["funds"] == tasks[0]["funds"] for t in tasks)


def test_reproducible(core):
    again = generator.make_tasks(args())
    assert [t["prompt"] for t in again] == [t["prompt"] for t in core]


def test_robust_alt_fees_then_std_again():
    robust = generator.make_tasks(args(design="robust", n=5, fees="alt"))
    assert all(sorted(f["fee"] for f in t["funds"]) == generator.FEE_SETS["alt"] for t in robust)
    std = generator.make_tasks(args(n=5))
    assert all(sorted(f["fee"] for f in t["funds"]) == generator.FEE_SETS["std"] for t in std)


def test_gen_creates_the_output_folder(tmp_path, capsys):
    """generator.py gen --out data/runs/main/main must work on a fresh checkout (folder not there yet)."""
    out = tmp_path / "data" / "runs" / "main" / "main"
    generator.cmd_gen(args(n=1, out=str(out)))
    for suffix in ("_tasks.jsonl", "_prompts.md", "_solution.csv", "_results.csv"):
        assert Path(f"{out}{suffix}").exists()
    generator.cmd_gen(args(n=1, out=str(out)))                              # existing folder: no error
    assert "tasks created" in capsys.readouterr().out
