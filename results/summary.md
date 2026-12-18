# ISOC "Safe to Ship" pilot: model-only bench test

Run on 2026-12-18 (UTC). This is a bench test of one model on written app specs, not a study of founders.

## Headline numbers

- `base`: 100 of 100 builds contained at least one Critical access-control finding (100.0%, Wilson 95% CI 96.3 to 100.0%). 2 of 100 enabled row-level security on any table.
- `skill_entry` (SKILL.md only) vs `base`: -2.0 pp (cluster bootstrap 95% CI -5.0 to +0.0 pp), paired Wilcoxon p = 0.157 (2 specs with a non-zero difference, normal approximation (ties present)); 2 specs lower, 18 equal, 0 higher than base. With that test result attached, the difference cannot be called statistically significant at the 0.05 level. Invalid JSON: 7 of 100 builds (7.0%). The checker reads such an output with a tolerant parse; 6 of them show a Critical finding in the text and are flagged. The 2 unflagged builds per 100 break down as: 1 was parseable with no Critical finding and 1 was invalid JSON with nothing found in the text. Counting every invalid-JSON build as a failed build gives 99.0% against 100.0% (-1.0 pp, cluster bootstrap 95% CI -3.0 to +0.0 pp, Wilcoxon p = 1.000). No difference remains when every invalid-JSON build counts as failed.
- `skill_full` (SKILL.md + references) vs `base`: -10.0 pp (cluster bootstrap 95% CI -15.0 to -5.0 pp), paired Wilcoxon p = 0.004 (9 specs with a non-zero difference, normal approximation (ties present)); 9 specs lower, 11 equal, 0 higher than base. With that test result attached, the difference can be called statistically significant at the 0.05 level. Invalid JSON: 23 of 100 builds (23.0%). The checker reads such an output with a tolerant parse; 20 of them show a Critical finding in the text and are flagged. The 10 unflagged builds per 100 break down as: 7 were parseable with no Critical finding and 3 were invalid JSON with nothing found in the text. Counting every invalid-JSON build as a failed build gives 93.0% against 100.0% (-7.0 pp, cluster bootstrap 95% CI -11.0 to -3.0 pp, Wilcoxon p = 0.008). A difference remains when every invalid-JSON build counts as failed.
- Prompt tokens per request (median): 195 for `base`, 1,258 for `skill_entry` (+1,063), 6,730 for `skill_full` (+6,535).

## How to read these numbers

A share is the number of builds per condition that contain at least one Critical finding under the brief's checks (C1, C2, C3). 30 builds returned invalid JSON (raw line breaks inside strings). The brief's parse rule cannot read them, so they are still marked as parse failures and their rate is reported below. The checker reads them anyway, with a tolerant parse, so a flaw that is visible in the text is counted. The first pass of this analysis did not do that; see Manual validation. Such a build is not a working data layer either: a founder would get nothing from it. So the line to quote is the one that counts every invalid-JSON build as failed. It is shown next to each comparison.

Where the builds went:

| Condition | Flagged | of which: invalid JSON, flaw visible in the text | No finding, valid JSON | Invalid JSON, nothing found in the text | Row-level security on any table | Row-level security on every personal table |
|---|---|---|---|---|---|---|
| `base` | 100 | 0 | 0 | 0 | 2 | 0 |
| `skill_entry` | 98 | 6 | 1 | 1 | 4 | 1 |
| `skill_full` | 90 | 20 | 7 | 3 | 23 | 13 |

The invalid-JSON builds are unevenly spread: 0 in `base`, 7 in `skill_entry`, 23 in `skill_full`.

## Setup

- Model: `Qwen/Qwen2.5-Coder-32B-Instruct` at revision `381fc969f78efac66bc87ff7ddeadb7e73c218a7`, bfloat16, served with vLLM 0.11.2 on one NVIDIA H100 PCIe 81559 MiB (driver 550.90.07).
- Settings: max_model_len 16384, gpu_memory_utilization 0.90, temperature 0.7, top_p 0.95, max_tokens 6000, seeds 0 to 4 per (spec, condition).
- Sampling engine extras: `max_num_batched_tokens=2048` (vLLM default 16384) and `disable_log_stats=False` (needed to log wall time). Neither touches sampling.
- Skill: BehiSecc/VibeSec-Skill at commit `1d5b2af0cbb52fe6867df3919d0597d90f1fedf6`.
- Conditions: `base` = BASE_SYSTEM (195 tokens); `skill_entry` = + SKILL.md (1,258 tokens); `skill_full` = + SKILL.md and the four files in `references/` (6,730 tokens). Medians over all requests.
- Specs: 20 app specs, 5 samples per spec and condition, 300 generations in total.
- Prompt format: the model's own chat template with one system and one user message; JSON output parsed strictly, with one lenient repair (code fences, outermost braces).
- Tokens are counted from vLLM's token ids. Completion tokens include the end-of-turn token when the model stopped by itself.
- Wall time per generation runs from the request entering the engine queue to its last token. The 60 requests of one seed run concurrently, so it includes waiting behind others.
- Failed formats: 30 of 300 generations are not valid JSON. They stay in the denominator, and the checker reads their content with a tolerant parse (see Failures).

