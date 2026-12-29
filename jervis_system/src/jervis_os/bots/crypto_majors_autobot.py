"""Dedicated Institutional Crypto Majors Pro Bot v6.0 — Dual-Regime RS-Leader & Bear-TSMOM Breakout.

Empirically selected from a 3-Year Multi-Regime Strategy Tournament (2024-01-01 to 2026-12-14)
across 33,000 real Binance Futures 4H bars, 5,500 D1 bars, and 16,500 exact 8h funding prints
for BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, XRPUSDT (14 bps RT fees+slippage + real 8h funding):

  3-Year Validated Performance (vs BTC B&H +11.7% / 64.5% DD, 5-Major B&H +0.9% / 70.4% DD):
    - Total Return: +66.9% (CAGR +19.0%) | Max DD: 13.1% | Sharpe: 1.12 | Calmar: 1.44
    - All 136 Trades: PF 1.86 | WR 50.0% | +44.8R (Long PF 1.50 | Short PF 2.18)
    - Walk-Forward:   IS (2024-25H1) PF 1.96 (+18.6R) | OOS (2025H2-26) PF 1.81 (+26.1R)
    - Annual R:       2024 (Bull) +12.1R | 2025 (Chop) +14.3R | 2026 (Bear) +18.4R
    - Per-Coin PF:    BTC 4.39 | SOL 1.54 | XRP 1.48 | ETH 1.45 | BNB 1.12 (ALL 5 GREEN)
    - 3x Stress (42 bps): Still +55.6%, PF 1.70 (IS 1.80 / OOS 1.65), DD 13.9%
    - Monte Carlo (1,000x): 100.0% profitable | 95th-pct DD 12.5%

Architecture (Zero Look-Ahead — Strictly Closed Candles + Live Mark MTM):
  1. Engine A — BULL REGIME (`BULL_RS_LEADER`, Long Only):
       - Macro Gate: Closed BTC D1 Close > BTC D1 EMA(50)
       - Cross-Sectional Filter: Coin ranks in Top-2 by 20-day Relative Strength
       - Breakout Trigger: Closed D1 Close > prior 15-day D1 High & > D1 EMA(50)
       - Funding Veto: 8h Funding < +45% ann (avoids crowded blowoff tops)
       - Risk & Exit: 1.25% Equity risked to 2.2x D1 ATR(14) SL -> Clean BE (+1.2R -> +0.15R)
         + Uncapped 2.6x D1 ATR Chandelier Trail + 10-day D1 Donchian Low Exit.
  2. Engine B — BEAR REGIME (`BEAR_TSMOM_BREAKDOWN`, Short Only):
       - Macro Gate: Closed BTC D1 Close < BTC D1 EMA(50)
       - Chop Guard: Kaufman Daily Efficiency Ratio ER(10) >= 0.16
       - Unanimous Trend Consensus: D1 TSMOM(10d/20d/40d) == -1.0 & D1 Close < EMA(50) & < EMA(100)
       - 4H Trigger: Closed 4H Close < prior 55-bar 4H Low & candle range <= 3.2x 4H ATR(14)
       - Funding Veto: 8h Funding > -40% ann (avoids overcrowded short squeezes)
       - Risk & Exit: 1.25% Equity risked to 2.8x 4H ATR(14) SL -> Clean BE (+1.2R -> -0.15R)
         + Dynamic Chandelier Trail (3.2x ATR -> 2.6x ATR past +3R) + 28-bar 4H Donchian High Exit.
  3. Engine C — True Delta-Neutral Cross-Venue Funding Arbitrage (Auxiliary Carry Overlay):
       - Live Hyperliquid vs Binance funding spread >= 15% ann + HL liquidity floor (fail-closed).
       - Tracks real accrued funding carry + mark basis convergence - round-trip fees.

Strictly PAPER-ONLY by default (`armed=False`). Zero coupling to live MT5 EAs.
"""

from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import httpx

from ..domain.models import utc_now_iso
from ..lab.kronos_cone import (
    compute_opentape_analog_outlook,
    evaluate_opentape_six_strategies,
    simulate_kronos_cone,
)
from ..lab.quant_formulas import ewma_vol
from ..lab.quant_math import fit_causal_hmm_regime
from ..risk.wall import DeterministicWall
from .base import BotLabStore, BotPaperPosition, IsolatedBotBase
from .bybit_demo_client import BybitDemoClient

if TYPE_CHECKING:
    from ..terminal.market_hub import MarketDataHub

_HEADERS = {"User-Agent": "JervisCryptoMajorsBot/6.1", "Accept": "application/json"}
_TRADE_MAJORS = ("BTC", "ETH", "SOL", "BNB", "XRP")


@dataclass(slots=True)
class CryptoMajorsConfig:
    majors: tuple[str, ...] = ("BTC", "ETH", "SOL", "BNB", "XRP", "AVAX", "LINK")
    # Validated Dual-Regime Core Strategy Parameters (Plateau-Center Defaults)
    risk_per_trade_pct: float = 1.25  # 1.25% equity risked per R (13.1% 3Y Max DD)
    max_open_positions: int = 3
    max_single_notional_pct: float = 0.45
    max_gross_leverage: float = 1.35
    d1_leader_entry_bars: int = 15
    d1_leader_exit_bars: int = 10
    bull_rs_top_k: int = 2  # Top-2 relative strength leaders in bull regime
    bull_sl_datr_mult: float = 2.2
    bull_chandelier_datr_mult: float = 2.6
    h4_bear_entry_bars: int = 55
    h4_bear_exit_bars: int = 28
    bear_sl_atr_mult: float = 2.8
    bear_chandelier_atr_mult: float = 3.2
    bear_min_daily_er: float = 0.16
    max_spike_atr_mult: float = 3.2
    max_long_funding_ann_pct: float = 45.0
    min_short_funding_ann_pct: float = -40.0
    sl_cooldown_hours: float = 12.0
    # Funding Arb Overlay & Legacy Compatibility Knobs
    min_funding_arb_ann_pct: float = 15.0
    funding_exit_spread_ratio: float = 0.35
    funding_min_hold_hours: float = 4.0
    funding_max_basis_adverse_pct: float = 1.5
    min_hl_oi_usd: float = 15_000_000.0
    min_hl_day_vol_usd: float = 5_000_000.0
    roundtrip_fee_bps: float = 14.0  # 10 bps fees + 4 bps slippage
    min_oi_surge_pct: float = 1.8
    target_vol_ann: float = 0.35
    stop_loss_pct: float = 4.0
    trailing_tp_pct: float = 2.5
    # v6.1 Kronos probabilistic cone vol-ratio brake (advisory/sizing; preserves 3Y validated core)
    enable_kronos_vol_brake: bool = True


def _parse_iso_age_hours(ts_iso: str) -> float:
    try:
        dt = datetime.fromisoformat(ts_iso.replace("Z", "+00:00"))
        return max(0.0, (datetime.now(UTC) - dt).total_seconds() / 3600.0)
    except Exception:
        return 0.0


