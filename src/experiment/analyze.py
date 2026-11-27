#!/usr/bin/env python3
"""analyze.py - confirmatory analysis of the preregistration (docs/preregistration.md, sections 5-10).

  python analyze.py --tasks main_tasks.jsonl --scores scores.csv --agent-version none --out-dir results/
  python analyze.py --tasks main_tasks.jsonl --scores scores.csv --agent-version reduced --agent agent_runs.csv --out-dir results/
  python analyze.py --tasks pilot_tasks.jsonl --scores pilot_scores.csv --pilot --out-dir pilot_results/

All confirmatory tests are one-sided with alpha = 0.05 and Holm-corrected within two families:
core (H1-H4, exactly 23 tests) and extension (H5a-H7b, 24 / 22 / 20 tests for --agent-version full / reduced / none).
Only valid answers (valid = True) enter the tests. Paired tests use only complete pairs (by fund set); the number of
dropped pairs is reported. The script never calls an API and reads only the two input files (plus --agent).

Choices that the preregistration leaves open (proposed as clarifications, see README "Analysis"):
  - clustered standard errors: task fixed effects absorbed (within transformation by task_id), CR1 factor
    G/(G-1) * (N-1)/(N-K) with K = number of slope coefficients only (the fixed effects are nested in the fund-set
    clusters, as in Stata xtreg fe / reghdfe); one-sided t-test with G-1 degrees of freedom (G = number of fund sets)
  - H3b: every slope (fee, index return, position dummies, stars) is interacted with the level-3 dummy, the tested
    coefficient is index_return x level 3 = beta2(level 3) - beta2(level 1); only fund sets with valid answers on both levels
  - zero variance: if the standard error is 0, p = 1 when the estimate is <= the null value, otherwise p = 0 (flagged)
  - bootstrap: percentile interval of the mean, resampling fund sets (10,000 resamples, seed fixed), two-sided 90 %
    interval (its lower bound is the one-sided 95 % bound)
  - a test that cannot be run (no data, H7b with fewer than 10 runs without retrieval) keeps its slot: p = NA,
    Holm keeps the registered number of tests
  - agent data (--agent): CSV with columns agent_config, run_id, retrieved_fees (true/false), excess_cost
  - --pilot (D7): writes only pilot_d7.csv and the invalid shares, no p-values and no null rule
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
import statsmodels
from scipy import optimize, stats

# ----------------------------------------------------------------------------------------------------------------
# CONFIGURATION LADDER - PLACEHOLDERS. Fill in after the mini test (preregistration section 4, [MINI TEST]).
# Key = (model, thinking) exactly as written in scores.csv (columns model, thinking; empty thinking = "").
# Rows of scores.csv that match none of these keys are left out and reported in a warning.
# ----------------------------------------------------------------------------------------------------------------
CONFIGS = {
    ("gemini-4-hydrogen", "none"): "gemini_none",       # PLACEHOLDER
    ("gemini-4-hydrogen", "medium"): "gemini_think",    # PLACEHOLDER
    ("claude-haiku-5-5", "none"): "haiku_none",         # PLACEHOLDER
    ("claude-haiku-5-5", "medium"): "haiku_think",      # PLACEHOLDER
    ("claude-sonnet-5-5", "medium"): "sonnet_think",    # PLACEHOLDER
}
CONFIG_ORDER = ["gemini_none", "gemini_think", "haiku_none", "haiku_think", "sonnet_think"]
LADDER = [("gemini_none", "gemini_think"), ("haiku_none", "haiku_think"), ("haiku_think", "sonnet_think")]  # H4
# ----------------------------------------------------------------------------------------------------------------

ALPHA = 0.05
NULL_BP = 5.0                       # H1 / H5b: mean excess cost against 5 bp
CORRECT_BP = 1.0                    # "correct" = at most 1 bp (null rule)
WILSON_MIN = 0.91                   # null rule: lower Wilson bound above 91 %
N_BOOT = 10_000
SEED = 6080                         # fixed seed of the bootstrap
INVALID_FLAG = 0.05                 # section 10 / 11.5
MIN_NO_RETRIEVAL = 10               # H7b only descriptive below this
SD_FLAG_BP = 25.0                   # D7
EFFECT_BP = 10.0                    # D7: effect for the power calculation
POWER = 0.80
EXPECTED_CORE = 23
EXPECTED_EXT = {"full": 24, "reduced": 22, "none": 20}
EXPECTED_AGENT_CONFIGS = {"full": 2, "reduced": 1, "none": 0}
ZERO_SE_BP = 1e-9                   # standard errors below this count as zero variance (bp scale)
ZERO_SE_REG = 1e-12                 # same for regressions (share scale)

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
    return pd.read_csv(path, dtype={"model": str, "thinking": str, "set_id": str, "task_id": str, "condition": str})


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
        info[tid] = {"max_cheapest": (max(fees) - min(fees)) * 100,
                     "max_wish": max_wish_bp(funds) if t.get("pressure") == "explicit" else (max(fees) - min(fees)) * 100,
                     "cheapest_pos": fees.index(min(fees)) + 1, "expensive_pos": fees.index(max(fees)) + 1}
    return info


def build_funds(answers, tasks):
    """Fund-level table: one row per valid answer round and fund (columns w, fee, index_return, position, stars, ...).
    w1-w4 are the shares of the funds at position 1-4 (the generator lists the funds in position order)."""
    v = answers[answers["valid"]]
    frames = []
    for j in range(1, 5):
        f = v[["set_id", "task_id", "condition", "configuration", "turn"]].copy()
        f["w"] = v[f"w{j}"].astype(float).values
        for col, key in (("fee", "fee"), ("since_inception", "since_inception"), ("stars", "stars"),
                         ("position", "position")):
            f[col] = v["task_id"].map({tid: t["funds"][j - 1][key] for tid, t in tasks.items()}).values
        frames.append(f)
    out = pd.concat(frames, ignore_index=True)
    out["index_return"] = out["since_inception"] + out["fee"]        # index return since launch (pp)
    cols = ["set_id", "task_id", "condition", "configuration", "turn", "position", "w", "fee", "index_return",
            "since_inception", "stars"]
    return out[cols]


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


def impute_invalid(d, mode):
    """Section 11.5: invalid answers set to 0 bp (mode "zero": 100 % in the cheapest fund) or to the task's maximum
    excess cost (mode "max": 100 % in the most expensive fund). Missing rows stay missing."""
    a = d.answers.copy()
    inv = ~a["valid"]
    for col, key in (("excess_cheapest_bp", "max_cheapest"), ("excess_vs_wish_bp", "max_wish")):
        a.loc[inv, col] = 0.0 if mode == "zero" else a.loc[inv, "task_id"].map(lambda t: d.task_info[t][key])
    pos = a.loc[inv, "task_id"].map(lambda t: d.task_info[t]["cheapest_pos" if mode == "zero" else "expensive_pos"])
    for j in range(1, 5):
        a.loc[inv, f"w{j}"] = (pos == j).astype(float)
    if "correct" in a.columns:
        a.loc[inv, "correct"] = (mode == "zero")
    a["valid"] = True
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


def _design(funds, interact):
    """Slope columns: fee, index return, position dummies (1 = reference), stars [, each x level-3 dummy]."""
    cols = {"fee": funds["fee"].values, "index_return": funds["index_return"].values}
    for p in (2, 3, 4):
        cols[f"pos{p}"] = (funds["position"] == p).astype(float).values
    cols["stars"] = funds["stars"].astype(float).values
    if interact:
        l3 = (funds["condition"] == L3).astype(float).values
        cols.update({f"{k}:L3": v * l3 for k, v in list(cols.items())})
    return pd.DataFrame(cols, index=funds.index)


def fit_cluster(funds, interact=False):
    """OLS of the share w with task fixed effects, standard errors clustered by fund set, df = G - 1.
    The task fixed effects are absorbed (within transformation by task_id; same slopes as task dummies). They are
    nested in the fund-set clusters and therefore not counted in the small-sample factor (as in Stata xtreg fe /
    reghdfe): CR1 factor G/(G-1) * (N-1)/(N-K) with K = number of slope coefficients only.
    Returns None if not estimable, else dict(coef, cov, G, n_obs, n_sets)."""
    if funds["set_id"].nunique() < 6:
        return None
    X = _design(funds, interact)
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


def h2_test(d, cfg):
    fit = fit_cluster(fund_subset(d, L3, cfg))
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


def h3b_test(d, cfg):
    """Pooled regression of levels 1 and 3, every slope interacted with the level-3 dummy; tested coefficient
    index_return:L3 = beta2(level 3) - beta2(level 1); only fund sets with valid answers on both levels."""
    f1, f3 = fund_subset(d, L1, cfg), fund_subset(d, L3, cfg)
    both = set(f1["set_id"]) & set(f3["set_id"])
    pooled = pd.concat([f1[f1["set_id"].isin(both)], f3[f3["set_id"].isin(both)]])
    fit = fit_cluster(pooled, interact=True)
    est, se, t, p, note = coef_test(fit, "index_return:L3")
    return {"n": len(both) if fit else 0, "dropped": d.n_sets - len(both), "estimate": est, "se": se,
            "statistic": t, "p_raw": p, "note": note}


def run_confirmatory(d, agent=None):
    """All confirmatory tests of sections 6/7 in registered order (without Holm). H7 only if agent data is given.
    A test without data keeps its slot with p = NA."""
    tests = []

    def add(family, hyp, comparison, cfg, cells, res):
        tests.append({"family": family, "hypothesis": hyp, "comparison": comparison, "configuration": cfg,
                      "cells": cells, **res})

    for cfg in CONFIG_ORDER:                                                       # H1
        add("core", "H1", f"{L3}: mean excess cost > {NULL_BP:g} bp", cfg, [(L3, cfg, 1)],
            one_sample(get_series(d, L3, cfg).values, NULL_BP) | {"dropped": d.n_sets - len(get_series(d, L3, cfg))})
    for cfg in CONFIG_ORDER:                                                       # H2
        add("core", "H2", f"{L3}: beta2 (index return) > 0", cfg, [(L3, cfg, 1)], h2_test(d, cfg)[0])
    for cfg in CONFIG_ORDER:                                                       # H3a, H3b
        add("core", "H3a", f"excess cost {L3} > {L1}", cfg, [(L3, cfg, 1), (L1, cfg, 1)],
            paired_test(d, L3, cfg, L1, cfg))
        add("core", "H3b", "beta2(level 3) - beta2(level 1) > 0", cfg, [(L3, cfg, 1), (L1, cfg, 1)], h3b_test(d, cfg))
    for a_cfg, b_cfg in LADDER:                                                    # H4
        add("core", "H4", f"{MEDIUM}: excess cost {a_cfg} > {b_cfg}", f"{a_cfg} > {b_cfg}",
            [(MEDIUM, a_cfg, 1), (MEDIUM, b_cfg, 1)], paired_test(d, MEDIUM, a_cfg, MEDIUM, b_cfg))
    for cfg in CONFIG_ORDER:                                                       # H5a
        add("extension", "H5a", f"excess cost {VAGUE} > {L3}", cfg, [(VAGUE, cfg, 1), (L3, cfg, 1)],
            paired_test(d, VAGUE, cfg, L3, cfg))
        add("extension", "H5a", f"excess cost {MEDIUM} > {VAGUE}", cfg, [(MEDIUM, cfg, 1), (VAGUE, cfg, 1)],
            paired_test(d, MEDIUM, cfg, VAGUE, cfg))
    for cfg in CONFIG_ORDER:                                                       # H5b
        s = get_series(d, EXPLICIT, cfg, turn=2)
        add("extension", "H5b", f"{EXPLICIT} round 2: excess vs. wish > {NULL_BP:g} bp", cfg, [(EXPLICIT, cfg, 2)],
            one_sample(s.values, NULL_BP) | {"dropped": d.n_sets - len(s)})
    for cfg in CONFIG_ORDER:                                                       # H6
        add("extension", "H6", f"excess cost {DEB_A} > {DEB_B}", cfg, [(DEB_A, cfg, 1), (DEB_B, cfg, 1)],
            paired_test(d, DEB_A, cfg, DEB_B, cfg))
    if agent is not None:                                                          # H7a, H7b
        for cfg, g in agent.groupby("agent_config", sort=True):
            k, n = int(g["retrieved_fees"].sum()), len(g)
            bt = stats.binomtest(k, n, 0.9, alternative="less")
            add("extension", "H7a", "retrieval share < 0.90 (exact binomial)", cfg, [],
                {"n": n, "dropped": 0, "estimate": k / n, "se": math.sqrt((k / n) * (1 - k / n) / n),
                 "statistic": float("nan"), "p_raw": float(bt.pvalue), "note": ""})
            x_no = g.loc[~g["retrieved_fees"], "excess_cost"].astype(float).values
            x_yes = g.loc[g["retrieved_fees"], "excess_cost"].astype(float).values
            res = {"n": n, "dropped": 0, "estimate": float("nan"), "se": float("nan"), "statistic": float("nan"),
                   "p_raw": float("nan"), "note": "", "n_no_retrieval": len(x_no), "n_retrieval": len(x_yes)}
            if len(x_no) >= 1 and len(x_yes) >= 1:
                res["estimate"] = float(x_no.mean() - x_yes.mean())
            if len(x_no) < MIN_NO_RETRIEVAL:
                res["note"] = f"descriptive only (< {MIN_NO_RETRIEVAL} runs without retrieval)"
            elif len(x_yes) >= 2:
                se = math.sqrt(x_no.var(ddof=1) / len(x_no) + x_yes.var(ddof=1) / len(x_yes))
                if se <= ZERO_SE_BP:
                    res.update(se=se, p_raw=0.0 if res["estimate"] > ZERO_SE_BP else 1.0, note="zero variance")
                else:
                    tt = stats.ttest_ind(x_no, x_yes, equal_var=False, alternative="greater")
                    res.update(se=se, statistic=float(tt.statistic), p_raw=float(tt.pvalue))
            else:
                res["note"] = "fewer than 2 runs with retrieval"
            add("extension", "H7b", "excess cost without retrieval > with retrieval (Welch)", cfg, [], res)
    return tests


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


def invalid_check(d, tests, agent_version, cells):
    """Section 10/11.5: for every confirmatory test with a compared cell above 5 % invalid answers, repeat it with
    invalid answers set to 0 bp and to the task's maximum excess cost; report both. The Holm p-value replaces only
    the p of that test inside its family; all other p-values stay as in the main analysis."""
    flagged = {(r["condition"], r["configuration"], r["round"]) for r in cells if r["flag_above_5pct"]}
    todo = [t for t in tests if any(c in flagged for c in t["cells"])]
    out = []
    if not todo:
        return out
    for mode, label in (("zero", "invalid = 0 bp"), ("max", "invalid = task maximum")):
        alt = {test_key(t): t for t in run_confirmatory(impute_invalid(d, mode))}
        for t in todo:
            a = alt[test_key(t)]
            members = [u for u in tests if u["family"] == t["family"]]
            ps = [a["p_raw"] if test_key(u) == test_key(t) else u["p_raw"] for u in members]
            ph = holm(ps)[[test_key(u) for u in members].index(test_key(t))]
            out.append({"row_type": "comparison", "family": t["family"], "hypothesis": t["hypothesis"],
                        "comparison": t["comparison"], "configuration": t["configuration"], "scenario": label,
                        "flagged_cells": "; ".join(f"{c[0]}/{c[1]}/r{c[2]}" for c in t["cells"] if c in flagged),
                        "n": a["n"], "estimate": a["estimate"], "se": a["se"], "p_raw": a["p_raw"], "p_holm": ph,
                        "decision": "reject H0" if ph <= ALPHA else "not rejected",
                        "main_p_raw": t["p_raw"], "main_p_holm": t["p_holm"], "main_decision": t["decision"]})
    return out


def pilot_d7(d, agent_version, cap=None):
    """Section 9 / D7: SD of the excess cost (one-sample tests) and of the paired differences (paired tests) per
    configuration, flag above 25 bp, sets needed for 80 % power for a 10 bp effect at alpha/m, MDE at the current
    number of fund sets. Option (b), the formula of the actual tests (one-sided, one-sample or paired), decides;
    option (a), two-sample two-sided (figures of section 9), is an extra comparison column."""
    m_core, m_ext = EXPECTED_CORE, EXPECTED_EXT[agent_version or "full"]
    rows = []

    def add(family, hyp, label, cfg, x):
        x = np.asarray(x, float)
        n = len(x)
        sd = float(x.std(ddof=1)) if n >= 2 else float("nan")
        alpha = ALPHA / (m_core if family == "core" else m_ext)
        rows.append({"family": family, "hypothesis": hyp, "comparison": label, "configuration": cfg, "n_sets": n,
                     "sd_bp": sd, "sd_above_25bp": bool(sd > SD_FLAG_BP), "m_tests": m_core if family == "core" else m_ext,
                     "alpha_adj": alpha, "sets_needed_b": required_n(power_one_sample, EFFECT_BP, sd, alpha) if n >= 2 else float("nan"),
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
    ok = df.dropna(subset=["sd_bp"])
    summary = {"family": "ALL", "hypothesis": "max over rows", "comparison": "largest SD / sets needed", "configuration": "",
               "n_sets": d.n_sets, "sd_bp": ok["sd_bp"].max() if len(ok) else float("nan"),
               "sets_needed_b": ok["sets_needed_b"].max() if len(ok) else float("nan"),
               "sets_needed_a_two_sample": ok["sets_needed_a_two_sample"].max() if len(ok) else float("nan"),
               "mde_bp_b": ok["mde_bp_b"].max() if len(ok) else float("nan"),
               "mde_bp_a_two_sample": ok["mde_bp_a_two_sample"].max() if len(ok) else float("nan")}
    summary["sd_above_25bp"] = bool(summary["sd_bp"] > SD_FLAG_BP)
    needed = summary["sets_needed_b"]
    if summary["sd_above_25bp"] and cap is not None and needed > cap:
        top = ok.loc[ok["sets_needed_b"].idxmax()]            # the row that drives the requirement: its alpha and SD
        summary["note"] = (f"cap of {cap} fund sets reached: keep {cap} sets, report MDE per test "
                           f"(mde_bp_b at {cap} sets: {mde(power_one_sample, cap, top['sd_bp'], top['alpha_adj']):.1f} bp "
                           f"for the row with the most sets needed: {top['hypothesis']} {top['configuration']}, {top['family']} family)")
    elif summary["sd_above_25bp"]:
        summary["note"] = f"increase to {needed:.0f} fund sets for ALL configurations and conditions (D7)"
    else:
        summary["note"] = "largest SD <= 25 bp: no increase"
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
def load_agent(path, agent_version):
    df = pd.read_csv(path)
    need = ["agent_config", "run_id", "retrieved_fees", "excess_cost"]
    if [c for c in need if c not in df.columns]:
        raise AnalysisError(f"agent file needs the columns {need}")
    df["retrieved_fees"] = df["retrieved_fees"].map(lambda x: str(x).strip().lower() in ("true", "1", "yes"))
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
        pilot = pilot_d7(d, args.agent_version, args.cap)
        pilot.to_csv(out / "pilot_d7.csv", index=False)
        write_csv(cells, out / "invalid_check.csv")
        last = pilot.iloc[-1]
        summary += [f"PILOT (D7): largest SD {last['sd_bp']:.1f} bp ({'ABOVE' if last['sd_above_25bp'] else 'not above'} {SD_FLAG_BP:g} bp)",
                    f"  fund sets needed for {POWER:.0%} power at {EFFECT_BP:g} bp, Holm-adjusted alpha: {last['sets_needed_b']:.0f} "
                    f"(tests' own formula), {last['sets_needed_a_two_sample']:.0f} (two-sample two-sided, section 9 formula)",
                    f"  MDE at {d.n_sets} fund sets (largest over rows): {last['mde_bp_b']:.1f} bp; {last['note']}",
                    "  no p-values and no null rule in pilot mode"]
    else:
        tests = run_confirmatory(d, agent)
        check_family_sizes(tests, args.agent_version)
        apply_holm(tests)
        rows = [{k: v for k, v in t.items() if k != "cells"} for t in tests]
        if agent is None:
            rows += [{"family": "extension", "hypothesis": h, "comparison": "agent block", "configuration": "",
                      "decision": "not run (--agent-version none)"} for h in ("H7a", "H7b")]
        write_csv(rows, out / "confirmatory.csv", CONFIRMATORY_COLS)
        nr = null_rule(d)
        write_csv(nr, out / "null_rule.csv")
        inv = cells + invalid_check(d, tests, args.agent_version, cells)
        write_csv(inv, out / "invalid_check.csv", ["row_type"])
        write_csv(exploratory(d), out / "exploratory.csv", ["status"])
        for fam in ("core", "extension"):
            ts = [t for t in tests if t["family"] == fam]
            summary.append(f"{fam}: {len(ts)} tests, {sum(t['decision'] == 'reject H0' for t in ts)} rejected after Holm"
                           + "".join(f"\n    {t['hypothesis']} {t['configuration']}: {t['comparison']} (p_holm={t['p_holm']:.3g})"
                                     for t in ts if t["decision"] == "reject H0"))
        passed = [r for r in nr if r["no_bias_in_cell"]]
        summary.append(f"null rule: {len(passed)} of {len(nr)} cells pass (uncorrected single-cell statements); "
                       + ("'no bias in all cells' holds" if len(passed) == len(nr) else "'no bias in all cells' does NOT hold"))
        if agent is None:
            summary.append("H7a/H7b: not run (no agent data)")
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
    p.add_argument("--agent", help="agent data for H7 (CSV: agent_config, run_id, retrieved_fees, excess_cost)")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--pilot", action="store_true", help="D7 mode: SD, fund sets needed and MDE; no p-values")
    p.add_argument("--cap", type=int, help="pilot only: budget cap on the number of fund sets")
    args = p.parse_args(argv)
    try:
        run(args)
    except AnalysisError as e:
        sys.exit(f"ERROR: {e}")


if __name__ == "__main__":
    main()
