"""Scanner Graph: 市场扫描图 - 使用Agent自动扫描全市场A股

This graph uses the Market Scanner Agent to:
1. Analyze market sentiment
2. Identify main themes and leader stocks
3. Build a candidate stock pool
4. Parse candidates from the scan report
"""

from __future__ import annotations

import json
import re
from typing import List, Dict, Any, Optional

from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode
from langchain_core.messages import HumanMessage

from tradingagents.agents.scanner.market_scanner import create_market_scanner
from tradingagents.agents.utils.agent_utils import create_msg_delete
from tradingagents.agents.utils.market_scan_tools import (
    get_market_sentiment,
    get_main_themes,
    get_theme_leaders,
    get_limit_up_stocks,
    get_limit_down_stocks,
)


class ScannerState:
    """状态类用于市场扫描"""
    trade_date: str
    messages: list
    scan_report: str
    candidates: List[Dict[str, Any]]


def create_scanner_graph(llm):
    """创建扫描图

    Args:
        llm: LLM实例

    Returns:
        Compiled LangGraph
    """
    scanner_node = create_market_scanner(llm)
    msg_delete = create_msg_delete()

    tools = [
        get_market_sentiment,
        get_main_themes,
        get_theme_leaders,
        get_limit_up_stocks,
        get_limit_down_stocks,
    ]
    tool_node = ToolNode(tools)

    def should_continue_scan(state):
        """检查是否继续调用工具"""
        messages = state.get("messages", [])
        if not messages:
            return "Msg Clear Scan"
        last_message = messages[-1]
        if hasattr(last_message, 'tool_calls') and last_message.tool_calls:
            return "tools_scan"
        return "Msg Clear Scan"

    workflow = StateGraph({
        "trade_date": str,
        "messages": list,
        "scan_report": str,
        "candidates": list,
    })

    workflow.add_node("Market Scanner", scanner_node)
    workflow.add_node("tools_scan", tool_node)
    workflow.add_node("Msg Clear Scan", msg_delete)

    workflow.add_edge(START, "Market Scanner")
    workflow.add_conditional_edges(
        "Market Scanner",
        should_continue_scan,
        ["tools_scan", "Msg Clear Scan"],
    )
    workflow.add_edge("tools_scan", "Market Scanner")
    workflow.add_edge("Msg Clear Scan", END)

    graph = workflow.compile()
    return graph


def parse_candidates_from_report(report: str) -> List[Dict[str, Any]]:
    """从扫描报告中解析候选股票列表
    
    支持两种格式：
    1. JSON格式（推荐）
    2. 表格格式（fallback）
    """
    # 尝试解析JSON
    json_match = re.search(r'```json\s*(.*?)\s*```', report, re.DOTALL)
    if json_match:
        try:
            data = json.loads(json_match.group(1))
            return data.get("candidates", [])
        except json.JSONDecodeError:
            pass
    
    # 如果JSON解析失败，返回空列表
    return []


def run_market_scan(
    scanner_graph,
    trade_date: str,
) -> List[Dict[str, Any]]:
    """运行市场扫描
    
    Args:
        scanner_graph: 编译好的扫描图
        trade_date: 交易日期
    
    Returns:
        List[Dict]: 候选股票列表
    """
    init_state = {
        "trade_date": trade_date,
        "messages": [HumanMessage(content=f"请扫描今日({trade_date})A股市场，找出值得关注的候选股票。")],
        "scan_report": "",
        "candidates": [],
    }
    
    final_state = scanner_graph.invoke(init_state)
    
    report = final_state.get("scan_report", "")
    candidates = parse_candidates_from_report(report)
    
    return candidates
