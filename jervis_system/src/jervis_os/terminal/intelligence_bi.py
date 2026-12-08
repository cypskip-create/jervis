"""Institutional Research Intelligence (BI <GO>), Economics (BECO/WIRP/WB),
and Rules-Based Multi-Asset Thematic Indices (INDX / BNEF).

Models:
  - Bloomberg Intelligence (BI <GO>): Category tree, numbered research briefs with timestamps,
    spotlight chart series, and scenario sensitivity tables
  - Bloomberg Economics (BECO / WIRP / WB): Central bank NLP hawkish-dovish sentiment
    (Fedspeak, ECBspeak, CBKspeak), World Interest Rate Probabilities, and Sovereign Yield Curves
  - Bloomberg Indices & BNEF (INDX): Live rules-based thematic composite benchmarks
"""

from __future__ import annotations

from typing import Any

from ..domain.models import utc_now_iso
from .deep_engines import POLICY_RATES_PCT
from .market_hub import MarketDataHub
from .models import MarketSegment
from .news_wire import TerminalNewsWire

_HAWKISH_WORDS = frozenset(
    {"hike", "tighten", "hawkish", "inflation", "higher", "elevated", "restrictive", "pressure", "surge"}
)
_DOVISH_WORDS = frozenset(
    {"cut", "ease", "dovish", "cooling", "slowdown", "disinflation", "support", "lower", "pause", "soft"}
)


