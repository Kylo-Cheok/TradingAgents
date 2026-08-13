"""
A 股全栈数据模块 - 基于 https://github.com/simonlin1212/a-stock-data
整合 mootdx (K线) + 腾讯财经 (PE/PB/市值/换手率) 等稳定数据源
"""

import logging
import urllib.request
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import pandas as pd

from .akshare_data import _normalize_a_share_symbol

logger = logging.getLogger(__name__)


def get_prefix(code: str) -> str:
    """获取市场前缀
    
    Args:
        code: 6位数字代码
        
    Returns:
        "sh" (上海), "sz" (深圳), "bj" (北京)
    """
    code = str(code).zfill(6)
    if code.startswith(("6", "9")):
        return "sh"
    elif code.startswith(("8", "4")):
        return "bj"
    else:
        return "sz"


def tencent_quote(codes: List[str]) -> Dict[str, Dict[str, Any]]:
    """批量拉取腾讯财经实时行情
    
    提供 PE(TTM)、PB、市值、换手率、涨跌停价等估值指标
    
    Args:
        codes: 6位数字代码列表，如 ["688017", "300476"]
        
    Returns:
        {code: {name, price, pe_ttm, pb, mcap_yi, ...}}
    """
    prefixed = []
    for c in codes:
        c = _normalize_a_share_symbol(c)
        prefix = get_prefix(c)
        prefixed.append(f"{prefix}{c}")
    
    url = "https://qt.gtimg.cn/q=" + ",".join(prefixed)
    req = urllib.request.Request(url)
    req.add_header("User-Agent", "Mozilla/5.0")
    
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        data = resp.read().decode("gbk", errors="ignore")
    except Exception as e:
        logger.warning(f"腾讯财经 API 失败: {e}")
        raise RuntimeError(f"腾讯财经 API 失败: {e}")
    
    result = {}
    for line in data.strip().split(";"):
        if not line.strip() or "=" not in line or '"' not in line:
            continue
        key = line.split("=")[0].split("_")[-1]
        vals = line.split('"')[1].split("~")
        if len(vals) < 53:
            continue
        code = key[2:]
        result[code] = {
            "name": vals[1],
            "price": float(vals[3]) if vals[3] else 0,
            "last_close": float(vals[4]) if vals[4] else 0,
            "open": float(vals[5]) if vals[5] else 0,
            "change_amt": float(vals[31]) if vals[31] else 0,
            "change_pct": float(vals[32]) if vals[32] else 0,
            "high": float(vals[33]) if vals[33] else 0,
            "low": float(vals[34]) if vals[34] else 0,
            "amount_wan": float(vals[37]) if vals[37] else 0,
            "turnover_pct": float(vals[38]) if vals[38] else 0,
            "pe_ttm": float(vals[39]) if vals[39] else 0,
            "amplitude_pct": float(vals[43]) if vals[43] else 0,
            "mcap_yi": float(vals[44]) if vals[44] else 0,
            "float_mcap_yi": float(vals[45]) if vals[45] else 0,
            "pb": float(vals[46]) if vals[46] else 0,
            "limit_up": float(vals[47]) if vals[47] else 0,
            "limit_down": float(vals[48]) if vals[48] else 0,
            "vol_ratio": float(vals[49]) if vals[49] else 0,
            "pe_static": float(vals[52]) if vals[52] else 0,
        }
    return result


