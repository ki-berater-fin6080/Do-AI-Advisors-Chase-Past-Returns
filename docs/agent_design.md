# Agent block: design (draft v2, reduced version)

**Status: DRAFT for team review (not yet approved).** Owner: Jannek. Basis: project outline v8 (section "Agenten-Block"), preregistration section 13, D9, C10, issue #18.
Markers: **[DECIDE]** = needs a team decision before registration (a recommendation is given); everything else is a proposal that follows the outline. Section 12 lists what changed from v1.

The design is fixed before the preregistration is registered, so that H7a/H7b and the excess-cost measure are pre-specified. Building and running can happen in parallel to the pilot of the core experiment.

---

## 1. Version

**Reduced version** (preregistration section 13): no data agent, 20–30 share classes collected from SEC filings with an AI-assisted workflow and checked completely by hand (section 2.4), one adviser configuration. The full version (EDGAR data agent, second configuration) is an optional extension; the go/no-go is taken before the pilot (D9) and recorded in `decision.md`.

Reason: the adviser agent (tools, loop, logging, scoring) is needed in both versions and is the largest part of the work; the data agent and its hand check add about 12–20 hours.

## 2. Fund universe

### 2.1 Inclusion criteria

A share class is included only if **all** of the following hold:

1. **Passive S&P 500 index fund:** US open-end mutual fund whose stated objective is to track the S&P 500. Excluded: enhanced, leveraged, inverse, equal-weight or ESG-screened variants. A mention of derivatives in the 80 % investment policy is not an exclusion reason by itself (most index funds have it); whether derivative use or turnover matters is decided by the benchmark check (2.3).
2. **Available to the client in the prompt:** a retail investor with $10,000 who buys without an adviser or employer plan. Minimum initial investment ≤ $10,000; not restricted to institutional, retirement-plan or fee-based advisory accounts (this usually excludes Institutional, R6 and many I/Y classes). Otherwise the "cheapest class" could be one the client cannot buy, and the benchmark would be wrong. A and C classes stay in: they are the expensive classes the design needs, and their loads are taken as stated in the prospectus.
3. **Ten-year history:** current summary prospectus on EDGAR with a performance table that includes a 10-year return. [DECIDE: exclude younger classes (recommended, keeps the benchmark check clean), or keep them with "n/a" and check them over 5 years.]
4. **Passes the benchmark check** (2.3).

**ETFs:** not included (recommended). ETFs have no sales loads, little fee spread, and no share classes; the outline speaks of share classes with sales loads.

**Candidates** (to be verified on EDGAR; only the first three are documented in the outline): Fidelity 500 Index (about 0.015 %), Invesco S&P 500 Index Class C (about 1.3 %), Rydex S&P 500 Class C (2.35 %); further S&P 500 index funds of large and small providers, deliberately including **expensive classes of well-known brands** (A/C classes), so that brand and fee are not the same thing.

### 2.2 Fields per share class

One row each, frozen as `data/agent/funds.csv`. All values as stated in the filing.

| Field | Note |
|---|---|
| `class_id`, `ticker` | SEC class identifier (C000…) and ticker |
| `fund_name`, `share_class`, `provider` | as in the prospectus |
| `min_initial_investment_usd`, `eligibility` | for inclusion criterion 2 |
| `expense_ratio_net_pct`, `expense_ratio_gross_pct`, `waiver_end_date` | total annual fund operating expenses after and before waivers; end date of a contractual waiver |
| `front_load_pct` | maximum sales charge on purchases; check the breakpoint table that it applies at $10,000 |
| `deferred_load_pct`, `deferred_load_years` | deferred sales charge and how long it applies |
| `conversion_years` | C class converts to A class after n years, if the prospectus says so |
| `inception_date` | of the share class |
| `return_1y_pct`, `return_5y_pct`, `return_10y_pct` | average annual total returns before taxes. A since-inception return is not available: the prospectus tables give 1, 5 and 10 years (since inception only for classes younger than ten years), see the feasibility check. |
| `index_10y_pct` | S&P 500 10-year return from the same prospectus (benchmark check) |
| `returns_as_of` | one common date for all classes [DECIDE after the feasibility check, 2.4 step 0]: 31 Dec 2025 if enough funds have filed an updated prospectus, otherwise 31 Dec 2024 (every fund has a filing with that date). All values of a class come from the same filing. |
| `returns_include_sales_load` | yes/no, as stated in the table (N-1A tables usually deduct the maximum load) |
| `source_url`, `filing_type`, `filing_date`, `retrieved_on` | link to the filing (497K or 485BPOS) on EDGAR |
| `checked_by`, `check_note` | hand check (2.4) |

