# Do AI Advisors Chase Past Returns?

An LLM experiment on index-fund choice. Language models allocate $10,000 across four fictitious funds that
track the same fictitious index ("Taravin 300"). The cheapest fund is always the right choice; only the return
since inception, which depends on the launch date, is misleading. Every deviation is measured as excess cost
in basis points per year.

## Structure

| Path | Content |
|---|---|
| `src/index/` | Builds (`build_index.py`) and checks (`check_index.py`) the frozen fictitious index |
| `data/index/` | Frozen index levels, annualized return per launch date, plot |
| `src/experiment/generator.py` | Creates the tasks (fund sets, conditions, prompts) and checks every prompt against the drawn values |
| `src/experiment/runner.py` | Sends tasks to a model via the API (Gemini, Anthropic, OpenAI, or `mock` for a dry run) |
| `src/experiment/score_runs.py` | Excess cost vs. the cheapest fund and vs. the client's wish, quality gate |
| `src/experiment/analyze.py` | Confirmatory analysis of the preregistration (tests, Holm, null rule, invalid-answer check, D7 pilot mode) |
| `src/experiment/extraction_check.py` | Checks whether a model reads fee and inception date correctly from the prospectus |
| `src/experiment/code_reasons.py` | Codes the models' reasonings (categories, marks) and compares them with hand coding |
| `src/experiment/recognition_check.py` | Checks whether models recognize the scenario as a known study |
| `src/agent/` | Agent block (`docs/agent_design.md`): feasibility check of the fund universe (`feasibility_check.py`); fund data, total cost incl. loads and conversion, the four tools and anonymization (`funds.py`); task draw (`build_agent_tasks.py`); tool loop with the Anthropic API or mock agents (`agent_runner.py`); scoring and the CSV for `analyze.py` (`score_agent.py`) |
| `data/agent/` | Candidate share classes (`feasibility_candidates.csv`) and the prototype fund file built from them (`funds_prototype.csv`, `python src/agent/funds.py --build-prototype`; the 25 classes were checked by hand on 2 Dec 2026, see `check_log.csv`), the completeness filter of the SEC series and class list (`universe_check.csv`, not reviewed by hand) |
| `tests/` | pytest tests (no API calls, no writes to `data/`) |
| `ai_log/` | Decision log and AI workflow log |

## Quick start

```bash
pip install -r requirements.txt
python -m pytest
python src/index/check_index.py            # add --plot to redraw data/index/index_plot.png
python src/experiment/generator.py gen --design core --n 2 --seed 1 --out data/runs/quickstart_mock/mini
python src/experiment/runner.py data/runs/quickstart_mock/mini_tasks.jsonl --provider mock --out data/runs/quickstart_mock/runs_mock.jsonl
python src/experiment/score_runs.py data/runs/quickstart_mock/mini_tasks.jsonl data/runs/quickstart_mock/runs_mock.jsonl --out data/runs/quickstart_mock/scores.csv
```

The dry run writes to `data/runs/quickstart_mock/`, which git ignores (`data/runs/*_mock/` in `.gitignore`), so it
leaves no uncommitted changes behind. `generator.py` creates the output folder if it does not exist.

API keys are read from `GOOGLE_API_KEY`, `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`. Run the command; if the key
is not set, the script asks for it with hidden input. Do not put keys in commands, files or chat (they would end
up in the shell history).

## Analysis

`analyze.py` runs the confirmatory analysis of `docs/preregistration.md` (sections 5-10) on the task file and the output of `score_runs.py`. It uses valid answers only, makes no API calls and does not read `data/runs/` unless you point it there.

```bash
# confirmatory analysis; --agent-version fixes the extension family (full = 2 agent configurations = 24, reduced = 1 configuration = 22, none = 20 tests)
python src/experiment/analyze.py --tasks main_tasks.jsonl --scores scores.csv --agent-version none --out-dir results/
```

