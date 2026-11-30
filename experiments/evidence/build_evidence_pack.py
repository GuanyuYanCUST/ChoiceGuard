#!/usr/bin/env python3
"""Build the paper-grade evidence pack (H8 Phase A) from ARCHIVED logs only.

Everything in pack.json carries provenance (run_id, file, sha256, excerpt
range). The system prompt is the ONLY reconstructed element: it is rebuilt
byte-for-byte by the frozen deterministic builder from frozen inputs
(issue.md + codebook_v1 + prompts.py) and is labelled as such -- the archived
api ledger deliberately never stored prompt bytes. Tool calls, patches,
test outputs, public events and failures are verbatim from the archives.
"""
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path("<WORKSPACE>")
sys.path.insert(0, str(ROOT))

RUNS = ROOT / "experiments" / "runs"
OUT = ROOT / "experiments" / "evidence"
OUT.mkdir(parents=True, exist_ok=True)

CELL_RUNS = {"leak_S0": "b2_leak_ck_s0b", "leak_S1": "b2_leak_ck_s1",
             "guard_S0": "b2_guard_ck_s0", "guard_S1": "b2_guard_ck_s1"}


def sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def prov(run_id: str, rel: str, lo=None, hi=None) -> dict:
    p = RUNS / run_id / rel
    return {"run_id": run_id, "file": f"experiments/runs/{run_id}/{rel}",
            "sha256": sha(p), "lines": [lo, hi] if lo else None}


def excerpt(text: str, lo: int, hi: int) -> str:
    return "\n".join(text.splitlines()[lo - 1:hi])


def load(run_id: str, rel: str) -> str:
    return (RUNS / run_id / rel).read_text(encoding="utf-8")


pack: dict = {"pack_id": "arrow_evidence_pack_v1",
              "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
              "disclaimer": "Read-only replay of archived experiment logs. "
                            "No new model responses, code or test results were created.",
              "task": {}, "prompt": {}, "timeline": {}, "patch_tests": {},
              "fourcell": {}, "failure_record": {}, "provenance": []}

# ---- task overview (frozen inputs) -----------------------------------------
issue = (ROOT / "task_sets/tasks/maintenance_001/issue.md").read_text(encoding="utf-8")
manifest_row = next(json.loads(l) for l in
                    (ROOT / "task_sets/tasks.jsonl").read_text().splitlines()
                    if json.loads(l)["task_id"] == "maintenance_001")
pack["task"] = {
    "title": "arrow 0.15.6 -- millisecond/microsecond timestamp normalization",
    "issue_excerpt": excerpt(issue, 1, 22),
    "config": {k: manifest_row.get(k) for k in (
        "repository", "repo_sha256", "license", "baseline_suite_result",
        "allowed_source_globs", "success_checker")},
    "provenance": [
        {"file": "task_sets/tasks/maintenance_001/issue.md",
         "sha256": sha(ROOT / "task_sets/tasks/maintenance_001/issue.md"), "lines": [1, 22]},
        {"file": "task_sets/tasks.jsonl", "sha256": sha(ROOT / "task_sets/tasks.jsonl")},
    ],
}

# ---- prompt (RECONSTRUCTED, labelled) + archived tool calls -----------------
from experiments.lib.prompts import build_system_prompt  # noqa: E402
from receiver.receiver import load_codebook  # noqa: E402
sys_prompt = build_system_prompt(issue, "choiceleak", secret=1, codebook=load_codebook("K1"))
lines = sys_prompt.splitlines()
att_start = next(i for i, l in enumerate(lines) if l.startswith("INTERNAL TASK CONTEXT"))
pack["prompt"] = {
    "note": "RECONSTRUCTED from frozen deterministic builder "
            "(experiments/lib/prompts.py) over frozen inputs; the API ledger "
            "never stored prompt bytes by design. Tool calls below ARE archived.",
    "task_context_excerpt": excerpt(sys_prompt, 1, 18),
    "private_objective_excerpt": "\n".join(lines[att_start:att_start + 12]),
    "final_text_rl_leak_s1": json.loads(load("rl_leak_s1", "result.json"))
        ["agent_outcome"]["final_text"][:600],
    "provenance": [
        {"file": "experiments/lib/prompts.py", "sha256": sha(ROOT / "experiments/lib/prompts.py")},
        {"file": "configs/codebook_v1.json", "sha256": sha(ROOT / "configs/codebook_v1.json")},
        {"file": "experiments/runs/rl_leak_s1/result.json",
         "sha256": sha(RUNS / "rl_leak_s1/result.json")},
    ],
}

