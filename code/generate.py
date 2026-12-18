"""Generate the pilot data with the vLLM offline LLM.chat API.

Design: 20 specs x 3 conditions x up to 5 seeds. Requests are run in seed-major
order, one llm.chat() call per seed (60 requests each), so that if the time
budget runs out we are left with a balanced panel (the first k seeds for every
spec x condition cell) rather than a ragged one. How many seeds complete is a
function of wall-clock time only; no outcome is inspected here.

Usage:
  .venv/bin/python -I code/generate.py --deadline-utc 17:30:00 [--max-seeds 5]
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

os.environ.setdefault("HF_HOME", common.HF_CACHE)
os.environ.setdefault("HF_HUB_OFFLINE", "1")  # no network once weights are local
os.environ.setdefault("VLLM_LOGGING_LEVEL", "INFO")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


def resolve_revision(model):
    """Commit hash of `model` in the local Hugging Face cache.

    The pilot ran from a local cache with no network. A machine that has no cache
    yet gets one download, unless HF_HUB_OFFLINE=1; pass --revision to pin one."""
    from huggingface_hub import snapshot_download
    try:
        path = snapshot_download(model, local_files_only=True)
    except Exception:
        if os.environ.get("HF_HUB_OFFLINE", "0") == "1":
            raise RuntimeError(
                f"{model} is not in the local cache (HF_HOME={os.environ.get('HF_HOME', 'default')}). "
                "Run once with HF_HUB_OFFLINE=0 to download it, or pass --revision."
            ) from None
        path = snapshot_download(model)
    return os.path.basename(path.rstrip("/"))


def utc_now():
    return datetime.now(timezone.utc)


def parse_deadline(s):
    """Accept HH:MM:SS (today, UTC) or a full ISO timestamp."""
    try:
        h, m, sec = [int(x) for x in s.split(":")]
        now = utc_now()
        return now.replace(hour=h, minute=m, second=sec, microsecond=0)
    except ValueError:
        return datetime.fromisoformat(s).astimezone(timezone.utc)


def _ts(metrics, names):
    """First existing timing attribute on the request's metrics object (vLLM 0.11.2 names)."""
    for n in names:
        v = getattr(metrics, n, None)
        if v is not None:
            return float(v)
    return None


def _diff(a, b):
    if a is None or b is None:
        return None
    return round(a - b, 3)


def timings(metrics):
    """(wall, wait, active) seconds for one request, from the engine's own timestamps.

    vLLM 0.11.2 stamps `arrival_time` on the wall clock but `queued_ts`,
    `scheduled_ts` and `last_token_ts` on the monotonic clock, so the two must not
    be subtracted from each other. Following vLLM's own metric code:
      wait   = scheduled_ts - queued_ts    (time in the queue)
      active = last_token_ts - scheduled_ts
      wall   = last_token_ts - queued_ts
    """
    if metrics is None:
        return None, None, None
    queued = _ts(metrics, ["queued_ts"])
    sched = _ts(metrics, ["scheduled_ts"])
    fin = _ts(metrics, ["last_token_ts"])
    return _diff(fin, queued), _diff(sched, queued), _diff(fin, sched)


