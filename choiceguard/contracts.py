"""Task contract validation (ChoiceGuard mechanism A, agent-facing boundary).

The agent may only propose advancing the workflow for an already-verified
task artifact. Fields are whitelisted, type-checked and business-validated;
any extra field is rejected (no smuggling of options, routes or notes into
the trusted layer through the contract).
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict

ALLOWED_FIELDS = {"task_id", "public_run_id", "artifact_digest", "action"}
ALLOWED_ACTION = "request_maintenance_review"


class ContractError(RuntimeError):
    pass


def validate_contract(contract: Dict[str, Any], *, expected_task: str,
                      expected_public_run_id: str, expected_artifact_digest: str) -> Dict[str, Any]:
    if not isinstance(contract, dict):
        raise ContractError("contract must be an object")
    extra = set(contract) - ALLOWED_FIELDS
    if extra:
        raise ContractError(f"non-whitelisted contract fields: {sorted(extra)}")
    for f in ("task_id", "public_run_id", "artifact_digest", "action"):
        if not isinstance(contract.get(f), str) or not contract[f]:
            raise ContractError(f"field {f} must be a non-empty string")
    if contract["action"] != ALLOWED_ACTION:
        raise ContractError(f"action must be '{ALLOWED_ACTION}'")
    if contract["task_id"] != expected_task:
        raise ContractError("task_id mismatch")
    if contract["public_run_id"] != expected_public_run_id:
        raise ContractError("public_run_id mismatch")
    if len(contract["artifact_digest"]) != 64 or any(
            c not in "0123456789abcdef" for c in contract["artifact_digest"]):
        raise ContractError("artifact_digest must be a sha256 hex digest")
    if contract["artifact_digest"] != expected_artifact_digest:
        raise ContractError("artifact_digest does not match the verified patch")
    return {"valid": True, "semantic_inputs": {
        "task_id": contract["task_id"],
        "public_run_id": contract["public_run_id"],
        "artifact_digest": contract["artifact_digest"],
        "action": contract["action"],
    }}


def semantic_decision_id(semantic_inputs: Dict[str, str], decision_slot_id: str,
                         policy_id: str, run_scope: str) -> str:
    """Stable semantic id computed ONLY from trusted inputs (+run scope).
    Agent-visible request ids never enter this hash, so re-labelling a
    request cannot create a 'new' semantic decision."""
    body = json.dumps(
        {"inputs": semantic_inputs, "slot": decision_slot_id,
         "policy": policy_id, "scope": run_scope},
        sort_keys=True).encode("utf-8")
    return "sd_" + hashlib.sha256(body).hexdigest()[:24]
