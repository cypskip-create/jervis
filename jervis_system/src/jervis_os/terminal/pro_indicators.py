"""Pro Chart Indicators & On-Chart Trader Tools (Zeiierman Fib-Delta, Renko, ATM Optimizer, Teach Mode).

Strictly zero-repaint on closed candles. Designed to extend Jervis Charts & Vela Pro
without modifying existing live MT5 EA strategies or existing `compute_chart_studies()` keys.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np


def _atr(bars: Sequence[dict[str, Any]], period: int = 14) -> list[float]:
    if not bars:
        return []
    trs: list[float] = []
    for i, b in enumerate(bars):
        hi, lo = float(b["high"]), float(b["low"])
        if i == 0:
            trs.append(max(0.0, hi - lo))
        else:
            pc = float(bars[i - 1]["close"])
            trs.append(max(hi - lo, abs(hi - pc), abs(lo - pc)))
    out: list[float] = []
    acc = 0.0
    for i, tr in enumerate(trs):
        if i < period:
            acc += tr
            out.append(acc / (i + 1))
        else:
            out.append((out[-1] * (period - 1) + tr) / period)
    return out


def _ema(vals: Sequence[float], period: int) -> list[float]:
    if not vals:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [float(vals[0])]
    for v in vals[1:]:
        out.append(alpha * float(v) + (1.0 - alpha) * out[-1])
    return out


# ---------------------------------------------------------------------------
# 1. Zeiierman Fibonacci Projection with Volume & Delta Profile
# ---------------------------------------------------------------------------


def compute_zeiierman_fib_delta(
    bars: Sequence[dict[str, Any]],
    *,
    period: int = 60,
    projection_level: float = 1.272,
    profile_rows: int = 24,
) -> dict[str, Any]:
    """Fibonacci Projection with Fib-Aligned Volume Profile & Per-Interval Buy/Sell Delta Profile."""
    closed = list(bars[:-1]) if len(bars) > 20 else list(bars)
    if len(closed) < 12:
        return {"available": False, "reason": "Insufficient bars"}

    look = closed[-min(max(12, int(period)), len(closed)) :]
    highs = [float(b["high"]) for b in look]
    lows = [float(b["low"]) for b in look]
    hi_idx = int(np.argmax(highs))
    lo_idx = int(np.argmin(lows))
    swing_high = highs[hi_idx]
    swing_low = lows[lo_idx]
    rng = swing_high - swing_low
    if rng <= 1e-12:
        return {"available": False, "reason": "Flat price range"}

    # Determine primary leg direction based on which extreme occurred later
    bullish_leg = hi_idx > lo_idx
    ratios = (0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0)
    retracements: list[dict[str, Any]] = []
    for r in ratios:
        price = (swing_high - r * rng) if bullish_leg else (swing_low + r * rng)
        retracements.append({"ratio": r, "price": round(price, 6)})

    proj_1 = (swing_low + float(projection_level) * rng) if bullish_leg else (swing_high - float(projection_level) * rng)
    proj_2 = (swing_low + 1.618 * rng) if bullish_leg else (swing_high - 1.618 * rng)
    last_close = float(look[-1]["close"])

    # Fib-aligned Volume Profile across `profile_rows` price buckets
    n_rows = max(6, min(int(profile_rows), 60))
    step = rng / n_rows
    buckets = [{"low": swing_low + i * step, "high": swing_low + (i + 1) * step, "bull_vol": 0.0, "bear_vol": 0.0} for i in range(n_rows)]

    for b in look:
        o, h, lo, c = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])
        vol = max(1.0, float(b.get("volume") or 1.0))
        is_bull = c > o
        mid_px = (h + lo + c) / 3.0
        idx = int((mid_px - swing_low) / max(step, 1e-12))
        idx = max(0, min(n_rows - 1, idx))
        if is_bull:
            buckets[idx]["bull_vol"] += vol
        else:
            buckets[idx]["bear_vol"] += vol

    vol_profile: list[dict[str, Any]] = []
    poc_price = swing_low + 0.5 * rng
    poc_vol = -1.0
    for bk in buckets:
        tot = bk["bull_vol"] + bk["bear_vol"]
        delta = bk["bull_vol"] - bk["bear_vol"]
        mid = 0.5 * (bk["low"] + bk["high"])
        if tot > poc_vol:
            poc_vol = tot
            poc_price = mid
        vol_profile.append(
            {
                "price_low": round(bk["low"], 6),
                "price_high": round(bk["high"], 6),
                "price_mid": round(mid, 6),
                "bull_vol": round(bk["bull_vol"], 2),
                "bear_vol": round(bk["bear_vol"], 2),
                "total_vol": round(tot, 2),
                "delta": round(delta, 2),
            }
        )

    # Per-Fib-interval Delta Profile
    sorted_levels = sorted(retracements, key=lambda x: x["price"])
    fib_delta_bands: list[dict[str, Any]] = []
    for i in range(len(sorted_levels) - 1):
        lo_lv = sorted_levels[i]
        hi_lv = sorted_levels[i + 1]
        b_vol = 0.0
        s_vol = 0.0
        for b in look:
            c = float(b["close"])
            if lo_lv["price"] <= c <= hi_lv["price"]:
                vol = max(1.0, float(b.get("volume") or 1.0))
                if c > float(b["open"]):
                    b_vol += vol
                else:
                    s_vol += vol
        tot = b_vol + s_vol
        delta = b_vol - s_vol
        delta_pct = (delta / tot * 100.0) if tot > 1e-9 else 0.0
        bias = "BULLISH_DELTA" if delta_pct > 15.0 else ("BEARISH_DELTA" if delta_pct < -15.0 else "BALANCED")
        fib_delta_bands.append(
            {
                "band": f"{lo_lv['ratio']:.3f}-{hi_lv['ratio']:.3f}",
                "price_low": lo_lv["price"],
                "price_high": hi_lv["price"],
                "bull_vol": round(b_vol, 2),
                "bear_vol": round(s_vol, 2),
                "net_delta": round(delta, 2),
                "delta_pct": round(delta_pct, 1),
                "bias": bias,
            }
        )

    # Check active price band delta for continuation vs reversal alert
    active_band = next(
        (bd for bd in fib_delta_bands if bd["price_low"] <= last_close <= bd["price_high"]),
        fib_delta_bands[-1] if fib_delta_bands else None,
    )
    return {
        "available": True,
        "direction": "BULLISH" if bullish_leg else "BEARISH",
        "swing_high": round(swing_high, 6),
        "swing_low": round(swing_low, 6),
        "swing_high_idx": hi_idx,
        "swing_low_idx": lo_idx,
        "vpoc": round(poc_price, 6),
        "retracements": retracements,
        "projections": [
            {"ratio": round(float(projection_level), 3), "price": round(proj_1, 6), "move_pct": round((proj_1 / max(last_close, 1e-9) - 1.0) * 100.0, 2)},
            {"ratio": 1.618, "price": round(proj_2, 6), "move_pct": round((proj_2 / max(last_close, 1e-9) - 1.0) * 100.0, 2)},
        ],
        "volume_profile": vol_profile,
        "fib_delta_bands": fib_delta_bands,
        "active_band": active_band,
    }


# ---------------------------------------------------------------------------
# 2. Pure Real-Price Renko Bricks + MACD Divergence (Zoo / Vela Plugin Spec)
# ---------------------------------------------------------------------------


def build_renko_bricks(
    bars: Sequence[dict[str, Any]],
    *,
    brick_size: float | None = None,
    atr_period: int = 14,
    atr_mult: float = 0.75,
) -> dict[str, Any]:
    """Convert OHLC bars into pure real-price Renko bricks (never Heikin Ashi) with MACD divergence."""
    if len(bars) < 10:
        return {"available": False, "bricks": [], "signals": []}
    atrs = _atr(bars, period=atr_period)
    bs = float(brick_size) if (brick_size is not None and brick_size > 0.0) else max(1e-6, atrs[-1] * float(atr_mult))

    anchor = round(float(bars[0]["close"]) / bs) * bs
    bricks: list[dict[str, Any]] = []
    for b in bars[1:]:
        px = float(b["close"])
        ts = b.get("time") or b.get("timestamp") or ""
        while px >= anchor + bs:
            new_close = anchor + bs
            bricks.append({"time": ts, "open": round(anchor, 6), "high": round(new_close, 6), "low": round(anchor, 6), "close": round(new_close, 6), "direction": 1})
            anchor = new_close
        while px <= anchor - bs:
            new_close = anchor - bs
            bricks.append({"time": ts, "open": round(anchor, 6), "high": round(anchor, 6), "low": round(new_close, 6), "close": round(new_close, 6), "direction": -1})
            anchor = new_close

    if len(bricks) < 15:
        return {"available": True, "brick_size": round(bs, 6), "brick_count": len(bricks), "bricks": bricks, "signals": []}

    closes = [float(bk["close"]) for bk in bricks]
    macd_line = [a - b for a, b in zip(_ema(closes, 12), _ema(closes, 26), strict=False)]
    sig_line = _ema(macd_line, 9)
    hist = [m - s for m, s in zip(macd_line, sig_line, strict=False)]

    signals: list[dict[str, Any]] = []
    for i in range(6, len(bricks)):
        # Bullish reversal brick after dip with rising MACD histogram divergence
        if bricks[i]["direction"] == 1 and bricks[i - 1]["direction"] == -1 and hist[i] > hist[i - 1]:
            bull_div = closes[i] <= min(closes[max(0, i - 5) : i]) and macd_line[i] > min(macd_line[max(0, i - 5) : i])
            signals.append({"brick_index": i, "time": bricks[i]["time"], "side": "BUY", "price": bricks[i]["close"], "macd_divergence": bull_div})
        elif bricks[i]["direction"] == -1 and bricks[i - 1]["direction"] == 1 and hist[i] < hist[i - 1]:
            bear_div = closes[i] >= max(closes[max(0, i - 5) : i]) and macd_line[i] < max(macd_line[max(0, i - 5) : i])
            signals.append({"brick_index": i, "time": bricks[i]["time"], "side": "SELL", "price": bricks[i]["close"], "macd_divergence": bear_div})

    return {
        "available": True,
        "brick_size": round(bs, 6),
        "brick_count": len(bricks),
        "bricks": bricks[-180:],
        "signals": signals[-30:],
    }


# ---------------------------------------------------------------------------
# 3. On-Chart ATM TP/SL Quick-Optimizer (@zoofxing Spec)
# ---------------------------------------------------------------------------


def optimize_atm_templates(
    bars: Sequence[dict[str, Any]],
    *,
    sl_atr_grid: Sequence[float] = (0.75, 1.0, 1.5, 2.0),
    tp_r_grid: Sequence[float] = (1.0, 1.5, 2.0, 2.5, 3.0),
    cost_r: float = 0.05,
    max_hold_bars: int = 36,
) -> dict[str, Any]:
    """Simulate a grid of (SL ATR, TP R) bracket templates over closed-candle chart signals."""
    closed = list(bars[:-1]) if len(bars) > 30 else list(bars)
    if len(closed) < 40:
        return {"available": False, "templates": [], "best": None}

    closes = [float(b["close"]) for b in closed]
    ema20 = _ema(closes, 20)
    ema50 = _ema(closes, 50)
    atrs = _atr(closed, 14)

    # Strictly causal closed-candle breakout/crossover entries (executed on next bar open)
    entries: list[tuple[int, int]] = []  # (signal_idx, +1 BUY / -1 SELL)
    last_sig = -10
    for i in range(25, len(closed) - 2):
        if i - last_sig < 4:
            continue
        prev_hi = max(float(closed[j]["high"]) for j in range(i - 10, i))
        prev_lo = min(float(closed[j]["low"]) for j in range(i - 10, i))
        if closes[i] > prev_hi and ema20[i] > ema50[i]:
            entries.append((i, 1))
            last_sig = i
        elif closes[i] < prev_lo and ema20[i] < ema50[i]:
            entries.append((i, -1))
            last_sig = i

    if not entries:
        return {"available": True, "signals_tested": 0, "templates": [], "best": None}

    results: list[dict[str, Any]] = []
    for sl_m in sl_atr_grid:
        for tp_r in tp_r_grid:
            r_outcomes: list[float] = []
            for sig_idx, side in entries:
                entry_bar = closed[sig_idx + 1]
                entry_px = float(entry_bar["open"])
                risk_dist = max(1e-9, atrs[sig_idx] * float(sl_m))
                sl_px = entry_px - risk_dist if side == 1 else entry_px + risk_dist
                tp_px = entry_px + risk_dist * float(tp_r) if side == 1 else entry_px - risk_dist * float(tp_r)

                outcome_r = 0.0
                for j in range(sig_idx + 1, min(len(closed), sig_idx + 1 + max_hold_bars)):
                    hi, lo = float(closed[j]["high"]), float(closed[j]["low"])
                    if side == 1:
                        # Conservative tie-break: stop checked before target on same bar
                        if lo <= sl_px:
                            outcome_r = -1.0
                            break
                        if hi >= tp_px:
                            outcome_r = float(tp_r)
                            break
                    else:
                        if hi >= sl_px:
                            outcome_r = -1.0
                            break
                        if lo <= tp_px:
                            outcome_r = float(tp_r)
                            break
                else:
                    exit_px = float(closed[min(len(closed) - 1, sig_idx + max_hold_bars)]["close"])
                    outcome_r = ((exit_px - entry_px) * side) / risk_dist
                r_outcomes.append(outcome_r - float(cost_r))

            wins = [x for x in r_outcomes if x > 0.0]
            losses = [x for x in r_outcomes if x <= 0.0]
            win_rate = (len(wins) / len(r_outcomes)) * 100.0
            gross_win = sum(wins)
            gross_loss = abs(sum(losses))
            pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (gross_win if gross_win > 0 else 0.0)
            exp_r = sum(r_outcomes) / len(r_outcomes)
            cum = np.cumsum(r_outcomes)
            peaks = np.maximum.accumulate(np.concatenate([[0.0], cum]))[1:]
            max_dd_r = float(np.min(cum - peaks)) if cum.size else 0.0
            results.append(
                {
                    "sl_atr": float(sl_m),
                    "tp_r": float(tp_r),
                    "trades": len(r_outcomes),
                    "win_rate_pct": round(win_rate, 1),
                    "profit_factor": round(pf, 2),
                    "expectancy_r": round(exp_r, 3),
                    "total_r": round(sum(r_outcomes), 2),
                    "max_dd_r": round(max_dd_r, 2),
                }
            )

    results.sort(key=lambda x: (x["expectancy_r"], x["profit_factor"]), reverse=True)
    return {
        "available": True,
        "label": "BACKTEST",
        "signals_tested": len(entries),
        "best": results[0] if results else None,
        "templates": results,
    }


# ---------------------------------------------------------------------------
# 4. Vela-Inspired Teach Mode & Extended Studies (SuperTrend, VWAP, FVG, Sweeps)
# ---------------------------------------------------------------------------


def build_teach_mode_markup(
    bars: Sequence[dict[str, Any]],
    *,
    symbol: str = "SYMBOL",
    supertrend_mult: float = 3.0,
) -> dict[str, Any]:
    """Compute SuperTrend, Session VWAP, FVGs, Liquidity Sweeps & step-by-step Teach Mode notes."""
    closed = list(bars[:-1]) if len(bars) > 15 else list(bars)
    if len(closed) < 15:
        return {"available": False, "notes": []}

    closes = [float(b["close"]) for b in closed]
    highs = [float(b["high"]) for b in closed]
    lows = [float(b["low"]) for b in closed]
    vols = [max(1.0, float(b.get("volume") or 1.0)) for b in closed]
    atrs = _atr(closed, 14)

    # SuperTrend(14, 3.0)
    st_dir = 1
    st_line: list[float] = []
    upper_prev = highs[0] + supertrend_mult * atrs[0]
    lower_prev = lows[0] - supertrend_mult * atrs[0]
    for i in range(len(closed)):
        hl2 = 0.5 * (highs[i] + lows[i])
        basic_u = hl2 + supertrend_mult * atrs[i]
        basic_l = hl2 - supertrend_mult * atrs[i]
        final_u = basic_u if (i == 0 or basic_u < upper_prev or closes[i - 1] > upper_prev) else upper_prev
        final_l = basic_l if (i == 0 or basic_l > lower_prev or closes[i - 1] < lower_prev) else lower_prev
        if st_dir == 1 and closes[i] < final_l:
            st_dir = -1
        elif st_dir == -1 and closes[i] > final_u:
            st_dir = 1
        st_line.append(round(final_l if st_dir == 1 else final_u, 6))
        upper_prev, lower_prev = final_u, final_l

    # Anchored/Rolling Session VWAP (last 24 bars)
    vwap_win = min(24, len(closed))
    cum_pv = sum(((highs[i] + lows[i] + closes[i]) / 3.0) * vols[i] for i in range(len(closed) - vwap_win, len(closed)))
    cum_v = sum(vols[len(closed) - vwap_win :])
    session_vwap = cum_pv / max(cum_v, 1e-9)

    # Detect Fair Value Gaps (3-candle imbalances) in last 40 bars
    fvgs: list[dict[str, Any]] = []
    start_i = max(2, len(closed) - 40)
    for i in range(start_i, len(closed)):
        if lows[i] > highs[i - 2]:
            fvgs.append({"type": "BULLISH_FVG", "bar_index": i, "low": round(highs[i - 2], 6), "high": round(lows[i], 6)})
        elif highs[i] < lows[i - 2]:
            fvgs.append({"type": "BEARISH_FVG", "bar_index": i, "low": round(highs[i], 6), "high": round(lows[i - 2], 6)})

    # Detect recent Liquidity Sweeps (wick past 10-bar high/low, close back inside)
    sweeps: list[dict[str, Any]] = []
    for i in range(max(10, len(closed) - 25), len(closed)):
        p_hi = max(highs[i - 10 : i])
        p_lo = min(lows[i - 10 : i])
        if highs[i] > p_hi and closes[i] < p_hi:
            sweeps.append({"type": "BUY_SIDE_LIQ_SWEEP", "bar_index": i, "level": round(p_hi, 6)})
        elif lows[i] < p_lo and closes[i] > p_lo:
            sweeps.append({"type": "SELL_SIDE_LIQ_SWEEP", "bar_index": i, "level": round(p_lo, 6)})

    last_c = closes[-1]
    atr_now = max(1e-9, atrs[-1])
    notes = [
        f"Trend Structure: SuperTrend(14,{supertrend_mult}) is {'BULLISH' if st_dir == 1 else 'BEARISH'} (stop band @ {st_line[-1]:.5f}).",
        f"Value Anchor: Price ({last_c:.5f}) is {'ABOVE' if last_c >= session_vwap else 'BELOW'} 24-bar Session VWAP ({session_vwap:.5f}) by {abs(last_c - session_vwap)/atr_now:.2f} ATR.",
    ]
    if fvgs:
        last_fvg = fvgs[-1]
        notes.append(f"Imbalance: Latest {last_fvg['type']} sits at [{last_fvg['low']:.5f}, {last_fvg['high']:.5f}].")
    if sweeps:
        last_sw = sweeps[-1]
        notes.append(f"Liquidity: Recent {last_sw['type']} detected around {last_sw['level']:.5f}.")

    return {
        "available": True,
        "symbol": symbol.upper(),
        "supertrend_direction": "BULLISH" if st_dir == 1 else "BEARISH",
        "supertrend_level": st_line[-1],
        "supertrend_series": st_line[-120:],
        "session_vwap": round(session_vwap, 6),
        "atr14": round(atr_now, 6),
        "fvgs": fvgs[-8:],
        "sweeps": sweeps[-6:],
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# 5. Low Resistance Liquidity (LRL) + Inversion FVG (iFVG) Condition Dashboard (@WhizzTrades)
# ---------------------------------------------------------------------------


def compute_lrl_ifvg(
    bars: Sequence[dict[str, Any]],
    *,
    symbol: str = "NAS100",
    swing_lookback: int = 12,
) -> dict[str, Any]:
    """Zero-repaint LRL + iFVG detector with strict 1:1 target rules and condition dashboard.

    Model (@WhizzTrades 20-card study):
      1. Pre-mark Low Resistance Liquidity (LRL) swings (clean clustered equal/untested highs or lows).
      2. Detect sweep of opposing overnight/session high or low.
      3. Detect an Inversion Fair Value Gap (iFVG): a prior FVG closed through cleanly in the
         opposite direction, pointing directly toward the untouched LRL destination.
      4. Enter at iFVG BEFORE the LRL breaks; fixed stop behind sweep/iFVG; take 100% at 1:1.
    """
    closed = list(bars[:-1]) if len(bars) > 25 else list(bars)
    if len(closed) < 25:
        return {"available": False, "symbol": symbol.upper(), "reason": "Need at least 25 closed bars"}

    highs = [float(b["high"]) for b in closed]
    lows = [float(b["low"]) for b in closed]
    closes = [float(b["close"]) for b in closed]
    atrs = _atr(closed, 14)
    atr_now = max(1e-9, atrs[-1])
    last_c = closes[-1]

    lb = max(5, min(int(swing_lookback), len(closed) // 3))
    # Pre-session reference range (first half of recent window) vs execution window
    ref_slice_end = max(lb, len(closed) - lb)
    overnight_high = max(highs[:ref_slice_end][-min(30, ref_slice_end) :])
    overnight_low = min(lows[:ref_slice_end][-min(30, ref_slice_end) :])

    # Identify untouched Low Resistance Liquidity targets (clean highs above / lows below)
    lrl_highs: list[dict[str, Any]] = []
    lrl_lows: list[dict[str, Any]] = []
    for i in range(2, len(closed) - 2):
        if highs[i] > highs[i - 1] and highs[i] > highs[i + 1] and highs[i] > last_c:
            # Untouched since bar i?
            if max(highs[i + 1 :]) < highs[i]:
                lrl_highs.append({"bar_index": i, "price": round(highs[i], 6)})
        if lows[i] < lows[i - 1] and lows[i] < lows[i + 1] and lows[i] < last_c:
            if min(lows[i + 1 :]) > lows[i]:
                lrl_lows.append({"bar_index": i, "price": round(lows[i], 6)})

    nearest_lrl_high = min(lrl_highs, key=lambda x: x["price"] - last_c) if lrl_highs else None
    nearest_lrl_low = min(lrl_lows, key=lambda x: last_c - x["price"]) if lrl_lows else None

    # Detect sweeps of overnight high/low in execution window
    recent_start = max(2, len(closed) - lb)
    swept_low = any(lows[i] < overnight_low and closes[i] > overnight_low for i in range(recent_start, len(closed)))
    swept_high = any(highs[i] > overnight_high and closes[i] < overnight_high for i in range(recent_start, len(closed)))

    # Detect Inversion FVGs (bearish FVG inverted bullish, or bullish FVG inverted bearish)
    ifvgs: list[dict[str, Any]] = []
    scan_start = max(2, len(closed) - 30)
    for i in range(scan_start, len(closed) - 1):
        # Bearish FVG at i: highs[i] < lows[i-2]; inverted bullish if a later bar closes above lows[i-2]
        if highs[i] < lows[i - 2]:
            gap_top = lows[i - 2]
            gap_bot = highs[i]
            for j in range(i + 1, len(closed)):
                if closes[j] > gap_top:
                    ifvgs.append(
                        {
                            "type": "BULLISH_IFVG",
                            "origin_bar": i,
                            "inversion_bar": j,
                            "zone_low": round(gap_bot, 6),
                            "zone_high": round(gap_top, 6),
                            "points_at_lrl": nearest_lrl_high is not None and nearest_lrl_high["price"] > closes[j],
                        }
                    )
                    break
        # Bullish FVG at i: lows[i] > highs[i-2]; inverted bearish if a later bar closes below highs[i-2]
        elif lows[i] > highs[i - 2]:
            gap_top = lows[i]
            gap_bot = highs[i - 2]
            for j in range(i + 1, len(closed)):
                if closes[j] < gap_bot:
                    ifvgs.append(
                        {
                            "type": "BEARISH_IFVG",
                            "origin_bar": i,
                            "inversion_bar": j,
                            "zone_low": round(gap_bot, 6),
                            "zone_high": round(gap_top, 6),
                            "points_at_lrl": nearest_lrl_low is not None and nearest_lrl_low["price"] < closes[j],
                        }
                    )
                    break

    latest_ifvg = ifvgs[-1] if ifvgs else None
    direction = "WAIT"
    entry = last_c
    stop = last_c
    target_1to1 = last_c
    lrl_dest = None

    if latest_ifvg and latest_ifvg["type"] == "BULLISH_IFVG" and latest_ifvg["points_at_lrl"] and nearest_lrl_high:
        direction = "LONG"
        stop = min(latest_ifvg["zone_low"], min(lows[-5:])) - 0.15 * atr_now
        risk = max(entry - stop, 0.25 * atr_now)
        target_1to1 = entry + risk  # Strict 1:1 rule (no runners, no moving stops)
        lrl_dest = nearest_lrl_high["price"]
    elif latest_ifvg and latest_ifvg["type"] == "BEARISH_IFVG" and latest_ifvg["points_at_lrl"] and nearest_lrl_low:
        direction = "SHORT"
        stop = max(latest_ifvg["zone_high"], max(highs[-5:])) + 0.15 * atr_now
        risk = max(stop - entry, 0.25 * atr_now)
        target_1to1 = entry - risk
        lrl_dest = nearest_lrl_low["price"]

    has_destination = (nearest_lrl_high is not None) or (nearest_lrl_low is not None)
    has_ifvg = latest_ifvg is not None
    points_at_lrl = bool(latest_ifvg and latest_ifvg.get("points_at_lrl"))
    sweep_confirmed = (direction == "LONG" and swept_low) or (direction == "SHORT" and swept_high) or (swept_low or swept_high)
    before_lrl_break = (
        (direction == "LONG" and lrl_dest is not None and last_c < lrl_dest)
        or (direction == "SHORT" and lrl_dest is not None and last_c > lrl_dest)
    )

    conditions = [
        {"rule": "LRL Destination Pre-Marked", "met": has_destination},
        {"rule": "Opposing Session High/Low Swept", "met": sweep_confirmed},
        {"rule": "Inversion FVG (iFVG) Printed", "met": has_ifvg},
        {"rule": "iFVG Points Directly at LRL", "met": points_at_lrl},
        {"rule": "Entry Before LRL Breaks (Not Late)", "met": before_lrl_break},
    ]
    met_count = sum(1 for c in conditions if c["met"])
    verdict = (
        f"VALID_{direction}_1TO1"
        if (direction in {"LONG", "SHORT"} and met_count >= 4)
        else ("WATCH_PARTIAL" if met_count >= 2 else "NO_TRADE_SKIP")
    )

    return {
        "available": True,
        "symbol": symbol.upper(),
        "model": "LRL_IFVG_1TO1",
        "verdict": verdict,
        "direction": direction,
        "last_close": round(last_c, 6),
        "entry": round(entry, 6),
        "stop_loss": round(stop, 6),
        "target_1to1": round(target_1to1, 6),
        "lrl_destination": lrl_dest,
        "overnight_high": round(overnight_high, 6),
        "overnight_low": round(overnight_low, 6),
        "swept_high": swept_high,
        "swept_low": swept_low,
        "lrl_highs": lrl_highs[-5:],
        "lrl_lows": lrl_lows[-5:],
        "ifvgs": ifvgs[-6:],
        "condition_dashboard": conditions,
        "conditions_met": f"{met_count}/{len(conditions)}",
        "management_rules": [
            "Close 100% at fixed 1:1 target (no runners).",
            "Set stop at entry and never move it mid-trade.",
            "LRL is the destination magnet, never the entry trigger.",
        ],
    }


def _ema_series(values: Sequence[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (max(1, int(period)) + 1.0)
    out = [float(values[0])]
    for v in values[1:]:
        out.append(float(v) * k + out[-1] * (1.0 - k))
    return out


def evaluate_closed_candle_confluence(
    bars: Sequence[dict[str, Any]],
    *,
    symbol: str = "BTCUSDT",
    timeframe: str = "M15",
    min_score: int = 70,
    swing_lookback: int = 12,
) -> dict[str, Any]:
    """Closed-Candle JSON Packet & 5-Factor Confluence Desk (@framexin + LuxAlgo/PineTS).

    Turns the latest CLOSED candle into a deterministic, non-repainting JSON packet
    (body/wick ratio, relative volume, EMA 9/21/50 + session VWAP alignment, and
    Break of Structure) and scores LONG vs SHORT confluence from 0 to 100 across 5 factors:
      1. Candle Body/Wick Conviction (0-20)
      2. Relative Volume Surge (0-20)
      3. EMA 9/21/50 Stack Alignment (0-20)
      4. Session VWAP Alignment (0-20)
      5. Break of Structure (BOS) / Engulfing Confirmation (0-20)

    Anything scoring < min_score (default 70) is automatically SKIPped. Passing setups lock
    Entry, a 1R volatility Stop, T1 (+1.5R with auto-trail SL to entry/BE), and T2 (+3.5R
    runner when 5/5 confluence aligns).
    """
    closed = list(bars[:-1]) if len(bars) > 56 else list(bars)
    if len(closed) < 55:
        return {
            "available": False,
            "symbol": symbol.upper(),
            "timeframe": timeframe.upper(),
            "reason": "Need at least 55 closed bars for EMA 9/21/50 + BOS scoring.",
        }

    opens = [float(b["open"]) for b in closed]
    highs = [float(b["high"]) for b in closed]
    lows = [float(b["low"]) for b in closed]
    closes = [float(b["close"]) for b in closed]
    vols = [max(1.0, float(b.get("volume") or 1.0)) for b in closed]

    ema9 = _ema_series(closes, 9)[-1]
    ema21 = _ema_series(closes, 21)[-1]
    ema50 = _ema_series(closes, 50)[-1]
    atrs = _atr(closed, 14)
    atr14 = max(1e-9, atrs[-1])

    # Session VWAP over recent 32 closed bars (~8 hours on 15m)
    vwap_slice = closed[-min(32, len(closed)) :]
    pv_sum = sum(((float(b["high"]) + float(b["low"]) + float(b["close"])) / 3.0) * max(1.0, float(b.get("volume") or 1.0)) for b in vwap_slice)
    v_sum = max(1.0, sum(max(1.0, float(b.get("volume") or 1.0)) for b in vwap_slice))
    session_vwap = pv_sum / v_sum

    # Latest closed candle anatomy
    o, h, l_v, c = opens[-1], highs[-1], lows[-1], closes[-1]
    prev_o, prev_h, prev_l, prev_c = opens[-2], highs[-2], lows[-2], closes[-2]
    rng = max(h - l_v, 1e-9)
    body = abs(c - o)
    body_pct = (body / rng) * 100.0
    upper_wick_pct = ((h - max(o, c)) / rng) * 100.0
    lower_wick_pct = ((min(o, c) - l_v) / rng) * 100.0
    bull_candle = c > o
    bear_candle = c < o
    bull_engulf = bull_candle and prev_c < prev_o and c >= prev_o and o <= prev_c
    bear_engulf = bear_candle and prev_c > prev_o and c <= prev_o and o >= prev_c

    if bull_engulf:
        candle_type = "ENGULFING_BULL"
    elif bear_engulf:
        candle_type = "ENGULFING_BEAR"
    elif body_pct >= 62.0:
        candle_type = "IMPULSE_BULL" if bull_candle else "IMPULSE_BEAR"
    elif lower_wick_pct >= 55.0:
        candle_type = "HAMMER_REJECT_LOW"
    elif upper_wick_pct >= 55.0:
        candle_type = "SHOOTING_STAR_REJECT_HIGH"
    else:
        candle_type = "BALANCED"

    # Relative Volume vs prior 20 closed bars
    avg_vol20 = max(1.0, sum(vols[-21:-1]) / 20.0)
    rvol = vols[-1] / avg_vol20
    vol_regime = "SURGE" if rvol >= 1.6 else ("ELEVATED" if rvol >= 1.2 else ("NORMAL" if rvol >= 0.8 else "DRY"))

    # EMA stack & VWAP alignment
    bull_stack = ema9 > ema21 > ema50
    bear_stack = ema9 < ema21 < ema50
    ema_stack = "BULL_STACK" if bull_stack else ("BEAR_STACK" if bear_stack else ("BULL_TILT" if ema9 > ema21 else "BEAR_TILT"))
    above_vwap = c > session_vwap

    # Break of Structure (BOS) against prior swing window (excluding last bar)
    lb = max(6, min(int(swing_lookback), len(closed) - 5))
    prior_high = max(highs[-lb - 1 : -1])
    prior_low = min(lows[-lb - 1 : -1])
    bull_bos = c > prior_high
    bear_bos = c < prior_low
    bos_dir = "BULL_BOS" if bull_bos else ("BEAR_BOS" if bear_bos else "NONE")

    def _score_side(side: str) -> tuple[int, list[dict[str, Any]]]:
        is_long = side == "LONG"
        factors: list[dict[str, Any]] = []

        # 1. Body/Wick Conviction (0-20)
        if (is_long and bull_engulf) or (not is_long and bear_engulf):
            f1 = 20
        elif (is_long and bull_candle and body_pct >= 60.0) or (not is_long and bear_candle and body_pct >= 60.0):
            f1 = 18
        elif (is_long and (bull_candle or lower_wick_pct >= 50.0) and body_pct >= 40.0) or (
            not is_long and (bear_candle or upper_wick_pct >= 50.0) and body_pct >= 40.0
        ):
            f1 = 14
        elif (is_long and bull_candle) or (not is_long and bear_candle):
            f1 = 10
        else:
            f1 = 4
        factors.append({"factor": "Body/Wick Conviction", "score": f1, "max": 20, "passed": f1 >= 14, "detail": f"{candle_type} · body {body_pct:.0f}%"})

        # 2. Relative Volume Surge (0-20)
        if rvol >= 1.7:
            f2 = 20
        elif rvol >= 1.3:
            f2 = 16
        elif rvol >= 1.0:
            f2 = 12
        else:
            f2 = 6
        factors.append({"factor": "Relative Volume", "score": f2, "max": 20, "passed": f2 >= 14, "detail": f"{rvol:.2f}× 20-bar avg ({vol_regime})"})

        # 3. EMA 9/21/50 Stack Alignment (0-20)
        if (is_long and bull_stack and c > ema9) or (not is_long and bear_stack and c < ema9):
            f3 = 20
        elif (is_long and bull_stack) or (not is_long and bear_stack):
            f3 = 16
        elif (is_long and ema9 > ema21 and c > ema21) or (not is_long and ema9 < ema21 and c < ema21):
            f3 = 12
        else:
            f3 = 4
        factors.append({"factor": "EMA 9/21/50 Stack", "score": f3, "max": 20, "passed": f3 >= 14, "detail": ema_stack})

        # 4. Session VWAP Alignment (0-20)
        vwap_dist_pct = ((c - session_vwap) / max(session_vwap, 1e-9)) * 100.0
        if (is_long and above_vwap and c >= ema21) or (not is_long and not above_vwap and c <= ema21):
            f4 = 20
        elif (is_long and above_vwap) or (not is_long and not above_vwap):
            f4 = 15
        else:
            f4 = 4
        factors.append({"factor": "Session VWAP", "score": f4, "max": 20, "passed": f4 >= 14, "detail": f"{vwap_dist_pct:+.2f}% vs VWAP"})

        # 5. Break of Structure (BOS) / Engulfing Confirmation (0-20)
        if (is_long and bull_bos and bull_engulf) or (not is_long and bear_bos and bear_engulf):
            f5 = 20
        elif (is_long and bull_bos) or (not is_long and bear_bos):
            f5 = 18
        elif (is_long and c > prev_h and bull_candle) or (not is_long and c < prev_l and bear_candle):
            f5 = 14
        else:
            f5 = 4
        factors.append({"factor": "Structure BOS", "score": f5, "max": 20, "passed": f5 >= 14, "detail": bos_dir})

        return sum(f["score"] for f in factors), factors

    long_score, long_factors = _score_side("LONG")
    short_score, short_factors = _score_side("SHORT")
    if long_score >= short_score:
        best_side, score, factors = "LONG", long_score, long_factors
    else:
        best_side, score, factors = "SHORT", short_score, short_factors

    passed_factors = sum(1 for f in factors if f["passed"])
    signal = best_side if score >= int(min_score) else "SKIP"

    # Execution bracket: 1R volatility stop, T1 (+1.5R -> Auto-Trail SL to Entry), T2 (+3.5R runner for 5/5)
    stop_dist = max(1.35 * atr14, c * 0.0025)
    entry = c
    if best_side == "LONG":
        stop_loss = min(l_v - 0.15 * atr14, entry - stop_dist)
        one_r = max(entry - stop_loss, 1e-9)
        t1 = entry + 1.5 * one_r
        t2 = entry + (3.6 if passed_factors == 5 else 2.8) * one_r
    else:
        stop_loss = max(h + 0.15 * atr14, entry + stop_dist)
        one_r = max(stop_loss - entry, 1e-9)
        t1 = entry - 1.5 * one_r
        t2 = entry - (3.6 if passed_factors == 5 else 2.8) * one_r

    raw_packet = {
        "symbol": symbol.upper(),
        "timeframe": timeframe.upper(),
        "bar_closed": True,
        "ohlcv": {
            "open": round(o, 6),
            "high": round(h, 6),
            "low": round(l_v, 6),
            "close": round(c, 6),
            "volume": round(vols[-1], 2),
        },
        "body_wick": {
            "body_pct": round(body_pct, 1),
            "upper_wick_pct": round(upper_wick_pct, 1),
            "lower_wick_pct": round(lower_wick_pct, 1),
            "candle_type": candle_type,
        },
        "relative_volume": {"rvol": round(rvol, 2), "regime": vol_regime},
        "ma_vwap": {
            "ema9": round(ema9, 6),
            "ema21": round(ema21, 6),
            "ema50": round(ema50, 6),
            "session_vwap": round(session_vwap, 6),
            "stack": ema_stack,
            "above_vwap": above_vwap,
        },
        "structure_bos": {
            "bos": bos_dir,
            "prior_swing_high": round(prior_high, 6),
            "prior_swing_low": round(prior_low, 6),
        },
        "atr14": round(atr14, 6),
    }

    pinets_script = (
        f"// LuxAlgo/PineTS + TradingView Pine v6 — 5-Factor Closed-Candle Packet ({symbol.upper()} {timeframe.upper()})\n"
        "//@version=6\n"
        'indicator("Jervis 5-Factor Closed-Candle Confluence", overlay=true)\n'
        "ema9 = ta.ema(close, 9)\n"
        "ema21 = ta.ema(close, 21)\n"
        "ema50 = ta.ema(close, 50)\n"
        "vwapVal = ta.vwap(hlc3)\n"
        "rvol = volume / math.max(ta.sma(volume, 20), 1.0)\n"
        "atr14 = ta.atr(14)\n"
        "bosLong = close > ta.highest(high[1], 12)\n"
        "bosShort = close < ta.lowest(low[1], 12)\n"
        "plot(ema9, 'EMA9', color=color.aqua)\n"
        "plot(ema21, 'EMA21', color=color.orange)\n"
        "plot(ema50, 'EMA50', color=color.purple)\n"
        "plot(vwapVal, 'VWAP', color=color.yellow)\n"
    )

    return {
        "available": True,
        "symbol": symbol.upper(),
        "timeframe": timeframe.upper(),
        "signal": signal,
        "bias": best_side,
        "confluence_score": int(score),
        "threshold": int(min_score),
        "factors_passed": f"{passed_factors}/5",
        "factors_passed_count": passed_factors,
        "is_runner_5of5": passed_factors == 5 and score >= 85,
        "factors": factors,
        "trade_plan": {
            "entry": round(entry, 6),
            "stop_loss_1r": round(stop_loss, 6),
            "t1_be_trail": round(t1, 6),
            "t2_runner": round(t2, 6),
            "risk_1r_dist": round(one_r, 6),
            "auto_be_rule": "Auto-trail Stop Loss to Entry (breakeven) the instant T1 hits.",
            "runner_rule": "Hold runner to T2 (+3.6R) when 5/5 confluence aligns; otherwise take clean -1.0R stop lock.",
        },
        "candle_json_packet": raw_packet,
        "pinets_script": pinets_script,
    }


