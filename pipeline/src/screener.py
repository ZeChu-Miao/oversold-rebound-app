from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

SH_MAIN_BOARD_PREFIXES = ("600", "601", "603", "605")
SZ_MAIN_BOARD_PREFIXES = ("000", "001", "002", "003")
DEFAULT_DROP_THRESHOLD_PCT = 7.0
PRICE_EPSILON = 1e-4


@dataclass(frozen=True)
class DailyBar:
    trade_date: str  # YYYY-MM-DD
    code: str        # 6-digit stock code, e.g. "600519"
    exchange: str    # "SH" or "SZ"
    name: str
    open: float
    high: float
    low: float
    close: float
    pre_close: float
    pct_chg: Optional[float] = None
    is_trading: bool = True
    float_market_cap: Optional[float] = None  # 流通市值（亿元）

    @property
    def symbol(self) -> str:
        return f"{self.exchange}.{self.code}"


@dataclass(frozen=True)
class ScreenedStock:
    code: str
    name: str
    exchange: str
    close: float
    pre_close: float
    pct_chg: float
    consecutive_drop_days: int
    is_one_line_limit_down: bool
    float_market_cap: Optional[float] = None  # 流通市值（亿元）

    @property
    def symbol(self) -> str:
        return f"{self.exchange}.{self.code}"

    def to_dict(self) -> Dict[str, object]:
        payload: Dict[str, object] = {
            "code": self.code,
            "name": self.name,
            "exchange": self.exchange,
            "close": round(self.close, 2),
            "preClose": round(self.pre_close, 2),
            "pctChg": round(self.pct_chg, 2),
            "consecutiveDropDays": self.consecutive_drop_days,
            "isOneLineLimitDown": self.is_one_line_limit_down,
        }
        if self.float_market_cap is not None and self.float_market_cap > 0:
            payload["floatMarketCap"] = round(self.float_market_cap, 2)
        return payload


def parse_symbol(raw: str) -> Tuple[str, str]:
    """Parse formats like 'sh.600519', '600519.SH', 'SZ000001' into (exchange, code)."""
    cleaned = raw.strip().upper()
    if "." in cleaned:
        left, right = cleaned.split(".", 1)
        if left in ("SH", "SZ", "BJ"):
            return left, right
        if right in ("SH", "SZ", "BJ"):
            return right, left
    if cleaned.startswith(("SH", "SZ", "BJ")) and len(cleaned) == 8:
        return cleaned[:2], cleaned[2:]
    raise ValueError(f"Unsupported symbol format: {raw}")


def is_main_board(code: str, exchange: str) -> bool:
    """Strictly match A-share Main Board stocks (SH 600/601/603/605, SZ 000/001/002/003)."""
    if len(code) != 6 or not code.isdigit():
        return False
    ex = exchange.upper()
    if ex == "SH":
        return code.startswith(SH_MAIN_BOARD_PREFIXES)
    if ex == "SZ":
        return code.startswith(SZ_MAIN_BOARD_PREFIXES)
    return False


def is_st_stock(name: str) -> bool:
    """Exclude ST / *ST / S*ST / SST risk-warning stocks."""
    normalized = name.strip().upper().replace(" ", "")
    return normalized.startswith(("ST", "*ST", "S*ST", "SST"))


def compute_pct_chg(close: float, pre_close: float, fallback_pct: Optional[float] = None) -> Optional[float]:
    if pre_close > 0 and close > 0:
        return (close - pre_close) / pre_close * 100.0
    return fallback_pct


def calc_main_board_limit_down_price(pre_close: float) -> Decimal:
    """A-share Main Board 10% limit-down price, rounded half-up to 0.01 RMB."""
    return (Decimal(f"{pre_close:.6f}") * Decimal("0.90")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def is_one_line_limit_down(bar: DailyBar) -> bool:
    """
    Detect one-line limit down (一字跌停):
    open == high == low == close AND close <= limit_down_price (pre_close * 0.90 rounded half-up).
    """
    if bar.pre_close <= 0 or bar.close <= 0:
        return False
    is_flat = (
        abs(bar.open - bar.high) < PRICE_EPSILON
        and abs(bar.high - bar.low) < PRICE_EPSILON
        and abs(bar.low - bar.close) < PRICE_EPSILON
    )
    if not is_flat:
        return False
    limit_down = calc_main_board_limit_down_price(bar.pre_close)
    close_dec = Decimal(f"{bar.close:.2f}")
    return close_dec <= limit_down


def screen_single_day(
    bars: Iterable[DailyBar],
    prev_day_streaks: Dict[str, int],
    drop_threshold_pct: float = DEFAULT_DROP_THRESHOLD_PCT,
) -> Tuple[List[ScreenedStock], Dict[str, int]]:
    """
    Screen one trading day's bars strictly according to strategy rules:
    - Main Board only, non-ST (no high-price filter, no fundamental filter)
    - Close drop strictly > drop_threshold_pct (pct_chg < -abs(drop_threshold_pct))
    - Only 2 tags: consecutiveDropDays (strict consecutive trading days) and isOneLineLimitDown
    """
    threshold_neg = -abs(float(drop_threshold_pct))
    results: List[ScreenedStock] = []
    next_streaks: Dict[str, int] = {}

    for bar in bars:
        if not bar.is_trading:
            continue
        if not is_main_board(bar.code, bar.exchange):
            continue
        if is_st_stock(bar.name):
            continue
        pct = compute_pct_chg(bar.close, bar.pre_close, bar.pct_chg)
        if pct is None or pct >= threshold_neg:
            continue

        streak = prev_day_streaks.get(bar.symbol, 0) + 1
        next_streaks[bar.symbol] = streak

        results.append(
            ScreenedStock(
                code=bar.code,
                name=bar.name,
                exchange=bar.exchange.upper(),
                close=bar.close,
                pre_close=bar.pre_close,
                pct_chg=pct,
                consecutive_drop_days=streak,
                is_one_line_limit_down=is_one_line_limit_down(bar),
                float_market_cap=bar.float_market_cap,
            )
        )

    results.sort(key=lambda item: (item.pct_chg, item.code))
    return results, next_streaks


def screen_date_range(
    trading_dates: Sequence[str],
    bars_by_date: Dict[str, Sequence[DailyBar]],
    initial_streaks: Optional[Dict[str, int]] = None,
    drop_threshold_pct: float = DEFAULT_DROP_THRESHOLD_PCT,
) -> Tuple[Dict[str, List[ScreenedStock]], Dict[str, int]]:
    """
    Process trading dates in strictly chronological order so consecutiveDropDays
    only accumulates across immediately adjacent trading days.
    """
    streaks: Dict[str, int] = dict(initial_streaks or {})
    screened_by_date: Dict[str, List[ScreenedStock]] = {}

    for trade_date in sorted(trading_dates):
        day_bars = bars_by_date.get(trade_date, ())
        screened, streaks = screen_single_day(
            day_bars,
            streaks,
            drop_threshold_pct=drop_threshold_pct,
        )
        screened_by_date[trade_date] = screened

    return screened_by_date, streaks
