from __future__ import annotations

import argparse
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List

from .screener import DailyBar, calc_main_board_limit_down_price, screen_date_range
from .storage import screened_to_dicts, write_published_dataset

DEMO_MAIN_BOARD_UNIVERSE = [
    ("600519", "SH", "贵州茅台", 1480.0),
    ("601318", "SH", "中国平安", 52.4),
    ("600036", "SH", "招商银行", 38.2),
    ("600276", "SH", "恒瑞医药", 46.8),
    ("601012", "SH", "隆基绿能", 17.6),
    ("600887", "SH", "伊利股份", 28.9),
    ("603259", "SH", "药明康德", 54.1),
    ("605117", "SH", "德业股份", 86.5),
    ("600900", "SH", "长江电力", 29.3),
    ("601888", "SH", "中国中免", 68.4),
    ("000858", "SZ", "五粮液", 136.0),
    ("000333", "SZ", "美的集团", 71.2),
    ("000001", "SZ", "平安银行", 11.4),
    ("002594", "SZ", "比亚迪", 278.5),
    ("002415", "SZ", "海康威视", 31.8),
    ("002475", "SZ", "立讯精密", 41.5),
    ("002371", "SZ", "北方华创", 392.0),
    ("000002", "SZ", "万科A", 7.85),
    ("001979", "SZ", "招商蛇口", 10.6),
    ("003816", "SZ", "中国广核", 4.12),
    ("600030", "SH", "中信证券", 26.8),
    ("601138", "SH", "工业富联", 23.4),
    ("002230", "SZ", "科大讯飞", 48.6),
    ("600585", "SH", "海螺水泥", 24.5),
]


def generate_demo_dataset(output_dir: Path, end_date: date, trading_days_count: int = 242) -> None:
    """
    Generate a deterministic offline sample dataset covering ~1 year of weekday trading dates
    using the exact production screener logic (including streaks and one-line limit downs).
    """
    rng = random.Random(20261212)

    dates: List[str] = []
    cursor = end_date
    while len(dates) < trading_days_count:
        if cursor.weekday() < 5:
            dates.append(cursor.isoformat())
        cursor -= timedelta(days=1)
    dates.reverse()

    prices = {code: base_price for code, _, _, base_price in DEMO_MAIN_BOARD_UNIVERSE}
    bars_by_date: Dict[str, List[DailyBar]] = {}

    for day_idx, trade_date in enumerate(dates):
        day_bars: List[DailyBar] = []
        for stock_idx, (code, exchange, name, _) in enumerate(DEMO_MAIN_BOARD_UNIVERSE):
            pre_close = round(prices[code], 2)
            # Create deterministic multi-day drop streaks and one-line limit downs on recent days
            force_streak = (
                day_idx >= len(dates) - 3 and stock_idx in (4, 17)
            ) or (day_idx >= len(dates) - 2 and stock_idx in (0, 6, 15))
            force_one_line = day_idx == len(dates) - 1 and stock_idx in (17, 18)

            if force_one_line:
                limit_down = float(calc_main_board_limit_down_price(pre_close))
                open_p = high_p = low_p = close_p = limit_down
            elif force_streak or rng.random() < 0.085:
                if rng.random() < 0.16:
                    limit_down = float(calc_main_board_limit_down_price(pre_close))
                    open_p = high_p = low_p = close_p = limit_down
                else:
                    drop_ratio = rng.uniform(0.071, 0.098)
                    close_p = round(pre_close * (1.0 - drop_ratio), 2)
                    open_p = round(pre_close * rng.uniform(0.95, 1.01), 2)
                    high_p = max(open_p, round(pre_close * rng.uniform(0.99, 1.02), 2))
                    low_p = min(close_p, round(close_p * 0.995, 2))
            else:
                move = rng.uniform(-0.04, 0.045)
                close_p = max(1.5, round(pre_close * (1.0 + move), 2))
                open_p = round(pre_close * rng.uniform(0.985, 1.015), 2)
                high_p = max(open_p, close_p)
                low_p = min(open_p, close_p)

            day_bars.append(
                DailyBar(
                    trade_date=trade_date,
                    code=code,
                    exchange=exchange,
                    name=name,
                    open=open_p,
                    high=high_p,
                    low=low_p,
                    close=close_p,
                    pre_close=pre_close,
                )
            )
            # Keep prices anchored in a realistic range over the 1-year simulation
            prices[code] = max(2.5, close_p if abs(close_p - pre_close) < pre_close * 0.5 else pre_close)

        bars_by_date[trade_date] = day_bars

    screened, _ = screen_date_range(dates, bars_by_date)
    write_published_dataset(output_dir, screened_to_dicts(screened))


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate bundled 1-year demo dataset.")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--end-date", default="2026-12-11")
    args = parser.parse_args()
    generate_demo_dataset(args.output_dir, date.fromisoformat(args.end_date))


if __name__ == "__main__":
    main()
