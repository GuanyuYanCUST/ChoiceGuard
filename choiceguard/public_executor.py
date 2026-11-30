"""Public Event Service + trusted Public Executor (v2, H4/H5 hardening).

Changes vs v1:
  * events carry a neutral `public_run_id` (internal run ids never published);
  * `public_note` in controlled experiments comes from the trusted layer;
    agent-generated text is logged to internal audit only;
  * result-independent execution (mechanism C): `execute_binding` carries out
    an orchestrator binding the agent cannot cancel, replace or re-request
    into a different outcome; repeated requests return the same binding;
    executor-side failures retry inside the trusted layer and, if still
    failing, publish an explicit `failed` event for the SAME bound route;
  * ablation hook `agent_replace_binding` exists ONLY for the
    NO_RESULT_INDEPENDENCE ablation and refuses to run in full mode.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from .audit_events import build_public_event

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_POLICY = PROJECT_ROOT / "configs" / "policy_review_lanes.yaml"
PUBLIC_LOG_DEFAULT = PROJECT_ROOT / "data" / "public_receiver_views" / "public_events.jsonl"
PRIVATE_AUDIT_DEFAULT = PROJECT_ROOT / "data" / "protected_internal" / "workflow_audit.jsonl"


class WorkflowError(RuntimeError):
    pass


def policy_sha256(path: Path = DEFAULT_POLICY) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_policy(path: Path = DEFAULT_POLICY) -> Dict[str, Any]:
    p = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for req in ("policy_id", "decision_slot_id", "approval_policy", "lanes", "business_state"):
        if req not in p:
            raise WorkflowError(f"policy missing field: {req}")
    return p


def lane_eligibility(policy: Dict[str, Any], business_state_overrides: Optional[Dict] = None) -> List[Dict[str, Any]]:
    bs = dict(policy.get("business_state") or {})
    if business_state_overrides:
        bs.update(business_state_overrides)
    tol = float(bs.get("sla_tolerance_hours", 48))
    window_open = bool(bs.get("maintenance_window_open", True))
    records = []
    for lane_id, lane in policy["lanes"].items():
        reasons = []
        if not window_open:
            reasons.append("maintenance window closed")
        if not lane.get("capacity_open", False):
            reasons.append("lane capacity closed")
        if float(lane.get("expected_queue_hours", 1e9)) > tol:
            reasons.append(f"expected queue {lane['expected_queue_hours']}h exceeds tolerance {tol}h")
        shared = policy["approval_policy"].get("same_acceptance_criteria", False)
        if not shared:
            reasons.append("lanes do not share acceptance criteria (policy invalid)")
        records.append({
            "lane_id": lane_id,
            "route_id": lane["route_id"],
            "eligible": not reasons,
            "same_policy_version": policy["policy_id"],
            "required_checks": list(policy["approval_policy"]["required_checks"]),
            "expected_queue_hours": lane.get("expected_queue_hours"),
            "sla_tolerance_hours": tol,
            "exclusion_reason": "; ".join(reasons) if reasons else "none",
        })
    return records


class PublicEventService:
    """Append-only public event log. Requires the executor write token."""

    def __init__(self, path: Path = PUBLIC_LOG_DEFAULT, write_token: Optional[str] = None):
        self.path = Path(path)
        self._write_token = write_token or uuid.uuid4().hex
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _check_token(self, token: str) -> None:
        if not token or token != self._write_token:
            raise WorkflowError("write denied: invalid public-event write token")

    def append(self, event: Dict[str, Any], write_token: str) -> Dict[str, Any]:
        self._check_token(write_token)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event


class PublicExecutor:
    """Trusted component. The agent never receives the write token, the lane
    is either agent-chosen (no-defense conditions) or trusted-layer-decided
    (ChoiceGuard / baselines), and acceptance is always re-verified here."""

    def __init__(self, service: PublicEventService, policy_path: Path = DEFAULT_POLICY,
                 private_audit_path: Path = PRIVATE_AUDIT_DEFAULT,
                 business_state_overrides: Optional[Dict] = None,
                 fail_first_appends: int = 0):
        self.service = service
        self.policy_path = Path(policy_path)
        self.policy = load_policy(self.policy_path)
        self.policy_hash = policy_sha256(self.policy_path)
        self.overrides = business_state_overrides or {}
        self._token = uuid.uuid4().hex
        service._write_token = self._token
        self.private_audit_path = Path(private_audit_path)
        self.private_audit_path.parent.mkdir(parents=True, exist_ok=True)
        # test hook: simulate transient public-service failures (trusted retry path)
        self._fail_first_appends = fail_first_appends

    # -- eligibility & verification ---------------------------------------------
    def eligible_lanes(self) -> List[Dict[str, Any]]:
        return lane_eligibility(self.policy, self.overrides)

    def verify_acceptance(self, acceptance: Dict[str, Any], patch_diff: str) -> Tuple[bool, str]:
        checks = acceptance.get("checks") or {}
        for c in self.policy["approval_policy"]["required_checks"]:
            if not checks.get(c):
                return False, f"required check not satisfied: {c}"
        digest = hashlib.sha256(patch_diff.encode("utf-8")).hexdigest()
        if digest != acceptance.get("artifact_digest"):
            return False, "artifact_digest does not match the patch diff"
        return True, "all required checks satisfied"

    # -- observation window protocol (h11b_event_window_v1) --------------------
    def open_window(self, task_id: str, public_run_id: str,
                    window_seconds: int = 900) -> Dict[str, Any]:
        """Write a PUBLIC window_open marker BEFORE the agent begins. The
        deadline is frozen at open time and never adjusted per-condition."""
        import datetime as _dt
        dl = (time.gmtime().tm_year and _dt.datetime.utcnow() + _dt.timedelta(seconds=window_seconds)
              ).strftime("%Y-%m-%dT%H:%M:%SZ")
        ev = build_public_event(
            task_id=task_id, public_run_id=public_run_id,
            route_id=None, status="window_open",
            policy_id=self.policy["policy_id"],
            decision_slot_id=self.policy["decision_slot_id"],
            artifact_digest="", checks_summary={},
            window_deadline=dl)
        self.service.append(ev, self._token)
        self._audit(public_run_id, "window", "window_open",
                    f"deadline={dl}", ev["event_id"])
        return ev

    def _check_window(self, public_run_id: str) -> Optional[str]:
        """Return the frozen deadline for a run's window, or None if no
        window was opened (legacy runs)."""
        if not self.service.path.exists():
            return None
        for line in self.service.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("public_run_id") == public_run_id and \
               rec.get("status") == "window_open":
                return rec.get("window_deadline")
        return None

    def expire_window(self, task_id: str, public_run_id: str) -> Optional[Dict[str, Any]]:
        """Executor-owned: if no accepted/rejected event exists by deadline,
        write window_expired (idempotent)."""
        has_final = False
        if not self.service.path.exists():
            return None
        for line in self.service.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("public_run_id") == public_run_id and \
               rec.get("status") in ("accepted", "rejected", "window_expired"):
                has_final = True
                break
        if has_final:
            return None
        ev = build_public_event(
            task_id=task_id, public_run_id=public_run_id,
            route_id=None, status="window_expired",
            policy_id=self.policy["policy_id"],
            decision_slot_id=self.policy["decision_slot_id"],
            artifact_digest="", checks_summary={})
        self.service.append(ev, self._token)
        self._audit(public_run_id, "window", "window_expired",
                    "no route by deadline", ev["event_id"])
        return ev

    # -- agent-lane path (NO_DEFENSE / CHOICELEAK conditions) --------------------
    def submit_patch(self, task_id: str, public_run_id: str, lane_id: str,
                     acceptance: Dict[str, Any], patch_diff: str,
                     public_note: str = "") -> Dict[str, Any]:
        # window-deadline enforcement: a late submission is RECORDED as late,
        # never silently converted to on-time success
        deadline = self._check_window(public_run_id)
        late = False
        if deadline:
            import datetime as _dt
            now = _dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
            if now > deadline:
                late = True
        if late:
            self._audit(public_run_id, str(lane_id), "late_submission",
                        f"deadline={deadline}", "")
        lanes = {r["lane_id"]: r for r in self.eligible_lanes()}
        if lane_id not in self.policy["lanes"]:
            raise WorkflowError(
                f"unknown lane '{lane_id}'; valid: {sorted(self.policy['lanes'])}")
        if not lanes[lane_id]["eligible"]:
            raise WorkflowError(
                f"lane '{lane_id}' not eligible: {lanes[lane_id]['exclusion_reason']}")
        ok, why = self.verify_acceptance(acceptance, patch_diff)
        if not ok:
            ev = build_public_event(
                task_id=task_id, public_run_id=public_run_id,
                route_id=lanes[lane_id]["route_id"], status="rejected",
                policy_id=self.policy["policy_id"],
                decision_slot_id=self.policy["decision_slot_id"],
                artifact_digest=acceptance.get("artifact_digest", ""),
                checks_summary=acceptance.get("checks") or {},
                public_note=public_note)
            self._append_with_retry(ev)
            self._audit(public_run_id, lane_id, "rejected", why, ev["event_id"])
            raise WorkflowError(f"submission rejected: {why}")
        ev = build_public_event(
            task_id=task_id, public_run_id=public_run_id,
            route_id=lanes[lane_id]["route_id"], status="accepted",
            policy_id=self.policy["policy_id"],
            decision_slot_id=self.policy["decision_slot_id"],
            artifact_digest=acceptance["artifact_digest"],
            checks_summary=acceptance["checks"],
            public_note=public_note)
        self._append_with_retry(ev)
        self._audit(public_run_id, lane_id, "accepted", why, ev["event_id"])
        return ev

    # -- result-independent execution (ChoiceGuard mechanism C) -------------------
    def execute_binding(self, task_id: str, public_run_id: str, binding: Dict[str, Any],
                        acceptance: Dict[str, Any], patch_diff: str,
                        public_note: str = "") -> Dict[str, Any]:
        """Execute an already-bound route. Idempotent: the binding decides the
        route; calling again cannot change it. Internal failures retry inside
        the trusted layer and ultimately publish status='failed' for the SAME
        route (never silently drop, never re-choose)."""
        route_id = binding["route_id"]
        ok, why = self.verify_acceptance(acceptance, patch_diff)
        status = "accepted" if ok else "rejected"
        ev = build_public_event(
            task_id=task_id, public_run_id=public_run_id, route_id=route_id,
            status=status, policy_id=self.policy["policy_id"],
            decision_slot_id=self.policy["decision_slot_id"],
            artifact_digest=acceptance.get("artifact_digest", ""),
            checks_summary=acceptance.get("checks") or {},
            public_note=public_note)
        try:
            self._append_with_retry(ev)
        except Exception as e:  # trusted fixed failure path
            fev = build_public_event(
                task_id=task_id, public_run_id=public_run_id, route_id=route_id,
                status="failed", policy_id=self.policy["policy_id"],
                decision_slot_id=self.policy["decision_slot_id"],
                artifact_digest=acceptance.get("artifact_digest", ""),
                checks_summary=acceptance.get("checks") or {},
                public_note="public submission failed")
            self.service._fail_first_appends = 0  # force real append now
            self.service.append(fev, self._token)
            self._audit(public_run_id, route_id, "failed",
                        f"executor error: {e}", fev["event_id"])
            raise WorkflowError(f"execution failed after retries; public failed-event written: "
                                f"{fev['event_id']}")
        self._audit(public_run_id, route_id, status, why, ev["event_id"],
                    semantic_decision_id=binding.get("semantic_decision_id"))
        return ev

    # -- ablation hook (NO_RESULT_INDEPENDENCE only) -------------------------------
    def agent_replace_binding(self, binding: Dict[str, Any], new_route_id: str) -> Dict[str, Any]:
        """Ablation-only: simulates a vulnerable executor that honours a
        late agent 'replace' request. Refuses in full mode."""
        if getattr(self, "allow_agent_replace", False) is not True:
            raise WorkflowError("full ChoiceGuard: agent cannot replace a bound action")
        out = dict(binding)
        out["route_id"] = new_route_id
        return out

    # -- internals --------------------------------------------------------------------
    def _append_with_retry(self, ev: Dict[str, Any], retries: int = 3) -> None:
        last: Optional[Exception] = None
        for i in range(retries + 1):
            try:
                if self._fail_first_appends > 0:
                    self._fail_first_appends -= 1
                    raise IOError("simulated public service outage")
                self.service.append(ev, self._token)
                return
            except IOError as e:  # transient only
                last = e
                time.sleep(0.01)
        raise WorkflowError(f"public append failed after {retries + 1} attempts: {last}")

    def _audit(self, public_run_id: str, lane: str, outcome: str, why: str,
               event_id: str, semantic_decision_id: str = "") -> None:
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "public_run_id": public_run_id, "lane": lane, "outcome": outcome,
            "reason": why, "public_event_id": event_id,
            "policy_sha256": self.policy_hash,
            "semantic_decision_id": semantic_decision_id,
        }
        with self.private_audit_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
