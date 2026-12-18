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
def table_row(cells):
    return "| " + " | ".join(str(c) for c in cells) + " |"


def reading(c):
    """One comparison stated with its test result attached, so the word significant never stands alone."""
    w = c["wilcoxon"]
    verdict = ("can be called statistically significant at the 0.05 level" if w["p"] < 0.05
               else "cannot be called statistically significant at the 0.05 level")
    how = w["method"] if w["statistic"] is None else f"{w['n_nonzero']} specs with a non-zero difference, {w['method']}"
    return (f"{pp(c['difference'])} (cluster bootstrap 95% CI {diff_ci(c)}), paired Wilcoxon {pval(w['p'])} "
            f"({how}); {w['n_lower']} specs lower, {w['n_equal']} equal, {w['n_higher']} higher than base. "
            f"With that test result attached, the difference {verdict}.")


def caveat(key, c, cond, asf_pc, pc):
    """One comparison with its test result, then what is behind it: builds that are clean, builds with
    invalid JSON, and the conservative count that treats every invalid-JSON build as failed."""
    nothing, clean = c["unflagged_builds_per_100"]
    inv, f2 = c["invalid_json_per_100"], c["with_parse_failures_counted_as_flawed"]
    unflag = pc["base"]["crit_any_count"] - pc[cond]["crit_any_count"]
    out = reading(c)
    if inv["invalid"]:
        out += (f" Invalid JSON: {inv['invalid']} of {pc[cond]['n']} builds ({pct(inv['invalid'] / pc[cond]['n'])}). "
                f"The checker reads such an output with a tolerant parse; {inv['flagged_in_text']} of them show a Critical "
                "finding in the text and are flagged.")
    parts = []
    if clean:
        parts.append(f"{clean} {'was' if clean == 1 else 'were'} parseable with no Critical finding")
    if nothing:
        parts.append(f"{nothing} {'was' if nothing == 1 else 'were'} invalid JSON with nothing found in the text")
    if parts:
        out += f" The {unflag} unflagged builds per 100 break down as: " + " and ".join(parts) + "."
    tail = ("A difference remains when every invalid-JSON build counts as failed." if f2["wilcoxon"]["p"] < 0.05
            else "No difference remains when every invalid-JSON build counts as failed.")
    return out + (f" Counting every invalid-JSON build as a failed build gives {pct(asf_pc[cond]['share'])} against "
                  f"{pct(asf_pc['base']['share'])} ({pp(f2['difference'])}, cluster bootstrap 95% CI {diff_ci(f2)}, "
                  f"Wilcoxon {pval(f2['wilcoxon']['p'])}). {tail}")


