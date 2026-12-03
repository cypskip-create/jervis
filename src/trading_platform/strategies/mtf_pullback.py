"""Multi-Timeframe Trend Pullback & Momentum Resumption strategy (Forex & Gold).

Analyzes H1 (macro trend & ADX strength) and M15 (intermediate trend & ATR
volatility regime), then executes on completed M5 bars when price pulls back
into the dynamic EMA(20) value zone, shows short-term RSI exhaustion, and
confirms resumption with engulfing, pin-bar rejection, or displacement close.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from math import isfinite
from uuid import NAMESPACE_URL, uuid5

from ..domain import StrategyDecision, TradeProposal
from ..market_structure import Candle, Direction

# ---------------------------------------------------------------------------
# Pure, deterministic technical indicators (MT5-compatible Wilder smoothing)
# ---------------------------------------------------------------------------


def ema_series(values: Sequence[float], period: int) -> list[float]:
    """Compute an Exponential Moving Average series matching MT5 MODE_EMA."""
    if period < 1:
        raise ValueError("EMA period must be >= 1")
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [float(values[0])]
    current = out[0]
    for value in values[1:]:
        current = alpha * float(value) + (1.0 - alpha) * current
        out.append(current)
    return out


def sma(values: Sequence[float], period: int) -> float:
    """Return the Simple Moving Average of the trailing `period` values."""
    if period < 1 or len(values) < period:
        raise ValueError("not enough values for SMA")
    window = values[-period:]
    return sum(window) / float(period)


def true_range_series(candles: Sequence[Candle]) -> list[float]:
    """Compute True Range for each candle (index 0 uses high - low)."""
    if not candles:
        return []
    out = [candles[0].high - candles[0].low]
    for idx in range(1, len(candles)):
        prev_close = candles[idx - 1].close
        bar = candles[idx]
        tr = max(bar.high - bar.low, abs(bar.high - prev_close), abs(bar.low - prev_close))
        out.append(tr)
    return out


def wilder_atr_series(candles: Sequence[Candle], period: int = 14) -> list[float]:
    """Compute Wilder's smoothed ATR series (matches MT5 iATR)."""
    if period < 1:
        raise ValueError("ATR period must be >= 1")
    tr = true_range_series(candles)
    if len(tr) < period:
        return []
    first = sum(tr[:period]) / float(period)
    out = [0.0] * (period - 1) + [first]
    current = first
    for value in tr[period:]:
        current = ((current * (period - 1)) + value) / float(period)
        out.append(current)
    return out


