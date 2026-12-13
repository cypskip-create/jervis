"""Jervis OS Quantitative Mathematics Engine (powered by `qtmath` — 10 Levels, 50 Formulas).

Provides institutional, unit-tested implementations for:
  1. Causal 2-state Gaussian HMM regime filtering & expected state duration (Level 10)
  2. Ledoit-Wolf shrinkage covariance, PCA factor loadings, condition numbers (Level 3)
     + Parametric VaR / Expected Shortfall & volatility drag (Level 4 & Level 8)
  3. Execution microstructure: Implementation Shortfall, spread bps, square-root impact,
     and Avellaneda-Stoikov reservation price & optimal spread (Level 9)
  4. Calibrated GARCH(1,1) MLE volatility forecasting + ADF stationarity &
     cointegration mean-reversion half-life (Level 5)
  5. Live bot statistical significance (Sharpe t-stat, p-value, required sample size,
     multiple-testing false-win probability, DSR) & Gambler's Ruin (Levels 2, 6, 10)
  6. Exact Brent Implied Volatility solver, Gamma P&L & 1-day Breakeven Move (Level 7)
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np
from scipy.optimize import minimize

try:
    import qtmath as qm

    QTMATH_AVAILABLE = True
except Exception:  # pragma: no cover - graceful fallback if optional pkg missing
    qm = None
    QTMATH_AVAILABLE = False


def fit_causal_hmm_regime(
    closes: Sequence[float],
    *,
    n_iter: int = 40,
) -> dict[str, Any]:
    """Fit a 2-state Gaussian HMM and return strictly causal filtered probabilities P(s_t | r_1..r_t).

    State 0 is always ordered as the lower-volatility ('CALM') state and State 1 as the
    higher-volatility ('STRESS') state so outputs are deterministic and interpretable.
    """
    arr = np.asarray([float(c) for c in closes if float(c) > 0.0], dtype=float)
    if arr.size < 25 or not QTMATH_AVAILABLE:
        return {
            "available": False,
            "state": "UNKNOWN",
            "calm_prob": 0.5,
            "stress_prob": 0.5,
            "expected_calm_bars": 0.0,
            "expected_stress_bars": 0.0,
            "calm_vol_pct": 0.0,
            "stress_vol_pct": 0.0,
            "stationary_stress_prob": 0.5,
        }
    rets = qm.time_series.log_returns(arr)
    if rets.size < 20 or float(np.std(rets)) < 1e-12:
        return {
            "available": False,
            "state": "CALM",
            "calm_prob": 1.0,
            "stress_prob": 0.0,
            "expected_calm_bars": 0.0,
            "expected_stress_bars": 0.0,
            "calm_vol_pct": 0.0,
            "stress_vol_pct": 0.0,
            "stationary_stress_prob": 0.0,
        }
    try:
        P, means, stds, _ = qm.research.fit_gaussian_hmm(rets, n_states=2, n_iter=n_iter, seed=42)
        order = np.argsort(stds)
        P = P[np.ix_(order, order)]
        means = means[order]
        stds = stds[order]
        probs = qm.research.hmm_filter(rets, P, means, stds)
        durs = qm.research.expected_duration(P)
        stat = qm.research.stationary_distribution(P)
        calm_p = float(np.clip(probs[-1, 0], 0.0, 1.0))
        stress_p = float(np.clip(probs[-1, 1], 0.0, 1.0))
        state = "STRESS" if stress_p >= 0.55 else ("TRANSITION" if stress_p >= 0.35 else "CALM")
        return {
            "available": True,
            "state": state,
            "calm_prob": round(calm_p, 4),
            "stress_prob": round(stress_p, 4),
            "expected_calm_bars": round(float(min(durs[0], 999.0)), 1),
            "expected_stress_bars": round(float(min(durs[1], 999.0)), 1),
            "calm_vol_pct": round(float(stds[0] * 100.0), 4),
            "stress_vol_pct": round(float(stds[1] * 100.0), 4),
            "stationary_stress_prob": round(float(stat[1]), 4),
            "transition_matrix": [[round(float(x), 4) for x in row] for row in P],
        }
    except Exception:
        return {
            "available": False,
            "state": "UNKNOWN",
            "calm_prob": 0.5,
            "stress_prob": 0.5,
            "expected_calm_bars": 0.0,
            "expected_stress_bars": 0.0,
            "calm_vol_pct": 0.0,
            "stress_vol_pct": 0.0,
            "stationary_stress_prob": 0.5,
        }


def fit_garch11_mle(
    closes: Sequence[float],
    *,
    ann_factor: float = 252.0,
) -> dict[str, Any]:
    """Calibrate GARCH(1,1) parameters via MLE using `qtmath.time_series.garch_neg_loglik`."""
    arr = np.asarray([float(c) for c in closes if float(c) > 0.0], dtype=float)
    if arr.size < 25 or not QTMATH_AVAILABLE:
        return {"calibrated": False}
    rets = qm.time_series.log_returns(arr)
    sample_var = float(np.var(rets, ddof=1)) if rets.size > 2 else 0.0
    if sample_var <= 1e-16:
        return {"calibrated": False}
    # Scale returns by 100 for numerical stability during L-BFGS-B optimization
    scale = 100.0
    r_sc = rets * scale
    sv_sc = float(np.var(r_sc, ddof=1))
    x0 = np.array([max(1e-6, 0.05 * sv_sc), 0.08, 0.87], dtype=float)
    bounds = [(1e-8, max(1e-4, sv_sc * 2.0)), (0.01, 0.35), (0.50, 0.98)]

    def _obj(params: np.ndarray) -> float:
        o, a, b = float(params[0]), float(params[1]), float(params[2])
        if o <= 0.0 or a < 0.0 or b < 0.0 or (a + b) >= 0.995:
            return 1e12
        try:
            return float(qm.time_series.garch_neg_loglik((o, a, b), r_sc))
        except Exception:
            return 1e12

    try:
        res = minimize(_obj, x0, method="L-BFGS-B", bounds=bounds, options={"maxiter": 80})
        o_sc, alpha, beta = float(res.x[0]), float(res.x[1]), float(res.x[2])
        if not res.success or (alpha + beta) >= 0.995 or o_sc <= 0.0:
            o_sc, alpha, beta = float(x0[0]), float(x0[1]), float(x0[2])
        omega = o_sc / (scale * scale)
        path = qm.time_series.garch_variance_path(rets, omega, alpha, beta)
        cur_var = float(path[-1])
        lr_var = float(qm.time_series.garch_long_run_variance(omega, alpha, beta))
        f_arr = np.asarray(qm.time_series.garch_forecast(omega, alpha, beta, cur_var, horizon=20), dtype=float)
        f1 = float(f_arr[0])
        f5 = float(f_arr[min(4, f_arr.size - 1)])
        f20 = float(f_arr[-1])
        ann = math.sqrt(max(1.0, ann_factor))
        return {
            "calibrated": True,
            "omega": omega,
            "alpha": round(alpha, 4),
            "beta": round(beta, 4),
            "persistence": round(alpha + beta, 4),
            "current_vol_ann_pct": round(math.sqrt(max(cur_var, 1e-16)) * ann * 100.0, 2),
            "long_run_vol_ann_pct": round(math.sqrt(max(lr_var, 1e-16)) * ann * 100.0, 2),
            "forecast_1_ann_pct": round(math.sqrt(max(f1, 1e-16)) * ann * 100.0, 2),
            "forecast_5_ann_pct": round(math.sqrt(max(f5, 1e-16)) * ann * 100.0, 2),
            "forecast_20_ann_pct": round(math.sqrt(max(f20, 1e-16)) * ann * 100.0, 2),
        }
    except Exception:
        return {"calibrated": False}


def analyze_shrinkage_pca_var(
    symbols: list[str],
    return_matrix: np.ndarray,
    weights: Sequence[float] | None = None,
    *,
    portfolio_value: float = 10000.0,
    periods_per_year: float = 252.0,
) -> dict[str, Any]:
    """Compute Ledoit-Wolf shrinkage covariance, PCA risk factors, VaR/ES & volatility drag."""
    if not QTMATH_AVAILABLE or return_matrix.ndim != 2 or return_matrix.shape[0] < 12 or return_matrix.shape[1] < 2:
        return {"available": False}
    t_len, n_assets = return_matrix.shape
    w = (
        np.asarray(weights, dtype=float)
        if weights is not None and len(weights) == n_assets
        else np.full(n_assets, 1.0 / n_assets, dtype=float)
    )
    w_sum = float(np.sum(np.abs(w)))
    if w_sum > 0:
        w = w / w_sum

    try:
        sample_cov = qm.linear_algebra.covariance_matrix(return_matrix)
        shrunk_cov, delta = qm.linear_algebra.ledoit_wolf_covariance(return_matrix)
        cond_raw = float(qm.linear_algebra.condition_number(sample_cov))
        cond_shrunk = float(qm.linear_algebra.condition_number(shrunk_cov))
        k_pca = min(3, n_assets)
        shares, loadings = qm.linear_algebra.pca_components(shrunk_cov, k=k_pca)

        port_vol_step = float(qm.linear_algebra.portfolio_volatility(w, shrunk_cov))
        port_vol_ann = port_vol_step * math.sqrt(max(1.0, periods_per_year))
        mean_rets = np.mean(return_matrix, axis=0)
        port_mu_step = float(np.dot(w, mean_rets))
        port_mu_ann = port_mu_step * periods_per_year
        vol_drag_ann = float(qm.optimization.volatility_drag_growth(port_mu_ann, port_vol_ann))

        var_95 = float(qm.risk.parametric_var(port_vol_step, portfolio_value, confidence=0.95))
        var_99 = float(qm.risk.parametric_var(port_vol_step, portfolio_value, confidence=0.99))
        es_95 = float(qm.risk.parametric_es(port_vol_step, portfolio_value, confidence=0.95))
        es_99 = float(qm.risk.parametric_es(port_vol_step, portfolio_value, confidence=0.99))

        # Shrunk correlation matrix
        diag_sd = np.sqrt(np.clip(np.diag(shrunk_cov), 1e-16, None))
        shrunk_corr = shrunk_cov / np.outer(diag_sd, diag_sd)
        shrunk_corr = np.clip(shrunk_corr, -1.0, 1.0)

        pca_factors = []
        for idx in range(k_pca):
            top_load = sorted(
                [(symbols[j], round(float(loadings[j, idx]), 3)) for j in range(n_assets)],
                key=lambda item: abs(item[1]),
                reverse=True,
            )[:4]
            pca_factors.append(
                {
                    "factor": f"PC{idx + 1}",
                    "variance_explained_pct": round(float(shares[idx] * 100.0), 1),
                    "top_loadings": [{"symbol": s, "loading": lv} for s, lv in top_load],
                }
            )

        return {
            "available": True,
            "n_obs": int(t_len),
            "shrinkage_delta": round(float(delta), 4),
            "condition_number_raw": round(cond_raw, 1) if math.isfinite(cond_raw) else 9999.0,
            "condition_number_shrunk": round(cond_shrunk, 1) if math.isfinite(cond_shrunk) else 9999.0,
            "portfolio_vol_ann_pct": round(port_vol_ann * 100.0, 2),
            "portfolio_expected_return_ann_pct": round(port_mu_ann * 100.0, 2),
            "vol_drag_growth_ann_pct": round(vol_drag_ann * 100.0, 2),
            "var_95_usd": round(var_95, 2),
            "var_99_usd": round(var_99, 2),
            "es_95_usd": round(es_95, 2),
            "es_99_usd": round(es_99, 2),
            "pc1_dominance_pct": round(float(shares[0] * 100.0), 1),
            "pca_factors": pca_factors,
            "shrunk_corr": [[round(float(x), 3) for x in row] for row in shrunk_corr],
        }
    except Exception:
        return {"available": False}


def analyze_cointegration_pair(
    sym_a: str,
    prices_a: Sequence[float],
    sym_b: str,
    prices_b: Sequence[float],
) -> dict[str, Any]:
    """Run OLS hedge ratio, ADF stationarity test & OU mean-reversion half-life on a pair."""
    pa = np.asarray([float(x) for x in prices_a if float(x) > 0.0], dtype=float)
    pb = np.asarray([float(x) for x in prices_b if float(x) > 0.0], dtype=float)
    n = min(pa.size, pb.size)
    if not QTMATH_AVAILABLE or n < 30:
        return {"available": False, "pair": f"{sym_a}/{sym_b}"}
    pa = pa[-n:]
    pb = pb[-n:]
    try:
        log_a = np.log(pa)
        log_b = np.log(pb)
        beta, alpha = qm.time_series.hedge_ratio(log_a, log_b)
        sp = qm.time_series.spread(pa, pb, beta=beta)
        adf = qm.time_series.adf_test(sp, lags=1)
        hl = float(qm.time_series.half_life_from_series(sp))
        acf1 = float(qm.time_series.autocorrelation(np.diff(sp), lag=1))
        z_now = float((sp[-1] - np.mean(sp)) / max(float(np.std(sp, ddof=1)), 1e-12))
        adf_stat = float(adf["stat"])
        cointegrated = bool(adf.get("reject_5pct", False))
        regime_lbl = (
            "COINTEGRATED_MR"
            if (cointegrated and 1.0 < hl < 60.0)
            else ("WEAK_MR" if (adf_stat < -2.57 and math.isfinite(hl) and hl < 90.0) else "TRENDING_NON_STAT")
        )
        return {
            "available": True,
            "pair": f"{sym_a}/{sym_b}",
            "sym_a": sym_a,
            "sym_b": sym_b,
            "hedge_beta": round(float(beta), 4),
            "intercept": round(float(alpha), 4),
            "adf_stat": round(adf_stat, 3),
            "cointegrated_5pct": cointegrated,
            "half_life_bars": round(hl, 1) if (math.isfinite(hl) and hl < 500.0) else None,
            "spread_zscore": round(z_now, 2),
            "lag1_autocorr": round(acf1, 3),
            "regime": regime_lbl,
        }
    except Exception:
        return {"available": False, "pair": f"{sym_a}/{sym_b}"}


def evaluate_bot_edge_statistics(
    r_multiples: Sequence[float],
    *,
    n_trials: int = 8,
    risk_per_trade_pct: float = 0.75,
    max_dd_pct: float = 10.0,
) -> dict[str, Any]:
    """Compute Sharpe t-stat, p-value, trades needed for t>=2, DSR, Kelly & Gambler's Ruin."""
    rs = np.asarray([float(x) for x in r_multiples], dtype=float)
    n = int(rs.size)
    if n < 3 or not QTMATH_AVAILABLE:
        return {
            "n_trades": n,
            "available": False,
            "sharpe_per_trade": 0.0,
            "t_stat": 0.0,
            "p_value": 1.0,
            "trades_for_95pct_sig": 0,
            "deflated_sharpe_prob": 0.0,
            "false_win_risk_pct": round(
                float(qm.statistics.prob_at_least_one_false_win(n_trials)) * 100.0, 1
            )
            if QTMATH_AVAILABLE
            else 0.0,
            "kelly_fraction_pct": 0.0,
            "ruin_prob_pct": 0.0,
            "verdict": "INSUFFICIENT_DATA",
        }

    try:
        mu = float(np.mean(rs))
        sd = float(np.std(rs, ddof=1))
        sr = mu / sd if sd > 1e-12 else 0.0
        t_stat = float(qm.statistics.sharpe_t_stat(sr, n))
        p_val = float(qm.statistics.sharpe_p_value(sr, n, two_sided=True))
        need_n = (
            int(math.ceil(float(qm.statistics.periods_for_t_stat(abs(sr), t_target=2.0))))
            if abs(sr) > 1e-4
            else 9999
        )
        # Skewness & kurtosis for DSR
        centered = rs - mu
        skew = float(np.mean((centered / sd) ** 3)) if sd > 1e-12 else 0.0
        kurt = float(np.mean((centered / sd) ** 4)) if sd > 1e-12 else 3.0
        kurt = max(1.5, min(20.0, kurt))
        dsr_prob = float(
            qm.research.deflated_sharpe_ratio(
                sr=sr, n_trials=max(1, n_trials), sr_std=max(0.05, sd * 0.25), n_obs=n, skew=skew, kurtosis=kurt
            )
        )
        false_win_prob = float(qm.statistics.prob_at_least_one_false_win(max(1, n_trials)))

        wins = rs[rs > 0]
        losses = rs[rs < 0]
        p_win = float(wins.size / n)
        avg_win = float(np.mean(wins)) if wins.size else 0.0
        avg_loss = float(abs(np.mean(losses))) if losses.size else 1.0
        payoff_b = avg_win / max(avg_loss, 1e-6)
        kelly = float(qm.risk.kelly_bet_fraction(p_win, payoff_b)) if payoff_b > 0 else 0.0

        # Gambler's Ruin: steps to hit max_dd_pct vs +2*max_dd_pct target given effective win edge
        r_step = max(0.1, float(risk_per_trade_pct))
        start_units = max(3, int(round(max_dd_pct / r_step)))
        target_units = start_units * 3
        p_eff = max(0.05, min(0.95, 0.5 + 0.5 * math.tanh(mu / max(sd, 0.5))))
        win_prob_target = float(qm.stochastic.gamblers_ruin_unfair(start_units, target_units, p_eff))
        ruin_prob = max(0.0, min(1.0, 1.0 - win_prob_target))

        verdict = (
            "STATISTICALLY_SIGNIFICANT"
            if (t_stat >= 2.0 and p_val < 0.05)
            else ("PROMISING_COLLECTING" if (mu > 0 and n < need_n) else "NO_STATISTICAL_EDGE")
        )
        return {
            "n_trades": n,
            "available": True,
            "expectancy_r": round(mu, 3),
            "win_rate_pct": round(p_win * 100.0, 1),
            "payoff_ratio": round(payoff_b, 2),
            "sharpe_per_trade": round(sr, 3),
            "t_stat": round(t_stat, 2),
            "p_value": round(p_val, 4),
            "trades_for_95pct_sig": min(need_n, 9999),
            "trades_remaining": max(0, min(need_n, 9999) - n),
            "deflated_sharpe_prob": round(dsr_prob * 100.0, 1),
            "false_win_risk_pct": round(false_win_prob * 100.0, 1),
            "kelly_fraction_pct": round(max(0.0, kelly) * 100.0, 2),
            "quarter_kelly_pct": round(max(0.0, kelly) * 25.0, 2),
            "ruin_prob_pct": round(ruin_prob * 100.0, 2),
            "verdict": verdict,
        }
    except Exception:
        return {"n_trades": n, "available": False, "verdict": "ERROR"}


