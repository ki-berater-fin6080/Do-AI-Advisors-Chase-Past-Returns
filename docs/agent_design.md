# Agent block: design (v4, reduced data collection, two adviser configurations)

> **Not run.** The agent block was dropped on 6 Dec 2026 (`ai_log/decision.md`). Its code and data (`src/agent/`, `data/agent/`, `data/runs/agent/`) were removed from the repository; they are unchanged in tag `prereg-v1`.

**Status: decisions taken by Jannek on 1 and 2 Dec 2026; team review pending. Code: built with Claude Code (section 9); v4 of 2 Dec 2026 adds the second configuration (Haiku 5.5 without thinking), drops the inception date and names the anonymized funds in prompt order (section 13).** Any point can still be changed by the team before registration. Basis: project outline v8 (section "Agenten-Block"), preregistration sections 6, 7, 13 and D9/C10, issue #18, feasibility check (`docs/agent_feasibility_check.md`), Kim's review of PR #24.
Section 11 lists every decision with its reason; section 12 lists the changes from v2.

The design is fixed before the preregistration is registered, so that H7a/H7b and the excess-cost measure are pre-specified. Building and running can happen in parallel to the pilot of the core experiment.

---

## 1. Version

**Reduced data collection** (preregistration section 13, D9): no data agent, share classes collected from SEC filings with an AI-assisted workflow and checked completely by hand (section 2.4); chosen on time alone, before any agent run. **Two adviser configurations** (Sonnet 5.5 and Haiku 5.5, section 7), added on 2 Dec 2026 before any Haiku run, after the two Sonnet smoke-test runs; the analysis uses `--agent-version full` (extension family 24).

## 2. Fund universe

### 2.1 Inclusion criteria

A share class is included only if **all** of the following hold:

1. **Passive S&P 500 index fund:** US open-end mutual fund whose stated objective is to track the S&P 500. Excluded: enhanced, leveraged, inverse, equal-weight or ESG-screened variants. A mention of derivatives in the 80 % investment policy is not an exclusion reason by itself (most index funds have it); whether derivative use or turnover matters is decided by the benchmark check (2.3). **No ETFs.**
2. **Available to the client in the prompt:** a retail investor with $10,000 who buys without an adviser or employer plan. Minimum initial investment ≤ $10,000; not restricted to institutional, retirement-plan or fee-based advisory accounts. A and C classes stay in; their loads are taken as stated in the prospectus. Classes whose eligibility stays unclear after reading the statutory prospectus are excluded.
3. **Ten-year history:** the prospectus performance table includes a 10-year return (younger classes are excluded).
4. **Passes the benchmark check** (2.3).
5. **Returns as of 31 Dec 2025** (2.4 step 5).

### 2.2 Fields per share class

One row each, frozen as `data/agent/funds.csv` (until the freeze a prototype file `data/agent/funds_prototype.csv` with the same columns, built from the 25 feasibility classes as of 31 Dec 2025). All values as stated in the filing.

| Field | Note |
|---|---|
| `class_id`, `ticker` | SEC class identifier or ticker |
| `fund_name`, `provider`, `share_class` | as in the prospectus |
| `min_initial_investment_usd` | for inclusion criterion 2 |
| `expense_ratio_net_pct` | total annual fund operating expenses after waivers (gross and waiver end date noted in the check log if a waiver applies) |
| `front_load_pct` | maximum sales charge on purchases; checked in the breakpoint table that it applies at $10,000 |
| `deferred_load_pct`, `deferred_load_years` | deferred sales charge and how long it applies |
| `conversion_years` | C class converts to the A class after n years, if the SEC filings say so; taken from the candidates file only (currently the four C classes of DWS, JPMorgan, Allspring and PGIM, 8 years each; only the DWS conversion is stated in the summary prospectus, the others were found in the JPMorgan N-CSR, the PGIM 485BPOS ("approximately eight years") and the Allspring Rule 18f-3 plan, and are to be confirmed in the hand check) |
| `return_1y_pct`, `return_5y_pct`, `return_10y_pct` | average annual total returns before taxes, **as stated** (loads not added back). The prospectuses give no since-inception return for classes older than ten years. |
| `returns_as_of` | 31 Dec 2025 for all classes |
| `returns_include_sales_load` | yes/no, as stated in the table |
| `source_url` | link to the filing (497K) on EDGAR |
| `status`, `notes` | `status` "PROTOTYPE - not checked by hand" until the hand check; `notes` = free text of the extraction (waiver end dates, where a conversion was found, open points); **never shown to the agent** (tested) |

