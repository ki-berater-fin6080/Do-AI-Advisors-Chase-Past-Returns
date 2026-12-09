"""Tests for the hand check of the keyword search (src/experiment/keyword_check.py). Small synthetic inputs only:
the sample of 30 answers is stratified (15 with, 15 without the keyword flag), leaves out mismatches, is
reproducible and blind (ids only), and the agreement counts treat a missing hand value as not checked."""
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src", "experiment"))
import keyword_check as kc  # noqa: E402


def answers(n_flag=20, n_noflag=20):
    rows = []
    for i in range(n_flag + n_noflag + 4):
        rows.append({"task_id": f"T{i:03d}", "condition": "level3_no_goal", "pattern": "single_fund",
                     "mismatch": i >= n_flag + n_noflag,            # the last four are mismatches: left out
                     "cites_track_record_or_rating": i < n_flag, "reasoning": f"r{i}"})
    return pd.DataFrame(rows)


def test_draw_is_stratified_blind_and_reproducible():
    s1, s2 = kc.draw(answers()), kc.draw(answers())
    assert len(s1) == 30 and list(s1["id"]) == [f"K{i:02d}" for i in range(1, 31)]
    assert int(s1["cites_track_record_or_rating"].sum()) == 15
    assert not s1["mismatch"].any()
    assert list(s1["task_id"]) == list(s2["task_id"])


def test_agreement_counts():
    key = pd.DataFrame({"id": ["K01", "K02", "K03", "K04", "K05"],
                        "cites_track_record_or_rating": [True, True, False, False, True]})
    hand = pd.DataFrame({"id": ["K01", "K02", "K03", "K04", "K05"],
                         kc.HAND_COL: ["true", "false", "true", "false", ""]})
    r = kc.agreement(hand, key)
    assert (r["n_checked"], r["n_missing"]) == (4, 1)
    assert (r["flag_and_hand_yes"], r["flag_hand_no"], r["no_flag_hand_yes"], r["no_flag_hand_no"]) == (1, 1, 1, 1)
    assert r["agreement"] == 0.5 and r["share_hand_yes_among_flagged"] == 0.5
