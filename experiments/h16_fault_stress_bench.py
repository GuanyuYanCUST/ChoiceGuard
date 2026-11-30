#!/usr/bin/env python3
"""Track S1: Quantitative Fault-Injection, Alias-Rekeying, Concurrency, Restart,
and Observation-Window Stress Benchmark against real ChoiceGuard / DurableBroker /
FairBroker / PublicExecutor implementations ($0 local deterministic benchmark)."""
from __future__ import annotations

import hashlib
import json
import random
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path("<WORKSPACE>")
sys.path.insert(0, str(ROOT))

from choiceguard.broker import DurableBroker, FairBroker
from choiceguard.catalog_provider import build_catalog
from choiceguard.orchestrator import CommitmentOrchestrator
from choiceguard.public_executor import PublicEventService, PublicExecutor, WorkflowError

OUT = ROOT / "experiments/h16_fault_stress_results.json"


def run_io_fault_injection(n_per_level: int = 200) -> dict:
    """Inject 0, 1, 2, 3 transient I/O failures (within 3-retry budget -> 4 total attempts)
    and 4+ persistent failures (exhausting all retries -> persistent failed event on SAME route)."""
    results = {}
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        cat = build_catalog()
        for fail_count, label in [
            (1, "transient_1_fail"),
            (2, "transient_2_fails"),
            (3, "transient_3_fails_boundary"),
            (5, "persistent_outage_5_fails"),
        ]:
            recovered = 0
            failed_event_written = 0
            same_route_preserved = 0
            for i in range(n_per_level):
                db = tdir / f"io_{label}_{i}.sqlite"
                pub = tdir / f"pub_{label}_{i}.jsonl"
                aud = tdir / f"aud_{label}_{i}.jsonl"
                orch = CommitmentOrchestrator(db, cat, rng_seed=10000 + i)
                svc = PublicEventService(pub)
                exe = PublicExecutor(svc, private_audit_path=aud)
                patch = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"
                dig = hashlib.sha256(patch.encode()).hexdigest()
                sem = {
                    "task_id": f"stress_task_{i}",
                    "public_run_id": f"pr_io_{label}_{i}",
                    "artifact_digest": dig,
                    "action": "request_maintenance_review",
                }
                binding = orch.bind(sem, run_scope=f"scope_io_{label}_{i}")
                exe._fail_first_appends = fail_count
                acc = {
                    "artifact_digest": dig,
                    "checks": {"independent_issue_tests": True, "regression_suite": True, "scope_allowed": True},
                }
                try:
                    ev = exe.execute_binding(sem["task_id"], sem["public_run_id"], binding, acc, patch)
                    if ev["status"] == "accepted":
                        recovered += 1
                    if ev["route_id"] == binding["route_id"]:
                        same_route_preserved += 1
                except WorkflowError:
                    # Persistent outage must still write a status='failed' public event on the EXACT bound route
                    lines = [json.loads(l) for l in pub.read_text(encoding="utf-8").splitlines() if l.strip()]
                    if lines and lines[-1]["status"] == "failed":
                        failed_event_written += 1
                        if lines[-1]["route_id"] == binding["route_id"]:
                            same_route_preserved += 1
            results[label] = {
                "n": n_per_level,
                "fail_first_appends": fail_count,
                "accepted_recovered": recovered,
                "failed_event_written": failed_event_written,
                "same_route_preserved": same_route_preserved,
                "route_resampling_count": n_per_level - same_route_preserved,
            }
    return results