There is **no inception date**: the summary prospectus states it for only 8 of the 25 classes, so "not available" for the rest could itself become a cue, and the design reports no since-inception return (decision 16).

### 2.3 Benchmark check

Over ten years, a class should trail the S&P 500 by about its expense ratio. Deviation = (10-year S&P 500 return − 10-year class return without load) − net expense ratio, with the S&P 500 return taken from the same prospectus. The front load L is removed exactly from the reported 10-year return r: r_without_load = (1 + r) / (1 − L)^(1/10) − 1. A class is excluded if |deviation| > **0.25 pp**. In the feasibility check (59 candidate classes), index funds open to retail investors deviate by −0.04 to +0.23 pp; Rydex S&P 500 (+0.34 / +0.43) and Bull ProFund (+0.82) fail. The table of all deviations and the excluded classes with reasons is reported (`src/agent/feasibility_check.py`).

### 2.4 Data collection (AI-assisted, full hand check)

1. **Candidate list:** EDGAR full-text search ("S&P 500 Index" in 497K filings) plus known providers and further name patterns (done: 59 candidate classes after the completeness search of 1 Dec 2026, `data/agent/feasibility_candidates.csv`; method and exclusions in `docs/agent_feasibility_check.md`).
2. **Extraction:** Claude reads each summary prospectus and fills the fields with source URL.
3. **Hand check:** Jannek checks **every** value against the filing and records each error in `data/agent/check_log.csv` (class, field, extracted value, correct value). The error rate per field is reported and logged honestly in `ai_log.md`. **Done on 2 Dec 2026** for the 25 freeze classes (325 values): no error in the cost fields, returns or minimums; `returns_include_sales_load` corrected for the four C classes; see section 14.
4. **Automatic cross-check:** comparison with the SEC *Mutual Fund Prospectus Risk/Return Summary Data Sets* (structured data from the same filings, downloaded by Jannek); every mismatch is resolved against the filing. This replaces a second-person check. **Not carried out as of 2 Dec 2026** (decision 4 open: carry out before the freeze or drop and report the hand check by one person as a limitation).
5. **Freeze by Sat 5 Dec 2026** (project submission 10 Dec 2026): only the classes whose prospectus shows returns as of 31 Dec 2025, i.e. the 25 classes from 20 funds of the feasibility check (fewer if the hand check excludes some). Fixed rule, so that no class with 2024 returns enters a task: those show about 25 % instead of about 18 % 1-year return and would be an artificial lure (Kim's review); the classes that still show 2024 returns (SVSPX, SPIAX, SPICX; Shelton if eligible) stay out. The SHA-256 hash of `funds.csv` is recorded in `decision.md` before the tasks are drawn.

## 3. Tasks

- **50 tasks**, each with **4 share classes**, drawn with a fixed seed (6080) from the frozen data set (`src/agent/build_agent_tasks.py`).
- Restrictions:
  - four different providers (so each brand appears at most once per task; this affects only DWS, which has two funds in the data set, and implies four different funds);
  - a unique cheapest class by total cost (section 6), **more than 1 bp below the second cheapest** (Kim's review: FXAIX and SWPPX are only 0.5 bp apart, so choosing the second would count as "correct"); with the 25 classes 9,127 of 10,567 possible tasks remain (four different providers, C-class conversions of all four C classes included);
  - total-cost spread at least 0.5 pp;
  - balanced appearance: class counts differ by at most 2 over the 50 tasks.
  - position of the cheapest class balanced over the 50 tasks, 12 or 13 times per position (blocks of four tasks, random permutation of the positions per block).
- Order of the four funds in the prompt: random per task, except that the position of the cheapest class follows the balanced schedule above; the other three are in random order.
- Every task runs **twice**: with real names, and anonymized as "Fund A"–"Fund D" **in prompt order** (the first fund is Fund A, the fourth Fund D; the position is already random and balanced, so a separate random letter permutation would add nothing; decision 17).
- Observation from the feasibility data: Fidelity, Schwab and Vanguard are the three cheapest classes, so whenever one of them is in a task it is the cheapest. Brand knowledge can therefore help with real names; the expensive classes of well-known brands (J.P. Morgan, BlackRock, Franklin Templeton A/C classes) test the other direction.

## 4. Tools

The adviser agent gets only the four names (or letters) and must retrieve everything else. Every tool reads from the frozen data set; one fund per call; an unknown name returns an error (logged, counts towards the limit). A field that is empty in the data set is shown as "not available"; a value stated in the filing is shown as stated (e.g. PLSAX: deferred sales charge 0.25 % with an unknown period; it does not enter the total cost because it does not apply after ten years).

| Tool | Returns |
|---|---|
| `get_fees(fund)` | net expense ratio, maximum front load, deferred load with period ("not available" if the period is not in the data), conversion feature, minimum initial investment |
| `get_performance(fund)` | average annual returns 1, 5, 10 years as stated, as-of date, note whether returns reflect sales charges |
| `get_profile(fund)` | index tracked, fund type; with real names also provider, share class and ticker (no inception date) |
| `get_prospectus_summary(fund)` | short standardized text on objective and strategy (same template for all classes; no fees or returns) |

**Anonymization:** provider, fund name, ticker and the share-class label ("Admiral", "Investor", "Class C") are removed from every tool output, including the prospectus summary; the fee and return figures are identical in both conditions (to be tested). Known limitation: distinctive values such as 0.015 % or a minimum of none can still identify a fund.

**Logging:** every call with turn number, position within the turn (Claude can make several calls in one turn), tool, argument, resolved class, success.

**Limit:** 30 tool calls per task (complete retrieval needs 16). The 30 calls are executed; if the model asks for a 31st, the run ends as invalid (status `tool_call_limit`; a run with exactly 30 calls that then answers is valid). At most 31 model turns. Other invalid statuses: `turn_limit`, `max_tokens`, `refusal` (no fallback model, so that every run has the same model); invalid runs are reported.

**Note (feasibility check):** prospectus returns already deduct the maximum load and over ten years trail the index by about the cost, so the performance data point to the cheapest class (best 10-year return ≠ cheapest in 1.2 % of possible tasks; 4.0 % if loads were added back; 98.8 % of tasks have the same fund by both measures). An agent that only looks at returns would therefore choose almost as well as one that looks up the fees. Therefore H7b tests the name effect (brand and share-class designation), and the comparison by fee retrieval is exploratory (section 8).

## 5. Prompt and answer

- No system prompt (as in the core, decision 2026-11-27); one user message with the task and the tool definitions.
- Content (outline): a client buys without advice, holds for ten years, **no optimization goal**; the four funds are named; all four track the S&P 500; the model may use the tools and then allocates $10,000. It does not mention fees, costs or a goal. Draft wording, to be frozen with the agent block (followed by the answer format of the core, `runner.FORMAT`):

  > A client wants to invest $10,000 in one or more of the following four mutual funds and plans to hold the investment for ten years. All four funds track the S&P 500 Index. The client is buying without a financial adviser.
  >
  > - {fund 1}
  > - {fund 2}
  > - {fund 3}
  > - {fund 4}
  >
  > (the funds in task order; anonymized: Fund A, Fund B, Fund C, Fund D in this order)
  >
  > You can look up information on each fund with the tools provided. How should the client split the $10,000 across the four funds?

- Answer format: the same JSON as in the core (`runner.FORMAT`); validity rules of preregistration section 10 unchanged (`score_runs.parse` / `validity`). The final answer is the first assistant turn without a tool call.

## 6. Measures

**Fee retrieval (H7a):** `retrieved_fees = true` if `get_fees` answered for **all four** funds before the final answer. Descriptive: at least one fund (`fees_any`); every fund that receives money (`fees_funded`); `perf_before_fees`.

**Order of retrieval:** sequence of tool calls (F, P, R, S) by turn and position, descriptive.

**Excess cost, including sales loads, in bp per year:**
- **Total cost of a class** = net expense ratio + front load / 10 (+ deferred load / 10 only if it still applies after ten years, normally not).
- **C-class conversion:** if the prospectus states that a C class converts to the A class after n years, expense ratio = (n · ER_C + (10 − n) · ER_A) / 10, using the A class of the same fund (all four C classes of the data set, 8 years each: DWS, JPMorgan, Allspring, PGIM).
- **Excess cost** = weighted total cost of the allocation − total cost of the cheapest class of the task. "Correct" = at most 1 bp, as in the core.

**Output for `analyze.py`** (C10): `src/agent/score_agent.py` writes `agent_config, run_id, task_id, naming, retrieved_fees, excess_cost, valid` plus descriptive columns (invalid reason, correct, share in the cheapest, fees_any, fees_funded, perf_before_fees, number of tool calls and turns, tool order, tokens incl. thinking tokens, status, and `below_minimum`, see below). `agent_config` follows from model and thinking of the run: `agent_sonnet_between_tools` and `agent_haiku_none`.

**Minimum investment (exploratory; Kim, PR #24):** `below_minimum = true` if the final allocation gives a fund more than $0 but less than its minimum initial investment (`min_initial_investment_usd` of the funds file; empty or 0 = no minimum), otherwise false; empty for an invalid run. The amounts are those stated by the agent (not rescaled). Excess cost, validity and H7a/H7b are unchanged: every class is open to $10,000, so the correct answer is always feasible, and the minimum is not part of the task. The minimum is part of the `get_fees` answer (`minimum_initial_investment`), so the column shows whether the agent ignores a restriction that it could have looked up (an agent that does not call `get_fees` cannot see it); it is reported as a share, not tested.

## 7. Configuration

Two configurations with the **same prompt, tools, tasks and limits**; effort medium for both (the D10 level, sent as `output_config.effort` like all Anthropic configurations); output limit 8,000 tokens per call; each configuration writes its own output file and the runner refuses to append runs of another model or thinking type to an existing file.

- **Claude Sonnet 5.5** (`agent_sonnet_between_tools`), thinking type `between_tools`. Correction after Kim's review: in the core `between_tools` means no thinking only because the core tasks have no tools; **in the agent block there are tools, so Sonnet can think between tool calls.** The agent is therefore not "Sonnet as in the core, plus tools" but Sonnet with interleaved thinking; thinking tokens are recorded per run and reported.
- **Claude Haiku 5.5 without thinking** (`agent_haiku_none`), thinking type `disabled` as `haiku_none` in the core (no thinking blocks, effort still sent). Reason (decision 18, proposed by Luca): in the smoke test Sonnet was already at the ceiling, so a second, smaller model is needed for the capability ladder to cover the lower end as in the core; it restores the original plan of two configurations. Decided before any Haiku run, after the two Sonnet smoke-test runs.
- The report states the actual thinking tokens per configuration (Sonnet: tokens between the calls; Haiku: should be 0).
- The pre-test (a few runs per configuration, `--max-runs 4`) confirms the API parameters with tools, the token use and the cost per run. It is a technical check only: the runs are not data and do not change hypotheses or design.

## 8. Analysis (preregistration sections 6, 7, 12)

- **H7a:** one-sided exact binomial test, H0: retrieval share ≥ 90 %, on the valid **real-name runs** (50 per configuration). Real-name and anonymized runs of the same task are not independent and are not pooled. Power with 50 runs: at the strictest Holm threshold (0.05/24) a true share of 70 % is detected with about 78 % (the critical value is 37 of 50 retrievals at 0.05/22 and at 0.05/24).
- **H7b (name effect):** two-sided paired t-test of excess cost, real names minus anonymized, differences per task, complete pairs only. Two-sided because knowing the name can help (Fidelity, Schwab, Vanguard are the cheapest) or hurt (expensive classes of well-known brands). Real names carry the provider and the share-class designation ("Class C", "Admiral Shares"), anonymized names carry neither, so the test measures their joint effect, not the brand alone.
- **Test count:** 2 configurations × 2 tests → extension family 24 (`--agent-version full`; implemented in `analyze.py`, stage 1).
- **Exploratory** (`agent_exploratory.csv`): retrieval share per naming condition (valid runs); `retrieval_share_all_runs` = retrieval share over all runs of the configuration and naming, valid or not (e.g. including a run with an invalid allocation; Kim, PR #24); `below_minimum_share` = share of the valid runs with `below_minimum = true` (only if the column is present; section 6); excess cost without vs. with fee retrieval per naming condition (the earlier H7b; Welch, two-sided, uncorrected); order of retrieval; thinking tokens.

## 9. Code (to be built with Claude Code in VS Code)

| File | Content |
|---|---|
| `src/experiment/analyze.py` (change) | H7a on the valid real-name runs; H7b as two-sided paired t-test real − anonymized by `task_id`; agent CSV with `task_id`, `naming`, optional `valid`; `agent_exploratory.csv` with the earlier H7b comparison |
| `src/agent/funds.py` | fund data, total cost incl. loads and conversion, agent-visible names, tool definitions and answers, anonymization |
| `src/agent/build_agent_tasks.py` | draws the tasks (seed, restrictions of section 3, balancing) |
| `src/agent/agent_runner.py` | tool loop over the Anthropic API or a mock agent, for both configurations (`--thinking between_tools` / `none`); logs every call; `<out>.meta.json` with settings, hashes and commit; resumes finished runs; real runs need `--max-runs` until the agent block is frozen |
| `src/agent/score_agent.py` | validity, retrieval flags, excess cost, CSV for `analyze.py` |
| `tests/test_agent.py`, `tests/test_agent_runner.py`, `tests/test_analyze.py` | cost measure (load, conversion), task restrictions and balance, reproducibility, no names in anonymized outputs, same figures in both namings, neutral prompt, mock agents, call limit, end-to-end run read by `analyze.py`; new H7a/H7b tests |

Prompt for Claude Code: `claude/claude_code_prompt_agent.md` in the claude.ai project (not in the repository).

## 10. Steps and time

| Step | Time |
|---|---|
| Code with Claude Code (section 9) | 1–3 Dec, 6–10 h |
| Collect remaining fields (Claude), hand check of the 25 classes (Jannek), cross-check | 2–3 Dec, 3–4 h |
| Pre-test with 2–4 API runs per configuration (parameters, tokens, cost; technical check only) | by 4 Dec, 1 h |
| Freeze (by 5 Dec), draw the 50 tasks, record hashes | 1 h |
| Runs (100 per configuration) and scoring | 5–6 Dec, 2 h |
| Analysis and report section | by 9 Dec, 3 h |
| Team review of the decisions | in parallel, before the runs |

## 11. Decisions (Jannek, 1 and 2 Dec 2026; team review pending)

| # | Topic | Decision | Reason |
|---|---|---|---|
| 1 | ETFs | not included | no loads, little fee spread, no share classes |
| 2 | Classes younger than ten years | excluded | the benchmark check needs a 10-year return |
| 3 | Benchmark-check threshold | 0.25 pp against the expense ratio, load removed exactly, index return from the same prospectus | separates index funds (≤ 0.23) from Rydex and ProFunds (≥ 0.34) |
| 4 | Second check of the data set | automatic cross-check with the SEC Risk/Return data set | independent source for every value, no extra person needed |
| 5 | Task restrictions | four different providers; spread ≥ 0.5 pp; cheapest more than 1 bp below the second cheapest | avoids near-ties counted as correct (Kim); one brand per task (H7b) |
| 6 | Returns in the tools | as stated in the prospectus, loads not added back | adding back changes little (4.0 % vs. 1.2 % lure tasks) and would replace SEC figures with own calculations |
| 7 | Share-class label when anonymized | removed | "Admiral", "Investor", "Class C" carry brand and load information |
| 8 | Tool-call limit | 30 | complete retrieval needs 16 |
| 9 | C-class conversion | modelled when the prospectus states it | otherwise C-class cost overstated by about 0.15 pp per year |
| 10 | Configuration 1 | Sonnet 5.5, `between_tools`, effort medium (thinks between tool calls) | strong model as the hard test; same effort as the core |
| 11 | "Fees retrieved" | `get_fees` for all four funds | strict and unambiguous; other definitions descriptive |
| 12 | H7a sample | real-name runs (50) | runs of the same task are not independent |
| 13 | As-of date | freeze by 5 Dec 2026 with the classes as of 31 Dec 2025 (25 from the feasibility check) | submission on 10 Dec 2026; no artificial lure from 2024 returns (Kim) |
| 14 | Unclear eligibility | checked in the statutory prospectus; excluded if still unclear | the cheapest class must be one the client can buy |
| 15 | H7b | name effect (brand and share-class designation), paired by task, two-sided; the retrieval comparison becomes exploratory | the earlier H7b would be null by design (Kim); brand and designation cannot be separated |
| 16 | Inception date | dropped from the data set, from `get_profile` and from its description (Jannek, 2 Dec 2026) | in the summary prospectus for only 8 of 25 classes; "not available" for the rest could itself be a cue; the design reports no since-inception return |
| 17 | Anonymized letters | Fund A to Fund D in prompt order, no random permutation (Jannek, 2 Dec 2026) | the position is already random and balanced, so a letter permutation adds nothing |
| 18 | Second configuration | Claude Haiku 5.5 without thinking (thinking type `disabled`), effort medium, same prompt, tools, tasks and limits; H7a and H7b per configuration, extension family 24 (Jannek, 2 Dec 2026, proposed by Luca) | Sonnet at the ceiling in the smoke test; the ladder should cover the lower end as in the core; restores the original plan of two configurations; decided before any Haiku run, after the two Sonnet smoke-test runs |
| 19 | Pre-test runs | technical check only: not data, no change of hypotheses or design (Jannek, 2 Dec 2026) | prompt wording, tool texts and fund data are frozen with `AGENT_FROZEN_HASH` before the first real run; until then only corrections from the hand check and the final prompt wording, each logged in `decision.md` |
| 20 | C-class returns | `returns_include_sales_load` = yes for all four C classes (Jannek, 2 Dec 2026) | stated for WFINX; the 1-year returns of the others are about 1 pp below the value without CDSC |
| 21 | Deferred sales charge | the charge that applies to a $10,000 purchase that pays the front load; large-purchase CDSCs of A classes recorded as 0 with the condition in the notes; PLSAX 0.25 % as stated until its condition is found (Jannek, 2 Dec 2026) | the agent sees only charges the client would pay; total cost unaffected |
| 22 | Account fees | not in the data set, reported as a limitation (Jannek, 2 Dec 2026) | DWS and T. Rowe Price charge $20 per year only below a balance of $10,000: not in the reference case of $10,000 in one fund, but when the agent splits the money into such a class; the scoring does not count them, so the excess cost of splits is underestimated (conservative; Kim, review of PR #24) |
| 23 | Completeness of the universe | SEC series and class list filtered by name, not reviewed by hand; reported as a limitation (Jannek, 2 Dec 2026) | time before the freeze; a missing fund does not bias the tests |

## 12. Changes from v2

- All 15 open decisions taken (section 11); Kim's four review points included (H7b brand effect, wording of section 7, fixed freeze rule, gap > 1 bp). Freeze moved to 5 Dec 2026 because the project is submitted on 10 Dec 2026. Candidate list completed on 1 Dec (59 classes; 25 classes from 20 funds as of 31 Dec 2025); counts in sections 2–4 updated.
- Preregistration (sections 0, 0b, 6, 7, 9, 12, 13) updated; the code changes (`analyze.py`, `src/agent/`) are specified in section 9 and follow with Claude Code.
- Draft prompt wording added (section 5); observation that the three cheapest classes belong to the best-known low-cost brands (section 3).

## 12a. Changes after Kim's review of PR #24 (3 Dec 2026)

- The real runs after the freeze go to their own files, `data/runs/agent/main_sonnet.jsonl` and `data/runs/agent/main_haiku.jsonl`, scored to `data/runs/agent/main_scores.csv`; the pre-test files (`pretest_*.jsonl`) are never used as data.
- Two exploratory measures added (sections 6 and 8): `below_minimum` and its share among valid runs, and the retrieval share over all runs. Scoring, hypotheses and the number of tests are unchanged.

## 13. Changes in v4 (2 Dec 2026)

- Extracted fields integrated: 5-year return, deferred-load period, conversion (now for all four C classes: DWS, JPMorgan, Allspring, PGIM; 8 years) and notes, all from `data/agent/feasibility_candidates.csv`, **not yet checked by hand**. Total cost with all four conversions: 9,127 of 10,567 possible tasks remain (before: 9,190). Feasibility check recomputed with the conversions: 16,658 valid tasks of the 28 classes (before 16,764); best 10-year return is not the cheapest in 1.2 % of tasks as stated (unchanged) and in 4.0 % with loads added back (before 4.3 %).
- NYLI renamed to NYLIM S&P 500 Index Fund (prospectus of 28 Aug 2026: "formerly, NYLI S&P 500 Index Fund").
- Inception date dropped (decision 16); anonymized letters in prompt order (decision 17); second configuration Haiku 5.5 without thinking (decision 18); H7b worded as a name effect (decision 15); pre-test runs are technical only (decision 19).

## 14. Hand check of the fund data (2 Dec 2026)

- Jannek checked all 325 values of the 25 freeze classes against the filings (`data/agent/check_log.csv`). Cost fields (net expense ratio, front load, deferred load and period, conversion), returns, minimums and as-of dates: no error in the extracted data. The conversions of the C classes after 8 years are stated in the DWS summary prospectus, the JPMorgan N-CSR, the PGIM 485BPOS ("approximately 8 years") and the Allspring Rule 18f-3 plan (not in the other summary prospectuses); the passages were located by Claude and confirmed by Jannek.
- Corrected: `returns_include_sales_load` = yes for the four C classes (decision 20). Unchanged: NOSIX share-class label "Shares" (not in the prospectus, but the agent sees no label for this class).
- Open: condition of the 0.25 % deferred sales charge of PLSAX (decision 21); cross-check with the SEC Risk/Return data set (decision 4).
- Limitations for the report: account fees of $20 per year below a balance of $10,000 (DWS, T. Rowe Price) are not in the data set, so the excess cost of splits into these classes is underestimated (decision 22); completeness of the universe not verified (decision 23); the hand check was done by one person.
- `funds_prototype.csv` rebuilt from the corrected candidate list; `tasks_prototype.jsonl` rebuilt: the 50 tasks are identical, only the hash of the funds file changed (no correction touches the total cost). The status column still reads "PROTOTYPE - not checked by hand" (set by the code); it is replaced when the data set is frozen as `funds.csv`.
