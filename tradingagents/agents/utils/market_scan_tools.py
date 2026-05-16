"""市场扫描工具函数 - 供市场扫描Agent调用"""

from __future__ import annotations

from typing import Optional
from datetime import datetime
import pandas as pd
import akshare as ak

from langchain_core.tools import tool
from typing_extensions import Annotated

from tradingagents.dataflows.akshare_data import _ak_retry
from tradingagents.dataflows.a_stock_scanner import analyze_market_sentiment


@tool
def get_market_sentiment(
    date: Annotated[str, "分析日期，格式为 yyyy-mm-dd"] = None,
) -> str:
    """获取当日市场情绪分析，包括涨停数、跌停数、连板高度、炸板率、成交额等指标。

    Args:
        date: 分析日期，默认今日

    Returns:
        str: 格式化的市场情绪报告
    """
    sentiment = analyze_market_sentiment(date)

    report = f"""## 市场情绪报告 ({sentiment['date']})

情绪评分: {sentiment['market_score']} 分
情绪状态: {sentiment['market_status']}

涨停家数: {sentiment['limit_up_count']}
跌停家数: {sentiment['limit_down_count']}
最高连板: {sentiment['highest_board']} 板
炸板率: {sentiment['explosion_rate']:.1f}%

适合交易: {'是' if sentiment['can_trade'] else '否'}"""

    if sentiment.get("warnings"):
        report += "\n\n风险提示:\n"
        for w in sentiment["warnings"]:
            report += f"- {w}\n"

    return report


@tool
def get_main_themes(
    date: Annotated[str, "分析日期，格式为 yyyy-mm-dd"] = None,
    top_n: Annotated[int, "返回前几个主线题材"] = 3,
) -> str:
    """识别当前市场主线题材，通过涨停板板块分布识别。

    Args:
        date: 分析日期
        top_n: 返回前N个主线

    Returns:
        str: 格式化的主线题材报告
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")

    try:
        df_zt = _ak_retry(lambda: ak.stock_zt_pool_em(date=date.replace("-", "")))
    except Exception as e:
        return f"获取涨停数据失败: {e}"

    if df_zt is None or df_zt.empty:
        return "今日无涨停股票"

    theme_map = {}
    for _, row in df_zt.iterrows():
        theme = str(row.get("所属行业", "")).strip()
        if not theme:
            continue

        if theme not in theme_map:
            theme_map[theme] = {"limit_up": 0, "stocks": [], "highest_board": 0}

        theme_map[theme]["limit_up"] += 1
        board = int(row.get("连板数", 1))
        theme_map[theme]["stocks"].append({
            "code": str(row.get("代码", "")),
            "name": str(row.get("名称", "")),
            "board": board
        })
        theme_map[theme]["highest_board"] = max(theme_map[theme]["highest_board"], board)

    themes = sorted(theme_map.items(), key=lambda x: x[1]["limit_up"], reverse=True)[:top_n]

    report = f"## 市场主线题材 ({date})\n\n"
    for i, (name, info) in enumerate(themes, 1):
        score = info["limit_up"] * 10 + info["highest_board"] * 5
        report += f"{i}. **{name}** (涨停{info['limit_up']}只, 最高{info['highest_board']}板, 评分{score})\n"
        report += "   相关个股: "
        stocks = sorted(info["stocks"], key=lambda x: x["board"], reverse=True)[:5]
        report += ", ".join([f"{s['name']}({s['board']}板)" for s in stocks])
        report += "\n\n"

    return report


@tool
def get_theme_leaders(
    theme: Annotated[str, "主题名称，例如 '机器人', 'AI', '新能源'"],
    date: Annotated[str, "分析日期，格式为 yyyy-mm-dd"] = None,
) -> str:
    """识别某个主题的龙头股。

    Args:
        theme: 主题名称
        date: 分析日期

    Returns:
        str: 格式化的龙头股列表
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")

    try:
        df_zt = _ak_retry(lambda: ak.stock_zt_pool_em(date=date.replace("-", "")))
    except Exception as e:
        return f"获取涨停数据失败: {e}"

    if df_zt is None or df_zt.empty:
        return "无涨停数据"

    candidates = []
    for _, row in df_zt.iterrows():
        stock_theme = str(row.get("所属行业", "")).strip()
        if stock_theme != theme:
            continue

        board = int(row.get("连板数", 1))
        first_time = str(row.get("首次封板时间", ""))
        amount = float(row.get("成交额", 0))

        score = board * 20
        if first_time and "09" in first_time[:5]:
            score += 15
        if amount > 500000000:
            score += 10

        candidates.append({
            "code": str(row.get("代码", "")),
            "name": str(row.get("名称", "")),
            "board": board,
            "first_time": first_time,
            "amount": amount,
            "score": score
        })

    if not candidates:
        return f"主题 '{theme}' 无涨停股票"

    candidates.sort(key=lambda x: x["score"], reverse=True)

    report = f"## 主题 '{theme}' 龙头股\n\n"
    for i, c in enumerate(candidates[:10], 1):
        leader = "🏆 龙头" if i == 1 else ""
        report += f"{i}. **{c['name']}** ({c['code']}) - {c['board']}板, {leader}\n"
        report += f"   封板时间: {c['first_time']}, 成交额: {c['amount']/100000000:.1f}亿, 评分: {c['score']}\n"

    return report


