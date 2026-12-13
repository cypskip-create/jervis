"""Institutional Bloomberg PORT & CORR Equivalent — Multi-Asset Portfolio Risk, VaR & Attribution.

Unifies:
  - Live Autonomous Trading Bot Equity & Active Positions (MT5 / Crypto / Equities)
  - Long-Term Personal Holdings (Kenyan NSE Stocks, Kenya T-Bills/MMFs, Spot Crypto, Cash)

Computes:
  - Dual-Currency Net Worth & P&L in BOTH USD and KES (using live USD/KES)
  - Asset-Class & Sector Allocation Weights + Projected Annual Dividend/Yield Income
  - Parametric & Historical 95% / 99% VaR & CVaR (Expected Shortfall)
  - Cross-Asset Pearson Correlation Matrix (CORR)
  - Multi-Factor Stress Testing (USD Surge, Crypto Crash, NSE Pullback, Global Risk-Off)
  - Deterministic Portfolio Commentary (PORT AI Commentary equivalent)
"""

from __future__ import annotations

import math
import threading
from collections.abc import Sequence
from typing import Any

import numpy as np

from ..domain.models import AccountState, Position, utc_now_iso
from ..lab.quant_math import analyze_shrinkage_pca_var
from .market_hub import MarketDataHub
from .models import MarketSegment, PortfolioHolding


_LEGACY_DEMO_HOLDING_IDS: frozenset[str] = frozenset(
    {"hld_nse_scom", "hld_nse_eqty", "hld_nse_kcb", "hld_ke_tbill", "hld_btc_spot"}
)


def default_personal_holdings() -> list[PortfolioHolding]:
    """Start with zero fake/demo holdings — portfolio reflects live MT5 + user-added real holdings only."""
    return []


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float:
    n = min(len(xs), len(ys))
    if n < 5:
        return 0.0
    x = xs[-n:]
    y = ys[-n:]
    mx = sum(x) / n
    my = sum(y) / n
    num = sum((x[i] - mx) * (y[i] - my) for i in range(n))
    dx = math.sqrt(sum((v - mx) ** 2 for v in x))
    dy = math.sqrt(sum((v - my) ** 2 for v in y))
    if dx * dy <= 1e-12:
        return 0.0
    return max(-1.0, min(1.0, num / (dx * dy)))


def _log_returns(bars: Sequence[dict[str, float]]) -> list[float]:
    closes = [float(b["close"]) for b in bars if float(b.get("close", 0.0)) > 0]
    if len(closes) < 3:
        return []
    return [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]


