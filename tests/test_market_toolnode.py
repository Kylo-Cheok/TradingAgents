"""The market analyst is bound (and prompt-instructed) to call
get_verified_market_snapshot; if the executor ToolNode doesn't register it, the
call fails and the model reports the tool "unavailable" and skips verification.

Regression guard for that wiring gap (snapshot bound to the LLM but missing from
the market ToolNode).
"""
import pytest

from tradingagents.agents.utils import core_stock_tools
from tradingagents.agents.utils.core_stock_tools import get_stock_data
from tradingagents.graph.trading_graph import TradingAgentsGraph


@pytest.mark.unit
def test_market_toolnode_can_execute_verified_snapshot():
    # _create_tool_nodes does not use self -> call unbound (avoids building LLMs).
    nodes = TradingAgentsGraph._create_tool_nodes(None)
    market_tools = set(nodes["market"].tools_by_name)
    assert "get_verified_market_snapshot" in market_tools, (
        "get_verified_market_snapshot is bound to the market analyst but not "
        "registered in the market ToolNode, so the model's call fails."
    )
    # the other core market tools must remain too
    assert {"get_stock_data", "get_indicators"} <= market_tools


@pytest.mark.unit
def test_get_stock_data_tool_returns_sentinel_when_all_vendors_fail(monkeypatch):
    def fail_route(method, symbol, start_date, end_date):
        raise RuntimeError(
            "All vendors failed for 'get_stock_data': "
            "a_stock_data: RuntimeError: mootdx empty; "
            "akshare: RuntimeError: remote disconnected"
        )

    monkeypatch.setattr(core_stock_tools, "route_to_vendor", fail_route)

    result = get_stock_data.invoke(
        {
            "symbol": "688169",
            "start_date": "2026-07-01",
            "end_date": "2026-08-10",
        }
    )

    assert "DATA_UNAVAILABLE" in result
    assert "688169" in result
    assert "All vendors failed for 'get_stock_data'" in result
