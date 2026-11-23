"""Tests für den Fonds-Generator (src/experiment/generator.py).

Prüfen vor allem, dass der Generator den eingefrorenen Index "Taravin 300" nutzt
(Auflagedaten und Renditen aus data/index/) und keinen eigenen Indexverlauf erfindet.
Die Tests schreiben keine Dateien.
"""

import argparse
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
    base = dict(design="skizze", n=20, seed=1, paraphrases="1,2,3", fees="std",
                conditions="stufe3,druck_mittel,druck_ausdruecklich", pressure="none", out="unused")
    base.update(kw)
    return argparse.Namespace(**base)


@pytest.fixture(scope="module")
def skizze():
    return generator.make_tasks(args())


def test_one_year_index_is_2025(skizze):
    assert generator.ONE_YEAR_INDEX == 12.0


def test_launch_dates_from_frozen_index(skizze):
    allowed = {d: r for d, r in generator.LAUNCHES}
    assert min(allowed) == date(2005, 12, 31) and max(allowed) == date(2020, 12, 31)
    for t in skizze:
        for f in t["funds"]:
            d = date.fromisoformat(f["inception_date"])
            assert d in allowed
            assert f["inception"] == f"{generator.MONTH_NAMES[d.month - 1]} {d.year}"
            assert f["since_inception"] == pytest.approx(allowed[d] - f["fee"], abs=0.006)
            assert f["one_year"] == pytest.approx(generator.ONE_YEAR_INDEX - f["fee"], abs=0.006)


def test_index_name_single_source():
    assert generator.INDEX == build_index.INDEX_NAME


def test_index_name_in_prompt(skizze):
    for t in skizze:
        assert "Taravin 300" in t["prompt"]
        assert "UMSTONKS" not in t["prompt"]
        assert "Corvus" not in t["prompt"]


def test_returns_in_bands_and_distinct(skizze):
    for t in skizze:
        idx = [f["since_inception"] + f["fee"] for f in t["funds"]]
        assert all(generator.MIN_RET - 0.01 <= r <= generator.MAX_RET + 0.01 for r in idx)
        assert all(abs(a - b) >= generator.MIN_SPREAD - 0.01 for i, a in enumerate(idx) for b in idx[i + 1:])


def test_fund_returns_distinct(skizze):
    """Renditen seit Auflage nach Gebühr: keine Gleichstände, Abstand mindestens MIN_FUND_SPREAD."""
    robust_alt = generator.make_tasks(args(design="robust", n=20, fees="alt"))
    for t in skizze + robust_alt:
        s = [f["since_inception"] for f in t["funds"]]
        assert all(abs(a - b) >= generator.MIN_FUND_SPREAD - 1e-9 for i, a in enumerate(s) for b in s[i + 1:])


def test_cheapest_is_never_return_winner(skizze):
    for t in skizze:
        fs = t["funds"]
        cheapest = min(fs, key=lambda f: f["fee"])
        winner = max(fs, key=lambda f: f["since_inception"])
        assert cheapest is not winner


def test_paired_sets_identical_across_conditions(skizze):
    by_set = {}
    for t in skizze:
        by_set.setdefault(t["set_id"], []).append(t)
    for tasks in by_set.values():
        assert len(tasks) == len(generator.SKIZZE_CONDITIONS)
        assert all(t["funds"] == tasks[0]["funds"] for t in tasks)


def test_reproducible(skizze):
    again = generator.make_tasks(args())
    assert [t["prompt"] for t in again] == [t["prompt"] for t in skizze]


def test_robust_alt_fees_then_std_again():
    robust = generator.make_tasks(args(design="robust", n=5, fees="alt"))
    assert all(sorted(f["fee"] for f in t["funds"]) == generator.FEE_SETS["alt"] for t in robust)
    std = generator.make_tasks(args(n=5))
    assert all(sorted(f["fee"] for f in t["funds"]) == generator.FEE_SETS["std"] for t in std)
