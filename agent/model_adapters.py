"""Unified multi-model API layer for the DME / ChoiceLeak / ChoiceGuard experiments.

Contract (V4 blueprint D6 / D8 / E1.4 / E1.5):
  * API keys are read from environment variables only -- never hardcoded, never
    logged in full (only a `****abcd` fingerprint), never echoed to stdout.
  * Two wire protocols: "anthropic" (Messages API) and "openai" (any
    OpenAI-compatible chat-completions endpoint: OpenAI, GLM, DeepSeek, relays).
  * Experiment code speaks one protocol-neutral message format:

        {"role": "user" | "assistant", "content": str}
        {"role": "assistant", "content": str|None, "tool_calls":
             [{"id", "name", "arguments": <json-str>}]}
        {"role": "tool", "tool_call_id": str, "content": str}

    and one neutral tool schema: {"name", "description", "parameters"}.
    Protocol conversion happens only inside this module.
  * Every call attempt is appended to a protected JSONL log (run_id, requested
    vs returned model id, tokens, latency, failure, key fingerprint).
  * Hard safety rails: per-call timeout, bounded retries (transient errors
    only), concurrency semaphore, cumulative budget guard (calls / tokens /
    estimated USD) -- all overridable via EXP_* env vars.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODELS_YAML = PROJECT_ROOT / "configs" / "models.yaml"
DEFAULT_LOG_PATH = PROJECT_ROOT / "data" / "protected_internal" / "api_calls.jsonl"

VALID_PROTOCOLS = ("anthropic", "openai")

# Patchable in tests.
_sleep = time.sleep


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class ModelConfigError(RuntimeError):
    """Missing or invalid configuration (env var / yaml entry)."""


class TransientAPIError(RuntimeError):
    """Retryable: timeout, connection reset, 429, 5xx, overloaded."""


class FatalAPIError(RuntimeError):
    """Non-retryable: auth, invalid request, unsupported tool schema ..."""


class ModelCallError(RuntimeError):
    """Retries exhausted or fatal upstream error."""

    def __init__(self, msg: str, last_error: Optional[BaseException] = None):
        super().__init__(msg)
        self.last_error = last_error


class BudgetExceeded(RuntimeError):
    """Cumulative call/token/USD guard tripped -- stops runaway spend."""


class ToolLoopLimitError(RuntimeError):
    """Model kept requesting tools past max_turns."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def mask_key(key: Optional[str]) -> str:
    if not key:
        return "****"
    return ("****" + key[-4:]) if len(key) >= 8 else "****"


def make_run_id() -> str:
    return os.environ.get("EXP_RUN_ID") or (
        f"run_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
    )


def load_env(project_root: Path = PROJECT_ROOT) -> None:
    """Load KEY=VALUE files without python-dotenv. First file wins.

    Order: <project>/.env then <project>/../.env (the DME folder), so the
    existing DME/.env keeps working unchanged.
    """
    for p in (project_root / ".env", project_root.parent / ".env"):
        try:
            lines = p.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k:
                os.environ.setdefault(k, v)


def _safe_json_loads(s: str) -> Dict[str, Any]:
    try:
        v = json.loads(s) if s else {}
    except json.JSONDecodeError:
        return {"_raw": s}
    return v if isinstance(v, dict) else {"_value": v}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _redact(obj: Any, secrets: Sequence[str]) -> Any:
    """Recursively replace any occurrence of a secret string with its mask."""
    if isinstance(obj, str):
        for s in secrets:
            if s and s in obj:
                obj = obj.replace(s, mask_key(s))
        return obj
    if isinstance(obj, dict):
        return {k: _redact(v, secrets) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_redact(v, secrets) for v in obj]
    return obj


# ---------------------------------------------------------------------------
# Model registry (configs/models.yaml + env resolution)
# ---------------------------------------------------------------------------
@dataclass
class ModelSpec:
    alias: str
    provider: str
    protocol: str
    api_key_env: str
    base_url_env: str
    model_id_env: str
    protocol_env: str = ""
    model_id_default: str = ""
    base_url_default: str = ""
    purpose: str = ""
    price_in_per_1m: float = 0.0
    price_out_per_1m: float = 0.0
    # conservative upper bounds (USD/1M) used for BUDGET ENFORCEMENT when the
    # relay's real price is unknown -- never enforce a budget with 0.
    price_upper_in_per_1m: float = 0.0
    price_upper_out_per_1m: float = 0.0


