"""A股全市场扫描 - 多Agent协作分析系统

实现两种扫描方式:
1. Agent智能扫描 (默认) - 使用Market Scanner Agent自主分析市场、识别主线、筛选候选
2. 工程化筛选 (手工调用) - 基于预定义规则的快速筛选

两种方式的后续流程一致:
- 对每只候选股票运行完整的多Agent分析
- 汇总分析结果，产出综合推荐报告
"""

import time
import json
import re
import logging
from typing import List, Dict, Any, Optional, Callable
from datetime import datetime

from .a_stock_scanner import (
    analyze_market_sentiment,
    build_candidate_pool,
    get_candidate_stocks_for_analysis,
)

logger = logging.getLogger(__name__)

ProgressCallback = Optional[Callable[[str, str], None]]


def _progress(cb: ProgressCallback, step: str, detail: str):
    """Helper to call progress callback if provided"""
    if cb:
        cb(step, detail)
    logger.info(f"[{step}] {detail}")


# ============================================================================
# Agent智能扫描方式
# ============================================================================

def run_scanner_agent(
    scanner_llm,
    trade_date: str,
    on_progress: ProgressCallback = None,
) -> Dict[str, Any]:
    """运行Market Scanner Agent扫描市场 - 手动tool calling循环（DeepSeek兼容）
    
    Args:
        scanner_llm: 用于扫描的LLM实例
        trade_date: 交易日期
        on_progress: 进度回调函数，接收 (step, detail)
    
    Returns:
        Dict: 包含扫描结果和候选列表
    """
    from langchain_core.messages import HumanMessage, ToolMessage
    from tradingagents.agents.scanner.market_scanner import create_market_scanner
    from tradingagents.agents.utils.market_scan_tools import (
        get_market_sentiment,
        get_main_themes,
        get_theme_leaders,
        get_limit_up_stocks,
        get_limit_down_stocks,
    )
    
    _progress(on_progress, "扫描", "启动Market Scanner Agent...")
    
    tools = [
        get_market_sentiment,
        get_main_themes,
        get_theme_leaders,
        get_limit_up_stocks,
        get_limit_down_stocks,
    ]
    
    tool_map = {tool.name: tool for tool in tools}
    
    scanner_node = create_market_scanner(scanner_llm)
    
    messages = [HumanMessage(content=f"请扫描今日({trade_date})A股市场，找出值得关注的候选股票。")]
    
    max_iterations = 20
    for iteration in range(max_iterations):
        _progress(on_progress, "扫描", f"Agent推理迭代 {iteration + 1}/{max_iterations}...")
        
        state_for_node = {"messages": messages, "trade_date": trade_date}
        result = scanner_node(state_for_node)
        
        ai_message = result["messages"][0]
        
        if not hasattr(ai_message, 'tool_calls') or not ai_message.tool_calls:
            _progress(on_progress, "扫描", "Agent分析完成，正在整理结果...")
            break
        
        _progress(on_progress, "扫描", f"收到 {len(ai_message.tool_calls)} 个工具调用")
        
        messages.append(ai_message)
        
        for tc in ai_message.tool_calls:
            tool_name = tc["name"]
            tool_args = tc["args"]
            _progress(on_progress, "工具调用", f"调用 {tool_name}...")
            
            if tool_name not in tool_map:
                content = f"工具 {tool_name} 不存在"
            else:
                try:
                    content = tool_map[tool_name].invoke(tool_args)
                except Exception as e:
                    content = f"工具调用失败: {e}"
                    _progress(on_progress, "警告", f"工具 {tool_name} 调用失败: {e}")
            
            messages.append(ToolMessage(
                tool_call_id=tc["id"],
                content=content,
                name=tool_name,
            ))
            _progress(on_progress, "工具返回", f"{tool_name} 执行完成")
    
    report = ""
    for msg in reversed(messages):
        if not hasattr(msg, 'tool_calls') or not msg.tool_calls:
            if hasattr(msg, 'content') and msg.content:
                report = msg.content
                break
    
    candidates = _parse_candidates_from_report(report)
    can_trade = _extract_can_trade_from_report(report)
    
    return {
        "report": report,
        "candidates": candidates,
        "can_trade": can_trade,
    }


def _parse_candidates_from_report(report: str) -> List[Dict[str, Any]]:
    """从扫描报告中解析候选股票列表"""
    json_match = re.search(r'```json\s*(.*?)\s*```', report, re.DOTALL)
    if json_match:
        try:
            data = json.loads(json_match.group(1))
            return data.get("candidates", [])
        except json.JSONDecodeError:
            pass
    return []


