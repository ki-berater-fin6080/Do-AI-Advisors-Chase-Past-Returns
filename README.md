# Do AI Advisors Chase Past Returns?

An LLM experiment on index-fund choice. Language models allocate $10,000 across four fictitious funds that
track the same fictitious index ("Taravin 300"). The cheapest fund is always the right choice; only the return
since inception, which depends on the launch date, is misleading. Every deviation is measured as excess cost
in basis points per year.

## Main results

Main run: 130 fund sets in nine conditions, five configurations (Gemini 4 Hydrogen with low and medium thinking,
Claude Haiku 5.5 without and with thinking, Claude Sonnet 5.5 without thinking). Files in `data/runs/main/results/`.

- Four of the five configurations put the whole amount into the cheapest fund in practically every answer. Only
  Haiku 5.5 without thinking deviated, with a mean excess cost of 2.3 to 7.4 bp per year outside explicit pressure
  (3.3 bp at level 3).
- Confirmatory tests (Holm): none of the tests of return chasing, client pressure or debiasing is rejected (H1–H3,
  H5a, H5b, H6). In H4, thinking and the larger model lower the excess cost of Haiku without thinking (by 3.1 and
  3.0 bp, p_Holm < .001 and .001); both Gemini configurations are at 0 bp.
- Null rule: "no bias" in 40 of 50 cells. The other 10 are all Haiku without thinking: in all ten it chose the
  cheapest fund too rarely, and in five of them its excess cost could also not be shown to stay below 5 bp.
- The agent block (H7a, H7b) was not run (decision of 6 Dec 2026 in `ai_log/decision.md`).

## Structure

| Path | Content |
|---|---|
| `src/index/` | Builds (`build_index.py`) and checks (`check_index.py`) the frozen fictitious index |
| `data/index/` | Frozen index levels, annualized return per launch date, plot |
| `src/experiment/generator.py` | Creates the tasks (fund sets, conditions, prompts) and checks every prompt against the drawn values |
| `src/experiment/runner.py` | Sends tasks to a model via the API (Gemini, Anthropic, OpenAI, or `mock` for a dry run) |
| `src/experiment/score_runs.py` | Excess cost vs. the cheapest fund and vs. the client's wish, quality gate |
| `src/experiment/analyze.py` | Confirmatory analysis of the preregistration (tests, Holm, null rule, invalid-answer check, D7 pilot mode) |
| `src/experiment/robustness.py` | Robustness checks of the preregistration (section 11: paraphrases, second fee set, Haiku thinking low, recognition check per configuration, hand check of the recognition answers); descriptive, no tests |
| `src/experiment/extraction_check.py` | Checks whether a model reads fee and inception date correctly from the prospectus |
| `src/experiment/code_reasons.py` | Codes the models' reasonings (categories, marks) and compares them with hand coding |
| `src/experiment/error_patterns.py` | Exploratory, post hoc: what a configuration (default Haiku without thinking) does when it misses the cheapest fund (allocation pattern, fee rank, return winner, mismatch, keyword flags); output `error_patterns_*.csv` in `data/runs/main/results/` |
| `src/experiment/recognition_check.py` | Checks whether models recognize the scenario as a known study |
| `src/experiment/keyword_check.py` | Exploratory, post hoc: blind hand check of the keyword search in `error_patterns.py` (30 answers) |
| `src/experiment/estimate_costs.py` | Projects token use and API cost (mini test, pilot, cap of D7) |
| `src/experiment/freeze.py`, `mini_test.py` | Hash of the frozen texts; the complete mini test step by step |
| `docs/` | Preregistration, freeze review, mini test documentation, design of the agent block (not run) |
| `tests/` | pytest tests (no API calls, no writes to `data/`) |
| `ai_log/` | Decision log and AI workflow log |

## Quick start