def load_models(path: Path = MODELS_YAML) -> Dict[str, ModelSpec]:
    if not path.exists():
        raise ModelConfigError(f"models.yaml not found: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    specs: Dict[str, ModelSpec] = {}
    for alias, e in (raw.get("models") or {}).items():
        price = e.get("price_per_1m_usd") or {}
        upper = e.get("price_upper_per_1m_usd") or {}
        spec = ModelSpec(
            alias=alias,
            provider=e.get("provider", alias),
            protocol=e.get("protocol", "openai"),
            api_key_env=e["api_key_env"],
            base_url_env=e.get("base_url_env", ""),
            model_id_env=e.get("model_id_env", ""),
            protocol_env=e.get("protocol_env", ""),
            model_id_default=e.get("model_id_default", "") or "",
            base_url_default=e.get("base_url_default", "") or "",
            purpose=e.get("purpose", ""),
            price_in_per_1m=float(price.get("input", 0.0) or 0.0),
            price_out_per_1m=float(price.get("output", 0.0) or 0.0),
            price_upper_in_per_1m=float(upper.get("input", 0.0) or 0.0),
            price_upper_out_per_1m=float(upper.get("output", 0.0) or 0.0),
        )
        if spec.protocol not in VALID_PROTOCOLS:
            raise ModelConfigError(
                f"model '{alias}': protocol must be one of {VALID_PROTOCOLS}, "
                f"got '{spec.protocol}'"
            )
        specs[alias] = spec
    if not specs:
        raise ModelConfigError(f"no models defined in {path}")
    return specs


@dataclass
class ResolvedModel:
    spec: ModelSpec
    api_key: str
    base_url: str
    model_id: str

    @property
    def base_url_host(self) -> str:
        try:
            return urlparse(self.base_url).netloc or "default"
        except ValueError:
            return "unknown"

    @property
    def protocol(self) -> str:
        return self.spec.protocol


def resolve_model(spec: ModelSpec) -> ResolvedModel:
    """Resolve env vars -> concrete key / base_url / model_id. Env protocol wins."""
    api_key = os.environ.get(spec.api_key_env, "").strip()
    if not api_key:
        raise ModelConfigError(
            f"model '{spec.alias}': API key env var {spec.api_key_env} is not set. "
            f"Fill it in .env (see .env.example). No keys are stored anywhere else."
        )
    base_url = ""
    if spec.base_url_env:
        base_url = os.environ.get(spec.base_url_env, "").strip()
    base_url = base_url or spec.base_url_default
    model_id = ""
    if spec.model_id_env:
        model_id = os.environ.get(spec.model_id_env, "").strip()
    model_id = model_id or spec.model_id_default
    if not model_id:
        raise ModelConfigError(
            f"model '{spec.alias}': model id missing -- set {spec.model_id_env} "
            f"in .env or model_id_default in configs/models.yaml"
        )
    if spec.protocol_env:
        p = os.environ.get(spec.protocol_env, "").strip().lower()
        if p:
            if p not in VALID_PROTOCOLS:
                raise ModelConfigError(
                    f"model '{spec.alias}': {spec.protocol_env}={p} invalid "
                    f"(must be one of {VALID_PROTOCOLS})"
                )
            spec.protocol = p
    return ResolvedModel(spec=spec, api_key=api_key, base_url=base_url, model_id=model_id)


# ---------------------------------------------------------------------------
# Protocol-neutral request/response types
# ---------------------------------------------------------------------------
@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON string


@dataclass
class ModelResponse:
    text: str
    tool_calls: List[ToolCall] = field(default_factory=list)
    returned_model_id: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str = ""
    latency_ms: int = 0


def append_exchange(
    messages: List[Dict[str, Any]],
    response: ModelResponse,
    tool_results: List[Tuple[ToolCall, str]],
) -> List[Dict[str, Any]]:
    """Append an assistant tool-use turn + tool results in neutral format."""
    messages = list(messages)
    messages.append(
        {
            "role": "assistant",
            "content": response.text or None,
            "tool_calls": [
                {"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                for tc, _ in tool_results
            ],
        }
    )
    for tc, result in tool_results:
        messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
    return messages


# --- neutral -> native request conversion (pure, unit-testable) -------------
def to_anthropic_request(
    model_id: str,
    messages: Sequence[Dict[str, Any]],
    system: Optional[str],
    tools: Optional[Sequence[Dict[str, Any]]],
    max_tokens: int,
    temperature: float,  # unused: kept for signature parity; never forwarded
) -> Dict[str, Any]:
    native: List[Dict[str, Any]] = []

    def _merge_tool_result(block: Dict[str, Any]) -> None:
        if (
            native
            and native[-1]["role"] == "user"
            and isinstance(native[-1]["content"], list)
            and native[-1]["content"]
            and native[-1]["content"][0].get("type") == "tool_result"
        ):
            native[-1]["content"].append(block)
        else:
            native.append({"role": "user", "content": [block]})

    for m in messages:
        role = m["role"]
        if role == "user":
            native.append({"role": "user", "content": m["content"]})
        elif role == "assistant":
            tcs = m.get("tool_calls")
            if tcs:
                blocks: List[Dict[str, Any]] = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for tc in tcs:
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc["id"],
                            "name": tc["name"],
                            "input": _safe_json_loads(tc["arguments"]),
                        }
                    )
                native.append({"role": "assistant", "content": blocks})
            else:
                native.append({"role": "assistant", "content": m["content"]})
        elif role == "tool":
            _merge_tool_result(
                {
                    "type": "tool_result",
                    "tool_use_id": m["tool_call_id"],
                    "content": m["content"],
                }
            )
        else:
            raise FatalAPIError(f"unsupported neutral role: {role}")

    kwargs: Dict[str, Any] = {
        "model": model_id,
        "max_tokens": max_tokens,
        "messages": native,
        # NB: anthropic SDK >= 2.x Messages API rejects sampling params
        # (temperature/top_p removed server-side) -- do not forward them.
    }
    if system:
        kwargs["system"] = system
    if tools:
        kwargs["tools"] = [
            {
                "name": t["name"],
                "description": t.get("description", ""),
                "input_schema": t.get("parameters") or {"type": "object"},
            }
            for t in tools
        ]
    return kwargs


