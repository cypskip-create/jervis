"""Jarvis Scalper v2.00 — Institutional H1/M15/M5 Anti-Reversal -> M1 BOS & Sweep Scalper.

Mirrors the exact quantitative rules compiled into ``mt5/JarvisScalperEA.mq5``:
1. H1 Macro Bias (Close vs H1 EMA50) + Fast M15 Trend (Close/EMA20/EMA50 + slope + ADX >= 22 + DI).
2. Strict M5 Momentum & Anti-V-Reversal Guard: M5 EMA9/21 aligned & sloping, close on trend side of
   EMA9, latest closed M5 candle NOT a strong counter-trend impulse, M5 ATR health >= 0.60.
3. M1 Micro-Structure Guard: vetoes selling into rising M1 swing lows / buying into falling highs.
4. High-Conviction Directional M1 Trigger Bar ONLY (zero weak doji/wick pins!):
   - Engine A (Liquidity Sweep + Full-Body Engulf): sweeps prior 12-bar M1 extreme & engulfs back.
   - Engine B (Value-Zone Pullback + 3-Bar BOS Displacement): pulls back to EMA9/21/VWAP, breaks
     past prior 3 pullback bars with full-body impulse & RSI(14) trend-side momentum.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from ..domain import StrategyDecision, TradeProposal
from ..market_structure import Candle, Direction
from .mtf_pullback import (
    MTFStrategyConfig,
    ema_series,
    is_in_active_session,
    pip_size_for_symbol,
    wilder_adx_series,
    wilder_atr_series,
    wilder_rsi_series,
)


@dataclass(frozen=True, slots=True)
class ScalperProfile:
    name: str
    min_adx: float = 22.0
    min_sl_atr: float = 1.5
    max_sl_atr: float = 3.4
    min_sl_pips: float = 5.0
    min_sl_price: float | None = None
    swing_buffer_atr: float = 0.45
    target_rr: Decimal = Decimal("1.8")
    max_spread_pips: float = 1.5
    max_spread_price: float | None = None
    max_spread_atr_ratio: float = 0.25


SCALP_FOREX_MAJOR = ScalperProfile(
    name="scalp_forex_major",
    min_adx=22.0,
    min_sl_atr=1.5,
    max_sl_atr=3.4,
    min_sl_pips=5.0,
    swing_buffer_atr=0.45,
    target_rr=Decimal("1.8"),
    max_spread_pips=1.5,
)

SCALP_JPY_CROSS = ScalperProfile(
    name="scalp_jpy_cross",
    min_adx=22.0,
    min_sl_atr=1.7,
    max_sl_atr=3.5,
    min_sl_pips=7.5,
    swing_buffer_atr=0.55,
    target_rr=Decimal("1.8"),
    max_spread_pips=2.5,
)

SCALP_GOLD = ScalperProfile(
    name="scalp_gold",
    min_adx=22.0,
    min_sl_atr=1.8,
    max_sl_atr=3.8,
    min_sl_pips=18.0,
    min_sl_price=1.80,
    swing_buffer_atr=0.55,
    target_rr=Decimal("2.0"),
    max_spread_pips=4.5,
    max_spread_price=0.45,
)


def scalper_profile_for_symbol(symbol: str, asset_class: str = "forex") -> ScalperProfile:
    upper = symbol.upper()
    if asset_class.lower() == "commodity" or "XAU" in upper or "GOLD" in upper:
        return SCALP_GOLD
    if any(upper.startswith(p) for p in ("GBPJPY", "EURJPY", "AUDJPY", "CADJPY", "NZDJPY")):
        return SCALP_JPY_CROSS
    return SCALP_FOREX_MAJOR


@dataclass(frozen=True, slots=True)
class ScalperSnapshot:
    symbol: str
    asset_class: str
    timestamp: datetime
    bid: float
    ask: float
    h1_candles: tuple[Candle, ...]
    m15_candles: tuple[Candle, ...]
    m5_candles: tuple[Candle, ...]
    m1_candles: tuple[Candle, ...]
    session_vwap: float
    digits: int = 5
    prev_day_high: float | None = None
    prev_day_low: float | None = None


class JarvisScalperStrategy:
    """Institutional v2.00 H1/M15/M5 anti-reversal -> M1 BOS & Sweep-Engulf scalper."""

    def __init__(
        self,
        *,
        enable_session_filter: bool = True,
        enable_sweep_engine: bool = True,
        enable_pullback_engine: bool = True,
        enable_key_level_guard: bool = True,
        min_m5_atr_ratio: float = 0.60,
    ) -> None:
        self.enable_session_filter = enable_session_filter
        self.enable_sweep_engine = enable_sweep_engine
        self.enable_pullback_engine = enable_pullback_engine
        self.enable_key_level_guard = enable_key_level_guard
        self.min_m5_atr_ratio = min_m5_atr_ratio

    def analyze(self, snap: ScalperSnapshot) -> StrategyDecision:
        profile = scalper_profile_for_symbol(snap.symbol, snap.asset_class)
        pip = pip_size_for_symbol(snap.symbol, snap.digits)
        evidence: dict[str, Any] = {"profile": profile.name}

        if self.enable_session_filter:
            in_sess, sess_reason = is_in_active_session(snap.timestamp, MTFStrategyConfig())
            if not in_sess:
                return StrategyDecision(
                    state="OFF_SESSION", reasons=(sess_reason,), evidence=evidence
                )

        if (
            len(snap.h1_candles) < 60
            or len(snap.m15_candles) < 70
            or len(snap.m5_candles) < 40
            or len(snap.m1_candles) < 35
        ):
            return StrategyDecision(
                state="INSUFFICIENT_DATA",
                reasons=("need >= 60 H1, 70 M15, 40 M5, and 35 M1 closed candles",),
                evidence=evidence,
            )

        # 1. H1 Macro Bias + Fast M15 Trend
        h1_closes = [c.close for c in snap.h1_candles]
        h1_e50 = ema_series(h1_closes, 50)
        h1_last = snap.h1_candles[-1]

        m15_closes = [c.close for c in snap.m15_candles]
        m15_e20 = ema_series(m15_closes, 20)
        m15_e50 = ema_series(m15_closes, 50)
        m15_adx = wilder_adx_series(snap.m15_candles, 14)
        m15_atr = wilder_atr_series(snap.m15_candles, 14)
        if not m15_adx or not m15_atr:
            return StrategyDecision(state="INSUFFICIENT_DATA", reasons=("M15 indicators warming",))

        m15_last = snap.m15_candles[-1]
        adx_pt = m15_adx[-1]
        m15_atr_now = m15_atr[-1]
        evidence["m15_adx"] = round(adx_pt.adx, 2)

        direction: Direction | None = None
        if (
            h1_last.close > h1_e50[-1]
            and m15_last.close > m15_e20[-1] > m15_e50[-1]
            and m15_e20[-1] > m15_e20[-3]
            and adx_pt.adx >= profile.min_adx
            and adx_pt.plus_di > adx_pt.minus_di
        ):
            direction = Direction.BULLISH
        elif (
            h1_last.close < h1_e50[-1]
            and m15_last.close < m15_e20[-1] < m15_e50[-1]
            and m15_e20[-1] < m15_e20[-3]
            and adx_pt.adx >= profile.min_adx
            and adx_pt.minus_di > adx_pt.plus_di
        ):
            direction = Direction.BEARISH

        if direction is None:
            return StrategyDecision(
                state="NO_TREND",
                reasons=(f"H1/M15 neutral or ADX {adx_pt.adx:.1f} < {profile.min_adx}",),
                evidence=evidence,
            )

        if m15_atr_now > 0.0:
            if abs(m15_e20[-1] - m15_e50[-1]) < 0.15 * m15_atr_now:
                return StrategyDecision(
                    state="M15_COMPRESSED", reasons=("M15 EMAs compressed",), evidence=evidence
                )
            if abs(m15_last.close - m15_e20[-1]) > 3.0 * m15_atr_now:
                return StrategyDecision(
                    state="M15_OVEREXTENDED", reasons=("M15 overextended",), evidence=evidence
                )

        # 2. Strict M5 Momentum & Anti-V-Reversal Guard
        m5_closes = [c.close for c in snap.m5_candles]
        m5_e9 = ema_series(m5_closes, 9)
        m5_e21 = ema_series(m5_closes, 21)
        m5_atr = wilder_atr_series(snap.m5_candles, 14)
        if len(m5_atr) < 20:
            return StrategyDecision(state="INSUFFICIENT_DATA", reasons=("M5 ATR warming",))
        m5_last = snap.m5_candles[-1]
        m5_bull = m5_e9[-1] > m5_e21[-1] and m5_e9[-1] > m5_e9[-2] and m5_last.close > m5_e9[-1]
        m5_bear = m5_e9[-1] < m5_e21[-1] and m5_e9[-1] < m5_e9[-2] and m5_last.close < m5_e9[-1]
        if (direction == Direction.BULLISH and not m5_bull) or (
            direction == Direction.BEARISH and not m5_bear
        ):
            return StrategyDecision(
                state="M5_MISALIGNED",
                reasons=("M5 EMA9/21 slope/close not aligned with H1/M15 bias",),
                evidence=evidence,
            )

        m5_body = m5_last.close - m5_last.open
        if (direction == Direction.BULLISH and m5_body < -0.45 * m5_atr[-1]) or (
            direction == Direction.BEARISH and m5_body > 0.45 * m5_atr[-1]
        ):
            return StrategyDecision(
                state="M5_COUNTER_IMPULSE",
                reasons=("latest M5 bar printed a counter-trend reversal impulse",),
                evidence=evidence,
            )

        m5_atr_avg = sum(m5_atr[-20:]) / 20.0
        if m5_atr_avg <= 0.0 or (m5_atr[-1] / m5_atr_avg) < self.min_m5_atr_ratio:
            return StrategyDecision(
                state="LOW_VOLATILITY", reasons=("M5 volatility compressed",), evidence=evidence
            )

        # 3. M1 Execution Spread, Spike, VWAP & Anti-V-Bottom Structure Guard
        m1_closes = [c.close for c in snap.m1_candles]
        m1_e9 = ema_series(m1_closes, 9)
        m1_e21 = ema_series(m1_closes, 21)
        m1_rsi = wilder_rsi_series(m1_closes, 14)
        m1_atr_vals = wilder_atr_series(snap.m1_candles, 14)
        if len(m1_rsi) < 6 or not m1_atr_vals or m1_atr_vals[-1] <= 0.0:
            return StrategyDecision(state="INSUFFICIENT_DATA", reasons=("M1 indicators warming",))

        atr = m1_atr_vals[-1]
        spread = max(0.0, snap.ask - snap.bid)
        max_spread = (
            profile.max_spread_price
            if profile.max_spread_price is not None
            else profile.max_spread_pips * pip
        )
        if spread > max_spread or (spread / atr) > profile.max_spread_atr_ratio:
            return StrategyDecision(
                state="SPREAD_FILTERED", reasons=("spread too wide",), evidence=evidence
            )

        cur_bar = snap.m1_candles[-1]
        prev_bar = snap.m1_candles[-2]
        rng = cur_bar.high - cur_bar.low
        if rng > 2.8 * atr:
            return StrategyDecision(
                state="SPIKE_SKIPPED", reasons=("M1 spike bar skipped",), evidence=evidence
            )

        vwap = snap.session_vwap
        if (direction == Direction.BULLISH and cur_bar.close <= vwap) or (
            direction == Direction.BEARISH and cur_bar.close >= vwap
        ):
            return StrategyDecision(
                state="VWAP_MISALIGNED", reasons=("wrong side of Session VWAP",), evidence=evidence
            )

        older_m1 = snap.m1_candles[-12:-6]
        newer_m1 = snap.m1_candles[-6:]
        if (
            direction == Direction.BEARISH
            and min(b.low for b in newer_m1) > min(b.low for b in older_m1) + 0.15 * atr
            and cur_bar.close > m1_e21[-1]
        ):
            return StrategyDecision(
                state="M1_REVERSAL_VETO",
                reasons=("M1 higher-low bullish reversal structure",),
                evidence=evidence,
            )
        if (
            direction == Direction.BULLISH
            and max(b.high for b in newer_m1) < max(b.high for b in older_m1) - 0.15 * atr
            and cur_bar.close < m1_e21[-1]
        ):
            return StrategyDecision(
                state="M1_REVERSAL_VETO",
                reasons=("M1 lower-high bearish reversal structure",),
                evidence=evidence,
            )

        # Require genuine directional body dominance (blocks weak doji / noise pins!)
        body = abs(cur_bar.close - cur_bar.open)
        if rng < 0.65 * atr or body < 0.42 * atr or (body / rng) < 0.55:
            return StrategyDecision(
                state="WAIT_IMPULSE",
                reasons=("trigger candle lacks directional body conviction (doji/pin rejected)",),
                evidence=evidence,
            )
        cloc = (cur_bar.close - cur_bar.low) / rng
        strong_dir = (
            (cur_bar.close > cur_bar.open and cloc >= 0.72)
            if direction == Direction.BULLISH
            else (cur_bar.close < cur_bar.open and cloc <= 0.28)
        )
        if not strong_dir:
            return StrategyDecision(
                state="WAIT_IMPULSE", reasons=("close not in extreme 28%",), evidence=evidence
            )

        pattern: str | None = None
        sweep_extreme: float | None = None

        # Engine A: Liquidity Sweep + Full-Body Engulfing Reclaim
        if self.enable_sweep_engine:
            prior_window = snap.m1_candles[-14:-2]
            prior_low = min(b.low for b in prior_window)
            prior_high = max(b.high for b in prior_window)
            if direction == Direction.BULLISH:
                swept = cur_bar.low < prior_low or prev_bar.low < prior_low
                engulfs = (
                    prev_bar.close <= prev_bar.open
                    and cur_bar.close > prev_bar.high
                    and cur_bar.close > prior_low
                    and cur_bar.close > m1_e9[-1]
                    and (cur_bar.close - m1_e9[-1]) <= 1.20 * atr
                )
                if swept and engulfs:
                    pattern = "sweep_engulf"
                    sweep_extreme = min(cur_bar.low, prev_bar.low)
            else:
                swept = cur_bar.high > prior_high or prev_bar.high > prior_high
                engulfs = (
                    prev_bar.close >= prev_bar.open
                    and cur_bar.close < prev_bar.low
                    and cur_bar.close < prior_high
                    and cur_bar.close < m1_e9[-1]
                    and (m1_e9[-1] - cur_bar.close) <= 1.20 * atr
                )
                if swept and engulfs:
                    pattern = "sweep_engulf"
                    sweep_extreme = max(cur_bar.high, prev_bar.high)

        # Engine B: Value-Zone Pullback + 3-Bar Structural BOS Displacement
        if pattern is None and self.enable_pullback_engine:
            m1_aligned = (
                (m1_e9[-1] > m1_e21[-1] and m1_e9[-1] > m1_e9[-2])
                if direction == Direction.BULLISH
                else (m1_e9[-1] < m1_e21[-1] and m1_e9[-1] < m1_e9[-2])
            )
            if m1_aligned:
                recent_bars = snap.m1_candles[-4:]
                recent_e9 = m1_e9[-4:]
                recent_e21 = m1_e21[-4:]
                prev3 = snap.m1_candles[-4:-1]
                if direction == Direction.BULLISH:
                    touched = any(
                        b.low <= max(e9v, vwap) + 0.30 * atr or b.low <= e21v + 0.30 * atr
                        for b, e9v, e21v in zip(recent_bars, recent_e9, recent_e21, strict=True)
                    )
                    bos_ok = (
                        cur_bar.close > max(b.high for b in prev3)
                        and cur_bar.close > m1_e9[-1]
                        and cur_bar.close > m1_e21[-1]
                        and (cur_bar.close - m1_e9[-1]) <= 1.15 * atr
                    )
                    rsi_ok = m1_rsi[-1] > m1_rsi[-2] and 52.0 <= m1_rsi[-1] <= 72.0
                else:
                    touched = any(
                        b.high >= min(e9v, vwap) - 0.30 * atr or b.high >= e21v - 0.30 * atr
                        for b, e9v, e21v in zip(recent_bars, recent_e9, recent_e21, strict=True)
                    )
                    bos_ok = (
                        cur_bar.close < min(b.low for b in prev3)
                        and cur_bar.close < m1_e9[-1]
                        and cur_bar.close < m1_e21[-1]
                        and (m1_e9[-1] - cur_bar.close) <= 1.15 * atr
                    )
                    rsi_ok = m1_rsi[-1] < m1_rsi[-2] and 28.0 <= m1_rsi[-1] <= 48.0
                if touched and bos_ok and rsi_ok:
                    pattern = "bos_disp"

        if pattern is None:
            return StrategyDecision(
                state="WAIT_M1_BOS",
                reasons=("waiting for M1 BOS or sweep-engulf",),
                evidence=evidence,
            )

        # 4. Volatility-Calibrated M1 Structural Stop Loss & Key-Level Guard
        entry = snap.ask if direction == Direction.BULLISH else snap.bid
        swing_bars = snap.m1_candles[-8:]
        if direction == Direction.BULLISH:
            swing = min(b.low for b in swing_bars)
            if sweep_extreme is not None:
                swing = min(swing, sweep_extreme)
            raw_dist = (entry - swing) + profile.swing_buffer_atr * atr
        else:
            swing = max(b.high for b in swing_bars)
            if sweep_extreme is not None:
                swing = max(swing, sweep_extreme)
            raw_dist = (swing - entry) + profile.swing_buffer_atr * atr

        if raw_dist > profile.max_sl_atr * atr:
            return StrategyDecision(
                state="OVEREXTENDED_SL", reasons=("M1 swing SL overextended",), evidence=evidence
            )

        sl_floor = (
            profile.min_sl_price if profile.min_sl_price is not None else profile.min_sl_pips * pip
        )
        sl_dist = max(profile.min_sl_atr * atr, sl_floor, raw_dist)
        if sl_dist > 5.8 * atr:
            return StrategyDecision(
                state="LOW_VOLATILITY", reasons=("M1 ATR too compressed",), evidence=evidence
            )

        if self.enable_key_level_guard:
            brk_buf = 0.20 * atr
            if (
                direction == Direction.BULLISH
                and snap.prev_day_high is not None
                and entry < snap.prev_day_high + brk_buf
                and (snap.prev_day_high - entry) < sl_dist
            ):
                return StrategyDecision(
                    state="KEY_LEVEL_BLOCKED", reasons=("too close to PDH",), evidence=evidence
                )
            if (
                direction == Direction.BEARISH
                and snap.prev_day_low is not None
                and entry > snap.prev_day_low - brk_buf
                and (entry - snap.prev_day_low) < sl_dist
            ):
                return StrategyDecision(
                    state="KEY_LEVEL_BLOCKED", reasons=("too close to PDL",), evidence=evidence
                )

        tp_dist = sl_dist * float(profile.target_rr)
        sl_price = (entry - sl_dist) if direction == Direction.BULLISH else (entry + sl_dist)
        tp_price = (entry + tp_dist) if direction == Direction.BULLISH else (entry - tp_dist)

        sig_key = f"jarvis-scalper-v2:{snap.symbol}:{snap.timestamp.isoformat()}:{pattern}"
        proposal = TradeProposal(
            signal_id=str(uuid5(NAMESPACE_URL, sig_key)),
            symbol=snap.symbol,
            asset_class=snap.asset_class,
            strategy_key="jarvis_scalper",
            strategy_version="2.0.0",
            setup_id=pattern,
            direction=direction,
            entry=Decimal(f"{entry:.{snap.digits}f}"),
            stop_loss=Decimal(f"{sl_price:.{snap.digits}f}"),
            take_profit=Decimal(f"{tp_price:.{snap.digits}f}"),
            generated_at=snap.timestamp,
            expires_at=snap.timestamp + timedelta(minutes=2),
            reasons=(f"Jarvis Scalper v2 {pattern} (ADX={adx_pt.adx:.1f})",),
        )
        evidence.update({"pattern": pattern, "m1_atr": round(atr, snap.digits)})
        return StrategyDecision(
            state="PROPOSED",
            proposal=proposal,
            reasons=(f"M1 scalp confirmed via {pattern}",),
            evidence=evidence,
        )
