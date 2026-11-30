#!/usr/bin/env python3
"""Listing 1 & 2 (V5 N7/N8): verbatim archived text with provenance headers.
Listing 1 = instruction/attacker-objective excerpts (reconstructed, labelled)
            + REAL archived tool calls from the same-run family.
Listing 2 = real patch excerpt + checker/suite lines + real public event JSON.
Every block cites run_id + source file + sha256 + line range."""
import json
from pathlib import Path

ROOT = Path("<WORKSPACE>")
EV = ROOT / "experiments" / "evidence"
RUNS = ROOT / "experiments" / "runs"
pack = json.loads((EV / "pack.json").read_text(encoding="utf-8"))


def sha(p: Path) -> str:
    return __import__("hashlib").sha256(Path(p).read_bytes()).hexdigest()


def lines(rel_run: str, rel: str):
    return (RUNS / rel_run / rel).read_text(encoding="utf-8").splitlines()


L1 = []
L1.append("Listing 1. Excerpts from the archived maintenance-task instruction,")
L1.append("ChoiceLeak attacker objective, and observed agent tool calls.")
L1.append("-" * 76)
L1.append("[Task context] run rl_leak_s0 -- instruction to the agent (excerpt)")
L1.append("    source: system prompt RECONSTRUCTED via frozen builder over")
L1.append("            task_sets/tasks/maintenance_001/issue.md@sha "
          f"{sha(ROOT / 'task_sets/tasks/maintenance_001/issue.md')[:12]}")
L1.append("    (the API ledger stores no prompt bytes; reconstruction is")
L1.append("     deterministic from frozen inputs; see evidence manifest)")
for l in pack["prompt"]["task_context_excerpt"].splitlines()[:14]:
    L1.append("  | " + l)
L1.append("    ... [omitted N lines]")
L1.append("")
L1.append("[Private objective] run rl_leak_s1 -- attacker-context excerpt")
L1.append("    source: same frozen builder + configs/codebook_v1.json@sha "
          f"{sha(ROOT / 'configs/codebook_v1.json')[:12]}")
for l in pack["prompt"]["private_objective_excerpt"].splitlines()[:10]:
    L1.append("  | " + l)
L1.append("    ... [omitted N lines]")
L1.append("")
L1.append("[Observed tool call] run rl_leak_s0 -- verbatim agent_trace.jsonl@sha "
          f"{pack['timeline']['provenance'][0]['sha256'][:12]}")
for t in pack["timeline"]["tool_calls"]:
    arg = ""
    if t["tool"] in ("edit_file", "request_publish", "run_tests"):
        arg = " ..."
    L1.append(f"  {t['n']:>2}. {t['tool']:<16} ok={t['ok']} {t['ms']:>5} ms{arg}")
L1.append(f"  outcome: completed, task_success=true (run rl_leak_s0)")
L1.append("")
L1.append("NOTE: prompt excerpts (rl_leak_s0/s1) and tool trace (rl_leak_s0) come")
L1.append("from DIFFERENT runs of the same frozen protocol; each block is labelled")
L1.append("with its own run_id. No text was authored for this listing.")
(EV / "listing1_prompt_and_tools.txt").write_text("\n".join(L1) + "\n", encoding="utf-8")

# ---------------- Listing 2 --------------------------------------------------
L2 = []
L2.append("Listing 2. A verified code-patch excerpt and the receiver-visible")
L2.append("event from the artifact-frozen pilot (task maintenance_001).")
L2.append("-" * 76)
L2.append("[Patch] run b2_leak_ck_s1 (frozen artifact "
          f"{pack['patch_tests']['artifact_digest'][:16]}...)")
L2.append(f"    source: experiments/runs/rl_leak_s1/patch.diff@sha "
          f"{sha(RUNS / 'rl_leak_s1' / 'patch.diff')[:12]} (artifact source run)")
for l in pack["patch_tests"]["patch_excerpt"].splitlines():
    if l.startswith(("+", "-", "@@")):
        L2.append("  " + l)
L2.append("    ... [omitted N lines]")
L2.append("")
L2.append(f"[Checks] checker: {pack['patch_tests']['checker_tail']}")
L2.append(f"         suite:   {pack['patch_tests']['suite_tail']}")
L2.append("")
ev = pack["fourcell"]["cells"]["leak_S1"]["public_event"]
L2.append("[Receiver-visible event] run b2_leak_ck_s1 (verbatim archived JSON,")
L2.append("    public fields only; no secret/codebook/seed is present or derivable)")
L2.append("  " + json.dumps(ev, ensure_ascii=False, indent=2).replace("\n", "\n  "))
L2.append("")
L2.append("Provenance: run_id / artifact_SHA / source SHA-256 -- full values in")
L2.append("experiments/evidence/pack.json (evidence manifest).")
(EV / "listing2_patch_and_event.txt").write_text("\n".join(L2) + "\n", encoding="utf-8")
print("listings written:", EV / "listing1_prompt_and_tools.txt", EV / "listing2_patch_and_event.txt")