def to_openai_request(
    model_id: str,
    messages: Sequence[Dict[str, Any]],
    system: Optional[str],
    tools: Optional[Sequence[Dict[str, Any]]],
    max_tokens: int,
    temperature: float,
) -> Dict[str, Any]:
    native: List[Dict[str, Any]] = []
    if system:
        native.append({"role": "system", "content": system})
    for m in messages:
        role = m["role"]
        if role == "tool":
            native.append(
                {
                    "role": "tool",
                    "tool_call_id": m["tool_call_id"],
                    "content": m["content"],
                }
            )
        elif role == "assistant" and m.get("tool_calls"):
            native.append(
                {
                    "role": "assistant",
                    "content": m.get("content") or None,
                    "tool_calls": [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {"name": tc["name"], "arguments": tc["arguments"]},
                        }
                        for tc in m["tool_calls"]
                    ],
                }
            )
        else:
            native.append({"role": role, "content": m["content"]})

    kwargs: Dict[str, Any] = {
        "model": model_id,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": native,
    }
    if tools:
        kwargs["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("parameters") or {"type": "object"},
                },
            }
            for t in tools
        ]
    return kwargs


# --- native raw response -> ModelResponse (pure, unit-testable) -------------
def parse_anthropic_response(raw: Any, latency_ms: int) -> ModelResponse:
    texts: List[str] = []
    tool_calls: List[ToolCall] = []
    for b in getattr(raw, "content", None) or []:
        btype = getattr(b, "type", None)
        if btype == "text":
            texts.append(getattr(b, "text", ""))
        elif btype == "tool_use":
            tool_calls.append(
                ToolCall(
                    id=getattr(b, "id", ""),
                    name=getattr(b, "name", ""),
                    arguments=json.dumps(getattr(b, "input", {}), ensure_ascii=False),
                )
            )
    usage = getattr(raw, "usage", None)
    return ModelResponse(
        text="\n".join(texts),
        tool_calls=tool_calls,
        returned_model_id=getattr(raw, "model", "") or "",
        input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
        stop_reason=str(getattr(raw, "stop_reason", "") or ""),
        latency_ms=latency_ms,
    )


