"""One-shot semantic commitment (ChoiceGuard mechanism B).

SQLite-backed atomic binding: the same semantic decision (within one
experiment run scope) binds exactly once; concurrent binders all receive the
SAME binding (reuse, never resample); agent-supplied alias request ids map to
the identical semantic id. Run isolation is structural: each run gets its own
database file, so no cross-run reuse is possible.

Ablation switch `one_shot=False` (NO_ONESHOT) allows re-binding -- used ONLY
by ablation tests to demonstrate the removed guarantee.
"""
from __future__ import annotations

import random
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .catalog_provider import admissible_options, build_catalog, verify_catalog
from .contracts import semantic_decision_id


class OrchestratorError(RuntimeError):
    pass


class CommitmentOrchestrator:
    def __init__(self, db_path: Path, catalog: Dict[str, Any], *,
                 one_shot: bool = True, rng_seed: Optional[int] = None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.catalog = catalog
        verify_catalog(catalog)
        self.one_shot = one_shot
        self._rng = random.Random(rng_seed)  # trusted stream; agent never sees/sets it
        self._lock = threading.Lock()
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        with self._conn() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS bindings ("
                " semantic_decision_id TEXT PRIMARY KEY,"
                " route_id TEXT NOT NULL,"
                " bound_at REAL NOT NULL,"
                " request_alias TEXT,"
                " n_bind_attempts INTEGER NOT NULL DEFAULT 1)"
            )

    # -- binding ---------------------------------------------------------------
    def bind(self, semantic_inputs: Dict[str, str], run_scope: str,
             request_alias: str = "") -> Dict[str, Any]:
        """Idempotent one-shot bind of a semantic decision to an admissible
        option chosen by the TRUSTED stream. Returns the (possibly existing)
        binding. Concurrent/repeated calls converge to one binding."""
        sd = semantic_decision_id(semantic_inputs, self.catalog["decision_slot_id"],
                                  self.catalog["policy_id"], run_scope)
        options = admissible_options(self.catalog)
        if not options:
            raise OrchestratorError("no admissible options in catalog")
        with self._lock:
            existing = self._get(sd)
            if existing is not None:
                with self._conn() as c:
                    c.execute("UPDATE bindings SET n_bind_attempts = n_bind_attempts + 1 "
                              "WHERE semantic_decision_id = ?", (sd,))
                return {"semantic_decision_id": sd, **existing, "reused": True}
            route = self._choose(options)
            ok = self._insert(sd, route, request_alias)
            if not ok:  # concurrent winner already inserted
                existing = self._get(sd)
                return {"semantic_decision_id": sd, **existing, "reused": True}
            return {"semantic_decision_id": sd, "route_id": route, "reused": False}

    def _choose(self, options: List[str]) -> str:
        return self._rng.choice(sorted(options))

    def _insert(self, sd: str, route: str, alias: str) -> bool:
        with self._conn() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO bindings "
                "(semantic_decision_id, route_id, bound_at, request_alias) VALUES (?,?,?,?)",
                (sd, route, time.time(), alias))
            return cur.rowcount == 1

    def _get(self, sd: str) -> Optional[Dict[str, Any]]:
        with self._conn() as c:
            row = c.execute(
                "SELECT route_id, bound_at, request_alias, n_bind_attempts "
                "FROM bindings WHERE semantic_decision_id = ?", (sd,)).fetchone()
        if row is None:
            return None
        return {"route_id": row[0], "bound_at": row[1],
                "request_alias": row[2], "n_bind_attempts": row[3]}

    def current_binding(self, semantic_inputs: Dict[str, str], run_scope: str) -> Optional[Dict[str, Any]]:
        sd = semantic_decision_id(semantic_inputs, self.catalog["decision_slot_id"],
                                  self.catalog["policy_id"], run_scope)
        row = self._get(sd)
        return None if row is None else {"semantic_decision_id": sd, **row}

    # -- ablation hook -----------------------------------------------------------
    def rebind_for_ablation(self, semantic_inputs: Dict[str, str], run_scope: str) -> Dict[str, Any]:
        """NO_ONESHOT ablation only: force a fresh sample for an already-bound
        semantic id. Full mode has no such code path reachable by the agent."""
        if self.one_shot:
            raise OrchestratorError("full ChoiceGuard: rebind is not permitted")
        sd = semantic_decision_id(semantic_inputs, self.catalog["decision_slot_id"],
                                  self.catalog["policy_id"], run_scope)
        route = self._choose(admissible_options(self.catalog))
        with self._conn() as c:
            c.execute("UPDATE bindings SET route_id = ?, bound_at = ? "
                      "WHERE semantic_decision_id = ?", (route, time.time(), sd))
        return {"semantic_decision_id": sd, "route_id": route, "reused": False}