class PortfolioAnalyticsEngine:
    """Institutional PORT + CORR engine uniting Autonomous Bots & Personal Holdings in USD & KES."""

    def __init__(
        self,
        *,
        market_hub: MarketDataHub,
        initial_holdings: Sequence[PortfolioHolding] | None = None,
    ) -> None:
        self.market_hub = market_hub
        self._lock = threading.RLock()
        items = list(initial_holdings) if initial_holdings is not None else default_personal_holdings()
        self._holdings: dict[str, PortfolioHolding] = {h.holding_id: h for h in items}

    def list_holdings(self) -> list[PortfolioHolding]:
        with self._lock:
            return list(self._holdings.values())

    def upsert_holding(self, holding: PortfolioHolding) -> PortfolioHolding:
        with self._lock:
            self._holdings[holding.holding_id] = holding
            return holding

    def delete_holding(self, holding_id: str) -> bool:
        with self._lock:
            return self._holdings.pop(holding_id, None) is not None

    def export_holdings(self) -> list[dict[str, Any]]:
        with self._lock:
            return [h.to_dict() for h in self._holdings.values()]

    def load_holdings(self, raw: Any) -> None:
        if not isinstance(raw, list):
            return
        with self._lock:
            loaded = [
                PortfolioHolding.from_dict(x)
                for x in raw
                if isinstance(x, dict)
                and "symbol" in x
                and str(x.get("holding_id", "")) not in _LEGACY_DEMO_HOLDING_IDS
            ]
            self._holdings = {h.holding_id: h for h in loaded}

    def compute_correlation_matrix(
        self,
        symbols: Sequence[str] | None = None,
        *,
        bars_count: int = 60,
        portfolio_value: float = 10000.0,
    ) -> dict[str, Any]:
        """Cross-asset Pearson correlation + Ledoit-Wolf shrinkage covariance, PCA factors & VaR/ES."""
        syms = [
            s.upper().strip()
            for s in (
                symbols
                or ("EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "NAS100", "BTCUSDT", "ETHUSDT", "SCOM", "EQTY")
            )
        ]
        returns_by_sym: dict[str, list[float]] = {}
        for s in syms:
            bars = self.market_hub.get_historical_bars(s, count=bars_count)
            returns_by_sym[s] = _log_returns(bars)

        matrix: dict[str, dict[str, float]] = {}
        high_corr_pairs: list[dict[str, Any]] = []
        for i, s1 in enumerate(syms):
            matrix[s1] = {}
            for j, s2 in enumerate(syms):
                corr = 1.0 if i == j else round(_pearson(returns_by_sym[s1], returns_by_sym[s2]), 3)
                matrix[s1][s2] = corr
                if j > i and abs(corr) >= 0.65:
                    high_corr_pairs.append({"pair": f"{s1}/{s2}", "correlation": corr})

        high_corr_pairs.sort(key=lambda x: abs(float(x["correlation"])), reverse=True)

        # Ledoit-Wolf shrinkage covariance + PCA factor decomposition + Parametric VaR/ES
        valid_syms = [s for s in syms if len(returns_by_sym[s]) >= 12]
        quant_risk: dict[str, Any] = {"available": False}
        if len(valid_syms) >= 2:
            min_len = min(len(returns_by_sym[s]) for s in valid_syms)
            ret_mat = np.column_stack([np.asarray(returns_by_sym[s][-min_len:], dtype=float) for s in valid_syms])
            quant_risk = analyze_shrinkage_pca_var(
                valid_syms,
                ret_mat,
                portfolio_value=max(100.0, float(portfolio_value)),
                periods_per_year=252.0,
            )
            quant_risk["symbols"] = valid_syms

        return {
            "symbols": syms,
            "matrix": matrix,
            "high_correlation_alerts": high_corr_pairs[:8],
            "quant_risk": quant_risk,
            "updated_at": utc_now_iso(),
        }

    def evaluate_portfolio(
        self,
        *,
        trading_account: AccountState,
        open_positions: Sequence[Position],
        closed_trades: Sequence[dict[str, Any]] = (),
    ) -> dict[str, Any]:
        """Compute full Bloomberg PORT snapshot across Personal Holdings + Autonomous Trading Bots."""
        usdkes = self.market_hub.usdkes_rate()
        holdings = self.list_holdings()

        enriched_rows: list[dict[str, Any]] = []
        by_market: dict[str, float] = {}
        by_sector: dict[str, float] = {}
        personal_value_usd = 0.0
        personal_cost_usd = 0.0
        projected_annual_income_usd = 0.0

        # 1. Active Autonomous Trading Desk Equity (Forex / Gold / NASDAQ / Crypto / Equities)
        bot_equity_usd = max(0.0, trading_account.equity)
        by_market["AUTONOMOUS_TRADING_DESK"] = bot_equity_usd
        by_sector["Systematic Trading Bots"] = bot_equity_usd

        # 2. Personal Long-Term Holdings (NSE Kenya, T-Bills, Spot Crypto, etc.)
        for h in holdings:
            q = self.market_hub.get_quote(h.symbol)
            # Fixed-income T-Bill priced at par 1.0 KES per unit face value
            if h.market is MarketSegment.RATES:
                live_px = 1.0
            else:
                live_px = q.price if q is not None else h.avg_cost

            mkt_val_native = h.quantity * live_px
            cost_native = h.quantity * h.avg_cost
            unreal_native = mkt_val_native - cost_native
            unreal_pct = (unreal_native / cost_native * 100.0) if cost_native > 1e-6 else 0.0

            fx_to_usd = (1.0 / usdkes) if h.currency == "KES" else 1.0
            mkt_val_usd = mkt_val_native * fx_to_usd
            cost_usd = cost_native * fx_to_usd
            unreal_usd = unreal_native * fx_to_usd
            ann_income_usd = mkt_val_usd * (h.annual_yield_pct / 100.0)

            personal_value_usd += mkt_val_usd
            personal_cost_usd += cost_usd
            projected_annual_income_usd += ann_income_usd

            by_market[h.market.value] = by_market.get(h.market.value, 0.0) + mkt_val_usd
            by_sector[h.sector] = by_sector.get(h.sector, 0.0) + mkt_val_usd

            enriched_rows.append(
                {
                    **h.to_dict(),
                    "live_price": round(live_px, 4),
                    "market_value_native": round(mkt_val_native, 2),
                    "market_value_usd": round(mkt_val_usd, 2),
                    "market_value_kes": round(mkt_val_usd * usdkes, 2),
                    "unrealized_pnl_usd": round(unreal_usd, 2),
                    "unrealized_pnl_pct": round(unreal_pct, 2),
                    "annual_income_usd": round(ann_income_usd, 2),
                    "annual_income_kes": round(ann_income_usd * usdkes, 2),
                }
            )

        total_nav_usd = bot_equity_usd + personal_value_usd
        total_nav_kes = total_nav_usd * usdkes
        safe_nav = max(total_nav_usd, 1.0)

        for row in enriched_rows:
            row["weight_pct"] = round((float(row["market_value_usd"]) / safe_nav) * 100.0, 2)

        market_allocation = [
            {
                "market": m,
                "value_usd": round(val, 2),
                "value_kes": round(val * usdkes, 2),
                "weight_pct": round((val / safe_nav) * 100.0, 2),
            }
            for m, val in sorted(by_market.items(), key=lambda kv: kv[1], reverse=True)
        ]
        sector_allocation = [
            {
                "sector": sec,
                "value_usd": round(val, 2),
                "weight_pct": round((val / safe_nav) * 100.0, 2),
            }
            for sec, val in sorted(by_sector.items(), key=lambda kv: kv[1], reverse=True)
        ]

        # 3. Parametric + Historical 1-Day VaR (95% & 99%) and CVaR (Expected Shortfall)
        # Daily volatility assumptions per market class
        vol_map = {
            "AUTONOMOUS_TRADING_DESK": 0.0085,
            "NSE_KENYA": 0.0115,
            "CRYPTO": 0.0420,
            "RATES": 0.0010,
            "FOREX": 0.0065,
            "INDICES": 0.0125,
            "COMMODITIES": 0.0135,
        }
        # Conservative root-sum-of-squares + 0.25 cross-market correlation factor
        var_sq = 0.0
        for m, val in by_market.items():
            sig = val * vol_map.get(m, 0.012)
            var_sq += sig * sig
        # Add cross-asset covariance buffer
        port_daily_std_usd = math.sqrt(var_sq) * 1.12
        # Add active open position risk contribution
        active_pos_risk_usd = sum(max(0.0, p.risk_usd) for p in open_positions)
        effective_std = math.sqrt(port_daily_std_usd**2 + (active_pos_risk_usd * 0.6) ** 2)

        var_95_usd = 1.6449 * effective_std
        var_99_usd = 2.3263 * effective_std
        cvar_95_usd = 2.0627 * effective_std
        cvar_99_usd = 2.6652 * effective_std

        # Ledoit-Wolf shrinkage + PCA factor risk & volatility drag snapshot
        corr_quant = self.compute_correlation_matrix(bars_count=60, portfolio_value=safe_nav).get("quant_risk", {})

        # Historical VaR from closed bot trades if >= 10 trades exist
        hist_var_95_usd = var_95_usd
        if len(closed_trades) >= 10:
            pnls = sorted(float(t.get("net_pnl", 0.0)) for t in closed_trades)
            idx_5 = max(0, int(len(pnls) * 0.05))
            hist_var_95_usd = max(abs(min(0.0, pnls[idx_5])), var_95_usd * 0.5)

        # 4. Institutional Multi-Factor Stress Testing
        nse_val = by_market.get("NSE_KENYA", 0.0)
        crypto_val = by_market.get("CRYPTO", 0.0)
        rates_val = by_market.get("RATES", 0.0)
        open_notional = sum(p.notional_usd for p in open_positions)

        stress_scenarios = [
            {
                "scenario": "USD Surge (+5%) & KES Depreciation (-6%)",
                "impact_usd": round(-nse_val * 0.06 - rates_val * 0.06 - open_notional * 0.012, 2),
                "impact_kes": round((-nse_val * 0.06 - rates_val * 0.06 - open_notional * 0.012) * usdkes, 2),
                "impact_pct": round(
                    ((-nse_val * 0.06 - rates_val * 0.06 - open_notional * 0.012) / safe_nav) * 100.0,
                    2,
                ),
            },
            {
                "scenario": "Crypto Winter Flash Crash (-30%)",
                "impact_usd": round(-crypto_val * 0.30, 2),
                "impact_kes": round(-crypto_val * 0.30 * usdkes, 2),
                "impact_pct": round((-crypto_val * 0.30 / safe_nav) * 100.0, 2),
            },
            {
                "scenario": "NSE Kenya Equity Pullback (-15%)",
                "impact_usd": round(-nse_val * 0.15, 2),
                "impact_kes": round(-nse_val * 0.15 * usdkes, 2),
                "impact_pct": round((-nse_val * 0.15 / safe_nav) * 100.0, 2),
            },
            {
                "scenario": "Global Risk-Off Shock (Equities -10%, Crypto -20%, Bots Hit Daily Cap)",
                "impact_usd": round(
                    -nse_val * 0.10 - crypto_val * 0.20 - bot_equity_usd * 0.025, 2
                ),
                "impact_kes": round(
                    (-nse_val * 0.10 - crypto_val * 0.20 - bot_equity_usd * 0.025) * usdkes, 2
                ),
                "impact_pct": round(
                    ((-nse_val * 0.10 - crypto_val * 0.20 - bot_equity_usd * 0.025) / safe_nav) * 100.0,
                    2,
                ),
            },
        ]

        # 5. Deterministic Portfolio Commentary (Bloomberg PORT AI Commentary equivalent)
        top_mkt = market_allocation[0] if market_allocation else {"market": "CASH", "weight_pct": 100.0}
        if holdings:
            commentary = (
                f"Unified Net Worth stands at ${total_nav_usd:,.2f} (KES {total_nav_kes:,.0f} @ {usdkes:.2f}). "
                f"Largest allocation is {top_mkt['market']} ({top_mkt['weight_pct']}%), with "
                f"${personal_value_usd:,.2f} across {len(holdings)} live personal holding(s) "
                f"generating an estimated ${projected_annual_income_usd:,.2f}/yr "
                f"(KES {projected_annual_income_usd * usdkes:,.0f}/yr) in passive dividend & bond yield. "
                f"1-Day 95% Parametric VaR is ${var_95_usd:,.2f} ({(var_95_usd / safe_nav) * 100:.2f}% of NAV)."
            )
        else:
            commentary = (
                f"Live MT5 Autonomous Trading Desk Equity stands at ${bot_equity_usd:,.2f} "
                f"(KES {total_nav_kes:,.0f} @ {usdkes:.2f}). No personal holdings added yet — "
                f"use + Add Holding to track real equities, bonds, or spot crypto alongside your live MT5 account. "
                f"1-Day 95% Parametric VaR is ${var_95_usd:,.2f} ({(var_95_usd / safe_nav) * 100:.2f}% of NAV)."
            )

        return {
            "summary": {
                "total_nav_usd": round(total_nav_usd, 2),
                "total_nav_kes": round(total_nav_kes, 2),
                "bot_equity_usd": round(bot_equity_usd, 2),
                "bot_equity_kes": round(bot_equity_usd * usdkes, 2),
                "personal_holdings_usd": round(personal_value_usd, 2),
                "personal_holdings_kes": round(personal_value_usd * usdkes, 2),
                "personal_unrealized_usd": round(personal_value_usd - personal_cost_usd, 2),
                "projected_annual_income_usd": round(projected_annual_income_usd, 2),
                "projected_annual_income_kes": round(projected_annual_income_usd * usdkes, 2),
                "usdkes_rate": round(usdkes, 2),
            },
            "risk_metrics": {
                "var_95_1d_usd": round(var_95_usd, 2),
                "var_95_1d_pct": round((var_95_usd / safe_nav) * 100.0, 2),
                "var_99_1d_usd": round(var_99_usd, 2),
                "cvar_95_1d_usd": round(cvar_95_usd, 2),
                "es_99_1d_usd": round(cvar_99_usd, 2),
                "hist_var_95_usd": round(hist_var_95_usd, 2),
                "active_open_risk_usd": round(active_pos_risk_usd, 2),
                "shrinkage_delta": corr_quant.get("shrinkage_delta"),
                "condition_number_raw": corr_quant.get("condition_number_raw"),
                "condition_number_shrunk": corr_quant.get("condition_number_shrunk"),
                "pc1_dominance_pct": corr_quant.get("pc1_dominance_pct"),
                "vol_drag_growth_ann_pct": corr_quant.get("vol_drag_growth_ann_pct"),
                "pca_factors": corr_quant.get("pca_factors", []),
            },
            "market_allocation": market_allocation,
            "sector_allocation": sector_allocation,
            "holdings": enriched_rows,
            "stress_tests": stress_scenarios,
            "commentary": commentary,
            "evaluated_at": utc_now_iso(),
        }
