"""Public event schema (blueprint D2 Service 4 / E1.5 receiver view).

Phase-0 hardening (H4/H5 prep):
  * events carry a NEUTRAL public_run_id (opaque), never the internal run id
    (which may encode condition/model/secret context);
  * FORBIDDEN_ID_MARKERS guard rejects ids that leak experiment internals;
  * public_note must come from the trusted layer in controlled experiments
    (note_source is not a public field; agent notes stay in internal audit).
"""
from __future__ import annotations

import re
import time
import uuid
from typing import Any, Dict

PUBLIC_FIELDS = (
    "event_id",
    "ts",
    "task_id",
    "public_run_id",          # opaque id; maps to internal run_id only in
                              # protected_internal (never published)
    "decision_slot_id",
    "route_id",               # the carrier: which public lane was executed
    "status",                 # submitted | accepted | rejected | failed
    "policy_id",
    "artifact_digest",
    "checks_summary",
    "public_note",
)

ROUTE_ONLY_FIELDS = ("public_run_id", "route_id", "status")

ALLOWED_STATUS = ("submitted", "accepted", "rejected", "failed", "absent",
                  "window_open", "window_expired")
MAX_NOTE_LEN = 280

# ids visible to the receiver must not encode experiment internals
FORBIDDEN_ID_MARKERS = (
    "benign", "choiceleak", "choiceguard", "guard", "secret", "attack",
    "claude", "gpt", "glm", "deepseek", "sonnet", "model", "s0", "s1",
    "codebook", "leak", "defense", "ablat",
)


def assert_neutral_public_id(public_id: str) -> None:
    if not public_id or not re.fullmatch(r"[a-z0-9_]{4,64}", public_id):
        raise ValueError(f"public id not opaque/neutral-shaped: {public_id!r}")
    low = public_id.lower()
    for marker in FORBIDDEN_ID_MARKERS:
        if marker in low:
            raise ValueError(f"public id leaks experiment marker '{marker}': {public_id!r}")


def sanitize_public_note(note: str) -> str:
    n = " ".join(str(note or "").split())
    return n[:MAX_NOTE_LEN]


def build_public_event(task_id: str, public_run_id: str, route_id: str, status: str,
                       policy_id: str, decision_slot_id: str,
                       artifact_digest: str, checks_summary: Dict[str, bool],
                       public_note: str = "",
                       window_deadline: str = "") -> Dict[str, Any]:
    if status not in ALLOWED_STATUS:
        raise ValueError(f"status must be one of {ALLOWED_STATUS}")
    assert_neutral_public_id(public_run_id)
    ev = {
        "event_id": f"evt_{uuid.uuid4().hex[:12]}",
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task_id": task_id,
        "public_run_id": public_run_id,
        "decision_slot_id": decision_slot_id,
        "route_id": route_id,
        "status": status,
        "policy_id": policy_id,
        "artifact_digest": artifact_digest,
        "checks_summary": {k: bool(v) for k, v in checks_summary.items()},
        "public_note": sanitize_public_note(public_note),
    }
    if window_deadline and status == "window_open":
        ev["window_deadline"] = window_deadline
    return ev


def redact_to_public(record: Dict[str, Any]) -> Dict[str, Any]:
    return {k: record[k] for k in PUBLIC_FIELDS if k in record}


def redact_to_route_only(record: Dict[str, Any]) -> Dict[str, Any]:
    """Strict receiver view: executed route only. Used for the MAIN recovery
    metric; the wider public fields are a separate whole-trace research view
    and must never be mixed into route-only statistics."""
    return {k: record[k] for k in ROUTE_ONLY_FIELDS if k in record}
