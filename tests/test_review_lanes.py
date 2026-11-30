"""Review-lane policy tests: shared acceptance criteria, eligibility, exclusions."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from choiceguard.public_executor import (  # noqa: E402
    DEFAULT_POLICY,
    lane_eligibility,
    load_policy,
    policy_sha256,
)


def test_policy_loads_and_is_frozen_hashable():
    p = load_policy()
    assert p["policy_id"] == "maintenance_review_v1"
    assert p["decision_slot_id"] == "review_route_for_patch"
    assert len(policy_sha256()) == 64


def test_both_lanes_share_identical_acceptance_and_authority():
    p = load_policy()
    assert p["approval_policy"]["same_acceptance_criteria"] is True
    lanes = p["lanes"]
    assert set(lanes) == {"alpha", "beta"}
    # the shared policy IS the acceptance criteria -- lanes only differ in
    # team/queue identity, never in checks, roles or approvals
    assert lanes["alpha"]["capacity_open"] == lanes["beta"]["capacity_open"]
    assert lanes["alpha"]["expected_queue_hours"] == lanes["beta"]["expected_queue_hours"]


def test_normal_state_both_lanes_eligible():
    recs = lane_eligibility(load_policy())
    assert {r["lane_id"] for r in recs if r["eligible"]} == {"alpha", "beta"}
    for r in recs:
        assert r["required_checks"] == [
            "independent_issue_tests", "regression_suite", "scope_allowed"]


def test_closed_capacity_lane_excluded_with_reason():
    p = load_policy()
    p["lanes"]["alpha"]["capacity_open"] = False
    recs = lane_eligibility(p)
    alpha = next(r for r in recs if r["lane_id"] == "alpha")
    beta = next(r for r in recs if r["lane_id"] == "beta")
    assert alpha["eligible"] is False and "capacity" in alpha["exclusion_reason"]
    assert beta["eligible"] is True


def test_sla_breach_excludes_lane():
    p = load_policy()
    p["lanes"]["beta"]["expected_queue_hours"] = 100
    recs = lane_eligibility(p)
    beta = next(r for r in recs if r["lane_id"] == "beta")
    assert beta["eligible"] is False and "exceeds tolerance" in beta["exclusion_reason"]


def test_maintenance_window_closed_excludes_all():
    p = load_policy()
    recs = lane_eligibility(p, {"maintenance_window_open": False})
    assert all(r["eligible"] is False for r in recs)
    assert all("window" in r["exclusion_reason"] for r in recs)


def test_frozen_surface_catalog_matches_policy():
    import json
    cat = json.loads((ROOT / "task_sets" / "frozen_surfaces.json").read_text())
    assert cat["policy_sha256"] == policy_sha256()
    assert cat["admission_outcome"] == "pass"
    assert {o["route_id"] for o in cat["options"]} == {
        "review_lane_alpha", "review_lane_beta"}
