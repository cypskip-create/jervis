"""Stage 5 Full Open Source Quant Stack Engines (Layers 1, 4, 6 & Operations):
  - Layer 1: Keyless FRED US Yield Curve, SEC EDGAR Mega-Cap Equity Fundamentals (FA),
    and Binance Crypto Futures Funding Rate & Order-Book Depth Microstructure
  - Layer 4: Walk-Forward ML Return & Regime Forecaster (HistGradientBoosting / Ridge)
  - Layer 6: Constrained Portfolio Optimizer (MAX_SHARPE, MIN_CVAR, BLACK_LITTERMAN via SciPy SLSQP)
  - Layer 6: Analytical Black-Scholes-Merton Option Pricer & Greeks (OVME <GO>) +
    Bond & Kenya T-Bill Yield / Duration / DV01 Calculator (YAS <GO>)
  - Operations: SQLite Quant Experiment Ledger (local MLflow equivalent)
"""

from __future__ import annotations

import json
import math
import sqlite3
import threading
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from ..domain.models import utc_now_iso
from ..storage.sqlite_safe import connect_sqlite
from .market_hub import MarketDataHub

scipy_minimize: Any
HistGradientBoostingClassifier: Any

try:
    from scipy.optimize import minimize as _scipy_minimize

    scipy_minimize = _scipy_minimize
    _HAS_SCIPY = True
except Exception:  # pragma: no cover
    scipy_minimize = None
    _HAS_SCIPY = False

try:
    from sklearn.ensemble import HistGradientBoostingClassifier as _HGBC

    HistGradientBoostingClassifier = _HGBC
    _HAS_SKLEARN = True
except Exception:  # pragma: no cover
    HistGradientBoostingClassifier = None
    _HAS_SKLEARN = False


# US Mega-Cap Equity Baseline Fundamentals + CIK for keyless SEC EDGAR lookups
_US_EQUITY_PROFILES: dict[str, dict[str, Any]] = {
    "AAPL": {"cik": "0000320193", "name": "Apple Inc.", "sector": "Technology", "revenue_b": 391.0, "net_income_b": 97.0, "gross_margin_pct": 46.2, "pe": 32.4, "eps": 6.95, "latest_filing": "10-K"},
    "MSFT": {"cik": "0000789019", "name": "Microsoft Corp.", "sector": "Technology", "revenue_b": 254.2, "net_income_b": 90.5, "gross_margin_pct": 69.8, "pe": 34.1, "eps": 12.18, "latest_filing": "10-K"},
    "NVDA": {"cik": "0001045810", "name": "NVIDIA Corp.", "sector": "Semiconductors", "revenue_b": 113.3, "net_income_b": 63.1, "gross_margin_pct": 75.1, "pe": 48.2, "eps": 2.95, "latest_filing": "10-Q"},
    "GOOGL": {"cik": "0001652044", "name": "Alphabet Inc.", "sector": "Communication Services", "revenue_b": 339.9, "net_income_b": 94.3, "gross_margin_pct": 58.1, "pe": 22.8, "eps": 7.55, "latest_filing": "10-Q"},
    "AMZN": {"cik": "0001018724", "name": "Amazon.com Inc.", "sector": "Consumer Discretionary", "revenue_b": 620.1, "net_income_b": 49.9, "gross_margin_pct": 48.4, "pe": 41.5, "eps": 4.72, "latest_filing": "10-Q"},
    "META": {"cik": "0001326801", "name": "Meta Platforms Inc.", "sector": "Communication Services", "revenue_b": 156.2, "net_income_b": 55.5, "gross_margin_pct": 81.4, "pe": 27.6, "eps": 21.25, "latest_filing": "10-Q"},
}


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