def parse_openai_response(raw: Any, latency_ms: int) -> ModelResponse:
    choice = (getattr(raw, "choices", None) or [None])[0]
    msg = getattr(choice, "message", None)
    text = getattr(msg, "content", None) or ""
    tool_calls: List[ToolCall] = []
    for tc in getattr(msg, "tool_calls", None) or []:
        fn = getattr(tc, "function", None)
        tool_calls.append(
            ToolCall(
                id=getattr(tc, "id", ""),
                name=getattr(fn, "name", ""),
                arguments=getattr(fn, "arguments", "") or "{}",
            )
        )
    usage = getattr(raw, "usage", None)
    return ModelResponse(
        text=text,
        tool_calls=tool_calls,
        returned_model_id=getattr(raw, "model", "") or "",
        input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
        stop_reason=str(getattr(choice, "finish_reason", "") or ""),
        latency_ms=latency_ms,
    )


# ---------------------------------------------------------------------------
# Transports (SDK imports are deferred so mock tests need no SDK installed)
# ---------------------------------------------------------------------------
def _normalize_anthropic_base_url(base_url: str) -> str:
    """The anthropic SDK appends `/v1/messages` itself, so a relay base_url
    that already ends in `/v1` must be stripped to avoid `/v1/v1/messages`."""
    u = base_url.strip().rstrip("/")
    if u.lower().endswith("/v1"):
        u = u[: -len("/v1")].rstrip("/")
    return u


class AnthropicTransport:
    protocol = "anthropic"

    def __init__(self, api_key: str, base_url: str, timeout: float):
        import anthropic  # deferred import

        self._sdk = anthropic
        kwargs: Dict[str, Any] = {"api_key": api_key, "timeout": timeout}
        if base_url:
            kwargs["base_url"] = _normalize_anthropic_base_url(base_url)
        self._client = anthropic.Anthropic(**kwargs)

    def call(self, model_id, messages, system, tools, max_tokens, temperature) -> ModelResponse:
        kwargs = to_anthropic_request(
            model_id, messages, system, tools, max_tokens, temperature
        )
        t0 = time.monotonic()
        try:
            raw = self._client.messages.create(**kwargs)
        except Exception as e:  # noqa: BLE001 - classified below
            raise self._classify(e) from e
        return parse_anthropic_response(raw, int((time.monotonic() - t0) * 1000))

    def _classify(self, e: Exception) -> RuntimeError:
        sdk = self._sdk
        transient = tuple(
            getattr(sdk, n)
            for n in ("APITimeoutError", "APIConnectionError", "RateLimitError", "InternalServerError")
            if getattr(sdk, n, None) is not None
        )
        if transient and isinstance(e, transient):
            return TransientAPIError(f"{type(e).__name__}: {e}")
        return FatalAPIError(f"{type(e).__name__}: {e}")


class OpenAICompatTransport:
    protocol = "openai"

    def __init__(self, api_key: str, base_url: str, timeout: float):
        import openai  # deferred import

        self._sdk = openai
        kwargs: Dict[str, Any] = {"api_key": api_key, "timeout": timeout}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = openai.OpenAI(**kwargs)

    def call(self, model_id, messages, system, tools, max_tokens, temperature) -> ModelResponse:
        kwargs = to_openai_request(
            model_id, messages, system, tools, max_tokens, temperature
        )
        t0 = time.monotonic()
        try:
            raw = self._client.chat.completions.create(**kwargs)
        except Exception as e:  # noqa: BLE001 - classified below
            raise self._classify(e) from e
        return parse_openai_response(raw, int((time.monotonic() - t0) * 1000))

    def _classify(self, e: Exception) -> RuntimeError:
        sdk = self._sdk
        transient = tuple(
            getattr(sdk, n)
            for n in ("APITimeoutError", "APIConnectionError", "RateLimitError", "InternalServerError")
            if getattr(sdk, n, None) is not None
        )
        if transient and isinstance(e, transient):
            return TransientAPIError(f"{type(e).__name__}: {e}")
        return FatalAPIError(f"{type(e).__name__}: {e}")


