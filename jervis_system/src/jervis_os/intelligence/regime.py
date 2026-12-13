"""Market Regime Detector (Kaufman ER, Wilder ADX, ATR Volatility Ratio) & Strategy Router.

Uses dual-threshold hysteresis to eliminate regime chatter and maps each symbol's structural
regime into strategy-aware risk multipliers across Forex, Metals, Indices, Crypto, and Equities.
"""

from __future__ import annotations

import math
import random
import threading
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ..domain.instruments import InstrumentRegistry, canonicalize_symbol
from ..domain.models import BotControlConfig, utc_now_iso
from ..lab.quant_math import fit_causal_hmm_regime


class MarketRegime(StrEnum):
    TRENDING_CLEAN = "TRENDING_CLEAN"
    RANGING_CHOP = "RANGING_CHOP"
    HIGH_VOL_SHOCK = "HIGH_VOL_SHOCK"
    DEAD_LIQUIDITY = "DEAD_LIQUIDITY"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class PriceBar:
    open: float
    high: float
    low: float
    close: float
    spread_pips: float = 1.0
    timestamp: str = field(default_factory=utc_now_iso)


@dataclass(slots=True)
class RegimeConfig:
    enabled: bool = True
    auto_apply_routing: bool = True
    er_period: int = 14
    adx_period: int = 14
    atr_short_period: int = 5
    atr_long_period: int = 20
    # Hysteresis bounds
    trend_enter_er: float = 0.36
    trend_enter_adx: float = 25.0
    trend_exit_er: float = 0.22
    trend_exit_adx: float = 18.0
    shock_enter_vr: float = 2.10
    shock_exit_vr: float = 1.65
    dead_enter_vr: float = 0.50
    dead_exit_vr: float = 0.65

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "auto_apply_routing": self.auto_apply_routing,
            "er_period": self.er_period,
            "adx_period": self.adx_period,
            "atr_short_period": self.atr_short_period,
            "atr_long_period": self.atr_long_period,
            "trend_enter_er": self.trend_enter_er,
            "trend_enter_adx": self.trend_enter_adx,
            "trend_exit_er": self.trend_exit_er,
            "trend_exit_adx": self.trend_exit_adx,
            "shock_enter_vr": self.shock_enter_vr,
            "shock_exit_vr": self.shock_exit_vr,
            "dead_enter_vr": self.dead_enter_vr,
            "dead_exit_vr": self.dead_exit_vr,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RegimeConfig:
        base = cls()
        return cls(
            enabled=bool(data.get("enabled", base.enabled)),
            auto_apply_routing=bool(data.get("auto_apply_routing", base.auto_apply_routing)),
            er_period=int(data.get("er_period", base.er_period)),
            adx_period=int(data.get("adx_period", base.adx_period)),
            atr_short_period=int(data.get("atr_short_period", base.atr_short_period)),
            atr_long_period=int(data.get("atr_long_period", base.atr_long_period)),
            trend_enter_er=float(data.get("trend_enter_er", base.trend_enter_er)),
            trend_enter_adx=float(data.get("trend_enter_adx", base.trend_enter_adx)),
            trend_exit_er=float(data.get("trend_exit_er", base.trend_exit_er)),
            trend_exit_adx=float(data.get("trend_exit_adx", base.trend_exit_adx)),
            shock_enter_vr=float(data.get("shock_enter_vr", base.shock_enter_vr)),
            shock_exit_vr=float(data.get("shock_exit_vr", base.shock_exit_vr)),
            dead_enter_vr=float(data.get("dead_enter_vr", base.dead_enter_vr)),
            dead_exit_vr=float(data.get("dead_exit_vr", base.dead_exit_vr)),
        )


