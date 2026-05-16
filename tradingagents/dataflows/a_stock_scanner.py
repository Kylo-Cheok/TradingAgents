"""A股全市场扫描模块 - 按照专业短线交易体系重构"""

import time
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
import pandas as pd
import akshare as ak

from .akshare_data import _normalize_a_share_symbol, _is_a_share_ticker, _ak_retry
from .a_stock_data import get_mootdx_klines, tencent_quote, get_prefix

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 一、市场情绪分析模块
# ---------------------------------------------------------------------------

def analyze_market_sentiment(date: Optional[str] = None) -> Dict[str, Any]:
    """分析当日市场情绪 - 这是短线交易最重要的第一步
    
    分析指标：
    1. 涨停家数 - 赚钱效应
    2. 跌停家数 - 亏钱效应
    3. 连板高度 - 风险偏好
    4. 炸板率 - 资金承接力
    5. 两市成交额 - 市场活跃度
    
    Returns:
        Dict: 市场情绪评分和分析结果
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")
    
    date_num = date.replace("-", "")
    sentiment = {
        "date": date,
        "limit_up_count": 0,
        "limit_down_count": 0,
        "highest_board": 0,
        "explosion_rate": 0,
        "total_volume": 0,
        "market_score": 0,
        "market_status": "unknown",
        "can_trade": True,
        "warnings": []
    }
    
    try:
        df_limit_up = _ak_retry(lambda: ak.stock_zt_pool_em(date=date_num))
        if df_limit_up is not None and not df_limit_up.empty:
            sentiment["limit_up_count"] = len(df_limit_up)
            
            df_limit_up["连板数"] = pd.to_numeric(df_limit_up.get("连板数", 0), errors="coerce")
            sentiment["highest_board"] = int(df_limit_up["连板数"].max())
            
            sentiment["limit_up_stocks"] = df_limit_up.to_dict("records")
    except Exception as e:
        logger.warning(f"获取涨停数据失败: {e}")
    
    try:
        df_limit_down = _ak_retry(lambda: ak.stock_zt_pool_dtgc_em(date=date_num))
        if df_limit_down is not None and not df_limit_down.empty:
            sentiment["limit_down_count"] = len(df_limit_down)
    except Exception as e:
        logger.warning(f"获取跌停数据失败: {e}")
    
    try:
        df_explosion = _ak_retry(lambda: ak.stock_zt_pool_zbgc_em(date=date_num))
        if df_explosion is not None and not df_explosion.empty:
            explosion_count = len(df_explosion)
            total_attempt = sentiment["limit_up_count"] + explosion_count
            if total_attempt > 0:
                sentiment["explosion_rate"] = explosion_count / total_attempt * 100
    except Exception as e:
        logger.warning(f"获取炸板数据失败: {e}")
    
    try:
        df_market = _ak_retry(lambda: ak.stock_zh_a_daily(start_date=date_num, end_date=date_num))
        if df_market is not None and not df_market.empty:
            sentiment["total_volume"] = 0
    except Exception as e:
        logger.warning(f"获取成交额数据失败: {e}")
    
    sentiment["market_score"], sentiment["market_status"] = _score_market_sentiment(sentiment)
    sentiment["can_trade"], sentiment["warnings"] = _check_trade_conditions(sentiment)
    
    return sentiment


def _score_market_sentiment(sentiment: Dict[str, Any]) -> tuple:
    """给市场情绪打分 (0-100)"""
    score = 50
    
    limit_up = sentiment.get("limit_up_count", 0)
    if limit_up > 100:
        score += 20
    elif limit_up > 60:
        score += 10
    elif limit_up < 30:
        score -= 20
    elif limit_up < 60:
        score -= 10
    
    limit_down = sentiment.get("limit_down_count", 0)
    if limit_down > 20:
        score -= 30
    elif limit_down > 10:
        score -= 15
    elif limit_down > 5:
        score -= 5
    
    highest_board = sentiment.get("highest_board", 0)
    if highest_board >= 8:
        score += 15
    elif highest_board >= 5:
        score += 10
    elif highest_board >= 3:
        score += 5
    elif highest_board <= 2:
        score -= 15
    
    explosion_rate = sentiment.get("explosion_rate", 0)
    if explosion_rate < 20:
        score += 10
    elif explosion_rate < 30:
        score += 5
    elif explosion_rate > 50:
        score -= 20
    elif explosion_rate > 40:
        score -= 10
    
    total_volume = sentiment.get("total_volume", 0)
    if total_volume > 1500000000000:
        score += 10
    elif total_volume > 1000000000000:
        score += 5
    elif total_volume < 800000000000:
        score -= 10
    
    score = max(0, min(100, score))
    
    if score >= 80:
        status = "高潮"
    elif score >= 60:
        status = "较强"
    elif score >= 40:
        status = "一般"
    elif score >= 20:
        status = "较弱"
    else:
        status = "极弱"
    
    return score, status


def _check_trade_conditions(sentiment: Dict[str, Any]) -> tuple:
    """检查是否适合交易"""
    can_trade = True
    warnings = []
    
    if sentiment.get("limit_down_count", 0) > 20:
        can_trade = False
        warnings.append(f"跌停家数过多({sentiment['limit_down_count']}只)，退潮风险高")
    
    if sentiment.get("highest_board", 0) <= 2:
        warnings.append("连板高度极低，市场情绪极弱")
    
    if sentiment.get("explosion_rate", 0) > 50:
        warnings.append(f"炸板率过高({sentiment['explosion_rate']:.1f}%)，接力环境恶化")
    
    if sentiment.get("market_score", 50) < 20:
        can_trade = False
        warnings.append("市场情绪极弱，建议空仓或极轻仓")
    
    return can_trade, warnings


# ---------------------------------------------------------------------------
# 二、主线题材识别模块
# ---------------------------------------------------------------------------

def identify_main_themes(date: Optional[str] = None, top_n: int = 3) -> List[Dict[str, Any]]:
    """识别当前市场主线题材
    
    通过涨停板板块分布来识别主线：
    1. 涨停家数最多的板块
    2. 连板股集中的板块
    3. 持续多日活跃的板块
    
    Args:
        date: 日期
        top_n: 返回前几个主线
    
    Returns:
        List[Dict]: 主线题材列表
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")
    
    try:
        df_limit_up = _ak_retry(lambda: ak.stock_zt_pool_em(date=date.replace("-", "")))
    except Exception as e:
        logger.warning(f"获取涨停数据失败: {e}")
        return []
    
    if df_limit_up is None or df_limit_up.empty:
        return []
    
    theme_map = {}
    
    for _, row in df_limit_up.iterrows():
        theme = str(row.get("所属行业", "")).strip()
        if not theme:
            continue
        
        if theme not in theme_map:
            theme_map[theme] = {
                "theme": theme,
                "limit_up_count": 0,
                "stocks": [],
                "total_board": 0,
                "highest_board": 0
            }
        
        theme_map[theme]["limit_up_count"] += 1
        theme_map[theme]["stocks"].append({
            "code": str(row.get("代码", "")),
            "name": str(row.get("名称", "")),
            "board": int(row.get("连板数", 1)),
            "change_pct": float(row.get("涨跌幅", 0))
        })
        
        board = int(row.get("连板数", 1))
        theme_map[theme]["total_board"] += board
        theme_map[theme]["highest_board"] = max(theme_map[theme]["highest_board"], board)
    
    themes = list(theme_map.values())
    themes.sort(key=lambda x: x["limit_up_count"], reverse=True)
    
    result = []
    for theme in themes[:top_n]:
        theme["score"] = theme["limit_up_count"] * 10 + theme["highest_board"] * 5
        result.append(theme)
    
    return result


