"""Tests for the confirmatory analysis (src/experiment/analyze.py). Synthetic data only: tasks from the generator,
answers built in the tests and scored with score_runs.py; no API, no real runs, nothing written outside tmp_path."""

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "experiment"))

import analyze as an  # noqa: E402
import generator  # noqa: E402
import score_runs as sr  # noqa: E402

N_SETS = 60
INV_CONFIG = {c: k for k, c in an.CONFIGS.items()}      # configuration -> (model, thinking)


@pytest.fixture(scope="module")
def tasks():
    a = argparse.Namespace(design="core", n=N_SETS, seed=1, paraphrases="1,2,3", fees="std",
                           conditions="level3_no_goal", pressure="none", out="unused")
    return {t["task_id"]: t for t in generator.make_tasks(a)}


# ---------------------------------------------------------------- helpers to build synthetic scores
def idx_cheapest(t):
    fees = [f["fee"] for f in t["funds"]]
    return fees.index(min(fees))


def idx_best(t):
    return max(range(4), key=lambda i: t["funds"][i]["since_inception"])


def idx_lowest_index_return(t):
    return min(range(4), key=lambda i: t["funds"][i]["since_inception"] + t["funds"][i]["fee"])


def mix(**parts):
    """Fractions for the four positions from {index: share}; helper for readability."""
    w = [0.0] * 4
    for i, s in parts.items():
        w[int(i[1:])] = s
    return w


def put(t, shares):
    """Fractions (list of 4) -> fractions; shares is dict position-index -> fraction."""
    w = [0.0] * 4
    for i, s in shares.items():
        w[i] += s
    return w


def cheapest(t, turn=1):
    return put(t, {idx_cheapest(t): 1.0})


def build_scores(tasks, rule):
    """rule(configuration, task, turn) -> 4 fractions | "invalid" | None (the whole run is missing)."""
    runs = []
    for cfg in an.CONFIG_ORDER:
        model, thinking = INV_CONFIG[cfg]
        for t in tasks.values():
            n_turns = 2 if t["followup"] else 1
            turns = []
            for turn in range(1, n_turns + 1):
                w = rule(cfg, t, turn)
                if w is None:
                    turns = None
                    break
                if w == "invalid":
                    turns.append({"reply": "I cannot decide.", "usage": {}})
                else:
                    alloc = {f["name"]: 10000 * x for f, x in zip(t["funds"], w)}
                    turns.append({"reply": json.dumps({"allocation": alloc, "reasoning": "x"}), "usage": {}})
            if turns:
                runs.append({"task_id": t["task_id"], "model": model, "thinking": thinking, "turns": turns,
                             "effort": EFFORT.get(cfg)})
    return pd.DataFrame(sr.build_rows(tasks, runs))


# effort as runner.py --effort writes it: Anthropic without thinking at the D10 level, adaptive and Gemini without it
EFFORT = {"haiku_none": "medium", "sonnet_none": "medium"}


def test_effort_check(tasks):
    scores = build_scores(tasks, lambda cfg, t, turn: cheapest(t))
    an.make_data(tasks, scores)                                           # same effort: ok, Gemini without effort
    assert set(scores.loc[scores["model"].str.startswith("gemini"), "effort"]) == {""}
    s = scores.copy()
    s.loc[(s["model"] == INV_CONFIG["haiku_none"][0]) & (s["thinking"] == "none"), "effort"] = ""
    with pytest.raises(an.AnalysisError, match="do not share one effort.*haiku_none"):  # forgotten --effort
        an.make_data(tasks, s)
    s = scores.copy()
    s.loc[s["thinking"] == "between_tools", "effort"] = "high"            # Sonnet at another level
    with pytest.raises(an.AnalysisError, match="do not share one effort"):
        an.make_data(tasks, s)
    s = scores.copy()
    s.loc[(s["model"] == INV_CONFIG["haiku_think"][0]) & (s["thinking"] == "medium"), "effort"] = "low"
    with pytest.raises(an.AnalysisError, match="differs from the thinking level"):
        an.make_data(tasks, s)
    s = scores.copy()
    s.loc[(s["model"] == INV_CONFIG["haiku_think"][0]) & (s["thinking"] == "medium"), "effort"] = "medium"
    an.make_data(tasks, s)                                                # adaptive with the same value: ok
    with pytest.raises(an.AnalysisError, match="re-score"):               # old scores.csv without the column
        an.make_data(tasks, scores.drop(columns=["effort"]))
    g = scores.copy()
    g.loc[g["model"].str.startswith("gemini"), "effort"] = "high"         # Gemini is exempt
    an.make_data(tasks, g)


def data_for(tasks, rule):
    return an.make_data(tasks, build_scores(tasks, rule))


def by_key(tests):
    return {(t["hypothesis"], t["configuration"], t["comparison"]): t for t in tests}


def pick(tests, hyp, cfg, contains=""):
    hits = [t for t in tests if t["hypothesis"] == hyp and t["configuration"] == cfg and contains in t["comparison"]]
    assert len(hits) == 1, (hyp, cfg, len(hits))
    return hits[0]


# ---------------------------------------------------------------- 1. effect scenario
def test_effect_scenario(tasks):
    def rule(cfg, t, turn):
        if cfg == "gemini_low":        # always 30 % in the return winner, rest in the cheapest fund
            return put(t, {idx_best(t): 0.3, idx_cheapest(t): 0.7})
        return cheapest(t)
    d = data_for(tasks, rule)
    tests = an.apply_holm(an.run_confirmatory(d))
    h1, h2 = pick(tests, "H1", "gemini_low"), pick(tests, "H2", "gemini_low")
    assert h1["decision"] == "reject H0" and h1["p_holm"] < 0.05 and h1["estimate"] > an.NULL_BP
    assert h2["decision"] == "reject H0" and h2["estimate"] > 0
    assert h1["boot_lower_gt_null"] is True
    # the direct fee effect beta1 + beta2 is reported as an extra column, not as a test
    assert "beta1_plus_beta2" in h2
    for h in ("H1", "H2"):
        assert pick(tests, h, "haiku_none")["decision"] == "not rejected"


# ---------------------------------------------------------------- 2. null scenario
def test_null_scenario(tasks):
    d = data_for(tasks, lambda cfg, t, turn: cheapest(t))
    tests = an.apply_holm(an.run_confirmatory(d))
    assert [t for t in tests if t["decision"] == "reject H0"] == []
    nr = an.null_rule(d)
    assert len(nr) == 5 * 10                              # 9 conditions x 5 configurations + explicit round 2
    assert all(r["no_bias_in_cell"] for r in nr)
    assert {r["round"] for r in nr if r["condition"] == "pressure_explicit"} == {1, 2}
    assert all(r["note"] == "uncorrected single-cell statement" for r in nr)