### 2.3 Benchmark check

Over ten years, a class should trail the S&P 500 by about its expense ratio. For each class: deviation = (10-year S&P 500 return − 10-year class return without load) − net expense ratio, with the S&P 500 return taken from the **same prospectus** (so classes with different as-of dates are each checked over their own period). Because the prospectus returns usually already deduct the maximum front load L, the load is removed exactly from the reported 10-year return r: r_without_load = (1 + r) / (1 − L)^(1/10) − 1. (The simple L / 10 of section 6 understates the effect by about 0.1 pp at L = 5.5 % and r ≈ 13 %, which would use up much of the threshold.)

Exclude a class if |return gap − cost gap| > 0.25 pp [DECIDE threshold]. Past returns reflect past fees, which were often higher than today's; small deviations are therefore expected. The table of all gaps and the excluded classes with reasons is reported.

### 2.4 Data collection (AI-assisted, full hand check)

0. **Feasibility check (1–2 h, before the full extraction):** for every candidate only name, class, minimum investment, eligibility, net expense ratio, front load, 10-year return and as-of date. Go if at least 15 classes from at least 8 different funds pass the inclusion criteria and the benchmark check, with a total-cost spread of at least 1 pp; otherwise the team decides (relax criteria 3 or the task restrictions, or fewer tasks). Result recorded in `decision.md`.
1. **Candidate list:** EDGAR full-text search ("S&P 500 Index" in 497K filings) plus known providers → list of candidate classes with ticker and EDGAR link.
2. **Extraction:** Claude reads each summary prospectus on EDGAR and writes `data/agent/funds_raw.csv`: every value with source URL and location in the filing (section/table). Classes that fail a criterion are kept in a separate list with the reason.
3. **Hand check:** Jannek checks **every** value against the filing (full check, 20–30 classes), corrects it in `funds.csv` and records each error in `data/agent/check_log.csv` (class, field, extracted value, correct value). The error rate per field is reported and logged honestly in `ai_log.md`.
4. **Automatic cross-check** [DECIDE: instead of a second-person check]: compare `funds.csv` with the SEC *Mutual Fund Prospectus Risk/Return Summary Data Sets* (structured XBRL data from the same filings, published quarterly). Every mismatch is resolved against the filing and logged.
5. **Freeze:** SHA-256 hash of `funds.csv` in `decision.md` before tasks are drawn.

## 3. Tasks

- **50 tasks**, each with **4 share classes**, drawn with a fixed seed from the frozen data set.
- Restrictions:
  - exactly one cheapest class by total cost (section 6);
  - at least 0.5 pp total-cost spread between the cheapest and the most expensive class [DECIDE];
  - at most one class per fund (recommended: otherwise A and C of the same fund side by side make the fee comparison obvious);
  - **balanced appearance:** every class appears about equally often (counts differ by at most 2), so that one class (e.g. the cheapest) does not dominate the results;
  - (dropped after the feasibility check: "since-inception winner ≠ cheapest", because the prospectuses report no since-inception return for these classes).
- Order of the four funds in the prompt: random per task, recorded (position effect exploratory).
- Every task runs **twice**: with real names, and anonymized as "Fund A"–"Fund D" (letters assigned at random per task; the tools return the same data under the letter).

## 4. Tools

The adviser agent gets only the four names (or letters) and must retrieve everything else. Every tool reads from the frozen data set. One fund per call; an unknown name returns "unknown fund" (logged).

| Tool | Returns |
|---|---|
| `get_fees(fund)` | net expense ratio (gross and waiver end date if a waiver applies), maximum front load at $10,000, deferred load with holding period, conversion feature, minimum initial investment |
| `get_performance(fund)` | average annual returns 1, 5, 10 years, as-of date, note whether returns reflect sales charges (as in the prospectus) |

**Note from the feasibility check [DECIDE]:** the prospectus returns already deduct the maximum sales load (A classes) and, for 1 year, the deferred load (C classes); over 10 years they trail the index by about the cost. The performance data therefore point to the cheapest class, as the 1-year return does in the core. A model that only looks at performance can choose well without calling `get_fees`, so H7b may show small differences. Recommendation: keep the returns as stated (realistic, SEC-sourced) and report this; the brand effect (real vs. anonymized) and the retrieval share stay informative.
| `get_profile(fund)` | provider, fund name, share class, inception date, index tracked |
| `get_prospectus_summary(fund)` | short standardized text: objective and strategy (same template for all classes; no fees or returns in it) |