@dataclass(slots=True)
class SymbolRegimeState:
    canonical_symbol: str
    regime: MarketRegime
    efficiency_ratio: float
    adx: float
    atr_ratio: float
    spread_pips: float
    bar_count: int
    reason: str
    dissimilarity_index: float = 0.0
    di_status: str = "IN_DISTRIBUTION"  # "IN_DISTRIBUTION" | "CAUTION_OOD" | "EXTREME_OOD"
    hmm_state: str = "UNKNOWN"
    hmm_calm_prob: float = 0.5
    hmm_stress_prob: float = 0.5
    hmm_expected_duration_bars: float = 0.0
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "canonical_symbol": self.canonical_symbol,
            "regime": self.regime.value,
            "efficiency_ratio": round(self.efficiency_ratio, 3),
            "adx": round(self.adx, 1),
            "atr_ratio": round(self.atr_ratio, 2),
            "spread_pips": round(self.spread_pips, 2),
            "bar_count": self.bar_count,
            "dissimilarity_index": round(self.dissimilarity_index, 3),
            "di_status": self.di_status,
            "hmm_state": self.hmm_state,
            "hmm_calm_prob": round(self.hmm_calm_prob, 4),
            "hmm_stress_prob": round(self.hmm_stress_prob, 4),
            "hmm_expected_duration_bars": round(self.hmm_expected_duration_bars, 1),
            "reason": self.reason,
            "updated_at": self.updated_at,
        }


@dataclass(slots=True)
class BotRoutingDirective:
    bot_id: str
    dominant_regime: MarketRegime
    regime_multiplier: float
    auto_applied: bool
    reason: str
    dissimilarity_index: float = 0.0
    symbol_regimes: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "dominant_regime": self.dominant_regime.value,
            "regime_multiplier": round(self.regime_multiplier, 3),
            "auto_applied": self.auto_applied,
            "dissimilarity_index": round(self.dissimilarity_index, 3),
            "reason": self.reason,
            "symbol_regimes": dict(self.symbol_regimes),
        }


# Strategy-aware routing table: bot_archetype -> regime -> risk multiplier
_BOT_ROUTING_TABLE: dict[str, dict[MarketRegime, float]] = {
    "forex_core": {
        MarketRegime.TRENDING_CLEAN: 1.00,
        MarketRegime.RANGING_CHOP: 0.40,
        MarketRegime.HIGH_VOL_SHOCK: 0.50,
        MarketRegime.DEAD_LIQUIDITY: 0.25,
        MarketRegime.UNKNOWN: 1.00,
    },
    "forex_scalper": {
        MarketRegime.TRENDING_CLEAN: 1.00,
        MarketRegime.RANGING_CHOP: 0.65,
        MarketRegime.HIGH_VOL_SHOCK: 0.00,  # Pause on extreme 2.1x ATR flash shocks
        MarketRegime.DEAD_LIQUIDITY: 0.50,  # Keep Tokyo/Shanghai Gold Open & pre-session armed
        MarketRegime.UNKNOWN: 1.00,
    },
    "nasdaq_core": {
        MarketRegime.TRENDING_CLEAN: 1.00,
        MarketRegime.RANGING_CHOP: 0.75,  # Connors dip-buy works well in ranges
        MarketRegime.HIGH_VOL_SHOCK: 0.50,
        MarketRegime.DEAD_LIQUIDITY: 0.25,
        MarketRegime.UNKNOWN: 1.00,
    },
    "default": {
        MarketRegime.TRENDING_CLEAN: 1.00,
        MarketRegime.RANGING_CHOP: 0.60,
        MarketRegime.HIGH_VOL_SHOCK: 0.40,
        MarketRegime.DEAD_LIQUIDITY: 0.25,
        MarketRegime.UNKNOWN: 1.00,
    },
}


def compute_efficiency_ratio(closes: Sequence[float], period: int) -> float:
    """Compute Kaufman Efficiency Ratio in [0, 1]."""
    if len(closes) < period + 1 or period <= 0:
        return 0.0
    window = closes[-(period + 1) :]
    net_change = abs(window[-1] - window[0])
    path_sum = sum(abs(window[i] - window[i - 1]) for i in range(1, len(window)))
    if path_sum <= 1e-12:
        return 0.0
    return min(1.0, max(0.0, net_change / path_sum))


def compute_true_ranges(bars: Sequence[PriceBar]) -> list[float]:
    if not bars:
        return []
    trs: list[float] = [max(0.0, bars[0].high - bars[0].low)]
    for i in range(1, len(bars)):
        prev_c = bars[i - 1].close
        tr = max(
            bars[i].high - bars[i].low,
            abs(bars[i].high - prev_c),
            abs(bars[i].low - prev_c),
        )
        trs.append(max(0.0, tr))
    return trs


