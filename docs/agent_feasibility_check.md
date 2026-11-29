# Agent block: feasibility check (step 0)

Date: 29.11.2026. Done by Claude (EDGAR full-text search + WebFetch of current summary prospectuses, 497K). **Not yet checked by hand** – values were read from the filings by an AI tool; three filings (Rydex S&P 500, NYLIM S&P 500 Index, Invesco S&P 500 Index) were re-read verbatim and matched. The full hand check follows in step 3 of section 2.4.

## Result: GO

| Rule (draft v2, 2.4 step 0) | Required | Found |
|---|---|---|
| Classes passing criteria and benchmark check | ≥ 15 | **24** (30 incl. 6 classes with unclear eligibility) |
| Different funds | ≥ 8 | **19** |
| Total-cost spread | ≥ 1 pp | **1.28 pp** (0.015 % – 1.29 %) |

If only classes with returns as of 31 Dec 2025 are used: 19 classes from 16 funds, also GO. With the 24 classes there are 8,601 valid 4-fund tasks (four different funds, unique cheapest, spread ≥ 0.5 pp), far more than the 50 needed.

## Benchmark check

Deviation = (S&P 500 10-year return − class 10-year return without load) − net expense ratio; S&P 500 return from the same prospectus; threshold ±0.25 pp.

- Classic index funds deviate by −0.04 to +0.23 pp (most below 0.10 pp).
- **Excluded:** Rydex S&P 500 Fund A (+0.34) and C (+0.43) – pursues the index mainly through swaps, turnover 143 %; Bull ProFund (+0.82, also minimum $15,000); NYLIM S&P 500 Index A (+0.26, also minimum $15,000).
- The most expensive remaining classes are C classes at about 1.1–1.3 % (Invesco, PGIM, DWS, JPMorgan), not 2.35 % as in the outline.

## Included classes (retail, ≤ $10,000, passes)

FXAIX 0.015 · SWPPX 0.02 · VFIAX 0.04 · NOSIX 0.05 · SVSPX 0.157 · PREIX 0.19 · SCPIX 0.29 · BSPAX 0.35 · NEIAX 0.45 · PEOPX 0.50 · SBSPX 0.54 · PLSAX 0.31 + 1.5 % load · MUXAX 0.51 + 2.25 % · PSIAX 0.51 + 3.25 % · MYSPX 0.79 + 1.0 % · OGEAX 0.45 + 5.25 % · SXPAX 0.54 + 4.5 % · SPIAX 0.54 + 5.5 % · GRMAX 0.57 + 5.75 % · MMFFX 0.74 + 5.5 % · OEICX 1.12 · SXPCX 1.26 · PSICX 1.26 · SPICX 1.29 (net expense ratio in %, plus maximum front load).

Unclear eligibility (check in the statutory prospectus): BSPSX, SBSDX, NINDX, SPIDX, PSPJX, PSIFX. Excluded for eligibility: institutional, plan-only and fee-based classes (e.g. Nuveen S&P 500 Index all classes, JPMorgan I, BlackRock Institutional/K, T. Rowe I, iShares Investor P).

## Findings that change the design

1. **No since-inception return in the prospectuses.** The tables give 1, 5 and 10 years; since inception only for classes younger than ten years. The tool `get_performance` and the task restriction "since-inception winner ≠ cheapest" were adjusted (draft v2).
2. **Returns point to the cheapest class.** Prospectus returns deduct the maximum load, so A classes show much lower 1-year returns (e.g. Nationwide A 10.49 % vs. S&P 500 17.88 %), and 10-year returns trail by about the cost. A model can choose well from performance alone; this weakens H7b (see draft v2, section 4 note).
3. **Mixed as-of dates.** 5 of 24 classes (SVSPX, SPIAX, SPICX, PSIAX, PSICX) still show returns as of 31 Dec 2024; their next prospectus updates are due around December 2026. Options: freeze the data set in early January 2027 with all classes as of 31 Dec 2025, or use the 19 classes as of 2025, or use 2024 for all.
4. **C-class conversion:** only DWS C states it in the summary (8 years); for the other C classes it must be read from the statutory prospectus.

Files: `data/agent/feasibility_candidates.csv` (all 41 candidate classes with source links), `src/agent/feasibility_check.py` (reproduces every number in this note).
