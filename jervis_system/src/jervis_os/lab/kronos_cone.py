"""Probabilistic Multi-Path Candle Cone, Bracket-EV Simulator & OpenTape k-NN Analog Engine.

Synthesizes quantitative research from:
  1. @RohOnChain (`GPT-6.3-Astra-Kronos-Trader`):
       - Preserves all N independent stochastic/block-bootstrap OHLCV futures paths (never averages
         paths before computing distribution stats).
       - Exact 4-state regime classifier (`VOLATILE` if vol_ratio >= 1.6; `TRENDING_UP` if P(up) >= 0.62
         and SNR >= 0.25; `TRENDING_DOWN` if P(up) <= 0.38 and SNR >= 0.25; else `CHOPPY`).
       - Candle-by-candle bracket simulation (`1.5 * ATR(14)` stop, `2.0R` target; conservative
         same-candle stop precedence), deducting round-trip fees+slippage in R-multiples (`ev_r_net`).
       - Blind price-rebased (`100 / C0`) anonymized snapshot to prevent LLM memorization leakage.
       - Probabilistic forecast scorecard: Brier score, CRPS, 80% interval coverage, and direction hit rate.
  2. @Nekt_0 (`OpenTape / free-trading-apis`):
       - Non-parametric 6D k-NN historical analog matcher across `[1, 7, 30, 90]`-day vol-normalized
         log returns, `ln(vol / 0.03)`, and distance from 60d high, returning volatility-scaled forward
         return cones (P10/P25/P50/P75/P90) over `[1, 7, 30, 90]`-day horizons.
       - 6 systematic crypto spot strategies (`Meridian`, `Horizon`, `Nightweave`, `Orbit`, `Pulse`, `Vector`).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np


def _atr14(bars: Sequence[dict[str, Any]], period: int = 14) -> float:
    if len(bars) < 2:
        return 0.0
    trs: list[float] = []
    for i in range(1, len(bars)):
        h = float(bars[i]["high"])
        lo = float(bars[i]["low"])
        pc = float(bars[i - 1]["close"])
        trs.append(max(h - lo, abs(h - pc), abs(lo - pc)))
    if not trs:
        return 0.0
    p = min(period, len(trs))
    cur = sum(trs[:p]) / p
    for tr in trs[p:]:
        cur = (cur * (p - 1) + tr) / p
    return max(cur, 1e-9)


def simulate_kronos_cone(
    bars: Sequence[dict[str, Any]],
    *,
    horizon: int = 24,
    n_paths: int = 100,
    block_size: int = 4,
    stop_atr_mult: float = 1.5,
    target_r_mult: float = 2.0,
    fee_bps_per_side: float = 5.0,
    slippage_bps_per_side: float = 2.0,
    min_direction_prob: float = 0.58,
    min_ev_r_net: float = 0.15,
    seed: int | None = None,
) -> dict[str, Any]:
    """Generate N independent OHLCV futures paths and evaluate bracket-EV & regime.

    Strictly causal: operates on closed bars provided by the caller. Uses stationary
    block-resampling of candle-relative OHLC templates so intraday wick geometry and
    volatility clustering are preserved without averaging away tail dispersion.
    """
    clean = [b for b in bars if float(b.get("close", 0.0)) > 0.0]
    if len(clean) < 30:
        return {
            "available": False,
            "reason": f"Need at least 30 closed bars (got {len(clean)})",
        }

    h = max(4, min(int(horizon), 96))
    n = max(20, min(int(n_paths), 500))
    blk = max(1, min(int(block_size), 12))

    closes = np.asarray([float(b["close"]) for b in clean], dtype=float)
    highs = np.asarray([float(b["high"]) for b in clean], dtype=float)
    lows = np.asarray([float(b["low"]) for b in clean], dtype=float)
    c0 = float(closes[-1])
    atr = _atr14(clean[-60:], period=14)

    # Historical candle log-returns & wick ratios relative to prior close
    log_rets = np.diff(np.log(np.maximum(closes, 1e-12)))
    hi_ratios = np.maximum(0.0, np.log(np.maximum(highs[1:], closes[1:]) / np.maximum(closes[:-1], 1e-12)))
    lo_ratios = np.minimum(0.0, np.log(np.minimum(lows[1:], closes[1:]) / np.maximum(closes[:-1], 1e-12)))

    hist_window = log_rets[-min(500, log_rets.size) :]
    hist_std = max(float(np.std(hist_window, ddof=1)) if hist_window.size > 2 else 0.01, 1e-6)

    # Recent-momentum weighted sampling (subtle drift persistence over recent 32 bars, clipped safely)
    recent_drift = float(np.mean(log_rets[-min(24, log_rets.size) :]))
    recent_vol = max(float(np.std(log_rets[-min(48, log_rets.size) :], ddof=1)) if log_rets.size > 4 else hist_std, 1e-6)
    vol_scale = float(np.clip(recent_vol / hist_std, 0.65, 1.85))

    rng = np.random.default_rng(seed if seed is not None else int(abs(round(c0 * 1000.0)) % (2**31 - 1)))
    m = log_rets.size
    max_start = max(1, m - blk)

    path_closes = np.empty((n, h), dtype=float)
    path_highs = np.empty((n, h), dtype=float)
    path_lows = np.empty((n, h), dtype=float)

    for i in range(n):
        idx_list: list[int] = []
        while len(idx_list) < h:
            st = int(rng.integers(0, max_start))
            idx_list.extend(range(st, min(m, st + blk)))
        idxs = np.asarray(idx_list[:h], dtype=int)
        # Scale shocks by current realized vol regime and blend gentle drift
        step_r = (log_rets[idxs] - float(np.mean(log_rets))) * vol_scale + 0.35 * recent_drift
        step_r = np.clip(step_r, -0.25, 0.25)
        cum_log = np.cumsum(step_r)
        prev_log = np.concatenate([[0.0], cum_log[:-1]])
        c_path = c0 * np.exp(cum_log)
        h_path = np.maximum(c_path, c0 * np.exp(prev_log + hi_ratios[idxs] * vol_scale))
        l_path = np.minimum(c_path, c0 * np.exp(prev_log + lo_ratios[idxs] * vol_scale))
        path_closes[i] = c_path
        path_highs[i] = h_path
        path_lows[i] = l_path

    term_closes = path_closes[:, -1]
    term_log_r = np.log(np.maximum(term_closes / max(c0, 1e-12), 1e-12))
    term_ret = term_closes / max(c0, 1e-12) - 1.0

    p_up = float(np.mean(term_ret > 0.0))
    agreement = abs(2.0 * p_up - 1.0)
    term_mean = float(np.mean(term_log_r))
    term_std = max(float(np.std(term_log_r, ddof=1)), 1e-9)
    snr = abs(term_mean) / term_std
    vol_ratio = term_std / max(hist_std * math.sqrt(h), 1e-9)

    # Exact 4-state regime classifier from RohOnChain methodology
    if vol_ratio >= 1.6:
        regime = "VOLATILE"
    elif p_up >= 0.62 and snr >= 0.25:
        regime = "TRENDING_UP"
    elif p_up <= 0.38 and snr >= 0.25:
        regime = "TRENDING_DOWN"
    else:
        regime = "CHOPPY"

    # Candle-by-candle bracket simulation for BOTH LONG and SHORT
    risk_dist = max(stop_atr_mult * atr, c0 * 0.002)
    cost_r = (2.0 * (fee_bps_per_side + slippage_bps_per_side) / 10_000.0) * c0 / risk_dist

    def _eval_bracket(side: str) -> dict[str, Any]:
        is_long = side == "LONG"
        stop_px = c0 - risk_dist if is_long else c0 + risk_dist
        target_px = c0 + target_r_mult * risk_dist if is_long else c0 - target_r_mult * risk_dist
        r_outcomes: list[float] = []
        hit_target = 0
        hit_stop = 0
        for i in range(n):
            outcome_r: float | None = None
            for step in range(h):
                hi_v = float(path_highs[i, step])
                lo_v = float(path_lows[i, step])
                if is_long:
                    s_hit = lo_v <= stop_px
                    t_hit = hi_v >= target_px
                else:
                    s_hit = hi_v >= stop_px
                    t_hit = lo_v <= target_px
                # Conservative same-candle rule: if both stop and target hit, count as stop
                if s_hit:
                    outcome_r = -1.0
                    hit_stop += 1
                    break
                if t_hit:
                    outcome_r = float(target_r_mult)
                    hit_target += 1
                    break
            if outcome_r is None:
                sign = 1.0 if is_long else -1.0
                outcome_r = sign * (float(path_closes[i, -1]) - c0) / risk_dist
            r_outcomes.append(outcome_r)

        mean_r = float(np.mean(r_outcomes))
        ev_r_net = mean_r - cost_r
        p_t = hit_target / n
        p_s = hit_stop / n
        dir_prob = p_up if is_long else (1.0 - p_up)
        win_ratio = p_t / max(p_t + p_s, 1e-9)
        conf = 100.0 * (0.5 * dir_prob + 0.5 * win_ratio)
        return {
            "side": side,
            "entry": round(c0, 6),
            "stop": round(stop_px, 6),
            "target": round(target_px, 6),
            "risk_dist": round(risk_dist, 6),
            "direction_prob": round(dir_prob, 4),
            "p_target": round(p_t, 4),
            "p_stop": round(p_s, 4),
            "p_timeout": round(max(0.0, 1.0 - p_t - p_s), 4),
            "mean_r_gross": round(mean_r, 4),
            "cost_r": round(cost_r, 4),
            "ev_r_net": round(ev_r_net, 4),
            "confidence": round(conf, 1),
        }

    long_b = _eval_bracket("LONG")
    short_b = _eval_bracket("SHORT")
    best = long_b if long_b["ev_r_net"] >= short_b["ev_r_net"] else short_b

    # Candidate policy decision (TAKE | SMALLER | SKIP)
    action = "SKIP"
    size_multiplier = 0.0
    policy_reason = "NO_EDGE"
    if regime == "VOLATILE":
        policy_reason = f"VOLATILE_REGIME (vol_ratio={vol_ratio:.2f} >= 1.60)"
    elif best["ev_r_net"] < min_ev_r_net:
        policy_reason = f"LOW_NET_EV ({best['ev_r_net']:+.2f}R < {min_ev_r_net:+.2f}R)"
    elif best["direction_prob"] < min_direction_prob:
        policy_reason = f"LOW_DIR_PROB ({best['direction_prob']*100:.1f}% < {min_direction_prob*100:.0f}%)"
    elif (best["side"] == "LONG" and regime == "TRENDING_UP") or (best["side"] == "SHORT" and regime == "TRENDING_DOWN"):
        action = "TAKE"
        size_multiplier = 1.0
        policy_reason = f"{regime} aligned with {best['side']} EV {best['ev_r_net']:+.2f}R"
    else:
        action = "SMALLER"
        size_multiplier = 0.5
        policy_reason = f"Positive EV ({best['ev_r_net']:+.2f}R) in {regime} -> half size"

    # Quantile cone across horizon (P10 / P25 / P50 / P75 / P90)
    cone = []
    for step in range(h):
        col = path_closes[:, step]
        cone.append(
            {
                "step": step + 1,
                "p10": round(float(np.percentile(col, 10)), 6),
                "p25": round(float(np.percentile(col, 25)), 6),
                "p50": round(float(np.percentile(col, 50)), 6),
                "p75": round(float(np.percentile(col, 75)), 6),
                "p90": round(float(np.percentile(col, 90)), 6),
            }
        )

    # Blind anti-leakage packet: rebase last 20 candles to 100 / C0 (anonymized for LLM review)
    rebase_scale = 100.0 / max(c0, 1e-12)
    blind_candles = [
        {
            "t": idx - min(20, len(clean)) + 1,
            "o": round(float(b["open"]) * rebase_scale, 3),
            "h": round(float(b["high"]) * rebase_scale, 3),
            "l": round(float(b["low"]) * rebase_scale, 3),
            "c": round(float(b["close"]) * rebase_scale, 3),
        }
        for idx, b in enumerate(clean[-20:])
    ]

    return {
        "available": True,
        "engine": "KRONOS_STOCHASTIC_CONE",
        "horizon_bars": h,
        "n_paths": n,
        "last_close": round(c0, 6),
        "atr14": round(atr, 6),
        "p_up": round(p_up, 4),
        "p_down": round(1.0 - p_up, 4),
        "agreement": round(agreement, 4),
        "signal_to_noise": round(snr, 4),
        "vol_ratio": round(vol_ratio, 3),
        "regime": regime,
        "median_return_pct": round(float(np.median(term_ret)) * 100.0, 3),
        "range_80_pct": [
            round(float(np.percentile(term_closes, 10)), 6),
            round(float(np.percentile(term_closes, 90)), 6),
        ],
        "action": action,
        "recommended_side": best["side"] if action != "SKIP" else "FLAT",
        "size_multiplier": size_multiplier,
        "policy_reason": policy_reason,
        "best_bracket": best,
        "long_bracket": long_b,
        "short_bracket": short_b,
        "cone": cone,
        "blind_packet": {
            "base_index": 100.0,
            "rebased_candles": blind_candles,
            "rebased_p10": round(float(np.percentile(term_closes, 10)) * rebase_scale, 3),
            "rebased_p50": round(float(np.percentile(term_closes, 50)) * rebase_scale, 3),
            "rebased_p90": round(float(np.percentile(term_closes, 90)) * rebase_scale, 3),
        },
    }


def score_probabilistic_forecasts(
    predictions: Sequence[dict[str, float]],
) -> dict[str, Any]:
    """Compute Brier score, 80% interval coverage, CRPS approximation & directional hit rate.

    Each item expects: `p_up`, `p10`, `p50`, `p90`, `actual_return`, `actual_close`.
    """
    if not predictions:
        return {"count": 0, "brier_score": 0.25, "brier_skill": 0.0, "coverage_80_pct": 0.0, "hit_rate_pct": 0.0, "crps_proxy": 0.0}
    briers: list[float] = []
    hits = 0
    covered = 0
    crps_vals: list[float] = []
    for row in predictions:
        p_up = max(0.0, min(1.0, float(row.get("p_up", 0.5))))
        actual_ret = float(row.get("actual_return", 0.0))
        y = 1.0 if actual_ret > 0.0 else 0.0
        briers.append((p_up - y) ** 2)
        if (p_up >= 0.5 and y == 1.0) or (p_up < 0.5 and y == 0.0):
            hits += 1
        p10 = float(row.get("p10", 0.0))
        p50 = float(row.get("p50", 0.0))
        p90 = float(row.get("p90", 0.0))
        act = float(row.get("actual_close", p50))
        if p10 <= act <= p90:
            covered += 1
        # Quantile-pinball CRPS proxy normalized by median
        spread = max(abs(p90 - p10), 1e-9)
        crps_vals.append(abs(act - p50) / spread)
    n = len(predictions)
    brier = sum(briers) / n
    brier_skill = 1.0 - (brier / 0.25)
    return {
        "count": n,
        "brier_score": round(brier, 5),
        "brier_skill": round(brier_skill, 4),
        "coverage_80_pct": round((covered / n) * 100.0, 1),
        "hit_rate_pct": round((hits / n) * 100.0, 1),
        "crps_proxy": round(sum(crps_vals) / n, 4),
    }


# ---------------------------------------------------------------------------
# OpenTape Non-Parametric 6D k-NN Historical Analog Outlook (@Nekt_0)
# ---------------------------------------------------------------------------


def compute_opentape_analog_outlook(
    closes: Sequence[float],
    *,
    symbol: str = "BTCUSDT",
    horizons: Sequence[int] = (1, 7, 30, 90),
    top_k: int = 25,
) -> dict[str, Any]:
    """Non-parametric 6D k-NN historical analog matcher with volatility-scaled forward bands.

    Feature vector at bar t:
      - Vol-normalized log returns over [1, 7, 30, 90] bars: r_n / (vol * sqrt(n))
      - Log-vol level: ln(vol / 0.03)
      - Distance to 60-bar high: (close_t / max(close[t-60:t+1]) - 1) / (vol * sqrt(60))
    """
    px = np.asarray([float(c) for c in closes if float(c) > 0.0], dtype=float)
    n = px.size
    if n < 110:
        return {
            "available": False,
            "symbol": symbol.upper(),
            "reason": f"Need at least 110 bars for k-NN analog outlook (got {n})",
        }

    log_r = np.diff(np.log(px), prepend=math.log(px[0]))
    vols = np.full(n, 0.03, dtype=float)
    for i in range(20, n):
        vols[i] = max(float(np.std(log_r[i - 19 : i + 1], ddof=1)), 0.0025)

    def _feat(idx: int) -> np.ndarray:
        v = vols[idx]
        r1 = math.log(px[idx] / px[idx - 1]) / v
        r7 = math.log(px[idx] / px[idx - 7]) / (v * math.sqrt(7.0))
        r30 = math.log(px[idx] / px[idx - 30]) / (v * math.sqrt(30.0))
        r90 = math.log(px[idx] / px[idx - 90]) / (v * math.sqrt(90.0))
        lv = math.log(v / 0.03)
        hi60 = float(np.max(px[max(0, idx - 59) : idx + 1]))
        d60 = (px[idx] / max(hi60, 1e-12) - 1.0) / (v * math.sqrt(60.0))
        return np.asarray([r1, r7, r30, r90, lv, d60], dtype=float)

    cur_idx = n - 1
    cur_feat = _feat(cur_idx)
    cur_vol = vols[cur_idx]

    horizon_reports: list[dict[str, Any]] = []
    for h in horizons:
        h_int = max(1, int(h))
        min_i = 90
        max_i = n - 1 - h_int
        if max_i <= min_i + 10:
            continue

        scored: list[tuple[float, int]] = []
        for idx in range(min_i, max_i):
            f = _feat(idx)
            dist = float(np.linalg.norm(cur_feat - f))
            scored.append((dist, idx))
        scored.sort(key=lambda x: x[0])

        # Enforce temporal separation between analogs so one cluster doesn't dominate
        gap = max(1, min(h_int // 2, 15))
        chosen: list[tuple[float, int]] = []
        for dist, idx in scored:
            if all(abs(idx - prev_idx) >= gap for _, prev_idx in chosen):
                chosen.append((dist, idx))
            if len(chosen) >= top_k:
                break

        if len(chosen) < 5:
            continue

        fwd_rets: list[float] = []
        for _, idx in chosen:
            raw_lr = math.log(px[idx + h_int] / px[idx])
            scale = float(np.clip(math.sqrt(cur_vol / max(vols[idx], 1e-6)), 0.67, 1.50))
            scaled_lr = raw_lr * scale
            fwd_rets.append(math.exp(scaled_lr) - 1.0)

        arr = np.asarray(fwd_rets, dtype=float)
        p_up = float(np.mean(arr > 0.0))
        horizon_reports.append(
            {
                "horizon_bars": h_int,
                "analogs_matched": len(chosen),
                "avg_distance": round(float(np.mean([d for d, _ in chosen])), 3),
                "p_up": round(p_up, 4),
                "p10_pct": round(float(np.percentile(arr, 10)) * 100.0, 2),
                "p25_pct": round(float(np.percentile(arr, 25)) * 100.0, 2),
                "p50_pct": round(float(np.percentile(arr, 50)) * 100.0, 2),
                "p75_pct": round(float(np.percentile(arr, 75)) * 100.0, 2),
                "p90_pct": round(float(np.percentile(arr, 90)) * 100.0, 2),
                "target_p50_price": round(float(px[-1] * (1.0 + float(np.percentile(arr, 50)))), 6),
                "bias": "BULLISH" if p_up >= 0.58 else ("BEARISH" if p_up <= 0.42 else "NEUTRAL"),
            }
        )

    return {
        "available": len(horizon_reports) > 0,
        "symbol": symbol.upper(),
        "last_price": round(float(px[-1]), 6),
        "current_daily_vol_pct": round(float(cur_vol * 100.0), 3),
        "bars_analyzed": int(n),
        "horizons": horizon_reports,
    }


# ---------------------------------------------------------------------------
# OpenTape 6 Crypto Spot Strategies (@Nekt_0: Meridian, Horizon, Nightweave, Orbit, Pulse, Vector)
# ---------------------------------------------------------------------------


def evaluate_opentape_six_strategies(
    bars: Sequence[dict[str, Any]],
    *,
    symbol: str = "BTCUSDT",
) -> dict[str, Any]:
    """Evaluate all 6 OpenTape spot crypto rules on strictly closed candles."""
    clean = [b for b in bars if float(b.get("close", 0.0)) > 0.0]
    if len(clean) < 105:
        return {"available": False, "symbol": symbol.upper(), "strategies": []}

    c = np.asarray([float(b["close"]) for b in clean], dtype=float)
    h = np.asarray([float(b.get("high") or b["close"]) for b in clean], dtype=float)
    lo = np.asarray([float(b.get("low") or b["close"]) for b in clean], dtype=float)
    v = np.asarray([max(1.0, float(b.get("volume") or 1.0)) for b in clean], dtype=float)

    last_c = float(c[-1])
    sma10 = float(np.mean(c[-10:]))
    sma20 = float(np.mean(c[-20:]))
    sd20 = max(float(np.std(c[-20:], ddof=1)), 1e-9)
    sma50 = float(np.mean(c[-50:]))
    sma100 = float(np.mean(c[-100:]))
    prev_c = float(c[-2])
    prev_sma10 = float(np.mean(c[-11:-1]))

    log_r = np.diff(np.log(c[-25:]))
    vol20 = max(float(np.std(log_r[-20:], ddof=1)), 1e-6)
    mom6_z = math.log(last_c / max(float(c[-7]), 1e-12)) / (vol20 * math.sqrt(6.0))
    hi55 = float(np.max(h[-56:-1]))
    lo20 = float(np.min(lo[-21:-1]))
    hi20 = float(np.max(h[-21:-1]))
    avg_v20 = float(np.mean(v[-21:-1]))
    vol_mult = float(v[-1]) / max(avg_v20, 1e-9)

    strategies = [
        {
            "name": "Meridian",
            "family": "Vol-Normalized Momentum",
            "signal": "LONG" if (mom6_z > 1.0 and last_c > sma50) else "FLAT",
            "score": round(mom6_z, 3),
            "rule": "6d vol-normalized momentum > 1.0 & close > SMA50",
            "stop_price": round(last_c * 0.92, 6),
            "scale_tp_price": round(last_c * 1.05, 6),
        },
        {
            "name": "Horizon",
            "family": "Donchian 55/20 Breakout",
            "signal": "LONG" if last_c > hi55 else ("EXIT" if last_c < lo20 else "HOLD"),
            "score": round((last_c / max(hi55, 1e-9) - 1.0) * 100.0, 2),
            "rule": "Close > 55d high entry; close < 20d low exit",
            "stop_price": round(lo20, 6),
            "scale_tp_price": round(last_c * 1.05, 6),
        },
        {
            "name": "Nightweave",
            "family": "Uptrend Bollinger Mean-Reversion",
            "signal": "LONG" if (last_c < (sma20 - 2.0 * sd20) and last_c > sma100) else "FLAT",
            "score": round((last_c - sma20) / sd20, 3),
            "rule": "Close < SMA20 - 2*SD while > SMA100 (10-bar max hold)",
            "stop_price": round(last_c * 0.92, 6),
            "scale_tp_price": round(sma20, 6),
        },
        {
            "name": "Orbit",
            "family": "Trend Regime Alignment",
            "signal": "LONG" if sma20 > sma100 else "FLAT",
            "score": round(((sma20 / max(sma100, 1e-9)) - 1.0) * 100.0, 2),
            "rule": "SMA20 > SMA100 regime trend",
            "stop_price": round(sma100, 6),
            "scale_tp_price": round(last_c * 1.05, 6),
        },
        {
            "name": "Pulse",
            "family": "Volume-Confirmed 20d Breakout",
            "signal": "LONG" if (last_c > hi20 and vol_mult > 1.5) else "FLAT",
            "score": round(vol_mult, 2),
            "rule": "Close > 20d high & volume > 1.5x 20d avg",
            "stop_price": round(last_c * 0.92, 6),
            "scale_tp_price": round(last_c * 1.05, 6),
        },
        {
            "name": "Vector",
            "family": "SMA10 Reclaim in Uptrend",
            "signal": "LONG" if (prev_c <= prev_sma10 and last_c > sma10 and sma20 > sma100) else "FLAT",
            "score": round(((last_c / max(sma10, 1e-9)) - 1.0) * 100.0, 2),
            "rule": "Reclaim SMA10 from below while SMA20 > SMA100",
            "stop_price": round(last_c * 0.92, 6),
            "scale_tp_price": round(last_c * 1.05, 6),
        },
    ]

    long_votes = sum(1 for s in strategies if s["signal"] == "LONG")
    return {
        "available": True,
        "symbol": symbol.upper(),
        "last_close": round(last_c, 6),
        "long_votes": long_votes,
        "total_strategies": len(strategies),
        "consensus": "STRONG_LONG" if long_votes >= 3 else ("CONSTRUCTIVE" if long_votes >= 1 else "NEUTRAL"),
        "strategies": strategies,
    }