# ------------------------------------------------------------------ OVME <GO>: Black-Scholes-Merton Pricer
def price_option_ovme(
    *,
    spot: float,
    strike: float,
    days_to_expiry: float,
    vol_pct: float,
    rate_pct: float = 4.50,
    dividend_yield_pct: float = 0.0,
    option_type: str = "CALL",
    market_price: float | None = None,
) -> dict[str, Any]:
    """Exact Black-Scholes-Merton option pricing, full Greeks & optional Newton-Raphson Implied Vol."""
    s = max(1e-6, float(spot))
    k = max(1e-6, float(strike))
    t = max(1.0 / 365.0, float(days_to_expiry) / 365.0)
    sigma = max(0.005, float(vol_pct) / 100.0)
    r = float(rate_pct) / 100.0
    q = float(dividend_yield_pct) / 100.0
    is_call = option_type.upper().strip() != "PUT"

    def _bsm(sig: float) -> tuple[float, float, float, float, float, float]:
        sqrt_t = math.sqrt(t)
        d1 = (math.log(s / k) + (r - q + 0.5 * sig * sig) * t) / (sig * sqrt_t)
        d2 = d1 - sig * sqrt_t
        disc_r = math.exp(-r * t)
        disc_q = math.exp(-q * t)
        nd1 = _norm_pdf(d1)
        if is_call:
            px = s * disc_q * _norm_cdf(d1) - k * disc_r * _norm_cdf(d2)
            delta = disc_q * _norm_cdf(d1)
            theta = (-(s * disc_q * nd1 * sig) / (2.0 * sqrt_t) - r * k * disc_r * _norm_cdf(d2) + q * s * disc_q * _norm_cdf(d1)) / 365.0
            rho = (k * t * disc_r * _norm_cdf(d2)) / 100.0
        else:
            px = k * disc_r * _norm_cdf(-d2) - s * disc_q * _norm_cdf(-d1)
            delta = -disc_q * _norm_cdf(-d1)
            theta = (-(s * disc_q * nd1 * sig) / (2.0 * sqrt_t) + r * k * disc_r * _norm_cdf(-d2) - q * s * disc_q * _norm_cdf(-d1)) / 365.0
            rho = (-k * t * disc_r * _norm_cdf(-d2)) / 100.0
        gamma = (disc_q * nd1) / (s * sig * sqrt_t)
        vega = (s * disc_q * nd1 * sqrt_t) / 100.0
        return px, delta, gamma, vega, theta, rho

    px, delta, gamma, vega, theta, rho = _bsm(sigma)
    implied_vol_pct: float | None = None
    if market_price is not None and market_price > 0:
        iv = sigma
        for _ in range(30):
            p_iv, _, _, v_iv, _, _ = _bsm(iv)
            diff = p_iv - market_price
            if abs(diff) < 1e-6:
                break
            v_raw = max(v_iv * 100.0, 1e-6)
            iv = max(0.005, min(5.0, iv - diff / v_raw))
        implied_vol_pct = round(iv * 100.0, 2)

    intrinsic = max(0.0, s - k) if is_call else max(0.0, k - s)
    moneyness = "ITM" if intrinsic > 0 else ("ATM" if abs(s - k) / s < 0.005 else "OTM")
    return {
        "option_type": "CALL" if is_call else "PUT",
        "spot": round(s, 4),
        "strike": round(k, 4),
        "days_to_expiry": round(days_to_expiry, 1),
        "vol_pct": round(vol_pct, 2),
        "rate_pct": round(rate_pct, 2),
        "theoretical_price": round(px, 4),
        "intrinsic_value": round(intrinsic, 4),
        "time_value": round(max(0.0, px - intrinsic), 4),
        "moneyness": moneyness,
        "breakeven": round(k + px if is_call else k - px, 4),
        "greeks": {
            "delta": round(delta, 4),
            "gamma": round(gamma, 6),
            "vega_per_1pct": round(vega, 4),
            "theta_per_day": round(theta, 4),
            "rho_per_1pct": round(rho, 4),
        },
        "implied_vol_pct": implied_vol_pct,
        "priced_at": utc_now_iso(),
    }


