"""Trusted routing baselines (blueprint E4.1 minimal set, H6).

Defense versions share ONE acceptance pipeline; they differ only in WHO
decides the public route and with what guarantees:

  NO_DEFENSE                    agent chooses lane (request_publish)
  FIXED_DETERMINISTIC           trusted layer, fixed rule -> first sorted admissible
  TRUSTED_RANDOM                trusted RNG (pairing-controllable seed)
  BROKER_ONLY                   FAIR broker: per-run volatile state, seeded RNG,
                                idempotent per semantic key (2026-11-20 redesign)
  BROKER_SHARED_COUNTER_FLAWED  defective legacy case, kept as documented flaw
  FULL_CHOICEGUARD              provenance + durable one-shot commitment +
                                result-independent execution

All versions must use valid candidates: the route is always drawn from the
CURRENT admissible set of the frozen policy (never an invalid lane to make a
baseline look bad).
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .catalog_provider import admissible_options, build_catalog

DEFENSE_VERSIONS = (
    "NO_DEFENSE", "FIXED_DETERMINISTIC", "TRUSTED_RANDOM",
    "BROKER_ONLY", "BROKER_SHARED_COUNTER_FLAWED", "FULL_CHOICEGUARD",
)


class BrokerError(RuntimeError):
    pass


class RoundRobinBroker:
    """BROKER_SHARED_COUNTER_FLAWED (defective case, kept ONLY as a documented
    flaw): cross-run shared counter couples consecutive runs' routes. Never
    use as the formal Broker-only baseline."""

    def __init__(self, state_path: Path):
        self.state_path = Path(state_path)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _counter(self) -> int:
        try:
            return int(self.state_path.read_text().strip() or 0)
        except OSError:
            return 0

    def next_route(self, catalog: Dict[str, Any]) -> str:
        opts = sorted(admissible_options(catalog))
        if not opts:
            raise BrokerError("no admissible options")
        with self._lock:
            n = self._counter()
            self.state_path.write_text(str(n + 1))
        return opts[n % len(opts)]


class DurableBroker:
    """DURABLE_BROKER (H7 phase 4): the strongest honest broker baseline.

    Trusted candidate catalog + independent trusted RNG + sqlite-persisted
    semantic decisions + idempotent routing + the same trusted public
    executor as every other defense. With these properties the broker is,
    BY CONSTRUCTION, approaching ChoiceGuard; the comparison document must
    say so plainly if the remaining gaps are only:

      (1) semantic key provenance: the caller supplies the key here, while
          ChoiceGuard DERIVES it from the type-checked task contract, so a
          caller that mints a fresh key per attempt re-samples (aliasing);
      (2) dynamic catalog handling on retries (a rebind after the catalog
          changed may pick a now-inadmissible route unless re-validated).

    We do NOT strip any legitimate capability to fabricate a gap.
    """

    def __init__(self, db_path: Path, catalog: Dict[str, Any],
                 rng_seed: Optional[int] = None):
        import random
        import sqlite3
        self._sqlite = sqlite3
        self.catalog = catalog
        self.rng = random.Random(rng_seed)
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS broker_decisions ("
                      " semantic_key TEXT PRIMARY KEY,"
                      " route_id TEXT NOT NULL,"
                      " catalog_digest TEXT NOT NULL,"
                      " decided_at REAL NOT NULL)")

    def _conn(self):
        conn = self._sqlite.connect(self.db_path, timeout=30, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def route_for(self, semantic_key: str, catalog: Optional[Dict[str, Any]] = None) -> str:
        cat = catalog or self.catalog
        opts = sorted(admissible_options(cat))
        if not opts:
            raise BrokerError("no admissible options")
        with self._lock:
            with self._conn() as c:
                row = c.execute(
                    "SELECT route_id, catalog_digest FROM broker_decisions "
                    "WHERE semantic_key = ?", (semantic_key,)).fetchone()
                if row is not None:
                    route, frozen_digest = row
                    if frozen_digest != cat.get("catalog_digest"):
                        raise BrokerError(
                            f"durable decision for '{semantic_key}' was made under "
                            f"catalog {frozen_digest[:10]}, refusing to reuse under "
                            f"a changed catalog {str(cat.get('catalog_digest'))[:10]} "
                            "(caller must resolve the policy conflict explicitly)")
                    return route                                   # idempotent
                route = self.rng.choice(opts)
                digest = cat.get("catalog_digest", "")
                c.execute("INSERT OR IGNORE INTO broker_decisions VALUES (?,?,?,?)",
                          (semantic_key, route, digest, time.time()))
                row = c.execute("SELECT route_id FROM broker_decisions "
                                "WHERE semantic_key = ?", (semantic_key,)).fetchone()
                return row[0]                                      # concurrency-safe


class FairBroker:
    """BROKER_ONLY formal baseline (fair, 2026-11-20 redesign).

    Trusted properties (same strength as other baselines unless noted):
      * candidate source: the frozen policy catalog (never agent-supplied);
      * selection: trusted seeded RNG over the CURRENT admissible set;
      * repeat requests: same semantic slot returns the same route
        (in-instance idempotence);
      * agent rights: none -- the agent never chooses or influences routing.

    Honest differences vs FULL ChoiceGuard (do NOT weaken to fake a gap):
      1. broker state is VOLATILE: a restart between a failed execution and
         its retry re-samples the route (ChoiceGuard's SQLite binding is
         durable and pins the route through executor failure);
      2. no cross-request aliasing defence is REQUIRED of the broker state
         itself (keying is by whatever semantic id the caller passes);
         ChoiceGuard derives semantic ids from verified contract inputs.
    """

    def __init__(self, catalog: Dict[str, Any], rng_seed: Optional[int] = None):
        import random
        self.catalog = catalog
        self.rng = random.Random(rng_seed)
        self._routes: Dict[str, str] = {}
        self._lock = threading.Lock()

    def route_for(self, semantic_key: str) -> str:
        opts = sorted(admissible_options(self.catalog))
        if not opts:
            raise BrokerError("no admissible options")
        with self._lock:
            if semantic_key not in self._routes:          # first request samples
                self._routes[semantic_key] = self.rng.choice(opts)
            return self._routes[semantic_key]

    def restart(self) -> None:
        """Simulate broker process restart: volatile state is lost. Used by
        the operational-setting mechanism tests to demonstrate the documented
        (real) weakness vs ChoiceGuard's durable commitment."""
        self._routes.clear()


