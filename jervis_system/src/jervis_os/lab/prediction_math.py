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


# ---------------------------------------------------------------------------
# Production Polymarket CLOB Guardrails, Decimal Depth-VWAP EV & Burst-Lag Kill-Switch
# (Synthesized from @dexorynlabs, @SuhailKakar/@Greshamtrade, @0xvacola & @PolyDekos)
# ---------------------------------------------------------------------------

import base64
import hashlib
import hmac
import secrets
import time
from collections import deque
from decimal import ROUND_DOWN, Decimal


def compute_book_vwap_entry(
    asks: Sequence[tuple[float, float] | dict[str, Any]],
    stake_usd: float,
) -> dict[str, Any]:
    """Walk L2 ask levels with Decimal arithmetic to compute true VWAP fill price (not mid/top)."""
    budget = Decimal(str(max(0.0, float(stake_usd))))
    if budget <= Decimal("0") or not asks:
        return {
            "fillable": False,
            "vwap_price": 0.0,
            "shares_filled": 0.0,
            "spent_usd": 0.0,
            "levels_consumed": 0,
            "slippage_vs_top_cents": 0.0,
            "reason": "EMPTY_BOOK_OR_ZERO_STAKE",
        }

    levels: list[tuple[Decimal, Decimal]] = []
    for item in asks:
        if isinstance(item, dict):
            px_d = Decimal(str(item.get("price", 0.0)))
            sz_d = Decimal(str(item.get("size", 0.0)))
        else:
            px_d = Decimal(str(item[0]))
            sz_d = Decimal(str(item[1]))
        if px_d > Decimal("0") and sz_d > Decimal("0"):
            levels.append((px_d, sz_d))
    levels.sort(key=lambda x: x[0])
    if not levels:
        return {
            "fillable": False,
            "vwap_price": 0.0,
            "shares_filled": 0.0,
            "spent_usd": 0.0,
            "levels_consumed": 0,
            "slippage_vs_top_cents": 0.0,
            "reason": "NO_VALID_ASK_LEVELS",
        }

    top_ask = levels[0][0]
    remaining = budget
    total_shares = Decimal("0")
    total_spent = Decimal("0")
    consumed = 0

    for px_d, sz_d in levels:
        if remaining <= Decimal("0"):
            break
        level_cost = px_d * sz_d
        consumed += 1
        if level_cost <= remaining:
            total_shares += sz_d
            total_spent += level_cost
            remaining -= level_cost
        else:
            take_shares = (remaining / px_d).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
            if take_shares > Decimal("0"):
                total_shares += take_shares
                total_spent += take_shares * px_d
                remaining -= take_shares * px_d
            break

    if total_shares <= Decimal("0"):
        return {
            "fillable": False,
            "vwap_price": float(top_ask),
            "shares_filled": 0.0,
            "spent_usd": 0.0,
            "levels_consumed": consumed,
            "slippage_vs_top_cents": 0.0,
            "reason": "INSUFFICIENT_DEPTH",
        }

    vwap = total_spent / total_shares
    fill_ratio = float(total_spent / budget)
    slip_c = float((vwap - top_ask) * Decimal("100"))
    return {
        "fillable": fill_ratio >= 0.90,
        "fill_ratio": round(fill_ratio, 4),
        "vwap_price": round(float(vwap), 6),
        "top_ask": round(float(top_ask), 6),
        "shares_filled": round(float(total_shares), 4),
        "spent_usd": round(float(total_spent), 4),
        "levels_consumed": consumed,
        "slippage_vs_top_cents": round(slip_c, 3),
        "reason": "OK" if fill_ratio >= 0.90 else f"PARTIAL_DEPTH ({fill_ratio*100:.1f}%)",
    }


