"""AKShare-based data fetching functions for A-share market support."""

from typing import Annotated, Optional
from datetime import datetime
from dateutil.relativedelta import relativedelta
import pandas as pd
import akshare as ak
import os
import time
import logging

from .config import get_config
from .utils import safe_ticker_component

logger = logging.getLogger(__name__)


def _is_a_share_ticker(symbol: str) -> bool:
    """Check if a symbol is an A-share ticker.

    A-share tickers are 6-digit codes optionally prefixed with exchange
    (sh/sz/bj) or suffixed with exchange (.SH/.SZ/.BJ/.ss/.sz).
    """
    s = symbol.strip().upper()
    # Remove common prefixes
    for prefix in ("SH", "SZ", "BJ"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    # Remove common suffixes (including .SS/.SH for Shanghai from Yahoo Finance convention)
    for suffix in (".SS", ".SZ", ".BJ", ".SH"):
        if s.endswith(suffix):
            s = s[:-len(suffix)]
    # Pure 6-digit numeric code
    # A-share codes: Shanghai starts with 6, Shenzhen starts with 0/3, Beijing starts with 8/4
    if not (s.isdigit() and len(s) == 6):
        return False
    first_digit = s[0]
    return first_digit in ("0", "3", "6", "8", "4")


def _normalize_a_share_symbol(symbol: str) -> str:
    """Normalize A-share symbol to akshare format (e.g. '000001').

    Removes exchange prefixes/suffixes so akshare receives a plain 6-digit code.
    """
    s = symbol.strip().upper()
    for prefix in ("SH", "SZ", "BJ"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    for suffix in (".SS", ".SZ", ".BJ", ".SH"):
        if s.endswith(suffix):
            s = s[:-len(suffix)]
    return s.lower()


def _ak_retry(func, max_retries=3, base_delay=1.0):
    """Execute an akshare call with exponential backoff on failures."""
    for attempt in range(max_retries + 1):
        try:
            return func()
        except Exception as e:
            if attempt < max_retries:
                delay = base_delay * (2 ** attempt)
                logger.warning(f"AKShare request failed, retrying in {delay:.0f}s (attempt {attempt + 1}/{max_retries}): {e}")
                time.sleep(delay)
            else:
                raise


def get_stock(
    symbol: str,
    start_date: str,
    end_date: str
) -> str:
    """
    Retrieve A-share daily OHLCV data using AKShare.

    Args:
        symbol: A-share ticker symbol, e.g. '000001', 'SH600519', '000001.SZ'
        start_date: Start date in yyyy-mm-dd format
        end_date: End date in yyyy-mm-dd format

    Returns:
        CSV string containing the daily OHLCV data for the specified date range.
    """
    code = _normalize_a_share_symbol(symbol)

    try:
        df = _ak_retry(lambda: ak.stock_zh_a_hist(
            symbol=code,
            period="daily",
            start_date=start_date.replace("-", ""),
            end_date=end_date.replace("-", ""),
            adjust="qfq"  # 前复权
        ))
    except Exception as e:
        raise RuntimeError(f"Failed to retrieve stock data from AKShare for {symbol}: {str(e)}")

    if df is None or df.empty:
        return f"No data found for symbol '{symbol}' between {start_date} and {end_date}"

    # Rename columns to standard OHLCV names
    column_map = {
        "日期": "Date",
        "开盘": "Open",
        "收盘": "Close",
        "最高": "High",
        "最低": "Low",
        "成交量": "Volume",
        "成交额": "Amount",
        "振幅": "Amplitude",
        "涨跌幅": "ChangePct",
        "涨跌额": "Change",
        "换手率": "Turnover",
    }
    df = df.rename(columns=column_map)

    # Ensure Date column exists and format
    if "Date" in df.columns:
        df["Date"] = pd.to_datetime(df["Date"]).dt.strftime("%Y-%m-%d")

    # Round numerical values
    numeric_columns = ["Open", "High", "Low", "Close", "Amount"]
    for col in numeric_columns:
        if col in df.columns:
            df[col] = df[col].round(2)

    csv_string = df.to_csv(index=False)

    header = f"# Stock data for {symbol.upper()} from {start_date} to {end_date}\n"
    header += f"# Total records: {len(df)}\n"
    header += f"# Data retrieved on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"

    return header + csv_string


def get_indicators(
    symbol: str,
    indicator: str,
    curr_date: str,
    look_back_days: int = 30,
) -> str:
    """
    Retrieve technical indicators for an A-share stock using AKShare.

    Args:
        symbol: A-share ticker symbol
        indicator: Technical indicator name (rsi, macd, boll, etc.)
        curr_date: Current trading date, YYYY-mm-dd
        look_back_days: Number of days to look back

    Returns:
        Formatted string with indicator values over the lookback period.
    """
    from stockstats import wrap

    code = _normalize_a_share_symbol(symbol)
    end_date = curr_date
    curr_date_dt = datetime.strptime(curr_date, "%Y-%m-%d")
    before = curr_date_dt - relativedelta(days=look_back_days + 60)  # extra buffer for indicator calc

    try:
        df = _ak_retry(lambda: ak.stock_zh_a_hist(
            symbol=code,
            period="daily",
            start_date=before.strftime("%Y%m%d"),
            end_date=end_date.replace("-", ""),
            adjust="qfq"
        ))
    except Exception as e:
        raise RuntimeError(f"Failed to retrieve indicator data from AKShare for {symbol}: {str(e)}")

    if df is None or df.empty:
        return f"No data found for symbol '{symbol}'"

    # Rename to English for stockstats compatibility
    column_map = {
        "日期": "Date",
        "开盘": "open",
        "收盘": "close",
        "最高": "high",
        "最低": "low",
        "成交量": "volume",
    }
    df = df.rename(columns=column_map)
    df["Date"] = pd.to_datetime(df["Date"])

    # stockstats requires lowercase column names
    for col in ["open", "high", "low", "close", "volume"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["close"])

    try:
        stock_df = wrap(df)
        stock_df[indicator]  # trigger calculation
    except Exception as e:
        return f"Error calculating indicator {indicator} for {symbol}: {str(e)}"

    stock_df["Date"] = stock_df["Date"].dt.strftime("%Y-%m-%d")

    # Filter to requested lookback window
    before_str = before.strftime("%Y-%m-%d")
    stock_df = stock_df[stock_df["Date"] >= before_str]

    # Build result string
    ind_string = ""
    for _, row in stock_df.iterrows():
        date_str = row["Date"]
        val = row.get(indicator)
        if pd.isna(val):
            ind_string += f"{date_str}: N/A\n"
        else:
            ind_string += f"{date_str}: {val}\n"

    result_str = (
        f"## {indicator} values from {before.strftime('%Y-%m-%d')} to {end_date}:\n\n"
        + ind_string
    )

    return result_str


def get_fundamentals(ticker: str, curr_date: str = None) -> str:
    """
    Retrieve A-share company fundamentals using AKShare.

    Args:
        ticker: A-share ticker symbol
        curr_date: Current date (not used for akshare)

    Returns:
        Formatted string with company overview data.
    """
    code = _normalize_a_share_symbol(ticker)

    try:
        # Use stock_individual_info_em for basic info
        df = _ak_retry(lambda: ak.stock_individual_info_em(symbol=code))
    except Exception as e:
        raise RuntimeError(f"Failed to retrieve fundamentals from AKShare for {ticker}: {str(e)}")

    if df is None or df.empty:
        return f"No fundamentals data found for symbol '{ticker}'"

    # df has columns: 'item' and 'value'
    lines = []
    for _, row in df.iterrows():
        item = row.get("item", "")
        value = row.get("value", "")
        if item and value is not None:
            lines.append(f"{item}: {value}")

    header = f"# Company Fundamentals for {ticker.upper()}\n"
    header += f"# Data retrieved on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"

    return header + "\n".join(lines)


def get_balance_sheet(ticker: str, freq: str = "quarterly", curr_date: str = None):
    """Get balance sheet data for A-share from AKShare."""
    code = _normalize_a_share_symbol(ticker)

    try:
        if freq.lower() == "quarterly":
            df = _ak_retry(lambda: ak.stock_financial_report_sina(stock=code, symbol="zcfzb"))
        else:
            df = _ak_retry(lambda: ak.stock_financial_report_sina(stock=code, symbol="zcfzb"))
    except Exception as e:
        raise RuntimeError(f"Failed to retrieve balance sheet from AKShare for {ticker}: {str(e)}")

    if df is None or df.empty:
        return f"No balance sheet data found for symbol '{ticker}'"

    csv_string = df.to_csv(index=False)
    header = f"# Balance Sheet data for {ticker.upper()} ({freq})\n"
    header += f"# Data retrieved on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
    return header + csv_string


def get_cashflow(ticker: str, freq: str = "quarterly", curr_date: str = None):
    """Get cash flow data for A-share from AKShare."""
    code = _normalize_a_share_symbol(ticker)

    try:
        if freq.lower() == "quarterly":
            df = _ak_retry(lambda: ak.stock_financial_report_sina(stock=code, symbol="xjll"))
        else:
            df = _ak_retry(lambda: ak.stock_financial_report_sina(stock=code, symbol="xjll"))
    except Exception as e:
        raise RuntimeError(f"Failed to retrieve cash flow from AKShare for {ticker}: {str(e)}")

    if df is None or df.empty:
        return f"No cash flow data found for symbol '{ticker}'"

    csv_string = df.to_csv(index=False)
    header = f"# Cash Flow data for {ticker.upper()} ({freq})\n"
    header += f"# Data retrieved on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
    return header + csv_string


def get_income_statement(ticker: str, freq: str = "quarterly", curr_date: str = None):
    """Get income statement data for A-share from AKShare."""
    code = _normalize_a_share_symbol(ticker)

    try:
        if freq.lower() == "quarterly":
            df = _ak_retry(lambda: ak.stock_financial_report_sina(stock=code, symbol="lrb"))
        else:
            df = _ak_retry(lambda: ak.stock_financial_report_sina(stock=code, symbol="lrb"))
    except Exception as e:
        raise RuntimeError(f"Failed to retrieve income statement from AKShare for {ticker}: {str(e)}")

    if df is None or df.empty:
        return f"No income statement data found for symbol '{ticker}'"

    csv_string = df.to_csv(index=False)
    header = f"# Income Statement data for {ticker.upper()} ({freq})\n"
    header += f"# Data retrieved on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
    return header + csv_string


def get_news(
    ticker: str,
    start_date: str,
    end_date: str,
) -> str:
    """
    Retrieve news for a specific A-share stock using AKShare.

    Args:
        ticker: A-share ticker symbol
        start_date: Start date in yyyy-mm-dd format
        end_date: End date in yyyy-mm-dd format

    Returns:
        Formatted string containing news articles
    """
    code = _normalize_a_share_symbol(ticker)

    try:
        df = _ak_retry(lambda: ak.stock_news_em(symbol=code))
    except Exception as e:
        raise RuntimeError(f"Failed to fetch news from AKShare for {ticker}: {str(e)}")

    if df is None or df.empty:
        return f"No news found for {ticker}"

    # Filter by date range if possible
    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
    end_dt = datetime.strptime(end_date, "%Y-%m-%d")

    news_str = ""
    filtered_count = 0

    # AKShare news columns: 关键词, 新闻标题, 新闻内容, 发布时间, 文章来源
    for _, row in df.iterrows():
        title = row.get("新闻标题", "")
        content = row.get("新闻内容", "")
        pub_time = row.get("发布时间", "")
        source = row.get("文章来源", "")

        # Simple date filtering on pub_time string
        if pub_time:
            try:
                pub_dt = datetime.strptime(str(pub_time)[:10], "%Y-%m-%d")
                if not (start_dt <= pub_dt <= end_dt + relativedelta(days=1)):
                    continue
            except ValueError:
                pass

        news_str += f"### {title} (source: {source})\n"
        if content:
            news_str += f"{content}\n"
        news_str += f"发布时间: {pub_time}\n\n"
        filtered_count += 1

    if filtered_count == 0:
        return f"No news found for {ticker} between {start_date} and {end_date}"

    return f"## {ticker} News, from {start_date} to {end_date}:\n\n{news_str}"


def get_global_news(
    curr_date: str,
    look_back_days: Optional[int] = None,
    limit: Optional[int] = None,
) -> str:
    """
    Retrieve global/A-share market macro news using AKShare.

    Tries multiple news sources in order:
    1. CCTV financial news (ak.news_cctv)
    2. A-share market activity overview (fallback)

    Args:
        curr_date: Current date in yyyy-mm-dd format
        look_back_days: Number of days to look back
        limit: Maximum number of articles to return

    Returns:
        Formatted string containing macro news articles
    """
    config = get_config()
    if look_back_days is None:
        look_back_days = config.get("global_news_lookback_days", 7)
    if limit is None:
        limit = config.get("global_news_article_limit", 10)

    curr_dt = datetime.strptime(curr_date, "%Y-%m-%d")
    start_dt = curr_dt - relativedelta(days=look_back_days)
    start_date = start_dt.strftime("%Y-%m-%d")

    news_str = ""

    # Try CCTV financial news first
    try:
        df_news = _ak_retry(lambda: ak.news_cctv())
        if df_news is not None and not df_news.empty:
            for _, row in df_news.head(limit).iterrows():
                title = row.get("标题", row.get("title", ""))
                pub_date = str(row.get("发布时间", row.get("date", "")))
                content = str(row.get("内容", row.get("content", "")))[:300]
                news_str += f"### {title}\n"
                news_str += f"发布时间: {pub_date}\n"
                if content:
                    news_str += f"{content}\n"
                news_str += "\n"
    except Exception as e:
        logger.warning(f"CCTV news fetch failed: {e}")

    # Fallback: A-share market overview from limit-up pool data
    if not news_str:
        try:
            df = _ak_retry(lambda: ak.stock_zt_pool_em(date=curr_date.replace("-", "")))
            if df is not None and not df.empty:
                news_str += f"## A股市场概况 ({curr_date})\n\n"
                news_str += f"涨停家数: {len(df)} 只\n"
                industries = df["所属行业"].value_counts().head(5) if "所属行业" in df.columns else []
                if len(industries) > 0:
                    news_str += "\n**活跃板块 (涨停TOP5)**:\n"
                    for ind, count in industries.items():
                        news_str += f"- {ind}: {count}只涨停\n"
        except Exception as e:
            logger.warning(f"Market overview fetch failed: {e}")

    if not news_str:
        return f"No A-share market news available for {curr_date}"

    return f"## A-Share Market News, from {start_date} to {curr_date}:\n\n{news_str}"


def get_insider_transactions(ticker: str) -> str:
    """Get insider transactions for A-share from AKShare."""
    code = _normalize_a_share_symbol(ticker)

    try:
        df = _ak_retry(lambda: ak.stock_gdfx_free_holding_detail_em())
        # Filter for specific stock if possible
        if "股票代码" in df.columns:
            df = df[df["股票代码"] == code]
    except Exception as e:
        raise RuntimeError(f"Failed to retrieve insider transactions from AKShare for {ticker}: {str(e)}")

    if df is None or df.empty:
        return f"No insider transactions data found for symbol '{ticker}'"

    csv_string = df.to_csv(index=False)
    header = f"# Insider Transactions data for {ticker.upper()}\n"
    header += f"# Data retrieved on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
    return header + csv_string