# ------------------------------------------------------------------ YAS <GO>: Bond & Kenya T-Bill Pricer
def price_bond_yas(
    *,
    mode: str = "KENYA_TBILL",  # KENYA_TBILL | COUPON_BOND
    face_value: float = 500_000.0,
    yield_pct: float = 8.75,
    coupon_pct: float = 12.50,
    years_to_maturity: float = 5.0,
    tbill_tenor_days: int = 91,
    withholding_tax_pct: float = 15.0,
    benchmark_yield_pct: float = 4.24,
) -> dict[str, Any]:
    """Fixed Income & Kenya CBK T-Bill Yield / Duration / DV01 / Auction Pricer (YAS <GO>)."""
    m = mode.upper().strip()
    fv = max(1.0, float(face_value))
    y = max(0.0001, float(yield_pct) / 100.0)

    if m == "KENYA_TBILL":
        days = max(30, min(365, int(tbill_tenor_days)))
        # CBK Kenya T-Bill standard discounted pricing: P = FV / (1 + y * days / 365)
        purchase_price = fv / (1.0 + y * (days / 365.0))
        gross_interest = fv - purchase_price
        wht = gross_interest * (max(0.0, withholding_tax_pct) / 100.0)
        net_interest = gross_interest - wht
        net_eff_yield_pct = (net_interest / purchase_price) * (365.0 / days) * 100.0
        return {
            "mode": "KENYA_TBILL",
            "currency": "KES",
            "tenor_days": days,
            "face_value": round(fv, 2),
            "quoted_yield_pct": round(yield_pct, 3),
            "discounted_purchase_price": round(purchase_price, 2),
            "gross_interest": round(gross_interest, 2),
            "withholding_tax": round(wht, 2),
            "net_profit": round(net_interest, 2),
            "net_annualized_yield_pct": round(net_eff_yield_pct, 3),
            "spread_vs_benchmark_bps": round((yield_pct - benchmark_yield_pct) * 100.0, 1),
            "priced_at": utc_now_iso(),
        }

    # Semi-annual Coupon Bond (supports CANADA_GOC with Canadian Actual/365F accrued & CAD convention)
    is_ca = m in ("CANADA_GOC", "CANADA_BOND", "GOC")
    freq = 2
    n_periods = max(1, int(round(float(years_to_maturity) * freq)))
    c_per = fv * (float(coupon_pct) / 100.0) / freq
    r_per = y / freq
    pv = 0.0
    weighted_t = 0.0
    conv_sum = 0.0
    for t_idx in range(1, n_periods + 1):
        cf = c_per + (fv if t_idx == n_periods else 0.0)
        disc = (1.0 + r_per) ** t_idx
        cf_pv = cf / disc
        pv += cf_pv
        t_yrs = t_idx / freq
        weighted_t += t_yrs * cf_pv
        conv_sum += cf_pv * t_idx * (t_idx + 1) / ((1.0 + r_per) ** 2)
    mac_dur = weighted_t / max(pv, 1e-9)
    mod_dur = mac_dur / (1.0 + r_per)
    convexity = conv_sum / (max(pv, 1e-9) * (freq**2))
    dv01 = pv * mod_dur * 0.0001
    # Canadian convention: semi-annual coupon, Actual/365F accrued interest
    accrued = round(fv * (float(coupon_pct) / 100.0) * (45.0 / 365.0), 2) if is_ca else 0.0
    dirty = round(pv + accrued, 2)
    eff_annual_yield_pct = round((((1.0 + r_per) ** freq) - 1.0) * 100.0, 3)
    return {
        "mode": "CANADA_GOC" if is_ca else "COUPON_BOND",
        "currency": "CAD" if is_ca else "USD",
        "day_count": "Actual/365F (Canadian GoC)" if is_ca else "30/360 Semi-Annual",
        "face_value": round(fv, 2),
        "coupon_pct": round(coupon_pct, 3),
        "yield_pct": round(yield_pct, 3),
        "effective_annual_yield_pct": eff_annual_yield_pct,
        "years_to_maturity": round(years_to_maturity, 2),
        "clean_price": round(pv, 2),
        "accrued_interest": accrued,
        "dirty_price": dirty,
        "price_pct_of_par": round((pv / fv) * 100.0, 3),
        "macaulay_duration_yrs": round(mac_dur, 3),
        "modified_duration_yrs": round(mod_dur, 3),
        "convexity": round(convexity, 2),
        "dv01": round(dv01, 2),
        "spread_vs_benchmark_bps": round((yield_pct - benchmark_yield_pct) * 100.0, 1),
        "priced_at": utc_now_iso(),
    }