class TerminalIntelligenceEngine:
    """Powers BI <GO>, BECO, WIRP, WB, and INDX/BNEF multi-asset research views."""

    def __init__(
        self,
        *,
        market_hub: MarketDataHub,
        news_wire: TerminalNewsWire,
    ) -> None:
        self.market_hub = market_hub
        self.news_wire = news_wire

    # ------------------------------------------------------------------ Central Bank NLP, WIRP & WB Curves
    def compute_economics_and_curves(self) -> dict[str, Any]:
        """Compute BECO central bank NLP sentiment, WIRP implied rate paths & WB sovereign curves."""
        headlines = self.news_wire.query(limit=80)

        def _cb_nlp(label: str, keywords: tuple[str, ...]) -> dict[str, Any]:
            matched = [
                h for h in headlines
                if any(k in str(h.get("title", "")).upper() for k in keywords)
            ]
            hawk = 0
            dove = 0
            for h in matched:
                words = {w.strip(".,:;!?()[]'\"") for w in str(h.get("title", "")).lower().split()}
                hawk += len(words & _HAWKISH_WORDS)
                dove += len(words & _DOVISH_WORDS)
            denom = max(1, hawk + dove)
            score = round((hawk - dove) / denom, 2) if matched else 0.0
            stance = "HAWKISH" if score >= 0.20 else ("DOVISH" if score <= -0.20 else "BALANCED")
            return {
                "index": label,
                "matched_articles": len(matched),
                "score": score,
                "stance": stance,
            }

        cb_nlp = [
            _cb_nlp("Fedspeak NLP", ("FED", "FOMC", "POWELL", "US CPI", "TREASURY", "DOLLAR")),
            _cb_nlp("ECBspeak NLP", ("ECB", "EURO", "LAGARDE", "EUROZONE")),
            _cb_nlp("CBKspeak NLP", ("CBK", "KENYA", "SHILLING", "T-BILL", "MPC", "CBR")),
        ]

        us3m = self.market_hub.get_quote("US3M")
        us2 = self.market_hub.get_quote("US2Y")
        us5 = self.market_hub.get_quote("US5Y")
        us10 = self.market_hub.get_quote("US10Y")
        us30 = self.market_hub.get_quote("US30Y")
        ca_pol = self.market_hub.get_quote("CA_POL")
        ca2 = self.market_hub.get_quote("CA2Y")
        ca3 = self.market_hub.get_quote("CA3Y")
        ca5 = self.market_hub.get_quote("CA5Y")
        ca7 = self.market_hub.get_quote("CA7Y")
        ca10 = self.market_hub.get_quote("CA10Y")
        ca30 = self.market_hub.get_quote("CA30Y")
        ca_rrb = self.market_hub.get_quote("CA_RRB")
        ke91 = self.market_hub.get_quote("KE_TB91")
        ke182 = self.market_hub.get_quote("KE_TB182")
        ke364 = self.market_hub.get_quote("KE_TB364")
        ke_cbr = self.market_hub.get_quote("KE_CBR")

        us3m_v = us3m.price if us3m else round(POLICY_RATES_PCT["USD"] - 0.08, 3)
        us2_v = us2.price if us2 else 4.18
        us5_v = us5.price if us5 else round((us2_v + 4.24) * 0.5, 3)
        us10_v = us10.price if us10 else 4.24
        us30_v = us30.price if us30 else round(us10_v + 0.34, 3)
        ca_pol_v = ca_pol.price if ca_pol else 2.50
        ca2_v = ca2.price if ca2 else 3.44
        ca3_v = ca3.price if ca3 else 3.52
        ca5_v = ca5.price if ca5 else 3.61
        ca7_v = ca7.price if ca7 else 3.68
        ca10_v = ca10.price if ca10 else 3.84
        ca30_v = ca30.price if ca30 else 4.18
        ca_rrb_v = ca_rrb.price if ca_rrb else 2.03
        ke91_v = ke91.price if ke91 else 8.75
        ke182_v = ke182.price if ke182 else 9.18
        ke364_v = ke364.price if ke364 else 9.85
        cbr_v = ke_cbr.price if ke_cbr else 8.75

        # Sovereign Yield Curves (WB) — Live Bank of Canada, US Treasury & Kenya CBK
        us_curve = [
            {"tenor": "3M", "yield_pct": round(us3m_v, 3)},
            {"tenor": "2Y", "yield_pct": round(us2_v, 3)},
            {"tenor": "5Y", "yield_pct": round(us5_v, 3)},
            {"tenor": "10Y", "yield_pct": round(us10_v, 3)},
            {"tenor": "30Y", "yield_pct": round(us30_v, 3)},
        ]
        canada_curve = [
            {"tenor": "BoC", "yield_pct": round(ca_pol_v, 3)},
            {"tenor": "2Y", "yield_pct": round(ca2_v, 3)},
            {"tenor": "3Y", "yield_pct": round(ca3_v, 3)},
            {"tenor": "5Y", "yield_pct": round(ca5_v, 3)},
            {"tenor": "7Y", "yield_pct": round(ca7_v, 3)},
            {"tenor": "10Y", "yield_pct": round(ca10_v, 3)},
            {"tenor": "30Y", "yield_pct": round(ca30_v, 3)},
            {"tenor": "RRB", "yield_pct": round(ca_rrb_v, 3)},
        ]
        kenya_curve = [
            {"tenor": "CBR", "yield_pct": round(cbr_v, 3)},
            {"tenor": "91D", "yield_pct": round(ke91_v, 3)},
            {"tenor": "182D", "yield_pct": round(ke182_v, 3)},
            {"tenor": "364D", "yield_pct": round(ke364_v, 3)},
            {"tenor": "5Y FXD", "yield_pct": round(ke364_v + 1.45, 3)},
            {"tenor": "10Y IFB", "yield_pct": round(ke364_v + 2.30, 3)},
        ]
        africa_sovereign = [
            {"tenor": "KE 10Y", "yield_pct": round(ke364_v + 2.30, 2)},
            {"tenor": "ZA 10Y", "yield_pct": 10.45},
            {"tenor": "NG 10Y", "yield_pct": 18.90},
            {"tenor": "EG 10Y", "yield_pct": 21.50},
            {"tenor": "MA 10Y", "yield_pct": 3.85},
            {"tenor": "UG 10Y", "yield_pct": 15.20},
        ]

        # World Interest Rate Probabilities (WIRP)
        fed_nlp = cb_nlp[0]["score"]
        ecb_nlp = cb_nlp[1]["score"]
        cbk_nlp = cb_nlp[2]["score"]
        wirp = [
            {
                "bank": "Federal Reserve (USD)",
                "current_rate_pct": POLICY_RATES_PCT["USD"],
                "next_meeting_bias": "HOLD" if abs(fed_nlp) < 0.25 else ("HIKE RISK" if fed_nlp > 0 else "CUT BIAS"),
                "prob_cut_pct": round(max(5.0, min(80.0, 34.0 - fed_nlp * 25.0)), 1),
                "prob_hold_pct": round(max(15.0, min(85.0, 58.0 - abs(fed_nlp) * 15.0)), 1),
                "prob_hike_pct": round(max(2.0, min(60.0, 8.0 + max(0.0, fed_nlp) * 28.0)), 1),
                "implied_6m_bps": round(-25.0 + fed_nlp * 35.0, 1),
            },
            {
                "bank": "European Central Bank (EUR)",
                "current_rate_pct": POLICY_RATES_PCT["EUR"],
                "next_meeting_bias": "CUT BIAS" if ecb_nlp <= 0 else "HOLD",
                "prob_cut_pct": round(max(10.0, min(85.0, 52.0 - ecb_nlp * 20.0)), 1),
                "prob_hold_pct": round(max(10.0, min(80.0, 44.0 + ecb_nlp * 15.0)), 1),
                "prob_hike_pct": round(max(1.0, 4.0 + max(0.0, ecb_nlp) * 12.0), 1),
                "implied_6m_bps": round(-50.0 + ecb_nlp * 25.0, 1),
            },
            {
                "bank": "Bank of England (GBP)",
                "current_rate_pct": POLICY_RATES_PCT["GBP"],
                "next_meeting_bias": "GRADUAL EASE",
                "prob_cut_pct": 42.0,
                "prob_hold_pct": 54.0,
                "prob_hike_pct": 4.0,
                "implied_6m_bps": -35.0,
            },
            {
                "bank": "Bank of Japan (JPY)",
                "current_rate_pct": POLICY_RATES_PCT["JPY"],
                "next_meeting_bias": "NORMALIZATION",
                "prob_cut_pct": 2.0,
                "prob_hold_pct": 63.0,
                "prob_hike_pct": 35.0,
                "implied_6m_bps": +20.0,
            },
            {
                "bank": "Bank of Canada (CAD)",
                "current_rate_pct": round(ca_pol_v, 2),
                "next_meeting_bias": "HOLD / DATA-DEP",
                "prob_cut_pct": 28.0,
                "prob_hold_pct": 64.0,
                "prob_hike_pct": 8.0,
                "implied_6m_bps": round((ca2_v - ca_pol_v) * 25.0, 1),
            },
            {
                "bank": "Central Bank of Kenya (KES)",
                "current_rate_pct": round(cbr_v, 2),
                "next_meeting_bias": "HOLD / DATA-DEP" if cbk_nlp >= -0.15 else "EASE BIAS",
                "prob_cut_pct": round(max(10.0, min(70.0, 32.0 - cbk_nlp * 20.0)), 1),
                "prob_hold_pct": round(max(20.0, min(80.0, 58.0)), 1),
                "prob_hike_pct": round(max(5.0, min(40.0, 10.0 + max(0.0, cbk_nlp) * 20.0)), 1),
                "implied_6m_bps": round(-25.0 + cbk_nlp * 40.0, 1),
            },
        ]

        for row in wirp:
            tot_p = float(row["prob_cut_pct"]) + float(row["prob_hold_pct"]) + float(row["prob_hike_pct"])
            if tot_p > 0:
                row["prob_cut_pct"] = round(float(row["prob_cut_pct"]) * 100.0 / tot_p, 1)
                row["prob_hike_pct"] = round(float(row["prob_hike_pct"]) * 100.0 / tot_p, 1)
                row["prob_hold_pct"] = round(max(0.0, 100.0 - row["prob_cut_pct"] - row["prob_hike_pct"]), 1)

        return {
            "central_bank_nlp": cb_nlp,
            "wirp": wirp,
            "yield_curves": {
                "kenya_sovereign": kenya_curve,
                "canada_sovereign": canada_curve,
                "africa_sovereign": africa_sovereign,
                "us_treasury": us_curve,
                "kenya_364d_91d_bps": round((ke364_v - ke91_v) * 100.0, 1),
                "africa_avg_10y_pct": round(sum(float(str(x["yield_pct"])) for x in africa_sovereign) / len(africa_sovereign), 2),
                "us_2s10s_bps": round((us10_v - us2_v) * 100.0, 1),
                "canada_2s10s_bps": round((ca10_v - ca2_v) * 100.0, 1),
                "canada_us_10y_spread_bps": round((ca10_v - us10_v) * 100.0, 1),
                "canada_breakeven_inflation_pct": round(max(0.0, ca30_v - ca_rrb_v), 2),
                "canada_source": self.market_hub._canada_macro.get("source", "bank_of_canada_valet"),
            },
            "updated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ Thematic Rules-Based Indices (INDX / BNEF)
    def compute_thematic_indices(self) -> dict[str, Any]:
        """Rules-based live composite indices inspired by Bloomberg Indices & BloombergNEF."""
        baskets: tuple[tuple[str, str, str, list[tuple[str, float]]], ...] = (
            (
                "JERVIS_FX5",
                "Jervis Core-5 FX & Gold Composite",
                "Autonomous Desk Benchmark",
                [("EURUSD", 0.20), ("GBPUSD", 0.20), ("USDJPY", 0.20), ("USDCAD", 0.20), ("XAUUSD", 0.20)],
            ),
            (
                "JERVIS_KE_BANK",
                "Kenya Tier-1 Banking Index",
                "NSE Kenya Financials",
                [("EQTY", 0.25), ("KCB", 0.22), ("COOP", 0.16), ("SCBK", 0.15), ("ABSA", 0.12), ("NCBA", 0.10)],
            ),
            (
                "JERVIS_TRANSITION",
                "Energy & Transition Commodities Basket (BNEF Theme)",
                "Commodities & Clean Power",
                [("XAUUSD", 0.25), ("XAGUSD", 0.20), ("WTI", 0.20), ("BRENT", 0.15), ("KEGN", 0.10), ("KPLC", 0.10)],
            ),
            (
                "JERVIS_DIGITAL5",
                "Digital Assets Large-Cap Index",
                "Crypto Benchmark",
                [("BTCUSDT", 0.45), ("ETHUSDT", 0.25), ("SOLUSDT", 0.15), ("BNBUSDT", 0.08), ("XRPUSDT", 0.07)],
            ),
            (
                "JERVIS_GLOBAL6040",
                "Global Multi-Asset Risk-Parity Composite",
                "Cross-Asset Benchmark",
                [("SPX500", 0.30), ("NAS100", 0.25), ("XAUUSD", 0.20), ("BTCUSDT", 0.10), ("NASI", 0.15)],
            ),
        )
        indices: list[dict[str, Any]] = []
        for code, name, theme, members in baskets:
            weighted_chg = 0.0
            total_w = 0.0
            constituents: list[dict[str, Any]] = []
            for sym, wt in members:
                q = self.market_hub.get_quote(sym)
                if q is None:
                    continue
                weighted_chg += q.change_pct * wt
                total_w += wt
                constituents.append(
                    {
                        "symbol": sym,
                        "weight_pct": round(wt * 100.0, 1),
                        "price": round(q.price, q.digits),
                        "change_pct": round(q.change_pct, 2),
                    }
                )
            day_chg = weighted_chg / total_w if total_w > 0 else 0.0
            level = round(1000.0 * (1.0 + day_chg / 100.0), 2)
            indices.append(
                {
                    "index_id": code,
                    "name": name,
                    "theme": theme,
                    "level": level,
                    "change_pct": round(day_chg, 2),
                    "rebalance": "Monthly Rules-Based",
                    "constituents": constituents,
                }
            )
        return {"indices": indices, "updated_at": utc_now_iso()}

    # ------------------------------------------------------------------ BI <GO> Research Workspace Snapshot
    def bi_dashboard(self, category: str = "ALL") -> dict[str, Any]:
        """Structured BI <GO> research workspace with category tree, numbered briefs & spotlight chart."""
        cat = category.upper().strip() or "ALL"
        econ = self.compute_economics_and_curves()
        indx = self.compute_thematic_indices()

        usdkes = self.market_hub.usdkes_rate()
        gold = self.market_hub.get_quote("XAUUSD")
        nas = self.market_hub.get_quote("NAS100")
        btc = self.market_hub.get_quote("BTCUSDT")
        scom = self.market_hub.get_quote("SCOM")
        nasi = self.market_hub.get_quote("NASI")
        us10 = self.market_hub.get_quote("US10Y")

        nse_stocks = [q for q in self.market_hub.list_quotes(market=MarketSegment.NSE_KENYA) if q.sector != "Index"]
        top_div = sorted(
            [q for q in nse_stocks if q.dividend_yield_pct is not None],
            key=lambda x: float(x.dividend_yield_pct or 0.0),
            reverse=True,
        )[:3]
        top_div_str = ", ".join(f"{q.symbol} ({q.dividend_yield_pct:.1f}%)" for q in top_div)

        now_hm = utc_now_iso()[11:16]
        all_briefs: list[dict[str, Any]] = [
            {
                "rank": 1,
                "category": "NSE_KENYA",
                "desk": "Kenya Equities & CBK",
                "time": now_hm,
                "headline": (
                    f"NSE Kenya Dividend Spreads Beat 91-Day T-Bill ({self.market_hub._cbk_macro['tbill_91d_pct']}%): "
                    f"Top Yields {top_div_str}"
                ),
                "ticker": "SCOM",
                "summary": (
                    f"NASI trades at {nasi.price if nasi else 231.74:.2f} with Safaricom at KES {scom.price if scom else 32.85:.2f}. "
                    f"USD/KES holds near {usdkes:.2f} while CBK CBR ({self.market_hub._cbk_macro['cbr_pct']}%) anchors positive real rates."
                ),
                "key_metric": f"CBK CBR {self.market_hub._cbk_macro['cbr_pct']}%",
            },
            {
                "rank": 2,
                "category": "AFRICA_MACRO",
                "desk": "Pan-African Macro & Sovereign",
                "time": now_hm,
                "headline": (
                    f"East & Sub-Saharan Africa Carry: Kenya 10Y IFB ({econ['yield_curves']['kenya_sovereign'][-1]['yield_pct']}%) "
                    f"& Regional Sovereign Flows vs USD/KES {usdkes:.2f}"
                ),
                "ticker": "NASI",
                "summary": (
                    "Pan-African central banks (CBK 8.75%, SARB 7.50%, CBN 26.75%, CBE 24.00%) maintain elevated positive real yields, "
                    "supporting Nairobi Tier-1 bank net interest margins (EQTY, KCB, SCBK, COOP) and regional cross-border credit expansion."
                ),
                "key_metric": f"AF Avg 10Y {econ['yield_curves']['africa_avg_10y_pct']}%",
            },
            {
                "rank": 3,
                "category": "FX_RATES",
                "desk": "FX Strategy",
                "time": now_hm,
                "headline": "G10 & East Africa FX Carry: Core-5 Breakout Breadth & USD Correlation Guard",
                "ticker": "EURUSD",
                "summary": (
                    "Disciplined breakout continuation works best when Garman-Klass vol exits compression "
                    "and USD net directional exposure remains capped across EUR/GBP/CAD/JPY/XAU."
                ),
                "key_metric": f"USD/KES {usdkes:.2f}",
            },
            {
                "rank": 4,
                "category": "COMMODITIES",
                "desk": "Commodities & Clean Power",
                "time": now_hm,
                "headline": (
                    f"Gold (${gold.price if gold else 2645:.2f}) & East African Power Utilities (KEGN / KPLC) Track Energy Demand"
                ),
                "ticker": "XAUUSD",
                "summary": (
                    "Precious metals, crude supply curves, and Kenyan geothermal/grid utilities (KEGN, KPLC, TOTL) "
                    "anchor the energy transition & inflation hedge sleeve."
                ),
                "key_metric": f"XAU {gold.change_pct if gold else 0:+.2f}%",
            },
            {
                "rank": 5,
                "category": "CRYPTO",
                "desk": "Digital Assets",
                "time": now_hm,
                "headline": (
                    f"Bitcoin (${btc.price if btc else 94250:,.0f}) Anchors 24/7 Liquidity; "
                    f"BTC Dominance {self.market_hub._crypto_global.get('btc_dominance_pct', 58.6)}%"
                ),
                "ticker": "BTCUSDT",
                "summary": (
                    "High-beta altcoins (ETH, SOL) amplify global dollar liquidity swings; "
                    "GARCH(1,1) volatility scaling prevents oversizing during perpetual flush events."
                ),
                "key_metric": f"BTC {btc.change_pct if btc else 0:+.2f}%",
            },
            {
                "rank": 6,
                "category": "MACRO",
                "desk": "Global Rates & Benchmarks",
                "time": now_hm,
                "headline": (
                    f"Global Dollar Liquidity: US 2s10s at {econ['yield_curves']['us_2s10s_bps']:+.1f} bps & NASDAQ-100 ({nas.price if nas else 20850:,.1f})"
                ),
                "ticker": "NAS100",
                "summary": (
                    f"Fedspeak NLP registers {econ['central_bank_nlp'][0]['stance']} ({econ['central_bank_nlp'][0]['score']:+.2f}); "
                    f"US10Y at {us10.price if us10 else 4.24:.2f}% sets the global funding baseline for EM and frontier flows."
                ),
                "key_metric": f"US 2s10s {econ['yield_curves']['us_2s10s_bps']:+.0f} bps",
            },
        ]

        filtered_briefs = (
            all_briefs if cat == "ALL" else [b for b in all_briefs if b["category"] == cat]
        )

        # Spotlight chart pack — Kenya-first default (SCOM / NASI)
        spot_sym = filtered_briefs[0]["ticker"] if filtered_briefs else "SCOM"
        spot_q = self.market_hub.get_quote(spot_sym)
        spot_bars = self.market_hub.get_historical_bars(spot_sym, count=60, timeframe="H1")

        categories = [
            {"id": "ALL", "label": "All Research (Kenya & Africa First)", "count": len(all_briefs)},
            {"id": "NSE_KENYA", "label": "Kenya NSE & CBK Desk", "count": sum(1 for b in all_briefs if b["category"] == "NSE_KENYA")},
            {"id": "AFRICA_MACRO", "label": "Pan-African Macro & Debt", "count": sum(1 for b in all_briefs if b["category"] == "AFRICA_MACRO")},
            {"id": "FX_RATES", "label": "FICC & FX Strategy", "count": sum(1 for b in all_briefs if b["category"] == "FX_RATES")},
            {"id": "COMMODITIES", "label": "Commodities & Clean Power", "count": sum(1 for b in all_briefs if b["category"] == "COMMODITIES")},
            {"id": "CRYPTO", "label": "Digital Assets & Crypto", "count": sum(1 for b in all_briefs if b["category"] == "CRYPTO")},
            {"id": "MACRO", "label": "Global Macro & Rates", "count": sum(1 for b in all_briefs if b["category"] == "MACRO")},
        ]

        return {
            "active_category": cat,
            "categories": categories,
            "featured_research": filtered_briefs,
            "economics": econ,
            "thematic_indices": indx["indices"],
            "spotlight": {
                "symbol": spot_sym,
                "quote": spot_q.to_dict() if spot_q else None,
                "bars": spot_bars,
            },
            "updated_at": utc_now_iso(),
        }