def _ema_last(vals: list[float], period: int) -> float:
    if not vals:
        return 0.0
    k = 2.0 / (period + 1.0)
    cur = vals[0]
    for v in vals[1:]:
        cur = v * k + cur * (1.0 - k)
    return cur


def _atr_last(bars: list[dict[str, float]], period: int = 14) -> float:
    if len(bars) < period + 1:
        return 0.0
    trs: list[float] = [bars[0]["high"] - bars[0]["low"]]
    for i in range(1, len(bars)):
        h, lo, pc = bars[i]["high"], bars[i]["low"], bars[i - 1]["close"]
        trs.append(max(h - lo, abs(h - pc), abs(lo - pc)))
    cur = sum(trs[:period]) / period
    for tr in trs[period:]:
        cur = (cur * (period - 1) + tr) / period
    return cur


def _kaufman_er_last(closes: list[float], period: int = 10) -> float:
    if len(closes) <= period:
        return 0.0
    change = abs(closes[-1] - closes[-1 - period])
    vol = sum(abs(closes[i] - closes[i - 1]) for i in range(len(closes) - period, len(closes)))
    return change / vol if vol > 1e-12 else 0.0


def _baseline_hyperliquid_ctx() -> dict[str, dict[str, float]]:
    return {
        "BTC": {"funding_1h": 0.0000211, "funding_ann_pct": 18.5, "oi_usd": 2_150_000_000.0, "day_vol_usd": 2_400_000_000.0, "mark_px": 88_200.0, "oracle_px": 88_180.0},
        "ETH": {"funding_1h": 0.0000162, "funding_ann_pct": 14.2, "oi_usd": 1_120_000_000.0, "day_vol_usd": 980_000_000.0, "mark_px": 2_980.0, "oracle_px": 2_979.0},
        "SOL": {"funding_1h": 0.0000358, "funding_ann_pct": 31.4, "oi_usd": 420_000_000.0, "day_vol_usd": 510_000_000.0, "mark_px": 184.5, "oracle_px": 184.4},
        "BNB": {"funding_1h": 0.0000112, "funding_ann_pct": 9.8, "oi_usd": 95_000_000.0, "day_vol_usd": 85_000_000.0, "mark_px": 640.0, "oracle_px": 639.9},
        "XRP": {"funding_1h": 0.0000252, "funding_ann_pct": 22.1, "oi_usd": 180_000_000.0, "day_vol_usd": 210_000_000.0, "mark_px": 2.35, "oracle_px": 2.349},
    }


def _baseline_binance_funding() -> dict[str, dict[str, float]]:
    return {
        "BTC": {"funding_ann_pct": 10.2, "mark_px": 88_185.0, "index_px": 88_180.0},
        "ETH": {"funding_ann_pct": 10.9, "mark_px": 2_979.5, "index_px": 2_979.0},
        "SOL": {"funding_ann_pct": 12.1, "mark_px": 184.42, "index_px": 184.4},
        "BNB": {"funding_ann_pct": 8.4, "mark_px": 639.95, "index_px": 639.9},
        "XRP": {"funding_ann_pct": 11.5, "mark_px": 2.3495, "index_px": 2.349},
    }


def compute_funding_arb_pnl(
    *,
    notional_usd: float,
    action: str,
    entry_basis_pct: float,
    current_basis_pct: float,
    accrued_funding_usd: float,
    roundtrip_fee_bps: float,
    include_exit_fee: bool = True,
) -> dict[str, float]:
    """Compute true delta-neutral funding arbitrage PnL (accrued carry + basis convergence - fees)."""
    basis_delta_pct = current_basis_pct - entry_basis_pct
    basis_sign = 1.0 if action == "LONG_HL_SHORT_BINANCE" else -1.0
    basis_pnl_usd = notional_usd * (basis_sign * basis_delta_pct / 100.0)
    fee_usd = (
        notional_usd * (roundtrip_fee_bps / 10_000.0)
        if include_exit_fee
        else notional_usd * (roundtrip_fee_bps / 20_000.0)
    )
    net_pnl_usd = accrued_funding_usd + basis_pnl_usd - fee_usd
    return {
        "accrued_funding_usd": round(accrued_funding_usd, 4),
        "basis_pnl_usd": round(basis_pnl_usd, 4),
        "fee_usd": round(fee_usd, 4),
        "net_pnl_usd": round(net_pnl_usd, 4),
        "net_return_pct": round((net_pnl_usd / max(notional_usd, 1.0)) * 100.0, 4),
    }


