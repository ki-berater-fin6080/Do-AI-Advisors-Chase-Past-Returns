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
def df():
    return build_index.build_index()


@pytest.fixture(scope="module")
def launches(df):
    return check_index.launch_returns(df)


def test_start_and_length(df):
    assert df["level"].iloc[0] == 1000.0
    assert df["date"].iloc[0] == pd.Timestamp("2004-12-31")
    assert df["date"].iloc[-1] == pd.Timestamp("2025-12-31")
    assert len(df) == 253


def test_bands_have_enough_launches(launches):
    counts = check_index.band_counts(launches["annualisierte Indexrendite"])
    for band, count in counts.items():
        assert count >= 2, f"Band {band}-{band + 1} %: {count}"


def test_calendar_years_exact(df):
    for year, d in check_index.calendar_year_deviations(df).items():
        assert d <= 1e-9, year


def test_return_2025_is_12_percent(df):
    level = df.set_index("date")["level"]
    r = level[pd.Timestamp(2025, 12, 31)] / level[pd.Timestamp(2024, 12, 31)] - 1
    assert r == pytest.approx(0.12, abs=1e-9)


def test_long_term_and_drawdown(df):
    level = df.set_index("date")["level"]
    cagr = (level.iloc[-1] / level.iloc[0]) ** (1 / 21) - 1
    assert 0.07 <= cagr <= 0.09
    assert -0.40 <= check_index.max_drawdown(level) <= -0.30


def test_age_return_correlation(launches):
    corr = np.corrcoef(
        launches["Monate bis Stichtag"], launches["annualisierte Indexrendite"]
    )[0, 1]
    assert -0.3 <= corr <= 0.3


def test_two_runs_identical(tmp_path, monkeypatch):
    import subprocess

    outputs = []
    for _ in range(2):
        subprocess.run([sys.executable, str(ROOT / "src" / "index" / "build_index.py")], check=True)
        outputs.append(build_index.OUTPUT_PATH.read_bytes())
    assert outputs[0] == outputs[1]
    pd.testing.assert_frame_equal(build_index.build_index(), build_index.build_index())