@tool
def get_limit_up_stocks(
    date: Annotated[str, "分析日期，格式为 yyyy-mm-dd"] = None,
    min_board: Annotated[int, "最低连板数"] = 2,
) -> str:
    """获取当日涨停股票，可选择最低连板数过滤。

    Args:
        date: 分析日期
        min_board: 最低连板数，默认2板

    Returns:
        str: 格式化的涨停股票列表
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")

    try:
        df_zt = _ak_retry(lambda: ak.stock_zt_pool_em(date=date.replace("-", "")))
    except Exception as e:
        return f"获取涨停数据失败: {e}"

    if df_zt is None or df_zt.empty:
        return "今日无涨停股票"

    df_zt["连板数"] = pd.to_numeric(df_zt.get("连板数", 0), errors="coerce")
    df_filtered = df_zt[df_zt["连板数"] >= min_board]

    if df_filtered.empty:
        return f"无连板≥{min_board}板的股票"

    df_filtered = df_filtered.sort_values("连板数", ascending=False)

    report = f"## 连板≥{min_board}板核心股 ({date})\n\n"
    for _, row in df_filtered.iterrows():
        report += f"- **{row['名称']}** ({row['代码']}) - {int(row['连板数'])}板 - {row['所属行业']}\n"
        report += f"  封板: {row.get('首次封板时间', '')}, 成交: {float(row.get('成交额', 0))/100000000:.1f}亿\n"

    return report


@tool
def get_limit_down_stocks(
    date: Annotated[str, "分析日期，格式为 yyyy-mm-dd"] = None,
) -> str:
    """获取当日跌停股票，用于判断市场风险。

    Args:
        date: 分析日期

    Returns:
        str: 格式化的跌停股票列表
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")

    try:
        df_dt = _ak_retry(lambda: ak.stock_zt_pool_dtgc_em(date=date.replace("-", "")))
    except Exception as e:
        return f"获取跌停数据失败: {e}"

    if df_dt is None or df_dt.empty:
        return "今日无跌停股票"

    report = f"## 跌停股票 ({date})\n\n共 {len(df_dt)} 只\n\n"
    for _, row in df_dt.head(20).iterrows():
        report += f"- **{row['名称']}** ({row['代码']}) - {row['所属行业']}\n"

    if len(df_dt) > 20:
        report += f"\n... 还有 {len(df_dt) - 20} 只\n"

    return report
