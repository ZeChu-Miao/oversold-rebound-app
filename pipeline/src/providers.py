from __future__ import annotations

import logging
import os
import time
from abc import ABC, abstractmethod
from collections import defaultdict
from typing import Dict, List, Sequence, Tuple

from .screener import DailyBar, is_main_board, parse_symbol

logger = logging.getLogger(__name__)


class MarketDataProvider(ABC):
    @abstractmethod
    def get_trading_dates(self, start_date: str, end_date: str) -> List[str]:
        """Return sorted YYYY-MM-DD A-share trading dates in [start_date, end_date]."""

    @abstractmethod
    def fetch_daily_bars(
        self,
        start_date: str,
        end_date: str,
        reference_date: str,
    ) -> Dict[str, List[DailyBar]]:
        """Fetch unadjusted daily OHLC bars for Main Board stocks grouped by trade_date."""


def _safe_float(value: object, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class BaostockProvider(MarketDataProvider):
    """Free A-share daily bar provider using baostock (no API token required)."""

    def __init__(self) -> None:
        import baostock as bs

        self._bs = bs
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
        """Return list of (bs_code, exchange, code6, name) for Main Board stocks."""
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
        logger.info(
            "Baostock: fetching unadjusted daily bars for %d Main Board stocks (%s ~ %s)",
            len(stocks),
            start_date,
            end_date,
        )

        bars_by_date: Dict[str, List[DailyBar]] = defaultdict(list)
        fields = "date,code,open,high,low,close,preclose,pctChg,tradestatus"

        for idx, (bs_code, exchange, code6, name) in enumerate(stocks, start=1):
            rs = self._bs.query_history_k_data_plus(
                bs_code,
                fields,
                start_date=start_date,
                end_date=end_date,
                frequency="d",
                adjustflag="3",  # unadjusted prices for accurate historical limit-down math
            )
            if rs.error_code != "0":
                logger.warning("Skip %s due to error: %s", bs_code, rs.error_msg)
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

            if idx % 400 == 0 or idx == len(stocks):
                logger.info("Baostock progress: %d / %d stocks", idx, len(stocks))

        return dict(bars_by_date)


class TushareProvider(MarketDataProvider):
    """Optional high-speed provider when TUSHARE_TOKEN is configured."""

    def __init__(self, token: str) -> None:
        import tushare as ts

        self._pro = ts.pro_api(token)

    def __enter__(self) -> "TushareProvider":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    @staticmethod
    def _to_compact(iso_date: str) -> str:
        return iso_date.replace("-", "")

    @staticmethod
    def _to_iso(compact: str) -> str:
        return f"{compact[:4]}-{compact[4:6]}-{compact[6:8]}"

    def get_trading_dates(self, start_date: str, end_date: str) -> List[str]:
        df = self._pro.trade_cal(
            exchange="SSE",
            start_date=self._to_compact(start_date),
            end_date=self._to_compact(end_date),
            is_open="1",
        )
        dates = [self._to_iso(str(d)) for d in df["cal_date"].tolist()]
        return sorted(dates)

    def _get_name_map(self) -> Dict[str, str]:
        df = self._pro.stock_basic(exchange="", list_status="L", fields="ts_code,name")
        mapping: Dict[str, str] = {}
        for _, row in df.iterrows():
            mapping[str(row["ts_code"]).upper()] = str(row["name"]).strip()
        return mapping

    def fetch_daily_bars(
        self,
        start_date: str,
        end_date: str,
        reference_date: str,
    ) -> Dict[str, List[DailyBar]]:
        del reference_date
        dates = self.get_trading_dates(start_date, end_date)
        name_map = self._get_name_map()
        bars_by_date: Dict[str, List[DailyBar]] = defaultdict(list)

        for idx, trade_date in enumerate(dates, start=1):
            df = self._pro.daily(trade_date=self._to_compact(trade_date))
            if df is not None and not df.empty:
                for _, row in df.iterrows():
                    ts_code = str(row["ts_code"]).upper()
                    try:
                        exchange, code6 = parse_symbol(ts_code)
                    except ValueError:
                        continue
                    if not is_main_board(code6, exchange):
                        continue
                    bars_by_date[trade_date].append(
                        DailyBar(
                            trade_date=trade_date,
                            code=code6,
                            exchange=exchange,
                            name=name_map.get(ts_code, code6),
                            open=_safe_float(row["open"]),
                            high=_safe_float(row["high"]),
                            low=_safe_float(row["low"]),
                            close=_safe_float(row["close"]),
                            pre_close=_safe_float(row["pre_close"]),
                            pct_chg=_safe_float(row["pct_chg"]),
                            is_trading=True,
                        )
                    )
            if idx % 20 == 0 or idx == len(dates):
                logger.info("Tushare progress: %d / %d trading days", idx, len(dates))
            time.sleep(0.15)

        return dict(bars_by_date)


def create_provider(provider_name: str) -> MarketDataProvider:
    choice = provider_name.strip().lower()
    tushare_token = os.environ.get("TUSHARE_TOKEN", "").strip()

    if choice == "auto":
        if tushare_token:
            logger.info("Using TushareProvider (TUSHARE_TOKEN detected)")
            return TushareProvider(tushare_token)
        logger.info("Using BaostockProvider (default free provider)")
        return BaostockProvider()

    if choice == "tushare":
        if not tushare_token:
            raise RuntimeError("TUSHARE_TOKEN environment variable is required for tushare provider.")
        return TushareProvider(tushare_token)

    if choice == "baostock":
        return BaostockProvider()

    raise ValueError(f"Unsupported provider: {provider_name}")