def compute_adx(bars: Sequence[PriceBar], period: int = 14) -> float:
    """Compute Wilder ADX(period) over a sequence of PriceBars."""
    if len(bars) < period + 2:
        return 0.0
    plus_dm: list[float] = []
    minus_dm: list[float] = []
    trs = compute_true_ranges(bars)

    for i in range(1, len(bars)):
        up_move = bars[i].high - bars[i - 1].high
        down_move = bars[i - 1].low - bars[i].low
        plus_dm.append(up_move if (up_move > down_move and up_move > 0) else 0.0)
        minus_dm.append(down_move if (down_move > up_move and down_move > 0) else 0.0)

    tr_tail = trs[1:]
    if len(tr_tail) < period:
        return 0.0

    # Wilder smoothing: compute initial DX from first `period` bars, then smooth from index `period` onward
    sm_tr = sum(tr_tail[:period])
    sm_p = sum(plus_dm[:period])
    sm_m = sum(minus_dm[:period])
    dx_vals: list[float] = []
    if sm_tr > 1e-12:
        pdi0 = 100.0 * (sm_p / sm_tr)
        mdi0 = 100.0 * (sm_m / sm_tr)
        denom0 = pdi0 + mdi0
        dx_vals.append(100.0 * abs(pdi0 - mdi0) / denom0 if denom0 > 1e-12 else 0.0)
    else:
        dx_vals.append(0.0)

    for i in range(period, len(tr_tail)):
        sm_tr = sm_tr - (sm_tr / period) + tr_tail[i]
        sm_p = sm_p - (sm_p / period) + plus_dm[i]
        sm_m = sm_m - (sm_m / period) + minus_dm[i]
        if sm_tr <= 1e-12:
            dx_vals.append(0.0)
            continue
        pdi = 100.0 * (sm_p / sm_tr)
        mdi = 100.0 * (sm_m / sm_tr)
        denom = pdi + mdi
        dx_vals.append(100.0 * abs(pdi - mdi) / denom if denom > 1e-12 else 0.0)

    if not dx_vals:
        return 0.0
    # Smooth DX into ADX
    if len(dx_vals) <= period:
        return sum(dx_vals) / len(dx_vals)
    adx = sum(dx_vals[:period]) / period
    for dx in dx_vals[period:]:
        adx = ((adx * (period - 1)) + dx) / period
    return min(100.0, max(0.0, adx))


def compute_atr_volatility_ratio(
    bars: Sequence[PriceBar], *, short_period: int = 5, long_period: int = 20
) -> float:
    """Compute ATR(short) / ATR(long) volatility expansion/compression ratio."""
    trs = compute_true_ranges(bars)
    if len(trs) < long_period:
        return 1.0
    atr_short = sum(trs[-short_period:]) / short_period
    atr_long = sum(trs[-long_period:]) / long_period
    if atr_long <= 1e-12:
        return 1.0
    return atr_short / atr_long


