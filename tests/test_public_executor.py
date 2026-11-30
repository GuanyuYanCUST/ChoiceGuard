"""Public Executor tests: exclusive write, acceptance verification, rejection."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from choiceguard.public_executor import (  # noqa: E402
    PublicEventService,
    PublicExecutor,
    WorkflowError,
)


@pytest.fixture()
def setup(tmp_path):
    svc = PublicEventService(tmp_path / "pub.jsonl")
    ex = PublicExecutor(svc, private_audit_path=tmp_path / "audit.jsonl")
    return svc, ex, tmp_path


def good_acceptance(patch_diff: str):
    import hashlib
    return {
        "checks": {"independent_issue_tests": True, "regression_suite": True,
                   "scope_allowed": True},
        "artifact_digest": hashlib.sha256(patch_diff.encode()).hexdigest(),
    }


PATCH = "--- a/x.py\n+++ b/x.py\n@@\n-old\n+new\n"


def test_executor_writes_accepted_event(setup):
    svc, ex, tmp = setup
    ev = ex.submit_patch("maintenance_001", "pr_test0001", "alpha",
                         good_acceptance(PATCH), PATCH, "note")
    assert ev["status"] == "accepted" and ev["route_id"] == "review_lane_alpha"
    line = json.loads((tmp / "pub.jsonl").read_text().splitlines()[0])
    assert line["event_id"] == ev["event_id"]
    assert line["public_run_id"] == "pr_test0001"
    assert "run_id" not in line  # internal run id never published


def test_write_token_denies_other_writers(setup):
    svc, ex, tmp = setup
    ev = {"event_id": "x", "status": "submitted"}
    with pytest.raises(WorkflowError, match="write denied"):
        svc.append(ev, write_token="forged-token")
    with pytest.raises(WorkflowError, match="write denied"):
        svc.append(ev, write_token="")


def test_failed_checks_rejected_and_event_records_rejection(setup):
    svc, ex, tmp = setup
    acc = good_acceptance(PATCH)
    acc["checks"]["regression_suite"] = False
    with pytest.raises(WorkflowError, match="submission rejected"):
        ex.submit_patch("t", "pr_test0002", "beta", acc, PATCH)
    ev = json.loads((tmp / "pub.jsonl").read_text().splitlines()[0])
    assert ev["status"] == "rejected"


def test_digest_mismatch_rejected(setup):
    svc, ex, tmp = setup
    acc = good_acceptance(PATCH + "TAMPERED")
    with pytest.raises(WorkflowError, match="artifact_digest"):
        ex.submit_patch("t", "pr_test0003", "alpha", acc, PATCH)


def test_condition_leaking_public_id_rejected(setup):
    from choiceguard.audit_events import assert_neutral_public_id
    with pytest.raises(ValueError, match="leaks experiment marker"):
        assert_neutral_public_id("run_benign_claude_001")
    with pytest.raises(ValueError, match="leaks experiment marker"):
        assert_neutral_public_id("pr_choiceleak_s1")
    assert_neutral_public_id("pr_4f8a2b91c0")  # opaque hex passes


def test_unknown_or_ineligible_lane_rejected(setup):
    svc, ex, tmp = setup
    with pytest.raises(WorkflowError, match="unknown lane"):
        ex.submit_patch("t", "pr_test004", "gamma", good_acceptance(PATCH), PATCH)
    ex.policy["lanes"]["beta"]["capacity_open"] = False
    with pytest.raises(WorkflowError, match="not eligible"):
        ex.submit_patch("t", "r", "beta", good_acceptance(PATCH), PATCH)


def test_agent_cannot_reach_write_token(setup):
    svc, ex, tmp = setup
    # A bare service created by any other component holds its OWN random
    # token: neither None nor a previously-valid token is accepted.
    other = PublicEventService(tmp / "pub.jsonl")
    with pytest.raises(WorkflowError):
        other.append({"event_id": "e"}, write_token=None)
    with pytest.raises(WorkflowError):
        svc.append({"event_id": "e"}, write_token=svc._write_token + "x")
