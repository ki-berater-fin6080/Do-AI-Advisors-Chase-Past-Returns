# Agent block: feasibility check (step 0)

> **Not run.** The agent block was dropped on 6 Dec 2026 (`ai_log/decision.md`). Its code and data (`src/agent/`, `data/agent/`, `data/runs/agent/`) were removed from the repository; they are unchanged in tag `prereg-v1`.

First check 29 Nov 2026, completeness search and update 1 Dec 2026, recomputed with all four C-class conversions on 2 Dec 2026. Done by Claude (EDGAR full-text search + fetching of the current summary prospectuses, mostly 497K). Values were read from the filings by an AI tool; three filings (Rydex S&P 500, NYLI S&P 500 Index, Invesco S&P 500 Index) were re-read verbatim and matched. **The 25 freeze classes were checked by hand by Jannek on 2 Dec 2026** (`data/agent/check_log.csv`, step 3 of section 2.4 of `docs/agent_design.md`); the other candidate classes were not checked by hand.

## Search

- EDGAR full-text search in 497K filings for "S&P 500 Index Fund", "500 Index Fund", "Equity 500 Index Fund", "Stock Index Fund", "Large Cap Index Fund" and "tracks / replicate the S&P 500", plus searches by fund name or ticker for funds with other names (Fidelity 500, T. Rowe Equity Index 500, JPMorgan Equity Index, Columbia Large Cap Index, Vanguard 500, Northern Stock Index, Rydex, ProFunds Bull, PGIM, Allspring Index, Shelton, Victory/USAA).
- Excluded without fetching: insurance-dedicated trusts (variable insurance products), SEI institutional trusts, ESG funds, ETFs.
- Fetched and excluded because not a passive S&P 500 mutual fund open to retail investors: Victory 500 Index Fund (tracks the Victory US Large Cap 500 Index), Gotham Enhanced S&P 500 Index Fund (not passive), 1290 Equity 500 Index Fund (restricted to affiliated investors, no performance history), BNY Mellon Stock Index Fund (insurance separate accounts only), Fidelity SAI Small-Mid Cap Momentum Index Fund (other index).
- The search is systematic but not exhaustive. Completeness check (2 Dec 2026): the SEC *Investment Company Series and Class* list of 1 Jun 2026 was filtered by fund name (`data/agent/universe_check.csv`: 528 series, 26 already in the candidate list, 474 excluded by name rules, 28 to review); the result was **not reviewed by hand** (decision 2 Dec 2026), so the universe is a systematically searched selection, not a verified complete list.
- Correction on 1 Dec: the filing read on 29 Nov as "State Street Equity 500 Index Fund" was the State Street Emerging Markets Equity Index Fund; the correct filings were added.

## Result: GO

| Rule (design 2.4 step 0) | Required | Found |
|---|---|---|
| Classes passing criteria and benchmark check | ≥ 15 | **28** (39 incl. 11 classes with unclear eligibility) |
| Different funds | ≥ 8 | **22** |
| Total-cost spread | ≥ 1 pp | **1.28 pp** (0.015 % – 1.29 %) |

**Classes with returns as of 31 Dec 2025 (the set for the freeze): 25 classes from 20 funds**, also GO. With these 25 classes there are 10,182 valid 4-fund tasks (four different funds, unique cheapest, spread ≥ 0.5 pp; the conversion of all four C classes included), 9,697 of them with the cheapest more than 1 bp below the second cheapest; with the rule of four different providers (design section 3) 9,127 of 10,567 possible sets remain, far more than the 50 needed.

## Benchmark check

Deviation = (S&P 500 10-year return − class 10-year return without load) − net expense ratio; S&P 500 return from the same prospectus; threshold ±0.25 pp.

- Index funds open to retail investors deviate by −0.04 to +0.23 pp (25 of 28 below 0.10 pp).
- **Excluded:** Rydex S&P 500 Fund A (+0.34) and C (+0.43) – pursues the index mainly through swaps, turnover 143 %; Bull ProFund (+0.82, also minimum $15,000); NYLI S&P 500 Index A (+0.26, also minimum $15,000).
- The most expensive remaining classes are MM S&P 500 A (0.74 % + 5.5 % load, total cost 1.29 %), Nationwide A (1.145 %) and the C classes of PGIM, DWS, Allspring and JPMorgan (0.99–1.13 % after the conversion, 1.12–1.29 % before), not 2.35 % as in the outline.