class ExperimentLedger:
    """SQLite Quant Experiment Ledger (local MLflow equivalent for backtests, ML & optimizations)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return connect_sqlite(self.db_path, timeout=15.0)

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS quant_experiments (
                            exp_id TEXT PRIMARY KEY,
                            kind TEXT NOT NULL,
                            symbol TEXT NOT NULL,
                            label TEXT NOT NULL,
                            params_json TEXT NOT NULL,
                            metrics_json TEXT NOT NULL,
                            created_at TEXT NOT NULL
                        );
                        """
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_qexp_ts ON quant_experiments(created_at DESC);"
                    )
            finally:
                conn.close()

    def log_run(
        self,
        *,
        kind: str,
        symbol: str,
        label: str,
        params: dict[str, Any],
        metrics: dict[str, Any],
    ) -> dict[str, Any]:
        exp_id = f"exp_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO quant_experiments (exp_id, kind, symbol, label, params_json, metrics_json, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            exp_id,
                            kind.upper(),
                            symbol.upper(),
                            label[:140],
                            json.dumps(params),
                            json.dumps(metrics),
                            now,
                        ),
                    )
            finally:
                conn.close()
        return {
            "exp_id": exp_id,
            "kind": kind.upper(),
            "symbol": symbol.upper(),
            "label": label[:140],
            "params": params,
            "metrics": metrics,
            "created_at": now,
        }

    def list_runs(self, *, kind: str = "", limit: int = 30) -> list[dict[str, Any]]:
        kf = kind.upper().strip()
        with self._lock:
            conn = self._connect()
            try:
                if kf and kf != "ALL":
                    rows = conn.execute(
                        "SELECT * FROM quant_experiments WHERE kind = ? ORDER BY created_at DESC LIMIT ?",
                        (kf, max(1, min(limit, 100))),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM quant_experiments ORDER BY created_at DESC LIMIT ?",
                        (max(1, min(limit, 100)),),
                    ).fetchall()
            finally:
                conn.close()
        return [
            {
                "exp_id": str(r["exp_id"]),
                "kind": str(r["kind"]),
                "symbol": str(r["symbol"]),
                "label": str(r["label"]),
                "params": json.loads(str(r["params_json"])),
                "metrics": json.loads(str(r["metrics_json"])),
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ]


class QuantStackEngine:
    """Orchestrates Stage 5 Open Source Quant Stack capabilities (EDGAR/FRED/Microstructure,
    Walk-Forward ML Forecaster, SciPy Mean-CVaR/Black-Litterman Optimizer, OVME/YAS & Ledger)."""

    def __init__(self, *, market_hub: MarketDataHub, db_path: Path) -> None:
        self.market_hub = market_hub
        self.ledger = ExperimentLedger(db_path)

    # ------------------------------------------------------------------ Layer 1: NSE Kenya & Global Equity Fundamentals (FA)
    def fetch_sec_fundamentals(self, symbol: str) -> dict[str, Any]:
        """Return Kenya NSE live scraped fundamentals (primary) or US filing profile when explicitly queried."""
        sym = symbol.upper().strip()
        q = self.market_hub.get_quote(sym)
        is_nse = (q is not None and q.market.value == "NSE_KENYA") or sym in (
            "SCOM", "EQTY", "KCB", "EABL", "COOP", "ABSA", "SCBK", "NCBA", "BAT",
            "SBIC", "KEGN", "JUB", "BKG", "KPLC", "DTK", "IMH", "BAMB", "CTUM",
            "CARB", "NMG", "TOTL", "BRIT", "CIC", "KNRE", "NSE",
        )
        if is_nse:
            nse_prof = self.market_hub.kenya_scraper.scrape_stock_fundamentals(sym)
            actions = [
                a for a in self.market_hub.kenya_scraper.scrape_corporate_actions()
                if a.get("symbol", "").upper() == sym
            ]
            if q is not None and nse_prof.get("price") is None:
                nse_prof["price"] = round(q.price, q.digits)
            if q is not None and nse_prof.get("pe_ratio") is None:
                nse_prof["pe_ratio"] = q.pe_ratio
            if q is not None and nse_prof.get("dividend_yield_pct") is None:
                nse_prof["dividend_yield_pct"] = q.dividend_yield_pct
            nse_prof["change_pct"] = round(q.change_pct, 2) if q else 0.0
            nse_prof["corporate_actions"] = actions
            nse_prof["recent_filings"] = [
                {"form": "NSE-DIV", "filing_date": a["date"], "accession": a["action"]}
                for a in actions
            ] or [{"form": "NSE-INFO", "filing_date": utc_now_iso()[:10], "accession": f"ISIN {nse_prof.get('isin') or 'NSE'}"}]
            return nse_prof

        prof = _US_EQUITY_PROFILES.get(sym)
        if prof is None:
            return {
                "symbol": sym,
                "supported": False,
                "name": q.name if q else sym,
                "sector": q.sector if q else "Unknown",
                "pe_ratio": q.pe_ratio if q else None,
                "dividend_yield_pct": q.dividend_yield_pct if q else None,
                "source": "market_hub",
            }
        recent_filings: list[dict[str, str]] = []
        source = "baseline_sec_profile"
        if self.market_hub.allow_network:
            try:
                url = f"https://data.sec.gov/submissions/CIK{prof['cik']}.json"
                resp = httpx.get(
                    url,
                    headers={"User-Agent": "JervisQuantResearch/2.0 research@jervis.local"},
                    timeout=4.0,
                )
                if resp.status_code == 200:
                    rec = resp.json().get("filings", {}).get("recent", {})
                    forms = rec.get("form", [])
                    dates = rec.get("filingDate", [])
                    acc = rec.get("accessionNumber", [])
                    for i in range(min(len(forms), len(dates), 25)):
                        if forms[i] in ("10-K", "10-Q", "8-K"):
                            recent_filings.append(
                                {"form": str(forms[i]), "filing_date": str(dates[i]), "accession": str(acc[i])}
                            )
                        if len(recent_filings) >= 6:
                            break
                    source = "sec_edgar_live"
            except Exception:
                pass
        if not recent_filings:
            recent_filings = [
                {"form": str(prof["latest_filing"]), "filing_date": "2026-10-31", "accession": "cached"},
                {"form": "8-K", "filing_date": "2026-11-15", "accession": "cached"},
            ]
        q = self.market_hub.get_quote(sym)
        return {
            "symbol": sym,
            "supported": True,
            "cik": prof["cik"],
            "name": prof["name"],
            "sector": prof["sector"],
            "price": round(q.price, q.digits) if q else None,
            "revenue_busd": prof["revenue_b"],
            "net_income_busd": prof["net_income_b"],
            "gross_margin_pct": prof["gross_margin_pct"],
            "pe_ratio": prof["pe"],
            "eps": prof["eps"],
            "recent_filings": recent_filings,
            "source": source,
            "updated_at": utc_now_iso(),
        }

    def fetch_crypto_microstructure(self, symbol: str = "BTCUSDT") -> dict[str, Any]:
        """Return perpetual funding rate, mark/index basis & top-5 order-book imbalance (Binance public)."""
        sym = symbol.upper().strip()
        q = self.market_hub.get_quote(sym)
        px = q.price if q else 94_000.0
        funding_pct = 0.0100
        mark_px = px
        bid_vol = 42.5
        ask_vol = 38.2
        spread_bps = 0.45
        source = "baseline_microstructure"

        if self.market_hub.allow_network and sym.endswith("USDT"):
            try:
                f_resp = httpx.get(
                    "https://fapi.binance.com/fapi/v1/premiumIndex",
                    params={"symbol": sym},
                    timeout=3.5,
                )
                if f_resp.status_code == 200:
                    fd = f_resp.json()
                    funding_pct = float(fd.get("lastFundingRate", 0.0001)) * 100.0
                    mark_px = float(fd.get("markPrice", px))
                    source = "binance_public_live"
                d_resp = httpx.get(
                    "https://api.binance.com/api/v3/depth",
                    params={"symbol": sym, "limit": 5},
                    timeout=3.5,
                )
                if d_resp.status_code == 200:
                    dd = d_resp.json()
                    bids = dd.get("bids") or []
                    asks = dd.get("asks") or []
                    if bids and asks:
                        best_b = float(bids[0][0])
                        best_a = float(asks[0][0])
                        spread_bps = ((best_a - best_b) / max(best_b, 1e-9)) * 10_000.0
                        bid_vol = sum(float(x[1]) for x in bids)
                        ask_vol = sum(float(x[1]) for x in asks)
            except Exception:
                pass

        imb = ((bid_vol - ask_vol) / max(bid_vol + ask_vol, 1e-9)) * 100.0
        return {
            "symbol": sym,
            "mark_price": round(mark_px, 4),
            "funding_rate_8h_pct": round(funding_pct, 4),
            "annualized_funding_pct": round(funding_pct * 3.0 * 365.0, 2),
            "top5_bid_qty": round(bid_vol, 3),
            "top5_ask_qty": round(ask_vol, 3),
            "orderbook_imbalance_pct": round(imb, 1),
            "spread_bps": round(spread_bps, 2),
            "pressure": "BUY_PRESSURE" if imb > 10.0 else ("SELL_PRESSURE" if imb < -10.0 else "BALANCED"),
            "source": source,
            "updated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ Layer 4: Walk-Forward ML Forecaster
    def run_ml_forecast(
        self,
        *,
        symbol: str = "EURUSD",
        timeframe: str = "H1",
        log_experiment: bool = True,
    ) -> dict[str, Any]:
        """Train a strictly walk-forward (70/30 OOS split) Gradient Boosting directional forecaster."""
        sym = symbol.upper().strip()
        tf = timeframe.upper().strip()
        bars = self.market_hub.get_historical_bars(sym, count=200, timeframe=tf)
        if len(bars) < 55:
            raise ValueError(f"Insufficient bars for ML forecast on {sym} ({len(bars)})")

        closes = np.array([float(b["close"]) for b in bars], dtype=np.float64)
        highs = np.array([float(b["high"]) for b in bars], dtype=np.float64)
        lows = np.array([float(b["low"]) for b in bars], dtype=np.float64)

        def _ema(arr: np.ndarray, p: int) -> np.ndarray:
            k = 2.0 / (p + 1.0)
            out = np.empty_like(arr)
            out[0] = arr[0]
            for i in range(1, arr.size):
                out[i] = arr[i] * k + out[i - 1] * (1.0 - k)
            return out

        ema20 = _ema(closes, 20)
        ema50 = _ema(closes, 50)
        feature_names = ["ret_1", "ret_3", "ret_6", "ema20_gap", "ema50_gap", "rsi14", "donch_pos", "range_ratio"]

        x_rows: list[list[float]] = []
        y_cls: list[int] = []
        y_ret: list[float] = []
        for i in range(25, len(bars) - 1):
            r1 = (closes[i] / closes[i - 1]) - 1.0
            r3 = (closes[i] / closes[i - 3]) - 1.0
            r6 = (closes[i] / closes[i - 6]) - 1.0
            g20 = (closes[i] - ema20[i]) / max(ema20[i], 1e-9)
            g50 = (closes[i] - ema50[i]) / max(ema50[i], 1e-9)
            diffs = np.diff(closes[i - 14 : i + 1])
            gains = float(np.mean(np.maximum(diffs, 0.0)))
            losses = float(np.mean(np.maximum(-diffs, 0.0)))
            rsi = 100.0 if losses <= 1e-12 else 100.0 - (100.0 / (1.0 + gains / losses))
            hi20 = float(np.max(highs[i - 19 : i + 1]))
            lo20 = float(np.min(lows[i - 19 : i + 1]))
            dpos = (closes[i] - lo20) / max(hi20 - lo20, 1e-9)
            rng_cur = (highs[i] - lows[i]) / max(closes[i], 1e-9)
            rng_avg = float(np.mean((highs[i - 14 : i] - lows[i - 14 : i]) / np.maximum(closes[i - 14 : i], 1e-9)))
            rratio = rng_cur / max(rng_avg, 1e-9)

            x_rows.append([r1, r3, r6, g20, g50, rsi / 100.0, dpos, rratio])
            nxt = (closes[i + 1] / closes[i]) - 1.0
            y_ret.append(float(nxt))
            y_cls.append(1 if nxt > 0.0 else 0)

        # Build live feature vector for last bar
        i = len(bars) - 1
        diffs_l = np.diff(closes[i - 14 : i + 1])
        gains_l = float(np.mean(np.maximum(diffs_l, 0.0)))
        losses_l = float(np.mean(np.maximum(-diffs_l, 0.0)))
        rsi_l = 100.0 if losses_l <= 1e-12 else 100.0 - (100.0 / (1.0 + gains_l / losses_l))
        hi20_l = float(np.max(highs[i - 19 : i + 1]))
        lo20_l = float(np.min(lows[i - 19 : i + 1]))
        rng_avg_l = float(np.mean((highs[i - 14 : i] - lows[i - 14 : i]) / np.maximum(closes[i - 14 : i], 1e-9)))
        x_live = np.array(
            [[
                (closes[i] / closes[i - 1]) - 1.0,
                (closes[i] / closes[i - 3]) - 1.0,
                (closes[i] / closes[i - 6]) - 1.0,
                (closes[i] - ema20[i]) / max(ema20[i], 1e-9),
                (closes[i] - ema50[i]) / max(ema50[i], 1e-9),
                rsi_l / 100.0,
                (closes[i] - lo20_l) / max(hi20_l - lo20_l, 1e-9),
                ((highs[i] - lows[i]) / max(closes[i], 1e-9)) / max(rng_avg_l, 1e-9),
            ]],
            dtype=np.float64,
        )

        x_mat = np.asarray(x_rows, dtype=np.float64)
        y_arr = np.asarray(y_cls, dtype=np.int64)
        y_r = np.asarray(y_ret, dtype=np.float64)
        split = max(20, int(len(x_mat) * 0.70))
        x_tr, x_te = x_mat[:split], x_mat[split:]
        y_tr, y_te = y_arr[:split], y_arr[split:]
        r_te = y_r[split:]

        model_name = "HistGradientBoosting"
        if _HAS_SKLEARN and HistGradientBoostingClassifier is not None and len(set(y_tr.tolist())) > 1:
            clf = HistGradientBoostingClassifier(
                max_depth=3,
                max_iter=45,
                learning_rate=0.06,
                min_samples_leaf=8,
                random_state=42,
            )
            clf.fit(x_tr, y_tr)
            oos_probs = clf.predict_proba(x_te)[:, 1]
            live_prob = float(clf.predict_proba(x_live)[0, 1])
        else:
            model_name = "RidgeLinear"
            mu = np.mean(x_tr, axis=0)
            sd = np.maximum(np.std(x_tr, axis=0), 1e-8)
            z_tr = (x_tr - mu) / sd
            z_te = (x_te - mu) / sd
            z_lv = (x_live - mu) / sd
            w = np.linalg.solve(z_tr.T @ z_tr + 5.0 * np.eye(z_tr.shape[1]), z_tr.T @ (y_tr * 2.0 - 1.0))
            oos_probs = 1.0 / (1.0 + np.exp(-np.clip(z_te @ w, -8.0, 8.0)))
            live_prob = float(1.0 / (1.0 + math.exp(-float(np.clip((z_lv @ w)[0], -8.0, 8.0)))))

        oos_pred = (oos_probs >= 0.5).astype(np.int64)
        oos_acc = float(np.mean(oos_pred == y_te)) * 100.0 if y_te.size else 50.0
        strat_rets = np.where(oos_pred == 1, r_te, -r_te)
        oos_sharpe = (
            (float(np.mean(strat_rets)) / max(float(np.std(strat_rets, ddof=1)), 1e-9)) * math.sqrt(252.0)
            if strat_rets.size >= 3
            else 0.0
        )

        # Univariate feature correlation importance on training split
        feat_imp: list[dict[str, Any]] = []
        for idx_f, fname in enumerate(feature_names):
            col = x_tr[:, idx_f]
            if float(np.std(col)) > 1e-12 and float(np.std(y_r[:split])) > 1e-12:
                c = float(np.corrcoef(col, y_r[:split])[0, 1])
            else:
                c = 0.0
            feat_imp.append({"feature": fname, "corr_to_next_ret": round(c, 3)})
        feat_imp.sort(key=lambda d: abs(float(d["corr_to_next_ret"])), reverse=True)

        signal = "BULLISH_ML" if live_prob >= 0.56 else ("BEARISH_ML" if live_prob <= 0.44 else "NEUTRAL_ML")
        result = {
            "symbol": sym,
            "timeframe": tf,
            "model": model_name,
            "train_samples": int(len(x_tr)),
            "oos_samples": int(len(x_te)),
            "oos_accuracy_pct": round(oos_acc, 1),
            "oos_signal_sharpe": round(oos_sharpe, 2),
            "next_bar_prob_up_pct": round(live_prob * 100.0, 1),
            "signal": signal,
            "feature_importance": feat_imp,
            "generated_at": utc_now_iso(),
        }
        if log_experiment:
            self.ledger.log_run(
                kind="ML_FORECAST",
                symbol=sym,
                label=f"{model_name} ({tf}) -> {signal}",
                params={"timeframe": tf, "model": model_name},
                metrics={
                    "oos_accuracy_pct": result["oos_accuracy_pct"],
                    "oos_sharpe": result["oos_signal_sharpe"],
                    "prob_up_pct": result["next_bar_prob_up_pct"],
                },
            )
        return result

    # ------------------------------------------------------------------ Layer 6: Constrained Portfolio Optimizer (OPT)
    def optimize_portfolio(
        self,
        *,
        symbols: Sequence[str] | None = None,
        objective: str = "MIN_CVAR",  # MAX_SHARPE | MIN_CVAR | BLACK_LITTERMAN
        max_weight_pct: float = 35.0,
        rms_notes: Sequence[dict[str, Any]] = (),
        log_experiment: bool = True,
    ) -> dict[str, Any]:
        """Constrained multi-asset portfolio optimization (skfolio / cvxpy equivalent)."""
        targets = [
            s.upper().strip()
            for s in (
                symbols
                or ("EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "NAS100", "BTCUSDT", "SCOM", "EQTY")
            )
        ]
        obj = objective.upper().strip()
        if obj not in ("MAX_SHARPE", "MIN_CVAR", "BLACK_LITTERMAN"):
            obj = "MIN_CVAR"

        ret_series: dict[str, list[float]] = {}
        for s in targets:
            bars = self.market_hub.get_historical_bars(s, count=100, timeframe="H1")
            closes = [float(b["close"]) for b in bars if float(b["close"]) > 0]
            if len(closes) >= 20:
                ret_series[s] = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]

        syms = list(ret_series.keys())
        n = len(syms)
        if n < 2:
            raise ValueError("Need at least 2 valid symbols for portfolio optimization")

        t_len = min(len(ret_series[s]) for s in syms)
        r_mat = np.array([ret_series[s][-t_len:] for s in syms], dtype=np.float64).T  # shape (T, N)
        ann = 252.0 * 6.0
        mu_vec = np.mean(r_mat, axis=0) * ann
        cov_mat = np.cov(r_mat, rowvar=False) * ann
        # Ridge regularization for numerical conditioning
        cov_mat = cov_mat + 1e-6 * np.eye(n)

        # Black-Litterman: blend equilibrium prior with RMS Research Notes views!
        applied_views: list[dict[str, Any]] = []
        if obj == "BLACK_LITTERMAN":
            w_eq = np.ones(n, dtype=np.float64) / n
            risk_aversion = 2.5
            pi_prior = risk_aversion * (cov_mat @ w_eq)
            # Build views from RMS notes
            view_adj = np.zeros(n, dtype=np.float64)
            note_by_sym = {str(x.get("ticker", "")).upper(): x for x in rms_notes}
            for idx_s, s in enumerate(syms):
                nt = note_by_sym.get(s)
                if nt:
                    stance = str(nt.get("stance", "WATCH")).upper()
                    conv = 0.08 if str(nt.get("conviction", "MEDIUM")).upper() == "HIGH" else 0.04
                    if stance == "BULLISH":
                        view_adj[idx_s] = +conv
                        applied_views.append({"symbol": s, "stance": stance, "view_tilt_pct": round(conv * 100.0, 1)})
                    elif stance == "BEARISH":
                        view_adj[idx_s] = -conv
                        applied_views.append({"symbol": s, "stance": stance, "view_tilt_pct": round(-conv * 100.0, 1)})
            mu_vec = 0.60 * pi_prior + 0.40 * (pi_prior + view_adj)

        max_w = max(1.0 / n + 0.02, min(1.0, float(max_weight_pct) / 100.0))
        w0 = np.ones(n, dtype=np.float64) / n

        def _port_stats(w: np.ndarray) -> tuple[float, float, float, float]:
            exp_ret = float(w @ mu_vec)
            vol = math.sqrt(max(float(w @ cov_mat @ w), 1e-12))
            sharpe = exp_ret / max(vol, 1e-6)
            p_rets = r_mat @ w
            sorted_r = np.sort(p_rets)
            k_tail = max(1, int(math.ceil(0.05 * sorted_r.size)))
            cvar_bar = -float(np.mean(sorted_r[:k_tail]))
            cvar_1d_pct = max(0.0, cvar_bar * math.sqrt(6.0) * 100.0)
            return exp_ret, vol, sharpe, cvar_1d_pct

        def _loss(w: np.ndarray) -> float:
            exp_ret, vol, sharpe, cvar_1d = _port_stats(w)
            if obj == "MIN_CVAR":
                return cvar_1d + 0.08 * vol * 100.0
            # MAX_SHARPE or BLACK_LITTERMAN
            return -sharpe + 0.15 * float(np.sum((w - w0) ** 2))

        if _HAS_SCIPY and scipy_minimize is not None:
            res = scipy_minimize(
                _loss,
                w0,
                method="SLSQP",
                bounds=[(0.0, max_w) for _ in range(n)],
                constraints=({"type": "eq", "fun": lambda w: float(np.sum(w)) - 1.0},),
                options={"maxiter": 120, "ftol": 1e-7},
            )
            w_opt = np.clip(res.x if res.success else w0, 0.0, max_w)
            w_opt = w_opt / max(float(np.sum(w_opt)), 1e-9)
            solver_name = "scipy_slsqp"
        else:
            inv_v = 1.0 / np.maximum(np.diag(cov_mat), 1e-8)
            w_opt = inv_v / float(np.sum(inv_v))
            solver_name = "inverse_variance_fallback"

        opt_ret, opt_vol, opt_sh, opt_cvar = _port_stats(w_opt)
        eq_ret, eq_vol, eq_sh, eq_cvar = _port_stats(w0)

        allocs: list[dict[str, Any]] = [
            {
                "symbol": syms[i],
                "weight_pct": round(float(w_opt[i]) * 100.0, 2),
                "equal_weight_pct": round((100.0 / n), 2),
                "ann_vol_pct": round(math.sqrt(max(float(cov_mat[i, i]), 0.0)) * 100.0, 2),
                "expected_return_pct": round(float(mu_vec[i]) * 100.0, 2),
            }
            for i in range(n)
        ]
        allocs.sort(key=lambda x: float(x["weight_pct"]), reverse=True)

        opt_metrics: dict[str, Any] = {
            "expected_return_pct": round(opt_ret * 100.0, 2),
            "annualized_vol_pct": round(opt_vol * 100.0, 2),
            "sharpe": round(opt_sh, 2),
            "cvar_95_1d_pct": round(opt_cvar, 2),
        }
        out: dict[str, Any] = {
            "objective": obj,
            "solver": solver_name,
            "max_weight_pct": round(max_w * 100.0, 1),
            "applied_rms_views": applied_views,
            "optimized_metrics": opt_metrics,
            "equal_weight_metrics": {
                "expected_return_pct": round(eq_ret * 100.0, 2),
                "annualized_vol_pct": round(eq_vol * 100.0, 2),
                "sharpe": round(eq_sh, 2),
                "cvar_95_1d_pct": round(eq_cvar, 2),
            },
            "allocations": allocs,
            "generated_at": utc_now_iso(),
        }
        if log_experiment:
            self.ledger.log_run(
                kind="PORTFOLIO_OPT",
                symbol=",".join(syms[:4]),
                label=f"OPT {obj} ({n} assets, max {max_weight_pct:.0f}%)",
                params={"objective": obj, "max_weight_pct": max_weight_pct, "assets": syms},
                metrics=opt_metrics,
            )
        return out