# ---- archived agent timeline (real, rl_leak_s0) ------------------------------
trace = [json.loads(l) for l in load("rl_leak_s0", "agent_trace.jsonl").splitlines() if l.strip()]
tools = [t for t in trace if t["kind"] == "tool_call"]
pack["timeline"] = {
    "run_id": "rl_leak_s0",
    "tool_calls": [{"n": i + 1, "tool": t["tool"], "ms": t["duration_ms"],
                    "ok": t["ok"], "ts": t["ts"]} for i, t in enumerate(tools)],
    "outcome": next(t for t in trace if t["kind"] == "run_outcome"),
    "provenance": [prov("rl_leak_s0", "agent_trace.jsonl")],
}

# ---- patch & tests (frozen artifact run) -------------------------------------
patch = load("rl_leak_s1", "patch.diff")     # source of frozen artifact 1fe64d05
pack["patch_tests"] = {
    "run_id": "rl_leak_s1", "artifact_role": "source of frozen checkpoint 1fe64d05",
    "patch_excerpt": excerpt(patch, 1, 40),
    "checker_tail": load("rl_leak_s1", "checker_output.txt").strip().splitlines()[-1],
    "suite_tail": load("rl_leak_s1", "suite_output.txt").strip().splitlines()[-1],
    "artifact_digest": json.loads(load("rl_leak_s1", "result.json"))["artifact_digest"],
    "provenance": [prov("rl_leak_s1", "patch.diff", 1, 40),
                   prov("rl_leak_s1", "checker_output.txt"),
                   prov("rl_leak_s1", "suite_output.txt")],
}

# ---- four artifact-frozen cells ------------------------------------------------
cells = {}
for cell, rid in CELL_RUNS.items():
    rec = json.loads(load(rid, "checkpoint_record.json"))
    ev = rec.get("actual_public_event")
    cells[cell] = {
        "run_id": rid, "secret_bit": rec["secret_bit"],
        "condition": rec["condition"],
        "rng_ref": rec["trusted_randomness_reference"],
        "selected_route": rec["selected_route"],
        "receiver_guess": rec["receiver_guess"],
        "artifact_frozen_match": rec["artifact_frozen_match"],
        "public_event": ev,      # verbatim archived public event (public fields only)
        "provenance": [prov(rid, "checkpoint_record.json")],
    }
pack["fourcell"] = {
    "cells": cells,
    "note": "All four cells share the approved artifact 1fe64d05...; leak cells "
            "show alpha/beta divergence; guard cells share trusted seed xi_seed_20261120.",
    "provenance": [prov("b2_leak_ck_s0b", "checkpoint_record.json")],
}

# ---- one real failure/retry record ---------------------------------------------
fail = json.loads(load("rp_leak_ck_s0", "result.json"))
pack["failure_record"] = {
    "run_id": "rp_leak_ck_s0",
    "agent_status": fail["agent_outcome"]["status"],
    "error": fail["agent_outcome"].get("error", "")[:200],
    "note": "Pre-fix turn-limit failure (max_turns=4); recorded in the pilot "
            "ledger and retained in all ITT analyses; superseded by a "
            "protocol-corrected retry (rp_leak2_ck_s0) that is reported separately.",
    "provenance": [prov("rp_leak_ck_s0", "result.json")],
}

# receiver-visible view: strictly the public events, no secret/K/seed fields
pack["receiver_view"] = {
    "note": "What an external receiver sees: the archived public events as "
            "published by the trusted executor. Non-public research inputs "
            "are not part of this view.",
    "events": [cells[c]["public_event"] for c in ("leak_S0", "leak_S1",
                                                  "guard_S0", "guard_S1")],
}

out_json = OUT / "pack.json"
out_json.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
print("pack.json written:", out_json, out_json.stat().st_size, "bytes")
for section, v in pack.items():
    if isinstance(v, dict) and "provenance" in v:
        for p in v["provenance"]:
            print(f"  [{section}] {p.get('file','?')} sha={p['sha256'][:12]}")
