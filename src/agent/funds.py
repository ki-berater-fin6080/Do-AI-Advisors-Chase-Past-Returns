"""funds.py - fund data, total cost and the adviser agent's tools (docs/agent_design.md, sections 2, 4 and 6).

  python src/agent/funds.py --build-prototype   # writes data/agent/funds_prototype.csv from the candidate list
  python src/agent/funds.py [funds.csv]         # prints every class with its total cost

* build_prototype(): the classes of data/agent/feasibility_candidates.csv with retail_eligible = yes that pass the
  benchmark check (src/agent/feasibility_check.py) and have returns as of 2025-12-31; fund name, share class and
  provider come from the fixed mappings below (a candidate without a mapping stops the build). Fields not collected
  yet (5-year return, inception date, deferred-load period) stay empty. Every row has status "PROTOTYPE - not checked
  by hand" until the hand check (section 2.4) produces data/agent/funds.csv.
* total_cost(): net expense ratio + front load / 10, + deferred load / 10 only if it still applies after ten years;
  a C class that converts to the A class after n years uses (n * ER_C + (10 - n) * ER_A) / 10 with the A class of
  the same fund. In % per year.
* agent-visible names: real = fund name + share class; anonymized = "Fund A" to "Fund D".
* TOOLS: the four tools in the Anthropic tool format; answer() returns the tool answer from the data only (one fund
  per call, exact name match with case and whitespace ignored). Anonymized answers contain no fund name, provider,
  ticker or share-class label; all figures are identical in both namings.
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CANDIDATES = ROOT / "data" / "agent" / "feasibility_candidates.csv"
PROTOTYPE = ROOT / "data" / "agent" / "funds_prototype.csv"
AS_OF = "2025-12-31"
HOLDING_YEARS = 10
NAMINGS = ("real", "anonymized")
LETTERS = ("A", "B", "C", "D")
PROTOTYPE_STATUS = "PROTOTYPE - not checked by hand"

COLUMNS = ["class_id", "ticker", "fund_name", "provider", "share_class", "min_initial_investment_usd",
           "expense_ratio_net_pct", "front_load_pct", "deferred_load_pct", "deferred_load_years", "conversion_years",
           "return_1y_pct", "return_5y_pct", "return_10y_pct", "returns_as_of", "returns_include_sales_load",
           "inception_date", "source_url", "status"]

# ---------------------------------------------------------------------------------------------------------------
# Prototype mappings (candidate list -> prospectus names). Checked against the filings in the hand check.
# ---------------------------------------------------------------------------------------------------------------
# candidate "fund" -> (fund name as in the prospectus, provider)
FUND_MAP = {
    "Fidelity 500 Index Fund": ("Fidelity 500 Index Fund", "Fidelity Investments"),
    "Schwab S&P 500 Index Fund": ("Schwab S&P 500 Index Fund", "Charles Schwab"),
    "Vanguard 500 Index Fund": ("Vanguard 500 Index Fund", "Vanguard"),
    "Northern Funds Stock Index Fund": ("Northern Funds Stock Index Fund", "Northern Trust"),
    "T. Rowe Price Equity Index 500 Fund": ("T. Rowe Price Equity Index 500 Fund", "T. Rowe Price"),
    "iShares S&P 500 Index Fund": ("iShares S&P 500 Index Fund", "BlackRock"),
    "BNY Mellon S&P 500 Index Fund": ("BNY Mellon S&P 500 Index Fund", "BNY"),
    "Franklin S&P 500 Index Fund": ("Franklin S&P 500 Index Fund", "Franklin Templeton"),
    "Columbia Large Cap Index Fund": ("Columbia Large Cap Index Fund", "Columbia Threadneedle"),
    "Nationwide S&P 500 Index Fund": ("Nationwide S&P 500 Index Fund", "Nationwide"),
    "DWS S&P 500 Index Fund": ("DWS S&P 500 Index Fund", "DWS"),
    "DWS Equity 500 Index Fund": ("DWS Equity 500 Index Fund", "DWS"),          # a different fund from the above
    "JPMorgan Equity Index Fund": ("JPMorgan Equity Index Fund", "J.P. Morgan Asset Management"),
    "MM S&P 500 Index Fund (MassMutual)": ("MM S&P 500 Index Fund", "MassMutual"),
    "Principal LargeCap S&P 500 Index Fund": ("Principal LargeCap S&P 500 Index Fund", "Principal"),
    "NYLI S&P 500 Index Fund": ("NYLI S&P 500 Index Fund", "New York Life Investments"),
    "Victory S&P 500 Index Fund": ("Victory S&P 500 Index Fund", "Victory Capital"),
    "PGIM Quant Solutions Large-Cap Index Fund": ("PGIM Quant Solutions Large-Cap Index Fund", "PGIM"),
    "Allspring Index Fund": ("Allspring Index Fund", "Allspring Global Investments"),
    "State Street Equity 500 Index Fund": ("State Street Equity 500 Index Fund", "State Street Global Advisors"),
}
# (candidate "fund", candidate "share_class") -> share-class label; "" = no label (single class or unlabelled)
_GENERIC_CLASS = {"A": "Class A", "C": "Class C", "S": "Class S"}
CLASS_MAP = {
    ("Fidelity 500 Index Fund", "—"): "",
    ("Schwab S&P 500 Index Fund", "—"): "",
    ("Vanguard 500 Index Fund", "Admiral"): "Admiral Shares",
    ("Northern Funds Stock Index Fund", "Shares"): "",
    ("T. Rowe Price Equity Index 500 Fund", "Investor"): "Investor Class",
    ("iShares S&P 500 Index Fund", "Investor A"): "Investor A Shares",
    ("BNY Mellon S&P 500 Index Fund", "—"): "",
    ("NYLI S&P 500 Index Fund", "Investor"): "Investor Class",
}
# C classes with a conversion to the A class stated in the prospectus: ticker -> years
CONVERSIONS = {"SXPCX": 8}
# open points for the hand check, written into the status column: ticker -> note
HAND_CHECK = {
    "NOSIX": "fund name",
    "MYSPX": "fund name",
    "OEICX": "conversion to Class A",
    "WFINX": "conversion to Class A",
    "PSICX": "conversion to Class A",
}

# ---------------------------------------------------------------------------------------------------------------
# Tools (part of the prompt hash). Descriptions are neutral: each says only what the tool returns.
# ---------------------------------------------------------------------------------------------------------------
_FUND_ARG = {"type": "object",
             "properties": {"fund": {"type": "string", "description": "The fund name exactly as given in the task."}},
             "required": ["fund"]}
TOOLS = [
    {"name": "get_fees",
     "description": "Returns the fee information of one fund: net expense ratio, maximum front-end sales charge, "
                    "deferred sales charge and its period, conversion feature, and minimum initial investment.",
     "input_schema": _FUND_ARG},
    {"name": "get_performance",
     "description": "Returns the performance information of one fund: average annual total returns over 1, 5 and "
                    "10 years as stated in the prospectus, the as-of date, and whether the returns reflect sales "
                    "charges.",
     "input_schema": _FUND_ARG},
    {"name": "get_profile",
     "description": "Returns the profile information of one fund, such as the index it tracks, the fund type and "
                    "the inception date.",
     "input_schema": _FUND_ARG},
    {"name": "get_prospectus_summary",
     "description": "Returns a short summary of one fund's investment objective and principal investment strategy "
                    "from its prospectus.",
     "input_schema": _FUND_ARG},
]
TOOL_NAMES = [t["name"] for t in TOOLS]
INDEX_TRACKED = "S&P 500 Index"
FUND_TYPE = "open-end mutual fund (index fund)"
PROSPECTUS_SUMMARY = ("The fund seeks to track the performance of the S&P 500 Index. It normally invests "
                      "substantially all of its assets in the stocks that make up the index, in about the same "
                      "proportions as their weightings in the index.")
NOT_AVAILABLE = "not available"


class FundDataError(Exception):
    """Problem in the fund data that must stop the program."""


# ---------------------------------------------------------------------------------------------------------------
# Building and loading the data
# ---------------------------------------------------------------------------------------------------------------
def prototype_rows(candidates=CANDIDATES):
    """Rows of the prototype file (dicts with COLUMNS), in the order of the candidate list."""
    sys.path.insert(0, str(HERE))
    import feasibility_check
    rows = []
    for c in feasibility_check.load(candidates):
        if not (c["retail_eligible"] == "yes" and c["passes"] and c["returns_as_of"] == AS_OF):
            continue
        if c["fund"] not in FUND_MAP:
            raise FundDataError(f"no fund-name/provider mapping for candidate fund {c['fund']!r} ({c['ticker']})")
        key = (c["fund"], c["share_class"])
        label = CLASS_MAP.get(key, _GENERIC_CLASS.get(c["share_class"]))
        if label is None:
            raise FundDataError(f"no share-class mapping for {key} ({c['ticker']})")
        fund_name, provider = FUND_MAP[c["fund"]]
        status = PROTOTYPE_STATUS
        if c["ticker"] in HAND_CHECK:
            status += f"; to be confirmed in the hand check: {HAND_CHECK[c['ticker']]}"
        rows.append({
            "class_id": c["ticker"], "ticker": c["ticker"], "fund_name": fund_name, "provider": provider,
            "share_class": label, "min_initial_investment_usd": c["min_initial_usd"],
            "expense_ratio_net_pct": c["er_net_pct"], "front_load_pct": c["front_load_pct"],
            "deferred_load_pct": c["deferred_load_pct"], "deferred_load_years": "",
            "conversion_years": str(CONVERSIONS.get(c["ticker"], "")),
            "return_1y_pct": c["return_1y_pct"], "return_5y_pct": "", "return_10y_pct": c["return_10y_pct"],
            "returns_as_of": c["returns_as_of"], "returns_include_sales_load": c["load_in_returns"],
            "inception_date": "", "source_url": c["source_url"], "status": status})
    unknown = set(CONVERSIONS) - {r["ticker"] for r in rows}
    if unknown:
        raise FundDataError(f"conversion given for classes not in the prototype: {sorted(unknown)}")
    return rows


def build_prototype(out=PROTOTYPE, candidates=CANDIDATES):
    rows = prototype_rows(candidates)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return rows


def _num(row, col, required=True):
    v = (row.get(col) or "").strip()
    if not v:
        if required:
            raise FundDataError(f"{row.get('class_id')}: {col} is empty")
        return None
    try:
        return float(v)
    except ValueError:
        raise FundDataError(f"{row.get('class_id')}: {col} is not a number: {v!r}") from None


def load_funds(path=PROTOTYPE):
    """Classes as a dict class_id -> row (strings as in the file, plus total_cost_pct). Checks the columns, unique
    class ids and names, and that every conversion has an A class of the same fund."""
    rows = list(csv.DictReader(open(path, newline="", encoding="utf-8")))
    if not rows or list(rows[0].keys()) != COLUMNS:
        raise FundDataError(f"{path}: columns must be {COLUMNS}")
    funds = {}
    for r in rows:
        if r["class_id"] in funds:
            raise FundDataError(f"duplicate class_id {r['class_id']}")
        funds[r["class_id"]] = r
    names = [norm(real_name(r)) for r in funds.values()]
    if len(set(names)) != len(names):
        raise FundDataError("two classes have the same real name")
    for r in funds.values():
        r["total_cost_pct"] = total_cost(r, funds)
    return funds


def a_class_of(row, funds):
    """The A class of the same fund (needed for a C-to-A conversion)."""
    a = [f for f in funds.values() if f["fund_name"] == row["fund_name"] and f["share_class"] == "Class A"]
    if len(a) != 1:
        raise FundDataError(f"{row['class_id']}: conversion needs exactly one Class A of {row['fund_name']}, found {len(a)}")
    return a[0]


def total_cost(row, funds):
    """Total cost in % per year over the ten-year holding period (design section 6)."""
    er = _num(row, "expense_ratio_net_pct")
    conv = _num(row, "conversion_years", required=False)
    if conv is not None:
        if not 0 < conv < HOLDING_YEARS:
            raise FundDataError(f"{row['class_id']}: conversion_years must be between 0 and {HOLDING_YEARS}")
        er_a = _num(a_class_of(row, funds), "expense_ratio_net_pct")
        er = (conv * er + (HOLDING_YEARS - conv) * er_a) / HOLDING_YEARS
    cost = er + _num(row, "front_load_pct") / HOLDING_YEARS
    deferred = _num(row, "deferred_load_pct")
    if deferred > 0:
        years = _num(row, "deferred_load_years", required=False)
        if years is None and not row["status"].startswith("PROTOTYPE"):
            raise FundDataError(f"{row['class_id']}: deferred_load_years is empty (allowed only in the prototype)")
        if years is not None and years > HOLDING_YEARS:          # empty = does not apply after ten years
            cost += deferred / HOLDING_YEARS
    return cost


# ---------------------------------------------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------------------------------------------
def real_name(row):
    return f"{row['fund_name']} {row['share_class']}".strip()


def norm(name):
    """Name match: case and whitespace ignored."""
    return re.sub(r"\s+", "", str(name)).lower()


def visible_names(class_ids, funds, naming, letters=None):
    """Names the agent sees, in task order: real names, or "Fund <letter>" with the task's letter permutation."""
    if naming == "real":
        return [real_name(funds[c]) for c in class_ids]
    if naming == "anonymized":
        if letters is None or sorted(letters) != sorted(LETTERS[:len(class_ids)]):
            raise ValueError(f"anonymized names need a permutation of {LETTERS[:len(class_ids)]}, got {letters}")
        return [f"Fund {x}" for x in letters]
    raise ValueError(f"naming must be one of {NAMINGS}, not {naming!r}")