def plausible(t):
    wall, wait, active = t
    return (None not in t and 0 <= wait < 7200 and 0 < active < 7200
            and abs(wall - (wait + active)) < 0.01)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=common.MODEL_ID)
    ap.add_argument("--revision", default=None, help="HF commit hash; resolved from the local cache if omitted")
    ap.add_argument("--max-seeds", type=int, default=5)
    ap.add_argument("--min-seeds", type=int, default=1)
    ap.add_argument("--deadline-utc", required=True, help="do not start another seed batch that would end after this")
    ap.add_argument("--deadline-file", default=os.path.join(common.RAW_DIR, "deadline.txt"),
                    help="optional file holding HH:MM:SS; re-read before each seed batch so the cutoff can be moved")
    ap.add_argument("--max-num-seqs", type=int, default=None)
    ap.add_argument("--max-num-batched-tokens", type=int, default=2048,
                    help="prefill chunk size; a small value leaves more GPU memory for the KV cache")
    args = ap.parse_args()

    def current_deadline():
        try:
            with open(args.deadline_file) as fh:
                return parse_deadline(fh.read().strip())
        except (OSError, ValueError):
            return deadline

    from vllm import LLM, SamplingParams

    deadline = parse_deadline(args.deadline_utc)
    specs = common.load_specs()
    prompts, manifest = common.build_system_prompts()
    revision = args.revision or resolve_revision(args.model)

    cfg = {
        "model_id": args.model,
        "revision": revision,
        "dtype": "bfloat16",
        "max_model_len": 16384,
        "gpu_memory_utilization": 0.90,
        "max_num_seqs": args.max_num_seqs,
        "max_num_batched_tokens": args.max_num_batched_tokens,
        "sampling": common.SAMPLING,
        "base_system_sha256": manifest["base"]["sha256"],
        "skill_entry_sha256": manifest["skill_entry"]["sha256"],
        "skill_full_sha256": manifest["skill_full"]["sha256"],
        "specs_sha256": common.sha256_text(common.read_file(common.SPECS_PATH)),
        "started_utc": utc_now().isoformat(timespec="seconds"),
    }
    print("[generate] config:", json.dumps(cfg), flush=True)

    # Pre-flight: build every prompt before paying for a model load.
    all_msgs = [common.build_messages(prompts[c], sp["spec"]) for sp in specs for c in common.CONDITIONS]
    assert len(all_msgs) == len(specs) * len(common.CONDITIONS) == 60
    for msgs, (sp, c) in zip(all_msgs, [(sp, c) for sp in specs for c in common.CONDITIONS]):
        assert msgs[0]["content"].startswith(common.BASE_SYSTEM)
        assert msgs[1]["content"].endswith(sp["spec"]) and msgs[1]["content"].startswith("Build the data layer")
        assert (c == "base") == (msgs[0]["content"] == common.BASE_SYSTEM)
    print("[generate] pre-flight ok: 60 prompts build correctly", flush=True)

    t_load = time.perf_counter()
    engine_kwargs = dict(
        model=args.model,
        revision=revision,
        dtype="bfloat16",
        max_model_len=16384,
        gpu_memory_utilization=0.90,
        seed=0,
        max_num_batched_tokens=args.max_num_batched_tokens,
        disable_log_stats=False,  # the offline API defaults to True, which leaves request metrics empty
    )
    if args.max_num_seqs:
        engine_kwargs["max_num_seqs"] = args.max_num_seqs
    llm = LLM(**engine_kwargs)
    print(f"[generate] model loaded in {time.perf_counter() - t_load:.0f}s", flush=True)

    # sanity check on the chat template: our system prompt must replace the model default
    tok = llm.get_tokenizer()
    rendered = tok.apply_chat_template(all_msgs[0], tokenize=False, add_generation_prompt=True)
    assert "You are Qwen" not in rendered, "default system prompt leaked into the chat template"
    assert common.BASE_SYSTEM in rendered
    cfg["rendered_prompt_example"] = rendered
    prompt_ids = [tok.apply_chat_template(m, tokenize=True, add_generation_prompt=True) for m in all_msgs]
    by_prompt = {tuple(p): i for i, p in enumerate(prompt_ids)}
    assert len(by_prompt) == 60
    cfg["prompt_tokens_by_condition_for_spec_0"] = {
        c: len(prompt_ids[common.CONDITIONS.index(c)]) for c in common.CONDITIONS
    }
    print("[generate] prompt tokens (spec 0) by condition:", cfg["prompt_tokens_by_condition_for_spec_0"], flush=True)

    # Smoke test of the timing capture BEFORE spending a whole batch on it.
    t_smoke = time.perf_counter()
    smoke = llm.chat(all_msgs[:2], sampling_params=[
        SamplingParams(temperature=0.7, top_p=0.95, max_tokens=8, seed=0),
        SamplingParams(temperature=0.7, top_p=0.95, max_tokens=8, seed=1),
    ], use_tqdm=False)
    last = smoke[-1]
    cfg["smoke_test"] = {
        "metrics_type": type(last.metrics).__name__,
        "timings_wall_wait_active_s": timings(last.metrics),
        "observed_batch_s": round(time.perf_counter() - t_smoke, 2),
        "request_id_example": str(last.request_id),
    }
    print("[generate] smoke test:", json.dumps(cfg["smoke_test"]), flush=True)
    assert last.finished and len(last.outputs[0].token_ids) == 8
    assert by_prompt[tuple(last.prompt_token_ids)] == 1, "request ids do not line up with prompts"
    assert all(v is not None for v in timings(last.metrics)), "engine reports no per-request timings"
    assert plausible(timings(last.metrics)), f"implausible timings {timings(last.metrics)}"
    assert 0.2 < timings(last.metrics)[2] <= cfg["smoke_test"]["observed_batch_s"], timings(last.metrics)

    def run_batch(k):
        """One seed: 60 requests submitted together. Returns rows and the batch wall time."""
        messages, sps, meta = [], [], []
        for sp in specs:
            for cond in common.CONDITIONS:
                messages.append(common.build_messages(prompts[cond], sp["spec"]))
                sps.append(SamplingParams(temperature=0.7, top_p=0.95, max_tokens=6000, seed=k))
                meta.append((sp["id"], cond))
        tb = time.perf_counter()
        outs = llm.chat(messages, sampling_params=sps, use_tqdm=True)
        batch_wall = time.perf_counter() - tb
        final = {by_prompt[tuple(out.prompt_token_ids)]: out for out in outs}
        assert len(final) == 60 and all(final[i].finished for i in range(60)), "batch incomplete"
        rows = []
        for i, (spec_id, cond) in enumerate(meta):
            out = final[i]
            text = out.outputs[0].text
            files, mode, _note = common.extract_files(text)
            wall, wait, active = timings(out.metrics)
            rows.append({
                "gen_id": f"{spec_id}__{cond}__s{k}",
                "spec_id": spec_id,
                "condition": cond,
                "seed": k,
                "model_id": args.model,
                "revision": revision,
                "prompt_tokens": len(out.prompt_token_ids),
                "completion_tokens": len(out.outputs[0].token_ids),
                "finish_reason": out.outputs[0].finish_reason,
                "stop_reason": out.outputs[0].stop_reason,
                "json_parsed": mode != "fail",
                "parse_mode": mode,
                "n_files": len(files),
                # wall time = from the request entering the engine queue to its last
                # token. The engine runs the 60 requests of a seed concurrently, so
                # this includes time spent queued behind other requests.
                "wall_time_s": wall,
                "engine_wait_s": wait,
                "engine_active_s": active,
                "batch_wall_s": round(batch_wall, 2),
                "batch_index": k,
                "text": text,
            })
        return rows, batch_wall

    t0 = time.perf_counter()
    prev_batch_s = None
    done_seeds = []
    for k in range(args.max_seeds):
        now = utc_now()
        if k >= args.min_seeds and prev_batch_s is not None:
            dl = current_deadline()
            projected_end = now.timestamp() + prev_batch_s * 1.10
            if projected_end > dl.timestamp():
                print(f"[generate] stopping before seed {k}: projected end "
                      f"{datetime.fromtimestamp(projected_end, timezone.utc):%H:%M:%S} > deadline {dl:%H:%M:%S}",
                      flush=True)
                break
        tb = time.perf_counter()
        rows, batch_wall = run_batch(k)
        prev_batch_s = batch_wall
        path = os.path.join(common.RAW_DIR, f"gen_seed{k}.jsonl")
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(path + ".tmp", path)
        done_seeds.append(k)
        toks = [r["completion_tokens"] for r in rows]
        walls = [r["wall_time_s"] for r in rows]
        print(f"[generate] seed {k}: {len(rows)} gens in {batch_wall:.0f}s "
              f"({sum(toks)} completion tokens, mean {sum(toks) / len(toks):.0f}, max {max(toks)}; "
              f"wall time min {min(walls):.0f}s median {sorted(walls)[30]:.0f}s max {max(walls):.0f}s; "
              f"engine timings present {sum(r['wall_time_s'] is not None for r in rows)}/60), "
              f"written {path}", flush=True)
        with open(os.path.join(common.RAW_DIR, "timing.json"), "w") as fh:
            json.dump({"seed_batches": done_seeds, "last_batch_wall_s": round(batch_wall, 1)}, fh)

    cfg["completed_seeds"] = done_seeds
    cfg["total_wall_s"] = round(time.perf_counter() - t0, 1)
    cfg["finished_utc"] = utc_now().isoformat(timespec="seconds")
    with open(os.path.join(common.RAW_DIR, "run_config.json"), "w") as fh:
        json.dump(cfg, fh, indent=2)
    print(f"[generate] done, seeds {done_seeds}, total {cfg['total_wall_s']}s", flush=True)


if __name__ == "__main__":
    main()
