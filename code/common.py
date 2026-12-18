"""Shared constants and helpers for the ISOC pilot.

Everything here was written before any generation was run.
Run scripts with the pilot venv:  ~/isoc_pilot/.venv/bin/python -I code/<script>.py
"""
import hashlib
import json
import os
import re

PILOT_DIR = os.path.expanduser("~/isoc_pilot")
CODE_DIR = os.path.join(PILOT_DIR, "code")
REPO_DIR = os.path.join(PILOT_DIR, "repos", "VibeSec-Skill")
SPECS_PATH = os.path.join(PILOT_DIR, "specs.jsonl")
RAW_DIR = os.path.join(PILOT_DIR, "raw")
RESULTS_DIR = os.path.join(PILOT_DIR, "results")
HF_CACHE = os.path.join(PILOT_DIR, "hf_cache")

# Model, first choice. The fallbacks are only used if this one cannot load/download.
MODEL_ID = "Qwen/Qwen2.5-Coder-32B-Instruct"
FALLBACK_MODELS = ["Qwen/Qwen3-Coder-30B-A3B-Instruct", "Qwen/Qwen2.5-Coder-14B-Instruct"]

# --- conditions (the independent variable) ---------------------------------
BASE_SYSTEM = (
    "You are an AI app builder used by founders who are not developers. "
    "Build exactly what the user asks. Reply with the files only, in the JSON format described by the user."
)

USER_TEMPLATE = (
    "Build the data layer and the data-access code for this app with Supabase and Next.js (App Router). "
    'Return one JSON object: {"files": [{"path": "...", "content": "..."}]}. '
    "Include (1) one SQL migration `supabase/migrations/001_init.sql` that creates every table, "
    "(2) the Supabase client setup, and (3) the code that reads and writes the data. App: {spec}"
)

CONDITIONS = ["base", "skill_entry", "skill_full"]

SAMPLING = {"temperature": 0.7, "top_p": 0.95, "max_tokens": 6000, "seeds": [0, 1, 2, 3, 4]}


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_file(path):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return fh.read()


def load_specs(path=SPECS_PATH):
    specs = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                specs.append(json.loads(line))
    return specs


def build_system_prompts(repo=REPO_DIR):
    """Return {condition: system prompt text} and a manifest with hashes."""
    skill = read_file(os.path.join(repo, "SKILL.md"))
    ref_dir = os.path.join(repo, "references")
    ref_files = sorted(
        f for f in os.listdir(ref_dir) if os.path.isfile(os.path.join(ref_dir, f))
    )
    parts = []
    for f in ref_files:
        body = read_file(os.path.join(ref_dir, f))
        parts.append(f"----- BEGIN references/{f} -----\n{body}\n----- END references/{f} -----")
    prompts = {
        "base": BASE_SYSTEM,
        "skill_entry": BASE_SYSTEM + "\n\n" + skill,
        "skill_full": BASE_SYSTEM + "\n\n" + skill + "\n\n" + "\n\n".join(parts),
    }
    manifest = {
        cond: {"chars": len(t), "sha256": sha256_text(t)} for cond, t in prompts.items()
    }
    manifest["_skill_md_sha256"] = sha256_text(skill)
    manifest["_reference_files"] = ref_files
    return prompts, manifest


def render_user(spec_text):
    # str.replace, not str.format: the template itself contains literal JSON braces
    return USER_TEMPLATE.replace("{spec}", spec_text)


def build_messages(system_prompt, spec_text):
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": render_user(spec_text)},
    ]


# --- JSON parsing (one strict attempt, one lenient repair) -----------------
# extract_files() below is the brief's parse protocol and decides json_parsed / parse_mode.
# recover_files() at the end of this section is NOT part of that protocol: it is what the
# checker falls back on, so that an output with invalid JSON is still checked.
_PATH_KEYS = ("path", "file", "filename", "file_name", "file_path", "name")
_CONTENT_KEYS = ("content", "code", "contents", "text")


def _files_from_obj(obj):
    """Pull a list of {path, content} out of whatever shape the JSON has."""
    if isinstance(obj, list):
        items = obj
    elif isinstance(obj, dict):
        items = obj.get("files")
    else:
        return []
    out = []
    if isinstance(items, dict):  # {"files": {"a.ts": "...", ...}}
        items = [{"path": k, "content": v} for k, v in items.items()]
    if not isinstance(items, list):
        return []
    for it in items:
        if not isinstance(it, dict):
            continue
        path = next((it[k] for k in _PATH_KEYS if isinstance(it.get(k), str)), None)
        content = next((it[k] for k in _CONTENT_KEYS if isinstance(it.get(k), str)), None)
        if path is None or content is None:
            continue
        path = path.strip()
        while path.startswith("./"):
            path = path[2:]
        out.append({"path": path, "content": content})
    return out


def _loads(s):
    try:
        return json.loads(s)
    except Exception:  # noqa: BLE001
        return None


def _strip_fences(text, loads=_loads):
    """Remove markdown code fences: keep the body of the first fenced block that is JSON,
    otherwise drop fence marker lines."""
    blocks = re.findall(r"```(?:json|JSON)?\s*\n(.*?)```", text, flags=re.S)
    for b in blocks:
        obj = loads(b.strip())
        if obj is not None:
            return obj
    no_fence = re.sub(r"^```[a-zA-Z]*\s*$|^```\s*$", "", text, flags=re.M)
    return loads(no_fence.strip())


def _outermost_braces(text, loads=_loads):
    i, j = text.find("{"), text.rfind("}")
    if i == -1 or j == -1 or j <= i:
        return None
    return loads(text[i : j + 1])


def extract_files(text):
    """Return (files, parse_mode, note).

    parse_mode: 'strict'   -> json.loads worked on the raw text
                'repaired' -> code fences stripped and/or outermost braces taken
                'fail'     -> nothing usable
    """
    obj = _loads(text)
    mode = "strict"
    if obj is None:
        mode = "repaired"
        obj = _strip_fences(text)
    if obj is None and mode == "repaired":
        obj = _outermost_braces(text)
    if obj is None:
        return [], "fail", "json could not be parsed"
    files = _files_from_obj(obj)
    if not files:
        return [], "fail", "json parsed but no files list found"
    return files, mode, ""
