"""A股全市场扫描脚本 - 自动筛选短线交易机会"""

import argparse
from tradingagents.dataflows.a_stock_scanner import (
    scan_short_term_candidates,
    generate_trading_recommendation,
    get_daily_limit_up_stocks,
)


def main():
    parser = argparse.ArgumentParser(description="A股全市场短线交易扫描")
    parser.add_argument(
        "--max-stocks", type=int, default=10,
        help="返回最多多少只股票 (默认: 10)"
    )
    parser.add_argument(
        "--min-volume", type=float, default=5000,
        help="最小成交额过滤(万元) (默认: 5000)"
    )
    parser.add_argument(
        "--strategies", type=str, default=None,
        help="策略列表,逗号分隔: limit_up,ma_gold_cross,macd_gold_cross,rsi_oversold,volume_surge"
    )
    parser.add_argument(
        "--show-limit-up", action="store_true",
        help="只显示涨停股票"
    )
    args = parser.parse_args()
    
    print("=" * 60)
    print("        A股全市场短线交易扫描器")
    print("=" * 60)
    
    if args.show_limit_up:
        print("\n获取今日涨停股票...")
        stocks = get_daily_limit_up_stocks()
        
        if not stocks:
            print("\n今日暂无涨停股票")
            return
        
        print(f"\n今日共 {len(stocks)} 只股票涨停")
        print("-" * 60)
        for i, stock in enumerate(stocks[:20], 1):
            print(f"{i:2d}. {stock['name']} ({stock['code']})")
            print(f"    价格: {stock['close']:.2f} 涨跌幅: {stock['change_pct']:.2f}%")
            print(f"    换手率: {stock['turnover_pct']:.2f}% 量比: {stock['volume_ratio']:.2f}")
            print(f"    涨停原因: {stock['reason']}")
            print()
    
    else:
        print(f"\n扫描参数:")
        print(f"  最大返回: {args.max_stocks} 只")
        print(f"  最小成交额: {args.min_volume} 万元")
        print(f"  策略: {args.strategies or '全部'}")
        print("\n正在扫描全市场A股...")
        print("(这可能需要几分钟，请耐心等待)")
        
        strategy_list = None
        if args.strategies:
            strategy_list = [s.strip() for s in args.strategies.split(",") if s.strip()]
        
        candidates = scan_short_term_candidates(
            max_stocks=args.max_stocks,
            min_volume=args.min_volume,
            strategies=strategy_list
        )
        
        report = generate_trading_recommendation(candidates)
        print("\n" + "=" * 60)
        print(report)


if __name__ == "__main__":
    main()