# ---------------------------------------------------------------------------
# 三、龙头股识别模块
# ---------------------------------------------------------------------------

def identify_leaders(theme: str, date: Optional[str] = None) -> List[Dict[str, Any]]:
    """识别某个主题的龙头股
    
    龙头特征：
    1. 最先涨停 - 板块启动时第一个封板
    2. 连板高度最高 - 市场认可度最高
    3. 成交量巨大 - 资金共识形成
    4. 市场辨识度高
    
    Args:
        theme: 主题名称
        date: 日期
    
    Returns:
        List[Dict]: 龙头股列表
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")
    
    try:
        df_limit_up = _ak_retry(lambda: ak.stock_zt_pool_em(date=date.replace("-", "")))
    except Exception as e:
        logger.warning(f"获取涨停数据失败: {e}")
        return []
    
    if df_limit_up is None or df_limit_up.empty:
        return []
    
    candidates = []
    
    for _, row in df_limit_up.iterrows():
        stock_theme = str(row.get("所属行业", "")).strip()
        if stock_theme != theme:
            continue
        
        code = str(row.get("代码", ""))
        name = str(row.get("名称", ""))
        board = int(row.get("连板数", 1))
        first_time = str(row.get("首次封板时间", ""))
        amount = float(row.get("成交额", 0))
        
        score = 0
        score += board * 20
        
        if first_time and "09" in first_time[:5]:
            score += 15
        
        if amount > 500000000:
            score += 10
        
        candidates.append({
            "code": code,
            "name": name,
            "theme": theme,
            "board": board,
            "first_time": first_time,
            "amount": amount,
            "score": score,
            "is_leader": False
        })
    
    if candidates:
        candidates.sort(key=lambda x: x["score"], reverse=True)
        candidates[0]["is_leader"] = True
    
    return candidates


# ---------------------------------------------------------------------------
# 四、候选股票池构建模块
# ---------------------------------------------------------------------------

def build_candidate_pool(
    date: Optional[str] = None,
    max_candidates: int = 20,
    min_score: int = 50
) -> List[Dict[str, Any]]:
    """构建候选股票池 - 按照专业短线交易体系
    
    候选池来源：
    1. 主线前排股
    2. 涨停核心股
    3. 连板核心股
    4. 高辨识度股
    
    Args:
        date: 日期
        max_candidates: 最大候选数量
        min_score: 最低评分
    
    Returns:
        List[Dict]: 候选股票列表
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")
    
    logger.info(f"开始构建 {date} 候选股票池...")
    
    sentiment = analyze_market_sentiment(date)
    logger.info(f"市场情绪评分: {sentiment['market_score']}, 状态: {sentiment['market_status']}")
    
    if not sentiment["can_trade"]:
        logger.warning(f"市场不适合交易: {', '.join(sentiment['warnings'])}")
        return []
    
    themes = identify_main_themes(date, top_n=3)
    logger.info(f"识别到 {len(themes)} 个主线题材")
    
    candidates = {}
    
    for theme in themes:
        theme_name = theme["theme"]
        logger.info(f"分析主题: {theme_name} (涨停: {theme['limit_up_count']}只)")
        
        leaders = identify_leaders(theme_name, date)
        
        for stock in leaders:
            code = stock["code"]
            if code not in candidates:
                candidates[code] = {
                    "code": code,
                    "name": stock["name"],
                    "theme": theme_name,
                    "reason": f"主线龙头 ({theme_name})",
                    "score": stock["score"],
                    "is_leader": stock.get("is_leader", False),
                    "board": stock["board"],
                    "first_time": stock.get("first_time", ""),
                    "amount": stock.get("amount", 0),
                    "sentiment_score": sentiment["market_score"]
                }
    
    try:
        df_limit_up = _ak_retry(lambda: ak.stock_zt_pool_em(date=date.replace("-", "")))
        if df_limit_up is not None and not df_limit_up.empty:
            for _, row in df_limit_up.iterrows():
                code = str(row.get("代码", ""))
                if code not in candidates:
                    board = int(row.get("连板数", 1))
                    if board >= 2:
                        candidates[code] = {
                            "code": code,
                            "name": str(row.get("名称", "")),
                            "theme": str(row.get("所属行业", "")),
                            "reason": f"涨停核心股 ({board}板)",
                            "score": board * 15,
                            "is_leader": False,
                            "board": board,
                            "first_time": str(row.get("首次封板时间", "")),
                            "amount": float(row.get("成交额", 0)),
                            "sentiment_score": sentiment["market_score"]
                        }
    except Exception as e:
        logger.warning(f"获取涨停数据失败: {e}")
    
    filtered = [c for c in candidates.values() if c["score"] >= min_score]
    filtered.sort(key=lambda x: x["score"], reverse=True)
    
    result = filtered[:max_candidates]
    
    logger.info(f"构建候选池完成，共 {len(result)} 只股票")
    
    return result


