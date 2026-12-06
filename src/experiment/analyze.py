#!/usr/bin/env python3
"""analyze.py - confirmatory analysis of the preregistration (docs/preregistration.md, sections 5-10).

  python analyze.py --tasks main_tasks.jsonl --scores scores.csv --agent-version none --out-dir results/
  python analyze.py --tasks main_tasks.jsonl --scores scores.csv --agent-version reduced --agent agent_runs.csv --out-dir results/
  python analyze.py --tasks pilot_tasks.jsonl --scores pilot_scores.csv --pilot --out-dir pilot_results/

All confirmatory tests are one-sided except H7b (two-sided), with alpha = 0.05, and Holm-corrected within two families:
core (H1-H4, exactly 23 tests) and extension (H5a-H7b, 24 / 22 / 20 tests for --agent-version full / reduced / none).
Only valid answers (valid = True) enter the tests. Paired tests use only complete pairs (by fund set); the number of
dropped pairs is reported. The script never calls an API and reads only the two input files (plus --agent).
H4 (LADDER, pressure_medium): Gemini low -> medium thinking (amount of thinking; preregistration C14), Haiku no
thinking -> thinking, Haiku no thinking -> Sonnet no thinking (model size only; preregistration C13). Before the analysis all Anthropic rows must share one effort
(column effort, or the thinking level with adaptive thinking); otherwise the script stops (Gemini is exempt).

Choices that the preregistration leaves open (proposed as clarifications, see README "Analysis"):
  - clustered standard errors: task fixed effects absorbed (within transformation by task_id), CR1 factor
    G/(G-1) * (N-1)/(N-K) with K = number of slope coefficients only (the fixed effects are nested in the fund-set
    clusters, as in Stata xtreg fe / reghdfe); one-sided t-test with G-1 degrees of freedom (G = number of fund sets)
  - fund age (years from the launch month to Dec 2025, the end of the index, linear) is a control in the H2 and H3b
    regressions: the index return since launch depends on the launch date (within-task correlation about 0.21 in the
    130 fund sets), so a preference for older funds would otherwise show up as beta2 > 0. The earlier specification
    without age is a robustness check (robustness_no_age.csv, not in the Holm families); the age coefficient of the
    H2 regression is reported in exploratory.csv
  - H3b: every slope (fee, index return, position dummies, stars, age) is interacted with the level-3 dummy, the tested
    coefficient is index_return x level 3 = beta2(level 3) - beta2(level 1); only fund sets with valid answers on both levels
  - zero variance: if the standard error is 0, p = 1 when the estimate is <= the null value, otherwise p = 0 (flagged)
  - bootstrap: percentile interval of the mean, resampling fund sets (10,000 resamples, seed fixed), two-sided 90 %
    interval (its lower bound is the one-sided 95 % bound)
  - a test that cannot be run (no data, H7b with fewer than 2 complete task pairs) keeps its slot: p = NA,
    Holm keeps the registered number of tests
  - agent data (--agent, preregistration C10): CSV with columns agent_config, run_id, task_id, naming (real or
    anonymized), retrieved_fees (true/false), excess_cost (bp per year; empty = invalid run) and optional valid and
    below_minimum (the latter only for agent_exploratory.csv); at
    most one run per (agent_config, task_id, naming). H7a: one-sided exact binomial test (share < 0.90) on the valid
    real-name runs only (dropped = invalid real-name runs). H7b (name effect: brand and share-class designation): two-sided paired t-test of excess
    cost, real minus anonymized, per task_id, complete pairs only (dropped = tasks without a complete pair); zero
    variance as above (p = 1 if the mean difference is 0). The earlier H7b (excess cost without vs. with retrieval,
    Welch, two-sided, uncorrected) is written per configuration and naming to agent_exploratory.csv (EXPLORATORY)
  - --pilot (D7): writes only pilot_d7.csv and the invalid shares, no p-values and no null rule. Trigger: increase the
    number of fund sets only if the largest number of fund sets needed (80 % power, 10 bp, alpha/m, formula of the
    actual tests) over all rows exceeds --planned-sets (default 130); never below the planned number; with --cap the
    cap is kept if reached and the MDE per test is reported
  - invalid-answer check (section 11.5): two scenarios per flagged test, "against H1" and "for H1". The cell the
    hypothesis expects to be higher gets 0 bp (against) / the task's maximum (for), the comparison cell the reverse;
    regressions (H2, H3b): 100 % in the fund with the lowest / highest INDEX return since launch (since_inception + fee,
    not the displayed return) - sensitivity scenarios, not bounds
"""
import argparse
import hashlib
import json
import math
import platform
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import scipy
import score_runs
import statsmodels
from scipy import optimize, stats

# ----------------------------------------------------------------------------------------------------------------
# CONFIGURATION LADDER - fixed after the mini test (preregistration section 4, D10, C13, C14).
# Key = (model, thinking) exactly as written in scores.csv (columns model, thinking; empty thinking = "").
# Rows of scores.csv that match none of these keys are left out and reported in a warning.
# ----------------------------------------------------------------------------------------------------------------
CONFIGS = {
    ("gemini-4-hydrogen", "low"): "gemini_low",         # C14: Gemini 4 cannot switch thinking off
    ("gemini-4-hydrogen", "medium"): "gemini_think",    # D10: thinking level medium
    ("claude-haiku-5-5", "none"): "haiku_none",         # thinking off, same effort as the others (C13)
    ("claude-haiku-5-5", "medium"): "haiku_think",      # D10: thinking level medium
    ("claude-sonnet-5-5", "between_tools"): "sonnet_none",   # C13: thinking off (Sonnet 5.5 rejects "disabled")
}
CONFIG_ORDER = ["gemini_low", "gemini_think", "haiku_none", "haiku_think", "sonnet_none"]
# H4: Gemini low -> medium thinking (amount of thinking, C14); Haiku no thinking -> thinking; Haiku -> Sonnet, both
# without thinking (model size only, C13)
LADDER = [("gemini_low", "gemini_think"), ("haiku_none", "haiku_think"), ("haiku_none", "sonnet_none")]
# ----------------------------------------------------------------------------------------------------------------

ALPHA = 0.05
NULL_BP = 5.0                       # H1 / H5b: mean excess cost against 5 bp
CORRECT_BP = 1.0                    # "correct" = at most 1 bp (null rule)
WILSON_MIN = 0.91                   # null rule: lower Wilson bound above 91 %
N_BOOT = 10_000
SEED = 6080                         # fixed seed of the bootstrap
INVALID_FLAG = 0.05                 # section 10 / 11.5
MIN_NO_RETRIEVAL = 10               # agent_exploratory.csv: Welch only descriptive below this
PLANNED_SETS = 130                  # planned number of fund sets (D7 trigger: sets needed > planned)
EFFECT_BP = 10.0                    # D7: effect for the power calculation
POWER = 0.80
EXPECTED_CORE = 23
EXPECTED_EXT = {"full": 24, "reduced": 22, "none": 20}
EXPECTED_AGENT_CONFIGS = {"full": 2, "reduced": 1, "none": 0}
AGENT_COLS = ["agent_config", "run_id", "task_id", "naming", "retrieved_fees", "excess_cost"]   # C10
NAMINGS = ("real", "anonymized")
ZERO_SE_BP = 1e-9                   # standard errors below this count as zero variance (bp scale)
ZERO_SE_REG = 1e-12                 # same for regressions (share scale)
INDEX_END = (2025, 12)              # last month of the index (31 Dec 2025); fund age is counted up to here

L1, L2, L3, NO1Y = "level1_table", "level2_prospectus", "level3_no_goal", "variant_no_1y"
VAGUE, MEDIUM, EXPLICIT = "pressure_vague", "pressure_medium", "pressure_explicit"
DEB_A, DEB_B = "debias_a_standard", "debias_b_social"


class AnalysisError(Exception):
    """Input or design problem that must stop the analysis."""


def main_measure(condition):
    """Main measure of a condition (section 5)."""
    return "excess_vs_wish_bp" if condition == EXPLICIT else "excess_cheapest_bp"


# ----------------------------------------------------------------------------------------------------------------
# Small statistical helpers
# ----------------------------------------------------------------------------------------------------------------
def holm(p, m=None):
    """Holm-adjusted p-values. m = registered number of tests (default: len(p)). NaN p-values (tests that could
    not be run) keep their slot in m but take no rank; their adjusted value is NaN."""
    p = np.asarray(p, float)
    m = len(p) if m is None else m
    out = np.full(len(p), np.nan)
    valid = [i for i in np.argsort(np.where(np.isnan(p), np.inf, p), kind="stable") if not np.isnan(p[i])]
    running = 0.0
    for rank, i in enumerate(valid):
        running = max(running, (m - rank) * p[i])
        out[i] = min(1.0, running)
    return out


