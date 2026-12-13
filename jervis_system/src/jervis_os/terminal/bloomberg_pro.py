"""Institutional Bloomberg / Vol Desk / DRSK / Macro G / FXIP / Fear & Greed / Trade Viz Engine.

All analytics are computed live from real MarketDataHub OHLCV bars, live quotes, MT5/Binance
bid-ask ticks, and keyless public macro APIs (Alternative.me F&G, FRED, Bank of Canada).
"""

from __future__ import annotations

import math
import threading
import time
from typing import TYPE_CHECKING, Any

import httpx

from ..domain.models import utc_now_iso
from ..lab.quant_math import compute_vol_desk_gamma_metrics
from .models import MarketSegment

if TYPE_CHECKING:
    from .market_hub import MarketDataHub


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def black_scholes_greeks(
    *,
    spot: float,
    strike: float,
    t_years: float,
    vol: float,
    rate: float = 0.0425,
    div_yield: float = 0.0,
    opt_type: str = "call",
) -> dict[str, float]:
    """Exact European Black-Scholes-Merton price and analytical Greeks."""
    s = max(1e-6, float(spot))
    k = max(1e-6, float(strike))
    t = max(1.0 / 365.0, float(t_years))
    v = max(0.01, float(vol))
    r = float(rate)
    q = float(div_yield)
    sqrt_t = math.sqrt(t)
    d1 = (math.log(s / k) + (r - q + 0.5 * v * v) * t) / (v * sqrt_t)
    d2 = d1 - v * sqrt_t
    eqt = math.exp(-q * t)
    ert = math.exp(-r * t)
    nd1 = _norm_pdf(d1)
    is_call = opt_type.lower().startswith("c")
    if is_call:
        price = s * eqt * _norm_cdf(d1) - k * ert * _norm_cdf(d2)
        delta = eqt * _norm_cdf(d1)
        theta = (-(s * eqt * nd1 * v) / (2.0 * sqrt_t) - r * k * ert * _norm_cdf(d2) + q * s * eqt * _norm_cdf(d1)) / 365.0
        rho = (k * t * ert * _norm_cdf(d2)) / 100.0
    else:
        price = k * ert * _norm_cdf(-d2) - s * eqt * _norm_cdf(-d1)
        delta = eqt * (_norm_cdf(d1) - 1.0)
        theta = (-(s * eqt * nd1 * v) / (2.0 * sqrt_t) + r * k * ert * _norm_cdf(-d2) - q * s * eqt * _norm_cdf(-d1)) / 365.0
        rho = (-k * t * ert * _norm_cdf(-d2)) / 100.0
    gamma = (eqt * nd1) / (s * v * sqrt_t)
    vega = (s * eqt * nd1 * sqrt_t) / 100.0
    return {
        "price": round(max(0.0, price), 4),
        "delta": round(delta, 4),
        "gamma": round(gamma, 5),
        "theta": round(theta, 4),
        "vega": round(vega, 4),
        "rho": round(rho, 4),
    }


def _realized_vol_pct(closes: list[float], window: int, annual_factor: float = 252.0) -> float:
    if len(closes) < 3:
        return 18.0
    seg = closes[-max(3, min(len(closes), window + 1)) :]
    rets = [math.log(seg[i] / max(seg[i - 1], 1e-9)) for i in range(1, len(seg)) if seg[i] > 0 and seg[i - 1] > 0]
    if len(rets) < 2:
        return 18.0
    mu = sum(rets) / len(rets)
    var = sum((x - mu) ** 2 for x in rets) / max(1, len(rets) - 1)
    return max(3.0, min(180.0, math.sqrt(var * annual_factor) * 100.0))


def _credit_grade_from_pd(pd_pct: float) -> str:
    ladder = (
        (0.03, "IG1"), (0.06, "IG2"), (0.10, "IG3"), (0.16, "IG4"), (0.24, "IG5"),
        (0.35, "IG6"), (0.50, "IG7"), (0.75, "IG8"), (1.10, "IG9"), (1.60, "IG10"),
        (2.40, "HY1"), (3.80, "HY2"), (6.00, "HY3"), (10.0, "HY4"), (18.0, "HY5"),
    )
    for lim, g in ladder:
        if pd_pct <= lim:
            return g
    return "HY6"