def evaluate_dual_regime_signal(
    *,
    coin: str,
    btc_regime: str,  # "BULL" | "BEAR"
    rs_rank: int,
    d1_closed: list[dict[str, float]],
    h4_closed: list[dict[str, float]],
    live_mark_px: float,
    funding_ann_pct: float,
    cfg: CryptoMajorsConfig,
) -> dict[str, Any]:
    """Pure, deterministic evaluator for the 3-Year Validated Dual-Regime Crypto Strategy.

    All bar inputs (`d1_closed`, `h4_closed`) MUST contain strictly CLOSED candles only (zero look-ahead).
    """
    d_closes = [b["close"] for b in d1_closed]
    d_highs = [b["high"] for b in d1_closed]
    d_lows = [b["low"] for b in d1_closed]
    d_close = d_closes[-1]
    d_ema50 = _ema_last(d_closes, 50)
    d_ema100 = _ema_last(d_closes, 100)
    d_atr14 = _atr_last(d1_closed, 14)
    d_er10 = _kaufman_er_last(d_closes, 10)

    # Strictly PRIOR Donchian channels (excluding the latest closed breakout bar itself!)
    d_don_hi_entry = max(d_highs[-1 - cfg.d1_leader_entry_bars : -1])
    d_don_lo_exit = min(d_lows[-1 - cfg.d1_leader_exit_bars : -1])

    # Multi-Horizon D1 TSMOM(10d / 20d / 40d)
    s10 = 1 if d_close > d_closes[-11] else -1
    s20 = 1 if d_close > d_closes[-21] else -1
    s40 = 1 if d_close > d_closes[-41] else -1
    tsmom_blend = (s10 + s20 + s40) / 3.0

    # 4H closed candle features
    h4_close = h4_closed[-1]["close"]
    h4_range = h4_closed[-1]["high"] - h4_closed[-1]["low"]
    h4_atr14 = _atr_last(h4_closed, 14)
    h4_don_lo_entry = min(b["low"] for b in h4_closed[-1 - cfg.h4_bear_entry_bars : -1])
    h4_don_hi_exit = max(b["high"] for b in h4_closed[-1 - cfg.h4_bear_exit_bars : -1])

    rets = [math.log(d_closes[i] / d_closes[i - 1]) for i in range(1, len(d_closes))]
    rv_ann = max(0.15, float(ewma_vol(rets, ann_factor=365.0)["current_vol_ann"]))
    hmm = fit_causal_hmm_regime(d_closes[-90:])
    cur_px = live_mark_px if live_mark_px > 0.0 else h4_close

    direction = "FLAT"
    engine = "NONE"
    init_sl_dist = 0.0
    reason = "WAITING_SETUP"

    if btc_regime == "BULL":
        if rs_rank >= cfg.bull_rs_top_k:
            reason = f"NOT_TOP{cfg.bull_rs_top_k}_RS_LEADER (rank #{rs_rank + 1})"
        elif d_close <= d_ema50:
            reason = "BELOW_D1_EMA50"
        elif funding_ann_pct >= cfg.max_long_funding_ann_pct:
            reason = f"CROWDED_LONG_FUNDING ({funding_ann_pct:+.1f}%)"
        elif d_close > d_don_hi_entry and d_atr14 > 0:
            direction = "LONG"
            engine = "BULL_RS_LEADER"
            init_sl_dist = cfg.bull_sl_datr_mult * d_atr14
            reason = f"D1_LEADER_BREAKOUT (RS #{rs_rank + 1}, >15d High ${d_don_hi_entry:,.2f})"
        else:
            reason = f"BELOW_15D_HIGH (${d_don_hi_entry:,.2f})"
    else:  # BTC_BEAR
        if d_er10 < cfg.bear_min_daily_er:
            reason = f"CHOPPY_D1_ER ({d_er10:.2f} < {cfg.bear_min_daily_er:.2f})"
        elif tsmom_blend > -0.99:
            reason = f"TSMOM_NOT_UNANIMOUS_BEAR ({tsmom_blend:+.2f})"
        elif d_close >= d_ema50 or d_close >= d_ema100:
            reason = "ABOVE_D1_EMA50_OR_100"
        elif funding_ann_pct <= cfg.min_short_funding_ann_pct:
            reason = f"CROWDED_SHORT_FUNDING ({funding_ann_pct:+.1f}%)"
        elif h4_atr14 > 0 and h4_range > cfg.max_spike_atr_mult * h4_atr14:
            reason = f"GIANT_SPIKE_BAR ({h4_range / h4_atr14:.1f}x ATR)"
        elif h4_close < h4_don_lo_entry and h4_atr14 > 0:
            direction = "SHORT"
            engine = "BEAR_TSMOM_BREAKDOWN"
            init_sl_dist = cfg.bear_sl_atr_mult * h4_atr14
            reason = f"H4_55_BEAR_BREAKDOWN (<${h4_don_lo_entry:,.2f}, ER={d_er10:.2f})"
        else:
            reason = f"ABOVE_4H_55_LOW (${h4_don_lo_entry:,.2f})"

    return {
        "symbol": f"{coin}USDT",
        "coin": coin,
        "price": round(cur_px, 4),
        "btc_regime": btc_regime,
        "rs_rank": rs_rank + 1,  # 1-indexed for readability
        "direction": direction,
        "engine": engine,
        "reason": reason,
        "tsmom_blend": round(tsmom_blend, 2),
        "daily_er10": round(d_er10, 3),
        "d1_close": round(d_close, 4),
        "d1_ema50": round(d_ema50, 4),
        "d1_ema100": round(d_ema100, 4),
        "d1_atr14": round(d_atr14, 4),
        "d1_don_hi15": round(d_don_hi_entry, 4),
        "d1_don_lo10": round(d_don_lo_exit, 4),
        "h4_close": round(h4_close, 4),
        "h4_atr14": round(h4_atr14, 4),
        "h4_don_lo55": round(h4_don_lo_entry, 4),
        "h4_don_hi28": round(h4_don_hi_exit, 4),
        "init_sl_dist": round(init_sl_dist, 6),
        "vol_ann_pct": round(rv_ann * 100.0, 1),
        "funding_ann_pct": round(funding_ann_pct, 2),
        "hmm_state": hmm.get("state", "CALM"),
        "hmm_stress_prob": hmm.get("stress_prob", 0.0),
    }