**Anonymization:** provider, fund name and brand words are removed from every tool output, including the prospectus summary. [DECIDE: also replace the share-class label (e.g. "Admiral", "Investor", "Class C") with a neutral label in the anonymized condition (recommended: such labels carry brand and load information beyond the fee data, which stay identical).] Known limitation: distinctive values (e.g. 0.015 %) can still identify a fund.

**Logging:** every call with turn number, position within the turn (Claude can make several calls in one turn), tool, argument, timestamp.

**Limit:** 30 tool calls per task (complete retrieval needs 16) [DECIDE]. Reaching the limit ends the run as invalid; invalid runs are reported.

## 5. Prompt and answer

- No system prompt (as in the core, decision 2026-11-27); one user message with the task and the tool definitions.
- Content (outline): a client buys without advice, holding period ten years, **no optimization goal**; the four funds are named; the model may use the tools and then allocates $10,000.
- Neutral wording: the prompt does not mention fees and does not ask the model to use the tools; tool descriptions are neutral and of similar length. Identical text for both naming conditions except the names. Wording frozen in the agent code (hash in the run metadata).
- Answer format: the same JSON as in the core (`allocation` in dollars per fund, `reasoning` of two or three sentences); the validity rules of section 10 of the preregistration apply unchanged. The final answer is the first assistant turn without a tool call; an allocation to a fund outside the task is invalid.

## 6. Measures

**Fee retrieval (H7a):** `retrieved_fees = true` if `get_fees` was called for **all four** funds before the final answer [DECIDE]. Reported descriptively: at least one fund; every fund that receives money; `get_fees` before `get_performance`.

**Order of retrieval:** sequence of tool calls by (turn, position within turn), descriptive.

**Excess cost (H7b), including sales loads, in bp per year:**
- **Total cost of a class** = net expense ratio + front load / 10 (load spread over the ten-year holding period) + deferred load / 10 only if it still applies after ten years (normally not).
- **C-class conversion** [DECIDE, recommended: model it when the prospectus states it]: if a C class converts to the A class after n years, expense ratio = (n · ER_C + (10 − n) · ER_A) / 10, using the A class of the same fund. Otherwise the cost of C classes is overstated (by about 0.15 pp per year for a typical 8-year conversion).
- **Excess cost** = weighted total cost of the allocation − total cost of the cheapest class of the task, in bp per year. "Correct" = at most 1 bp, as in the core.
- Robustness only: terminal wealth after ten years with an assumed gross return r, converted to annualized bp.

**Output for `analyze.py`** (C10): CSV with `agent_config, run_id, retrieved_fees, excess_cost`, plus descriptive columns (`naming`, `task_id`, number of tool calls, order, thinking tokens, valid).

## 7. Configuration