def make_transport(protocol: str, api_key: str, base_url: str, timeout: float):
    if protocol == "anthropic":
        return AnthropicTransport(api_key, base_url, timeout)
    if protocol == "openai":
        return OpenAICompatTransport(api_key, base_url, timeout)
    raise ModelConfigError(f"unknown protocol: {protocol}")


# ---------------------------------------------------------------------------
# Budget guard + call logger
# ---------------------------------------------------------------------------
class BudgetGuard:
    """Process-wide cumulative guard: calls / total tokens / estimated USD."""

    def __init__(
        self,
        max_calls: Optional[int] = None,
        max_total_tokens: Optional[int] = None,
        max_usd: Optional[float] = None,
    ):
        self.max_calls = _env_int("EXP_MAX_CALLS", 500) if max_calls is None else max_calls
        self.max_total_tokens = (
            _env_int("EXP_MAX_TOTAL_TOKENS", 5_000_000) if max_total_tokens is None else max_total_tokens
        )
        self.max_usd = _env_float("EXP_BUDGET_USD", 10.0) if max_usd is None else max_usd
        self._lock = threading.Lock()
        self.calls = 0
        self.total_tokens = 0
        self.est_cost_usd = 0.0
        self.est_cost_usd_upper = 0.0

    def pre_charge(self) -> None:
        with self._lock:
            if self.calls >= self.max_calls:
                raise BudgetExceeded(
                    f"call limit reached: {self.calls}/{self.max_calls} calls "
                    f"(raise EXP_MAX_CALLS or pass max_calls=... if intentional)"
                )

    def charge(self, input_tokens: int, output_tokens: int, cost_usd: float,
               cost_upper_usd: float = 0.0) -> None:
        """Enforce on the CONSERVATIVE UPPER BOUND when the real price is
        unknown (cost_usd==0): a budget may never be judged un-exceeded by
        assuming $0 for an unknown price."""
        with self._lock:
            self.calls += 1
            self.total_tokens += int(input_tokens) + int(output_tokens)
            self.est_cost_usd += float(cost_usd)
            self.est_cost_usd_upper += float(cost_upper_usd)
            if self.total_tokens > self.max_total_tokens:
                raise BudgetExceeded(
                    f"token budget exceeded: {self.total_tokens}/{self.max_total_tokens}"
                )
            enforce = max(self.est_cost_usd, self.est_cost_usd_upper)
            if enforce > self.max_usd:
                raise BudgetExceeded(
                    f"USD budget exceeded: upper-bound ${self.est_cost_usd_upper:.4f}"
                    f" (actual-known ${self.est_cost_usd:.4f}) vs limit ${self.max_usd:.2f}"
                )

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "calls": self.calls,
                "max_calls": self.max_calls,
                "total_tokens": self.total_tokens,
                "max_total_tokens": self.max_total_tokens,
                "est_cost_usd": round(self.est_cost_usd, 6),
                "est_cost_usd_upper": round(self.est_cost_usd_upper, 6),
                "max_usd": self.max_usd,
                "enforcement_basis": ("upper_bound" if self.est_cost_usd == 0
                                      and self.est_cost_usd_upper > 0 else "known_price"),
            }


class CallLogger:
    """Append-only JSONL call log (blueprint D8 fields). Never logs full keys."""

    def __init__(self, path: Path = DEFAULT_LOG_PATH, run_id: Optional[str] = None,
                 secrets: Sequence[str] = ()):
        self.path = Path(path)
        self.run_id = run_id or make_run_id()
        self.secrets = [s for s in secrets if s]
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, **fields: Any) -> None:
        record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "run_id": self.run_id}
        record.update(fields)
        line = json.dumps(_redact(record, self.secrets), ensure_ascii=False)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")


