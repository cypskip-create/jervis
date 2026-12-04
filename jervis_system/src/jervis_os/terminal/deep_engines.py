"""Deep Institutional Intelligence Engines Behind Bloomberg Terminal (MAC3, SPLC, BVOL/HVG, HRP/MCTR, Alpha Scanner).

Implements the real quantitative engines that make institutional terminals powerful:
  1. Cross-Asset Macro Regime, Yield-Curve & Carry Engine (WCR / WIRP / FX Carry)
  2. MAC3 / SPLC Cross-Asset Macro Contagion & Shock Propagation Knowledge Graph
  3. Garman-Klass Realized Volatility Cones & Squeeze Microstructure Engine (BVOL / HVG)
  4. Hierarchical Risk Parity (HRP) & Marginal Contribution to Risk (MCTR) Factor Optimizer
  5. Cross-Asset Anomaly, Divergence, News NLP Pulse & Alpha Signal Scanner
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from ..domain.models import Position, utc_now_iso
from .market_hub import MarketDataHub
from .models import MarketSegment, PortfolioHolding
from .news_wire import TerminalNewsWire

# Global & East African Central Bank Policy Rates (%)
POLICY_RATES_PCT: dict[str, float] = {
    "USD": 4.50,
    "EUR": 3.15,
    "GBP": 4.75,
    "JPY": 0.25,
    "CAD": 3.75,
    "AUD": 4.35,
    "CHF": 1.00,
    "NZD": 4.25,
    "KES": 8.75,  # Central Bank of Kenya (CBK CBR)
}

# MAC3 / SPLC Directed Weighted Macro-Contagion Knowledge Graph
# shock_id -> (label, description, direct_edges: list[(target_symbol, shock_pct, channel_note)])
_CONTAGION_SHOCKS: dict[str, tuple[str, str, list[tuple[str, float, str]]]] = {
    "US_CPI_HOT": (
        "US CPI Hot Surprise (+40bps Core)",
        "Higher-for-longer Fed pricing drives US yields & DXY sharply higher, pressuring Gold, FX majors, Tech & EM/KES.",
        [
            ("US10Y", +6.5, "Treasury repricing higher"),
            ("DXY", +1.35, "Hawkish Fed dollar bid"),
            ("EURUSD", -1.15, "Widening US-EU rate differential"),
            ("GBPUSD", -1.05, "USD liquidity tightening"),
            ("USDJPY", +1.40, "US10Y-JGB spread widens"),
            ("XAUUSD", -1.60, "Higher real yields weigh on Gold"),
            ("NAS100", -2.10, "Long-duration tech multiple compression"),
            ("BTCUSDT", -3.40, "Global dollar liquidity contraction"),
            ("USDKES", +0.95, "EM FX pressure on stronger USD"),
            ("NASI", -0.85, "Foreign investor outflow from NSE blue chips"),
            ("SCOM", -1.10, "Foreign ownership sensitivity on NSE"),
        ],
    ),
    "CBK_RATE_HIKE": (
        "CBK Monetary Policy Hike (+100bps CBR)",
        "Central Bank of Kenya tightens CBR to defend KES & anchor inflation; lifts T-Bills & bank NIMs while pressuring equity multiples.",
        [
            ("KE_CBR", +11.4, "CBR raised +100bps"),
            ("KE_TB91", +9.5, "91-day T-Bill yield surges"),
            ("USDKES", -1.45, "KES strengthens on higher local carry"),
            ("EQTY", +1.85, "Tier-1 bank net interest margin expansion"),
            ("KCB", +1.65, "Higher lending yields lift bank NII"),
            ("COOP", +1.50, "Domestic deposit-funded margin tailwind"),
            ("SCBK", +1.90, "High Treasury portfolio yield pickup"),
            ("SCOM", -1.40, "Higher discount rate compresses growth multiple"),
            ("EABL", -1.65, "Higher consumer financing & debt service cost"),
            ("NASI", -0.45, "Mixed index impact: banks up, telecom/consumer soft"),
        ],
    ),
    "RISK_OFF_LIQUIDITY_CRUNCH": (
        "Global Risk-Off Liquidity Crunch",
        "Cross-asset deleveraging unwinds JPY carry trades and high-beta crypto/tech while bidding Gold & safe-haven Treasuries.",
        [
            ("NAS100", -4.20, "High-beta equity deleveraging"),
            ("SPX500", -3.10, "Broad equity risk reduction"),
            ("BTCUSDT", -11.50, "24/7 crypto forced liquidations"),
            ("ETHUSDT", -14.20, "High-beta altcoin drawdown"),
            ("SOLUSDT", -17.80, "Leverage flush across perps"),
            ("USDJPY", -2.40, "Rapid JPY carry-trade unwind"),
            ("XAUUSD", +2.15, "Safe-haven Gold bid"),
            ("US10Y", -5.20, "Flight to Treasury safety"),
            ("USDKES", +1.60, "EM capital flight"),
            ("NASI", -2.30, "Global EM equity risk-off spillover"),
        ],
    ),
    "OIL_SUPPLY_SHOCK": (
        "Crude Oil Supply Shock (+10% Brent/WTI)",
        "Energy supply disruption lifts Brent/WTI, boosts CAD, raises inflation risk, and pressures Kenya fuel/power importers.",
        [
            ("BRENT", +10.0, "Direct crude supply shock"),
            ("WTI", +9.8, "North American crude spike"),
            ("USDCAD", -1.35, "Petro-currency CAD strengthens"),
            ("XAUUSD", +1.10, "Inflation hedge bid"),
            ("USDKES", +1.15, "Higher Kenya petroleum import bill"),
            ("KPLC", -2.80, "Thermal generation & FX cost pressure"),
            ("KEGN", -1.40, "Energy sector margin volatility"),
            ("EABL", -1.20, "Higher logistics & packaging energy costs"),
        ],
    ),
}


def _garman_klass_vol(bars: Sequence[dict[str, float]]) -> float:
    """Compute annualized Garman-Klass OHLC realized volatility (%) — superior to close-only std."""
    vals: list[float] = []
    c2 = 2.0 * math.log(2.0) - 1.0
    for b in bars:
        o = float(b.get("open", 0.0))
        h = float(b.get("high", 0.0))
        lo = float(b.get("low", 0.0))
        c = float(b.get("close", 0.0))
        if o <= 0 or h <= 0 or lo <= 0 or c <= 0 or h < lo:
            continue
        hl = math.log(h / lo)
        co = math.log(c / o)
        var = max(0.0, 0.5 * (hl * hl) - c2 * (co * co))
        vals.append(var)
    if not vals:
        return 0.0
    mean_var = sum(vals) / len(vals)
    # Annualize assuming ~252*6 effective trading periods (scaled cleanly for H1 bars)
    return math.sqrt(mean_var * 252.0 * 6.0) * 100.0


def _log_returns(bars: Sequence[dict[str, float]]) -> list[float]:
    closes = [float(b["close"]) for b in bars if float(b.get("close", 0.0)) > 0]
    if len(closes) < 3:
        return []
    return [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]


def _cov_and_corr(series_map: dict[str, list[float]]) -> tuple[list[str], list[list[float]], list[list[float]]]:
    syms = sorted(series_map.keys())
    n_syms = len(syms)
    if n_syms == 0:
        return [], [], []
    t = min((len(series_map[s]) for s in syms), default=0)
    if t < 5:
        eye = [[1.0 if i == j else 0.0 for j in range(n_syms)] for i in range(n_syms)]
        cov = [[0.0001 if i == j else 0.0 for j in range(n_syms)] for i in range(n_syms)]
        return syms, cov, eye

    trimmed = [series_map[s][-t:] for s in syms]
    means = [sum(r) / t for r in trimmed]
    cov = [[0.0] * n_syms for _ in range(n_syms)]
    for i in range(n_syms):
        for j in range(i, n_syms):
            c_ij = sum((trimmed[i][k] - means[i]) * (trimmed[j][k] - means[j]) for k in range(t)) / (t - 1)
            cov[i][j] = c_ij
            cov[j][i] = c_ij
    stds = [math.sqrt(max(cov[i][i], 1e-12)) for i in range(n_syms)]
    corr = [
        [
            1.0 if i == j else max(-1.0, min(1.0, cov[i][j] / (stds[i] * stds[j])))
            for j in range(n_syms)
        ]
        for i in range(n_syms)
    ]
    return syms, cov, corr


def _hrp_quasi_diag_order(corr: Sequence[Sequence[float]]) -> list[int]:
    """Single-linkage hierarchical clustering leaf ordering (Lopez de Prado HRP step 1-2)."""
    n = len(corr)
    if n <= 2:
        return list(range(n))
    # Distance matrix d_ij = sqrt(0.5 * (1 - corr_ij))
    dist = [
        [math.sqrt(max(0.0, 0.5 * (1.0 - corr[i][j]))) for j in range(n)]
        for i in range(n)
    ]
    clusters: list[list[int]] = [[i] for i in range(n)]
    while len(clusters) > 1:
        best_i, best_j, best_d = 0, 1, float("inf")
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                d_ij = min(dist[a][b] for a in clusters[i] for b in clusters[j])
                if d_ij < best_d:
                    best_d = d_ij
                    best_i, best_j = i, j
        merged = clusters[best_i] + clusters[best_j]
        clusters = [c for idx, c in enumerate(clusters) if idx not in (best_i, best_j)]
        clusters.append(merged)
    return clusters[0]


def _cluster_variance(cov: Sequence[Sequence[float]], indices: Sequence[int]) -> float:
    """Inverse-variance portfolio variance for a cluster of asset indices."""
    ivp_raw = [1.0 / max(cov[i][i], 1e-10) for i in indices]
    total = sum(ivp_raw)
    w = [v / total for v in ivp_raw]
    var = 0.0
    for a_idx, i in enumerate(indices):
        for b_idx, j in enumerate(indices):
            var += w[a_idx] * w[b_idx] * cov[i][j]
    return max(var, 1e-12)


class BloombergDeepIntelligence:
    """Orchestrates the 5 institutional engines running behind the Jervis Terminal."""

    def __init__(
        self,
        *,
        market_hub: MarketDataHub,
        news_wire: TerminalNewsWire,
    ) -> None:
        self.market_hub = market_hub
        self.news_wire = news_wire

    # ------------------------------------------------------------------ 1. Macro Regime, Yield Curves & FX Carry
    def compute_macro_and_carry(self) -> dict[str, Any]:
        us10 = self.market_hub.get_quote("US10Y")
        us2 = self.market_hub.get_quote("US2Y")
        ke91 = self.market_hub.get_quote("KE_TB91")
        ke364 = self.market_hub.get_quote("KE_TB364")
        ke_cbr = self.market_hub.get_quote("KE_CBR")

        us_slope = (us10.price - us2.price) if (us10 and us2) else 0.06
        ke_slope = (ke364.price - ke91.price) if (ke364 and ke91) else 1.10
        cbr_val = ke_cbr.price if ke_cbr else 8.75
        ke_infl = float(self.market_hub._cbk_macro.get("inflation_yoy_pct", 7.60))
        ke_real_rate = cbr_val - ke_infl

        # Compute Risk-On / Risk-Off composite score in [-100, +100]
        def _chg(sym: str) -> float:
            q = self.market_hub.get_quote(sym)
            return q.change_pct if q is not None else 0.0

        risk_raw = (
            _chg("NAS100") * 18.0
            + _chg("SPX500") * 20.0
            + _chg("BTCUSDT") * 6.0
            + _chg("NASI") * 12.0
            - _chg("DXY") * 18.0
            - _chg("XAUUSD") * 6.0
        )
        risk_score = max(-100.0, min(100.0, risk_raw))
        posture = (
            "RISK_ON"
            if risk_score >= 15.0
            else ("RISK_OFF" if risk_score <= -15.0 else "BALANCED_NEUTRAL")
        )

        # FX Carry Matrix (base policy rate - quote policy rate)
        fx_quotes = self.market_hub.list_quotes(market=MarketSegment.FOREX)
        carry_rows: list[dict[str, Any]] = []
        for q in fx_quotes:
            if len(q.symbol) == 6:
                base, quote = q.symbol[:3], q.symbol[3:]
                r_base = POLICY_RATES_PCT.get(base, 3.0)
                r_quote = POLICY_RATES_PCT.get(quote, 3.0)
                diff = r_base - r_quote
                carry_rows.append(
                    {
                        "pair": q.symbol,
                        "price": round(q.price, q.digits),
                        "change_pct": round(q.change_pct, 2),
                        "base_rate_pct": r_base,
                        "quote_rate_pct": r_quote,
                        "carry_spread_pct": round(diff, 2),
                        "favored_direction": "LONG" if diff > 0.25 else ("SHORT" if diff < -0.25 else "NEUTRAL"),
                    }
                )
        carry_rows.sort(key=lambda r: abs(float(r["carry_spread_pct"])), reverse=True)

        us10_val = round(us10.price, 2) if us10 else 4.28
        return {
            "risk_score": round(risk_score, 1),
            "risk_regime": posture,
            "us_2s10s_spread_bps": round(us_slope * 100.0, 1),
            "us_curve_regime": "INVERTED" if us_slope < 0.0 else "NORMAL",
            "us10y_pct": us10_val,
            "cbk_cbr_pct": round(cbr_val, 2),
            "cbk_real_rate_pct": round(ke_real_rate, 2),
            "kenya_tbill_slope_bps": round(ke_slope * 100.0, 1),
            "regime_detail": {
                "score": round(risk_score, 1),
                "posture": posture,
                "us_2s10s_slope_bps": round(us_slope * 100.0, 1),
                "us_curve_inverted": us_slope < 0.0,
                "kenya_tbill_slope_bps": round(ke_slope * 100.0, 1),
                "kenya_real_cbr_pct": round(ke_real_rate, 2),
            },
            "central_bank_rates": dict(POLICY_RATES_PCT),
            "fx_carry_rankings": carry_rows,
            "updated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ 2. MAC3 / SPLC Shock Propagation Graph
    def list_contagion_scenarios(self) -> list[dict[str, Any]]:
        return [
            {
                "shock_id": sid,
                "label": lbl,
                "description": desc,
                "affected_count": len(edges),
            }
            for sid, (lbl, desc, edges) in _CONTAGION_SHOCKS.items()
        ]

    def simulate_contagion_shock(
        self,
        shock_id: str,
        *,
        magnitude: float = 1.0,
        open_positions: Sequence[Position] = (),
        holdings: Sequence[PortfolioHolding] = (),
    ) -> dict[str, Any]:
        """Propagate a macro shock across global FX, Crypto & NSE Kenya and compute exact portfolio impact."""
        key = shock_id.upper().strip()
        if key not in _CONTAGION_SHOCKS:
            raise KeyError(f"Unknown contagion shock '{shock_id}'")
        label, desc, edges = _CONTAGION_SHOCKS[key]
        scale = max(0.25, min(3.0, magnitude))
        usdkes = self.market_hub.usdkes_rate()

        shock_map: dict[str, float] = {}
        impacts: list[dict[str, Any]] = []
        for sym, base_pct, channel in edges:
            adj_pct = round(base_pct * scale, 2)
            shock_map[sym] = adj_pct
            q = self.market_hub.get_quote(sym)
            cur_px = q.price if q is not None else 0.0
            proj_px = round(cur_px * (1.0 + adj_pct / 100.0), q.digits if q else 2) if cur_px > 0 else 0.0
            impacts.append(
                {
                    "symbol": sym,
                    "market": q.market.value if q is not None else "MACRO",
                    "shock_pct": adj_pct,
                    "current_price": cur_px,
                    "projected_price": proj_px,
                    "transmission_channel": channel,
                }
            )

        # Compute direct USD & KES P&L impact on live open bot positions + personal holdings
        bot_impact_usd = 0.0
        for p in open_positions:
            pct = shock_map.get(p.canonical_symbol, 0.0)
            if abs(pct) > 1e-6:
                bot_impact_usd += p.notional_usd * (pct / 100.0) * p.direction.sign

        personal_impact_usd = 0.0
        for h in holdings:
            q = self.market_hub.get_quote(h.symbol)
            px = 1.0 if h.market is MarketSegment.RATES else (q.price if q is not None else h.avg_cost)
            val_usd = (h.quantity * px) * ((1.0 / usdkes) if h.currency == "KES" else 1.0)
            pct = shock_map.get(h.symbol, shock_map.get("NASI", 0.0) if h.market is MarketSegment.NSE_KENYA else 0.0)
            # Also include KES FX translation shock for KES-denominated holdings
            fx_pct = -shock_map.get("USDKES", 0.0) if h.currency == "KES" else 0.0
            personal_impact_usd += val_usd * ((pct + fx_pct) / 100.0)

        total_impact_usd = bot_impact_usd + personal_impact_usd
        return {
            "shock_id": key,
            "label": label,
            "description": desc,
            "magnitude": scale,
            "asset_impacts": impacts,
            "portfolio_impact": {
                "open_bots_impact_usd": round(bot_impact_usd, 2),
                "personal_holdings_impact_usd": round(personal_impact_usd, 2),
                "total_impact_usd": round(total_impact_usd, 2),
                "total_impact_kes": round(total_impact_usd * usdkes, 2),
            },
            "simulated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ 3. Garman-Klass Volatility Cones (BVOL / HVG)
    def compute_volatility_cones(
        self, symbols: Sequence[str] | None = None
    ) -> list[dict[str, Any]]:
        target_syms = list(
            symbols
            or (
                "EURUSD",
                "GBPUSD",
                "USDJPY",
                "XAUUSD",
                "NAS100",
                "BTCUSDT",
                "ETHUSDT",
                "SOLUSDT",
                "SCOM",
                "EQTY",
                "KCB",
                "EABL",
            )
        )
        out: list[dict[str, Any]] = []
        for sym in target_syms:
            q = self.market_hub.get_quote(sym)
            bars = self.market_hub.get_historical_bars(sym, count=64)
            if q is None or len(bars) < 25:
                continue
            vol_10 = _garman_klass_vol(bars[-10:])
            vol_20 = _garman_klass_vol(bars[-20:])
            vol_40 = _garman_klass_vol(bars[-40:])
            vol_60 = _garman_klass_vol(bars[-60:])

            # Rolling 10-bar vol history for percentile rank
            rolling_vols = [
                _garman_klass_vol(bars[i - 10 : i]) for i in range(10, len(bars) + 1)
            ]
            below = sum(1 for v in rolling_vols if v <= vol_10)
            pct_rank = (below / len(rolling_vols)) * 100.0 if rolling_vols else 50.0

            closes = [float(b["close"]) for b in bars[-20:]]
            mean_c = sum(closes) / len(closes)
            std_c = math.sqrt(sum((x - mean_c) ** 2 for x in closes) / max(1, len(closes) - 1))
            z_score = ((closes[-1] - mean_c) / std_c) if std_c > 1e-12 else 0.0

            regime = (
                "SQUEEZE_COMPRESSION"
                if pct_rank <= 18.0
                else ("VOL_EXPANSION" if pct_rank >= 82.0 else "NORMAL")
            )
            out.append(
                {
                    "symbol": sym,
                    "market": q.market.value,
                    "vol_10_pct": round(vol_10, 2),
                    "vol_20_pct": round(vol_20, 2),
                    "vol_40_pct": round(vol_40, 2),
                    "vol_60_pct": round(vol_60, 2),
                    "percentile_rank": round(pct_rank, 1),
                    "price_z_score": round(z_score, 2),
                    "squeeze_active": pct_rank <= 18.0,
                    "vol_regime": regime,
                }
            )
        return out

    # ------------------------------------------------------------------ 4. Hierarchical Risk Parity (HRP) & MCTR
    def compute_hrp_and_mctr(
        self, symbols: Sequence[str] | None = None
    ) -> dict[str, Any]:
        """Compute Lopez de Prado Hierarchical Risk Parity weights & Marginal Contribution to Risk."""
        target = [
            s.upper()
            for s in (
                symbols
                or ("EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "NAS100", "BTCUSDT", "SCOM", "EQTY", "KCB")
            )
        ]
        series_map: dict[str, list[float]] = {}
        for s in target:
            rets = _log_returns(self.market_hub.get_historical_bars(s, count=64))
            if len(rets) >= 10:
                series_map[s] = rets

        syms, cov, corr = _cov_and_corr(series_map)
        n = len(syms)
        if n == 0:
            return {"allocations": [], "avg_pairwise_correlation": 0.0, "contagion_warning": False}

        # Step 1-2: Hierarchical clustering leaf order
        order = _hrp_quasi_diag_order(corr)

        # Step 3: Recursive Bisection HRP Weights
        weights = {idx: 1.0 for idx in order}
        queue: list[list[int]] = [order]
        while queue:
            cluster = queue.pop(0)
            if len(cluster) <= 1:
                continue
            mid = len(cluster) // 2
            left = cluster[:mid]
            right = cluster[mid:]
            v_left = _cluster_variance(cov, left)
            v_right = _cluster_variance(cov, right)
            alpha = 1.0 - v_left / (v_left + v_right)
            for idx in left:
                weights[idx] *= alpha
            for idx in right:
                weights[idx] *= 1.0 - alpha
            queue.append(left)
            queue.append(right)

        w_vec = [weights[i] for i in range(n)]
        # Compute portfolio variance & MCTR = (Cov * w)_i / sigma_p
        cov_w = [sum(cov[i][j] * w_vec[j] for j in range(n)) for i in range(n)]
        port_var = max(1e-12, sum(w_vec[i] * cov_w[i] for i in range(n)))
        port_vol = math.sqrt(port_var)

        allocations: list[dict[str, Any]] = []
        for i, sym in enumerate(syms):
            mctr = cov_w[i] / port_vol
            risk_contrib_pct = ((w_vec[i] * mctr) / port_vol) * 100.0
            ann_vol_pct = math.sqrt(max(cov[i][i], 0.0) * 252.0 * 6.0) * 100.0
            allocations.append(
                {
                    "symbol": sym,
                    "hrp_weight_pct": round(w_vec[i] * 100.0, 2),
                    "mctr_bps": round(mctr * 10_000.0, 2),
                    "risk_contribution_pct": round(risk_contrib_pct, 2),
                    "annualized_vol_pct": round(ann_vol_pct, 2),
                }
            )
        allocations.sort(key=lambda r: float(r["hrp_weight_pct"]), reverse=True)

        # Average pairwise correlation (systemic contagion barometer)
        pair_corrs = [corr[i][j] for i in range(n) for j in range(i + 1, n)]
        avg_corr = (sum(abs(c) for c in pair_corrs) / len(pair_corrs)) if pair_corrs else 0.0

        return {
            "portfolio_annualized_vol_pct": round(port_vol * math.sqrt(252.0 * 6.0) * 100.0, 2),
            "avg_pairwise_correlation": round(avg_corr, 3),
            "contagion_warning": avg_corr >= 0.50,
            "cluster_order": [syms[i] for i in order],
            "allocations": allocations,
            "updated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ 5. Cross-Asset Alpha & Anomaly Scanner
    def scan_institutional_signals(self) -> dict[str, Any]:
        """Continuously detect vol squeezes, carry-trend setups, NSE value/yield gems & NLP sentiment."""
        macro = self.compute_macro_and_carry()
        cones = self.compute_volatility_cones()
        hrp = self.compute_hrp_and_mctr()
        signals: list[dict[str, Any]] = []

        # 1. Volatility Squeeze Breakout Alerts
        for c in cones:
            if c["squeeze_active"]:
                signals.append(
                    {
                        "type": "VOL_SQUEEZE_IMMINENT",
                        "symbol": c["symbol"],
                        "market": c["market"],
                        "conviction": "HIGH",
                        "detail": (
                            f"{c['symbol']} Garman-Klass vol compressed to {c['percentile_rank']}th percentile "
                            f"({c['vol_10_pct']}% vs {c['vol_60_pct']}% 60-bar baseline) — breakout expansion imminent."
                        ),
                    }
                )
            elif abs(float(c["price_z_score"])) >= 2.0:
                side = "OVERBOUGHT" if float(c["price_z_score"]) > 0 else "OVERSOLD"
                signals.append(
                    {
                        "type": f"STATISTICAL_{side}",
                        "symbol": c["symbol"],
                        "market": c["market"],
                        "conviction": "MEDIUM",
                        "detail": f"{c['symbol']} stretched to {c['price_z_score']:+.2f} sigma from 20-bar mean.",
                    }
                )

        # 2. FX Carry + Momentum Alignment
        for row in macro["fx_carry_rankings"][:4]:
            spread = float(row["carry_spread_pct"])
            chg = float(row["change_pct"])
            if abs(spread) >= 1.5 and ((spread > 0 and chg > 0) or (spread < 0 and chg < 0)):
                signals.append(
                    {
                        "type": "CARRY_TREND_ALIGNED",
                        "symbol": row["pair"],
                        "market": "FOREX",
                        "conviction": "HIGH",
                        "detail": (
                            f"{row['pair']} positive carry ({spread:+.2f}%) aligned with directional flow "
                            f"({chg:+.2f}%) — favors {row['favored_direction']}."
                        ),
                    }
                )

        # 3. NSE Kenya Deep-Value & High-Dividend Institutional Screening
        for q in self.market_hub.list_quotes(market=MarketSegment.NSE_KENYA):
            if (
                q.sector != "Index"
                and q.dividend_yield_pct is not None
                and q.pe_ratio is not None
                and q.dividend_yield_pct >= 9.0
                and q.pe_ratio <= 5.5
            ):
                signals.append(
                    {
                        "type": "NSE_HIGH_YIELD_VALUE",
                        "symbol": q.symbol,
                        "market": "NSE_KENYA",
                        "conviction": "HIGH",
                        "detail": (
                            f"{q.symbol} ({q.name}) yields {q.dividend_yield_pct:.2f}% at P/E {q.pe_ratio:.1f}x "
                            f"(beats CBK 91-day T-Bill {self.market_hub._cbk_macro['tbill_91d_pct']}%)."
                        ),
                    }
                )

        # 4. Cross-Asset Gold vs DXY Structural Divergence
        gold = self.market_hub.get_quote("XAUUSD")
        dxy = self.market_hub.get_quote("DXY")
        if gold and dxy and gold.change_pct > 0.4 and dxy.change_pct > 0.25:
            signals.append(
                {
                    "type": "CROSS_ASSET_DIVERGENCE",
                    "symbol": "XAUUSD/DXY",
                    "market": "MACRO",
                    "conviction": "HIGH",
                    "detail": (
                        f"Gold (+{gold.change_pct:.2f}%) and DXY (+{dxy.change_pct:.2f}%) rallying together — "
                        "classic sovereign safe-haven demand signal."
                    ),
                }
            )

        # 5. Systemic Contagion Warning
        if hrp["contagion_warning"]:
            signals.append(
                {
                    "type": "SYSTEMIC_CONTAGION_ALERT",
                    "symbol": "PORTFOLIO",
                    "market": "MACRO",
                    "conviction": "HIGH",
                    "detail": (
                        f"Cross-asset average correlation spiked to {hrp['avg_pairwise_correlation']} (>= 0.50) — "
                        "diversification thinning across markets."
                    ),
                }
            )

        # 6. News NLP Sentiment Pulse by Market
        headlines = self.news_wire.query(limit=60)
        sentiment_pulse: dict[str, dict[str, Any]] = {}
        for cat in ("FOREX", "CRYPTO", "NSE_KENYA", "MACRO"):
            cat_h = [h for h in headlines if h["category"] == cat]
            bull = sum(1 for h in cat_h if h["sentiment"] == "BULLISH")
            bear = sum(1 for h in cat_h if h["sentiment"] == "BEARISH")
            score = ((bull - bear) / len(cat_h)) if cat_h else 0.0
            sentiment_pulse[cat] = {
                "articles": len(cat_h),
                "bullish": bull,
                "bearish": bear,
                "score": round(score, 2),
                "bias": "BULLISH" if score > 0.15 else ("BEARISH" if score < -0.15 else "NEUTRAL"),
            }

        return {
            "macro_and_carry": macro,
            "volatility_cones": cones,
            "hrp_and_mctr": hrp,
            "signals": signals[:14],
            "news_sentiment_pulse": sentiment_pulse,
            "contagion_scenarios": self.list_contagion_scenarios(),
            "generated_at": utc_now_iso(),
        }