The agent block was dropped after registration (6 Dec 2026), so the confirmatory analysis uses `--agent-version none` (20 tests in the extension family, H7a/H7b "not run"); see the `decision.md` row of 2026-12-06. The commands with `--agent-version full` below are kept for the unfinished agent block and are not run.

```bash
# not run (agent block dropped on 6 Dec 2026): with agent data for H7 (CSV from src/agent/score_agent.py: agent_config, run_id, task_id, naming, retrieved_fees, excess_cost, optional valid and below_minimum);
# the chosen design has two agent configurations (Sonnet 5.5, Haiku 5.5 without thinking): --agent-version full
python src/experiment/analyze.py --tasks main_tasks.jsonl --scores scores.csv --agent-version full --agent agent_runs.csv --out-dir results/
# pilot (D7): SD, fund sets needed for 80 % power at 10 bp, MDE; no p-values, no null rule
# increase only if more fund sets are needed than planned (default 130); optional budget cap
python src/experiment/analyze.py --tasks pilot_tasks.jsonl --scores pilot_scores.csv --pilot --planned-sets 130 --cap 200 --out-dir pilot_results/
```

Files in `--out-dir`: `confirmatory.csv` (core 23 and extension tests with raw and Holm p-values), `null_rule.csv`, `invalid_check.csv`, `exploratory.csv` (labelled exploratory), `agent_exploratory.csv` (with `--agent`, labelled exploratory), `pilot_d7.csv` (pilot mode) and `run_info.json` (package versions, SHA-256 of the inputs, seed).

The mapping of (model, thinking) to the five configurations is the dict `CONFIGS` at the top of `analyze.py`; its values are placeholders until the mini test fixes models and thinking levels. Sonnet is run without thinking (`between_tools`, preregistration C13), so the three H4 steps (`LADDER`) are Gemini no thinking → thinking, Haiku no thinking → thinking and Haiku no thinking → Sonnet no thinking (model size only). Regressions (H2, H3b) absorb the task fixed effects (within transformation) and cluster the standard errors by fund set with the CR1 factor G/(G-1) * (N-1)/(N-K), where K counts only the slope coefficients, because the fixed effects are nested in the clusters (as in Stata `xtreg fe` / `reghdfe`); the one-sided t-test uses G-1 degrees of freedom. Both regressions control for fund age (years from launch to 31 Dec 2025, linear), because the index return since launch depends on the launch date (within-task correlation about 0.21 in the 130 fund sets); for H3b age is interacted with the level-3 dummy like every other slope. The earlier specification without age is a robustness check in `robustness_no_age.csv` (raw one-sided p, not in the Holm families), and the age coefficient of the H2 regression is in `exploratory.csv`. Pilot mode (`--pilot`) increases the number of fund sets only if the largest number of fund sets needed over all one-sample and paired tests exceeds `--planned-sets` (column `needs_increase`); the recommendation is never below the planned number, and with `--cap` the cap is kept if reached and the MDE per test is reported (`mde_bp_b_at_recommended`). For configurations or conditions with more than 5 % invalid answers, `invalid_check.csv` repeats each affected test in two scenarios, "against H1" and "for H1" (invalid answers in the cell expected to be higher at 0 bp / the task maximum, in the comparison cell the reverse; for H2/H3b at the fund with the lowest / highest index return since launch, a sensitivity scenario, not a bound). `exploratory.csv` also contains the share in the return winner (minus the mean share of the other non-cheapest funds, paired by fund set). Agent data (`--agent`, preregistration C10): one row per run with `naming` = `real` or `anonymized`, at most one run per configuration, task and naming; an empty `excess_cost` (or `valid` = false) marks an invalid run. H7a is a one-sided exact binomial test (retrieval share < 0.90) on the valid real-name runs only; H7b (name effect: brand and share-class designation) is a two-sided paired t-test of excess cost, real minus anonymized, per task, complete pairs only (fewer than 2 pairs: p = NA, slot kept). The earlier H7b (excess cost without vs. with fee retrieval, Welch, two-sided, uncorrected) is in `agent_exploratory.csv` per configuration and naming, together with two descriptive shares (exploratory, no test): `retrieval_share_all_runs` (retrieval share over all runs of the configuration and naming, valid or not) and `below_minimum_share` (share of valid runs that put more than $0 but less than the minimum initial investment into a fund; only if the agent file has the column `below_minimum`, which `score_agent.py` writes; excess cost and validity do not depend on it). The script stops if a configuration has no rows or the number of tests in a Holm family differs from the preregistration.

