"""Jervis OS Extended Quant Formulas Library (Pure NumPy/SciPy, Unit-Tested).

Implements institutional quantitative formulas across 8 trading desks:
  01. Sizing:        Kelly (binary & continuous), Fractional Kelly, Volatility Targeting
  02. Options:       Cox-Ross-Rubinstein Binomial Tree (American/European), Put-Call Parity Gap
  03. Risk:          RiskMetrics EWMA Vol, Probabilistic Sharpe Ratio (PSR), Deflated Sharpe (DSR),
                     Harvey-Liu-Zhu t-stat, Sortino, Calmar, Max Drawdown
  04. Volatility:    Parkinson (1980), Garman-Klass (1980), Variance Risk Premium (Carr & Wu 2009)
  05. Market Making: Avellaneda-Stoikov (2008), Roll Spread (1984), Kyle's Lambda (1985),
                     Microprice, Order-Book Imbalance OBI(L)
  06. Execution:     Almgren-Chriss (2000) sinh optimal liquidation, Square-Root Impact,
                     Perold (1988) Implementation Shortfall bps, VWAP
  07. Stat Arb:      Kalman Filter Drifting Hedge Ratio, Hurst Exponent, Ornstein-Uhlenbeck
                     Half-Life & Avellaneda-Lee s-score, Time-Series Momentum (TSMOM)
  08. Portfolio:     Maillard-Roncalli-Teiletche (2010) Exact Risk Parity (ERC),
                     Bridgewater Equal-Risk Weighting with Correlation Pruning

Zero black-box dependencies; every function is deterministic, numerically guarded, and
designed to be called directly by Jervis Terminal desks, EMSX, POLY, and Research Exam.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np
from scipy.optimize import minimize
from scipy.special import erf
from scipy.stats import kurtosis, norm, skew


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + erf(x / math.sqrt(2.0)))


# ---------------------------------------------------------------------------
# 01 · Sizing (Kelly 1956, Thorp 2006, Vol Targeting)
# ---------------------------------------------------------------------------


def kelly_binary(win_prob: float, win_loss_ratio: float = 1.0) -> float:
    """Optimal Kelly fraction for binary outcomes: f* = p - (1 - p) / b."""
    p = max(0.0, min(1.0, float(win_prob)))
    b = float(win_loss_ratio)
    if b <= 1e-12:
        return 0.0
    return float(p - (1.0 - p) / b)


def kelly_continuous(mu: float, risk_free: float, sigma: float) -> float:
    """Continuous-time Merton/Thorp Kelly leverage: f* = (mu - r) / sigma^2."""
    sig = abs(float(sigma))
    if sig <= 1e-12:
        return 0.0
    return float((float(mu) - float(risk_free)) / (sig * sig))


def fractional_kelly(
    f_star: float,
    *,
    fraction: float = 0.25,
    cap: float = 1.0,
    floor: float = 0.0,
) -> float:
    """Apply fractional Kelly (e.g., 0.25x Thorp quarter-Kelly) with hard gross cap."""
    raw = float(f_star) * max(0.0, float(fraction))
    return float(max(floor, min(cap, raw)))


def vol_target_weight(
    target_vol: float,
    realized_vol: float,
    *,
    max_leverage: float = 1.5,
    min_weight: float = 0.0,
) -> float:
    """Volatility-targeted position weight: w = clip(target_vol / realized_vol)."""
    rv = abs(float(realized_vol))
    if rv <= 1e-12:
        return 0.0
    w = float(target_vol) / rv
    return float(max(min_weight, min(max_leverage, w)))


# ---------------------------------------------------------------------------
# 02 · Options (Cox-Ross-Rubinstein 1979, Put-Call Parity)
# ---------------------------------------------------------------------------


def binomial_crr(
    spot: float,
    strike: float,
    time_years: float,
    rate: float,
    sigma: float,
    *,
    option_type: str = "call",
    american: bool = True,
    steps: int = 150,
    dividend_yield: float = 0.0,
) -> dict[str, Any]:
    """Cox-Ross-Rubinstein (1979) binomial tree supporting American early exercise."""
    s0 = max(1e-9, float(spot))
    k = max(1e-9, float(strike))
    t = max(1e-9, float(time_years))
    r = float(rate)
    q = float(dividend_yield)
    sig = max(1e-6, float(sigma))
    n = max(1, min(int(steps), 1000))
    is_call = option_type.lower().strip() != "put"

    dt = t / n
    u = math.exp(sig * math.sqrt(dt))
    d = 1.0 / u
    disc = math.exp(-r * dt)
    p = (math.exp((r - q) * dt) - d) / max(u - d, 1e-12)
    p = max(0.0, min(1.0, p))

    j = np.arange(n + 1, dtype=float)
    st = s0 * (u ** j) * (d ** (n - j))
    values = np.maximum(st - k, 0.0) if is_call else np.maximum(k - st, 0.0)

    for step in range(n - 1, -1, -1):
        values = disc * (p * values[1:] + (1.0 - p) * values[:-1])
        if american:
            js = np.arange(step + 1, dtype=float)
            s_step = s0 * (u ** js) * (d ** (step - js))
            intrinsic = np.maximum(s_step - k, 0.0) if is_call else np.maximum(k - s_step, 0.0)
            values = np.maximum(values, intrinsic)

    price = float(values[0])
    # Compute European parity reference for early-exercise premium
    eur_price = price
    if american:
        d1 = (math.log(s0 / k) + (r - q + 0.5 * sig * sig) * t) / (sig * math.sqrt(t))
        d2 = d1 - sig * math.sqrt(t)
        if is_call:
            eur_price = s0 * math.exp(-q * t) * _norm_cdf(d1) - k * math.exp(-r * t) * _norm_cdf(d2)
        else:
            eur_price = k * math.exp(-r * t) * _norm_cdf(-d2) - s0 * math.exp(-q * t) * _norm_cdf(-d1)

    return {
        "price": round(price, 6),
        "european_bsm_price": round(float(eur_price), 6),
        "early_exercise_premium": round(max(0.0, price - float(eur_price)), 6),
        "option_type": "call" if is_call else "put",
        "american": american,
        "steps": n,
        "u": round(u, 6),
        "d": round(d, 6),
        "risk_neutral_p": round(p, 6),
    }


def put_call_parity_gap(
    call_price: float,
    put_price: float,
    spot: float,
    strike: float,
    time_years: float,
    rate: float,
    *,
    dividend_yield: float = 0.0,
) -> dict[str, Any]:
    """Compute Put-Call Parity deviation: C - P - (S*e^{-qT} - K*e^{-rT})."""
    lhs = float(call_price) - float(put_price)
    rhs = float(spot) * math.exp(-float(dividend_yield) * float(time_years)) - float(strike) * math.exp(
        -float(rate) * float(time_years)
    )
    gap = lhs - rhs
    gap_bps = (gap / max(float(spot), 1e-9)) * 10_000.0
    return {
        "parity_gap": round(gap, 6),
        "parity_gap_bps": round(gap_bps, 2),
        "synthetic_forward_minus_strike": round(lhs, 6),
        "theoretical_forward_minus_strike": round(rhs, 6),
        "arbitrage_hint": (
            "CONVERSION (Sell Call, Buy Put, Buy Spot)"
            if gap_bps > 10.0
            else ("REVERSAL (Buy Call, Sell Put, Short Spot)" if gap_bps < -10.0 else "FAIR")
        ),
    }


# ---------------------------------------------------------------------------
# 03 · Risk & Overfitting Gates (RiskMetrics 1996, Bailey & Lopez de Prado 2012/2014)
# ---------------------------------------------------------------------------


def ewma_vol(
    returns: Sequence[float],
    *,
    lam: float = 0.94,
    ann_factor: float = 252.0,
) -> dict[str, Any]:
    """RiskMetrics (1996) EWMA volatility: sigma_t^2 = lam * sigma_{t-1}^2 + (1-lam) * r_{t-1}^2."""
    r = np.asarray([float(x) for x in returns if math.isfinite(float(x))], dtype=float)
    if r.size < 2:
        return {"current_vol_ann": 0.0, "current_vol_period": 0.0, "series_ann": [], "lam": lam}
    var = float(np.var(r[: min(10, r.size)], ddof=1)) if r.size >= 3 else float(r[0] ** 2)
    var = max(var, 1e-12)
    ann_sqrt = math.sqrt(max(1.0, float(ann_factor)))
    series: list[float] = []
    for ret in r:
        var = lam * var + (1.0 - lam) * float(ret * ret)
        series.append(round(math.sqrt(max(var, 1e-16)) * ann_sqrt, 6))
    cur_period = math.sqrt(max(var, 1e-16))
    return {
        "current_vol_period": round(cur_period, 6),
        "current_vol_ann": round(cur_period * ann_sqrt, 6),
        "lam": lam,
        "ann_factor": ann_factor,
        "series_ann": series[-120:],
    }


def probabilistic_sharpe_ratio(
    returns: Sequence[float],
    *,
    sr_benchmark: float = 0.0,
    ann_factor: float = 252.0,
) -> dict[str, Any]:
    """Bailey & Lopez de Prado (2012) Probabilistic Sharpe Ratio (PSR)."""
    r = np.asarray([float(x) for x in returns if math.isfinite(float(x))], dtype=float)
    n = int(r.size)
    if n < 5:
        return {"psr": 0.5, "sharpe_ann": 0.0, "sharpe_period": 0.0, "t_stat": 0.0, "n": n}
    std = float(np.std(r, ddof=1))
    if std <= 1e-12:
        return {"psr": 0.5, "sharpe_ann": 0.0, "sharpe_period": 0.0, "t_stat": 0.0, "n": n}
    sr_p = float(np.mean(r)) / std
    sr_ann = sr_p * math.sqrt(max(1.0, float(ann_factor)))
    sr_bench_p = float(sr_benchmark) / math.sqrt(max(1.0, float(ann_factor)))
    g3 = float(skew(r, bias=False)) if n >= 8 else 0.0
    g4 = float(kurtosis(r, fisher=False, bias=False)) if n >= 8 else 3.0
    denom_sq = max(1e-9, 1.0 - g3 * sr_p + ((g4 - 1.0) / 4.0) * (sr_p * sr_p))
    z = (sr_p - sr_bench_p) * math.sqrt(n - 1.0) / math.sqrt(denom_sq)
    psr = float(norm.cdf(z))
    t_stat = sr_p * math.sqrt(n)
    return {
        "psr": round(psr, 4),
        "z_score": round(z, 4),
        "sharpe_period": round(sr_p, 4),
        "sharpe_ann": round(sr_ann, 4),
        "t_stat": round(t_stat, 4),
        "skewness": round(g3, 4),
        "kurtosis": round(g4, 4),
        "n": n,
    }


def deflated_sharpe_ratio(
    returns: Sequence[float],
    *,
    n_trials: int = 10,
    sr_variance: float | None = None,
    ann_factor: float = 252.0,
) -> dict[str, Any]:
    """Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio (DSR) + Harvey-Liu-Zhu t>=3 gate."""
    r = np.asarray([float(x) for x in returns if math.isfinite(float(x))], dtype=float)
    n = int(r.size)
    trials = max(1, int(n_trials))
    base = probabilistic_sharpe_ratio(r, sr_benchmark=0.0, ann_factor=ann_factor)
    if n < 5 or base["sharpe_period"] == 0.0:
        return {
            **base,
            "n_trials": trials,
            "expected_max_sr_ann": 0.0,
            "dsr": 0.5,
            "passes_dsr_95": False,
            "passes_hlz_t3": False,
        }

    # Cross-trial Sharpe variance in period units (default conservative estimate if not supplied)
    if sr_variance is None or sr_variance <= 0.0:
        sr_var_p = 1.0 / max(10.0, float(n))
    else:
        sr_var_p = float(sr_variance)

    euler_gamma = 0.5772156649015329
    if trials == 1:
        sr_star_p = 0.0
    else:
        z1 = float(norm.ppf(1.0 - 1.0 / trials))
        z2 = float(norm.ppf(1.0 - 1.0 / (trials * math.e)))
        sr_star_p = math.sqrt(sr_var_p) * ((1.0 - euler_gamma) * z1 + euler_gamma * z2)

    sr_star_ann = sr_star_p * math.sqrt(max(1.0, float(ann_factor)))
    dsr_res = probabilistic_sharpe_ratio(r, sr_benchmark=sr_star_ann, ann_factor=ann_factor)
    dsr = float(dsr_res["psr"])
    t_stat = float(base["t_stat"])
    return {
        "dsr": round(dsr, 4),
        "psr": base["psr"],
        "sharpe_ann": base["sharpe_ann"],
        "expected_max_sr_ann": round(sr_star_ann, 4),
        "t_stat": round(t_stat, 4),
        "n_trials": trials,
        "n": n,
        "skewness": base["skewness"],
        "kurtosis": base["kurtosis"],
        "passes_dsr_95": dsr >= 0.95,
        "passes_hlz_t3": t_stat >= 3.0,
        "verdict": (
            "PASS_INSTITUTIONAL"
            if (dsr >= 0.95 and t_stat >= 3.0)
            else ("PAPER_ONLY" if dsr >= 0.80 and t_stat >= 1.96 else "REJECT_OVERFIT")
        ),
    }


def sharpe_sortino_calmar(
    returns: Sequence[float],
    *,
    ann_factor: float = 252.0,
) -> dict[str, Any]:
    """Comprehensive performance & drawdown scorecard."""
    r = np.asarray([float(x) for x in returns if math.isfinite(float(x))], dtype=float)
    n = int(r.size)
    if n < 2:
        return {
            "cagr": 0.0,
            "vol_ann": 0.0,
            "sharpe": 0.0,
            "sortino": 0.0,
            "calmar": 0.0,
            "max_drawdown": 0.0,
            "t_stat": 0.0,
            "n": n,
        }
    mean_r = float(np.mean(r))
    std_r = float(np.std(r, ddof=1))
    downside = r[r < 0.0]
    down_std = float(np.sqrt(np.mean(downside ** 2))) if downside.size > 0 else 0.0
    ann_sqrt = math.sqrt(max(1.0, float(ann_factor)))
    sharpe = (mean_r / std_r * ann_sqrt) if std_r > 1e-12 else 0.0
    sortino = (mean_r / down_std * ann_sqrt) if down_std > 1e-12 else (sharpe if mean_r > 0 else 0.0)
    equity = np.cumprod(1.0 + np.clip(r, -0.99, 10.0))
    peaks = np.maximum.accumulate(equity)
    dd_series = (equity / np.maximum(peaks, 1e-12)) - 1.0
    max_dd = float(np.min(dd_series))
    years = max(n / max(1.0, float(ann_factor)), 1.0 / 365.0)
    total_growth = float(equity[-1])
    cagr = (total_growth ** (1.0 / years) - 1.0) if total_growth > 0 else -1.0
    calmar = (cagr / abs(max_dd)) if abs(max_dd) > 1e-9 else 0.0
    t_stat = (mean_r / std_r * math.sqrt(n)) if std_r > 1e-12 else 0.0
    return {
        "cagr": round(cagr, 4),
        "vol_ann": round(std_r * ann_sqrt, 4),
        "sharpe": round(sharpe, 4),
        "sortino": round(sortino, 4),
        "calmar": round(calmar, 4),
        "max_drawdown": round(max_dd, 4),
        "total_return": round(total_growth - 1.0, 4),
        "t_stat": round(t_stat, 4),
        "n": n,
    }


# ---------------------------------------------------------------------------
# 04 · Volatility Estimators & Variance Risk Premium
# ---------------------------------------------------------------------------


def parkinson_vol(
    highs: Sequence[float],
    lows: Sequence[float],
    *,
    ann_factor: float = 252.0,
) -> float:
    """Parkinson (1980) high-low range volatility (~5x more efficient than close-to-close)."""
    h = np.asarray(highs, dtype=float)
    lo = np.asarray(lows, dtype=float)
    mask = (h > 0.0) & (lo > 0.0) & (h >= lo)
    if int(np.sum(mask)) < 2:
        return 0.0
    hl = np.log(h[mask] / lo[mask])
    var = float(np.mean(hl * hl)) / (4.0 * math.log(2.0))
    return float(math.sqrt(max(0.0, var) * max(1.0, float(ann_factor))))


def garman_klass_vol(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    *,
    ann_factor: float = 252.0,
) -> float:
    """Garman-Klass (1980) OHLC volatility estimator."""
    o = np.asarray(opens, dtype=float)
    h = np.asarray(highs, dtype=float)
    lo = np.asarray(lows, dtype=float)
    c = np.asarray(closes, dtype=float)
    mask = (o > 0.0) & (h > 0.0) & (lo > 0.0) & (c > 0.0) & (h >= lo)
    if int(np.sum(mask)) < 2:
        return 0.0
    hl = np.log(h[mask] / lo[mask])
    co = np.log(c[mask] / o[mask])
    term = 0.5 * (hl ** 2) - (2.0 * math.log(2.0) - 1.0) * (co ** 2)
    var = max(0.0, float(np.mean(term)))
    return float(math.sqrt(var * max(1.0, float(ann_factor))))


def variance_risk_premium(
    implied_vol_pct: float,
    realized_returns: Sequence[float],
    *,
    ann_factor: float = 252.0,
) -> dict[str, Any]:
    """Carr & Wu (2009) / Bollerslev-Tauchen-Zhou (2009) Variance Risk Premium (IV^2 - RV^2)."""
    r = np.asarray([float(x) for x in realized_returns if math.isfinite(float(x))], dtype=float)
    iv_dec = max(0.0, float(implied_vol_pct)) / 100.0
    iv_var = iv_dec * iv_dec
    if r.size < 5:
        rv_var = 0.0
        rv_pct = 0.0
    else:
        rv_var = float(np.var(r, ddof=1)) * max(1.0, float(ann_factor))
        rv_pct = math.sqrt(max(0.0, rv_var)) * 100.0
    vrp_var = iv_var - rv_var
    vol_spread_pts = float(implied_vol_pct) - rv_pct
    regime = (
        "RICH_INSURANCE_SHORT_VOL_FAVORABLE"
        if vol_spread_pts >= 2.5
        else ("TAIL_STRESS_NEGATIVE_VRP" if vol_spread_pts < 0.0 else "NEUTRAL_VRP")
    )
    return {
        "implied_vol_pct": round(float(implied_vol_pct), 2),
        "realized_vol_pct": round(rv_pct, 2),
        "implied_variance": round(iv_var, 6),
        "realized_variance": round(rv_var, 6),
        "vrp_variance": round(vrp_var, 6),
        "vol_spread_pts": round(vol_spread_pts, 2),
        "regime": regime,
        "tail_rule": "Never sell variance without a defined-loss hedge (March 2020 tail risk).",
    }


# ---------------------------------------------------------------------------
# 05 · Market Making & Microstructure (Avellaneda-Stoikov, Roll, Kyle, Microprice, OBI)
# ---------------------------------------------------------------------------


def roll_spread(prices: Sequence[float]) -> dict[str, Any]:
    """Roll (1984) effective bid-ask spread estimator from trade prices alone."""
    p = np.asarray([float(x) for x in prices if float(x) > 0.0], dtype=float)
    if p.size < 4:
        return {"effective_spread": 0.0, "effective_spread_bps": 0.0, "serial_cov": 0.0}
    dp = np.diff(p)
    cov = float(np.cov(dp[1:], dp[:-1], ddof=1)[0, 1]) if dp.size >= 3 else 0.0
    spread = 2.0 * math.sqrt(max(0.0, -cov))
    mid = float(np.mean(p))
    return {
        "effective_spread": round(spread, 6),
        "effective_spread_bps": round((spread / max(mid, 1e-9)) * 10_000.0, 2),
        "serial_cov": round(cov, 8),
    }


def kyle_lambda(
    price_changes: Sequence[float],
    signed_volumes: Sequence[float],
) -> dict[str, Any]:
    """Kyle (1985) price impact / toxic-flow slope: delta_P = alpha + lambda * signed_vol."""
    dp = np.asarray(price_changes, dtype=float)
    sv = np.asarray(signed_volumes, dtype=float)
    n = min(dp.size, sv.size)
    if n < 4:
        return {"lambda": 0.0, "r_squared": 0.0, "toxicity_level": "INSUFFICIENT_DATA", "n": n}
    dp = dp[:n]
    sv = sv[:n]
    var_sv = float(np.var(sv, ddof=1))
    if var_sv <= 1e-18:
        return {"lambda": 0.0, "r_squared": 0.0, "toxicity_level": "LOW", "n": n}
    cov = float(np.cov(dp, sv, ddof=1)[0, 1])
    lam = cov / var_sv
    corr = float(np.corrcoef(dp, sv)[0, 1]) if float(np.std(dp, ddof=1)) > 1e-12 else 0.0
    r2 = corr * corr if math.isfinite(corr) else 0.0
    level = "HIGH_TOXIC_FLOW" if (lam > 0 and r2 >= 0.35) else ("MODERATE" if (lam > 0 and r2 >= 0.12) else "LOW")
    return {
        "lambda": float(lam),
        "r_squared": round(r2, 4),
        "toxicity_level": level,
        "n": n,
    }


def microprice(bid: float, ask: float, bid_size: float, ask_size: float) -> float:
    """Volume-weighted microprice leaning toward the thinner side about to be lifted."""
    b, a = float(bid), float(ask)
    qb, qa = max(0.0, float(bid_size)), max(0.0, float(ask_size))
    tot = qb + qa
    if tot <= 1e-12:
        return 0.5 * (b + a)
    return float((b * qa + a * qb) / tot)


def order_book_imbalance(
    bid_sizes: Sequence[float],
    ask_sizes: Sequence[float],
    *,
    depth: int = 20,
) -> dict[str, Any]:
    """Order Book Imbalance OBI(L) = (sum(Q_b) - sum(Q_a)) / (sum(Q_b) + sum(Q_a)) in [-1, 1]."""
    k = max(1, int(depth))
    qb = float(sum(max(0.0, float(x)) for x in list(bid_sizes)[:k]))
    qa = float(sum(max(0.0, float(x)) for x in list(ask_sizes)[:k]))
    tot = qb + qa
    obi = ((qb - qa) / tot) if tot > 1e-12 else 0.0
    pressure = "BID_HEAVY" if obi > 0.20 else ("ASK_HEAVY" if obi < -0.20 else "BALANCED")
    return {
        "obi": round(obi, 4),
        "bid_depth": round(qb, 4),
        "ask_depth": round(qa, 4),
        "levels_used": min(k, max(len(bid_sizes), len(ask_sizes))),
        "pressure": pressure,
    }


def avellaneda_stoikov_quotes(
    mid: float,
    inventory: float,
    sigma: float,
    *,
    gamma: float = 0.1,
    kappa: float = 1.5,
    horizon_t: float = 1.0,
) -> dict[str, Any]:
    """Avellaneda & Stoikov (2008) inventory-adjusted reservation price and optimal bid/ask."""
    s = float(mid)
    q = float(inventory)
    sig = max(1e-9, float(sigma))
    g = max(1e-6, float(gamma))
    k = max(1e-6, float(kappa))
    t_rem = max(0.0, float(horizon_t))
    var_t = sig * sig * t_rem
    reservation = s - q * g * var_t
    total_spread = g * var_t + (2.0 / g) * math.log(1.0 + g / k)
    half_spread = 0.5 * total_spread
    bid_q = reservation - half_spread
    ask_q = reservation + half_spread
    return {
        "mid": round(s, 6),
        "reservation_price": round(reservation, 6),
        "bid": round(bid_q, 6),
        "ask": round(ask_q, 6),
        "optimal_spread": round(total_spread, 6),
        "optimal_spread_bps": round((total_spread / max(abs(s), 1e-9)) * 10_000.0, 2),
        "inventory_skew": round(reservation - s, 6),
    }


# ---------------------------------------------------------------------------
# 06 · Optimal Execution (Almgren-Chriss 2000, Square-Root Impact, Perold IS, VWAP)
# ---------------------------------------------------------------------------


def almgren_chriss_trajectory(
    total_qty: float,
    *,
    n_steps: int = 12,
    sigma_per_step: float = 0.0005,
    eta: float = 1e-5,
    risk_aversion: float = 1e-6,
    horizon_minutes: float = 60.0,
) -> dict[str, Any]:
    """Almgren & Chriss (2000) optimal liquidation trajectory x(t) = X * sinh(kappa*(T-t))/sinh(kappa*T)."""
    x0 = max(0.0, float(total_qty))
    n = max(1, min(int(n_steps), 240))
    sig = max(1e-9, float(sigma_per_step))
    eta_v = max(1e-12, float(eta))
    lam = max(0.0, float(risk_aversion))
    dt = float(horizon_minutes) / n

    kappa_sq = (lam * sig * sig) / eta_v
    kappa = math.sqrt(max(0.0, kappa_sq))
    t_grid = np.linspace(0.0, float(n), n + 1)

    if kappa * n < 1e-6:
        remaining = x0 * (1.0 - t_grid / float(n))
        schedule_type = "TWAP (Low Urgency)"
    else:
        denom = math.sinh(kappa * n)
        remaining = x0 * np.sinh(kappa * (n - t_grid)) / max(denom, 1e-12)
        schedule_type = "FRONT_LOADED_HIGH_URGENCY" if (kappa * n) > 2.0 else "BALANCED_SINH"

    slices = -np.diff(remaining)
    slices = np.maximum(0.0, slices)
    # Re-normalize slices so sum == x0 exactly
    if float(np.sum(slices)) > 1e-12:
        slices = slices * (x0 / float(np.sum(slices)))
    remaining_clean = np.concatenate([[x0], np.maximum(0.0, x0 - np.cumsum(slices))])

    # Expected temporary impact cost and timing risk variance
    temp_cost = float(eta_v * np.sum((slices ** 2) / max(dt, 1e-9)))
    risk_var = float((sig ** 2) * dt * np.sum(remaining_clean[:-1] ** 2))
    front_half_pct = (float(np.sum(slices[: max(1, n // 2)])) / max(x0, 1e-12)) * 100.0

    return {
        "schedule_type": schedule_type,
        "total_qty": round(x0, 6),
        "n_steps": n,
        "horizon_minutes": round(float(horizon_minutes), 2),
        "kappa": round(kappa, 6),
        "front_half_executed_pct": round(front_half_pct, 2),
        "remaining_path": [round(float(v), 6) for v in remaining_clean],
        "slice_sizes": [round(float(v), 6) for v in slices],
        "expected_temp_impact": round(temp_cost, 6),
        "execution_risk_std": round(math.sqrt(max(0.0, risk_var)), 6),
    }


def sqrt_impact_bps(
    order_qty: float,
    adv: float,
    daily_vol: float,
    *,
    y_coeff: float = 0.6,
) -> dict[str, Any]:
    """Square-root market impact law: I ≈ Y * sigma * sqrt(Q / V) in basis points."""
    q = max(0.0, float(order_qty))
    v = max(1e-9, float(adv))
    sig = max(0.0, float(daily_vol))
    pov = q / v
    impact_dec = float(y_coeff) * sig * math.sqrt(pov)
    return {
        "impact_bps": round(impact_dec * 10_000.0, 2),
        "participation_pct_adv": round(pov * 100.0, 4),
        "y_coeff": float(y_coeff),
        "daily_vol_pct": round(sig * 100.0, 3),
    }


def implementation_shortfall_bps(
    decision_price: float,
    fill_prices: Sequence[float],
    fill_qtys: Sequence[float],
    *,
    side: str = "BUY",
) -> dict[str, Any]:
    """Perold (1988) Implementation Shortfall in basis points vs arrival/decision price."""
    dp = max(1e-9, float(decision_price))
    vwap_exec = compute_vwap(fill_prices, fill_qtys)
    sign = 1.0 if side.upper().strip() == "BUY" else -1.0
    is_bps = sign * ((vwap_exec - dp) / dp) * 10_000.0
    return {
        "decision_price": round(dp, 6),
        "execution_vwap": round(vwap_exec, 6),
        "implementation_shortfall_bps": round(is_bps, 2),
        "side": side.upper().strip(),
    }


def compute_vwap(prices: Sequence[float], volumes: Sequence[float]) -> float:
    """Volume-Weighted Average Price."""
    p = np.asarray(prices, dtype=float)
    v = np.maximum(0.0, np.asarray(volumes, dtype=float))
    n = min(p.size, v.size)
    if n == 0:
        return 0.0
    tot_v = float(np.sum(v[:n]))
    if tot_v <= 1e-12:
        return float(np.mean(p[:n]))
    return float(np.sum(p[:n] * v[:n]) / tot_v)


# ---------------------------------------------------------------------------
# 07 · Stat Arb & Trend (Kalman Hedge, Hurst, OU Half-Life, TSMOM)
# ---------------------------------------------------------------------------


def kalman_hedge_ratio(
    y: Sequence[float],
    x: Sequence[float],
    *,
    delta: float = 1e-4,
    obs_var: float = 1e-3,
) -> dict[str, Any]:
    """Online Kalman Filter for drifting hedge ratio y_t = alpha_t + beta_t * x_t + eps_t."""
    ya = np.asarray(y, dtype=float)
    xa = np.asarray(x, dtype=float)
    n = min(ya.size, xa.size)
    if n < 10:
        return {"beta": 1.0, "alpha": 0.0, "latest_zscore": 0.0, "betas": [], "n": n}

    ya = ya[:n]
    xa = xa[:n]
    theta = np.zeros(2, dtype=float)  # [beta, alpha]
    P = np.eye(2, dtype=float) * 1.0
    Q = (delta / max(1.0 - delta, 1e-9)) * np.eye(2, dtype=float)
    R = max(1e-9, float(obs_var))

    betas: list[float] = []
    spreads: list[float] = []
    zscores: list[float] = []
    for i in range(n):
        F = np.array([xa[i], 1.0], dtype=float)
        P_pred = P + Q
        y_hat = float(F @ theta)
        err = float(ya[i]) - y_hat
        S = float(F @ P_pred @ F) + R
        K = (P_pred @ F) / max(S, 1e-12)
        theta = theta + K * err
        P = P_pred - np.outer(K, F) @ P_pred
        betas.append(round(float(theta[0]), 6))
        spreads.append(err)
        zscores.append(err / math.sqrt(max(S, 1e-12)))

    return {
        "beta": round(float(theta[0]), 6),
        "alpha": round(float(theta[1]), 6),
        "latest_spread": round(float(spreads[-1]), 6),
        "latest_zscore": round(float(zscores[-1]), 4),
        "betas": betas[-120:],
        "n": n,
    }


def hurst_exponent(series: Sequence[float], *, max_lag: int = 20) -> dict[str, Any]:
    """Estimate Hurst exponent H from std(x_{t+k} - x_t) ~ k^H."""
    arr = np.asarray([float(x) for x in series if math.isfinite(float(x))], dtype=float)
    n = int(arr.size)
    max_k = min(max(4, int(max_lag)), max(4, n // 3))
    if n < 20:
        return {"hurst": 0.5, "regime": "INSUFFICIENT_DATA", "n": n}
    lags = np.arange(2, max_k + 1)
    taus: list[float] = []
    valid_lags: list[int] = []
    for k in lags:
        diff = arr[k:] - arr[:-k]
        s = float(np.std(diff))
        if s > 1e-12:
            taus.append(s)
            valid_lags.append(int(k))
    if len(taus) < 3:
        return {"hurst": 0.5, "regime": "RANDOM_WALK", "n": n}
    slope = float(np.polyfit(np.log(valid_lags), np.log(taus), 1)[0])
    h = max(0.0, min(1.0, slope))
    regime = "MEAN_REVERTING" if h < 0.45 else ("TRENDING" if h > 0.55 else "RANDOM_WALK")
    return {"hurst": round(h, 4), "regime": regime, "n": n}


def ou_half_life(spread: Sequence[float]) -> dict[str, Any]:
    """Ornstein-Uhlenbeck mean-reversion fit + Avellaneda & Lee (2010) s-score."""
    s = np.asarray([float(x) for x in spread if math.isfinite(float(x))], dtype=float)
    if s.size < 12:
        return {
            "half_life": float("inf"),
            "kappa": 0.0,
            "mean": 0.0,
            "sigma_eq": 0.0,
            "s_score": 0.0,
            "mean_reverting": False,
        }
    s_lag = s[:-1]
    ds = np.diff(s)
    X = np.column_stack([np.ones(s_lag.size), s_lag])
    coef, _, _, _ = np.linalg.lstsq(X, ds, rcond=None)
    a, b = float(coef[0]), float(coef[1])
    resid = ds - (a + b * s_lag)
    sigma_eps = float(np.std(resid, ddof=2)) if resid.size > 2 else float(np.std(resid))
    if b >= -1e-9 or b <= -1.99:
        return {
            "half_life": float("inf"),
            "kappa": 0.0,
            "mean": round(float(np.mean(s)), 6),
            "sigma_eq": round(float(np.std(s, ddof=1)), 6),
            "s_score": 0.0,
            "mean_reverting": False,
        }
    half_life = -math.log(2.0) / math.log(1.0 + b)
    kappa = -math.log(1.0 + b) * 252.0  # annualized mean-reversion speed (Avellaneda-Lee kappa > 8.4)
    m = -a / b
    sig_eq = sigma_eps / math.sqrt(max(1e-12, 1.0 - (1.0 + b) ** 2))
    s_score = (float(s[-1]) - m) / max(sig_eq, 1e-12)
    signal = (
        "OPEN_LONG"
        if (kappa > 8.4 and s_score < -1.25)
        else (
            "OPEN_SHORT"
            if (kappa > 8.4 and s_score > 1.25)
            else (
                "CLOSE_LONG"
                if s_score > -0.50 and s_score < 0.0
                else ("CLOSE_SHORT" if s_score < 0.75 and s_score > 0.0 else "HOLD")
            )
        )
    )
    return {
        "half_life": round(half_life, 2),
        "kappa": round(kappa, 2),
        "mean": round(m, 6),
        "sigma_eq": round(sig_eq, 6),
        "s_score": round(s_score, 4),
        "mean_reverting": half_life > 0 and half_life < 120.0,
        "avellaneda_lee_signal": signal,
    }


def tsmom_signal(
    closes: Sequence[float],
    *,
    lookback: int = 28,
    vol_lookback: int = 20,
    target_vol: float = 0.40,
    max_leverage: float = 1.0,
    ann_factor: float = 365.0,
) -> dict[str, Any]:
    """Time-Series Momentum (Moskowitz-Ooi-Pedersen 2012 / Liu-Tsyvinski 2021)."""
    c = np.asarray([float(x) for x in closes if float(x) > 0.0], dtype=float)
    lb = max(2, int(lookback))
    vlb = max(5, int(vol_lookback))
    if c.size < max(lb, vlb) + 2:
        return {
            "direction": 0,
            "lookback_return": 0.0,
            "realized_vol_ann": 0.0,
            "position_weight": 0.0,
            "signal": "FLAT",
        }
    lb_ret = float(c[-1] / c[-1 - lb] - 1.0)
    log_rets = np.diff(np.log(c[-(vlb + 1) :]))
    rv_ann = float(np.std(log_rets, ddof=1)) * math.sqrt(max(1.0, float(ann_factor)))
    direction = 1 if lb_ret > 0.0 else (-1 if lb_ret < 0.0 else 0)
    size = vol_target_weight(target_vol, rv_ann, max_leverage=max_leverage)
    pos = direction * size
    return {
        "direction": direction,
        "signal": "LONG" if direction > 0 else ("SHORT" if direction < 0 else "FLAT"),
        "lookback": lb,
        "lookback_return_pct": round(lb_ret * 100.0, 2),
        "realized_vol_ann_pct": round(rv_ann * 100.0, 2),
        "position_weight": round(pos, 4),
    }


# ---------------------------------------------------------------------------
# 08 · Portfolio Allocation (Exact Risk Parity & Bridgewater Equal-Risk + Pruning)
# ---------------------------------------------------------------------------


def risk_parity_weights(cov_matrix: Sequence[Sequence[float]]) -> dict[str, Any]:
    """Maillard-Roncalli-Teiletche (2010) Exact Equal Risk Contribution (Risk Parity) weights."""
    cov = np.asarray(cov_matrix, dtype=float)
    if cov.ndim != 2 or cov.shape[0] != cov.shape[1] or cov.shape[0] == 0:
        return {"weights": [], "risk_contributions": [], "portfolio_vol": 0.0}
    n = cov.shape[0]
    if n == 1:
        return {"weights": [1.0], "risk_contributions": [1.0], "portfolio_vol": round(math.sqrt(max(0.0, float(cov[0, 0]))), 6)}
    # Symmetrize and add tiny ridge for positive definiteness
    cov = 0.5 * (cov + cov.T) + np.eye(n) * 1e-10
    vols = np.sqrt(np.maximum(np.diag(cov), 1e-12))
    w0 = (1.0 / vols) / np.sum(1.0 / vols)
    target = np.full(n, 1.0 / n)

    def _obj(w: np.ndarray) -> float:
        port_var = float(w @ cov @ w)
        if port_var <= 1e-16:
            return 1e9
        mrc = cov @ w
        rc = (w * mrc) / port_var
        return float(np.sum((rc - target) ** 2))

    res = minimize(
        _obj,
        w0,
        method="SLSQP",
        bounds=[(1e-4, 1.0)] * n,
        constraints=[{"type": "eq", "fun": lambda w: float(np.sum(w)) - 1.0}],
        options={"ftol": 1e-12, "maxiter": 300},
    )
    w = res.x if res.success else w0
    w = np.maximum(0.0, w)
    w = w / max(float(np.sum(w)), 1e-12)
    port_var = float(w @ cov @ w)
    rc = (w * (cov @ w)) / max(port_var, 1e-16)
    return {
        "weights": [round(float(x), 6) for x in w],
        "risk_contributions": [round(float(x), 6) for x in rc],
        "portfolio_vol": round(math.sqrt(max(0.0, port_var)), 6),
        "converged": bool(res.success),
    }


def bridgewater_equal_risk_weights(
    strategy_vols: dict[str, float],
    *,
    correlation_matrix: dict[str, dict[str, float]] | None = None,
    strategy_scores: dict[str, float] | None = None,
    max_corr: float = 0.60,
) -> dict[str, Any]:
    """Bridgewater All-Weather inverse-vol weighting with correlation pruning (r > 0.60)."""
    active = {k: max(1e-6, abs(float(v))) for k, v in strategy_vols.items() if float(v) > 0.0}
    dropped: list[dict[str, Any]] = []
    if correlation_matrix and len(active) > 1:
        names = list(active.keys())
        scores = strategy_scores or {}
        removed: set[str] = set()
        for i, a in enumerate(names):
            if a in removed:
                continue
            for b in names[i + 1 :]:
                if b in removed:
                    continue
                corr = abs(float(correlation_matrix.get(a, {}).get(b, 0.0)))
                if corr > max_corr:
                    loser = b if float(scores.get(a, 0.0)) >= float(scores.get(b, 0.0)) else a
                    winner = a if loser == b else b
                    removed.add(loser)
                    dropped.append({"dropped": loser, "kept": winner, "abs_corr": round(corr, 3)})
                    if loser == a:
                        break
        for r_name in removed:
            active.pop(r_name, None)

    if not active:
        return {"weights": {}, "dropped": dropped}
    inv = {k: 1.0 / v for k, v in active.items()}
    tot = sum(inv.values())
    weights = {k: round(val / tot, 6) for k, val in inv.items()}
    return {"weights": weights, "dropped": dropped}


def build_quant_desk_report(
    symbol: str,
    bars: Sequence[dict[str, Any]],
    *,
    n_trials: int = 10,
    ann_factor: float = 252.0,
) -> dict[str, Any]:
    """One-call consolidated quant report (mirrors DipperPol /quant-report)."""
    opens = [float(b["open"]) for b in bars if float(b.get("close", 0.0)) > 0.0]
    highs = [float(b["high"]) for b in bars if float(b.get("close", 0.0)) > 0.0]
    lows = [float(b["low"]) for b in bars if float(b.get("close", 0.0)) > 0.0]
    closes = [float(b["close"]) for b in bars if float(b.get("close", 0.0)) > 0.0]
    volumes = [float(b.get("volume", 1.0)) for b in bars if float(b.get("close", 0.0)) > 0.0]
    if len(closes) < 15:
        return {"symbol": symbol.upper(), "available": False, "bars": len(closes)}

    rets = np.diff(np.log(np.asarray(closes, dtype=float)))
    perf = sharpe_sortino_calmar(rets, ann_factor=ann_factor)
    dsr = deflated_sharpe_ratio(rets, n_trials=n_trials, ann_factor=ann_factor)
    ewma = ewma_vol(rets, ann_factor=ann_factor)
    pk_vol = parkinson_vol(highs, lows, ann_factor=ann_factor)
    gk_vol = garman_klass_vol(opens, highs, lows, closes, ann_factor=ann_factor)
    hurst = hurst_exponent(np.log(np.asarray(closes, dtype=float)))
    tsmom = tsmom_signal(closes, lookback=min(28, max(5, len(closes) // 3)), ann_factor=ann_factor)
    roll = roll_spread(closes[-60:])
    kelly_full = kelly_continuous(perf["cagr"], 0.04, max(perf["vol_ann"], 0.05))
    adv = max(1.0, float(np.mean(volumes[-30:])))
    daily_vol_dec = max(0.002, perf["vol_ann"] / math.sqrt(max(1.0, ann_factor)))
    impact = sqrt_impact_bps(adv * 0.05, adv, daily_vol_dec)
    ac_sched = almgren_chriss_trajectory(adv * 0.05, n_steps=12, sigma_per_step=daily_vol_dec / math.sqrt(12.0))
    return {
        "symbol": symbol.upper(),
        "available": True,
        "bars": len(closes),
        "last_close": round(closes[-1], 6),
        "performance": perf,
        "deflated_sharpe": dsr,
        "volatility": {
            "ewma_ann_pct": round(ewma["current_vol_ann"] * 100.0, 2),
            "parkinson_ann_pct": round(pk_vol * 100.0, 2),
            "garman_klass_ann_pct": round(gk_vol * 100.0, 2),
        },
        "hurst": hurst,
        "tsmom": tsmom,
        "microstructure": {"roll_spread": roll, "vwap_20": round(compute_vwap(closes[-20:], volumes[-20:]), 6)},
        "sizing": {
            "kelly_full": round(kelly_full, 3),
            "half_kelly": round(fractional_kelly(kelly_full, fraction=0.5, cap=1.0), 3),
            "quarter_kelly": round(fractional_kelly(kelly_full, fraction=0.25, cap=1.0), 3),
        },
        "execution": {
            "sqrt_impact_5pct_adv": impact,
            "almgren_chriss_preview": ac_sched,
        },
    }
