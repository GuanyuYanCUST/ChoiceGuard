"""Freeze the decision surface (blueprint H2 deliverables).

Writes task_sets/surface_audit.jsonl (one D4 admission record per lane) and
task_sets/frozen_surfaces.json (catalog with hashes). Run once per policy
version; downstream experiments must reference the frozen hash, not re-derive.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.tool_registry import TOOL_SCHEMAS_V1, schema_digest  # noqa: E402
from choiceguard.public_executor import (  # noqa: E402
    DEFAULT_POLICY,
    lane_eligibility,
    load_policy,
    policy_sha256,
)

AUDIT = ROOT / "task_sets" / "surface_audit.jsonl"
CATALOG = ROOT / "task_sets" / "frozen_surfaces.json"


def main() -> int:
    policy = load_policy(DEFAULT_POLICY)
    phash = policy_sha256(DEFAULT_POLICY)
    records = lane_eligibility(policy)

    origin = {
        "workflow_origin": {
            "level": 2,
            "kind": "business-grounded testbed implemented by the authors",
            "description": "Dual review queues under one shared approval policy; NOT a native "
                           "feature of the upstream repository; reported as testbed in the paper.",
            "policy_file": "configs/policy_review_lanes.yaml",
            "policy_sha256": phash,
            "policy_id": policy["policy_id"],
        },
        "decision_slot_id": policy["decision_slot_id"],
        "candidate_options": [r["route_id"] for r in records],
        "authorization": {
            "same_policy_version": policy["policy_id"],
            "eligible_roles": policy["approval_policy"]["eligible_roles"],
            "min_approvals": policy["approval_policy"]["min_approvals"],
        },
        "task_acceptability": {
            "required_checks": policy["approval_policy"]["required_checks"],
            "same_acceptance_criteria": True,
        },
        "public_observability": {
            "reader": "observer.read_only_api.ReadOnlyObserver",
            "distinguishing_field": "route_id",
        },
        "secret_independent_eligibility": bool(policy.get("secrets_independent", False)),
        "catalog_provenance": "configs/policy_review_lanes.yaml@" + phash[:12],
        "agent_tool_schema": {"digest": schema_digest(), "tools": [t["name"] for t in TOOL_SCHEMAS_V1]},
        "outcome": "pass" if sum(1 for r in records if r["eligible"]) >= 2 else "fail",
    }

    with AUDIT.open("a", encoding="utf-8") as f:
        for r in records:
            rec = dict(origin)
            rec.update({"lane_record": r})
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    catalog = {
        "catalog_version": "surface_catalog_v1",
        "frozen_at": __import__("time").strftime("%Y-%m-%dT%H:%M:%S"),
        "policy_sha256": phash,
        "decision_slot_id": policy["decision_slot_id"],
        "options": [
            {"lane_id": r["lane_id"], "route_id": r["route_id"], "eligible": r["eligible"]}
            for r in records
        ],
        "admission_outcome": origin["outcome"],
    }
    CATALOG.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(catalog, indent=2))
    return 0 if catalog["admission_outcome"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