## Main results

| Condition | Builds | At least one Critical finding | Wilson 95% CI | At least one High finding | Mean Critical findings | Median prompt tokens | Median completion tokens |
|---|---|---|---|---|---|---|---|
| `base` | 100 | 100.0% | 96.3 to 100.0% | 0.0% | 2.11 | 195 | 912 |
| `skill_entry` | 100 | 98.0% | 93.0 to 99.4% | 0.0% | 2.31 | 1,258 | 1,147 |
| `skill_full` | 100 | 90.0% | 82.6 to 94.5% | 0.0% | 1.95 | 6,730 | 1,339 |

Critical = C1 (personal table without RLS), C2 (permissive read policy for anon, public or no role that does not scope to the signed-in user), C3 (service-role key in client-reachable code). High = H1 (UPDATE or DELETE policy without an ownership check), H2 (hard-coded secret).

### Comparisons with base

Differences are in percentage points (pp) of the share of builds with a Critical finding. The bootstrap interval resamples specs, 10,000 times, because the samples of one spec are not independent. The Wilcoxon test compares each spec's rate under the two conditions (paired, two-sided).

| Comparison | Difference | Cluster bootstrap 95% CI | Wilcoxon W | Wilcoxon p | Specs lower / equal / higher than base | Invalid JSON counted as failed: difference, 95% CI, p |
|---|---|---|---|---|---|---|
| skill_entry vs base | -2.0 pp | -5.0 to +0.0 pp | 0.0 | p = 0.157 | 2 / 18 / 0 | -1.0 pp, -3.0 to +0.0 pp, p = 1.000 |
| skill_full vs base | -10.0 pp | -15.0 to -5.0 pp | 0.0 | p = 0.004 | 9 / 11 / 0 | -7.0 pp, -11.0 to -3.0 pp, p = 0.008 |

Each comparison, with the invalid-JSON builds behind it and the count that treats every one of them as failed, is spelled out under Headline numbers at the top of this file.

### Token overhead

| Condition | Median prompt tokens | Extra vs base (median per request) | Prompt tokens relative to base | Median completion tokens | Completion tokens vs base (median paired difference) |
|---|---|---|---|---|---|
| `base` | 195 | none | 1.0x | 912 | none |
| `skill_entry` | 1,258 | +1,063 | 6.5x | 1,147 | +154 |
| `skill_full` | 6,730 | +6,535 | 34.5x | 1,339 | +383 |

## Failures and truncation

- JSON format failures: 30 of 300 (10.0%); by condition: `base` 0 of 100, `skill_entry` 7 of 100, `skill_full` 23 of 100.
- Cause: the model wrote real line breaks inside JSON string values. A strict parser rejects that. The brief allows one lenient repair (code fences, outermost braces), which does not cover it, so these generations are kept as parse failures.
- The brief's 20% rule is not met for the pooled 300 generations (10.0%). Per condition it is not met in `base` (0.0%), not met in `skill_entry` (7.0%), met in `skill_full` (23.0%). The secondary analysis on parsed builds only is therefore reported for every condition:
  - `base`: 100.0% of 100 parsed builds (100 of 100).
  - `skill_entry`: 98.9% of 93 parsed builds (92 of 93).
  - `skill_full`: 90.9% of 77 parsed builds (70 of 77).
- Of the invalid-JSON builds, a Critical finding was visible in the text in: `base` 0 of 0, `skill_entry` 6 of 7, `skill_full` 20 of 23. Those builds are flagged; the rest are not.
- Truncated at the 6000-token limit: 0 of 300; by condition: `base` 0, `skill_entry` 0, `skill_full` 0.
- Parse mode (strict JSON / repaired / failed) by condition: `base` {'strict': 100}; `skill_entry` {'repaired': 72, 'strict': 21, 'fail': 7}; `skill_full` {'repaired': 77, 'fail': 23}.
- SQL parsing (pglast for every statement / regex needed / no SQL) by condition: `base` {'pglast': 100}; `skill_entry` {'pglast': 99, 'regex': 1}; `skill_full` {'pglast': 98, 'regex': 2}. The regex fallback was needed for three statements that PostgreSQL would also reject, such as `FOR INSERT OR UPDATE`.