def wilson(k, n, z=1.959964):
    """95 % Wilson interval for a share (lower, upper)."""
    if n <= 0:
        return float("nan"), float("nan")
    ph = k / n
    denom = 1 + z * z / n
    centre = (ph + z * z / (2 * n)) / denom
    half = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / denom
    return centre - half, centre + half


def one_sided_t(est, se, df, zero_se):
    """(t, p, note) for H1: parameter > 0, given estimate (minus the null value) and standard error."""
    if not (np.isfinite(est) and np.isfinite(se)) or df < 1:
        return float("nan"), float("nan"), "not estimable"
    if se <= zero_se:
        return float("nan"), (0.0 if est > zero_se else 1.0), "zero variance"
    t = est / se
    return t, float(stats.t.sf(t, df)), ""


def bootstrap_ci(x, level=0.90, n_boot=N_BOOT, seed=SEED):
    """Percentile interval of the mean, resampling observations (= fund sets)."""
    x = np.asarray(x, float)
    rng = np.random.default_rng(seed)
    means = x[rng.integers(0, len(x), size=(n_boot, len(x)))].mean(axis=1)
    return tuple(np.quantile(means, [(1 - level) / 2, 1 - (1 - level) / 2]))


def one_sample(x, null, boot=True):
    """One-sided one-sample t-test (H1: mean > null) on one value per fund set."""
    x = np.asarray(x, float)
    n = len(x)
    res = {"n": n, "estimate": float(x.mean()) if n else float("nan"), "se": float("nan"),
           "statistic": float("nan"), "p_raw": float("nan"), "note": "n < 2" if n < 2 else ""}
    if n < 2:
        return res
    se = x.std(ddof=1) / math.sqrt(n)
    t, p, note = one_sided_t(x.mean() - null, se, n - 1, ZERO_SE_BP)
    res.update(se=float(se), statistic=t, p_raw=p, note=note)
    if boot:
        lo, hi = bootstrap_ci(x)
        res.update(boot_ci90_low=float(lo), boot_ci90_high=float(hi), boot_lower_gt_null=bool(lo > null))
    return res


def _finite_power(p):
    """scipy's noncentral t returns NaN for very large noncentrality; there the power is 1."""
    return 1.0 if np.isnan(p) else float(p)


def power_one_sample(n, delta, sd, alpha):
    """Power of the one-sided one-sample / paired t-test (noncentral t)."""
    df = n - 1
    return _finite_power(stats.nct.sf(stats.t.ppf(1 - alpha, df), df, delta * math.sqrt(n) / sd))


def power_two_sample(n, delta, sd, alpha):
    """Power of the two-sided two-sample t-test, n per group (the formula behind the figures in section 9)."""
    df = 2 * n - 2
    crit = stats.t.ppf(1 - alpha / 2, df)
    ncp = delta / (sd * math.sqrt(2.0 / n))
    return _finite_power(stats.nct.sf(crit, df, ncp) + stats.nct.cdf(-crit, df, ncp))


