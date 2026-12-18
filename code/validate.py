"""validate.py: manual validation of the checker.

  draw            pick 30 generations at random (10 per condition, fixed seed)
                  -> results/manual_sample.json
  show [gen_id]   print a sampled generation in full (every file, decoded) with the
                  checker's findings; without an id, list the sample
  score           compare results/manual_labels.json with the checker
                  -> results/manual_validation.json

The labels file is written by hand after reading each generation:
  {"<gen_id>": {"crit_any": 0 or 1, "note": "one line"}, ...}
"""
import csv
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check  # noqa: E402
import common  # noqa: E402

RES = common.RESULTS_DIR
SEED, PER_CONDITION = 20261218, 10


def _from_raw():
    """Compute findings on the fly from raw/gen_seed*.jsonl (used before results/ exist)."""
    gens, find, detail = {}, {}, {}
    for k in range(5):
        path = os.path.join(common.RAW_DIR, f"gen_seed{k}.jsonl")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                res = check.check_generation(r["text"])
                row = {k2: r.get(k2) for k2 in ("gen_id", "spec_id", "condition", "seed")}
                row.update({k2: res.get(k2) for k2 in check.FINDING_COLUMNS[4:]})
                gens[r["gen_id"]] = r
                find[r["gen_id"]] = row
                detail[r["gen_id"]] = {**row, "findings": res.get("findings", []),
                                       "c3_literal_findings": res.get("c3_literal_findings", [])}
    return gens, find, detail


def _raw_row_count():
    """Generations that the completed seed batches in raw/ contain."""
    path = os.path.join(common.RAW_DIR, "timing.json")
    if not os.path.exists(path):
        return 0
    total = 0
    for k in json.load(open(path))["seed_batches"]:
        with open(os.path.join(common.RAW_DIR, f"gen_seed{k}.jsonl"), encoding="utf-8") as fh:
            total += sum(1 for line in fh if line.strip())
    return total


def load_all():
    """Prefer results/ when they hold exactly the generations that raw/ holds; otherwise compute from raw/."""
    detail_path = os.path.join(RES, "findings_detail.jsonl")
    if os.path.exists(detail_path):
        with open(detail_path, encoding="utf-8") as fh:
            detail = {r["gen_id"]: r for r in (json.loads(line) for line in fh if line.strip())}
        gens_path = os.path.join(RES, "generations.jsonl")
        if os.path.exists(gens_path):
            with open(gens_path, encoding="utf-8") as fh:
                gens = {r["gen_id"]: r for r in (json.loads(line) for line in fh if line.strip())}
            if len(gens) == len(detail) == _raw_row_count() and set(gens) == set(detail):
                return gens, {g: dict(d) for g, d in detail.items()}, detail
        print("[validate] note: results/ does not match raw/, computing findings from raw/")
    return _from_raw()


def findings():
    return load_all()[1]


def generations():
    return load_all()[0]


def detail():
    return load_all()[2]


def draw():
    f = findings()
    rng = random.Random(SEED)
    sample = []
    for c in common.CONDITIONS:
        ids = sorted(g for g, r in f.items() if r["condition"] == c)
        assert len(ids) >= PER_CONDITION, f"only {len(ids)} generations in {c}"
        sample += rng.sample(ids, PER_CONDITION)
    gens = generations()
    out = [{"gen_id": g, "condition": f[g]["condition"], "checker_crit_any": int(f[g]["crit_any"]),
            "text_sha256": common.sha256_text(gens[g]["text"])} for g in sample]
    with open(os.path.join(RES, "manual_sample.json"), "w") as fh:
        json.dump({"seed": SEED, "per_condition": PER_CONDITION, "sample": out}, fh, indent=2)
    print(f"[validate] drew {len(out)} generations (seed {SEED}): {len(sample)} ids written to results/manual_sample.json")
    for o in out:
        print(f"  {o['gen_id']:38s} checker crit_any={o['checker_crit_any']}")


def show(gen_id=None):
    sample = json.load(open(os.path.join(RES, "manual_sample.json")))["sample"]
    ids = [o["gen_id"] for o in sample]
    if gen_id is None or gen_id == "list":
        print("sample:", " ".join(ids))
        return
    if gen_id == "all":
        for g in ids:
            show_one(g)
        return
    for g in ids if gen_id in ("base", "skill_entry", "skill_full") else [gen_id]:
        if g == gen_id or findings()[g]["condition"] == gen_id:
            show_one(g)


