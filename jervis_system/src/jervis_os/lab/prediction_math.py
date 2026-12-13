"""Prediction Market & Binary/Digital Option Quantitative Pricing Engine.

Synthesizes:
  - @imanelose 5-card BTC Up/Down digital-option framework (Fair Value, Expiry Gamma
    Tick Value, Rolling 1m Realized Vol, Fee-Adjusted Signal, Limits & Calibration)
  - @0xDididi adverse-selection / toxic-flow protection (Kyle's lambda + OBI toxicity)
  - polymarket_lp_tool anti-sniping guard (midpoint jump filter, EMA/median, cooldown)
  - evan-kolberg / Jon-Becker Brier Score, Log-Loss & Expected Calibration Error (ECE)
  - Complete-set (YES + NO < 1) & multi-outcome Dutch-book arbitrage scanners
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np
from scipy.special import erf
from scipy.stats import t as student_t

from .quant_formulas import kyle_lambda, microprice, order_book_imbalance

MIN_PER_YEAR = 525_600.0


def phi(x: float) -> float:
    """Standard normal CDF Phi(x)."""
    return 0.5 * (1.0 + math.erf(float(x) / math.sqrt(2.0)))


def fair_up(
    spot: float,
    strike: float,
    ann_vol: float,
    mins_left: float,
    *,
    fat_tail_cap: tuple[float, float] = (0.03, 0.97),
    student_t_df: float | None = None,
    include_ito_drift: bool = False,
) -> dict[str, Any]:
    """Fair probability of a digital Up/Down contract paying $1 if S_T > K.

    P_up = Phi(ln(S/K) / (sigma * sqrt(tau))) with optional Student-t fat tails and
    end-of-window probability clamping (default [0.03, 0.97]) to guard against BTC jumps.
    """
    s = max(1e-9, float(spot))
    k = max(1e-9, float(strike))
    sig = max(1e-4, float(ann_vol))
    mins = max(1.0 / 60.0, float(mins_left))
    tau = mins / MIN_PER_YEAR
    sd = sig * math.sqrt(tau)
    log_dist = math.log(s / k)
    if include_ito_drift:
        log_dist -= 0.5 * sig * sig * tau
    z = log_dist / max(sd, 1e-12)

    if student_t_df is not None and student_t_df > 2.0:
        # Scale Student-t to unit variance so sigma retains the same variance interpretation
        scale = math.sqrt((student_t_df - 2.0) / student_t_df)
        raw_p = float(student_t.cdf(z / scale, df=student_t_df))
        dist_model = f"student_t(df={student_t_df:.1f})"
    else:
        raw_p = phi(z)
        dist_model = "normal"

    lo_cap, hi_cap = float(fat_tail_cap[0]), float(fat_tail_cap[1])
    capped_p = max(lo_cap, min(hi_cap, raw_p))
    return {
        "p_up_raw": round(raw_p, 6),
        "p_up": round(capped_p, 6),
        "p_down": round(1.0 - capped_p, 6),
        "z_score": round(z, 4),
        "window_sd_pct": round(sd * 100.0, 4),
        "distance_pct": round((s / k - 1.0) * 100.0, 4),
        "mins_left": round(mins, 3),
        "model": dist_model,
        "clamped": abs(capped_p - raw_p) > 1e-9,
    }


def tick_value(ann_vol: float, mins_left: float, *, z: float = 0.0) -> dict[str, Any]:
    """Sensitivity of P_up to a 1 bp move in underlying spot: dP_up / d(ln S) * 1e-4.

    Grows as 1 / sqrt(tau) near expiry: late in window, quote wider and size smaller.
    """
    sig = max(1e-4, float(ann_vol))
    mins = max(1.0 / 60.0, float(mins_left))
    sd = sig * math.sqrt(mins / MIN_PER_YEAR)
    pdf_z = math.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)
    delta_per_bp = (pdf_z / max(sd, 1e-12)) * 1e-4
    cents_per_bp = delta_per_bp * 100.0
    # Reference 14-min ATM sensitivity for late-window sizing multiplier
    sd_ref = sig * math.sqrt(14.0 / MIN_PER_YEAR)
    ref_bp = (1.0 / math.sqrt(2.0 * math.pi) / max(sd_ref, 1e-12)) * 1e-4
    gamma_mult = delta_per_bp / max(ref_bp, 1e-12)
    return {
        "delta_per_bp": round(delta_per_bp, 6),
        "cents_per_bp": round(cents_per_bp, 3),
        "gamma_risk_multiplier": round(gamma_mult, 2),
        "recommended_size_scalar": round(min(1.0, 1.0 / max(1.0, gamma_mult)), 3),
    }


def realized_vol_1m(
    prices_1m: Sequence[float],
    *,
    window: int = 60,
    options_iv: float | None = None,
    iv_weight: float = 0.35,
    floor_vol: float = 0.15,
    cap_vol: float = 2.50,
) -> dict[str, Any]:
    """Annualized volatility from last N 1-minute closes: std(r_1m) * sqrt(525,600)."""
    p = np.asarray([float(x) for x in prices_1m if float(x) > 0.0], dtype=float)
    w = max(5, int(window))
    if p.size < 6:
        rv = 0.50
    else:
        seg = p[-(w + 1) :]
        r = np.diff(np.log(seg))
        rv = float(np.std(r, ddof=1)) * math.sqrt(MIN_PER_YEAR) if r.size >= 2 else 0.50
    rv = max(floor_vol, min(cap_vol, rv))
    blended = rv
    if options_iv is not None and float(options_iv) > 0.0:
        w_iv = max(0.0, min(1.0, float(iv_weight)))
        blended = (1.0 - w_iv) * rv + w_iv * float(options_iv)
    return {
        "realized_vol_ann": round(rv, 4),
        "blended_vol_ann": round(blended, 4),
        "window_bars": min(w, max(0, int(p.size) - 1)),
        "options_iv_used": options_iv,
    }


def polymarket_taker_fee(ask_price: float, *, fee_rate: float = 0.05) -> float:
    """Polymarket parabolic taker fee: r * a * (1 - a) (peaks at a = 0.50)."""
    a = max(0.0, min(1.0, float(ask_price)))
    return float(max(0.0, float(fee_rate)) * a * (1.0 - a))


def binary_kelly_size(
    fair_prob: float,
    market_ask: float,
    *,
    fee_rate: float = 0.05,
    fraction: float = 0.25,
    max_fraction: float = 0.10,
) -> dict[str, Any]:
    """Fractional Kelly bet size for a binary $1-payout contract net of taker fee."""
    p = max(0.0, min(1.0, float(fair_prob)))
    a = max(1e-4, min(0.999, float(market_ask)))
    fee = polymarket_taker_fee(a, fee_rate=fee_rate)
    eff_cost = min(0.999, a + fee)
    # Payoff odds b = (1 - eff_cost) / eff_cost -> Kelly f* = (p - eff_cost) / (1 - eff_cost)
    edge = p - eff_cost
    f_full = edge / max(1.0 - eff_cost, 1e-6)
    f_frac = max(0.0, min(max_fraction, f_full * max(0.0, float(fraction))))
    return {
        "effective_cost": round(eff_cost, 5),
        "fee": round(fee, 5),
        "net_edge": round(edge, 5),
        "kelly_full": round(max(0.0, f_full), 4),
        "recommended_fraction": round(f_frac, 4),
    }


def binary_edge_signal(
    p_up: float,
    ask_up: float,
    ask_dn: float,
    *,
    fee_rate: float = 0.05,
    buffer: float = 0.01,
    taker_delay_ms: float = 250.0,
    spot_drift_bps_per_sec: float = 0.0,
    delta_per_bp: float = 0.0,
    toxic_flow_score: float = 0.0,
    max_toxicity: float = 0.65,
) -> dict[str, Any]:
    """Compare delay-adjusted fair value against UP/DOWN asks net of fee & toxic-flow buffer.

    Directly addresses @0xDididi's critique: raises required edge buffer proportionally to
    adverse-selection toxicity and halts taking when persistent one-sided toxic flow exceeds threshold.
    """
    delay_sec = max(0.0, float(taker_delay_ms)) / 1000.0
    p_adj = max(0.01, min(0.99, float(p_up) + float(spot_drift_bps_per_sec) * delay_sec * float(delta_per_bp)))
    tox = max(0.0, min(1.0, float(toxic_flow_score)))
    # Require extra edge near 50c where taker fees peak, plus adverse-selection cushion
    mid_fee_penalty = 0.005 * (1.0 - abs(2.0 * p_adj - 1.0))
    eff_buffer = float(buffer) + mid_fee_penalty + tox * 0.03

    fee_up = polymarket_taker_fee(ask_up, fee_rate=fee_rate)
    fee_dn = polymarket_taker_fee(ask_dn, fee_rate=fee_rate)
    edge_up = p_adj - float(ask_up) - fee_up
    edge_dn = (1.0 - p_adj) - float(ask_dn) - fee_dn

    blocked_reason = ""
    if tox >= float(max_toxicity):
        side = "NONE"
        chosen_edge = 0.0
        blocked_reason = f"TOXIC_FLOW_HALT ({tox:.2f} >= {max_toxicity:.2f})"
    elif edge_up > eff_buffer and edge_up >= edge_dn:
        side = "UP"
        chosen_edge = edge_up
    elif edge_dn > eff_buffer:
        side = "DOWN"
        chosen_edge = edge_dn
    else:
        side = "NONE"
        chosen_edge = max(edge_up, edge_dn)

    return {
        "side": side,
        "edge": round(chosen_edge, 5),
        "edge_up": round(edge_up, 5),
        "edge_down": round(edge_dn, 5),
        "fee_up": round(fee_up, 5),
        "fee_down": round(fee_dn, 5),
        "p_up_delay_adjusted": round(p_adj, 5),
        "effective_buffer": round(eff_buffer, 5),
        "toxic_flow_score": round(tox, 3),
        "blocked_reason": blocked_reason,
    }


def check_complement_arbitrage(
    ask_yes: float,
    ask_no: float,
    *,
    fee_rate: float = 0.0,
    min_profit_bps: float = 15.0,
) -> dict[str, Any]:
    """Detect complete-set parity arbitrage when YES_ask + NO_ask + fees < $1.00."""
    ay = max(0.0, min(1.0, float(ask_yes)))
    an = max(0.0, min(1.0, float(ask_no)))
    fees = polymarket_taker_fee(ay, fee_rate=fee_rate) + polymarket_taker_fee(an, fee_rate=fee_rate)
    total_cost = ay + an + fees
    profit = 1.0 - total_cost
    profit_bps = profit * 10_000.0
    return {
        "arbitrage_available": profit_bps >= float(min_profit_bps),
        "total_cost": round(total_cost, 5),
        "gross_sum": round(ay + an, 5),
        "fees": round(fees, 5),
        "locked_profit_per_dollar": round(profit, 5),
        "locked_profit_bps": round(profit_bps, 2),
    }


def check_dutch_book(outcome_asks: Sequence[float], *, min_profit_bps: float = 20.0) -> dict[str, Any]:
    """Detect multi-outcome mutually exclusive Dutch-book arbitrage when sum(asks) < 1.0."""
    asks = [max(0.0, min(1.0, float(a))) for a in outcome_asks if float(a) > 0.0]
    total = sum(asks)
    profit = 1.0 - total
    return {
        "dutch_book_available": len(asks) >= 2 and (profit * 10_000.0) >= float(min_profit_bps),
        "n_outcomes": len(asks),
        "sum_asks": round(total, 5),
        "locked_profit_bps": round(profit * 10_000.0, 2),
    }


def anti_snipe_quote_guard(
    mid_history: Sequence[float],
    *,
    max_jump: float = 0.04,
    ema_alpha: float = 0.30,
    cooldown_active: bool = False,
) -> dict[str, Any]:
    """Anti-sniping guard inspired by polymarket_lp_tool (jump filter + EMA/median + cooldown)."""
    mids = [float(m) for m in mid_history if 0.0 < float(m) < 1.0]
    if len(mids) < 2:
        return {"safe_to_quote": not cooldown_active, "reason": "COOLDOWN" if cooldown_active else "OK", "reference_mid": mids[-1] if mids else 0.5}
    last_jump = abs(mids[-1] - mids[-2])
    ema = mids[0]
    for m in mids[1:]:
        ema = ema_alpha * m + (1.0 - ema_alpha) * ema
    med = float(np.median(mids[-min(9, len(mids)) :]))
    ref_mid = 0.5 * (ema + med)
    if cooldown_active:
        return {"safe_to_quote": False, "reason": "POST_FILL_COOLDOWN", "last_jump": round(last_jump, 4), "reference_mid": round(ref_mid, 4)}
    if last_jump >= float(max_jump):
        return {"safe_to_quote": False, "reason": f"MIDPOINT_JUMP_DETECTED ({last_jump:.3f} >= {max_jump:.3f})", "last_jump": round(last_jump, 4), "reference_mid": round(ref_mid, 4)}
    return {"safe_to_quote": True, "reason": "OK", "last_jump": round(last_jump, 4), "reference_mid": round(ref_mid, 4)}


def calibration_report(observations: Sequence[tuple[float, int | bool]]) -> dict[str, Any]:
    """Brier Score, Log-Loss, Expected Calibration Error (ECE) & decile reliability curve."""
    clean: list[tuple[float, float]] = []
    for p, y in observations:
        pf = max(1e-6, min(1.0 - 1e-6, float(p)))
        yf = 1.0 if bool(y) else 0.0
        clean.append((pf, yf))
    n = len(clean)
    if n == 0:
        return {
            "count": 0,
            "brier_score": None,
            "log_loss": None,
            "ece": None,
            "bins": [],
            "diagnosis": "NO_SETTLED_PREDICTIONS",
        }
    brier = sum((p - y) ** 2 for p, y in clean) / n
    logloss = -sum(y * math.log(p) + (1.0 - y) * math.log(1.0 - p) for p, y in clean) / n

    # Mirror Card 05 decile bins over [0.5, 1.0] using symmetric confidence max(p, 1-p)
    bins: list[dict[str, Any]] = []
    ece_acc = 0.0
    overconf_sum = 0.0
    overconf_cnt = 0
    for lo in (0.5, 0.6, 0.7, 0.8, 0.9):
        hi = round(lo + 0.1, 1)
        bucket = []
        for p, y in clean:
            conf = p if p >= 0.5 else (1.0 - p)
            won = y if p >= 0.5 else (1.0 - y)
            if (lo <= conf < hi) or (hi == 1.0 and conf == 1.0):
                bucket.append((conf, won))
        if bucket:
            avg_pred = sum(c for c, _ in bucket) / len(bucket)
            win_rate = sum(w for _, w in bucket) / len(bucket)
            gap = avg_pred - win_rate
            ece_acc += (len(bucket) / n) * abs(gap)
            if lo >= 0.7:
                overconf_sum += gap
                overconf_cnt += 1
            bins.append(
                {
                    "range": f"{lo:.1f}-{hi:.1f}",
                    "n": len(bucket),
                    "avg_predicted": round(avg_pred, 4),
                    "actual_win_rate": round(win_rate, 4),
                    "calibration_gap": round(gap, 4),
                }
            )
    if overconf_cnt > 0 and (overconf_sum / overconf_cnt) > 0.05:
        diagnosis = "OVERCONFIDENT: high-P windows win less than predicted — raise sigma or widen fat-tail cap."
    elif overconf_cnt > 0 and (overconf_sum / overconf_cnt) < -0.05:
        diagnosis = "UNDERCONFIDENT: model sigma may be too high."
    else:
        diagnosis = "WELL_CALIBRATED"

    return {
        "count": n,
        "brier_score": round(brier, 5),
        "log_loss": round(logloss, 5),
        "ece": round(ece_acc, 5),
        "bins": bins,
        "diagnosis": diagnosis,
    }


def evaluate_btc_window(
    *,
    spot: float,
    strike: float,
    prices_1m: Sequence[float],
    mins_left: float,
    ask_up: float,
    ask_dn: float,
    chainlink_spot: float | None = None,
    bid_sizes: Sequence[float] | None = None,
    ask_sizes: Sequence[float] | None = None,
    price_changes: Sequence[float] | None = None,
    signed_volumes: Sequence[float] | None = None,
    options_iv: float | None = None,
    fee_rate: float = 0.05,
    buffer: float = 0.01,
    student_t_df: float | None = None,
    taker_delay_ms: float = 250.0,
) -> dict[str, Any]:
    """Full end-to-end valuation of a Polymarket 5m/15m BTC Up/Down digital option window."""
    resolution_spot = float(chainlink_spot) if (chainlink_spot is not None and chainlink_spot > 0.0) else float(spot)
    basis_bps = ((float(spot) - resolution_spot) / max(resolution_spot, 1e-9)) * 10_000.0

    vol_info = realized_vol_1m(prices_1m, window=60, options_iv=options_iv)
    fv = fair_up(
        resolution_spot,
        strike,
        vol_info["blended_vol_ann"],
        mins_left,
        student_t_df=student_t_df,
    )
    tv = tick_value(vol_info["blended_vol_ann"], mins_left, z=fv["z_score"])

    # Compute adverse-selection / toxic-flow score from orderbook imbalance + Kyle's lambda
    obi_info = order_book_imbalance(bid_sizes or [], ask_sizes or [], depth=20)
    kyle_info = (
        kyle_lambda(price_changes, signed_volumes)
        if (price_changes is not None and signed_volumes is not None)
        else {"lambda": 0.0, "r_squared": 0.0, "toxicity_level": "LOW", "n": 0}
    )
    toxicity = min(1.0, 0.55 * abs(obi_info["obi"]) + 0.45 * float(kyle_info.get("r_squared", 0.0)))

    sig = binary_edge_signal(
        fv["p_up"],
        ask_up,
        ask_dn,
        fee_rate=fee_rate,
        buffer=buffer,
        taker_delay_ms=taker_delay_ms,
        delta_per_bp=tv["delta_per_bp"],
        toxic_flow_score=toxicity,
    )
    chosen_p = fv["p_up"] if sig["side"] == "UP" else (fv["p_down"] if sig["side"] == "DOWN" else max(fv["p_up"], fv["p_down"]))
    chosen_ask = ask_up if sig["side"] == "UP" else (ask_dn if sig["side"] == "DOWN" else min(ask_up, ask_dn))
    kelly = binary_kelly_size(chosen_p, chosen_ask, fee_rate=fee_rate, fraction=0.25)
    arb = check_complement_arbitrage(ask_up, ask_dn, fee_rate=fee_rate)
    mpx = microprice(1.0 - ask_dn, ask_up, obi_info["bid_depth"], obi_info["ask_depth"])

    return {
        "label": "PAPER",
        "spot_exchange": round(float(spot), 2),
        "spot_resolution": round(resolution_spot, 2),
        "feed_basis_bps": round(basis_bps, 2),
        "strike": round(float(strike), 2),
        "volatility": vol_info,
        "fair_value": fv,
        "tick_sensitivity": tv,
        "microstructure": {
            "obi": obi_info,
            "kyle_lambda": kyle_info,
            "microprice_up": round(mpx, 5),
            "toxic_flow_score": round(toxicity, 3),
        },
        "signal": sig,
        "sizing": {
            **kelly,
            "gamma_adjusted_fraction": round(kelly["recommended_fraction"] * tv["recommended_size_scalar"], 4),
        },
        "complement_arbitrage": arb,
    }
