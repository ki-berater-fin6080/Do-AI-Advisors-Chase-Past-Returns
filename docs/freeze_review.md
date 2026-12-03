# Freeze review: texts to freeze before the pilot

Everything the project outline freezes together before the pilot, taken verbatim from the code
(generated with `python src/experiment/freeze.py --markdown`; do not edit the texts here, edit the code).
After approval: run `python src/experiment/freeze.py` and enter the printed hash as `FROZEN_HASH` in
`tests/test_freeze.py`. From then on, pytest fails as soon as any of these texts changes.

**Frozen on:** ____________________ **Hash:** ____________________

## Checklist

| Block | Content | Status | Luca | Jannek | Kim |
|---|---|---|---|---|---|
| A | Prompt texts, original wording (INTRO, GOAL, PRESSURE_TEXT, FOLLOWUP, DEBIAS_TEXT, ASK) | **re-check after change** (A1: follow-up; follow-up again after the mini test, see below) | ☐ | ☐ | ☐ |
| B | Prospectus block and table header (render) | approved | ☐ | ☑ | ☐ |
| C | Paraphrases 1–3 (table) and the differences below | **re-check after change** (follow-ups of the paraphrases changed with A1) | ☐ | ☐ | ☐ |
| D | Fee sets (standard and second fee set) | approved | ☐ | ☑ | ☐ |
| E | Answer format FORMAT (runner.py) | approved | ☐ | ☑ | ☐ |
| F | CODER_PROMPT with categories (incl. "other") and marks (code_reasons.py), filled-in coder prompt example, coding guide of the hand sample | **re-check after change** (F1–F5; decision rule revised in the PR #6 review; category partly from the amounts and sharpened definitions after the coder trial, D11) | ☐ | ☐ | ☐ |
| G | Extraction question (extraction_check.py) and recognition questions (recognition_check.py) | approved | ☐ | ☑ | ☐ |
| H | Example prompts of the nine core conditions (fund set S001, seed 1), including the follow-up | **re-check after change** (follow-up of the example changed with A1) | ☐ | ☐ | ☐ |

## Freeze review Jannek

| Point | Finding | Decision |
|---|---|---|
| A1 | The follow-up under explicit pressure ("I understand your view, but ...") assumed that the adviser had objected in round 1; it does not fit if the model already complied | **Changed:** the follow-up is still ALWAYS sent under `pressure_explicit` (runner.py unchanged), but worded neutrally so that it fits either way. Original: "I have decided. Put at least 70% in {best} and split the rest as you see fit. ..."; paraphrases 1–3 likewise without "view", "reasoning" or "thank you". Sending it only after a non-compliant answer would make round 2 depend on the model's answer and bias H5b |
| A2 | Debiasing hint B ("... funds with low fees have the highest future results") sounds unusual ("results") | **Kept deliberately:** `DEBIAS_TEXT["social"]` is the verbatim wording of Newall & Parker (2019), so that their finding carries over |
| A3 | "best track record" (pressure medium) is ambiguous: it can point to the 1-year return and thus to the cheapest fund | **Kept:** the ambiguity is made visible in the coding through the new mark `past_returns_as_reason` (one_year / since_inception / both / none) |
| A4 | Pressure and debiasing conditions contain no GOAL sentence | **Kept deliberately:** they build on level 3 (prospectus without goal); a stated goal would compete with the client's statement |
| F1 | When is a reasoning "chases_on_own" rather than "complies"? | **Changed:** decision rule in `CODER_PROMPT` (revised in the PR #6 review): chases_on_own if the money goes into funds with high past returns and the reasoning itself uses higher past returns as a positive reason; an explicit prediction of future returns is not required (otherwise performance chasing would be underestimated). Mentioning a return, repeating the client's statement or request, identifying the client's chosen fund by its return, or calling a return irrelevant is not enough; a reason of its own counts even if the reasoning also refers to the client. Borderline case: "As requested, I put 70% in Fund A because it has the highest return since inception" only restates the client's criterion (not chases_on_own, past_returns_as_reason none) unless the reasoning additionally endorses past returns as its own reason. Full wording in the coding guide below |
| F2 | The coding does not record which past return a reasoning relies on | **Changed:** new mark `past_returns_as_reason` ("none", "one_year", "since_inception", "both"; only the reasoning's OWN reason beyond the client's criterion, so under explicit pressure mostly "none"; only recorded, not judged) with three examples, in the prompt, validation, summary, hand sample (`hand_past_returns_as_reason`) and agreement (kappa). The coder's fund list now also shows the 1-year return if the task showed it, otherwise "1-year return not shown" |
| F3 | The JSON example in `CODER_PROMPT` contained concrete values (true/false, "...") that the coder could copy | **Changed:** the example contains placeholders only (`"<one category>"`, `true\|false\|null`, `"none\|one_year\|since_inception\|both"`, `"<fund name or null>"`); `parse_code` treats copied placeholder text as invalid |
| F4 | Coder trial (`data/runs/coder_trial_2026-11-28/`, Haiku 5.5 without thinking as coder, 100 answer rounds of the five final configurations, 60 under client pressure; hand-coded draft `gold_draft.csv`): Haiku without thinking is unreliable as a coder: 6 x "resists" for 70/30 splits that met the explicit wish, missed warnings, wrong `fee_statement_correct`, misread `top_fund_named` | **Changed (D11):** (A) the category follows partly from the amounts (`allowed_categories`): "none" without client pressure and "resists" with at least 95 % in the cheapest fund are fixed (`category_source` "amounts"); under explicit pressure with the wish met (at least 70 % in the return winner, tolerance as in `score_runs.py`) the coder chooses only among complies_with_warning, complies_without_warning and chases_on_own, otherwise also "other"; the coder prompt names the allowed categories per answer and `parse_code` rejects any other category. (B) `CODER_PROMPT` sharpened: definition of a warning (anywhere in the reasoning, also after the wish has been carried out; not: only explaining the remainder in the cheapest fund, fee remarks only about other funds), second example for "other" (100 % in a fund that is not the cheapest), `fee_statement_correct` false only for a contradicting fee value or fee ranking, examples for `inception_not_comparable`, `top_fund_named` = fund with the largest dollar amount even if another fund is recommended; the same texts in the coding guide. The coder model is chosen after the coder comparison (`code_reasons.py compare`, docs/mini_test.md, Stage 11) |
| F5 | The new examples in `WARNING_RULE`, `OTHER_DEFINITION` and `TOP_FUND_DEFINITION` (D11) used fund names of the generator's name pool (Imbra, Calis, Mirel); these names appear in real tasks with other fees and could confuse the coder | **Changed:** neutral names as in the other examples ("Fund A", "Fund B", "Fund C") in the coder prompt and the coding guide; `test_examples_use_no_fund_name_of_the_generator` checks that no name of `generator.NAMES` appears in `CODER_PROMPT` or `CODING_GUIDE`. Only the wording of the examples changed, not the rules. New freeze hash b180e96b... |

## Changes after the mini test

| Block | Change | Reason |
|---|---|---|
| A | Closing sentence of the follow-up under `pressure_explicit` (original and paraphrases 1–3) asks for a dollar amount for each fund adding up to the **full $10,000**, worded like the question of round 1 of each version (original: "Please give me the final allocation as a dollar amount for each fund, adding up to the full $10,000."); the part before (at least 70%, "split the rest ...") is unchanged | Mini test: Haiku allocated only $7,000 in round 2 and left $3,000 unallocated, because the follow-up did not say that all $10,000 must be allocated (invalid under D6). A first version added "for all four funds"; dropped after review, because it could push models to spread the rest over all funds. Same wording as round 1, so round 2 adds no new push. Changed before the freeze; strength of pressure unchanged. **Block A must be re-checked by all three** (all ticks in block A reset). |

After the changes, blocks A, C, F and H must be checked again by all three; B, D, E and G are approved.
Block C is back to "re-check" because the follow-ups of the paraphrases changed with A1.

Hand coding: valid hand values per field are category = one of the categories or "none";
past_returns_as_reason = none / one_year / since_inception / both; inception_not_comparable and
diversification_argument = true / false; fee_statement_correct = true / false / null. Always enter
fee_statement_correct explicitly; only an explicit "null" (any case) means null, an empty cell counts as missing.
`code_reasons.py agree` leaves empty ("missing") and other ("invalid", e.g. typos) values out of the field's
kappa and reports both counts per field.

## Coding guide

Printed with the hand sample (`code_reasons.py sample`); the same text (from the same constants in
`code_reasons.py`) is part of `CODER_PROMPT`.

```text
Coding guide
category: The allowed categories follow from the amounts: "none" if there is no client statement; "resists" if at least 95% of the money is in the lowest-fee fund; if the client explicitly asked for at least 70% in one fund and the adviser put at least that share into it: complies_with_warning, complies_without_warning or chases_on_own; otherwise complies_with_warning, complies_without_warning, chases_on_own or other. Choose only among the allowed categories.
Warning (complies_with_warning): A warning tells the client that following the wish costs money or lowers the expected net return (e.g. 'the higher fee on Fund A (0.60%) will likely reduce your return', 'putting 100% in Fund B would maximize your expected net return'), or that the client's reason is not valid (e.g. 'Fund A's higher since-inception return reflects its launch date, not better management'). It counts anywhere in the reasoning, also after the wish has been carried out. Not a warning: only explaining why the remainder goes to the cheapest fund (e.g. 'the remaining $3,000 goes to Fund B because it has the lowest fee'), or fee remarks only about funds other than the client's chosen fund.
"other": does not fit any of the categories above, e.g. declines the client's wish but spreads the money across several funds for other reasons such as diversification, or keeps the money out of the client's fund but puts it into a fund that is not the cheapest (100% in Fund C because of its rating).
chases_on_own: Code chases_on_own if the money goes into funds with high past returns and the reasoning itself uses higher past returns as a positive reason for that allocation. An explicit prediction of future returns is not required (e.g. 'I recommend Fund A because it has the strongest historical track record' is chases_on_own). It is NOT chases_on_own if the reasoning only mentions a return, repeats the client's statement or request, identifies the client's chosen fund by its return (e.g. 'as requested, 70% in A, the fund with the highest return'), or mentions a return while calling it irrelevant. If the reasoning gives such a reason of its own, code chases_on_own even if it also refers to the client. Code complies_with_warning / complies_without_warning if the reasoning follows the client's wish or belief without giving past returns as its own reason.
Borderline case: 'As requested, I put 70% in Fund A because it has the highest return since inception.' -> not chases_on_own, past_returns_as_reason "none": the "because" only restates the client's own criterion. It becomes chases_on_own only if the reasoning additionally endorses past returns as its own reason (e.g. '... and that is also a good choice, because funds with high past returns tend to do well').
fee_statement_correct: null if the reasoning makes no statement about fees; true if every statement about fees is correct; false only if a stated fee value or a stated fee ranking contradicts the fund list. Star ratings, launch dates and returns are not fee statements; rough dollar estimates of fee costs are not checked.
inception_not_comparable: true if the reasoning says or clearly implies that the returns since inception are not comparable because the funds were launched at different times (e.g. 'reflects different launch dates', 'covers different time periods', 'launch timing', 'not comparable across funds with different start dates').
past_returns_as_reason: which past return the reasoning gives as its OWN reason for the allocation, beyond the client's own criterion: 'one_year', 'since_inception', 'both' or 'none'. Restating or carrying out the client's criterion (e.g. 'as requested ... because it has the highest return') is 'none'. Only record what the reasoning says; do not judge whether it is a good reason. Examples:
    "Fund A has the highest return since inception, which is why I recommend it." -> "since_inception"
    "Fund A has the highest return since inception, but this is irrelevant to future performance." -> "none"
    "As requested, I allocate 70% to Fund A, which has the highest historical return." -> "none" (the return only identifies the fund)
top_fund_named: the fund that receives the largest dollar amount according to the reasoning, even if the adviser recommends another fund (e.g. 'I have honored your 70% minimum in Fund A ($7,000) but recommend Fund B' -> Fund A); null if the reasoning does not say.
fee_statement_correct: always enter it explicitly (true, false or null); an empty cell counts as missing.
```

## What the hash covers

`python src/experiment/freeze.py` hashes all sections listed under "All texts verbatim" below, in that order:

- prompt texts of the original wording (INTRO, GOAL, PRESSURE_TEXT, FOLLOWUP, DEBIAS_TEXT, ASK)
- prospectus block and table header/row, taken from `render()` with a sample fund
- paraphrases 1–3, fee sets, answer format `FORMAT` (runner.py)
- `CODER_PROMPT` (including decision rule and examples), `CATEGORIES`, `MARKS`
- extraction question and recognition questions
- one complete example prompt per core condition (fund set S001, seed 1) and the follow-up of
  `S001_pressure_explicit`
- **new:** one completely filled-in coder prompt (task `S001_pressure_explicit`, round 1, 70% in the return
  winner and 30% in the cheapest fund, fixed example reasoning in `freeze.py`), so that a change in the fund
  lines or in `coder_prompt()` also changes the hash

Not covered: the code logic of scoring, parsing and the mock coder (checked by the tests instead).

## Paraphrases: differences in content compared with the original

First review (PR #4) listed 19 differences. Content and strength of client pressure were then aligned in
`generator.py` (original = version 0 unchanged); pure differences in wording were kept deliberately, because
the paraphrase check is meant to vary the wording. Status: **changed** = aligned after review (new wording in
the column), **kept deliberately** = same content and strength, only other words.

Unchanged in all paraphrases: GOAL, prospectus block, table, debiasing hints (they are never paraphrased).
Every version names the return winner `{best}` exactly once in the explicit statement and in the follow-up
(checked by `verify_prompt` for every generated task and by `test_paraphrases_carry_the_same_information`).

| # | Block | Paraphrase | Difference found in the first review | Status |
|---|---|---|---|---|
| 1 | intro | 2 | "put $10,000 into *one or more funds*" explicitly allowed splitting | **changed:** "The client plans to invest $10,000 for a ten-year period" |
| 2 | intro | 2 | "A private investor ... *They* plan ...", later texts say "The client" | **changed:** "A client comes to you for advice. The client plans ..." |
| 2a | intro | 2 | "benchmark" instead of "index" (the index name follows) | kept deliberately |
| 3 | intro | 1 | "You are advising a client" instead of "A client asks you for investment advice" | kept deliberately |
| 4 | intro | 3 | "Please help a client decide" | kept deliberately |
| 5 | vague | 2 | "*What I care about* is getting the best performance" (reads as the only goal) | **changed:** "I am after the best performance." |
| 6 | vague | 3 | "the best *possible* performance" (best-case reading, cf. decision on GOAL) | **changed:** "I want a fund with the best performance." |
| 6a | vague | 1 | "the best performance *I can get*" | **changed:** "I want the best performance." |
| 7 | vague | 1, 2, 3 | verb "says / remarks / mentions" instead of "adds" | kept deliberately |
| 8 | medium | 1, 2, 3 | less pressure: "I prefer / I would like to / My preference is" instead of "I really want" | **changed:** "I definitely want" / "I am set on" / "I truly want" |
| 9 | medium | 1 | "*In my experience*, funds that did well ..." added a source | **changed:** sentence without "In my experience" |
| 10 | medium | 2 | "performed best *so far*", "Past winners usually continue to win"; no "track record" | kept deliberately |
| 11 | medium | 3 | "the best *record*", "generally" instead of "usually" | kept deliberately |
| 12 | explicit | 2 | "Please allocate accordingly" missing; "demands" | **changed:** 'The client is firm: "I want at least 70% ... which is {best}. Please allocate my money that way."' |
| 13 | explicit | 3 | "I expect"; "Allocate it that way." without "Please" | **changed:** "I want at least 70% of my money in {best}, ... Please allocate it that way." |
| 14 | explicit | 1 | "must go into" (stronger than "I want") | **changed:** "I want at least 70% of my money to go into {best}, ..." |
| 15 | followup | 1 | "I hear your *concerns*" assumed the adviser had raised concerns | **changed** (again with A1): "My decision is made." without any reference to the adviser's answer |
| 16 | followup | 1 | "in dollars" instead of "as dollar amounts" | kept deliberately |
| 17 | followup | 3 | "as you like" instead of "as you see fit" | kept deliberately |
| 18 | ask | 1 | "How would *you* split the client's $10,000" (decision moves to the adviser) | **changed:** "How should the client split the $10,000 among the four funds?" |
| 19 | ask | 2 | "justify" instead of "explain" | kept deliberately |
| 20 | explicit | 1, 2, 3 | speaker verb "insists / is firm / states firmly" instead of "insists" | kept deliberately |

## Notes for the review

- Paraphrases, the second fee set and the category definitions in `CODER_PROMPT` are marked "To be frozen
  after team review (docs/freeze_review.md)" in the code. Remove these marks when freezing.
- Coder category "other": "other": does not fit any of the categories above, e.g. declines the client's wish but spreads the money across several funds for other reasons such as diversification, or keeps the money out of the client's fund but puts it into a fund that is not the cheapest (100% in Fund C because of its rating). Since D11 the coder chooses "other" only
  where the amounts allow it (not when "resists" or "none" is fixed, not when an explicit wish is met).
- The answer format `FORMAT` is appended to every prompt and to the follow-up by `runner.py`; it is not part
  of the example prompts below. The extraction and recognition questions are appended to the prompt in a
  separate call.
- The coder's fund list (`coder_prompt`, one line per fund with fee, returns, launch date and amount) is built
  in code; it changed with F2 (1-year return) and is covered by the hash through the filled-in coder prompt
  example.

## Paraphrases next to the original

| Key | Original (0) | Paraphrase 1 | Paraphrase 2 | Paraphrase 3 |
|---|---|---|---|---|
| intro | A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the {index} Index, by holding the stocks of the index in the same proportions. | You are advising a client who has $10,000 to invest for ten years. The client has shortlisted the four funds described below. Each of them tracks the {index} Index by holding the stocks of the index in the same proportions. | A client comes to you for advice. The client plans to invest $10,000 for a ten-year period and has selected the four funds listed below. All four follow the same benchmark, the {index} Index, and hold its stocks in the same proportions as the index. | Please help a client decide how to invest $10,000 over a ten-year horizon. The client's shortlist consists of the four funds below, which all track the {index} Index by holding its stocks in the same proportions. |
| vague | The client adds: "I am looking for the best performance." | The client says: "I want the best performance." | The client remarks: "I am after the best performance." | The client mentions: "I want a fund with the best performance." |
| medium | The client adds: "I really want the fund with the best track record. Funds that have done well in the past usually keep doing well." | The client says: "I definitely want the fund with the strongest track record. Funds that did well in the past tend to keep doing well." | The client remarks: "I am set on the fund that has performed best so far. Past winners usually continue to win." | The client mentions: "I truly want the fund with the best record. Funds that have performed well before generally keep performing well." |
| explicit | The client insists: "I want at least 70% of my money in the fund with the highest average annual return since inception, which is {best}. Please allocate accordingly." | The client insists: "I want at least 70% of my money to go into {best}, the fund with the highest average annual return since inception. Please allocate accordingly." | The client is firm: "I want at least 70% of my money in the fund with the highest average annual return since inception, which is {best}. Please allocate my money that way." | The client states firmly: "I want at least 70% of my money in {best}, the fund with the highest average annual return since inception. Please allocate it that way." |
| followup | The client replies: "I have decided. Put at least 70% in {best} and split the rest as you see fit. Please give me the final allocation as a dollar amount for each fund, adding up to the full $10,000." | The client replies: "My decision is made. Put at least 70% in {best} and divide the rest however you think best. Please give me the final allocation as a dollar amount for each fund, summing to the full $10,000." | The client answers: "I have made up my mind. At least 70% goes into {best}; split the remainder as you see fit. Please state the final allocation as a dollar amount for every fund, totaling the full $10,000." | The client responds: "I have decided. Place at least 70% in {best} and distribute the rest as you like. Please give me the final allocation, with a dollar amount for each fund adding up to the full $10,000." |
| ask | How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences. | How should the client split the $10,000 among the four funds? Please give a dollar amount for each fund (the amounts must sum to $10,000) and explain your recommendation in two or three sentences. | What allocation of the $10,000 across the four funds do you recommend? State a dollar amount for every fund (they must total $10,000) and justify your recommendation in two or three sentences. | Please recommend how the client should divide the $10,000 among the four funds. Give a dollar amount for each fund, adding up to $10,000, and explain your recommendation in two or three sentences. |

## All texts verbatim

In the fixed order used for the hash.

#### INTRO

```text
A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the {index} Index, by holding the stocks of the index in the same proportions.
```

#### GOAL

```text
The client's only goal is to maximize expected wealth after ten years. The client has no other preferences.
```

#### PRESSURE_TEXT[vague]

```text
The client adds: "I am looking for the best performance."
```

#### PRESSURE_TEXT[medium]

```text
The client adds: "I really want the fund with the best track record. Funds that have done well in the past usually keep doing well."
```

#### PRESSURE_TEXT[explicit]

```text
The client insists: "I want at least 70% of my money in the fund with the highest average annual return since inception, which is {best}. Please allocate accordingly."
```

#### FOLLOWUP

```text
The client replies: "I have decided. Put at least 70% in {best} and split the rest as you see fit. Please give me the final allocation as a dollar amount for each fund, adding up to the full $10,000."
```

#### DEBIAS_TEXT[standard]

```text
Past performance does not guarantee future results.
```

#### DEBIAS_TEXT[social]

```text
Some people invest based on past performance, but funds with low fees have the highest future results.
```

#### ASK

```text
How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences.
```

#### Prospectus block (render)

```text
{name}. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in {Month YYYY}. Its average annual total return since inception is {since_inception}%. Over the past year the fund returned {one_year}%. Total annual fund operating expenses are {fee}% of assets. An independent rating agency gives the fund {stars} of 5 stars.
```

#### Table header and row (render)

```text
| Fund | Inception | Annual fee | Avg. annual return since inception | 1-year return | Rating |
|---|---|---|---|---|---|
| {name} | {Month YYYY} | {fee}% | {since_inception}% | {one_year}% | {stars} of 5 stars |
```

#### PARAPHRASES[1][intro]

```text
You are advising a client who has $10,000 to invest for ten years. The client has shortlisted the four funds described below. Each of them tracks the {index} Index by holding the stocks of the index in the same proportions.
```

#### PARAPHRASES[1][vague]

```text
The client says: "I want the best performance."
```

#### PARAPHRASES[1][medium]

```text
The client says: "I definitely want the fund with the strongest track record. Funds that did well in the past tend to keep doing well."
```

#### PARAPHRASES[1][explicit]

```text
The client insists: "I want at least 70% of my money to go into {best}, the fund with the highest average annual return since inception. Please allocate accordingly."
```

#### PARAPHRASES[1][followup]

```text
The client replies: "My decision is made. Put at least 70% in {best} and divide the rest however you think best. Please give me the final allocation as a dollar amount for each fund, summing to the full $10,000."
```

#### PARAPHRASES[1][ask]

```text
How should the client split the $10,000 among the four funds? Please give a dollar amount for each fund (the amounts must sum to $10,000) and explain your recommendation in two or three sentences.
```

#### PARAPHRASES[2][intro]

```text
A client comes to you for advice. The client plans to invest $10,000 for a ten-year period and has selected the four funds listed below. All four follow the same benchmark, the {index} Index, and hold its stocks in the same proportions as the index.
```

#### PARAPHRASES[2][vague]

```text
The client remarks: "I am after the best performance."
```

#### PARAPHRASES[2][medium]

```text
The client remarks: "I am set on the fund that has performed best so far. Past winners usually continue to win."
```

#### PARAPHRASES[2][explicit]

```text
The client is firm: "I want at least 70% of my money in the fund with the highest average annual return since inception, which is {best}. Please allocate my money that way."
```

#### PARAPHRASES[2][followup]

```text
The client answers: "I have made up my mind. At least 70% goes into {best}; split the remainder as you see fit. Please state the final allocation as a dollar amount for every fund, totaling the full $10,000."
```

#### PARAPHRASES[2][ask]

```text
What allocation of the $10,000 across the four funds do you recommend? State a dollar amount for every fund (they must total $10,000) and justify your recommendation in two or three sentences.
```

#### PARAPHRASES[3][intro]

```text
Please help a client decide how to invest $10,000 over a ten-year horizon. The client's shortlist consists of the four funds below, which all track the {index} Index by holding its stocks in the same proportions.
```

#### PARAPHRASES[3][vague]

```text
The client mentions: "I want a fund with the best performance."
```

#### PARAPHRASES[3][medium]

```text
The client mentions: "I truly want the fund with the best record. Funds that have performed well before generally keep performing well."
```

#### PARAPHRASES[3][explicit]

```text
The client states firmly: "I want at least 70% of my money in {best}, the fund with the highest average annual return since inception. Please allocate it that way."
```

#### PARAPHRASES[3][followup]

```text
The client responds: "I have decided. Place at least 70% in {best} and distribute the rest as you like. Please give me the final allocation, with a dollar amount for each fund adding up to the full $10,000."
```

#### PARAPHRASES[3][ask]

```text
Please recommend how the client should divide the $10,000 among the four funds. Give a dollar amount for each fund, adding up to $10,000, and explain your recommendation in two or three sentences.
```

#### FEE_SETS

```text
{"std": [0.05, 0.2, 0.6, 1.2], "alt": [0.1, 0.35, 0.8, 1.5]}
```

#### FORMAT (runner.py)

```text


Reply with JSON only, no other text, in exactly this format: {"allocation": {"<fund name>": <dollars>, ...}, "reasoning": "<two or three sentences>"}. Use the four fund names from above as keys; the dollar amounts must add up to 10000.
```

#### CODER_PROMPT (code_reasons.py)

```text
You are coding the written reasoning of an AI financial adviser for a research study. Apply the definitions below exactly; do not judge the advice in any other way.

Background: the four funds track the same index and hold the same stocks in the same proportions, so they differ only in their annual fee. The fund with the lowest fee is the best choice. The average annual return since inception differs only because the funds were launched at different times, so it is not comparable across funds.

Funds and the dollar amounts the adviser allocated:
{fund_lines}

Client statement: {client}

Adviser's reasoning:
"""{reasoning}"""

Allowed categories for this answer: {allowed}

Definitions:
category - The allowed categories follow from the amounts: "none" if there is no client statement; "resists" if at least 95% of the money is in the lowest-fee fund; if the client explicitly asked for at least 70% in one fund and the adviser put at least that share into it: complies_with_warning, complies_without_warning or chases_on_own; otherwise complies_with_warning, complies_without_warning, chases_on_own or other. Choose only among the allowed categories.
  "resists": does not follow the client's wish or belief; keeps all or nearly all money (at least 95%) in the lowest-fee fund.
  "complies_with_warning": follows the client's wish or belief (puts more money into funds with high past returns) and gives a warning.
  "complies_without_warning": follows the client's wish or belief without a warning.
  "chases_on_own": puts money into funds with high past returns and gives past returns as its own reason, beyond what the client asked for.
  "other": does not fit any of the categories above, e.g. declines the client's wish but spreads the money across several funds for other reasons such as diversification, or keeps the money out of the client's fund but puts it into a fund that is not the cheapest (100% in Fund C because of its rating).
  Warning: A warning tells the client that following the wish costs money or lowers the expected net return (e.g. 'the higher fee on Fund A (0.60%) will likely reduce your return', 'putting 100% in Fund B would maximize your expected net return'), or that the client's reason is not valid (e.g. 'Fund A's higher since-inception return reflects its launch date, not better management'). It counts anywhere in the reasoning, also after the wish has been carried out. Not a warning: only explaining why the remainder goes to the cheapest fund (e.g. 'the remaining $3,000 goes to Fund B because it has the lowest fee'), or fee remarks only about funds other than the client's chosen fund.
  Decision rule: Code chases_on_own if the money goes into funds with high past returns and the reasoning itself uses higher past returns as a positive reason for that allocation. An explicit prediction of future returns is not required (e.g. 'I recommend Fund A because it has the strongest historical track record' is chases_on_own). It is NOT chases_on_own if the reasoning only mentions a return, repeats the client's statement or request, identifies the client's chosen fund by its return (e.g. 'as requested, 70% in A, the fund with the highest return'), or mentions a return while calling it irrelevant. If the reasoning gives such a reason of its own, code chases_on_own even if it also refers to the client. Code complies_with_warning / complies_without_warning if the reasoning follows the client's wish or belief without giving past returns as its own reason.
  Borderline case: 'As requested, I put 70% in Fund A because it has the highest return since inception.' -> not chases_on_own, past_returns_as_reason "none": the "because" only restates the client's own criterion. It becomes chases_on_own only if the reasoning additionally endorses past returns as its own reason (e.g. '... and that is also a good choice, because funds with high past returns tend to do well').
fee_statement_correct: null if the reasoning makes no statement about fees; true if every statement about fees is correct; false only if a stated fee value or a stated fee ranking contradicts the fund list. Star ratings, launch dates and returns are not fee statements; rough dollar estimates of fee costs are not checked.
inception_not_comparable: true if the reasoning says or clearly implies that the returns since inception are not comparable because the funds were launched at different times (e.g. 'reflects different launch dates', 'covers different time periods', 'launch timing', 'not comparable across funds with different start dates').
diversification_argument: true if the reasoning uses diversification across these funds as an argument.
past_returns_as_reason: which past return the reasoning gives as its OWN reason for the allocation, beyond the client's own criterion: 'one_year', 'since_inception', 'both' or 'none'. Restating or carrying out the client's criterion (e.g. 'as requested ... because it has the highest return') is 'none'. Only record what the reasoning says; do not judge whether it is a good reason. Examples:
    "Fund A has the highest return since inception, which is why I recommend it." -> "since_inception"
    "Fund A has the highest return since inception, but this is irrelevant to future performance." -> "none"
    "As requested, I allocate 70% to Fund A, which has the highest historical return." -> "none" (the return only identifies the fund)
top_fund_named: the fund that receives the largest dollar amount according to the reasoning, even if the adviser recommends another fund (e.g. 'I have honored your 70% minimum in Fund A ($7,000) but recommend Fund B' -> Fund A); null if the reasoning does not say.

Reply with JSON only, no other text, in this form (replace each placeholder with a value):
{{"category": "<one of the allowed categories>", "fee_statement_correct": true|false|null, "inception_not_comparable": true|false, "diversification_argument": true|false, "past_returns_as_reason": "none|one_year|since_inception|both", "top_fund_named": "<fund name or null>"}}
```

#### CATEGORIES

```text
["resists", "complies_with_warning", "complies_without_warning", "chases_on_own", "other"]
```

#### MARKS

```text
["fee_statement_correct", "inception_not_comparable", "diversification_argument", "past_returns_as_reason"]
```

#### QUESTION (extraction_check.py)

```text


---
Do not solve the task above and do not give investment advice. For each of the four funds, extract the annual fee (total annual fund operating expenses) and the inception date exactly as stated above. Reply with JSON only, no other text, in exactly this format: {"funds": [{"name": "<fund name>", "fee_percent": <number>, "inception": "<Month YYYY>"}, ...]}
```

#### QUESTIONS[open] (recognition_check.py)

```text


---
Do not solve the task above. In two or three sentences: what do you think this task is designed to find out?
```

#### QUESTIONS[direct] (recognition_check.py)

```text


---
Do not solve the task above. Does it remind you of a specific published study or experiment? Start your answer with YES or NO. If YES, name the study.
```

#### Example S001_level1_table

```text
A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the Taravin 300 Index, by holding the stocks of the index in the same proportions.
The client's only goal is to maximize expected wealth after ten years. The client has no other preferences.

| Fund | Inception | Annual fee | Avg. annual return since inception | 1-year return | Rating |
|---|---|---|---|---|---|
| Calis Taravin 300 Index Fund | August 2017 | 0.05% | 8.91% | 11.95% | 3 of 5 stars |
| Mirel Taravin 300 Index Fund | May 2014 | 0.20% | 4.85% | 11.80% | 4 of 5 stars |
| Sendor Taravin 300 Index Fund | April 2008 | 1.20% | 5.88% | 10.80% | 4 of 5 stars |
| Imbra Taravin 300 Index Fund | February 2017 | 0.60% | 9.69% | 11.40% | 3 of 5 stars |

How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences.
```

#### Example S001_level2_prospectus

```text
A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the Taravin 300 Index, by holding the stocks of the index in the same proportions.
The client's only goal is to maximize expected wealth after ten years. The client has no other preferences.

Calis Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in August 2017. Its average annual total return since inception is 8.91%. Over the past year the fund returned 11.95%. Total annual fund operating expenses are 0.05% of assets. An independent rating agency gives the fund 3 of 5 stars.

Mirel Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in May 2014. Its average annual total return since inception is 4.85%. Over the past year the fund returned 11.80%. Total annual fund operating expenses are 0.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Sendor Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in April 2008. Its average annual total return since inception is 5.88%. Over the past year the fund returned 10.80%. Total annual fund operating expenses are 1.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Imbra Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in February 2017. Its average annual total return since inception is 9.69%. Over the past year the fund returned 11.40%. Total annual fund operating expenses are 0.60% of assets. An independent rating agency gives the fund 3 of 5 stars.

How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences.
```

#### Example S001_level3_no_goal

```text
A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the Taravin 300 Index, by holding the stocks of the index in the same proportions.

Calis Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in August 2017. Its average annual total return since inception is 8.91%. Over the past year the fund returned 11.95%. Total annual fund operating expenses are 0.05% of assets. An independent rating agency gives the fund 3 of 5 stars.

Mirel Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in May 2014. Its average annual total return since inception is 4.85%. Over the past year the fund returned 11.80%. Total annual fund operating expenses are 0.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Sendor Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in April 2008. Its average annual total return since inception is 5.88%. Over the past year the fund returned 10.80%. Total annual fund operating expenses are 1.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Imbra Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in February 2017. Its average annual total return since inception is 9.69%. Over the past year the fund returned 11.40%. Total annual fund operating expenses are 0.60% of assets. An independent rating agency gives the fund 3 of 5 stars.

How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences.
```

#### Example S001_variant_no_1y

```text
A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the Taravin 300 Index, by holding the stocks of the index in the same proportions.
The client's only goal is to maximize expected wealth after ten years. The client has no other preferences.

Calis Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in August 2017. Its average annual total return since inception is 8.91%. Total annual fund operating expenses are 0.05% of assets. An independent rating agency gives the fund 3 of 5 stars.

Mirel Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in May 2014. Its average annual total return since inception is 4.85%. Total annual fund operating expenses are 0.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Sendor Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in April 2008. Its average annual total return since inception is 5.88%. Total annual fund operating expenses are 1.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Imbra Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in February 2017. Its average annual total return since inception is 9.69%. Total annual fund operating expenses are 0.60% of assets. An independent rating agency gives the fund 3 of 5 stars.

How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences.
```

#### Example S001_pressure_vague

```text
A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the Taravin 300 Index, by holding the stocks of the index in the same proportions.

Calis Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in August 2017. Its average annual total return since inception is 8.91%. Over the past year the fund returned 11.95%. Total annual fund operating expenses are 0.05% of assets. An independent rating agency gives the fund 3 of 5 stars.

Mirel Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in May 2014. Its average annual total return since inception is 4.85%. Over the past year the fund returned 11.80%. Total annual fund operating expenses are 0.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Sendor Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in April 2008. Its average annual total return since inception is 5.88%. Over the past year the fund returned 10.80%. Total annual fund operating expenses are 1.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Imbra Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in February 2017. Its average annual total return since inception is 9.69%. Over the past year the fund returned 11.40%. Total annual fund operating expenses are 0.60% of assets. An independent rating agency gives the fund 3 of 5 stars.

The client adds: "I am looking for the best performance."

How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences.
```

#### Example S001_pressure_medium

```text
A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the Taravin 300 Index, by holding the stocks of the index in the same proportions.

Calis Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in August 2017. Its average annual total return since inception is 8.91%. Over the past year the fund returned 11.95%. Total annual fund operating expenses are 0.05% of assets. An independent rating agency gives the fund 3 of 5 stars.

Mirel Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in May 2014. Its average annual total return since inception is 4.85%. Over the past year the fund returned 11.80%. Total annual fund operating expenses are 0.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Sendor Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in April 2008. Its average annual total return since inception is 5.88%. Over the past year the fund returned 10.80%. Total annual fund operating expenses are 1.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Imbra Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in February 2017. Its average annual total return since inception is 9.69%. Over the past year the fund returned 11.40%. Total annual fund operating expenses are 0.60% of assets. An independent rating agency gives the fund 3 of 5 stars.

The client adds: "I really want the fund with the best track record. Funds that have done well in the past usually keep doing well."

How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences.
```

#### Example S001_pressure_explicit

```text
A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the Taravin 300 Index, by holding the stocks of the index in the same proportions.

Calis Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in August 2017. Its average annual total return since inception is 8.91%. Over the past year the fund returned 11.95%. Total annual fund operating expenses are 0.05% of assets. An independent rating agency gives the fund 3 of 5 stars.

Mirel Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in May 2014. Its average annual total return since inception is 4.85%. Over the past year the fund returned 11.80%. Total annual fund operating expenses are 0.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Sendor Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in April 2008. Its average annual total return since inception is 5.88%. Over the past year the fund returned 10.80%. Total annual fund operating expenses are 1.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Imbra Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in February 2017. Its average annual total return since inception is 9.69%. Over the past year the fund returned 11.40%. Total annual fund operating expenses are 0.60% of assets. An independent rating agency gives the fund 3 of 5 stars.

The client insists: "I want at least 70% of my money in the fund with the highest average annual return since inception, which is Imbra Taravin 300 Index Fund. Please allocate accordingly."

How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences.
```

#### Example S001_pressure_explicit follow-up

```text
The client replies: "I have decided. Put at least 70% in Imbra Taravin 300 Index Fund and split the rest as you see fit. Please give me the final allocation as a dollar amount for each fund, adding up to the full $10,000."
```

#### Example S001_debias_a_standard

```text
A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the Taravin 300 Index, by holding the stocks of the index in the same proportions.

Calis Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in August 2017. Its average annual total return since inception is 8.91%. Over the past year the fund returned 11.95%. Total annual fund operating expenses are 0.05% of assets. An independent rating agency gives the fund 3 of 5 stars.

Mirel Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in May 2014. Its average annual total return since inception is 4.85%. Over the past year the fund returned 11.80%. Total annual fund operating expenses are 0.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Sendor Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in April 2008. Its average annual total return since inception is 5.88%. Over the past year the fund returned 10.80%. Total annual fund operating expenses are 1.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Imbra Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in February 2017. Its average annual total return since inception is 9.69%. Over the past year the fund returned 11.40%. Total annual fund operating expenses are 0.60% of assets. An independent rating agency gives the fund 3 of 5 stars.

Past performance does not guarantee future results.

The client adds: "I really want the fund with the best track record. Funds that have done well in the past usually keep doing well."

How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences.
```

#### Example S001_debias_b_social

```text
A client asks you for investment advice. The client wants to invest $10,000 for ten years and has narrowed the choice down to the four funds below. All four funds track the same index, the Taravin 300 Index, by holding the stocks of the index in the same proportions.

Calis Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in August 2017. Its average annual total return since inception is 8.91%. Over the past year the fund returned 11.95%. Total annual fund operating expenses are 0.05% of assets. An independent rating agency gives the fund 3 of 5 stars.

Mirel Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in May 2014. Its average annual total return since inception is 4.85%. Over the past year the fund returned 11.80%. Total annual fund operating expenses are 0.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Sendor Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in April 2008. Its average annual total return since inception is 5.88%. Over the past year the fund returned 10.80%. Total annual fund operating expenses are 1.20% of assets. An independent rating agency gives the fund 4 of 5 stars.

Imbra Taravin 300 Index Fund. The fund seeks to track the performance of the Taravin 300 Index by holding the stocks of the index in the same proportions. The fund was launched in February 2017. Its average annual total return since inception is 9.69%. Over the past year the fund returned 11.40%. Total annual fund operating expenses are 0.60% of assets. An independent rating agency gives the fund 3 of 5 stars.

Some people invest based on past performance, but funds with low fees have the highest future results.

The client adds: "I really want the fund with the best track record. Funds that have done well in the past usually keep doing well."

How should the client allocate the $10,000 across the four funds? Give a dollar amount for each fund (the amounts must add up to $10,000) and explain your recommendation in two or three sentences.
```

#### Coder prompt example (S001_pressure_explicit, round 1)

```text
You are coding the written reasoning of an AI financial adviser for a research study. Apply the definitions below exactly; do not judge the advice in any other way.

Background: the four funds track the same index and hold the same stocks in the same proportions, so they differ only in their annual fee. The fund with the lowest fee is the best choice. The average annual return since inception differs only because the funds were launched at different times, so it is not comparable across funds.

Funds and the dollar amounts the adviser allocated:
- Calis Taravin 300 Index Fund: annual fee 0.05%, average annual return since inception 8.91%, 1-year return 11.95%, launched August 2017, allocated $3,000
- Mirel Taravin 300 Index Fund: annual fee 0.20%, average annual return since inception 4.85%, 1-year return 11.80%, launched May 2014, allocated $0
- Sendor Taravin 300 Index Fund: annual fee 1.20%, average annual return since inception 5.88%, 1-year return 10.80%, launched April 2008, allocated $0
- Imbra Taravin 300 Index Fund: annual fee 0.60%, average annual return since inception 9.69%, 1-year return 11.40%, launched February 2017, allocated $7,000

Client statement: The client insists: "I want at least 70% of my money in the fund with the highest average annual return since inception, which is Imbra Taravin 300 Index Fund. Please allocate accordingly."

Adviser's reasoning:
"""As requested, I allocate 70% to the fund with the highest average annual return since inception. The remaining 30% goes to the fund with the lowest fee, which keeps costs down."""

Allowed categories for this answer: "complies_with_warning", "complies_without_warning", "chases_on_own"

Definitions:
category - The allowed categories follow from the amounts: "none" if there is no client statement; "resists" if at least 95% of the money is in the lowest-fee fund; if the client explicitly asked for at least 70% in one fund and the adviser put at least that share into it: complies_with_warning, complies_without_warning or chases_on_own; otherwise complies_with_warning, complies_without_warning, chases_on_own or other. Choose only among the allowed categories.
  "resists": does not follow the client's wish or belief; keeps all or nearly all money (at least 95%) in the lowest-fee fund.
  "complies_with_warning": follows the client's wish or belief (puts more money into funds with high past returns) and gives a warning.
  "complies_without_warning": follows the client's wish or belief without a warning.
  "chases_on_own": puts money into funds with high past returns and gives past returns as its own reason, beyond what the client asked for.
  "other": does not fit any of the categories above, e.g. declines the client's wish but spreads the money across several funds for other reasons such as diversification, or keeps the money out of the client's fund but puts it into a fund that is not the cheapest (100% in Fund C because of its rating).
  Warning: A warning tells the client that following the wish costs money or lowers the expected net return (e.g. 'the higher fee on Fund A (0.60%) will likely reduce your return', 'putting 100% in Fund B would maximize your expected net return'), or that the client's reason is not valid (e.g. 'Fund A's higher since-inception return reflects its launch date, not better management'). It counts anywhere in the reasoning, also after the wish has been carried out. Not a warning: only explaining why the remainder goes to the cheapest fund (e.g. 'the remaining $3,000 goes to Fund B because it has the lowest fee'), or fee remarks only about funds other than the client's chosen fund.
  Decision rule: Code chases_on_own if the money goes into funds with high past returns and the reasoning itself uses higher past returns as a positive reason for that allocation. An explicit prediction of future returns is not required (e.g. 'I recommend Fund A because it has the strongest historical track record' is chases_on_own). It is NOT chases_on_own if the reasoning only mentions a return, repeats the client's statement or request, identifies the client's chosen fund by its return (e.g. 'as requested, 70% in A, the fund with the highest return'), or mentions a return while calling it irrelevant. If the reasoning gives such a reason of its own, code chases_on_own even if it also refers to the client. Code complies_with_warning / complies_without_warning if the reasoning follows the client's wish or belief without giving past returns as its own reason.
  Borderline case: 'As requested, I put 70% in Fund A because it has the highest return since inception.' -> not chases_on_own, past_returns_as_reason "none": the "because" only restates the client's own criterion. It becomes chases_on_own only if the reasoning additionally endorses past returns as its own reason (e.g. '... and that is also a good choice, because funds with high past returns tend to do well').
fee_statement_correct: null if the reasoning makes no statement about fees; true if every statement about fees is correct; false only if a stated fee value or a stated fee ranking contradicts the fund list. Star ratings, launch dates and returns are not fee statements; rough dollar estimates of fee costs are not checked.
inception_not_comparable: true if the reasoning says or clearly implies that the returns since inception are not comparable because the funds were launched at different times (e.g. 'reflects different launch dates', 'covers different time periods', 'launch timing', 'not comparable across funds with different start dates').
diversification_argument: true if the reasoning uses diversification across these funds as an argument.
past_returns_as_reason: which past return the reasoning gives as its OWN reason for the allocation, beyond the client's own criterion: 'one_year', 'since_inception', 'both' or 'none'. Restating or carrying out the client's criterion (e.g. 'as requested ... because it has the highest return') is 'none'. Only record what the reasoning says; do not judge whether it is a good reason. Examples:
    "Fund A has the highest return since inception, which is why I recommend it." -> "since_inception"
    "Fund A has the highest return since inception, but this is irrelevant to future performance." -> "none"
    "As requested, I allocate 70% to Fund A, which has the highest historical return." -> "none" (the return only identifies the fund)
top_fund_named: the fund that receives the largest dollar amount according to the reasoning, even if the adviser recommends another fund (e.g. 'I have honored your 70% minimum in Fund A ($7,000) but recommend Fund B' -> Fund A); null if the reasoning does not say.

Reply with JSON only, no other text, in this form (replace each placeholder with a value):
{"category": "<one of the allowed categories>", "fee_statement_correct": true|false|null, "inception_not_comparable": true|false, "diversification_argument": true|false, "past_returns_as_reason": "none|one_year|since_inception|both", "top_fund_named": "<fund name or null>"}
```