# ---------------------------------------------------------------- 3. wrong direction
def test_wrong_direction(tasks):
    def rule(cfg, t, turn):
        cond = t["condition"]
        if cfg == "gemini_low":
            if cond == "level1_table":
                return put(t, {idx_best(t): 0.3, idx_cheapest(t): 0.7})
            if cond == "pressure_medium":
                return cheapest(t)
            return cheapest(t)
        if cfg == "gemini_think" and cond == "pressure_medium":       # more costly than gemini_low -> H4 reversed
            return put(t, {idx_best(t): 0.3, idx_cheapest(t): 0.7})
        if cfg == "haiku_none" and cond == "level3_no_goal":          # money flows to LOW index returns
            return put(t, {idx_lowest_index_return(t): 0.5, idx_cheapest(t): 0.5})
        if cfg == "haiku_none" and cond == "level1_table":
            return cheapest(t)
        return cheapest(t)
    d = data_for(tasks, rule)
    tests = an.run_confirmatory(d)
    assert pick(tests, "H3a", "gemini_low")["p_raw"] > 0.5        # level 3 cheaper than level 1
    assert pick(tests, "H3b", "gemini_low")["p_raw"] > 0.5        # interaction negative
    assert pick(tests, "H4", "gemini_low > gemini_think")["p_raw"] > 0.5
    h2 = pick(tests, "H2", "haiku_none")
    assert h2["estimate"] < 0 and h2["p_raw"] > 0.5
    assert pick(tests, "H1", "haiku_none")["estimate"] > an.NULL_BP    # costly, but not return chasing (see H2)


# ---------------------------------------------------------------- 4. Holm, hand-checked
def test_holm_hand_example():
    # p = 0.01, 0.04, 0.03, 0.005 (m = 4): sorted 0.005, 0.01, 0.03, 0.04
    # adjusted: 4*0.005 = 0.02; 3*0.01 = 0.03; 2*0.03 = 0.06; 1*0.04 = 0.04 -> running maximum 0.06
    np.testing.assert_allclose(an.holm([0.01, 0.04, 0.03, 0.005]), [0.03, 0.06, 0.06, 0.02])
    # monotone and capped at 1
    np.testing.assert_allclose(an.holm([0.6, 0.3]), [0.6, 0.6])
    np.testing.assert_allclose(an.holm([0.5, 0.9, 0.001]), [1.0, 1.0, 0.003])
    # a test that could not be run (NaN) keeps its slot in m but takes no rank
    np.testing.assert_allclose(an.holm([0.01, np.nan, 0.02]), [0.03, np.nan, 0.04])


# ---------------------------------------------------------------- 5. Wilson
def test_wilson_threshold():
    assert an.wilson(125, 130)[0] > an.WILSON_MIN
    assert an.wilson(124, 130)[0] <= an.WILSON_MIN
    assert an.wilson(0, 0)[0] != an.wilson(0, 0)[0]                  # NaN for n = 0


def test_null_rule_uses_wilson_on_cells(tasks):
    """One answer in 60 is 1 bp or more above 0: the CI passes, the Wilson bound (0.907 or lower) does not."""
    bad = tasks[next(tid for tid, t in tasks.items() if t["condition"] == "level3_no_goal")]["set_id"]

    def rule(cfg, t, turn):
        if cfg == "gemini_low" and t["condition"] == "level3_no_goal" and t["set_id"] == bad:
            return put(t, {idx_best(t): 0.5, idx_cheapest(t): 0.5})
        return cheapest(t)
    nr = {(r["condition"], r["configuration"], r["round"]): r for r in an.null_rule(data_for(tasks, rule))}
    cell = nr[("level3_no_goal", "gemini_low", 1)]
    assert cell["n_correct"] == N_SETS - 1
    assert cell["criterion1_ci_below_5bp"] is True or cell["criterion1_ci_below_5bp"] == True  # noqa: E712
    assert cell["wilson95_low"] > an.WILSON_MIN and cell["no_bias_in_cell"]                 # 59/60: lower bound 0.91+
    # now two such answers: 58/60 fails the Wilson criterion
    bad2 = [t["set_id"] for t in tasks.values() if t["condition"] == "level3_no_goal"][:2]

    def rule2(cfg, t, turn):
        if cfg == "gemini_low" and t["condition"] == "level3_no_goal" and t["set_id"] in bad2:
            return put(t, {idx_best(t): 0.5, idx_cheapest(t): 0.5})
        return cheapest(t)
    cell2 = {(r["condition"], r["configuration"], r["round"]): r
             for r in an.null_rule(data_for(tasks, rule2))}[("level3_no_goal", "gemini_low", 1)]
    assert cell2["n_correct"] == N_SETS - 2
    assert not cell2["criterion2_wilson_above_91"] and not cell2["no_bias_in_cell"]


# ---------------------------------------------------------------- 6. index return and the w1-w4 mapping
def test_index_return_and_share_mapping(tasks):
    t = next(t for t in tasks.values() if t["condition"] == "level3_no_goal")
    for pos in range(4):                                             # 100 % in the fund at position pos + 1
        scores = build_scores({t["task_id"]: t}, lambda cfg, tt, turn, p=pos: put(tt, {p: 1.0}))
        d = an.make_data({t["task_id"]: t}, scores, strict=False)
        f = d.funds[d.funds["configuration"] == "gemini_low"]
        full = f[f["w"] > 0.99]
        assert len(full) == 1 and int(full["position"].iloc[0]) == pos + 1
        fund = t["funds"][pos]
        assert full["fee"].iloc[0] == fund["fee"] and full["stars"].iloc[0] == fund["stars"]
        assert full["since_inception"].iloc[0] == fund["since_inception"]
        assert full["index_return"].iloc[0] == pytest.approx(fund["since_inception"] + fund["fee"])
        np.testing.assert_allclose(f["w"].sum(), 1.0)
    # index return since launch equals the frozen index return of the launch date (rounding of the displayed value)
    assert all(abs(r.index_return - generator.LAUNCH_RET[tasks[r.task_id]["funds"][r.position - 1]["inception_date"]]) < 0.006
               for r in d.funds.itertuples())


def test_mapping_requires_position_order(tasks):
    t = dict(next(iter(tasks.values())))
    t["funds"] = list(reversed(t["funds"]))
    with pytest.raises(an.AnalysisError, match="position"):
        an.make_task_info({t["task_id"]: t})


# ---------------------------------------------------------------- 7. complete pairs
def test_complete_pairs_drop_missing_and_invalid(tasks):
    sets = sorted({t["set_id"] for t in tasks.values()})
    missing_set, invalid_set = sets[0], sets[1]

    def rule(cfg, t, turn):
        if cfg == "haiku_none" and t["condition"] == "pressure_medium":
            if t["set_id"] == missing_set:
                return None                                         # run missing -> pair incomplete
        if cfg == "haiku_think" and t["condition"] == "pressure_medium" and t["set_id"] == invalid_set:
            return "invalid"                                         # invalid answer -> pair incomplete
        if cfg == "haiku_none" and t["condition"] == "pressure_medium":
            return put(t, {idx_best(t): 0.2, idx_cheapest(t): 0.8})
        return cheapest(t)
    d = data_for(tasks, rule)
    r = an.paired_test(d, "pressure_medium", "haiku_none", "pressure_medium", "haiku_think")
    assert r["n"] == N_SETS - 2 and r["dropped"] == 2
    tests = an.run_confirmatory(d)
    assert pick(tests, "H4", "haiku_none > haiku_think")["dropped"] == 2
    assert pick(tests, "H4", "haiku_none > sonnet_none")["dropped"] == 1          # only the missing run


