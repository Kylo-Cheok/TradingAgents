"""Market Scanner: 扫描全市场A股，筛选候选股票

This module integrates the Market Scanner Agent into the main trading workflow.
It runs first to identify candidate stocks, then the main analysis graph runs
on each candidate.
"""

from __future__ import annotations

import functools
import json
import re
from typing import List, Dict, Any, Optional

from langchain_core.messages import HumanMessage

from tradingagents.agents.scanner.market_scanner import create_market_scanner
from tradingagents.agents.utils.agent_utils import get_language_instruction


def create_market_scanner_agent(llm):
    """创建市场扫描Agent节点

    Args:
        llm: LLM实例

    Returns:
        node function compatible with LangGraph
    """
    scanner_node = create_market_scanner(llm)

    def scanner_wrapper(state, name="Market Scanner"):
        return scanner_node(state)

    return functools.partial(scanner_wrapper, name="Market Scanner")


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
