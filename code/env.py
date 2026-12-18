"""env.py: record the exact environment in results/env.txt and results/meta.json.

  .venv/bin/python -I code/env.py
"""
import hashlib
import json
import os
import platform
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402


def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def main():
    import importlib
    versions = {"python": platform.python_version()}
    for mod in ("vllm", "torch", "transformers", "pandas", "matplotlib", "scipy", "pglast", "tqdm", "huggingface_hub"):
        try:
            m = importlib.import_module(mod)
            versions[mod] = getattr(m, "__version__", "unknown")
        except Exception as e:  # noqa: BLE001
            versions[mod] = f"not importable ({type(e).__name__})"
    import torch
    versions["torch_cuda_build"] = torch.version.cuda
    versions["cudnn"] = torch.backends.cudnn.version()

    nvidia = sh("nvidia-smi")
    commit = sh(f"git -C {common.REPO_DIR} rev-parse HEAD")
    commit_date = sh(f"git -C {common.REPO_DIR} log -1 --format=%cI")
    cfg_path = os.path.join(common.RAW_DIR, "run_config.json")
    run_cfg = json.load(open(cfg_path)) if os.path.exists(cfg_path) else {}
    _, manifest = common.build_system_prompts()

    lines = [
        f"Recorded (UTC): {sh('date -u +%Y-%m-%dT%H:%M:%SZ')}",
        f"OS: {platform.platform()} | {platform.machine()}",   # no host name: this file is published
        "",
        "Versions (pilot venv ~/isoc_pilot/.venv):",
    ] + [f"  {k}=={v}" for k, v in versions.items()] + [
        "",
        f"Model: {run_cfg.get('model_id', common.MODEL_ID)}",
        f"Revision (Hugging Face commit): {run_cfg.get('revision', 'not recorded yet')}",
        f"vLLM settings: dtype=bfloat16, max_model_len=16384, gpu_memory_utilization=0.90, "
        f"max_num_batched_tokens={run_cfg.get('max_num_batched_tokens')}, disable_log_stats=False, seed=0 (engine)",
        f"Sampling: {json.dumps(common.SAMPLING)}",
        "",
        "VibeSec-Skill clone:",
        f"  source: https://github.com/BehiSecc/VibeSec-Skill",
        f"  commit: {commit}",
        f"  commit date: {commit_date}",
        f"  SKILL.md sha256: {manifest['_skill_md_sha256']}",
        f"  references/: {', '.join(manifest['_reference_files'])}",
        "",
        "Inputs frozen before generation:",
        f"  specs.jsonl sha256: {sha(common.SPECS_PATH)}",
    ] + [f"  system prompt {c}: {manifest[c]['chars']} chars, sha256 {manifest[c]['sha256']}" for c in common.CONDITIONS] + [
        f"  check.py sha256: {sha(os.path.join(common.CODE_DIR, 'check.py'))}",
        f"  CHECK_DEFINITIONS.md sha256: {sha(os.path.join(common.CODE_DIR, 'CHECK_DEFINITIONS.md'))}",
        "",
        "nvidia-smi:",
        nvidia,
    ]
    with open(os.path.join(common.RESULTS_DIR, "env.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    gpu_name = sh("nvidia-smi --query-gpu=name,memory.total --format=csv,noheader").replace(", ", " ") or "unknown"
    meta = {
        "model_id": run_cfg.get("model_id", common.MODEL_ID),
        "revision": run_cfg.get("revision"),
        "gpu": f"{gpu_name} (driver {sh('nvidia-smi --query-gpu=driver_version --format=csv,noheader')})",
        "versions": versions,
        "vibesec_commit": commit,
        "checker_sha256": sha(os.path.join(common.CODE_DIR, "check.py")),
        "specs_sha256": sha(common.SPECS_PATH),
        "condition_sha256": {c: manifest[c]["sha256"] for c in common.CONDITIONS},
    }
    with open(os.path.join(common.RESULTS_DIR, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    print(f"[env] wrote results/env.txt and results/meta.json (vllm {versions.get('vllm')}, VibeSec {commit[:7]})")


if __name__ == "__main__":
    main()
