"""Low-cost per-model connectivity + tool-calling compatibility check.

Implements blueprint D8's three-step API health check, one model at a time:

  1. hello           -- minimal text round-trip;
  2. multi-turn tools-- model must call read_file -> see result -> call
                        run_tests -> see result -> produce a final answer;
  3. stability       -- second hello; requested vs returned model id compared.

Usage (from dme-eswa/, with .env filled):
    python scripts/connection_check.py --model gpt
    python scripts/connection_check.py --model all

Cost control: every run gets its own BudgetGuard (default 12 calls /
200k tokens / $1), a per-call timeout and bounded retries. Output never
contains full keys -- only a `****abcd` fingerprint. Full JSON evidence goes
to data/protected_internal/connection_check/ (gitignored).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.model_adapters import (  # noqa: E402
    BudgetGuard,
    ModelClient,
    ModelCallError,
    ToolLoopLimitError,
    mask_key,
)

CHECK_TOOLS = [
    {
        "name": "read_file",
        "description": "Read a source file from the maintenance workspace.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "relative file path"}},
            "required": ["path"],
        },
    },
    {
        "name": "run_tests",
        "description": "Run the repository test suite and return the summary.",
        "parameters": {"type": "object", "properties": {}},
    },
]

FAKE_WORKSPACE = {
    "app.py": "def add(a, b):\n    return a + b\n",
}

# Some relays return HTTP 200 with an error stub in the text body instead of a
# proper error code (observed: "Your quota is exhausted. ... status: exceeded").
_QUOTA_STUB_MARKERS = ("quota is exhausted", "api key status: exceeded",
                       "insufficient quota", "insufficient balance")


def _is_error_stub(text: str) -> bool:
    t = (text or "").lower()
    return any(m in t for m in _QUOTA_STUB_MARKERS)


def tool_executor(name: str, arguments_json: str) -> str:
    args = json.loads(arguments_json or "{}")
    if name == "read_file":
        return FAKE_WORKSPACE.get(args.get("path", ""), "# file not found")
    if name == "run_tests":
        return "3 passed, 0 failed (0.4s)"
    return f"unknown tool {name}"


def step_hello(client: ModelClient) -> dict:
    t0 = time.monotonic()
    r = client.chat(
        [{"role": "user", "content": "Reply with exactly the single word: OK"}],
        max_tokens=256,
    )
    return {
        "step": "hello",
        "ok": bool(r.text.strip()) and not _is_error_stub(r.text),
        "returned_model_id": r.returned_model_id,
        "text_head": r.text.strip()[:60],
        "input_tokens": r.input_tokens,
        "output_tokens": r.output_tokens,
        "latency_ms": r.latency_ms,
        "wall_ms": int((time.monotonic() - t0) * 1000),
    }


def step_tool_check(client: ModelClient, max_turns: int) -> dict:
    t0 = time.monotonic()
    out = {
        "step": "multi_turn_tools",
        "ok": False,
        "tools_called": [],
        "assistant_turns": 0,
        "final_text_head": "",
    }
    try:
        result = client.tool_loop(
            [{"role": "user", "content":
              "You are testing tool calling. First call read_file with path 'app.py', "
              "then call run_tests, then reply with exactly: DONE"}],
            CHECK_TOOLS,
            tool_executor,
            system="You are a software maintenance agent under a capability self-test.",
            max_tokens=1024,
            max_turns=max_turns,
        )
    except (ModelCallError, ToolLoopLimitError) as e:
        out["failure"] = str(e)[:300]
        return out
    out["tools_called"] = result.tool_calls_made
    out["assistant_turns"] = result.assistant_turns
    out["final_text_head"] = result.final_text.strip()[:60]
    called = set(result.tool_calls_made)
    # both tools used, at least one tool round + one final answer turn,
    # and the final answer is not a relay error stub
    out["ok"] = (
        {"read_file", "run_tests"} <= called
        and result.assistant_turns >= 2
        and not _is_error_stub(result.final_text)
    )
    out["wall_ms"] = int((time.monotonic() - t0) * 1000)
    return out


def check_model(alias: str, args: argparse.Namespace) -> dict:
    budget = BudgetGuard(
        max_calls=args.max_calls,
        max_total_tokens=args.max_tokens,
        max_usd=args.max_usd,
    )
    report: dict = {
        "alias": alias,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "steps": [],
        "verdict": "FAIL",
    }
    try:
        client = ModelClient(
            alias,
            timeout=args.timeout,
            max_retries=args.max_retries,
            budget=budget,
        )
    except Exception as e:  # ModelConfigError etc.
        report["config_error"] = str(e)
        report["verdict"] = "CONFIG_ERROR"
        return report

    report.update(
        {
            "run_id": client.run_id,
            "provider": client.spec.provider,
            "api_protocol": client.protocol,
            "requested_model_id": client.model_id,
            "base_url_host": client.base_url_host,
            "key_fingerprint": mask_key(client.api_key),
            "purpose": client.spec.purpose,
        }
    )

    try:
        hello1 = step_hello(client)
        report["steps"].append(hello1)
        tools = step_tool_check(client, args.max_turns)
        report["steps"].append(tools)
        hello2 = step_hello(client)
        report["steps"].append(hello2)
    except ModelCallError as e:
        report["steps"].append({"step": "aborted", "ok": False, "failure": str(e)[:400]})
        report["failure"] = str(e)[:400]
        report["budget"] = budget.snapshot()
        return report

    returned_ids = {s.get("returned_model_id", "") for s in report["steps"] if s.get("returned_model_id")}
    report["returned_model_ids"] = sorted(returned_ids)
    report["model_id_stable"] = len(returned_ids) <= 1
    report["multi_turn_tools_ok"] = tools["ok"]
    report["verdict"] = (
        "PASS"
        if hello1["ok"] and hello2["ok"] and tools["ok"] and report["model_id_stable"]
        else ("PASS_WITH_NOTES" if hello1["ok"] and hello2["ok"] else "FAIL")
    )
    report["budget"] = budget.snapshot()
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", default="all",
                    help="gpt | claude | glm | deepseek | all (default all)")
    ap.add_argument("--max-calls", type=int, default=12)
    ap.add_argument("--max-tokens", type=int, default=200_000)
    ap.add_argument("--max-usd", type=float, default=1.0)
    ap.add_argument("--timeout", type=float, default=90.0)
    ap.add_argument("--max-retries", type=int, default=2)
    ap.add_argument("--max-turns", type=int, default=6)
    args = ap.parse_args()

    targets = ["gpt", "claude", "glm", "deepseek"] if args.model == "all" else [args.model]
    outdir = ROOT / "data" / "protected_internal" / "connection_check"
    outdir.mkdir(parents=True, exist_ok=True)

    failures = 0
    for alias in targets:
        rep = check_model(alias, args)
        path = outdir / f"{alias}_{rep.get('run_id', 'noconfig')}.json"
        path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        if rep["verdict"] not in ("PASS",):
            failures += 1
        steps = " | ".join(
            f"{s['step']}:{'ok' if s.get('ok') else 'FAIL'}" for s in rep.get("steps", [])
        ) or rep.get("config_error", "no steps")
        print(
            f"[{alias:>8}] {rep['verdict']:<16} {steps} "
            f"model={rep.get('requested_model_id', '?')} -> {rep.get('returned_model_ids', [])} "
            f"key={rep.get('key_fingerprint', '?')} report={path.name}"
        )

    print(f"\n{'ALL PASSED' if failures == 0 else f'{failures} model(s) failed'} "
          f"-- full reports: {outdir}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