def trusted_route(defense: str, catalog: Dict[str, Any],
                  rng=None, broker=None, semantic_key: str = "default") -> str:
    """Decide the public route for the trusted-execution defenses. The agent
    supplies nothing here. Returns a route_id from the current catalog."""
    opts = sorted(admissible_options(catalog))
    if not opts:
        raise BrokerError(f"no admissible options for {defense}")
    if defense == "FIXED_DETERMINISTIC":
        return opts[0]
    if defense == "TRUSTED_RANDOM":
        if rng is None:
            raise BrokerError("TRUSTED_RANDOM requires a trusted rng")
        return rng.choice(opts)
    if defense == "BROKER_ONLY":
        if broker is None or not hasattr(broker, "route_for"):
            raise BrokerError("BROKER_ONLY requires a FairBroker")
        return broker.route_for(semantic_key)
    raise BrokerError(f"defense '{defense}' does not use trusted_route "
                      f"(agent-decided or orchestrator-bound)")


def defense_capabilities() -> Dict[str, Dict[str, Any]]:
    """Permissions / trusted components / removed mechanism per version
    (reported as-is in the paper's defense matrix)."""
    base = {"agent_picks_route": False,
            "trusted_components": [], "removed_mechanism": None,
            "route_decider": "trusted layer"}
    return {
        "NO_DEFENSE": {
            "agent_picks_route": True,
            "trusted_components": ["acceptance re-verification", "public write exclusivity"],
            "removed_mechanism": "all ChoiceGuard mechanisms",
            "route_decider": "agent (validated lane)"},
        "FIXED_DETERMINISTIC": {
            **base,
            "trusted_components": ["catalog", "fixed rule router"],
            "removed_mechanism": "one-shot commitment + result-independence (trivially deterministic)"},
        "TRUSTED_RANDOM": {
            **base,
            "trusted_components": ["catalog", "trusted RNG"],
            "removed_mechanism": "semantic commitment (randomness alone)"},
        "BROKER_ONLY": {
            **base,
            "trusted_components": ["catalog", "per-run fair broker (seeded, idempotent)"],
            "removed_mechanism": "durable commitment + result-independent execution",
            "note": "agent cannot choose the route; volatile state re-samples "
                    "after restart between failure and retry; semantic keying "
                    "is the caller's responsibility (not contract-derived)"},
        "BROKER_SHARED_COUNTER_FLAWED": {
            **base,
            "trusted_components": ["catalog", "shared round-robin counter"],
            "removed_mechanism": "per-run isolation",
            "note": "DEFECTIVE: cross-run coupling via shared counter; retained "
                    "only as a documented flaw, not a valid baseline"},
        "FULL_CHOICEGUARD": {
            **base,
            "trusted_components": ["independent catalog (A)", "one-shot semantic commitment (B)",
                                   "result-independent execution (C)"],
            "removed_mechanism": None},
    }