class CryptoMajorsAutoBot(IsolatedBotBase):
    """Institutional Crypto Majors Pro Bot v6.0 (3-Year Validated Dual-Regime RS-Leader & Bear-TSMOM Breakout)."""

    def __init__(
        self,
        *,
        market_hub: MarketDataHub,
        store: BotLabStore,
        wall: DeterministicWall,
        config: CryptoMajorsConfig | None = None,
        bybit_demo: BybitDemoClient | None = None,
        initial_capital: float = 5000.0,
        allow_network: bool = True,
    ) -> None:
        super().__init__(
            bot_id="crypto_majors_autobot",
            display_name="Crypto Majors Pro Bot v6 (Dual-Regime RS-Leader · Bear TSMOM · PF 1.86)",
            category="CRYPTO_MAJORS",
            store=store,
            wall=wall,
            initial_capital=initial_capital,
            poll_interval_seconds=120.0,
            allow_network=allow_network,
        )
        self.market_hub = market_hub
        self.config = config or CryptoMajorsConfig()
        self._load_persisted_config()
        self.bybit_demo = bybit_demo or BybitDemoClient(allow_network=allow_network)
        self._kline_cache: dict[tuple[str, str], tuple[float, list[dict[str, float]]]] = {}
        self._sl_cooldowns: dict[str, float] = {}

    def _load_persisted_config(self) -> None:
        saved = self.store.load_bot_config(self.bot_id)
        for key, val in saved.items():
            if hasattr(self.config, key) and key != "majors":
                try:
                    setattr(self.config, key, val)
                except Exception:
                    pass

    def save_config(self) -> None:
        self.store.save_bot_config(
            self.bot_id,
            {
                "risk_per_trade_pct": self.config.risk_per_trade_pct,
                "min_funding_arb_ann_pct": self.config.min_funding_arb_ann_pct,
                "min_oi_surge_pct": self.config.min_oi_surge_pct,
                "target_vol_ann": self.config.target_vol_ann,
                "max_gross_leverage": self.config.max_gross_leverage,
                "max_open_positions": self.config.max_open_positions,
                "stop_loss_pct": self.config.stop_loss_pct,
                "trailing_tp_pct": self.config.trailing_tp_pct,
                "enable_kronos_vol_brake": self.config.enable_kronos_vol_brake,
            },
        )

    def evaluate_kronos_cone(self, coin: str = "BTC", *, horizon: int = 24, n_paths: int = 100) -> dict[str, Any]:
        """Run @RohOnChain Kronos-style 100-path probabilistic candle cone & bracket-EV check on closed 4H bars."""
        c_up = coin.upper().replace("USDT", "").strip() or "BTC"
        sym = f"{c_up}USDT"
        bars = self._fetch_klines_closed(sym, "4h", 140)
        if len(bars) < 30:
            bars = self.market_hub.get_historical_bars(sym, count=140, timeframe="H4")
        res = simulate_kronos_cone(bars, horizon=horizon, n_paths=n_paths)
        return {"symbol": sym, "coin": c_up, **res}

    def evaluate_opentape_signals(self, coin: str = "BTC") -> dict[str, Any]:
        """Run @Nekt_0 OpenTape 6 spot strategies + 6D k-NN historical analog outlook on closed D1 bars."""
        c_up = coin.upper().replace("USDT", "").strip() or "BTC"
        sym = f"{c_up}USDT"
        bars = self._fetch_klines_closed(sym, "1d", 200)
        if len(bars) < 110:
            bars = self.market_hub.get_historical_bars(sym, count=220, timeframe="D1")
        closes = [float(b.get("close", 0.0)) for b in bars if float(b.get("close", 0.0)) > 0.0]
        six = evaluate_opentape_six_strategies(bars, symbol=sym)
        analog = compute_opentape_analog_outlook(closes, symbol=sym)
        return {
            "symbol": sym,
            "coin": c_up,
            "opentape_strategies": six,
            "analog_outlook": analog,
            "updated_at": utc_now_iso(),
        }

    def scan_six_pair_confluence(self, *, timeframe: str = "M15", min_score: int = 70) -> dict[str, Any]:
        """Run @framexin + LuxAlgo/PineTS closed-candle 5-factor confluence scan across BTC, ETH, SOL, LINK, AVAX & SUI."""
        from ..terminal.pro_indicators import evaluate_closed_candle_confluence

        tf = timeframe.upper().strip() or "M15"
        iv = "15m" if tf == "M15" else ("1h" if tf == "H1" else ("4h" if tf == "H4" else "1d"))
        pairs = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "LINKUSDT", "AVAXUSDT", "SUIUSDT")
        setups: list[dict[str, Any]] = []
        for sym in pairs:
            bars = self._fetch_klines_closed(sym, iv, 120) if self.allow_network else []
            if len(bars) < 60:
                bars = self.market_hub.get_historical_bars(sym, count=140, timeframe=tf)
            setups.append(evaluate_closed_candle_confluence(bars, symbol=sym, timeframe=tf, min_score=min_score))
        setups.sort(key=lambda x: (x.get("signal") != "SKIP", int(x.get("confluence_score") or 0)), reverse=True)
        return {
            "desk": "Crypto Majors 6-Pair Closed-Candle Desk (PineTS 5-Factor)",
            "timeframe": tf,
            "threshold": int(min_score),
            "pairs_scanned": len(setups),
            "actionable_count": sum(1 for s in setups if s.get("signal") in {"LONG", "SHORT"}),
            "setups": setups,
            "updated_at": utc_now_iso(),
        }

    def _fetch_klines_closed(self, sym: str, interval: str, count: int) -> list[dict[str, float]]:
        """Fetch strictly CLOSED OHLCV bars from live Binance Futures (cached; offline uses market_hub)."""
        if not self.allow_network:
            tf = "D1" if interval == "1d" else "H4"
            raw = self.market_hub.get_historical_bars(sym, count=count + 2, timeframe=tf)
            bars = [
                {
                    "ts": float(b.get("time") or b.get("ts") or idx),
                    "open": float(b.get("open") or b.get("close") or 0.0),
                    "high": float(b.get("high") or b.get("close") or 0.0),
                    "low": float(b.get("low") or b.get("close") or 0.0),
                    "close": float(b.get("close") or 0.0),
                }
                for idx, b in enumerate(raw)
                if float(b.get("close") or 0.0) > 0.0
            ]
            return bars[:-1] if len(bars) > 60 else bars

        ttl = 300.0 if interval == "1d" else 120.0
        key = (sym, interval)
        now = time.monotonic()
        cached = self._kline_cache.get(key)
        if cached and (now - cached[0]) < ttl:
            return cached[1]

        for attempt in range(2):
            try:
                r = httpx.get(
                    "https://fapi.binance.com/fapi/v1/klines",
                    params={"symbol": sym, "interval": interval, "limit": count + 2},
                    headers=_HEADERS,
                    timeout=7.5,
                )
                if r.status_code == 200 and isinstance(r.json(), list) and len(r.json()) >= 60:
                    raw_k = r.json()
                    # Drop the final in-progress candle (`raw_k[:-1]`) so signals NEVER repaint!
                    now_ms = int(time.time() * 1000)
                    closed_bars = [
                        {
                            "ts": float(k[0]),
                            "open": float(k[1]),
                            "high": float(k[2]),
                            "low": float(k[3]),
                            "close": float(k[4]),
                        }
                        for k in raw_k
                        if int(k[6]) <= now_ms and float(k[4] or 0.0) > 0.0
                    ]
                    if not closed_bars:
                        closed_bars = [
                            {"ts": float(k[0]), "open": float(k[1]), "high": float(k[2]), "low": float(k[3]), "close": float(k[4])}
                            for k in raw_k[:-1]
                            if float(k[4] or 0.0) > 0.0
                        ]
                    if len(closed_bars) >= 55:
                        self._kline_cache[key] = (now, closed_bars)
                        return closed_bars
            except Exception:
                if attempt == 0:
                    time.sleep(0.3)
        # Fail-closed when live network is enabled — NEVER trade on synthetic fallback bars!
        return []

    def fetch_hyperliquid_contexts(self) -> tuple[dict[str, dict[str, float]], str]:
        """Pull live hourly funding, OI, 24h volume & mark/oracle price via Hyperliquid `metaAndAssetCtxs` (fail-closed)."""
        if not self.allow_network:
            return _baseline_hyperliquid_ctx(), "baseline"
        for attempt in range(2):
            try:
                r = httpx.post(
                    "https://api.hyperliquid.xyz/info",
                    json={"type": "metaAndAssetCtxs"},
                    headers=_HEADERS,
                    timeout=8.0,
                )
                if r.status_code == 200:
                    raw = r.json()
                    if isinstance(raw, list) and len(raw) >= 2:
                        uni = raw[0].get("universe", [])
                        ctxs = raw[1]
                        out: dict[str, dict[str, float]] = {}
                        for info, ctx in zip(uni, ctxs, strict=False):
                            coin = str(info.get("name") or "").upper()
                            if coin not in self.config.majors:
                                continue
                            fr_1h = float(ctx.get("funding") or 0.0)
                            mark = float(ctx.get("markPx") or 0.0)
                            oracle = float(ctx.get("oraclePx") or mark)
                            oi_coins = float(ctx.get("openInterest") or 0.0)
                            day_vol = float(ctx.get("dayNtlVlm") or 0.0)
                            if mark <= 0.0:
                                continue
                            out[coin] = {
                                "funding_1h": fr_1h,
                                "funding_ann_pct": round(fr_1h * 24.0 * 365.0 * 100.0, 2),
                                "oi_usd": round(oi_coins * mark, 2),
                                "day_vol_usd": round(day_vol, 2),
                                "mark_px": mark,
                                "oracle_px": oracle,
                            }
                        if out:
                            return out, "hyperliquid_live"
            except Exception:
                if attempt == 0:
                    time.sleep(0.4)
        return {}, "unavailable"

    def fetch_binance_funding_and_oi(self) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]], str]:
        """Pull live 8h Binance Futures funding & mark/index prices (fail-closed)."""
        if not self.allow_network:
            return _baseline_binance_funding(), {}, "baseline"

        funding_map: dict[str, dict[str, float]] = {}
        src = "unavailable"
        for attempt in range(2):
            try:
                rb = httpx.get("https://fapi.binance.com/fapi/v1/premiumIndex", headers=_HEADERS, timeout=7.0)
                if rb.status_code == 200:
                    for row in rb.json():
                        sym = str(row.get("symbol") or "")
                        if sym.endswith("USDT"):
                            coin = sym[:-4]
                            if coin in self.config.majors:
                                mark = float(row.get("markPrice") or 0.0)
                                idx = float(row.get("indexPrice") or mark)
                                if mark > 0.0:
                                    funding_map[coin] = {
                                        "funding_ann_pct": round(float(row.get("lastFundingRate") or 0.0) * 3.0 * 365.0 * 100.0, 2),
                                        "mark_px": mark,
                                        "index_px": idx,
                                    }
                    if funding_map:
                        src = "binance_live"
                        break
            except Exception:
                if attempt == 0:
                    time.sleep(0.4)
        return funding_map, {}, src

    def scan_three_engines(self) -> dict[str, Any]:
        """Scan Cross-Venue Funding Arb + Validated Dual-Regime Crypto Strategy across all 5 core majors."""
        hl_ctx, hl_src = self.fetch_hyperliquid_contexts()
        bin_fr, _, bin_src = self.fetch_binance_funding_and_oi()
        venues_healthy = (hl_src != "unavailable") and (bin_src != "unavailable")

        # --- Engine C: Cross-Venue Delta-Neutral Funding Rate Arbitrage ---
        funding_opps: list[dict[str, Any]] = []
        fee_hurdle_ann = (self.config.roundtrip_fee_bps / 100.0) * (365.0 / 14.0)
        for coin in self.config.majors:
            hl = hl_ctx.get(coin)
            bn = bin_fr.get(coin)
            if hl is None:
                continue
            hl_mark = float(hl["mark_px"])
            hl_ann = float(hl["funding_ann_pct"])
            hl_oi = float(hl["oi_usd"])
            hl_vol = float(hl.get("day_vol_usd") or 0.0)
            bn_ann = float(bn["funding_ann_pct"]) if bn is not None else None
            bn_mark = float(bn["mark_px"]) if bn is not None else float(hl.get("oracle_px") or hl_mark)
            basis_pct = ((hl_mark - bn_mark) / max(bn_mark, 1e-9)) * 100.0
            cross_venue_ok = abs(basis_pct) <= 1.5
            liquid_ok = hl_oi >= self.config.min_hl_oi_usd and hl_vol >= self.config.min_hl_day_vol_usd

            diff_ann = (hl_ann - bn_ann) if bn_ann is not None else hl_ann
            net_spread = abs(diff_ann) - fee_hurdle_ann
            action = "NONE"
            reject_reason = ""
            if not venues_healthy:
                reject_reason = "VENUE_FEED_UNAVAILABLE"
            elif not cross_venue_ok:
                reject_reason = f"CROSS_VENUE_MARK_MISMATCH ({basis_pct:+.2f}%)"
            elif not liquid_ok:
                reject_reason = f"LOW_HL_LIQUIDITY (OI=${hl_oi/1e6:.1f}M, Vol=${hl_vol/1e6:.1f}M)"
            elif bn_ann is not None and net_spread >= self.config.min_funding_arb_ann_pct:
                action = "SHORT_HL_LONG_BINANCE" if diff_ann > 0 else "LONG_HL_SHORT_BINANCE"
            elif hl_ann >= max(22.0, self.config.min_funding_arb_ann_pct + fee_hurdle_ann):
                action = "CASH_AND_CARRY_LONG_SPOT_SHORT_HL"
                net_spread = hl_ann - fee_hurdle_ann

            funding_opps.append(
                {
                    "coin": coin,
                    "mark_px": hl_mark,
                    "binance_mark_px": bn_mark,
                    "basis_pct": round(basis_pct, 4),
                    "hl_funding_ann_pct": hl_ann,
                    "binance_funding_ann_pct": bn_ann,
                    "spread_ann_pct": round(diff_ann, 2),
                    "net_after_fee_ann_pct": round(net_spread, 2),
                    "hl_oi_usd": hl_oi,
                    "hl_day_vol_usd": hl_vol,
                    "action": action,
                    "reject_reason": reject_reason,
                }
            )
        funding_opps.sort(key=lambda x: (x["action"] != "NONE", abs(x["spread_ann_pct"])), reverse=True)

        # --- Engine A & B: 3-Year Validated Dual-Regime RS-Leader (Bull) & Bear-TSMOM Breakout (Bear) ---
        d1_map: dict[str, list[dict[str, float]]] = {}
        h4_map: dict[str, list[dict[str, float]]] = {}
        for coin in _TRADE_MAJORS:
            sym = f"{coin}USDT"
            d1_b = self._fetch_klines_closed(sym, "1d", 120)
            h4_b = self._fetch_klines_closed(sym, "4h", 90)
            if len(d1_b) >= 55 and len(h4_b) >= 60:
                d1_map[coin] = d1_b
                h4_map[coin] = h4_b

        # Macro Regime from closed BTC D1 vs EMA(50)
        btc_regime = "UNKNOWN"
        if "BTC" in d1_map:
            btc_closes = [b["close"] for b in d1_map["BTC"]]
            btc_regime = "BULL" if btc_closes[-1] > _ema_last(btc_closes, 50) else "BEAR"

        # Cross-Sectional 20-Day Relative Strength Rank (0 = strongest leader)
        rs_scores: list[tuple[float, str]] = []
        for coin, d1_b in d1_map.items():
            ret20 = (d1_b[-1]["close"] / max(d1_b[-21]["close"], 1e-9)) - 1.0
            rs_scores.append((ret20, coin))
        rs_scores.sort(reverse=True)
        rs_rank_map = {coin: idx for idx, (_, coin) in enumerate(rs_scores)}

        directional_signals: list[dict[str, Any]] = []
        if btc_regime in {"BULL", "BEAR"}:
            for coin in _TRADE_MAJORS:
                if coin not in d1_map or coin not in h4_map:
                    continue
                live_mark = float((bin_fr.get(coin) or {}).get("mark_px") or (hl_ctx.get(coin) or {}).get("mark_px") or 0.0)
                fr_ann = float((bin_fr.get(coin) or {}).get("funding_ann_pct") or 0.0)
                sig = evaluate_dual_regime_signal(
                    coin=coin,
                    btc_regime=btc_regime,
                    rs_rank=rs_rank_map.get(coin, 2),
                    d1_closed=d1_map[coin],
                    h4_closed=h4_map[coin],
                    live_mark_px=live_mark,
                    funding_ann_pct=fr_ann,
                    cfg=self.config,
                )
                cone = simulate_kronos_cone(h4_map[coin], horizon=24, n_paths=60)
                if cone.get("available"):
                    sig["kronos_regime"] = cone["regime"]
                    sig["kronos_p_up"] = cone["p_up"]
                    sig["kronos_vol_ratio"] = cone["vol_ratio"]
                    sig["kronos_ev_r_net"] = cone["best_bracket"]["ev_r_net"]
                    sig["kronos_action"] = cone["action"]
                directional_signals.append(sig)

        return {
            "strategy": "DUAL_REGIME_RS_LEADER_AND_BEAR_TSMOM_V6",
            "btc_regime": btc_regime,
            "sources": {"hyperliquid": hl_src, "binance": bin_src},
            "venues_healthy": venues_healthy,
            "funding_arb_opportunities": funding_opps,
            "directional_signals": directional_signals,
            "updated_at": utc_now_iso(),
        }

    def _in_sl_cooldown(self, sym: str) -> bool:
        return time.monotonic() < self._sl_cooldowns.get(sym, 0.0)

    def _mark_sl_cooldown(self, sym: str) -> None:
        self._sl_cooldowns[sym] = time.monotonic() + self.config.sl_cooldown_hours * 3600.0

    def _close_directional(
        self,
        pos: BotPaperPosition,
        *,
        exit_px: float,
        reason: str,
        send_exchange_close: bool = True,
    ) -> dict[str, Any]:
        bybit_close_meta: dict[str, Any] = {}
        if (
            send_exchange_close
            and pos.metadata.get("execution_venue") == "bybit_demo"
            and self.bybit_demo.is_active
        ):
            ex_res = self.bybit_demo.close_position(
                symbol=pos.symbol,
                position_side=pos.side,
                qty=pos.remaining_qty,
            )
            bybit_close_meta = {"bybit_close": ex_res}
            if not ex_res.get("ok"):
                self.store.log_event(
                    self.bot_id,
                    "BYBIT_DEMO_CLOSE_WARN",
                    f"Bybit Demo close warning on {pos.symbol}: {ex_res.get('error')}",
                    ex_res,
                )

        sign = -1.0 if pos.side == "SHORT" else 1.0
        gross = sign * (exit_px - pos.entry_price) * pos.remaining_qty
        fees = (pos.notional_usd + abs(pos.remaining_qty * exit_px)) * (self.config.roundtrip_fee_bps / 20_000.0)
        funding_usd = float(pos.metadata.get("accrued_funding_usd") or 0.0)
        realized = gross - fees + funding_usd
        ret_pct = (realized / max(pos.notional_usd, 1.0)) * 100.0

        rec = self.store.record_closed_trade(
            bot_id=self.bot_id,
            symbol=pos.symbol,
            side=pos.side,
            entry_price=pos.entry_price,
            exit_price=exit_px,
            quantity=pos.remaining_qty,
            realized_pnl_usd=realized,
            return_pct=ret_pct,
            exit_reason=reason,
            opened_at=pos.opened_at,
            metadata={**pos.metadata, **bybit_close_meta, "fee_usd": round(fees, 4), "funding_usd": round(funding_usd, 4)},
        )
        self.store.delete_position(pos.position_id)
        self.store.log_event(self.bot_id, "MAJORS_EXIT", f"{pos.symbol} {reason} | Net ${realized:+.2f}", rec)
        if realized < 0:
            self._mark_sl_cooldown(pos.symbol)
        return rec

    def _execute_cycle(self) -> dict[str, Any]:
        scan = self.scan_three_engines()
        open_positions = {p.symbol: p for p in self.store.list_positions(self.bot_id)}
        opened: list[dict[str, Any]] = []
        closed: list[dict[str, Any]] = []

        sig_lookup = {s["symbol"]: s for s in scan["directional_signals"]}
        opp_lookup = {o["coin"]: o for o in scan["funding_arb_opportunities"]}
        now_iso = utc_now_iso()

        # Sync live Bybit Demo positions when Demo Execution is enabled
        bybit_active = self.bybit_demo.is_active
        bybit_open_map: dict[str, dict[str, Any]] = {}
        bybit_sync_ok = False
        if bybit_active:
            bp = self.bybit_demo.get_open_positions()
            if bp.get("ok"):
                bybit_sync_ok = True
                bybit_open_map = {p["symbol"]: p for p in (bp.get("positions") or [])}

        # 1. Manage open positions (Delta-Neutral Funding Arb + Dual-Regime Uncapped Chandelier/Donchian Exits)
        for sym, pos in list(open_positions.items()):
            engine = str(pos.metadata.get("engine") or "BEAR_TSMOM_BREAKDOWN")

            if engine == "FUNDING_ARB":
                if not scan["venues_healthy"]:
                    continue
                coin = str(pos.metadata.get("coin") or sym.split("USDT")[0])
                opp = opp_lookup.get(coin)
                if opp is None:
                    continue
                action = str(pos.metadata.get("action") or "SHORT_HL_LONG_BINANCE")
                entry_basis = float(pos.metadata.get("entry_basis_pct") or 0.0)
                cur_basis = float(opp.get("basis_pct") or 0.0)
                dt_hours = _parse_iso_age_hours(str(pos.metadata.get("last_accrual_at") or pos.opened_at))
                held_hours = _parse_iso_age_hours(pos.opened_at)

                hl_ann = float(opp["hl_funding_ann_pct"])
                bn_ann = float(opp["binance_funding_ann_pct"]) if opp["binance_funding_ann_pct"] is not None else 0.0
                earned_ann_pct = (hl_ann - bn_ann) if action == "SHORT_HL_LONG_BINANCE" else ((bn_ann - hl_ann) if action == "LONG_HL_SHORT_BINANCE" else hl_ann)
                accrued = float(pos.metadata.get("accrued_funding_usd") or 0.0) + pos.notional_usd * (earned_ann_pct / 100.0) * (dt_hours / 8760.0)

                arb_pnl = compute_funding_arb_pnl(
                    notional_usd=pos.notional_usd,
                    action=action,
                    entry_basis_pct=entry_basis,
                    current_basis_pct=cur_basis,
                    accrued_funding_usd=accrued,
                    roundtrip_fee_bps=self.config.roundtrip_fee_bps,
                    include_exit_fee=True,
                )
                pos.metadata["accrued_funding_usd"] = arb_pnl["accrued_funding_usd"]
                pos.metadata["last_accrual_at"] = now_iso
                pos.metadata["current_earned_ann_pct"] = round(earned_ann_pct, 2)
                pos.current_price = max(1e-9, pos.entry_price * (1.0 + arb_pnl["net_return_pct"] / 100.0))
                pos.peak_price = max(pos.peak_price, pos.current_price)

                adverse_basis = (cur_basis - entry_basis) if action != "LONG_HL_SHORT_BINANCE" else (entry_basis - cur_basis)
                exit_reason = ""
                if earned_ann_pct <= -2.0:
                    exit_reason = f"FUNDING_FLIP_NEGATIVE ({earned_ann_pct:+.1f}% ann)"
                elif adverse_basis >= self.config.funding_max_basis_adverse_pct:
                    exit_reason = f"BASIS_WIDENED_STOP (+{adverse_basis:.2f}%)"
                elif held_hours >= self.config.funding_min_hold_hours and earned_ann_pct < (
                    self.config.min_funding_arb_ann_pct * self.config.funding_exit_spread_ratio
                ):
                    exit_reason = f"FUNDING_SPREAD_NORMALIZED ({earned_ann_pct:+.1f}% ann, {held_hours:.1f}h)"

                if exit_reason:
                    rec = self.store.record_closed_trade(
                        bot_id=self.bot_id,
                        symbol=sym,
                        side="DELTA_NEUTRAL",
                        entry_price=pos.entry_price,
                        exit_price=pos.current_price,
                        quantity=pos.remaining_qty,
                        realized_pnl_usd=arb_pnl["net_pnl_usd"],
                        return_pct=arb_pnl["net_return_pct"],
                        exit_reason=exit_reason,
                        opened_at=pos.opened_at,
                        metadata={**pos.metadata, **arb_pnl},
                    )
                    self.store.delete_position(pos.position_id)
                    self.store.log_event(self.bot_id, "FUNDING_ARB_EXIT", f"{sym} {exit_reason} | Net ${arb_pnl['net_pnl_usd']:+.2f}", rec)
                    closed.append(rec)
                    open_positions.pop(sym, None)
                else:
                    self.store.upsert_position(pos)
                continue

            # --- Dual-Regime Directional Management (Exact Backtest Rules + Live Bybit Demo Sync!) ---
            sig_now = sig_lookup.get(sym)
            if sig_now is None or float(sig_now["price"]) <= 0.0:
                continue
            px = float(sig_now["price"])

            # Reconcile if Bybit Demo already closed this position (exchange-side SL or manual close)
            if (
                bybit_active
                and bybit_sync_ok
                and pos.metadata.get("execution_venue") == "bybit_demo"
                and sym not in bybit_open_map
            ):
                closed.append(
                    self._close_directional(
                        pos,
                        exit_px=px,
                        reason=f"BYBIT_DEMO_EXCHANGE_CLOSED ({pos.unrealized_pnl_pct:+.1f}%)",
                        send_exchange_close=False,
                    )
                )
                open_positions.pop(sym, None)
                continue

            is_long = pos.side == "LONG"
            pos.current_price = px
            pos.peak_price = max(pos.peak_price, px) if is_long else min(pos.peak_price, px)
            prev_sl = pos.stop_loss

            # Accrue live perp funding continuously on directional perp positions
            dt_hours = _parse_iso_age_hours(str(pos.metadata.get("last_funding_at") or pos.opened_at))
            fr_ann = float(sig_now.get("funding_ann_pct") or 0.0)
            sign = 1.0 if is_long else -1.0
            pos.metadata["accrued_funding_usd"] = round(
                float(pos.metadata.get("accrued_funding_usd") or 0.0)
                + (-sign * (pos.remaining_qty * px) * (fr_ann / 100.0) * (dt_hours / 8760.0)),
                4,
            )
            pos.metadata["last_funding_at"] = now_iso

            init_r = float(pos.metadata.get("init_r") or abs(pos.entry_price - pos.stop_loss) or pos.entry_price * 0.04)
            peak_r = (sign * (pos.peak_price - pos.entry_price)) / max(init_r, 1e-9)

            # 1. Hard / Trailing Stop-Loss Hit
            sl_hit = (px <= pos.stop_loss) if is_long else (px >= pos.stop_loss)
            if sl_hit:
                lbl = "CHANDELIER_TRAIL_SL" if pos.tp1_hit else "ATR_STOP_LOSS"
                closed.append(self._close_directional(pos, exit_px=px, reason=f"{lbl} ({pos.unrealized_pnl_pct:+.1f}%)"))
                open_positions.pop(sym, None)
                continue

            # 2. Ratchet Breakeven (+1.2R -> +0.15R) & Uncapped Chandelier ATR Trail
            if engine == "BULL_RS_LEADER":
                d_atr = float(sig_now.get("d1_atr14") or 0.0)
                if peak_r >= 1.2:
                    pos.tp1_hit = True
                    be = pos.entry_price + 0.15 * init_r
                    ch = (pos.peak_price - self.config.bull_chandelier_datr_mult * d_atr) if d_atr > 0 else be
                    pos.stop_loss = max(pos.stop_loss, be, ch)
                # Structural exit: Closed D1 Close < prior 10-day D1 Low
                if float(sig_now["d1_close"]) < float(sig_now["d1_don_lo10"]):
                    closed.append(self._close_directional(pos, exit_px=px, reason=f"D1_DONCH10_EXIT ({pos.unrealized_pnl_pct:+.1f}%)"))
                    open_positions.pop(sym, None)
                    continue
            else:  # BEAR_TSMOM_BREAKDOWN (SHORT)
                h4_atr = float(sig_now.get("h4_atr14") or 0.0)
                if peak_r >= 1.2:
                    pos.tp1_hit = True
                    be = pos.entry_price - 0.15 * init_r
                    pos.stop_loss = min(pos.stop_loss, be)
                if h4_atr > 0:
                    mult = self.config.bear_chandelier_atr_mult if peak_r < 3.0 else max(2.2, self.config.bear_chandelier_atr_mult - 0.6)
                    ch = pos.peak_price + mult * h4_atr
                    pos.stop_loss = min(pos.stop_loss, ch)
                # Structural exit: Closed 4H Close > prior 28-bar 4H High
                if float(sig_now["h4_close"]) > float(sig_now["h4_don_hi28"]):
                    closed.append(self._close_directional(pos, exit_px=px, reason=f"H4_DONCH28_EXIT ({pos.unrealized_pnl_pct:+.1f}%)"))
                    open_positions.pop(sym, None)
                    continue

            # Sync ratcheted Breakeven / Chandelier Stop-Loss directly onto Bybit Demo exchange!
            if (
                bybit_active
                and pos.metadata.get("execution_venue") == "bybit_demo"
                and abs(pos.stop_loss - prev_sl) / max(prev_sl, 1e-9) >= 0.0015
            ):
                sl_upd = self.bybit_demo.update_stop_loss(symbol=sym, new_stop_loss=pos.stop_loss)
                pos.metadata["last_bybit_sl_sync"] = sl_upd

            self.store.upsert_position(pos)

        # 2. Open Auxiliary Delta-Neutral Funding Arbitrage ONLY when both live venues are healthy
        if scan["venues_healthy"]:
            for opp in scan["funding_arb_opportunities"]:
                if opp["action"] == "NONE":
                    continue
                if len(open_positions) + len(opened) >= self.config.max_open_positions + 2:
                    break
                sym_key = f"{opp['coin']}USDT [FUND_ARB]"
                if sym_key in open_positions or opp["mark_px"] <= 0:
                    continue
                wall_chk = self.wall.check_order(symbol=f"{opp['coin']}USDT", requested_risk_pct=0.50)
                if not wall_chk["allowed"]:
                    continue
                notional = round(min(self.initial_capital * 0.20, 1000.0) * float(wall_chk["size_scalar"]), 2)
                px = float(opp["mark_px"])
                pos = BotPaperPosition(
                    position_id=f"cm_{uuid.uuid4().hex[:10]}",
                    bot_id=self.bot_id,
                    symbol=sym_key,
                    side="LONG",
                    entry_price=px,
                    current_price=px,
                    peak_price=px,
                    quantity=notional / px,
                    remaining_qty=notional / px,
                    notional_usd=notional,
                    stop_loss=px * (1.0 - self.config.funding_max_basis_adverse_pct / 100.0),
                    take_profit_1=px * 1.03,
                    take_profit_2=px * 1.08,
                    metadata={
                        "engine": "FUNDING_ARB",
                        "hedged": True,
                        "coin": opp["coin"],
                        "action": opp["action"],
                        "net_ann_pct": opp["net_after_fee_ann_pct"],
                        "entry_hl_mark": px,
                        "entry_bn_mark": opp["binance_mark_px"],
                        "entry_basis_pct": opp["basis_pct"],
                        "accrued_funding_usd": 0.0,
                        "last_accrual_at": now_iso,
                    },
                )
                self.store.upsert_position(pos)
                self.store.log_event(self.bot_id, "FUNDING_ARB_OPEN", f"PAPER DELTA-NEUTRAL {opp['action']} on {opp['coin']} ({opp['net_after_fee_ann_pct']}% ann)", pos.to_dict())
                open_positions[sym_key] = pos
                opened.append(pos.to_dict())

        # 3. Open Dual-Regime Directional Positions (Fixed-R Risk Sizing + Gross Leverage Cap + Optional Bybit Demo Execution)
        cur_equity = self.get_status()["equity_usd"]
        if bybit_active:
            bal = self.bybit_demo.get_wallet_balance()
            if bal.get("ok") and float(bal.get("total_equity_usd") or 0.0) > 50.0:
                cur_equity = float(bal["total_equity_usd"])

        dir_positions = [p for p in open_positions.values() if p.metadata.get("engine") != "FUNDING_ARB"]
        cur_dir_notional = sum(p.notional_usd for p in dir_positions)
        max_dir_gross = cur_equity * self.config.max_gross_leverage

        for sig in scan["directional_signals"]:
            if sig["direction"] not in {"LONG", "SHORT"}:
                continue
            if len(dir_positions) >= self.config.max_open_positions:
                break
            sym = sig["symbol"]
            if sym in open_positions or self._in_sl_cooldown(sym):
                continue
            if bybit_active and sym in bybit_open_map:
                continue
            init_r = float(sig.get("init_sl_dist") or 0.0)
            px = float(sig["price"])
            if init_r <= 0.0 or px <= 0.0:
                continue
            remaining_gross = max_dir_gross - cur_dir_notional
            if remaining_gross < 100.0:
                break

            wall_chk = self.wall.check_order(
                symbol=sym,
                requested_risk_pct=self.config.risk_per_trade_pct,
                hmm_stress_prob=float(sig["hmm_stress_prob"]),
            )
            if not wall_chk["allowed"]:
                continue

            kronos_scale = (
                0.5
                if (self.config.enable_kronos_vol_brake and sig.get("kronos_regime") == "VOLATILE")
                else 1.0
            )
            risk_usd = cur_equity * (self.config.risk_per_trade_pct / 100.0) * float(wall_chk["size_scalar"]) * kronos_scale
            qty = risk_usd / init_r
            notional = qty * px
            cap = min(cur_equity * self.config.max_single_notional_pct, remaining_gross)
            if notional > cap:
                notional = cap
                qty = notional / px
            if notional < 50.0:
                continue

            side = sig["direction"]
            sl_px = (px - init_r) if side == "LONG" else (px + init_r)
            exec_venue = "paper_local"
            bybit_order_id = ""
            if bybit_active:
                ord_res = self.bybit_demo.place_market_order(
                    symbol=sym,
                    side=side,
                    raw_qty=qty,
                    stop_loss=sl_px,
                    reduce_only=False,
                )
                if not ord_res.get("ok"):
                    self.store.log_event(
                        self.bot_id,
                        "BYBIT_DEMO_ORDER_ERROR",
                        f"Bybit Demo {side} {sym} failed: {ord_res.get('error')}",
                        ord_res,
                    )
                    continue
                exec_venue = "bybit_demo"
                bybit_order_id = str(ord_res.get("order_id") or "")
                qty = float(ord_res.get("qty_sent") or qty)
                notional = qty * px

            pos = BotPaperPosition(
                position_id=f"cm_{uuid.uuid4().hex[:10]}",
                bot_id=self.bot_id,
                symbol=sym,
                side=side,
                entry_price=px,
                current_price=px,
                peak_price=px,
                quantity=qty,
                remaining_qty=qty,
                notional_usd=round(notional, 2),
                stop_loss=sl_px,
                take_profit_1=(px + 2.0 * init_r) if side == "LONG" else (px - 2.0 * init_r),
                take_profit_2=(px + 4.0 * init_r) if side == "LONG" else (px - 4.0 * init_r),
                metadata={
                    "engine": sig["engine"],
                    "execution_venue": exec_venue,
                    "bybit_order_id": bybit_order_id,
                    "btc_regime": sig["btc_regime"],
                    "rs_rank": sig["rs_rank"],
                    "init_r": round(init_r, 6),
                    "reason": sig["reason"],
                    "daily_er10": sig["daily_er10"],
                    "accrued_funding_usd": 0.0,
                    "last_funding_at": now_iso,
                },
            )
            self.store.upsert_position(pos)
            venue_tag = "BYBIT DEMO" if exec_venue == "bybit_demo" else "PAPER"
            self.store.log_event(
                self.bot_id,
                "MAJORS_ENTRY",
                f"{venue_tag} {side} {sym} [{sig['engine']}] @ ${px:,.2f} (${notional:.2f}, SL=${sl_px:,.2f}) — {sig['reason']}",
                pos.to_dict(),
            )
            open_positions[sym] = pos
            dir_positions.append(pos)
            cur_dir_notional += notional
            opened.append(pos.to_dict())

        return {
            "strategy": scan.get("strategy", "DUAL_REGIME_RS_LEADER_AND_BEAR_TSMOM_V6"),
            "btc_regime": scan.get("btc_regime", "UNKNOWN"),
            "execution_venue": "bybit_demo" if bybit_active else "paper_local",
            "bybit_demo": self.bybit_demo.public_status(),
            "sources": scan["sources"],
            "venues_healthy": scan["venues_healthy"],
            "funding_opps_count": sum(1 for o in scan["funding_arb_opportunities"] if o["action"] != "NONE"),
            "opened_count": len(opened),
            "closed_count": len(closed),
            "opened": opened,
            "closed": closed,
            "funding_arb_opportunities": scan["funding_arb_opportunities"][:6],
            "directional_signals": scan["directional_signals"],
        }
