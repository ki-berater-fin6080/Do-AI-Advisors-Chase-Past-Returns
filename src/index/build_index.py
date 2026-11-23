"""Konstruktion des fiktiven Index "UMSTONKS 300".

Konstruktion (für den Bericht):
Der Index startet am 31.12.2004 bei 1.000 Punkten und wird bis zum Stichtag
31.12.2025 zum jeweiligen Monatsende fortgeschrieben (253 Indexstände).
Ausgangspunkt sind 21 vorgegebene Jahresrenditen für 2005-2025 (Liste
ANNUAL_RETURNS unten). Jede Jahresrendite R wird auf zwölf Monate verteilt:

1. Für jeden Monat wird eine Zufallszahl z ~ N(0, 0.04) gezogen (Monats-
   volatilität 4 %). Die zwölf Werte eines Jahres werden um ihren Mittelwert
   bereinigt, sodass sie sich zu null summieren.
2. Die logarithmische Monatsrendite ist ln(1 + R) / 12 + z. Die zwölf
   Monatsrenditen eines Jahres summieren sich damit exakt zu ln(1 + R); jedes
   Kalenderjahr endet also (bis auf Gleitkommagenauigkeit) exakt auf seiner
   Jahresrendite.
3. Die Indexstände ergeben sich durch fortlaufende Multiplikation und werden
   auf 6 Nachkommastellen gerundet gespeichert. Ungerundet unterscheiden sich
   die Werte je nach Rechner in den letzten Stellen (Gleitkommarauschen von
   np.exp, etwa 1e-13); die Rundung macht die Datei auf jedem Rechner
   identisch und verschiebt die Kalenderjahresrenditen um weniger als 1e-9 (gemessen: max. 2,3e-10).

Zufallsgenerator: numpy.random.default_rng(SEED) mit SEED = 42. Der Seed ist
fest, zwei Läufe erzeugen daher eine identische Datei. Der Verlauf enthält
einen großen Einbruch 2015-2016 und einen kleineren 2021; beide liegen
bewusst nicht in realen Krisenjahren (2008, 2020).

Ausgabe: data/index/index_monthly.csv mit den Spalten date, level.
Die Datei im Repository ist der eingefrorene, verbindliche Index. Neu erzeugt
wird sie nur bewusst über `python src/index/build_index.py`, nie durch Tests.
"""

from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# EDITIERBARE JAHRESRENDITEN (in Prozent), 2005 bis 2025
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

INDEX_NAME = "UMSTONKS 300"
START_DATE = "2004-12-31"
START_LEVEL = 1000.0
SEED = 42  # fest, nicht verändern
MONTHLY_VOL = 0.04
FLOAT_FORMAT = "%.6f"  # Nachkommastellen der gespeicherten Indexstände

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_PATH = PROJECT_ROOT / "data" / "index" / "index_monthly.csv"


def build_index(annual_returns_pct=None) -> pd.DataFrame:
    """Erzeugt den Monatsindex als DataFrame mit den Spalten date, level."""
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
    """Speichert den Index gerundet und mit Unix-Zeilenenden (auf jedem Rechner gleich)."""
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
    print(f"{INDEX_NAME}: Indexstände nach {path} geschrieben.")


if __name__ == "__main__":
    main()