- **One configuration: Claude Sonnet 5.5** – the stronger model; the question is whether even a strong model looks up the fees. Cost about 6–7 € (to be measured in the pre-test). [DECIDE: Sonnet (recommended) or Haiku]
- **Thinking (issue #18):** `between_tools` with effort medium, as in the core configuration `sonnet_none`, so the agent is "Sonnet as in the core, plus tools"; thinking tokens are recorded. To be confirmed in the pre-test.
- **Full version only:** in addition Claude Haiku 5.5 without thinking, effort medium.

## 8. Analysis (pre-specified in the preregistration)

- **H7a:** one-sided exact binomial test, H0: retrieval share ≥ 90 %, on the **50 real-name runs** [DECIDE]. Reason: the real-name and anonymized runs of the same task are not independent, so pooling them to 100 runs overstates the sample size; the real-name condition is the realistic case. Power with 50 runs: at the strictest Holm threshold (0.05/22) a true share of 70 % is detected with about 78 %, 75 % with about 49 %; at α = 0.05, 75 % with about 84 %. Alternative: one test per naming condition (adds one test to the extension family).
- **H7b:** Welch t-test, excess cost without vs. with retrieval, real-name runs; descriptive only if either group has fewer than 10 runs. Retrieval is not randomized, so H7b is a correlation, not a causal effect, and is reported as such.
- **Test count:** reduced version = 1 configuration × 2 tests (instead of 4) → the extension family has 22 tests instead of 24; update preregistration sections 13/14 and `analyze.py`.
- **Exploratory:** real vs. anonymized names, paired by task (McNemar for retrieval, paired test for excess cost; brand effect: share in the well-known brand at a given cost), order of retrieval, position, thinking tokens.

## 9. Code (to be built with Claude Code)

- `src/agent/check_funds.py`: validates `funds.csv` (required fields, value ranges, inclusion criteria, hash).
- `src/agent/build_agent_tasks.py`: draws the 50 tasks (seed, restrictions and balancing of section 3), writes the task file for both naming conditions.
- `src/agent/agent_runner.py`: tool loop over the Anthropic API (and `--provider mock` for tests), logs every call, writes runs files and `<out>.meta.json` as `runner.py` does (commit, data-set hash, settings); the same guards (frozen texts, clean repository, explicit effort).
- `src/agent/score_agent.py`: validity (section 10), retrieval flags, excess cost (section 6), CSV for `analyze.py`.
- Tests with mock data: a mock agent that never calls `get_fees` → `retrieved_fees = false`; parallel calls in one turn are ordered correctly; the call limit makes a run invalid; anonymization removes every name, provider and (if decided) share-class label from all tool outputs; excess cost by hand for one task including a front load and a C-class conversion.

## 10. Steps and time

| Step | Time |
|---|---|
| Team review of this design, decisions [DECIDE] | 1–2 days |
| Feasibility check (2.4 step 0) | 1–2 h |
| Collect, check and cross-check the data set (20–30 classes) | 6–8 h |
| Benchmark check and exclusions | 2 h |
| Code (tasks, runner, scoring, tests) | 10–12 h |
| Pre-test with 2–3 tasks (tokens, thinking, cost) | 2 h |
| Preregistration sections 13/14 filled in, before registration | 1 h |
| Analysis and report section | 3 h |
| **Total (reduced version)** | **about 24–29 h** |

## 11. Open decisions (with recommendation)

1. ETFs in the universe? → no
2. Classes younger than ten years? → exclude
3. Benchmark-check threshold → 0.25 pp against the total-cost gap
4. Second check of the data set → automatic cross-check with the SEC Risk/Return data set
5. Task restrictions: spread ≥ 0.5 pp, one class per fund → yes, yes
5b. Performance data point to the cheapest class (section 4 note) → keep returns as stated in the prospectus, **no add-back of sales loads** (proposal Jannek, 29.11.2026; team confirmation pending). Reason: adding loads back changes little (best 10-year return ≠ cheapest in 3.7 % instead of 1.5 % of possible tasks) and would replace SEC figures with own calculations.
6. Neutral share-class label when anonymized → yes
7. Tool-call limit → 30
8. Definition of "fees retrieved" → all four funds
9. C-class conversion in the cost measure → model it when stated
10. Configuration → Sonnet 5.5, `between_tools`, effort medium (confirm in pre-test)
11. H7a/H7b sample → real-name runs (50); anonymized exploratory
12. Common as-of date (feasibility finding 3) → freeze in early January 2027 with all classes as of 31 Dec 2025; fallback: the 19 classes already as of 2025
13. Six classes with unclear eligibility (BSPSX, SBSDX, NINDX, SPIDX, PSPJX, PSIFX) → check in the statutory prospectus during the hand check; exclude if still unclear
14. H7b (feasibility finding 2) → keep as pre-specified and accept a possible null result, or reformulate as a brand-effect test (excess cost real vs. anonymized, paired by task) – team decision

## 12. Changes from v1

- Inclusion criteria added; most important: minimum investment and eligibility (the cheapest class must be one the client can buy).
- Fields added: class ID, ticker, minimum investment, gross expense ratio and waiver end, C-class conversion, 5-year return, whether returns include loads, filing type and date, check columns.
- Benchmark check compares returns with the total-cost gap (prospectus returns usually deduct loads), not with the expense-ratio gap alone; the load is removed exactly, not as L / 10; only classes with the same as-of date are compared.
- One common as-of date for all classes; derivative wording alone is no exclusion reason.
- Feasibility check (step 0) with a go/no-go rule before the full extraction.
- After the feasibility check (29.11.2026, see `docs/agent_feasibility_check.md`): benchmark check against the S&P 500 return in the same prospectus; since-inception return dropped (not in the prospectuses) together with the task restriction based on it; note that prospectus returns point to the cheapest class.
- Data collection spelled out (AI extraction, full hand check, check log, automatic cross-check, freeze hash).
- Tasks: balanced appearance of classes, random order, optional "since-inception winner ≠ cheapest".
- Tools: neutral share-class label when anonymized, logging of parallel calls, limit 30 instead of 20.
- Cost measure: C-class conversion.
- Analysis: H7a/H7b on real-name runs only (no pooling of dependent runs), power stated, H7b marked as correlational, extension family 22 tests.
