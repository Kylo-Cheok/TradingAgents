from unittest.mock import MagicMock

import pandas as pd
import pytest


def _text_from_prompt(prompt) -> str:
    return "\n".join(getattr(message, "content", str(message)) for message in prompt)


@pytest.mark.unit
def test_fetch_a_share_sentiment_formats_china_retail_sources(monkeypatch):
    from tradingagents.dataflows import a_share_sentiment

    monkeypatch.setattr(a_share_sentiment, "_ak_retry", lambda fn: fn())
    monkeypatch.setattr(
        a_share_sentiment.ak,
        "stock_hot_rank_detail_em",
        lambda symbol: pd.DataFrame(
            [{"日期": "2026-01-15", "排名": 12, "股票名称": "平安银行", "粉丝数": 12345}]
        ),
    )
    monkeypatch.setattr(
        a_share_sentiment.ak,
        "stock_hot_rank_detail_realtime_em",
        lambda symbol: pd.DataFrame([{"时间": "09:30", "排名": 11, "较昨日变化": 1}]),
    )
    monkeypatch.setattr(
        a_share_sentiment.ak,
        "stock_hot_keyword_em",
        lambda symbol: pd.DataFrame([{"关键词": "银行", "热度": 98}]),
    )
    monkeypatch.setattr(
        a_share_sentiment.ak,
        "stock_hot_rank_relate_em",
        lambda symbol: pd.DataFrame([{"代码": "600000", "名称": "浦发银行", "相关度": 0.8}]),
    )
    monkeypatch.setattr(
        a_share_sentiment.ak,
        "stock_hot_tweet_xq",
        lambda symbol: pd.DataFrame([{"股票代码": "SZ000001", "股票名称": "平安银行", "热度": 999}]),
    )
    monkeypatch.setattr(
        a_share_sentiment.ak,
        "stock_hot_follow_xq",
        lambda symbol: pd.DataFrame([{"股票代码": "SZ000001", "股票名称": "平安银行", "关注": 888}]),
    )
    monkeypatch.setattr(
        a_share_sentiment.ak,
        "stock_hot_deal_xq",
        lambda symbol: pd.DataFrame([{"股票代码": "SZ000001", "股票名称": "平安银行", "交易分享": 777}]),
    )
    monkeypatch.setattr(
        a_share_sentiment.ak,
        "stock_hot_search_baidu",
        lambda **kwargs: pd.DataFrame([{"股票代码": "000001", "股票名称": "平安银行", "排名": 3}]),
    )
    monkeypatch.setattr(
        a_share_sentiment,
        "analyze_market_sentiment",
        lambda date: {
            "date": date,
            "market_score": 72,
            "market_status": "较强",
            "limit_up_count": 88,
            "limit_down_count": 4,
            "highest_board": 5,
            "explosion_rate": 21.5,
            "can_trade": True,
            "warnings": [],
        },
    )

    out = a_share_sentiment.fetch_a_share_sentiment(
        "000001.SZ", "2026-01-08", "2026-01-15"
    )

    assert "A-share sentiment inputs for 000001.SZ" in out
    assert "Eastmoney retail heat" in out
    assert "Xueqiu community rankings" in out
    assert "Baidu stock search heat" in out
    assert "A-share market breadth" in out
    assert "平安银行" in out
    assert "银行" in out
    assert "市场情绪评分: 72" in out


@pytest.mark.unit
def test_fetch_a_share_sentiment_degrades_when_sources_fail(monkeypatch):
    from tradingagents.dataflows import a_share_sentiment

    def fail(*args, **kwargs):
        raise RuntimeError("remote disconnected")

    monkeypatch.setattr(a_share_sentiment, "_ak_retry", lambda fn: fn())
    for name in (
        "stock_hot_rank_detail_em",
        "stock_hot_rank_detail_realtime_em",
        "stock_hot_keyword_em",
        "stock_hot_rank_relate_em",
        "stock_hot_tweet_xq",
        "stock_hot_follow_xq",
        "stock_hot_deal_xq",
        "stock_hot_search_baidu",
    ):
        monkeypatch.setattr(a_share_sentiment.ak, name, fail)
    monkeypatch.setattr(a_share_sentiment, "analyze_market_sentiment", lambda date: fail())

    out = a_share_sentiment.fetch_a_share_sentiment(
        "600519.SH", "2026-01-08", "2026-01-15"
    )

    assert "<eastmoney heat detail unavailable: RuntimeError: remote disconnected>" in out
    assert "<xueqiu discussion ranking unavailable: RuntimeError: remote disconnected>" in out
    assert "<a-share market breadth unavailable: RuntimeError: remote disconnected>" in out


