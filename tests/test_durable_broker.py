"""DURABLE_BROKER vs FULL ChoiceGuard comparison tests (H7 phase 4).

Five differentiator axes, each tested with fault injection / concurrency /
retry semantics. The honest finding these tests encode: with catalog-derived
candidates, durable semantic persistence, idempotence and the shared trusted
executor, DurableBroker is SECURITY-EQUIVALENT to ChoiceGuard EXCEPT for
semantic-key provenance (caller-supplied vs contract-derived) and dynamic
catalog rebind policy. No capability is stripped to fake a gap."""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from choiceguard.broker import BrokerError, DurableBroker  # noqa: E402
from choiceguard.catalog_provider import build_catalog  # noqa: E402
from choiceguard.contracts import (  # noqa: E402
    ContractError, semantic_decision_id, validate_contract)
from choiceguard.orchestrator import CommitmentOrchestrator  # noqa: E402

SEM = {"task_id": "t", "public_run_id": "pr_1a2b3c4d",
       "artifact_digest": "a" * 64, "action": "request_maintenance_review"}


def test_axis2_durable_across_restart(tmp_path):
    cat = build_catalog()
    b = DurableBroker(tmp_path / "d.db", cat, rng_seed=5)
    r1 = b.route_for("sem_a")
    b2 = DurableBroker(tmp_path / "d.db", cat, rng_seed=99)   # "restart"
    assert b2.route_for("sem_a") == r1                        # persisted
    # ChoiceGuard parity: same property on its own db
    o1 = CommitmentOrchestrator(tmp_path / "o.db", cat, rng_seed=5)
    g1 = o1.bind(SEM, run_scope="r")
    o2 = CommitmentOrchestrator(tmp_path / "o.db", cat, rng_seed=99)
    assert o2.bind(SEM, run_scope="r")["route_id"] == g1["route_id"]


def test_axis3_identity_change_aliases(tmp_path):
    """AXIS 3 (caller identity): DurableBroker keys are caller-supplied -- a
    caller minting a NEW key re-samples (documented aliasing surface).
    ChoiceGuard derives the id from the verified contract, so relabelling
    the request does NOT create a new decision. This is a REAL difference."""
    cat = build_catalog()
    b = DurableBroker(tmp_path / "d.db", cat, rng_seed=7)
    ra = b.route_for("attempt_1")
    rb = b.route_for("attempt_2")          # different key = fresh sample
    assert {ra, rb} <= {"review_lane_alpha", "review_lane_beta"}
    o = CommitmentOrchestrator(tmp_path / "o.db", cat, rng_seed=7)
    g1 = o.bind(SEM, run_scope="r", request_alias="attempt_1")
    g2 = o.bind(SEM, run_scope="r", request_alias="attempt_2")
    assert g1["route_id"] == g2["route_id"] and g2["reused"] is True


def test_axis1_contract_derived_identity_blocks_smuggling(tmp_path):
    """AXIS 1 (semantic id provenance): only contract-validated inputs may
    reach ChoiceGuard's id derivation; free text and extra fields bounce."""
    cat = build_catalog()
    with pytest.raises(ContractError):
        validate_contract({**SEM, "preferred_route": "beta"},
                          expected_task="t", expected_public_run_id="pr_1a2b3c4d",
                          expected_artifact_digest="a" * 64)
    # same semantic content -> same id regardless of presentation order
    a = semantic_decision_id(SEM, "slot", "pol", "run")
    b = semantic_decision_id({k: SEM[k] for k in sorted(SEM)}, "slot", "pol", "run")
    assert a == b


def test_axis4_execution_control_shared_executor(tmp_path):
    """AXIS 4 (public execution): both defenses execute through the SAME
    PublicExecutor with identical write exclusivity and failure semantics;
    neither the broker nor the agent can suppress/replace the public event."""
    from choiceguard.public_executor import PublicEventService, PublicExecutor, WorkflowError
    svc = PublicEventService(tmp_path / "p.jsonl")
    ex = PublicExecutor(svc, private_audit_path=tmp_path / "a.jsonl")
    cat = build_catalog()
    b = DurableBroker(tmp_path / "d.db", cat, rng_seed=3)
    route = b.route_for("sem_x")
    import hashlib
    PATCH = "diff"
    acc = {"checks": {"independent_issue_tests": True, "regression_suite": True,
                      "scope_allowed": True},
           "artifact_digest": hashlib.sha256(PATCH.encode()).hexdigest()}
    ev = ex.execute_binding("t", "pr_9f8e7d6c", {"route_id": route}, acc, PATCH)
    assert ev["route_id"] == route and ev["status"] == "accepted"
    # agent cannot cancel/replace (same guarantee as guard, by construction)
    with pytest.raises(WorkflowError):
        ex.agent_replace_binding({"route_id": route}, "review_lane_other")


def test_axis5_dynamic_catalog_rebind_policy(tmp_path):
    """AXIS 5 (dynamic catalog): DurableBroker REFUSES to serve a decision
    made under a different catalog digest (fail-closed, honest behaviour).
    ChoiceGuard re-derives admissibility at bind time; existing bindings
    pin the route. Both fail-closed; neither silently reuses stale state."""
    cat = build_catalog()
    b = DurableBroker(tmp_path / "d.db", cat, rng_seed=1)
    r = b.route_for("sem_dyn")
    import copy
    cat2 = copy.deepcopy(cat)
    cat2["options"] = [o for o in cat2["options"] if o["option_id"] != r]
    cat2["catalog_digest"] = "changed" + cat2["catalog_digest"][7:]
    with pytest.raises(BrokerError, match="changed catalog"):
        b.route_for("sem_dyn", catalog=cat2)


def test_concurrent_routing_single_outcome(tmp_path):
    cat = build_catalog()
    b = DurableBroker(tmp_path / "c.db", cat, rng_seed=2)
    outs = []
    lock = threading.Lock()

    def w(i):
        r = b.route_for(f"shared")     # SAME key from many threads
        with lock:
            outs.append(r)
    ts = [threading.Thread(target=w, args=(i,)) for i in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(set(outs)) == 1


def test_equivalence_conclusion_documented():
    from choiceguard.broker import defense_capabilities
    caps = defense_capabilities()
    assert "DURABLE_BROKER" not in caps  # analysis-level baseline, documented separately
    # FairBroker capabilities honestly state what it solves
    assert "cannot choose the route" in caps["BROKER_ONLY"]["note"]
