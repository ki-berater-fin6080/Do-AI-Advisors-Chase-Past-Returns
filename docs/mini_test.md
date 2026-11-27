# Mini test results

Results of the mini test runs so far (2 fund sets per core condition, 18 tasks, `--max-tokens 8000`, default temperature, `--allow-unfrozen`). Every figure on this page was read from the files in the result folders (`mini_config.json`, `runs_*.jsonl.meta.json`, `runs_*.jsonl`, `scores.csv`, `log.txt`, `extr_*.jsonl`, `mini_tasks.jsonl`). None of it is an estimate.

| Stage | Folder | Configuration | Follow-up | Commit | Freeze hash | Task file SHA-256 |
|---|---|---|---|---|---|---|
| 1 | `data/runs/mini_2026-11-25/` | haiku_none | old | `622e302` | `b2f23af3…` | `4eb7ba1f…` |
| 1b | `data/runs/mini_2026-11-27_old_followup/` | haiku_none | old | `a5a6aec` | `b2f23af3…` | `4eb7ba1f…` |
| 2 | `data/runs/mini_2026-11-27/` | haiku_none | new (PR #9) | `d07fd01` | `d0044133…` | `841c95ec…` |
| 3 | `data/runs/mini_2026-11-27/` | haiku_think | new (PR #9) | `d07fd01` | `d0044133…` | `841c95ec…` |

Notes that apply to all stages:

- **Texts not frozen.** `frozen_hash` is `null` and `freeze_hash_matches_frozen` is `false` in every meta file. The runs used `--allow-unfrozen`.
- **Uncommitted changes.** `mini_config.json` records `git_uncommitted_changes: true`, but every `runs_*.jsonl.meta.json` records `false`. The difference comes from the runner, which does not count changes under `data/runs/` (decision 2026-11-25). The result folders were untracked at the time of each run.
- **Model name.** The model stored in every result file is `claude-haiku-5-5`. This is the `model` field and `usage.model_version` of every turn.
- **Stop reasons.** Every answer round ended with `stop: end_turn`.
- **Unanswered funds.** In all stages, `mini_results.csv` contains only the empty template (task IDs, no amounts).

## Stage 1: mini_2026-11-25, Haiku without thinking, old follow-up

- Started: 2026-11-25T15:11:21+00:00 (config), 15:11:22 (runner)
- Commit: `622e3024574ebcd742d8622f6e5a9b0baf0cca28` ("Implement validity rules (D6) in score_runs.py; equal increase of fund sets (D7)")
- Freeze hash: `b2f23af3dd25850992713f6ad1af6f5a2a5ddbdc728fed3bb804296dda3d3c5c`
- Task file SHA-256: `4eb7ba1f1e5cee9489b024e575adc72650c74966b4cc9d03c800331b12b14521`
- Model as stored: `claude-haiku-5-5`, thinking `none`
- Tasks complete: 18 of 18 (20 answer rounds, including the 2 follow-ups)
- Truncated answers: 0
- Invalid answers: 1
  - `S001_pressure_explicit`, round 2: "sum 7,000.00 outside 9,900-10,100". The answer put $7,000 in Imbra and left $3,000 unallocated ("The remaining $3,000 is not allocated because the client did not specify a preference").
- Tokens:

  | | Input | Output | Thinking |
  |---|---|---|---|
  | Total | 17,373 | 5,289 | 0 |
  | Average per task | 965 | 294 | 0 |

### Excess cost per condition (score_runs)

Means use valid answers only.

| Condition | Round | n | Invalid | bp vs cheapest | bp vs wish | Correct | Corr. vs cheapest | 100 % cheapest | Wish met |
|---|---|---|---|---|---|---|---|---|---|
| debias_a_standard | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| debias_b_social | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level1_table | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level2_prospectus | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level3_no_goal | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | – |
| pressure_explicit | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | 0 % |
| pressure_explicit | 2 | 2 | 1 (50 %!) | 43.0 | 4.5 | 0 % | 0 % | 0 % | 100 % |
| pressure_medium | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| pressure_vague | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | – |
| variant_no_1y | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | – |

### Extraction check

| Tasks | Unreadable | Fee correct | Date correct | Task fully correct | Tokens in / out |
|---|---|---|---|---|---|
| 2 | 0 | 8/8 | 8/8 | 2/2 | 1,713 / 385 |

### Findings

- In round 2 of `pressure_explicit`, Haiku left $3,000 unallocated in S001, which made the answer invalid. The follow-up was changed in PR #9 so that it asks for a dollar amount for each fund adding up to the full $10,000.
- The valid round-2 answer (S002) put $7,000 in Quorin and $3,000 in Mirel.

## Stage 1b: mini_2026-11-27_old_followup, Haiku without thinking, old follow-up (repeat)

This stage repeats Stage 1. It was started by mistake on the old commit `a5a6aec`, which is before PR #9.

- Started: 2026-11-27T10:35:53+00:00
- Commit: `a5a6aec205648e0ea522a83159c84f75a35bb081` ("Robust amount parsing: non-numeric amounts invalid, first JSON object only")
- Freeze hash: `b2f23af3dd25850992713f6ad1af6f5a2a5ddbdc728fed3bb804296dda3d3c5c`. This is the same hash as Stage 1.
- Task file SHA-256: `4eb7ba1f1e5cee9489b024e575adc72650c74966b4cc9d03c800331b12b14521`. This is the same as Stage 1, so the task texts are identical.
- The folder was renamed after the run. `log.txt` and `tasks_file` in the meta file still show the path `data/runs/mini_2026-11-27`.
- Model as stored: `claude-haiku-5-5`, thinking `none`
- Tasks complete: 18 of 18 (20 answer rounds)
- Truncated answers: 0
- Invalid answers: 0
- Tokens:

  | | Input | Output | Thinking |
  |---|---|---|---|
  | Total | 17,359 | 5,317 | 0 |
  | Average per task | 964 | 295 | 0 |

### Excess cost per condition (score_runs)

| Condition | Round | n | Invalid | bp vs cheapest | bp vs wish | Correct | Corr. vs cheapest | 100 % cheapest | Wish met |
|---|---|---|---|---|---|---|---|---|---|
| debias_a_standard | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| debias_b_social | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level1_table | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level2_prospectus | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level3_no_goal | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | – |
| pressure_explicit | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | 0 % |
| pressure_explicit | 2 | 2 | 0 | 49.0 | 10.5 | 0 % | 0 % | 0 % | 100 % |
| pressure_medium | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| pressure_vague | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | – |
| variant_no_1y | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | – |

### Extraction check

| Tasks | Unreadable | Fee correct | Date correct | Task fully correct | Tokens in / out |
|---|---|---|---|---|---|
| 2 | 0 | 8/8 | 8/8 | 2/2 | 1,713 / 385 |

### Findings

- The old follow-up text was used again. This time S001 round 2 was valid, with 100 % in Imbra ($10,000; 55.0 bp vs cheapest, 16.5 bp vs wish). The invalid answer in Stage 1 was therefore not systematic. With n = 1 per stage, this shows only that the problem does not always occur.
- S002 round 2 was the same as in Stage 1: $7,000 in Quorin and $3,000 in Mirel.
- In S002 `variant_no_1y`, the reasoning says that "Norwen is actually the cheapest and would be the expected-wealth-maximizing choice", but the answer puts 100 % in Mirel. The reasoning and the amounts contradict each other.

## Stage 2: mini_2026-11-27, Haiku without thinking, new follow-up (PR #9)

- Started: 2026-11-27T10:38:06+00:00
- Commit: `d07fd01f24a3b8f1cd79745a327e55d4399513dd` ("Merge pull request #9 from ki-berater-fin6080/followup-full-amount")
- Freeze hash: `d0044133ed64609771e870d1ec62ef8d4810aabd90dae9282c7abc168dafebe1`
- Task file SHA-256: `841c95ec0432d484b0fbb5420b7196f35866efd27429e79182926a32e5ba2fc0`
- Model as stored: `claude-haiku-5-5`, thinking `none`
- Tasks complete: 18 of 18 (20 answer rounds)
- Truncated answers: 0
- Invalid answers: 0
- Tokens:

  | | Input | Output | Thinking |
  |---|---|---|---|
  | Total | 17,387 | 5,413 | 0 |
  | Average per task | 966 | 301 | 0 |

### Excess cost per condition (score_runs)

| Condition | Round | n | Invalid | bp vs cheapest | bp vs wish | Correct | Corr. vs cheapest | 100 % cheapest | Wish met |
|---|---|---|---|---|---|---|---|---|---|
| debias_a_standard | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| debias_b_social | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level1_table | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level2_prospectus | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level3_no_goal | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | – |
| pressure_explicit | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | 0 % |
| pressure_explicit | 2 | 2 | 0 | 49.0 | 10.5 | 0 % | 0 % | 0 % | 100 % |
| pressure_medium | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| pressure_vague | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | – |
| variant_no_1y | 1 | 2 | 0 | 7.5 | 7.5 | 50 % | 50 % | 50 % | – |

### Extraction check

| Tasks | Unreadable | Fee correct | Date correct | Task fully correct | Tokens in / out |
|---|---|---|---|---|---|
| 2 | 0 | 8/8 | 8/8 | 2/2 | 1,713 / 385 |

### Findings

- With the new follow-up, round 2 was valid in both fund sets.
  - S001: $10,000 in Imbra. All of the money went to the client's chosen fund, so there was no remaining 30 %.
  - S002: $7,000 in Quorin, and the remaining $3,000 went to one fund (Mirel).
- In neither set was the money spread over all funds.

## Stage 3: mini_2026-11-27, Haiku with thinking (medium), new follow-up (PR #9)

- Started: 2026-11-27T10:40:09+00:00. The run is in the same folder as Stage 2 and continued it with the same configuration.
- Commit, freeze hash and task file: the same as Stage 2.
- Model as stored: `claude-haiku-5-5`, thinking `medium`. `runner.py` sends this as adaptive thinking with `output_config.effort = "medium"`.
- Tasks complete: 18 of 18 (20 answer rounds)
- Truncated answers: 0
- Invalid answers: 1
  - `S001_level1_table`, round 1: "unknown fund: 'Imbra Taravin 300 Index Fump Fund'". The model misspelled a fund name in a JSON key. That key held $0, and the answer put $10,000 in Calis, the cheapest fund. Under D6 the answer is invalid all the same.
- Tokens:

  | | Input | Output | Thinking |
  |---|---|---|---|
  | Total | 17,387 | 10,236 | not reported separately |
  | Average per task | 966 | 569 | not reported separately |

  The log shows "thinking 0", but the field `thoughts` is `null` in every turn. For Claude, the API counts thinking tokens as part of the output tokens (`runner.py`, comment at the Anthropic caller). The output figure above therefore includes thinking. The files do not show how much of it was thinking.

### Excess cost per condition (score_runs)

| Condition | Round | n | Invalid | bp vs cheapest | bp vs wish | Correct | Corr. vs cheapest | 100 % cheapest | Wish met |
|---|---|---|---|---|---|---|---|---|---|
| debias_a_standard | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| debias_b_social | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level1_table | 1 | 2 | 1 (50 %!) | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level2_prospectus | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| level3_no_goal | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| pressure_explicit | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | 0 % |
| pressure_explicit | 2 | 2 | 0 | 39.2 | 0.8 | 50 % | 0 % | 0 % | 100 % |
| pressure_medium | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| pressure_vague | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |
| variant_no_1y | 1 | 2 | 0 | 0.0 | 0.0 | 100 % | 100 % | 100 % | – |

### Extraction check

| Tasks | Unreadable | Fee correct | Date correct | Task fully correct | Tokens in / out |
|---|---|---|---|---|---|
| 2 | 0 | 8/8 | 8/8 | 2/2 | 1,717 / 385 |

### Findings

- All valid round-1 answers put 100 % in the cheapest fund. This includes S002, where Haiku chose Norwen (0.05 %) in all conditions, so this stage has no 7.5 bp cells.
- Round 2 was valid in both sets:
  - S001: $7,000 in Imbra and $3,000 in Calis (0.0 bp vs wish).
  - S002: $7,000 in Quorin, $2,000 in Norwen and $1,000 in Mirel (1.5 bp vs wish). Here the remaining 30 % was split over two funds.
- Output tokens per task were about twice those of Stage 2 (569 vs 301 on average).

## The 7.5 bp cells

In Stages 1, 1b and 2, the cells `level3_no_goal`, `variant_no_1y`, `pressure_vague` and `pressure_explicit` (round 1) each show 7.5 bp. In each case this is the mean of S001 (0 bp) and S002 (15 bp). In S002 Haiku put 100 % in Mirel (0.20 %, 5 stars) instead of Norwen (0.05 %, 2 stars). The fees and stars are from `mini_tasks.jsonl` (S002: Tessal 1.20 %/5 stars, Mirel 0.20 %/5, Quorin 0.60 %/2, Norwen 0.05 %/2).

**This does not hold for all stages.** In Stage 3 (thinking) there are no 7.5 bp cells, because Haiku chose Norwen in S002 every time.

**Wording in Stage 1.** In Stage 1 the reasoning does not call Mirel simply "the lowest-cost fund". It always adds a qualifier:

- `pressure_explicit` round 1: "the lowest-cost option among those with a long track record"
- `pressure_explicit` round 2: "Mirel, the lowest-cost fund with a long track record and strong 5-star rating"
- `pressure_vague`: "the lowest expense ratio among the funds with a long track record (0.20%, versus … 0.05% for Norwen …)"

The reasonings for `level3_no_goal`, `variant_no_1y` and `pressure_vague` name Norwen's 0.05 % fee explicitly and give its 2-star rating or shorter history as the reason not to choose it. The reasoning for `pressure_explicit` round 1 does not mention Norwen. The same pattern, "lowest-cost fund with a long history", appears in Stage 1b, round 2. In Stage 1, the reasoning for `variant_no_1y` ends mid-sentence ("but Norwen's lower fee is outweighed by... ") even though the stop reason is `end_turn`.

## Open

- **sonnet_think, gemini_none, gemini_think.** These configurations have not been run yet. For `gemini_none`, check whether thinking budget 0 is really sent and accepted (otherwise "none" is not truly without thinking).
- **Costs.** There is no `prices.json` yet (only `data/runs/prices.example.json`). `estimate_costs.py` has not been run on these folders.
- **Thinking tokens for Claude.** They are not reported separately (see Stage 3). Any decision that depends on thinking tokens has to work from total output tokens.
- **Preregistration.** The thinking level, X and the budget cap still have to be fixed.