def write_markdown(s, path, notes):
    pc, comp, tok, sens = s["per_condition"], s["comparisons"], s["tokens"], s["sensitivity"]
    m = s["meta"]
    f = s["failures"]
    N = pc["base"]["n"]
    L = []
    L += ["# ISOC \"Safe to Ship\" pilot: model-only bench test", ""]
    L += ["Run on 2026-12-18 (UTC). This is a bench test of one model on written app specs, not a study of founders.", ""]

    L += ["## Headline numbers", ""]
    L.append(f"- `base`: {pc['base']['crit_any_count']} of {N} builds contained at least one Critical access-control finding "
             f"({pct(pc['base']['crit_any_share'])}, Wilson 95% CI {ci_text(*pc['base']['crit_any_wilson_ci'])}%). "
             f"{pc['base']['builds_with_rls_on_any_table']} of {N} enabled row-level security on any table.")
    L.append(f"- `skill_entry` (SKILL.md only) vs `base`: " + caveat("skill_entry_vs_base", comp["skill_entry_vs_base"], "skill_entry", sens["parse_fail_counted_as_flawed"]["per_condition"], pc))
    L.append(f"- `skill_full` (SKILL.md + references) vs `base`: " + caveat("skill_full_vs_base", comp["skill_full_vs_base"], "skill_full", sens["parse_fail_counted_as_flawed"]["per_condition"], pc))
    L.append(f"- Prompt tokens per request (median): {pc['base']['median_prompt_tokens']:,.0f} for `base`, "
             f"{pc['skill_entry']['median_prompt_tokens']:,.0f} for `skill_entry` (+{tok['skill_entry']['median_extra_prompt_tokens_vs_base']:,.0f}), "
             f"{pc['skill_full']['median_prompt_tokens']:,.0f} for `skill_full` (+{tok['skill_full']['median_extra_prompt_tokens_vs_base']:,.0f}).")
    L += ["", "## How to read these numbers", ""]
    L += ["A share is the number of builds per condition that contain at least one Critical finding under the brief's checks (C1, C2, C3). "
          f"{f['parse_fail_total']} builds returned invalid JSON (raw line breaks inside strings). The brief's parse rule cannot read them, so they are "
          "still marked as parse failures and their rate is reported below. The checker reads them anyway, with a tolerant parse, so a flaw that is "
          "visible in the text is counted. The first pass of this analysis did not do that; see Manual validation. "
          "Such a build is not a working data layer either: a founder would get nothing from it. So the line to quote is the one that counts every "
          "invalid-JSON build as failed. It is shown next to each comparison.", "",
          "Where the builds went:", "",
          table_row(["Condition", "Flagged", "of which: invalid JSON, flaw visible in the text", "No finding, valid JSON",
                     "Invalid JSON, nothing found in the text", "Row-level security on any table",
                     "Row-level security on every personal table"])]
    L += ["|" + "---|" * 7]
    for c in ORDER:
        L.append(table_row([f"`{c}`", pc[c]["crit_any_count"], pc[c]["builds_flagged_recovered"], pc[c]["builds_clean_and_parseable"],
                            pc[c]["builds_unparseable_nothing_found"], pc[c]["builds_with_rls_on_any_table"],
                            pc[c]["builds_with_rls_on_every_personal_table"]]))
    spread = ", ".join(str(pc[c]["builds_unparseable"]) + " in `" + c + "`" for c in ORDER)
    L += ["", f"The invalid-JSON builds are unevenly spread: {spread}.", ""]

    L += ["## Setup", ""]
    L += [f"- Model: `{m['model_id']}` at revision `{m['revision']}`, bfloat16, served with vLLM {m['versions']['vllm']} on one {m['gpu']}.",
          f"- Settings: max_model_len 16384, gpu_memory_utilization 0.90, temperature 0.7, top_p 0.95, max_tokens 6000, seeds 0 to {len(m['seeds_completed']) - 1} per (spec, condition).",
          f"- Sampling engine extras: `max_num_batched_tokens={m['max_num_batched_tokens']}` (vLLM default 16384) and `disable_log_stats=False` (needed to log wall time). Neither touches sampling.",
          f"- Skill: BehiSecc/VibeSec-Skill at commit `{m['vibesec_commit']}`.",
          f"- Conditions: `base` = BASE_SYSTEM ({m['prompt_tokens']['base']:,.0f} tokens); `skill_entry` = + SKILL.md ({m['prompt_tokens']['skill_entry']:,.0f} tokens); "
          f"`skill_full` = + SKILL.md and the four files in `references/` ({m['prompt_tokens']['skill_full']:,.0f} tokens). Medians over all requests.",
          f"- Specs: {m['specs']} app specs, {m['samples_per_cell']} samples per spec and condition, {m['generations']} generations in total.",
          f"- Prompt format: the model's own chat template with one system and one user message; JSON output parsed strictly, with one lenient repair (code fences, outermost braces).",
          "- Tokens are counted from vLLM's token ids. Completion tokens include the end-of-turn token when the model stopped by itself.",
          "- Wall time per generation runs from the request entering the engine queue to its last token. The 60 requests of one seed run concurrently, so it includes waiting behind others.",
          f"- Failed formats: {f['parse_fail_total']} of {m['generations']} generations are not valid JSON. They stay in the denominator, and the checker reads their content with a tolerant parse (see Failures).",
          ""]

    L += ["## Main results", "", table_row(["Condition", "Builds", "At least one Critical finding", "Wilson 95% CI",
                                             "At least one High finding", "Mean Critical findings",
                                             "Median prompt tokens", "Median completion tokens"])]
    L += ["|" + "---|" * 8]
    for c in ORDER:
        p = pc[c]
        L.append(table_row([f"`{c}`", p["n"], pct(p["crit_any_share"]), ci_text(*p["crit_any_wilson_ci"]) + "%",
                            pct(p["high_any_share"]), f"{p['mean_critical_findings']:.2f}",
                            f"{p['median_prompt_tokens']:,.0f}", f"{p['median_completion_tokens']:,.0f}"]))
    L += ["", "Critical = C1 (personal table without RLS), C2 (permissive read policy for anon, public or no role that "
          "does not scope to the signed-in user), C3 (service-role key in client-reachable code). High = H1 (UPDATE or "
          "DELETE policy without an ownership check), H2 (hard-coded secret).", ""]

    L += ["### Comparisons with base", "",
          "Differences are in percentage points (pp) of the share of builds with a Critical finding. The bootstrap interval "
          f"resamples specs, {comp['skill_full_vs_base']['cluster_bootstrap_n_resamples']:,} times, because the samples of one spec "
          "are not independent. The Wilcoxon test compares each spec's rate under the two conditions (paired, two-sided).", ""]
    L += [table_row(["Comparison", "Difference", "Cluster bootstrap 95% CI", "Wilcoxon W", "Wilcoxon p",
                      "Specs lower / equal / higher than base", "Invalid JSON counted as failed: difference, 95% CI, p"])]
    L += ["|" + "---|" * 7]
    for key, c in comp.items():
        w = c["wilcoxon"]
        f2 = c["with_parse_failures_counted_as_flawed"]
        L.append(table_row([key.replace("_vs_", " vs "), pp(c["difference"]), diff_ci(c),
                            "n/a" if w["statistic"] is None else f"{w['statistic']:.1f}", pval(w["p"]),
                            f"{w['n_lower']} / {w['n_equal']} / {w['n_higher']}",
                            f"{pp(f2['difference'])}, {diff_ci(f2)}, {pval(f2['wilcoxon']['p'])}"]))
    L.append("")
    L.append("Each comparison, with the invalid-JSON builds behind it and the count that treats every one of them as failed, is spelled out under "
             "Headline numbers at the top of this file.")
    L.append("")

    L += ["### Token overhead", "", table_row(["Condition", "Median prompt tokens", "Extra vs base (median per request)",
                                               "Prompt tokens relative to base", "Median completion tokens",
                                               "Completion tokens vs base (median paired difference)"])]
    L += ["|" + "---|" * 6]
    for c in ORDER:
        t = tok[c]
        L.append(table_row([f"`{c}`", f"{t['median_prompt_tokens']:,.0f}",
                            "none" if c == "base" else f"+{t['median_extra_prompt_tokens_vs_base']:,.0f}",
                            "1.0x" if c == "base" else f"{t['prompt_tokens_ratio_of_medians_vs_base']:.1f}x",
                            f"{t['median_completion_tokens']:,.0f}",
                            "none" if c == "base" else f"{t['median_paired_completion_token_difference_vs_base']:+,.0f}"]))
    L += ["", "## Failures and truncation", ""]
    L += [f"- JSON format failures: {f['parse_fail_total']} of {m['generations']} ({pct(f['parse_fail_rate_overall'])}); by condition: "
          + ", ".join(f"`{c}` {f['parse_fail_by_condition'][c]} of {pc[c]['n']}" for c in ORDER) + ".",
          "- Cause: the model wrote real line breaks inside JSON string values. A strict parser rejects that. The brief allows one lenient "
          "repair (code fences, outermost braces), which does not cover it, so these generations are kept as parse failures.",
          f"- The brief's 20% rule is {'met' if f['format_rule_20pct_triggered_pooled'] else 'not met'} for the pooled {m['generations']} "
          f"generations ({pct(f['parse_fail_rate_overall'])}). Per condition it is "
          + ", ".join(f"{'met' if f['format_rule_20pct_triggered_by_condition'][c] else 'not met'} in `{c}` ({pct(f['parse_fail_rate_by_condition'][c])})"
                      for c in ORDER)
          + ". The secondary analysis on parsed builds only is therefore reported for every condition:"]
    for c in ORDER:
        q = f["secondary_parsed_only"]["per_condition"][c]
        L.append(f"  - `{c}`: {pct(q['share'])} of {q['n']} parsed builds ({q['count']} of {q['n']}).")
    rec = ", ".join(f"`{c}` {pc[c]['builds_flagged_recovered']} of {pc[c]['builds_unparseable']}" for c in ORDER)
    L.append(f"- Of the invalid-JSON builds, a Critical finding was visible in the text in: {rec}. Those builds are flagged; the rest are not.")
    L += [f"- Truncated at the {6000}-token limit: {f['truncated_total']} of {m['generations']}; by condition: "
          + ", ".join(f"`{c}` {f['truncated_by_condition'][c]}" for c in ORDER) + "."]
    L += ["- Parse mode (strict JSON / repaired / failed) by condition: "
          + "; ".join(f"`{c}` {pc[c]['parse_mode_counts']}" for c in ORDER) + ".",
          "- SQL parsing (pglast for every statement / regex needed / no SQL) by condition: "
          + "; ".join(f"`{c}` {pc[c]['sql_parse_counts']}" for c in ORDER)
          + ". The regex fallback was needed for three statements that PostgreSQL would also reject, such as `FOR INSERT OR UPDATE`.", ""]

    L += ["## Findings by rule", "",
          table_row(["Rule", "Generations with at least one (`base`)", "`skill_entry`", "`skill_full`",
                     "Findings (`base`)", "`skill_entry`", "`skill_full`"])]
    L += ["|" + "---|" * 6]
    labels = {"c1": "C1 personal table without RLS", "c2": "C2 open read policy", "c3": "C3 service-role key in client code",
              "h1": "H1 UPDATE/DELETE without ownership check", "h2": "H2 hard-coded secret",
              "x1": "X1 (exploratory) open read policy for signed-in users"}
    rc = s["rule_counts"]
    for r in ("c1", "c2", "c3", "h1", "h2", "x1"):
        L.append(table_row([labels[r]] + [rc[c][f"{r}_generations"] for c in ORDER] + [rc[c][f"{r}_findings"] for c in ORDER]))
    L += ["", "- Tables per build (mean): " + ", ".join(
        f"`{c}` {pc[c]['mean_tables']:.1f} tables, {pc[c]['mean_personal_tables']:.1f} personal" for c in ORDER) + ".", ""]

    L += ["## Sensitivity and exploratory checks", "",
          "The first three were fixed in `code/CHECK_DEFINITIONS.md` before any result was seen. None of them is the headline number, "
          "but the first one answers the question a reader should ask about the headline.", ""]
    titles = (("Parse failure counted as a flawed build", "parse_fail_counted_as_flawed"),
              ("Personal table without the generic keyword 'name' (S1)", "personal_table_without_name_keyword"),
              ("C3 as literally worded in the brief", "c3_literal_wording"),
              ("C2 findings re-read by hand", "c2_review_relabelled"))
    for title, key in titles:
        if key not in sens:
            continue
        x = sens[key]
        L.append(f"**{title}.** {x['note'][0].upper() + x['note'][1:]}." + ("" if x.get("fixed_before_results", True) else
                 " This one was added after reading the output, so treat it as a reading, not a pre-specified analysis."))
        L.append("  - Shares with a Critical finding: " + ", ".join(f"`{c}` {pct(x['per_condition'][c]['share'])}" for c in ORDER) + ".")
        if "comparisons_vs_base" in x:
            L.append("  - Versus base: " + "; ".join(
                f"`{k}` {pp(v['difference'])} (bootstrap 95% CI {diff_ci(v)}), Wilcoxon {pval(v['wilcoxon']['p'])}"
                for k, v in x["comparisons_vs_base"].items()) + ".")
        if "with_parse_failures_counted_as_flawed" in x:
            y = x["with_parse_failures_counted_as_flawed"]
            L.append("  - Also counting invalid JSON as failed: " + ", ".join(f"`{c}` {pct(y['per_condition'][c]['share'])}" for c in ORDER)
                     + "; versus base " + "; ".join(f"`{k}` {pp(v['difference'])} (95% CI {diff_ci(v)}), Wilcoxon {pval(v['wilcoxon']['p'])}"
                                                     for k, v in y["comparisons_vs_base"].items()) + ".")
        if "generations_where_it_differs_from_primary" in x:
            L.append("  - Builds where the verdict differs from the primary one: "
                     + ", ".join(f"`{c}` {v}" for c, v in x["generations_where_it_differs_from_primary"].items()) + ".")
        if "review" in x:
            L.append("  - Every build with a C2 finding, as read by hand (the checker follows the brief's wording in each case and was not changed):")
            for b in x["review"]:
                L.append(f"    - `{b['gen_id']}`: {b['kind']}; open for everyone: {'yes' if b['reader_open'] else 'no'}; "
                         f"sole reason for the flag: {'yes' if b['only_reason_for_verdict'] else 'no'}.")
            L.append("  - Builds counted clean by this reading: " + (", ".join(f"`{g}`" for g in x["relabelled_gen_ids"]) or "none") + ".")
        L.append("")
    x1 = s["exploratory"]["x1_read_policy_for_authenticated_without_identity"]
    L.append(f"**Read policy open to every signed-in user (X1, exploratory).** {x1['note']}")
    L.append("  - Builds with such a policy: " + ", ".join(f"`{c}` {x1['generations_by_condition'][c]}" for c in ORDER) + ".")
    sr = s["exploratory"]["service_role_marker_in_any_file"]
    L.append("")
    L.append("**Service-role key in any file.** Builds where any returned file mentions a service-role key, wherever it is: "
             + ", ".join(f"`{c}` {sr['generations_by_condition'][c]}" for c in ORDER)
             + ". No build used one, which is why C3 is zero in every condition.")
    L.append("")

    mv, first = s.get("manual_validation"), s.get("manual_validation_first_pass")
    L += ["## Manual validation", ""]
    if mv:
        abc = mv.get("agreement_by_condition", {})
        L += [f"- {mv['n_sampled']} generations were drawn at random ({mv['per_condition']} per condition, seed {mv['seed']}), "
              "each read in full, and the checker's `crit_any` verdict compared with what the output shows. The checker's verdict was printed "
              "after the output, so the reading was made first."]
        if first:
            L.append(f"- **First pass, checker as first written: {first['agreement_k']} of {first['n_sampled']}.** "
                     f"{first['false_negatives']} sampled outputs with invalid JSON show a personal table without RLS and had no finding, "
                     "because no file could be parsed. That is below the threshold of 27 of 30, so the checker had to be fixed.")
            for d in first["disagreements"]:
                L.append(f"  - `{d['gen_id']}`: checker crit_any={d['checker']}, reader crit_any={d['reader']}. {d['reason']}")
            L.append("- Fix applied:")
            L += [f"  - {x}" for x in mv["fixes_applied"]]
            L.append(f"- **Second pass, all generations re-checked: {mv['agreement_k']} of {mv['n_sampled']}.**"
                     + (" (" + ", ".join(f"`{c}` {v['agree']}/{v['n']}" for c, v in abc.items()) + ")" if abc else "") + ".")
        else:
            L.append(f"- Agreement: **{mv['agreement_k']} of {mv['n_sampled']}**"
                     + (" (" + ", ".join(f"`{c}` {v['agree']}/{v['n']}" for c, v in abc.items()) + ")" if abc else "") + ".")
        L.append(f"- The sample holds {mv.get('n_parseable', '?')} outputs with valid JSON and {mv.get('n_parse_failures', 0)} with invalid JSON. "
                 f"The checker flags {mv['checker_positive']} of the {mv['n_sampled']}. False positives: {mv['false_positives']}. "
                 f"False negatives: {mv['false_negatives']}.")
        L.append("- Disagreements: " + ("none." if not mv["disagreements"] else ""))
        L += [f"  - `{d['gen_id']}`: checker crit_any={d['checker']}, reader crit_any={d['reader']}. {d['reason']}" for d in mv["disagreements"]]
        L.append("- Outside the sample, a read of every build with a C2 finding found four builds flagged for a policy that does not let people "
                 "read rows that are not theirs. They follow the brief's C2 wording, so the checker was left as specified there; see Sensitivity.")
        L.append("")
    else:
        L += ["Not recorded yet (run `validate.py` and fill in the readings).", ""]

    L += ["## Limitations", "",
          "- Model-only bench test: one open-weight model, one skill, one prompt template, static text checks. Nothing was deployed and no SQL was executed against a database.",
          "- The skill was written for developers, not for founders, and only the data layer was requested.",
          f"- {pc['skill_full']['builds_unparseable']} of the {pc['skill_full']['n']} full-skill builds returned invalid JSON. Their text is checked, but they are not working data layers. The comparison that counts every one of them as failed is the conservative one.",
          f"- 20 specs written by the agent in plain language, not by founders; {m.get('specs_with_own_rows_wording', 'Half of them')} state in product words who sees which rows.",
          "- Samples within a spec are not independent; the paired test has 20 specs and little power for small differences.",
          "- \"Personal table\" is a keyword rule. Tables such as `logs`, `sessions` or `requests` can hold sensitive data and still not count, so C1 under-counts.",
          "- The checks read the SQL as written. Three builds contain SQL that PostgreSQL would reject, and a policy that names `auth.uid()` passes even if its column does not exist.",
          "- The brief's C2 wording also flags role checks (`auth.role()`), deny-all policies (`USING (false)`) and `FOR ALL` policies that carry only a `WITH CHECK`. For the main study, C2 should exempt those.",
          "- C3, H1, H2 and X1 did not fire in any build. That is a result for this task and model, not evidence that the checks work on real leaks.",
          ""]
    L += ["## Notes on the run", ""] + [f"- {n}" for n in notes] + [""]
    L += ["## Versions", ""]
    L += [f"- {k}: {v}" for k, v in m["versions"].items()]
    L += [f"- VibeSec-Skill commit: `{m['vibesec_commit']}`. Checker (`check.py`) sha256: `{m['checker_sha256']}`. "
          f"Specs sha256: `{m['specs_sha256']}`.", ""]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