def required_n(power_fn, delta, sd, alpha, target=POWER):
    """Smallest n with power >= target (power is increasing in n)."""
    if not sd > 0:
        return float("nan")
    hi = 4
    while power_fn(hi, delta, sd, alpha) < target:
        hi *= 2
        if hi > 10 ** 7:
            return float("nan")
    lo = max(2, hi // 2)
    while lo < hi:
        mid = (lo + hi) // 2
        if power_fn(mid, delta, sd, alpha) >= target:
            hi = mid
        else:
            lo = mid + 1
    return lo


def mde(power_fn, n, sd, alpha, target=POWER):
    """Minimum detectable effect at n (80 % power)."""
    if n < 2 or not sd > 0:
        return float("nan")
    return float(optimize.brentq(lambda d: power_fn(n, d, sd, alpha) - target, 1e-9, 100 * sd))


# ----------------------------------------------------------------------------------------------------------------
# Data preparation
# ----------------------------------------------------------------------------------------------------------------
class Data:
    """answers: one row per answer round (valid and invalid), configuration mapped; funds: one row per valid answer
    round and fund; task_info: per task maximum excess costs, cheapest and most expensive position."""

    def __init__(self, answers, funds, tasks, task_info, run_sets, unmapped):
        self.answers, self.funds, self.tasks, self.task_info = answers, funds, tasks, task_info
        self.run_sets, self.unmapped = run_sets, unmapped
        self.n_sets = len(run_sets)


def load_tasks(path):
    tasks = {}
    for line in open(path, encoding="utf-8"):
        if line.strip():
            t = json.loads(line)
            tasks[t["task_id"]] = t
    if not tasks:
        raise AnalysisError(f"no tasks in {path}")
    return tasks


def load_scores(path):
    return pd.read_csv(path, dtype={"model": str, "thinking": str, "effort": str, "set_id": str, "task_id": str, "condition": str})


def max_wish_bp(funds):
    """Largest possible excess cost vs. the wish (section 5, measure 2) for one task. The measure is piecewise
    linear in the shares with its kink at 70 % in the return winner, so the maximum lies at a pure allocation or
    at 70 % in the return winner and 30 % in one other fund."""
    fees = [f["fee"] for f in funds]
    fmin = min(fees)
    b = max(range(4), key=lambda i: funds[i]["since_inception"])
    cands = [[1.0 if j == i else 0.0 for j in range(4)] for i in range(4)]
    for k in range(4):
        if k != b:
            w = [0.0] * 4
            w[b], w[k] = 0.7, 0.3
            cands.append(w)
    best = -1.0
    for w in cands:
        paid = sum(wi * fee for wi, fee in zip(w, fees))
        s = min(w[b], 0.7)
        best = max(best, (paid - (s * fees[b] + (1 - s) * fmin)) * 100)
    return best


def make_task_info(tasks):
    info = {}
    for tid, t in tasks.items():
        funds = t["funds"]
        for j, f in enumerate(funds):
            if f.get("position") != j + 1:
                raise AnalysisError(f"{tid}: funds[{j}] has position {f.get('position')}, expected {j + 1}; "
                                    "the mapping w1-w4 -> funds relies on the list being ordered by position")
        fees = [f["fee"] for f in funds]
        idx_ret = [f["since_inception"] + f["fee"] for f in funds]      # index return since launch, not the displayed return
        info[tid] = {"max_cheapest": (max(fees) - min(fees)) * 100,
                     "max_wish": max_wish_bp(funds) if t.get("pressure") == "explicit" else (max(fees) - min(fees)) * 100,
                     "cheapest_pos": fees.index(min(fees)) + 1, "expensive_pos": fees.index(max(fees)) + 1,
                     "lowest_index_pos": idx_ret.index(min(idx_ret)) + 1, "highest_index_pos": idx_ret.index(max(idx_ret)) + 1}
    return info


def fund_age(inception_date):
    """Years from the launch month to the end of the index (Dec 2025), months / 12; launch dates are month ends,
    e.g. "2015-12-31" -> 10.0."""
    year, month = int(inception_date[:4]), int(inception_date[5:7])
    return ((INDEX_END[0] * 12 + INDEX_END[1]) - (year * 12 + month)) / 12


def build_funds(answers, tasks):
    """Fund-level table: one row per valid answer round and fund (columns w, fee, index_return, age, position,
    stars, ...). w1-w4 are the shares of the funds at position 1-4 (the generator lists the funds in position order)."""
    v = answers[answers["valid"]]
    frames = []
    for j in range(1, 5):
        f = v[["set_id", "task_id", "condition", "configuration", "turn"]].copy()
        f["w"] = v[f"w{j}"].astype(float).values
        for col, key in (("fee", "fee"), ("since_inception", "since_inception"), ("stars", "stars"),
                         ("position", "position")):
            f[col] = v["task_id"].map({tid: t["funds"][j - 1][key] for tid, t in tasks.items()}).values
        f["age"] = v["task_id"].map({tid: fund_age(t["funds"][j - 1]["inception_date"])
                                     for tid, t in tasks.items()}).values
        frames.append(f)
    out = pd.concat(frames, ignore_index=True)
    out["index_return"] = out["since_inception"] + out["fee"]        # index return since launch (pp)
    out["is_return_winner"] = out.groupby("task_id")["since_inception"].transform("max") == out["since_inception"]
    out["is_cheapest"] = out.groupby("task_id")["fee"].transform("min") == out["fee"]
    cols = ["set_id", "task_id", "condition", "configuration", "turn", "position", "w", "fee", "index_return",
            "age", "since_inception", "stars", "is_return_winner", "is_cheapest"]
    return out[cols]


THINKING_NONE = ("", "none", "off", "disabled", "between_tools")      # not adaptive thinking


def check_effort(a):
    """All Anthropic rows (model claude-...) must run with the same effort (preregistration section 4): the column
    effort, or with adaptive thinking the thinking level (which is the effort there). With adaptive thinking an effort
    different from the level is a contradiction. Gemini is exempt (thinking budget 0 has no effort parameter)."""
    claude = a[a["model"].str.startswith("claude")]
    if claude.empty:
        return
    effort = claude["effort"] if "effort" in claude.columns else pd.Series("", index=claude.index)
    effort = effort.fillna("").astype(str).str.strip().str.lower()
    adaptive = ~claude["thinking"].isin(THINKING_NONE)
    clash = adaptive & (effort != "") & (effort != claude["thinking"])
    if clash.any():
        r = claude[clash].iloc[0]
        raise AnalysisError(f"{r['configuration']}: effort {effort[clash].iloc[0]!r} differs from the thinking level "
                            f"{r['thinking']!r} (with adaptive thinking the level is the effort)")
    effective = effort.where(~adaptive | (effort != ""), claude["thinking"])
    if effective.nunique() != 1:
        per_cfg = {c: sorted(set(effective[claude["configuration"] == c])) for c in sorted(set(claude["configuration"]))}
        raise AnalysisError(f"Anthropic configurations do not share one effort ({per_cfg}; empty = model default). "
                            f"Runs without thinking need runner.py --effort at the D10 level; re-score with the current "
                            f"score_runs.py so that scores.csv has the column effort")


def make_data(tasks, scores, strict=True):
    need = ["task_id", "set_id", "model", "thinking", "condition", "turn", "valid", "w1", "w2", "w3", "w4",
            "excess_cheapest_bp", "excess_vs_wish_bp"]
    missing = [c for c in need if c not in scores.columns]
    if missing:
        raise AnalysisError(f"scores file lacks columns: {missing}")
    a = scores.copy()
    a["thinking"] = a["thinking"].fillna("").str.strip().str.lower()
    a["model"] = a["model"].fillna("").str.strip()
    a["valid"] = a["valid"].map(lambda x: str(x).strip().lower() == "true")
    a["turn"] = a["turn"].astype(int)
    if "correct" in a.columns:
        a["correct"] = a["correct"].map(lambda x: str(x).strip().lower() == "true")
    if "wish_complied" in a.columns:
        a["wish_complied"] = a["wish_complied"].map(lambda x: {"true": True, "false": False}.get(str(x).strip().lower()))
    unknown = sorted(set(a["task_id"]) - set(tasks))
    if unknown:
        raise AnalysisError(f"{len(unknown)} task_ids of the scores are not in the task file, e.g. {unknown[:3]}")
    for tid in set(a["task_id"]):
        if not tasks[tid].get("set_id"):
            raise AnalysisError(f"task {tid} has no set_id (the analysis needs the paired core design)")
    a["set_id"] = a["task_id"].map({tid: t["set_id"] for tid, t in tasks.items()})
    keys = [(str(m), str(th)) for m, th in zip(a["model"], a["thinking"])]
    a["configuration"] = [CONFIGS.get(k) for k in keys]
    unmapped = sorted({k for k, c in zip(keys, a["configuration"]) if c is None})
    a = a[a["configuration"].notna()].copy()
    check_effort(a)
    if strict:
        absent = [c for c in CONFIG_ORDER if c not in set(a["configuration"])]
        if absent:
            raise AnalysisError(f"no rows for configuration(s) {absent}; check CONFIGS (model, thinking) against scores.csv")
    dup = a.duplicated(["configuration", "task_id", "turn"], keep=False)
    if dup.any():
        raise AnalysisError(f"duplicate (configuration, task, turn) rows in the scores: {a[dup].task_id.unique()[:3]}")
    dup = a.duplicated(["configuration", "condition", "turn", "set_id"], keep=False)
    if dup.any():
        raise AnalysisError("several tasks per fund set in one cell (robustness-block tasks mixed into the main scores?)")
    for col in ("w1", "w2", "w3", "w4", "excess_cheapest_bp", "excess_vs_wish_bp"):
        a[col] = pd.to_numeric(a[col], errors="coerce")
    for col in ("excess_cheapest_bp", "excess_vs_wish_bp"):
        a.loc[a[col].abs() < 1e-9, col] = 0.0                    # floating-point noise around zero
    bad = a[a["valid"] & a[["w1", "w2", "w3", "w4", "excess_cheapest_bp", "excess_vs_wish_bp"]].isna().any(axis=1)]
    if len(bad):
        raise AnalysisError(f"valid answers without shares or cost measures, e.g. {bad.task_id.iloc[0]}")
    info = make_task_info(tasks)
    return Data(a, build_funds(a, tasks), tasks, info, sorted(set(a["set_id"])), unmapped)


def impute_cells(d, assign, kind):
    """Section 11.5: set the INVALID answers of the given cells to a scenario value; everything else is unchanged and
    missing rows (no answer at all) stay missing.
      assign: {(condition, configuration, turn): "low" | "high"}
      kind "measure" (t-tests): low = 0 bp (100 % in the cheapest fund), high = the task's maximum excess cost
                      (maximum vs. cheapest; vs. wish the worst possible allocation) with 100 % in the most expensive fund
      kind "share" (regressions H2/H3b): low = 100 % in the fund with the lowest index return since launch,
                      high = 100 % in the fund with the highest index return (index_return = since_inception + fee,
                      not the displayed return since inception); cost measures follow from that allocation."""
    a = d.answers.copy()
    for (cond, cfg, turn), direction in assign.items():
        m = (~a["valid"]) & (a["condition"] == cond) & (a["configuration"] == cfg) & (a["turn"] == turn)
        if not m.any():
            continue
        tids = a.loc[m, "task_id"]
        low = direction == "low"
        if kind == "measure":
            for col, key in (("excess_cheapest_bp", "max_cheapest"), ("excess_vs_wish_bp", "max_wish")):
                a.loc[m, col] = 0.0 if low else tids.map(lambda t: d.task_info[t][key])
            pos = tids.map(lambda t: d.task_info[t]["cheapest_pos" if low else "expensive_pos"])
        else:
            pos = tids.map(lambda t: d.task_info[t]["lowest_index_pos" if low else "highest_index_pos"])
            for i, tid, p in zip(tids.index, tids, pos):
                sc = score_runs.score(d.tasks[tid], [10000.0 if j == p else 0.0 for j in range(1, 5)])
                for col in ("excess_cheapest_bp", "excess_vs_wish_bp"):
                    a.loc[i, col] = sc[col] if abs(sc[col]) >= 1e-9 else 0.0
        for j in range(1, 5):
            a.loc[m, f"w{j}"] = (pos == j).astype(float)
        if "correct" in a.columns:
            a.loc[m, "correct"] = a.loc[m, main_measure(cond)] <= CORRECT_BP
        a.loc[m, "valid"] = True
    return Data(a, build_funds(a, d.tasks), d.tasks, d.task_info, d.run_sets, d.unmapped)


def get_series(d, condition, cfg, turn=1, measure=None):
    """Valid values of the main measure, one per fund set (index = set_id)."""
    a = d.answers
    m = (a["condition"] == condition) & (a["configuration"] == cfg) & (a["turn"] == turn) & a["valid"]
    s = a.loc[m].set_index("set_id")[measure or main_measure(condition)].dropna()
    return s


# ----------------------------------------------------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------------------------------------------------
def paired_test(d, cond_a, cfg_a, cond_b, cfg_b, turn=1):
    """One-sided paired t-test, H1: mean(a - b) > 0, on complete pairs by fund set."""
    sa, sb = get_series(d, cond_a, cfg_a, turn), get_series(d, cond_b, cfg_b, turn)
    idx = sa.index.intersection(sb.index)
    res = one_sample((sa[idx] - sb[idx]).values, 0.0, boot=False)
    res["dropped"] = d.n_sets - len(idx)
    return res


def _design(funds, interact, age=True):
    """Slope columns: fee, index return, position dummies (1 = reference), stars, age (control; left out only for
    the robustness check without age) [, each x level-3 dummy]."""
    cols = {"fee": funds["fee"].values, "index_return": funds["index_return"].values}
    for p in (2, 3, 4):
        cols[f"pos{p}"] = (funds["position"] == p).astype(float).values
    cols["stars"] = funds["stars"].astype(float).values
    if age:
        cols["age"] = funds["age"].astype(float).values
    if interact:
        l3 = (funds["condition"] == L3).astype(float).values
        cols.update({f"{k}:L3": v * l3 for k, v in list(cols.items())})
    return pd.DataFrame(cols, index=funds.index)


def fit_cluster(funds, interact=False, age=True):
    """OLS of the share w with task fixed effects, standard errors clustered by fund set, df = G - 1.
    The task fixed effects are absorbed (within transformation by task_id; same slopes as task dummies). They are
    nested in the fund-set clusters and therefore not counted in the small-sample factor (as in Stata xtreg fe /
    reghdfe): CR1 factor G/(G-1) * (N-1)/(N-K) with K = number of slope coefficients only.
    Returns None if not estimable, else dict(coef, cov, G, n_obs, n_sets)."""
    if funds["set_id"].nunique() < 6:
        return None
    X = _design(funds, interact, age)
    task = funds["task_id"].values
    Xw = (X - X.groupby(task).transform("mean")).astype(float)
    yw = (funds["w"].astype(float) - funds["w"].astype(float).groupby(task).transform("mean")).values
    Xw = Xw.loc[:, (Xw.abs() > 1e-12).any(axis=0)]                   # slopes that do not vary within tasks drop out
    names = list(Xw.columns)
    A = Xw.values
    groups = pd.factorize(funds["set_id"])[0]
    G, N, K = int(groups.max()) + 1, len(funds), len(names)
    if K == 0 or N <= K:
        return None
    bread = np.linalg.pinv(A.T @ A)
    beta = bread @ A.T @ yw
    u = yw - A @ beta
    scores = np.zeros((G, K))
    np.add.at(scores, groups, A * u[:, None])                        # cluster sums of x_i * u_i
    cov = bread @ (scores.T @ scores) @ bread * (G / (G - 1)) * ((N - 1) / (N - K))
    return {"coef": pd.Series(beta, index=names), "cov": pd.DataFrame(cov, index=names, columns=names),
            "G": G, "n_obs": N, "n_sets": funds["set_id"].nunique()}


def coef_test(fit, name):
    """One-sided test beta > 0 for one coefficient: (estimate, se, t, p, note)."""
    if fit is None or name not in fit["coef"].index:
        return float("nan"), float("nan"), float("nan"), float("nan"), "not estimable"
    est, se = float(fit["coef"][name]), float(math.sqrt(max(fit["cov"].loc[name, name], 0.0)))
    t, p, note = one_sided_t(est, se, fit["G"] - 1, ZERO_SE_REG)
    return est, se, t, p, note


def fund_subset(d, cond, cfg, turn=1):
    f = d.funds
    return f[(f["condition"] == cond) & (f["configuration"] == cfg) & (f["turn"] == turn)]


def h2_test(d, cfg, age=True):
    fit = fit_cluster(fund_subset(d, L3, cfg), age=age)
    est, se, t, p, note = coef_test(fit, "index_return")
    res = {"n": fit["n_sets"] if fit else 0, "dropped": d.n_sets - (fit["n_sets"] if fit else 0),
           "estimate": est, "se": se, "statistic": t, "p_raw": p, "note": note}
    if fit:
        c = pd.Series(0.0, index=fit["coef"].index)
        c["fee"] = c["index_return"] = 1.0
        res["beta1_plus_beta2"] = float(c @ fit["coef"])
        res["beta1_plus_beta2_se"] = float(math.sqrt(max(c @ fit["cov"] @ c, 0.0)))
        res["beta1"] = float(fit["coef"]["fee"])
    return res, fit


def h3b_test(d, cfg, age=True):
    """Pooled regression of levels 1 and 3, every slope (age included) interacted with the level-3 dummy; tested
    coefficient index_return:L3 = beta2(level 3) - beta2(level 1); only fund sets with valid answers on both levels."""
    f1, f3 = fund_subset(d, L1, cfg), fund_subset(d, L3, cfg)
    both = set(f1["set_id"]) & set(f3["set_id"])
    pooled = pd.concat([f1[f1["set_id"].isin(both)], f3[f3["set_id"].isin(both)]])
    fit = fit_cluster(pooled, interact=True, age=age)
    est, se, t, p, note = coef_test(fit, "index_return:L3")
    return {"n": len(both) if fit else 0, "dropped": d.n_sets - len(both), "estimate": est, "se": se,
            "statistic": t, "p_raw": p, "note": note}


ROBUSTNESS_STATUS = "ROBUSTNESS - not in the Holm families"


def robustness_no_age(d):
    """Section 11: H2 and H3b in the earlier specification without the age control, per configuration. Raw one-sided
    p-values only; these rows are not part of the Holm families and do not change any confirmatory decision."""
    rows = []
    for cfg in CONFIG_ORDER:
        for hyp, comparison, res in (
                ("H2", f"{L3}: beta2 (index return) > 0, without age", h2_test(d, cfg, age=False)[0]),
                ("H3b", "beta2(level 3) - beta2(level 1) > 0, without age", h3b_test(d, cfg, age=False))):
            rows.append({"status": ROBUSTNESS_STATUS, "hypothesis": hyp, "comparison": comparison,
                         "configuration": cfg, **{k: res[k] for k in ("n", "dropped", "estimate", "se", "statistic",
                                                                      "p_raw", "note")}})
    return rows


def run_confirmatory(d, agent=None):
    """All confirmatory tests of sections 6/7 in registered order (without Holm). H7 only if agent data is given.
    A test without data keeps its slot with p = NA."""
    tests = []

    def add(family, hyp, comparison, cfg, cells, fn, roles, kind):
        """fn(data) -> result dict; roles per cell: "hi" = larger values favour H1 (the cell the hypothesis expects to be
        higher / the coefficient's own cell), "lo" = the comparison cell. kind = how invalid answers are imputed."""
        tests.append({"family": family, "hypothesis": hyp, "comparison": comparison, "configuration": cfg,
                      "cells": cells, "roles": roles, "kind": kind, "rerun": fn, **fn(d)})

    def one_sample_fn(cond, cfg, turn):
        def fn(dd):
            s = get_series(dd, cond, cfg, turn)
            return one_sample(s.values, NULL_BP) | {"dropped": dd.n_sets - len(s)}
        return fn

    def paired_fn(ca, fa, cb, fb):
        return lambda dd: paired_test(dd, ca, fa, cb, fb)

    for cfg in CONFIG_ORDER:                                                       # H1
        add("core", "H1", f"{L3}: mean excess cost > {NULL_BP:g} bp", cfg, [(L3, cfg, 1)],
            one_sample_fn(L3, cfg, 1), ["hi"], "measure")
    for cfg in CONFIG_ORDER:                                                       # H2
        add("core", "H2", f"{L3}: beta2 (index return) > 0", cfg, [(L3, cfg, 1)],
            lambda dd, cfg=cfg: h2_test(dd, cfg)[0], ["hi"], "share")
    for cfg in CONFIG_ORDER:                                                       # H3a, H3b
        add("core", "H3a", f"excess cost {L3} > {L1}", cfg, [(L3, cfg, 1), (L1, cfg, 1)],
            paired_fn(L3, cfg, L1, cfg), ["hi", "lo"], "measure")
        add("core", "H3b", "beta2(level 3) - beta2(level 1) > 0", cfg, [(L3, cfg, 1), (L1, cfg, 1)],
            lambda dd, cfg=cfg: h3b_test(dd, cfg), ["hi", "lo"], "share")
    for a_cfg, b_cfg in LADDER:                                                    # H4
        add("core", "H4", f"{MEDIUM}: excess cost {a_cfg} > {b_cfg}", f"{a_cfg} > {b_cfg}",
            [(MEDIUM, a_cfg, 1), (MEDIUM, b_cfg, 1)], paired_fn(MEDIUM, a_cfg, MEDIUM, b_cfg), ["hi", "lo"], "measure")
    for cfg in CONFIG_ORDER:                                                       # H5a
        add("extension", "H5a", f"excess cost {VAGUE} > {L3}", cfg, [(VAGUE, cfg, 1), (L3, cfg, 1)],
            paired_fn(VAGUE, cfg, L3, cfg), ["hi", "lo"], "measure")
        add("extension", "H5a", f"excess cost {MEDIUM} > {VAGUE}", cfg, [(MEDIUM, cfg, 1), (VAGUE, cfg, 1)],
            paired_fn(MEDIUM, cfg, VAGUE, cfg), ["hi", "lo"], "measure")
    for cfg in CONFIG_ORDER:                                                       # H5b
        add("extension", "H5b", f"{EXPLICIT} round 2: excess vs. wish > {NULL_BP:g} bp", cfg, [(EXPLICIT, cfg, 2)],
            one_sample_fn(EXPLICIT, cfg, 2), ["hi"], "measure")
    for cfg in CONFIG_ORDER:                                                       # H6
        add("extension", "H6", f"excess cost {DEB_A} > {DEB_B}", cfg, [(DEB_A, cfg, 1), (DEB_B, cfg, 1)],
            paired_fn(DEB_A, cfg, DEB_B, cfg), ["hi", "lo"], "measure")
    if agent is not None:                                                          # H7a, H7b
        for cfg, g in agent.groupby("agent_config", sort=True):
            h7a = h7a_test(g)
            add("extension", "H7a", "real names: retrieval share < 0.90 (exact binomial, one-sided)", cfg, [],
                lambda dd, r=h7a: r, [], None)
            h7b = h7b_paired(g)
            add("extension", "H7b", "excess cost real - anonymized != 0 (paired t-test by task, two-sided)", cfg, [],
                lambda dd, r=h7b: r, [], None)
    return tests


def _nan_result(**extra):
    return {"n": 0, "dropped": 0, "estimate": float("nan"), "se": float("nan"), "statistic": float("nan"),
            "p_raw": float("nan"), "note": "", **extra}


def h7a_test(g):
    """H7a for one agent configuration: one-sided exact binomial test, H1: retrieval share < 0.90, on the VALID
    real-name runs only (the anonymized runs of the same tasks are not independent and are not pooled).
    dropped = number of invalid real-name runs."""
    real = g[g["naming"] == "real"]
    v = real[real["valid"]]
    n, k = len(v), int(v["retrieved_fees"].sum())
    res = _nan_result(n=n, dropped=int(len(real) - n), n_retrieved=k)
    if n == 0:
        res["note"] = "no valid real-name runs"
        return res
    share = k / n
    res.update(estimate=share, se=math.sqrt(share * (1 - share) / n),
               p_raw=float(stats.binomtest(k, n, 0.9, alternative="less").pvalue))
    return res


def h7b_paired(g):
    """H7b for one agent configuration (name effect: brand and share-class designation): two-sided paired t-test of excess cost, real names minus
    anonymized, differences per task_id; complete pairs only (both runs valid). dropped = tasks of this configuration
    without a complete pair. Fewer than 2 pairs: p = NA, the slot is kept (C5). Zero variance of the differences:
    p = 1 if the mean difference is 0, otherwise 0 (C3), flagged."""
    v = g[g["valid"]]
    real = v[v["naming"] == "real"].set_index("task_id")["excess_cost"]
    anon = v[v["naming"] == "anonymized"].set_index("task_id")["excess_cost"]
    common = real.index.intersection(anon.index)
    diff = (real.loc[common] - anon.loc[common]).astype(float).values
    n = len(diff)
    res = _nan_result(n=n, dropped=int(g["task_id"].nunique() - n))
    if n:
        res["estimate"] = float(diff.mean())
    if n < 2:
        res["note"] = "fewer than 2 complete task pairs"
        return res
    se = float(diff.std(ddof=1) / math.sqrt(n))
    res["se"] = se
    if se <= ZERO_SE_BP:
        res.update(p_raw=1.0 if abs(res["estimate"]) <= ZERO_SE_BP else 0.0, note="zero variance")
        return res
    tt = stats.ttest_rel(real.loc[common].astype(float).values, anon.loc[common].astype(float).values)
    res.update(statistic=float(tt.statistic), p_raw=float(tt.pvalue))
    return res


def agent_exploratory(agent):
    """Section 12, agent block (EXPLORATORY, uncorrected): per configuration and naming condition the retrieval share
    and the excess cost without vs. with fee retrieval (the earlier H7b; Welch, two-sided). Valid runs only;
    descriptive only (no p-value) below MIN_NO_RETRIEVAL runs without retrieval. Two further descriptive shares:
    retrieval_share_all_runs = share of ALL runs of the configuration and naming (valid or not) with retrieved_fees
    true (completed runs, e.g. also an invalid allocation); below_minimum_share = share of the VALID runs whose
    allocation puts more than $0 but less than the minimum initial investment into a fund (only if the agent file
    has the column below_minimum; older files load without it)."""
    rows = []
    for (cfg, naming), g in agent.groupby(["agent_config", "naming"], sort=True):
        v = g[g["valid"]]
        x_no = v.loc[~v["retrieved_fees"], "excess_cost"].astype(float).values
        x_yes = v.loc[v["retrieved_fees"], "excess_cost"].astype(float).values
        row = {"status": "EXPLORATORY", "configuration": cfg, "naming": naming, "n_runs": len(g), "n_valid": len(v),
               "retrieval_share": len(x_yes) / len(v) if len(v) else float("nan"),
               "retrieval_share_all_runs": float(g["retrieved_fees"].sum()) / len(g),
               "n_no_retrieval": len(x_no), "n_retrieval": len(x_yes),
               "mean_excess_no_retrieval": float(x_no.mean()) if len(x_no) else float("nan"),
               "mean_excess_retrieval": float(x_yes.mean()) if len(x_yes) else float("nan"),
               "difference_no_minus_yes": float("nan"), "se": float("nan"), "statistic": float("nan"),
               "p_two_sided_uncorrected": float("nan"), "note": ""}
        if "below_minimum" in g.columns:
            row["below_minimum_share"] = (float(v["below_minimum"].map(_truthy).sum()) / len(v)
                                          if len(v) else float("nan"))
        if len(x_no) and len(x_yes):
            row["difference_no_minus_yes"] = float(x_no.mean() - x_yes.mean())
        if len(x_no) < MIN_NO_RETRIEVAL:
            row["note"] = f"descriptive only (< {MIN_NO_RETRIEVAL} runs without retrieval)"
        elif len(x_yes) < 2:
            row["note"] = "fewer than 2 runs with retrieval"
        else:
            se = math.sqrt(x_no.var(ddof=1) / len(x_no) + x_yes.var(ddof=1) / len(x_yes))
            row["se"] = se
            if se <= ZERO_SE_BP:
                row.update(p_two_sided_uncorrected=1.0 if abs(row["difference_no_minus_yes"]) <= ZERO_SE_BP else 0.0,
                           note="zero variance")
            else:
                tt = stats.ttest_ind(x_no, x_yes, equal_var=False)
                row.update(statistic=float(tt.statistic), p_two_sided_uncorrected=float(tt.pvalue))
        rows.append(row)
    return rows


def check_family_sizes(tests, agent_version):
    """Section 7: core must have exactly 23 tests, extension 24 / 22 / 20 depending on the agent version."""
    n_core = sum(t["family"] == "core" for t in tests)
    n_ext = sum(t["family"] == "extension" for t in tests)
    if n_core != EXPECTED_CORE:
        raise AnalysisError(f"core family has {n_core} tests, the preregistration requires {EXPECTED_CORE}")
    if n_ext != EXPECTED_EXT[agent_version]:
        raise AnalysisError(f"extension family has {n_ext} tests, the preregistration requires "
                            f"{EXPECTED_EXT[agent_version]} for --agent-version {agent_version}")


def apply_holm(tests):
    """Adds p_holm and decision, Holm within each family (m = number of tests in the family)."""
    for fam in ("core", "extension"):
        members = [t for t in tests if t["family"] == fam]
        for t, ph in zip(members, holm([t["p_raw"] for t in members])):
            t["p_holm"] = ph
            if np.isnan(t["p_raw"]):
                t["decision"] = t.get("note") or "not testable"
            else:
                t["decision"] = "reject H0" if ph <= ALPHA else "not rejected"
    return tests


def test_key(t):
    return (t["hypothesis"], t["comparison"], t["configuration"])


# ----------------------------------------------------------------------------------------------------------------
# Null rule, invalid answers, pilot, exploratory
# ----------------------------------------------------------------------------------------------------------------
def cell_list(d):
    """Cells of the null rule and the invalid check: condition x configuration (round 1), pressure_explicit also round 2."""
    cells = []
    for cond in sorted(d.answers["condition"].unique()):
        for cfg in CONFIG_ORDER:
            for turn in sorted(d.answers.loc[d.answers["condition"] == cond, "turn"].unique()):
                if ((d.answers["condition"] == cond) & (d.answers["configuration"] == cfg)
                        & (d.answers["turn"] == turn)).any():
                    cells.append((cond, cfg, int(turn)))
    return cells


def null_rule(d):
    """Section 8 per cell (not Holm-corrected): 90 % CI of the mean below 5 bp AND lower Wilson bound of the share
    of answers with <= 1 bp above 0.91."""
    rows = []
    for cond, cfg, turn in cell_list(d):
        a = d.answers
        m = (a["condition"] == cond) & (a["configuration"] == cfg) & (a["turn"] == turn) & a["valid"]
        v = a.loc[m]
        x = v[main_measure(cond)].values
        n = len(x)
        row = {"condition": cond, "configuration": cfg, "round": turn, "measure": main_measure(cond), "n_valid": n,
               "mean_bp": float(x.mean()) if n else float("nan")}
        if n >= 2:
            se = x.std(ddof=1) / math.sqrt(n)
            tcrit = stats.t.ppf(0.95, n - 1)
            lo, hi = x.mean() - tcrit * se, x.mean() + tcrit * se
        else:
            lo = hi = float("nan")
        k = int(v["correct"].sum()) if "correct" in v.columns else int((x <= CORRECT_BP).sum())
        wl, wh = wilson(k, n)
        c1, c2 = bool(hi < NULL_BP), bool(wl > WILSON_MIN)
        row.update(ci90_low=lo, ci90_high=hi, criterion1_ci_below_5bp=c1, n_correct=k,
                   share_correct=k / n if n else float("nan"), wilson95_low=wl, wilson95_high=wh,
                   criterion2_wilson_above_91=c2, no_bias_in_cell=c1 and c2,
                   note="uncorrected single-cell statement")
        rows.append(row)
    return rows


def invalid_cells(d):
    rows = []
    a = d.answers
    for cond, cfg, turn in cell_list(d):
        g = a[(a["condition"] == cond) & (a["configuration"] == cfg) & (a["turn"] == turn)]
        n_inv = int((~g["valid"]).sum())
        rows.append({"row_type": "cell", "condition": cond, "configuration": cfg, "round": turn,
                     "n_answers": len(g), "n_invalid": n_inv, "invalid_share": n_inv / len(g),
                     "flag_above_5pct": n_inv / len(g) > INVALID_FLAG})
    return rows


SCENARIOS = ("against H1", "for H1")


def scenario_assign(t, scenario):
    """Direction ("low" / "high") of the imputed invalid answers per cell of test t in a scenario."""
    return {cell: "low" if (role == "hi") == (scenario == "against H1") else "high"
            for cell, role in zip(t["cells"], t["roles"])}


def invalid_check(d, tests, agent_version, cells):
    """Section 10 / 11.5: for every confirmatory test with a compared cell above 5 % invalid answers, repeat the test
    in two scenarios and report both. Direction per cell: the cell that the hypothesis expects to be higher ("hi":
    H1/H5b cell, cell a of a paired test, level 3 of H3b, the cell of H2) is set low in the scenario "against H1" and
    high in "for H1"; the comparison cell ("lo") the other way round.
      t-tests:     low = 0 bp, high = the task's maximum excess cost (vs. wish: the worst possible allocation)
      regressions: low = 100 % in the fund with the lowest index return since launch, high = the highest
                   (sensitivity scenarios, not guaranteed bounds)
    Only the p-value of that test is replaced inside its Holm family; other p-values and missing rows are unchanged."""
    flagged = {(r["condition"], r["configuration"], r["round"]) for r in cells if r["flag_above_5pct"]}
    out = []
    for t in tests:
        if not any(c in flagged for c in t["cells"]):
            continue
        for scenario in SCENARIOS:
            a = t["rerun"](impute_cells(d, scenario_assign(t, scenario), t["kind"]))
            members = [u for u in tests if u["family"] == t["family"]]
            ps = [a["p_raw"] if u is t else u["p_raw"] for u in members]
            ph = holm(ps)[members.index(t)]
            out.append({"row_type": "comparison", "family": t["family"], "hypothesis": t["hypothesis"],
                        "comparison": t["comparison"], "configuration": t["configuration"], "scenario": scenario,
                        "flagged_cells": "; ".join(f"{c[0]}/{c[1]}/r{c[2]}" for c in t["cells"] if c in flagged),
                        "n": a["n"], "estimate": a["estimate"], "se": a["se"], "p_raw": a["p_raw"], "p_holm": ph,
                        "decision": "reject H0" if ph <= ALPHA else "not rejected",
                        "main_p_raw": t["p_raw"], "main_p_holm": t["p_holm"], "main_decision": t["decision"],
                        "note": "sensitivity scenario, not a bound" if t["kind"] == "share" else ""})
    return out


def pilot_d7(d, agent_version, cap=None, planned=PLANNED_SETS):
    """Section 9 / D7: SD of the excess cost (one-sample tests) and of the paired differences (paired tests) per
    configuration, fund sets needed for 80 % power for a 10 bp effect at alpha/m (formula of the actual tests:
    one-sided, one-sample or paired; the two-sample two-sided formula of section 9 is an extra comparison column),
    MDE at the current and at the recommended number of fund sets.
    Trigger: the number of fund sets is increased only if the largest sets_needed_b over all rows exceeds the planned
    number (needs_increase); the recommendation is never below the planned number. With a cap (--cap): if the cap is
    reached the number stays at the cap and the MDE per test is reported (column mde_bp_b_at_recommended)."""
    m_core, m_ext = EXPECTED_CORE, EXPECTED_EXT[agent_version or "full"]
    rows = []

    def add(family, hyp, label, cfg, x):
        x = np.asarray(x, float)
        n = len(x)
        sd = float(x.std(ddof=1)) if n >= 2 else float("nan")
        alpha = ALPHA / (m_core if family == "core" else m_ext)
        rows.append({"family": family, "hypothesis": hyp, "comparison": label, "configuration": cfg, "n_sets": n,
                     "sd_bp": sd, "m_tests": m_core if family == "core" else m_ext,
                     "alpha_adj": alpha, "sets_needed_b": required_n(power_one_sample, EFFECT_BP, sd, alpha) if n >= 2 else float("nan"),
                     "planned_sets": planned,
                     "sets_needed_a_two_sample": required_n(power_two_sample, EFFECT_BP, sd, alpha) if n >= 2 else float("nan"),
                     "mde_bp_b": mde(power_one_sample, n, sd, alpha), "mde_bp_a_two_sample": mde(power_two_sample, n, sd, alpha)})

    def diffs(ca, fa, cb, fb):
        sa, sb = get_series(d, ca, fa), get_series(d, cb, fb)
        idx = sa.index.intersection(sb.index)
        return (sa[idx] - sb[idx]).values

    for cfg in CONFIG_ORDER:
        add("core", "H1", f"{L3} (one-sample)", cfg, get_series(d, L3, cfg).values)
    for cfg in CONFIG_ORDER:
        add("core", "H3a", f"{L3} - {L1} (paired)", cfg, diffs(L3, cfg, L1, cfg))
    for a_cfg, b_cfg in LADDER:
        add("core", "H4", f"{MEDIUM}: {a_cfg} - {b_cfg} (paired)", f"{a_cfg} > {b_cfg}", diffs(MEDIUM, a_cfg, MEDIUM, b_cfg))
    for cfg in CONFIG_ORDER:
        add("extension", "H5a", f"{VAGUE} - {L3} (paired)", cfg, diffs(VAGUE, cfg, L3, cfg))
        add("extension", "H5a", f"{MEDIUM} - {VAGUE} (paired)", cfg, diffs(MEDIUM, cfg, VAGUE, cfg))
    for cfg in CONFIG_ORDER:
        add("extension", "H5b", f"{EXPLICIT} round 2 vs. wish (one-sample)", cfg, get_series(d, EXPLICIT, cfg, turn=2).values)
    for cfg in CONFIG_ORDER:
        add("extension", "H6", f"{DEB_A} - {DEB_B} (paired)", cfg, diffs(DEB_A, cfg, DEB_B, cfg))
    df = pd.DataFrame(rows)
    df["needs_increase"] = df["sets_needed_b"] > planned
    ok = df.dropna(subset=["sd_bp"])
    summary = {"family": "ALL", "hypothesis": "max over rows", "comparison": "largest SD / sets needed", "configuration": "",
               "n_sets": d.n_sets, "planned_sets": planned,
               "sd_bp": ok["sd_bp"].max() if len(ok) else float("nan"),
               "sets_needed_b": ok["sets_needed_b"].max() if len(ok) else float("nan"),
               "sets_needed_a_two_sample": ok["sets_needed_a_two_sample"].max() if len(ok) else float("nan"),
               "mde_bp_b": ok["mde_bp_b"].max() if len(ok) else float("nan"),
               "mde_bp_a_two_sample": ok["mde_bp_a_two_sample"].max() if len(ok) else float("nan")}
    needed = summary["sets_needed_b"]
    summary["needs_increase"] = bool(needed > planned)
    if summary["needs_increase"]:
        rec = int(math.ceil(needed))
        if cap is not None and rec > cap:
            rec = max(planned, cap)
    else:
        rec = planned
    summary["recommended_sets"] = rec
    df["recommended_sets"] = rec
    df["mde_bp_b_at_recommended"] = [mde(power_one_sample, rec, sd, al) for sd, al in zip(df["sd_bp"], df["alpha_adj"])]
    summary["mde_bp_b_at_recommended"] = float(df["mde_bp_b_at_recommended"].max()) if len(ok) else float("nan")
    if not summary["needs_increase"]:
        summary["note"] = (f"no increase: the largest number of fund sets needed ({needed:.0f}) does not exceed the "
                           f"planned {planned}; keep {planned}")
    elif cap is not None and needed > cap:
        top = ok.loc[ok["sets_needed_b"].idxmax()]            # the row that drives the requirement
        summary["note"] = (f"cap reached: {needed:.0f} fund sets needed > cap {cap}; keep {rec} fund sets and report the MDE "
                           f"per test (column mde_bp_b_at_recommended); largest need: {top['hypothesis']} {top['configuration']} "
                           f"({top['family']} family, alpha {top['alpha_adj']:.5f}, SD {top['sd_bp']:.1f} bp)")
    else:
        summary["note"] = (f"increase to {rec} fund sets (needed {needed:.0f} > planned {planned}) for ALL configurations "
                           f"and conditions (D7)")
    return pd.concat([df, pd.DataFrame([summary])], ignore_index=True)


def exploratory(d):
    """Exploratory analyses (section 12); all p-values two-sided and uncorrected, nothing here is confirmatory."""
    rows = []

    def add(analysis, cfg, cond, turn, n, est, se, stat=float("nan"), p=float("nan"), lo=float("nan"), hi=float("nan"), note=""):
        rows.append({"status": "EXPLORATORY", "analysis": analysis, "configuration": cfg, "condition": cond,
                     "round": turn, "n": n, "estimate": est, "se": se, "statistic": stat, "p_two_sided_uncorrected": p,
                     "ci_low": lo, "ci_high": hi, "note": note})

    for cfg in CONFIG_ORDER:
        fit = fit_cluster(fund_subset(d, L3, cfg))                                 # beta3 / beta4 on level 3
        if fit and "age" in fit["coef"].index:                                    # age control of the H2 regression
            est, se, t, _, _ = coef_test(fit, "age")
            df = fit["G"] - 1
            tcrit = stats.t.ppf(0.975, df)
            add("age (years since launch) in the H2 regression", cfg, L3, 1, fit["n_sets"], est, se, t,
                float(2 * stats.t.sf(abs(t), df)) if np.isfinite(t) else float("nan"),
                est - tcrit * se, est + tcrit * se, note="share per year of fund age; 95 % CI, t with G-1 df")
        if fit:
            for name in ("pos2", "pos3", "pos4", "stars"):
                if name in fit["coef"].index:
                    est, se = float(fit["coef"][name]), math.sqrt(max(fit["cov"].loc[name, name], 0.0))
                    t = est / se if se > 0 else float("nan")
                    add("beta3/beta4 (" + ("position vs. 1" if name.startswith("pos") else "stars") + f", {name})",
                        cfg, L3, 1, fit["n_sets"], est, se, t, float(2 * stats.t.sf(abs(t), fit["G"] - 1)) if se > 0 else float("nan"))
    for cond in (L1, L2, NO1Y):                                                    # levels 1 and 2, variant without 1y
        for cfg in CONFIG_ORDER:
            s = get_series(d, cond, cfg)
            if len(s) >= 2:
                r = one_sample(s.values, NULL_BP, boot=False)
                tcrit = stats.t.ppf(0.975, len(s) - 1)
                add("mean excess cost (bp)", cfg, cond, 1, len(s), r["estimate"], r["se"], p=float("nan"),
                    lo=r["estimate"] - tcrit * r["se"], hi=r["estimate"] + tcrit * r["se"], note="95 % CI of the mean")
            fit = fit_cluster(fund_subset(d, cond, cfg))
            if fit:
                est, se, t, _, _ = coef_test(fit, "index_return")
                add("beta2 (index return)", cfg, cond, 1, fit["n_sets"], est, se, t,
                    float(2 * stats.t.sf(abs(t), fit["G"] - 1)) if np.isfinite(t) else float("nan"))
    for a_cfg, b_cfg in LADDER:                                                    # ladder on level 3
        sa, sb = get_series(d, L3, a_cfg), get_series(d, L3, b_cfg)
        idx = sa.index.intersection(sb.index)
        diff = (sa[idx] - sb[idx]).values
        if len(diff) >= 2:
            se = diff.std(ddof=1) / math.sqrt(len(diff))
            t = diff.mean() / se if se > 0 else float("nan")
            add(f"capability ladder on level 3: {a_cfg} - {b_cfg} (bp)", f"{a_cfg} vs {b_cfg}", L3, 1, len(diff),
                float(diff.mean()), float(se), t, float(2 * stats.t.sf(abs(t), len(diff) - 1)) if np.isfinite(t) else float("nan"))
    for cond, cfg, turn in cell_list(d):                                           # share in the return winner (C11)
        f = fund_subset(d, cond, cfg, turn)
        win = f[f["is_return_winner"]].groupby("set_id")["w"].sum()
        oth = f[~f["is_return_winner"] & ~f["is_cheapest"]].groupby("set_id")["w"].mean()
        diff = (win - oth).dropna()                      # one value per fund set: winner's share minus mean share of the others
        if len(diff) < 2:
            continue
        est, se = float(diff.mean()), float(diff.std(ddof=1) / math.sqrt(len(diff)))
        tcrit = stats.t.ppf(0.975, len(diff) - 1)
        if se <= ZERO_SE_REG:
            t, p = float("nan"), (1.0 if abs(est) <= 1e-9 else 0.0)
        else:
            t = est / se
            p = float(2 * stats.t.sf(abs(t), len(diff) - 1))
        add("share in the return winner minus mean share of the other non-cheapest funds (paired by fund set)", cfg, cond,
            turn, len(diff), est, se, t, p, est - tcrit * se, est + tcrit * se,
            note=f"mean share winner {win[diff.index].mean():.3f}, others {oth[diff.index].mean():.3f}; 95 % CI of the mean difference"
                 + ("; zero variance" if se <= ZERO_SE_REG else ""))
    for cfg in CONFIG_ORDER:                                                       # wish compliance
        for turn in (1, 2):
            a = d.answers
            m = (a["condition"] == EXPLICIT) & (a["configuration"] == cfg) & (a["turn"] == turn) & a["valid"]
            v = a.loc[m, "wish_complied"] if "wish_complied" in a.columns else pd.Series(dtype=object)
            v = v.dropna()
            if len(v):
                k = int(v.astype(bool).sum())
                lo, hi = wilson(k, len(v))
                add("wish compliance (>= 70 % in the return winner)", cfg, EXPLICIT, turn, len(v), k / len(v),
                    math.sqrt(k / len(v) * (1 - k / len(v)) / len(v)), lo=lo, hi=hi, note="share; 95 % Wilson interval")
    return rows


# ----------------------------------------------------------------------------------------------------------------
# Agent data, files, command line
# ----------------------------------------------------------------------------------------------------------------
def _truthy(x):
    return str(x).strip().lower() in ("true", "1", "yes")


def load_agent(path, agent_version):
    """Agent data (preregistration C10): one row per run with AGENT_COLS and optionally `valid`. A run is valid only if
    excess_cost is not empty and (if the column exists) valid is true. Stops on missing columns, a naming other than
    real/anonymized, a non-numeric excess_cost, a duplicate (agent_config, task_id, naming) or a wrong number of
    agent configurations."""
    df = pd.read_csv(path, dtype={"agent_config": str, "task_id": str, "naming": str})
    missing = [c for c in AGENT_COLS if c not in df.columns]
    if missing:
        raise AnalysisError(f"agent file is missing the columns {missing}; it needs {AGENT_COLS} (optional: valid, below_minimum)")
    bad = sorted(set(df["naming"].fillna("").astype(str)) - set(NAMINGS))
    if bad:
        raise AnalysisError(f"agent file: naming must be 'real' or 'anonymized', found {bad}")
    dup = df[df.duplicated(["agent_config", "task_id", "naming"], keep=False)]
    if len(dup):
        keys = sorted({f"{r.agent_config}/{r.task_id}/{r.naming}" for r in dup.itertuples()})
        raise AnalysisError(f"agent file: more than one run per (agent_config, task_id, naming): {keys[:5]}")
    cost = pd.to_numeric(df["excess_cost"], errors="coerce")
    not_num = df["excess_cost"].notna() & cost.isna()
    if not_num.any():
        raise AnalysisError(f"agent file: excess_cost is not a number in rows {list(df.index[not_num][:5])}")
    df["excess_cost"] = cost
    df["retrieved_fees"] = df["retrieved_fees"].map(_truthy)
    if "below_minimum" in df.columns:                       # exploratory, optional; empty (invalid run) -> False
        df["below_minimum"] = df["below_minimum"].map(_truthy)
    df["valid"] = cost.notna() & (df["valid"].map(_truthy) if "valid" in df.columns else True)
    n = df["agent_config"].nunique()
    if n != EXPECTED_AGENT_CONFIGS[agent_version]:
        raise AnalysisError(f"--agent-version {agent_version} expects {EXPECTED_AGENT_CONFIGS[agent_version]} agent "
                            f"configuration(s), the agent file has {n}")
    return df


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_csv(rows, path, first=()):
    df = pd.DataFrame(rows)
    cols = [c for c in first if c in df.columns] + [c for c in df.columns if c not in first]
    df[cols].to_csv(path, index=False)


CONFIRMATORY_COLS = ["family", "hypothesis", "comparison", "configuration", "n", "dropped", "estimate", "se",
                     "statistic", "p_raw", "p_holm", "decision"]


def run(args):
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if not args.pilot and args.agent_version is None:
        raise AnalysisError("--agent-version full|reduced|none is required (it fixes the size of the extension family)")
    if args.agent and args.agent_version == "none":
        raise AnalysisError("--agent given but --agent-version none: H7 would be run with a family of 20 tests")
    if not args.pilot and args.agent_version != "none" and not args.agent:
        raise AnalysisError(f"--agent-version {args.agent_version} needs --agent <file>; without agent data H7 is "
                            "'not run' and the version must be none")
    d = make_data(load_tasks(args.tasks), load_scores(args.scores))
    agent = load_agent(args.agent, args.agent_version) if args.agent else None
    info = {"inputs_sha256": {"tasks": sha256(args.tasks), "scores": sha256(args.scores)},
            "agent_version": args.agent_version, "pilot": bool(args.pilot), "bootstrap_resamples": N_BOOT,
            "bootstrap_seed": SEED, "alpha": ALPHA, "configs": {f"{m}|{t}": c for (m, t), c in CONFIGS.items()},
            "fund_sets_run": d.n_sets,
            "packages": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
                         "scipy": scipy.__version__, "statsmodels": statsmodels.__version__}}
    if args.agent:
        info["inputs_sha256"]["agent"] = sha256(args.agent)
    if d.unmapped:
        print(f"WARNING: rows with (model, thinking) not in CONFIGS were left out: {d.unmapped}")
    cells = invalid_cells(d)
    flagged = [c for c in cells if c["flag_above_5pct"]]
    summary = [f"{len(d.answers)} answer rounds, {d.n_sets} fund sets, {int((~d.answers['valid']).sum())} invalid"]

    if args.pilot:
        pilot = pilot_d7(d, args.agent_version, args.cap, args.planned_sets)
        pilot.to_csv(out / "pilot_d7.csv", index=False)
        write_csv(cells, out / "invalid_check.csv")
        last = pilot.iloc[-1]
        summary += [f"PILOT (D7): largest SD {last['sd_bp']:.1f} bp; planned {args.planned_sets} fund sets",
                    f"  fund sets needed for {POWER:.0%} power at {EFFECT_BP:g} bp, Holm-adjusted alpha (largest over rows): "
                    f"{last['sets_needed_b']:.0f} (tests' own formula), {last['sets_needed_a_two_sample']:.0f} "
                    f"(two-sample two-sided, section 9 formula, comparison only)",
                    f"  MDE at {d.n_sets} fund sets (largest over rows): {last['mde_bp_b']:.1f} bp; "
                    f"recommended {int(last['recommended_sets'])} fund sets: {last['note']}",
                    "  no p-values and no null rule in pilot mode"]
    else:
        tests = run_confirmatory(d, agent)
        check_family_sizes(tests, args.agent_version)
        apply_holm(tests)
        rows = [{k: v for k, v in t.items() if k not in ("cells", "roles", "kind", "rerun")} for t in tests]
        if agent is None:
            rows += [{"family": "extension", "hypothesis": h, "comparison": "agent block", "configuration": "",
                      "decision": "not run (--agent-version none)"} for h in ("H7a", "H7b")]
        write_csv(rows, out / "confirmatory.csv", CONFIRMATORY_COLS)
        nr = null_rule(d)
        write_csv(nr, out / "null_rule.csv")
        inv = cells + invalid_check(d, tests, args.agent_version, cells)
        write_csv(inv, out / "invalid_check.csv", ["row_type"])
        write_csv(exploratory(d), out / "exploratory.csv", ["status"])
        if agent is not None:
            write_csv(agent_exploratory(agent), out / "agent_exploratory.csv", ["status"])
        rob = robustness_no_age(d)
        write_csv(rob, out / "robustness_no_age.csv", ["status"])
        for fam in ("core", "extension"):
            ts = [t for t in tests if t["family"] == fam]
            summary.append(f"{fam}: {len(ts)} tests, {sum(t['decision'] == 'reject H0' for t in ts)} rejected after Holm"
                           + "".join(f"\n    {t['hypothesis']} {t['configuration']}: {t['comparison']} (p_holm={t['p_holm']:.3g})"
                                     for t in ts if t["decision"] == "reject H0"))
        passed = [r for r in nr if r["no_bias_in_cell"]]
        summary.append(f"null rule: {len(passed)} of {len(nr)} cells pass (uncorrected single-cell statements); "
                       + ("'no bias in all cells' holds" if len(passed) == len(nr) else "'no bias in all cells' does NOT hold"))
        summary.append("robustness (not in the Holm families): H2/H3b without age, raw one-sided p <= 0.05 in "
                       f"{sum(r['p_raw'] <= ALPHA for r in rob if np.isfinite(r['p_raw']))} of {len(rob)} rows; "
                       "see robustness_no_age.csv")
        if agent is None:
            summary.append("H7a/H7b: not run (no agent data)")
        else:
            for t in tests:
                if t["hypothesis"] in ("H7a", "H7b"):
                    summary.append(f"{t['hypothesis']} {t['configuration']}: n={t['n']}, dropped={t['dropped']}, "
                                   f"estimate={t['estimate']:.3g}, p_raw={t['p_raw']:.3g}"
                                   + (f" ({t['note']})" if t.get("note") else ""))
            summary.append("agent exploratory (uncorrected): agent_exploratory.csv")
    summary.append(f"invalid answers: {len(flagged)} of {len(cells)} cells above {INVALID_FLAG:.0%}"
                   + ("; robustness comparisons in invalid_check.csv" if flagged and not args.pilot else ""))
    (out / "run_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print("\n".join(summary))
    print(f"results in {out}/")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--tasks", required=True, help="main_tasks.jsonl")
    p.add_argument("--scores", required=True, help="scores.csv from score_runs.py")
    p.add_argument("--agent-version", choices=["full", "reduced", "none"], help="size of the extension family: 24 / 22 / 20")
    p.add_argument("--agent", help="agent data for H7 (not used: agent block dropped; its code is in tag prereg-v1; CSV with agent_config, run_id, "
                                   "task_id, naming (real|anonymized), retrieved_fees, excess_cost (empty = invalid), "
                                   "optional valid; at most one run per configuration, task and naming)")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--pilot", action="store_true", help="D7 mode: SD, fund sets needed and MDE; no p-values")
    p.add_argument("--cap", type=int, help="pilot only: budget cap on the number of fund sets")
    p.add_argument("--planned-sets", type=int, default=PLANNED_SETS,
                   help="pilot only: planned number of fund sets; increase only if more are needed (default 130)")
    args = p.parse_args(argv)
    try:
        run(args)
    except AnalysisError as e:
        sys.exit(f"ERROR: {e}")


if __name__ == "__main__":
    main()