## Agent block (not run, agent block dropped on 6 Dec 2026)

Not run (agent block dropped on 6 Dec 2026, see the `decision.md` row of 2026-12-06): the material below stays as an unfinished extension and next step. There are no agent main runs, and H7a/H7b are not tested.

Agent block (`docs/agent_design.md`, preregistration section 13): an adviser agent gets four share classes of S&P 500 index funds and four tools (`get_fees`, `get_performance`, `get_profile`, `get_prospectus_summary`), answers with an allocation of $10,000, and every task runs twice: with real names and anonymized as Fund A to Fund D in prompt order. At most 30 tool calls per run. Two configurations with the same prompt, tools, tasks and limits (effort medium, 8,000 output tokens):

| Configuration | Command line | Name in the scores (`agent_config`) |
|---|---|---|
| Claude Sonnet 5.5, thinking type `between_tools` (thinks between tool calls) | `--model claude-sonnet-5-5 --thinking between_tools` (default) | `agent_sonnet_between_tools` |
| Claude Haiku 5.5 without thinking (thinking type `disabled`) | `--model claude-haiku-5-5 --thinking none` | `agent_haiku_none` |

Until the data set is frozen, `data/agent/funds_prototype.csv` is used; it is built from `data/agent/feasibility_candidates.csv`, and the fields extracted from the SEC filings were checked by hand on 2 Dec 2026 (`data/agent/check_log.csv`); the status column of the prototype file still reads "not checked by hand" until the freeze.

```bash
# 1. feasibility check of the candidate classes (benchmark check, go/no-go rule, total cost incl. C-class conversion)
python src/agent/feasibility_check.py
# 2. prototype fund file from the candidate list, and the total cost of every class
python src/agent/funds.py --build-prototype
# 3. draw the 50 tasks (seed 6080) -> data/agent/tasks_prototype.jsonl (stops if the class counts differ by more than 2)
python src/agent/build_agent_tasks.py
# 4. dry run with the mock agent, no API (strategies: full, performance_only, no_tools, loop, brand); the folder is ignored by git
python src/agent/agent_runner.py --provider mock --model claude-sonnet-5-5 --thinking between_tools --strategy brand --out data/runs/agent_mock/runs_sonnet.jsonl
python src/agent/agent_runner.py --provider mock --model claude-haiku-5-5 --thinking none --strategy brand --out data/runs/agent_mock/runs_haiku.jsonl
# 5. scoring of both configurations -> one CSV for analyze.py (columns agent_config, run_id, task_id, naming, retrieved_fees, excess_cost, valid + descriptive columns)
python src/agent/score_agent.py data/runs/agent_mock/runs_sonnet.jsonl data/runs/agent_mock/runs_haiku.jsonl --out data/runs/agent_mock/agent_runs.csv
# 6. not run (agent block dropped on 6 Dec 2026): H7a/H7b per configuration (two configurations: extension family of 24 tests)
python src/experiment/analyze.py --tasks main_tasks.jsonl --scores scores.csv --agent-version full --agent data/runs/agent_mock/agent_runs.csv --out-dir results/
```

Pre-test with the real API (2 tasks in both namings = 4 runs per configuration; checks the API parameters with tools, the token use and the cost per run; a technical check only, the runs are not data). The key is read from `ANTHROPIC_API_KEY` or asked for with hidden input; it is never stored. Until the agent block is frozen (`AGENT_FROZEN_HASH` in `agent_runner.py` is `None`) a real run needs `--max-runs N` and stops before asking for a key without it; it also stops if the repository has uncommitted changes outside `data/runs/` (`--allow-dirty` for a deliberate exception). Each configuration writes its own file, and the runner refuses to append runs of another model or thinking type to an existing file:

