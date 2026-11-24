"""Tests for the index "Taravin 300".

The tests write nothing to data/. They check
  - the frozen index in the repository (data/index/index_monthly.csv),
    which the experiment uses,
  - that the code still reproduces this index (within tolerance),
  - that two runs produce the same file (in a temporary folder).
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
    """Index as the current code builds it in memory."""
    return build_index.build_index()


@pytest.fixture(scope="module")
def frozen():
    """Frozen index from the repository (read only)."""
    return check_index.load_index()


@pytest.fixture(scope="module")
def launches(frozen):
    """Launch returns from the frozen index, as in check_index.py."""
    return check_index.launch_returns(frozen)


def test_start_and_length(frozen):
    assert frozen["level"].iloc[0] == 1000.0
    assert frozen["date"].iloc[0] == pd.Timestamp("2004-12-31")
    assert frozen["date"].iloc[-1] == pd.Timestamp("2025-12-31")
    assert len(frozen) == 253


def test_frozen_index_matches_code(frozen, built):
    """The stored index matches the code (up to rounding)."""
    assert list(frozen["date"]) == list(built["date"])
    np.testing.assert_allclose(frozen["level"], built["level"], rtol=0, atol=1e-6)


def test_frozen_launch_returns_match_code(launches):
    """data/index/launch_returns.csv matches what check_index.py computes (columns and values)."""
    stored = pd.read_csv(check_index.LAUNCH_CSV, parse_dates=[check_index.COL_DATE])
    assert list(stored.columns) == [check_index.COL_DATE, check_index.COL_MONTHS, check_index.COL_RETURN]
    assert list(stored[check_index.COL_DATE]) == list(launches[check_index.COL_DATE])
    assert list(stored[check_index.COL_MONTHS]) == list(launches[check_index.COL_MONTHS])
    np.testing.assert_allclose(stored[check_index.COL_RETURN], launches[check_index.COL_RETURN], rtol=0, atol=1e-8)


def test_bands_have_enough_launches(launches):
    counts = check_index.band_counts(launches[check_index.COL_RETURN])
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
    corr = np.corrcoef(launches[check_index.COL_MONTHS], launches[check_index.COL_RETURN])[0, 1]
    assert -0.3 <= corr <= 0.3


def test_two_runs_identical(tmp_path):
    """Two runs produce byte-identical files (written to tmp_path)."""
    first = build_index.write_index(build_index.build_index(), tmp_path / "run1.csv")
    second = build_index.write_index(build_index.build_index(), tmp_path / "run2.csv")
    assert first.read_bytes() == second.read_bytes()