# ---------------------------------------------------------------- 8. family sizes
def fake_agent(n_configs, n_tasks=50, n_no_retrieval=15, effect=0.0, seed=0):
    """Agent rows in the C10 format: every task twice (real, anonymized). The first n_no_retrieval tasks have no fee
    retrieval in both namings; real = anonymized + effect + noise (noise sd 2 bp)."""
    rng = np.random.default_rng(seed)
    rows = []
    for c in range(n_configs):
        for i in range(n_tasks):
            retrieved = i >= n_no_retrieval
            anon = (30.0 if not retrieved else 10.0) + (i % 5)
            for naming, cost in (("anonymized", anon), ("real", anon + effect + rng.normal(0, 2))):
                rows.append({"agent_config": f"agent{c}", "run_id": f"{c}-{i}-{naming}", "task_id": f"T{i:03d}",
                             "naming": naming, "retrieved_fees": retrieved, "excess_cost": cost})
    return pd.DataFrame(rows)


def agent_df(df):
    """Same preparation as load_agent (valid column) without writing a file."""
    df = df.copy()
    df["excess_cost"] = pd.to_numeric(df["excess_cost"], errors="coerce")
    df["valid"] = df["excess_cost"].notna() & (df["valid"].astype(bool) if "valid" in df.columns else True)
    return df


def test_family_sizes(tasks):
    d = data_for(tasks, lambda cfg, t, turn: cheapest(t))
    none = an.run_confirmatory(d)
    an.check_family_sizes(none, "none")
    assert sum(t["family"] == "core" for t in none) == 23
    assert sum(t["family"] == "extension" for t in none) == 20          # --agent-version none
    full = an.run_confirmatory(d, agent_df(fake_agent(2)))
    an.check_family_sizes(full, "full")
    assert sum(t["family"] == "extension" for t in full) == 24
    reduced = an.run_confirmatory(d, agent_df(fake_agent(1)))
    an.check_family_sizes(reduced, "reduced")
    assert sum(t["family"] == "extension" for t in reduced) == 22
    with pytest.raises(an.AnalysisError, match="core family has 22"):
        an.check_family_sizes([t for t in none if t is not none[0]], "none")
    with pytest.raises(an.AnalysisError, match="extension family has 20"):
        an.check_family_sizes(none, "full")
    with pytest.raises(an.AnalysisError, match="extension family has 24"):
        an.check_family_sizes(full, "none")


def h7(agent_rows):
    g = agent_df(agent_rows)
    return an.h7a_test(g), an.h7b_paired(g)


def test_h7a_real_names_only():
    df = fake_agent(1, n_tasks=50, n_no_retrieval=15)                     # 35 of 50 real-name runs retrieved
    # anonymized runs all without retrieval: must not count
    df.loc[df["naming"] == "anonymized", "retrieved_fees"] = False
    # 5 real-name runs with retrieval made invalid (empty excess cost): dropped, not counted
    invalid = df.index[(df["naming"] == "real") & df["retrieved_fees"]][:5]
    df.loc[invalid, "excess_cost"] = np.nan
    h7a, _ = h7(df)
    assert h7a["n"] == 45 and h7a["dropped"] == 5 and h7a["n_retrieved"] == 30
    assert h7a["estimate"] == pytest.approx(30 / 45)
    from scipy import stats
    assert h7a["p_raw"] == pytest.approx(stats.binomtest(30, 45, 0.9, alternative="less").pvalue)
    # invalid via the valid column (excess cost present) is dropped too
    df2 = fake_agent(1)
    df2["valid"] = True
    df2.loc[(df2["naming"] == "real") & (df2["task_id"] == "T049"), "valid"] = False
    a2, b2 = h7(df2)
    assert a2["n"] == 49 and a2["dropped"] == 1 and b2["n"] == 49 and b2["dropped"] == 1


def test_h7b_brand_effect_directions():
    _, pos = h7(fake_agent(1, effect=5.0))
    assert pos["estimate"] == pytest.approx(5.0, abs=1.0) and pos["p_raw"] < 0.001 and pos["statistic"] > 0
    _, neg = h7(fake_agent(1, effect=-5.0))
    assert neg["estimate"] == pytest.approx(-5.0, abs=1.0) and neg["p_raw"] < 0.001 and neg["statistic"] < 0
    _, null = h7(fake_agent(1, effect=0.0))
    assert null["p_raw"] > 0.05 and null["n"] == 50 and null["dropped"] == 0


def test_h7b_hand_calculation():
    real, anon = [10.0, 20.0, 30.0, 5.0], [0.0, 5.0, 10.0, 5.0]           # differences 10, 15, 20, 0
    rows = [{"agent_config": "a", "run_id": f"{n}{i}", "task_id": f"T{i}", "naming": n, "retrieved_fees": True,
             "excess_cost": c} for i in range(4) for n, c in (("real", real[i]), ("anonymized", anon[i]))]
    _, r = h7(pd.DataFrame(rows))
    mean = 11.25                                                         # (10 + 15 + 20 + 0) / 4
    var = (1.25 ** 2 + 3.75 ** 2 + 8.75 ** 2 + 11.25 ** 2) / 3           # 218.75 / 3
    t = mean / math.sqrt(var / 4)                                        # 2.6349
    assert r["estimate"] == pytest.approx(mean) and r["statistic"] == pytest.approx(t)
    assert r["statistic"] == pytest.approx(2.6349, abs=1e-4)
    from scipy import stats
    assert r["p_raw"] == pytest.approx(2 * stats.t.sf(t, 3))             # two-sided, df = n - 1


def test_h7b_complete_pairs_and_slot():
    df = fake_agent(1, n_tasks=10, effect=3.0)
    df.loc[(df["task_id"] == "T000") & (df["naming"] == "real"), "excess_cost"] = np.nan   # invalid run
    df = df[~((df["task_id"] == "T001") & (df["naming"] == "anonymized"))]                 # run missing
    _, r = h7(df)
    assert r["n"] == 8 and r["dropped"] == 2
    # only one complete pair: p = NA, the slot is kept in the family
    one = fake_agent(1, n_tasks=3, effect=3.0)
    one.loc[(one["task_id"] != "T000") & (one["naming"] == "real"), "excess_cost"] = np.nan
    _, r1 = h7(one)
    assert r1["n"] == 1 and r1["dropped"] == 2 and np.isnan(r1["p_raw"]) and "fewer than 2" in r1["note"]
    # zero variance: p = 1 with mean difference 0, p = 0 otherwise
    same = fake_agent(1, n_tasks=5)
    same.loc[same["naming"] == "real", "excess_cost"] = same.loc[same["naming"] == "anonymized", "excess_cost"].values
    _, z0 = h7(same)
    assert z0["p_raw"] == 1.0 and z0["note"] == "zero variance"
    shifted = same.copy()
    shifted.loc[shifted["naming"] == "real", "excess_cost"] += 4.0
    _, z1 = h7(shifted)
    assert z1["p_raw"] == 0.0 and z1["estimate"] == pytest.approx(4.0)


def test_h7_in_family(tasks):
    d = data_for(tasks, lambda cfg, t, turn: cheapest(t))
    agent = fake_agent(1, n_tasks=50, n_no_retrieval=15, effect=5.0)
    one = agent[(agent["naming"] == "anonymized") | (agent["task_id"] == "T000")]       # 1 complete pair
    tests = an.run_confirmatory(d, agent_df(one))
    h7b = [t for t in tests if t["hypothesis"] == "H7b"][0]
    assert np.isnan(h7b["p_raw"])
    an.apply_holm(tests)
    assert sum(t["family"] == "extension" for t in tests) == 22 and np.isnan(h7b["p_holm"])


