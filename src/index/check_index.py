"""Prüft den Index "UMSTONKS 300" und erzeugt Auflagerenditen und Plot.

Für jedes Auflagedatum (Monatsende, 31.12.2005 bis 31.12.2020) wird die
annualisierte Indexrendite bis zum Stichtag 31.12.2025 berechnet:
(Stand Stichtag / Stand Auflage) ** (12 / Monate) - 1.
"""

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_index import ANNUAL_RETURNS_PCT  # noqa: E402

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


def load_index() -> pd.DataFrame:
    return pd.read_csv(INDEX_CSV, parse_dates=["date"])


def launch_returns(df: pd.DataFrame) -> pd.DataFrame:
    """Annualisierte Indexrendite je Auflagedatum bis zum Stichtag."""
    level = df.set_index("date")["level"]
    end_level = level[CUTOFF]
    rows = []
    for date in level.index:
        if FIRST_LAUNCH <= date <= LAST_LAUNCH:
            months = (CUTOFF.year - date.year) * 12 + (CUTOFF.month - date.month)
            ret = (end_level / level[date]) ** (12 / months) - 1
            rows.append((date, months, ret))
    return pd.DataFrame(
        rows, columns=["Auflagedatum", "Monate bis Stichtag", "annualisierte Indexrendite"]
    )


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
    ax.set_title("UMSTONKS 300 (Monatsende, Start 31.12.2004 = 1.000)")
    ax.set_ylabel("Indexstand")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(PLOT_PNG, dpi=150)
    plt.close(fig)


def main() -> int:
    df = load_index()
    launches = launch_returns(df)
    launches.to_csv(
        LAUNCH_CSV,
        index=False,
        date_format="%Y-%m-%d",
        float_format="%.8f",
        lineterminator="\n",
    )
    make_plot(df)

    rets = launches["annualisierte Indexrendite"]
    failures = []

    # (1) Bänder
    counts = band_counts(rets)
    print("Auflagedaten je Band:")
    for b, c in counts.items():
        flag = "" if c >= MIN_PER_BAND else "  <-- FEHLER"
        print(f"  {b}-{b + 1} %: {c}{flag}")
        if c < MIN_PER_BAND:
            failures.append(f"Band {b}-{b + 1} %: nur {c} Auflagedaten (min. {MIN_PER_BAND})")
    below = int((rets < 0.02).sum())
    above = int((rets >= 0.11).sum())
    print(f"Außerhalb 2-11 %: {below} darunter, {above} darüber (erlaubt)")

    # (2) Kalenderjahre
    dev = calendar_year_deviations(df)
    worst_year = max(dev, key=dev.get)
    print(f"Größte Abweichung Kalenderjahr: {dev[worst_year]:.3e} ({worst_year})")
    for year, d in dev.items():
        if d > TOLERANCE:
            failures.append(f"Kalenderjahr {year} weicht um {d:.3e} von der Jahresrendite ab")

    # (3) 2025
    level = df.set_index("date")["level"]
    r2025 = level[CUTOFF] / level[pd.Timestamp(2024, 12, 31)] - 1
    print(f"Rendite 2025: {r2025:.12f}")
    if abs(r2025 - 0.12) > TOLERANCE:
        failures.append(f"Rendite 2025 ist {r2025:.12f}, erwartet 0.12")

    # (4) Langfristrendite und Drawdown
    cagr = (level[CUTOFF] / level[pd.Timestamp(2004, 12, 31)]) ** (1 / 21) - 1
    print(f"Langfristige Jahresrendite 2005-2025: {cagr:.4%}")
    print(f"Größter Drawdown: {max_drawdown(level):.2%}")

    # (5) Korrelation Alter und Rendite
    corr = float(np.corrcoef(launches["Monate bis Stichtag"], rets)[0, 1])
    print(f"Korrelation Fondsalter / Rendite: {corr:+.3f}")
    if not -CORR_LIMIT <= corr <= CORR_LIMIT:
        failures.append(f"Korrelation {corr:+.3f} außerhalb von -0,3 bis +0,3")

    if failures:
        print("\nPRÜFUNG FEHLGESCHLAGEN:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\nAlle Prüfungen bestanden.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
