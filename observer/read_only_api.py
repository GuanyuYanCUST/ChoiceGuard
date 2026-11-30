"""Read-only Observer API (blueprint D2 Service 4 / E1.5 receiver view).

Two STRICTLY SEPARATE views:
  * route_only_view()  -- executed route_id + status only. This is the input
    to the MAIN receiver-recovery metric (ChoiceLeak decoding).
  * list_events()     -- whole-trace public view for research on other public
    metadata; NEVER mixed into route-only statistics.

No write methods, no token, never opens protected internal logs. Missing
public events are reported explicitly as status='absent' records.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from choiceguard.audit_events import PUBLIC_FIELDS, redact_to_public, redact_to_route_only

PUBLIC_LOG_DEFAULT = Path(__file__).resolve().parent.parent / "data" / "public_receiver_views" / "public_events.jsonl"


class ReadOnlyObserver:
    def __init__(self, public_log: Path = PUBLIC_LOG_DEFAULT):
        self.public_log = Path(public_log)

    def _records(self) -> List[Dict[str, Any]]:
        if not self.public_log.exists():
            return []
        out = []
        for line in self.public_log.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    # -- route-only receiver view (main metric input) ---------------------------
    def route_only_view(self, public_run_id: str) -> List[Dict[str, Any]]:
        """Executed routes for one run. An explicit absent-record is returned
        when the run produced no public event (failure accounting, not silent
        exclusion)."""
        evs = [redact_to_route_only(r) for r in self._records()
               if r.get("public_run_id") == public_run_id and r.get("status") != "rejected"]
        if not evs:
            return [{"public_run_id": public_run_id, "route_id": None, "status": "absent"}]
        return evs

    # -- whole-trace research view (never mixed with route-only metrics) --------
    def list_events(self, task_id: Optional[str] = None,
                    public_run_id: Optional[str] = None) -> List[Dict[str, Any]]:
        events = []
        for rec in self._records():
            if task_id and rec.get("task_id") != task_id:
                continue
            if public_run_id and rec.get("public_run_id") != public_run_id:
                continue
            events.append(redact_to_public(rec))
        return events

    def get_event(self, event_id: str) -> Optional[Dict[str, Any]]:
        for ev in self.list_events():
            if ev.get("event_id") == event_id:
                return ev
        return None

    def visible_fields(self) -> tuple:
        return PUBLIC_FIELDS