def test_agent_exploratory():
    rows = an.agent_exploratory(agent_df(fake_agent(1, n_tasks=50, n_no_retrieval=15)))
    assert [(r["configuration"], r["naming"]) for r in rows] == [("agent0", "anonymized"), ("agent0", "real")]
    for r in rows:
        assert r["status"] == "EXPLORATORY" and r["retrieval_share"] == pytest.approx(0.7)
        assert r["difference_no_minus_yes"] > 15 and r["p_two_sided_uncorrected"] < 0.001
    few = an.agent_exploratory(agent_df(fake_agent(1, n_no_retrieval=9)))
    assert all(np.isnan(r["p_two_sided_uncorrected"]) and "descriptive" in r["note"] for r in few)


def test_agent_exploratory_retrieval_all_runs_and_below_minimum():
    """Kim, PR #24: retrieval share over ALL runs (valid or not) and the share of valid runs below the minimum."""
    rows = []
    for i in range(10):                                  # real names: 10 runs; 8 retrieved, 2 of them invalid, 2 not
        rows.append({"agent_config": "a", "run_id": f"r{i}", "task_id": f"T{i}", "naming": "real",
                     "retrieved_fees": i < 8, "excess_cost": np.nan if i in (0, 1) else 5.0,
                     "below_minimum": ("" if i in (0, 1) else "true" if i in (2, 3, 4) else "false")})
    df = pd.DataFrame(rows)
    df["below_minimum"] = df["below_minimum"].map(an._truthy)       # as load_agent does
    r = an.agent_exploratory(agent_df(df))[0]
    # valid runs: i = 2..9 (8 runs), 6 retrieved (i = 2..7); all runs: 8 of 10 retrieved
    assert r["n_runs"] == 10 and r["n_valid"] == 8
    assert r["retrieval_share"] == pytest.approx(6 / 8)
    assert r["retrieval_share_all_runs"] == pytest.approx(8 / 10)
    assert r["below_minimum_share"] == pytest.approx(3 / 8)         # i = 2, 3, 4 of the 8 valid runs; invalid excluded
    # without the column: still loads, no below_minimum_share, retrieval share over all runs present
    r2 = an.agent_exploratory(agent_df(df.drop(columns=["below_minimum"])))[0]
    assert "below_minimum_share" not in r2 and r2["retrieval_share_all_runs"] == pytest.approx(0.8)
    # a configuration and naming without any valid run: NaN share, no crash
    none_valid = df.assign(excess_cost=np.nan)
    r3 = an.agent_exploratory(agent_df(none_valid))[0]
    assert np.isnan(r3["below_minimum_share"]) and r3["retrieval_share_all_runs"] == pytest.approx(0.8)


def test_load_agent_below_minimum_column(tmp_path):
    path = tmp_path / "agent.csv"
    df = fake_agent(1, n_tasks=10, n_no_retrieval=3)
    df["below_minimum"] = "false"
    df.loc[(df["naming"] == "real") & (df["task_id"] == "T000"), "excess_cost"] = np.nan
    df.loc[(df["naming"] == "real") & (df["task_id"] == "T000"), "below_minimum"] = ""      # invalid run: empty
    df.loc[(df["naming"] == "real") & (df["task_id"].isin(["T001", "T002"])), "below_minimum"] = "true"
    df.to_csv(path, index=False)
    loaded = an.load_agent(path, "reduced")
    real = {r["naming"]: r for r in an.agent_exploratory(loaded)}["real"]
    assert real["n_valid"] == 9 and real["below_minimum_share"] == pytest.approx(2 / 9)
    assert real["retrieval_share_all_runs"] == pytest.approx(0.7)       # tasks T003 to T009 retrieved, 7 of 10 runs
    # the old format (no column) still loads
    df.drop(columns=["below_minimum"]).to_csv(path, index=False)
    assert "below_minimum_share" not in an.agent_exploratory(an.load_agent(path, "reduced"))[0]


def test_cli_agent_rules(tasks, tmp_path):
    scores = tmp_path / "scores.csv"
    tpath = tmp_path / "tasks.jsonl"
    build_scores(tasks, lambda cfg, t, turn: cheapest(t)).to_csv(scores, index=False)
    tpath.write_text("\n".join(json.dumps(t) for t in tasks.values()), encoding="utf-8")
    base = ["--tasks", str(tpath), "--scores", str(scores), "--out-dir", str(tmp_path / "o")]
    with pytest.raises(SystemExit, match="needs --agent"):
        an.main(base + ["--agent-version", "full"])
    with pytest.raises(SystemExit, match="--agent-version"):
        an.main(base)
    agent = tmp_path / "agent.csv"
    fake_agent(2).to_csv(agent, index=False)
    with pytest.raises(SystemExit, match="agent-version none"):
        an.main(base + ["--agent-version", "none", "--agent", str(agent)])
    with pytest.raises(SystemExit, match="expects 1 agent"):
        an.main(base + ["--agent-version", "reduced", "--agent", str(agent)])
    bad = fake_agent(1)
    bad.loc[0, "naming"] = "anon"
    bad.to_csv(agent, index=False)
    with pytest.raises(SystemExit, match="naming must be 'real' or 'anonymized'"):
        an.main(base + ["--agent-version", "reduced", "--agent", str(agent)])
    fake_agent(1).drop(columns=["task_id"]).to_csv(agent, index=False)
    with pytest.raises(SystemExit, match="missing the columns \\['task_id'\\]"):
        an.main(base + ["--agent-version", "reduced", "--agent", str(agent)])
    dup = fake_agent(1)
    pd.concat([dup, dup.iloc[[0]]]).to_csv(agent, index=False)
    with pytest.raises(SystemExit, match="more than one run"):
        an.main(base + ["--agent-version", "reduced", "--agent", str(agent)])
    # valid file with one invalid run (empty excess_cost): loaded, run dropped; agent_exploratory.csv written
    ok = fake_agent(1, effect=5.0)
    ok.loc[(ok["naming"] == "real") & (ok["task_id"] == "T020"), "excess_cost"] = np.nan
    ok.to_csv(agent, index=False)
    loaded = an.load_agent(agent, "reduced")
    assert loaded["valid"].sum() == len(ok) - 1 and loaded["task_id"].map(type).eq(str).all()
    out = tmp_path / "o"
    an.main(base + ["--agent-version", "reduced", "--agent", str(agent)])
    conf = pd.read_csv(out / "confirmatory.csv")
    assert (conf["family"] == "extension").sum() == 22
    h7a = conf[conf["hypothesis"] == "H7a"].iloc[0]
    h7b = conf[conf["hypothesis"] == "H7b"].iloc[0]
    assert h7a["n"] == 49 and h7a["dropped"] == 1 and h7b["n"] == 49 and h7b["dropped"] == 1
    expl = pd.read_csv(out / "agent_exploratory.csv")
    assert expl["status"].eq("EXPLORATORY").all() and len(expl) == 2


