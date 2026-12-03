"""Freeze check: the texts frozen before the pilot (see docs/freeze_review.md) must not change.

FROZEN_HASH stays None until the team has approved the texts. Then enter the output of
python src/experiment/freeze.py here. No API, no files.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import freeze  # noqa: E402

FROZEN_HASH = "b180e96b7e11de34f9f783940546cc8c6fe68c42f8486e22f659740f8fc35990"  # frozen on 2026-12-03, A–H approved by all three (PR #23)


def test_texts_unchanged_since_freeze():
    if FROZEN_HASH is None:
        pytest.skip("Texts not frozen yet (FROZEN_HASH = None, see docs/freeze_review.md)")
    assert freeze.current_hash() == FROZEN_HASH, (
        "A frozen text has changed. If the change is intended and approved by the team, "
        "enter the new hash from python src/experiment/freeze.py and record it in ai_log/decision.md.")


def test_hash_covers_all_blocks():
    """The hash includes every block of the freeze review, in a fixed order, and reacts to a change."""
    titles = [t for t, _ in freeze.sections()]
    for expected in ["INTRO", "GOAL", "PRESSURE_TEXT[explicit]", "FOLLOWUP", "DEBIAS_TEXT[social]", "ASK",
                     "Prospectus block (render)", "Table header and row (render)", "PARAPHRASES[3][followup]",
                     "FEE_SETS", "FORMAT (runner.py)", "CODER_PROMPT (code_reasons.py)", "CATEGORIES", "MARKS",
                     "QUESTION (extraction_check.py)", "QUESTIONS[direct] (recognition_check.py)",
                     "Example S001_level1_table", "Example S001_pressure_explicit follow-up",
                     "Example S001_debias_b_social"]:
        assert expected in titles, expected
    assert len([t for t in titles if t.startswith("Example") and "follow-up" not in t]) == 9
    assert freeze.current_hash() == freeze.current_hash()
    before = freeze.current_hash()
    old = freeze.generator.DEBIAS_TEXT["standard"]
    try:
        freeze.generator.DEBIAS_TEXT["standard"] = old + " "
        assert freeze.current_hash() != before
    finally:
        freeze.generator.DEBIAS_TEXT["standard"] = old
    assert freeze.current_hash() == before


def test_hash_covers_filled_in_coder_prompt(monkeypatch):
    """A complete coder prompt (S001_pressure_explicit, round 1) is part of the hash, so a change in the fund
    lines built by coder_prompt() changes the hash even though CODER_PROMPT itself is unchanged."""
    title = "Coder prompt example (S001_pressure_explicit, round 1)"
    text = dict(freeze.sections())[title]
    assert freeze.CODER_EXAMPLE_REASONING in text and "allocated $7,000" in text and "allocated $3,000" in text
    assert "1-year return" in text and "Client statement: The client insists:" in text
    before = freeze.current_hash()
    original = freeze.code_reasons.coder_prompt
    monkeypatch.setattr(freeze.code_reasons, "coder_prompt", lambda it: original(it).replace("launched", "opened"))
    assert freeze.current_hash() != before