def get_mootdx_klines(code: str, offset: int = 100, category: int = 4) -> pd.DataFrame:
    """获取 mootdx K线数据
    
    Args:
        code: 6位数字代码
        offset: 获取最近多少根K线
        category: K线周期 (4=日线, 5=周线, 6=月线, 7=1分钟, 8=5分钟, 9=15分钟, 10=30分钟, 11=60分钟)
        
    Returns:
        DataFrame with columns: Date, Open, High, Low, Close, Volume, Amount
    """
    try:
        from mootdx.quotes import Quotes
    except ImportError:
        raise RuntimeError("需要安装 mootdx: pip install mootdx")
    
    code = _normalize_a_share_symbol(code)

    server = _get_mootdx_hq_server()
    factory_kwargs = {"market": "std"}
    if server is not None:
        factory_kwargs["server"] = server
    client = Quotes.factory(**factory_kwargs)
    klines = client.bars(symbol=code, category=category, offset=offset)
    
    if klines is None or len(klines) == 0:
        raise RuntimeError(f"mootdx 获取 K线失败: {code}")
    
    df = pd.DataFrame(klines)
    df.columns = [col.lower() for col in df.columns]
    
    if "datetime" in df.columns:
        df["Date"] = pd.to_datetime(df["datetime"]).dt.strftime("%Y-%m-%d")
    else:
        df["Date"] = pd.date_range(end=datetime.now(), periods=len(df)).strftime("%Y-%m-%d")
    
    column_map = {
        "open": "Open",
        "high": "High",
        "low": "Low",
        "close": "Close",
        "vol": "Volume",
        "amount": "Amount",
    }
    
    for old_col, new_col in column_map.items():
        if old_col in df.columns and new_col not in df.columns:
            df[new_col] = df[old_col]
    
    # 确保必需列存在
    for col in ["Open", "High", "Low", "Close", "Volume"]:
        if col not in df.columns:
            df[col] = 0
    
    return df[["Date", "Open", "High", "Low", "Close", "Volume", "Amount"]].sort_values("Date")


def _get_mootdx_hq_server() -> tuple[str, int] | None:
    """Return a usable mootdx HQ server when BESTIP is blank."""
    try:
        from mootdx import config as mootdx_config
    except ImportError:
        return None

    bestip = mootdx_config.get("BESTIP.HQ")
    if isinstance(bestip, (tuple, list)) and len(bestip) == 2:
        return bestip[0], int(bestip[1])

    servers = mootdx_config.get("SERVER.HQ", [])
    if not servers:
        return None
    first = servers[0]
    if isinstance(first, (tuple, list)) and len(first) >= 3:
        return first[1], int(first[2])
    if isinstance(first, (tuple, list)) and len(first) == 2:
        return first[0], int(first[1])
    return None


def get_stock_data_a_stock(symbol: str, start_date: str, end_date: str) -> str:
    """获取 A 股股票数据 (mootdx K线 + 腾讯财经估值)
    
    Args:
        symbol: A股代码 (支持多种格式)
        start_date: 开始日期 (YYYY-MM-DD)
        end_date: 结束日期 (YYYY-MM-DD)
        
    Returns:
        CSV格式的股票数据
    """
    code = _normalize_a_share_symbol(symbol)
    
    # 计算需要的天数
    try:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        days_diff = (end_dt - start_dt).days
        offset = max(days_diff + 30, 100)  # 多取一些做buffer
    except:
        offset = 200
    
    # 获取K线数据
    df = get_mootdx_klines(code, offset=offset)
    
    # 按日期过滤
    if len(df) > 0:
        df = df[(df["Date"] >= start_date) & (df["Date"] <= end_date)]
    
    # 获取实时估值信息 (腾讯财经)
    quote_info = ""
    try:
        quotes = tencent_quote([code])
        if code in quotes:
            q = quotes[code]
            quote_info = (
                f"# 估值信息: {q['name']}({code})\n"
                f"# 价格: {q['price']} 涨跌: {q['change_pct']}% 涨跌额: {q['change_amt']}\n"
                f"# PE(TTM): {q['pe_ttm']} PB: {q['pb']} 市值: {q['mcap_yi']}亿\n"
                f"# 换手率: {q['turnover_pct']}% 涨停: {q['limit_up']} 跌停: {q['limit_down']}\n\n"
            )
    except Exception as e:
        logger.warning(f"获取腾讯财经估值失败: {e}")
    
    # 构建返回结果
    header = f"# 股票数据: {symbol.upper()}\n"
    header += f"# 数据源: mootdx (K线) + 腾讯财经 (估值)\n"
    header += f"# 日期范围: {start_date} - {end_date}\n"
    header += f"# 数据量: {len(df)}\n"
    header += f"# 更新时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
    header += quote_info
    
    return header + df.to_csv(index=False)


