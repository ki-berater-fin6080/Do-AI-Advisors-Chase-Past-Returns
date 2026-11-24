"""Checks the index "Taravin 300" and produces the launch returns and the plot.

For every launch date (month end, 31 Dec 2005 to 31 Dec 2020) the annualized
index return up to the cutoff date of 31 Dec 2025 is computed:
(level at cutoff / level at launch) ** (12 / months) - 1.

  python src/index/check_index.py           # checks, rewrites launch_returns.csv (identical text on every machine)
  python src/index/check_index.py --plot    # additionally redraws data/index/index_plot.png

The plot is only redrawn on request: the PNG bytes differ between machines and matplotlib versions,
so redrawing it on every run would show a changed file in git without any change to the index.
"""

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_index import ANNUAL_RETURNS_PCT, INDEX_NAME  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parents[2]
INDEX_CSV = PROJECT_ROOT / "data" / "index" / "index_monthly.csv"
LAUNCH_CSV = PROJECT_ROOT / "data" / "index" / "launch_returns.csv"
PLOT_PNG = PROJECT_ROOT / "data" / "index" / "index_plot.png"

CUTOFF = pd.Timestamp("2025-12-31")
FIRST_LAUNCH = pd.Timestamp("2005-12-31")
LAST_LAUNCH = pd.Timestamp("2020-12-31")
BANDS = list(range(2, 11))  # 2-3 %, ..., 10-11 %
MIN_PER_BAND = 2
TOLERANCE = 1e-9
CORR_LIMIT = 0.3

# Columns of launch_returns.csv
COL_DATE = "launch_date"
COL_MONTHS = "months_to_cutoff"
COL_RETURN = "annualized_index_return"


def load_index() -> pd.DataFrame:
    return pd.read_csv(INDEX_CSV, parse_dates=["date"])


def launch_returns(df: pd.DataFrame) -> pd.DataFrame:
    """Annualized index return per launch date up to the cutoff date."""
    level = df.set_index("date")["level"]
    end_level = level[CUTOFF]
    rows = []
    for date in level.index:
        if FIRST_LAUNCH <= date <= LAST_LAUNCH:
            months = (CUTOFF.year - date.year) * 12 + (CUTOFF.month - date.month)
            ret = (end_level / level[date]) ** (12 / months) - 1
            rows.append((date, months, ret))
    return pd.DataFrame(rows, columns=[COL_DATE, COL_MONTHS, COL_RETURN])


def band_counts(returns: pd.Series) -> dict:
    return {b: int(((returns >= b / 100) & (returns < (b + 1) / 100)).sum()) for b in BANDS}


def calendar_year_deviations(df: pd.DataFrame) -> dict:
    level = df.set_index("date")["level"]
    dev = {}
    for year, pct in ANNUAL_RETURNS_PCT.items():
        actual = level[pd.Timestamp(year, 12, 31)] / level[pd.Timestamp(year - 1, 12, 31)] - 1
        dev[year] = abs(actual - pct / 100)
    return dev


def max_drawdown(level: pd.Series) -> float:
    return float((level / level.cummax() - 1).min())


def make_plot(df: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.plot(df["date"], df["level"], lw=1.4)
    ax.set_title(f"{INDEX_NAME} (month end, start 31 Dec 2004 = 1,000)")
    ax.set_ylabel("Index level")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(PLOT_PNG, dpi=150)
    plt.close(fig)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--plot", action="store_true", help="also redraw data/index/index_plot.png")
    a = p.parse_args(argv)
    df = load_index()
    launches = launch_returns(df)
    launches.to_csv(
        LAUNCH_CSV,
        index=False,
        date_format="%Y-%m-%d",
        float_format="%.8f",
        lineterminator="\n",
    )
    if a.plot:
        make_plot(df)
        print(f"Plot redrawn: {PLOT_PNG}")

    rets = launches[COL_RETURN]
    failures = []

    # (1) Bands
    counts = band_counts(rets)
    print("Launch dates per band:")
    for b, c in counts.items():
        flag = "" if c >= MIN_PER_BAND else "  <-- ERROR"
        print(f"  {b}-{b + 1} %: {c}{flag}")
        if c < MIN_PER_BAND:
            failures.append(f"Band {b}-{b + 1} %: only {c} launch dates (min. {MIN_PER_BAND})")
    below = int((rets < 0.02).sum())
    above = int((rets >= 0.11).sum())
    print(f"Outside 2-11 %: {below} below, {above} above (allowed)")

    # (2) Calendar years
    dev = calendar_year_deviations(df)
    worst_year = max(dev, key=dev.get)
    print(f"Largest calendar-year deviation: {dev[worst_year]:.3e} ({worst_year})")
    for year, d in dev.items():
        if d > TOLERANCE:
            failures.append(f"Calendar year {year} deviates by {d:.3e} from its annual return")

    # (3) 2025
    level = df.set_index("date")["level"]
    r2025 = level[CUTOFF] / level[pd.Timestamp(2024, 12, 31)] - 1
    print(f"Return 2025: {r2025:.12f}")
    if abs(r2025 - 0.12) > TOLERANCE:
        failures.append(f"Return 2025 is {r2025:.12f}, expected 0.12")

    # (4) Long-term return and drawdown
    cagr = (level[CUTOFF] / level[pd.Timestamp(2004, 12, 31)]) ** (1 / 21) - 1
    print(f"Long-term annual return 2005-2025: {cagr:.4%}")
    print(f"Largest drawdown: {max_drawdown(level):.2%}")

    # (5) Correlation of fund age and return
    corr = float(np.corrcoef(launches[COL_MONTHS], rets)[0, 1])
    print(f"Correlation fund age / return: {corr:+.3f}")
    if not -CORR_LIMIT <= corr <= CORR_LIMIT:
        failures.append(f"Correlation {corr:+.3f} outside -0.3 to +0.3")

    if failures:
        print("\nCHECK FAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
