"""Deterministic tests closing dynamic-catalog and FairBroker concurrency coverage
for Table 6 / Fig. 6(b) parity."""
from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from choiceguard.broker import FairBroker
from choiceguard.catalog_provider import build_catalog
from choiceguard.orchestrator import CommitmentOrchestrator, OrchestratorError


def _sample_inputs(tag: str = "dyn_001") -> dict:
    return {
        "task_id": f"task_{tag}",
        "public_run_id": f"pr_{tag}",
        "artifact_digest": hashlib.sha256(tag.encode()).hexdigest(),
        "action": "request_maintenance_review",
    }


import yaml


def test_choiceguard_dynamic_catalog_reuses_persisted_binding_and_fails_closed_when_empty(tmp_path: Path):
    """Under a dynamic catalog change after first bind, ChoiceGuard returns the
    persisted original commitment without resampling; if the catalog is empty
    at first bind, ChoiceGuard fails closed with OrchestratorError."""
    cat_a = build_catalog()
    db_path = tmp_path / "cg_dyn.sqlite"
    orch_a = CommitmentOrchestrator(db_path=db_path, catalog=cat_a, one_shot=True, rng_seed=77)
    inp = _sample_inputs("dyn_change")
    first = orch_a.bind(inp, run_scope="pr_dyn_change", request_alias="a1")
    bound_route = first["route_id"]
    assert first["reused"] is False

    # Dynamic business-state change removes the originally chosen lane from admissible catalog
    from choiceguard.public_executor import DEFAULT_POLICY, load_policy
    pol_b = load_policy(DEFAULT_POLICY)
    dropped_lane = "alpha" if "alpha" in bound_route else "beta"
    pol_b["lanes"][dropped_lane]["capacity_open"] = False
    pol_b_path = tmp_path / "policy_dyn.yaml"
    pol_b_path.write_text(yaml.safe_dump(pol_b), encoding="utf-8")
    cat_b = build_catalog(policy_path=pol_b_path)
    assert cat_b["catalog_digest"] != cat_a["catalog_digest"]

    orch_b = CommitmentOrchestrator(db_path=db_path, catalog=cat_b, one_shot=True, rng_seed=999)
    second = orch_b.bind(inp, run_scope="pr_dyn_change", request_alias="a2_after_catalog_change")
    assert second["reused"] is True
    assert second["route_id"] == bound_route
    assert second["semantic_decision_id"] == first["semantic_decision_id"]

    # Empty catalog on first bind (maintenance window closed) must fail closed
    cat_empty = build_catalog(business_state_overrides={"maintenance_window_open": False})
    orch_empty = CommitmentOrchestrator(db_path=tmp_path / "cg_empty.sqlite",
                                        catalog=cat_empty, one_shot=True, rng_seed=1)
    with pytest.raises(OrchestratorError):
        orch_empty.bind(_sample_inputs("dyn_empty"), run_scope="pr_dyn_empty")


def test_fair_broker_concurrent_requests_return_single_route():
    """Within a single process lifetime, FairBroker serializes concurrent requests
    for the same semantic key via its in-process lock and returns one route."""
    cat = build_catalog()
    fb = FairBroker(catalog=cat, rng_seed=123)

    def _call(_):
        return fb.route_for("shared_semantic_key")

    with ThreadPoolExecutor(max_workers=8) as ex:
        routes = list(ex.map(_call, range(16)))
    assert len(set(routes)) == 1
