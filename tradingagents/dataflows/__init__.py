"""Dataflows module - data acquisition and processing for trading agents."""

from .a_stock_scanner import (
    analyze_market_sentiment,
    identify_main_themes,
    identify_leaders,
    build_candidate_pool,
    get_candidate_stocks_for_analysis,
    get_daily_limit_up_stocks,
    scan_short_term_candidates,
    generate_trading_recommendation,
)
from .a_share_sentiment import fetch_a_share_sentiment

__all__ = [
    "analyze_market_sentiment",
    "identify_main_themes",
    "identify_leaders",
    "build_candidate_pool",
    "get_candidate_stocks_for_analysis",
    "get_daily_limit_up_stocks",
    "scan_short_term_candidates",
    "generate_trading_recommendation",
    "fetch_a_share_sentiment",
]
