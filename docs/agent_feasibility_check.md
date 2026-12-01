# Agent block: feasibility check (step 0)

First check 29 Nov 2026, completeness search and update 1 Dec 2026. Done by Claude (EDGAR full-text search + fetching of the current summary prospectuses, mostly 497K). **Not yet checked by hand** – values were read from the filings by an AI tool; three filings (Rydex S&P 500, NYLI S&P 500 Index, Invesco S&P 500 Index) were re-read verbatim and matched. The full hand check follows in step 3 of section 2.4 of `docs/agent_design.md`.

## Search

- EDGAR full-text search in 497K filings for "S&P 500 Index Fund", "500 Index Fund", "Equity 500 Index Fund", "Stock Index Fund", "Large Cap Index Fund" and "tracks / replicate the S&P 500", plus searches by fund name or ticker for funds with other names (Fidelity 500, T. Rowe Equity Index 500, JPMorgan Equity Index, Columbia Large Cap Index, Vanguard 500, Northern Stock Index, Rydex, ProFunds Bull, PGIM, Allspring Index, Shelton, Victory/USAA).
- Excluded without fetching: insurance-dedicated trusts (variable insurance products), SEI institutional trusts, ESG funds, ETFs.
- Fetched and excluded because not a passive S&P 500 mutual fund open to retail investors: Victory 500 Index Fund (tracks the Victory US Large Cap 500 Index), Gotham Enhanced S&P 500 Index Fund (not passive), 1290 Equity 500 Index Fund (restricted to affiliated investors, no performance history), BNY Mellon Stock Index Fund (insurance separate accounts only), Fidelity SAI Small-Mid Cap Momentum Index Fund (other index).
- The search is systematic but not exhaustive; the SEC *Risk/Return Summary* data set serves as a final completeness check (series with "S&P 500" in the name).
- Correction on 1 Dec: the filing read on 29 Nov as "State Street Equity 500 Index Fund" was the State Street Emerging Markets Equity Index Fund; the correct filings were added.

## Result: GO

| Rule (design 2.4 step 0) | Required | Found |
|---|---|---|
| Classes passing criteria and benchmark check | ≥ 15 | **28** (39 incl. 11 classes with unclear eligibility) |
| Different funds | ≥ 8 | **22** |
| Total-cost spread | ≥ 1 pp | **1.28 pp** (0.015 % – 1.29 %) |

**Classes with returns as of 31 Dec 2025 (the set for the freeze): 25 classes from 20 funds**, also GO. With these 25 classes there are 10,245 valid 4-fund tasks (four different funds, unique cheapest, spread ≥ 0.5 pp; DWS C conversion included), 9,760 of them with the cheapest more than 1 bp below the second cheapest, far more than the 50 needed.

## Benchmark check

Deviation = (S&P 500 10-year return − class 10-year return without load) − net expense ratio; S&P 500 return from the same prospectus; threshold ±0.25 pp.

- Index funds open to retail investors deviate by −0.04 to +0.23 pp (25 of 28 below 0.10 pp).
- **Excluded:** Rydex S&P 500 Fund A (+0.34) and C (+0.43) – pursues the index mainly through swaps, turnover 143 %; Bull ProFund (+0.82, also minimum $15,000); NYLI S&P 500 Index A (+0.26, also minimum $15,000).
- The most expensive remaining classes are C classes at about 1.1–1.3 % (JPMorgan, Allspring, DWS, PGIM, Invesco), not 2.35 % as in the outline.

## Classes for the freeze (retail, ≤ $10,000, passes, returns as of 31 Dec 2025)

FXAIX 0.015 · SWPPX 0.02 · VFIAX 0.04 · NOSIX 0.05 · PREIX 0.19 · BTIEX 0.25 · SCPIX 0.29 · BSPAX 0.35 · NEIAX 0.45 · PEOPX 0.50 · SBSPX 0.54 · OEICX 1.12 · WFINX 1.19 · SXPCX 1.26 · PSICX 1.29 · PLSAX 0.31 + 1.5 % load · MUXAX 0.51 + 2.25 % · PSIAX 0.50 + 3.25 % · MYSPX 0.79 + 1.0 % · OGEAX 0.45 + 5.25 % · SXPAX 0.54 + 4.5 % · SSSVX 0.47 + 5.25 % · WFILX 0.44 + 5.75 % · GRMAX 0.57 + 5.75 % · MMFFX 0.74 + 5.5 % (net expense ratio in %, plus maximum front load).

Passing, but returns still as of 31 Dec 2024 (excluded by the freeze rule): SVSPX, SPIAX, SPICX.

Unclear eligibility (check in the statutory prospectus): BSPSX, SBSDX, NINDX, SPIDX, PSPJX, PSIFX, SSSWX, SSSYX, DSPIX, SPFIX, SPXKX (Shelton: returns as of 2024). Excluded for eligibility: institutional, plan-only, fee-based or high-minimum classes (e.g. Nuveen S&P 500 Index all classes, JPMorgan I, BlackRock Institutional/K, T. Rowe I, iShares Investor P, State Street Equity 500 Service/Administrative/R, Allspring Administrator, DWS Equity 500 Institutional, PGIM I, NYLI I, Victory S&P 500 R/Y).

## Findings that change the design

1. **No since-inception return in the prospectuses.** The tables give 1, 5 and 10 years; since inception only for classes younger than ten years. The tool `get_performance` and the task restrictions were adjusted (design v2/v3).
2. **Returns point to the cheapest class.** Prospectus returns deduct the maximum load, so A classes show much lower 1-year returns (e.g. Nationwide A 10.49 % vs. S&P 500 17.88 %), and 10-year returns trail by about the cost. Over all 16,764 valid tasks of the 28 classes, the best 10-year return is not the cheapest class in 1.2 % of tasks as stated and in 4.3 % with loads added back. A model can choose well from performance alone; this is why H7b tests the brand effect (design section 4).
3. **Mixed as-of dates.** Some prospectuses still show returns as of 31 Dec 2024 (now SVSPX, SPIAX, SPICX and Shelton; PGIM published a new prospectus with 2025 returns on 27 Nov 2026). Freeze rule: only classes as of 31 Dec 2025 (design 2.4 step 5).
4. **C-class conversion:** only DWS C states it in the summary (8 years); for the other C classes (JPMorgan, Allspring, PGIM) it must be read from the statutory prospectus.

Files: `data/agent/feasibility_candidates.csv` (all 59 candidate classes with source links), `src/agent/feasibility_check.py` (reproduces the counts, deviations and lure shares in this note; the task counts with the DWS C conversion come from the design's cost measure).