# ---------------------------------------------------------------------------
# 五、导出接口
# ---------------------------------------------------------------------------

def get_daily_limit_up_stocks(date: Optional[str] = None) -> List[Dict[str, Any]]:
    """获取当日涨停股票列表（含详细信息）

    Args:
        date: 日期，默认今日

    Returns:
        List[Dict]: 涨停股票列表
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")

    try:
        df = _ak_retry(lambda: ak.stock_zt_pool_em(date=date.replace("-", "")))
    except Exception as e:
        logger.warning(f"获取涨停数据失败: {e}")
        return []

    if df is None or df.empty:
        return []

    results = []
    for _, row in df.iterrows():
        results.append({
            "code": str(row.get("代码", "")),
            "name": str(row.get("名称", "")),
            "close": float(row.get("最新价", 0) or 0),
            "change_pct": float(row.get("涨跌幅", 0) or 0),
            "turnover_pct": float(row.get("换手率", 0) or 0),
            "volume_ratio": float(row.get("量比", 0) or 0),
            "reason": str(row.get("涨停原因", "") or row.get("所属行业", "")),
        })

    return results


def scan_short_term_candidates(
    max_stocks: int = 20,
    min_volume: float = 1000,
    strategies: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """按短线策略扫描候选股票

    策略包括: limit_up, ma_gold_cross, macd_gold_cross, rsi_oversold, volume_surge

    Args:
        max_stocks: 最多返回多少只
        min_volume: 最小成交额过滤(万元)
        strategies: 策略列表，None表示全部

    Returns:
        List[Dict]: 候选股票列表
    """
    if strategies is None:
        strategies = ["limit_up"]

    all_candidates: Dict[str, Dict[str, Any]] = {}

    for strategy in strategies:
        if strategy == "limit_up":
            candidates = build_candidate_pool(max_candidates=max_stocks * 2)
            for c in candidates:
                code = c["code"]
                if code not in all_candidates:
                    all_candidates[code] = {
                        "code": code,
                        "name": c["name"],
                        "theme": c.get("theme", ""),
                        "reason": c.get("reason", ""),
                        "score": c.get("score", 0),
                        "is_leader": c.get("is_leader", False),
                        "board": c.get("board", 0),
                        "close": 0,
                        "change_pct": 0,
                        "turnover_pct": 0,
                        "volume_ratio": 0,
                    }

    candidates_list = list(all_candidates.values())
    candidates_list.sort(key=lambda x: x["score"], reverse=True)
    return candidates_list[:max_stocks]


def generate_trading_recommendation(candidates: List[Dict[str, Any]]) -> str:
    """生成短线交易推荐报告

    Args:
        candidates: 候选股票列表

    Returns:
        str: 格式化的推荐报告
    """
    if not candidates:
        return "今日暂无符合条件的短线交易标的。"

    report = "# A股短线交易推荐报告\n\n"
    report += f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
    report += f"**候选数量**: {len(candidates)} 只\n\n"
    report += "---\n\n"

    report += "| 序号 | 代码 | 名称 | 主题 | 原因 | 评分 | 连板 |\n"
    report += "|------|------|------|------|------|------|------|\n"

    for i, c in enumerate(candidates, 1):
        leader_mark = "🏆" if c.get("is_leader") else ""
        report += (
            f"| {i} | {c['code']} | {leader_mark}{c['name']} | "
            f"{c.get('theme', '')} | {c.get('reason', '')} | "
            f"{c.get('score', 0)} | {c.get('board', 0)}板 |\n"
        )

    report += "\n---\n\n"
    report += "## 策略说明\n\n"
    report += "- **涨停板筛选**: 基于市场情绪评分、主线题材识别、龙头股特征综合评分\n"
    report += "- 评分综合考虑: 连板高度、封板时间、成交额、市场情绪\n\n"
    report += "⚠️ **免责声明**: 以上分析仅供参考，不构成投资建议。\n"

    return report


def get_candidate_stocks_for_analysis(
    date: Optional[str] = None,
    max_candidates: int = 10,
) -> List[Dict[str, Any]]:
    """获取用于Agent分析的候选股票列表

    这是给上层调用的主入口函数

    Args:
        date: 分析日期
        max_candidates: 最大候选数量

    Returns:
        List[Dict]: 候选股票列表
    """
    return build_candidate_pool(
        date=date,
        max_candidates=max_candidates,
        min_score=30
    )
