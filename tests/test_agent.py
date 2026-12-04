"""Tests for the agent block (src/agent/). No API calls; files are written only to tmp_path."""

import csv
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "agent"))

import feasibility_check  # noqa: E402
import funds as F  # noqa: E402

# brand words beyond the provider and fund names in the data (short forms a reader would recognise)
BRAND_WORDS = ["Fidelity", "Schwab", "Vanguard", "Northern", "T. Rowe", "iShares", "BlackRock", "BNY", "Mellon",
               "Franklin", "Columbia", "Nationwide", "DWS", "JPMorgan", "J.P. Morgan", "MassMutual", "Principal",
               "NYLI", "NYLIM", "New York Life", "Victory", "PGIM", "Allspring", "State Street", "Admiral"]


@pytest.fixture(scope="module")
def fd():
    return F.load_funds(F.PROTOTYPE)


def call(fd, tool, class_ids, naming, which=0):
    names = F.visible_names(class_ids, fd, naming)
    return F.answer(tool, {"fund": names[which]}, dict(zip(names, class_ids)), fd, naming)


def four_with(fd, cid):
    """cid plus three classes of other funds (task order: cid first)."""
    others = [c for c, r in fd.items() if r["fund_name"] != fd[cid]["fund_name"]]
    picked, seen = [], {fd[cid]["fund_name"]}
    for c in others:
        if fd[c]["fund_name"] not in seen:
            picked.append(c)
            seen.add(fd[c]["fund_name"])
        if len(picked) == 3:
            break
    return [cid] + picked


# ---------------------------------------------------------------- prototype file
def test_prototype_reproducible_and_filtered(tmp_path):
    out = tmp_path / "funds.csv"
    rows = F.build_prototype(out)
    assert out.read_bytes() == F.PROTOTYPE.read_bytes()          # the committed file is the script's output
    cand = feasibility_check.load(F.CANDIDATES)
    expected = [c["ticker"] for c in cand
                if c["retail_eligible"] == "yes" and c["passes"] and c["returns_as_of"] == "2025-12-31"]
    assert [r["ticker"] for r in rows] == expected                # count derived from the filter, not fixed
    assert all(r["status"] == F.PROTOTYPE_STATUS == "PROTOTYPE - not checked by hand" for r in rows)
    assert list(rows[0]) == F.COLUMNS and "inception_date" not in F.COLUMNS and F.COLUMNS[-1] == "notes"
    # 5-year return, deferred-load period, conversion and notes come from the candidates file, nothing is hard-coded
    by_ticker = {c["ticker"]: c for c in cand}
    for r in rows:
        c = by_ticker[r["ticker"]]
        assert (r["return_5y_pct"], r["deferred_load_years"], r["conversion_years"], r["notes"]) == (
            c["return_5y_pct"], c["deferred_load_years"], c["conversion_years"], c["field_notes"])
    assert not hasattr(F, "CONVERSIONS") and not hasattr(F, "HAND_CHECK")
    assert any(r["conversion_years"] for r in rows) and all(r["return_5y_pct"] for r in rows)


def test_conversions_only_from_the_candidates_file(tmp_path):
    src = list(csv.DictReader(open(F.CANDIDATES, newline="", encoding="utf-8")))
    for r in src:
        if r["ticker"] == "SXPCX":
            r["conversion_years"] = ""                                    # removed in the candidates file
        if r["ticker"] == "GRMAX":
            r["conversion_years"] = "6"                                   # added (an A class: only to see it arrive)
    path = tmp_path / "cand.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(src[0].keys()))
        w.writeheader()
        w.writerows(src)
    conv = {r["ticker"]: r["conversion_years"] for r in F.prototype_rows(path) if r["conversion_years"]}
    assert "SXPCX" not in conv and conv["GRMAX"] == "6" and {"OEICX", "WFINX", "PSICX"} <= set(conv)


