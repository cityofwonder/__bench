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