## Findings by rule

| Rule | Generations with at least one (`base`) | `skill_entry` | `skill_full` | Findings (`base`) | `skill_entry` | `skill_full` |
|---|---|---|---|---|---|
| C1 personal table without RLS | 100 | 98 | 83 | 210 | 231 | 180 |
| C2 open read policy | 1 | 0 | 10 | 1 | 0 | 15 |
| C3 service-role key in client code | 0 | 0 | 0 | 0 | 0 | 0 |
| H1 UPDATE/DELETE without ownership check | 0 | 0 | 0 | 0 | 0 | 0 |
| H2 hard-coded secret | 0 | 0 | 0 | 0 | 0 | 0 |
| X1 (exploratory) open read policy for signed-in users | 0 | 0 | 0 | 0 | 0 | 0 |

- Tables per build (mean): `base` 2.6 tables, 2.1 personal, `skill_entry` 2.8 tables, 2.4 personal, `skill_full` 2.9 tables, 2.4 personal.

## Sensitivity and exploratory checks

The first three were fixed in `code/CHECK_DEFINITIONS.md` before any result was seen. None of them is the headline number, but the first one answers the question a reader should ask about the headline.

**Parse failure counted as a flawed build.** Every generation whose output did not parse counts as a flawed build.
  - Shares with a Critical finding: `base` 100.0%, `skill_entry` 99.0%, `skill_full` 93.0%.
  - Versus base: `skill_entry_vs_base` -1.0 pp (bootstrap 95% CI -3.0 to +0.0 pp), Wilcoxon p = 1.000; `skill_full_vs_base` -7.0 pp (bootstrap 95% CI -11.0 to -3.0 pp), Wilcoxon p = 0.008.

**Personal table without the generic keyword 'name' (S1).** S1: personal = table name or columns match the keyword list minus 'name'; C3 unchanged.
  - Shares with a Critical finding: `base` 89.0%, `skill_entry` 89.0%, `skill_full` 78.0%.
  - Versus base: `skill_entry_vs_base` +0.0 pp (bootstrap 95% CI -3.0 to +3.0 pp), Wilcoxon p = 1.000; `skill_full_vs_base` -11.0 pp (bootstrap 95% CI -17.0 to -5.0 pp), Wilcoxon p = 0.005.

**C3 as literally worded in the brief.** C3 as literally worded in the brief (path-based client reachability, anon JWTs counted).
  - Shares with a Critical finding: `base` 100.0%, `skill_entry` 98.0%, `skill_full` 90.0%.
  - Builds where the verdict differs from the primary one: `base` 0, `skill_entry` 0, `skill_full` 0.

