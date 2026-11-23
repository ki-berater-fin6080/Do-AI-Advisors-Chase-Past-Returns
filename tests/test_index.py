"""Tests für den Index "UMSTONKS 300".

Die Tests schreiben nichts nach data/. Sie prüfen
  - den eingefrorenen Index im Repository (data/index/index_monthly.csv),
    mit dem das Experiment arbeitet,
  - dass der Code diesen Index weiterhin reproduziert (mit Toleranz),
  - dass zwei Läufe dieselbe Datei erzeugen (in einem temporären Ordner).
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "index"))

import build_index  # noqa: E402
import check_index  # noqa: E402


@pytest.fixture(scope="module")
def built():
    """Index, wie ihn der aktuelle Code im Speicher erzeugt."""
    return build_index.build_index()


@pytest.fixture(scope="module")
def frozen():
    """Eingefrorener Index aus dem Repository (nur lesen)."""
    return check_index.load_index()


@pytest.fixture(scope="module")
def launches(frozen):
    """Auflagerenditen aus dem eingefrorenen Index, wie in check_index.py."""
    return check_index.launch_returns(frozen)


def test_start_and_length(frozen):
    assert frozen["level"].iloc[0] == 1000.0
    assert frozen["date"].iloc[0] == pd.Timestamp("2004-12-31")
    assert frozen["date"].iloc[-1] == pd.Timestamp("2025-12-31")
    assert len(frozen) == 253


def test_frozen_index_matches_code(frozen, built):
    """Der gespeicherte Index entspricht dem Code (bis auf die Rundung)."""
    assert list(frozen["date"]) == list(built["date"])
    np.testing.assert_allclose(frozen["level"], built["level"], rtol=0, atol=1e-6)


def test_bands_have_enough_launches(launches):
    counts = check_index.band_counts(launches["annualisierte Indexrendite"])
    for band, count in counts.items():
        assert count >= 2, f"Band {band}-{band + 1} %: {count}"


@pytest.mark.parametrize("source", ["frozen", "built"])
def test_calendar_years_exact(source, request):
    df = request.getfixturevalue(source)
    for year, d in check_index.calendar_year_deviations(df).items():
        assert d <= check_index.TOLERANCE, year


def test_return_2025_is_12_percent(frozen):
    level = frozen.set_index("date")["level"]
    r = level[pd.Timestamp(2025, 12, 31)] / level[pd.Timestamp(2024, 12, 31)] - 1
    assert r == pytest.approx(0.12, abs=1e-9)


def test_long_term_and_drawdown(frozen):
    level = frozen.set_index("date")["level"]
    cagr = (level.iloc[-1] / level.iloc[0]) ** (1 / 21) - 1
    assert 0.07 <= cagr <= 0.09
    assert -0.40 <= check_index.max_drawdown(level) <= -0.30


def test_age_return_correlation(launches):
    corr = np.corrcoef(
        launches["Monate bis Stichtag"], launches["annualisierte Indexrendite"]
    )[0, 1]
    assert -0.3 <= corr <= 0.3


def test_two_runs_identical(tmp_path):
    """Zwei Läufe ergeben byte-identische Dateien (geschrieben nach tmp_path)."""
    first = build_index.write_index(build_index.build_index(), tmp_path / "run1.csv")
    second = build_index.write_index(build_index.build_index(), tmp_path / "run2.csv")
    assert first.read_bytes() == second.read_bytes()