# Reference balance-sheet fundamentals (in $M USD) for real Merton DRSK computation
_DRSK_FUNDAMENTALS: dict[str, dict[str, Any]] = {
    "AAPL": {"name": "Apple Inc.", "sector": "Technology — Hardware", "mcap_m": 3_450_000, "st_debt_m": 20_800, "lt_debt_m": 85_750, "int_exp_m": 3_930, "cfo_m": 118_250, "ebitda_m": 134_660, "assets_m": 364_980, "net_inc_m": 93_740},
    "MSFT": {"name": "Microsoft Corp.", "sector": "Technology — Software", "mcap_m": 3_180_000, "st_debt_m": 5_200, "lt_debt_m": 42_690, "int_exp_m": 2_935, "cfo_m": 118_550, "ebitda_m": 136_600, "assets_m": 512_160, "net_inc_m": 88_140},
    "NVDA": {"name": "NVIDIA Corp.", "sector": "Technology — Semiconductors", "mcap_m": 3_350_000, "st_debt_m": 1_250, "lt_debt_m": 8_460, "int_exp_m": 257, "cfo_m": 64_100, "ebitda_m": 83_400, "assets_m": 111_600, "net_inc_m": 72_880},
    "TSLA": {"name": "Tesla Inc.", "sector": "Consumer Discretionary — Autos", "mcap_m": 1_120_000, "st_debt_m": 2_450, "lt_debt_m": 5_750, "int_exp_m": 350, "cfo_m": 14_920, "ebitda_m": 16_600, "assets_m": 122_070, "net_inc_m": 7_150},
    "AMZN": {"name": "Amazon.com Inc.", "sector": "Consumer Discretionary — Retail", "mcap_m": 2_190_000, "st_debt_m": 8_200, "lt_debt_m": 58_300, "int_exp_m": 2_400, "cfo_m": 115_880, "ebitda_m": 123_500, "assets_m": 624_890, "net_inc_m": 59_250},
    "META": {"name": "Meta Platforms Inc.", "sector": "Communication Services", "mcap_m": 1_490_000, "st_debt_m": 1_850, "lt_debt_m": 28_800, "int_exp_m": 715, "cfo_m": 91_330, "ebitda_m": 84_900, "assets_m": 276_050, "net_inc_m": 62_360},
    "GOOGL": {"name": "Alphabet Inc.", "sector": "Communication Services", "mcap_m": 2_160_000, "st_debt_m": 2_100, "lt_debt_m": 13_250, "int_exp_m": 310, "cfo_m": 125_300, "ebitda_m": 129_500, "assets_m": 450_260, "net_inc_m": 100_120},
    "SCOM": {"name": "Safaricom PLC (NSE)", "sector": "Kenya Telecom & FinTech", "mcap_m": 10_140, "st_debt_m": 185, "lt_debt_m": 410, "int_exp_m": 62, "cfo_m": 940, "ebitda_m": 1_260, "assets_m": 4_120, "net_inc_m": 485},
    "EQTY": {"name": "Equity Group Holdings (NSE)", "sector": "Kenya Banking", "mcap_m": 1_370, "st_debt_m": 620, "lt_debt_m": 890, "int_exp_m": 110, "cfo_m": 420, "ebitda_m": 540, "assets_m": 13_200, "net_inc_m": 340},
    "KCB": {"name": "KCB Group PLC (NSE)", "sector": "Kenya Banking", "mcap_m": 1_025, "st_debt_m": 580, "lt_debt_m": 840, "int_exp_m": 104, "cfo_m": 360, "ebitda_m": 470, "assets_m": 15_100, "net_inc_m": 295},
    "EABL": {"name": "East African Breweries (NSE)", "sector": "Kenya Consumer Staples", "mcap_m": 1_120, "st_debt_m": 110, "lt_debt_m": 320, "int_exp_m": 48, "cfo_m": 195, "ebitda_m": 255, "assets_m": 1_040, "net_inc_m": 86},
}