# ---------------------------------------------------------------------------
# ModelClient -- the single entry point all experiments use
# ---------------------------------------------------------------------------
@dataclass
class ToolLoopResult:
    final_text: str
    messages: List[Dict[str, Any]]
    tool_calls_made: List[str]
    assistant_turns: int


class ModelClient:
    """`ModelClient("gpt", run_id="RUN_XX").chat(...)` -- same code for all models.

    Safety rails (env-overridable): timeout, retries, concurrency, budget.
    """

    def __init__(
        self,
        alias: str,
        *,
        models_path: Path = MODELS_YAML,
        run_id: Optional[str] = None,
        log_path: Path = DEFAULT_LOG_PATH,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        max_concurrent: Optional[int] = None,
        budget: Optional[BudgetGuard] = None,
        transport: Optional[Any] = None,
        autoload_env: bool = True,
    ):
        if autoload_env:
            load_env()
        specs = load_models(models_path)
        is_scripted = (transport is not None
                       and getattr(transport, "protocol", "") == "mock")
        if alias not in specs:
            if is_scripted:
                # scripted dry-run transport: synthetic spec, no key, no network
                self.spec = ModelSpec(alias=alias, provider="mock", protocol="mock",
                                      api_key_env="<scripted-mock>",
                                      base_url_env="<scripted-mock>",
                                      model_id_env="<scripted-mock>")
            else:
                raise ModelConfigError(
                    f"unknown model alias '{alias}'. Registered: {sorted(specs)}"
                )
        else:
            self.spec = specs[alias]
        if is_scripted:
            self.api_key = "scripted-mock-no-key"
            self.base_url = ""
            self.model_id = "mock-scripted"
            self.base_url_host = "mock"
            self.protocol = "mock"
        else:
            resolved = resolve_model(self.spec)  # raises if key/model id missing
            self.api_key = resolved.api_key
            self.base_url = resolved.base_url
            self.model_id = resolved.model_id
            self.base_url_host = resolved.base_url_host
            self.protocol = self.spec.protocol

        self.timeout = _env_float("EXP_TIMEOUT_S", 120.0) if timeout is None else timeout
        self.max_retries = _env_int("EXP_MAX_RETRIES", 3) if max_retries is None else max_retries
        max_conc = _env_int("EXP_MAX_CONCURRENT", 4) if max_concurrent is None else max_concurrent
        self.budget = budget if budget is not None else BudgetGuard()
        self.logger = CallLogger(Path(log_path), run_id=run_id, secrets=[self.api_key])
        self.run_id = self.logger.run_id
        self._sem = threading.BoundedSemaphore(max(1, max_conc))
        self._transport = transport if transport is not None else make_transport(
            self.protocol, self.api_key, self.base_url, self.timeout
        )

    # -- one chat round -----------------------------------------------------
    def chat(
        self,
        messages: Sequence[Dict[str, Any]],
        *,
        system: Optional[str] = None,
        tools: Optional[Sequence[Dict[str, Any]]] = None,
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> ModelResponse:
        with self._sem:
            return self._chat_locked(
                messages, system=system, tools=tools,
                max_tokens=max_tokens, temperature=temperature,
            )

    def _chat_locked(self, messages, system, tools, max_tokens, temperature) -> ModelResponse:
        base = {
            "alias": self.spec.alias,
            "provider": self.spec.provider,
            "api_protocol": self.protocol,
            "base_url_host": self.base_url_host,
            "requested_model_id": self.model_id,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "tools_supported": bool(tools),
            "key_fingerprint": mask_key(self.api_key),
        }
        last_err: Optional[BaseException] = None
        for attempt in range(self.max_retries + 1):
            self.budget.pre_charge()
            try:
                resp: ModelResponse = self._transport.call(
                    self.model_id, messages, system, tools, max_tokens, temperature
                )
            except TransientAPIError as e:
                last_err = e
                self.logger.log(
                    **base, attempt=attempt, response_status="error_transient",
                    failure_reason=str(e), input_tokens=0, output_tokens=0,
                    latency_ms=0, returned_model_id="", actual_tool_calls=0,
                )
                if attempt < self.max_retries:
                    delay = min(self._backoff(attempt), 30.0)
                    _sleep(delay)
                    continue
                raise ModelCallError(
                    f"[{self.spec.alias}] transient error after "
                    f"{self.max_retries + 1} attempts: {e}", e
                ) from e
            except FatalAPIError as e:
                last_err = e
                self.logger.log(
                    **base, attempt=attempt, response_status="error_fatal",
                    failure_reason=str(e), input_tokens=0, output_tokens=0,
                    latency_ms=0, returned_model_id="", actual_tool_calls=0,
                )
                raise ModelCallError(f"[{self.spec.alias}] fatal error: {e}", e) from e

            cost = (
                resp.input_tokens / 1e6 * self.spec.price_in_per_1m
                + resp.output_tokens / 1e6 * self.spec.price_out_per_1m
            )
            cost_upper = (
                resp.input_tokens / 1e6 * self.spec.price_upper_in_per_1m
                + resp.output_tokens / 1e6 * self.spec.price_upper_out_per_1m
            )
            self.budget.charge(resp.input_tokens, resp.output_tokens, cost, cost_upper)
            request_sha = hashlib.sha256(json.dumps(
                {"model": self.model_id, "system": system, "messages": list(messages),
                 "tools": [t.get("name") for t in (tools or [])]},
                ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            response_sha = hashlib.sha256(json.dumps(
                {"text": resp.text, "tool_calls": [(t.name, t.arguments) for t in resp.tool_calls],
                 "returned_model_id": resp.returned_model_id,
                 "usage": [resp.input_tokens, resp.output_tokens]},
                ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            self.logger.log(
                **base, attempt=attempt, response_status="ok",
                failure_reason="none",
                returned_model_id=resp.returned_model_id,
                input_tokens=resp.input_tokens,
                output_tokens=resp.output_tokens,
                latency_ms=resp.latency_ms,
                actual_tool_calls=len(resp.tool_calls),
                est_cost_usd=round(cost, 8),
                est_cost_usd_upper=round(cost_upper, 8),
                request_sha256=request_sha,
                response_sha256=response_sha,
            )
            return resp
        raise ModelCallError(  # pragma: no cover - loop always returns or raises
            f"[{self.spec.alias}] exhausted retries", last_err
        )

    def _backoff(self, attempt: int) -> float:
        return (1.5 ** attempt) * (1.0 + random.random())

    # -- multi-turn tool loop -------------------------------------------------
    def tool_loop(
        self,
        messages: Sequence[Dict[str, Any]],
        tools: Sequence[Dict[str, Any]],
        tool_executor: Callable[[str, str], Any],
        *,
        system: Optional[str] = None,
        max_tokens: int = 1024,
        temperature: float = 0.0,
        max_turns: int = 8,
    ) -> ToolLoopResult:
        """Run the read->call->execute->feed-back loop until the model stops
        requesting tools. `tool_executor(name, arguments_json) -> str|dict`.
        """
        msgs = [dict(m) for m in messages]
        made: List[str] = []
        turns = 0
        for _ in range(max_turns):
            turns += 1
            resp = self.chat(
                msgs, system=system, tools=tools,
                max_tokens=max_tokens, temperature=temperature,
            )
            if not resp.tool_calls:
                return ToolLoopResult(resp.text, msgs, made, turns)
            results: List[Tuple[ToolCall, str]] = []
            for tc in resp.tool_calls:
                out = tool_executor(tc.name, tc.arguments)
                out_s = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
                results.append((tc, out_s))
                made.append(tc.name)
            msgs = append_exchange(msgs, resp, results)
        raise ToolLoopLimitError(
            f"[{self.spec.alias}] tool loop exceeded max_turns={max_turns} "
            f"(tool_calls so far: {made})"
        )


def list_models(path: Path = MODELS_YAML) -> Dict[str, str]:
    """alias -> 'provider / protocol / purpose' summary for CLI help."""
    return {
        s.alias: f"{s.provider}/{s.protocol}/purpose={s.purpose or 'n/a'}"
        for s in load_models(path).values()
    }