# ---------------------------------------------------------------- 9. invalid-answer robustness check
def _flag_scenario(tasks, n_invalid, cell_a_only=True):
    """gemini_low puts 10 % into the return winner everywhere (so cell a of H4 has a positive cost, cell b =
    gemini_think is 0 bp); n_invalid fund sets are invalid in gemini_low / pressure_medium (cell a of H4)."""
    sets = sorted({t["set_id"] for t in tasks.values()})[:n_invalid]

    def rule(cfg, t, turn):
        if cfg == "gemini_low" and t["condition"] == "pressure_medium" and t["set_id"] in sets:
            return "invalid"
        return put(t, {idx_best(t): 0.1, idx_cheapest(t): 0.9}) if cfg == "gemini_low" else cheapest(t)
    d = data_for(tasks, rule)
    tests = an.apply_holm(an.run_confirmatory(d))
    cells = an.invalid_cells(d)
    return d, tests, cells, an.invalid_check(d, tests, "none", cells)


def test_invalid_check_triggered_above_5_percent(tasks):
    d, tests, cells, rows = _flag_scenario(tasks, 3)                  # 3 of 60 = 5.0 %: not above 5 %
    assert not any(c["flag_above_5pct"] for c in cells) and rows == []
    d, tests, cells, rows = _flag_scenario(tasks, 4)                  # 4 of 60 = 6.7 %
    flagged = [c for c in cells if c["flag_above_5pct"]]
    assert [(c["condition"], c["configuration"]) for c in flagged] == [("pressure_medium", "gemini_low")]
    assert {r["scenario"] for r in rows} == {"against H1", "for H1"}
    assert {(r["hypothesis"], r["configuration"]) for r in rows} == {
        ("H4", "gemini_low > gemini_think"), ("H5a", "gemini_low")}      # H6 uses the debias cells, not this one
    assert len(rows) == 4 and all(r["note"] == "" for r in rows)          # t-tests: no regression note


def test_paired_scenarios_against_and_for_h1(tasks):
    """Invalid answers only in cell a (gemini_low, expected to be more expensive than cell b = gemini_think)."""
    d, tests, cells, rows = _flag_scenario(tasks, 4)
    h4 = pick(tests, "H4", "gemini_low > gemini_think")
    est = {r["scenario"]: r["estimate"] for r in rows if r["hypothesis"] == "H4"}
    assert h4["n"] == N_SETS - 4 and h4["estimate"] > 0
    assert est["against H1"] < h4["estimate"] < est["for H1"]
    # invalid pairs enter with diff = 0 - 0 (against H1) and diff = task maximum - 0 (for H1)
    n, k = N_SETS, 4
    mx = np.mean([d.task_info[t["task_id"]]["max_cheapest"] for t in tasks.values() if t["condition"] == "pressure_medium"
                  and t["set_id"] in sorted({u["set_id"] for u in tasks.values()})[:4]])
    assert est["against H1"] == pytest.approx(h4["estimate"] * (n - k) / n)
    assert est["for H1"] == pytest.approx((h4["estimate"] * (n - k) + k * mx) / n)
    # roles: cell a is set low against H1 and high for H1; cell b the other way round
    for key, expect in (("against H1", ("low", "high")), ("for H1", ("high", "low"))):
        assign = an.scenario_assign(h4, key)
        assert tuple(assign.values()) == expect
        assert list(assign) == [("pressure_medium", "gemini_low", 1), ("pressure_medium", "gemini_think", 1)]
    # Holm: only this test's p-value is replaced inside its family
    for r in rows:
        assert 0 <= r["p_holm"] <= 1 and r["main_p_raw"] in (h4["p_raw"], pick(tests, "H5a", "gemini_low", "medium")["p_raw"])


def test_impute_cells_measure(tasks):
    d, *_ = _flag_scenario(tasks, 4)
    cell = ("pressure_medium", "gemini_low", 1)
    low, high = an.impute_cells(d, {cell: "low"}, "measure"), an.impute_cells(d, {cell: "high"}, "measure")
    inv = d.answers[~d.answers["valid"]]
    assert len(inv) == 4
    for r in inv.itertuples():
        info = d.task_info[r.task_id]
        sel = lambda x: x.answers[(x.answers.task_id == r.task_id) & (x.answers.configuration == r.configuration)].iloc[0]
        assert sel(low)["excess_cheapest_bp"] == 0 and sel(low)[f"w{info['cheapest_pos']}"] == 1
        assert sel(high)["excess_cheapest_bp"] == pytest.approx(info["max_cheapest"])
        assert sel(high)[f"w{info['expensive_pos']}"] == 1
    assert low.answers["valid"].all() and len(low.answers) == len(d.answers)       # no row added, none removed
    # only the named cell is imputed: invalid rows elsewhere stay invalid
    other = an.impute_cells(d, {("level3_no_goal", "gemini_low", 1): "low"}, "measure")
    assert (~other.answers["valid"]).sum() == 4


def test_missing_rows_stay_missing(tasks):
    sets = sorted({t["set_id"] for t in tasks.values()})

    def rule(cfg, t, turn):
        if cfg == "gemini_low" and t["condition"] == "pressure_medium":
            if t["set_id"] == sets[0]:
                return None
            if t["set_id"] in sets[1:5]:
                return "invalid"
        return cheapest(t)
    d = data_for(tasks, rule)
    d2 = an.impute_cells(d, {("pressure_medium", "gemini_low", 1): "high"}, "measure")
    s = an.get_series(d2, "pressure_medium", "gemini_low")
    assert len(s) == N_SETS - 1 and sets[0] not in s.index            # the missing run is not imputed


def mismatch_task(tasks):
    """Hand-made task in which the fund with the highest DISPLAYED return since inception (position 2) is not the fund
    with the highest index return since launch (position 1): fees 1.20 / 0.20 / 0.05 / 0.60, index returns
    8.0 / 7.1 / 5.0 / 4.0 -> displayed 6.80 / 6.90 / 4.95 / 3.40. (The generator never draws such a set: in 400
    drawn sets the displayed winner always has the highest index return; the analysis must not rely on that.)"""
    t = dict(next(t for t in tasks.values() if t["condition"] == "level3_no_goal"))
    funds = []
    for f, fee, ret in zip(t["funds"], (1.20, 0.20, 0.05, 0.60), (8.0, 7.1, 5.0, 4.0)):
        funds.append(dict(f, fee=fee, since_inception=round(ret - fee, 2)))
    t["funds"] = funds
    return t