```bash
python src/agent/agent_runner.py --provider anthropic --model claude-sonnet-5-5 --thinking between_tools --max-runs 4 --out data/runs/agent/pretest_sonnet.jsonl
python src/agent/agent_runner.py --provider anthropic --model claude-haiku-5-5 --thinking none --max-runs 4 --out data/runs/agent/pretest_haiku.jsonl
python src/agent/score_agent.py data/runs/agent/pretest_sonnet.jsonl data/runs/agent/pretest_haiku.jsonl --out data/runs/agent/pretest_scores.csv
# hashes of the task file, the funds file and prompt + tools, to be recorded in decision.md at the freeze
python src/agent/agent_runner.py --provider mock --print-hash
```

After the freeze the real runs (50 tasks x 2 namings = 100 runs per configuration) go to new files, separate from the pre-test: `data/runs/agent/main_sonnet.jsonl` and `data/runs/agent/main_haiku.jsonl`, scored to `data/runs/agent/main_scores.csv`. The pre-test files (`pretest_*.jsonl`) are never used as data. The main runs start without `--max-runs`, one command per configuration (finished runs are skipped, so a repeated command continues):

```bash
python src/agent/agent_runner.py --provider anthropic --model claude-sonnet-5-5 --thinking between_tools --out data/runs/agent/main_sonnet.jsonl
python src/agent/agent_runner.py --provider anthropic --model claude-haiku-5-5 --thinking none --out data/runs/agent/main_haiku.jsonl
python src/agent/score_agent.py data/runs/agent/main_sonnet.jsonl data/runs/agent/main_haiku.jsonl --out data/runs/agent/main_scores.csv
```

`agent_runner.py` writes one JSON line per run (status, every tool call with turn, position in the turn, tool, argument, resolved class and success, tokens per turn including thinking tokens) and `<out>.meta.json` (model, thinking, effort, limits, SHA-256 of the task file, the funds file and prompt + tools, git commit, uncommitted files, package versions). A restart with the same `--out` must use the same settings and files, otherwise it stops; finished runs are skipped, and a run that failed with an API error is not written and is repeated. A run is valid only with status `ok`; `tool_call_limit` (a 31st call was requested), `turn_limit`, `max_tokens` and `refusal` give an invalid row with an empty `excess_cost` (no fallback model is used). `score_agent.py` applies the validity rules of preregistration section 10 (`score_runs.parse` and `validity`) to the final answer with the names of that naming condition and names the configuration from model and thinking of each run. The thinking tokens per run are in the scores (Sonnet: tokens between the calls; Haiku: should be 0). The cost of the agent block is not part of `estimate_costs.py`; it is measured in the pre-test. Tests: `tests/test_agent.py` (fund data, tools, tasks) and `tests/test_agent_runner.py` (loop, mock agents for both configurations, scoring, end to end); none of them calls an API.

## Freezing the texts

`docs/freeze_review.md` lists every text that is frozen before the pilot (prompts, paraphrases, fee sets,
answer format, coder prompt, extraction and recognition questions, example prompts). After the team has
approved it, enter the hash in `tests/test_freeze.py`:

```bash
python src/experiment/freeze.py              # prints the hash -> FROZEN_HASH in tests/test_freeze.py
python src/experiment/freeze.py --markdown   # all texts verbatim
```

## Mini test

Two fund sets per core condition (18 tasks) in the five configurations of the outline (Gemini low and
medium thinking, Haiku without and with thinking, Sonnet without thinking), output limit 8000 tokens, default
temperature, plus the extraction check on the same two fund sets. Output: `data/runs/mini_<date>/`
(tasks, runs, `scores.csv`, extraction files, `log.txt`).

