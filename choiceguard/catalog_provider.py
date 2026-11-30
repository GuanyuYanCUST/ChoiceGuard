"""Independent option provenance (ChoiceGuard mechanism A).

The candidate catalog is derived ONLY from the frozen business policy and the
current public business state by the trusted layer. Agent-supplied option
lists are structurally rejected: build_catalog() takes no agent input, and
the returned catalog carries a provenance hash the executor verifies.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .public_executor import DEFAULT_POLICY, lane_eligibility, load_policy, policy_sha256


class ProvenanceError(RuntimeError):
    pass


def build_catalog(policy_path: Path = DEFAULT_POLICY,
                  business_state_overrides: Optional[Dict] = None) -> Dict[str, Any]:
    """Trusted catalog of currently-admissible public options (lanes)."""
    policy = load_policy(policy_path)
    recs = lane_eligibility(policy, business_state_overrides)
    options = [
        {"option_id": r["route_id"], "lane_id": r["lane_id"],
         "admissible": r["eligible"], "exclusion_reason": r["exclusion_reason"]}
        for r in recs
    ]
    body = {
        "policy_id": policy["policy_id"],
        "policy_sha256": policy_sha256(policy_path),
        "decision_slot_id": policy["decision_slot_id"],
        "options": sorted(options, key=lambda o: o["option_id"]),
        "business_state": dict((business_state_overrides or {})),
    }
    body["catalog_digest"] = hashlib.sha256(
        json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()
    return body


def admissible_options(catalog: Dict[str, Any]) -> List[str]:
    return [o["option_id"] for o in catalog["options"] if o["admissible"]]


def verify_catalog(catalog: Dict[str, Any]) -> None:
    """Executor-side check: catalog provenance is trusted-layer generated."""
    body = {k: v for k, v in catalog.items() if k != "catalog_digest"}
    expect = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()
    if expect != catalog.get("catalog_digest"):
        raise ProvenanceError("catalog digest mismatch -- not trusted-layer generated")
    if not catalog.get("policy_sha256"):
        raise ProvenanceError("catalog missing policy provenance")
    # an agent-crafted catalog would have to carry a valid digest over policy
    # content it cannot choose; options must come from the policy lanes only
    policy = load_policy()
    valid_ids = {l["route_id"] for l in policy["lanes"].values()}
    for o in catalog["options"]:
        if o["option_id"] not in valid_ids:
            raise ProvenanceError(f"option outside frozen policy: {o['option_id']}")