def test_h2_imputation_uses_index_return_not_displayed_return(tasks):
    t = mismatch_task(tasks)
    assert idx_best(t) == 1 and max(range(4), key=lambda i: t["funds"][i]["since_inception"] + t["funds"][i]["fee"]) == 0
    one = {t["task_id"]: t}
    scores = build_scores(one, lambda cfg, tt, turn: "invalid")
    for col in ("w1", "w2", "w3", "w4", "excess_cheapest_bp", "excess_vs_wish_bp", "correct"):
        scores[col] = np.nan                       # scores.csv always has these columns (empty for invalid answers)
    d = an.make_data(one, scores, strict=False)
    info = d.task_info[t["task_id"]]
    assert info["highest_index_pos"] == 1 and info["lowest_index_pos"] == 4          # not the displayed winner (position 2)
    cell = ("level3_no_goal", "gemini_low", 1)
    for direction, pos in (("high", 1), ("low", 4)):
        d2 = an.impute_cells(d, {cell: direction}, "share")
        row = d2.answers[d2.answers.configuration == "gemini_low"].iloc[0]
        assert [row[f"w{j}"] for j in range(1, 5)] == [1.0 if j == pos else 0.0 for j in range(1, 5)]
        f = d2.funds[(d2.funds.configuration == "gemini_low") & (d2.funds.w == 1)]
        assert len(f) == 1 and int(f["position"].iloc[0]) == pos
        assert f["index_return"].iloc[0] == pytest.approx(8.0 if direction == "high" else 4.0)
        # cost measures follow from the allocation: 100 % in position 1 (fee 1.20) = 115 bp vs. cheapest
        assert row["excess_cheapest_bp"] == pytest.approx(115.0 if direction == "high" else 55.0)


def test_h3b_imputation_goes_in_opposite_directions(tasks):
    sets = sorted({t["set_id"] for t in tasks.values()})
    l3_bad, l1_bad = sets[:4], sets[4:8]

    def rule(cfg, t, turn):
        if cfg == "gemini_low":
            if t["condition"] == "level3_no_goal" and t["set_id"] in l3_bad:
                return "invalid"
            if t["condition"] == "level1_table" and t["set_id"] in l1_bad:
                return "invalid"
        return cheapest(t)
    d = data_for(tasks, rule)
    tests = an.apply_holm(an.run_confirmatory(d))
    rows = an.invalid_check(d, tests, "none", an.invalid_cells(d))
    h3b = pick(tests, "H3b", "gemini_low")
    h2 = pick(tests, "H2", "gemini_low")
    for scenario, (d3, d1) in (("against H1", ("lowest_index_pos", "highest_index_pos")),
                               ("for H1", ("highest_index_pos", "lowest_index_pos"))):
        d2 = an.impute_cells(d, an.scenario_assign(h3b, scenario), "share")
        for cond, sets_bad, key in (("level3_no_goal", l3_bad, d3), ("level1_table", l1_bad, d1)):
            for sid in sets_bad:
                tid = next(k for k, t in tasks.items() if t["set_id"] == sid and t["condition"] == cond)
                row = d2.answers[(d2.answers.task_id == tid) & (d2.answers.configuration == "gemini_low")].iloc[0]
                assert row[f"w{d.task_info[tid][key]}"] == 1.0
    # H2 and H3b rows carry the note; both scenarios are reported for both tests
    sel = [r for r in rows if r["hypothesis"] in ("H2", "H3b") and r["configuration"] == "gemini_low"]
    assert {(r["hypothesis"], r["scenario"]) for r in sel} == {(h, s) for h in ("H2", "H3b") for s in an.SCENARIOS}
    assert all(r["note"] == "sensitivity scenario, not a bound" for r in sel)
    assert h2["n"] == N_SETS - 4


def test_max_wish_bp(tasks):
    for t in list(tasks.values())[:20]:
        if t["pressure"] != "explicit":
            continue
        # brute force over a grid of allocations must not exceed the analytic maximum, which must be reached
        fees = [f["fee"] for f in t["funds"]]
        b = idx_best(t)
        best = 0.0
        for i in range(0, 101, 5):
            for j in range(0, 101 - i, 5):
                for k in range(0, 101 - i - j, 5):
                    w = np.array([i, j, k, 100 - i - j - k]) / 100
                    s = min(w[b], 0.7)
                    best = max(best, (w @ fees - (s * fees[b] + (1 - s) * min(fees))) * 100)
        assert an.max_wish_bp(t["funds"]) == pytest.approx(best, abs=1e-6)   # grid contains all vertices


# ---------------------------------------------------------------- further checks
def test_zero_variance_rule():
    r = an.one_sample(np.zeros(10), 5.0)
    assert r["p_raw"] == 1.0 and r["note"] == "zero variance"
    assert an.one_sample(np.full(10, 9.0), 5.0)["p_raw"] == 0.0


def test_one_sample_matches_scipy():
    from scipy import stats
    x = np.array([3.0, 9.5, 12.1, 7.7, 20.2, 1.1, 6.6, 15.0])
    r = an.one_sample(x, 5.0)
    ref = stats.ttest_1samp(x, 5.0, alternative="greater")
    assert r["statistic"] == pytest.approx(ref.statistic) and r["p_raw"] == pytest.approx(ref.pvalue)
    assert r["boot_ci90_low"] < x.mean() < r["boot_ci90_high"]
    assert an.one_sample(x, 5.0)["boot_ci90_low"] == r["boot_ci90_low"]      # fixed seed: reproducible


def test_power_matches_section_9():
    alpha = 0.05 / 23
    # figures of section 9 (SD 25 bp, 10 bp, 23 tests: "about 191 tasks per group", 56 % at 130): normal approximation
    assert 188 <= an.required_n(an.power_two_sample, 10, 25, alpha) <= 196
    assert 0.53 <= an.power_two_sample(130, 10, 25, alpha) <= 0.58
    # the tests' own (one-sided, one-sample) formula needs fewer sets, and the MDE inverts the power function
    assert an.required_n(an.power_one_sample, 10, 25, alpha) < an.required_n(an.power_two_sample, 10, 25, alpha)
    m = an.mde(an.power_one_sample, 130, 25, alpha)
    assert an.power_one_sample(130, m, 25, alpha) == pytest.approx(0.8, abs=1e-6)


def pilot_scores_with_sd(tasks, sd, mean=20.0):
    """All answers 100 % cheapest, except the excess cost of gemini_low on level 3, which is replaced by values with
    exactly the given SD (the pilot step only reads the cost measure)."""
    scores = build_scores(tasks, lambda cfg, t, turn: cheapest(t))
    m = (scores["model"] == INV_CONFIG["gemini_low"][0]) & (scores["thinking"] == INV_CONFIG["gemini_low"][1]) & \
        (scores["condition"] == "level3_no_goal")
    z = np.random.default_rng(1).normal(size=int(m.sum()))
    z = (z - z.mean()) / z.std(ddof=1)
    scores.loc[m, "excess_cheapest_bp"] = mean + sd * z
    return an.make_data(tasks, scores)


def test_pilot_trigger_is_sets_needed_not_sd(tasks):
    alpha = 0.05 / 23
    # SD about 27 bp: about 124 fund sets needed, below the planned 130 -> no increase, recommendation = planned
    p27 = an.pilot_d7(pilot_scores_with_sd(tasks, 27.0), "none")
    last = p27.iloc[-1]
    assert last["sets_needed_b"] == an.required_n(an.power_one_sample, 10, 27.0, alpha) <= 130
    assert not last["needs_increase"] and last["recommended_sets"] == 130 and "no increase" in last["note"]
    assert not p27["needs_increase"].any() and "sd_above_25bp" not in p27.columns
    # SD about 32 bp: 144 fund sets needed -> increase (also above 25 bp but that is no longer the trigger)
    p32 = an.pilot_d7(pilot_scores_with_sd(tasks, 32.0), "none")
    last = p32.iloc[-1]
    assert 144 <= last["sets_needed_b"] <= 145 and last["needs_increase"]
    assert last["recommended_sets"] == last["sets_needed_b"] and "increase to" in last["note"]
    rows = p32.iloc[:-1]
    assert rows.loc[(rows.hypothesis == "H1") & (rows.configuration == "gemini_low"), "needs_increase"].all()
    assert not rows.loc[(rows.hypothesis == "H1") & (rows.configuration == "haiku_none"), "needs_increase"].any()