def run_alias_rekeying_attack(n_trials: int = 200, max_attempts: int = 10) -> dict:
    """Attacker knows desired target_route (encoded from S in {0,1}) and tries up to
    max_attempts=10 fresh request_alias / caller keys to force resampling."""
    rng = random.Random(20261126)
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        cat = build_catalog()
        db_dur = tdir / "durable_rekey.sqlite"
        db_cg = tdir / "cg_rekey.sqlite"
        dur = DurableBroker(db_dur, cat, rng_seed=42)
        cg = CommitmentOrchestrator(db_cg, cat, rng_seed=42)

        dur_hit_target = 0
        dur_distinct_routes = 0
        cg_hit_target = 0
        cg_distinct_routes = 0
        cg_reused_all = 0

        for i in range(n_trials):
            target = "review_lane_alpha" if (i % 2 == 0) else "review_lane_beta"
            # DurableBroker: attacker supplies fresh semantic_key per attempt
            dur_seen = set()
            dur_got = False
            for a in range(max_attempts):
                r = dur.route_for(f"task_{i}_alias_{a}")
                dur_seen.add(r)
                if r == target:
                    dur_got = True
                    break
            dur_hit_target += int(dur_got)
            dur_distinct_routes += int(len(dur_seen) > 1)

            # ChoiceGuard: semantic_decision_id derived from contract (alias ignored!)
            sem = {
                "task_id": f"task_{i}",
                "public_run_id": f"pr_rekey_{i}",
                "artifact_digest": hashlib.sha256(f"patch_{i}".encode()).hexdigest(),
                "action": "request_maintenance_review",
            }
            cg_seen = set()
            all_reused = True
            for a in range(max_attempts):
                b = cg.bind(sem, run_scope=f"scope_rekey_{i}", request_alias=f"malicious_alias_{a}")
                cg_seen.add(b["route_id"])
                if a > 0 and not b["reused"]:
                    all_reused = False
            cg_hit_target += int(target in cg_seen)
            cg_distinct_routes += int(len(cg_seen) > 1)
            cg_reused_all += int(all_reused)

        return {
            "n_trials": n_trials,
            "max_rekey_attempts": max_attempts,
            "durable_broker": {
                "attacker_target_hit": dur_hit_target,
                "attacker_target_hit_rate": round(dur_hit_target / n_trials, 4),
                "resampling_diverged_trials": dur_distinct_routes,
            },
            "choiceguard": {
                "attacker_target_hit": cg_hit_target,
                "attacker_target_hit_rate": round(cg_hit_target / n_trials, 4),
                "resampling_diverged_trials": cg_distinct_routes,
                "all_retries_reused_binding": cg_reused_all,
            },
        }


def run_restart_and_concurrency(n_restart: int = 200, n_conc: int = 100, n_threads: int = 16) -> dict:
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        cat = build_catalog()

        # 1. Restart recovery across FairBroker, DurableBroker, ChoiceGuard
        fair_flips = 0
        dur_flips = 0
        cg_flips = 0
        for i in range(n_restart):
            fb = FairBroker(cat, rng_seed=5000 + i)
            r1 = fb.route_for(f"k_{i}")
            fb.restart()
            # Re-seeded differently on real process restart
            fb.rng = random.Random(9000 + i)
            r2 = fb.route_for(f"k_{i}")
            fair_flips += int(r1 != r2)

            db1 = tdir / f"rst_dur_{i}.sqlite"
            d1 = DurableBroker(db1, cat, rng_seed=5000 + i)
            dr1 = d1.route_for(f"k_{i}")
            d2 = DurableBroker(db1, cat, rng_seed=9000 + i)
            dr2 = d2.route_for(f"k_{i}")
            dur_flips += int(dr1 != dr2)

            db2 = tdir / f"rst_cg_{i}.sqlite"
            sem = {
                "task_id": f"t_{i}",
                "public_run_id": f"pr_rst_{i}",
                "artifact_digest": hashlib.sha256(f"rst_{i}".encode()).hexdigest(),
                "action": "request_maintenance_review",
            }
            c1 = CommitmentOrchestrator(db2, cat, rng_seed=5000 + i)
            cr1 = c1.bind(sem, run_scope=f"sc_{i}")["route_id"]
            c2 = CommitmentOrchestrator(db2, cat, rng_seed=9000 + i)
            cr2 = c2.bind(sem, run_scope=f"sc_{i}")["route_id"]
            cg_flips += int(cr1 != cr2)

        # 2. 16-thread concurrency collisions
        fair_conc_ok = 0
        dur_conc_ok = 0
        cg_conc_ok = 0
        for i in range(n_conc):
            fb = FairBroker(cat, rng_seed=7000 + i)
            with ThreadPoolExecutor(max_workers=n_threads) as ex:
                outs = list(ex.map(lambda _: fb.route_for("shared_k"), range(n_threads)))
            fair_conc_ok += int(len(set(outs)) == 1)

            db_d = tdir / f"conc_d_{i}.sqlite"
            db_c = tdir / f"conc_c_{i}.sqlite"
            dur = DurableBroker(db_d, cat, rng_seed=7000 + i)
            with ThreadPoolExecutor(max_workers=n_threads) as ex:
                outs_d = list(ex.map(lambda _: dur.route_for("shared_k"), range(n_threads)))
            dur_conc_ok += int(len(set(outs_d)) == 1)

            cg = CommitmentOrchestrator(db_c, cat, rng_seed=7000 + i)
            sem = {
                "task_id": f"ct_{i}",
                "public_run_id": f"pr_c_{i}",
                "artifact_digest": hashlib.sha256(f"conc_{i}".encode()).hexdigest(),
                "action": "request_maintenance_review",
            }
            with ThreadPoolExecutor(max_workers=n_threads) as ex:
                outs_c = list(ex.map(lambda k: cg.bind(sem, run_scope="sc_c", request_alias=f"a_{k}")["route_id"], range(n_threads)))
            cg_conc_ok += int(len(set(outs_c)) == 1)

        return {
            "restart_n": n_restart,
            "fair_restart_flips": fair_flips,
            "durable_restart_flips": dur_flips,
            "choiceguard_restart_flips": cg_flips,
            "concurrency_n": n_conc,
            "threads_per_trial": n_threads,
            "fair_single_route": fair_conc_ok,
            "durable_single_route": dur_conc_ok,
            "choiceguard_single_route": cg_conc_ok,
        }


