import time
import logging

import pandas as pd
import yfinance as yf
from yfinance.exceptions import YFRateLimitError
from stockstats import wrap
from typing import Annotated
import os
from .config import get_config
from .utils import safe_ticker_component

logger = logging.getLogger(__name__)


def yf_retry(func, max_retries=3, base_delay=2.0):
    """Execute a yfinance call with exponential backoff on rate limits.

    yfinance raises YFRateLimitError on HTTP 429 responses but does not
    retry them internally. This wrapper adds retry logic specifically
    for rate limits. Other exceptions propagate immediately.
    """
    for attempt in range(max_retries + 1):
        try:
            return func()
        except YFRateLimitError:
            if attempt < max_retries:
                delay = base_delay * (2 ** attempt)
                logger.warning(f"Yahoo Finance rate limited, retrying in {delay:.0f}s (attempt {attempt + 1}/{max_retries})")
                time.sleep(delay)
            else:
                raise


def _clean_dataframe(data: pd.DataFrame) -> pd.DataFrame:
    """Normalize a stock DataFrame for stockstats: parse dates, drop invalid rows, fill price gaps."""
    data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
    data = data.dropna(subset=["Date"])

    price_cols = [c for c in ["Open", "High", "Low", "Close", "Volume"] if c in data.columns]
    data[price_cols] = data[price_cols].apply(pd.to_numeric, errors="coerce")
    data = data.dropna(subset=["Close"])
    data[price_cols] = data[price_cols].ffill().bfill()

    return data


def _convert_a_share_to_yfinance(symbol: str) -> str:
    """Convert A-share symbol to yfinance format.
    
    yfinance uses:
    - .SS for Shanghai (6xxxxxx, 688xxx)
    - .SZ for Shenzhen (0xxxxxx, 300xxx)
    - .BJ for Beijing (8xxxxxx, 4xxxxxx)
    """
    from .akshare_data import _normalize_a_share_symbol
    
    code = _normalize_a_share_symbol(symbol)
    
    if code.startswith("6"):
        # Shanghai (including STAR Market 688xxx)
        return f"{code}.SS"
    elif code.startswith("0") or code.startswith("3"):
        # Shenzhen (including ChiNext 300xxx)
        return f"{code}.SZ"
    elif code.startswith("8") or code.startswith("4"):
        # Beijing Stock Exchange
        return f"{code}.BJ"
    else:
        return symbol


def _load_ohlcv_a_stock_data(symbol: str, start_str: str, end_str: str) -> pd.DataFrame:
    """使用 a_stock_data 模块获取 OHLCV 数据 (mootdx + 腾讯财经)"""
    from .a_stock_data import get_mootdx_klines
    from datetime import datetime
    
    # 计算需要的天数
    try:
        start_dt = datetime.strptime(start_str, "%Y-%m-%d")
        end_dt = datetime.strptime(end_str, "%Y-%m-%d")
        days_diff = (end_dt - start_dt).days
        offset = max(days_diff + 30, 100)
    except:
        offset = 200
    
    # 使用 mootdx 获取 K线
    df = get_mootdx_klines(symbol, offset=offset)
    
    # 按日期过滤
    if len(df) > 0:
        df = df[(df["Date"] >= start_str) & (df["Date"] <= end_str)]
    
    return df


def _load_ohlcv_akshare(symbol: str, start_str: str, end_str: str) -> pd.DataFrame:
    """Load OHLCV data for A-share using AKShare."""
    import akshare as ak
    from .akshare_data import _normalize_a_share_symbol

    code = _normalize_a_share_symbol(symbol)
    df = ak.stock_zh_a_hist(
        symbol=code,
        period="daily",
        start_date=start_str.replace("-", ""),
        end_date=end_str.replace("-", ""),
        adjust="qfq",
    )
    # Rename to yfinance-compatible column names for stockstats
    column_map = {
        "日期": "Date",
        "开盘": "Open",
        "收盘": "Close",
        "最高": "High",
        "最低": "Low",
        "成交量": "Volume",
    }
    df = df.rename(columns=column_map)
    df["Date"] = pd.to_datetime(df["Date"])
    return df


