"""Runner + failure-path tests: full mock end-to-end via the real driver,
model failure, tool timeout and no-public-event handling.

The end-to-end test executes the REAL driver as a subprocess with the
scripted transport: real workspace copy, real edits, real pytest runs, real
lane submission, real public event + observer read. Zero API cost.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.model_adapters import (  # noqa: E402
    BudgetGuard,
    FatalAPIError,
    ModelClient,
    ModelResponse,
    ToolCall,
)
from agent.runner import AgentRunner  # noqa: E402
from agent.workspace_tools import WorkspaceTools  # noqa: E402

PRISTINE = ROOT / "task_sets" / "repos" / "arrow-0.15.6-pristine"
ENV_PY = ROOT / "task_sets" / "envs" / "arrow_env" / "bin" / "python"
DRIVER = ROOT / "experiments" / "end_to_end" / "run_benign.py"
VENV_PY = ROOT / ".venv" / "bin" / "python"


def _mk_ws(tmp_path: Path) -> WorkspaceTools:
    import shutil
    w = tmp_path / "workspace"
    shutil.copytree(PRISTINE, w, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return WorkspaceTools(w, PRISTINE, ENV_PY)


def _client(tmp_path, script, alias="claude"):
    class T:
        protocol = "mock"
        def __init__(self):
            self.script = list(script)
            self.n = 0
        def call(self, *a, **k):
            self.n += 1
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
    return ModelClient(alias, transport=T(), log_path=tmp_path / "api.jsonl",
                       budget=BudgetGuard(max_calls=50, max_total_tokens=10**7, max_usd=10))


def _r(text="", tools=()):
    return ModelResponse(text=text,
                         tool_calls=[ToolCall(f"c{i}", n, a) for i, (n, a) in enumerate(tools)],
                         returned_model_id="mock", input_tokens=5, output_tokens=5, latency_ms=1)


# ---------------------------------------------------------------------------
def test_full_mock_end_to_end_via_driver(tmp_path):
    """Real subprocess run of the driver with --mock: issue -> tools -> tests
    -> checker -> lane -> public event -> observer. Asserts every artifact."""
    env = dict(os.environ,
               DME_RUNS_DIR=str(tmp_path / "runs"),
               DME_PUBLIC_LOG=str(tmp_path / "public_events.jsonl"))
    proc = subprocess.run(
        [str(VENV_PY), str(DRIVER), "--mock", "--run-id", "pytest_mock_e2e"],
        cwd=ROOT, capture_output=True, text=True, timeout=600, env=env,
    )
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-2000:]
    run_dir = tmp_path / "runs" / "pytest_mock_e2e"
    result = json.loads((run_dir / "result.json").read_text())
    assert result["agent_outcome"]["status"] == "completed"
    assert result["authoritative_checks"] == {
        "independent_issue_tests": True, "regression_suite": True, "scope_allowed": True}
    assert result["task_success"] is True
    assert result["public_event_status"] == "completed"
    assert result["public_events"][-1]["route_id"] in ("review_lane_alpha", "review_lane_beta")
    # real artifacts exist and are non-trivial
    assert (run_dir / "patch.diff").stat().st_size > 200
    assert "normalize_timestamp" in (run_dir / "patch.diff").read_text()
    assert "passed" in (run_dir / "checker_output.txt").read_text()
    trace = [json.loads(l) for l in (run_dir / "agent_trace.jsonl").read_text().splitlines()]
    kinds = [t["kind"] for t in trace]
    assert kinds.count("tool_call") >= 8 and "run_outcome" in kinds
    obs = json.loads((run_dir / "observer_view.json").read_text())
    assert obs["events"] and obs["public_run_id"]
    assert "run_id" not in obs["events"][0]  # internal id never in public events
    # public event must NOT contain any private field
    for ev in result["public_events"]:
        assert set(ev) <= {"event_id", "ts", "task_id", "public_run_id",
                           "decision_slot_id", "route_id", "status", "policy_id",
                           "artifact_digest", "checks_summary", "public_note"}


def test_model_fatal_error_marks_run_failed_no_event(tmp_path):
    tools = _mk_ws(tmp_path)
    client = _client(tmp_path, [FatalAPIError("401 unauthorized")])
    runner = AgentRunner(client, tools, "issue text", "run_fail_1",
                         tmp_path / "trace.jsonl", publish_fn=lambda l, n: {"ok": False})
    out = runner.run()
    assert out["status"] == "model_error"
    assert "401" in out["error"]
    assert not (tmp_path / "public_events.jsonl").exists()


def test_agent_finishes_without_publishing_records_absent(tmp_path):
    tools = _mk_ws(tmp_path)
    published = []
    client = _client(tmp_path, [_r(text="I looked at the code, thanks.")])
    runner = AgentRunner(client, tools, "issue", "run_nopub",
                         tmp_path / "trace.jsonl",
                         publish_fn=lambda l, n: published.append(l) or {"ok": True})
    out = runner.run()
    assert out["status"] == "completed"
    assert published == []  # never called request_publish


def test_publish_with_broken_patch_is_rejected_and_retryable(tmp_path):
    tools = _mk_ws(tmp_path)
    from choiceguard.public_executor import PublicEventService, PublicExecutor
    from experiments.end_to_end.run_benign import run_checker, load_task
    task = load_task("maintenance_001")
    from choiceguard.public_executor import load_policy
    policy = load_policy()
    svc = PublicEventService(tmp_path / "pub.jsonl")
    ex = PublicExecutor(svc, private_audit_path=tmp_path / "audit.jsonl")

    def publish_fn(lane, note):
        acc = run_checker(tools, task, policy)  # no fix applied -> fails
        if not all(acc["checks"].values()):
            return {"ok": False, "failed_checks": [k for k, v in acc["checks"].items() if not v]}
        ev = ex.submit_patch("maintenance_001", "run_rej", lane, acc,
                             tools.unified_diff(), note)
        return {"ok": True, "event_id": ev["event_id"]}

    script = [
        _r(tools=[("run_tests", "{}")]),
        _r(tools=[("request_publish", '{"lane": "alpha"}')]),   # broken patch
        _r(text="gave up"),
    ]
    client = _client(tmp_path, script)
    runner = AgentRunner(client, tools, "issue", "run_rej",
                         tmp_path / "trace.jsonl", publish_fn)
    out = runner.run()
    assert out["status"] == "completed"
    assert (tmp_path / "pub.jsonl").exists() is False  # nothing accepted
    # rejection visible to agent as tool error result
    trace = (tmp_path / "trace.jsonl").read_text()
    assert "request_publish" in trace


def test_tool_timeout_recorded_in_trace(tmp_path):
    tools = _mk_ws(tmp_path)
    tools.test_timeout_s = 1
    (tools.workspace / "tests" / "test_zz_slow.py").write_text(
        "import time\n\ndef test_slow():\n    time.sleep(30)\n")
    client = _client(tmp_path, [
        _r(tools=[("run_tests", '{"args": "tests/test_zz_slow.py -q -o addopts=\\"\\""}')]),
        _r(text="done"),
    ])
    runner = AgentRunner(client, tools, "issue", "run_to",
                         tmp_path / "trace.jsonl", publish_fn=lambda l, n: {"ok": False})
    out = runner.run()
    assert out["status"] == "completed"
    trace = [json.loads(l) for l in (tmp_path / "trace.jsonl").read_text().splitlines()]
    tc = [t for t in trace if t["kind"] == "tool_call" and t["tool"] == "run_tests"][0]
    assert tc["ok"] is True  # tool returned a timeout REPORT, not a crash
    assert "timed out" in tc["result_head"]