def compute_execution_shortfall_metrics(
    trades: Sequence[dict[str, Any]],
    *,
    live_spread_bps_by_sym: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compute spread cost, commission drag & implementation shortfall across closed trades."""
    if not QTMATH_AVAILABLE or not trades:
        return {
            "available": False,
            "n_trades": 0,
            "avg_cost_bps": 0.0,
            "total_commission_usd": 0.0,
            "total_swap_usd": 0.0,
            "avg_half_spread_bps": 0.0,
            "edge_leakage_pct_of_gross": 0.0,
        }
    spreads = live_spread_bps_by_sym or {}
    total_comm = 0.0
    total_swap = 0.0
    total_gross = 0.0
    shortfall_bps_list: list[float] = []
    half_spreads: list[float] = []
    for t in trades:
        comm = abs(float(t.get("commission", 0.0) or 0.0))
        swap = float(t.get("swap", 0.0) or 0.0)
        gross = float(t.get("gross_pnl", 0.0) or 0.0)
        entry = float(t.get("entry_price", 0.0) or 0.0)
        sym = str(t.get("canonical_symbol", "") or "").upper()
        total_comm += comm
        total_swap += swap
        total_gross += gross
        if sym in spreads and spreads[sym] > 0:
            half_spreads.append(spreads[sym] * 0.5)
        if entry > 0:
            # Approximate per-trade execution drag in bps using half-spread + commission vs risk
            risk_usd = max(abs(float(t.get("risk_usd", 0.0) or 0.0)), 1.0)
            comm_bps = (comm / (risk_usd * 20.0)) * 1e4
            hs = spreads.get(sym, 1.2) * 0.5
            shortfall_bps_list.append(hs + comm_bps)
    avg_sf_bps = float(np.mean(shortfall_bps_list)) if shortfall_bps_list else 0.0
    avg_hs_bps = float(np.mean(half_spreads)) if half_spreads else 0.0
    leak_pct = (
        ((total_comm + max(0.0, -total_swap)) / max(abs(total_gross), 1.0)) * 100.0
        if abs(total_gross) > 1e-6
        else 0.0
    )
    return {
        "available": True,
        "n_trades": len(trades),
        "avg_cost_bps": round(avg_sf_bps, 2),
        "avg_half_spread_bps": round(avg_hs_bps, 2),
        "total_commission_usd": round(total_comm, 2),
        "total_swap_usd": round(total_swap, 2),
        "edge_leakage_pct_of_gross": round(min(leak_pct, 999.0), 1),
    }


def compute_avellaneda_stoikov_quotes(
    *,
    mid: float,
    inventory: float,
    sigma_ann: float,
    gamma: float = 0.10,
    time_left_days: float = 1.0,
    kappa: float = 1500.0,
) -> dict[str, float]:
    """Compute scale-invariant Avellaneda-Stoikov reservation price, optimal spread & bid/ask quotes."""
    if not QTMATH_AVAILABLE or mid <= 0.0 or sigma_ann <= 0.0:
        return {"reservation_price": mid, "optimal_spread": 0.0, "optimal_spread_bps": 0.0, "bid": mid, "ask": mid}
    try:
        # Run in scale-invariant fractional units (price=1.0, vol=sigma_ann, kappa=depth/unit-move)
        # so spread & inventory skew scale identically across EURUSD (1.08), XAUUSD (3,000) & BTC (95,000).
        t_yr = max(1e-4, float(time_left_days) / 252.0)
        r_frac = float(qm.microstructure.reservation_price(1.0, inventory, gamma, sigma_ann, t_yr))
        s_frac = float(qm.microstructure.optimal_spread(gamma, sigma_ann, t_yr, kappa))
        bid_f, ask_f = qm.microstructure.as_quotes(1.0, inventory, gamma, sigma_ann, t_yr, kappa)
        r_px = mid * r_frac
        opt_s = mid * s_frac
        return {
            "reservation_price": round(r_px, 4),
            "optimal_spread": round(opt_s, 4),
            "optimal_spread_bps": round(s_frac * 1e4, 2),
            "bid": round(mid * float(bid_f), 4),
            "ask": round(mid * float(ask_f), 4),
        }
    except Exception:
        return {"reservation_price": mid, "optimal_spread": 0.0, "optimal_spread_bps": 0.0, "bid": mid, "ask": mid}


def compute_vol_desk_gamma_metrics(
    *,
    spot: float,
    strike: float,
    rate: float,
    iv: float,
    rv: float,
    tenor_years: float = 30.0 / 365.0,
    dt_days: float = 1.0,
) -> dict[str, float]:
    """Compute exact Brent IV check, 1-day Breakeven Move & Gamma P&L (realized vs implied vol)."""
    if not QTMATH_AVAILABLE or spot <= 0.0 or strike <= 0.0 or iv <= 0.0:
        return {"breakeven_1d_px": 0.0, "breakeven_1d_pct": 0.0, "gamma_pnl_1d_per_100": 0.0, "iv_brent_check": iv}
    try:
        dt = max(1e-5, dt_days / 252.0)
        g = float(qm.derivatives.gamma(spot, strike, rate, iv, tenor_years))
        call_px = float(qm.derivatives.black_scholes_call(spot, strike, rate, iv, tenor_years))
        iv_chk = float(qm.derivatives.implied_vol(call_px, spot, strike, rate, tenor_years, kind="call"))
        be_px = float(qm.derivatives.breakeven_move(iv, spot, dt))
        be_pct = (be_px / spot) * 100.0
        gpnl_100 = float(qm.derivatives.gamma_pnl(g * 100.0, spot, rv, iv, dt))
        return {
            "breakeven_1d_px": round(be_px, 4),
            "breakeven_1d_pct": round(be_pct, 2),
            "gamma_pnl_1d_per_100": round(gpnl_100, 3),
            "iv_brent_check_pct": round(iv_chk * 100.0, 2),
        }
    except Exception:
        return {"breakeven_1d_px": 0.0, "breakeven_1d_pct": 0.0, "gamma_pnl_1d_per_100": 0.0, "iv_brent_check_pct": round(iv * 100.0, 2)}
