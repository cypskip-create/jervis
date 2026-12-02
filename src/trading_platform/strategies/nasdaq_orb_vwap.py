"""Dedicated NASDAQ-100 (NAS100 / US100 / USTEC) Dual-Engine NY Cash Session Strategy.

Designed specifically for the unique intraday microstructure of the Nasdaq-100:
  - Automatic US DST-aware New York clock (EDT UTC-4 / EST UTC-5, zero tzdata dependency)
  - Session-Anchored VWAP reset daily at 09:30 America/New_York
  - Engine A (09:45-12:00 ET): 15-Minute Opening Range Breakout (ORB) + VWAP + Retest/Displacement
  - Engine B (10:15-15:00 ET): NY Session VWAP + EMA(20) Pullback Continuation with H1/M15 alignment
  - NASDAQ-specific trade management: failed-breakout time stop, M5 EMA(9) runner trail,
    partial scale-out + BE at +1.0R, USD High-Impact news exit, and 15:50 ET EOD flatten
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from math import isfinite
from uuid import NAMESPACE_URL, uuid5

from ..domain import StrategyDecision, TradeProposal
from ..market_data import MarketBar
from ..market_structure import Candle, Direction
from ..news_guard import NewsAction, NewsDecision
from ..trade_manager import (
    ActiveTradeManager,
    ManagedPosition,
    ManagementActionType,
    TradeManagementAction,
    TradeManagerConfig,
)
from .mtf_pullback import (
    check_m15_trend_direction,
    detect_entry_confirmation,
    ema_series,
    wilder_adx_series,
    wilder_atr_series,
    wilder_rsi_series,
)

# ---------------------------------------------------------------------------
# Pure-Python US Eastern Time (America/New_York) with Exact US DST Rules
# ---------------------------------------------------------------------------


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    # weekday(): Monday=0 .. Sunday=6
    days_to_sunday = (6 - first.weekday()) % 7
    return first + timedelta(days=days_to_sunday + (n - 1) * 7)


def is_us_eastern_dst(utc_dt: datetime) -> bool:
    """Return True if `utc_dt` falls inside US Daylight Saving Time (EDT = UTC-4).

    US DST starts on the 2nd Sunday in March at 02:00 EST (07:00 UTC) and
    ends on the 1st Sunday in November at 02:00 EDT (06:00 UTC).
    """
    dt = utc_dt.astimezone(UTC)
    start_day = _nth_sunday(dt.year, 3, 2)
    end_day = _nth_sunday(dt.year, 11, 1)
    dst_start_utc = datetime(start_day.year, start_day.month, start_day.day, 7, 0, tzinfo=UTC)
    dst_end_utc = datetime(end_day.year, end_day.month, end_day.day, 6, 0, tzinfo=UTC)
    return dst_start_utc <= dt < dst_end_utc


def to_new_york_time(dt: datetime) -> datetime:
    """Convert any timezone-aware datetime to US Eastern Time (EDT/EST)."""
    utc_dt = dt.astimezone(UTC)
    offset_hours = -4 if is_us_eastern_dst(utc_dt) else -5
    tz = timezone(timedelta(hours=offset_hours), name="EDT" if offset_hours == -4 else "EST")
    return utc_dt.astimezone(tz)


# ---------------------------------------------------------------------------
# Session-Anchored VWAP & 15-Minute Opening Range
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OpeningRange:
    session_date: date
    high: float
    low: float
    bars_count: int

    @property
    def height(self) -> float:
        return self.high - self.low

    @property
    def midpoint(self) -> float:
        return (self.high + self.low) / 2.0


def compute_session_vwap(
    m5_bars: Sequence[MarketBar],
    *,
    session_date_et: date,
) -> list[tuple[datetime, float]]:
    """Compute session-anchored VWAP from 09:30 ET onward on the given NY trading date.

    Falls back cleanly to equal-weight TWAP if broker tick_volume is 0/None.
    """
    cum_pv = 0.0
    cum_vol = 0.0
    out: list[tuple[datetime, float]] = []
    for bar in m5_bars:
        ny = to_new_york_time(bar.opened_at)
        if ny.date() != session_date_et:
            continue
        if (ny.hour, ny.minute) < (9, 30):
            continue
        typical = (bar.candle.high + bar.candle.low + bar.candle.close) / 3.0
        vol = float(bar.volume) if (bar.volume is not None and bar.volume > 0) else 1.0
        cum_pv += typical * vol
        cum_vol += vol
        if cum_vol > 0:
            out.append((bar.opened_at, cum_pv / cum_vol))
    return out


def compute_opening_range(
    m5_bars: Sequence[MarketBar],
    *,
    session_date_et: date,
    or_minutes: int = 15,
) -> OpeningRange | None:
    """Build the NY Cash Opening Range (09:30 to 09:30 + or_minutes ET)."""
    required_bars = max(1, or_minutes // 5)
    or_bars: list[Candle] = []
    end_total_min = 9 * 60 + 30 + or_minutes
    for bar in m5_bars:
        ny = to_new_york_time(bar.opened_at)
        if ny.date() != session_date_et:
            continue
        cur_min = ny.hour * 60 + ny.minute
        if 9 * 60 + 30 <= cur_min < end_total_min:
            or_bars.append(bar.candle)
    if len(or_bars) < required_bars:
        return None
    return OpeningRange(
        session_date=session_date_et,
        high=max(c.high for c in or_bars),
        low=min(c.low for c in or_bars),
        bars_count=len(or_bars),
    )


# ---------------------------------------------------------------------------
# Strategy Configuration & Snapshot
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NasdaqStrategyConfig:
    """Parameters calibrated specifically for NASDAQ-100 intraday volatility."""

    enable_premarket_ny: bool = True
    premarket_start_hour_et: int = 8
    premarket_start_minute_et: int = 30
    premarket_end_hour_et: int = 9
    premarket_end_minute_et: int = 20
    or_minutes: int = 10
    orb_window_end_hour_et: int = 12
    orb_window_end_minute_et: int = 0
    vwap_pullback_start_hour_et: int = 9
    vwap_pullback_start_minute_et: int = 45
    session_entry_cutoff_hour_et: int = 15
    session_entry_cutoff_minute_et: int = 0
    enable_session_filter: bool = True
    # Opening range volatility sanity bounds relative to M15 ATR(14)
    min_or_m15_atr_ratio: float = 0.30
    max_or_m15_atr_ratio: float = 2.60
    # Breakout & retest geometry
    breakout_buffer_atr: float = 0.05
    retest_tolerance_atr: float = 0.35
    retest_max_bars_after_break: int = 6
    max_chase_distance_atr: float = 1.25
    # HTF / VWAP continuation parameters
    h1_fast_ema: int = 50
    h1_slow_ema: int = 200
    h1_adx_period: int = 14
    h1_atr_period: int = 14
    min_h1_adx: float = 22.0
    min_h1_ema_sep_atr: float = 0.25
    max_h1_extension_atr: float = 4.0
    m15_fast_ema: int = 20
    m15_slow_ema: int = 50
    m5_fast_ema: int = 20
    m5_slow_ema: int = 50
    m5_rsi_period: int = 14
    m5_atr_period: int = 14
    long_rsi_pullback_max: float = 48.0
    short_rsi_pullback_min: float = 52.0
    min_confirm_bar_atr: float = 0.50
    min_confirm_body_atr: float = 0.30
    min_pin_wick_atr: float = 0.35
    # Cost & spike protection
    max_spread_points: float = 4.0
    max_spread_atr_ratio: float = 0.20
    max_spike_bar_atr: float = 2.80
    # ATR stop bounds, floor, key levels & target RR
    orb_min_sl_atr: float = 1.20
    orb_max_sl_atr: float = 2.80
    pullback_min_sl_atr: float = 1.40
    pullback_max_sl_atr: float = 3.20
    min_sl_points: float = 30.0
    sl_buffer_atr: float = 0.35
    reject_overextended_sl: bool = True
    min_key_level_room_r: float = 1.0
    key_level_break_atr: float = 0.15
    target_rr: Decimal = Decimal("2.2")
    signal_ttl_seconds: int = 120


@dataclass(frozen=True, slots=True)
class NasdaqMarketSnapshot:
    """Completed multi-timeframe NASDAQ bars plus live bid/ask quote."""

    symbol: str
    timestamp: datetime
    bid: float
    ask: float
    h1_bars: tuple[MarketBar, ...]
    m15_bars: tuple[MarketBar, ...]
    m5_bars: tuple[MarketBar, ...]
    digits: int = 2
    prev_day_high: float | None = None
    prev_day_low: float | None = None

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("symbol must not be blank")
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must be timezone-aware")
        if not isfinite(self.bid) or not isfinite(self.ask) or self.bid <= 0 or self.ask < self.bid:
            raise ValueError("invalid bid/ask quote")


# ---------------------------------------------------------------------------
# Main NASDAQ Dual-Engine Strategy
# ---------------------------------------------------------------------------


class NasdaqORBVWAPStrategy:
    """NASDAQ-100 Triple-Engine NY Session Strategy (Pre-Market, ORB+VWAP, VWAP Pullback)."""

    key = "nasdaq_orb_vwap"
    version = "nasdaq_orb_vwap_v2.1.0"

    def __init__(self, config: NasdaqStrategyConfig | None = None) -> None:
        self.config = config or NasdaqStrategyConfig()

    def analyze(self, snapshot: NasdaqMarketSnapshot) -> StrategyDecision:
        """Evaluate H1, M15, M5, Opening Range, and Session VWAP to emit a TradeProposal."""
        cfg = self.config
        ny_now = to_new_york_time(snapshot.timestamp)
        ny_hm = (ny_now.hour, ny_now.minute)
        in_premarket = False

        # 1. NY Session timing check (Pre-Market 08:30-09:20 ET, bell pause, Cash 09:30-15:00 ET)
        if cfg.enable_session_filter:
            if ny_now.weekday() >= 5:
                return StrategyDecision("SESSION_BLOCKED", ("weekend_market_closed",))
            earliest_hm = (
                (cfg.premarket_start_hour_et, cfg.premarket_start_minute_et)
                if cfg.enable_premarket_ny
                else (9, 30)
            )
            if ny_hm < earliest_hm:
                return StrategyDecision(
                    "WAIT_NY_OPEN",
                    (
                        f"waiting for {earliest_hm[0]:02d}:{earliest_hm[1]:02d} ET open "
                        f"(now {ny_now.strftime('%H:%M %Z')})",
                    ),
                )
            if (cfg.premarket_end_hour_et, cfg.premarket_end_minute_et) <= ny_hm < (9, 30):
                return StrategyDecision(
                    "WAIT_NY_OPEN",
                    ("paused 09:20-09:30 ET before cash open bell",),
                )
            if (9, 30) <= ny_hm < (9, 30 + cfg.or_minutes):
                or_msg = (
                    f"building {cfg.or_minutes}m NY Opening Range "
                    f"({ny_now.strftime('%H:%M %Z')})"
                )
                return StrategyDecision("BUILDING_OR", (or_msg,))
            if ny_hm >= (cfg.session_entry_cutoff_hour_et, cfg.session_entry_cutoff_minute_et):
                cut_msg = (
                    f"past {cfg.session_entry_cutoff_hour_et:02d}:"
                    f"{cfg.session_entry_cutoff_minute_et:02d} ET entry cutoff"
                )
                return StrategyDecision("SESSION_BLOCKED", (cut_msg,))
            in_premarket = ny_hm < (cfg.premarket_end_hour_et, cfg.premarket_end_minute_et)

        # 2. History readiness check
        min_h1 = max(cfg.h1_slow_ema + 4, cfg.h1_adx_period * 2 + 5)
        min_m15 = max(cfg.m15_slow_ema + 5, 25)
        min_m5 = max(cfg.m5_slow_ema + 5, 30)
        if (
            len(snapshot.h1_bars) < min_h1
            or len(snapshot.m15_bars) < min_m15
            or len(snapshot.m5_bars) < min_m5
        ):
            return StrategyDecision(
                "WARMING_UP",
                ("insufficient multi-timeframe NASDAQ history",),
                evidence={
                    "h1_bars": len(snapshot.h1_bars),
                    "m15_bars": len(snapshot.m15_bars),
                    "m5_bars": len(snapshot.m5_bars),
                },
            )

        h1_candles = [b.candle for b in snapshot.h1_bars]
        m15_candles = [b.candle for b in snapshot.m15_bars]
        m5_candles = [b.candle for b in snapshot.m5_bars]

        # 3. H1 & M15 Context + ATR Volatility
        h1_closes = [c.close for c in h1_candles]
        h1_ema50 = ema_series(h1_closes, cfg.h1_fast_ema)
        h1_ema200 = ema_series(h1_closes, cfg.h1_slow_ema)
        h1_adx_list = wilder_adx_series(h1_candles, cfg.h1_adx_period)
        h1_atr_list = wilder_atr_series(h1_candles, cfg.h1_atr_period)
        h1_adx = h1_adx_list[-1] if h1_adx_list else None
        h1_atr = h1_atr_list[-1] if h1_atr_list else 0.0

        h1_bias: Direction | None = None
        if (
            h1_closes[-1] > h1_ema50[-1] > h1_ema200[-1]
            and h1_ema50[-1] > h1_ema50[-4]
            and (h1_adx is None or h1_adx.plus_di > h1_adx.minus_di)
        ):
            h1_bias = Direction.BULLISH
        elif (
            h1_closes[-1] < h1_ema50[-1] < h1_ema200[-1]
            and h1_ema50[-1] < h1_ema50[-4]
            and (h1_adx is None or h1_adx.minus_di > h1_adx.plus_di)
        ):
            h1_bias = Direction.BEARISH

        h1_healthy = h1_bias is not None
        if h1_healthy and h1_atr > 1e-9:
            if (
                abs(h1_ema50[-1] - h1_ema200[-1]) < cfg.min_h1_ema_sep_atr * h1_atr
                or abs(h1_closes[-1] - h1_ema50[-1]) > cfg.max_h1_extension_atr * h1_atr
            ):
                h1_healthy = False

        m15_dir = check_m15_trend_direction(m15_candles, cfg.m15_fast_ema, cfg.m15_slow_ema)
        m15_atr_list = wilder_atr_series(m15_candles, 14)
        m15_atr = m15_atr_list[-1] if m15_atr_list else 0.0

        m5_atr_list = wilder_atr_series(m5_candles, cfg.m5_atr_period)
        m5_atr = m5_atr_list[-1] if m5_atr_list else 0.0
        if m5_atr <= 1e-9 or m15_atr <= 1e-9:
            return StrategyDecision("LOW_VOLATILITY", ("ATR is zero",))

        # 4. Spread & Spike Guard
        spread = snapshot.ask - snapshot.bid
        if spread > cfg.max_spread_points or (spread / m5_atr) > cfg.max_spread_atr_ratio:
            return StrategyDecision(
                "SPREAD_BLOCKED",
                (f"spread {spread:.2f} exceeds NASDAQ limit",),
                evidence={"spread": round(spread, 2), "m5_atr": round(m5_atr, 2)},
            )
        cur_bar = m5_candles[-1]
        if (cur_bar.high - cur_bar.low) > cfg.max_spike_bar_atr * m5_atr:
            return StrategyDecision(
                "SPIKE_BLOCKED",
                ("abnormal NASDAQ M5 spike bar skipped",),
                evidence={
                    "bar_range": round(cur_bar.high - cur_bar.low, 2),
                    "m5_atr": round(m5_atr, 2),
                },
            )

        evidence: dict[str, object] = {
            "ny_time": ny_now.strftime("%Y-%m-%d %H:%M %Z"),
            "h1_bias": h1_bias.value if h1_bias else "neutral",
            "h1_ema50": round(h1_ema50[-1], snapshot.digits),
            "h1_ema200": round(h1_ema200[-1], snapshot.digits),
            "h1_adx": round(h1_adx.adx, 2) if h1_adx else 0.0,
            "m15_bias": m15_dir.value if m15_dir else "neutral",
            "m5_atr": round(m5_atr, snapshot.digits),
            "m15_atr": round(m15_atr, snapshot.digits),
            "spread": round(spread, snapshot.digits),
        }

        # -------------------------------------------------------------------
        # ENGINE 0: NY Pre-Market Futures Trend Pullback (08:30-09:20 ET)
        # -------------------------------------------------------------------
        if in_premarket:
            if (
                h1_healthy
                and h1_bias is not None
                and m15_dir == h1_bias
                and h1_adx is not None
                and h1_adx.adx >= cfg.min_h1_adx
            ):
                pre_decision = self._evaluate_premarket_engine(
                    snapshot=snapshot,
                    direction=h1_bias,
                    m5_candles=m5_candles,
                    m5_atr=m5_atr,
                    h1_adx_val=h1_adx.adx,
                    evidence=evidence,
                )
                if pre_decision is not None:
                    return pre_decision
            return StrategyDecision(
                state="SCANNING",
                reasons=("no confirmed NY pre-market NASDAQ trend pullback setup",),
                evidence=evidence,
            )

        # 5. Session-Anchored VWAP & Cash Opening Range
        session_date = ny_now.date()
        vwap_points = compute_session_vwap(snapshot.m5_bars, session_date_et=session_date)
        if not vwap_points:
            return StrategyDecision(
                "WAIT_SESSION_BARS",
                ("no completed NY session M5 bars yet for VWAP",),
            )
        session_vwap = vwap_points[-1][1]
        opening_range = compute_opening_range(
            snapshot.m5_bars, session_date_et=session_date, or_minutes=cfg.or_minutes
        )
        evidence["session_vwap"] = round(session_vwap, snapshot.digits)
        if opening_range is not None:
            evidence["or_high"] = round(opening_range.high, snapshot.digits)
            evidence["or_low"] = round(opening_range.low, snapshot.digits)
            evidence["or_mid"] = round(opening_range.midpoint, snapshot.digits)
            evidence["or_m15_atr_ratio"] = round(opening_range.height / m15_atr, 2)

        # -------------------------------------------------------------------
        # ENGINE A: NY Cash ORB + VWAP Filter + Retest / Displacement
        # -------------------------------------------------------------------
        in_orb_window = (
            not cfg.enable_session_filter
            or ny_hm <= (cfg.orb_window_end_hour_et, cfg.orb_window_end_minute_et)
        )
        if in_orb_window and opening_range is not None:
            or_ratio = opening_range.height / m15_atr
            if cfg.min_or_m15_atr_ratio <= or_ratio <= cfg.max_or_m15_atr_ratio:
                orb_decision = self._evaluate_orb_engine(
                    snapshot=snapshot,
                    opening_range=opening_range,
                    session_vwap=session_vwap,
                    m5_atr=m5_atr,
                    h1_bias=h1_bias,
                    m15_dir=m15_dir,
                    evidence=evidence,
                )
                if orb_decision is not None:
                    return orb_decision

        # -------------------------------------------------------------------
        # ENGINE B: NY Cash VWAP + EMA(20) Trend Pullback Continuation (09:45-15:00 ET)
        # -------------------------------------------------------------------
        in_pullback_window = (
            not cfg.enable_session_filter
            or ny_hm >= (cfg.vwap_pullback_start_hour_et, cfg.vwap_pullback_start_minute_et)
        )
        if (
            in_pullback_window
            and h1_healthy
            and h1_bias is not None
            and m15_dir == h1_bias
            and h1_adx is not None
            and h1_adx.adx >= cfg.min_h1_adx
        ):
            pb_decision = self._evaluate_vwap_pullback_engine(
                snapshot=snapshot,
                direction=h1_bias,
                session_vwap=session_vwap,
                m5_candles=m5_candles,
                m5_atr=m5_atr,
                h1_adx_val=h1_adx.adx,
                evidence=evidence,
            )
            if pb_decision is not None:
                return pb_decision

        return StrategyDecision(
            state="SCANNING",
            reasons=("no confirmed NASDAQ ORB+VWAP retest or VWAP trend pullback setup",),
            evidence=evidence,
        )

    def _check_key_level_clearance(
        self,
        snapshot: NasdaqMarketSnapshot,
        direction: Direction,
        entry_price: float,
        sl_dist: float,
        m5_atr: float,
        evidence: dict[str, object],
    ) -> StrategyDecision | None:
        cfg = self.config
        if cfg.min_key_level_room_r <= 0:
            return None
        break_buf = cfg.key_level_break_atr * m5_atr
        if (
            direction == Direction.BULLISH
            and snapshot.prev_day_high is not None
            and entry_price < snapshot.prev_day_high + break_buf
            and (snapshot.prev_day_high - entry_price) < sl_dist * cfg.min_key_level_room_r
        ):
            evidence["blocked_key_level"] = round(snapshot.prev_day_high, snapshot.digits)
            return StrategyDecision(
                state="KEY_LEVEL_BLOCKED",
                reasons=("insufficient room below Prior Day High (PDH)",),
                evidence=evidence,
            )
        if (
            direction == Direction.BEARISH
            and snapshot.prev_day_low is not None
            and entry_price > snapshot.prev_day_low - break_buf
            and (entry_price - snapshot.prev_day_low) < sl_dist * cfg.min_key_level_room_r
        ):
            evidence["blocked_key_level"] = round(snapshot.prev_day_low, snapshot.digits)
            return StrategyDecision(
                state="KEY_LEVEL_BLOCKED",
                reasons=("insufficient room above Prior Day Low (PDL)",),
                evidence=evidence,
            )
        return None

    def _validate_sl_dist(
        self,
        raw_dist: float,
        *,
        min_mult: float,
        max_mult: float,
        m5_atr: float,
    ) -> float | None:
        cfg = self.config
        max_dist = max_mult * m5_atr
        if cfg.reject_overextended_sl and raw_dist > max_dist:
            return None
        sl_dist = max(min_mult * m5_atr, cfg.min_sl_points, raw_dist)
        if sl_dist > max_dist:
            return None if cfg.reject_overextended_sl else max_dist
        return sl_dist

    def _evaluate_premarket_engine(
        self,
        *,
        snapshot: NasdaqMarketSnapshot,
        direction: Direction,
        m5_candles: list[Candle],
        m5_atr: float,
        h1_adx_val: float,
        evidence: dict[str, object],
    ) -> StrategyDecision | None:
        cfg = self.config
        closes = [c.close for c in m5_candles]
        ema20 = ema_series(closes, cfg.m5_fast_ema)
        ema50 = ema_series(closes, cfg.m5_slow_ema)
        rsi = wilder_rsi_series(closes, cfg.m5_rsi_period)
        if len(rsi) < 5:
            return None

        cur = m5_candles[-1]
        prev = m5_candles[-2]
        recent_bars = m5_candles[-4:]
        recent_ema20 = ema20[-4:]
        recent_rsi = rsi[-4:]
        tol = 0.35 * m5_atr

        if direction == Direction.BULLISH:
            if not (ema20[-1] > ema50[-1] and ema20[-1] > ema20[-2]):
                return None
            if not (
                cur.close > ema20[-1]
                and cur.close > ema50[-1]
                and (cur.close - ema20[-1]) <= cfg.max_chase_distance_atr * m5_atr
            ):
                return None
            touched = any(
                b.low <= e20 + tol for b, e20 in zip(recent_bars, recent_ema20, strict=True)
            )
            rsi_ok = (
                min(recent_rsi) <= cfg.long_rsi_pullback_max
                and rsi[-1] > rsi[-2]
                and 42.0 <= rsi[-1] <= 68.0
            )
        else:
            if not (ema20[-1] < ema50[-1] and ema20[-1] < ema20[-2]):
                return None
            if not (
                cur.close < ema20[-1]
                and cur.close < ema50[-1]
                and (ema20[-1] - cur.close) <= cfg.max_chase_distance_atr * m5_atr
            ):
                return None
            touched = any(
                b.high >= e20 - tol for b, e20 in zip(recent_bars, recent_ema20, strict=True)
            )
            rsi_ok = (
                max(recent_rsi) >= cfg.short_rsi_pullback_min
                and rsi[-1] < rsi[-2]
                and 32.0 <= rsi[-1] <= 58.0
            )

        if not (touched and rsi_ok):
            return None

        pattern = detect_entry_confirmation(
            cur,
            prev,
            direction,
            atr=m5_atr,
            min_range_atr=cfg.min_confirm_bar_atr,
            min_body_atr=cfg.min_confirm_body_atr,
            min_wick_atr=cfg.min_pin_wick_atr,
        )
        if pattern is None:
            return None

        entry_price = snapshot.ask if direction == Direction.BULLISH else snapshot.bid
        swing_bars = m5_candles[-8:]
        if direction == Direction.BULLISH:
            swing = min(b.low for b in swing_bars)
            raw_dist = (entry_price - swing) + cfg.sl_buffer_atr * m5_atr
        else:
            swing = max(b.high for b in swing_bars)
            raw_dist = (swing - entry_price) + cfg.sl_buffer_atr * m5_atr

        sl_dist = self._validate_sl_dist(
            raw_dist,
            min_mult=cfg.pullback_min_sl_atr,
            max_mult=cfg.pullback_max_sl_atr,
            m5_atr=m5_atr,
        )
        if sl_dist is None:
            return None

        blocked = self._check_key_level_clearance(
            snapshot, direction, entry_price, sl_dist, m5_atr, evidence
        )
        if blocked is not None:
            return blocked

        proposal = self._build_proposal(
            snapshot=snapshot,
            direction=direction,
            setup_id=f"ny_premarket_pullback_{pattern}",
            entry_price=entry_price,
            sl_dist=sl_dist,
            reasons=(
                f"NY Pre-Market H1/M15 {direction.value} trend aligned (ADX={h1_adx_val:.1f})",
                f"M5 EMA(20) pullback & RSI resumption ({rsi[-1]:.1f}): {pattern}",
            ),
        )
        if proposal is None:
            return None
        evidence["engine"] = proposal.setup_id
        evidence["entry"] = str(proposal.entry)
        evidence["stop_loss"] = str(proposal.stop_loss)
        evidence["take_profit"] = str(proposal.take_profit)
        evidence["reward_risk"] = str(round(proposal.reward_risk, 2))
        return StrategyDecision(
            state="PROPOSED", reasons=proposal.reasons, proposal=proposal, evidence=evidence
        )

    def _evaluate_orb_engine(
        self,
        *,
        snapshot: NasdaqMarketSnapshot,
        opening_range: OpeningRange,
        session_vwap: float,
        m5_atr: float,
        h1_bias: Direction | None,
        m15_dir: Direction | None,
        evidence: dict[str, object],
    ) -> StrategyDecision | None:
        cfg = self.config
        m5_bars = snapshot.m5_bars
        cur = m5_bars[-1].candle
        prev = m5_bars[-2].candle
        buf = cfg.breakout_buffer_atr * m5_atr
        tol = cfg.retest_tolerance_atr * m5_atr

        # Gather post-OR session bars (09:30 + or_minutes ET onward)
        session_date = opening_range.session_date
        or_end_min = 9 * 60 + 30 + cfg.or_minutes
        post_or_bars = [
            b.candle
            for b in m5_bars
            if to_new_york_time(b.opened_at).date() == session_date
            and (
                to_new_york_time(b.opened_at).hour * 60 + to_new_york_time(b.opened_at).minute
            )
            >= or_end_min
        ]
        if not post_or_bars:
            return None

        for direction in (Direction.BULLISH, Direction.BEARISH):
            # Never trade ORB against macro H1 trend unless M15 has already reversed with ORB
            if h1_bias is not None and h1_bias != direction and m15_dir != direction:
                continue
            # Also require M15 alignment when M15 is trending clearly
            if m15_dir is not None and m15_dir != direction:
                continue

            if direction == Direction.BULLISH:
                if not (cur.close > opening_range.high + buf and cur.close > session_vwap):
                    continue
                if (cur.close - opening_range.high) > cfg.max_chase_distance_atr * m5_atr:
                    continue
            else:
                if not (cur.close < opening_range.low - buf and cur.close < session_vwap):
                    continue
                if (opening_range.low - cur.close) > cfg.max_chase_distance_atr * m5_atr:
                    continue

            # Check Pattern 1: Post-breakout Retest of ORH/ORL or VWAP + Quality Candle Confirmation
            prior_post = post_or_bars[:-1][-cfg.retest_max_bars_after_break :]
            setup_kind: str | None = None
            pattern = detect_entry_confirmation(
                cur,
                prev,
                direction,
                atr=m5_atr,
                min_range_atr=cfg.min_confirm_bar_atr,
                min_body_atr=cfg.min_confirm_body_atr,
                min_wick_atr=cfg.min_pin_wick_atr,
            )

            if prior_post and pattern is not None:
                if direction == Direction.BULLISH:
                    prior_broke = any(b.close > opening_range.high + buf for b in prior_post)
                    retested = (
                        cur.low <= opening_range.high + tol
                        or cur.low <= session_vwap + tol
                        or prev.low <= opening_range.high + tol
                    )
                    held_mid = cur.close > opening_range.midpoint
                    if prior_broke and retested and held_mid:
                        setup_kind = f"orb_vwap_retest_{pattern}"
                else:
                    prior_broke = any(b.close < opening_range.low - buf for b in prior_post)
                    retested = (
                        cur.high >= opening_range.low - tol
                        or cur.high >= session_vwap - tol
                        or prev.high >= opening_range.low - tol
                    )
                    held_mid = cur.close < opening_range.midpoint
                    if prior_broke and retested and held_mid:
                        setup_kind = f"orb_vwap_retest_{pattern}"

            # Check Pattern 2: High-Conviction First Displacement Breakout Candle
            if setup_kind is None:
                bar_range = cur.high - cur.low
                body = abs(cur.close - cur.open)
                if bar_range >= cfg.min_confirm_bar_atr * m5_atr and (body / bar_range) >= 0.62:
                    close_loc = (cur.close - cur.low) / bar_range
                    if direction == Direction.BULLISH:
                        fresh_break = prev.close <= opening_range.high + buf
                        if fresh_break and cur.close > cur.open and close_loc >= 0.78:
                            setup_kind = "orb_vwap_displacement"
                    else:
                        fresh_break = prev.close >= opening_range.low - buf
                        if fresh_break and cur.close < cur.open and close_loc <= 0.22:
                            setup_kind = "orb_vwap_displacement"

            if setup_kind is None:
                continue

            entry_price = snapshot.ask if direction == Direction.BULLISH else snapshot.bid
            if direction == Direction.BULLISH:
                struct_level = min(opening_range.midpoint, cur.low, prev.low)
                raw_sl_dist = (entry_price - struct_level) + cfg.sl_buffer_atr * m5_atr
            else:
                struct_level = max(opening_range.midpoint, cur.high, prev.high)
                raw_sl_dist = (struct_level - entry_price) + cfg.sl_buffer_atr * m5_atr

            sl_dist = self._validate_sl_dist(
                raw_sl_dist,
                min_mult=cfg.orb_min_sl_atr,
                max_mult=cfg.orb_max_sl_atr,
                m5_atr=m5_atr,
            )
            if sl_dist is None:
                continue

            blocked = self._check_key_level_clearance(
                snapshot, direction, entry_price, sl_dist, m5_atr, evidence
            )
            if blocked is not None:
                return blocked

            proposal = self._build_proposal(
                snapshot=snapshot,
                direction=direction,
                setup_id=setup_kind,
                entry_price=entry_price,
                sl_dist=sl_dist,
                reasons=(
                    f"NY {cfg.or_minutes}m ORB ({opening_range.low:.1f}-{opening_range.high:.1f})",
                    f"Session VWAP aligned ({session_vwap:.1f})",
                    f"Trigger: {setup_kind}",
                ),
            )
            if proposal is None:
                continue
            evidence["engine"] = proposal.setup_id
            evidence["entry"] = str(proposal.entry)
            evidence["stop_loss"] = str(proposal.stop_loss)
            evidence["take_profit"] = str(proposal.take_profit)
            evidence["reward_risk"] = str(round(proposal.reward_risk, 2))
            return StrategyDecision(
                state="PROPOSED", reasons=proposal.reasons, proposal=proposal, evidence=evidence
            )
        return None

    def _evaluate_vwap_pullback_engine(
        self,
        *,
        snapshot: NasdaqMarketSnapshot,
        direction: Direction,
        session_vwap: float,
        m5_candles: list[Candle],
        m5_atr: float,
        h1_adx_val: float,
        evidence: dict[str, object],
    ) -> StrategyDecision | None:
        cfg = self.config
        closes = [c.close for c in m5_candles]
        ema20 = ema_series(closes, cfg.m5_fast_ema)
        ema50 = ema_series(closes, cfg.m5_slow_ema)
        rsi = wilder_rsi_series(closes, cfg.m5_rsi_period)
        if len(rsi) < 5:
            return None

        cur = m5_candles[-1]
        prev = m5_candles[-2]
        recent_bars = m5_candles[-4:]
        recent_ema20 = ema20[-4:]
        recent_rsi = rsi[-4:]
        tol = 0.40 * m5_atr

        if direction == Direction.BULLISH:
            if not (ema20[-1] > ema50[-1] and ema20[-1] > ema20[-2]):
                return None
            value_anchor = max(session_vwap, ema20[-1])
            if not (
                cur.close > session_vwap
                and cur.close > ema20[-1]
                and cur.close > ema50[-1]
                and (cur.close - value_anchor) <= cfg.max_chase_distance_atr * m5_atr
            ):
                return None
            touched = any(
                b.low <= max(session_vwap, e20) + tol
                for b, e20 in zip(recent_bars, recent_ema20, strict=True)
            )
            rsi_ok = (
                min(recent_rsi) <= cfg.long_rsi_pullback_max
                and rsi[-1] > rsi[-2]
                and 42.0 <= rsi[-1] <= 68.0
            )
        else:
            if not (ema20[-1] < ema50[-1] and ema20[-1] < ema20[-2]):
                return None
            value_anchor = min(session_vwap, ema20[-1])
            if not (
                cur.close < session_vwap
                and cur.close < ema20[-1]
                and cur.close < ema50[-1]
                and (value_anchor - cur.close) <= cfg.max_chase_distance_atr * m5_atr
            ):
                return None
            touched = any(
                b.high >= min(session_vwap, e20) - tol
                for b, e20 in zip(recent_bars, recent_ema20, strict=True)
            )
            rsi_ok = (
                max(recent_rsi) >= cfg.short_rsi_pullback_min
                and rsi[-1] < rsi[-2]
                and 32.0 <= rsi[-1] <= 58.0
            )

        if not (touched and rsi_ok):
            return None

        pattern = detect_entry_confirmation(
            cur,
            prev,
            direction,
            atr=m5_atr,
            min_range_atr=cfg.min_confirm_bar_atr,
            min_body_atr=cfg.min_confirm_body_atr,
            min_wick_atr=cfg.min_pin_wick_atr,
        )
        if pattern is None:
            return None

        entry_price = snapshot.ask if direction == Direction.BULLISH else snapshot.bid
        swing_bars = m5_candles[-8:]
        if direction == Direction.BULLISH:
            swing = min(b.low for b in swing_bars)
            raw_dist = (entry_price - swing) + cfg.sl_buffer_atr * m5_atr
        else:
            swing = max(b.high for b in swing_bars)
            raw_dist = (swing - entry_price) + cfg.sl_buffer_atr * m5_atr

        sl_dist = self._validate_sl_dist(
            raw_dist,
            min_mult=cfg.pullback_min_sl_atr,
            max_mult=cfg.pullback_max_sl_atr,
            m5_atr=m5_atr,
        )
        if sl_dist is None:
            return None

        blocked = self._check_key_level_clearance(
            snapshot, direction, entry_price, sl_dist, m5_atr, evidence
        )
        if blocked is not None:
            return blocked

        proposal = self._build_proposal(
            snapshot=snapshot,
            direction=direction,
            setup_id=f"ny_vwap_pullback_{pattern}",
            entry_price=entry_price,
            sl_dist=sl_dist,
            reasons=(
                f"H1/M15 {direction.value} trend aligned (ADX={h1_adx_val:.1f})",
                f"NY Session VWAP confluence ({session_vwap:.1f})",
                f"M5 pullback & RSI resumption ({rsi[-1]:.1f}): {pattern}",
            ),
        )
        if proposal is None:
            return None
        evidence["engine"] = proposal.setup_id
        evidence["entry"] = str(proposal.entry)
        evidence["stop_loss"] = str(proposal.stop_loss)
        evidence["take_profit"] = str(proposal.take_profit)
        evidence["reward_risk"] = str(round(proposal.reward_risk, 2))
        return StrategyDecision(
            state="PROPOSED", reasons=proposal.reasons, proposal=proposal, evidence=evidence
        )

    def _build_proposal(
        self,
        *,
        snapshot: NasdaqMarketSnapshot,
        direction: Direction,
        setup_id: str,
        entry_price: float,
        sl_dist: float,
        reasons: tuple[str, ...],
    ) -> TradeProposal | None:
        cfg = self.config
        tp_dist = sl_dist * float(cfg.target_rr)
        if direction == Direction.BULLISH:
            sl = round(entry_price - sl_dist, snapshot.digits)
            tp = round(entry_price + tp_dist, snapshot.digits)
        else:
            sl = round(entry_price + sl_dist, snapshot.digits)
            tp = round(entry_price - tp_dist, snapshot.digits)

        bar_bucket = int(snapshot.timestamp.astimezone(UTC).timestamp() // 300)
        sig_id = str(
            uuid5(NAMESPACE_URL, f"{self.key}:{snapshot.symbol}:{bar_bucket}:{direction.value}")
        )
        utc_now = snapshot.timestamp.astimezone(UTC)
        try:
            return TradeProposal(
                signal_id=sig_id,
                symbol=snapshot.symbol,
                asset_class="index",
                strategy_key=self.key,
                strategy_version=self.version,
                setup_id=setup_id,
                direction=direction,
                entry=Decimal(f"{entry_price:.{snapshot.digits}f}"),
                stop_loss=Decimal(f"{sl:.{snapshot.digits}f}"),
                take_profit=Decimal(f"{tp:.{snapshot.digits}f}"),
                generated_at=utc_now,
                expires_at=utc_now + timedelta(seconds=cfg.signal_ttl_seconds),
                reasons=reasons,
            )
        except ValueError:
            return None


# ---------------------------------------------------------------------------
# NASDAQ-Specific Active Trade Manager (adds EOD 15:50 ET & Failed-ORB Exit)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NasdaqTradeManagerConfig:
    base: TradeManagerConfig = TradeManagerConfig(
        breakeven_trigger_r=1.0,
        breakeven_lock_r=0.10,
        enable_partial_close=True,
        partial_close_fraction=0.50,
        trail_start_r=1.30,
        trail_atr_multiplier=1.25,
        exit_on_high_impact_news=True,
        exit_on_flash_shock=True,
        exit_on_m15_trend_flip=True,
        enable_friday_close=True,
        max_hold_minutes=300,
    )
    eod_flatten_hour_et: int = 15
    eod_flatten_minute_et: int = 50
    failed_breakout_minutes: int = 20
    failed_breakout_max_r: float = 0.50
    enable_failed_breakout_stop: bool = True
    enable_eod_flatten: bool = True


class NasdaqTradeManager:
    """Supervises open NASDAQ trades with EOD flatten, failed-breakout stop, and runner trail."""

    def __init__(self, config: NasdaqTradeManagerConfig | None = None) -> None:
        self.config = config or NasdaqTradeManagerConfig()
        self.base_manager = ActiveTradeManager(self.config.base)
        self._peak_r: dict[int, float] = {}

    def register_position(self, ticket: int, initial_risk_price: float) -> None:
        self.base_manager.register_position(ticket, initial_risk_price)
        self._peak_r[ticket] = 0.0

    def mark_partial_taken(self, ticket: int) -> None:
        self.base_manager.mark_partial_taken(ticket)

    def forget_closed_tickets(self, active_tickets: set[int]) -> None:
        self.base_manager.forget_closed_tickets(active_tickets)
        for stale in set(self._peak_r) - active_tickets:
            self._peak_r.pop(stale, None)

    def evaluate(
        self,
        position: ManagedPosition,
        *,
        now: datetime,
        m5_atr: float,
        session_vwap: float | None = None,
        opening_range: OpeningRange | None = None,
        m5_ema9: float | None = None,
        m15_direction: Direction | None = None,
        news_decision: NewsDecision | None = None,
        flash_shock_adverse: bool = False,
        chandelier_anchor: float | None = None,
    ) -> TradeManagementAction:
        cfg = self.config
        utc_now = now.astimezone(UTC)
        ny_now = to_new_york_time(utc_now)

        # 1. Highest-priority: USD High-Impact News Emergency Exit
        if (
            cfg.base.exit_on_high_impact_news
            and news_decision is not None
            and news_decision.action == NewsAction.EXIT_OPEN_TRADES
        ):
            return TradeManagementAction(
                action=ManagementActionType.CLOSE_FULL,
                ticket=position.ticket,
                reason=f"usd_high_impact_news_exit: {news_decision.reason}",
            )

        # 2. Flash-Volatility Adverse Shock Exit
        if cfg.base.exit_on_flash_shock and flash_shock_adverse:
            return TradeManagementAction(
                action=ManagementActionType.CLOSE_FULL,
                ticket=position.ticket,
                reason="nasdaq_flash_shock_exit",
            )

        # 3. Mandatory End-of-Day NY Cash Close Flatten (15:50 ET -> zero overnight gap risk)
        if cfg.enable_eod_flatten and (ny_now.hour, ny_now.minute) >= (
            cfg.eod_flatten_hour_et,
            cfg.eod_flatten_minute_et,
        ):
            return TradeManagementAction(
                action=ManagementActionType.CLOSE_FULL,
                ticket=position.ticket,
                reason=f"ny_eod_flatten ({ny_now.strftime('%H:%M %Z')})",
            )

        # Track peak unrealized R-multiple
        init_r = position.initial_risk_price or (
            abs(position.entry_price - position.current_sl)
            if position.current_sl > 0
            else (1.5 * m5_atr if m5_atr > 0 else 0.0)
        )
        mark = position.bid if position.direction == Direction.BULLISH else position.ask
        gain = (
            mark - position.entry_price
            if position.direction == Direction.BULLISH
            else position.entry_price - mark
        )
        r_mult = (gain / init_r) if init_r > 1e-9 else 0.0
        peak_r = max(self._peak_r.get(position.ticket, 0.0), r_mult)
        self._peak_r[position.ticket] = peak_r

        # 4. NQ Failed-Breakout Time Stop (20+ min open, never reached +0.5R, back across VWAP/OR)
        held_min = (utc_now - position.opened_at.astimezone(UTC)).total_seconds() / 60.0
        if (
            cfg.enable_failed_breakout_stop
            and held_min >= cfg.failed_breakout_minutes
            and peak_r < cfg.failed_breakout_max_r
            and r_mult < 0.0
        ):
            vwap_failed = session_vwap is not None and (
                (position.direction == Direction.BULLISH and mark < session_vwap)
                or (position.direction == Direction.BEARISH and mark > session_vwap)
            )
            or_failed = opening_range is not None and (
                (position.direction == Direction.BULLISH and mark < opening_range.midpoint)
                or (position.direction == Direction.BEARISH and mark > opening_range.midpoint)
            )
            if vwap_failed or or_failed:
                return TradeManagementAction(
                    action=ManagementActionType.CLOSE_FULL,
                    ticket=position.ticket,
                    reason=f"failed_breakout_time_stop ({held_min:.0f}m, {r_mult:+.2f}R)",
                )

        # 5. Delegate BE, Partial Close, M15 Reversal, and Adaptive Trail to ActiveTradeManager
        base_action = self.base_manager.evaluate(
            position,
            now=now,
            m5_atr=m5_atr,
            m15_direction=m15_direction,
            news_decision=news_decision,
            flash_shock_adverse=flash_shock_adverse,
            chandelier_anchor=chandelier_anchor,
        )

        # 6. Runner Enhancement: When trailing at +1.5R+, tighten behind M5 EMA(9) if better
        if (
            base_action.action == ManagementActionType.HOLD
            and m5_ema9 is not None
            and r_mult >= 1.50
            and m5_atr > 0
        ):
            ema_trail = round(
                m5_ema9 - 0.30 * m5_atr
                if position.direction == Direction.BULLISH
                else m5_ema9 + 0.30 * m5_atr,
                position.digits,
            )
            min_step = max(0.15 * m5_atr, position.point * 2)
            min_pts = max(position.stops_level_points, position.freeze_level_points, 2)
            min_dist = min_pts * position.point
            if position.direction == Direction.BULLISH:
                if (
                    ema_trail >= position.current_sl + min_step
                    and ema_trail < position.bid - min_dist
                ):
                    return TradeManagementAction(
                        action=ManagementActionType.MOVE_SL,
                        ticket=position.ticket,
                        reason=f"m5_ema9_runner_trail ({r_mult:+.2f}R)",
                        new_sl=ema_trail,
                        new_tp=position.current_tp if position.current_tp > 0 else None,
                    )
            else:
                if (
                    (position.current_sl <= 0 or ema_trail <= position.current_sl - min_step)
                    and ema_trail > position.ask + min_dist
                ):
                    return TradeManagementAction(
                        action=ManagementActionType.MOVE_SL,
                        ticket=position.ticket,
                        reason=f"m5_ema9_runner_trail ({r_mult:+.2f}R)",
                        new_sl=ema_trail,
                        new_tp=position.current_tp if position.current_tp > 0 else None,
                    )

        return base_action
