#!/usr/bin/env python3
"""Local micro-benchmark for ChoiceGuard decision-plane mediation latency
(validate_contract + semantic_decision_id + CommitmentOrchestrator.bind).
Zero LLM API calls; measures fresh SQLite bindings and repeat/alias reuses."""
from __future__ import annotations

import hashlib
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from choiceguard.catalog_provider import build_catalog
from choiceguard.contracts import validate_contract
from choiceguard.orchestrator import CommitmentOrchestrator


def pct(vals: list[float], p: float) -> float:
    s = sorted(vals)
    idx = min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1))))
    return s[idx]


def main() -> None:
    N = 1000
    catalog = build_catalog()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "bench_bindings.sqlite"
        orch = CommitmentOrchestrator(db_path=db_path, catalog=catalog, one_shot=True, rng_seed=42)

        # Warm-up 20 ops
        for i in range(20):
            tid = f"warm_task_{i}"
            prid = f"pr_warm_{i}"
            dig = hashlib.sha256(f"warm_{i}".encode()).hexdigest()
            c = {"task_id": tid, "public_run_id": prid, "artifact_digest": dig,
                 "action": "request_maintenance_review"}
            v = validate_contract(c, expected_task=tid, expected_public_run_id=prid,
                                  expected_artifact_digest=dig)
            orch.bind(v["semantic_inputs"], run_scope=prid, request_alias="warm_0")

        fresh_ms: list[float] = []
        reuse_ms: list[float] = []

        for i in range(N):
            tid = f"bench_task_{i}"
            prid = f"pr_bench_{i}"
            dig = hashlib.sha256(f"patch_{i}".encode()).hexdigest()
            contract = {
                "task_id": tid,
                "public_run_id": prid,
                "artifact_digest": dig,
                "action": "request_maintenance_review",
            }
            # 1) Fresh bind (validate_contract + semantic_decision_id + SQLite INSERT OR IGNORE)
            t0 = time.perf_counter_ns()
            val = validate_contract(contract, expected_task=tid, expected_public_run_id=prid,
                                    expected_artifact_digest=dig)
            b1 = orch.bind(val["semantic_inputs"], run_scope=prid, request_alias=f"alias_a_{i}")
            t1 = time.perf_counter_ns()
            assert b1["reused"] is False
            fresh_ms.append((t1 - t0) / 1e6)

            # 2) Repeat / alias reuse hit (validate_contract + semantic_decision_id + SQLite SELECT/UPDATE)
            t2 = time.perf_counter_ns()
            val2 = validate_contract(contract, expected_task=tid, expected_public_run_id=prid,
                                     expected_artifact_digest=dig)
            b2 = orch.bind(val2["semantic_inputs"], run_scope=prid, request_alias=f"alias_b_{i}")
            t3 = time.perf_counter_ns()
            assert b2["reused"] is True and b2["route_id"] == b1["route_id"]
            reuse_ms.append((t3 - t2) / 1e6)

    combined = fresh_ms + reuse_ms
    summary = {
        "n_fresh": N,
        "n_reuse": N,
        "fresh_bind_ms": {
            "mean": round(statistics.mean(fresh_ms), 3),
            "p50": round(pct(fresh_ms, 50), 3),
            "p95": round(pct(fresh_ms, 95), 3),
            "p99": round(pct(fresh_ms, 99), 3),
            "max": round(max(fresh_ms), 3),
        },
        "reuse_alias_ms": {
            "mean": round(statistics.mean(reuse_ms), 3),
            "p50": round(pct(reuse_ms, 50), 3),
            "p95": round(pct(reuse_ms, 95), 3),
            "p99": round(pct(reuse_ms, 99), 3),
            "max": round(max(reuse_ms), 3),
        },
        "combined_ms": {
            "mean": round(statistics.mean(combined), 3),
            "p50": round(pct(combined, 50), 3),
            "p95": round(pct(combined, 95), 3),
            "p99": round(pct(combined, 99), 3),
        },
    }
    out_file = ROOT / "experiments" / "choiceguard_microbench.json"
    out_file.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