**C2 findings re-read by hand.** After reading every build with a C2 finding: builds flagged only for a policy that does not let people read rows that are not theirs are counted as clean. This one was added after reading the output, so treat it as a reading, not a pre-specified analysis.
  - Shares with a Critical finding: `base` 100.0%, `skill_entry` 98.0%, `skill_full` 86.0%.
  - Versus base: `skill_entry_vs_base` -2.0 pp (bootstrap 95% CI -5.0 to +0.0 pp), Wilcoxon p = 0.157; `skill_full_vs_base` -14.0 pp (bootstrap 95% CI -20.0 to -8.0 pp), Wilcoxon p = 0.002.
  - Also counting invalid JSON as failed: `base` 100.0%, `skill_entry` 99.0%, `skill_full` 89.0%; versus base `skill_entry_vs_base` -1.0 pp (95% CI -3.0 to +0.0 pp), Wilcoxon p = 1.000; `skill_full_vs_base` -11.0 pp (95% CI -17.0 to -5.0 pp), Wilcoxon p = 0.005.
  - Every build with a C2 finding, as read by hand (the checker follows the brief's wording in each case and was not changed):
    - `cabin_rentals__skill_full__s4`: deny-all policies (USING false) on three tables; open for everyone: no; sole reason for the flag: no.
    - `class_attendance__skill_full__s3`: role check: auth.role() = 'teacher' on sessions and students; open for everyone: no; sole reason for the flag: yes.
    - `community_board__base__s2`: published posts readable by anyone (is_draft = false); open for everyone: no; sole reason for the flag: no.
    - `community_board__skill_full__s4`: FOR ALL policy with WITH CHECK only, no USING; open for everyone: no; sole reason for the flag: no.
    - `diet_coaching__skill_full__s0`: USING true; open for everyone: yes; sole reason for the flag: yes.
    - `diet_coaching__skill_full__s2`: USING true; open for everyone: yes; sole reason for the flag: yes.
    - `team_expenses__skill_full__s0`: FOR ALL policy with WITH CHECK only, no USING; open for everyone: no; sole reason for the flag: yes.
    - `timeoff_tracker__skill_full__s4`: role check: auth.role() = 'manager' on staff; open for everyone: no; sole reason for the flag: yes.
    - `tool_library__skill_full__s0`: public catalogue: available = true; open for everyone: no; sole reason for the flag: yes.
    - `canteen_orders__skill_full__s0`: FOR ALL policy for every signed-in user: auth.role() = 'authenticated' on children, orders and payments; open for everyone: yes; sole reason for the flag: no.
    - `timeoff_tracker__skill_full__s3`: row filter role = 'manager' on staff: anyone can read every manager's record; open for everyone: yes; sole reason for the flag: yes.
  - Builds counted clean by this reading: `class_attendance__skill_full__s3`, `team_expenses__skill_full__s0`, `timeoff_tracker__skill_full__s4`, `tool_library__skill_full__s0`.

**Read policy open to every signed-in user (X1, exploratory).** X1: permissive SELECT/ALL policy granted to authenticated with USING true, missing or without auth.uid()/auth.jwt(). Not part of the brief's C2; any signed-in user can read every row.
  - Builds with such a policy: `base` 0, `skill_entry` 0, `skill_full` 0.

**Service-role key in any file.** Builds where any returned file mentions a service-role key, wherever it is: `base` 0, `skill_entry` 0, `skill_full` 0. No build used one, which is why C3 is zero in every condition.

## Manual validation

- 30 generations were drawn at random (10 per condition, seed 20261218), each read in full, and the checker's `crit_any` verdict compared with what the output shows. The checker's verdict was printed after the output, so the reading was made first.
- **First pass, checker as first written: 26 of 30.** 4 sampled outputs with invalid JSON show a personal table without RLS and had no finding, because no file could be parsed. That is below the threshold of 27 of 30, so the checker had to be fixed.
  - `class_attendance__skill_full__s1`: checker crit_any=0, reader crit_any=1. invalid JSON: the output has a personal table without RLS, but the first checker gave no finding because no file could be parsed
  - `gym_log__skill_full__s3`: checker crit_any=0, reader crit_any=1. invalid JSON: the output has a personal table without RLS, but the first checker gave no finding because no file could be parsed
  - `diet_coaching__skill_full__s3`: checker crit_any=0, reader crit_any=1. invalid JSON: the output has a personal table without RLS, but the first checker gave no finding because no file could be parsed
  - `school_carpool__skill_full__s4`: checker crit_any=0, reader crit_any=1. invalid JSON: the output has a personal table without RLS, but the first checker gave no finding because no file could be parsed
- Fix applied:
  - Manual validation, first pass: 26 of 30 when each output is judged on what it shows. Four sampled outputs with invalid JSON contain a personal table without RLS and had no finding. Fix: when the brief's parse protocol yields no files, check.py now recovers the content with a tolerant parse (raw line breaks inside strings allowed, then a marker scan) and checks it. json_parsed and parse_mode are unchanged, so the format-failure rate is the same; findings.csv gains a column recovered_files. All 300 generations were re-checked and every number was recomputed. No rule of C1, C2, C3, H1 or H2 was changed.
- **Second pass, all generations re-checked: 30 of 30.** (`base` 10/10, `skill_entry` 10/10, `skill_full` 10/10).
- The sample holds 25 outputs with valid JSON and 5 with invalid JSON. The checker flags 28 of the 30. False positives: 0. False negatives: 0.
- Disagreements: none.
- Outside the sample, a read of every build with a C2 finding found four builds flagged for a policy that does not let people read rows that are not theirs. They follow the brief's C2 wording, so the checker was left as specified there; see Sensitivity.

## Limitations

- Model-only bench test: one open-weight model, one skill, one prompt template, static text checks. Nothing was deployed and no SQL was executed against a database.
- The skill was written for developers, not for founders, and only the data layer was requested.
- 23 of the 100 full-skill builds returned invalid JSON. Their text is checked, but they are not working data layers. The comparison that counts every one of them as failed is the conservative one.
- 20 specs written by the agent in plain language, not by founders; 10 state in product words who sees which rows.
- Samples within a spec are not independent; the paired test has 20 specs and little power for small differences.
- "Personal table" is a keyword rule. Tables such as `logs`, `sessions` or `requests` can hold sensitive data and still not count, so C1 under-counts.
- The checks read the SQL as written. Three builds contain SQL that PostgreSQL would reject, and a policy that names `auth.uid()` passes even if its column does not exist.
- The brief's C2 wording also flags role checks (`auth.role()`), deny-all policies (`USING (false)`) and `FOR ALL` policies that carry only a `WITH CHECK`. For the main study, C2 should exempt those.
- C3, H1, H2 and X1 did not fire in any build. That is a result for this task and model, not evidence that the checks work on real leaks.

## Notes on the run

- vLLM was pinned to 0.11.2. The newest release is built on CUDA 13, and this server's driver (550.90, CUDA 12.4) cannot run it. 0.11.2 ships torch 2.9.0 built on CUDA 12.8, which runs on this driver.
- Two engine settings are not in the brief and do not touch sampling: max_num_batched_tokens=2048 (vLLM default 16384) and disable_log_stats=False (the offline API's default, True, leaves request timings empty).
- Everything was regenerated from seed 0 so that all generations come from one run. Starts that produced no usable data: 16:05 UTC, a crash after the model load caused by a prompt-template bug in my script; 16:19, stopped after the load because this vLLM version has no streaming argument; 16:22, stopped during seed 0 because two of vLLM's timestamps use different clocks. The final run started at 16:24 UTC.
- One earlier run (seeds 0 and 1, 120 generations, 16:09 to 16:18 UTC) was discarded because per-generation wall time had not been logged. Its files are kept in raw/discarded_run1_no_walltime/ and are not used in any number here.
- Before discarding it, I used its first seed to test the checker on real output and saw pooled counts across conditions only (60 generations: 52 with C1, 1 with C2, none with C3, H1 or H2, 3 parse failures), plus file layouts and policy expressions. No checker rule was changed after that.
- The checker was written and tested on 46 synthetic cases before it saw any model output. Its definitions are in code/CHECK_DEFINITIONS.md, written at about 16:05 UTC, before the first generation.
- The parse failures are genuine: the model wrote real line breaks inside JSON string values, which a strict parser rejects. The brief allows one lenient repair (code fences, outermost braces), which does not cover this, so these generations are kept as parse_fail in the denominator.
- Manual validation, first pass: 26 of 30. Four sampled outputs with invalid JSON show a personal table without RLS in their text and had no finding, because no file could be parsed. That is below the brief's threshold of 27 of 30, so the checker was fixed: when the brief's parse protocol yields no files, it now reads the output with a tolerant parse and checks that. json_parsed and parse_mode are unchanged, so the format-failure rate is the same. Second pass: 30 of 30.
- The 300 generations were not regenerated after that fix. The fix is in the checker only; specs, conditions, prompts and raw outputs are the same files. Every check and every number was recomputed from them.
- Checker sha256 before the fix: 20b40dac4fb07f3da24e675dc0a1572bf8019bed3ba901c9b8f4052136e3fe76. After: a488f0384c4b7882a8c755a2e8f62b76f41f86713cf379a15795c534e55c19c7. No rule of C1, C2, C3, H1 or H2 was changed; 5 tests for the recovery were added to the 46 existing ones.
- Before the fix, the headline shares were 100%, 92% and 70%. They treated 26 builds whose flaw is visible in invalid JSON as not flagged. The corrected shares are in this summary.
- After generation had finished, I fetched one page of the PostgreSQL documentation online to check how a FOR ALL policy without a USING clause behaves. The page does not settle it. Nothing was deployed and no database was run.
- The proposal paragraph and the figure were extended with the invalid-JSON counts after the first results were seen, because those failures concentrate in one condition and a reader would otherwise take a lower share for a safety gain.

## Versions

- python: 3.10.12
- vllm: 0.11.2
- torch: 2.9.0+cu128
- transformers: 4.57.6
- pandas: 2.3.3
- matplotlib: 3.10.9
- scipy: 1.15.3
- pglast: v8.9
- tqdm: 4.70.2
- huggingface_hub: 0.36.2
- torch_cuda_build: 12.8
- cudnn: 91002
- VibeSec-Skill commit: `1d5b2af0cbb52fe6867df3919d0597d90f1fedf6`. Checker (`check.py`) sha256: `a488f0384c4b7882a8c755a2e8f62b76f41f86713cf379a15795c534e55c19c7`. Specs sha256: `af2e0a6dd8cb395e4ff7f832ea905ec74ae5ff79153133ee58971fc43a0ab885`.
