"""BQuant Quantitative Research Lab (BQNT <GO>): GARCH(1,1), MAC3 PCA-Shrinkage Risk,
Declarative BQL Query Engine, and Interactive Strategy Backtest Sweep.

Grounded in:
  - Open Source Quant Stack Layer 3-5 (DuckDB + Parquet + NumPy + GARCH(1,1) volatility sizing)
  - Bloomberg BQuant Desktop / BQL declarative cross-asset analytics
  - Bloomberg MAC3 Multi-Asset Risk Modeling (PCA-shrinkage correlation, multi-horizon term
    structure, systematic vs idiosyncratic risk separation)
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import Any

import numpy as np

from ..domain.models import utc_now_iso
from ..lab.quant_math import analyze_cointegration_pair, fit_garch11_mle
from .market_hub import MarketDataHub
from .models import MarketSegment


def _ann_factor(timeframe: str) -> float:
    tf = timeframe.upper().strip()
    return {
        "M15": 252.0 * 24.0,
        "H1": 252.0 * 6.0,
        "H4": 252.0 * 1.5,
        "D1": 252.0,
        "W1": 52.0,
    }.get(tf, 252.0 * 6.0)


def _ema_series(values: Sequence[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1.0)
    out = [float(values[0])]
    for v in values[1:]:
        out.append(float(v) * k + out[-1] * (1.0 - k))
    return out


def _rsi_series(closes: Sequence[float], period: int = 14) -> list[float]:
    n = len(closes)
    if n == 0:
        return []
    out = [50.0] * n
    if n <= period:
        return out
    gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, n)]
    losses = [abs(min(0.0, closes[i] - closes[i - 1])) for i in range(1, n)]
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for i in range(period, n):
        if i > period:
            avg_g = (avg_g * (period - 1) + gains[i - 1]) / period
            avg_l = (avg_l * (period - 1) + losses[i - 1]) / period
        if avg_l <= 1e-12:
            out[i] = 100.0 if avg_g > 0 else 50.0
        else:
            rs = avg_g / avg_l
            out[i] = 100.0 - (100.0 / (1.0 + rs))
    return out


def estimate_garch11(
    returns: Sequence[float],
    *,
    timeframe: str = "H1",
    target_ann_vol_pct: float = 12.0,
) -> dict[str, Any]:
    """Fit variance-targeting GARCH(1,1): sigma_t^2 = omega + alpha*eps_{t-1}^2 + beta*sigma_{t-1}^2.

    Uses fast grid Gaussian Quasi-MLE over stationary (alpha, beta) pairs so it executes in <2ms
    with zero external solver fragility and full numerical stability.
    """
    arr = np.asarray(returns, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    ann = _ann_factor(timeframe)
    if arr.size < 12:
        sample_std = float(np.std(arr, ddof=1)) if arr.size >= 2 else 0.005
        ann_vol = sample_std * math.sqrt(ann) * 100.0
        return {
            "omega": 0.0,
            "alpha": 0.08,
            "beta": 0.88,
            "persistence": 0.96,
            "current_ann_vol_pct": round(ann_vol, 2),
            "forecast_1step_ann_vol_pct": round(ann_vol, 2),
            "long_run_ann_vol_pct": round(ann_vol, 2),
            "vol_regime": "NORMAL",
            "recommended_vol_scalar": round(max(0.25, min(1.75, target_ann_vol_pct / max(ann_vol, 1.0))), 2),
            "series_ann_vol_pct": [],
        }

    eps = arr - float(np.mean(arr))
    eps2 = eps * eps
    long_run_var = max(float(np.var(eps, ddof=1)), 1e-10)

    best_nll = float("inf")
    best_params = (0.08, 0.86)
    best_vars: np.ndarray | None = None

    for alpha in (0.04, 0.07, 0.10, 0.14, 0.18, 0.22):
        for beta in (0.65, 0.75, 0.82, 0.87, 0.91):
            if alpha + beta >= 0.985:
                continue
            omega = max(1e-12, long_run_var * (1.0 - alpha - beta))
            sigma2 = np.empty_like(eps2)
            sigma2[0] = long_run_var
            for i in range(1, eps2.size):
                sigma2[i] = omega + alpha * eps2[i - 1] + beta * sigma2[i - 1]
            nll = float(np.sum(np.log(sigma2) + eps2 / sigma2))
            if nll < best_nll:
                best_nll = nll
                best_params = (alpha, beta)
                best_vars = sigma2

    alpha, beta = best_params
    omega = max(1e-12, long_run_var * (1.0 - alpha - beta))
    assert best_vars is not None
    next_var = omega + alpha * float(eps2[-1]) + beta * float(best_vars[-1])
    ab = alpha + beta
    var_5 = long_run_var + (ab**4) * (next_var - long_run_var)
    var_20 = long_run_var + (ab**19) * (next_var - long_run_var)
    curr_vol = math.sqrt(max(float(best_vars[-1]), 1e-12) * ann) * 100.0
    next_vol = math.sqrt(max(next_var, 1e-12) * ann) * 100.0
    vol_5 = math.sqrt(max(var_5, 1e-12) * ann) * 100.0
    vol_20 = math.sqrt(max(var_20, 1e-12) * ann) * 100.0
    lr_vol = math.sqrt(long_run_var * ann) * 100.0
    ratio = next_vol / max(lr_vol, 1e-6)
    regime = "ELEVATED_VOL" if ratio >= 1.25 else ("COMPRESSED_VOL" if ratio <= 0.78 else "NORMAL")
    vol_scalar = max(0.25, min(1.75, target_ann_vol_pct / max(next_vol, 1.0)))

    return {
        "omega": float(f"{omega:.3e}"),
        "alpha": round(alpha, 3),
        "beta": round(beta, 3),
        "persistence": round(alpha + beta, 3),
        "current_ann_vol_pct": round(curr_vol, 2),
        "forecast_1step_ann_vol_pct": round(next_vol, 2),
        "forecast_5step_ann_vol_pct": round(vol_5, 2),
        "forecast_20step_ann_vol_pct": round(vol_20, 2),
        "long_run_ann_vol_pct": round(lr_vol, 2),
        "vol_ratio_to_long_run": round(ratio, 2),
        "vol_regime": regime,
        "recommended_vol_scalar": round(vol_scalar, 2),
        "mle_calibrated": False,
        "series_ann_vol_pct": [round(math.sqrt(max(float(v), 1e-12) * ann) * 100.0, 2) for v in best_vars[-30:]],
    }


_BQL_PRESETS: tuple[dict[str, str], ...] = (
    {
        "id": "garch_sizing",
        "name": "GARCH(1,1) Vol Sizing Table",
        "query": "GET(PRICE, CHG_PCT, GARCH_VOL, VOL_SCALAR, RSI14, TREND) FOR(FOREX) ORDER BY(GARCH_VOL DESC)",
    },
    {
        "id": "breakout_scan",
        "name": "Cross-Asset Breakout & Momentum",
        "query": "GET(PRICE, CHG_PCT, RSI14, DONCHIAN_POS, ZSCORE, TREND) FOR(ALL) WHERE(CHG_PCT > 0) ORDER BY(CHG_PCT DESC)",
    },
    {
        "id": "nse_yield_value",
        "name": "Kenya NSE High-Dividend Value",
        "query": "GET(PRICE, CHG_PCT, PE, DIV_YIELD, RSI14, GARCH_VOL) FOR(NSE_KENYA) WHERE(DIV_YIELD > 7) ORDER BY(DIV_YIELD DESC)",
    },
    {
        "id": "crypto_vol_momentum",
        "name": "Crypto Volatility & Z-Score",
        "query": "GET(PRICE, CHG_PCT, GARCH_VOL, RSI14, ZSCORE, TREND) FOR(CRYPTO) ORDER BY(GARCH_VOL DESC)",
    },
    {
        "id": "core_desk_macro",
        "name": "Core Trading Desk & Macro Factors",
        "query": "GET(PRICE, CHG_PCT, GARCH_VOL, EMA20, EMA50, RSI14, TREND) FOR(EURUSD,GBPUSD,USDJPY,USDCAD,XAUUSD,NAS100,DXY,US10Y)",
    },
)


class BQuantLabEngine:
    """BQuant Quantitative Research Lab backed by Parquet/DuckDB Market Warehouse."""

    def __init__(self, *, market_hub: MarketDataHub) -> None:
        self.market_hub = market_hub

    def list_bql_presets(self) -> list[dict[str, str]]:
        return [dict(p) for p in _BQL_PRESETS]

    # ------------------------------------------------------------------ GARCH(1,1) Multi-Asset Monitor
    def compute_garch_board(
        self,
        symbols: Sequence[str] | None = None,
        *,
        timeframe: str = "H1",
    ) -> dict[str, Any]:
        targets = [
            s.upper().strip()
            for s in (
                symbols
                or (
                    "EURUSD",
                    "GBPUSD",
                    "USDJPY",
                    "USDCAD",
                    "XAUUSD",
                    "NAS100",
                    "BTCUSDT",
                    "ETHUSDT",
                    "SCOM",
                    "EQTY",
                )
            )
        ]
        rows: list[dict[str, Any]] = []
        for sym in targets:
            q = self.market_hub.get_quote(sym)
            bars = self.market_hub.get_historical_bars(sym, count=100, timeframe=timeframe)
            if q is None or len(bars) < 15:
                continue
            closes = [float(b["close"]) for b in bars if float(b["close"]) > 0]
            rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
            g = estimate_garch11(rets, timeframe=timeframe)
            mle = fit_garch11_mle(closes, ann_factor=_ann_factor(timeframe))
            if mle.get("calibrated"):
                g["alpha"] = mle["alpha"]
                g["beta"] = mle["beta"]
                g["persistence"] = mle["persistence"]
                g["forecast_1step_ann_vol_pct"] = mle["forecast_1_ann_pct"]
                g["forecast_5step_ann_vol_pct"] = mle["forecast_5_ann_pct"]
                g["forecast_20step_ann_vol_pct"] = mle["forecast_20_ann_pct"]
                g["long_run_ann_vol_pct"] = mle["long_run_vol_ann_pct"]
                g["mle_calibrated"] = True
            rows.append(
                {
                    "symbol": sym,
                    "market": q.market.value,
                    "price": round(q.price, q.digits),
                    "change_pct": round(q.change_pct, 2),
                    **g,
                }
            )
        rows.sort(key=lambda r: float(r["forecast_1step_ann_vol_pct"]), reverse=True)
        return {
            "timeframe": timeframe.upper(),
            "equation": "sigma_t^2 = omega + alpha * eps_{t-1}^2 + beta * sigma_{t-1}^2",
            "assets": rows,
            "generated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ ADF Cointegration & Half-Life Scanner
    def compute_cointegration_scanner(
        self,
        pairs: Sequence[tuple[str, str]] | None = None,
        *,
        timeframe: str = "H1",
        count: int = 160,
    ) -> dict[str, Any]:
        """Scan FX/Gold/Crypto/Index pairs for OLS hedge ratio, ADF stationarity & OU half-life."""
        target_pairs = list(
            pairs
            or (
                ("EURUSD", "GBPUSD"),
                ("USDJPY", "AUDJPY"),
                ("EURUSD", "USDCHF"),
                ("XAUUSD", "EURUSD"),
                ("BTCUSDT", "ETHUSDT"),
                ("NAS100", "XAUUSD"),
            )
        )
        results: list[dict[str, Any]] = []
        for sym_a, sym_b in target_pairs:
            bars_a = self.market_hub.get_historical_bars(sym_a, count=count, timeframe=timeframe)
            bars_b = self.market_hub.get_historical_bars(sym_b, count=count, timeframe=timeframe)
            closes_a = [float(b["close"]) for b in bars_a if float(b.get("close", 0.0)) > 0]
            closes_b = [float(b["close"]) for b in bars_b if float(b.get("close", 0.0)) > 0]
            row = analyze_cointegration_pair(sym_a, closes_a, sym_b, closes_b)
            if row.get("available"):
                results.append(row)
        results.sort(key=lambda r: float(r.get("adf_stat", 0.0)))
        return {
            "timeframe": timeframe.upper(),
            "pairs": results,
            "cointegrated_count": sum(1 for r in results if r.get("cointegrated_5pct")),
            "generated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ MAC3 PCA-Shrinkage Risk Model
    def compute_mac3_factor_risk(
        self,
        symbols: Sequence[str] | None = None,
        *,
        timeframe: str = "H1",
        shrinkage: float = 0.25,
    ) -> dict[str, Any]:
        """MAC3-inspired PCA-shrinkage correlation matrix, factor betas, and risk term structure."""
        targets = [
            s.upper().strip()
            for s in (
                symbols
                or ("EURUSD", "GBPUSD", "USDJPY", "USDCAD", "XAUUSD", "NAS100", "BTCUSDT", "DXY", "SCOM", "EQTY")
            )
        ]
        factor_proxies = {
            "USD_FACTOR": "DXY",
            "EQUITY_RISK_ON": "NAS100",
            "GOLD_SAFE_HAVEN": "XAUUSD",
            "CRYPTO_BETA": "BTCUSDT",
            "KENYA_EM": "SCOM",
        }
        all_needed = list(dict.fromkeys([*targets, *factor_proxies.values()]))
        ret_map: dict[str, list[float]] = {}
        for sym in all_needed:
            bars = self.market_hub.get_historical_bars(sym, count=90, timeframe=timeframe)
            closes = [float(b["close"]) for b in bars if float(b["close"]) > 0]
            if len(closes) >= 15:
                ret_map[sym] = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]

        valid_syms = [s for s in targets if s in ret_map]
        if len(valid_syms) < 2:
            return {
                "symbols": valid_syms,
                "shrunk_correlation": {},
                "pca_explained_variance_pct": [],
                "factor_exposures": [],
                "term_structure": [],
                "unintended_bets": [],
                "generated_at": utc_now_iso(),
            }

        min_len = min(len(ret_map[s]) for s in valid_syms)
        mat = np.array([ret_map[s][-min_len:] for s in valid_syms], dtype=np.float64)
        sample_cov = np.cov(mat)
        stds = np.sqrt(np.maximum(np.diag(sample_cov), 1e-12))
        sample_corr = np.clip(sample_cov / np.outer(stds, stds), -1.0, 1.0)

        # PCA-shrinkage toward low-rank top-3 eigenstructure + identity stability
        eigvals, eigvecs = np.linalg.eigh(sample_corr)
        idx_desc = np.argsort(eigvals)[::-1]
        eigvals = np.maximum(eigvals[idx_desc], 0.0)
        eigvecs = eigvecs[:, idx_desc]
        total_eig = float(np.sum(eigvals)) or 1.0
        explained_pct = [round((float(ev) / total_eig) * 100.0, 2) for ev in eigvals[:5]]

        k_factors = min(3, len(valid_syms))
        top_corr = eigvecs[:, :k_factors] @ np.diag(eigvals[:k_factors]) @ eigvecs[:, :k_factors].T
        np.fill_diagonal(top_corr, 1.0)
        lam = max(0.05, min(0.75, float(shrinkage)))
        shrunk_corr = (1.0 - lam) * sample_corr + lam * (0.7 * top_corr + 0.3 * np.eye(len(valid_syms)))
        np.fill_diagonal(shrunk_corr, 1.0)
        shrunk_corr = np.clip(shrunk_corr, -1.0, 1.0)

        corr_dict: dict[str, dict[str, float]] = {}
        unintended_bets: list[dict[str, Any]] = []
        for i, s1 in enumerate(valid_syms):
            corr_dict[s1] = {}
            for j, s2 in enumerate(valid_syms):
                val = round(float(shrunk_corr[i, j]), 3)
                corr_dict[s1][s2] = val
                if j > i and abs(val) >= 0.60:
                    unintended_bets.append(
                        {
                            "pair": f"{s1} / {s2}",
                            "shrunk_corr": val,
                            "risk_note": (
                                "High positive co-movement — avoid double sizing"
                                if val > 0
                                else "Strong natural cross-hedge pair"
                            ),
                        }
                    )
        unintended_bets.sort(key=lambda x: abs(float(x["shrunk_corr"])), reverse=True)

        # Factor betas & FSA systematic vs idiosyncratic split
        factor_exposures: list[dict[str, Any]] = []
        for sym in valid_syms:
            y = np.asarray(ret_map[sym][-min_len:], dtype=np.float64)
            y_var = max(float(np.var(y, ddof=1)), 1e-12)
            betas: dict[str, float] = {}
            best_r2 = 0.0
            dom_factor = "IDIOSYNCRATIC"
            for fname, proxy in factor_proxies.items():
                if proxy not in ret_map or len(ret_map[proxy]) < min_len:
                    betas[fname] = 0.0
                    continue
                x = np.asarray(ret_map[proxy][-min_len:], dtype=np.float64)
                x_var = max(float(np.var(x, ddof=1)), 1e-12)
                cov_xy = float(np.cov(x, y)[0, 1])
                beta_val = cov_xy / x_var
                corr_xy = cov_xy / math.sqrt(x_var * y_var)
                r2 = min(1.0, max(0.0, corr_xy * corr_xy))
                betas[fname] = round(beta_val, 2)
                if proxy != sym and r2 > best_r2:
                    best_r2 = r2
                    dom_factor = fname
            # Finite-sample adjustment (FSA) conservative systematic fraction
            sys_share = round(min(0.95, best_r2) * 100.0, 1)
            idio_share = round(max(5.0, 100.0 - sys_share), 1)
            factor_exposures.append(
                {
                    "symbol": sym,
                    "dominant_factor": dom_factor,
                    "systematic_risk_pct": sys_share,
                    "idiosyncratic_risk_pct": idio_share,
                    "betas": betas,
                }
            )

        # Multi-Horizon Portfolio Term Structure of Risk (equal-weight benchmark)
        ann = _ann_factor(timeframe)
        w = np.ones(len(valid_syms), dtype=np.float64) / len(valid_syms)
        shrunk_cov = shrunk_corr * np.outer(stds, stds)
        bar_vol = float(math.sqrt(max(float(w @ shrunk_cov @ w), 1e-12)))
        daily_vol = bar_vol * math.sqrt(ann / 252.0)
        term_structure = [
            {
                "horizon": label,
                "days": days,
                "horizon_vol_pct": round(daily_vol * math.sqrt(days) * 100.0, 2),
                "var_95_pct": round(1.6449 * daily_vol * math.sqrt(days) * 100.0, 2),
                "cvar_95_pct": round(2.0627 * daily_vol * math.sqrt(days) * 100.0, 2),
            }
            for label, days in (("1D", 1), ("5D (1W)", 5), ("21D (1M)", 21), ("63D (1Q)", 63))
        ]

        return {
            "timeframe": timeframe.upper(),
            "shrinkage_lambda": lam,
            "symbols": valid_syms,
            "shrunk_correlation": corr_dict,
            "pca_explained_variance_pct": explained_pct,
            "factor_exposures": factor_exposures,
            "term_structure": term_structure,
            "unintended_bets": unintended_bets[:8],
            "generated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ Declarative BQL Engine
    def execute_bql(self, query: str) -> dict[str, Any]:
        """Parse and run a safe BQL-style cross-asset query:
        GET(PRICE, CHG_PCT, RSI14, GARCH_VOL, ...) FOR(FOREX|CRYPTO|NSE_KENYA|ALL|SYM1,SYM2)
        [WHERE(FIELD OP VALUE)] [ORDER BY(FIELD ASC|DESC)]
        """
        raw = " ".join(query.strip().split())
        if not raw:
            raw = _BQL_PRESETS[0]["query"]

        m_get = re.search(r"GET\s*\(([^)]+)\)", raw, re.I)
        m_for = re.search(r"FOR\s*\(([^)]+)\)", raw, re.I)
        m_where = re.search(r"WHERE\s*\(([^)]+)\)", raw, re.I)
        m_order = re.search(r"ORDER\s+BY\s*\(([^)]+)\)", raw, re.I)

        fields = (
            [f.strip().upper() for f in m_get.group(1).split(",") if f.strip()]
            if m_get
            else ["PRICE", "CHG_PCT", "RSI14", "GARCH_VOL", "TREND"]
        )
        universe_raw = m_for.group(1).strip().upper() if m_for else "ALL"

        # Resolve universe
        seg_names = {seg.value for seg in MarketSegment}
        if universe_raw == "ALL":
            quotes = self.market_hub.list_quotes()
        elif universe_raw in seg_names:
            quotes = self.market_hub.list_quotes(market=MarketSegment(universe_raw))
        else:
            syms = [s.strip().upper() for s in universe_raw.split(",") if s.strip()]
            quotes = [q for s in syms if (q := self.market_hub.get_quote(s)) is not None]

        # Build feature row per security
        rows: list[dict[str, Any]] = []
        for q in quotes:
            bars = self.market_hub.get_historical_bars(q.symbol, count=64, timeframe="H1")
            closes = [float(b["close"]) for b in bars if float(b["close"]) > 0]
            highs = [float(b["high"]) for b in bars] if bars else [q.price]
            lows = [float(b["low"]) for b in bars] if bars else [q.price]
            ema20 = _ema_series(closes, 20)[-1] if closes else q.price
            ema50 = _ema_series(closes, 50)[-1] if closes else q.price
            rsi14 = _rsi_series(closes, 14)[-1] if closes else 50.0
            rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))] if len(closes) >= 3 else []
            garch = estimate_garch11(rets, timeframe="H1")
            hi20 = max(highs[-20:]) if highs else q.price
            lo20 = min(lows[-20:]) if lows else q.price
            donch_pos = ((q.price - lo20) / max(hi20 - lo20, 1e-9)) * 100.0
            mean20 = (sum(closes[-20:]) / len(closes[-20:])) if closes else q.price
            std20 = (
                math.sqrt(sum((x - mean20) ** 2 for x in closes[-20:]) / max(1, len(closes[-20:]) - 1))
                if len(closes) >= 3
                else 0.0
            )
            zscore = (q.price - mean20) / std20 if std20 > 1e-12 else 0.0
            trend = "BULLISH" if q.price > ema20 > ema50 else ("BEARISH" if q.price < ema20 < ema50 else "NEUTRAL")

            full_rec: dict[str, Any] = {
                "SYMBOL": q.symbol,
                "NAME": q.name,
                "MARKET": q.market.value,
                "SECTOR": q.sector,
                "PRICE": round(q.price, q.digits),
                "CHG_PCT": round(q.change_pct, 2),
                "VOLUME": round(q.volume, 1),
                "PE": round(q.pe_ratio, 2) if q.pe_ratio is not None else None,
                "DIV_YIELD": round(q.dividend_yield_pct, 2) if q.dividend_yield_pct is not None else None,
                "EMA20": round(ema20, q.digits),
                "EMA50": round(ema50, q.digits),
                "RSI14": round(rsi14, 1),
                "GARCH_VOL": garch["forecast_1step_ann_vol_pct"],
                "VOL_SCALAR": garch["recommended_vol_scalar"],
                "DONCHIAN_POS": round(donch_pos, 1),
                "ZSCORE": round(zscore, 2),
                "TREND": trend,
            }
            rows.append(full_rec)

        # Optional WHERE clause (simple numeric/string comparisons separated by AND)
        if m_where:
            conds = [c.strip() for c in re.split(r"\bAND\b", m_where.group(1), flags=re.I) if c.strip()]
            filtered: list[dict[str, Any]] = []
            for r in rows:
                keep = True
                for cond in conds:
                    cm = re.match(r"([A-Z0-9_]+)\s*(>=|<=|!=|=|>|<)\s*([^\s]+)", cond, re.I)
                    if not cm:
                        continue
                    col, op, val_s = cm.group(1).upper(), cm.group(2), cm.group(3).strip("'\"")
                    cur = r.get(col)
                    if cur is None:
                        keep = False
                        break
                    try:
                        v_num = float(val_s)
                        c_num = float(cur)
                        ok = (
                            (op == ">" and c_num > v_num)
                            or (op == ">=" and c_num >= v_num)
                            or (op == "<" and c_num < v_num)
                            or (op == "<=" and c_num <= v_num)
                            or (op == "=" and abs(c_num - v_num) < 1e-9)
                            or (op == "!=" and abs(c_num - v_num) >= 1e-9)
                        )
                    except ValueError:
                        c_str = str(cur).upper()
                        v_str = val_s.upper()
                        ok = (op == "=" and c_str == v_str) or (op == "!=" and c_str != v_str)
                    if not ok:
                        keep = False
                        break
                if keep:
                    filtered.append(r)
            rows = filtered

        # Optional ORDER BY (safe on empty parens and keeps None values last even on DESC)
        if m_order:
            parts = m_order.group(1).strip().split()
            if parts:
                sort_col = parts[0].upper()
                desc = len(parts) > 1 and parts[1].upper() == "DESC"
                non_null: list[dict[str, Any]] = []
                null_rows: list[dict[str, Any]] = []
                for rec in rows:
                    v = rec.get(sort_col)
                    if v is None:
                        null_rows.append(rec)
                    else:
                        non_null.append(rec)

                def _num_key(rec: dict[str, Any]) -> float:
                    try:
                        return float(rec.get(sort_col, 0.0))
                    except (TypeError, ValueError):
                        return 0.0

                non_null.sort(key=_num_key, reverse=desc)
                rows = non_null + null_rows

        out_cols = ["SYMBOL", "MARKET", *[f for f in fields if f not in ("SYMBOL", "MARKET")]]
        projected = [{c: r.get(c) for c in out_cols} for r in rows[:50]]
        return {
            "query": raw,
            "columns": out_cols,
            "count": len(projected),
            "rows": projected,
            "executed_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ Interactive Strategy Backtester
    def run_backtest(
        self,
        *,
        symbol: str = "EURUSD",
        strategy: str = "DONCHIAN_BREAKOUT",
        timeframe: str = "H1",
        lookback: int = 20,
        stop_atr_mult: float = 1.8,
        tp_r_mult: float = 2.5,
        risk_pct: float = 1.0,
    ) -> dict[str, Any]:
        """Run a transparent bar-by-bar strategy backtest & parameter plateau sweep on warehouse OHLCV."""
        sym = symbol.upper().strip()
        strat = strategy.upper().strip()
        tf = timeframe.upper().strip()
        bars = self.market_hub.get_historical_bars(sym, count=180, timeframe=tf)
        if len(bars) < 35:
            raise ValueError(f"Insufficient bar history for {sym} ({len(bars)} bars)")

        def _sim(lb: int) -> dict[str, Any]:
            closes = [float(b["close"]) for b in bars]
            highs = [float(b["high"]) for b in bars]
            lows = [float(b["low"]) for b in bars]
            ema_fast = _ema_series(closes, max(5, lb // 2))
            ema_slow = _ema_series(closes, max(10, lb))
            rsi = _rsi_series(closes, 14)

            # True Range / ATR(14)
            trs: list[float] = [highs[0] - lows[0]]
            for i in range(1, len(bars)):
                trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
            atr = _ema_series(trs, 14)

            equity = 100_000.0
            peak = equity
            max_dd_pct = 0.0
            pos_dir = 0  # +1 long, -1 short
            entry_px = 0.0
            sl_px = 0.0
            tp_px = 0.0
            risk_usd = 0.0
            trade_rs: list[float] = []
            curve: list[dict[str, Any]] = []

            start_i = max(25, lb + 2)
            for i in range(start_i, len(bars)):
                h_i, l_i, c_i = highs[i], lows[i], closes[i]
                # Check exits first
                if pos_dir != 0:
                    hit_r: float | None = None
                    if pos_dir == 1:
                        if l_i <= sl_px:
                            hit_r = -1.0
                        elif h_i >= tp_px:
                            hit_r = tp_r_mult
                    else:
                        if h_i >= sl_px:
                            hit_r = -1.0
                        elif l_i <= tp_px:
                            hit_r = tp_r_mult
                    if hit_r is not None:
                        pnl = risk_usd * hit_r
                        equity += pnl
                        trade_rs.append(hit_r)
                        pos_dir = 0

                # Entry logic
                if pos_dir == 0:
                    sig = 0
                    if strat == "DONCHIAN_BREAKOUT":
                        prev_hi = max(highs[i - lb : i])
                        prev_lo = min(lows[i - lb : i])
                        if c_i > prev_hi:
                            sig = 1
                        elif c_i < prev_lo:
                            sig = -1
                    elif strat == "EMA_CROSS":
                        if ema_fast[i] > ema_slow[i] and ema_fast[i - 1] <= ema_slow[i - 1]:
                            sig = 1
                        elif ema_fast[i] < ema_slow[i] and ema_fast[i - 1] >= ema_slow[i - 1]:
                            sig = -1
                    else:  # RSI_MEAN_REVERSION
                        if rsi[i] < 32.0 and c_i > ema_slow[i] * 0.985:
                            sig = 1
                        elif rsi[i] > 68.0 and c_i < ema_slow[i] * 1.015:
                            sig = -1

                    if sig != 0 and atr[i] > 1e-12:
                        pos_dir = sig
                        entry_px = c_i
                        stop_dist = atr[i] * max(0.5, stop_atr_mult)
                        sl_px = entry_px - stop_dist if sig == 1 else entry_px + stop_dist
                        tp_px = entry_px + stop_dist * tp_r_mult if sig == 1 else entry_px - stop_dist * tp_r_mult
                        risk_usd = equity * (risk_pct / 100.0)

                peak = max(peak, equity)
                dd_pct = ((peak - equity) / peak) * 100.0 if peak > 0 else 0.0
                max_dd_pct = max(max_dd_pct, dd_pct)
                curve.append({"i": i - start_i + 1, "equity": round(equity, 2), "dd_pct": round(dd_pct, 2)})

            # Mark-to-market exit at final bar if still open
            if pos_dir != 0 and abs(entry_px - sl_px) > 1e-12:
                r_rem = ((closes[-1] - entry_px) * pos_dir) / abs(entry_px - sl_px)
                r_rem = max(-1.0, min(tp_r_mult, r_rem))
                equity += risk_usd * r_rem
                trade_rs.append(r_rem)
                if curve:
                    curve[-1]["equity"] = round(equity, 2)

            wins = [r for r in trade_rs if r > 0]
            losses = [abs(r) for r in trade_rs if r < 0]
            pf = (sum(wins) / sum(losses)) if losses else (sum(wins) if wins else 0.0)
            wr = (len(wins) / len(trade_rs)) * 100.0 if trade_rs else 0.0
            avg_r = (sum(trade_rs) / len(trade_rs)) if trade_rs else 0.0
            std_r = (
                math.sqrt(sum((r - avg_r) ** 2 for r in trade_rs) / max(1, len(trade_rs) - 1))
                if len(trade_rs) >= 2
                else 1.0
            )
            sharpe = (avg_r / max(std_r, 1e-6)) * math.sqrt(max(1, len(trade_rs)))
            return {
                "lookback": lb,
                "trades": len(trade_rs),
                "win_rate_pct": round(wr, 1),
                "profit_factor": round(pf, 2),
                "avg_r": round(avg_r, 2),
                "sharpe": round(sharpe, 2),
                "net_return_pct": round(((equity - 100_000.0) / 100_000.0) * 100.0, 2),
                "final_equity": round(equity, 2),
                "max_dd_pct": round(max_dd_pct, 2),
                "equity_curve": curve,
            }

        lb_base = max(8, min(50, int(lookback)))
        primary = _sim(lb_base)
        sweep_lbs = sorted({max(6, lb_base - 6), max(8, lb_base - 3), lb_base, min(55, lb_base + 3), min(60, lb_base + 6)})
        plateau = [
            {k: v for k, v in _sim(lb).items() if k != "equity_curve"}
            for lb in sweep_lbs
        ]
        return {
            "symbol": sym,
            "strategy": strat,
            "timeframe": tf,
            "params": {
                "lookback": lb_base,
                "stop_atr_mult": stop_atr_mult,
                "tp_r_mult": tp_r_mult,
                "risk_pct": risk_pct,
            },
            "metrics": {k: v for k, v in primary.items() if k != "equity_curve"},
            "equity_curve": primary["equity_curve"],
            "parameter_plateau": plateau,
            "executed_at": utc_now_iso(),
        }