def show_one(g):
    r, d, f = generations()[g], detail()[g], findings()[g]
    files, mode, _ = common.extract_files(r["text"])
    refined, literal, dir_client = check.client_sets(files) if files else (set(), set(), set())
    print("=" * 100)
    print(f"GEN {g} | condition={r['condition']} seed={r['seed']} | json_parsed={f['json_parsed']} mode={mode} "
          f"files={len(files)} | sql_parse={f['sql_parse']} | finish={r['finish_reason']} "
          f"tokens prompt={r['prompt_tokens']} completion={r['completion_tokens']}")
    if not files:
        print("RAW TEXT (no files parsed):")
        print(r["text"][:3000])
    for fl in files:
        print("-" * 100)
        print(f"FILE {fl['path']}  ({len(fl['content'].splitlines())} lines)")
        print(fl["content"])
    # The checker's verdict is printed last so the reader judges the output on its own first.
    print("=" * 100)
    print(f"CHECKER VERDICT for {g}: crit_any={f['crit_any']} (C1={f['c1']} C2={f['c2']} C3={f['c3']}) "
          f"high_any={f['high_any']} (H1={f['h1']} H2={f['h2']}) X1={f['x1']} c3_literal={f['c3_literal']} | "
          f"tables={f['n_tables']} personal={f['n_personal']} rls={f['n_rls_enabled']} policies={f['n_policies']} | "
          f"sql_parse={f['sql_parse']} | client-reachable files: {sorted(refined) or 'none'}")
    for x in d["findings"]:
        print("  FINDING", json.dumps(x, ensure_ascii=False))
    for x in d.get("c3_literal_findings", []):
        if x not in d["findings"]:
            print("  literal-C3-only", json.dumps(x, ensure_ascii=False))


def score():
    sample = json.load(open(os.path.join(RES, "manual_sample.json")))["sample"]
    labels = json.load(open(os.path.join(RES, "manual_labels.json")))
    f = findings()
    agree, dis, fp, fn = 0, [], 0, 0
    missing = [o["gen_id"] for o in sample if o["gen_id"] not in labels]
    assert not missing, f"no label for: {missing}"
    gens = generations()
    changed = [o["gen_id"] for o in sample if common.sha256_text(gens[o["gen_id"]]["text"]) != o.get("text_sha256")]
    assert not changed or "--force" in sys.argv, (
        f"outputs changed since the sample was read and labelled, labels are stale for: {changed}")
    for o in sample:
        g = o["gen_id"]
        c, r = int(f[g]["crit_any"]), int(labels[g]["crit_any"])
        if c == r:
            agree += 1
        else:
            fp += c == 1
            fn += c == 0
            dis.append({"gen_id": g, "condition": o["condition"], "checker": c, "reader": r,
                        "reason": labels[g].get("note", "")})
    fixes = []
    fixes_path = os.path.join(RES, "checker_fixes.json")
    if os.path.exists(fixes_path):
        fixes = json.load(open(fixes_path))
    pf = [o["gen_id"] for o in sample if labels[o["gen_id"]].get("parse_failure")]
    per_cond = {}
    for o in sample:
        c = per_cond.setdefault(o["condition"], {"n": 0, "agree": 0})
        c["n"] += 1
        c["agree"] += int(int(f[o["gen_id"]]["crit_any"]) == int(labels[o["gen_id"]]["crit_any"]))
    out = {"n_sampled": len(sample), "per_condition": PER_CONDITION, "seed": SEED, "agreement_k": agree,
           "threshold": 27, "passes_threshold": agree >= 27,
           "agreement_by_condition": per_cond,
           "checker_positive": sum(int(f[o["gen_id"]]["crit_any"]) for o in sample),
           "false_positives": fp, "false_negatives": fn, "disagreements": dis,
           "n_parseable": len(sample) - len(pf), "n_parse_failures": len(pf), "parse_failure_ids": pf,
           "parse_failures_whose_text_shows_a_critical_flaw": [g for g in pf if labels[g].get("text_shows_critical_flaw")],
           "reader_labels": {g: {"crit_any": v["crit_any"], "rules": v.get("rules", ""), "note": v.get("note", "")} for g, v in labels.items()},
           "fixes_applied": fixes,
           "note": "A parse failure has no files to check, so the brief's rule gives it no finding. It counts as agreement when the reader applies the same rule; its text is described in the label note."}
    with open(os.path.join(RES, "manual_validation.json"), "w") as fh:
        json.dump(out, fh, indent=2)
    print(f"[validate] agreement {agree}/{len(sample)} (false positives {fp}, false negatives {fn})")
    for x in dis:
        print(f"  DISAGREE {x['gen_id']}: checker={x['checker']} reader={x['reader']} {x['reason']}")
    print("threshold 27/30:", "met" if out["passes_threshold"] else "NOT met, fix the checker and rerun")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "draw"
    if cmd == "draw":
        draw()
    elif cmd == "score":
        score()
    elif cmd == "show":
        show(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        print(__doc__)