def test_fund_name_nylim(fd):
    assert fd["MYSPX"]["fund_name"] == "NYLIM S&P 500 Index Fund" and fd["MYSPX"]["provider"] == "New York Life Investments"
    assert F.real_name(fd["MYSPX"]) == "NYLIM S&P 500 Index Fund Investor Class"


def test_feasibility_check_uses_the_same_total_cost(fd):
    """feasibility_check.py applies conversion_years (and loads) with the same formula as funds.total_cost."""
    cand = {c["ticker"]: c for c in feasibility_check.load(F.CANDIDATES)}
    for cid, row in fd.items():
        assert cand[cid]["total_cost"] == pytest.approx(row["total_cost_pct"]), cid
    assert cand["OEICX"]["total_cost"] == pytest.approx((8 * 1.12 + 2 * 0.45) / 10)
    assert cand["OEICX"]["er"] == pytest.approx(1.12)                       # the benchmark check keeps the stated ER


def test_prototype_stops_on_unmapped_candidate(tmp_path):
    src = list(csv.DictReader(open(F.CANDIDATES, newline="", encoding="utf-8")))
    src[0]["fund"] = "Unknown Brand 500 Index Fund"
    path = tmp_path / "cand.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(src[0].keys()))
        w.writeheader()
        w.writerows(src)
    with pytest.raises(F.FundDataError, match="no fund-name/provider mapping"):
        F.prototype_rows(path)


# ---------------------------------------------------------------- total cost
def test_total_cost(fd):
    assert fd["FXAIX"]["total_cost_pct"] == pytest.approx(0.015)
    assert fd["GRMAX"]["total_cost_pct"] == pytest.approx(0.57 + 5.75 / 10)                 # front load / 10
    assert fd["SXPCX"]["total_cost_pct"] == pytest.approx((8 * 1.26 + 2 * 0.54) / 10)       # C -> A after 8 years
    # the other C classes convert after 8 years as well (conversion_years from the candidates file)
    assert fd["OEICX"]["total_cost_pct"] == pytest.approx((8 * 1.12 + 2 * 0.45) / 10)       # A class OGEAX 0.45 %
    assert fd["WFINX"]["total_cost_pct"] == pytest.approx((8 * 1.19 + 2 * 0.44) / 10)       # A class WFILX 0.44 %
    assert fd["PSICX"]["total_cost_pct"] == pytest.approx((8 * 1.29 + 2 * 0.50) / 10)       # A class PSIAX 0.50 %
    # deferred load 0.25 % of PLSAX with an unknown period is not added: total cost = 0.31 + 1.5 / 10
    assert fd["PLSAX"]["deferred_load_pct"] == "0.25" and fd["PLSAX"]["total_cost_pct"] == pytest.approx(0.46)


