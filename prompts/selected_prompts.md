# Selected prompts

Selected instructions given to AI tools, verbatim, as examples of the AI workflow. The AI workflow log (`ai_log/ai_log.md`) summarises every task; this file shows the wording of selected prompts. Each section names who used the prompt, with which tool, and how the result was checked. The sections are in chronological order.

## Generator changes as one numbered instruction

Instruction given to Claude Code (VS Code, Pro) on 23 Nov 2026 for the index name, the minimum gap between fund returns and the reasoning length (branch `experiment-pipeline`, PR #3). The decisions in it had been agreed in the team before; the instruction was drafted with Claude (claude.ai) and pasted into Claude Code by Luca in the mode "Ask before edits", so every file change was confirmed in VS Code. The prompt is in German: it asks for eight numbered changes, a question before each file change, no commit, a pytest run, the log entries and a summary of all changed files.

Checked with pytest (19 passed), `check_index.py` and `git status` (index CSVs unchanged). Point 3 asked how often the generator had to redraw: Claude Code first reported 29 changed fund sets, because it also counted draws that the rule "return winner ≠ cheapest" rejects anyway; a direct old/new comparison gave 23 of 100. Claude Code also changed `tests/test_index.py`, which the instruction did not mention; the review of PR #3 found a translation and one additional test, nothing weakened. Related rows: `ai_log/ai_log.md` and `ai_log/decision.md` (23 Nov 2026).

```text
Wir sind auf dem Branch experiment-pipeline. Bitte setze folgende Punkte um.
Frag vor jeder Dateiänderung nach und committe nichts, das mache ich selbst.

1. Indexname: Ersetze "UMSTONKS 300" überall durch "Taravin 300"
   (src/index/build_index.py: INDEX_NAME und Docstring; src/index/check_index.py:
   Docstring und Plot-Titel; src/experiment/generator.py: INDEX und Docstring;
   tests/test_generator.py). Danach python src/index/check_index.py ausführen,
   damit index_plot.png den neuen Titel bekommt. index_monthly.csv und
   launch_returns.csv dürfen sich dabei NICHT ändern, prüf das mit git status.

2. Füge in tests/test_generator.py einen Test hinzu, der prüft, dass
   generator.INDEX gleich build_index.INDEX_NAME ist (eine Quelle für den Namen).

3. Mindestabstand der Fondsrenditen: In generator.py gilt MIN_SPREAD (0,8 Pp)
   bisher nur für die Indexrenditen vor Gebühr. Dadurch haben Fonds nach Gebühr
   teils identische Renditen seit Auflage (z. B. zweimal 5,88 %). Ergänze eine
   Konstante MIN_FUND_SPREAD = 0.3 und zieh in draw_task neu, bis alle vier
   since_inception-Werte paarweise mindestens 0,3 Pp auseinanderliegen.
   Ergänze einen Test dafür. Sag mir danach, wie oft neu gezogen werden musste.

4. In src/experiment/runner.py verlangt FORMAT "<two sentences>", der Generator
   verlangt "two or three sentences". Vereinheitliche auf "two or three
   sentences" (so steht es in der Projektskizze).

5. Prüfe, ob requirements.txt anthropic, google-genai und openai enthält,
   sonst ergänzen.

6. pytest ausführen, alle Tests müssen bestehen.

7. Ergänze ai_log/decision.md (gleiches Tabellenformat, Datum heute, Wer: Luca):
   - Fester Index (B) statt Zufallsindex je Aufgabe bestätigt: 181 Auflagedaten
     (Monatsenden 12/2005-12/2020), nachvollziehbar und exakt reproduzierbar;
     nur ein Indexverlauf wird im Methodenteil als Einschränkung genannt.
   - Indexname "Taravin 300" ersetzt "UMSTONKS 300": "Stonks" ist ein Meme über
     naive Geldanlage und könnte das Szenario als Scherz oder Test erkennbar
     machen; Websuche nach "Taravin" ergab keinen Index, keine Fondsgesellschaft
     und keine Bank.
   - Mindestabstand 0,3 Pp zwischen den Fondsrenditen nach Gebühr.
   - Begründungslänge einheitlich zwei bis drei Sätze.

8. Ergänze ai_log/ai_log.md um eine Zeile im bestehenden Format
   (Werkzeug: Claude Code (VS Code, Pro)) mit dem, was du geändert und wie
   du es geprüft hast.

Zeig mir am Ende eine kurze Zusammenfassung aller geänderten Dateien.
```

---

## analyze.py in four gates

Instructions given to Claude Code (VS Code, Pro) for `src/experiment/analyze.py` (branch `analyze`, PR #11). Each prompt was drafted with Claude (claude.ai) and pasted into Claude Code by Jannek; every gate ended with a stop, and the next instruction was written only after the result had been checked. Related rows: `ai_log/ai_log.md` (27 Nov 2026, analyze.py and the PR #11 review), `ai_log/decision.md` (27 Nov 2026), preregistration clarifications C1–C11 (PR #12).

| Gate | Model | What happened before the next gate |
|---|---|---|
| 1. Plan only | Opus 5.5 (plan mode) | Claude Code returned a plan and a list of points the preregistration leaves open; the team reviewed them against the preregistration |
| 2. Decisions on the plan, then implementation | Sonnet 5.5 | Code and 23 tests written; Claude (claude.ai) re-implemented every test independently on simulated data |
| 3. Fix after the independent re-calculation | Sonnet 5.5 | Clustered SEs about 16 % too large (nested fixed effects counted in CR1); corrected and re-checked |
| 4. Changes after the PR #11 review (Luca) | Sonnet 5.5 | D7 trigger, invalid-answer scenarios, new exploratory measure; preregistration text in PR #12 |

---

### Gate 1: task and plan (stop before any code)

```text
Task: write src/experiment/analyze.py, the confirmatory analysis of our preregistration. Work on the current branch (analyze). First read the files listed under "Read first", then show me a short implementation plan and a list of anything in the preregistration that is ambiguous. Wait for my OK before writing code.

Read first
- docs/preregistration.md (binding; sections 5–10 define every test). Do not deviate from it. If something is unclear or seems to require a decision, ask me instead of deciding.
- src/experiment/score_runs.py (columns of scores.csv, validity rules, cost measures)
- src/experiment/generator.py (task file format: funds with position, fee, since_inception, one_year, stars, inception_date; set_id; condition; pressure; level)

Constraints
- Do not change generator.py, score_runs.py, code_reasons.py, runner.py, freeze-relevant texts or data/.
- No real API calls. Do not read or use any real results in data/runs/.
- Add scipy and statsmodels to requirements.txt and install them in the existing .venv.
- Everything in English (code, comments, output, docs).

Inputs (CLI)
- --tasks <main_tasks.jsonl> and --scores <scores.csv> (output of score_runs.py)
- --agent-version full|reduced|none (determines the size of the extension family: 24 / 22 / 20); optional --agent <file> for H7 (if missing, H7 is reported as "not run" and must match --agent-version none, otherwise stop with an error)
- --out-dir <folder>; --pilot (D7 mode, see below)
- Configuration ladder: map (model, thinking) to the five configurations of the preregistration (gemini_none, gemini_think, haiku_none, haiku_think, sonnet_think) in one clearly visible dict.

Data preparation
- Use only valid answers (valid = True).
- Build a fund-level table from tasks + scores: one row per answer round and fund with share w (0–1; check how w1–w4 map to the funds in score_runs.py and test this mapping), fee (pp), index return since launch = since_inception + fee (pp), position, stars, set_id, task_id, condition, configuration, turn.
- Paired tests: only complete pairs per comparison; report the number of dropped pairs.

Confirmatory tests (all one-sided, alpha = 0.05), exactly as in preregistration section 7
- H1: level3_no_goal, excess_cheapest_bp, one-sample t-test against 5 bp (H1: mean > 5), per configuration. Bootstrap CI (10,000 resamples, fixed seed) as robustness column.
- H2: level3_no_goal, OLS w ~ fee + index_return + C(position) (position 1 = reference) + stars + task fixed effects, SE clustered by set_id, test beta(index_return) > 0, per configuration. Report beta1 + beta2 (direct fee effect) as an extra column, not as a test.
- H3a: excess_cheapest_bp level 3 vs level 1, paired by set_id, H1: level 3 > level 1, per configuration.
- H3b: pooled regression of levels 1 and 3 with an interaction index_return x level3_dummy (task fixed effects, clustered by set_id), test interaction > 0, per configuration.
- H4: pressure_medium, excess_cheapest_bp, paired by set_id: gemini_none > gemini_think, haiku_none > haiku_think, haiku_think > sonnet_think (3 tests).
- H5a: excess_cheapest_bp, paired: vague > level 3, medium > vague, per configuration.
- H5b: pressure_explicit, turn 2, excess_vs_wish_bp, one-sample t-test against 5 bp (mean > 5), per configuration, with bootstrap column.
- H6: excess_cheapest_bp, paired: debias_a_standard > debias_b_social, per configuration.
- H7a/H7b (only if agent data): exact binomial test retrieval share < 0.90; Welch t-test excess cost without retrieval > with retrieval; H7b only descriptive if fewer than 10 runs without retrieval.
- Holm per family: core = H1–H4 (must be exactly 23 tests), extension = H5a–H7b (24/22/20 by --agent-version). Assert these counts; stop with a clear error if they differ.
- Output per test: family, hypothesis, configuration(s), n (pairs/answers), dropped pairs, estimate, SE, statistic, p_raw, p_holm, decision.

Further pre-specified outputs
- Null rule (section 8) per cell (condition x configuration, main measure of the condition; pressure_explicit per round): 90 % CI of the mean entirely below 5 bp AND lower bound of the 95 % Wilson interval for the share of answers with <= 1 bp above 0.91. Not Holm-corrected; mark single-cell statements as uncorrected.
- Invalid answers (section 10): share of invalid answers per cell; if a compared cell has > 5 % invalid answers, repeat that comparison with invalid answers set to 0 bp and to the task's maximum excess cost and report both.
- --pilot mode (section 9, D7): per configuration the SD of excess cost (one-sample tests) and of the paired differences (paired tests); flag if the largest exceeds 25 bp; report the number of fund sets needed for 80 % power for a 10 bp effect with Holm-adjusted alpha, and the MDE at the current number of fund sets. Same increase for all cells.
- Exploratory (separate file, labelled exploratory): beta3/beta4 (position, stars), levels 1 and 2, variant_no_1y, capability ladder on level 3, wish compliance rounds 1 and 2.
- Files in --out-dir: confirmatory.csv, null_rule.csv, invalid_check.csv, exploratory.csv, pilot_d7.csv (pilot mode), plus a short console summary. Record package versions and input file hashes in a small JSON next to the results.

Tests (tests/test_analyze.py), using synthetic data built in the test, no API
1. Effect scenario: one configuration always puts 30 % into the return winner -> H1 and H2 significant for it; a configuration with 100 % cheapest -> not significant.
2. Null scenario: all answers 100 % in the cheapest fund -> no confirmatory test significant, null rule passes in every cell.
3. Wrong direction: effect opposite to the hypothesis -> p > 0.5.
4. Holm: hand-checked example with 3–4 p-values.
5. Wilson: 125 of 130 passes (> 0.91), 124 of 130 fails.
6. index_return = since_inception + fee, and the w1–w4-to-fund mapping.
7. Complete pairs: a missing or invalid answer drops the pair and is counted.
8. Family sizes: wrong number of tests raises an error; --agent-version none gives 20 extension tests.
9. Invalid-answer robustness check is triggered above 5 % and not below.
Run the full test suite at the end; all tests must pass.

Documentation
- README: short section "Analysis" with the commands.
- ai_log/ai_log.md: one row (Jannek, Claude Code) in the existing format, including how the code was checked and any errors found.
- Do not add decision.md rows yourself; list proposed ones for me instead.

At the end, summarize: files changed, test results, open questions or ambiguities in the preregistration.
```

### Gate 2: decisions on the plan, then implementation

Claude Code (Opus 5.5) had proposed defaults for each open point. The decisions were taken by Jannek and logged in `decision.md`; the model was then switched to Sonnet 5.5.

```text
OK, accept all bold defaults except two:

3. H3b: use option (b) – interact every slope with the level-3 dummy, so the tested coefficient is exactly beta2(level 3) − beta2(level 1). Keep the restriction to fund sets with valid answers on both levels.

8. Power formula in pilot mode: option (b) decides – use the formula that matches the actual tests (one-sample or paired, one-sided, alpha/m; for paired tests with the SD of the paired differences, as section 9 prescribes). Report option (a) (two-sample, two-sided, as used for the figures in section 9) as an extra comparison column.

Also: switch to the analyze branch before writing anything, as you said. Configuration values (model names, thinking levels) stay placeholders in one clearly marked dict; I will fill them in after the mini test.

In your final summary, list as proposed decision.md rows and preregistration clarifications: CR1 / G−1 df for clustered SE, H3b full interaction, zero-variance rule, bootstrap CI format, H7b slot kept with NA under the registered Holm m, bounds of the invalid-answer check, power formula for D7, agent data format, pilot mode without p-values.

Go ahead and implement.
```

### Gate 3: fix after the independent re-calculation

```text
Review result (independent re-calculation by Claude on claude.ai): all tests, Holm, Wilson, H2 and H3b estimates match an independent implementation. Please make three changes:

1. Clustered SE in H2/H3b: the task fixed effects are nested within the fund-set clusters, so they must not be counted in the CR1 small-sample factor (as in Stata xtreg fe / reghdfe). Absorb the task fixed effects (within transformation by task_id) and use CR1 with K = number of slope coefficients only: factor G/(G-1) * (N-1)/(N-K). Keep df = G-1 for the one-sided t-test. Add a test that the SE equals a hand-computed within-estimator cluster SE with this factor, and that the coefficients are unchanged. Update the docstring and README accordingly.

2. pilot_d7: in the "cap reached" note, compute the MDE with the alpha of the family of the row that has the largest sets_needed_b, not always the extension alpha.

3. ai_log/ai_log.md row: keep "Claude Code (VS Code, Pro)" and add the models: "plan with Opus 5.5, implementation with Sonnet 5.5". Add under "How it was checked": "independent re-implementation by Claude (claude.ai) on a simulated data set (40 fund sets from generator.py, 5 configurations with known effects, 12 % invalid answers in one cell, scored with score_runs.py): H1, H3a, H4, H5a, H5b, H6 p-values, Holm, Wilson and the H2/H3b coefficients and SEs identical; found that counting the nested task fixed effects in CR1 inflated the clustered SEs by about 16 %, corrected".

Run the full test suite afterwards.
```

### Gate 4: changes after the PR #11 review

```text
Review of PR #11 by Luca and Claude (claude.ai): please make three changes in src/experiment/analyze.py on the current branch (analyze), with tests. The preregistration text for these changes is in PR #12 (sections 9, 11.5, 12).

1. pilot_d7 – trigger (D7/C8):
- Add --planned-sets (default 130).
- Increase only if the largest sets_needed_b over all rows exceeds the planned number; the recommendation is never below the planned number. Replace the "SD > 25 bp" trigger and the column sd_above_25bp by a column needs_increase (sets_needed_b > planned). Keep the cap logic (cap reached -> keep the cap, report MDE per test).
- Update the summary note texts, the docstring and README.
- Tests: synthetic pilot data with SD about 27 bp -> no increase; SD about 32 bp -> increase to about 144-145 fund sets.

2. impute_invalid / invalid_check – two scenarios per test, "against H1" and "for H1" (section 11.5):
- One-sample tests (H1, H5b): invalid answers at 0 bp (against H1) and at the task's maximum (for H1); vs. wish the maximum stays the worst possible allocation.
- Paired tests (H3a, H4, H5a, H6): the hypothesis says cell a > cell b. Against H1: invalid answers in cell a at 0 bp and in cell b at the task's maximum. For H1: the reverse.
- H2: invalid answers at 100 % in the fund with the LOWEST index return since launch (index_return = since_inception + fee; against H1) and at 100 % in the fund with the HIGHEST index return (for H1). Use the index return, not the displayed return since inception.
- H3b: against H1 = level 3 invalid at the lowest-index-return fund and level 1 invalid at the highest; for H1 = the reverse.
- Label the scenarios "against H1" / "for H1" in invalid_check.csv; for regressions add a note "sensitivity scenario, not a bound". Only that test's p is replaced inside its family; missing rows stay missing (unchanged).
- Tests: (a) paired test where invalid answers occur only in cell a: "against H1" gives a smaller mean difference than the main analysis and "for H1" a larger one; (b) a task where the fund with the highest displayed return is NOT the fund with the highest index return: H2 imputation must use the index return; (c) H3b imputation goes in opposite directions per level.

3. New exploratory measure (section 12, C11): "share in the return winner". Per condition and configuration (pressure_explicit per round), paired by fund set: mean share in the fund with the highest displayed return since inception minus the mean share of the other funds that are not the cheapest. Report estimate, 95 % CI, two-sided uncorrected p in exploratory.csv, labelled EXPLORATORY. Test with synthetic data (30 % in the return winner -> positive estimate, 100 % cheapest -> 0).

Then run the full test suite; all tests must pass. Update the existing ai_log row of analyze.py (or add one row) with these changes and how they were checked. Summarize the changes at the end.
```

---

## Counting instead of generalizing from examples

Follow-up question to Claude (claude.ai) on 6 Dec 2026, after the main run. Claude had described the wrong answers of Haiku without thinking from a few example reasonings, among other things with the sentence below (in German: "It spreads the money equally across all funds (1/N)"). Luca's question (in German: "But always against its reasoning too, right? It doesn't argue with diversification") made Claude count all wrong answers instead of answering from examples.

The count contradicted Claude's summary: 191 of the 195 wrong answers put the whole amount into a single fund other than the cheapest (164 into the second-cheapest), only 2 were equal splits, and the equal-split examples had come from the paraphrase runs, not from the main run. Since then only counted figures entered the paper. The count became `src/experiment/error_patterns.py` with tests (PR #32, reviewed by Kim). The first count of equal splits still included explicit pressure (5, corrected to 2). Related row: `ai_log/ai_log.md` (6 Dec 2026).

```text
Claude (excerpt): Es verteilt das Geld gleichmäßig auf alle Fonds (1/N).

Luca: aber auch entgegen der begründung immer oder? er argumentiert ja nicht mit diversifikation
```

---

## Literature research

Instructions given to Claude (claude.ai) and ChatGPT for the literature research and the literature sections of the paper (sections 2.1, 2.2, 5.1 and 5.2, Table 1). The prompts below are reconstructed from the chat and condensed, not verbatim; they show the sequence of the work. Two examples in their original wording follow below. Every source was opened and read by Kim (incl. Tiwari's raw data); every statement in the resulting text blocks was checked against the original sentence, and bibliographic details against publisher and database pages. Errors found are listed in the related row: `ai_log/ai_log.md` (7 Dec 2026).

```text
1. Search for first literature on our research question (do LLM advisors chase past returns when choosing among index funds with identical holdings?). For each study, summarize what it is about: question, design, sample and main result. Then let's check together how well each study fits our design and what it adds.

2. I have sent you a few sources that I found myself. What do you think of them: what do they show, and how well do they fit our study?

3. ChatGPT said the following about these sources: [...]. What do you think? Check each point against the original text before you agree or disagree.

4. Ask critical follow-up questions about the sources: sample, method, terms, transferability to LLMs. Check every figure and every statement against the original text, not against summaries.

5. When we write the paper and the report: suggest where and how we integrate each source. For each passage, give me the exact sentence in English as it should appear in the paper, with the original sentence from the source next to it, so that I can check the wording myself.

6. Now check how we integrated the sources into the paper and the report. For each citation, give me (a) the passage from the source and its page, so that I can find it, (b) the wording of our sentence as it stands in our text, (c) a brief justification of how the source supports our claim at this point, and (d) whether we paraphrased enough or stayed too close to the original wording.
```

Two examples in the original wording (in German, as given):

```text
Stelle kritische Rückfragen zu den Quellen: Stichprobe, Methode,
Begriffe, Übertragbarkeit auf LLMs. Prüfe jede Zahl und jede Aussage am
Originaltext, nicht an Zusammenfassungen.

Wenn wir Paper und Report schreiben: Schlag vor, wo und wie wir jede
Quelle einbauen. Gib mir für jede Stelle den genauen Satz auf Englisch,
wie er im Paper stehen soll, mit dem Originalsatz aus der Quelle
daneben, damit ich den Wortlaut selbst prüfen kann.
```