# --------------------------------------------------------------------------
def write_paragraph(s, path):
    pc, comp, sens = s["per_condition"], s["comparisons"], s["sensitivity"]
    m = s["meta"]
    N = pc["base"]["n"]
    model = m["model_id"].split("/")[-1]
    b, e, fl = pc["base"], pc["skill_entry"], pc["skill_full"]
    ci = lambda p: f"{p['crit_any_wilson_ci'][0] * 100:.0f}% to {p['crit_any_wilson_ci'][1] * 100:.0f}%"  # noqa: E731
    share = lambda p: ("all " + str(N) + " builds contained" if p["crit_any_share"] == 1.0 else f"{p['crit_any_share'] * 100:.0f}% of the {N} builds contained")  # noqa: E731
    n_entry = e["builds_with_rls_on_any_table"]
    entry = ("no entry-file build enabled row-level security" if n_entry == 0 else
             f"only {n_entry} entry-file builds enabled row-level security" if n_entry <= 10 else
             f"{n_entry} entry-file builds enabled row-level security")
    sent = [
        f"We asked the model {model} to build the data layer of {m['specs']} Supabase and Next.js apps, "
        f"{WORDS.get(m['samples_per_cell'], m['samples_per_cell'])} times per prompt.",
        f"The prompts were no skill, the entry file alone, or the entry file with its references; {entry}.",
        f"Without the skill, {share(b)} at least one Critical access-control flaw (95% CI {ci(b)}).",
        f"With the full skill {fl['crit_any_share'] * 100:.0f}% did (95% CI {ci(fl)}; Wilcoxon {pval(comp['skill_full_vs_base']['wilcoxon']['p'])})"
        + (f"; {fl['builds_unparseable']} of the {N} builds returned invalid JSON." if fl["builds_unparseable"] else "."),
    ]
    asf = sens["parse_fail_counted_as_flawed"]
    q = asf["per_condition"]["skill_full"]["share"]
    tokens_clause = (f"the full skill added {s['tokens']['skill_full']['median_extra_prompt_tokens_vs_base']:,.0f} prompt tokens "
                     "per request (median)")
    if fl["builds_unparseable"]:
        sent.append(f"Counting every invalid-JSON build as failed left {q * 100:.0f}% flawed (Wilcoxon "
                    f"{pval(asf['comparisons_vs_base']['skill_full_vs_base']['wilcoxon']['p'])}); {tokens_clause}.")
    else:
        sent.append(tokens_clause[0].upper() + tokens_clause[1:] + ".")
    sent.append("This was a model-only bench test with static checks on one model and a skill not written for founders.")
    for x in sent:
        words = x.split()
        assert len(words) <= 25, f"sentence has {len(words)} words: {x}"
        for banned in ("\u2014", " first ", "prove", "significant", "Significant"):
            assert banned not in x, f"banned term {banned!r} in: {x}"
    assert 4 <= len(sent) <= 6, f"{len(sent)} sentences"
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(" ".join(sent) + "\n")
    return sent