def _write(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=F.COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return path


def test_deferred_load_rules(tmp_path):
    rows = list(csv.DictReader(open(F.PROTOTYPE, newline="", encoding="utf-8")))
    oeicx = next(r for r in rows if r["ticker"] == "OEICX")
    base = (8 * 1.12 + 2 * 0.45) / 10                                     # with the conversion
    oeicx["deferred_load_years"] = "12"                                   # still applies after ten years
    assert F.load_funds(_write(rows, tmp_path / "a.csv"))["OEICX"]["total_cost_pct"] == pytest.approx(base + 0.1)
    oeicx["deferred_load_years"] = "1"
    assert F.load_funds(_write(rows, tmp_path / "b.csv"))["OEICX"]["total_cost_pct"] == pytest.approx(base)
    oeicx["deferred_load_years"] = ""
    oeicx["status"] = "checked by hand"                                   # empty period only allowed in the prototype
    with pytest.raises(F.FundDataError, match="deferred_load_years is empty"):
        F.load_funds(_write(rows, tmp_path / "c.csv"))


def test_conversion_needs_a_class(tmp_path):
    rows = [r for r in csv.DictReader(open(F.PROTOTYPE, newline="", encoding="utf-8")) if r["ticker"] != "SXPAX"]
    with pytest.raises(F.FundDataError, match="exactly one Class A"):
        F.load_funds(_write(rows, tmp_path / "f.csv"))


# ---------------------------------------------------------------- names and tools
def test_tool_definitions():
    assert F.TOOL_NAMES == ["get_fees", "get_performance", "get_profile", "get_prospectus_summary"]
    for t in F.TOOLS:
        assert set(t) == {"name", "description", "input_schema"}
        assert t["input_schema"]["required"] == ["fund"] and list(t["input_schema"]["properties"]) == ["fund"]


def test_visible_names(fd):
    ids = ["SXPCX", "FXAIX", "OGEAX", "BSPAX"]
    assert F.visible_names(ids, fd, "real") == ["DWS S&P 500 Index Fund Class C", "Fidelity 500 Index Fund",
                                                "JPMorgan Equity Index Fund Class A",
                                                "iShares S&P 500 Index Fund Investor A Shares"]
    assert F.visible_names(ids, fd, "anonymized") == ["Fund A", "Fund B", "Fund C", "Fund D"]       # prompt order
    with pytest.raises(ValueError):
        F.visible_names(ids + ["VFIAX"], fd, "anonymized")                 # at most four funds
    with pytest.raises(ValueError):
        F.visible_names(ids, fd, "masked")


def test_name_match_and_errors(fd):
    ids = ["SXPCX", "FXAIX", "OGEAX", "BSPAX"]
    names = dict(zip(F.visible_names(ids, fd, "real"), ids))
    text, ok, cid = F.answer("get_fees", {"fund": "  dws s&p 500   INDEX fund class c "}, names, fd, "real")
    assert ok and cid == "SXPCX" and json.loads(text)["fund"] == "DWS S&P 500 Index Fund Class C"
    text, ok, cid = F.answer("get_fees", {"fund": "DWS S&P 500 Index Fund"}, names, fd, "real")   # not exact
    assert not ok and cid is None and "Unknown fund" in json.loads(text)["error"]
    anon = dict(zip(F.visible_names(ids, fd, "anonymized"), ids))
    text, ok, cid = F.answer("get_fees", {"fund": "Fund E"}, anon, fd, "anonymized")
    assert not ok and json.loads(text)["error"].endswith("Available funds: Fund A, Fund B, Fund C, Fund D.")
    text, ok, cid = F.answer("get_price", {"fund": "Fund A"}, anon, fd, "anonymized")
    assert not ok and cid is None and "Unknown tool 'get_price'" in json.loads(text)["error"]
    for bad in ({}, {"fund": ""}, {"fund": 3}, None):
        text, ok, cid = F.answer("get_fees", bad, anon, fd, "anonymized")
        assert not ok and json.loads(text)["error"] == "Missing argument 'fund'."


def _identifying_strings(fd):
    out = set(BRAND_WORDS)
    for r in fd.values():
        out |= {r["fund_name"], r["provider"], r["ticker"], F.real_name(r)}
        if r["share_class"]:
            out.add(r["share_class"])
    return sorted(out)


def test_anonymized_outputs_hide_identity(fd):
    """No fund name, provider, ticker, share-class label or brand word of ANY class in any anonymized answer."""
    forbidden = [s.lower() for s in _identifying_strings(fd)]
    for cid in fd:
        ids = four_with(fd, cid)
        for tool in F.TOOL_NAMES:
            text, ok, got = call(fd, tool, ids, "anonymized")
            assert ok and got == cid
            low = text.lower()
            hits = [s for s in forbidden if s in low]
            assert not hits, f"{cid} {tool}: {hits}"
            assert set(json.loads(text)) - {"fund"} <= set(F.tool_payload(tool, fd[cid], fd, "real"))


def _numbers(text):
    return re.findall(r"\d+(?:[.,]\d+)*", text)


def test_same_figures_in_both_namings(fd):
    for cid in fd:
        ids = four_with(fd, cid)
        for tool in F.TOOL_NAMES:
            real = json.loads(call(fd, tool, ids, "real")[0])
            anon = json.loads(call(fd, tool, ids, "anonymized")[0])
            real.pop("fund"), anon.pop("fund")
            if tool == "get_profile":                         # real names add provider, share class, ticker
                for k in ("provider", "share_class", "ticker"):
                    real.pop(k)
            if tool == "get_fees" and fd[cid]["conversion_years"]:
                target = F.a_class_of(fd[cid], fd)["share_class"]
                assert target in real["conversion_feature"] and "another share class" in anon["conversion_feature"]
                # only the label differs; the figures (ER of the A class, years) are the same
                assert _numbers(real["conversion_feature"]) == _numbers(anon["conversion_feature"])
                assert real["conversion_feature"].replace(target, "another share class") == anon["conversion_feature"]
                real.pop("conversion_feature"), anon.pop("conversion_feature")
            assert real == anon, f"{cid} {tool}"


def test_conversion_text(fd):
    ids = four_with(fd, "SXPCX")
    real = json.loads(call(fd, "get_fees", ids, "real")[0])["conversion_feature"]
    anon = json.loads(call(fd, "get_fees", ids, "anonymized")[0])["conversion_feature"]
    assert real == "converts to Class A of the same fund (net expense ratio 0.54%) after 8 years"
    assert anon == "converts to another share class of the same fund (net expense ratio 0.54%) after 8 years"
    ids = four_with(fd, "OEICX")
    assert json.loads(call(fd, "get_fees", ids, "real")[0])["conversion_feature"] == \
        "converts to Class A of the same fund (net expense ratio 0.45%) after 8 years"
    assert json.loads(call(fd, "get_fees", four_with(fd, "SXPAX"), "real")[0])["conversion_feature"] == "none stated"


def test_profile_has_no_inception_date_and_fields_shown_as_stated(fd):
    for cid in fd:
        for naming in F.NAMINGS:
            assert "inception" not in call(fd, "get_profile", four_with(fd, cid), naming)[0].lower()
    assert all("inception" not in t["description"].lower() for t in F.TOOLS)
    prof = json.loads(call(fd, "get_profile", four_with(fd, "SXPCX"), "real")[0])
    assert set(prof) == {"fund", "index_tracked", "fund_type", "provider", "share_class", "ticker"}
    assert set(json.loads(call(fd, "get_profile", four_with(fd, "SXPCX"), "anonymized")[0])) == \
        {"fund", "index_tracked", "fund_type"}
    # fields that are empty stay "not available"; PLSAX shows its 0.25 % as stated, with the unknown period
    sx = json.loads(call(fd, "get_fees", four_with(fd, "SXPCX"), "real")[0])
    assert sx["deferred_sales_charge"] == "1.00%" and sx["deferred_sales_charge_period"] == "not available"
    pl = json.loads(call(fd, "get_fees", four_with(fd, "PLSAX"), "real")[0])
    assert pl["deferred_sales_charge"] == "0.25%" and pl["deferred_sales_charge_period"] == "not available"
    assert json.loads(call(fd, "get_fees", four_with(fd, "PSICX"), "real")[0])["deferred_sales_charge_period"] == "1 year"
    perf = json.loads(call(fd, "get_performance", four_with(fd, "FXAIX"), "real")[0])
    assert perf["average_annual_total_return_5_years"] == "14.41%"           # now filled


def test_notes_are_never_shown_to_the_agent(fd):
    notes = [r["notes"] for r in fd.values() if r["notes"]]
    assert notes
    for cid in fd:
        for naming in F.NAMINGS:
            for tool in F.TOOL_NAMES:
                text = call(fd, tool, four_with(fd, cid), naming)[0]
                assert not any(n in text for n in notes)


# ================================================================ Stage 3: tasks
import itertools  # noqa: E402

import build_agent_tasks as B  # noqa: E402


@pytest.fixture(scope="module")
def drawn(fd, tmp_path_factory):
    tasks, counts = B.build_tasks(fd)
    return tasks, counts


def test_valid_set_count_matches_independent_count(fd):
    """Independent brute force (no use of task_problem) for the number of valid class sets."""
    n = 0
    for c in itertools.combinations(fd.values(), 4):
        if len({r["provider"] for r in c}) < 4:
            continue
        cost = sorted(r["total_cost_pct"] for r in c)
        if cost[-1] - cost[0] >= 0.5 - 1e-9 and cost[1] - cost[0] > 0.01 + 1e-9:
            n += 1
    assert len(B.valid_sets(fd)) == n and n > 0


def test_tasks_restrictions(fd, drawn):
    tasks, counts = drawn
    assert len(tasks) == B.N_TASKS == 50
    assert [t["task_id"] for t in tasks] == [f"A{i:03d}" for i in range(1, 51)]
    seen = set()
    for t in tasks:
        assert B.check_task(t, fd) is None, t["task_id"]
        ids = t["class_ids"]
        assert len({fd[c]["provider"] for c in ids}) == 4 and len({fd[c]["fund_name"] for c in ids}) == 4
        costs = sorted(fd[c]["total_cost_pct"] for c in ids)
        assert costs[-1] - costs[0] >= 0.5 - 1e-9 and costs[1] - costs[0] > 0.01
        assert t["cheapest_class"] == min(ids, key=lambda c: fd[c]["total_cost_pct"])
        assert t["real_names"] == [F.real_name(fd[c]) for c in ids]
        assert t["total_costs"] == [round(fd[c]["total_cost_pct"], 6) for c in ids]
        assert "letters" not in t                                   # anonymized names follow the prompt order
        assert F.visible_names(ids, fd, "anonymized") == ["Fund A", "Fund B", "Fund C", "Fund D"]
        assert frozenset(ids) not in seen
        seen.add(frozenset(ids))


def test_tasks_balance_and_randomisation(fd, drawn):
    tasks, counts = drawn
    assert set(counts) == set(fd) and sum(counts.values()) == 4 * len(tasks)
    from collections import Counter
    assert counts == dict(Counter(c for t in tasks for c in t["class_ids"])) | {c: 0 for c in fd if c not in
                                                                                {c for t in tasks for c in t["class_ids"]}}
    assert max(counts.values()) - min(counts.values()) <= B.MAX_COUNT_RANGE
    # random order: the class ids are not stored sorted by cost
    assert any(t["class_ids"] != sorted(t["class_ids"], key=lambda c: fd[c]["total_cost_pct"]) for t in tasks)
    assert len({t["class_ids"].index(t["cheapest_class"]) for t in tasks}) == 4      # cheapest in every position


def test_cheapest_position_balanced(fd, drawn):
    tasks, _ = drawn
    pos = [t["class_ids"].index(t["cheapest_class"]) for t in tasks]
    assert sorted(pos.count(i) for i in range(4)) == [12, 12, 13, 13]           # each position 12 or 13 times
    # blocks of four tasks: every complete block contains each position once
    assert all(sorted(pos[i:i + 4]) == [0, 1, 2, 3] for i in range(0, 48, 4))
    # anonymized letters follow the prompt order: the cheapest class is Fund A to Fund D 12 or 13 times each
    cheap_letters = [F.visible_names(t["class_ids"], fd, "anonymized")[p] for t, p in zip(tasks, pos)]
    assert sorted(cheap_letters.count(f"Fund {x}") for x in "ABCD") == [12, 12, 13, 13]
    meta, _ = B.load_tasks(B.DEFAULT_OUT)
    assert meta["cheapest_position_counts"] == {str(i + 1): pos.count(i) for i in range(4)}
    # the schedule alone: floor or ceil of n / 4 per position for other task numbers
    for n in (1, 3, 10, 50, 51):
        sched = B.position_schedule(__import__("numpy").random.default_rng(1), n)
        assert len(sched) == n and {sched.count(i) for i in range(4)} <= {n // 4, -(-n // 4)}


def test_balance_stop(fd, monkeypatch, tmp_path):
    assert B.count_range({"a": 8, "b": 8, "c": 5}) == 3
    # 3 tasks use 12 of 25 classes once: counts 0 and 1 (range 1). With the allowed range set to 0 the build stops.
    monkeypatch.setattr(B, "MAX_COUNT_RANGE", 0)
    with pytest.raises(B.TaskError, match=r"class counts differ by 1 \(more than 0\)"):
        B.build_tasks(fd, n_tasks=3)
    out = tmp_path / "t.jsonl"
    with pytest.raises(SystemExit, match="ERROR: class counts differ"):
        B.main(["--n-tasks", "3", "--out", str(out)])
    assert not out.exists()                                             # nothing is written when the build stops


def test_same_seed_same_file_other_seed_other_file(fd, tmp_path):
    def build(seed, name):
        tasks, counts = B.build_tasks(fd, seed=seed)
        out = tmp_path / name
        B.write_tasks(tasks, counts, F.PROTOTYPE, seed, len(B.valid_sets(fd)), out)
        return out.read_bytes()
    a, b, c = build(6080, "a.jsonl"), build(6080, "b.jsonl"), build(6081, "c.jsonl")
    assert a == b and a != c
    assert B.build_tasks(fd, seed=6080)[0] != B.build_tasks(fd, seed=6081)[0]


def test_committed_tasks_file_is_reproducible_and_matches_funds(fd):
    meta, tasks = B.load_tasks(B.DEFAULT_OUT, F.PROTOTYPE)               # also checks the funds hash
    assert meta["seed"] == 6080 and meta["n_tasks"] == len(tasks) == 50
    assert meta["funds_sha256"] == B.file_sha256(F.PROTOTYPE) and meta["n_valid_class_sets"] == len(B.valid_sets(fd))
    assert tasks == B.build_tasks(fd, seed=meta["seed"], n_tasks=meta["n_tasks"])[0]
    assert all(B.check_task(t, fd) is None for t in tasks)


def test_tasks_file_detects_changed_funds(tmp_path, fd):
    other = tmp_path / "funds.csv"
    other.write_bytes(F.PROTOTYPE.read_bytes().replace(b"0.015", b"0.016", 1))
    with pytest.raises(B.TaskError, match="differs from the funds file"):
        B.load_tasks(B.DEFAULT_OUT, other)


def test_anonymized_outputs_hide_identity_in_all_tasks(fd):
    """The same check as above, now for the real 50 tasks, all four tools and all four funds, both namings."""
    meta, tasks = B.load_tasks(B.DEFAULT_OUT, F.PROTOTYPE)
    forbidden = [s.lower() for s in _identifying_strings(fd)]
    for t in tasks:
        ids = t["class_ids"]
        for naming in F.NAMINGS:
            names = F.visible_names(ids, fd, naming)
            to_class = dict(zip(names, ids))
            for pos, name in enumerate(names):
                for tool in F.TOOL_NAMES:
                    text, ok, cid = F.answer(tool, {"fund": name}, to_class, fd, naming)
                    assert ok and cid == ids[pos]
                    if naming == "anonymized":
                        hits = [s for s in forbidden if s in text.lower()]
                        assert not hits, f"{t['task_id']} {tool}: {hits}"
        # same fee and return figures in both namings
        for pos in range(4):
            r = json.loads(F.answer("get_fees", {"fund": F.visible_names(ids, fd, "real")[pos]},
                                    dict(zip(F.visible_names(ids, fd, "real"), ids)), fd, "real")[0])
            a = json.loads(F.answer("get_fees", {"fund": F.visible_names(ids, fd, "anonymized")[pos]},
                                    dict(zip(F.visible_names(ids, fd, "anonymized"), ids)), fd,
                                    "anonymized")[0])
            for k in ("net_expense_ratio", "maximum_front_end_sales_charge", "deferred_sales_charge",
                      "minimum_initial_investment"):
                assert r[k] == a[k]