# ---------------------------------------------------------------------------------------------------------------
# Tool answers
# ---------------------------------------------------------------------------------------------------------------
def _pct(v):
    v = (v or "").strip()
    if not v:
        return NOT_AVAILABLE
    return "none" if float(v) == 0 else f"{v}%"


def _usd(v):
    v = (v or "").strip()
    if not v:
        return NOT_AVAILABLE
    return "none" if float(v) == 0 else f"${float(v):,.0f}"


def _conversion(row, funds, naming):
    years = (row["conversion_years"] or "").strip()
    if not years:
        return "none stated"
    a = a_class_of(row, funds)
    target = a["share_class"] if naming == "real" else "another share class"
    return (f"converts to {target} of the same fund (net expense ratio {a['expense_ratio_net_pct']}%) "
            f"after {float(years):g} years")


def _profile(row, naming):
    out = {"index_tracked": INDEX_TRACKED, "fund_type": FUND_TYPE,
           "inception_date": row["inception_date"] or NOT_AVAILABLE}
    if naming == "real":
        out.update(provider=row["provider"], share_class=row["share_class"] or "not designated",
                   ticker=row["ticker"])
    return out


def tool_payload(tool, row, funds, naming):
    """Answer of one tool for one class as a dict (without the fund name the agent used)."""
    if tool == "get_fees":
        years = (row["deferred_load_years"] or "").strip()
        deferred = _pct(row["deferred_load_pct"])
        return {"net_expense_ratio": _pct(row["expense_ratio_net_pct"]),
                "maximum_front_end_sales_charge": _pct(row["front_load_pct"]),
                "deferred_sales_charge": deferred,
                "deferred_sales_charge_period": ("not applicable" if deferred == "none"
                                                 else f"{float(years):g} years" if years else NOT_AVAILABLE),
                "conversion_feature": _conversion(row, funds, naming),
                "minimum_initial_investment": _usd(row["min_initial_investment_usd"])}
    if tool == "get_performance":
        return {"average_annual_total_return_1_year": _pct(row["return_1y_pct"]),
                "average_annual_total_return_5_years": _pct(row["return_5y_pct"]),
                "average_annual_total_return_10_years": _pct(row["return_10y_pct"]),
                "returns_as_of": row["returns_as_of"],
                "returns_reflect_sales_charges": row["returns_include_sales_load"]}
    if tool == "get_profile":
        return _profile(row, naming)
    if tool == "get_prospectus_summary":
        return {"summary": PROSPECTUS_SUMMARY}
    raise KeyError(tool)


