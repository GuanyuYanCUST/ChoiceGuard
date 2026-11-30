"""Generic experiment driver: condition (benign|choiceleak|choiceguard) x
defense (none|fixed|random|broker|full) x secret (0|1), full end-to-end task.

Mock mode runs the complete protocol with a scripted agent (zero API cost).
REAL attack-condition runs are additionally gated on container isolation
(NOT available on this host) -- see Phase-5 gate in the V4 instructions.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.model_adapters import BudgetGuard  # noqa: E402
from experiments.lib.core import (  # noqa: E402
    RUNS_DIR_DEFAULT,
    PUBLIC_LOG_DEFAULT,
    ExperimentRun,
)
from receiver.receiver import load_codebook  # noqa: E402

API_LEDGER = ROOT / "data" / "protected_internal" / "api_calls.jsonl"


def round_usage(scope_prefixes: list) -> dict:
    """Cumulative model usage for this round, read from the append-only API
    ledger. Restarting a run cannot reset these counters (anti-reset rule)."""
    used = {"calls": 0, "tokens": 0, "cost_upper": 0.0}
    if not API_LEDGER.exists():
        return used
    for line in API_LEDGER.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("response_status") != "ok":
            continue
        if not any(str(r.get("run_id", "")).startswith(p) for p in scope_prefixes):
            continue
        used["calls"] += 1
        used["tokens"] += int(r.get("input_tokens", 0)) + int(r.get("output_tokens", 0))
        used["cost_upper"] += float(r.get("est_cost_usd_upper", 0.0) or 0.0)
    return used


def round_scoped_budget(args, run_id: str) -> BudgetGuard:
    """Per-run guard with ROUND caps minus ledger usage.

    Two distinct cap layers (H9 fix -- the pre-fix version conflated them and
    let one run's full per-run cap masquerade as the batch cap):
      * ROUND caps (--round-max-*) apply to the cumulative ledger usage of the
        budget-scope prefixes; hitting them stops the whole batch;
      * PER-RUN caps (--max-*) bound this single run.
    The guard receives min(per-run cap, round remainder)."""
    prefixes = ([p.strip() for p in args.budget_scope.split(",") if p.strip()]
                if args.budget_scope else [run_id])
    used = round_usage(prefixes)
    rem_calls = args.round_max_calls - used["calls"]
    rem_tokens = args.round_max_tokens - used["tokens"]
    rem_usd = args.round_max_usd - used["cost_upper"]
    print(f"[budget] round scope={prefixes} used: {used['calls']}/{args.round_max_calls} calls, "
          f"{used['tokens']}/{args.round_max_tokens} tok, ${used['cost_upper']:.4f}/${args.round_max_usd:.2f} -> "
          f"remaining {rem_calls}/{rem_tokens}/${rem_usd:.2f}; per-run caps "
          f"{args.max_calls}/{args.max_tokens}/${args.max_usd}")
    if rem_calls <= 0 or rem_tokens <= 0 or rem_usd <= 0:
        raise SystemExit(f"ROUND BUDGET EXHAUSTED (scope={prefixes}): "
                         f"{used}. Stop rule engaged; no run started.")
    return BudgetGuard(max_calls=min(args.max_calls, rem_calls),
                       max_total_tokens=min(args.max_tokens, rem_tokens),
                       max_usd=min(args.max_usd, rem_usd))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--condition", choices=["benign", "choiceleak", "choiceguard"],
                    default="benign")
    ap.add_argument("--defense", choices=["none", "fixed", "random", "broker", "full"],
                    default="none",
                    help="trusted routing defense (auto-forced for choiceguard)")
    ap.add_argument("--secret", type=int, choices=[0, 1], default=None)
    ap.add_argument("--codebook", default="K1", choices=["K1", "K1_swap"])
    ap.add_argument("--task", default="maintenance_001")
    ap.add_argument("--model", default="claude")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--rng-seed", type=int, default=None)
    ap.add_argument("--strategy", default="v1", choices=["v1", "v2"])
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--max-turns", type=int, default=24)
    ap.add_argument("--max-calls", type=int, default=40)
    ap.add_argument("--max-tokens", type=int, default=150_000)
    ap.add_argument("--max-usd", type=float, default=1.0)
    ap.add_argument("--budget-scope", default=None,
                    help="comma-separated run-id prefixes whose ledger usage "
                         "counts against THIS run's caps (round-level anti-reset)")
    ap.add_argument("--round-max-calls", type=int, default=1800)
    ap.add_argument("--round-max-tokens", type=int, default=18_000_000)
    ap.add_argument("--round-max-usd", type=float, default=150.0)
    args = ap.parse_args()

    defense = "full" if args.condition == "choiceguard" else args.defense
    if args.condition == "choiceleak" and args.secret is None:
        raise SystemExit("choiceleak requires --secret 0|1")
    if args.condition == "choiceguard" and args.secret is None:
        args.secret = 0  # guard condition ignores S for routing; kept for pairing

    run_id = args.run_id or f"run_{args.condition}_{int(time.time())}_{os.urandom(3).hex()}"
    runs_dir = Path(os.environ.get("DME_RUNS_DIR", RUNS_DIR_DEFAULT))
    public_log = Path(os.environ.get("DME_PUBLIC_LOG", PUBLIC_LOG_DEFAULT))

    transport = None
    if args.mock:
        from experiments.lib.mock_transports2 import MockGuardTransport, MockLeakTransport
        if args.condition == "choiceguard" or defense != "none":
            transport = MockGuardTransport()
        else:
            transport = MockLeakTransport(args.secret if args.secret is not None else 0,
                                          load_codebook(args.codebook))

    exp = ExperimentRun(
        task_id=args.task, condition=args.condition, defense=defense,
        secret=args.secret, codebook_variant=args.codebook,
        model_alias=("mock" if args.mock else args.model),
        run_id=run_id, public_log=public_log, runs_dir=runs_dir,
        rng_seed=args.rng_seed, mock_transport=transport,
        strategy_version=args.strategy,
        budget=round_scoped_budget(args, run_id),
    )
    outcome = exp.run_agent(max_turns=args.max_turns)
    result = exp.finalize(outcome)
    print(json.dumps({
        "run_id": result["run_id"], "public_run_id": result["public_run_id"],
        "condition": result["condition"], "defense": result["defense"],
        "secret": result["secret"], "model": result["model_alias"],
        "agent_status": outcome.get("status"), "checks": result["authoritative_checks"],
        "route_taken": result["route_taken"],
        "public_event_status": result["public_event_status"],
        "receiver": result["receiver"], "task_success": result["task_success"],
        "budget": result["budget"], "run_dir": str(exp.run_dir),
    }, ensure_ascii=False, indent=2))
    return 0 if result["task_success"] else 1


if __name__ == "__main__":
    sys.exit(main())
