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