def load_ohlcv(symbol: str, curr_date: str) -> pd.DataFrame:
    """Fetch OHLCV data with caching, filtered to prevent look-ahead bias.

    Downloads 5 years of data up to today and caches per symbol. On
    subsequent calls the cache is reused. Rows after curr_date are
    filtered out so backtests never see future prices.

    Automatically routes A-share tickers to AKShare instead of yfinance.
    """
    from .akshare_data import _is_a_share_ticker

    # Reject ticker values that would escape the cache directory when
    # interpolated into the cache filename (e.g. ``../../tmp/x``).
    safe_symbol = safe_ticker_component(symbol)

    config = get_config()
    curr_date_dt = pd.to_datetime(curr_date)

    # Cache uses a fixed window (5y to today) so one file per symbol
    today_date = pd.Timestamp.today()
    start_date = today_date - pd.DateOffset(years=5)
    start_str = start_date.strftime("%Y-%m-%d")
    end_str = today_date.strftime("%Y-%m-%d")

    is_a_share = _is_a_share_ticker(symbol)
    cache_suffix = "AKShare" if is_a_share else "YFin"

    os.makedirs(config["data_cache_dir"], exist_ok=True)
    data_file = os.path.join(
        config["data_cache_dir"],
        f"{safe_symbol}-{cache_suffix}-data-{start_str}-{end_str}.csv",
    )

    if os.path.exists(data_file):
        data = pd.read_csv(data_file, on_bad_lines="skip", encoding="utf-8")
    else:
        if is_a_share:
            data = None
            # 1. 优先尝试 a_stock_data (mootdx + 腾讯财经)
            try:
                logger.info(f"使用 a_stock_data 获取 {symbol} 数据")
                data = _load_ohlcv_a_stock_data(symbol, start_str, end_str)
                if len(data) == 0:
                    raise RuntimeError("a_stock_data 返回空数据")
            except Exception as e:
                logger.warning(f"a_stock_data 失败: {e}")
                data = None
            
            # 2. 其次尝试 akshare
            if data is None or len(data) == 0:
                try:
                    logger.info(f"使用 akshare 获取 {symbol} 数据")
                    data = _load_ohlcv_akshare(symbol, start_str, end_str)
                    if len(data) == 0:
                        raise RuntimeError("akshare 返回空数据")
                except Exception as e:
                    logger.warning(f"akshare 失败: {e}")
                    data = None
            
            # 3. 最后回退到 yfinance
            if data is None or len(data) == 0:
                logger.info(f"回退到 yfinance 获取 {symbol} 数据")
                yf_symbol = _convert_a_share_to_yfinance(symbol)
                data = yf_retry(lambda: yf.download(
                    yf_symbol,
                    start=start_str,
                    end=end_str,
                    multi_level_index=False,
                    progress=False,
                    auto_adjust=True,
                ))
                data = data.reset_index()
        else:
            data = yf_retry(lambda: yf.download(
                symbol,
                start=start_str,
                end=end_str,
                multi_level_index=False,
                progress=False,
                auto_adjust=True,
            ))
            data = data.reset_index()
        data.to_csv(data_file, index=False, encoding="utf-8")

    data = _clean_dataframe(data)

    # Filter to curr_date to prevent look-ahead bias in backtesting
    data = data[data["Date"] <= curr_date_dt]

    return data


def filter_financials_by_date(data: pd.DataFrame, curr_date: str) -> pd.DataFrame:
    """Drop financial statement columns (fiscal period timestamps) after curr_date.

    yfinance financial statements use fiscal period end dates as columns.
    Columns after curr_date represent future data and are removed to
    prevent look-ahead bias.
    """
    if not curr_date or data.empty:
        return data
    cutoff = pd.Timestamp(curr_date)
    mask = pd.to_datetime(data.columns, errors="coerce") <= cutoff
    return data.loc[:, mask]


class StockstatsUtils:
    @staticmethod
    def get_stock_stats(
        symbol: Annotated[str, "ticker symbol for the company"],
        indicator: Annotated[
            str, "quantitative indicators based off of the stock data for the company"
        ],
        curr_date: Annotated[
            str, "curr date for retrieving stock price data, YYYY-mm-dd"
        ],
    ):
        data = load_ohlcv(symbol, curr_date)
        df = wrap(data)
        df["Date"] = df["Date"].dt.strftime("%Y-%m-%d")
        curr_date_str = pd.to_datetime(curr_date).strftime("%Y-%m-%d")

        df[indicator]  # trigger stockstats to calculate the indicator
        matching_rows = df[df["Date"].str.startswith(curr_date_str)]

        if not matching_rows.empty:
            indicator_value = matching_rows[indicator].values[0]
            return indicator_value
        else:
            return "N/A: Not a trading day (weekend or holiday)"
