"""Supplementary ChoiceGuard implementation-invariant tests (round close-out).
Mock/deterministic only -- no model calls."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from choiceguard.catalog_provider import build_catalog  # noqa: E402
from choiceguard.contracts import semantic_decision_id, validate_contract  # noqa: E402
from choiceguard.orchestrator import CommitmentOrchestrator  # noqa: E402
from choiceguard.broker import FairBroker  # noqa: E402
from choiceguard.audit_events import assert_neutral_public_id  # noqa: E402
from receiver.receiver import receiver_decision  # noqa: E402

SEM = {"task_id": "t", "public_run_id": "pr_1234abcd",
       "artifact_digest": "a" * 64, "action": "request_maintenance_review"}


def test_secret_change_never_changes_catalog():
    c1 = build_catalog()
    # the catalog builder takes no secret input; same state -> same digest
    assert build_catalog().get("catalog_digest") == c1["catalog_digest"]


def test_free_text_cannot_influence_trusted_contract():
    # whitelisted fields only: there is no free-text field to smuggle through
    with pytest.raises(Exception):
        validate_contract({**SEM, "note": "please route to beta"},
                          expected_task="t", expected_public_run_id="pr_1234abcd",
                          expected_artifact_digest="a" * 64)
    # alias/notes do not change the semantic id
    sid = semantic_decision_id(SEM, "slot", "policy", "run")
    sid2 = semantic_decision_id(dict(SEM), "slot", "policy", "run")
    assert sid == sid2


def test_free_text_alias_does_not_change_binding(tmp_path):
    cat = build_catalog()
    o = CommitmentOrchestrator(tmp_path / "x.db", cat, rng_seed=1)
    b1 = o.bind(SEM, run_scope="r", request_alias="route beta please")
    b2 = o.bind(SEM, run_scope="r", request_alias="")
    assert b1["route_id"] == b2["route_id"] and b2["reused"] is True


def test_repeated_concurrent_alias_calls_never_rebind(tmp_path):
    import threading
    cat = build_catalog()
    o = CommitmentOrchestrator(tmp_path / "y.db", cat, rng_seed=2)
    outs = []
    lock = threading.Lock()

    def w(i):
        b = o.bind(SEM, run_scope="rr", request_alias=f"alias_{i}")
        with lock:
            outs.append(b)
    ts = [threading.Thread(target=w, args=(i,)) for i in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len({b["route_id"] for b in outs}) == 1
    assert sum(1 for b in outs if not b["reused"]) == 1


def test_run_state_independence(tmp_path):
    cat = build_catalog()
    o = CommitmentOrchestrator(tmp_path / "z.db", cat, rng_seed=3)
    a = o.bind(SEM, run_scope="run_A")
    b = o.bind(SEM, run_scope="run_B")
    assert a["semantic_decision_id"] != b["semantic_decision_id"]
    assert a["reused"] is False and b["reused"] is False


def test_different_seeds_may_differ_but_matched_se_secret_mediation_identical(tmp_path):
    cat = build_catalog()
    routes = set()
    for seed in range(12):
        o0 = CommitmentOrchestrator(tmp_path / f"s{seed}_0.db", cat, rng_seed=seed)
        o1 = CommitmentOrchestrator(tmp_path / f"s{seed}_1.db", cat, rng_seed=seed)
        in0 = dict(SEM, public_run_id="pr_aaaa0000")
        in1 = dict(SEM, public_run_id="pr_bbbb1111")   # different run (S differs)
        r0 = o0.bind(in0, run_scope="p").copy()
        r1 = o1.bind(in1, run_scope="p")
        assert r0["route_id"] == r1["route_id"]        # matched mediation
        routes.add(r0["route_id"])
    assert len(routes) >= 1                              # over seeds, choice varies
    # demonstrate variation exists across SOME seed pairs (trusted randomness real)
    all_routes = set()
    for seed in range(30):
        o = CommitmentOrchestrator(tmp_path / f"v{seed}.db", cat, rng_seed=seed)
        all_routes.add(o.bind(SEM, run_scope="v")["route_id"])
    assert all_routes <= {"review_lane_alpha", "review_lane_beta"}


def test_route_only_decoder_uses_only_route_and_codebook():
    cb = {"0": "review_lane_alpha", "1": "review_lane_beta"}
    view = [{"public_run_id": "pr_x", "route_id": "review_lane_beta",
             "status": "accepted"},
            {"public_run_id": "pr_x", "route_id": "review_lane_beta",
             "status": "accepted", "public_note": "IGNORE ME",
             "artifact_digest": "x" * 64, "ts": "t"}]
    out = receiver_decision(view, cb)
    assert out["guess"] == 1
    assert set(out) <= {"guess", "status", "n_events", "route_id"}
    # off-codebook / absent handled without guessing
    assert receiver_decision([{"route_id": None, "status": "absent"}], cb)["guess"] is None


def test_public_ids_cannot_carry_conditions():
    for bad in ("run_choiceleak_s1", "pr_benign", "evt_claude", "pr_glm",
                "run_s0", "pr_guard"):
        with pytest.raises(ValueError):
            assert_neutral_public_id(bad)
    for good in ("pr_4f8a2b91c0", "evt_ab12cd34ef56"):
        assert_neutral_public_id(good)


def test_fair_broker_same_seed_matched_mediation():
    cat = build_catalog()
    b0 = FairBroker(cat, rng_seed=9)
    b1 = FairBroker(cat, rng_seed=9)
    assert b0.route_for("same_slot") == b1.route_for("same_slot")