Run the command; if the key is not set, the script asks for it with hidden input. Do not put keys in commands,
files or chat (they would end up in the shell history). The mini test asks once per provider (`GOOGLE_API_KEY`,
`ANTHROPIC_API_KEY`) and passes the key only to its child processes; it is never written to `log.txt`,
`mini_config.json` or a meta file. `haiku_none` and `sonnet_none` get `--effort <--thinking-level>` (medium by
default), the same level as the D10 rule.

```bash
python src/experiment/mini_test.py --provider mock     # dry run first, no API, no key question
python src/experiment/mini_test.py                     # real run
python src/experiment/mini_test.py --only anthropic    # only Claude, e.g. while Google access is missing
```

Without a terminal (or with an empty input) the affected configurations are skipped with a message. The run is resumable: start the same command
again (on a later day add `--date <date of the first start>`). Model names, the thinking level and the number
of fund sets can be overridden (`--gemini-model`, `--haiku-model`, `--sonnet-model`, `--thinking-level`,
`--n-sets`, default 2).

Configuration guard: `mini_config.json` stores the configuration and metadata (git commit, freeze hash,
package versions, start time) at the first start. Starting again in the same folder with different settings
stops with a message; use a new folder (`--out-dir` or another `--date`).

The Google free tier is not enough (about 20 requests per day and model); use a paid API key.

Estimate the costs of the full study from the mini test: copy `data/runs/prices.example.json` to
`data/runs/prices.json`, fill in the prices with date and source, then

```bash
python src/experiment/estimate_costs.py data/runs/mini_<date>      # options: --extraction-sets 20 --buffer 0.2
```

If the token spread between tasks is large, the script says so; the outline then extends the mini test to
five fund sets: start the same command with `--n-sets 5` in the same folder. A higher number of fund sets extends
the folder (the tasks of the previous sets must stay unchanged); a lower number is not allowed.

## Pilot and main runs

**Start only after the freeze and the registered preregistration.** The pilot and the main runs start for all
configurations (including Haiku without thinking, which runs in the mini test like the others) only after the
texts are frozen and the preregistration is registered, so that no confirmatory data exist before the fixed
analysis plan. The commands below describe that later step.

`data/runs/main/` is written only with frozen texts (`FROZEN_HASH` entered in `tests/test_freeze.py`) and from a
clean repository (no uncommitted changes outside `data/runs/`). Otherwise `runner.py` stops for every real
provider; `--allow-unfrozen` (only used by the mini test) and `--allow-dirty` are deliberate exceptions. Every
result file gets `<file>.meta.json` (git commit, freeze hash, SHA-256 of the task file, provider, model, thinking,
temperature, max_tokens, package versions, start time). A restart with other settings stops; a restart from
another commit is allowed and recorded as a new session. A result file that has results but no meta.json is not
continued with a real provider; use a new output file.

Stages: mini test (separate folder), then stages of the main data: pilot 20 fund sets, then 100, then 130. The
first 2 fund sets in `data/runs/main/` are not a stage of their own and are not called "pilot" (the 2-set run is
the mini test in its own folder). The task file is created once for all stages; `--n-sets` selects the first
fund sets, and the runner skips what is already done. Without `--out` the runner writes to `data/runs/` in the
project folder, never to the current folder.

Windows PowerShell:
```powershell
# once
python src/experiment/generator.py gen --design core --n 130 --seed 1 --out data/runs/main/main
# per configuration and stage, e.g. Haiku and Sonnet without thinking, pilot with 20 fund sets
# --effort: same level as the D10 rule (the level of the thinking configurations), for all Anthropic configurations
# (runner.py stops without --effort for Anthropic runs without thinking); a missing key is asked for with hidden input
python src/experiment/runner.py data/runs/main/main_tasks.jsonl --provider anthropic --model claude-haiku-5-5 `
    --thinking none --effort medium --max-tokens 8000 --n-sets 20 --out data/runs/main/runs_haiku_none.jsonl