def get_indicators_a_stock(symbol: str, indicator: str, curr_date: str, look_back_days: int = 30) -> str:
    """获取 A 股技术指标
    
    Args:
        symbol: A股代码
        indicator: 技术指标名称 (rsi, macd, boll, close_20_sma 等)
        curr_date: 当前日期 (YYYY-MM-DD)
        look_back_days: 回看天数
        
    Returns:
        格式化的技术指标字符串
    """
    from stockstats import wrap
    
    code = _normalize_a_share_symbol(symbol)
    curr_date_dt = datetime.strptime(curr_date, "%Y-%m-%d")
    start_dt = curr_date_dt - timedelta(days=look_back_days + 60)
    
    # 获取足够的数据计算指标
    df = get_mootdx_klines(code, offset=look_back_days + 60)
    
    # 转换为 stockstats 需要的格式 (全小写列名)
    df_stats = df.copy()
    df_stats.columns = [col.lower() for col in df_stats.columns]
    if "date" not in df_stats.columns and "Date" in df.columns:
        df_stats["date"] = df["Date"]
    df_stats["date"] = pd.to_datetime(df_stats["date"])
    
    try:
        stock_df = wrap(df_stats)
        # 触发计算
        stock_df[indicator]
    except Exception as e:
        return f"计算指标失败: {indicator}, 错误: {e}"
    
    stock_df["date"] = stock_df["date"].dt.strftime("%Y-%m-%d")
    
    # 过滤到指定日期范围
    start_str = start_dt.strftime("%Y-%m-%d")
    stock_df = stock_df[(stock_df["date"] >= start_str) & (stock_df["date"] <= curr_date)]
    
    # 构建结果
    ind_string = ""
    for _, row in stock_df.iterrows():
        date_str = row["date"]
        val = row.get(indicator)
        if pd.isna(val):
            ind_string += f"{date_str}: N/A\n"
        else:
            ind_string += f"{date_str}: {val}\n"
    
    result_str = (
        f"## {indicator} 指标 (数据源: mootdx K线 + stockstats)\n"
        f"## 日期范围: {start_str} - {curr_date}\n\n"
        f"{ind_string}"
    )
    
    return result_str


def get_fundamentals_a_stock(symbol: str, curr_date: Optional[str] = None) -> str:
    """获取 A 股基本面数据 (优先使用腾讯财经)
    
    Args:
        symbol: A股代码
        curr_date: 当前日期 (可选)
        
    Returns:
        格式化的基本面信息
    """
    code = _normalize_a_share_symbol(symbol)
    
    # 优先用腾讯财经获取估值
    try:
        quotes = tencent_quote([code])
        if code in quotes:
            q = quotes[code]
            result = (
                f"# 公司基本面: {q['name']}({code})\n"
                f"# 数据源: 腾讯财经\n"
                f"# 更新时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
                f"公司名称: {q['name']}\n"
                f"当前价格: {q['price']} 元\n"
                f"涨跌幅: {q['change_pct']}% (涨跌额: {q['change_amt']})\n"
                f"昨收: {q['last_close']} 今开: {q['open']}\n"
                f"最高: {q['high']} 最低: {q['low']}\n"
                f"成交额: {q['amount_wan']} 万元\n"
                f"换手率: {q['turnover_pct']}%\n"
                f"量比: {q['vol_ratio']}\n"
                f"振幅: {q['amplitude_pct']}%\n"
                f"涨停价: {q['limit_up']} 跌停价: {q['limit_down']}\n"
                f"\n--- 估值指标 ---\n"
                f"PE(TTM): {q['pe_ttm']}\n"
                f"PE(静): {q['pe_static']}\n"
                f"PB: {q['pb']}\n"
                f"总市值: {q['mcap_yi']} 亿元\n"
                f"流通市值: {q['float_mcap_yi']} 亿元\n"
            )
            return result
    except Exception as e:
        logger.warning(f"腾讯财经获取基本面失败: {e}")
    
    # 腾讯财经失败时回退到 akshare
    from .akshare_data import get_fundamentals
    return get_fundamentals(symbol, curr_date)
