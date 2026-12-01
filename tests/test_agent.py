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
               "NYLI", "New York Life", "Victory", "PGIM", "Allspring", "State Street", "Admiral"]


@pytest.fixture(scope="module")
def fd():
    return F.load_funds(F.PROTOTYPE)


def call(fd, tool, class_ids, naming, which=0, letters=("A", "B", "C", "D")):
    names = F.visible_names(class_ids, fd, naming, list(letters) if naming == "anonymized" else None)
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
    assert all(r["status"].startswith(F.PROTOTYPE_STATUS) for r in rows)
    assert all(r["return_5y_pct"] == r["inception_date"] == r["deferred_load_years"] == "" for r in rows)
    assert {r["ticker"]: r["conversion_years"] for r in rows if r["conversion_years"]} == {"SXPCX": "8"}
    for t in ("NOSIX", "MYSPX", "OEICX", "WFINX", "PSICX"):
        assert "to be confirmed in the hand check" in next(r for r in rows if r["ticker"] == t)["status"]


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
    assert fd["OEICX"]["total_cost_pct"] == pytest.approx(1.12)       # deferred load, period empty: not added


def _write(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=F.COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return path


def test_deferred_load_rules(tmp_path):
    rows = list(csv.DictReader(open(F.PROTOTYPE, newline="", encoding="utf-8")))
    oeicx = next(r for r in rows if r["ticker"] == "OEICX")
    oeicx["deferred_load_years"] = "12"                                   # still applies after ten years
    assert F.load_funds(_write(rows, tmp_path / "a.csv"))["OEICX"]["total_cost_pct"] == pytest.approx(1.12 + 0.1)
    oeicx["deferred_load_years"] = "1"
    assert F.load_funds(_write(rows, tmp_path / "b.csv"))["OEICX"]["total_cost_pct"] == pytest.approx(1.12)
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
    assert F.visible_names(ids, fd, "anonymized", ["C", "A", "D", "B"]) == ["Fund C", "Fund A", "Fund D", "Fund B"]
    with pytest.raises(ValueError):
        F.visible_names(ids, fd, "anonymized", ["A", "A", "B", "C"])
    with pytest.raises(ValueError):
        F.visible_names(ids, fd, "masked")


def test_name_match_and_errors(fd):
    ids = ["SXPCX", "FXAIX", "OGEAX", "BSPAX"]
    names = dict(zip(F.visible_names(ids, fd, "real"), ids))
    text, ok, cid = F.answer("get_fees", {"fund": "  dws s&p 500   INDEX fund class c "}, names, fd, "real")
    assert ok and cid == "SXPCX" and json.loads(text)["fund"] == "DWS S&P 500 Index Fund Class C"
    text, ok, cid = F.answer("get_fees", {"fund": "DWS S&P 500 Index Fund"}, names, fd, "real")   # not exact
    assert not ok and cid is None and "Unknown fund" in json.loads(text)["error"]
    anon = dict(zip(F.visible_names(ids, fd, "anonymized", ["C", "A", "D", "B"]), ids))
    text, ok, cid = F.answer("get_fees", {"fund": "Fund E"}, anon, fd, "anonymized")
    assert not ok and json.loads(text)["error"].endswith("Available funds: Fund C, Fund A, Fund D, Fund B.")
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
    assert json.loads(call(fd, "get_fees", four_with(fd, "OEICX"), "real")[0])["conversion_feature"] == "none stated"