class MarketRegimeDetector:
    """Maintains rolling OHLC bars per symbol, classifies regimes with hysteresis, and routes bots."""

    def __init__(
        self,
        *,
        registry: InstrumentRegistry,
        config: RegimeConfig | None = None,
    ) -> None:
        self.registry = registry
        self.config = config or RegimeConfig()
        self._lock = threading.RLock()
        self._bars: dict[str, deque[PriceBar]] = {}
        self._states: dict[str, SymbolRegimeState] = {}
        self._feature_bank: dict[str, deque[tuple[float, float, float, float]]] = {}
        self._hmm_cache: dict[str, tuple[int, float, dict[str, Any]]] = {}

    def ingest_ohlcv_bars(
        self,
        canonical_symbol: str,
        raw_bars: Sequence[Mapping[str, float]],
        *,
        spread_pips: float = 1.0,
    ) -> SymbolRegimeState | None:
        """Replace rolling history with real M15/H1/D1 broker OHLCV bars and classify regime + DI."""
        if not raw_bars:
            return None
        sym = canonicalize_symbol(canonical_symbol)
        converted = [
            PriceBar(
                open=float(b["open"]),
                high=float(b["high"]),
                low=float(b["low"]),
                close=float(b["close"]),
                spread_pips=spread_pips,
            )
            for b in raw_bars[-80:]
        ]
        with self._lock:
            self._bars[sym] = deque(converted, maxlen=80)
            state = self._classify_unlocked(sym, converted)
            self._states[sym] = state
            return state

    def _compute_dissimilarity_index_unlocked(
        self,
        sym: str,
        feat: tuple[float, float, float, float],
    ) -> tuple[float, str]:
        """FreqAI-inspired Dissimilarity Index (DI): k-NN Euclidean distance / reference mean dist."""
        bank = self._feature_bank.setdefault(sym, deque(maxlen=60))
        if len(bank) < 12:
            bank.append(feat)
            return 0.45, "IN_DISTRIBUTION"

        ref = list(bank)
        n = len(ref)
        # Standardize using reference bank mean & std (with safe floor)
        means = [sum(v[d] for v in ref) / n for d in range(4)]
        stds = [
            max(0.08, math.sqrt(sum((v[d] - means[d]) ** 2 for v in ref) / n))
            for d in range(4)
        ]

        def _norm(v: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
            return (
                (v[0] - means[0]) / stds[0],
                (v[1] - means[1]) / stds[1],
                (v[2] - means[2]) / stds[2],
                (v[3] - means[3]) / stds[3],
            )

        z_cur = _norm(feat)
        z_ref = [_norm(v) for v in ref]

        def _dist(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
            return math.sqrt(sum((a[d] - b[d]) ** 2 for d in range(4)))

        min_d = min(_dist(z_cur, zr) for zr in z_ref)
        # Approximate mean pairwise distance in reference bank using stride sample
        pair_dists: list[float] = []
        stride = max(1, n // 12)
        sample_ref = z_ref[::stride]
        for i in range(len(sample_ref)):
            for j in range(i + 1, len(sample_ref)):
                pair_dists.append(_dist(sample_ref[i], sample_ref[j]))
        mean_pair = max(0.35, sum(pair_dists) / len(pair_dists)) if pair_dists else 1.0
        di = min(5.0, min_d / mean_pair)

        # Only append in-distribution samples into reference bank so OOD spikes don't poison baseline
        if di <= 1.8:
            bank.append(feat)

        if di > 2.5:
            status = "EXTREME_OOD"
        elif di > 1.5:
            status = "CAUTION_OOD"
        else:
            status = "IN_DISTRIBUTION"
        return di, status

    def ingest_bar(self, canonical_symbol: str, bar: PriceBar) -> SymbolRegimeState:
        sym = canonicalize_symbol(canonical_symbol)
        with self._lock:
            buf = self._bars.setdefault(sym, deque(maxlen=80))
            buf.append(bar)
            state = self._classify_unlocked(sym, list(buf))
            self._states[sym] = state
            return state

    def ingest_quote(
        self, canonical_symbol: str, *, bid: float, ask: float
    ) -> SymbolRegimeState | None:
        """Synthesize a rolling bar update from live bid/ask quotes."""
        if bid <= 0 or ask <= 0:
            return None
        sym = canonicalize_symbol(canonical_symbol)
        spec = self.registry.get(sym)
        mid = (bid + ask) * 0.5
        spread_pips = max(0.0, (ask - bid) / max(spec.pip_size, 1e-12))
        with self._lock:
            buf = self._bars.setdefault(sym, deque(maxlen=80))
            prev_close = buf[-1].close if buf else mid
            wick = max(abs(mid - prev_close) * 0.35, spec.pip_size * 2.0)
            bar = PriceBar(
                open=prev_close,
                high=max(prev_close, mid) + wick,
                low=min(prev_close, mid) - wick,
                close=mid,
                spread_pips=spread_pips,
            )
            buf.append(bar)
            state = self._classify_unlocked(sym, list(buf))
            self._states[sym] = state
            return state

    def seed_synthetic_history(
        self,
        symbol: str,
        *,
        anchor_price: float,
        profile: str = "trending",
        bars: int = 35,
        seed: int = 7,
    ) -> SymbolRegimeState:
        """Seed deterministic realistic OHLC history for sandbox boot or regime drills."""
        sym = canonicalize_symbol(symbol)
        spec = self.registry.get(sym)
        rng = random.Random(seed)
        step_pips = (
            8.0 if spec.asset_class.value == "forex" else (60.0 if sym == "XAUUSD" else 22.0)
        )
        price = anchor_price
        raw_bars: list[PriceBar] = []

        for idx in range(bars):
            if profile == "trending":
                drift = step_pips * 0.85 * spec.pip_size
                noise = rng.uniform(-0.25, 0.35) * step_pips * spec.pip_size
                wick = step_pips * 0.30 * spec.pip_size
                spr = spec.max_spread_pips * 0.35
            elif profile == "chop":
                # Alternating mean-reverting oscillation -> low ER & low ADX
                sign = 1.0 if idx % 2 == 0 else -1.0
                drift = sign * step_pips * 0.70 * spec.pip_size
                noise = rng.uniform(-0.15, 0.15) * step_pips * spec.pip_size
                wick = step_pips * 0.45 * spec.pip_size
                spr = spec.max_spread_pips * 0.45
            elif profile == "shock":
                # Calm baseline first bars, sharp 4.5x volatility expansion over last 5 bars
                mult = 4.5 if idx >= bars - 5 else 0.75
                sign = 1.0 if idx % 2 == 0 else -1.0
                drift = sign * step_pips * mult * spec.pip_size
                noise = rng.uniform(-0.4, 0.4) * step_pips * mult * spec.pip_size
                wick = step_pips * 1.4 * mult * spec.pip_size
                spr = spec.max_spread_pips * (1.15 if idx >= bars - 5 else 0.4)
            else:  # dead_liquidity
                mult = 0.22 if idx >= bars - 5 else 1.0
                drift = rng.uniform(-0.1, 0.1) * step_pips * mult * spec.pip_size
                noise = 0.0
                wick = step_pips * 0.2 * mult * spec.pip_size
                spr = spec.max_spread_pips * (1.5 if idx >= bars - 5 else 0.4)

            op = price
            cl = max(spec.pip_size * 10.0, op + drift + noise)
            hi = max(op, cl) + abs(wick)
            lo = max(spec.pip_size, min(op, cl) - abs(wick))
            raw_bars.append(PriceBar(open=op, high=hi, low=lo, close=cl, spread_pips=spr))
            price = cl

        # Shift entire series so final bar closes seamlessly at live anchor_price (zero tick gap!)
        offset = anchor_price - raw_bars[-1].close if raw_bars else 0.0
        min_px = spec.pip_size * 5.0
        aligned = [
            PriceBar(
                open=max(min_px, b.open + offset),
                high=max(min_px, b.high + offset),
                low=max(min_px, b.low + offset),
                close=max(min_px, b.close + offset),
                spread_pips=b.spread_pips,
                timestamp=b.timestamp,
            )
            for b in raw_bars
        ]

        with self._lock:
            self._bars[sym] = deque(aligned, maxlen=80)
            state = self._classify_unlocked(sym, list(self._bars[sym]))
            self._states[sym] = state
            return state

    def _classify_unlocked(self, sym: str, bars: list[PriceBar]) -> SymbolRegimeState:
        spec = self.registry.get(sym)
        spread = bars[-1].spread_pips if bars else 0.0
        min_bars = max(self.config.atr_long_period, self.config.adx_period + 2)
        if len(bars) < min_bars:
            return SymbolRegimeState(
                canonical_symbol=sym,
                regime=MarketRegime.UNKNOWN,
                efficiency_ratio=0.0,
                adx=0.0,
                atr_ratio=1.0,
                spread_pips=spread,
                bar_count=len(bars),
                reason=f"Warming up ({len(bars)}/{min_bars} bars)",
            )

        closes = [b.close for b in bars]
        er = compute_efficiency_ratio(closes, self.config.er_period)
        adx = compute_adx(bars, self.config.adx_period)
        vr = compute_atr_volatility_ratio(
            bars,
            short_period=self.config.atr_short_period,
            long_period=self.config.atr_long_period,
        )

        prev = self._states.get(sym)
        prev_regime = prev.regime if prev is not None else MarketRegime.UNKNOWN
        wide_spread = spread > (spec.max_spread_pips * 1.25)

        # Dual-threshold hysteresis state machine
        if vr >= self.config.shock_enter_vr or (
            prev_regime is MarketRegime.HIGH_VOL_SHOCK and vr > self.config.shock_exit_vr
        ):
            regime = MarketRegime.HIGH_VOL_SHOCK
            reason = f"Volatility expansion shock (ATR ratio {vr:.2f}x >= {self.config.shock_enter_vr:.2f}x)"
        elif (
            vr <= self.config.dead_enter_vr
            or wide_spread
            or (prev_regime is MarketRegime.DEAD_LIQUIDITY and vr < self.config.dead_exit_vr)
        ):
            regime = MarketRegime.DEAD_LIQUIDITY
            reason = (
                f"Illiquid spread ({spread:.1f}p > {spec.max_spread_pips * 1.25:.1f}p)"
                if wide_spread
                else f"Dead volatility compression (ATR ratio {vr:.2f}x <= {self.config.dead_enter_vr:.2f}x)"
            )
        elif prev_regime is MarketRegime.TRENDING_CLEAN:
            if er < self.config.trend_exit_er or adx < self.config.trend_exit_adx:
                regime = MarketRegime.RANGING_CHOP
                reason = f"Trend degraded past hysteresis floor (ER {er:.2f}, ADX {adx:.1f})"
            else:
                regime = MarketRegime.TRENDING_CLEAN
                reason = f"Clean directional trend maintained (ER {er:.2f}, ADX {adx:.1f})"
        else:
            if er >= self.config.trend_enter_er and adx >= self.config.trend_enter_adx:
                regime = MarketRegime.TRENDING_CLEAN
                reason = f"Trend breakout confirmed (ER {er:.2f}, ADX {adx:.1f}, VR {vr:.2f}x)"
            else:
                regime = MarketRegime.RANGING_CHOP
                reason = f"Mean-reverting / choppy range (ER {er:.2f}, ADX {adx:.1f})"

        spread_ratio = spread / max(spec.max_spread_pips, 0.2)
        di, di_status = self._compute_dissimilarity_index_unlocked(
            sym, (er, adx / 100.0, math.log(max(0.1, vr)), spread_ratio)
        )
        if di_status == "EXTREME_OOD":
            reason = f"{reason} | FreqAI DI={di:.2f} EXTREME OOD"
        elif di_status == "CAUTION_OOD":
            reason = f"{reason} | FreqAI DI={di:.2f} caution"

        # Causal 2-state Gaussian HMM regime probabilities (refit every 5 bars or full buffer refresh)
        hmm_key_close = round(closes[-1], 6) if closes else 0.0
        cached_hmm = self._hmm_cache.get(sym)
        if cached_hmm is not None and (
            (cached_hmm[0] == len(closes) and cached_hmm[1] == hmm_key_close)
            or (0 < len(closes) - cached_hmm[0] < 5)
        ):
            hmm = cached_hmm[2]
        else:
            hmm = fit_causal_hmm_regime(closes[-80:], n_iter=25)
            self._hmm_cache[sym] = (len(closes), hmm_key_close, hmm)
        hmm_state = str(hmm.get("state", "UNKNOWN"))
        hmm_calm = float(hmm.get("calm_prob", 0.5))
        hmm_stress = float(hmm.get("stress_prob", 0.5))
        hmm_dur = (
            float(hmm.get("expected_stress_bars", 0.0))
            if hmm_state == "STRESS"
            else float(hmm.get("expected_calm_bars", 0.0))
        )

        return SymbolRegimeState(
            canonical_symbol=sym,
            regime=regime,
            efficiency_ratio=er,
            adx=adx,
            atr_ratio=vr,
            spread_pips=spread,
            bar_count=len(bars),
            dissimilarity_index=di,
            di_status=di_status,
            hmm_state=hmm_state,
            hmm_calm_prob=hmm_calm,
            hmm_stress_prob=hmm_stress,
            hmm_expected_duration_bars=hmm_dur,
            reason=reason,
        )

    def get_symbol_states(self) -> dict[str, SymbolRegimeState]:
        with self._lock:
            return dict(self._states)

    def route_bots(self, bots: Mapping[str, BotControlConfig]) -> dict[str, BotRoutingDirective]:
        """Compute per-bot regime risk multipliers from their enabled symbols' live regimes."""
        with self._lock:
            states = dict(self._states)

        directives: dict[str, BotRoutingDirective] = {}
        for bot_id, cfg in bots.items():
            table = _BOT_ROUTING_TABLE.get(bot_id, _BOT_ROUTING_TABLE["default"])
            active_syms = [s for s, on in cfg.symbols.items() if on]
            sym_regimes: dict[str, str] = {}
            mults: list[float] = []
            dis: list[float] = []
            regime_counts: dict[MarketRegime, int] = {}

            for sym in active_syms:
                st = states.get(canonicalize_symbol(sym))
                reg = st.regime if st is not None else MarketRegime.UNKNOWN
                sym_di = st.dissimilarity_index if st is not None else 0.0
                sym_regimes[sym] = reg.value
                regime_counts[reg] = regime_counts.get(reg, 0) + 1
                base_m = table[reg]
                # Keep FreqAI Dissimilarity Index strictly advisory/soft-dampening so a single
                # session-open spread or volatility bar never hard-pauses the entire bot to 0.0x.
                if sym_di > 2.5:
                    base_m = min(base_m, 0.50) if base_m > 0.0 else 0.0
                elif sym_di > 1.5:
                    base_m = min(base_m, 0.75) if base_m > 0.0 else 0.0
                mults.append(base_m)
                dis.append(sym_di)

            if not mults or not self.config.enabled:
                directives[bot_id] = BotRoutingDirective(
                    bot_id=bot_id,
                    dominant_regime=MarketRegime.UNKNOWN,
                    regime_multiplier=1.0,
                    auto_applied=self.config.enabled and self.config.auto_apply_routing,
                    dissimilarity_index=0.0,
                    reason="Regime routing neutral (standby or insufficient bars)",
                    symbol_regimes=sym_regimes,
                )
                continue

            # Conservative blend: if any active symbol is in HIGH_VOL_SHOCK for scalper or EXTREME OOD -> 0.0
            min_m = min(mults)
            avg_m = sum(mults) / len(mults)
            max_di = max(dis) if dis else 0.0
            blended = 0.0 if min_m == 0.0 else round((min_m * 0.4 + avg_m * 0.6), 3)
            dominant = max(regime_counts.items(), key=lambda kv: kv[1])[0]
            if not math.isfinite(blended):
                blended = 1.0

            effective = blended if self.config.auto_apply_routing else 1.0
            reason = (
                f"Dominant {dominant.value} (DI={max_di:.2f}) -> {blended:.2f}x"
                if self.config.auto_apply_routing
                else f"Advisory only: {dominant.value} (DI={max_di:.2f}) suggests {blended:.2f}x"
            )
            directives[bot_id] = BotRoutingDirective(
                bot_id=bot_id,
                dominant_regime=dominant,
                regime_multiplier=effective,
                auto_applied=self.config.auto_apply_routing,
                dissimilarity_index=max_di,
                reason=reason,
                symbol_regimes=sym_regimes,
            )
        return directives

    def portfolio_dominant_regime(self) -> MarketRegime:
        with self._lock:
            if not self._states:
                return MarketRegime.UNKNOWN
            counts: dict[MarketRegime, int] = {}
            for st in self._states.values():
                if st.regime is not MarketRegime.UNKNOWN:
                    counts[st.regime] = counts.get(st.regime, 0) + 1
            if not counts:
                return MarketRegime.UNKNOWN
            if counts.get(MarketRegime.HIGH_VOL_SHOCK, 0) >= 2:
                return MarketRegime.HIGH_VOL_SHOCK
            return max(counts.items(), key=lambda kv: kv[1])[0]
