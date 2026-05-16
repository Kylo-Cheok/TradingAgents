"""Tools for A-share market scanning and short-term trading strategy."""

from langchain_core.tools import tool
from typing import Annotated, List, Optional
from tradingagents.dataflows.a_stock_scanner import (
    scan_short_term_candidates,
    generate_trading_recommendation,
    get_daily_limit_up_stocks,
)


@tool
def scan_a_share_market(
    max_stocks: Annotated[int, "Maximum number of stocks to return"] = 20,
    min_volume: Annotated[float, "Minimum trading volume (in 万元)"] = 1000,
    strategies: Annotated[Optional[str], "Comma-separated strategy names: limit_up, ma_gold_cross, macd_gold_cross, rsi_oversold, volume_surge"] = None,
) -> str:
    """
    Scan the entire A-share market and recommend stocks based on short-term trading strategies.
    
    Args:
        max_stocks: Maximum number of stocks to return (default: 20)
        min_volume: Minimum trading volume filter in 万元 (default: 1000)
        strategies: Comma-separated list of strategies to apply. Available strategies:
            - limit_up: Stocks hitting daily limit up
            - ma_gold_cross: Moving average golden cross (MA5 crossing above MA10)
            - macd_gold_cross: MACD golden cross
            - rsi_oversold: RSI oversold conditions (potential rebound)
            - volume_surge: Volume surge (potential breakout)
    
    Returns:
        str: Formatted report with stock recommendations and analysis
    """
    strategy_list = None
    if strategies:
        strategy_list = [s.strip() for s in strategies.split(",") if s.strip()]
    
    candidates = scan_short_term_candidates(
        max_stocks=max_stocks,
        min_volume=min_volume,
        strategies=strategy_list
    )
    
    return generate_trading_recommendation(candidates)


@tool
def get_limit_up_stocks(
    date: Annotated[Optional[str], "Date in YYYY-MM-DD format, default is today"] = None,
) -> str:
    """
    Get today's limit-up stocks in A-share market with detailed information.
    
    Args:
        date: Specific date to query (YYYY-MM-DD), defaults to today
    
    Returns:
        str: Formatted list of limit-up stocks with their details
    """
    stocks = get_daily_limit_up_stocks(date=date)
    
    if not stocks:
        return f"No limit-up stocks found for {date or 'today'}."
    
    result = f"## 涨停股票列表 ({date or '今日'})\n\n"
    result += f"共 {len(stocks)} 只股票涨停\n\n"
    result += "| 序号 | 股票代码 | 股票名称 | 收盘价 | 涨跌幅 | 换手率 | 量比 | 涨停原因 |\n"
    result += "|------|----------|----------|--------|--------|--------|------|----------|\n"
    
    for i, stock in enumerate(stocks, 1):
        result += f"| {i} | {stock['code']} | {stock['name']} | {stock['close']:.2f} | {stock['change_pct']:.2f}% | {stock['turnover_pct']:.2f}% | {stock['volume_ratio']:.2f} | {stock['reason']} |\n"
    
    return result