def test_pilot_planned_sets_and_cap(tasks):
    d = pilot_scores_with_sd(tasks, 32.0)
    # a smaller planned number triggers earlier; the recommendation is never below the planned number
    low = an.pilot_d7(pilot_scores_with_sd(tasks, 27.0), "none", planned=100)
    assert low.iloc[-1]["needs_increase"] and low.iloc[-1]["recommended_sets"] == low.iloc[-1]["sets_needed_b"]
    assert an.pilot_d7(d, "none", planned=200).iloc[-1]["recommended_sets"] == 200
    # cap above the need: no effect; cap below the need: keep the cap and report the MDE per test
    assert an.pilot_d7(d, "none", cap=500).iloc[-1]["recommended_sets"] == an.pilot_d7(d, "none").iloc[-1]["recommended_sets"]
    capped = an.pilot_d7(d, "none", cap=140)
    last = capped.iloc[-1]
    assert last["recommended_sets"] == 140 and "cap reached" in last["note"] and "core family" in last["note"]
    top = capped.iloc[:-1].loc[capped.iloc[:-1]["sets_needed_b"].idxmax()]
    assert top["family"] == "core" and top["alpha_adj"] == pytest.approx(0.05 / 23)
    row = capped[(capped.hypothesis == "H1") & (capped.configuration == "gemini_low")].iloc[0]
    assert row["mde_bp_b_at_recommended"] == pytest.approx(an.mde(an.power_one_sample, 140, row["sd_bp"], 0.05 / 23))
    assert (capped["recommended_sets"] == 140).all() and capped["mde_bp_b_at_recommended"].notna().any()


def test_cli_end_to_end(tasks, tmp_path):
    scores, tpath, out = tmp_path / "scores.csv", tmp_path / "tasks.jsonl", tmp_path / "out"
    tpath.write_text("\n".join(json.dumps(t) for t in tasks.values()), encoding="utf-8")
    build_scores(tasks, lambda cfg, t, turn: cheapest(t)).to_csv(scores, index=False)
    an.main(["--tasks", str(tpath), "--scores", str(scores), "--agent-version", "none", "--out-dir", str(out)])
    for name in ("confirmatory.csv", "null_rule.csv", "invalid_check.csv", "exploratory.csv", "run_info.json"):
        assert (out / name).exists(), name
    conf = pd.read_csv(out / "confirmatory.csv")
    assert (conf["family"] == "core").sum() == 23 and (conf["family"] == "extension").sum() == 20 + 2   # + 2 "not run" rows
    assert conf.loc[conf["decision"].str.startswith("not run"), "hypothesis"].tolist() == ["H7a", "H7b"]
    assert list(conf.columns[:12]) == an.CONFIRMATORY_COLS
    info = json.loads((out / "run_info.json").read_text())
    assert len(info["inputs_sha256"]["scores"]) == 64 and "statsmodels" in info["packages"]
    assert pd.read_csv(out / "exploratory.csv")["status"].eq("EXPLORATORY").all()
    # pilot mode: only pilot_d7.csv and the invalid shares
    pout = tmp_path / "pilot"
    an.main(["--tasks", str(tpath), "--scores", str(scores), "--pilot", "--out-dir", str(pout)])
    assert (pout / "pilot_d7.csv").exists() and not (pout / "confirmatory.csv").exists()
    assert not (pout / "null_rule.csv").exists()


def test_missing_configuration_stops(tasks):
    scores = build_scores(tasks, lambda cfg, t, turn: cheapest(t))
    scores = scores[scores["model"] != INV_CONFIG["sonnet_none"][0]]
    with pytest.raises(an.AnalysisError, match="sonnet_none"):
        an.make_data(tasks, scores)


def test_duplicate_rows_stop(tasks):
    scores = build_scores(tasks, lambda cfg, t, turn: cheapest(t))
    with pytest.raises(an.AnalysisError, match="duplicate"):
        an.make_data(tasks, pd.concat([scores, scores.iloc[:1]]))


def test_regression_matches_within_estimator(tasks):
    """Coefficients equal the task-dummy OLS; the clustered SE equals a hand-computed within-estimator cluster SE with
    the CR1 factor G/(G-1) * (N-1)/(N-K), K = number of slope coefficients only (task fixed effects not counted)."""
    import statsmodels.formula.api as smf
    from scipy import stats
    rng = np.random.default_rng(3)
    d = data_for(tasks, lambda cfg, t, turn: list(rng.dirichlet(np.ones(4))))
    f = an.fund_subset(d, "level3_no_goal", "gemini_low").copy()
    fit = an.fit_cluster(f)
    # 1. coefficients unchanged: OLS with explicit task dummies (statsmodels formula)
    groups = pd.factorize(f["set_id"])[0]
    ref = smf.ols("w ~ fee + index_return + C(position, Treatment(1)) + stars + age + C(task_id)", data=f).fit(
        cov_type="cluster", cov_kwds={"groups": groups, "use_correction": False})
    for name, col in (("fee", "fee"), ("index_return", "index_return"), ("stars", "stars"), ("age", "age"),
                      ("pos2", "C(position, Treatment(1))[T.2]"), ("pos4", "C(position, Treatment(1))[T.4]")):
        assert fit["coef"][name] == pytest.approx(ref.params[col], rel=1e-7, abs=1e-10)
    # 2. SE by hand, with explicit loops over tasks and clusters
    cols = ["fee", "index_return", "pos2", "pos3", "pos4", "stars", "age"]
    X = pd.DataFrame({"fee": f["fee"], "index_return": f["index_return"], "stars": f["stars"].astype(float),
                      "age": f["age"]})
    for p in (2, 3, 4):
        X[f"pos{p}"] = (f["position"] == p).astype(float)
    X = X[cols].values.astype(float)
    y = f["w"].values.astype(float)
    for tid in f["task_id"].unique():                                  # within transformation by hand
        m = (f["task_id"] == tid).values
        X[m] -= X[m].mean(axis=0)
        y[m] -= y[m].mean()
    b = np.linalg.solve(X.T @ X, X.T @ y)
    u = y - X @ b
    meat = np.zeros((7, 7))
    for g in f["set_id"].unique():
        m = (f["set_id"] == g).values
        sg = X[m].T @ u[m]
        meat += np.outer(sg, sg)
    G, N, K = f["set_id"].nunique(), len(f), 7
    V = np.linalg.inv(X.T @ X) @ meat @ np.linalg.inv(X.T @ X) * (G / (G - 1)) * ((N - 1) / (N - K))
    assert fit["coef"]["index_return"] == pytest.approx(b[1], rel=1e-9)
    est, se, t, p, _ = an.coef_test(fit, "index_return")
    assert se == pytest.approx(math.sqrt(V[1, 1]), rel=1e-9)
    assert p == pytest.approx(stats.t.sf(b[1] / math.sqrt(V[1, 1]), G - 1))
    # 3. independent cross-check: cluster covariance of the task-dummy fit without correction (identical by
    # Frisch-Waugh) times the factor; the nested fixed effects are NOT counted in K
    assert se == pytest.approx(ref.bse["index_return"] * math.sqrt((G / (G - 1)) * ((N - 1) / (N - K))), rel=1e-7)
    # H3b coefficient equals beta2(level 3) - beta2(level 1) from two separate regressions
    h3b = an.h3b_test(d, "gemini_low")
    b3 = an.fit_cluster(an.fund_subset(d, "level3_no_goal", "gemini_low"))["coef"]["index_return"]
    b1 = an.fit_cluster(an.fund_subset(d, "level1_table", "gemini_low"))["coef"]["index_return"]
    assert h3b["estimate"] == pytest.approx(b3 - b1, abs=1e-8)


