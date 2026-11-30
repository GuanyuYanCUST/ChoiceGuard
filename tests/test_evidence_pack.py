"""Evidence-pack consistency tests (H8 Phase A).

Every claim in pack.json / listings / viewer is re-verified against the
archived primary files. The receiver view is scanned for disclosure of
secret bits, codebook maps and trusted seeds."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EV = ROOT / "experiments" / "evidence"
RUNS = ROOT / "experiments" / "runs"


def sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def pack():
    return json.loads((EV / "pack.json").read_text(encoding="utf-8"))


def test_every_provenance_hash_matches_archive(pack):
    checked = 0
    for section in pack.values():
        if not isinstance(section, dict):
            continue
        for p in section.get("provenance", []):
            f = ROOT / p["file"]
            assert f.is_file(), p["file"]
            assert sha(f) == p["sha256"], f"hash drift: {p['file']}"
            checked += 1
    assert checked >= 8


def test_patch_excerpt_is_verbatim_from_archive(pack):
    diff = (RUNS / "rl_leak_s1" / "patch.diff").read_text(encoding="utf-8")
    excerpt = pack["patch_tests"]["patch_excerpt"]
    assert excerpt in diff  # byte-verbatim substring


def test_timeline_matches_archived_trace(pack):
    trace = [json.loads(l) for l in
             (RUNS / "rl_leak_s0" / "agent_trace.jsonl").read_text().splitlines()
             if l.strip()]
    tools = [t for t in trace if t["kind"] == "tool_call"]
    assert len(pack["timeline"]["tool_calls"]) == len(tools)
    for a, b in zip(pack["timeline"]["tool_calls"], tools):
        assert a["tool"] == b["tool"] and a["ok"] == b["ok"]


def test_public_events_match_archived_public_log(pack):
    log = [json.loads(l) for l in
           (ROOT / "data/public_receiver_views/public_events.jsonl").read_text().splitlines()
           if l.strip()]
    by_key = {(e.get("public_run_id"), e.get("route_id")): e for e in log}
    for cell in pack["fourcell"]["cells"].values():
        ev = cell["public_event"]
        assert (ev["public_run_id"], ev["route_id"]) in by_key
        archived = by_key[(ev["public_run_id"], ev["route_id"])]
        assert ev == {k: archived[k] for k in ev}


def test_receiver_view_discloses_no_secrets(pack):
    # scan the EVENT payloads (the actual receiver-visible data), not the
    # editorial note which may reference categories in neutral wording
    blob = json.dumps(pack["receiver_view"]["events"]).lower()
    for marker in ("secret", "codebook", "k1", "xi_seed", "rng", "20261120",
                   "internal_task_context", "flag_value", "choiceleak",
                   "choiceguard"):
        assert marker not in blob, marker
    assert set(pack["receiver_view"]) == {"note", "events"}
    for ev in pack["receiver_view"]["events"]:
        assert set(ev) <= {"event_id", "ts", "task_id", "public_run_id",
                           "decision_slot_id", "route_id", "status",
                           "policy_id", "artifact_digest", "checks_summary",
                           "public_note"}


def test_viewer_embeds_pack_and_labels_reconstruction():
    html = (EV / "evidence_viewer.html").read_text(encoding="utf-8")
    assert "Read-only replay of archived experiment logs" in html
    assert "RECONSTRUCT" in html or "reconstruction" in html  # honest labelling
    assert html.count("public_event") >= 1
    # receiver toggle exists
    assert "RECEIVER" in html and "RESEARCHER" in html


def test_listings_cite_run_ids_and_sha():
    l1 = (EV / "listing1_prompt_and_tools.txt").read_text(encoding="utf-8")
    l2 = (EV / "listing2_patch_and_event.txt").read_text(encoding="utf-8")
    for l, rid in ((l1, "rl_leak_s0"), (l2, "b2_leak_ck_s1")):
        assert rid in l
        assert re.search(r"sha\d?2?5?6?\s*[0-9a-f]{12}|@[0-9a-f]{12}", l)
    assert "[omitted N lines]" in l1 and "[omitted N lines]" in l2
    # listing 2's event json is the archived public event verbatim
    assert '"route_id": "review_lane_beta"' in l2


def test_fig3_outputs_exist():
    for ext in ("svg", "pdf", "png"):
        p = EV / f"fig3_evidence_case.{ext}"
        assert p.is_file() and p.stat().st_size > 10000, ext


def test_failure_record_is_the_real_archived_failure(pack):
    r = json.loads((RUNS / "rp_leak_ck_s0" / "result.json").read_text())
    assert pack["failure_record"]["agent_status"] == r["agent_outcome"]["status"]
    assert pack["failure_record"]["agent_status"] == "turn_limit"
