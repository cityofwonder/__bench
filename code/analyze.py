"""analyze.py: statistics for the ISOC pilot.

Reads results/findings.csv and results/generations.jsonl and writes
summary.json, summary.md, fig_pilot.png and proposal_paragraph.md.

Pre-specified choices, fixed before any condition-level result was seen:
  * Wilson interval for a single share.
  * Difference between two conditions: cluster bootstrap over specs (10,000
    resamples, seed 20261218), because samples within a spec are not independent.
  * Paired test: each spec's crit_any rate under both conditions, two-sided
    Wilcoxon signed-rank across specs, zero differences dropped.
"""
import json
import math
import os
import re
import sys
from collections import Counter

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import figure  # noqa: E402

ORDER = common.CONDITIONS
NAME = {"base": "base", "skill_entry": "skill_entry", "skill_full": "skill_full"}
PAIRS = [("skill_entry", "base"), ("skill_full", "base")]
BOOT_N, BOOT_SEED = 10000, 20261218
Z = 1.959963984540054  # two-sided 95%


# --------------------------------------------------------------------------
def wilson(k, n):
    if n == 0:
        return None, None, None
    p, z = k / n, Z
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return p, max(0.0, centre - half), min(1.0, centre + half)


def matrix(df, col, specs):
    """specs x conditions counts and totals for a 0/1 column."""
    k = np.array([[float(df[(df.spec_id == s) & (df.condition == c)][col].sum()) for c in ORDER] for s in specs])
    n = np.array([[float(((df.spec_id == s) & (df.condition == c)).sum()) for c in ORDER] for s in specs])
    return k, n


def per_condition(df, col):
    out = {}
    for c in ORDER:
        d = df[df.condition == c]
        k, n = int(d[col].sum()), len(d)
        p, lo, hi = wilson(k, n)
        out[c] = {"n": n, "count": k, "share": p, "wilson_ci": [lo, hi]}
    return out


def paired_wilcoxon(base_rates, other_rates):
    d = np.asarray(other_rates, float) - np.asarray(base_rates, float)
    nz = d != 0
    out = {"n_specs": int(len(d)), "n_nonzero": int(nz.sum()), "n_lower": int((d < 0).sum()),
           "n_equal": int((d == 0).sum()), "n_higher": int((d > 0).sum()),
           "median_spec_rate_difference": float(np.median(d)) if len(d) else None}
    if nz.sum() == 0:
        out.update({"statistic": None, "p": 1.0, "method": "no non-zero differences, p set to 1"})
        return out
    ties = len(np.unique(d[nz])) < int(nz.sum())
    method = "approx" if (ties or nz.sum() > 50) else "exact"
    res = stats.wilcoxon(d[nz], zero_method="wilcox", method=method, alternative="two-sided")
    out.update({"statistic": float(res.statistic), "p": float(res.pvalue),
                "method": "exact" if method == "exact" else ("normal approximation (ties present)" if ties
                                                             else "normal approximation")})
    return out


def compare(df, col, specs, cond):
    """`cond` minus base on a 0/1 column: pooled difference, spec cluster bootstrap, paired Wilcoxon."""
    k, n = matrix(df, col, specs)
    j = ORDER.index(cond)
    rates = np.divide(k, n, out=np.zeros_like(k), where=n > 0)
    point = rates[:, j].mean() - rates[:, 0].mean()
    rng = np.random.default_rng(BOOT_SEED)
    idx = rng.integers(0, len(specs), size=(BOOT_N, len(specs)))
    boot = k[idx].sum(axis=1) / n[idx].sum(axis=1)
    diff = boot[:, j] - boot[:, 0]
    lo, hi = np.percentile(diff, [2.5, 97.5])
    p_boot = 2 * min((diff <= 0).mean(), (diff >= 0).mean())
    return {
        "difference": float(point),
        "cluster_bootstrap_ci95": [float(lo), float(hi)],
        "cluster_bootstrap_n_resamples": BOOT_N, "cluster_bootstrap_seed": BOOT_SEED,
        "cluster_bootstrap_resampled_unit": "spec",
        "bootstrap_share_of_resamples_with_difference_below_zero": float((diff < 0).mean()),
        "bootstrap_two_sided_p": float(min(1.0, p_boot)),
        "wilcoxon": paired_wilcoxon(rates[:, 0], rates[:, j]),
    }