def wilder_rsi_series(closes: Sequence[float], period: int = 14) -> list[float]:
    """Compute Wilder's RSI series (matches MT5 iRSI)."""
    if period < 1:
        raise ValueError("RSI period must be >= 1")
    if len(closes) <= period:
        return []
    gains: list[float] = []
    losses: list[float] = []
    for idx in range(1, len(closes)):
        delta = closes[idx] - closes[idx - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
    avg_gain = sum(gains[:period]) / float(period)
    avg_loss = sum(losses[:period]) / float(period)

    def _rsi_value(gain: float, loss: float) -> float:
        if loss <= 1e-12:
            return 100.0 if gain > 1e-12 else 50.0
        rs = gain / loss
        return 100.0 - (100.0 / (1.0 + rs))

    out = [50.0] * period + [_rsi_value(avg_gain, avg_loss)]
    for gain, loss in zip(gains[period:], losses[period:], strict=True):
        avg_gain = ((avg_gain * (period - 1)) + gain) / float(period)
        avg_loss = ((avg_loss * (period - 1)) + loss) / float(period)
        out.append(_rsi_value(avg_gain, avg_loss))
    return out


@dataclass(frozen=True, slots=True)
class ADXPoint:
    adx: float
    plus_di: float
    minus_di: float


def wilder_adx_series(candles: Sequence[Candle], period: int = 14) -> list[ADXPoint]:
    """Compute Wilder's ADX, +DI, and -DI series."""
    if period < 1:
        raise ValueError("ADX period must be >= 1")
    if len(candles) < period * 2:
        return []
    tr_list: list[float] = []
    plus_dm_list: list[float] = []
    minus_dm_list: list[float] = []
    for idx in range(1, len(candles)):
        cur = candles[idx]
        prev = candles[idx - 1]
        up_move = cur.high - prev.high
        down_move = prev.low - cur.low
        plus_dm = up_move if (up_move > down_move and up_move > 0.0) else 0.0
        minus_dm = down_move if (down_move > up_move and down_move > 0.0) else 0.0
        tr = max(cur.high - cur.low, abs(cur.high - prev.close), abs(cur.low - prev.close))
        tr_list.append(tr)
        plus_dm_list.append(plus_dm)
        minus_dm_list.append(minus_dm)

    sm_tr = sum(tr_list[:period])
    sm_plus = sum(plus_dm_list[:period])
    sm_minus = sum(minus_dm_list[:period])

    dx_values: list[float] = []
    di_pairs: list[tuple[float, float]] = []

    def _calc_di(tr_s: float, p_s: float, m_s: float) -> tuple[float, float, float]:
        if tr_s <= 1e-12:
            return 0.0, 0.0, 0.0
        p_di = 100.0 * p_s / tr_s
        m_di = 100.0 * m_s / tr_s
        denom = p_di + m_di
        dx = 100.0 * abs(p_di - m_di) / denom if denom > 1e-12 else 0.0
        return p_di, m_di, dx

    p_di, m_di, dx = _calc_di(sm_tr, sm_plus, sm_minus)
    di_pairs.append((p_di, m_di))
    dx_values.append(dx)

    for idx in range(period, len(tr_list)):
        sm_tr = sm_tr - (sm_tr / period) + tr_list[idx]
        sm_plus = sm_plus - (sm_plus / period) + plus_dm_list[idx]
        sm_minus = sm_minus - (sm_minus / period) + minus_dm_list[idx]
        p_di, m_di, dx = _calc_di(sm_tr, sm_plus, sm_minus)
        di_pairs.append((p_di, m_di))
        dx_values.append(dx)

    if len(dx_values) < period:
        return []
    adx = sum(dx_values[:period]) / float(period)
    # Pad leading indices so index aligns 1-to-1 with input candles
    pad_len = len(candles) - (len(dx_values) - period + 1)
    out = [ADXPoint(0.0, 0.0, 0.0)] * pad_len
    first_p, first_m = di_pairs[period - 1]
    out.append(ADXPoint(adx, first_p, first_m))
    for idx in range(period, len(dx_values)):
        adx = ((adx * (period - 1)) + dx_values[idx]) / float(period)
        p_di, m_di = di_pairs[idx]
        out.append(ADXPoint(adx, p_di, m_di))
    return out


# ---------------------------------------------------------------------------
# Strategy Configuration & Asset Profiles
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AssetStrategyProfile:
    """Volatility-calibrated execution parameters per instrument group."""

    name: str
    min_adx: float = 22.0
    min_sl_atr: float = 1.3
    max_sl_atr: float = 2.6
    min_sl_pips: float = 8.0
    min_sl_price: float | None = None
    swing_sl_buffer_atr: float = 0.4
    target_rr: Decimal = Decimal("2.0")
    max_spread_pips: float = 2.5
    max_spread_price: float | None = None
    max_spread_atr_ratio: float = 0.25
    trail_atr_multiplier: float = 1.25


FOREX_MAJOR_PROFILE = AssetStrategyProfile(
    name="forex_major",
    min_adx=22.0,
    min_sl_atr=1.3,
    max_sl_atr=3.0,
    min_sl_pips=6.0,
    swing_sl_buffer_atr=0.40,
    target_rr=Decimal("2.0"),
    max_spread_pips=2.5,
    max_spread_atr_ratio=0.25,
    trail_atr_multiplier=1.20,
)

FOREX_JPY_CROSS_PROFILE = AssetStrategyProfile(
    name="forex_jpy_cross",
    min_adx=22.0,
    min_sl_atr=1.6,
    max_sl_atr=3.4,
    min_sl_pips=10.0,
    swing_sl_buffer_atr=0.50,
    target_rr=Decimal("2.0"),
    max_spread_pips=3.5,
    max_spread_atr_ratio=0.25,
    trail_atr_multiplier=1.40,
)

GOLD_PROFILE = AssetStrategyProfile(
    name="gold",
    min_adx=22.0,
    min_sl_atr=1.8,
    max_sl_atr=3.6,
    min_sl_pips=20.0,
    min_sl_price=2.00,
    swing_sl_buffer_atr=0.50,
    target_rr=Decimal("2.2"),
    max_spread_pips=60.0,
    max_spread_price=0.65,
    max_spread_atr_ratio=0.25,
    trail_atr_multiplier=1.50,
)


def profile_for_symbol(canonical_symbol: str) -> AssetStrategyProfile:
    """Return the calibrated parameter profile for a canonical FX or Gold symbol."""
    sym = canonical_symbol.upper()
    if "XAU" in sym or "GOLD" in sym:
        return GOLD_PROFILE
    if sym in {"GBPJPY", "EURJPY", "AUDJPY", "CADJPY", "NZDJPY"}:
        return FOREX_JPY_CROSS_PROFILE
    return FOREX_MAJOR_PROFILE


def pip_size_for_symbol(canonical_symbol: str, digits: int | None = None) -> float:
    """Return standard pip size in price units for FX/Gold."""
    sym = canonical_symbol.upper()
    if "XAU" in sym or "GOLD" in sym:
        return 0.10
    if sym.endswith("JPY"):
        return 0.01
    if digits is not None and digits in {2, 3}:
        return 0.01
    return 0.0001


@dataclass(frozen=True, slots=True)
class MTFStrategyConfig:
    """Tunable parameters for the H1/M15 -> M5 Trend Pullback strategy."""

    h1_fast_ema: int = 50
    h1_slow_ema: int = 200
    h1_adx_period: int = 14
    h1_atr_period: int = 14
    h1_slope_lookback: int = 3
    min_h1_ema_sep_atr: float = 0.25
    max_h1_extension_atr: float = 4.0
    m15_fast_ema: int = 20
    m15_slow_ema: int = 50
    m15_atr_period: int = 14
    m15_atr_sma_period: int = 20
    m15_min_atr_ratio: float = 0.55
    m5_fast_ema: int = 20
    m5_slow_ema: int = 50
    m5_rsi_period: int = 14
    m5_atr_period: int = 14
    pullback_lookback_bars: int = 4
    pullback_zone_atr: float = 0.35
    max_ema20_chase_atr: float = 1.25
    max_breakdown_atr: float = 0.50
    max_spike_bar_atr: float = 2.80
    min_confirm_bar_atr: float = 0.50
    min_confirm_body_atr: float = 0.30
    min_pin_wick_atr: float = 0.35
    long_rsi_pullback_max: float = 48.0
    long_rsi_resume_min: float = 42.0
    long_rsi_resume_max: float = 68.0
    short_rsi_pullback_min: float = 52.0
    short_rsi_resume_min: float = 32.0
    short_rsi_resume_max: float = 58.0
    swing_lookback_bars: int = 8
    require_m5_ema_alignment: bool = True
    reject_overextended_sl: bool = True
    min_key_level_room_r: float = 1.0
    key_level_break_atr: float = 0.15
    enable_session_filter: bool = True
    use_auto_dst_session: bool = True
    session_start_hour_utc: int = 6
    session_end_hour_utc: int = 18
    friday_cutoff_hour_utc: int = 18
    signal_ttl_seconds: int = 120

    def __post_init__(self) -> None:
        if self.h1_fast_ema >= self.h1_slow_ema:
            raise ValueError("h1_fast_ema must be < h1_slow_ema")
        if self.m15_fast_ema >= self.m15_slow_ema:
            raise ValueError("m15_fast_ema must be < m15_slow_ema")
        if self.m5_fast_ema >= self.m5_slow_ema:
            raise ValueError("m5_fast_ema must be < m5_slow_ema")
        if self.signal_ttl_seconds < 10:
            raise ValueError("signal_ttl_seconds must be >= 10")


@dataclass(frozen=True, slots=True)
class MTFMarketSnapshot:
    """Completed multi-timeframe OHLC history plus current quote for one symbol."""

    symbol: str
    asset_class: str
    timestamp: datetime
    bid: float
    ask: float
    h1_candles: tuple[Candle, ...]
    m15_candles: tuple[Candle, ...]
    m5_candles: tuple[Candle, ...]
    digits: int = 5
    prev_day_high: float | None = None
    prev_day_low: float | None = None

    def __post_init__(self) -> None:
        if not self.symbol.strip() or not self.asset_class.strip():
            raise ValueError("symbol and asset_class must not be blank")
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must be timezone-aware")
        if not isfinite(self.bid) or not isfinite(self.ask) or self.bid <= 0 or self.ask < self.bid:
            raise ValueError("invalid bid/ask quote")


# ---------------------------------------------------------------------------
# Price-Action Confirmation Helpers
# ---------------------------------------------------------------------------


def detect_entry_confirmation(
    current: Candle,
    previous: Candle,
    direction: Direction,
    *,
    atr: float = 0.0,
    min_range_atr: float = 0.50,
    min_body_atr: float = 0.30,
    min_wick_atr: float = 0.35,
) -> str | None:
    """Return the confirmation pattern name if the closed M5 candle confirms entry."""
    bar_range = current.high - current.low
    if bar_range <= 1e-12:
        return None
    if atr > 0.0 and bar_range < min_range_atr * atr:
        return None
    body = abs(current.close - current.open)
    close_loc = (current.close - current.low) / bar_range
    prev_body_low, prev_body_high = sorted((previous.open, previous.close))
    cur_body_low, cur_body_high = sorted((current.open, current.close))

    if direction == Direction.BULLISH:
        is_bull_bar = current.close > current.open
        # 1. Bullish engulfing
        if (
            is_bull_bar
            and previous.close <= previous.open
            and cur_body_low <= prev_body_low
            and cur_body_high >= prev_body_high
            and close_loc >= 0.60
            and (atr <= 0.0 or body >= min_body_atr * atr)
        ):
            return "bullish_engulfing"
        # 2. Bullish rejection pin bar (liquidity wick)
        lower_wick = min(current.open, current.close) - current.low
        effective_body = max(body, bar_range * 0.05)
        if (
            lower_wick >= 1.4 * effective_body
            and close_loc >= 0.65
            and (atr <= 0.0 or lower_wick >= min_wick_atr * atr)
        ):
            return "bullish_rejection_pin"
        # 3. Bullish displacement / micro-breakout close
        if (
            is_bull_bar
            and current.close > previous.high
            and (body / bar_range) >= 0.50
            and close_loc >= 0.70
            and (atr <= 0.0 or body >= min_body_atr * atr)
        ):
            return "bullish_displacement"
        return None

    # Bearish confirmation
    is_bear_bar = current.close < current.open
    if (
        is_bear_bar
        and previous.close >= previous.open
        and cur_body_low <= prev_body_low
        and cur_body_high >= prev_body_high
        and close_loc <= 0.40
        and (atr <= 0.0 or body >= min_body_atr * atr)
    ):
        return "bearish_engulfing"
    upper_wick = current.high - max(current.open, current.close)
    effective_body = max(body, bar_range * 0.05)
    if (
        upper_wick >= 1.4 * effective_body
        and close_loc <= 0.35
        and (atr <= 0.0 or upper_wick >= min_wick_atr * atr)
    ):
        return "bearish_rejection_pin"
    if (
        is_bear_bar
        and current.close < previous.low
        and (body / bar_range) >= 0.50
        and close_loc <= 0.30
        and (atr <= 0.0 or body >= min_body_atr * atr)
    ):
        return "bearish_displacement"
    return None


def _nth_sunday_date(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    days_to_sunday = (6 - first.weekday()) % 7
    return first + timedelta(days=days_to_sunday + (n - 1) * 7)


def _last_sunday_date(year: int, month: int) -> date:
    next_month = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    last_day = next_month - timedelta(days=1)
    days_since_sunday = (last_day.weekday() + 1) % 7
    return last_day - timedelta(days=days_since_sunday)


def is_uk_dst(utc_dt: datetime) -> bool:
    """Return True if `utc_dt` falls inside UK British Summer Time (BST = UTC+1)."""
    dt = utc_dt.astimezone(UTC)
    start_day = _last_sunday_date(dt.year, 3)
    end_day = _last_sunday_date(dt.year, 10)
    dst_start = datetime(start_day.year, start_day.month, start_day.day, 1, 0, tzinfo=UTC)
    dst_end = datetime(end_day.year, end_day.month, end_day.day, 1, 0, tzinfo=UTC)
    return dst_start <= dt < dst_end


def _is_us_dst(utc_dt: datetime) -> bool:
    dt = utc_dt.astimezone(UTC)
    start_day = _nth_sunday_date(dt.year, 3, 2)
    end_day = _nth_sunday_date(dt.year, 11, 1)
    dst_start = datetime(start_day.year, start_day.month, start_day.day, 7, 0, tzinfo=UTC)
    dst_end = datetime(end_day.year, end_day.month, end_day.day, 6, 0, tzinfo=UTC)
    return dst_start <= dt < dst_end


def active_session_hours_utc(timestamp: datetime, config: MTFStrategyConfig) -> tuple[int, int]:
    """Return (start_hour_utc, end_hour_utc) for London/NY session (auto-DST or manual)."""
    if not config.use_auto_dst_session:
        return config.session_start_hour_utc, config.session_end_hour_utc
    utc_dt = timestamp.astimezone(UTC)
    # 07:00 London local (08:00 Frankfurt open -> ready right at London open)
    start_utc = 6 if is_uk_dst(utc_dt) else 7
    # 13:00 New York local (17:00 UTC summer / 18:00 UTC winter)
    end_utc = 17 if _is_us_dst(utc_dt) else 18
    return start_utc, end_utc


def is_in_active_session(timestamp: datetime, config: MTFStrategyConfig) -> tuple[bool, str]:
    """Return whether timestamp falls inside the active London/NY liquidity window."""
    if not config.enable_session_filter:
        return True, "session_filter_disabled"
    utc_dt = timestamp.astimezone(UTC)
    weekday = utc_dt.weekday()  # 0=Mon .. 6=Sun
    if weekday >= 5:
        return False, "weekend_market_closed"
    if weekday == 4 and utc_dt.hour >= config.friday_cutoff_hour_utc:
        return False, "friday_cutoff_active"
    start_utc, end_utc = active_session_hours_utc(utc_dt, config)
    if start_utc <= utc_dt.hour < end_utc:
        return True, f"active_london_ny_session_{start_utc:02d}_{end_utc:02d}_utc"
    return False, f"outside_active_session_utc_{utc_dt.hour:02d}"


def check_m15_trend_direction(
    m15_candles: Sequence[Candle],
    fast_period: int = 20,
    slow_period: int = 50,
) -> Direction | None:
    """Evaluate intermediate M15 trend direction (also used by TradeManager for trend flips)."""
    if len(m15_candles) < slow_period + 2:
        return None
    closes = [c.close for c in m15_candles]
    fast = ema_series(closes, fast_period)[-1]
    slow = ema_series(closes, slow_period)[-1]
    last_close = closes[-1]
    if fast > slow and last_close > slow:
        return Direction.BULLISH
    if fast < slow and last_close < slow:
        return Direction.BEARISH
    return None


# ---------------------------------------------------------------------------
# Main Strategy Engine
# ---------------------------------------------------------------------------


class MTFTrendPullbackStrategy:
    """Quantitative H1/M15 -> M5 Trend Pullback & Momentum Resumption engine."""

    key = "mtf_trend_pullback"
    version = "mtf_trend_pullback_v2.1.0"

    def __init__(self, config: MTFStrategyConfig | None = None) -> None:
        self.config = config or MTFStrategyConfig()

    def analyze(
        self,
        snapshot: MTFMarketSnapshot,
        *,
        profile_override: AssetStrategyProfile | None = None,
    ) -> StrategyDecision:
        """Analyze completed H1, M15, and M5 bars and emit an optional TradeProposal."""
        cfg = self.config
        profile = profile_override or profile_for_symbol(snapshot.symbol)

        # 1. Session liquidity check (auto-DST London/NY window)
        in_session, session_reason = is_in_active_session(snapshot.timestamp, cfg)
        if not in_session:
            return StrategyDecision(
                state="SESSION_BLOCKED",
                reasons=(session_reason,),
                evidence={"profile": profile.name, "session": session_reason},
            )

        # 2. Sufficient bar history check
        min_h1 = max(cfg.h1_slow_ema + cfg.h1_slope_lookback, cfg.h1_adx_period * 2 + 5)
        min_m15 = max(cfg.m15_slow_ema + 5, cfg.m15_atr_period + cfg.m15_atr_sma_period + 2)
        min_m5 = max(cfg.m5_slow_ema + 5, cfg.m5_rsi_period + cfg.pullback_lookback_bars + 2)
        if (
            len(snapshot.h1_candles) < min_h1
            or len(snapshot.m15_candles) < min_m15
            or len(snapshot.m5_candles) < min_m5
        ):
            return StrategyDecision(
                state="WARMING_UP",
                reasons=("insufficient multi-timeframe bar history",),
                evidence={
                    "h1_bars": len(snapshot.h1_candles),
                    "m15_bars": len(snapshot.m15_candles),
                    "m5_bars": len(snapshot.m5_candles),
                },
            )

        # 3. H1 Macro Trend, ADX Strength, EMA Separation & Overextension Filter
        h1_closes = [c.close for c in snapshot.h1_candles]
        h1_ema_fast = ema_series(h1_closes, cfg.h1_fast_ema)
        h1_ema_slow = ema_series(h1_closes, cfg.h1_slow_ema)
        h1_adx_series = wilder_adx_series(snapshot.h1_candles, cfg.h1_adx_period)
        h1_atr_series = wilder_atr_series(snapshot.h1_candles, cfg.h1_atr_period)
        if not h1_adx_series or not h1_atr_series:
            return StrategyDecision("WARMING_UP", ("H1 ADX/ATR unavailable",))

        h1_close = h1_closes[-1]
        h1_fast_now = h1_ema_fast[-1]
        h1_fast_prev = h1_ema_fast[-1 - cfg.h1_slope_lookback]
        h1_slow_now = h1_ema_slow[-1]
        h1_adx = h1_adx_series[-1]
        h1_atr = h1_atr_series[-1]

        direction: Direction | None = None
        if (
            h1_close > h1_fast_now > h1_slow_now
            and h1_fast_now > h1_fast_prev
            and h1_adx.adx >= profile.min_adx
            and h1_adx.plus_di > h1_adx.minus_di
        ):
            direction = Direction.BULLISH
        elif (
            h1_close < h1_fast_now < h1_slow_now
            and h1_fast_now < h1_fast_prev
            and h1_adx.adx >= profile.min_adx
            and h1_adx.minus_di > h1_adx.plus_di
        ):
            direction = Direction.BEARISH

        evidence: dict[str, object] = {
            "profile": profile.name,
            "h1_close": round(h1_close, snapshot.digits),
            "h1_ema50": round(h1_fast_now, snapshot.digits),
            "h1_ema200": round(h1_slow_now, snapshot.digits),
            "h1_adx": round(h1_adx.adx, 2),
            "h1_plus_di": round(h1_adx.plus_di, 2),
            "h1_minus_di": round(h1_adx.minus_di, 2),
            "h1_atr": round(h1_atr, snapshot.digits + 1),
            "h1_bias": direction.value if direction else "neutral",
        }

        if direction is None:
            return StrategyDecision(
                state="NO_H1_TREND",
                reasons=("H1 macro trend or ADX strength filter not aligned",),
                evidence=evidence,
            )

        if h1_atr > 1e-12:
            if abs(h1_fast_now - h1_slow_now) < cfg.min_h1_ema_sep_atr * h1_atr:
                return StrategyDecision(
                    state="H1_COMPRESSED",
                    reasons=("H1 EMA(50)/EMA(200) separation too narrow (range crossover guard)",),
                    evidence=evidence,
                )
            if abs(h1_close - h1_fast_now) > cfg.max_h1_extension_atr * h1_atr:
                return StrategyDecision(
                    state="H1_OVEREXTENDED",
                    reasons=("H1 close is overextended from H1 EMA(50) (exhaustion guard)",),
                    evidence=evidence,
                )

        # 4. M15 Intermediate Alignment & ATR Volatility Regime
        m15_dir = check_m15_trend_direction(
            snapshot.m15_candles, cfg.m15_fast_ema, cfg.m15_slow_ema
        )
        m15_atr_list = wilder_atr_series(snapshot.m15_candles, cfg.m15_atr_period)
        m15_atr_now = m15_atr_list[-1]
        m15_atr_avg = sma(m15_atr_list, cfg.m15_atr_sma_period)
        atr_ratio = (m15_atr_now / m15_atr_avg) if m15_atr_avg > 1e-12 else 0.0
        evidence["m15_bias"] = m15_dir.value if m15_dir else "neutral"
        evidence["m15_atr_ratio"] = round(atr_ratio, 3)

        if m15_dir != direction:
            return StrategyDecision(
                state="M15_MISALIGNED",
                reasons=("M15 intermediate trend is not aligned with H1 bias",),
                evidence=evidence,
            )
        if atr_ratio < cfg.m15_min_atr_ratio:
            return StrategyDecision(
                state="LOW_VOLATILITY",
                reasons=("M15 volatility is compressed below healthy threshold",),
                evidence=evidence,
            )

        # 5. M5 Execution Indicators & Spread / Spike Gates
        m5_candles = snapshot.m5_candles
        m5_closes = [c.close for c in m5_candles]
        m5_ema_fast = ema_series(m5_closes, cfg.m5_fast_ema)
        m5_ema_slow = ema_series(m5_closes, cfg.m5_slow_ema)
        m5_rsi = wilder_rsi_series(m5_closes, cfg.m5_rsi_period)
        m5_atr_list = wilder_atr_series(m5_candles, cfg.m5_atr_period)

        m5_atr = m5_atr_list[-1]
        if m5_atr <= 1e-12:
            return StrategyDecision("LOW_VOLATILITY", ("M5 ATR is zero",), evidence=evidence)

        spread = snapshot.ask - snapshot.bid
        pip = pip_size_for_symbol(snapshot.symbol, snapshot.digits)
        spread_pips = spread / pip
        spread_atr_ratio = spread / m5_atr
        evidence["m5_atr"] = round(m5_atr, snapshot.digits + 1)
        evidence["spread_pips"] = round(spread_pips, 2)
        evidence["spread_atr_ratio"] = round(spread_atr_ratio, 3)

        max_spread_exceeded = (
            (profile.max_spread_price is not None and spread > profile.max_spread_price)
            or (profile.max_spread_price is None and spread_pips > profile.max_spread_pips)
            or spread_atr_ratio > profile.max_spread_atr_ratio
        )
        if max_spread_exceeded:
            return StrategyDecision(
                state="SPREAD_BLOCKED",
                reasons=("spread exceeds symbol or ATR cost threshold",),
                evidence=evidence,
            )

        cur_bar = m5_candles[-1]
        prev_bar = m5_candles[-2]
        if (cur_bar.high - cur_bar.low) > cfg.max_spike_bar_atr * m5_atr:
            return StrategyDecision(
                state="SPIKE_BLOCKED",
                reasons=("abnormal M5 volatility spike bar detected",),
                evidence=evidence,
            )

        # 6. M5 Alignment, Pullback Value Zone + EMA(20) Reclaim/Anti-Chase + RSI
        fast_now = m5_ema_fast[-1]
        fast_prev = m5_ema_fast[-2]
        slow_now = m5_ema_slow[-1]
        rsi_now = m5_rsi[-1]
        rsi_prev = m5_rsi[-2]
        recent_bars = m5_candles[-cfg.pullback_lookback_bars :]
        recent_fast = m5_ema_fast[-cfg.pullback_lookback_bars :]
        recent_rsi = m5_rsi[-cfg.pullback_lookback_bars :]
        evidence["m5_ema20"] = round(fast_now, snapshot.digits)
        evidence["m5_ema50"] = round(slow_now, snapshot.digits)
        evidence["m5_rsi"] = round(rsi_now, 2)

        if cfg.require_m5_ema_alignment:
            m5_aligned = (
                (fast_now > slow_now and fast_now > fast_prev)
                if direction == Direction.BULLISH
                else (fast_now < slow_now and fast_now < fast_prev)
            )
            if not m5_aligned:
                return StrategyDecision(
                    state="M5_EMA_MISALIGNED",
                    reasons=("M5 EMA(20) slope/order unaligned with trend (V-reversal guard)",),
                    evidence=evidence,
                )

        if direction == Direction.BULLISH:
            touched_value_zone = any(
                bar.low <= ema_val + cfg.pullback_zone_atr * m5_atr
                for bar, ema_val in zip(recent_bars, recent_fast, strict=True)
            )
            reclaimed_and_near = (
                cur_bar.close > fast_now
                and cur_bar.close > slow_now
                and (cur_bar.close - fast_now) <= cfg.max_ema20_chase_atr * m5_atr
            )
            rsi_pulled_back = min(recent_rsi) <= cfg.long_rsi_pullback_max
            rsi_resuming = (
                rsi_now > rsi_prev
                and cfg.long_rsi_resume_min <= rsi_now <= cfg.long_rsi_resume_max
            )
        else:
            touched_value_zone = any(
                bar.high >= ema_val - cfg.pullback_zone_atr * m5_atr
                for bar, ema_val in zip(recent_bars, recent_fast, strict=True)
            )
            reclaimed_and_near = (
                cur_bar.close < fast_now
                and cur_bar.close < slow_now
                and (fast_now - cur_bar.close) <= cfg.max_ema20_chase_atr * m5_atr
            )
            rsi_pulled_back = max(recent_rsi) >= cfg.short_rsi_pullback_min
            rsi_resuming = (
                rsi_now < rsi_prev
                and cfg.short_rsi_resume_min <= rsi_now <= cfg.short_rsi_resume_max
            )

        if not (touched_value_zone and reclaimed_and_near):
            return StrategyDecision(
                state="WAIT_PULLBACK",
                reasons=("waiting for M5 value-zone pullback & non-extended EMA(20) reclaim",),
                evidence=evidence,
            )
        if not (rsi_pulled_back and rsi_resuming):
            return StrategyDecision(
                state="WAIT_MOMENTUM",
                reasons=("waiting for M5 RSI pullback exhaustion and resumption",),
                evidence=evidence,
            )

        # 7. M5 Price-Action Candle Confirmation (with ATR minimum range/body noise filter)
        pattern = detect_entry_confirmation(
            cur_bar,
            prev_bar,
            direction,
            atr=m5_atr,
            min_range_atr=cfg.min_confirm_bar_atr,
            min_body_atr=cfg.min_confirm_body_atr,
            min_wick_atr=cfg.min_pin_wick_atr,
        )
        if pattern is None:
            return StrategyDecision(
                state="WAIT_CONFIRMATION",
                reasons=("waiting for quality engulfing, pin-bar, or displacement close",),
                evidence=evidence,
            )
        evidence["confirmation_pattern"] = pattern

        # 8. Volatility-Calibrated Hard SL (reject overextended stops + enforce min SL floor)
        entry_price = snapshot.ask if direction == Direction.BULLISH else snapshot.bid
        swing_window = m5_candles[-cfg.swing_lookback_bars :]
        if direction == Direction.BULLISH:
            swing_extreme = min(bar.low for bar in swing_window)
            raw_sl_dist = (entry_price - swing_extreme) + profile.swing_sl_buffer_atr * m5_atr
        else:
            swing_extreme = max(bar.high for bar in swing_window)
            raw_sl_dist = (swing_extreme - entry_price) + profile.swing_sl_buffer_atr * m5_atr

        min_dist = profile.min_sl_atr * m5_atr
        max_dist = profile.max_sl_atr * m5_atr
        sl_floor = (
            profile.min_sl_price if profile.min_sl_price is not None else profile.min_sl_pips * pip
        )
        if cfg.reject_overextended_sl and raw_sl_dist > max_dist:
            return StrategyDecision(
                state="OVEREXTENDED_SL",
                reasons=("structural swing stop exceeds max ATR bound (avoid chasing)",),
                evidence=evidence,
            )
        sl_dist = max(min_dist, sl_floor, raw_sl_dist)
        if sl_dist > 5.5 * m5_atr:
            if cfg.reject_overextended_sl:
                return StrategyDecision(
                    state="LOW_VOLATILITY",
                    reasons=("M5 ATR too compressed relative to minimum SL floor",),
                    evidence=evidence,
                )
            sl_dist = max_dist

        # 8b. Key-Level Room-to-Run Guard (avoid buying directly under PDH or selling into PDL)
        if cfg.min_key_level_room_r > 0:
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

        tp_dist = sl_dist * float(profile.target_rr)

        if direction == Direction.BULLISH:
            stop_loss = round(entry_price - sl_dist, snapshot.digits)
            take_profit = round(entry_price + tp_dist, snapshot.digits)
        else:
            stop_loss = round(entry_price + sl_dist, snapshot.digits)
            take_profit = round(entry_price - tp_dist, snapshot.digits)

        entry_dec = Decimal(f"{entry_price:.{snapshot.digits}f}")
        sl_dec = Decimal(f"{stop_loss:.{snapshot.digits}f}")
        tp_dec = Decimal(f"{take_profit:.{snapshot.digits}f}")
        bar_bucket = int(snapshot.timestamp.astimezone(UTC).timestamp() // 300)
        signal_id = str(
            uuid5(
                NAMESPACE_URL,
                f"{self.key}:{snapshot.symbol}:{bar_bucket}:{direction.value}",
            )
        )
        reasons = (
            f"H1 {direction.value} trend aligned (ADX={h1_adx.adx:.1f})",
            f"M15 {direction.value} alignment & healthy volatility (ATR ratio={atr_ratio:.2f})",
            f"M5 value-zone pullback & RSI resumption ({rsi_now:.1f})",
            f"M5 confirmation: {pattern}",
        )
        try:
            proposal = TradeProposal(
                signal_id=signal_id,
                symbol=snapshot.symbol,
                asset_class=snapshot.asset_class,
                strategy_key=self.key,
                strategy_version=self.version,
                setup_id=pattern,
                direction=direction,
                entry=entry_dec,
                stop_loss=sl_dec,
                take_profit=tp_dec,
                generated_at=snapshot.timestamp.astimezone(UTC),
                expires_at=snapshot.timestamp.astimezone(UTC)
                + timedelta(seconds=cfg.signal_ttl_seconds),
                reasons=reasons,
            )
        except ValueError:
            return StrategyDecision(
                state="REJECTED",
                reasons=("computed SL/TP geometry invalid after rounding",),
                evidence=evidence,
            )

        # Composite setup quality score (matches MQL5 candidate ranking)
        chase_cap = cfg.max_ema20_chase_atr * m5_atr
        ema_prox = 1.0 - min(1.0, abs(cur_bar.close - fast_now) / chase_cap)
        spr_eff = 1.0 - min(1.0, spread_atr_ratio / max(profile.max_spread_atr_ratio, 1e-6))
        pat_bonus = 8.0 if "engulfing" in pattern else (6.0 if "displacement" in pattern else 4.0)
        quality_score = min(h1_adx.adx, 50.0) + ema_prox * 20.0 + spr_eff * 15.0 + pat_bonus

        evidence["entry"] = str(proposal.entry)
        evidence["stop_loss"] = str(proposal.stop_loss)
        evidence["take_profit"] = str(proposal.take_profit)
        evidence["reward_risk"] = str(round(proposal.reward_risk, 2))
        evidence["quality_score"] = round(quality_score, 2)
        return StrategyDecision(
            state="PROPOSED",
            reasons=reasons,
            proposal=proposal,
            evidence=evidence,
        )
