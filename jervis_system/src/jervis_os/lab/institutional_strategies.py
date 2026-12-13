"""Institutional Paper-Only Strategy Suite & Portfolio Combiner.

Rebuilds published hedge-fund rules strictly in PAPER / RESEARCH mode (no live order routing):
  1. AQR Century Trend (1m/3m/12m blended vol-targeted TSMOM)
  2. AQR Betting Against Beta (Frazzini & Pedersen 2014, 0.6/0.4 shrinkage, beta-neutral)
  3. Avellaneda & Lee (2010) Statistical Arbitrage (ETF & PCA eigenportfolio OU s-score)
  4. WorldQuant 101 Formulaic Alphas Scanner (Kakushadze 2016 core production formulas)
  5. Bridgewater Equal-Risk + Ed Thorp Quarter-Kelly Portfolio Combiner -> next_day.csv
"""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from ..domain.models import utc_now_iso
from .quant_formulas import (
    bridgewater_equal_risk_weights,
    fractional_kelly,
    kelly_continuous,
    ou_half_life,
    sharpe_sortino_calmar,
    vol_target_weight,
)


def run_aqr_century_trend(
    price_map: Mapping[str, Sequence[float]],
    *,
    target_vol: float = 0.40,
    max_leverage: float = 1.0,
    ann_factor: float = 252.0,
) -> dict[str, Any]:
    """AQR Century Trend: equal-weighted 21d (1m), 63d (3m), and 252d (12m) vol-targeted TSMOM."""
    positions: list[dict[str, Any]] = []
    for sym, series in sorted(price_map.items()):
        c = np.asarray([float(x) for x in series if float(x) > 0.0], dtype=float)
        if c.size < 30:
            continue
        lbs = [lb for lb in (21, 63, 252) if c.size > lb + 1]
        if not lbs:
            lbs = [max(5, c.size // 3)]
        sigs = [1.0 if (c[-1] / c[-1 - lb] - 1.0) > 0 else -1.0 for lb in lbs]
        blend_sig = sum(sigs) / len(sigs)
        rets = np.diff(np.log(c[-min(61, c.size) :]))
        rv_ann = float(np.std(rets, ddof=1)) * math.sqrt(max(1.0, ann_factor)) if rets.size >= 3 else 0.20
        w = vol_target_weight(target_vol, rv_ann, max_leverage=max_leverage) * blend_sig
        positions.append(
            {
                "symbol": sym.upper(),
                "blend_signal": round(blend_sig, 3),
                "direction": "LONG" if w > 0.05 else ("SHORT" if w < -0.05 else "FLAT"),
                "realized_vol_ann_pct": round(rv_ann * 100.0, 2),
                "target_weight": round(w, 4),
                "lookbacks_used": lbs,
            }
        )
    return {
        "strategy": "aqr_century_trend",
        "label": "PAPER",
        "paper": "Hurst, Ooi, Pedersen (2017) / Moskowitz, Ooi, Pedersen (2012)",
        "positions": positions,
        "evaluated_at": utc_now_iso(),
    }


def run_aqr_betting_against_beta(
    asset_returns: Mapping[str, Sequence[float]],
    market_returns: Sequence[float],
    *,
    shrink: float = 0.60,
) -> dict[str, Any]:
    """Frazzini & Pedersen (2014) Betting Against Beta: long low-beta (1/b_L), short high-beta (1/b_H)."""
    mkt = np.asarray([float(x) for x in market_returns], dtype=float)
    if mkt.size < 20:
        return {"strategy": "aqr_betting_against_beta", "label": "PAPER", "available": False, "legs": []}
    mkt_std = float(np.std(mkt, ddof=1))
    if mkt_std <= 1e-12:
        return {"strategy": "aqr_betting_against_beta", "label": "PAPER", "available": False, "legs": []}

    betas: list[tuple[str, float]] = []
    for sym, r_seq in sorted(asset_returns.items()):
        r = np.asarray([float(x) for x in r_seq], dtype=float)
        n = min(r.size, mkt.size)
        if n < 20:
            continue
        r_s, m_s = r[-n:], mkt[-n:]
        std_r = float(np.std(r_s, ddof=1))
        corr = float(np.corrcoef(r_s, m_s)[0, 1]) if std_r > 1e-12 else 0.0
        raw_beta = corr * (std_r / mkt_std) if math.isfinite(corr) else 1.0
        shrunk_beta = float(shrink) * raw_beta + (1.0 - float(shrink)) * 1.0
        betas.append((sym.upper(), max(0.25, min(3.0, shrunk_beta))))

    if len(betas) < 2:
        return {"strategy": "aqr_betting_against_beta", "label": "PAPER", "available": False, "legs": []}

    betas.sort(key=lambda x: x[1])
    mid = len(betas) // 2
    low_leg = betas[:mid]
    high_leg = betas[mid:]
    avg_b_low = sum(b for _, b in low_leg) / max(1, len(low_leg))
    avg_b_high = sum(b for _, b in high_leg) / max(1, len(high_leg))

    long_scale = 1.0 / max(avg_b_low, 0.25)
    short_scale = 1.0 / max(avg_b_high, 0.25)

    legs: list[dict[str, Any]] = []
    for sym, b in low_leg:
        legs.append({"symbol": sym, "side": "LONG", "beta": round(b, 3), "weight": round(long_scale / len(low_leg), 4)})
    for sym, b in high_leg:
        legs.append({"symbol": sym, "side": "SHORT", "beta": round(b, 3), "weight": round(-short_scale / len(high_leg), 4)})

    net_beta = sum(lg["weight"] * lg["beta"] for lg in legs)
    return {
        "strategy": "aqr_betting_against_beta",
        "label": "PAPER",
        "paper": "Frazzini & Pedersen (2014) Betting Against Beta",
        "available": True,
        "avg_beta_low": round(avg_b_low, 3),
        "avg_beta_high": round(avg_b_high, 3),
        "net_book_beta": round(net_beta, 4),
        "beta_neutral_ok": abs(net_beta) <= 0.10,
        "legs": legs,
        "evaluated_at": utc_now_iso(),
    }


def run_avellaneda_lee_stat_arb(
    asset_returns: Mapping[str, Sequence[float]],
    *,
    factor_returns: Sequence[float] | None = None,
    use_pca: bool = True,
    n_factors: int = 2,
) -> dict[str, Any]:
    """Avellaneda & Lee (2010) Stat Arb: OU residual s-score using Sector ETF or PCA eigenportfolios."""
    syms = sorted(asset_returns.keys())
    if len(syms) < 2:
        return {"strategy": "avellaneda_lee_stat_arb", "label": "PAPER", "available": False, "signals": []}
    min_len = min(len(asset_returns[s]) for s in syms)
    if factor_returns is not None:
        min_len = min(min_len, len(factor_returns))
    if min_len < 30:
        return {"strategy": "avellaneda_lee_stat_arb", "label": "PAPER", "available": False, "signals": []}

    R = np.column_stack([np.asarray(list(asset_returns[s])[-min_len:], dtype=float) for s in syms])
    if use_pca or factor_returns is None:
        # Top-k PCA eigenportfolios of standardized return correlation matrix
        R_std = (R - np.mean(R, axis=0)) / np.maximum(np.std(R, axis=0, ddof=1), 1e-9)
        _, _, vt = np.linalg.svd(R_std, full_matrices=False)
        k = max(1, min(int(n_factors), vt.shape[0] - 1))
        factors = R_std @ vt[:k].T
        mode = f"PCA({k})"
    else:
        factors = np.asarray(list(factor_returns)[-min_len:], dtype=float).reshape(-1, 1)
        mode = "SECTOR_FACTOR"

    X = np.column_stack([np.ones(min_len), factors])
    signals: list[dict[str, Any]] = []
    for j, sym in enumerate(syms):
        y = R[:, j]
        coef, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
        eps = y - (X @ coef)
        cum_resid = np.cumsum(eps)
        ou = ou_half_life(cum_resid)
        signals.append(
            {
                "symbol": sym.upper(),
                "s_score": ou["s_score"],
                "kappa": ou["kappa"],
                "half_life_bars": ou["half_life"] if math.isfinite(ou["half_life"]) else 999.0,
                "signal": ou["avellaneda_lee_signal"],
                "mean_reverting": ou["mean_reverting"],
            }
        )
    signals.sort(key=lambda x: abs(x["s_score"]), reverse=True)
    return {
        "strategy": "avellaneda_lee_stat_arb",
        "label": "PAPER",
        "paper": "Avellaneda & Lee (2010) Statistical Arbitrage",
        "mode": mode,
        "available": True,
        "signals": signals,
        "evaluated_at": utc_now_iso(),
    }


def run_worldquant_alpha_scanner(
    ohlcv_map: Mapping[str, Sequence[dict[str, Any]]],
) -> dict[str, Any]:
    """Evaluate core Kakushadze (2016) WorldQuant 101 Formulaic Alphas & cross-sectional rank blend."""
    scores: list[dict[str, Any]] = []
    for sym, bars in sorted(ohlcv_map.items()):
        if len(bars) < 20:
            continue
        o = np.asarray([float(b["open"]) for b in bars[-20:]], dtype=float)
        h = np.asarray([float(b["high"]) for b in bars[-20:]], dtype=float)
        lo = np.asarray([float(b["low"]) for b in bars[-20:]], dtype=float)
        c = np.asarray([float(b["close"]) for b in bars[-20:]], dtype=float)
        v = np.asarray([max(1.0, float(b.get("volume") or 1.0)) for b in bars[-20:]], dtype=float)

        # Alpha #101: (close - open) / ((high - low) + 0.001)
        a101 = float((c[-1] - o[-1]) / ((h[-1] - lo[-1]) + 1e-3))
        # Alpha #12: sign(delta(volume, 1)) * (-1 * delta(close, 1))
        dv = float(v[-1] - v[-2])
        dc = float(c[-1] - c[-2])
        a12 = (1.0 if dv > 0 else (-1.0 if dv < 0 else 0.0)) * (-dc / max(c[-2], 1e-9)) * 100.0
        # Alpha #6: -1 * correlation(open, volume, 10)
        corr_ov = float(np.corrcoef(o[-10:], v[-10:])[0, 1]) if (np.std(o[-10:]) > 1e-12 and np.std(v[-10:]) > 1e-12) else 0.0
        a6 = -corr_ov if math.isfinite(corr_ov) else 0.0
        # Alpha #54: -1 * ((low - close) * open^5) / ((low - high) * close^5) simplified scale-invariant
        a54 = float(-((lo[-1] - c[-1]) / min(-1e-6, lo[-1] - h[-1])) * ((o[-1] / max(c[-1], 1e-9)) ** 5))
        # Alpha #41: sqrt(high * low) - vwap
        vwap = float(np.sum(((h[-5:] + lo[-5:] + c[-5:]) / 3.0) * v[-5:]) / max(float(np.sum(v[-5:])), 1e-9))
        a41 = float((math.sqrt(max(1e-9, h[-1] * lo[-1])) - vwap) / max(c[-1], 1e-9)) * 100.0

        composite = 0.30 * a101 + 0.20 * np.tanh(a12) + 0.25 * a6 + 0.15 * np.tanh(a54) + 0.10 * np.tanh(a41)
        scores.append(
            {
                "symbol": sym.upper(),
                "alpha_101": round(a101, 4),
                "alpha_12": round(a12, 4),
                "alpha_6": round(a6, 4),
                "alpha_54": round(a54, 4),
                "alpha_41": round(a41, 4),
                "composite_score": round(float(composite), 4),
            }
        )

    scores.sort(key=lambda x: x["composite_score"], reverse=True)
    n = len(scores)
    for i, sc in enumerate(scores):
        sc["rank"] = i + 1
        sc["bucket"] = "LONG_TOP" if (n >= 3 and i == 0) else ("SHORT_BOTTOM" if (n >= 3 and i == n - 1) else "NEUTRAL")
    return {
        "strategy": "worldquant_101_alphas",
        "label": "PAPER",
        "paper": "Kakushadze (2016) 101 Formulaic Alphas",
        "count": n,
        "rankings": scores,
        "evaluated_at": utc_now_iso(),
    }


def combine_survivor_portfolio(
    strategy_returns: Mapping[str, Sequence[float]],
    *,
    max_corr: float = 0.60,
    kelly_fraction: float = 0.25,
    max_gross_leverage: float = 1.5,
    orders_dir: Path | None = None,
) -> dict[str, Any]:
    """Bridgewater All-Weather equal-risk + correlation pruning + Thorp Quarter-Kelly combiner."""
    names = sorted(strategy_returns.keys())
    if not names:
        return {"label": "PAPER", "weights": {}, "book_leverage": 0.0, "dropped": []}

    min_len = min(len(strategy_returns[k]) for k in names)
    if min_len < 10:
        return {"label": "PAPER", "weights": {}, "book_leverage": 0.0, "dropped": []}

    vols: dict[str, float] = {}
    scores: dict[str, float] = {}
    ret_arrs: dict[str, np.ndarray] = {}
    for k in names:
        r = np.asarray(list(strategy_returns[k])[-min_len:], dtype=float)
        ret_arrs[k] = r
        perf = sharpe_sortino_calmar(r, ann_factor=252.0)
        vols[k] = max(0.01, float(perf["vol_ann"]))
        scores[k] = float(perf["sharpe"])

    corr_map: dict[str, dict[str, float]] = {k: {} for k in names}
    for a in names:
        for b in names:
            c_val = float(np.corrcoef(ret_arrs[a], ret_arrs[b])[0, 1]) if a != b else 1.0
            corr_map[a][b] = c_val if math.isfinite(c_val) else 0.0

    bw = bridgewater_equal_risk_weights(vols, correlation_matrix=corr_map, strategy_scores=scores, max_corr=max_corr)
    weights = bw["weights"]
    if not weights:
        return {"label": "PAPER", "weights": {}, "book_leverage": 0.0, "dropped": bw["dropped"]}

    book_rets = np.zeros(min_len, dtype=float)
    for k, w in weights.items():
        book_rets += float(w) * ret_arrs[k]
    book_perf = sharpe_sortino_calmar(book_rets, ann_factor=252.0)
    k_full = kelly_continuous(book_perf["cagr"], 0.04, max(book_perf["vol_ann"], 0.05))
    book_lev = fractional_kelly(k_full, fraction=kelly_fraction, cap=max_gross_leverage, floor=0.10)
    scaled_weights = {k: round(float(w) * book_lev, 4) for k, w in weights.items()}

    csv_path = ""
    if orders_dir is not None:
        orders_dir.mkdir(parents=True, exist_ok=True)
        out = (orders_dir / "next_day.csv").resolve()
        with out.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["generated_at", "label", "strategy", "equal_risk_weight", "scaled_target_weight"])
            now = utc_now_iso()
            for k, w in weights.items():
                writer.writerow([now, "PAPER", k, w, scaled_weights[k]])
        csv_path = str(out)

    return {
        "label": "PAPER",
        "equal_risk_weights": weights,
        "scaled_weights": scaled_weights,
        "kelly_full_leverage": round(k_full, 3),
        "book_leverage": round(book_lev, 3),
        "max_gross_leverage": max_gross_leverage,
        "dropped_correlated": bw["dropped"],
        "book_performance": book_perf,
        "orders_csv": csv_path,
        "evaluated_at": utc_now_iso(),
    }