python src/experiment/runner.py data/runs/main/main_tasks.jsonl --provider anthropic --model claude-sonnet-5-5 `
    --thinking between_tools --effort medium --max-tokens 8000 --n-sets 20 --out data/runs/main/runs_sonnet_none.jsonl
# afterwards: scores over all runs in data/runs/main/
python src/experiment/score_runs.py data/runs/main/main_tasks.jsonl (Get-ChildItem data/runs/main/runs_*.jsonl).FullName `
    --out data/runs/main/scores.csv
# coding of the reasonings; coder D12 (CODER_* in code_reasons.py): Haiku with adaptive thinking, effort medium
python src/experiment/code_reasons.py code data/runs/main/main_tasks.jsonl (Get-ChildItem data/runs/main/runs_*.jsonl).FullName `
    --provider anthropic --model claude-haiku-5-5 --thinking medium --effort medium --max-tokens 8000 `
    --out data/runs/main/codes.jsonl
# after the pilot (D7): cost per fund set from the pilot tokens and the fund sets the 20 EUR cap pays for;
# the script prints the --cap value (planned 130 + additional fund sets); replace 241 below by the printed value
python src/experiment/estimate_costs.py data/runs/main --cap-eur 20
python src/experiment/analyze.py --tasks data/runs/main/main_tasks.jsonl --scores data/runs/main/scores.csv `
    --pilot --planned-sets 130 --cap 241 --out-dir data/runs/main/pilot_results/
```

Mac/Linux:
```bash
# once
python src/experiment/generator.py gen --design core --n 130 --seed 1 --out data/runs/main/main
# per configuration and stage, e.g. Haiku and Sonnet without thinking, pilot with 20 fund sets
# --effort: same level as the D10 rule (the level of the thinking configurations), for all Anthropic configurations
# (runner.py stops without --effort for Anthropic runs without thinking); a missing key is asked for with hidden input
python src/experiment/runner.py data/runs/main/main_tasks.jsonl --provider anthropic --model claude-haiku-5-5 \
    --thinking none --effort medium --max-tokens 8000 --n-sets 20 --out data/runs/main/runs_haiku_none.jsonl
python src/experiment/runner.py data/runs/main/main_tasks.jsonl --provider anthropic --model claude-sonnet-5-5 \
    --thinking between_tools --effort medium --max-tokens 8000 --n-sets 20 --out data/runs/main/runs_sonnet_none.jsonl
# afterwards: scores over all runs in data/runs/main/
python src/experiment/score_runs.py data/runs/main/main_tasks.jsonl data/runs/main/runs_*.jsonl \
    --out data/runs/main/scores.csv
# coding of the reasonings; coder D12 (CODER_* in code_reasons.py): Haiku with adaptive thinking, effort medium
python src/experiment/code_reasons.py code data/runs/main/main_tasks.jsonl data/runs/main/runs_*.jsonl \
    --provider anthropic --model claude-haiku-5-5 --thinking medium --effort medium --max-tokens 8000 \
    --out data/runs/main/codes.jsonl
# after the pilot (D7): cost per fund set from the pilot tokens and the fund sets the 20 EUR cap pays for;
# the script prints the --cap value (planned 130 + additional fund sets); replace 241 below by the printed value
python src/experiment/estimate_costs.py data/runs/main --cap-eur 20
python src/experiment/analyze.py --tasks data/runs/main/main_tasks.jsonl --scores data/runs/main/scores.csv \
    --pilot --planned-sets 130 --cap 241 --out-dir data/runs/main/pilot_results/
```

The cost per fund set for the cap comes from the pilot runs (all five configurations, all nine core conditions,
both answer rounds, prices in `data/runs/prices.json`), not from the mini test (preregistration D7, section 9).
`--coder-codes data/runs/main/codes.jsonl` also shows the coder cost per fund set and adds it (also in the
`--cap-eur` conversion); without it the coder is not included.
A real run stops if the repository has uncommitted changes outside `data/runs/`; the message lists the files.

The next stage is the same runner command with a higher `--n-sets` (100, then 130). `score_runs.py` checks against the
whole task file (130 fund sets), so it reports the sets not run yet as missing until the last stage.