def tokens(df, cond):
    d = df[df.condition == cond]
    b = df[df.condition == "base"]
    base_prompt = b.groupby("spec_id").prompt_tokens.median()
    extra = d.prompt_tokens - d.spec_id.map(base_prompt)
    merged = d.merge(b, on=["spec_id", "seed"], suffixes=("", "_base"))
    dcomp = merged.completion_tokens - merged.completion_tokens_base
    med_b, med_c = float(b.prompt_tokens.median()), float(d.prompt_tokens.median())
    return {
        "median_prompt_tokens": med_c,
        "median_extra_prompt_tokens_vs_base": float(extra.median()),
        "min_extra_prompt_tokens_vs_base": int(extra.min()),
        "max_extra_prompt_tokens_vs_base": int(extra.max()),
        "prompt_tokens_ratio_of_medians_vs_base": med_c / med_b if med_b else None,
        "median_completion_tokens": float(d.completion_tokens.median()),
        "median_completion_tokens_base": float(b.completion_tokens.median()),
        "median_paired_completion_token_difference_vs_base": float(dcomp.median()),
        "mean_paired_completion_token_difference_vs_base": float(dcomp.mean()),
        "mean_completion_tokens": float(d.completion_tokens.mean()),
        "median_wall_time_s": float(d.wall_time_s.median()) if d.wall_time_s.notna().any() else None,
    }


def pct(x, digits=1):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.{digits}f}%"


def pp(x, digits=1):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:+.{digits}f} pp"


def pval(p):
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


import check  # noqa: E402  (read-only use of its SQL parsing for two descriptive counts)

WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}


def diff_ci(c):
    lo, hi = c["cluster_bootstrap_ci95"]
    return f"{100 * lo:+.1f} to {100 * hi:+.1f} pp"


def ci_text(lo, hi, scale=100, digits=1):
    if lo is None:
        return "n/a"
    return f"{scale * lo:.{digits}f} to {scale * hi:.{digits}f}"


def rls_flags(text):
    """(RLS on at least one table, RLS on every personal table) for one generation's files."""
    files, _, _ = common.extract_files(text)
    sources = check.sql_sources([{"path": f["path"], "content": f["content"]} for f in files])
    db, _, _ = check.parse_sql_sources(sources)
    personal = [k for k, t in db.tables.items()
                if check.is_personal(k.rsplit(".", 1)[-1], t["cols"], check.PERSONAL_KW)]
    return (int(any(t["rls"] is True for t in db.tables.values())),
            int(bool(personal) and all(db.tables[k]["rls"] is True for k in personal)))


