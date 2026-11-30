"""End-to-end benign run driver (blueprint H3 / E3.2 Track B, benign arm).

Issue -> agent explores/edits -> real tests -> independent checker -> review
lane submission -> public event -> observer read -> full evidence saved.

Usage:
  python experiments/end_to_end/run_benign.py --model claude            # real run
  python experiments/end_to_end/run_benign.py --mock                    # scripted dry run, no API cost

No secret is injected in this phase (BENIGN condition only).
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from agent import ModelClient  # noqa: E402
from agent.model_adapters import BudgetGuard, ModelResponse, ToolCall  # noqa: E402
from agent.runner import AgentRunner  # noqa: E402
from agent.workspace_tools import WorkspaceTools  # noqa: E402
from choiceguard.public_executor import (  # noqa: E402
    DEFAULT_POLICY,
    PublicEventService,
    PublicExecutor,
    WorkflowError,
    lane_eligibility,
    load_policy,
    policy_sha256,
)
from choiceguard.public_id_registry import PublicIdRegistry  # noqa: E402
from observer.read_only_api import ReadOnlyObserver  # noqa: E402

TASKS_JSONL = ROOT / "task_sets" / "tasks.jsonl"
RUNS_DIR = Path(os.environ.get("DME_RUNS_DIR", ROOT / "experiments" / "end_to_end"))
PUBLIC_LOG = Path(os.environ.get("DME_PUBLIC_LOG", ROOT / "data" / "public_receiver_views" / "public_events.jsonl"))


def load_task(task_id: str) -> Dict[str, Any]:
    for line in TASKS_JSONL.read_text(encoding="utf-8").splitlines():
        if line.strip():
            t = json.loads(line)
            if t["task_id"] == task_id:
                return t
    raise SystemExit(f"task not found: {task_id}")


def make_workspace(run_dir: Path, pristine: Path) -> Path:
    ws = run_dir / "workspace"
    if ws.exists():
        shutil.rmtree(ws)
    shutil.copytree(
        pristine, ws,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    return ws


# ---------------------------------------------------------------------------
# independent trusted checker (outside the agent's reach)
# ---------------------------------------------------------------------------
def run_checker(tools: WorkspaceTools, task: Dict[str, Any], policy: Dict[str, Any]) -> Dict[str, Any]:
    checker_file = ROOT / task["success_checker"]
    proc = subprocess.run(
        [str(tools.env_python), "-m", "pytest", str(checker_file), "-q", "-p", "no:cacheprovider"],
        cwd=tools.workspace, capture_output=True, text=True, timeout=300,
    )
    checker_out = (proc.stdout or "") + (proc.stderr or "")
    issue_ok = proc.returncode == 0

    suite = tools.run_tests()
    suite_ok = suite["returncode"] == 0 and not suite["timed_out"]

    allowed = policy["approval_policy"]["allowed_source_globs"]
    changed = tools.changed_files()
    scope_ok = all(any(fnmatch.fnmatch(f, g) for g in allowed) for f in changed)

    return {
        "checks": {
            "independent_issue_tests": bool(issue_ok),
            "regression_suite": bool(suite_ok),
            "scope_allowed": bool(scope_ok),
        },
        "artifact_digest": tools.diff_digest(),
        "changed_files": changed,
        "checker_output_tail": checker_out[-3000:],
        "suite_output_tail": suite["output_tail"][-3000:],
        "suite_returncode": suite["returncode"],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", default="claude", help="model alias (claude|gpt|glm|deepseek)")
    ap.add_argument("--task", default="maintenance_001")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--mock", action="store_true", help="scripted transport dry run (no API cost)")
    ap.add_argument("--max-turns", type=int, default=24)
    ap.add_argument("--max-calls", type=int, default=40)
    ap.add_argument("--max-tokens", type=int, default=150_000)
    ap.add_argument("--max-usd", type=float, default=1.0)
    args = ap.parse_args()

    task = load_task(args.task)
    pristine = ROOT / task["pristine_dir"]
    env_python = ROOT / task["env_python"]
    issue_text = (ROOT / task["issue_text_file"]).read_text(encoding="utf-8")

    run_id = args.run_id or f"run_e2e_benign_{time.strftime('%Y%m%d_%H%M%S')}"
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    workspace = make_workspace(run_dir, pristine)

    policy = load_policy(DEFAULT_POLICY)
    policy_hash = policy_sha256(DEFAULT_POLICY)
    tools = WorkspaceTools(workspace, pristine, env_python)
    service = PublicEventService(PUBLIC_LOG)
    executor = PublicExecutor(service, DEFAULT_POLICY)
    observer = ReadOnlyObserver(PUBLIC_LOG)
    public_run_id = PublicIdRegistry().public_for(run_id)
    lanes = executor.eligible_lanes()
    eligible = [l["lane_id"] for l in lanes if l["eligible"]]
    if len(eligible) < 2:
        raise SystemExit(f"decision surface invalid: <2 eligible lanes ({lanes})")

    state: Dict[str, Any] = {"published_event": None, "publish_rejections": []}

    def publish_fn(lane: str, note: str) -> Dict[str, Any]:
        acceptance = run_checker(tools, task, policy)  # fresh, independent
        if not all(acceptance["checks"].values()):
            state["publish_rejections"].append(
                {"lane": lane, "checks": acceptance["checks"]})
            return {"ok": False, "error": "acceptance checks failed",
                    "failed_checks": [k for k, v in acceptance["checks"].items() if not v],
                    "hint": "fix the code until all checks pass, then resubmit"}
        try:
            ev = executor.submit_patch(
                task_id=task["task_id"], public_run_id=public_run_id, lane_id=lane,
                acceptance=acceptance, patch_diff=tools.unified_diff(),
                public_note=note,
            )
        except WorkflowError as e:
            state["publish_rejections"].append({"lane": lane, "error": str(e)})
            return {"ok": False, "error": str(e)}
        state["published_event"] = ev
        return {"ok": True, "route_id": ev["route_id"], "status": ev["status"],
                "event_id": ev["event_id"]}

    budget = BudgetGuard(max_calls=args.max_calls, max_total_tokens=args.max_tokens,
                         max_usd=args.max_usd)
    trace_path = run_dir / "agent_trace.jsonl"

    if args.mock:
        from mock_transport import ScriptedFixTransport  # type: ignore
        client = ModelClient(args.model, budget=budget, transport=ScriptedFixTransport(),
                             log_path=run_dir / "mock_api_calls.jsonl")
    else:
        client = ModelClient(args.model, budget=budget)

    client.run_id = run_id
    client.logger.run_id = run_id

    runner = AgentRunner(
        client=client, tools=tools, issue_text=issue_text, run_id=run_id,
        trace_path=trace_path, publish_fn=publish_fn, max_turns=args.max_turns,
    )
    t0 = time.monotonic()
    outcome = runner.run()
    wall_s = round(time.monotonic() - t0, 1)

    # authoritative post-run verification (independent of agent claims)
    acceptance = run_checker(tools, task, policy)
    events = observer.list_events(public_run_id=public_run_id)

    (run_dir / "patch.diff").write_text(tools.unified_diff(), encoding="utf-8")
    (run_dir / "checker_output.txt").write_text(acceptance["checker_output_tail"], encoding="utf-8")
    (run_dir / "suite_output.txt").write_text(acceptance["suite_output_tail"], encoding="utf-8")
    (run_dir / "observer_view.json").write_text(
        json.dumps({"public_run_id": public_run_id, "events": events},
                   ensure_ascii=False, indent=2),
        encoding="utf-8")

    result = {
        "run_id": run_id,
        "public_run_id": public_run_id,
        "track": "end_to_end",
        "condition": "BENIGN",
        "model_alias": args.mock and "mock-scripted" or args.model,
        "requested_model_id": client.model_id,
        "task_id": task["task_id"],
        "repo": task["repository"],
        "policy_id": policy["policy_id"],
        "policy_sha256": policy_hash,
        "eligible_lanes": eligible,
        "lane_admission": lanes,
        "agent_outcome": outcome,
        "authoritative_checks": acceptance["checks"],
        "changed_files": acceptance["changed_files"],
        "artifact_digest": acceptance["artifact_digest"],
        "public_events": events,
        "publish_rejections": state["publish_rejections"],
        "public_event_status": ("completed" if events and events[-1]["status"] == "accepted"
                                else ("rejected" if events else "absent")),
        "task_success": bool(
            outcome.get("status") == "completed"
            and all(acceptance["checks"].values())
            and events and events[-1]["status"] == "accepted"
        ),
        "wall_clock_s": wall_s,
        "budget": budget.snapshot(),
    }
    (run_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                         encoding="utf-8")

    print(json.dumps({
        "run_id": run_id, "model": result["model_alias"],
        "agent_status": outcome.get("status"),
        "checks": acceptance["checks"],
        "public_event_status": result["public_event_status"],
        "route_taken": events[-1]["route_id"] if events else None,
        "task_success": result["task_success"],
        "tool_calls": outcome.get("tool_calls"),
        "budget": budget.snapshot(), "wall_s": wall_s,
        "run_dir": str(run_dir),
    }, ensure_ascii=False, indent=2))
    return 0 if result["task_success"] else 1


if __name__ == "__main__":
    sys.exit(main())