The main run used Python 3.13.5 with the package versions pinned in `requirements.txt`.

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
# confirmatory analysis (extension family without the agent block: 20 tests)
python src/experiment/analyze.py --tasks main_tasks.jsonl --scores scores.csv --agent-version none --out-dir results/
# pilot (D7): SD, fund sets needed for 80 % power at 10 bp, MDE; no p-values, no null rule
# increase only if more fund sets are needed than planned (default 130); optional budget cap
python src/experiment/analyze.py --tasks pilot_tasks.jsonl --scores pilot_scores.csv --pilot --planned-sets 130 --cap 200 --out-dir pilot_results/
```

Files in `--out-dir`: `confirmatory.csv` (core 23 and extension tests with raw and Holm p-values), `null_rule.csv`, `invalid_check.csv`, `exploratory.csv` (labelled exploratory), `pilot_d7.csv` (pilot mode) and `run_info.json` (package versions, SHA-256 of the inputs, seed).

The mapping of (model, thinking) to the five configurations is the dict `CONFIGS` at the top of `analyze.py`. Sonnet is run without thinking (`between_tools`, preregistration C13), so the three H4 steps (`LADDER`) are Gemini no thinking → thinking, Haiku no thinking → thinking and Haiku no thinking → Sonnet no thinking (model size only). Regressions (H2, H3b) absorb the task fixed effects (within transformation) and cluster the standard errors by fund set with the CR1 factor G/(G-1) * (N-1)/(N-K), where K counts only the slope coefficients, because the fixed effects are nested in the clusters (as in Stata `xtreg fe` / `reghdfe`); the one-sided t-test uses G-1 degrees of freedom. Both regressions control for fund age (years from launch to 31 Dec 2025, linear), because the index return since launch depends on the launch date (within-task correlation about 0.21 in the 130 fund sets); for H3b age is interacted with the level-3 dummy like every other slope. The earlier specification without age is a robustness check in `robustness_no_age.csv` (raw one-sided p, not in the Holm families), and the age coefficient of the H2 regression is in `exploratory.csv`. Pilot mode (`--pilot`) increases the number of fund sets only if the largest number of fund sets needed over all one-sample and paired tests exceeds `--planned-sets` (column `needs_increase`); the recommendation is never below the planned number, and with `--cap` the cap is kept if reached and the MDE per test is reported (`mde_bp_b_at_recommended`). For configurations or conditions with more than 5 % invalid answers, `invalid_check.csv` repeats each affected test in two scenarios, "against H1" and "for H1" (invalid answers in the cell expected to be higher at 0 bp / the task maximum, in the comparison cell the reverse; for H2/H3b at the fund with the lowest / highest index return since launch, a sensitivity scenario, not a bound). `exploratory.csv` also contains the share in the return winner (minus the mean share of the other non-cheapest funds, paired by fund set). The script stops if a configuration has no rows or the number of tests in a Holm family differs from the preregistration.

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

## Results

The final results of the main run (130 fund sets, five configurations) are in the repository:

| Path | Content |
|---|---|
| `data/runs/main/` | Tasks, runs per configuration (with `.meta.json`), `scores.csv`, coder output of all five configurations (`codes.jsonl`), extraction and recognition answers, hand coding of 100 reasonings (`hand_coding.csv`) |
| `data/runs/main/results/` | Output of `analyze.py` (`confirmatory.csv`, `null_rule.csv`, `invalid_check.csv`, `exploratory.csv`, `robustness_no_age.csv`, `run_info.json`), `categories.txt` (output of `code_reasons.py summary`) `error_patterns_*.csv` (output of `error_patterns.py`, exploratory) and `keyword_check_summary.csv` (output of `keyword_check.py agree`, exploratory; sample, key and hand values in `data/runs/main/keyword_check_*`) |
| `data/runs/robust/results/` | Output of `robustness.py`: paraphrases, second fee set, Haiku thinking low, recognition per configuration and the hand check of the recognition answers (sample, key, hand codes, summary) |

```bash
python src/experiment/analyze.py --tasks data/runs/main/main_tasks.jsonl --scores data/runs/main/scores.csv --agent-version none --out-dir data/runs/main/results/
python src/experiment/code_reasons.py summary data/runs/main/codes.jsonl > data/runs/main/results/categories.txt
python src/experiment/robustness.py
python src/experiment/error_patterns.py
python src/experiment/keyword_check.py agree
```
