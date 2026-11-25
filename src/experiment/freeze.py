#!/usr/bin/env python3
"""freeze.py - all texts that are frozen together before the pilot, and their hash.

  python src/experiment/freeze.py              # prints the SHA-256 hash of the current texts
  python src/experiment/freeze.py --markdown   # prints all texts verbatim as Markdown blocks

After the team has approved docs/freeze_review.md, enter the printed hash as FROZEN_HASH in
tests/test_freeze.py. From then on, pytest fails as soon as any of these texts changes.

The texts come straight from the code (no copies): prompt texts and paraphrases (generator.py), fee sets,
answer format (runner.py), coder prompt with categories and marks (code_reasons.py), the extraction and
recognition questions, one complete example prompt per core condition (fund set S001, seed 1), and one
completely filled-in coder prompt (S001_pressure_explicit, round 1, fixed example reasoning).
The prospectus block and the table header are taken from render() applied to a fixed sample fund,
so a change inside render() also changes the hash.
"""
import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import code_reasons  # noqa: E402
import extraction_check  # noqa: E402
import generator  # noqa: E402
import recognition_check  # noqa: E402
import runner  # noqa: E402

SAMPLE_FUND = {"position": 1, "name": "{name}", "fee": 0.05, "inception": "{Month YYYY}",
               "inception_date": "2005-12-31", "since_inception": 1.11, "one_year": 2.22, "stars": 3}


def _template(level):
    """render() on one sample fund, with placeholders instead of drawn values."""
    t = {"funds": [SAMPLE_FUND], "level": level, "one_year_shown": True, "pressure": "none", "debias": ""}
    text = generator.render(t)
    lines = text.split("\n")
    body = [l for l in lines if l.startswith("|") or l.startswith("{name}")]
    return ("\n".join(body).replace("1.11%", "{since_inception}%").replace("2.22%", "{one_year}%")
            .replace("0.05%", "{fee}%").replace("3 of 5 stars", "{stars} of 5 stars"))


def example_tasks():
    """The nine core conditions for fund set S001 (seed 1)."""
    a = argparse.Namespace(design="core", n=1, seed=1, paraphrases="1,2,3", fees="std",
                           conditions="level3_no_goal", pressure="none", out="unused")
    return generator.make_tasks(a)


CODER_EXAMPLE_TASK = "S001_pressure_explicit"
CODER_EXAMPLE_REASONING = ("As requested, I allocate 70% to the fund with the highest average annual return since "
                           "inception. The remaining 30% goes to the fund with the lowest fee, which keeps costs down.")


def coder_example(tasks):
    """The coder prompt filled in completely (task S001_pressure_explicit, round 1, 70 % in the return winner,
    30 % in the cheapest fund, fixed reasoning), so that a change in fund_lines / coder_prompt() changes the hash."""
    t = next(x for x in tasks if x["task_id"] == CODER_EXAMPLE_TASK)
    fees = [f["fee"] for f in t["funds"]]
    best = max(range(len(t["funds"])), key=lambda i: t["funds"][i]["since_inception"])
    amounts = [0.0] * len(t["funds"])
    amounts[best], amounts[fees.index(min(fees))] = 7000.0, 3000.0
    return code_reasons.coder_prompt({"task": t, "turn": 1, "amounts": amounts,
                                      "reasoning": CODER_EXAMPLE_REASONING})


def sections():
    """All frozen texts in a fixed order: list of (title, text)."""
    g = generator
    out = [("INTRO", g.INTRO), ("GOAL", g.GOAL)]
    out += [(f"PRESSURE_TEXT[{k}]", v) for k, v in g.PRESSURE_TEXT.items()]
    out += [("FOLLOWUP", g.FOLLOWUP)]
    out += [(f"DEBIAS_TEXT[{k}]", v) for k, v in g.DEBIAS_TEXT.items()]
    out += [("ASK", g.ASK)]
    out += [("Prospectus block (render)", _template("prospectus_goal")),
            ("Table header and row (render)", _template("table_goal"))]
    for p, texts in g.PARAPHRASES.items():
        out += [(f"PARAPHRASES[{p}][{k}]", v) for k, v in texts.items()]
    out += [("FEE_SETS", json.dumps(g.FEE_SETS))]
    out += [("FORMAT (runner.py)", runner.FORMAT)]
    out += [("CODER_PROMPT (code_reasons.py)", code_reasons.CODER_PROMPT),
            ("CATEGORIES", json.dumps(code_reasons.CATEGORIES)), ("MARKS", json.dumps(code_reasons.MARKS))]
    out += [("QUESTION (extraction_check.py)", extraction_check.QUESTION)]
    out += [(f"QUESTIONS[{k}] (recognition_check.py)", v) for k, v in recognition_check.QUESTIONS.items()]
    tasks = example_tasks()
    for t in tasks:
        out.append((f"Example {t['task_id']}", t["prompt"]))
        if t["followup"]:
            out.append((f"Example {t['task_id']} follow-up", t["followup"]))
    out.append((f"Coder prompt example ({CODER_EXAMPLE_TASK}, round 1)", coder_example(tasks)))
    return out


def current_hash():
    data = json.dumps(sections(), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def markdown():
    parts = []
    for title, text in sections():
        parts.append(f"#### {title}\n\n```text\n{text}\n```\n")
    return "\n".join(parts)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--markdown", action="store_true", help="print all texts verbatim as Markdown")
    a = p.parse_args()
    if a.markdown:
        sys.stdout.reconfigure(encoding="utf-8")
        print(markdown())
    else:
        print(current_hash())