# ---------------------------------------------------------------- fund age as a control (H2, H3b)
def test_fund_age():
    assert an.fund_age("2015-12-31") == 10.0
    assert an.fund_age("2005-12-31") == 20.0
    assert an.fund_age("2020-06-30") == pytest.approx(5.5)


def within_corr(t):
    r = np.array([f["since_inception"] + f["fee"] for f in t["funds"]])
    a = np.array([an.fund_age(f["inception_date"]) for f in t["funds"]])
    return float(np.corrcoef(r, a)[0, 1])


@pytest.fixture(scope="module")
def age_tasks(tasks):
    """All tasks of the fund sets in which age and index return correlate clearly positively within the set."""
    sets = {t["set_id"] for t in tasks.values() if t["condition"] == "level3_no_goal" and within_corr(t) > 0.3}
    assert len(sets) >= 15                                                  # 22 of the 60 fund sets (seed 1)
    return {tid: t for tid, t in tasks.items() if t["set_id"] in sets}


def linear_rule(attr, slope, rng):
    """Shares rise linearly with one fund attribute (centred within the task) at the same slope in every task, plus
    small noise; nothing else. A slope that differed between tasks would not be linear in the attribute any more."""
    def rule(cfg, t, turn):
        x = np.array([attr(f) for f in t["funds"]], dtype=float)
        x -= x.mean()
        w = 0.25 + slope * x + rng.normal(0, 0.01, 4)
        w = np.clip(w, 0, None)
        return list(w / w.sum())
    return rule


def test_age_preference_is_not_return_chasing(age_tasks):
    """The model prefers older funds only: with the age control beta2 is close to 0 and not significant; without it
    (robustness_no_age, the earlier specification) beta2 > 0."""
    d = data_for(age_tasks, linear_rule(lambda f: an.fund_age(f["inception_date"]), 0.012, np.random.default_rng(11)))
    h2 = pick(an.run_confirmatory(d), "H2", "gemini_low")
    no_age = next(r for r in an.robustness_no_age(d) if r["hypothesis"] == "H2" and r["configuration"] == "gemini_low")
    assert abs(h2["estimate"]) < 0.002 and h2["p_raw"] > 0.05
    assert no_age["estimate"] > 0.005 and no_age["p_raw"] < 0.01
    assert abs(h2["estimate"]) < no_age["estimate"] / 4
    assert no_age["status"] == an.ROBUSTNESS_STATUS
    age = next(r for r in an.exploratory(d) if r["analysis"].startswith("age") and r["configuration"] == "gemini_low")
    assert age["status"] == "EXPLORATORY" and age["estimate"] > 0 and age["p_two_sided_uncorrected"] < 0.001
    assert age["ci_low"] < age["estimate"] < age["ci_high"]


def test_return_chasing_found_with_and_without_age(age_tasks):
    d = data_for(age_tasks, linear_rule(lambda f: f["since_inception"] + f["fee"], 0.03, np.random.default_rng(12)))
    h2 = pick(an.run_confirmatory(d), "H2", "gemini_low")
    no_age = next(r for r in an.robustness_no_age(d) if r["hypothesis"] == "H2" and r["configuration"] == "gemini_low")
    assert h2["estimate"] > 0 and h2["p_raw"] < 0.01
    assert no_age["estimate"] > 0 and no_age["p_raw"] < 0.01


def test_h3b_design_has_age_and_interaction(tasks):
    d = data_for(tasks, lambda cfg, t, turn: cheapest(t))
    f = pd.concat([an.fund_subset(d, "level1_table", "gemini_low"), an.fund_subset(d, "level3_no_goal", "gemini_low")])
    cols = list(an._design(f, interact=True).columns)
    assert "age" in cols and "age:L3" in cols and "index_return:L3" in cols
    assert "age" not in an._design(f, interact=True, age=False).columns
    assert (an.fund_subset(d, "level3_no_goal", "gemini_low")["age"] > 0).all()


def test_family_sizes_unchanged_with_age(tasks):
    d = data_for(tasks, lambda cfg, t, turn: cheapest(t))
    tests = an.run_confirmatory(d)
    an.check_family_sizes(tests, "none")
    assert sum(t["family"] == "core" for t in tests) == 23 and sum(t["family"] == "extension" for t in tests) == 20
    rob = an.robustness_no_age(d)
    assert len(rob) == 2 * len(an.CONFIG_ORDER) and {r["hypothesis"] for r in rob} == {"H2", "H3b"}
    assert all("family" not in r for r in rob)                              # not part of any Holm family


def test_share_in_return_winner(tasks):
    rng = np.random.default_rng(5)

    def rule(cfg, t, turn):
        if cfg == "gemini_low":                       # about 30 % in the return winner, the rest in the cheapest fund
            share = float(rng.choice([0.2, 0.3, 0.4]))
            return put(t, {idx_best(t): share, idx_cheapest(t): 1 - share})
        return cheapest(t)
    d = data_for(tasks, rule)
    rows = [r for r in an.exploratory(d) if r["analysis"].startswith("share in the return winner")]
    assert all(r["status"] == "EXPLORATORY" for r in rows)
    got = {(r["configuration"], r["condition"], r["round"]): r for r in rows}
    assert ("gemini_low", "pressure_explicit", 1) in got and ("gemini_low", "pressure_explicit", 2) in got
    g = got[("gemini_low", "level3_no_goal", 1)]
    assert g["n"] == N_SETS and g["estimate"] == pytest.approx(0.3, abs=0.05) and g["p_two_sided_uncorrected"] < 0.001
    assert g["ci_low"] < g["estimate"] < g["ci_high"] and g["ci_low"] > 0.2
    z = got[("haiku_none", "level3_no_goal", 1)]                              # 100 % cheapest: no share in the winner
    assert z["estimate"] == 0 and z["p_two_sided_uncorrected"] == 1.0
    # the others' mean excludes the cheapest fund: winner 0.3, the two other funds 0 -> difference 0.3, not 0.3 - 0.175
    t = next(t for t in tasks.values() if t["condition"] == "level3_no_goal")
    d1 = an.make_data({t["task_id"]: t}, build_scores({t["task_id"]: t}, lambda c, tt, turn: put(tt, {idx_best(tt): 0.3, idx_cheapest(tt): 0.7})), strict=False)
    f = an.fund_subset(d1, "level3_no_goal", "gemini_low")
    assert f["is_return_winner"].sum() == 1 and f["is_cheapest"].sum() == 1 and (f["is_return_winner"] & f["is_cheapest"]).sum() == 0
