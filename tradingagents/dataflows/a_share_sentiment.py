"""A-share sentiment inputs from China retail/community market sources."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import akshare as ak
import pandas as pd

from .a_stock_scanner import analyze_market_sentiment
from .akshare_data import _ak_retry, _normalize_a_share_symbol


def fetch_a_share_sentiment(ticker: str, start_date: str, end_date: str) -> str:
    """Fetch A-share sentiment inputs as a prompt-ready text block.

    A-share retail sentiment does not have a direct StockTwits-style
    Bullish/Bearish feed, so this combines China-specific attention and
    community signals with market-breadth context.
    """
    code = _normalize_a_share_symbol(ticker)
    eastmoney_symbol = _eastmoney_symbol(code)
    date_compact = end_date.replace("-", "")

    eastmoney_parts = [
        _source_frame(
            "Eastmoney heat detail",
            lambda: ak.stock_hot_rank_detail_em(symbol=eastmoney_symbol),
        ),
        _source_frame(
            "Eastmoney realtime rank movement",
            lambda: ak.stock_hot_rank_detail_realtime_em(symbol=eastmoney_symbol),
        ),
        _source_frame(
            "Eastmoney hot keywords",
            lambda: ak.stock_hot_keyword_em(symbol=eastmoney_symbol),
        ),
        _source_frame(
            "Eastmoney related stocks",
            lambda: ak.stock_hot_rank_relate_em(symbol=eastmoney_symbol),
        ),
    ]

    xueqiu_parts = [
        _source_frame(
            "Xueqiu discussion ranking",
            lambda: _filter_symbol_rows(ak.stock_hot_tweet_xq(symbol="最热门"), code, eastmoney_symbol),
        ),
        _source_frame(
            "Xueqiu follow ranking",
            lambda: _filter_symbol_rows(ak.stock_hot_follow_xq(symbol="最热门"), code, eastmoney_symbol),
        ),
        _source_frame(
            "Xueqiu shared-trade ranking",
            lambda: _filter_symbol_rows(ak.stock_hot_deal_xq(symbol="最热门"), code, eastmoney_symbol),
        ),
    ]

    baidu_block = _source_frame(
        "Baidu stock search heat",
        lambda: _filter_symbol_rows(
            ak.stock_hot_search_baidu(symbol="A股", date=date_compact, time="今日"),
            code,
            eastmoney_symbol,
            source_label="Baidu stock search heat",
            original_ticker=ticker,
            mark_absent=True,
        ),
    )
    breadth_block = _market_breadth_block(end_date)

    return "\n\n".join(
        [
            f"# A-share sentiment inputs for {ticker} ({start_date} to {end_date})",
            "## Eastmoney retail heat\n" + "\n\n".join(eastmoney_parts),
            "## Xueqiu community rankings\n" + "\n\n".join(xueqiu_parts),
            "## Baidu stock search heat\n" + baidu_block,
            "## A-share market breadth\n" + breadth_block,
        ]
    )


def _eastmoney_symbol(code: str) -> str:
    if code.startswith("6"):
        return f"SH{code}"
    if code.startswith(("4", "8")):
        return f"BJ{code}"
    return f"SZ{code}"


def _source_frame(label: str, loader: Callable[[], pd.DataFrame], *, limit: int = 8) -> str:
    try:
        result = _ak_retry(loader)
    except Exception as exc:  # noqa: BLE001 - a single public source must not block analysis
        return f"### {label}\n<{label.lower()} unavailable: {type(exc).__name__}: {exc}>"

    note = None
    df = result
    if isinstance(result, tuple):
        df, note = result
    if df is None or df.empty:
        return f"### {label}\n<no {label.lower()} rows found>"

    return f"### {label}\n{_format_frame(df, limit=limit, note=note)}"


def _filter_symbol_rows(
    df: pd.DataFrame,
    code: str,
    prefixed_code: str,
    *,
    source_label: str | None = None,
    original_ticker: str | None = None,
    mark_absent: bool = False,
) -> pd.DataFrame | tuple[pd.DataFrame, str]:
    if df is None or df.empty:
        return df

    needles = {code.upper(), prefixed_code.upper(), f"{code}.SZ", f"{code}.SH", f"{code}.BJ"}
    mask = pd.Series(False, index=df.index)
    for column in df.columns:
        values = df[column].astype(str).str.upper()
        column_mask = pd.Series(False, index=df.index)
        for needle in needles:
            column_mask = column_mask | values.str.contains(needle, regex=False, na=False)
        mask = mask | column_mask

    matches = df[mask]
    if not matches.empty:
        return matches
    top_rows = df.head(5)
    if mark_absent:
        label = source_label or "source"
        ticker = original_ticker or code
        note = (
            f"Target {ticker} / {prefixed_code} was not found in {label}; "
            "showing current top rows for market-attention context."
        )
        return top_rows, note
    return top_rows


def _format_frame(df: pd.DataFrame, *, limit: int, note: str | None = None) -> str:
    formatted = df.head(limit).copy()
    for column in formatted.columns:
        formatted[column] = formatted[column].map(_format_value)
    table = formatted.to_string(index=False)
    if note:
        return note + "\n" + table
    return table


def _format_value(value: Any) -> str:
    if pd.isna(value):
        return ""
    return str(value)


def _market_breadth_block(end_date: str) -> str:
    try:
        sentiment = analyze_market_sentiment(end_date)
    except Exception as exc:  # noqa: BLE001 - market breadth is additive context
        return f"<a-share market breadth unavailable: {type(exc).__name__}: {exc}>"

    lines = [
        f"市场日期: {sentiment.get('date', end_date)}",
        f"市场情绪评分: {sentiment.get('market_score', 'unknown')}",
        f"情绪状态: {sentiment.get('market_status', 'unknown')}",
        f"涨停家数: {sentiment.get('limit_up_count', 'unknown')}",
        f"跌停家数: {sentiment.get('limit_down_count', 'unknown')}",
        f"最高连板: {sentiment.get('highest_board', 'unknown')}",
        f"炸板率: {sentiment.get('explosion_rate', 'unknown')}",
        f"适合交易: {'是' if sentiment.get('can_trade') else '否'}",
    ]
    warnings = sentiment.get("warnings") or []
    if warnings:
        lines.append("风险提示: " + "; ".join(str(item) for item in warnings))
    return "\n".join(lines)