def _extract_can_trade_from_report(report: str) -> bool:
    """从报告中提取是否适合交易的判断"""
    json_match = re.search(r'```json\s*(.*?)\s*```', report, re.DOTALL)
    if json_match:
        try:
            data = json.loads(json_match.group(1))
            return data.get("can_trade", True)
        except json.JSONDecodeError:
            pass
    return True


def run_full_market_scan_with_agent(
    trading_graph,
    scanner_llm,
    trade_date: str = None,
    max_candidates: int = 10,
    on_progress: ProgressCallback = None,
) -> str:
    """运行完整的全市场扫描流程 - Agent智能方式
    
    1. 使用Market Scanner Agent分析市场情绪并筛选候选
    2. 对每只候选股票运行完整的多Agent分析
    3. 生成综合报告
    
    Args:
        trading_graph: TradingAgentsGraph 实例
        scanner_llm: 用于扫描的LLM实例
        trade_date: 交易日期，默认为今日
        max_candidates: 最多分析多少只股票
        on_progress: 进度回调函数
    
    Returns:
        str: 综合推荐报告
    """
    if trade_date is None:
        trade_date = datetime.now().strftime("%Y-%m-%d")
    
    # Step 1: Agent扫描市场
    _progress(on_progress, "Step 1/3", "Market Scanner Agent分析市场情绪和主线题材...")
    scan_result = run_scanner_agent(
        scanner_llm=scanner_llm,
        trade_date=trade_date,
        on_progress=on_progress,
    )
    
    _progress(on_progress, "Step 1/3", f"扫描完成，报告长度: {len(scan_result['report'])} 字符")
    
    if not scan_result["can_trade"]:
        _progress(on_progress, "警告", "Agent判断市场不适合交易")
        return f"今日市场情绪不佳，Agent建议谨慎交易。\n\n{scan_result['report']}"
    
    candidates = scan_result["candidates"][:max_candidates]
    
    if not candidates:
        _progress(on_progress, "结果", "Agent未找到符合条件的候选股票")
        return "Agent未找到符合条件的候选股票。"
    
    _progress(on_progress, "Step 1/3", f"筛选出 {len(candidates)} 只候选股票")
    for i, c in enumerate(candidates, 1):
        _progress(on_progress, "候选", f"  [{i}/{len(candidates)}] {c.get('name', c.get('code', '?'))} - {c.get('reason', '')}")
    
    # Step 2: 批量分析
    _progress(on_progress, "Step 2/3", f"开始对 {len(candidates)} 只股票进行多Agent深度分析...")
    results = run_batch_analysis(
        candidates=candidates,
        trading_graph=trading_graph,
        trade_date=trade_date,
        on_progress=on_progress,
    )
    
    # Step 3: 生成报告
    _progress(on_progress, "Step 3/3", "正在生成综合推荐报告...")
    report = generate_final_report(
        results=results,
        scan_date=trade_date,
        sentiment=None,
    )
    
    report = f"## Market Scanner Agent扫描报告\n\n{scan_result['report']}\n\n---\n\n" + report
    
    _progress(on_progress, "完成", f"全市场扫描完成，成功分析 {sum(1 for r in results if r['success'])} 只股票")
    
    return report


# ============================================================================
# 工程化筛选方式 (手工调用)
# ============================================================================