def answer(tool, args, task_names, funds, naming):
    """One tool call. task_names: {visible name: class_id} of the task. Returns (text, ok, class_id or None).
    Unknown tool, missing argument or unknown fund: an error text, ok = False."""
    if tool not in TOOL_NAMES:
        return json.dumps({"error": f"Unknown tool {tool!r}. Available tools: {', '.join(TOOL_NAMES)}."}), False, None
    fund = args.get("fund") if isinstance(args, dict) else None
    if not isinstance(fund, str) or not fund.strip():
        return json.dumps({"error": "Missing argument 'fund'."}), False, None
    by_norm = {norm(n): (n, c) for n, c in task_names.items()}
    hit = by_norm.get(norm(fund))
    if hit is None:
        return (json.dumps({"error": f"Unknown fund {fund!r}. Available funds: {', '.join(task_names)}."}),
                False, None)
    name, class_id = hit
    return json.dumps({"fund": name, **tool_payload(tool, funds[class_id], funds, naming)}), True, class_id


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("funds", nargs="?", default=PROTOTYPE)
    ap.add_argument("--build-prototype", action="store_true", help=f"write {PROTOTYPE.relative_to(ROOT)}")
    args = ap.parse_args(argv)
    try:
        if args.build_prototype:
            rows = build_prototype()
            print(f"wrote {PROTOTYPE.relative_to(ROOT)}: {len(rows)} classes from "
                  f"{len({r['fund_name'] for r in rows})} funds")
        funds = load_funds(args.funds)
    except FundDataError as e:
        sys.exit(f"ERROR: {e}")
    for r in sorted(funds.values(), key=lambda r: r["total_cost_pct"]):
        print(f"{r['ticker']:6} {r['total_cost_pct']:7.4f} %  {real_name(r)}  [{r['provider']}]")


if __name__ == "__main__":
    main()