def decimal_binary_ev(
    model_prob: float,
    vwap_entry_price: float,
    *,
    fee_per_share: float = 0.0,
    min_ev: float = 0.01,
) -> dict[str, Any]:
    """Exact Decimal binary EV = q - p - cost_per_share (@dexorynlabs trade-validation spec)."""
    q = Decimal(str(max(0.0, min(1.0, float(model_prob)))))
    p = Decimal(str(max(0.001, min(0.999, float(vwap_entry_price)))))
    c = Decimal(str(max(0.0, float(fee_per_share))))
    ev = q - p - c
    passed = ev >= Decimal(str(min_ev))
    return {
        "model_prob": float(q),
        "vwap_price": float(p),
        "cost_per_share": float(c),
        "ev_per_share": round(float(ev), 6),
        "ev_bps": round(float(ev * Decimal("10000")), 2),
        "passed": passed,
    }


def barrier_touch_probability(
    *,
    spot: float,
    barrier: float,
    ann_vol: float,
    days_left: float,
    student_t_df: float | None = 5.0,
) -> dict[str, Any]:
    """One-touch barrier probability for weekly crypto range markets (@PolyDekos / @yaokan Tail-No).

    Uses reflection principle: P(touch barrier before T) ≈ 2 * (1 - CDF(|ln(K/S)| / (sigma * sqrt(T))))
    with optional Student-t fat-tail adjustment so 95-99c NO trades are rigorously risk-checked.
    """
    s = max(1e-9, float(spot))
    k = max(1e-9, float(barrier))
    sig = max(0.05, float(ann_vol))
    t_yr = max(1.0 / 365.0, float(days_left) / 365.0)
    sd = sig * math.sqrt(t_yr)
    dist_log = abs(math.log(k / s))
    z = dist_log / max(sd, 1e-12)

    p_finish_gauss = 1.0 - phi(z)
    p_touch_gauss = min(1.0, 2.0 * p_finish_gauss)
    if student_t_df is not None and student_t_df > 2.0:
        scale = math.sqrt((student_t_df - 2.0) / student_t_df)
        p_finish_fat = float(1.0 - student_t.cdf(z / scale, df=student_t_df))
        p_touch = min(1.0, 2.0 * p_finish_fat)
    else:
        p_touch = p_touch_gauss

    fair_no = max(0.01, min(0.999, 1.0 - p_touch))
    return {
        "spot": round(s, 4),
        "barrier": round(k, 4),
        "distance_pct": round((k / s - 1.0) * 100.0, 2),
        "z_score": round(z, 3),
        "p_finish_gaussian": round(p_finish_gauss, 5),
        "p_touch_gaussian": round(p_touch_gauss, 5),
        "p_touch_fat_tail": round(p_touch, 5),
        "fair_no_price": round(fair_no, 5),
        "days_left": round(float(days_left), 2),
    }


def polymarket_tick_size(price: float, *, dynamic_override: float | None = None) -> float:
    """Polymarket CLOB tick size rule: 0.001 outside [0.04, 0.96], else 0.01 (unless WS override)."""
    if dynamic_override is not None and dynamic_override > 0:
        return float(dynamic_override)
    p = float(price)
    return 0.001 if (p < 0.04 or p > 0.96) else 0.01


