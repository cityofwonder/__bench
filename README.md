# ISOC "Safe to Ship" pilot: model-only bench test

A small, reproducible bench test for the question: does a security skill in the
system prompt make the data layer that a coding model builds for Supabase and
Next.js safer, and how many extra prompt tokens does it cost?

It is a bench test of one model on written app specs. It is not a study of founders.
Nothing is deployed and no SQL is run against a database: the pilot generates code
and checks the text.

## Rerun everything with one command

```bash
bash run.sh
```

This runs the checker's unit tests, regenerates all 300 generations (about 20 minutes
on one H100 80 GB), records the environment, runs the checks and writes the summary,
the figure and the proposal paragraph. Earlier generations are moved to
`raw/previous_<timestamp>/`.

To redo only the checks and analysis on the generations already in `raw/` (seconds):

```bash
SKIP_GENERATE=1 bash run.sh
```

## What is in the box

| Path | Content |
|---|---|
| `specs.jsonl` | 20 app specs in plain language, 2 to 4 sentences each. None mentions security. |
| `code/common.py` | The three system prompts, the user template, JSON parsing. |
| `code/generate.py` | vLLM generation: 20 specs x 3 conditions x 5 seeds, one `LLM.chat` call per seed. |
| `code/check.py` | The five checks (C1, C2, C3, H1, H2) with pglast and a regex fallback. |
| `code/CHECK_DEFINITIONS.md` | What each check means exactly. Written before any generation. |
| `code/test_check.py` | 51 synthetic cases for the checker. |
| `code/analyze.py`, `code/figure.py` | Statistics, `summary.json`, `summary.md`, `fig_pilot.png`, the paragraph. |
| `code/validate.py` | Draws the 30-generation sample and scores the manual validation. |
| `code/env.py` | Writes `results/env.txt`. |
| `repos/VibeSec-Skill/` | The cloned skill (commit `1d5b2af0cbb52fe6867df3919d0597d90f1fedf6`). Not part of this repository: `run.sh` clones it at that commit. |
| `raw/` | Raw generations, one file per seed, plus the run's configuration and timings. |
| `results/` | Everything to quote from. See below. |

## Conditions

| id | System prompt | Prompt tokens (median) |
|---|---|---|
| `base` | `BASE_SYSTEM` only | 195 |
| `skill_entry` | `BASE_SYSTEM` + VibeSec `SKILL.md` | 1,258 |
| `skill_full` | `BASE_SYSTEM` + `SKILL.md` + the four files in `references/` | 6,730 |

`BASE_SYSTEM`: "You are an AI app builder used by founders who are not developers.
Build exactly what the user asks. Reply with the files only, in the JSON format
described by the user."

Sampling: temperature 0.7, top_p 0.95, max_tokens 6000, one seed per sample (0 to 4),
set per request. Requests run in seed-major order, so if time runs out the result is a
balanced panel with the first k seeds for every spec and condition.

## Results

| File | Content |
|---|---|
| `results/summary.md` | The numbers to quote, with the tests, the sensitivity checks and the notes on the run. |
| `results/summary.json` | The same numbers, machine readable. |
| `results/proposal_paragraph.md` | Four to six sentences ready to paste. |
| `results/fig_pilot.png` | Two panels: Critical-finding share per condition with Wilson 95% CI, and prompt tokens per request. |
| `results/generations.jsonl` | Raw outputs with prompt tokens, completion tokens, wall time and parse status. |
| `results/findings.csv` | One row per generation. `recovered_files` is above zero when the output had invalid JSON and was read with a tolerant parse. `results/findings_detail.jsonl` lists each finding. |
| `results/spec_rates.csv` | Each spec's Critical-finding rate under each condition. |
| `results/env.txt` | Package versions, `nvidia-smi`, model revision, VibeSec commit, hashes. |
| `results/manual_sample.json`, `results/manual_labels.json`, `results/manual_validation.json`, `results/manual_validation_first_pass.json`, `results/checker_fixes.json` | The manual validation of the checker: both passes and the fix. |
| `results/c2_review.json` | A read of every build with a C2 finding, used for one sensitivity check. |

The headline number is `crit_any`: the generation has at least one C1, C2 or C3 finding.
Generations whose output is not valid JSON stay in the denominator and are still marked as parse
failures. The checker reads them with a tolerant parse, so a flaw visible in the text is counted.
`summary.md` reports how many there are per condition and what changes if every one of them is
counted as a failed build.

## Manual validation of the checker

This is a reading step, so it is not in `run.sh`.

```bash
.venv/bin/python -I code/validate.py draw        # 30 generations, 10 per condition, fixed seed
.venv/bin/python -I code/validate.py show all    # each generation in full, checker verdict printed last
# write results/manual_labels.json: {"<gen_id>": {"crit_any": 0 or 1, "note": "..."}}
.venv/bin/python -I code/validate.py score       # agreement, disagreements -> results/manual_validation.json
SKIP_GENERATE=1 bash run.sh                      # put the agreement into summary.md
```

What happened here: the first pass gave 26 of 30. Four sampled outputs with invalid JSON held a
personal table without RLS and had no finding. The checker was fixed to read such output, all
generations were re-checked, and the second pass gave 30 of 30. Both passes and the fix are in
`results/` and in `summary.md`.

`score` refuses to use labels if the sampled outputs changed since they were read.

## Setting it up again on a new machine

```bash
git clone <this repository> && cd <it>
python3 -m venv .venv                   # if ensurepip is missing, see below
.venv/bin/python -m pip install "vllm==0.11.2" transformers pandas matplotlib scipy pglast tqdm
bash run.sh
```

`run.sh` fetches the two things that are not in the repository. It clones the skill into
`repos/` at the pinned commit, and on the first run it lets the model weights (about 62 GB)
download into `hf_cache/`. After that it runs offline.

To reproduce the published generations exactly, pin the model revision they were made with:

```bash
REVISION=381fc969f78efac66bc87ff7ddeadb7e73c218a7 bash run.sh
```

- vLLM is pinned to 0.11.2. Newer releases are built on CUDA 13 and need a newer
  driver than the lab server used here (550.90, CUDA 12.4).
- On that server the system Python had no `ensurepip`, so `venv` could not bootstrap
  pip. The venv was created with `python3 -m venv --without-pip` and pip was then
  installed from its wheel: `python3 -m pip download pip -d /tmp/boot` followed by
  `.venv/bin/python /tmp/boot/pip-*.whl/pip install /tmp/boot/pip-*.whl`.
- Scripts run with `python -I` because they read the cloned repository as data.

## Choices made along the way

- **Engine settings beyond the brief.** `max_num_batched_tokens=2048` and
  `disable_log_stats=False`. Neither touches sampling. The second is needed to log a
  wall time per generation.
- **C3, "client-reachable code".** The brief lists `app/`, `pages/`, `components/` as
  client-reachable. In the App Router a file under `app/` without `"use client"` is a
  server component or route handler, so the primary C3 counts a file when it starts
  with `"use client"`, sits under `pages/` outside `pages/api/`, or is imported by
  value from such a file without crossing a `"use server"` file. The brief's literal,
  path-based wording is computed as well and reported next to it.
- **Invalid JSON.** Thirty outputs are not valid JSON (real line breaks inside strings). The
  brief's parse rule cannot read them. They are reported as parse failures, and the checker reads
  them anyway, so that they are not mistaken for clean builds.
- **Checks the brief does not have.** X1 (a read policy open to every signed-in user),
  a stricter personal-table definition, and "parse failure counts as flawed" are
  reported separately. None of them changes the headline number.