@pytest.mark.unit
def test_fetch_a_share_sentiment_marks_target_absent_from_baidu_hot_search(monkeypatch):
    from tradingagents.dataflows import a_share_sentiment

    monkeypatch.setattr(a_share_sentiment, "_ak_retry", lambda fn: fn())
    for name in (
        "stock_hot_rank_detail_em",
        "stock_hot_rank_detail_realtime_em",
        "stock_hot_keyword_em",
        "stock_hot_rank_relate_em",
        "stock_hot_tweet_xq",
        "stock_hot_follow_xq",
        "stock_hot_deal_xq",
    ):
        monkeypatch.setattr(a_share_sentiment.ak, name, lambda *args, **kwargs: pd.DataFrame())
    monkeypatch.setattr(
        a_share_sentiment.ak,
        "stock_hot_search_baidu",
        lambda **kwargs: pd.DataFrame(
            [
                {"名称/代码": "长鑫科技", "涨跌幅": "+6.19%", "综合热度": 1136000},
                {"名称/代码": "京东方Ａ", "涨跌幅": "+0.34%", "综合热度": 1102000},
            ]
        ),
    )
    monkeypatch.setattr(
        a_share_sentiment,
        "analyze_market_sentiment",
        lambda date: {
            "date": date,
            "market_score": 50,
            "market_status": "一般",
            "limit_up_count": 0,
            "limit_down_count": 0,
            "highest_board": 0,
            "explosion_rate": 0,
            "can_trade": True,
            "warnings": [],
        },
    )

    out = a_share_sentiment.fetch_a_share_sentiment(
        "688169.SH", "2026-08-05", "2026-08-12"
    )

    assert "Target 688169.SH / SH688169 was not found in Baidu stock search heat" in out
    assert "showing current top rows for market-attention context" in out
    assert "长鑫科技" in out


@pytest.mark.unit
def test_sentiment_analyst_routes_a_share_to_china_sentiment_sources(monkeypatch):
    import tradingagents.agents.analysts.sentiment_analyst as sentiment
    from tradingagents.agents.schemas import SentimentBand, SentimentReport

    captured = {}
    structured = MagicMock()
    report = SentimentReport(
        overall_band=SentimentBand.MIXED,
        overall_score=5.5,
        confidence="medium",
        narrative="A-share sentiment is mixed.",
    )

    def capture_prompt(prompt):
        captured["prompt"] = prompt
        return report

    structured.invoke.side_effect = capture_prompt
    llm = MagicMock()
    llm.with_structured_output.return_value = structured

    monkeypatch.setattr(sentiment.get_news, "func", lambda *args, **kwargs: "A-share news", raising=False)
    monkeypatch.setattr(sentiment, "fetch_a_share_sentiment", lambda *args, **kwargs: "A_SHARE_SENTIMENT_BLOCK", raising=False)
    monkeypatch.setattr(
        sentiment,
        "fetch_stocktwits_messages",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("StockTwits should not be called")),
    )
    monkeypatch.setattr(
        sentiment,
        "fetch_reddit_posts",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Reddit should not be called")),
    )

    result = sentiment.create_sentiment_analyst(llm)(
        {
            "company_of_interest": "000001.SZ",
            "trade_date": "2026-01-15",
            "asset_type": "stock",
            "messages": [],
        }
    )

    prompt_text = _text_from_prompt(captured["prompt"])
    assert "A_SHARE_SENTIMENT_BLOCK" in prompt_text
    assert "A-share community and market sentiment" in prompt_text
    assert "StockTwits messages" not in prompt_text
    assert "Reddit posts" not in prompt_text
    assert "A-share sentiment is mixed." in result["sentiment_report"]