def validate_polymarket_order_params(
    *,
    token_id: str,
    side: str,
    price: float,
    shares: float,
    order_type: str = "GTC",
    post_only: bool = True,
    best_bid: float | None = None,
    best_ask: float | None = None,
    expiration_ts: int = 0,
    now_ts: int | None = None,
    tick_size_override: float | None = None,
    min_order_shares: float = 5.0,
) -> dict[str, Any]:
    """Enforce production Polymarket CLOB V2 API rules (@SuhailKakar / @Greshamtrade checklist).

    Checks:
      - Tick-size regime (0.001 outside 0.04-0.96, 0.01 inside)
      - Post-only cross-book prevention (incompatible with FOK/FAK; flags crossing book)
      - GTD 60s security buffer & >=180s min expiration; GTC/FOK/FAK expiration == 0
      - 2-decimal share precision so makerAmount/takerAmount ratio passes exact CLOB check
      - FOK/FAK $1.00 minimum market buy floor
      - Deterministic unique salt + pre-submit order fingerprint for timeout recovery
    """
    violations: list[str] = []
    sd = side.upper().strip()
    ot = order_type.upper().strip()
    now_i = int(time.time()) if now_ts is None else int(now_ts)

    if not token_id.strip():
        violations.append("MISSING_TOKEN_ID")
    if sd not in {"BUY", "SELL"}:
        violations.append(f"INVALID_SIDE ({sd})")
    if ot not in {"GTC", "GTD", "FOK", "FAK"}:
        violations.append(f"INVALID_ORDER_TYPE ({ot})")

    tick = polymarket_tick_size(price, dynamic_override=tick_size_override)
    px_d = Decimal(str(round(float(price), 6)))
    tick_d = Decimal(str(tick))
    rounded_px = float((px_d / tick_d).to_integral_value(rounding=ROUND_DOWN) * tick_d)
    rounded_px = max(tick, min(1.0 - tick, rounded_px))
    if abs(float(price) - rounded_px) > 1e-6:
        violations.append(f"BREAKS_TICK_SIZE (price={price:.4f}, tick={tick})")

    rounded_shares = float(Decimal(str(max(0.0, float(shares)))).quantize(Decimal("0.01"), rounding=ROUND_DOWN))
    notional = rounded_px * rounded_shares

    if post_only and ot in {"FOK", "FAK"}:
        violations.append("POST_ONLY_INCOMPATIBLE_WITH_FOK_FAK")
    if post_only:
        if sd == "BUY" and best_ask is not None and rounded_px >= float(best_ask):
            violations.append(f"POST_ONLY_CROSSES_ASK ({rounded_px:.4f} >= {best_ask:.4f})")
        if sd == "SELL" and best_bid is not None and rounded_px <= float(best_bid):
            violations.append(f"POST_ONLY_CROSSES_BID ({rounded_px:.4f} <= {best_bid:.4f})")

    if ot == "GTD":
        min_exp = now_i + 180  # 60s security buffer + >=2m effective lifetime
        if expiration_ts < min_exp:
            violations.append(f"GTD_EXPIRATION_TOO_SOON (need >= {min_exp}, got {expiration_ts})")
    elif expiration_ts != 0:
        violations.append(f"NON_GTD_MUST_SEND_ZERO_EXPIRATION ({ot} got {expiration_ts})")

    if ot in {"FOK", "FAK"} and sd == "BUY" and notional < 1.0:
        violations.append(f"FOK_FAK_BELOW_1USD_FLOOR (${notional:.2f} < $1.00)")
    if ot in {"GTC", "GTD"} and rounded_shares < min_order_shares:
        violations.append(f"SIZE_BELOW_MIN_SHARES ({rounded_shares:.2f} < {min_order_shares:.2f})")

    salt = secrets.randbits(63)
    pre_hash_payload = f"{token_id}:{sd}:{rounded_px:.4f}:{rounded_shares:.2f}:{ot}:{expiration_ts}:{salt}"
    order_fingerprint = "0x" + hashlib.sha256(pre_hash_payload.encode("utf-8")).hexdigest()

    return {
        "valid": len(violations) == 0,
        "violations": violations,
        "normalized": {
            "token_id": token_id.strip(),
            "side": sd,
            "price": round(rounded_px, 4),
            "shares": rounded_shares,
            "notional_usd": round(notional, 4),
            "tick_size": tick,
            "order_type": ot,
            "post_only": bool(post_only),
            "expiration": int(expiration_ts),
            "salt": salt,
            "order_fingerprint": order_fingerprint,
        },
    }


def filter_ws_price_change_frame(
    frame: dict[str, Any],
    *,
    tracked_asset_ids: set[str],
) -> list[dict[str, Any]]:
    """Filter mirrored complementary-outcome entries (`1 - p`) out of Polymarket WS `price_change` frames."""
    changes = frame.get("price_changes") or frame.get("changes") or []
    if not isinstance(changes, list):
        return []
    return [c for c in changes if str(c.get("asset_id") or "") in tracked_asset_ids]