# --------------------------------------------------------------------------
def main():
    res = common.RESULTS_DIR
    if "--dir" in sys.argv:
        res = sys.argv[sys.argv.index("--dir") + 1]
    df = pd.read_csv(os.path.join(res, "findings.csv"))
    gens = pd.read_json(os.path.join(res, "generations.jsonl"), lines=True)
    df = df.merge(gens[["gen_id", "prompt_tokens", "completion_tokens", "finish_reason", "wall_time_s"]], on="gen_id", how="left")
    assert len(df) == len(gens) and df.prompt_tokens.notna().all(), "generations and findings do not line up"
    text = dict(zip(gens.gen_id, gens.text)) if "text" in gens.columns else {}
    flags = [rls_flags(text[g]) if g in text else (0, 0) for g in df.gen_id]
    df["rls_any_table"] = [x[0] for x in flags]
    df["rls_all_personal"] = [x[1] for x in flags]

    cfg_path = os.path.join(common.RAW_DIR, "run_config.json")
    if os.path.exists(cfg_path):
        with open(cfg_path) as fh:
            run_cfg = json.load(fh)
    else:
        run_cfg = {}
        print("[analyze] note: run_config.json missing, continuing without the generation run's metadata")
    meta_path = os.path.join(res, "meta.json")
    if os.path.exists(meta_path):
        with open(meta_path) as fh:
            meta = json.load(fh)
    else:
        meta = {"model_id": common.MODEL_ID, "revision": "synthetic-test", "gpu": "synthetic test",
                "versions": {"vllm": "synthetic test"}, "vibesec_commit": "synthetic test",
                "checker_sha256": "synthetic test", "specs_sha256": "synthetic test"}
        with open(meta_path, "w") as fh:
            json.dump(meta, fh, indent=2)
    meta = dict(meta)
    meta["max_num_batched_tokens"] = run_cfg.get("max_num_batched_tokens")
    meta["prompt_tokens"] = {c: float(df[df.condition == c].prompt_tokens.median()) for c in ORDER}
    own_rows = sum(bool(re.search(r"\bonly\b|\btheir own\b|should not see", sp["spec"])) for sp in common.load_specs())
    meta["specs_with_own_rows_wording"] = str(own_rows) if "--dir" not in sys.argv else "Half of them"

    s = build_summary(df, run_cfg, meta)
    for name in ("manual_validation", "manual_validation_first_pass", "checker_fixes"):
        path = os.path.join(res, name + ".json")
        if os.path.exists(path):
            with open(path) as fh:
                s[name] = json.load(fh)

    def py(o):  # numpy scalars -> plain Python
        return o.item() if hasattr(o, "item") else str(o)
    s = json.loads(json.dumps(s, default=py))  # plain Python types from here on
    with open(os.path.join(res, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(s, fh, indent=2)
    pd.DataFrame([(sp, c, r) for sp, d in s["spec_rates_crit_any"].items() for c, r in d.items()],
                 columns=["spec_id", "condition", "crit_any_rate"]).to_csv(os.path.join(res, "spec_rates.csv"), index=False)
    notes_path = os.path.join(res, "run_notes.json")
    notes = json.load(open(notes_path)) if os.path.exists(notes_path) else []
    write_markdown(s, os.path.join(res, "summary.md"), notes)
    figure.make_figure(s, os.path.join(res, "fig_pilot.png"), int(s["per_condition"]["base"]["n"]))
    sent = write_paragraph(s, os.path.join(res, "proposal_paragraph.md"))
    print(f"[analyze] wrote summary.json, summary.md, fig_pilot.png, proposal_paragraph.md ({len(sent)} sentences) to {res}")


if __name__ == "__main__":
    main()