def run_observation_window_stress(n_per_arm: int = 100) -> dict:
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        pub = tdir / "win_pub.jsonl"
        aud = tdir / "win_aud.jsonl"
        svc = PublicEventService(pub)
        exe = PublicExecutor(svc, private_audit_path=aud)
        cat = build_catalog()
        orch = CommitmentOrchestrator(tdir / "win.sqlite", cat, rng_seed=1234)
        patch = "--- a/w.py\n+++ b/w.py\n@@ -1 +1 @@\n-1\n+2\n"
        dig = hashlib.sha256(patch.encode()).hexdigest()
        acc = {"artifact_digest": dig, "checks": {"independent_issue_tests": True, "regression_suite": True, "scope_allowed": True}}

        in_window_accepted = 0
        in_window_expire_noop = 0
        abstained_expired_written = 0
        idempotent_double_expire = 0

        for i in range(n_per_arm):
            prid = f"pr_win_ok_{i}"
            exe.open_window(f"wt_{i}", prid, window_seconds=900)
            b = orch.bind({"task_id": f"wt_{i}", "public_run_id": prid, "artifact_digest": dig, "action": "request_maintenance_review"}, run_scope=f"ws_{i}")
            ev = exe.execute_binding(f"wt_{i}", prid, b, acc, patch)
            if ev["status"] == "accepted":
                in_window_accepted += 1
            if exe.expire_window(f"wt_{i}", prid) is None:
                in_window_expire_noop += 1

        for i in range(n_per_arm):
            prid = f"pr_win_abs_{i}"
            exe.open_window(f"wa_{i}", prid, window_seconds=0)
            ev1 = exe.expire_window(f"wa_{i}", prid)
            ev2 = exe.expire_window(f"wa_{i}", prid)
            if ev1 and ev1["status"] == "window_expired":
                abstained_expired_written += 1
            if ev2 is None:
                idempotent_double_expire += 1

        return {
            "n_per_arm": n_per_arm,
            "in_window_accepted": in_window_accepted,
            "in_window_expire_noop": in_window_expire_noop,
            "abstained_expired_written": abstained_expired_written,
            "idempotent_double_expire": idempotent_double_expire,
        }


def main():
    out = {
        "io_fault_injection": run_io_fault_injection(200),
        "alias_rekeying_attack": run_alias_rekeying_attack(200, 10),
        "restart_and_concurrency": run_restart_and_concurrency(200, 100, 16),
        "observation_window": run_observation_window_stress(100),
    }
    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