def build_clob_l2_hmac_signature(
    *,
    secret_b64: str,
    timestamp: str,
    method: str,
    request_path: str,
    body: str = "",
) -> str:
    """Compute Polymarket CLOB L2 HMAC-SHA256 signature (URL-safe base64 w/ padding, query string excluded)."""
    clean_path = request_path.split("?", 1)[0]
    message = f"{timestamp}{method.upper()}{clean_path}{body}".encode("utf-8")
    pad = "=" * ((4 - len(secret_b64) % 4) % 4)
    key = base64.urlsafe_b64decode((secret_b64 + pad).encode("utf-8"))
    sig = hmac.new(key, message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).decode("utf-8")


class PolymarketLatencyMonitor:
    """Tracks per-second worst-case WS/REST feed lag and triggers a burst-lag kill-switch (@0xvacola).

    Public feeds freeze >100ms-1000ms during order-flow bursts with 0 disconnects. This monitor
    tracks worst-case `local_rx_ms - exchange_ts_ms` and pauses quoting whenever lag > threshold.
    """

    def __init__(self, *, max_lag_ms: float = 100.0, window_size: int = 240) -> None:
        self.max_lag_ms = max(10.0, float(max_lag_ms))
        self._samples: deque[tuple[float, float]] = deque(maxlen=max(30, int(window_size)))
        self._burst_over_100ms = 0
        self._burst_over_500ms = 0
        self._last_lag_ms = 0.0
        self._last_rx_ts = 0.0

    def record_frame(
        self,
        *,
        exchange_ts_ms: float,
        local_rx_ms: float | None = None,
    ) -> dict[str, Any]:
        rx = float(time.time() * 1000.0) if local_rx_ms is None else float(local_rx_ms)
        lag = max(0.0, rx - float(exchange_ts_ms))
        self._last_lag_ms = lag
        self._last_rx_ts = rx / 1000.0
        self._samples.append((self._last_rx_ts, lag))
        if lag > 100.0:
            self._burst_over_100ms += 1
        if lag > 500.0:
            self._burst_over_500ms += 1
        return self.get_status()

    def get_status(self, *, now_ts: float | None = None) -> dict[str, Any]:
        now = time.time() if now_ts is None else float(now_ts)
        recent = [lag for ts, lag in self._samples if (now - ts) <= 10.0]
        all_lags = [lag for _, lag in self._samples]
        if not all_lags:
            return {
                "samples": 0,
                "last_lag_ms": 0.0,
                "recent_worst_lag_ms": 0.0,
                "p50_ms": 0.0,
                "p95_ms": 0.0,
                "p99_ms": 0.0,
                "max_lag_ms": 0.0,
                "threshold_ms": self.max_lag_ms,
                "burst_frames_over_100ms": 0,
                "burst_frames_over_500ms": 0,
                "kill_switch_active": False,
                "data_age_seconds": 0.0,
            }
        arr = np.asarray(all_lags, dtype=float)
        recent_worst = max(recent) if recent else self._last_lag_ms
        data_age = max(0.0, now - self._last_rx_ts) if self._last_rx_ts > 0 else 0.0
        kill_active = recent_worst > self.max_lag_ms
        return {
            "samples": len(all_lags),
            "last_lag_ms": round(self._last_lag_ms, 2),
            "recent_worst_lag_ms": round(recent_worst, 2),
            "p50_ms": round(float(np.percentile(arr, 50)), 2),
            "p95_ms": round(float(np.percentile(arr, 95)), 2),
            "p99_ms": round(float(np.percentile(arr, 99)), 2),
            "max_lag_ms": round(float(np.max(arr)), 2),
            "threshold_ms": self.max_lag_ms,
            "burst_frames_over_100ms": self._burst_over_100ms,
            "burst_frames_over_500ms": self._burst_over_500ms,
            "kill_switch_active": kill_active,
            "data_age_seconds": round(data_age, 2),
        }

