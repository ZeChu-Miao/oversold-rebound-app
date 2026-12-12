from __future__ import annotations

import logging
import multiprocessing
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Dict, List, Tuple

from .screener import DailyBar, is_main_board, parse_symbol

logger = logging.getLogger(__name__)


def _safe_float(value: object, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _baostock_worker_fetch(
    args: Tuple[List[Tuple[str, str, str, str]], str, str]
) -> Dict[str, List[DailyBar]]:
    """Run in an isolated spawned process so each worker owns its own baostock TCP session."""
    import baostock as bs

    stock_chunk, start_date, end_date = args
    lg = bs.login()
    if lg.error_code != "0":
        raise RuntimeError(f"baostock worker login failed: {lg.error_code} {lg.error_msg}")

    bars_by_date: Dict[str, List[DailyBar]] = defaultdict(list)
    fields = "date,code,open,high,low,close,preclose,pctChg,tradestatus"
    try:
        for bs_code, exchange, code6, name in stock_chunk:
            rs = bs.query_history_k_data_plus(
                bs_code,
                fields,
                start_date=start_date,
                end_date=end_date,
                frequency="d",
                adjustflag="3",  # unadjusted prices for accurate historical limit-down math
            )
            if rs.error_code != "0":
                continue

            while rs.next():
                row = rs.get_row_data()
                if len(row) < 9:
                    continue
                trade_date = row[0]
                is_trading = row[8] != "0"
                pct_val = _safe_float(row[7], default=0.0) if row[7] != "" else None
                bars_by_date[trade_date].append(
                    DailyBar(
                        trade_date=trade_date,
                        code=code6,
                        exchange=exchange,
                        name=name,
                        open=_safe_float(row[2]),
                        high=_safe_float(row[3]),
                        low=_safe_float(row[4]),
                        close=_safe_float(row[5]),
                        pre_close=_safe_float(row[6]),
                        pct_chg=pct_val,
                        is_trading=is_trading,
                    )
                )
    finally:
        bs.logout()

    return dict(bars_by_date)


class BaostockProvider:
    """Free A-share authoritative daily bar provider with multi-process fetching."""

    def __init__(self, workers: int = 8) -> None:
        import baostock as bs

        self._bs = bs
        self._workers = max(1, workers)
        lg = self._bs.login()
        if lg.error_code != "0":
            raise RuntimeError(f"baostock login failed: {lg.error_code} {lg.error_msg}")

    def close(self) -> None:
        self._bs.logout()

    def __enter__(self) -> "BaostockProvider":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def get_trading_dates(self, start_date: str, end_date: str) -> List[str]:
        rs = self._bs.query_trade_dates(start_date=start_date, end_date=end_date)
        if rs.error_code != "0":
            raise RuntimeError(f"query_trade_dates failed: {rs.error_msg}")

        dates: List[str] = []
        while rs.next():
            row = rs.get_row_data()
            if len(row) >= 2 and row[1] == "1":
                dates.append(row[0])
        return sorted(dates)

    def _get_main_board_stocks(self, reference_date: str) -> List[Tuple[str, str, str, str]]:
        rs = self._bs.query_all_stock(day=reference_date)
        if rs.error_code != "0":
            raise RuntimeError(f"query_all_stock({reference_date}) failed: {rs.error_msg}")

        stocks: List[Tuple[str, str, str, str]] = []
        while rs.next():
            row = rs.get_row_data()
            if len(row) < 3:
                continue
            bs_code, _status, name = row[0], row[1], row[2]
            try:
                exchange, code6 = parse_symbol(bs_code)
            except ValueError:
                continue
            if is_main_board(code6, exchange):
                stocks.append((bs_code, exchange, code6, name.strip()))
        return stocks

    def fetch_daily_bars(
        self,
        start_date: str,
        end_date: str,
        reference_date: str,
    ) -> Dict[str, List[DailyBar]]:
        stocks = self._get_main_board_stocks(reference_date)
        worker_count = min(self._workers, max(1, len(stocks) // 50))
        logger.info(
            "Baostock: fetching unadjusted daily bars for %d Main Board stocks (%s ~ %s) with %d workers",
            len(stocks),
            start_date,
            end_date,
            worker_count,
        )

        if worker_count <= 1:
            return _baostock_worker_fetch((stocks, start_date, end_date))

        chunk_size = (len(stocks) + worker_count - 1) // worker_count
        chunks = [stocks[i : i + chunk_size] for i in range(0, len(stocks), chunk_size)]

        merged: Dict[str, List[DailyBar]] = defaultdict(list)
        completed_stocks = 0
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=worker_count, mp_context=ctx) as pool:
            futures = {
                pool.submit(_baostock_worker_fetch, (chunk, start_date, end_date)): len(chunk)
                for chunk in chunks
            }
            for future in as_completed(futures):
                chunk_result = future.result()
                for trade_date, day_bars in chunk_result.items():
                    merged[trade_date].extend(day_bars)
                completed_stocks += futures[future]
                logger.info("Baostock progress: %d / %d stocks", completed_stocks, len(stocks))

        return dict(merged)