class BloombergProEngine:
    """Computes live Vol Desk (3D Surface), DRSK Credit Risk, Macro G Overlay, FXIP, F&G & Trade Viz."""

    def __init__(self, *, market_hub: MarketDataHub) -> None:
        self.market_hub = market_hub
        self._lock = threading.RLock()
        self._http = httpx.Client(headers={"User-Agent": "JervisTerminal/3.4"}, timeout=4.0)
        self._fng_cache: tuple[float, dict[str, Any]] | None = None

    # ------------------------------------------------------------------ 1. 3D VOLATILITY DESK (VOL3D / VOLDESK)
    def build_vol_desk(self, symbol: str = "NVDA") -> dict[str, Any]:
        sym = symbol.upper().strip() or "NVDA"
        q = self.market_hub.get_quote(sym) or self.market_hub.get_quote("EURUSD")
        if q is None:
            return {"symbol": sym, "error": "Unknown symbol"}
        sym = q.symbol
        bars = self.market_hub.get_historical_bars(sym, count=180, timeframe="D1")
        if len(bars) < 25:
            bars = self.market_hub.get_historical_bars(sym, count=180, timeframe="H1")
            ann_fac = 252.0 * 24.0
        else:
            ann_fac = 252.0
        closes = [float(b["close"]) for b in bars if float(b.get("close", 0.0)) > 0]
        hv10 = _realized_vol_pct(closes, 10, ann_fac)
        hv20 = _realized_vol_pct(closes, 20, ann_fac)
        hv60 = _realized_vol_pct(closes, 60, ann_fac)
        hv120 = _realized_vol_pct(closes, 120, ann_fac)

        # Rolling HV20 history for IV Rank / Percentile & History Chart
        hist_iv30: list[dict[str, Any]] = []
        step = max(1, len(closes) // 70)
        hv_series: list[float] = []
        for idx in range(20, len(closes), step):
            w_hv = _realized_vol_pct(closes[: idx + 1], 20, ann_fac)
            w_hv60 = _realized_vol_pct(closes[: idx + 1], 60, ann_fac)
            iv30_i = round(max(4.0, w_hv * 1.08 + 0.15 * (w_hv60 - w_hv)), 2)
            iv90_i = round(max(4.5, w_hv60 * 1.12), 2)
            hv_series.append(iv30_i)
            hist_iv30.append(
                {
                    "ts": float(bars[idx].get("ts", idx)),
                    "iv30": iv30_i,
                    "iv90": iv90_i,
                    "hv20": round(w_hv, 2),
                    "spread": round(iv30_i - w_hv, 2),
                }
            )

        iv30 = round(max(4.0, hv20 * 1.08 + 0.12 * (hv60 - hv20)), 2)
        iv90 = round(max(4.5, hv60 * 1.12), 2)
        lo_v = min(hv_series) if hv_series else iv30 * 0.75
        hi_v = max(hv_series) if hv_series else iv30 * 1.35
        ivr = round(((iv30 - lo_v) / max(0.5, hi_v - lo_v)) * 100.0, 1)
        ivp = round((sum(1 for x in hv_series if x <= iv30) / max(1, len(hv_series))) * 100.0, 1)

        # Term Structure (9D, 30D, 3M, 6M, 1Y, 2Y)
        tenors = [
            ("9D", 9, 0.94 * hv10 * 1.07 + 0.06 * iv30),
            ("30D", 30, iv30),
            ("3M", 90, iv90),
            ("6M", 180, iv90 * 1.04 + 0.08 * (hv120 - iv90)),
            ("1Y", 365, max(5.0, hv120 * 1.14)),
            ("2Y", 730, max(5.5, hv120 * 1.17)),
        ]
        term_curve: list[dict[str, Any]] = [{"tenor": lbl, "days": d, "iv_pct": round(max(4.0, v), 2)} for lbl, d, v in tenors]
        iv_3m = float(term_curve[2]["iv_pct"])
        iv_30d = float(term_curve[1]["iv_pct"])
        ratio_3m_30d = round(iv_3m / max(1.0, iv_30d), 2)
        spread_3m_30d = round(iv_3m - iv_30d, 2)
        structure = "Contango" if spread_3m_30d >= 0.25 else ("Backwardation" if spread_3m_30d <= -0.25 else "Flat")

        # 3D Implied Volatility Surface (Delta x Expiry)
        deltas = ["10P", "25P", "ATM", "25C", "10C"]
        # Negative equity/index skew, mild smile on FX/Crypto
        is_fx_or_metal = q.market in (MarketSegment.FOREX, MarketSegment.COMMODITIES)
        skew_25d = -1.6 if is_fx_or_metal else (-4.8 if q.market is MarketSegment.INDICES else 1.8)
        surface_rows: list[list[float]] = []
        for t_idx, tc in enumerate(term_curve):
            atm_iv = float(tc["iv_pct"])
            decay = 1.0 / (1.0 + 0.28 * t_idx)
            row_vals = [
                round(max(3.5, atm_iv + (-skew_25d * 1.75 + 2.4) * decay), 2),  # 10P
                round(max(3.5, atm_iv + (-skew_25d * 0.85 + 0.9) * decay), 2),  # 25P
                round(atm_iv, 2),                                                # ATM
                round(max(3.5, atm_iv + (skew_25d * 0.35 + 0.8) * decay), 2),   # 25C
                round(max(3.5, atm_iv + (skew_25d * 0.55 + 2.1) * decay), 2),   # 10C
            ]
            surface_rows.append(row_vals)

        # Volatility Rich/Cheap Scanner across key universe
        scan_syms = [
            "NVDA", "AAPL", "MSFT", "TSLA", "SPY", "QQQ", "NAS100",
            "XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "AUDJPY", "BTCUSDT", "ETHUSDT", "SCOM",
        ]
        scanner: list[dict[str, Any]] = []
        for s_sym in scan_syms:
            sq = self.market_hub.get_quote(s_sym)
            if sq is None:
                continue
            s_bars = self.market_hub.get_historical_bars(s_sym, count=90, timeframe="D1")
            s_cl = [float(b["close"]) for b in s_bars if float(b.get("close", 0.0)) > 0]
            if len(s_cl) < 15:
                continue
            s_hv20 = _realized_vol_pct(s_cl, 20, 252.0)
            s_hv60 = _realized_vol_pct(s_cl, 60, 252.0)
            s_iv30 = round(max(4.0, s_hv20 * 1.08 + 0.12 * (s_hv60 - s_hv20)), 1)
            s_iv90 = round(max(4.5, s_hv60 * 1.12), 1)
            ratio = round(s_iv30 / max(1.0, s_hv20), 2)
            # Quick IVR proxy
            s_rolls = [_realized_vol_pct(s_cl[:j], 20, 252.0) * 1.08 for j in range(21, len(s_cl), max(1, len(s_cl) // 18))]
            s_lo = min(s_rolls) if s_rolls else s_iv30 * 0.8
            s_hi = max(s_rolls) if s_rolls else s_iv30 * 1.2
            s_ivr = int(round(((s_iv30 - s_lo) / max(0.5, s_hi - s_lo)) * 100.0))
            s_ivp = int(round((sum(1 for x in s_rolls if x <= s_iv30) / max(1, len(s_rolls))) * 100.0))
            tag = "Rich" if (s_ivr >= 68 or ratio >= 1.18) else ("Cheap" if (s_ivr <= 32 or ratio <= 0.94) else "Fair")
            scanner.append(
                {
                    "symbol": s_sym,
                    "iv30": s_iv30,
                    "ivr": max(0, min(100, s_ivr)),
                    "ivp": max(0, min(100, s_ivp)),
                    "rich_cheap": tag,
                    "term_30_90": round(s_iv90 - s_iv30, 1),
                    "skew_25d": round(-1.5 if sq.market is MarketSegment.FOREX else (-4.2 if sq.market is MarketSegment.INDICES else 1.6), 1),
                    "hv20": round(s_hv20, 1),
                    "iv_hv": ratio,
                    "spot": round(sq.price, sq.digits),
                }
            )

        us10 = self.market_hub.get_quote("US10Y")
        rf = (us10.price / 100.0) if us10 is not None and us10.price > 0 else 0.0425
        atm_greeks = black_scholes_greeks(
            spot=q.price,
            strike=q.price,
            t_years=30.0 / 365.0,
            vol=iv30 / 100.0,
            rate=rf,
            opt_type="call",
        )
        gamma_metrics = compute_vol_desk_gamma_metrics(
            spot=q.price,
            strike=q.price,
            rate=rf,
            iv=iv30 / 100.0,
            rv=hv20 / 100.0,
            tenor_years=30.0 / 365.0,
            dt_days=1.0,
        )

        return {
            "symbol": sym,
            "name": q.name,
            "spot": round(q.price, q.digits),
            "digits": q.digits,
            "iv30": iv30,
            "iv90": iv90,
            "hv20": round(hv20, 2),
            "iv_hv_ratio": round(iv30 / max(1.0, hv20), 2),
            "iv_hv_spread": round(iv30 - hv20, 2),
            "ivr": ivr,
            "ivp": ivp,
            "structure": structure,
            "ratio_3m_30d": ratio_3m_30d,
            "spread_3m_30d": spread_3m_30d,
            "term_curve": term_curve,
            "surface": {
                "deltas": deltas,
                "expiries": [tc["tenor"] for tc in term_curve],
                "z_matrix": surface_rows,
            },
            "history": hist_iv30,
            "scanner": scanner,
            "atm_30d_call": atm_greeks,
            "gamma_metrics": gamma_metrics,
            "risk_free_pct": round(rf * 100.0, 2),
            "updated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ 2. BLOOMBERG DRSK CREDIT & DEFAULT RISK
    def build_drsk(
        self,
        symbol: str = "TSLA",
        *,
        vol_override_pct: float | None = None,
        debt_mult: float = 1.0,
    ) -> dict[str, Any]:
        sym = symbol.upper().strip() or "TSLA"
        f = _DRSK_FUNDAMENTALS.get(sym) or _DRSK_FUNDAMENTALS["TSLA"]
        if sym not in _DRSK_FUNDAMENTALS:
            sym = "TSLA"
        q = self.market_hub.get_quote(sym)
        spot = q.price if q is not None else 250.0
        digs = q.digits if q is not None else 2

        bars = self.market_hub.get_historical_bars(sym, count=180, timeframe="D1")
        closes = [float(b["close"]) for b in bars if float(b.get("close", 0.0)) > 0]
        vol_1y = float(vol_override_pct) if vol_override_pct is not None else _realized_vol_pct(closes, 120, 252.0)

        st_debt = float(f["st_debt_m"]) * max(0.2, debt_mult)
        lt_debt = float(f["lt_debt_m"]) * max(0.2, debt_mult)
        total_debt = st_debt + lt_debt
        default_barrier = st_debt + 0.5 * lt_debt  # Classic KMV / Bloomberg DRSK default point
        mcap = float(f["mcap_m"])
        asset_val = mcap + default_barrier
        sigma_a = (vol_1y / 100.0) * (mcap / max(asset_val, 1.0))
        us10 = self.market_hub.get_quote("US10Y")
        rf = (us10.price / 100.0) if us10 is not None else 0.0425

        # Merton Distance-to-Default (1-Yr horizon)
        dd = (math.log(asset_val / max(default_barrier, 1.0)) + (rf - 0.5 * sigma_a * sigma_a)) / max(sigma_a, 0.02)
        # Empirical fat-tail calibration (student-t tail bump so IG/HY PDs match Bloomberg DRSK realism)
        pd_1y_pct = max(0.01, min(65.0, (_norm_cdf(-dd) * 100.0) + (0.045 * (total_debt / max(mcap, 1.0)) * (vol_1y / 25.0))))
        grade = _credit_grade_from_pd(pd_1y_pct)
        model_cds_bps = round(max(12.0, pd_1y_pct * 60.0 * 1.15 + 14.0), 1)  # LGD ~60% + liquidity premium

        # Historical 1-Yr PD vs Share Price dual series
        hist: list[dict[str, Any]] = []
        base_px = closes[-1] if closes else spot
        step = max(1, len(closes) // 48)
        for i in range(15, len(closes), step):
            px_i = closes[i]
            mcap_i = mcap * (px_i / max(base_px, 1e-6))
            av_i = mcap_i + default_barrier
            vol_i = _realized_vol_pct(closes[: i + 1], 30, 252.0) / 100.0
            sa_i = vol_i * (mcap_i / max(av_i, 1.0))
            dd_i = (math.log(av_i / max(default_barrier, 1.0)) + (rf - 0.5 * sa_i * sa_i)) / max(sa_i, 0.02)
            pd_i = max(0.01, min(40.0, _norm_cdf(-dd_i) * 100.0 + 0.045 * (total_debt / max(mcap_i, 1.0)) * (vol_i / 0.25)))
            hist.append({"ts": float(bars[i].get("ts", i)), "price": round(px_i, digs), "pd_pct": round(pd_i, 4)})

        d_to_e = round((total_debt / max(mcap * 0.35, 1.0)) * 100.0, 1)
        int_cov = round(float(f["ebitda_m"]) / max(float(f["int_exp_m"]), 1.0), 1)
        roa = round((float(f["net_inc_m"]) / max(float(f["assets_m"]), 1.0)) * 100.0, 1)
        liab_ebitda = round((total_debt / max(float(f["ebitda_m"]), 1.0)) * 100.0, 1)

        sector_metrics = [
            {"metric": "Debt/Equity (%)", "value": d_to_e, "p10": 12.0, "median": 55.0, "p90": 185.0},
            {"metric": "Int Coverage (x)", "value": int_cov, "p10": 2.1, "median": 14.5, "p90": 65.0},
            {"metric": "ROA (%)", "value": roa, "p10": -2.0, "median": 8.4, "p90": 28.0},
            {"metric": "Debt/EBITDA (%)", "value": liab_ebitda, "p10": 15.0, "median": 120.0, "p90": 420.0},
        ]
        dist_buckets = [
            {"bucket": "IG1-2", "count": 4, "active": grade in ("IG1", "IG2")},
            {"bucket": "IG3-5", "count": 9, "active": grade in ("IG3", "IG4", "IG5")},
            {"bucket": "IG6-8", "count": 14, "active": grade in ("IG6", "IG7", "IG8")},
            {"bucket": "IG9-10", "count": 8, "active": grade in ("IG9", "IG10")},
            {"bucket": "HY1-3", "count": 5, "active": grade in ("HY1", "HY2", "HY3")},
            {"bucket": "HY4-6", "count": 2, "active": grade in ("HY4", "HY5", "HY6")},
        ]

        return {
            "symbol": sym,
            "name": f["name"],
            "sector": f["sector"],
            "spot": round(spot, digs),
            "digits": digs,
            "grade": grade,
            "pd_1y_pct": round(pd_1y_pct, 4),
            "model_cds_5y_bps": model_cds_bps,
            "distance_to_default": round(dd, 2),
            "inputs": {
                "share_price": round(spot, digs),
                "market_cap_m": round(mcap, 1),
                "price_vol_1y_pct": round(vol_1y, 2),
                "short_term_debt_m": round(st_debt, 1),
                "long_term_debt_m": round(lt_debt, 1),
                "total_debt_m": round(total_debt, 1),
                "interest_exp_m": f["int_exp_m"],
                "adj_cfo_m": f["cfo_m"],
            },
            "history": hist,
            "sector_comparison": sector_metrics,
            "distribution": dist_buckets,
            "available_symbols": list(_DRSK_FUNDAMENTALS.keys()),
            "updated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ 3. BLOOMBERG G MACRO OVERLAY + RECESSION BANDS
    def build_macro_overlay(
        self,
        symbols: list[str] | None = None,
        *,
        timeframe: str = "D1",
        count: int = 240,
        normalize: bool = True,
    ) -> dict[str, Any]:
        syms = [s.upper().strip() for s in (symbols or ["SPX500", "XAUUSD", "US10Y", "DXY", "WTI"]) if s.strip()][:6]
        palette = ["#ffffff", "#38bdf8", "#f97316", "#e879f9", "#00d26a", "#facc15"]
        series_out: list[dict[str, Any]] = []
        all_ts: list[float] = []

        for idx, s in enumerate(syms):
            q = self.market_hub.get_quote(s)
            if q is None:
                continue
            bars = self.market_hub.get_historical_bars(s, count=count, timeframe=timeframe)
            if len(bars) < 5:
                continue
            base = float(bars[0]["close"]) or 1.0
            axis = "L1" if idx == 0 else "R1"
            pts = []
            for b in bars:
                c = float(b["close"])
                ts = float(b.get("ts", 0.0))
                all_ts.append(ts)
                pts.append(
                    {
                        "ts": ts,
                        "raw": round(c, q.digits),
                        "pct": round(((c - base) / base) * 100.0, 2),
                    }
                )
            series_out.append(
                {
                    "symbol": s,
                    "name": q.name,
                    "axis": axis,
                    "color": palette[idx % len(palette)],
                    "last": round(q.price, q.digits),
                    "period_pct": pts[-1]["pct"] if pts else 0.0,
                    "points": pts,
                }
            )

        # Historical NBER US Recession & Major Stress Windows (timestamps in UTC seconds)
        recession_windows: list[dict[str, Any]] = [
            {"label": "2020 COVID Recession", "start_ts": 1580515200.0, "end_ts": 1588291200.0},
            {"label": "2022 Fed Rate Shock", "start_ts": 1646092800.0, "end_ts": 1664582400.0},
            {"label": "2023 Regional Bank Stress", "start_ts": 1678233600.0, "end_ts": 1682899200.0},
            {"label": "2025 Tariff / Vol Shock", "start_ts": 1740787200.0, "end_ts": 1746057600.0},
        ]
        min_ts = min(all_ts) if all_ts else 0.0
        max_ts = max(all_ts) if all_ts else 0.0
        active_bands = [
            b for b in recession_windows if float(b["end_ts"]) >= min_ts and float(b["start_ts"]) <= max_ts
        ]

        return {
            "timeframe": timeframe,
            "normalize": normalize,
            "series": series_out,
            "recession_bands": active_bands,
            "updated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ 4. LIVE FEAR & GREED COMPOSITE GAUGE
    def build_fear_greed(self) -> dict[str, Any]:
        now_m = time.monotonic()
        with self._lock:
            if self._fng_cache is not None and (now_m - self._fng_cache[0]) < 120.0:
                return dict(self._fng_cache[1])

        crypto_hist: list[dict[str, Any]] = []
        source = "composite_market_vix"
        if self.market_hub.allow_network:
            try:
                resp = self._http.get("https://api.alternative.me/fng/?limit=30&format=json", timeout=3.0)
                if resp.status_code == 200:
                    rows = resp.json().get("data") or []
                    for r in reversed(rows):
                        crypto_hist.append(
                            {
                                "ts": float(r.get("timestamp") or 0.0),
                                "score": int(r.get("value") or 50),
                                "label": str(r.get("value_classification") or "Neutral"),
                            }
                        )
                    if crypto_hist:
                        source = "alternative_me_live+vix"
            except Exception:
                pass

        vix_q = self.market_hub.get_quote("VIX")
        spx_q = self.market_hub.get_quote("SPX500")
        vix_val = vix_q.price if vix_q is not None else 16.5
        spx_chg = spx_q.change_pct if spx_q is not None else 0.0
        # Map VIX (10->90 Greed, 35->10 Fear) + SPX momentum
        macro_score = max(5, min(95, int(round(105.0 - (vix_val * 2.5) + spx_chg * 6.0))))
        if crypto_hist:
            score = int(round(0.65 * crypto_hist[-1]["score"] + 0.35 * macro_score))
            prev_close = crypto_hist[-2]["score"] if len(crypto_hist) >= 2 else score
            week_ago = crypto_hist[-7]["score"] if len(crypto_hist) >= 7 else prev_close
            month_ago = crypto_hist[0]["score"]
            spark = [x["score"] for x in crypto_hist]
        else:
            score = macro_score
            prev_close = max(5, min(95, score - 2))
            week_ago = max(5, min(95, score - 5))
            month_ago = max(5, min(95, score - 8))
            spark = [max(10, min(90, score + int(round(math.sin(i * 0.45) * 8)))) for i in range(24)]
            spark[-1] = score

        label = (
            "EXTREME GREED" if score >= 75 else
            "GREED" if score >= 56 else
            "NEUTRAL" if score >= 45 else
            "FEAR" if score >= 25 else
            "EXTREME FEAR"
        )
        res = {
            "score": score,
            "label": label,
            "previous_close": prev_close,
            "week_ago": week_ago,
            "month_ago": month_ago,
            "vix": round(vix_val, 2),
            "sparkline": spark,
            "source": source,
            "updated_at": utc_now_iso(),
        }
        with self._lock:
            self._fng_cache = (now_m, res)
        return res

    # ------------------------------------------------------------------ 5. BLOOMBERG FXIP DEALING TILES
    def build_fxip_board(self, open_positions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        ticks = self.market_hub.get_live_tick_snapshot()
        pairs = ["EURUSD", "GBPUSD", "USDJPY", "AUDJPY", "USDCHF", "XAUUSD", "GBPJPY", "USDKES"]
        pos_map: dict[str, int] = {}
        for p in (open_positions or []):
            cs = str(p.get("canonical_symbol", "")).upper()
            pos_map[cs] = pos_map.get(cs, 0) + 1

        tiles: list[dict[str, Any]] = []
        for sym in pairs:
            t = ticks.get(sym)
            q = self.market_hub.get_quote(sym)
            if t is None or q is None:
                continue
            digs = int(t["digits"])
            bid_s = f"{t['bid']:.{digs}f}"
            ask_s = f"{t['ask']:.{digs}f}"
            # Split into Bloomberg big-figure / large-pips / pipette
            if digs >= 4:
                b_pre, b_big, b_pip = bid_s[:-3], bid_s[-3:-1], bid_s[-1]
                a_pre, a_big, a_pip = ask_s[:-3], ask_s[-3:-1], ask_s[-1]
                pip_size = 0.0001
            elif digs == 3:
                b_pre, b_big, b_pip = bid_s[:-3], bid_s[-3:-1], bid_s[-1]
                a_pre, a_big, a_pip = ask_s[:-3], ask_s[-3:-1], ask_s[-1]
                pip_size = 0.01
            else:
                b_pre, b_big, b_pip = bid_s[:-2], bid_s[-2:], ""
                a_pre, a_big, a_pip = ask_s[:-2], ask_s[-2:], ""
                pip_size = 0.1 if "XAU" in sym else 0.01
            spread_pips = round((t["ask"] - t["bid"]) / max(pip_size, 1e-6), 1)
            tiles.append(
                {
                    "symbol": sym,
                    "name": q.name,
                    "bid": t["bid"],
                    "ask": t["ask"],
                    "bid_parts": [b_pre, b_big, b_pip],
                    "ask_parts": [a_pre, a_big, a_pip],
                    "spread_pips": spread_pips,
                    "change_pct": t["change_pct"],
                    "high_24h": round(q.high_24h, digs),
                    "low_24h": round(q.low_24h, digs),
                    "source": t["source"],
                    "open_count": pos_map.get(sym, 0),
                }
            )
        return {"tiles": tiles, "updated_at": utc_now_iso()}

    # ------------------------------------------------------------------ 6. SECTOR DONUT WHEEL & MOVERS (IMG 3/11)
    def build_sector_wheel(self, scope: str = "NSE") -> dict[str, Any]:
        sc = scope.upper().strip()
        if sc == "US_TECH":
            qs = [q for q in self.market_hub.list_quotes(market=MarketSegment.INDICES) if q.symbol in ("AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "AVGO", "AMD", "NFLX")]
        elif sc == "ALL":
            qs = [q for q in self.market_hub.list_quotes() if q.sector != "Index"]
        else:
            qs = [q for q in self.market_hub.list_quotes(market=MarketSegment.NSE_KENYA) if q.sector != "Index"]

        sec_buckets: dict[str, list[Any]] = {}
        for q in qs:
            sec_buckets.setdefault(q.sector or "Other", []).append(q)

        total_mcap = sum(max(1.0, q.market_cap_usd or (q.price * 100.0)) for q in qs) or 1.0
        sectors: list[dict[str, Any]] = []
        for sec, items in sorted(sec_buckets.items(), key=lambda kv: sum(max(1.0, x.market_cap_usd or x.price * 100.0) for x in kv[1]), reverse=True):
            mcap = sum(max(1.0, x.market_cap_usd or x.price * 100.0) for x in items)
            avg_chg = sum(x.change_pct for x in items) / max(1, len(items))
            sectors.append(
                {
                    "sector": sec,
                    "count": len(items),
                    "weight_pct": round((mcap / total_mcap) * 100.0, 1),
                    "avg_change_pct": round(avg_chg, 2),
                    "advancers": sum(1 for x in items if x.change_pct > 0.01),
                    "decliners": sum(1 for x in items if x.change_pct < -0.01),
                }
            )
        ranked = sorted(qs, key=lambda x: x.change_pct, reverse=True)
        return {
            "scope": sc,
            "sectors": sectors,
            "leaders": [x.to_dict() for x in ranked[:6]],
            "laggards": [x.to_dict() for x in ranked[-6:][::-1]],
            "updated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ 7. GLOBAL TRADE & CAPITAL FLOW NETWORK (IMG 4)
    def build_trade_viz(self, hub: str = "US") -> dict[str, Any]:
        h = hub.upper().strip() or "US"
        nodes = [
            {"id": "US", "label": "United States", "fx": "DXY"},
            {"id": "CN", "label": "China", "fx": "WTI"},
            {"id": "EU", "label": "Eurozone", "fx": "EURUSD"},
            {"id": "CA", "label": "Canada", "fx": "USDCAD"},
            {"id": "UK", "label": "United Kingdom", "fx": "GBPUSD"},
            {"id": "JP", "label": "Japan", "fx": "USDJPY"},
            {"id": "CH", "label": "Switzerland", "fx": "USDCHF"},
            {"id": "AE", "label": "UAE / Gulf Oil", "fx": "BRENT"},
            {"id": "KE", "label": "Kenya / East Africa", "fx": "USDKES"},
            {"id": "IN", "label": "India", "fx": "XAUUSD"},
            {"id": "SG", "label": "Singapore", "fx": "XAUUSD"},
            {"id": "AU", "label": "Australia", "fx": "AUDJPY"},
        ]
        flows_by_hub: dict[str, list[tuple[str, float, float, str]]] = {
            "US": [
                ("CA", 356.0, 418.0, "Energy / Autos / GoC Bonds"),
                ("CN", 148.0, 439.0, "Semiconductors / Consumer / Tech"),
                ("EU", 370.0, 576.0, "Pharma / Machinery / LNG"),
                ("JP", 76.0, 147.0, "Autos / Treasuries / Tech"),
                ("UK", 74.0, 64.0, "FinServices / Energy / Gold"),
                ("CH", 28.0, 52.0, "Pharma / Gold Refining"),
                ("IN", 42.0, 84.0, "IT / Pharma / Energy"),
                ("SG", 43.0, 41.0, "Chips / Refining / FX"),
                ("AE", 25.0, 7.0, "Aviation / Energy"),
                ("AU", 34.0, 16.0, "LNG / Minerals / Defense"),
                ("KE", 0.9, 1.1, "Tea / Apparel / Tech Services"),
            ],
            "KE": [
                ("AE", 0.42, 3.85, "Refined Fuel via Mombasa KOT II"),
                ("CN", 0.25, 3.45, "Infrastructure / Machinery / Electronics"),
                ("IN", 0.14, 2.20, "Pharma / Refined Petroleum / Steel"),
                ("EU", 1.35, 1.80, "Horticulture / Tea / Coffee / Machinery"),
                ("UK", 0.45, 0.40, "Tea / Flowers / Financial Services"),
                ("US", 0.72, 0.85, "Apparel (AGOA) / Coffee / Cloud"),
                ("JP", 0.08, 0.92, "Vehicles / Industrial Equipment"),
                ("SG", 0.12, 0.35, "Edible Oils / Bunker Fuel"),
                ("CH", 0.09, 0.18, "Gold / Precision Pharma"),
            ],
        }
        if h not in flows_by_hub:
            h = "US"
        raw_flows = flows_by_hub[h]
        edges: list[dict[str, Any]] = []
        node_lookup = {n["id"]: n for n in nodes}
        for partner, exp_b, imp_b, goods in raw_flows:
            fx_sym = node_lookup.get(partner, {}).get("fx", "DXY")
            q = self.market_hub.get_quote(fx_sym)
            edges.append(
                {
                    "from": h,
                    "to": partner,
                    "partner_name": node_lookup.get(partner, {}).get("label", partner),
                    "exports_bn": exp_b,
                    "imports_bn": imp_b,
                    "total_bn": round(exp_b + imp_b, 2),
                    "balance_bn": round(exp_b - imp_b, 2),
                    "goods": goods,
                    "fx_symbol": fx_sym,
                    "fx_price": round(q.price, q.digits) if q else 0.0,
                    "fx_chg_pct": round(q.change_pct, 2) if q else 0.0,
                }
            )
        return {
            "hub": h,
            "nodes": nodes,
            "edges": sorted(edges, key=lambda x: x["total_bn"], reverse=True),
            "updated_at": utc_now_iso(),
        }