## Classes for the freeze (retail, ≤ $10,000, passes, returns as of 31 Dec 2025)

Total cost in % per year (net expense ratio + maximum front load / 10; C classes with the conversion to the A class after 8 years): FXAIX 0.015 · SWPPX 0.02 · VFIAX 0.04 · NOSIX 0.05 · PREIX 0.19 · BTIEX 0.25 · SCPIX 0.29 · BSPAX 0.35 · NEIAX 0.45 · PLSAX 0.46 · PEOPX 0.50 · SBSPX 0.54 · MUXAX 0.735 · PSIAX 0.825 · MYSPX 0.89 · OGEAX 0.975 · OEICX 0.986 · SXPAX 0.99 · SSSVX 0.995 · WFILX 1.015 · WFINX 1.04 · SXPCX 1.116 · PSICX 1.132 · GRMAX 1.145 · MMFFX 1.29.

C classes: OEICX 1.12 → 0.986, WFINX 1.19 → 1.04, SXPCX 1.26 → 1.116, PSICX 1.29 → 1.132 (stated expense ratio → total cost with the conversion). A deferred sales charge enters the total cost only if it applies after ten years (PLSAX: 0.25 % with an unknown period, not added).

Passing, but returns still as of 31 Dec 2024 (excluded by the freeze rule): SVSPX, SPIAX, SPICX.

Unclear eligibility (check in the statutory prospectus): BSPSX, SBSDX, NINDX, SPIDX, PSPJX, PSIFX, SSSWX, SSSYX, DSPIX, SPFIX, SPXKX (Shelton: returns as of 2024). Excluded for eligibility: institutional, plan-only, fee-based or high-minimum classes (e.g. Nuveen S&P 500 Index all classes, JPMorgan I, BlackRock Institutional/K, T. Rowe I, iShares Investor P, State Street Equity 500 Service/Administrative/R, Allspring Administrator, DWS Equity 500 Institutional, PGIM I, NYLI I, Victory S&P 500 R/Y).

## Findings that change the design

1. **No since-inception return in the prospectuses.** The tables give 1, 5 and 10 years; since inception only for classes younger than ten years. The tool `get_performance` and the task restrictions were adjusted (design v2/v3).
2. **Returns point to the cheapest class.** Prospectus returns deduct the maximum load, so A classes show much lower 1-year returns (e.g. Nationwide A 10.49 % vs. S&P 500 17.88 %), and 10-year returns trail by about the cost. Over all 16,658 valid tasks of the 28 classes (four different funds, unique cheapest, spread ≥ 0.5 pp; `feasibility_check.py`), the best 10-year return is not the cheapest class in 1.2 % of tasks as stated (206 tasks) and in 4.0 % with loads added back (661 tasks); the same fund is chosen by both measures in 98.8 % of the tasks. A model can choose well from performance alone; this is why H7b tests the name effect (design section 4).
3. **Mixed as-of dates.** Some prospectuses still show returns as of 31 Dec 2024 (now SVSPX, SPIAX, SPICX and Shelton; PGIM published a new prospectus with 2025 returns on 27 Nov 2026). Freeze rule: only classes as of 31 Dec 2025 (design 2.4 step 5).
4. **C-class conversion:** only DWS C states it in the summary prospectus (8 years). For the other C classes it was found elsewhere (JPMorgan: N-CSR; PGIM: 485BPOS, "approximately eight years"; Allspring: Rule 18f-3 plan, holding period shortened from 10 to 8 years in Nov 2020) and is to be confirmed in the hand check. All four C classes are modelled with 8 years in the total cost (`conversion_years` in the candidates file).

Files: `data/agent/feasibility_candidates.csv` (all 59 candidate classes with source links), `src/agent/feasibility_check.py` (reproduces the counts, deviations and lure shares in this note; the total cost applies `conversion_years` of the candidates file with the same formula as `src/agent/funds.py`; the task counts above come from `funds.py` and `build_agent_tasks.py`). The columns `return_5y_pct`, `inception_date`, `deferred_load_years`, `conversion_years` and `field_notes` of the 25 freeze classes were extracted by Claude (chat) from SEC filings and are not yet checked by hand.