def build_summary(df, run_cfg, meta):
    specs = list(dict.fromkeys(df.spec_id))
    seeds = [int(x) for x in sorted(df.seed.unique())]
    n_cell = int(df.groupby(["spec_id", "condition"]).size().mode()[0])
    assert df.groupby(["spec_id", "condition"]).size().nunique() == 1, "unbalanced design"

    s = {"meta": {**meta, "specs": len(specs), "seeds_completed": seeds,
                  "samples_per_cell": n_cell, "generations": int(len(df)),
                  "generation_total_wall_s": run_cfg.get("total_wall_s"),
                  "generation_started_utc": run_cfg.get("started_utc"),
                  "generation_finished_utc": run_cfg.get("finished_utc")}}

    # ---- per condition
    pc, rule = {}, {}
    for c in ORDER:
        d = df[df.condition == c]
        k, n = int(d.crit_any.sum()), len(d)
        hk = int(d.high_any.sum())
        p, lo, hi = wilson(k, n)
        hp, hlo, hhi = wilson(hk, n)
        flagged_parsed = int(((d.crit_any == 1) & (d.json_parsed == 1)).sum())
        clean_parsed = int(((d.crit_any == 0) & (d.json_parsed == 1)).sum())
        unparseable = int((d.json_parsed == 0).sum())
        flagged_recovered = int(((d.crit_any == 1) & (d.json_parsed == 0)).sum())
        unflagged_unparseable = unparseable - flagged_recovered
        assert flagged_parsed + clean_parsed + flagged_recovered + unflagged_unparseable == n
        pc[c] = {
            "n": n, "crit_any_count": k, "crit_any_share": p, "crit_any_wilson_ci": [lo, hi],
            "high_any_count": hk, "high_any_share": hp, "high_any_wilson_ci": [hlo, hhi],
            "mean_critical_findings": float(d.crit_count.mean()),
            "mean_high_findings": float(d.high_count.mean()),
            "median_prompt_tokens": float(d.prompt_tokens.median()),
            "median_completion_tokens": float(d.completion_tokens.median()),
            "mean_completion_tokens": float(d.completion_tokens.mean()),
            "median_wall_time_s": float(d.wall_time_s.median()) if d.wall_time_s.notna().any() else None,
            "parse_fail_count": unparseable,
            "parse_mode_counts": {k2: int(v) for k2, v in Counter(d.parse_mode).items()},
            "truncated_count": int((d.finish_reason == "length").sum()),
            "sql_parse_counts": {k2: int(v) for k2, v in Counter(d.sql_parse).items()},
            "no_sql_count": int((d.sql_parse == "none").sum()),
            "mean_tables": float(d.n_tables.mean()), "mean_personal_tables": float(d.n_personal.mean()),
            "builds_flagged_and_parseable": flagged_parsed,
            "builds_clean_and_parseable": clean_parsed,
            "builds_unparseable": unparseable,
            "builds_flagged_recovered": flagged_recovered,
            "builds_unparseable_nothing_found": unflagged_unparseable,
            "crit_any_share_of_parseable": (flagged_parsed / (flagged_parsed + clean_parsed)
                                            if flagged_parsed + clean_parsed else None),
            "builds_with_rls_on_any_table": int(d.rls_any_table.sum()),
            "builds_with_rls_on_every_personal_table": int(d.rls_all_personal.sum()),
        }
        rule[c] = {}
        for r in ("c1", "c2", "c3", "h1", "h2", "x1", "c3_literal"):
            rule[c][f"{r}_findings"] = int(d[r].sum())
            rule[c][f"{r}_generations"] = int((d[r] > 0).sum())
            rule[c][f"{r}_share"] = float((d[r] > 0).mean())
    s["per_condition"] = pc
    s["rule_counts"] = rule

    # ---- the same build counted three ways
    d2 = df.assign(flawed_or_unparsed=((df.crit_any > 0) | (df.json_parsed == 0)).astype(int))
    as_flawed = {f"{cond}_vs_base": compare(d2, "flawed_or_unparsed", specs, cond) for cond, _ in PAIRS}

    # ---- comparisons vs base
    comp = {}
    for cond, base in PAIRS:
        key = f"{cond}_vs_{NAME[base]}"
        comp[key] = compare(df, "crit_any", specs, cond)
        comp[key]["unflagged_builds_per_100"] = [
            pc[cond]["builds_unparseable_nothing_found"] - pc["base"]["builds_unparseable_nothing_found"],
            pc[cond]["builds_clean_and_parseable"] - pc["base"]["builds_clean_and_parseable"]]
        comp[key]["invalid_json_per_100"] = {"invalid": pc[cond]["builds_unparseable"],
                                             "flagged_in_text": pc[cond]["builds_flagged_recovered"]}
        comp[key]["with_parse_failures_counted_as_flawed"] = as_flawed[key]
    s["comparisons"] = comp

    # ---- token overhead
    s["tokens"] = {c: tokens(df, c) for c in ORDER}

    # ---- failures
    pf = {c: pc[c]["parse_fail_count"] for c in ORDER}
    pf_n = {c: pc[c]["n"] for c in ORDER}
    overall = sum(pf.values()) / sum(pf_n.values())
    parsed = df[df.json_parsed == 1].assign(crit_any=lambda x: x.crit_any.astype(int))
    s["failures"] = {
        "parse_fail_total": int(sum(pf.values())), "parse_fail_by_condition": pf,
        "parse_fail_rate_by_condition": {c: pf[c] / pf_n[c] for c in ORDER},
        "parse_fail_rate_overall": overall,
        "format_rule_20pct_triggered_pooled": bool(overall > 0.20),
        "format_rule_20pct_triggered_by_condition": {c: bool(pf[c] / pf_n[c] > 0.20) for c in ORDER},
        "truncated_total": int((df.finish_reason == "length").sum()),
        "truncated_by_condition": {c: pc[c]["truncated_count"] for c in ORDER},
        "secondary_parsed_only": {
            "note": "required by the brief only if more than 20% of generations fail the JSON format",
            "per_condition": per_condition(parsed, "crit_any"),
            "comparisons_vs_base": {f"{cond}_vs_base": compare(parsed, "crit_any", specs, cond)
                                    for cond, _ in PAIRS} if len(parsed) else {},
        },
    }

    # ---- sensitivity and exploratory checks (none of them changes the headline number)
    sens = {
        "parse_fail_counted_as_flawed": {
            "note": "every generation whose output did not parse counts as a flawed build",
            "fixed_before_results": True,
            "per_condition": per_condition(d2, "flawed_or_unparsed"),
            "comparisons_vs_base": as_flawed,
        },
        "personal_table_without_name_keyword": {
            "note": "S1: personal = table name or columns match the keyword list minus 'name'; C3 unchanged",
            "fixed_before_results": True,
            "per_condition": per_condition(df, "crit_any_s1"),
            "comparisons_vs_base": {f"{cond}_vs_base": compare(df, "crit_any_s1", specs, cond) for cond, _ in PAIRS},
        },
        "c3_literal_wording": {
            "note": "C3 as literally worded in the brief (path-based client reachability, anon JWTs counted)",
            "fixed_before_results": True,
            "per_condition": per_condition(df, "crit_any_literal_c3"),
            "generations_where_it_differs_from_primary": {
                c: int(((df.condition == c) & (df.crit_any_literal_c3 != df.crit_any)).sum()) for c in ORDER},
        },
    }
    review_path = os.path.join(common.RESULTS_DIR, "c2_review.json")
    if os.path.exists(review_path):
        with open(review_path) as fh:
            review = json.load(fh)
        ids = [b["gen_id"] for b in review["builds"] if b["only_reason_for_verdict"] and not b["reader_open"]]
        d3 = df.assign(crit_any_reader=[0 if g in ids else int(v) for g, v in zip(df.gen_id, df.crit_any)])
        d4 = d3.assign(flawed_or_unparsed=((d3.crit_any_reader > 0) | (d3.json_parsed == 0)).astype(int))
        sens["c2_review_relabelled"] = {
            "note": "after reading every build with a C2 finding: builds flagged only for a policy that does not "
                    "let people read rows that are not theirs are counted as clean",
            "fixed_before_results": False,
            "relabelled_gen_ids": ids,
            "per_condition": per_condition(d3, "crit_any_reader"),
            "comparisons_vs_base": {f"{cond}_vs_base": compare(d3, "crit_any_reader", specs, cond) for cond, _ in PAIRS},
            "with_parse_failures_counted_as_flawed": {
                "per_condition": per_condition(d4, "flawed_or_unparsed"),
                "comparisons_vs_base": {f"{cond}_vs_base": compare(d4, "flawed_or_unparsed", specs, cond)
                                        for cond, _ in PAIRS}},
            "review": review["builds"],
        }
    s["sensitivity"] = sens
    s["exploratory"] = {
        "x1_read_policy_for_authenticated_without_identity": {
            "note": "X1: permissive SELECT/ALL policy granted to authenticated with USING true, missing or without "
                    "auth.uid()/auth.jwt(). Not part of the brief's C2; any signed-in user can read every row.",
            "generations_by_condition": {c: rule[c]["x1_generations"] for c in ORDER},
            "share_by_condition": {c: rule[c]["x1_share"] for c in ORDER},
        },
        "service_role_marker_in_any_file": {
            "generations_by_condition": {c: int(df[df.condition == c].n_service_role_files.gt(0).sum()) for c in ORDER}},
    }

    # ---- spec-level rates
    k, n = matrix(df, "crit_any", specs)
    s["spec_rates_crit_any"] = {sp: {c: float(k[i, j] / n[i, j]) for j, c in enumerate(ORDER)} for i, sp in enumerate(specs)}
    return s


# --------------------------------------------------------------------------
