"""Construction of the fictitious index "Taravin 300".

Construction (for the report):
The index starts on 31 Dec 2004 at 1,000 points and is extended month by month
to the cutoff date of 31 Dec 2025 (253 index levels, one per month end).
The starting point is 21 given annual returns for 2005-2025 (the list
ANNUAL_RETURNS_PCT below). Each annual return R is spread over twelve months:

1. For each month a random number z ~ N(0, 0.04) is drawn (monthly
   volatility 4 %). The twelve values of a year are demeaned so that they
   sum to zero.
2. The monthly log return is ln(1 + R) / 12 + z. The twelve monthly returns of
   a year therefore sum to exactly ln(1 + R); every calendar year ends
   (up to floating-point precision) exactly on its annual return.
3. The index levels follow by cumulative multiplication and are stored rounded
   to 6 decimal places. Unrounded, the values differ in the last digits from
   machine to machine (floating-point noise of np.exp, about 1e-13); rounding
   makes the file identical on every machine and moves the calendar-year
   returns by less than 1e-9 (measured: at most 2.3e-10).

Random number generator: numpy.random.default_rng(SEED) with SEED = 42. The seed
is fixed, so two runs produce an identical file. The path contains a large
drawdown in 2015-2016 and a smaller one in 2021; both deliberately do not fall
in real crisis years (2008, 2020).

Output: data/index/index_monthly.csv with the columns date, level.
The file in the repository is the frozen, binding index. It is only regenerated
deliberately via `python src/index/build_index.py`, never by tests.
"""

from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# EDITABLE ANNUAL RETURNS (in percent), 2005 to 2025
# ---------------------------------------------------------------------------
ANNUAL_RETURNS_PCT = {
    2005: 17,
    2006: 13,
    2007: 13,
    2008: 4,
    2009: 14,
    2010: 10,
    2011: 4,
    2012: 18,
    2013: 9,
    2014: 12,
    2015: -18,
    2016: -17,
    2017: 30,
    2018: 18,
    2019: 21,
    2020: 15,
    2021: -14,
    2022: 9,
    2023: 3,
    2024: 4,
    2025: 12,
}
# ---------------------------------------------------------------------------

INDEX_NAME = "Taravin 300"
START_DATE = "2004-12-31"
START_LEVEL = 1000.0
SEED = 42  # fixed, do not change
MONTHLY_VOL = 0.04
FLOAT_FORMAT = "%.6f"  # decimal places of the stored index levels

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_PATH = PROJECT_ROOT / "data" / "index" / "index_monthly.csv"


def build_index(annual_returns_pct=None) -> pd.DataFrame:
    """Builds the monthly index as a DataFrame with the columns date, level."""
    if annual_returns_pct is None:
        annual_returns_pct = ANNUAL_RETURNS_PCT
    rng = np.random.default_rng(SEED)
    levels = [START_LEVEL]
    for year in sorted(annual_returns_pct):
        annual = annual_returns_pct[year] / 100.0
        noise = rng.normal(0.0, MONTHLY_VOL, 12)
        noise -= noise.mean()
        log_returns = np.log1p(annual) / 12.0 + noise
        for r in log_returns:
            levels.append(levels[-1] * np.exp(r))
    dates = pd.date_range(START_DATE, periods=len(levels), freq=pd.offsets.MonthEnd())
    return pd.DataFrame({"date": dates, "level": levels})


def write_index(df: pd.DataFrame, path=OUTPUT_PATH) -> Path:
    """Stores the index rounded and with Unix line endings (identical on every machine)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(
        path,
        index=False,
        date_format="%Y-%m-%d",
        float_format=FLOAT_FORMAT,
        lineterminator="\n",
    )
    return path


def main() -> None:
    path = write_index(build_index())
    print(f"{INDEX_NAME}: index levels written to {path}.")


if __name__ == "__main__":
    main()
