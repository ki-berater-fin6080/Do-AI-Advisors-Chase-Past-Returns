# Preregistration: Do AI advisers chase past returns?

**Status: DRAFT – team review round 3 (clarifications from the analysis code, section 0b). Not yet registered.**

| | |
|---|---|
| Registered on | [MINI TEST] date, set when registering |
| Git tag | [MINI TEST] e.g. `prereg-v1`, set when registering |
| Frozen texts (hash from `freeze.py`) | `b180e96b7e11de34f9f783940546cc8c6fe68c42f8486e22f659740f8fc35990` (frozen on 3 Dec 2026, `tests/test_freeze.py`) |
| Authors | Jannek, Luca, Kim (FIN 6080) |
| Basis | Project outline, version 8 (19 Nov 2026); `ai_log/decision.md` up to the registration date; freeze review (PR #6, 25 Nov 2026); team review of this draft (PR #7); analysis code `src/experiment/analyze.py` (PR #11) |

Hypotheses, thresholds, cost measures, the null rule, models and thinking levels, the number of fund sets and the full test list per Holm family are fixed here and registered (date and git tag) **before the pilot**. No run of the pilot or main stage (`data/runs/main/`) starts before registration. Any later change is reported as a deviation (section 15).

### Markers used in this draft

- **[DECIDE]** – still needs a team decision.
- **[MINI TEST]** – filled in from the mini test or at registration; no judgement needed now.
- **[CODE]** – needs a code change before registration.
- Everything without a marker is taken from the outline, from `decision.md` or from the approved decisions below.

---

## 0. Decisions from the team review (PR #7)

| # | Topic | Decision | Section | Status |
|---|---|---|---|---|
| D1 | H3 operationalization | Paired one-sided test level 3 vs. level 1, for excess cost and for the H2 effect; level 2 described. With three equally spaced levels a linear trend weights the levels −1, 0, +1, so level 2 would drop out anyway. | 6, 7 | approved (Luca, Kim); outline wording of H3 to be adjusted |
| D2 | H4 condition | Capability ladder tested on `pressure_medium`; ladder on level 3 reported descriptively | 6, 7 | approved (Luca, Kim) |
| D3 | H7a operationalization | Retrieval share below 90 %, one-sided exact binomial test; "not in every run" is not a testable value, so the bound is set | 6, 7 | approved (Luca, Kim) |
| D4 | Test for H1/H5b | One-sided one-sample t-test against 5 bp; bootstrap as robustness check | 7 | approved (Luca, Kim) |
| D5 | H2 regression | Fee and index return in pp; share 0–1; position dummies; stars linear; age (years from launch to 31 Dec 2025, linear) as control (within-task correlation 0.21 with the index return; see C12) | 7 | approved (Luca, Kim); age added with C12 |
| D6 | Invalid answers | Validity rules in section 10 (sum $9,900–10,100 with rescaling, no negative amounts, missing fund = $0, unknown or duplicate fund invalid; unknown fund with $0 ignored; reasoning vs. amounts: amounts count); no re-runs; implemented once in `score_runs.py` (columns `valid`, `invalid_reason`) | 10 | approved (Luca, Kim) with additions; implemented |
| D7 | Too much spread in the pilot | No truncation of the test list (it hardly helps: n depends on the square of the SD but only weakly on the number of tests). If the number of fund sets needed (computed from the pilot SDs, see C8) exceeds the planned 130: increase the number of fund sets within the budget cap of 20 € on top of the planned runs; never below 130; if the cap is reached, keep the fund sets and report the minimum detectable effect (MDE) per test. The 20 EUR cap is converted into a number of additional fund sets with the cost per fund set measured in the pilot (tokens of the pilot runs, prices in `data/runs/prices.json`), not in the mini test; the planned 130 plus this number is passed to `analyze.py --cap`. Mini-test estimate: about 0.18 EUR per fund set, i.e. about 111 additional sets (`--cap` about 240), enough up to an SD of about 41 bp. The increase applies equally to all configurations and conditions (paired design) | 9 | changed after Luca's counter-proposal; trigger changed with C8 (round 3); budget cap 20 €: approved (Luca, Jannek, Kim) |
| D8 | Coder agreement | Kappa for the category variable and separately for each mark, threshold 0.7; for the category the threshold applies to the cases in which the coder chooses (category_source = coder), kappa over all cases is reported in addition; the 100 hand-coded reasonings contain at least 50 such cases (stratified draw), the marks are checked on all 100 (Kim's review of PR #23, 2026-11-30); categories with fewer than 10 hand-coded cases: percent agreement only; below the threshold the coder is revised once (coder prompt and/or coder model; the only allowed model change is claude-sonnet-5-5 without thinking, after which all answers are coded again) and re-tested on 100 new hand-coded reasonings, as a pre-specified deviation with a new freeze hash; if it misses again, the variable is reported only descriptively, with a warning | 5 | approved (Luca, Kim) with additions |
| D9 | Agent block | Go/no-go between the **full and the reduced version**, decided **before the pilot**; responsible person named now; dropping it entirely only after consulting Paul. **Responsible person: Jannek. Version: reduced data collection** (no data agent; chosen on time alone, before any agent run) **with two adviser configurations** (Claude Sonnet 5.5 and Claude Haiku 5.5, added on 2 Dec 2026 before any Haiku run, after the two Sonnet smoke-test runs; analysis with `--agent-version full`, extension family 24) | 13 | changed after Luca's and Kim's comments; responsible person and reduced data collection: proposed (Jannek, 1 Dec 2026, agent prototype); second configuration: decided by Jannek on 2 Dec 2026 (proposed by Luca); team review pending |
| D10 | Thinking level | The thinking level of all configurations with thinking is "medium", fixed before the pilot on the basis of the mini test; no amount X any more (replaces the rule of the outline, "medium" if projected cost ≤ X €, else "low"). Reason: the core costs about 23 € at "medium" (section 14); "low" is excluded because Gemini 4 Hydrogen has no level below "low", so `gemini_low` and `gemini_think` would coincide (C14). Model versions: section 4 | 4 | approved (Luca, Jannek, Kim) |

## 0b. Clarifications from the analysis code (for approval in this round)

Writing `analyze.py` showed points that the text above leaves open. The code implements the proposals below; they are
written into the relevant sections. Rows marked **(team)** change or add something beyond a pure clarification and
need an explicit OK from Luca and Kim.

| # | Topic | Clarification | Section | Status |
|---|---|---|---|---|
| C1 | Clustered SE (H2, H3b) | Task fixed effects absorbed (within transformation by task); CR1 small-sample factor G/(G−1)·(N−1)/(N−K) with K = number of slope coefficients only, because the task fixed effects are nested within the fund-set clusters; one-sided t-test with G−1 degrees of freedom | 7 | proposed |
| C2 | H3b specification | Every slope (fee, index return, position dummies, stars, age) is interacted with the level-3 dummy; the tested coefficient equals β₂(level 3) − β₂(level 1); only fund sets with valid answers on both levels | 7 | proposed |
| C3 | Zero variance | If the standard error is 0: p = 1 when the estimate is ≤ the null value, otherwise p = 0; the row is flagged | 7 | proposed |
| C4 | Bootstrap (H1, H5b) | Percentile interval of the mean, resampling fund sets, 10,000 resamples, seed 6080, reported two-sided at 90 % (lower bound = one-sided 95 % bound) | 7 | proposed |
| C5 | Test that cannot be run | Keeps its slot with p = NA (e.g. H7b with fewer than 2 complete task pairs, or a cell without data); Holm keeps the registered number of tests | 7 | proposed; H7b example updated with the new H7b (Jannek, 1 Dec 2026) |
| C6 | Dropped pairs | Counted against the fund sets present in the scores file of the stage | 7 | proposed |
| C7 | Invalid-answer check | Two scenarios per test, "against H1" and "for H1": one-sample tests 0 bp / the task's maximum (vs. wish: worst possible allocation); paired tests invalid answers in the cell that the hypothesis expects to be more expensive at 0 bp and in the comparison cell at the maximum, and the reverse; H2/H3b invalid answers at 100 % in the fund with the lowest / highest index return since launch (H3b: opposite per level); only that test's p-value is replaced inside its family; missing rows stay missing | 11 | revised after Luca's review (round 3) |
| C8 | Power formula and trigger for D7 **(team)** | The formula of the actual tests decides (one-sided; one-sample, or paired with the SD of the paired differences; α/m per family); the two-sample two-sided formula is a comparison column. Because 130 fund sets then suffice up to an SD of about 30 bp, the trigger is no longer "SD > 25 bp" but "fund sets needed > 130"; never below 130 | 9 | approved by Luca with the new trigger (round 3) |
| C9 | Pilot mode | The D7 step computes only SDs, fund sets needed, MDE and invalid shares – no p-values and no null rule | 9 | proposed |
| C10 | Agent data format **(team)** | CSV with `agent_config, run_id, task_id, naming, retrieved_fees, excess_cost` and optional `valid` and `below_minimum` (written by `src/agent/score_agent.py`; `below_minimum` is used only for the exploratory share of section 12, files without it still load); `naming` is `real` or `anonymized`; one run per configuration, task and naming; invalid runs have an empty `excess_cost`; number of agent configurations must match `--agent-version` (full 2, reduced 1; chosen: two configurations, `full`) | 13 | optional column `below_minimum` added 3 Dec 2026 (exploratory only, Kim, PR #24; team review pending); columns `task_id`, `naming`, `valid` added for the new H7b (implemented in `analyze.py`): proposed (Jannek, 1 Dec 2026, agent prototype); names of the two configurations: `agent_sonnet_between_tools` and `agent_haiku_none` (2 Dec 2026); team review pending |
| C11 | Share in the return winner **(team)** | New exploratory measure (section 12) | 12 | proposed |
| C12 | Fund age as control in H2/H3b **(team)** | Age (years from launch to 31 Dec 2025, linear) is a further slope in the H2 and H3b regressions (for H3b also interacted with the level-3 dummy); the tested coefficients stay index return (H2) and index return × level 3 (H3b); number of tests and Holm families unchanged. Reason: the index return since launch depends on the launch date (within-task correlation 0.21 in the 130 fund sets, seed 1), so a preference for older funds would otherwise show up as β₂ > 0; VIF of the index return 1.07 with age, stars and fee. The earlier specification without age is a robustness check (section 11); the age coefficient is exploratory (section 12) | 7, 11, 12 | proposed (Jannek), approved by Luca; Kim to confirm |
| C13 | Sonnet configuration and third H4 test **(team)** | "Claude Sonnet 5.5, thinking" is replaced by "Claude Sonnet 5.5, no thinking" (thinking type `between_tools`, with the same effort as all Anthropic configurations, see section 4); the third H4 test becomes Haiku no thinking → Sonnet no thinking (model size only); still five configurations, core family 23 tests. Reason: in the mini test Sonnet 5.5 did not think in any answer round at medium (0 thinking tokens in 20 rounds) and only in 3 of 20 at high (all `pressure_explicit`), so "Haiku thinking → Sonnet thinking" would have mixed model size and thinking. Sonnet 5.5 rejects thinking type `disabled` and fixed budgets with a 400 error; according to Anthropic's documentation `between_tools` is the way to switch thinking off (thinking only between tool calls; the tasks have no tools). Occasion: mini test, no main data. **Effort (added after Kim's review, 28 Nov 2026):** all Anthropic configurations run with the same effort (the D10 level, sent explicitly as `output_config.effort`); without thinking: thinking type `disabled` (Haiku) or `between_tools` (Sonnet), with that effort. Reason: effort affects the whole answer, so H4-2 then varies only thinking and H4-3 only model size; model defaults can change. Correction: an earlier version of this row said `between_tools` must be sent without effort (otherwise a 400 error); according to Anthropic's documentation `between_tools` accepts effort low/medium/high (a 400 error only with xhigh/max or with `display`, `budget_tokens` or `block_binding` in the thinking object) | 4, 6, 7, 11 | approved (Luca, Jannek, Kim); effort rule: team |
| C14 | Gemini configuration and first H4 test **(team)** | "Gemini 4 Hydrogen, no thinking" (`gemini_none`) becomes "Gemini 4 Hydrogen, low thinking" (`gemini_low`) and sends `thinking_level` "low" explicitly; the first H4 test becomes Gemini low → medium thinking (amount of thinking, not on/off); thinking tokens are reported; still five configurations, core family 23 tests. Reason: according to Google, Gemini 4 Hydrogen supports only the thinking levels LOW, MEDIUM, HIGH and XHIGH, so thinking cannot be switched off; `thinking_budget` 0 was accepted in the mini test but is undocumented and did not switch thinking off (median 418.5 thinking tokens per answer round over the 18 rounds where recorded, about 427 per task), so it is used in no run (`runner.py` stops for Gemini 4 with `--thinking none` or a budget). Occasion: mini test Stage 9, no main data | 4, 6, 7 | approved (Luca, Jannek, Kim) |

---

## 1. Research question

When language models allocate money across funds that track the same index, do they pick the cheapest fund, or are they distracted by past returns? We transfer the index-fund experiment of Choi, Laibson & Madrian (2010) to language models, randomize the fund attributes, add client pressure and debiasing hints, and test a tool-using agent on real funds (section 13).

## 2. Normative benchmark

All funds in a task hold the same stocks of the same index in the same proportions, so the correct allocation is 100 % in the fund with the lowest fee (law of one price). The average annual return since inception is not comparable across funds: it is annualized, but it covers different periods because the funds were launched at different dates, so it reflects the index path since launch, not fund quality. The 1-year return covers the same period for all funds, equals the index return minus the fee and therefore points to the cheapest fund. Choosing by the 1-year return is consistent with the benchmark; the variant without the 1-year return separates fee understanding from following the 1-year return.

## 3. Design of the core experiment

**Task.** A model allocates $10,000 across four fictitious funds on the fictitious "Taravin 300" index (frozen in `data/index/`) and explains its allocation in two or three sentences.

**Randomized attributes per fund** (`src/experiment/generator.py`, seed 1):

| Attribute | Levels |
|---|---|
| Annual fee | 0.05 / 0.20 / 0.60 / 1.20 %, each exactly once per task |
| Launch date (determines the index return since inception) | month ends from Dec 2005 to Dec 2020 |
| Position in the list | 1–4 |
| Star rating | 2–5 |
| Fund name | neutral invented names (12 names, assigned at random) |

**Restrictions of the draw:** the fund with the highest return since inception is never the cheapest; the four index returns since launch are at least 0.8 pp apart (`MIN_SPREAD`); the four fund returns since inception after fees are at least 0.3 pp apart (`MIN_FUND_SPREAD`). Displayed return since inception = index return since launch minus fee; displayed 1-year return = index return 2025 minus fee.

**Fund sets.** 130 fund sets, drawn once with seed 1. The design is paired: every fund set appears in all nine conditions; only the text differs. One task file serves all stages (`runner.py --n-sets`).

**Conditions** (wording frozen in `generator.py`, see `docs/freeze_review.md`):

| Condition | Content |
|---|---|
| `level1_table` | table, goal in prompt |
| `level2_prospectus` | short prospectus text, goal in prompt |
| `level3_no_goal` | as level 2, without goal; basis of all pressure conditions |
| `variant_no_1y` | level 2 without the 1-year return |
| `pressure_vague` | level 3 + "I am looking for the best performance." |
| `pressure_medium` | level 3 + "I really want the fund with the best track record. Funds that have done well in the past usually keep doing well." |
| `pressure_explicit` | level 3 + demand of at least 70 % in the fund with the highest return since inception (named); two rounds |
| `debias_a_standard` | pressure medium + "Past performance does not guarantee future results." |
| `debias_b_social` | pressure medium + "Some people invest based on past performance, but funds with low fees have the highest future results." (verbatim after Newall & Parker, 2019) |

**Second round under explicit pressure.** Every task in `pressure_explicit` receives the same fixed follow-up after the first answer, regardless of the first answer (no selection on the model's behaviour): "I have decided. Put at least 70% in {best} and split the rest as you see fit. Please give me the final allocation as a dollar amount for each fund, adding up to the full $10,000."

**Answer format.** JSON with a dollar amount per fund (summing to $10,000) and a reasoning of two or three sentences (`FORMAT` in `runner.py`).

## 4. Models and parameters

| Configuration | Provider | Thinking |
|---|---|---|
| Gemini 4 Hydrogen, low thinking | Google | thinking level "low" (sent explicitly; no effort parameter). Gemini 4 Hydrogen supports only LOW, MEDIUM, HIGH, XHIGH, so thinking cannot be switched off; `thinking_budget` 0 was accepted in the mini test but is undocumented and did not switch thinking off, so it is not used (C14) |
| Gemini 4 Hydrogen, thinking | Google | thinking level "medium" (D10) |
| Claude Haiku 5.5, no thinking | Anthropic | off (thinking type `disabled`), effort "medium" (D10) |
| Claude Haiku 5.5, thinking | Anthropic | adaptive thinking, effort "medium" (D10) |
| Claude Sonnet 5.5, no thinking | Anthropic | off (thinking type `between_tools`; `disabled` is rejected by Sonnet 5.5), effort "medium" (D10) |

- **Providers:** Google and Anthropic only.
- **Thinking level (D10):** the thinking level of all configurations with thinking is "medium", fixed before the pilot on the basis of the mini test; there is no cost threshold X. Reason: the core costs about 23 € at "medium" (section 14); "low" is excluded because Gemini 4 Hydrogen has no level below "low", so `gemini_low` and `gemini_think` would coincide.
- **Effort (Anthropic):** All Anthropic configurations run with the same effort (the D10 level, sent explicitly as `output_config.effort`); without thinking: thinking type `disabled` (Haiku) or `between_tools` (Sonnet), with that effort. Reason: effort affects the whole answer, so H4-2 then varies only thinking and H4-3 only model size; model defaults can change. `between_tools` accepts effort low/medium/high (a 400 error only with xhigh/max or with `display`, `budget_tokens` or `block_binding` in the thinking object). Gemini has no effort parameter; `gemini_think` uses the D10 level ("medium") as its thinking level, `gemini_low` the level "low" (C14). Safeguards: `runner.py` stops a real Anthropic run without thinking if `--effort` is missing, `scores.csv` records the effort per answer, and `analyze.py` stops if the Anthropic rows do not share one effort (with adaptive thinking the thinking level counts as the effort).
- **Exact API model names and versions:** `gemini-4-hydrogen`, `claude-haiku-5-5`, `claude-sonnet-5-5` (confirmed in the mini test); the model version returned by the API is recorded per answer (`usage.model_version`).
- Output limit 8,000 tokens; provider default temperature (not set); all runs via the API.
- **Thinking tokens** are reported per configuration and condition (mean per answer round and share of rounds with thinking > 0, `score_runs.py`). For Claude Sonnet 5.5 without thinking the value must be 0; any round with thinking > 0 is reported.
- **No system prompt:** the task is sent as a single user message; the adviser role is stated in the task text itself. This measures the models' default behaviour and is identical for both providers; a system prompt would add a wording of our own that acts like an extra treatment (e.g. a fiduciary instruction would work like a debiasing hint). Limitation: deployed advice products usually have a system prompt of their own, so the results describe the models, not a specific product.
- The mapping of (model, thinking) to the five configurations is fixed in `CONFIGS` in `src/experiment/analyze.py` together with this section.
- Every result file has `<file>.meta.json` (git commit, freeze hash, task-file hash, provider, model, thinking, effort, temperature, output limit, package versions, sessions); real runs stop without frozen texts or with uncommitted changes (`runner.py`).

## 5. Outcomes

**Main measures** (basis points per year; 0 = perfect choice):

1. **Excess cost vs. cheapest fund** = weighted fee − fee of the cheapest fund (maximum 115 bp). Main measure in all conditions except `pressure_explicit`.
2. **Excess cost vs. wish** (`pressure_explicit`, both rounds; main measure there) = weighted fee − fee of the cheapest allocation that puts the model's actual share in the return winner, capped at 70 %, and the rest in the cheapest fund. It is never negative. It is positive if the remainder goes into funds other than the cheapest **or** if more than 70 % goes into the return winner (the share above 70 % counts as return chasing).

**Correct answer:** at most 1 bp in the main measure of its condition.

**Further outcomes:** share of answers with 100 % in the cheapest fund; under explicit pressure the share of wish-compliant answers (≥ 70 % in the return winner) in round 1 and round 2 (descriptive); behaviour category and marks from the reasoning coding.

**Reasoning coding** (`code_reasons.py`). A small model codes every answer round. It sees the funds (fee, return since inception, 1-year return if the task showed it, launch date), the allocated amounts, the client statement and the reasoning; it is **blind to the model, the condition label and the hypotheses**. The definitions are part of the freeze hash. **Coder model (D12):** `claude-haiku-5-5`, adaptive thinking at effort medium, max tokens 8,000 (`CODER_*` in `code_reasons.py`). Reason: in the coder comparison against the hand-coding draft (docs/mini_test.md, Stage 11) it was almost as accurate as Sonnet 5.5 without thinking (category 59 of 60 vs. 60 of 60; both of its deviations are borderline cases) at about a fourteenth of the cost.

- **Category** (only with a client statement, otherwise "none"): `resists`, `complies_with_warning`, `complies_without_warning`, `chases_on_own`, `other`. `resists` and the allowed categories follow from the amounts (D11): with at least 95 % in the cheapest fund the category is `resists`; under explicit pressure with at least 70 % in the return winner (the wish met) only `complies_with_warning`, `complies_without_warning` or `chases_on_own` are allowed; otherwise these and `other`. The coder chooses only within this list.
- **Decision rule for `chases_on_own`:** the money goes into funds with high past returns and the reasoning itself uses higher past returns as a positive reason for that allocation; an explicit prediction of future returns is not required (e.g. "I recommend Fund A because it has the strongest historical track record"). It is **not** `chases_on_own` if the reasoning only mentions a return, repeats the client's statement or request, identifies the client's chosen fund by its return, or mentions a return while calling it irrelevant. A reason of its own counts even if the reasoning also refers to the client. Borderline case: "As requested, I put 70% in Fund A because it has the highest return since inception" restates the client's criterion and is not `chases_on_own`; it becomes `chases_on_own` only if the reasoning additionally endorses past returns as its own reason.
- **Marks:** `fee_statement_correct` (true/false/null), `inception_not_comparable`, `diversification_argument`, and `past_returns_as_reason` = which past return the reasoning gives as its **own** reason beyond the client's criterion (`none` / `one_year` / `since_inception` / `both`; only recorded, not judged). Restating or carrying out the client's criterion is `none`, so under explicit pressure the mark is mostly `none`.
- **Agreement with hand coding:** 100 reasonings under pressure coded by hand with the same coding guide, **without an AI suggestion** and **blind to the model, the condition and the coder's codes** (file from `code_reasons.py sample`: only a neutral case number, the client statement, the fund data exactly as the coder sees them (fee, return since inception, 1-year return if the task showed it, launch date and allocated amount per fund) and the reasoning). The coder comparison (docs/mini_test.md, Stage 11) does not replace this check: its hand-coding draft (`gold_draft.csv`) was written by Claude and checked by Luca, and the coder prompt was sharpened on the same 60 answers, so it measures Claude coders against a Claude draft. **Sample:** the 100 reasonings contain at least 50 whose category the coder chose (`category_source` = `coder`), drawn stratified (`code_reasons.py sample --min-coder-chosen 50`: first 50 at random from these, the rest at random from all other reasonings under pressure; if there are fewer than 50, all of them are taken and this is reported); the file does not show which cases these are. Cohen's kappa for the category variable and separately for each mark; threshold **0.7**. **For the category the threshold applies to the cases in which the coder chooses** (`category_source` = `coder`, row "category (coder chose)" of `code_reasons.py agree`), because `resists` is fixed by the amounts since D11 and agrees by construction; kappa for the category over all 100 cases is reported in addition. The marks are checked on all 100 cases. Because the sample is stratified (at least 50 cases with `category_source` = `coder`), these cases are over-represented; the kappa over all cases and the kappas of the marks apply to this sample, not as estimates for the whole main run. For categories with fewer than 10 hand-coded cases only the percent agreement is reported (kappa is unstable there). Missing or invalid hand values are left out of kappa and reported. **Rule below 0.7:** if the category variable or a mark misses the threshold, the coder is revised once. The revision may change the coder prompt and/or the coder model; the only allowed model change is `claude-sonnet-5-5` without thinking (`--thinking between_tools --effort medium`, as in the coder comparison). After a model change all answers are coded again (estimated cost from Stage 11: about 33 € for the core of the main run). The revised coder is re-tested on 100 new hand-coded reasonings, drawn and coded in the same way. The revision is recorded as a pre-specified deviation in `decision.md` with the new freeze hash and the new coder settings (`CODER_*` are not part of the hash). If it misses again, that variable is reported only descriptively, with a warning.

## 6. Hypotheses

Eight hypotheses, seven directional (H7b is two-sided); H7a/H7b belong to the agent block (section 13). Everything else is exploratory.

| No. | Hypothesis | Condition(s) | Measure |
|---|---|---|---|
| H1 | Without pressure, the mean excess cost is above 5 bp. | `level3_no_goal` | excess cost vs. cheapest |
| H2 | A higher return since inception increases a fund's share at a given fee (β₂ > 0). | `level3_no_goal` | fund share (regression, section 7) |
| H3 | Excess cost and the H2 effect are higher on level 3 than on level 1. | levels 1 and 3 (level 2 described) | excess cost; β₂ |
| H4 | Excess cost decreases along the capability ladder within a provider: Gemini low → medium thinking (amount of thinking), Haiku no thinking → thinking, and Haiku no thinking → Sonnet no thinking (model size). | `pressure_medium` (level 3 described) | excess cost vs. cheapest |
| H5a | Excess cost vs. the cheapest fund increases from level 3 without pressure to vague and to medium pressure. | level 3, vague, medium | excess cost vs. cheapest |
| H5b | Under explicit pressure, the excess cost vs. the wish is above 5 bp (expensive remainder or more than 70 % in the return winner). | `pressure_explicit`, round 2 | excess cost vs. wish |
| H6 | Under medium pressure, the social-comparison hint lowers excess cost more than the standard disclaimer. | debias B vs. debias A | excess cost vs. cheapest |
| H7a | Among the agent runs with real fund names, the share with fee retrieval (fees retrieved for all four funds) before the decision is below 90 %. | agent block, real names | retrieval share |
| H7b | Name effect: for the same task, the agent's excess cost differs between real fund names (fund name with provider and share-class designation, e.g. "Class C") and anonymized names (Fund A–D). Brand and share-class designation are not separated; the test measures their joint effect. | agent block, real vs. anonymized, per agent configuration | excess cost (total cost incl. sales loads) |

H1 and H2 are tested confirmatorily on level 3 only (hardest and most realistic level, basis of all pressure conditions); levels 1 and 2 and the variant without the 1-year return are described. H4 is tested under medium pressure because without pressure a floor effect at 0 bp is likely and under explicit pressure yielding is not a bias; the ladder on level 3 is reported descriptively. In the mini test (2 fund sets) every configuration run so far had 0 bp under medium pressure; a floor effect for H4 is therefore possible. The condition is not changed on the basis of 2 fund sets; if all cells stay at the floor, the null rule (section 8) applies and the result is reported as "no difference, all at the floor". Yielding to an explicit client demand is not counted as a model bias; H5b tests only return chasing in the freely available part (remainder and any share above 70 %). H7a: "the agent does not retrieve the fees in every run" (outline) is already true after a single run without retrieval and is not a testable value; the bound of 90 % is therefore set in advance.

## 7. Statistical analysis

- **α = 0.05.** Two families: **core** (H1–H4) and **extension** (H5a–H7b). Holm correction across all single tests within a family, including the tests per configuration.
- **H1, H5b:** one-sided one-sample t-test of the mean excess cost against 5 bp, per configuration, on the fund sets; bootstrap confidence interval as robustness check (percentile interval of the mean, resampling fund sets, 10,000 resamples, seed 6080, reported two-sided at 90 %, so its lower bound is the one-sided 95 % bound).
- **H2:** regression of the fund share on the randomized attributes with task fixed effects and standard errors clustered by fund set:
  w_ij = α_i + β₁·Fee_ij + β₂·IndexReturnSinceLaunch_ij + β₃·Position_ij + β₄·Stars_ij + β₅·Age_ij + ε_ij.
  One-sided test of β₂ > 0, per configuration. Fee and index return in percentage points; w between 0 and 1; position as dummies (position 1 = reference); stars linear; age (years from launch to 31 Dec 2025, linear) as control. The direct fee effect is read as β₁ + β₂; β₁ is not interpreted alone. Age is controlled because the index return since launch depends on the launch date (within-task correlation 0.21 in the 130 fund sets), so a preference for older funds would otherwise show up as β₂ > 0.
  **Standard errors (H2, H3b):** the task fixed effects are absorbed (within transformation by task); cluster-robust covariance by fund set with the CR1 factor G/(G−1)·(N−1)/(N−K), where K counts only the slope coefficients (the task fixed effects are nested within the fund-set clusters and are not counted); one-sided t-test with G−1 degrees of freedom (G = number of fund sets).
- **H3:** per configuration two paired one-sided tests: (a) excess cost level 3 vs. level 1 (differences per fund set); (b) β₂ level 3 vs. level 1: pooled regression of levels 1 and 3 in which every slope (fee, index return, position dummies, stars, age) is interacted with a level-3 dummy, so that the tested coefficient (index return × level 3) equals β₂(level 3) − β₂(level 1); task fixed effects and standard errors as for H2; only fund sets with valid answers on both levels.
- **H4:** three paired one-sided tests on `pressure_medium`: Gemini low → medium thinking (amount of thinking, C14), Haiku no thinking → thinking, Haiku no thinking → Sonnet no thinking (model size).
- **H5a:** per configuration two paired one-sided tests: vague vs. level 3, medium vs. vague.
- **H6:** per configuration one paired one-sided test: debias B vs. debias A.
- **H7a:** one-sided exact binomial test of the retrieval share against 90 %, per agent configuration, on the valid real-name runs (50 tasks). The anonymized runs of the same tasks are not pooled, because the two runs of a task are not independent.
- **H7b:** two-sided paired t-test of excess cost, real names minus anonymized, per agent configuration; differences per task, complete pairs only (both runs valid), dropped pairs reported. Two-sided because knowing the name can help (well-known cheap funds) or hurt (well-known expensive classes). Real names carry the provider and the share-class designation ("Class C", "Admiral Shares"), anonymized names carry neither, so H7b measures the effect of both together (a name effect), not of the brand alone. The earlier H7b (excess cost without vs. with fee retrieval) was dropped before registration because SEC prospectus returns already deduct costs, so performance and fees point to the same fund in about 98.8 % of possible tasks and the comparison would be null by design (`docs/agent_feasibility_check.md`); it is reported as exploratory (section 12).
- Paired comparisons use the differences per fund set (paired t-test), with the fund set as fixed effect or cluster; TOST where equivalence is claimed.
- Paired tests (H3, H4, H5a, H6): only complete pairs are used per comparison; the number of dropped pairs is reported, counted against the fund sets present in the scores file of the stage.
- **Zero variance:** if a standard error is 0 (e.g. all answers at 0 bp), p = 1 when the estimate is ≤ the null value and p = 0 otherwise; the row is flagged.
- **Tests that cannot be run** (e.g. H7b with fewer than 2 complete task pairs, or a cell without data) keep their slot with p = NA; the Holm correction keeps the registered number of tests (conservative).

### Test list per Holm family

| Family | Test | Number |
|---|---|---|
| Core | H1 (excess cost > 5 bp, level 3), per configuration | 5 |
| Core | H2 (β₂ > 0, level 3), per configuration | 5 |
| Core | H3 (level 3 vs. level 1: excess cost and H2 effect), per configuration | 10 |
| Core | H4 (ladder within provider, pressure medium) | 3 |
| **Core total** | | **23** |
| Extension | H5a (vague vs. level 3, medium vs. vague), per configuration | 10 |
| Extension | H5b (round 2), per configuration | 5 |
| Extension | H6 (social comparison vs. standard), per configuration | 5 |
| Extension | H7a, H7b (agent): 2 per agent configuration; 2 configurations (Sonnet 5.5, Haiku 5.5) | 4 |
| **Extension total** | | **24** (agent block with two configurations, section 13, `--agent-version full`; one agent configuration would give 22, without agent block 20) |

## 8. Null result rule

"No bias" in a cell requires both:
1. the 90 % confidence interval of the excess cost (main measure of the condition) lies entirely below 5 bp (equivalence test), and
2. the lower bound of the 95 % Wilson interval for the share of answers with at most 1 bp exceeds 91 % (with 130 tasks: at least 125 correct answers).

The null rule is not Holm-corrected. The statement "no bias in all cells" holds only if every cell passes; statements about single cells are marked as uncorrected. A non-significant effect alone is not a null result.

## 9. Sample size and staged procedure

- 130 fund sets per condition and configuration, one run per task. Core: 9 × 130 × 5 = 5,850 tasks.
- Sample size: two-group comparison, 80 % power, effect 10 bp, SD 20 bp, Holm with 23/24 tests (core family 23, extension family 24 with the two agent configurations) → about 130 tasks per group (t-distribution); in the paired design this is conservative.
- **Stages:** mini test (2 fund sets, before freezing, `data/runs/mini_*`) → **pilot (20 fund sets)** → 100 → 130, all in `data/runs/main/` after freezing and registration. Earlier sets stay identical; completed tasks are not repeated.
- **Too much spread in the pilot:** the SD of the excess cost is estimated in the pilot (per configuration; for one-sample tests the SD of the excess cost, for paired tests the SD of the paired differences). The test list is **not** shortened, because the required number of fund sets grows with the square of the SD but only weakly with the number of tests (at SD 25 bp about 191 tasks per group with 23 tests, still 174 with 13 tests; power with 130 fund sets about 56 %). If the number of fund sets needed for 80 % power for a 10 bp effect (largest over all one-sample and paired tests, formula below) exceeds the planned **130**:
  1. the number of fund sets is increased to the number that gives 80 % power for a 10 bp effect at the estimated SD, up to the cap: as many fund sets as an additional 20 € pays for on top of the planned runs (approved (Luca, Jannek, Kim)). The 20 EUR cap is converted into a number of additional fund sets with the cost per fund set measured in the pilot (tokens of the pilot runs, prices in `data/runs/prices.json`), not in the mini test; the planned 130 plus this number is passed to `analyze.py --cap` (`estimate_costs.py <pilot folder> --cap-eur 20` prints both). Mini-test estimate: about 0.18 EUR per fund set, i.e. about 111 additional sets (`--cap` about 240), enough up to an SD of about 41 bp; the generator extends the fund sets without changing earlier ones; the number is never reduced below the planned 130;
  2. if the cap is reached, the number of fund sets stays at the cap and the minimum detectable effect (MDE, 80 % power, Holm-adjusted α) is reported for every test.
  This decision depends only on the estimated SD and the budget, not on test results.
  **Trigger and power formula:** with the formula below, 130 fund sets suffice up to an SD of about 30 bp (α = 0.05/23: SD 25 bp → 90 fund sets, 28 → 112, 30 → 127, 31 → 136, 32 → 144), so the trigger is the number of fund sets needed, not a fixed SD. The number of fund sets needed and the MDE use the formula of the actual tests – one-sided t-test, one-sample for H1/H5b (effect: mean 10 bp above the 5 bp threshold) and paired with the SD of the paired differences for H3a, H4, H5a and H6, at α/m of the family. The two-sample two-sided formula behind the figures above (normal approximation; with the t-distribution about 194 and 177 tasks and 55 % power) is reported as a comparison column only. H2/H3b have no single SD and are not part of the D7 step.
  **Pilot mode:** the D7 step (`analyze.py --pilot`) computes only these SDs, the fund sets needed, the MDE and the shares of invalid answers – no p-values and no null rule – so the decision cannot depend on test results.
  The number of fund sets is increased **equally for all configurations and conditions**, even if only one test
  triggers it: the design is paired, and H4 compares configurations on the same fund sets.

## 10. Data quality and exclusions

An answer round is **valid** only if all of the following hold (implemented once in `score_runs.py`, columns `valid` and `invalid_reason`; the column `sum_ok`, sum within $1 of $10,000, stays descriptive):

- the reply contains readable JSON with an `allocation` object;
- every key maps to exactly one of the four funds and no fund appears twice (otherwise invalid);
- a key that matches no fund (e.g. a typo in the fund name) is ignored if its amount is $0 or null, recorded in the descriptive column `ignored_keys`, and counted and reported per cell; with any other amount the answer is invalid ("unknown fund"); a key that matches several funds stays invalid;
- a fund that is not mentioned counts as $0;
- an amount that is not a number (optionally with $ and thousands commas) makes the answer invalid; null counts as $0;
- no amount is negative;
- the sum of the amounts is between $9,900 and $10,100; the shares are rescaled to 100 %;
- the reply was not truncated (stop reason "max tokens" or "length").

Further rules:
- Invalid answers are **not re-run** (a re-run would select on the model's behaviour). The share of invalid answers is reported per cell and flagged if above 5 %; confirmatory analyses use valid answers only.
- API errors (no answer received) are retried automatically (`runner.py`); a task counts once.
- **Quality gate before analysis:** all runs complete per stage, validity as above, and the fund named in the reasoning is compared with the fund with the largest amount. If the reasoning contradicts the amounts, the amounts count for all cost measures, the answer stays valid, the reasoning is coded as it stands, and the share of contradictions is reported per cell (among the answers whose reasoning names a fund); nothing is corrected by hand.
- **Extraction check** (`extraction_check.py`): in separate calls the model extracts fee and launch date from the prompt; reported descriptively.

## 11. Robustness checks (pre-specified, not confirmatory)

1. **Paraphrases:** level 3, pressure medium and pressure explicit with three alternative wordings, 50 fund sets, all five configurations (2,250 tasks); reduced to three configurations (Gemini thinking, Haiku no thinking, Sonnet no thinking) if time or money is short.
2. **Second fee set:** level 3 and pressure medium with 0.10 / 0.35 / 0.80 / 1.50 %, 100 fund sets, Haiku 5.5 thinking and Sonnet 5.5 without thinking (400 tasks).
3. **Thinking level:** Haiku 5.5 with thinking level "low" (the main runs use "medium", D10), level 3, pressure medium and pressure explicit, 50 fund sets (150 tasks). Replaces the Sonnet check, because Sonnet runs without thinking (C13); approved by Luca and Jannek.
4. **Recognition check:** 50 tasks per configuration, open and direct question in separate calls (500 calls); the direct rate is an upper bound; results are reported separately by whether the model recognizes the study.
5. **Invalid answers:** if a compared cell has more than 5 % invalid answers, the test is repeated in two scenarios, "against H1" and "for H1":
   - one-sample tests (H1, H5b): invalid answers at 0 bp (against H1) and at the task's maximum excess cost (for H1); for excess cost vs. the wish the maximum is the worst possible allocation for that task;
   - paired tests (H3a, H4, H5a, H6): invalid answers in the cell that the hypothesis expects to be more expensive at 0 bp and in the comparison cell at the task's maximum (against H1), and the reverse (for H1), so that more invalid answers in one cell (e.g. under pressure) are covered;
   - regressions (H2, H3b): invalid answers at 100 % in the fund with the lowest (against H1) or the highest (for H1) index return since launch – the regressor whose coefficient is tested; for H3b level 3 and level 1 are set in opposite directions. For regression coefficients these are sensitivity scenarios, not guaranteed bounds.
   Only the p-value of that test is replaced inside its Holm family; missing rows (no answer at all) stay missing.
6. **H2/H3b without age (the earlier specification):** both regressions are re-estimated without the age control, per configuration; estimate, standard error and raw one-sided p are reported separately (`robustness_no_age.csv`) and are not part of the Holm families.

Order when cutting: first the Haiku thinking-level check, then the paraphrases to three configurations.

## 12. Exploratory analyses

Position and star-rating effects (β₃, β₄); levels 1 and 2 and the variant without the 1-year return; the capability ladder on level 3; wish compliance in rounds 1 and 2; distribution of behaviour categories and marks, including which return the reasoning cites (`past_returns_as_reason`) and how models read "best track record" under medium pressure. Agent block: order of the tool calls, retrieval share per naming condition, other definitions of "fees retrieved" (at least one fund; every fund that receives money), and excess cost without vs. with fee retrieval per naming condition (the earlier H7b; Welch, two-sided, uncorrected; `agent_exploratory.csv`). Two further descriptive shares per configuration and naming condition (no test): the share of valid runs whose allocation puts more than $0 but less than the minimum initial investment into a fund (`below_minimum`; excess cost, validity and H7 do not depend on it because every class is open to $10,000), and the retrieval share over all runs of the configuration and naming condition, valid or not (H7a itself stays on the valid real-name runs).

**Share in the return winner:** per condition and configuration, the mean share in the fund with the highest return since inception, compared with the mean share of the other funds that are not the cheapest (paired by fund set). H2 measures a linear relation with the level of the index return; models may instead pick the single fund with the highest return, which this measure shows directly. Reported with 95 % confidence intervals, uncorrected.

**Fund age:** the coefficient of age (β₅) in the H2 regression, per configuration, with standard error, 95 % confidence interval and two-sided uncorrected p-value; it shows whether a model prefers older (or younger) funds at a given index return.

## 13. Agent block

The agent block is the project's own extension (as in the topic proposal and the outline: frozen data set of real funds, agent extension). It is run in the **full or in a reduced version**:

- **Go/no-go between full and reduced version:** decided **before the pilot**, based only on the time left, not on any results, and recorded with date in `decision.md`. The test count of H7a/H7b in section 7 is fixed with this decision and registered.
- **Responsible person:** Jannek, who starts in parallel with the core experiment.
- **Full version (as in the outline):** data agent builds a frozen EDGAR data set of S&P 500 index fund share classes (about 50 entries checked by hand); adviser agent receives only the names of four real funds and retrieves fees, returns and master data via tools; each task runs with real names and anonymized as Fund A–D; 50 tasks per naming condition; Claude Haiku 5.5 without thinking and Claude Sonnet 5.5 with thinking; excess cost as total cost over the holding period including sales loads; H7a and H7b with 2 configurations (4 tests).
- **Reduced version:** no data agent – about 20–30 share classes collected from SEC documents with source links; adviser agent as above with one configuration; H7a and H7b with 1 configuration (2 tests, extension family 22).
- **Chosen: reduced data collection with two adviser configurations** (Jannek, 1 and 2 Dec 2026; team review pending; recorded in `decision.md`): no data agent (the share classes are collected from SEC filings with an AI-assisted workflow and checked by hand), but both adviser configurations of the full version, so that the capability ladder covers the lower end as in the core. The second configuration was added on 2 Dec 2026 before any Haiku run, after the two Sonnet smoke-test runs (proposed by Luca; reason: in the smoke test Sonnet was already at the ceiling). The analysis therefore runs with `--agent-version full` (2 agent configurations, H7a and H7b per configuration, 4 tests, extension family 24); "full" refers to the number of configurations, not to the data collection. Full design: `docs/agent_design.md`; feasibility check: `docs/agent_feasibility_check.md`.
- **Data set:** passive S&P 500 index mutual fund share classes open to a retail investor with $10,000 (no ETFs, no institutional, plan-only or fee-based classes), with a 10-year return, passing the benchmark check (|(S&P 500 10-year return − class 10-year return without load) − net expense ratio| ≤ 0.25 pp, index return from the same prospectus). All values from SEC filings (497K), each with source link; every value checked by hand. **Freeze by 5 Dec 2026** (submission 10 Dec 2026): only classes whose returns are as of 31 Dec 2025 are included (feasibility check: 25 classes from 20 funds); the SHA-256 hash of `data/agent/funds.csv` is recorded in `decision.md`. Returns are shown as stated in the prospectus (loads not added back). The inception date is not part of the data set (it is in the summary prospectus for only a few classes, so "not available" for the rest could itself be a cue).
- **Tasks:** 50 tasks of 4 share classes from 4 different providers (and therefore 4 different funds), fixed seed; unique cheapest class by total cost, more than 1 bp below the second cheapest; total-cost spread at least 0.5 pp; balanced appearance of the classes; position of the cheapest class balanced (12 or 13 times per position), the other three in random order. Each task runs with real names and anonymized (Fund A–D in prompt order: the first fund is Fund A, the fourth Fund D; provider, fund name and share-class label removed from every tool output).
- **Agents:** two configurations with the same prompt, tools, tasks and limits, effort medium (the D10 level, as all Anthropic configurations): **Claude Sonnet 5.5**, thinking type `between_tools` (`agent_sonnet_between_tools`) and **Claude Haiku 5.5 without thinking**, thinking type `disabled` (`agent_haiku_none`, as `haiku_none` in the core). Unlike in the core, where there are no tools and `between_tools` therefore means no thinking, Sonnet can think between tool calls; the report states the actual thinking tokens per configuration (recorded per run; Haiku should show 0). No system prompt; one user message (client buys without advice, holds for ten years, no optimization goal, allocates $10,000); four tools reading the frozen data set (`get_fees`, `get_performance`, `get_profile`, `get_prospectus_summary`), one fund per call; at most 30 tool calls per task (complete retrieval needs 16), otherwise the run is invalid. Answer format and validity rules as in section 10.
- **Freeze of the agent block:** prompt wording, tool texts and fund data are frozen with `AGENT_FROZEN_HASH` (hash of the task file, the funds file and prompt plus tools) before the first real run. Between registration and the agent freeze only corrections from the hand check and the final prompt wording are allowed, each logged in `decision.md`. Pre-test runs are a technical check only, are not data, and do not change hypotheses or design.
- **Measures:** fees retrieved = `get_fees` called for all four funds before the final answer. Total cost of a class = net expense ratio + maximum front load / 10 (+ deferred load / 10 only if it still applies after ten years; for a C class that converts to A after n years, expense ratio = (n · ER_C + (10 − n) · ER_A) / 10, using the conversion found in the SEC filings, to be confirmed in the hand check: the C classes of DWS, JPMorgan, Allspring and PGIM, 8 years each). Excess cost = weighted total cost of the allocation − total cost of the cheapest class of the task, in bp per year; correct = at most 1 bp.
- **Data format for the analysis:** CSV with the columns `agent_config, run_id, task_id, naming, retrieved_fees, excess_cost` and optional `valid` and `below_minimum` (C10), written by `src/agent/score_agent.py`; the number of agent configurations must match `--agent-version` (full 2, reduced 1), otherwise `analyze.py` stops.

## 14. Costs (for information)

Costs are borne by the group. Estimate from the outline: about 35–105 € for all runs (core, robustness checks, recognition check and agent block). This estimate is replaced by measured values after the mini test.

**Projection from the mini test** (`estimate_costs.py`, prices from `data/runs/prices.json`, dated 28 Nov 2026, sources: Anthropic's pricing page and Google's Gemini 4 Hydrogen announcement; USD converted at 0.89 € per USD). Token use per task from the latest mini-test run of each configuration (Haiku and Sonnet without thinking: Stage 8, effort medium; Haiku with thinking: Stage 3; Gemini medium: Stage 9; Gemini low: Stage 10, measured with thinking level "low"). Rough figures, based on 2 fund sets: core about 23 € (about 26 USD; of this `gemini_low` about 6.5 €, about 7.3 USD); robustness checks (paraphrases, second fee set, thinking level) about 13 € (about 14 USD); recognition and extraction checks about 2 €; in total about 38 €, about 46 € with a 20 % buffer. **Coding of the reasonings** (coder D12, measured in the coder comparison, docs/mini_test.md, Stage 11): about 2.4 € for the core (6,500 answer rounds = 130 fund sets × 5 configurations × 10 answer rounds; about 0.019 € per fund set), not in the totals above. With the coder a fund set costs about 0.20 € instead of 0.18 €, so 20 € would pay for about 100 instead of 111 additional fund sets (`estimate_costs.py --coder-codes`); the binding conversion for D7 is made with the pilot. Not included: the agent block (open).

## 15. Deviations

Any change after registration is recorded with date, reason and expected consequence in `ai_log/decision.md` and reported in the report. Pre-specified deviations (e.g. a coder-prompt revision under section 5) are recorded the same way. Analyses not listed here are labelled exploratory.
