"""Mock unit tests for agent/model_adapters.py -- zero network, zero SDK, zero cost.

Run:  cd dme-eswa && python -m pytest tests/ -v
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import agent.model_adapters as ma  # noqa: E402
from agent.model_adapters import (  # noqa: E402
    BudgetExceeded,
    BudgetGuard,
    CallLogger,
    FatalAPIError,
    ModelCallError,
    ModelClient,
    ModelConfigError,
    ModelResponse,
    ToolCall,
    TransientAPIError,
    append_exchange,
    load_models,
    mask_key,
    parse_anthropic_response,
    parse_openai_response,
    resolve_model,
    to_anthropic_request,
    to_openai_request,
)

FAKE_KEY = "sk-test-SECRETVALUE123456"


@pytest.fixture(autouse=True)
def fake_env(monkeypatch, tmp_path):
    """Every model fully configured from env; log goes to tmp; sleep is instant."""
    for alias in ("GPT", "CLAUDE", "GLM", "DEEPSEEK"):
        monkeypatch.setenv(f"EXP_{alias}_API_KEY", FAKE_KEY if alias == "GPT" else f"sk-{alias.lower()}-key-987654321")
        monkeypatch.setenv(f"EXP_{alias}_MODEL", f"test-{alias.lower()}-model")
    monkeypatch.setenv("EXP_GPT_BASE_URL", "https://relay.example.com/v1")
    monkeypatch.delenv("EXP_RUN_ID", raising=False)
    monkeypatch.setattr(ma, "_sleep", lambda s: None)
    yield


def make_client(tmp_path, responses, alias="gpt", **kw):
    transport = FakeTransport(responses)
    kw.setdefault("budget", BudgetGuard(max_calls=100, max_total_tokens=100_000, max_usd=100.0))
    return (
        ModelClient(
            alias,
            transport=transport,
            log_path=tmp_path / "api_calls.jsonl",
            **kw,
        ),
        transport,
    )


class FakeTransport:
    protocol = "fake"

    def __init__(self, script):
        self.script = list(script)  # ModelResponse | Exception items
        self.calls = []

    def call(self, model_id, messages, system, tools, max_tokens, temperature):
        self.calls.append(
            {
                "model_id": model_id,
                "messages": json.loads(json.dumps(list(messages))),
                "system": system,
                "tools": list(tools) if tools else None,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
        )
        if not self.script:
            raise AssertionError("FakeTransport script exhausted")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def resp(text="ok", tools=(), model_id="test-model-x", in_tok=10, out_tok=5):
    return ModelResponse(
        text=text,
        tool_calls=[ToolCall(id=f"call_{i}", name=n, arguments=a) for i, (n, a) in enumerate(tools)],
        returned_model_id=model_id,
        input_tokens=in_tok,
        output_tokens=out_tok,
        latency_ms=42,
    )


# ---------------------------------------------------------------------------
# registry / config
# ---------------------------------------------------------------------------
def test_load_models_registry_has_four_families():
    specs = load_models()
    assert set(specs) == {"claude", "gpt", "glm", "deepseek"}
    assert specs["claude"].protocol == "anthropic"
    assert specs["gpt"].protocol == "openai"
    assert specs["glm"].protocol == "openai"
    assert specs["deepseek"].protocol == "openai"


def test_resolve_model_reads_env_and_host():
    r = resolve_model(load_models()["gpt"])
    assert r.api_key == FAKE_KEY
    assert r.model_id == "test-gpt-model"
    assert r.base_url == "https://relay.example.com/v1"
    assert r.base_url_host == "relay.example.com"


def test_resolve_model_missing_key_raises_with_env_name(monkeypatch):
    monkeypatch.delenv("EXP_GLM_API_KEY", raising=False)
    with pytest.raises(ModelConfigError, match="EXP_GLM_API_KEY"):
        resolve_model(load_models()["glm"])


def test_resolve_model_protocol_env_override(monkeypatch):
    monkeypatch.setenv("EXP_DEEPSEEK_PROTOCOL", "openai")
    r = resolve_model(load_models()["deepseek"])
    assert r.protocol == "openai"


def test_unknown_alias_rejected(tmp_path):
    with pytest.raises(ModelConfigError, match="unknown model alias"):
        ModelClient("grok", transport=FakeTransport([]), log_path=tmp_path / "l.jsonl")


# ---------------------------------------------------------------------------
# masking / redaction (requirement: no full key anywhere)
# ---------------------------------------------------------------------------
def test_mask_key():
    assert mask_key(FAKE_KEY) == "****3456"
    assert mask_key("") == "****"
    assert mask_key(None) == "****"
    assert mask_key("short") == "****"


def test_anthropic_base_url_strips_trailing_v1():
    f = ma._normalize_anthropic_base_url
    assert f("https://relay.example.com/v1/") == "https://relay.example.com"
    assert f("https://relay.example.com/v1") == "https://relay.example.com"
    assert f("https://api.anthropic.com") == "https://api.anthropic.com"
    assert f("") == ""


def test_log_never_contains_full_key(tmp_path):
    logger = CallLogger(tmp_path / "sub" / "l.jsonl", run_id="r1", secrets=[FAKE_KEY])
    logger.log(failure_reason=f"upstream said {FAKE_KEY} rejected", nested={"k": FAKE_KEY})
    txt = (tmp_path / "sub" / "l.jsonl").read_text(encoding="utf-8")
    assert FAKE_KEY not in txt
    assert "****3456" in txt
    assert '"run_id": "r1"' in txt


# ---------------------------------------------------------------------------
# neutral -> native request conversion (pure functions)
# ---------------------------------------------------------------------------
def _tool_exchange_messages():
    msgs = [{"role": "user", "content": "please run"}]
    r = resp(text="", tools=[("read_file", '{"path": "app.py"}')])
    msgs = append_exchange(msgs, r, [(r.tool_calls[0], "# fake content")])
    r2 = resp(text="", tools=[("run_tests", "{}")])
    msgs = append_exchange(msgs, r2, [(r2.tool_calls[0], "2 passed")])
    return msgs


def test_anthropic_conversion_merges_tool_results_and_schema():
    kw = to_anthropic_request(
        "m1", _tool_exchange_messages(), "be brief",
        [{"name": "read_file", "description": "d", "parameters": {"type": "object"}}],
        512, 0.0,
    )
    assert kw["model"] == "m1" and kw["system"] == "be brief"
    assert "temperature" not in kw and "top_p" not in kw  # SDK 2.x rejects them
    assert kw["tools"][0]["input_schema"] == {"type": "object"}
    roles = [m["role"] for m in kw["messages"]]
    # user, assistant(tool_use), user(tool_result), assistant(tool_use), user(tool_result)
    assert roles == ["user", "assistant", "user", "assistant", "user"]
    tr1 = kw["messages"][2]["content"]
    assert len(tr1) == 1 and tr1[0]["type"] == "tool_result"
    assert tr1[0]["tool_use_id"] == "call_0"
    assert kw["messages"][1]["content"][0]["type"] == "tool_use"
    assert kw["messages"][1]["content"][0]["input"] == {"path": "app.py"}
    # parallel tools in ONE round must merge into a single user turn:
    par = resp(text="", tools=[("a", "{}"), ("b", "{}")])
    msgs2 = append_exchange([{"role": "user", "content": "x"}], par,
                            [(par.tool_calls[0], "1"), (par.tool_calls[1], "2")])
    kw2 = to_anthropic_request("m", msgs2, None, None, 8, 0.0)
    assert [m["role"] for m in kw2["messages"]] == ["user", "assistant", "user"]
    assert len(kw2["messages"][2]["content"]) == 2


def test_openai_conversion_system_and_function_format():
    kw = to_openai_request(
        "m2", _tool_exchange_messages(), "be brief",
        [{"name": "run_tests", "description": "d", "parameters": {"type": "object"}}],
        256, 0.0,
    )
    assert kw["messages"][0] == {"role": "system", "content": "be brief"}
    asst = kw["messages"][2]
    assert asst["tool_calls"][0]["type"] == "function"
    assert asst["tool_calls"][0]["function"]["name"] == "read_file"
    tool_msg = kw["messages"][3]
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "call_0"
    assert kw["tools"][0]["function"]["name"] == "run_tests"


def test_parse_anthropic_response():
    raw = SimpleNamespace(
        model="claude-x@1",
        content=[
            SimpleNamespace(type="text", text="hi "),
            SimpleNamespace(type="tool_use", id="t1", name="read_file", input={"path": "a"}),
        ],
        usage=SimpleNamespace(input_tokens=7, output_tokens=3),
        stop_reason="tool_use",
    )
    r = parse_anthropic_response(raw, 12)
    assert r.text == "hi " and r.returned_model_id == "claude-x@1"
    assert r.tool_calls[0].name == "read_file"
    assert json.loads(r.tool_calls[0].arguments) == {"path": "a"}
    assert (r.input_tokens, r.output_tokens, r.latency_ms) == (7, 3, 12)


def test_parse_openai_response_with_and_without_tools():
    def raw(tc):
        return SimpleNamespace(
            model="gpt-x",
            choices=[SimpleNamespace(
                message=SimpleNamespace(
                    content="done" if not tc else None,
                    tool_calls=[SimpleNamespace(
                        id="c1", function=SimpleNamespace(name="run_tests", arguments='{}')
                    )] if tc else None,
                ),
                finish_reason="stop" if not tc else "tool_calls",
            )],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=4),
        )

    a = parse_openai_response(raw(False), 5)
    assert a.text == "done" and a.tool_calls == [] and a.input_tokens == 11
    b = parse_openai_response(raw(True), 6)
    assert b.tool_calls[0].name == "run_tests" and b.stop_reason == "tool_calls"


# ---------------------------------------------------------------------------
# ModelClient behaviour
# ---------------------------------------------------------------------------
def test_chat_success_logs_d8_fields(tmp_path):
    client, transport = make_client(tmp_path, [resp(text="OK", model_id="gpt-x@2", in_tok=20, out_tok=7)])
    out = client.chat([{"role": "user", "content": "hi"}], system="s", max_tokens=64)
    assert out.text == "OK" and out.returned_model_id == "gpt-x@2"
    sent = transport.calls[0]
    assert sent["model_id"] == "test-gpt-model"
    assert sent["messages"][0]["content"] == "hi" and sent["system"] == "s"
    rec = json.loads((tmp_path / "api_calls.jsonl").read_text().splitlines()[0])
    for f in ("run_id", "requested_model_id", "returned_model_id", "input_tokens",
              "output_tokens", "latency_ms", "response_status", "api_protocol",
              "base_url_host", "key_fingerprint"):
        assert f in rec, f
    assert rec["response_status"] == "ok" and rec["returned_model_id"] == "gpt-x@2"
    assert rec["requested_model_id"] == "test-gpt-model"
    assert rec["input_tokens"] == 20 and rec["output_tokens"] == 7
    assert FAKE_KEY not in json.dumps(rec)


def test_transient_errors_retried_then_succeed(tmp_path, monkeypatch):
    sleeps = []
    monkeypatch.setattr(ma, "_sleep", sleeps.append)
    script = [TransientAPIError("429"), TransientAPIError("conn"), resp(text="OK")]
    client, transport = make_client(tmp_path, script, max_retries=3)
    out = client.chat([{"role": "user", "content": "hi"}])
    assert out.text == "OK" and len(transport.calls) == 3
    assert len(sleeps) == 2
    lines = (tmp_path / "api_calls.jsonl").read_text().splitlines()
    assert [json.loads(l)["response_status"] for l in lines] == ["error_transient", "error_transient", "ok"]


def test_transient_errors_exhausted_raise(tmp_path):
    script = [TransientAPIError("429")] * 4
    client, _ = make_client(tmp_path, script, max_retries=3)
    with pytest.raises(ModelCallError, match="transient"):
        client.chat([{"role": "user", "content": "hi"}])


def test_fatal_error_no_retry(tmp_path):
    client, transport = make_client(tmp_path, [FatalAPIError("401 unauthorized")], max_retries=3)
    with pytest.raises(ModelCallError, match="fatal"):
        client.chat([{"role": "user", "content": "hi"}])
    assert len(transport.calls) == 1  # never retried


def test_budget_call_limit(tmp_path):
    client, _ = make_client(tmp_path, [resp()], budget=BudgetGuard(max_calls=1, max_total_tokens=10**9, max_usd=10**6))
    client.chat([{"role": "user", "content": "a"}])
    with pytest.raises(BudgetExceeded, match="call limit"):
        client.chat([{"role": "user", "content": "b"}])


def test_budget_token_limit(tmp_path):
    client, _ = make_client(
        tmp_path, [resp(in_tok=60, out_tok=50)],
        budget=BudgetGuard(max_calls=10, max_total_tokens=100, max_usd=10**6),
    )
    with pytest.raises(BudgetExceeded, match="token budget"):
        client.chat([{"role": "user", "content": "a"}])


def test_budget_usd_limit(tmp_path):
    client, _ = make_client(
        tmp_path, [resp(in_tok=2_000_000, out_tok=0)],
        budget=BudgetGuard(max_calls=10, max_total_tokens=10**9, max_usd=0.001),
    )
    client.spec.price_in_per_1m = 10.0  # 2M tokens * $10/M = $20 >> $0.001
    with pytest.raises(BudgetExceeded, match="USD budget"):
        client.chat([{"role": "user", "content": "a"}])


def test_chat_includes_neutral_tools_as_native(tmp_path):
    client, transport = make_client(tmp_path, [resp(text="done")], alias="claude")
    client.chat(
        [{"role": "user", "content": "x"}],
        tools=[{"name": "t", "description": "d", "parameters": {"type": "object"}}],
    )
    sent = transport.calls[0]
    assert sent["tools"][0]["name"] == "t"  # neutral schema passed through


# ---------------------------------------------------------------------------
# multi-turn tool loop (requirement 8)
# ---------------------------------------------------------------------------
def test_tool_loop_multi_turn_full_exchange(tmp_path):
    script = [
        resp(text="", tools=[("read_file", '{"path": "app.py"}')]),
        resp(text="", tools=[("run_tests", "{}")]),
        resp(text="DONE", model_id="m@9"),
    ]
    client, transport = make_client(tmp_path, script)
    executed = []

    def executor(name, args_json):
        executed.append((name, args_json))
        return {"read_file": "# content", "run_tests": "2 passed"}[name]

    result = client.tool_loop(
        [{"role": "user", "content": "read then test"}],
        [{"name": "read_file", "description": "d", "parameters": {"type": "object"}},
         {"name": "run_tests", "description": "d", "parameters": {"type": "object"}}],
        executor,
        max_turns=6,
    )
    assert executed == [("read_file", '{"path": "app.py"}'), ("run_tests", "{}")]
    assert result.final_text == "DONE"
    assert result.tool_calls_made == ["read_file", "run_tests"]
    assert result.assistant_turns == 3
    # second request carries the first tool result (multi-turn wiring correct)
    second = transport.calls[1]["messages"]
    assert second[1]["role"] == "assistant" and second[1]["tool_calls"][0]["name"] == "read_file"
    assert second[2]["role"] == "tool" and second[2]["content"] == "# content"


def test_tool_loop_respects_max_turns(tmp_path):
    script = [resp(text="", tools=[("read_file", "{}")]) for _ in range(10)]
    client, _ = make_client(tmp_path, script)
    with pytest.raises(ma.ToolLoopLimitError, match="max_turns"):
        client.tool_loop(
            [{"role": "user", "content": "x"}],
            [{"name": "read_file", "description": "d", "parameters": {}}],
            lambda n, a: "x",
            max_turns=3,
        )


def test_concurrency_semaphore_limits_parallel(tmp_path):
    import threading
    release = threading.Event()
    active, peak = [], []

    class SlowTransport(FakeTransport):
        def call(self, *a, **k):
            active.append(1)
            peak.append(len(active))
            release.wait(2)
            active.pop()
            return resp()

    client, _ = make_client(tmp_path, [], max_concurrent=1)
    client._transport = SlowTransport([])
    threads = [threading.Thread(target=lambda: client.chat([{"role": "user", "content": "x"}]))
               for _ in range(3)]
    [t.start() for t in threads]
    import time as _t
    _t.sleep(0.2)
    release.set()
    [t.join() for t in threads]
    assert max(peak) == 1


def test_run_id_shared_and_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("EXP_RUN_ID", "RUN_RQ2_001")
    c1, _ = make_client(tmp_path, [resp()])
    assert c1.run_id == "RUN_RQ2_001"
    c1.chat([{"role": "user", "content": "hi"}])
    rec = json.loads((tmp_path / "api_calls.jsonl").read_text().splitlines()[0])
    assert rec["run_id"] == "RUN_RQ2_001"
