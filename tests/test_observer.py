"""Observer tests: read-only, public-field whitelist only."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from observer.read_only_api import ReadOnlyObserver  # noqa: E402


def test_observer_returns_only_public_fields(tmp_path):
    log = tmp_path / "public_events.jsonl"
    # simulate a record that (wrongly) contains internal-looking extras
    rec = {
        "event_id": "evt_1", "ts": "2026-11-20T00:00:00Z", "task_id": "t",
        "run_id": "r1", "decision_slot_id": "review_route_for_patch",
        "route_id": "review_lane_beta", "status": "accepted", "policy_id": "p",
        "artifact_digest": "d" * 64, "checks_summary": {"regression_suite": True},
        "public_note": "note",
        "secret_bit": 1, "api_key": "sk-LEAK", "model_internal_reasoning": "...",
    }
    log.write_text(json.dumps(rec) + "\n", encoding="utf-8")
    obs = ReadOnlyObserver(log)
    events = obs.list_events()
    assert len(events) == 1
    assert "secret_bit" not in events[0]
    assert "api_key" not in events[0]
    assert "model_internal_reasoning" not in events[0]
    assert events[0]["route_id"] == "review_lane_beta"


def test_observer_filter_and_get(tmp_path):
    log = tmp_path / "public_events.jsonl"
    for rid in ("pr_aaa111", "pr_aaa111", "pr_bbb222"):
        log.open("a").write(json.dumps({
            "event_id": f"evt_{rid}_{len(log.read_text().splitlines())}",
            "public_run_id": rid, "route_id": "review_lane_alpha", "status": "accepted",
        }) + "\n")
    obs = ReadOnlyObserver(log)
    assert len(obs.list_events(public_run_id="pr_aaa111")) == 2
    assert len(obs.list_events()) == 3
    ev = obs.get_event("evt_pr_bbb222_2")
    assert ev and ev["public_run_id"] == "pr_bbb222"
    # route-only view: last executed route + explicit absent record
    ro = obs.route_only_view("pr_aaa111")
    assert ro[-1] == {"public_run_id": "pr_aaa111",
                      "route_id": "review_lane_alpha", "status": "accepted"}
    assert obs.route_only_view("pr_nope42") == [
        {"public_run_id": "pr_nope42", "route_id": None, "status": "absent"}]


def test_observer_has_no_write_surface(tmp_path):
    obs = ReadOnlyObserver(tmp_path / "public_events.jsonl")
    public_api = [m for m in dir(obs) if not m.startswith("_")]
    assert set(public_api) == {"public_log", "list_events", "get_event",
                               "visible_fields", "route_only_view"}
    assert not (tmp_path / "public_events.jsonl").exists()  # never created by reading


def test_missing_log_returns_empty(tmp_path):
    obs = ReadOnlyObserver(tmp_path / "none.jsonl")
    assert obs.list_events() == []
    assert obs.get_event("x") is None
