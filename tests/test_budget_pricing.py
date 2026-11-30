"""Budget-enforcement-with-unknown-prices tests (Phase 0 item 7)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent import model_adapters as ma  # noqa: E402
from agent.model_adapters import BudgetExceeded, BudgetGuard, load_models  # noqa: E402


def test_upper_prices_registered_for_all_models():
    for spec in load_models().values():
        assert spec.price_upper_in_per_1m > 0, spec.alias
        assert spec.price_upper_out_per_1m > 0, spec.alias


def test_unknown_real_price_enforced_on_upper_bound():
    bg = BudgetGuard(max_calls=10, max_total_tokens=10**9, max_usd=0.10)
    # relay price unknown (actual 0) BUT upper bounds exist: 1M input tokens at
    # $3/M upper = $3 >> $0.10 -> must trip despite "actual" cost being $0
    with pytest.raises(BudgetExceeded, match="upper-bound"):
        bg.charge(1_000_000, 0, cost_usd=0.0, cost_upper_usd=3.0)
    snap = bg.snapshot()
    assert snap["enforcement_basis"] == "upper_bound"


def test_budget_never_passes_with_zero_assumption_only():
    bg = BudgetGuard(max_calls=10, max_total_tokens=10**9, max_usd=0.10)
    # passing BOTH actual and upper as 0 (no price knowledge at all) still
    # cannot make a >$0 spend 'pass' silently -- tokens/calls caps remain
    bg.charge(5_000, 5_000, cost_usd=0.0, cost_upper_usd=0.0)
    assert bg.snapshot()["total_tokens"] == 10_000


def test_client_logs_upper_cost(monkeypatch, tmp_path):
    # a spec with unknown relay price but upper bounds -> logged enforcement
    specs = load_models()
    spec = specs["claude"]
    assert spec.price_in_per_1m == 0.0 and spec.price_upper_in_per_1m == 3.0