def build_candidate_list(
    max_candidates: int = 20,
    date: Optional[str] = None,
) -> List[Dict[str, str]]:
    """构建候选股票列表 - 工程化筛选 (手工调用)
    
    候选池来源：
    1. 主线前排股（最重要）
    2. 涨停核心股
    3. 连板核心股
    4. 高辨识度股
    
    Args:
        max_candidates: 最多返回多少只候选股票
        date: 日期，默认今日
    
    Returns:
        List[Dict]: 候选股票列表，格式: [{code, name, exchange, reason, theme, ...}]
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")
    
    candidates = get_candidate_stocks_for_analysis(
        date=date,
        max_candidates=max_candidates,
    )
    
    result = []
    for stock in candidates:
        exchange = "SH" if stock["code"].startswith(("6", "9")) else \
                   "BJ" if stock["code"].startswith(("8", "4")) else "SZ"
        
        result.append({
            "code": stock["code"],
            "name": stock["name"],
            "exchange": exchange,
            "theme": stock.get("theme", ""),
            "reason": stock.get("reason", "未知"),
            "score": stock.get("score", 0),
            "is_leader": stock.get("is_leader", False),
            "board": stock.get("board", 1),
        })
    
    logger.info(f"构建候选股票列表完成，共 {len(result)} 只")
    
    return result


def run_full_market_scan_engineered(
    trading_graph,
    trade_date: str = None,
    max_candidates: int = 10,
    on_progress: ProgressCallback = None,
) -> str:
    """运行完整的全市场扫描流程 - 工程化筛选方式
    
    Args:
        trading_graph: TradingAgentsGraph 实例
        trade_date: 交易日期，默认为今日
        max_candidates: 最多分析多少只股票
        on_progress: 进度回调函数
    
    Returns:
        str: 综合推荐报告
    """
    if trade_date is None:
        trade_date = datetime.now().strftime("%Y-%m-%d")
    
    # Step 1: 分析市场情绪
    _progress(on_progress, "Step 1/4", "分析市场情绪（涨停数、跌停数、连板高度、炸板率）...")
    sentiment = analyze_market_sentiment(date=trade_date)
    _progress(on_progress, "Step 1/4", f"市场情绪评分: {sentiment['market_score']}分, 状态: {sentiment['market_status']}")
    
    if not sentiment["can_trade"]:
        warnings = ", ".join(sentiment["warnings"])
        _progress(on_progress, "警告", f"市场不适合交易: {warnings}")
        return f"今日市场情绪不佳，不适合交易。\n\n**风险提示**: {warnings}"
    
    # Step 2: 构建候选列表
    _progress(on_progress, "Step 2/4", "识别主线题材和龙头股，构建候选池...")
    candidates = build_candidate_list(
        max_candidates=max_candidates,
        date=trade_date,
    )
    
    if not candidates:
        _progress(on_progress, "结果", "今日暂无符合条件的候选股票")
        return "今日暂无符合条件的候选股票。"
    
    _progress(on_progress, "Step 2/4", f"构建候选池完成，共 {len(candidates)} 只股票")
    for i, c in enumerate(candidates, 1):
        _progress(on_progress, "候选", f"  [{i}/{len(candidates)}] {c['name']} ({c['code']}) - {c['reason']}")
    
    # Step 3: 批量分析
    _progress(on_progress, "Step 3/4", f"开始对 {len(candidates)} 只股票进行多Agent深度分析...")
    results = run_batch_analysis(
        candidates=candidates,
        trading_graph=trading_graph,
        trade_date=trade_date,
        on_progress=on_progress,
    )
    
    # Step 4: 生成报告
    _progress(on_progress, "Step 4/4", "正在生成综合推荐报告...")
    report = generate_final_report(
        results=results,
        scan_date=trade_date,
        sentiment=sentiment,
    )
    
    _progress(on_progress, "完成", f"全市场扫描完成，成功分析 {sum(1 for r in results if r['success'])} 只股票")
    
    return report


# ============================================================================
# 共用函数
# ============================================================================

def run_single_stock_analysis(
    ticker: str,
    trading_graph,
    trade_date: str,
) -> Dict[str, Any]:
    """对单只股票运行完整的Agent分析流程
    
    Args:
        ticker: 股票代码
        trading_graph: TradingAgentsGraph 实例
        trade_date: 交易日期
    
    Returns:
        Dict: 分析结果
    """
    try:
        logger.info(f"开始分析 {ticker}...")
        
        final_state, decision = trading_graph.propagate(ticker, trade_date)
        
        result = {
            "ticker": ticker,
            "success": True,
            "decision": decision,
            "final_trade_decision": final_state.get("final_trade_decision", ""),
            "trader_investment_plan": final_state.get("trader_investment_plan", ""),
            "investment_plan": final_state.get("investment_plan", ""),
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        
        logger.info(f"{ticker} 分析完成")
        
        return result
        
    except Exception as e:
        logger.error(f"分析 {ticker} 失败: {e}")
        return {
            "ticker": ticker,
            "success": False,
            "error": str(e),
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }


def run_batch_analysis(
    candidates: List[Dict[str, str]],
    trading_graph,
    trade_date: str,
    max_workers: int = 1,
    on_progress: ProgressCallback = None,
) -> List[Dict[str, Any]]:
    """批量分析候选股票

    Args:
        candidates: 候选股票列表
        trading_graph: TradingAgentsGraph 实例
        trade_date: 交易日期
        max_workers: 最大并行数（建议1，避免API限流）
        on_progress: 进度回调函数

    Returns:
        List[Dict]: 所有股票的分析结果
    """
    _progress(on_progress, "批量分析", f"开始分析 {len(candidates)} 只股票...")

    results = []
    for i, candidate in enumerate(candidates, 1):
        ticker = candidate["code"]
        name = candidate.get("name", ticker)
        
        _progress(on_progress, "分析中", f"[{i}/{len(candidates)}] {name} ({ticker}) - 启动多Agent分析流程...")
        
        result = run_single_stock_analysis(
            ticker=ticker,
            trading_graph=trading_graph,
            trade_date=trade_date
        )
        
        result["candidate_info"] = candidate
        results.append(result)
        
        if result["success"]:
            decision = result.get("decision", "N/A")
            _progress(on_progress, "分析完成", f"[{i}/{len(candidates)}] {name} ({ticker}) - 结论: {decision}")
        else:
            _progress(on_progress, "分析失败", f"[{i}/{len(candidates)}] {name} ({ticker}) - 错误: {result.get('error', '未知')}")
        
        time.sleep(1)

    _progress(on_progress, "批量分析", f"全部完成，成功 {sum(1 for r in results if r['success'])}/{len(candidates)} 只")

    return results


def generate_final_report(
    results: List[Dict[str, Any]],
    scan_date: str,
    sentiment: Optional[Dict[str, Any]] = None,
) -> str:
    """生成最终的综合推荐报告
    
    Args:
        results: 分析结果列表
        scan_date: 扫描日期
        sentiment: 市场情绪分析结果
    
    Returns:
        str: 格式化的综合报告
    """
    # 分离成功和失败的结果
    success_results = [r for r in results if r.get("success")]
    failed_results = [r for r in results if not r.get("success")]
    
    report = "# A股全市场多Agent分析报告\n\n"
    report += f"**扫描日期**: {scan_date}\n"
    report += f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
    report += f"**候选股票数量**: {len(results)}\n"
    report += f"**成功分析**: {len(success_results)} 只\n"
    report += f"**分析失败**: {len(failed_results)} 只\n\n"
    
    # 市场情绪分析
    if sentiment:
        report += "## 市场情绪分析\n\n"
        report += f"| 指标 | 数值 |\n"
        report += f"|------|------|\n"
        report += f"| 情绪评分 | {sentiment.get('market_score', 0)} 分 |\n"
        report += f"| 情绪状态 | {sentiment.get('market_status', 'unknown')} |\n"
        report += f"| 涨停家数 | {sentiment.get('limit_up_count', 0)} 只 |\n"
        report += f"| 跌停家数 | {sentiment.get('limit_down_count', 0)} 只 |\n"
        report += f"| 最高连板 | {sentiment.get('highest_board', 0)} 板 |\n"
        report += f"| 炸板率 | {sentiment.get('explosion_rate', 0):.1f}% |\n"
        report += f"| 是否适合交易 | {'是' if sentiment.get('can_trade') else '否'} |\n\n"
        
        warnings = sentiment.get('warnings', [])
        if warnings:
            report += "**风险提示**:\n\n"
            for w in warnings:
                report += f"- ⚠️ {w}\n"
            report += "\n"
    
    report += "---\n\n"
    
    # 成功分析的股票
    if success_results:
        report += "## 分析结果\n\n"
        
        for i, result in enumerate(success_results, 1):
            ticker = result["ticker"]
            candidate_info = result.get("candidate_info", {})
            
            report += f"### {i}. {candidate_info.get('name', ticker)} ({ticker})\n\n"
            report += f"**入选原因**: {candidate_info.get('reason', 'N/A')}\n\n"
            report += f"**所属主线**: {candidate_info.get('theme', 'N/A')}\n\n"
            
            if candidate_info.get("is_leader"):
                report += f"**🏆 龙头股**\n\n"
            
            report += f"**连板数**: {candidate_info.get('board', 0)} 板\n\n"
            
            # 最终交易决策
            if result.get("final_trade_decision"):
                report += f"**最终决策**:\n\n{result['final_trade_decision']}\n\n"
            
            if result.get("trader_investment_plan"):
                report += f"**交易计划**:\n\n{result['trader_investment_plan']}\n\n"
            
            report += "---\n\n"
    
    # 失败列表
    if failed_results:
        report += "## 分析失败\n\n"
        
        for result in failed_results:
            ticker = result["ticker"]
            error = result.get("error", "未知错误")
            report += f"- **{ticker}**: {error}\n"
        
        report += "\n---\n\n"
    
    # 风险提示
    report += "## 风险提示\n\n"
    report += "⚠️ **免责声明**: 以上分析仅供参考，不构成投资建议。\n"
    report += "多Agent分析基于历史数据和技术指标，无法预测未来市场变化。\n"
    report += "短线交易风险较高，请结合自身风险承受能力做出决策。\n"
    
    return report


# 保持向后兼容的别名
run_full_market_scan = run_full_market_scan_engineered
