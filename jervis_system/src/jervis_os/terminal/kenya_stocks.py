"""Kenyan Stocks Research & Valuation Engine (NSE 1000x Suite).

Adapts Jeremy Lefebvre's 1000x Stocks framework (26 core metrics, Bear/Base/Bull
multi-horizon price predictor, 3-stock side-by-side compare, compound wealth
calculator, plain-English education) specifically for the Nairobi Securities
Exchange (NSE Kenya):

  - All 25 major NSE companies pre-loaded with FY2022-FY2026 financial history
    (Revenue, Operating Profit, Net Income, EPS, DPS, Assets, Liabilities,
    Equity, Cash, Debt, Operating Cash Flow, CapEx, FCF), forward estimates,
    Kenya Bank KPIs (NIM, CIR, NPL, Core Capital/RWA, LDR, NFI%), and curated
    corporate announcements (earnings, revenue, dividends, book closures).
  - Sector-aware valuation models:
      * Banks: Justified P/B, Residual Income (Excess Return), 2-Stage DDM,
        Normalized NSE Bank Forward P/E (explicitly excludes US-only EV/EBITDA
        and Current Ratio which break on bank balance sheets).
      * Non-Banks: 1000x 5Y Discounted Earnings/Multiple, 2-Stage FCF DCF
        (or Justified P/B for Insurers), 2-Stage DDM, Kenya-Adapted Graham Value.
  - Kenya-specific macro & tax calibration:
      * 364-Day CBK T-Bill (9.00% gross / 7.65% net after 15% WHT) hurdle rate
      * 5% Resident Dividend WHT (15% Non-Resident) & 0% NSE Capital Gains Tax
      * Exact 2026 CMA / NSE / CDSC / Stamp Duty brokerage & breakeven calculator
  - Multi-horizon price forecasting: Next Quarter/Half-Year, 1Y, 3Y, 5Y, 10Y.
  - Live company-specific news & NSE corporate announcements aggregator combining
    KenyaNSEScraper (Business Daily, Capital FM, Business Today, Soko Directory,
    MyStocks corporate actions) + Kenyan Wall Street RSS + Google News Kenya RSS
    + verified corporate announcements fallback.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from ..domain.models import utc_now_iso
from ..storage.sqlite_safe import connect_sqlite
from .kenya_nse_scraper import KenyaNSEScraper, tag_kenya_headline
from .kenya_nse_universe import (
    EXTENDED_NSE_PROFILES,
    LIVE_DEC2026_PRICES_TOP25,
    build_auto_discovered_ipo_profile,
)
from .models import MarketSegment

if TYPE_CHECKING:
    from .market_hub import MarketDataHub

_NSE_INDEX_SYMBOLS = frozenset({"NASI", "NSE20", "NSE25", "NSE10", "NSEBOND", "USDKES"})

# ---------------------------------------------------------------------------
# Kenya Macro Benchmarks & Tax Rules (Verified Dec 2026 CBK / KRA / NSE)
# ---------------------------------------------------------------------------
KENYA_MACRO_BENCHMARKS: dict[str, Any] = {
    "as_of": "Dec 2026",
    "cbk_cbr_pct": 8.75,
    "kesonia_pct": 8.75,
    "tbill_91d_pct": 8.75,
    "tbill_182d_pct": 8.75,
    "tbill_364d_pct": 9.00,
    "tbill_364d_net_pct": 7.65,  # 9.00% * (1 - 0.15 WHT)
    "bond_10y_kes_pct": 12.50,
    "risk_free_rate_equity_pct": 12.50,
    "kenya_erp_pct": 5.50,
    "avg_mmf_gross_pct": 10.80,
    "avg_mmf_net_pct": 9.18,  # 10.80% * (1 - 0.15 WHT)
    "resident_div_wht_pct": 5.0,
    "non_resident_div_wht_pct": 15.0,
    "interest_wht_pct": 15.0,
    "nse_cgt_pct": 0.0,
    "cbk_min_core_capital_rwa_pct": 10.5,
    "kenya_bank_industry_npl_pct": 15.4,
    "tax_advantage_note": (
        "NSE-listed shares enjoy 0% Capital Gains Tax and only 5% Resident Dividend WHT "
        "(vs 15% WHT on CBK T-Bills & Money Market Funds). A 9.0% gross NSE dividend nets "
        "8.55% cash in hand, beating the 364-day T-Bill (7.65% net) before any capital gain."
    ),
}

_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
}


# ---------------------------------------------------------------------------
# Helper to concisely build 5-year annual financial records (KES Billions)
# ---------------------------------------------------------------------------
def _yr(
    period: str,
    rev: float,
    gp: float,
    op: float,
    ni: float,
    eps: float,
    dps: float,
    assets: float,
    liab: float,
    eq: float,
    cash: float,
    debt: float,
    ocf: float,
    capex: float,
    *,
    ca: float | None = None,
    cl: float | None = None,
    ebitda: float | None = None,
    int_exp: float | None = None,
) -> dict[str, Any]:
    fcf = round(ocf - capex, 2) if (ocf is not None and capex is not None) else None
    return {
        "period": period,
        "revenue_bn": round(rev, 2),
        "gross_profit_bn": round(gp, 2),
        "operating_profit_bn": round(op, 2),
        "net_income_bn": round(ni, 2),
        "eps": round(eps, 2),
        "dps": round(dps, 2),
        "total_assets_bn": round(assets, 2),
        "total_liabilities_bn": round(liab, 2),
        "equity_bn": round(eq, 2),
        "cash_bn": round(cash, 2),
        "total_debt_bn": round(debt, 2),
        "current_assets_bn": round(ca, 2) if ca is not None else None,
        "current_liabilities_bn": round(cl, 2) if cl is not None else None,
        "ocf_bn": round(ocf, 2),
        "capex_bn": round(capex, 2),
        "fcf_bn": fcf,
        "ebitda_bn": round(ebitda, 2) if ebitda is not None else None,
        "interest_expense_bn": round(int_exp, 2) if int_exp is not None else None,
    }


def _ann(
    date: str,
    event_type: str,
    title: str,
    summary: str,
    sentiment: str = "BULLISH",
    source: str = "NSE Filings & Company Press",
) -> dict[str, Any]:
    return {
        "date": date,
        "event_type": event_type,
        "title": title,
        "summary": summary,
        "sentiment": sentiment,
        "source": source,
    }


# ---------------------------------------------------------------------------
# Complete Pre-Loaded Dataset for All 25 Major NSE Kenya Companies
# Values in KES Billions (except EPS/DPS in KES, shares_m in Millions)
# ---------------------------------------------------------------------------
_NSE_COMPANY_PROFILES: dict[str, dict[str, Any]] = {
    "SCOM": {
        "symbol": "SCOM",
        "name": "Safaricom PLC",
        "sector": "Telecommunication",
        "industry": "Mobile Telecom & FinTech (M-PESA)",
        "isin": "KE1000001402",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Sep / FY Mar)",
        "shares_m": 40_065.4,
        "beta": 0.92,
        "default_price": 32.85,
        "search_aliases": ["Safaricom", "M-PESA", "SCOM"],
        "summary": (
            "East Africa's largest listed company by market cap, dominating Kenya's mobile voice, "
            "4G/5G broadband, fixed fiber, and M-PESA digital financial ecosystem while scaling Safaricom Ethiopia."
        ),
        "moat": "Unmatched M-PESA network effect (>34M active users, 300k+ agents), 65%+ Kenya mobile share, high-margin fintech & data rails.",
        "bull_case": "M-PESA super-app monetization (wealth, merchant credit, cross-border) plus Safaricom Ethiopia crossing EBITDA breakeven driving 14%+ EPS compounding.",
        "bear_case": "Ethiopian Birr FX/IAS-29 translation drag, Kenya excise/regulatory pressure on mobile money fees, and heavy 5G/Ethiopia capex.",
        "kenya_risks": "Excise duty hikes in annual Finance Bills, CA dominance regulation, Ethiopia FX liquidity.",
        "history": [
            _yr("FY22", 298.1, 206.4, 109.1, 67.5, 1.74, 1.39, 346.2, 166.4, 179.8, 30.8, 76.2, 118.4, 49.8, ca=72.4, cl=112.0, ebitda=149.1, int_exp=6.4),
            _yr("FY23", 310.9, 214.0, 85.0, 52.5, 1.55, 1.20, 507.4, 244.6, 262.8, 22.1, 106.5, 114.2, 96.1, ca=79.5, cl=145.0, ebitda=139.9, int_exp=9.8),
            _yr("FY24", 349.5, 241.8, 94.9, 63.0, 1.57, 1.20, 643.8, 310.2, 333.6, 26.4, 128.0, 134.5, 93.5, ca=96.2, cl=168.4, ebitda=163.3, int_exp=14.2),
            _yr("FY25", 388.7, 272.1, 112.4, 69.8, 1.74, 1.20, 612.5, 294.1, 318.4, 34.2, 116.4, 151.8, 78.2, ca=108.5, cl=154.2, ebitda=178.6, int_exp=12.8),
            _yr("FY26", 427.6, 303.6, 138.2, 95.6, 2.39, 2.00, 658.0, 299.6, 358.4, 48.6, 102.0, 176.4, 66.5, ca=128.4, cl=148.0, ebitda=204.8, int_exp=10.5),
        ],
        "estimates": {
            "next_period_label": "H1 FY27E",
            "next_period_rev_growth_pct": 11.4,
            "next_period_eps_growth_pct": 16.8,
            "ntm_rev_growth_pct": 10.8,
            "ntm_eps_growth_pct": 14.5,
            "yr2_rev_growth_pct": 10.2,
            "yr2_eps_growth_pct": 13.0,
            "long_term_rev_growth_pct": 10.0,
            "long_term_net_margin_pct": 23.0,
            "target_exit_pe": 15.0,
            "target_exit_pb": 3.8,
            "payout_ratio_target_pct": 80.0,
        },
        "announcements": [
            _ann("2026-09-04", "DIVIDEND", "Safaricom Pays KES 1.15 Final Dividend (Total FY26 DPS KES 2.00, +66.7%)", "Total FY26 shareholder payout rose to KES 80.13B (KES 0.85 interim + KES 1.15 final) following strong earnings recovery.", "BULLISH"),
            _ann("2026-05-07", "EARNINGS", "Safaricom FY26 Net Profit Surges 37% to KES 95.6B on Revenue of KES 427.6B", "EPS climbed from KES 1.74 to KES 2.39 (+37.4%) as Kenya M-PESA & data expanded and Ethiopia losses narrowed sharply.", "BULLISH"),
            _ann("2026-05-07", "REVENUE", "Safaricom Ethiopia Service Revenue Jumps 58.3% YoY Ex-IAS 29", "Mobile data reached 66.7% of Ethiopia revenue mix as 4G population coverage climbed to 59.2%.", "BULLISH"),
        ],
    },
    "EQTY": {
        "symbol": "EQTY",
        "name": "Equity Group Holdings PLC",
        "sector": "Banking",
        "industry": "Regional Commercial Banking",
        "isin": "KE0000000554",
        "model_type": "bank",
        "reporting_cadence": "Quarterly (CBK Q1/H1/Q3/FY)",
        "shares_m": 3_773.7,
        "beta": 1.05,
        "default_price": 47.25,
        "search_aliases": ["Equity Group", "Equity Bank", "EQTY"],
        "summary": (
            "East & Central Africa's premier pan-regional banking powerhouse spanning Kenya, DRC (EquityBCDC), "
            "Uganda, Tanzania, Rwanda, and South Sudan, with 47% of assets now outside Kenya."
        ),
        "moat": "Low-cost retail deposit franchise (88%+ digital transactions), DRC scale leadership, diversified non-funded income & trade finance.",
        "bull_case": "Sustained 24%+ ROE, regional subsidiaries nearing 50% of group PBT, falling Kenya NPLs (10.2%), and steady dividend hikes.",
        "bear_case": "DRC sovereign/FX volatility, Kenya sovereign bond repricing risk, and elevated SME credit stress if rates stay tight.",
        "kenya_risks": "CBK RBCPM loan repricing transition, regional FX translation (CDF/UGX/TZS), sovereign exposure.",
        "bank_kpis": {
            "nim_pct": 7.6,
            "cost_to_income_pct": 46.8,
            "npl_ratio_pct": 10.2,
            "core_capital_rwa_pct": 15.8,
            "ldr_pct": 60.4,
            "nfi_share_pct": 38.4,
            "digital_tx_pct": 88.4,
            "subsidiary_pbt_pct": 45.0,
        },
        "history": [
            _yr("FY21", 112.4, 68.8, 51.9, 40.1, 10.38, 3.00, 1304.9, 1128.7, 176.2, 232.0, 98.4, 62.0, 6.2),
            _yr("FY22", 145.6, 86.0, 59.8, 46.1, 11.90, 4.00, 1447.0, 1264.8, 182.2, 215.4, 108.2, 68.5, 7.1),
            _yr("FY23", 180.1, 104.2, 51.9, 43.7, 11.12, 4.00, 1821.5, 1603.4, 218.1, 289.0, 126.5, 74.2, 8.4),
            _yr("FY24", 184.5, 108.5, 60.7, 48.8, 12.34, 4.25, 1800.4, 1551.8, 248.6, 304.0, 118.0, 82.0, 7.8),
            _yr("FY25", 206.0, 126.9, 94.2, 75.5, 19.35, 5.75, 1970.0, 1672.0, 298.0, 342.0, 112.4, 96.5, 8.2),
        ],
        "estimates": {
            "next_period_label": "Q4/FY26E",
            "next_period_rev_growth_pct": 12.8,
            "next_period_eps_growth_pct": 16.5,
            "ntm_rev_growth_pct": 12.2,
            "ntm_eps_growth_pct": 14.0,
            "yr2_rev_growth_pct": 11.0,
            "yr2_eps_growth_pct": 12.5,
            "long_term_rev_growth_pct": 11.0,
            "long_term_net_margin_pct": 35.5,
            "target_exit_pe": 5.5,
            "target_exit_pb": 1.15,
            "payout_ratio_target_pct": 35.0,
        },
        "announcements": [
            _ann("2026-09-25", "EARNINGS", "Equity Group H1 2026 PAT Jumps 31.5% YoY to KES 45.51B", "H1 EPS climbed to KES 11.61 (vs KES 8.83) while Group NPL ratio improved sharply to 10.2%, well below industry average.", "BULLISH"),
            _ann("2026-04-13", "DIVIDEND", "Equity Group Raises Final Dividend 35.3% to KES 5.75 per Share", "Fourth consecutive dividend hike backed by record FY25 profit after tax of KES 75.5B (+55% YoY).", "BULLISH"),
            _ann("2026-03-26", "REVENUE", "Equity Group FY25 Net Interest Income Rises 17% to KES 126.9B; Assets Hit KES 1.97T", "Regional subsidiaries contributed 47% of total assets and 45% of PBT, cementing pan-African scale.", "BULLISH"),
        ],
    },
    "KCB": {
        "symbol": "KCB",
        "name": "KCB Group PLC",
        "sector": "Banking",
        "industry": "Regional Commercial Banking",
        "isin": "KE0000000315",
        "model_type": "bank",
        "reporting_cadence": "Quarterly (CBK Q1/H1/Q3/FY)",
        "shares_m": 3_213.5,
        "beta": 1.10,
        "default_price": 41.50,
        "search_aliases": ["KCB Group", "KCB Bank", "KCB"],
        "summary": (
            "East Africa's largest banking group by total assets (KES 2.15 Trillion), operating across Kenya, "
            "DRC (Trust Merchant Bank), Uganda, Tanzania, Rwanda, Burundi, and South Sudan."
        ),
        "moat": "Unrivaled corporate/SME & government banking scale, 99% non-branch digital channel fulfillment, strong regional TMB DRC earnings engine.",
        "bull_case": "Aggressive NPL clean-up (19.8% down to 16.2%), NBK disposal unlocking capital, and huge dividend resumption/special payout.",
        "bear_case": "Historically higher NPL ratio than Tier-1 peers; large corporate borrower concentration requires continued provisioning discipline.",
        "kenya_risks": "Legacy corporate NPL recoveries, CBK capital buffer requirements, regional FX movements.",
        "bank_kpis": {
            "nim_pct": 7.4,
            "cost_to_income_pct": 47.5,
            "npl_ratio_pct": 16.2,
            "core_capital_rwa_pct": 14.9,
            "ldr_pct": 96.4,
            "nfi_share_pct": 33.8,
            "digital_tx_pct": 99.0,
            "subsidiary_pbt_pct": 36.5,
        },
        "history": [
            _yr("FY21", 108.6, 77.7, 47.8, 34.2, 10.64, 3.00, 1139.7, 966.2, 173.5, 168.0, 84.2, 48.0, 5.4),
            _yr("FY22", 129.9, 86.7, 57.3, 40.8, 12.71, 2.00, 1554.0, 1347.7, 206.3, 210.5, 112.0, 54.0, 6.8),
            _yr("FY23", 165.2, 107.3, 48.5, 37.5, 11.66, 0.00, 2170.9, 1941.3, 229.6, 264.0, 134.5, 61.2, 7.5),
            _yr("FY24", 204.9, 137.4, 78.2, 61.8, 19.22, 3.00, 1967.0, 1692.1, 274.9, 252.0, 121.0, 79.4, 7.0),
            _yr("FY25", 223.6, 148.0, 88.6, 68.4, 21.28, 7.00, 2150.0, 1829.0, 321.0, 278.0, 114.2, 91.0, 7.4),
        ],
        "estimates": {
            "next_period_label": "Q4/FY26E",
            "next_period_rev_growth_pct": 9.8,
            "next_period_eps_growth_pct": 11.5,
            "ntm_rev_growth_pct": 9.5,
            "ntm_eps_growth_pct": 11.0,
            "yr2_rev_growth_pct": 9.0,
            "yr2_eps_growth_pct": 10.5,
            "long_term_rev_growth_pct": 9.0,
            "long_term_net_margin_pct": 30.5,
            "target_exit_pe": 4.8,
            "target_exit_pb": 0.90,
            "payout_ratio_target_pct": 35.0,
        },
        "announcements": [
            _ann("2026-04-13", "DIVIDEND", "KCB Declares KES 7.00 Total Dividend (+133% YoY, incl. KES 3.00 Special)", "Ordinary dividend lifted 33.3% to KES 4.00 plus a KES 3.00 special payout following record balance sheet strength.", "BULLISH"),
            _ann("2026-03-19", "EARNINGS", "KCB FY25 Net Profit Hits KES 68.4B as Assets Expand 9.3% to KES 2.15 Trillion", "Net loans grew 14.9% to KES 1.59T and customer deposits rose 10% to KES 1.65T; mobile lending jumped 30%.", "BULLISH"),
            _ann("2026-03-19", "REGULATORY", "KCB Slashes NPL Ratio from 19.8% to 16.2% on Aggressive Recoveries", "Improved credit underwriting and non-core asset optimization boosted core capital buffers above CBK minimums.", "BULLISH"),
        ],
    },
    "EABL": {
        "symbol": "EABL",
        "name": "East African Breweries PLC",
        "sector": "Manufacturing & Allied",
        "industry": "Beverages & Brewing (Diageo Subsidiary)",
        "isin": "KE0000000216",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Dec / FY Jun)",
        "shares_m": 790.8,
        "beta": 0.85,
        "default_price": 184.00,
        "search_aliases": ["EABL", "East African Breweries", "Tusker"],
        "summary": (
            "East Africa's dominant branded alcoholic & adult beverage manufacturer (Tusker, Guinness, Senator, "
            "Johnnie Walker, Chrome) across Kenya (61.5% sales), Uganda (20.7%), and Tanzania (17.8%)."
        ),
        "moat": "Iconic century-old brands (Tusker, Guinness), unmatched regional cold-chain & distributor lock-in, Diageo spirits portfolio.",
        "bull_case": "Debt paydown (KES 47.1B -> 33.5B) slashing finance costs, 49% profit rebound in FY26, and strong KES 21.6B free cash flow.",
        "bear_case": "Annual Kenya excise tax hikes pushing low-income consumers to illicit brews, plus barley/glass input cost inflation.",
        "kenya_risks": "KRA excise inflation adjustments, illicit alcohol competition, consumer disposable income pressure.",
        "history": [
            _yr("FY22", 109.4, 51.8, 25.4, 15.6, 15.00, 11.00, 110.4, 83.9, 26.5, 11.2, 42.1, 26.8, 12.2, ca=34.2, cl=38.6, ebitda=31.2, int_exp=4.4),
            _yr("FY23", 109.7, 47.5, 22.8, 12.3, 12.47, 5.50, 132.7, 101.4, 31.3, 10.6, 54.6, 19.4, 12.9, ca=38.9, cl=45.1, ebitda=28.8, int_exp=5.8),
            _yr("FY24", 124.1, 53.8, 25.0, 10.9, 10.30, 7.00, 125.9, 90.2, 35.7, 10.8, 47.1, 22.1, 7.9, ca=39.4, cl=41.2, ebitda=31.4, int_exp=8.2),
            _yr("FY25", 128.8, 56.9, 26.2, 12.2, 12.75, 7.50, 129.6, 88.8, 40.8, 12.6, 39.8, 24.8, 6.9, ca=42.8, cl=39.5, ebitda=33.1, int_exp=6.4),
            _yr("FY26", 146.0, 66.2, 32.4, 18.2, 18.99, 9.50, 136.4, 86.2, 50.2, 16.4, 33.5, 28.1, 6.5, ca=48.2, cl=38.4, ebitda=39.2, int_exp=4.7),
        ],
        "estimates": {
            "next_period_label": "H1 FY27E",
            "next_period_rev_growth_pct": 9.6,
            "next_period_eps_growth_pct": 14.2,
            "ntm_rev_growth_pct": 9.2,
            "ntm_eps_growth_pct": 13.5,
            "yr2_rev_growth_pct": 8.5,
            "yr2_eps_growth_pct": 11.8,
            "long_term_rev_growth_pct": 8.5,
            "long_term_net_margin_pct": 13.0,
            "target_exit_pe": 13.5,
            "target_exit_pb": 3.5,
            "payout_ratio_target_pct": 55.0,
        },
        "announcements": [
            _ann("2026-08-07", "EARNINGS", "EABL FY26 Net Profit Jumps 49% to KES 18.2B as Revenue Hits KES 146B", "EPS jumped to KES 18.99 (up from KES 10.30 in FY24) on volume recovery across Kenya, Uganda, and Tanzania.", "BULLISH"),
            _ann("2026-08-07", "DEBT_CAPEX", "EABL Cuts Borrowings from KES 47.1B to KES 33.5B; Operating Cash Flow Hits KES 28.1B", "Finance costs dropped sharply from KES 8.2B to KES 4.7B while free cash flow surged past KES 21.5B.", "BULLISH"),
        ],
    },
    "COOP": {
        "symbol": "COOP",
        "name": "Co-operative Bank of Kenya",
        "sector": "Banking",
        "industry": "Commercial & Cooperative Banking",
        "isin": "KE1000001568",
        "model_type": "bank",
        "reporting_cadence": "Quarterly (CBK Q1/H1/Q3/FY)",
        "shares_m": 5_867.2,
        "beta": 0.90,
        "default_price": 15.65,
        "search_aliases": ["Co-op Bank", "Co-operative Bank", "COOP"],
        "summary": (
            "Kenya's anchor bank for the massive SACCO and cooperative movement (~15M+ members), combining "
            "sticky low-cost deposits, Kingdom Bank turnaround, and e-credit digital lending."
        ),
        "moat": "Exclusive institutional alignment with Kenya's cooperative/SACCO ecosystem, 90%+ alternative channel usage, rock-solid dividend track record.",
        "bull_case": "Dividend surged 66.7% to KES 2.50 (+ KES 1.50 interim in Dec 2026), strong 22% NII growth, and deep valuation discount to ROE.",
        "bear_case": "Domestic Kenya concentration (~95% of earnings) means higher sensitivity to local GDP slowdowns and NPL cycles.",
        "kenya_risks": "Kenya domestic SME/retail credit cycle, government pending bills impacting contractors.",
        "bank_kpis": {
            "nim_pct": 8.4,
            "cost_to_income_pct": 45.9,
            "npl_ratio_pct": 14.8,
            "core_capital_rwa_pct": 16.4,
            "ldr_pct": 73.0,
            "nfi_share_pct": 31.2,
            "digital_tx_pct": 91.5,
            "subsidiary_pbt_pct": 8.5,
        },
        "history": [
            _yr("FY21", 60.4, 41.0, 22.6, 16.5, 2.82, 1.00, 579.8, 479.6, 100.2, 82.0, 42.9, 28.4, 3.2),
            _yr("FY22", 71.3, 45.5, 29.4, 22.0, 3.72, 1.50, 607.2, 499.5, 107.7, 79.4, 48.1, 33.0, 3.5),
            _yr("FY23", 71.7, 45.2, 32.4, 23.2, 3.92, 1.50, 671.1, 557.5, 113.6, 88.5, 51.2, 35.6, 3.8),
            _yr("FY24", 80.6, 51.6, 34.8, 25.5, 4.33, 1.50, 742.7, 610.3, 132.4, 96.2, 49.0, 39.2, 4.0),
            _yr("FY25", 91.4, 62.9, 40.6, 29.8, 5.08, 2.50, 827.4, 673.4, 154.0, 112.0, 46.5, 45.8, 4.2),
        ],
        "estimates": {
            "next_period_label": "Q4/FY26E",
            "next_period_rev_growth_pct": 10.5,
            "next_period_eps_growth_pct": 11.2,
            "ntm_rev_growth_pct": 10.0,
            "ntm_eps_growth_pct": 10.8,
            "yr2_rev_growth_pct": 9.2,
            "yr2_eps_growth_pct": 9.8,
            "long_term_rev_growth_pct": 9.0,
            "long_term_net_margin_pct": 32.5,
            "target_exit_pe": 4.8,
            "target_exit_pb": 0.92,
            "payout_ratio_target_pct": 52.0,
        },
        "announcements": [
            _ann("2026-12-04", "DIVIDEND", "Co-op Bank Pays KES 1.50 Interim Dividend to Shareholders", "Marks sustained cash return momentum after lifting full-year dividend 66.7% to KES 2.50/sh.", "BULLISH"),
            _ann("2026-04-13", "EARNINGS", "Co-op Bank FY25 NII Jumps 22% to KES 62.9B; Assets Grow 11.4% to KES 827.4B", "Customer deposits grew 13.3% to KES 576.5B while e-credit disbursements reached KES 72.96B.", "BULLISH"),
        ],
    },
    "ABSA": {
        "symbol": "ABSA",
        "name": "Absa Bank Kenya PLC",
        "sector": "Banking",
        "industry": "Tier-1 Commercial Banking",
        "isin": "KE0000000067",
        "model_type": "bank",
        "reporting_cadence": "Quarterly (CBK Q1/H1/Q3/FY)",
        "shares_m": 5_431.5,
        "beta": 0.88,
        "default_price": 16.40,
        "search_aliases": ["Absa Bank Kenya", "Absa Kenya", "ABSA"],
        "summary": (
            "Kenya's most cost-efficient Tier-1 lender (36.5% CIR), offering corporate, wealth, "
            "SME, card, and Timiza digital banking backed by Absa Group pan-African capabilities."
        ),
        "moat": "Industry-best cost-to-income ratio (36.5%), 94% digital fulfillment, strong corporate FX & card acquiring franchise, 25%+ ROE.",
        "bull_case": "Top-tier ROE (~25%), disciplined cost control, rising dividend stream (KES 1.85/sh), and high asset-quality discipline.",
        "bear_case": "Slower loan book expansion (+1% in FY25) as management prioritizes margin and credit quality over volume.",
        "kenya_risks": "Lower T-Bill yields compressing securities income, competitive corporate loan spreads.",
        "bank_kpis": {
            "nim_pct": 8.6,
            "cost_to_income_pct": 36.5,
            "npl_ratio_pct": 11.2,
            "core_capital_rwa_pct": 16.2,
            "ldr_pct": 83.8,
            "nfi_share_pct": 29.8,
            "digital_tx_pct": 94.0,
            "subsidiary_pbt_pct": 0.0,
        },
        "history": [
            _yr("FY21", 36.9, 25.3, 15.5, 10.9, 2.00, 1.10, 428.7, 372.3, 56.4, 52.0, 22.1, 18.2, 2.1),
            _yr("FY22", 45.9, 32.3, 20.8, 14.6, 2.68, 1.35, 477.2, 413.8, 63.4, 58.4, 24.0, 21.5, 2.3),
            _yr("FY23", 54.6, 40.2, 23.7, 16.4, 3.01, 1.55, 520.3, 450.5, 69.8, 63.0, 26.2, 24.0, 2.5),
            _yr("FY24", 62.3, 46.1, 29.8, 20.9, 3.84, 1.75, 507.2, 424.9, 82.3, 66.5, 23.5, 27.4, 2.4),
            _yr("FY25", 61.7, 43.3, 31.2, 22.1, 4.07, 1.85, 537.6, 444.8, 92.8, 74.2, 21.8, 29.2, 2.5),
        ],
        "estimates": {
            "next_period_label": "Q4/FY26E",
            "next_period_rev_growth_pct": 7.4,
            "next_period_eps_growth_pct": 8.6,
            "ntm_rev_growth_pct": 7.5,
            "ntm_eps_growth_pct": 8.5,
            "yr2_rev_growth_pct": 7.8,
            "yr2_eps_growth_pct": 8.8,
            "long_term_rev_growth_pct": 7.5,
            "long_term_net_margin_pct": 36.0,
            "target_exit_pe": 5.2,
            "target_exit_pb": 1.25,
            "payout_ratio_target_pct": 48.0,
        },
        "announcements": [
            _ann("2026-04-13", "DIVIDEND", "Absa Bank Kenya Raises Dividend to KES 1.85 per Share", "Maintains high cash conversion backed by sector-leading 36.5% cost-to-income efficiency.", "BULLISH"),
            _ann("2026-03-20", "EARNINGS", "Absa Kenya FY25 Assets Reach KES 537.6B (+6%); 94% of Transactions Digital", "Steady profitability growth driven by wealth management, trade finance, and disciplined credit risk.", "BULLISH"),
        ],
    },
    "SCBK": {
        "symbol": "SCBK",
        "name": "Standard Chartered Bank Kenya",
        "sector": "Banking",
        "industry": "Tier-1 Wealth & Corporate Banking",
        "isin": "KE0000000448",
        "model_type": "bank",
        "reporting_cadence": "Quarterly (CBK Q1/H1/Q3/FY)",
        "shares_m": 377.9,
        "beta": 0.78,
        "default_price": 328.75,
        "search_aliases": ["Standard Chartered Kenya", "StanChart", "SCBK"],
        "summary": (
            "Kenya's premier dividend-paying Tier-1 bank specializing in affluent wealth management, "
            "multinational corporate banking, and trade finance with top-tier asset quality."
        ),
        "moat": "Elite multinational & affluent clientele, ultra-clean loan book (sub-9% NPLs), highest dividend payout ratio (~90%+) on NSE.",
        "bull_case": "9.4%+ dividend yield (8.9%+ net after 5% WHT) with industry-leading asset quality and growing wealth AUM.",
        "bear_case": "Very high payout ratio (>90%) leaves limited retained capital for rapid loan-book expansion; lower rate cycle trims treasury yields.",
        "kenya_risks": "Lower CBK T-Bill yields reducing government securities income, FX trading spread normalization.",
        "bank_kpis": {
            "nim_pct": 8.1,
            "cost_to_income_pct": 42.4,
            "npl_ratio_pct": 8.6,
            "core_capital_rwa_pct": 17.8,
            "ldr_pct": 53.5,
            "nfi_share_pct": 34.5,
            "digital_tx_pct": 93.0,
            "subsidiary_pbt_pct": 0.0,
        },
        "history": [
            _yr("FY21", 29.2, 18.8, 12.6, 9.0, 23.49, 19.00, 334.9, 281.7, 53.2, 68.0, 12.0, 14.5, 1.4),
            _yr("FY22", 34.0, 22.2, 17.1, 12.1, 31.47, 22.00, 381.3, 324.8, 56.5, 76.2, 11.8, 17.2, 1.6),
            _yr("FY23", 41.7, 29.3, 19.7, 13.8, 36.17, 29.00, 371.4, 310.7, 60.7, 81.0, 10.5, 19.8, 1.5),
            _yr("FY24", 50.5, 33.4, 28.1, 20.1, 52.65, 45.00, 385.0, 315.4, 69.6, 88.4, 9.8, 24.2, 1.6),
            _yr("FY25", 45.8, 30.0, 22.4, 15.8, 41.80, 31.00, 404.2, 332.8, 71.4, 92.0, 9.2, 20.4, 1.5),
        ],
        "estimates": {
            "next_period_label": "Q4/FY26E",
            "next_period_rev_growth_pct": 5.8,
            "next_period_eps_growth_pct": 6.5,
            "ntm_rev_growth_pct": 6.0,
            "ntm_eps_growth_pct": 6.8,
            "yr2_rev_growth_pct": 6.2,
            "yr2_eps_growth_pct": 7.0,
            "long_term_rev_growth_pct": 6.0,
            "long_term_net_margin_pct": 34.5,
            "target_exit_pe": 7.5,
            "target_exit_pb": 1.65,
            "payout_ratio_target_pct": 85.0,
        },
        "announcements": [
            _ann("2026-04-13", "DIVIDEND", "Standard Chartered Kenya Pays KES 31.00/sh Dividend (9.4% Sector-Leading Yield)", "Normalized from FY24's exceptional KES 45.00 payout while maintaining an industry-high 95% cash distribution.", "NEUTRAL"),
            _ann("2026-03-18", "EARNINGS", "StanChart Wealth AUM & Corporate FX Anchor Resilient Tier-1 Balance Sheet", "Core capital/RWA at 17.8% and NPL ratio at 8.6% remain among the strongest in Kenya's banking sector.", "BULLISH"),
        ],
    },
    "NCBA": {
        "symbol": "NCBA",
        "name": "NCBA Group PLC",
        "sector": "Banking",
        "industry": "Asset Finance & Digital Banking",
        "isin": "KE0000000406",
        "model_type": "bank",
        "reporting_cadence": "Quarterly (CBK Q1/H1/Q3/FY)",
        "shares_m": 1_647.5,
        "beta": 0.94,
        "default_price": 46.80,
        "search_aliases": ["NCBA Group", "NCBA Bank", "M-Shwari", "Fuliza"],
        "summary": (
            "Kenya's market leader in asset finance (~35% share) and mobile micro-lending (M-Shwari & Fuliza "
            "partnering with Safaricom, disbursing KES 1.4T+ annually), plus investment banking & insurance."
        ),
        "moat": "Dominant asset-finance book, Safaricom M-Shwari/Fuliza distribution moat (KES 1.4T digital loans), diversified wealth/IB/insurance subsidiaries.",
        "bull_case": "27.8% NII surge in FY25, 33% digital loan expansion, generous ~10% dividend yield, and regional East Africa scale.",
        "bear_case": "Dependence on Safaricom partnership economics for mobile lending; corporate/SME asset finance sensitive to economic slowdowns.",
        "kenya_risks": "Digital lending pricing regulation, motor-vehicle import duty shifts affecting asset finance.",
        "bank_kpis": {
            "nim_pct": 6.8,
            "cost_to_income_pct": 48.2,
            "npl_ratio_pct": 11.4,
            "core_capital_rwa_pct": 16.9,
            "ldr_pct": 59.6,
            "nfi_share_pct": 37.2,
            "digital_tx_pct": 95.0,
            "subsidiary_pbt_pct": 14.2,
        },
        "history": [
            _yr("FY21", 49.2, 27.0, 15.0, 10.2, 6.21, 3.00, 591.1, 513.1, 78.0, 92.0, 34.0, 19.5, 2.2),
            _yr("FY22", 60.9, 30.6, 22.5, 13.8, 8.36, 4.25, 619.7, 537.3, 82.4, 96.4, 35.5, 23.0, 2.5),
            _yr("FY23", 63.7, 34.6, 25.5, 21.5, 13.02, 4.75, 734.6, 637.6, 97.0, 114.0, 38.0, 28.4, 2.8),
            _yr("FY24", 62.7, 34.5, 26.8, 21.9, 13.27, 5.50, 666.0, 557.2, 108.8, 118.2, 36.2, 29.8, 2.7),
            _yr("FY25", 70.2, 44.1, 29.4, 23.8, 14.45, 4.60, 716.0, 594.0, 122.0, 126.0, 34.0, 32.6, 2.9),
        ],
        "estimates": {
            "next_period_label": "Q4/FY26E",
            "next_period_rev_growth_pct": 9.5,
            "next_period_eps_growth_pct": 10.2,
            "ntm_rev_growth_pct": 9.2,
            "ntm_eps_growth_pct": 9.8,
            "yr2_rev_growth_pct": 8.6,
            "yr2_eps_growth_pct": 9.2,
            "long_term_rev_growth_pct": 8.5,
            "long_term_net_margin_pct": 33.5,
            "target_exit_pe": 4.8,
            "target_exit_pb": 0.90,
            "payout_ratio_target_pct": 42.0,
        },
        "announcements": [
            _ann("2026-04-13", "REVENUE", "NCBA FY25 NII Surges 27.8% to KES 44.1B; Digital Loans Reach KES 1.4 Trillion", "Digital loan disbursements climbed 33% via M-Shwari and Fuliza; total assets rose 7.4% to KES 716B.", "BULLISH"),
            _ann("2026-04-13", "DIVIDEND", "NCBA Declares KES 4.60/sh Dividend Delivering ~9.8% Yield", "Strong capital adequacy (16.9% Core Capital/RWA) supports consistent semi-annual cash payouts.", "BULLISH"),
        ],
    },
    "BAT": {
        "symbol": "BAT",
        "name": "British American Tobacco Kenya",
        "sector": "Manufacturing & Allied",
        "industry": "Consumer Staples & Tobacco",
        "isin": "KE0000000075",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Jun / FY Dec)",
        "shares_m": 100.0,
        "beta": 0.68,
        "default_price": 362.00,
        "search_aliases": ["BAT Kenya", "British American Tobacco Kenya"],
        "summary": (
            "High-cash-generation tobacco & oral-nicotine manufacturer exporting to 14 East & Horn of Africa "
            "markets, famous on the NSE for near-100% cash dividend payouts and ultra-high ROE."
        ),
        "moat": "Dominant legal market share, regional export hub (USD export earnings hedge KES weakness), asset-light cash machine with ~30%+ ROE.",
        "bull_case": "FY25 PAT rebounded 17% to KES 5.25B with dividend hiked to KES 70/sh (~19% yield!), far outpacing T-Bills.",
        "bear_case": "Illicit cigarette trade (~27%+ of market), steep annual Kenya excise duty increases, and ESG institutional selling.",
        "kenya_risks": "Excise duty hikes, anti-tobacco regulatory restrictions, illicit border trade.",
        "history": [
            _yr("FY21", 25.4, 14.8, 9.5, 6.5, 64.83, 53.50, 24.1, 10.6, 13.5, 2.8, 0.4, 8.2, 1.4, ca=11.4, cl=8.2, ebitda=10.6, int_exp=0.12),
            _yr("FY22", 27.4, 15.6, 10.1, 6.9, 68.92, 57.00, 24.5, 8.2, 16.3, 3.1, 0.3, 8.8, 1.2, ca=12.6, cl=6.8, ebitda=11.2, int_exp=0.10),
            _yr("FY23", 25.7, 13.9, 8.0, 5.6, 55.68, 50.00, 23.6, 7.6, 16.0, 2.9, 0.2, 7.4, 1.1, ca=12.1, cl=6.4, ebitda=9.1, int_exp=0.14),
            _yr("FY24", 24.4, 12.8, 6.6, 4.5, 44.83, 45.00, 23.2, 7.4, 15.8, 3.4, 0.2, 6.8, 0.9, ca=12.4, cl=6.1, ebitda=7.8, int_exp=0.11),
            _yr("FY25", 26.8, 14.6, 7.8, 5.25, 52.50, 70.00, 24.0, 7.8, 16.2, 4.1, 0.2, 7.6, 0.9, ca=13.2, cl=6.3, ebitda=9.0, int_exp=0.10),
        ],
        "estimates": {
            "next_period_label": "H2/FY26E",
            "next_period_rev_growth_pct": 5.2,
            "next_period_eps_growth_pct": 6.8,
            "ntm_rev_growth_pct": 5.0,
            "ntm_eps_growth_pct": 6.5,
            "yr2_rev_growth_pct": 4.8,
            "yr2_eps_growth_pct": 5.8,
            "long_term_rev_growth_pct": 4.5,
            "long_term_net_margin_pct": 20.0,
            "target_exit_pe": 8.0,
            "target_exit_pb": 2.4,
            "payout_ratio_target_pct": 95.0,
        },
        "announcements": [
            _ann("2026-02-27", "DIVIDEND", "BAT Kenya Hikes Total Dividend to KES 70.00/sh as FY25 Profit Jumps 17% to KES 5.25B", "Export volume recovery and cost productivity lifted PAT 17% YoY, enabling a bumper KES 70 cash distribution.", "BULLISH"),
            _ann("2026-02-27", "REVENUE", "BAT Kenya Regional Exports & Oral Nicotine Cushion Domestic Excise Pressure", "Strong USD-denominated export receipts protected margins and kept balance sheet virtually debt-free.", "BULLISH"),
        ],
    },
    "SBIC": {
        "symbol": "SBIC",
        "name": "Stanbic Holdings PLC",
        "sector": "Banking",
        "industry": "Corporate & Investment Banking",
        "isin": "KE0000000091",
        "model_type": "bank",
        "reporting_cadence": "Quarterly (CBK Q1/H1/Q3/FY)",
        "shares_m": 395.3,
        "beta": 0.84,
        "default_price": 136.25,
        "search_aliases": ["Stanbic Holdings", "Stanbic Bank Kenya", "SBIC"],
        "summary": (
            "Standard Bank Group's East African corporate, investment banking, FX trading, and affluent retail "
            "franchise operating in Kenya and South Sudan with Kenya's cleanest NPL book (8.0%)."
        ),
        "moat": "Best NPL ratio among Kenyan listed banks (8.0%), top FX/global markets desk, Standard Bank Africa corporate corridor.",
        "bull_case": "Cleanest asset quality in Kenya, dividend hiked 7.8% to KES 22.35/sh (~16% yield on cost), trading below 1.0x book.",
        "bear_case": "South Sudan currency/macro volatility and normalization of elevated FX trading spreads.",
        "kenya_risks": "South Sudan repatriation risk, lower corporate FX spread volatility.",
        "bank_kpis": {
            "nim_pct": 6.4,
            "cost_to_income_pct": 43.2,
            "npl_ratio_pct": 8.0,
            "core_capital_rwa_pct": 16.5,
            "ldr_pct": 74.2,
            "nfi_share_pct": 39.6,
            "digital_tx_pct": 92.0,
            "subsidiary_pbt_pct": 9.0,
        },
        "history": [
            _yr("FY21", 25.0, 14.4, 9.8, 7.2, 18.23, 9.00, 328.9, 272.2, 56.7, 54.0, 18.0, 12.2, 1.3),
            _yr("FY22", 32.0, 18.9, 12.2, 9.1, 22.92, 12.60, 399.8, 337.6, 62.2, 64.2, 21.0, 14.8, 1.5),
            _yr("FY23", 41.3, 25.6, 16.7, 12.2, 30.75, 15.35, 459.3, 391.2, 68.1, 78.0, 22.4, 18.5, 1.6),
            _yr("FY24", 40.2, 24.8, 18.4, 13.7, 34.68, 20.74, 468.5, 393.3, 75.2, 82.4, 20.2, 20.1, 1.7),
            _yr("FY25", 42.6, 26.2, 19.6, 14.5, 36.68, 22.35, 492.0, 410.0, 82.0, 88.0, 19.0, 21.8, 1.7),
        ],
        "estimates": {
            "next_period_label": "Q4/FY26E",
            "next_period_rev_growth_pct": 7.8,
            "next_period_eps_growth_pct": 8.4,
            "ntm_rev_growth_pct": 7.5,
            "ntm_eps_growth_pct": 8.2,
            "yr2_rev_growth_pct": 7.2,
            "yr2_eps_growth_pct": 8.0,
            "long_term_rev_growth_pct": 7.5,
            "long_term_net_margin_pct": 34.0,
            "target_exit_pe": 5.2,
            "target_exit_pb": 0.95,
            "payout_ratio_target_pct": 62.0,
        },
        "announcements": [
            _ann("2026-04-13", "DIVIDEND", "Stanbic Holdings Lifts Dividend 7.8% to KES 22.35 per Share", "Supported by industry-best 8.0% NPL ratio and robust corporate/global markets earnings.", "BULLISH"),
            _ann("2026-03-15", "EARNINGS", "Stanbic Kenya Maintains Sector-Best 8.0% NPL Ratio in FY25 Review", "Conservative corporate underwriting kept credit loss ratios well below Tier-1 peers.", "BULLISH"),
        ],
    },
    "KEGN": {
        "symbol": "KEGN",
        "name": "KenGen PLC",
        "sector": "Energy & Petroleum",
        "industry": "Renewable Power Generation (Geothermal/Hydro)",
        "isin": "KE0000000547",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Dec / FY Jun)",
        "shares_m": 6_594.5,
        "beta": 0.72,
        "default_price": 3.92,
        "search_aliases": ["KenGen", "Kenya Electricity Generating", "KEGN"],
        "summary": (
            "East Africa's largest renewable power producer (~65%+ of Kenya's electricity), anchored by "
            "low-cost Olkaria geothermal plants, hydro dams, and commercial geothermal drilling contracts in Ethiopia/Djibouti."
        ),
        "moat": "Irreplaceable Rift Valley geothermal & hydro asset base (>1,700 MW), long-term PPAs, deep balance-sheet book value (BVPS > KES 40 vs KES 3.92 price!).",
        "bull_case": "Trading at <0.12x P/B with rising dividend payout, KPLC turnaround improving receivables, and high-margin geothermal drilling expansion.",
        "bear_case": "Single-offtaker reliance on KPLC receivables, hydrology drought cycles, and 70% government ownership cap on valuation multiple.",
        "kenya_risks": "KPLC payment delays, drought impact on hydro generation, tariff renegotiations.",
        "history": [
            _yr("FY22", 49.2, 22.1, 10.4, 4.7, 0.72, 0.20, 495.5, 223.3, 272.2, 16.4, 134.0, 21.0, 12.8, ca=48.2, cl=26.4, ebitda=22.4, int_exp=3.4),
            _yr("FY23", 54.0, 23.8, 11.8, 5.0, 0.76, 0.30, 509.1, 231.5, 277.6, 18.2, 138.5, 22.5, 11.5, ca=52.0, cl=28.0, ebitda=24.1, int_exp=3.6),
            _yr("FY24", 56.3, 25.4, 13.6, 6.8, 1.03, 0.65, 514.2, 234.0, 280.2, 22.8, 126.0, 26.2, 10.4, ca=58.4, cl=27.2, ebitda=26.8, int_exp=3.2),
            _yr("FY25", 58.9, 27.1, 14.9, 7.6, 1.15, 0.65, 524.0, 238.5, 285.5, 25.4, 118.4, 28.0, 11.2, ca=62.5, cl=28.4, ebitda=28.4, int_exp=3.0),
            _yr("FY26", 62.4, 29.3, 16.4, 8.5, 1.29, 0.70, 538.0, 243.0, 295.0, 29.0, 112.0, 30.4, 11.8, ca=68.0, cl=29.1, ebitda=30.6, int_exp=2.8),
        ],
        "estimates": {
            "next_period_label": "H1 FY27E",
            "next_period_rev_growth_pct": 6.4,
            "next_period_eps_growth_pct": 9.2,
            "ntm_rev_growth_pct": 6.2,
            "ntm_eps_growth_pct": 8.8,
            "yr2_rev_growth_pct": 6.0,
            "yr2_eps_growth_pct": 8.2,
            "long_term_rev_growth_pct": 6.0,
            "long_term_net_margin_pct": 14.0,
            "target_exit_pe": 5.5,
            "target_exit_pb": 0.18,
            "payout_ratio_target_pct": 55.0,
        },
        "announcements": [
            _ann("2026-10-22", "EARNINGS", "KenGen FY26 Net Profit Climbs 11.8% to KES 8.5B on Strong Geothermal Dispatch", "Olkaria geothermal output and regional drilling contracts lifted revenue to KES 62.4B with strong cash collections from KPLC.", "BULLISH"),
            _ann("2026-10-22", "DIVIDEND", "KenGen Proposes KES 0.70/sh Dividend (17.9% Gross Yield at Current Price)", "Strong operating cash flow of KES 30.4B supports higher cash returns alongside Olkaria I upgrade.", "BULLISH"),
        ],
    },
    "KPLC": {
        "symbol": "KPLC",
        "name": "Kenya Power & Lighting Co",
        "sector": "Energy & Petroleum",
        "industry": "Electric Transmission & Distribution Utility",
        "isin": "KE0000000349",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Dec / FY Jun)",
        "shares_m": 1_951.5,
        "beta": 1.15,
        "default_price": 5.80,
        "search_aliases": ["Kenya Power", "KPLC"],
        "summary": (
            "Kenya's sole electricity distribution utility serving 9.6M+ customers, executing a dramatic "
            "financial turnaround back to positive working capital, KES 25B PAT, and dividend resumption."
        ),
        "moat": "Regulated national grid distribution monopoly connecting households, industry, and SEZs across Kenya.",
        "bull_case": "FY26 PAT of KES 24.99B on KES 238.2B revenue, return to positive working capital after a decade, and resumed dividends (KES 1.20 final).",
        "bear_case": "System losses (~22%), commercial/industrial solar self-generation defection, and FX risk on USD-denominated IPP power purchases.",
        "kenya_risks": "EPRA tariff adjustments, USDKES FX swings on IPP PPAs, commercial rooftop solar adoption.",
        "history": [
            _yr("FY22", 157.4, 58.2, 16.4, 3.3, 1.69, 0.00, 333.2, 272.8, 60.4, 9.6, 109.2, 24.2, 16.5, ca=54.0, cl=116.4, ebitda=34.2, int_exp=12.6),
            _yr("FY23", 191.0, 64.5, 19.2, -3.2, -1.64, 0.00, 351.8, 294.6, 57.2, 11.4, 118.0, 26.8, 17.2, ca=62.5, cl=124.0, ebitda=38.0, int_exp=24.2),
            _yr("FY24", 231.1, 79.4, 34.8, 30.1, 15.41, 0.70, 355.4, 268.2, 87.2, 24.8, 98.4, 42.4, 19.0, ca=88.2, cl=96.5, ebitda=52.6, int_exp=11.4),
            _yr("FY25", 219.3, 76.2, 31.4, 21.8, 11.17, 0.90, 362.0, 256.8, 105.2, 29.4, 88.2, 39.6, 18.4, ca=98.0, cl=99.2, ebitda=49.2, int_exp=8.6),
            _yr("FY26", 238.2, 84.5, 36.2, 24.99, 12.81, 1.20, 378.5, 252.0, 126.5, 36.8, 79.5, 44.8, 19.6, ca=114.2, cl=96.8, ebitda=54.8, int_exp=6.8),
        ],
        "estimates": {
            "next_period_label": "H1 FY27E",
            "next_period_rev_growth_pct": 7.5,
            "next_period_eps_growth_pct": 8.4,
            "ntm_rev_growth_pct": 7.2,
            "ntm_eps_growth_pct": 8.0,
            "yr2_rev_growth_pct": 6.8,
            "yr2_eps_growth_pct": 7.5,
            "long_term_rev_growth_pct": 6.5,
            "long_term_net_margin_pct": 10.0,
            "target_exit_pe": 3.0,
            "target_exit_pb": 0.25,
            "payout_ratio_target_pct": 15.0,
        },
        "announcements": [
            _ann("2026-11-27", "DIVIDEND", "Kenya Power Book Closure for KES 1.20 Final Dividend (+33% YoY)", "Sustained dividend growth signals durable balance sheet turnaround and strong cash liquidity.", "BULLISH"),
            _ann("2026-09-18", "EARNINGS", "Kenya Power Posts KES 24.99B Profit After Tax on KES 238.2B Revenue (+8.6%)", "Utility achieved positive working capital for the first time in a decade as finance costs fell sharply.", "BULLISH"),
        ],
    },
    "DTK": {
        "symbol": "DTK",
        "name": "Diamond Trust Bank Kenya",
        "sector": "Banking",
        "industry": "Regional Commercial Banking",
        "isin": "KE0000000158",
        "model_type": "bank",
        "reporting_cadence": "Quarterly (CBK Q1/H1/Q3/FY)",
        "shares_m": 279.6,
        "beta": 0.88,
        "default_price": 62.50,
        "search_aliases": ["Diamond Trust Bank", "DTB Kenya", "DTK"],
        "summary": (
            "Aga Khan Fund-backed East African commercial lender operating across Kenya, Tanzania, Uganda, and Burundi, "
            "trading at a massive deep-value discount (~0.21x Price-to-Book!)."
        ),
        "moat": "Strong SME & trade-finance franchise across East Africa, deep net asset value (BVPS > KES 295), conservative capital reserves.",
        "bull_case": "Extreme deep value (<0.22x P/B, ~2.1x P/E) with rising EPS, conservative 27% payout leaving room for dividend hikes.",
        "bear_case": "Sub-12% ROE compared to Equity/Absa and higher cost-to-income ratio have kept P/B structurally depressed.",
        "kenya_risks": "Regional FX exposure (TZS/UGX), elevated provisioning on legacy SME exposures.",
        "bank_kpis": {
            "nim_pct": 5.8,
            "cost_to_income_pct": 51.4,
            "npl_ratio_pct": 13.6,
            "core_capital_rwa_pct": 18.2,
            "ldr_pct": 64.5,
            "nfi_share_pct": 28.4,
            "digital_tx_pct": 85.0,
            "subsidiary_pbt_pct": 32.0,
        },
        "history": [
            _yr("FY21", 26.2, 20.0, 6.8, 4.4, 13.98, 3.00, 456.8, 383.8, 73.0, 68.0, 22.0, 11.4, 1.8),
            _yr("FY22", 31.8, 23.0, 9.6, 6.8, 21.66, 5.00, 527.0, 452.6, 74.4, 74.0, 24.5, 13.8, 2.0),
            _yr("FY23", 38.6, 27.6, 10.7, 7.8, 24.60, 6.00, 635.0, 554.4, 80.6, 86.2, 28.0, 16.4, 2.2),
            _yr("FY24", 41.2, 29.4, 12.1, 8.6, 27.55, 6.00, 628.0, 540.5, 87.5, 88.5, 26.0, 18.0, 2.1),
            _yr("FY25", 44.5, 31.8, 13.8, 9.8, 31.40, 7.00, 662.0, 567.0, 95.0, 94.0, 25.0, 20.2, 2.2),
        ],
        "estimates": {
            "next_period_label": "Q4/FY26E",
            "next_period_rev_growth_pct": 8.4,
            "next_period_eps_growth_pct": 10.5,
            "ntm_rev_growth_pct": 8.2,
            "ntm_eps_growth_pct": 10.0,
            "yr2_rev_growth_pct": 7.8,
            "yr2_eps_growth_pct": 9.4,
            "long_term_rev_growth_pct": 7.8,
            "long_term_net_margin_pct": 22.5,
            "target_exit_pe": 3.8,
            "target_exit_pb": 0.42,
            "payout_ratio_target_pct": 28.0,
        },
        "announcements": [
            _ann("2026-04-13", "EARNINGS", "DTB Kenya FY25 Profit Climbs 14% to KES 9.8B; Capital Buffer Hits 18.2%", "Strong East African subsidiary profitability and digital expansion drove EPS above KES 31 while trading at ~0.2x book.", "BULLISH"),
            _ann("2026-04-13", "DIVIDEND", "DTB Raises Dividend to KES 7.00/sh on Conservative 22% Payout", "Ample retained earnings fortify balance sheet for East African branch & digital growth.", "BULLISH"),
        ],
    },
    "IMH": {
        "symbol": "IMH",
        "name": "I&M Group PLC",
        "sector": "Banking",
        "industry": "Regional Corporate & Digital Banking",
        "isin": "KE0000000125",
        "model_type": "bank",
        "reporting_cadence": "Quarterly (CBK Q1/H1/Q3/FY)",
        "shares_m": 1_653.6,
        "beta": 0.86,
        "default_price": 31.20,
        "search_aliases": ["I&M Group", "I&M Bank", "IMH"],
        "summary": (
            "Fast-growing regional banking group across Kenya, Rwanda, Tanzania, Uganda, and Mauritius "
            "(Bank One JV), rapidly expanding retail & digital banking via free bank-to-M-PESA transfers."
        ),
        "moat": "High-margin corporate/mid-market loyalty, zero-fee digital retail acquisition strategy, diversified Indian Ocean / EAC footprint.",
        "bull_case": "Double-digit earnings growth, strong dividend climb (KES 1.75 interim Dec 2026!), clean 10.8% NPL ratio, East Africa Capital Partners backing.",
        "bear_case": "Higher marketing/branch investments to win mass-affluent retail share slightly lift near-term operating expenses.",
        "kenya_risks": "Regional FX fluctuations, deposit competition in Kenya's Tier-1/2 mid-market.",
        "bank_kpis": {
            "nim_pct": 7.0,
            "cost_to_income_pct": 46.5,
            "npl_ratio_pct": 10.8,
            "core_capital_rwa_pct": 16.0,
            "ldr_pct": 71.8,
            "nfi_share_pct": 31.0,
            "digital_tx_pct": 89.0,
            "subsidiary_pbt_pct": 28.0,
        },
        "history": [
            _yr("FY21", 29.4, 20.9, 12.4, 8.6, 4.92, 1.50, 415.2, 341.0, 74.2, 62.0, 24.0, 14.2, 1.6),
            _yr("FY22", 35.8, 22.9, 15.0, 11.6, 6.77, 2.25, 436.8, 355.9, 80.9, 66.5, 25.0, 16.8, 1.8),
            _yr("FY23", 42.8, 28.6, 16.7, 13.3, 7.63, 2.55, 579.7, 484.3, 95.4, 82.0, 28.5, 19.5, 2.1),
            _yr("FY24", 48.2, 33.4, 20.6, 15.4, 8.85, 2.80, 588.4, 482.2, 106.2, 86.0, 27.0, 22.4, 2.2),
            _yr("FY25", 53.6, 37.0, 23.8, 17.8, 10.22, 3.25, 628.0, 509.0, 119.0, 94.0, 26.2, 25.6, 2.4),
        ],
        "estimates": {
            "next_period_label": "Q4/FY26E",
            "next_period_rev_growth_pct": 11.2,
            "next_period_eps_growth_pct": 12.4,
            "ntm_rev_growth_pct": 10.8,
            "ntm_eps_growth_pct": 11.8,
            "yr2_rev_growth_pct": 10.0,
            "yr2_eps_growth_pct": 11.0,
            "long_term_rev_growth_pct": 9.8,
            "long_term_net_margin_pct": 33.0,
            "target_exit_pe": 4.8,
            "target_exit_pb": 0.72,
            "payout_ratio_target_pct": 38.0,
        },
        "announcements": [
            _ann("2026-12-15", "DIVIDEND", "I&M Group Book Closure for KES 1.75 Interim Dividend", "Generous interim payout signals strong FY26 profitability across Kenya, Rwanda, and Mauritius.", "BULLISH"),
            _ann("2026-04-13", "EARNINGS", "I&M Group FY25 PAT Jumps 15.6% to KES 17.8B; Retail Customer Base Doubles", "Free digital bank-to-M-PESA transfers accelerated low-cost deposit mobilization across Kenya.", "BULLISH"),
        ],
    },
    "BKG": {
        "symbol": "BKG",
        "name": "BK Group PLC",
        "sector": "Banking",
        "industry": "Rwanda Cross-Listed Tier-1 Bank",
        "isin": "RW000A1JCYA5",
        "model_type": "bank",
        "reporting_cadence": "Quarterly (BNR/NSE)",
        "shares_m": 923.9,
        "beta": 0.78,
        "default_price": 33.40,
        "search_aliases": ["BK Group", "Bank of Kigali", "BKG"],
        "summary": (
            "Rwanda's #1 financial services group (Bank of Kigali, BK General Insurance, BK Capital, BK Techouse) "
            "cross-listed on the NSE with high ROE (~21%), low 38% CIR, and very low NPLs (~4%)."
        ),
        "moat": "Dominant ~30%+ banking share in fast-growing Rwanda, superior efficiency (38.5% CIR), pristine 4.1% NPL ratio.",
        "bull_case": "Rwanda's 7%+ GDP growth powers steady 14%+ KES earnings compounding with clean asset quality and ~9% dividend yield.",
        "bear_case": "Low NSE trading liquidity and RWF/KES currency translation swings.",
        "kenya_risks": "Cross-border RWF/KES FX risk and thin daily NSE order book liquidity.",
        "bank_kpis": {
            "nim_pct": 9.2,
            "cost_to_income_pct": 38.5,
            "npl_ratio_pct": 4.1,
            "core_capital_rwa_pct": 19.4,
            "ldr_pct": 88.2,
            "nfi_share_pct": 29.0,
            "digital_tx_pct": 86.0,
            "subsidiary_pbt_pct": 12.0,
        },
        "history": [
            _yr("FY21", 19.2, 14.1, 8.0, 5.8, 6.28, 2.85, 178.4, 145.6, 32.8, 26.0, 14.0, 8.2, 1.1),
            _yr("FY22", 21.8, 15.8, 9.5, 6.9, 7.47, 3.30, 208.0, 171.2, 36.8, 30.2, 15.5, 9.6, 1.2),
            _yr("FY23", 25.4, 18.2, 11.4, 8.3, 8.98, 3.05, 242.5, 200.5, 42.0, 35.0, 17.0, 11.2, 1.3),
            _yr("FY24", 27.6, 19.8, 12.6, 9.1, 9.85, 3.10, 268.0, 220.4, 47.6, 38.4, 16.5, 12.6, 1.4),
            _yr("FY25", 30.4, 21.9, 14.1, 10.2, 11.04, 3.40, 296.0, 242.0, 54.0, 42.5, 16.0, 14.0, 1.5),
        ],
        "estimates": {
            "next_period_label": "Q4/FY26E",
            "next_period_rev_growth_pct": 10.6,
            "next_period_eps_growth_pct": 11.8,
            "ntm_rev_growth_pct": 10.2,
            "ntm_eps_growth_pct": 11.5,
            "yr2_rev_growth_pct": 9.8,
            "yr2_eps_growth_pct": 10.8,
            "long_term_rev_growth_pct": 9.5,
            "long_term_net_margin_pct": 33.5,
            "target_exit_pe": 4.5,
            "target_exit_pb": 0.90,
            "payout_ratio_target_pct": 35.0,
        },
        "announcements": [
            _ann("2026-04-08", "EARNINGS", "BK Group FY25 Profit Climbs 12.1% with Industry-Leading 4.1% NPL Ratio", "Rwanda's top lender maintained ~20% ROE and 38.5% cost-to-income efficiency across banking and insurance.", "BULLISH"),
        ],
    },
    "JUB": {
        "symbol": "JUB",
        "name": "Jubilee Holdings Ltd",
        "sector": "Insurance",
        "industry": "Composite Insurance & Asset Management",
        "isin": "KE0000000273",
        "model_type": "insurer",
        "reporting_cadence": "Semi-Annual (H1 Jun / FY Dec)",
        "shares_m": 72.5,
        "beta": 0.76,
        "default_price": 174.50,
        "search_aliases": ["Jubilee Holdings", "Jubilee Insurance", "JUB"],
        "summary": (
            "East Africa's largest insurer by market share and net asset value (BVPS > KES 740!), partnering "
            "with Allianz in general insurance while dominating regional health, life, and pension funds."
        ),
        "moat": "Market leader in East African medical & life insurance, Allianz strategic partnership, massive investment portfolio (Bujagali Energy, bonds).",
        "bull_case": "Trading at ~0.23x P/B and ~3x P/E with KES 14.30+ dividend (~8.2% yield) and strong high-yield investment income.",
        "bear_case": "Medical claims inflation under IFRS 17 and thin daily NSE liquidity.",
        "kenya_risks": "SHA/health insurance transition, medical claims inflation, IFRS 17 earnings volatility.",
        "history": [
            _yr("FY21", 34.2, 12.8, 7.6, 6.8, 93.80, 14.00, 155.1, 114.8, 40.3, 18.0, 2.0, 8.2, 0.8),
            _yr("FY22", 36.8, 13.4, 7.4, 6.5, 89.66, 12.00, 170.2, 124.2, 46.0, 20.5, 1.8, 7.8, 0.9),
            _yr("FY23", 38.4, 14.0, 5.2, 4.3, 59.31, 14.30, 189.6, 139.2, 50.4, 22.0, 1.6, 7.2, 0.8),
            _yr("FY24", 41.2, 15.2, 6.1, 4.9, 67.59, 14.30, 202.0, 148.5, 53.5, 24.5, 1.5, 8.0, 0.8),
            _yr("FY25", 44.6, 16.8, 6.8, 5.4, 74.48, 15.00, 216.0, 158.0, 58.0, 27.0, 1.4, 8.8, 0.9),
        ],
        "estimates": {
            "next_period_label": "H2/FY26E",
            "next_period_rev_growth_pct": 8.0,
            "next_period_eps_growth_pct": 9.5,
            "ntm_rev_growth_pct": 7.8,
            "ntm_eps_growth_pct": 9.0,
            "yr2_rev_growth_pct": 7.4,
            "yr2_eps_growth_pct": 8.5,
            "long_term_rev_growth_pct": 7.5,
            "long_term_net_margin_pct": 12.2,
            "target_exit_pe": 3.8,
            "target_exit_pb": 0.35,
            "payout_ratio_target_pct": 25.0,
        },
        "announcements": [
            _ann("2026-04-28", "DIVIDEND", "Jubilee Holdings Lifts Dividend to KES 15.00/sh on Strong Investment Income", "Regional life & medical insurance growth plus fixed-income returns lifted FY25 profit 10.2%.", "BULLISH"),
        ],
    },
    "BAMB": {
        "symbol": "BAMB",
        "name": "Bamburi Cement PLC",
        "sector": "Construction & Allied",
        "industry": "Cement & Building Materials (Amsons Group)",
        "isin": "KE0000000059",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Jun / FY Dec)",
        "shares_m": 363.0,
        "beta": 0.80,
        "default_price": 56.00,
        "search_aliases": ["Bamburi Cement", "Amsons", "BAMB"],
        "summary": (
            "Kenya's heritage cement producer acquired by Tanzania's Amsons Group following the Hima Cement "
            "Uganda divestiture, investing in new clinker capacity to slash imported clinker costs."
        ),
        "moat": "Strong Nguvu/PowerPlus brand equity, Mombasa & Athi River plants, Amsons regional clinker & logistics backing.",
        "bull_case": "Clinker vertical integration expands gross margins sharply; affordable housing & infrastructure pipeline drives volumes.",
        "bear_case": "Intense Kenya cement price competition (Devki/National Cement, Mombasa Cement) and reduced free float post-takeover.",
        "kenya_risks": "Coal/power energy cost inflation, intense cement overcapacity, low NSE free float.",
        "history": [
            _yr("FY21", 41.4, 9.8, 2.2, 1.4, 3.80, 3.58, 52.8, 17.5, 35.3, 6.8, 1.2, 5.2, 1.8, ca=19.2, cl=10.4, ebitda=4.6, int_exp=0.18),
            _yr("FY22", 39.0, 7.6, 0.8, 0.2, 0.50, 0.75, 51.2, 16.4, 34.8, 5.4, 1.4, 3.4, 1.5, ca=18.0, cl=10.8, ebitda=3.1, int_exp=0.22),
            _yr("FY23", 22.0, 5.4, 1.4, 0.8, 2.20, 5.47, 48.6, 13.8, 34.8, 10.2, 1.0, 4.2, 1.2, ca=21.4, cl=9.6, ebitda=3.2, int_exp=0.16),
            _yr("FY24", 24.2, 6.4, 2.5, 1.9, 5.23, 5.00, 46.8, 12.2, 34.6, 8.8, 0.8, 4.8, 1.6, ca=19.8, cl=9.0, ebitda=4.2, int_exp=0.12),
            _yr("FY25", 26.8, 7.5, 3.2, 2.3, 6.34, 4.25, 49.0, 13.0, 36.0, 9.4, 1.2, 5.4, 2.1, ca=21.0, cl=9.4, ebitda=5.0, int_exp=0.15),
        ],
        "estimates": {
            "next_period_label": "H2/FY26E",
            "next_period_rev_growth_pct": 8.5,
            "next_period_eps_growth_pct": 11.0,
            "ntm_rev_growth_pct": 8.0,
            "ntm_eps_growth_pct": 10.5,
            "yr2_rev_growth_pct": 7.5,
            "yr2_eps_growth_pct": 9.8,
            "long_term_rev_growth_pct": 7.0,
            "long_term_net_margin_pct": 9.0,
            "target_exit_pe": 9.5,
            "target_exit_pb": 0.65,
            "payout_ratio_target_pct": 65.0,
        },
        "announcements": [
            _ann("2026-04-22", "EXPANSION", "Bamburi Cement Under Amsons Advances Clinker Capacity Upgrade to Boost Margins", "Lower power tariffs and domestic clinker integration lifted FY25 net profit 21% to KES 2.3B.", "BULLISH"),
        ],
    },
    "CARB": {
        "symbol": "CARB",
        "name": "Carbacid Investments PLC",
        "sector": "Manufacturing & Allied",
        "industry": "Industrial Gases (Natural CO2)",
        "isin": "KE0000000117",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Jan / FY Jul)",
        "shares_m": 254.9,
        "beta": 0.62,
        "default_price": 21.80,
        "search_aliases": ["Carbacid", "CARB"],
        "summary": (
            "Pure-play natural carbon dioxide (CO2) producer from Kereita boreholes supplying East Africa's "
            "breweries (EABL) and soft-drink bottlers (Coca-Cola) with fortress 0-debt finances and 45%+ net margins."
        ),
        "moat": "Natural underground CO2 wells (virtually zero feedstock cost), zero long-term debt, 40%+ net margins, and cash/bond hoard.",
        "bull_case": "Debt-free compounder paying KES 2.00+ dividend (~9.2% yield), massive cash reserve + BOC Kenya acquisition optionality.",
        "bear_case": "Customer concentration in regional beverage bottlers and regulatory delays around BOC Kenya deal.",
        "kenya_risks": "Beverage demand slowdowns from excise tax hikes, industrial electricity costs.",
        "history": [
            _yr("FY22", 1.42, 0.96, 0.84, 0.71, 2.78, 1.70, 4.12, 0.44, 3.68, 1.62, 0.0, 0.78, 0.14, ca=2.24, cl=0.22, ebitda=0.96, int_exp=0.01),
            _yr("FY23", 1.70, 1.16, 0.98, 0.82, 3.20, 1.70, 4.56, 0.48, 4.08, 1.95, 0.0, 0.92, 0.16, ca=2.65, cl=0.24, ebitda=1.12, int_exp=0.01),
            _yr("FY24", 1.88, 1.30, 1.06, 0.85, 3.33, 1.70, 4.92, 0.50, 4.42, 2.24, 0.0, 1.02, 0.18, ca=2.96, cl=0.25, ebitda=1.22, int_exp=0.01),
            _yr("FY25", 2.04, 1.42, 1.18, 0.94, 3.69, 1.85, 5.34, 0.52, 4.82, 2.52, 0.0, 1.12, 0.16, ca=3.28, cl=0.26, ebitda=1.34, int_exp=0.01),
            _yr("FY26", 2.22, 1.56, 1.30, 1.04, 4.08, 2.00, 5.82, 0.54, 5.28, 2.86, 0.0, 1.24, 0.18, ca=3.64, cl=0.28, ebitda=1.48, int_exp=0.01),
        ],
        "estimates": {
            "next_period_label": "H1 FY27E",
            "next_period_rev_growth_pct": 8.4,
            "next_period_eps_growth_pct": 9.8,
            "ntm_rev_growth_pct": 8.2,
            "ntm_eps_growth_pct": 9.5,
            "yr2_rev_growth_pct": 7.8,
            "yr2_eps_growth_pct": 9.0,
            "long_term_rev_growth_pct": 7.5,
            "long_term_net_margin_pct": 46.5,
            "target_exit_pe": 7.5,
            "target_exit_pb": 1.45,
            "payout_ratio_target_pct": 52.0,
        },
        "announcements": [
            _ann("2026-12-17", "DIVIDEND", "Carbacid Pays KES 2.00 Final Dividend After Crossing KES 1.0B Net Profit", "Zero-debt balance sheet and KES 2.86B cash/treasury pile funded another record dividend.", "BULLISH"),
        ],
    },
    "TOTL": {
        "symbol": "TOTL",
        "name": "TotalEnergies Marketing Kenya",
        "sector": "Energy & Petroleum",
        "industry": "Fuel Retail, Lubricants & Solar",
        "isin": "KE0000000463",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Jun / FY Dec)",
        "shares_m": 629.5,
        "beta": 0.74,
        "default_price": 22.50,
        "search_aliases": ["TotalEnergies Kenya", "Total Kenya", "TOTL"],
        "summary": (
            "Kenya's premier fuel retail & lubricants network (250+ service stations, Bonjour shops, "
            "aviation fuel, and solar energy solutions) backed by TotalEnergies SE."
        ),
        "moat": "Prime urban service station real estate, high-margin lubricants & Bonjour convenience retail, zero long-term debt.",
        "bull_case": "Trading at ~0.42x P/B and ~4.8x P/E with reliable ~8.5%+ dividend yield and growing non-fuel shop revenue.",
        "bear_case": "EPRA regulated fuel margins cap upside in pump pricing; EV/solar transition is a long-term secular watch.",
        "kenya_risks": "EPRA monthly margin caps, working capital swings on crude oil price spikes.",
        "history": [
            _yr("FY21", 89.2, 9.1, 4.1, 2.74, 4.35, 1.31, 47.0, 18.6, 28.4, 7.4, 0.8, 5.2, 1.8, ca=28.4, cl=17.2, ebitda=5.8, int_exp=0.24),
            _yr("FY22", 122.4, 9.8, 3.8, 2.44, 3.88, 1.92, 68.4, 38.6, 29.8, 8.2, 1.2, 4.8, 1.9, ca=46.2, cl=36.8, ebitda=5.6, int_exp=0.38),
            _yr("FY23", 158.6, 10.6, 4.4, 2.86, 4.54, 1.92, 74.2, 42.4, 31.8, 9.6, 1.1, 5.6, 2.0, ca=50.4, cl=40.2, ebitda=6.2, int_exp=0.45),
            _yr("FY24", 152.0, 11.0, 4.6, 3.02, 4.80, 1.92, 70.8, 37.2, 33.6, 10.8, 0.9, 6.2, 2.1, ca=48.0, cl=35.4, ebitda=6.5, int_exp=0.36),
            _yr("FY25", 160.4, 11.8, 5.0, 3.28, 5.21, 2.10, 74.0, 38.2, 35.8, 12.2, 0.8, 6.8, 2.2, ca=51.2, cl=36.2, ebitda=7.0, int_exp=0.30),
        ],
        "estimates": {
            "next_period_label": "H2/FY26E",
            "next_period_rev_growth_pct": 5.8,
            "next_period_eps_growth_pct": 7.5,
            "ntm_rev_growth_pct": 5.5,
            "ntm_eps_growth_pct": 7.2,
            "yr2_rev_growth_pct": 5.2,
            "yr2_eps_growth_pct": 6.8,
            "long_term_rev_growth_pct": 5.5,
            "long_term_net_margin_pct": 2.1,
            "target_exit_pe": 5.8,
            "target_exit_pb": 0.55,
            "payout_ratio_target_pct": 42.0,
        },
        "announcements": [
            _ann("2026-04-30", "DIVIDEND", "TotalEnergies Kenya Lifts Dividend to KES 2.10/sh as FY25 Profit Rises 8.6%", "Lubricants, aviation, and Bonjour shop revenue expanded gross margins to KES 11.8B.", "BULLISH"),
        ],
    },
    "CTUM": {
        "symbol": "CTUM",
        "name": "Centum Investment Co PLC",
        "sector": "Investment",
        "industry": "Private Equity, Real Estate & Asset Management",
        "isin": "KE0000000265",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Sep / FY Mar)",
        "shares_m": 665.4,
        "beta": 1.02,
        "default_price": 10.45,
        "search_aliases": ["Centum Investment", "Two Rivers", "CTUM"],
        "summary": (
            "East Africa's largest listed investment company holding Two Rivers Development, Sidian/marketable "
            "securities, Vipingo Ridge, and Centum RE — trading at ~0.18x NAV while paying regular & special dividends."
        ),
        "moat": "Prime land bank (Two Rivers SEZ, Vipingo), zero parent-level debt after aggressive deleveraging, ongoing share buybacks.",
        "bull_case": "Massive NAV discount (~KES 58/sh NAV vs KES 10.45 price), parent debt eliminated, and KES 0.78 total dividend in Dec 2026.",
        "bear_case": "Real estate monetization takes years and subsidiary fair-value swings make GAAP EPS lumpy.",
        "kenya_risks": "Real estate absorption cycles, high domestic mortgage costs.",
        "history": [
            _yr("FY22", 14.8, 5.2, 1.1, -1.4, -2.10, 0.59, 108.4, 64.2, 44.2, 4.2, 22.4, 2.8, 1.9, ca=24.0, cl=18.5, ebitda=2.2, int_exp=2.4),
            _yr("FY23", 16.2, 6.0, 2.4, 0.6, 0.90, 0.60, 104.2, 61.4, 42.8, 5.4, 18.2, 3.6, 1.5, ca=25.4, cl=17.2, ebitda=3.4, int_exp=1.9),
            _yr("FY24", 18.4, 7.2, 4.2, 2.6, 3.91, 0.60, 98.6, 56.2, 42.4, 6.8, 12.6, 4.8, 1.4, ca=26.2, cl=15.8, ebitda=5.0, int_exp=1.4),
            _yr("FY25", 19.6, 7.8, 4.6, 2.9, 4.36, 0.65, 96.4, 52.8, 43.6, 8.2, 9.8, 5.2, 1.2, ca=27.8, cl=14.6, ebitda=5.4, int_exp=1.0),
            _yr("FY26", 21.2, 8.6, 5.1, 3.3, 4.96, 0.78, 99.2, 53.0, 46.2, 9.6, 8.4, 5.8, 1.3, ca=29.4, cl=14.0, ebitda=5.9, int_exp=0.8),
        ],
        "estimates": {
            "next_period_label": "H1 FY27E",
            "next_period_rev_growth_pct": 7.4,
            "next_period_eps_growth_pct": 8.5,
            "ntm_rev_growth_pct": 7.0,
            "ntm_eps_growth_pct": 8.0,
            "yr2_rev_growth_pct": 6.8,
            "yr2_eps_growth_pct": 7.5,
            "long_term_rev_growth_pct": 6.5,
            "long_term_net_margin_pct": 15.5,
            "target_exit_pe": 3.5,
            "target_exit_pb": 0.28,
            "payout_ratio_target_pct": 20.0,
        },
        "announcements": [
            _ann("2026-12-18", "DIVIDEND", "Centum Pays KES 0.42 Final + KES 0.36 Special Dividend (Total KES 0.78/sh)", "Backed by debt-free parent balance sheet and Two Rivers SEZ asset monetizations.", "BULLISH"),
        ],
    },
    "NMG": {
        "symbol": "NMG",
        "name": "Nation Media Group PLC",
        "sector": "Commercial & Services",
        "industry": "Media, Broadcasting & Digital Publishing",
        "isin": "KE0000000380",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Jun / FY Dec)",
        "shares_m": 190.3,
        "beta": 0.85,
        "default_price": 14.90,
        "search_aliases": ["Nation Media Group", "NMG", "Daily Nation"],
        "summary": (
            "East Africa's largest independent media house (Daily Nation, Business Daily, NTV, Nation.Africa) "
            "pivoting from legacy print toward digital subscriptions and event/broadcast revenue."
        ),
        "moat": "Dominant news & business journalism brands (Business Daily, Daily Nation), strong debt-free cash balance.",
        "bull_case": "Debt-free balance sheet trading below 0.40x book value; digital subscriptions (Nation.Africa) stabilizing revenue.",
        "bear_case": "Secular print advertising decline and government ad-spend cutbacks pressure top-line growth.",
        "kenya_risks": "Print circulation contraction, public-sector advertising arrears, digital ad competition from global tech.",
        "history": [
            _yr("FY21", 7.6, 6.2, 0.72, 0.49, 2.57, 1.50, 12.4, 4.3, 8.1, 3.1, 0.0, 0.96, 0.32, ca=6.8, cl=3.8, ebitda=1.18, int_exp=0.04),
            _yr("FY22", 7.3, 5.9, 0.48, 0.32, 1.68, 1.50, 12.1, 4.2, 7.9, 2.8, 0.0, 0.82, 0.28, ca=6.5, cl=3.7, ebitda=0.92, int_exp=0.04),
            _yr("FY23", 7.1, 5.6, 0.22, 0.14, 0.74, 0.50, 11.8, 4.1, 7.7, 2.6, 0.0, 0.64, 0.25, ca=6.2, cl=3.6, ebitda=0.68, int_exp=0.03),
            _yr("FY24", 7.0, 5.5, 0.36, 0.26, 1.37, 0.75, 11.7, 3.9, 7.8, 2.8, 0.0, 0.74, 0.22, ca=6.4, cl=3.5, ebitda=0.80, int_exp=0.03),
            _yr("FY25", 7.2, 5.7, 0.46, 0.34, 1.79, 0.80, 12.0, 3.9, 8.1, 3.0, 0.0, 0.84, 0.22, ca=6.7, cl=3.5, ebitda=0.90, int_exp=0.02),
        ],
        "estimates": {
            "next_period_label": "H2/FY26E",
            "next_period_rev_growth_pct": 3.5,
            "next_period_eps_growth_pct": 6.5,
            "ntm_rev_growth_pct": 3.2,
            "ntm_eps_growth_pct": 6.0,
            "yr2_rev_growth_pct": 3.0,
            "yr2_eps_growth_pct": 5.5,
            "long_term_rev_growth_pct": 3.0,
            "long_term_net_margin_pct": 5.0,
            "target_exit_pe": 8.0,
            "target_exit_pb": 0.42,
            "payout_ratio_target_pct": 48.0,
        },
        "announcements": [
            _ann("2026-04-16", "REVENUE", "Nation Media Digital Subscriptions & Cost Controls Support Earnings Turnaround", "Debt-free balance sheet and KES 3.0B cash pile preserve dividend capacity through media transition.", "NEUTRAL"),
        ],
    },
    "BRIT": {
        "symbol": "BRIT",
        "name": "Britam Holdings PLC",
        "sector": "Insurance",
        "industry": "Insurance & Asset Management",
        "isin": "KE2000002192",
        "model_type": "insurer",
        "reporting_cadence": "Semi-Annual (H1 Jun / FY Dec)",
        "shares_m": 2_523.5,
        "beta": 0.96,
        "default_price": 6.20,
        "search_aliases": ["Britam Holdings", "Britam", "BRIT"],
        "summary": (
            "Diversified East & Southern African financial group spanning life/general insurance, "
            "Kenya's top Money Market Fund & wealth manager, and prime Nairobi real estate (Britam Tower)."
        ),
        "moat": "Top-3 Kenya unit trust/MMF asset manager, strong life insurance agency network across 7 African countries.",
        "bull_case": "Sustained multi-year profit turnaround (PAT > KES 3.8B), growing fee-based asset management AUM, trading at ~0.55x book.",
        "bear_case": "Zero dividend payout in recent years while rebuilding statutory solvency & equity buffers.",
        "kenya_risks": "Mark-to-market bond portfolio fluctuations, insurance claims inflation, dividend resumption timing.",
        "history": [
            _yr("FY21", 31.8, 10.4, 1.0, 0.07, 0.03, 0.00, 152.9, 133.7, 19.2, 12.0, 4.8, 4.2, 0.6),
            _yr("FY22", 34.4, 11.8, 2.4, 1.69, 0.67, 0.00, 162.4, 141.2, 21.2, 13.5, 4.2, 5.4, 0.6),
            _yr("FY23", 36.8, 13.0, 4.8, 3.28, 1.30, 0.00, 174.6, 149.8, 24.8, 15.8, 3.6, 6.2, 0.7),
            _yr("FY24", 39.2, 14.2, 5.2, 3.55, 1.41, 0.00, 188.0, 160.2, 27.8, 18.2, 3.2, 6.8, 0.7),
            _yr("FY25", 42.4, 15.6, 5.8, 3.92, 1.55, 0.25, 202.0, 170.5, 31.5, 20.4, 2.8, 7.5, 0.8),
        ],
        "estimates": {
            "next_period_label": "H2/FY26E",
            "next_period_rev_growth_pct": 8.8,
            "next_period_eps_growth_pct": 11.5,
            "ntm_rev_growth_pct": 8.5,
            "ntm_eps_growth_pct": 11.0,
            "yr2_rev_growth_pct": 8.0,
            "yr2_eps_growth_pct": 10.2,
            "long_term_rev_growth_pct": 8.0,
            "long_term_net_margin_pct": 9.5,
            "target_exit_pe": 5.5,
            "target_exit_pb": 0.70,
            "payout_ratio_target_pct": 25.0,
        },
        "announcements": [
            _ann("2026-04-20", "EARNINGS", "Britam FY25 Profit Climbs 10.4% to KES 3.92B; Asset Management AUM Hits Record", "Strong life underwriting and MMF fee income drive return toward dividend resumption.", "BULLISH"),
        ],
    },
    "CIC": {
        "symbol": "CIC",
        "name": "CIC Insurance Group PLC",
        "sector": "Insurance",
        "industry": "Cooperative Insurance & Unit Trusts",
        "isin": "KE2000002317",
        "model_type": "insurer",
        "reporting_cadence": "Semi-Annual (H1 Jun / FY Dec)",
        "shares_m": 2_615.5,
        "beta": 0.88,
        "default_price": 2.38,
        "search_aliases": ["CIC Insurance", "CIC Group", "CIC"],
        "summary": (
            "Kenya's #1 Money Market Fund manager by AUM (CIC Asset Management) and leading cooperative-owned "
            "general/life insurer across Kenya, Uganda, Malawi, and South Sudan."
        ),
        "moat": "Dominant #1 unit trust/MMF brand in Kenya (>KES 75B+ AUM), sticky SACCO/cooperative client distribution.",
        "bull_case": "Fast-growing high-ROE asset management arm, steady ~5.5% dividend yield, trading at ~0.55x book value.",
        "bear_case": "General motor/medical insurance underwriting margins remain competitive and capital-intensive.",
        "kenya_risks": "Motor insurance claims fraud, MMF fee compression, regional FX volatility.",
        "history": [
            _yr("FY21", 19.6, 5.4, 0.96, 0.67, 0.26, 0.00, 41.5, 33.5, 8.0, 5.2, 2.4, 2.2, 0.3),
            _yr("FY22", 22.8, 6.4, 1.54, 1.09, 0.42, 0.13, 46.7, 37.9, 8.8, 6.0, 2.0, 2.8, 0.3),
            _yr("FY23", 25.4, 7.2, 2.18, 1.44, 0.55, 0.13, 50.3, 40.6, 9.7, 6.8, 1.8, 3.2, 0.4),
            _yr("FY24", 27.6, 8.0, 2.45, 1.62, 0.62, 0.13, 54.8, 44.0, 10.8, 7.6, 1.5, 3.6, 0.4),
            _yr("FY25", 30.2, 8.9, 2.82, 1.86, 0.71, 0.16, 59.6, 47.6, 12.0, 8.5, 1.2, 4.1, 0.4),
        ],
        "estimates": {
            "next_period_label": "H2/FY26E",
            "next_period_rev_growth_pct": 9.4,
            "next_period_eps_growth_pct": 11.2,
            "ntm_rev_growth_pct": 9.0,
            "ntm_eps_growth_pct": 10.5,
            "yr2_rev_growth_pct": 8.5,
            "yr2_eps_growth_pct": 9.8,
            "long_term_rev_growth_pct": 8.5,
            "long_term_net_margin_pct": 6.4,
            "target_exit_pe": 5.0,
            "target_exit_pb": 0.70,
            "payout_ratio_target_pct": 25.0,
        },
        "announcements": [
            _ann("2026-04-24", "EARNINGS", "CIC Group FY25 PAT Rises 14.8% to KES 1.86B as MMF AUM Leads Kenya Market", "Asset management fees and improved underwriting lifted EPS to KES 0.71 with dividend up to KES 0.16.", "BULLISH"),
        ],
    },
    "KNRE": {
        "symbol": "KNRE",
        "name": "Kenya Re-Insurance Corp",
        "sector": "Insurance",
        "industry": "Statutory Reinsurance",
        "isin": "KE0000000604",
        "model_type": "insurer",
        "reporting_cadence": "Semi-Annual (H1 Jun / FY Dec)",
        "shares_m": 5_599.6,
        "beta": 0.75,
        "default_price": 1.48,
        "search_aliases": ["Kenya Re", "Kenya Reinsurance", "KNRE"],
        "summary": (
            "Kenya's state-backed statutory reinsurer enjoying mandatory 20% treaty cessions from Kenyan "
            "insurers, trading at ~0.16x book value with a ~10%+ dividend yield."
        ),
        "moat": "Statutory 20% mandatory reinsurance cession in Kenya, debt-free balance sheet, prime Nairobi commercial real estate & treasury portfolio.",
        "bull_case": "Ultra-cheap valuation (~0.16x P/B, ~2x P/E) with KES 0.15+ cash dividend (~10% yield) and high bond investment income.",
        "bear_case": "Bonus share dilution (1:1 in 2024), regional treaty claims volatility, and potential statutory cession review.",
        "kenya_risks": "Mandatory cession renewal legislation, catastrophe claims spikes, state ownership discount.",
        "history": [
            _yr("FY21", 20.6, 5.2, 4.0, 2.97, 0.53, 0.05, 55.9, 19.2, 36.7, 6.2, 0.0, 3.8, 0.3),
            _yr("FY22", 22.8, 5.6, 4.4, 3.62, 0.65, 0.10, 69.8, 28.4, 41.4, 7.4, 0.0, 4.2, 0.3),
            _yr("FY23", 23.4, 5.8, 6.2, 4.98, 0.89, 0.15, 75.2, 29.0, 46.2, 8.6, 0.0, 4.8, 0.3),
            _yr("FY24", 24.6, 6.1, 5.6, 4.25, 0.76, 0.15, 79.4, 30.2, 49.2, 9.4, 0.0, 4.6, 0.3),
            _yr("FY25", 26.2, 6.5, 6.0, 4.55, 0.81, 0.16, 84.0, 31.4, 52.6, 10.6, 0.0, 5.0, 0.3),
        ],
        "estimates": {
            "next_period_label": "H2/FY26E",
            "next_period_rev_growth_pct": 6.5,
            "next_period_eps_growth_pct": 7.4,
            "ntm_rev_growth_pct": 6.2,
            "ntm_eps_growth_pct": 7.0,
            "yr2_rev_growth_pct": 6.0,
            "yr2_eps_growth_pct": 6.8,
            "long_term_rev_growth_pct": 6.0,
            "long_term_net_margin_pct": 17.5,
            "target_exit_pe": 3.0,
            "target_exit_pb": 0.24,
            "payout_ratio_target_pct": 22.0,
        },
        "announcements": [
            _ann("2026-05-04", "DIVIDEND", "Kenya Re Declares KES 0.16/sh Dividend (10.8% Gross Yield) on KES 4.55B PAT", "Investment income from government bonds and regional treaties cushioned claims.", "BULLISH"),
        ],
    },
    "NSE": {
        "symbol": "NSE",
        "name": "Nairobi Securities Exchange PLC",
        "sector": "Investment Services",
        "industry": "Capital Markets Exchange Operator",
        "isin": "KE3000009674",
        "model_type": "corporate",
        "reporting_cadence": "Semi-Annual (H1 Jun / FY Dec)",
        "shares_m": 260.0,
        "beta": 0.82,
        "default_price": 6.45,
        "search_aliases": ["Nairobi Securities Exchange", "NSE PLC"],
        "summary": (
            "The licensed operator of Kenya's equities, bonds, derivatives (NEXT), and ETF exchange — "
            "a pure-play beneficiary of surging 2025/2026 NSE market turnover, IPOs, and retail participation."
        ),
        "moat": "Regulated national exchange monopoly, high operating leverage when equity & bond turnover rises, debt-free balance sheet.",
        "bull_case": "Surging NSE turnover (NASI rally + privatization/IPO pipeline) drives sharp operating leverage and earnings expansion.",
        "bear_case": "High fixed tech/regulatory costs compress margins during low-volume equity bear markets.",
        "kenya_risks": "Foreign investor outflows during global risk-off episodes, delays in state-owned enterprise IPOs.",
        "history": [
            _yr("FY21", 0.62, 0.56, 0.14, 0.13, 0.50, 0.50, 2.38, 0.24, 2.14, 0.96, 0.0, 0.22, 0.06, ca=1.18, cl=0.22, ebitda=0.19, int_exp=0.01),
            _yr("FY22", 0.56, 0.50, 0.02, 0.014, 0.05, 0.20, 2.24, 0.22, 2.02, 0.88, 0.0, 0.12, 0.05, ca=1.08, cl=0.20, ebitda=0.08, int_exp=0.01),
            _yr("FY23", 0.58, 0.52, 0.03, 0.018, 0.07, 0.16, 2.18, 0.21, 1.97, 0.86, 0.0, 0.14, 0.04, ca=1.05, cl=0.19, ebitda=0.09, int_exp=0.01),
            _yr("FY24", 0.72, 0.65, 0.13, 0.116, 0.45, 0.20, 2.28, 0.22, 2.06, 0.98, 0.0, 0.20, 0.05, ca=1.16, cl=0.20, ebitda=0.18, int_exp=0.01),
            _yr("FY25", 0.86, 0.78, 0.21, 0.175, 0.67, 0.30, 2.42, 0.23, 2.19, 1.12, 0.0, 0.26, 0.05, ca=1.30, cl=0.21, ebitda=0.26, int_exp=0.01),
        ],
        "estimates": {
            "next_period_label": "H2/FY26E",
            "next_period_rev_growth_pct": 14.0,
            "next_period_eps_growth_pct": 22.0,
            "ntm_rev_growth_pct": 13.5,
            "ntm_eps_growth_pct": 20.0,
            "yr2_rev_growth_pct": 11.5,
            "yr2_eps_growth_pct": 16.0,
            "long_term_rev_growth_pct": 10.5,
            "long_term_net_margin_pct": 21.5,
            "target_exit_pe": 12.0,
            "target_exit_pb": 1.05,
            "payout_ratio_target_pct": 48.0,
        },
        "announcements": [
            _ann("2026-04-28", "EARNINGS", "NSE PLC FY25 Profit Jumps 51% as Equity & Bond Turnover Surges", "Higher equity trading volumes, new listings pipeline, and treasury income boosted EPS to KES 0.67.", "BULLISH"),
        ],
    },
}

# Sync top-25 blue-chip baseline prices to live Dec 30, 2026 NSE market prices
# and merge the remaining 49 official NSE listings (total 74 official NSE securities).
for _sym, _live_px in LIVE_DEC2026_PRICES_TOP25.items():
    if _sym in _NSE_COMPANY_PROFILES and float(_live_px) > 0:
        _NSE_COMPANY_PROFILES[_sym]["default_price"] = float(_live_px)

for _ext_sym, _ext_prof in EXTENDED_NSE_PROFILES.items():
    if _ext_sym not in _NSE_COMPANY_PROFILES:
        _NSE_COMPANY_PROFILES[_ext_sym] = _ext_prof

# ---------------------------------------------------------------------------
# Plain-English Metric Glossary (Adapted from 1000x Stocks for Kenya NSE)
# ---------------------------------------------------------------------------
METRIC_GLOSSARY: list[dict[str, str]] = [
    {
        "key": "ttm_pe",
        "name": "TTM P/E (Price-to-Earnings)",
        "category": "Valuation",
        "formula": "Share Price / Trailing 12-Month EPS",
        "kenya_guide": "How many years of current profits you pay for the stock. On the NSE, Kenyan banks normally trade at 3.5x–7.0x (much lower than US banks at 12x–15x due to higher KES interest rates), while blue-chip telecom/consumer leaders like SCOM/EABL trade at 11x–16x.",
    },
    {
        "key": "forward_pe",
        "name": "Forward P/E & 2Y Forward P/E",
        "category": "Valuation",
        "formula": "Share Price / Next-12M (or Year-2) Expected EPS",
        "kenya_guide": "A core 1000x Stocks tool: stocks are priced on future earnings, not last year's. If Forward P/E is much lower than TTM P/E, earnings are accelerating.",
    },
    {
        "key": "peg_ratio",
        "name": "PEG Ratio & Forward PEG",
        "category": "Valuation",
        "formula": "P/E Ratio / Expected Annual EPS Growth (%)",
        "kenya_guide": "Connects valuation to growth. Below 1.0 means you are buying growth at a bargain; on the NSE, top banks frequently trade at PEG 0.30–0.60!",
    },
    {
        "key": "pb_ratio",
        "name": "Price-to-Book (P/B) & Justified P/B",
        "category": "Valuation",
        "formula": "Share Price / Book Value per Share (Equity / Shares)",
        "kenya_guide": "THE #1 valuation yardstick for Kenyan banks & insurers. Compare actual P/B against Justified P/B = (ROE - g) / (Ke - g). A bank earning 22% ROE trading at 0.65x P/B is deeply undervalued.",
    },
    {
        "key": "ttm_ps",
        "name": "TTM & Forward P/S (Price-to-Sales)",
        "category": "Valuation",
        "formula": "Market Cap / Annual Revenue",
        "kenya_guide": "Measures price per shilling of sales. Useful for turnaround utilities (KPLC) or high-growth telecom/fintech (SCOM) when net margins are expanding.",
    },
    {
        "key": "ev_ebitda",
        "name": "EV / EBITDA (Non-Banks Only)",
        "category": "Valuation",
        "formula": "(Market Cap + Debt - Cash) / EBITDA",
        "kenya_guide": "Compares operating cash profit across industrial, telecom, energy, and brewery stocks (SCOM, EABL, BAT, KEGN, CARB). Excluded for banks because customer deposits are operating funding, not debt.",
    },
    {
        "key": "roe_pct",
        "name": "ROE (Return on Equity)",
        "category": "Profitability",
        "formula": "Net Income / Shareholders' Equity",
        "kenya_guide": "How efficiently management compounds shareholders' shillings. In Kenya, compare ROE against the 12.5% 10Y bond / ~16–18% Cost of Equity (Ke). Companies sustaining 18%–30% ROE (EQTY, ABSA, SCOM, BAT) create real wealth.",
    },
    {
        "key": "roa_pct",
        "name": "ROA & ROIC",
        "category": "Profitability",
        "formula": "Net Income / Total Assets (ROA); NOPAT / Invested Capital (ROIC)",
        "kenya_guide": "Checks whether high ROE comes from genuine operational brilliance or just heavy leverage. For Kenyan banks, ROA above 2.5%–3.5% is elite.",
    },
    {
        "key": "net_margin_pct",
        "name": "Gross, Operating & Net Margins",
        "category": "Profitability",
        "formula": "Profit / Revenue (%)",
        "kenya_guide": "Shows how many cents of every KES 1.00 of sales survive as profit. Rising margins + rising revenue = 1000x 'double-engine' earnings compounding.",
    },
    {
        "key": "fcf_yield_pct",
        "name": "Free Cash Flow (FCF) Yield (Non-Banks)",
        "category": "Cash & Health",
        "formula": "(Operating Cash Flow - CapEx) / Market Cap",
        "kenya_guide": "Real cash left over to pay NSE dividends or pay down debt. Look for FCF comfortably covering dividends (SCOM, EABL, BAT, CARB). Not applicable to banks.",
    },
    {
        "key": "debt_to_equity",
        "name": "Debt-to-Equity, Current Ratio & Interest Coverage",
        "category": "Cash & Health",
        "formula": "Total Debt / Equity; Current Assets / Current Liabilities; EBIT / Interest",
        "kenya_guide": "Crucial in Kenya's high-rate environment! Companies with low debt and Interest Coverage > 4x survive CBK tightening without slashing dividends.",
    },
    {
        "key": "dividend_yield_net_resident_pct",
        "name": "Net Dividend Yield vs CBK 364-Day T-Bill",
        "category": "Kenya Edge",
        "formula": "(DPS / Price) × 95% (5% Resident WHT) vs 7.65% Net T-Bill",
        "kenya_guide": "Kenya's secret compounding weapon: NSE dividends suffer only 5% Resident WHT (and 0% CGT on capital gains) vs 15% WHT on T-Bills & MMFs. Stocks yielding >8.05% gross beat the 364-day T-Bill in net cash alone!",
    },
    {
        "key": "bank_kpis",
        "name": "Kenya Bank KPIs (NIM, CIR, NPL, CAR, LDR)",
        "category": "Kenya Banks",
        "formula": "NIM = NII/Earning Assets; CIR = OpEx/Income; NPL = Bad Loans/Total Loans",
        "kenya_guide": "Essential for NSE banks: lower CIR (<48% is great; ABSA leads at 36.5%), lower NPL (below 15.4% industry avg; SBIC 8.0%, SCBK 8.6%, EQTY 10.2%), and Core Capital/RWA safely above CBK's 10.5% statutory floor.",
    },
    {
        "key": "margin_of_safety_pct",
        "name": "Triangulated Fair Value & Margin of Safety (%)",
        "category": "Fair Value",
        "formula": "(Fair Value - Market Price) / Fair Value × 100%",
        "kenya_guide": "Blends sector-appropriate valuation models discounted at Kenya's KES Cost of Equity (15.5%–18.5%). Aim for ≥20% Margin of Safety to buffer FX, tax, and liquidity risks.",
    },
]


def _safe_div(num: float | None, den: float | None) -> float | None:
    if num is None or den is None or abs(den) <= 1e-9:
        return None
    return num / den


def _pct_growth(curr: float | None, prev: float | None) -> float | None:
    if curr is None or prev is None or abs(prev) <= 1e-9:
        return None
    if prev < 0 and curr > 0:
        return round(((curr - prev) / abs(prev)) * 100.0, 2)
    return round(((curr - prev) / abs(prev)) * 100.0, 2)


def _cagr_pct(end_val: float, start_val: float, years: float) -> float | None:
    if years <= 0 or start_val <= 0 or end_val <= 0:
        return None
    return round(((end_val / start_val) ** (1.0 / years) - 1.0) * 100.0, 2)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


class KenyaStocksResearchEngine:
    """1000x-inspired Kenyan Stocks (NSE) Fundamental Analysis, Fair Value, Auto-IPO & News Engine."""

    def __init__(
        self,
        *,
        market_hub: MarketDataHub | None = None,
        scraper: KenyaNSEScraper | None = None,
        allow_network: bool | None = None,
        db_path: Path | str | None = None,
    ) -> None:
        self.market_hub = market_hub
        net_allowed = allow_network if allow_network is not None else (
            bool(getattr(market_hub, "allow_network", False)) if market_hub is not None else False
        )
        self.allow_network = net_allowed
        self.scraper = scraper or KenyaNSEScraper(allow_network=net_allowed)
        self.db_path: Path | None = Path(db_path) if db_path is not None else None
        self._lock = threading.RLock()
        self._profiles: dict[str, dict[str, Any]] = dict(_NSE_COMPANY_PROFILES)
        self._company_rss_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._kws_rss_cache: tuple[float, list[dict[str, Any]]] | None = None
        self._last_universe_sync_ts: float = 0.0
        self._last_universe_sync_iso: str = ""
        if self.db_path is not None:
            self._init_ipo_db()
            self._load_persisted_ipos()

    # ------------------------------------------------------------------
    # Dynamic NSE Universe & Automatic IPO Discovery + SQLite Persistence
    # ------------------------------------------------------------------
    def _init_ipo_db(self) -> None:
        if self.db_path is None:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with connect_sqlite(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ke_discovered_ipos (
                    symbol TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    sector TEXT NOT NULL,
                    source TEXT NOT NULL,
                    discovered_at TEXT NOT NULL,
                    profile_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _load_persisted_ipos(self) -> None:
        if self.db_path is None or not self.db_path.exists():
            return
        try:
            with connect_sqlite(self.db_path) as conn:
                rows = conn.execute(
                    "SELECT symbol, profile_json FROM ke_discovered_ipos ORDER BY discovered_at ASC"
                ).fetchall()
            with self._lock:
                for row in rows:
                    sym = str(row["symbol"]).upper().strip()
                    if not sym or sym in _NSE_INDEX_SYMBOLS:
                        continue
                    try:
                        prof = json.loads(str(row["profile_json"]))
                    except Exception:
                        continue
                    if isinstance(prof, dict) and prof.get("history") and prof.get("estimates"):
                        self._profiles[sym] = prof
                        if self.market_hub is not None and hasattr(self.market_hub, "register_nse_quote"):
                            if self.market_hub.get_quote(sym) is None:
                                self.market_hub.register_nse_quote(
                                    symbol=sym,
                                    name=str(prof.get("name", sym)),
                                    price=float(prof.get("default_price", 10.0)),
                                    sector=str(prof.get("sector", "New NSE Listing (IPO)")),
                                    source=str(prof.get("discovered_source", "nse_ipo_db")),
                                )
        except Exception:
            return

    def _persist_ipo_profile(self, symbol: str, prof: dict[str, Any], source: str) -> None:
        if self.db_path is None:
            return
        try:
            self._init_ipo_db()
            with connect_sqlite(self.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO ke_discovered_ipos (symbol, name, sector, source, discovered_at, profile_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(symbol) DO UPDATE SET
                        name = excluded.name,
                        sector = excluded.sector,
                        source = excluded.source,
                        profile_json = excluded.profile_json
                    """,
                    (
                        symbol,
                        str(prof.get("name", symbol)),
                        str(prof.get("sector", "Commercial & Services")),
                        source,
                        str(prof.get("discovered_at", utc_now_iso())),
                        json.dumps(prof, ensure_ascii=False),
                    ),
                )
                conn.commit()
        except Exception:
            return

    def _absorb_new_hub_nse_quotes(self) -> list[str]:
        """Passively detect any newly traded NSE equity appearing in MarketDataHub."""
        if self.market_hub is None:
            return []
        added: list[str] = []
        try:
            nse_quotes = self.market_hub.list_quotes(market=MarketSegment.NSE_KENYA)
        except Exception:
            return []
        for q in nse_quotes:
            sym = str(q.symbol).upper().strip()
            if not sym or sym in _NSE_INDEX_SYMBOLS:
                continue
            if not re.match(r"^[A-Z0-9-]{2,12}$", sym):
                continue
            with self._lock:
                if sym in self._profiles:
                    continue
            if float(q.price) <= 0:
                continue
            self.register_discovered_ipo(
                symbol=sym,
                name=str(q.name or sym),
                price=float(q.price),
                source=str(q.source or "market_hub_nse"),
                fetch_live_fundamentals=False,
            )
            added.append(sym)
        return added

    def all_profiles(self) -> dict[str, dict[str, Any]]:
        """Return the complete live NSE universe (all 74 official listings + any auto-discovered IPOs)."""
        self._absorb_new_hub_nse_quotes()
        with self._lock:
            return dict(self._profiles)

    def register_discovered_ipo(
        self,
        *,
        symbol: str,
        name: str,
        price: float,
        sector: str = "",
        isin: str = "",
        source: str = "nse_auto_ipo",
        fetch_live_fundamentals: bool = True,
    ) -> dict[str, Any]:
        """Build, persist, and register a newly discovered NSE IPO / public listing."""
        sym = symbol.upper().strip()
        if not sym or sym in _NSE_INDEX_SYMBOLS:
            raise ValueError(f"Invalid NSE IPO symbol: {symbol}")

        live_fund: dict[str, Any] = {}
        if fetch_live_fundamentals and self.allow_network:
            try:
                live_fund = self.scraper.scrape_stock_fundamentals(sym) or {}
            except Exception:
                live_fund = {}

        eff_price = float(price) if float(price) > 0 else float(live_fund.get("price") or 10.0)
        eff_name = (name or str(live_fund.get("name") or "") or sym).strip()
        eff_sector = (sector or str(live_fund.get("sector") or "") or "Commercial & Services").strip()
        eff_isin = (isin or str(live_fund.get("isin") or "") or f"KE000000{sym[:4]}").strip()

        mcap_kes = live_fund.get("market_cap_kes")
        if mcap_kes is None and live_fund.get("market_cap_bn"):
            mcap_kes = float(live_fund["market_cap_bn"]) * 1_000_000_000.0
        now_iso = utc_now_iso()
        prof = build_auto_discovered_ipo_profile(
            symbol=sym,
            name=eff_name,
            price=eff_price,
            sector=eff_sector,
            isin=eff_isin,
            pe_ratio=live_fund.get("pe_ratio") or live_fund.get("pe"),
            eps=live_fund.get("eps"),
            dps=live_fund.get("dps"),
            market_cap_kes=mcap_kes,
            profile_text=str(live_fund.get("profile_text") or ""),
            source=source,
            discovered_at=now_iso,
        )
        prof["discovered_at"] = now_iso
        prof["discovered_source"] = source

        with self._lock:
            self._profiles[sym] = prof

        self._persist_ipo_profile(sym, prof, source)

        if self.market_hub is not None and hasattr(self.market_hub, "register_nse_quote"):
            self.market_hub.register_nse_quote(
                symbol=sym,
                name=eff_name,
                price=eff_price,
                sector=eff_sector,
                source=source,
            )
        return prof

    def list_ipos(self) -> list[dict[str, Any]]:
        """Return all recent 2026+ and auto-discovered NSE IPOs with live quote & valuation summary."""
        profiles = self.all_profiles()
        out: list[dict[str, Any]] = []
        for sym, prof in profiles.items():
            if not prof.get("is_ipo") and not prof.get("is_auto_discovered_ipo"):
                continue
            q = self._live_quote(sym)
            out.append(
                {
                    "symbol": sym,
                    "name": prof["name"],
                    "sector": prof["sector"],
                    "isin": prof.get("isin", ""),
                    "price_kes": q["price"],
                    "change_pct": q["change_pct"],
                    "ipo_year": int(prof.get("ipo_year") or 2026),
                    "is_auto_discovered": bool(prof.get("is_auto_discovered_ipo", False)),
                    "source": str(prof.get("discovered_source", "nse_official_2026")),
                    "summary": prof.get("summary", ""),
                }
            )
        out.sort(key=lambda x: (1 if x["is_auto_discovered"] else 0, x["ipo_year"], x["symbol"]), reverse=True)
        return out

    def sync_nse_universe_and_detect_ipos(self, *, force: bool = False) -> dict[str, Any]:
        """Poll live NSE listings (AFX Kwayisi + official nse.co.ke directory) to refresh prices and auto-add new IPOs."""
        now_m = time.monotonic()
        with self._lock:
            if not force and self._last_universe_sync_ts and (now_m - self._last_universe_sync_ts) < 300.0:
                profiles = dict(self._profiles)
                return {
                    "total_companies": len(profiles),
                    "newly_discovered_ipos": [],
                    "updated_prices": 0,
                    "all_ipos": self.list_ipos(),
                    "sources_checked": ["cache"],
                    "synced_at": self._last_universe_sync_iso or utc_now_iso(),
                }

        newly_discovered: list[dict[str, Any]] = []
        updated_prices = 0
        sources_checked: list[str] = []

        # 1. Absorb any new NSE quotes already observed in MarketDataHub
        for hub_sym in self._absorb_new_hub_nse_quotes():
            prof = self._profiles.get(hub_sym)
            if prof:
                newly_discovered.append(
                    {
                        "symbol": hub_sym,
                        "name": prof["name"],
                        "sector": prof["sector"],
                        "price_kes": prof["default_price"],
                        "source": str(prof.get("discovered_source", "market_hub_nse")),
                    }
                )

        # 2. Scrape AFX Kwayisi live NSE board (all live prices, volumes & new tickers)
        board_rows: list[dict[str, Any]] = []
        try:
            board_res = self.scraper.scrape_nse_board(force=force)
            if isinstance(board_res, dict):
                board_rows = list(board_res.get("stocks") or [])
            elif isinstance(board_res, list):
                board_rows = list(board_res)
            sources_checked.append("afx.kwayisi.org/nse")
        except Exception:
            board_rows = []

        board_by_sym: dict[str, dict[str, Any]] = {}
        for row in board_rows:
            sym = str(row.get("symbol", "")).upper().strip()
            if not sym or sym in _NSE_INDEX_SYMBOLS:
                continue
            if not re.match(r"^[A-Z0-9-]{2,12}$", sym):
                continue
            board_by_sym[sym] = row
            px = float(row.get("price") or 0.0)
            chg = float(row.get("change") or 0.0)
            chg_pct = float(row.get("change_pct") or 0.0)
            vol = float(row.get("volume") or 0.0)
            name = str(row.get("name") or sym).strip()

            with self._lock:
                known = sym in self._profiles

            if known:
                if px > 0 and self.market_hub is not None and hasattr(self.market_hub, "register_nse_quote"):
                    prev_px = float(row.get("prev_close") or 0.0) or (px - chg if chg else None)
                    self.market_hub.register_nse_quote(
                        symbol=sym,
                        name=self._profiles[sym]["name"],
                        price=px,
                        sector=str(self._profiles[sym].get("sector", "NSE Listed Equity")),
                        prev_close=prev_px,
                        volume=vol,
                        source="afx_nse",
                    )
                    updated_prices += 1
            elif px > 0:
                prof = self.register_discovered_ipo(
                    symbol=sym,
                    name=name,
                    price=px,
                    source="afx_nse_ipo",
                    fetch_live_fundamentals=True,
                )
                newly_discovered.append(
                    {
                        "symbol": sym,
                        "name": prof["name"],
                        "sector": prof["sector"],
                        "price_kes": prof["default_price"],
                        "source": "afx_nse_ipo",
                    }
                )

        # 3. Scrape official NSE Kenya Listed Companies Directory (nse.co.ke/listed-companies/)
        dir_rows: list[dict[str, Any]] = []
        try:
            dir_rows = self.scraper.scrape_nse_official_directory(force=force) or []
            sources_checked.append("nse.co.ke/listed-companies")
        except Exception:
            dir_rows = []

        for drow in dir_rows:
            sym = str(drow.get("symbol", "")).upper().strip()
            if not sym or sym in _NSE_INDEX_SYMBOLS:
                continue
            if not re.match(r"^[A-Z0-9-]{2,12}$", sym):
                continue
            with self._lock:
                known = sym in self._profiles
            if known:
                continue
            b = board_by_sym.get(sym, {})
            px = float(b.get("price") or 10.0)
            prof = self.register_discovered_ipo(
                symbol=sym,
                name=str(drow.get("name") or b.get("name") or sym).strip(),
                price=px,
                sector=str(drow.get("sector") or "").strip(),
                isin=str(drow.get("isin") or "").strip(),
                source="nse_official_directory_ipo",
                fetch_live_fundamentals=True,
            )
            newly_discovered.append(
                {
                    "symbol": sym,
                    "name": prof["name"],
                    "sector": prof["sector"],
                    "price_kes": prof["default_price"],
                    "source": "nse_official_directory_ipo",
                }
            )

        synced_iso = utc_now_iso()
        with self._lock:
            self._last_universe_sync_ts = now_m
            self._last_universe_sync_iso = synced_iso
            total = len(self._profiles)

        return {
            "total_companies": total,
            "newly_discovered_ipos": newly_discovered,
            "updated_prices": updated_prices,
            "all_ipos": self.list_ipos(),
            "sources_checked": sources_checked,
            "synced_at": synced_iso,
        }

    # ------------------------------------------------------------------
    # Live Price & Macro Helpers
    # ------------------------------------------------------------------
    def _live_quote(self, symbol: str) -> dict[str, Any]:
        sym = symbol.upper().strip()
        prof = self.all_profiles().get(sym)
        price = float(prof["default_price"]) if prof else 0.0
        prev_close = price
        change_pct = 0.0
        volume = 0.0
        source = "nse_baseline"
        if self.market_hub is not None:
            try:
                q = self.market_hub.get_quote(sym)
                if q is not None and float(q.price) > 0:
                    price = float(q.price)
                    prev_close = float(q.prev_close) if float(q.prev_close) > 0 else price
                    change_pct = float(q.change_pct)
                    volume = float(q.volume)
                    source = str(q.source or "market_hub")
            except Exception:
                pass
        return {
            "price": round(price, 2),
            "prev_close": round(prev_close, 2),
            "change_pct": round(change_pct, 2),
            "volume": round(volume, 0),
            "source": source,
        }

    def get_kenya_macro_context(self) -> dict[str, Any]:
        """Return live CBK macro yields, tax rules, FX, and NSE index levels."""
        indices: list[dict[str, Any]] = []
        for idx_sym, default_val in (("NASI", 235.56), ("NSE20", 2485.40), ("NSE25", 4120.80), ("NSE10", 1645.60)):
            q_val = default_val
            q_chg = 0.0
            if self.market_hub is not None:
                try:
                    q = self.market_hub.get_quote(idx_sym)
                    if q is not None and float(q.price) > 0:
                        q_val = float(q.price)
                        q_chg = float(q.change_pct)
                except Exception:
                    pass
            indices.append({"symbol": idx_sym, "value": round(q_val, 2), "change_pct": round(q_chg, 2)})

        usdkes = 130.12
        if self.market_hub is not None:
            try:
                fx = self.market_hub.get_quote("USDKES")
                if fx is not None and float(fx.price) > 0:
                    usdkes = float(fx.price)
            except Exception:
                pass

        profiles = self.all_profiles()
        ipo_count = sum(1 for p in profiles.values() if p.get("is_ipo") or p.get("is_auto_discovered_ipo"))
        return {
            **KENYA_MACRO_BENCHMARKS,
            "usdkes": round(usdkes, 2),
            "nse_indices": indices,
            "covered_companies": len(profiles),
            "ipo_count": ipo_count,
            "auto_ipo_detection": True,
            "updated_at": utc_now_iso(),
        }

    def list_symbols(self) -> list[dict[str, Any]]:
        profiles = self.all_profiles()
        return [
            {
                "symbol": sym,
                "name": p["name"],
                "sector": p["sector"],
                "model_type": p["model_type"],
                "price_kes": self._live_quote(sym)["price"],
                "is_ipo": bool(p.get("is_ipo") or p.get("is_auto_discovered_ipo")),
                "ipo_year": p.get("ipo_year"),
                "is_auto_discovered_ipo": bool(p.get("is_auto_discovered_ipo", False)),
            }
            for sym, p in profiles.items()
        ]

    # ------------------------------------------------------------------
    # Core Ratio, Valuation, Scorecard & Multi-Horizon Computation
    # ------------------------------------------------------------------
    def _compute_company_core(self, symbol: str) -> dict[str, Any]:
        sym = symbol.upper().strip()
        profiles = self.all_profiles()
        prof = profiles.get(sym)
        if prof is None:
            raise KeyError(f"Unsupported NSE symbol: {sym}. Covered: {len(profiles)} NSE listings.")

        quote = self._live_quote(sym)
        price = quote["price"]
        hist: list[dict[str, Any]] = prof["history"]
        latest = hist[-1]
        prev = hist[-2] if len(hist) >= 2 else latest
        prev2 = hist[-3] if len(hist) >= 3 else prev
        earliest = hist[0]
        est = prof["estimates"]
        shares_m = float(prof["shares_m"])
        model_type = str(prof["model_type"])
        is_bank = model_type == "bank"
        is_insurer = model_type == "insurer"
        is_financial = is_bank or is_insurer

        # Market Cap & Enterprise Value (KES Billions)
        mcap_bn = round((price * shares_m) / 1000.0, 2)
        rev = float(latest["revenue_bn"])
        gp = float(latest["gross_profit_bn"])
        op = float(latest["operating_profit_bn"])
        ni = float(latest["net_income_bn"])
        eps = float(latest["eps"])
        dps = float(latest["dps"])
        assets = float(latest["total_assets_bn"])
        liab = float(latest["total_liabilities_bn"])
        eq = float(latest["equity_bn"])
        cash = float(latest["cash_bn"])
        debt = float(latest["total_debt_bn"])
        ocf = float(latest["ocf_bn"])
        capex = float(latest["capex_bn"])
        fcf = round(ocf - capex, 2)
        ebitda = latest.get("ebitda_bn")
        int_exp = latest.get("interest_expense_bn")
        ca = latest.get("current_assets_bn")
        cl = latest.get("current_liabilities_bn")

        # Book Value & Sales per share
        bvps = round((eq * 1000.0) / shares_m, 2)
        sps = round((rev * 1000.0) / shares_m, 2)

        # Forward estimates
        ntm_rev_g = float(est["ntm_rev_growth_pct"])
        ntm_eps_g = float(est["ntm_eps_growth_pct"])
        yr2_rev_g = float(est["yr2_rev_growth_pct"])
        yr2_eps_g = float(est["yr2_eps_growth_pct"])

        fwd_eps_1y = round(eps * (1.0 + ntm_eps_g / 100.0), 2)
        fwd_eps_2y = round(fwd_eps_1y * (1.0 + yr2_eps_g / 100.0), 2)
        fwd_rev_1y = round(rev * (1.0 + ntm_rev_g / 100.0), 2)

        # 26 1000xStocks Metrics + Kenya Extensions
        ttm_pe = round(price / eps, 2) if eps > 0 else None
        forward_pe = round(price / fwd_eps_1y, 2) if fwd_eps_1y > 0 else None
        two_yr_forward_pe = round(price / fwd_eps_2y, 2) if fwd_eps_2y > 0 else None

        ttm_ps = round(mcap_bn / rev, 2) if rev > 0 else None
        forward_ps = round(mcap_bn / fwd_rev_1y, 2) if fwd_rev_1y > 0 else None
        pb_ratio = round(price / bvps, 2) if bvps > 0 else None

        ttm_eps_g = _pct_growth(eps, prev["eps"])
        last_yr_eps_g = _pct_growth(prev["eps"], prev2["eps"])
        ttm_rev_g = _pct_growth(rev, prev["revenue_bn"])
        last_yr_rev_g = _pct_growth(prev["revenue_bn"], prev2["revenue_bn"])

        ttm_vs_ntm_eps_diff = round(ntm_eps_g - ttm_eps_g, 2) if ttm_eps_g is not None else None
        ttm_vs_ntm_rev_diff = round(ntm_rev_g - ttm_rev_g, 2) if ttm_rev_g is not None else None

        two_yr_stack_eps_g = round(((1.0 + ntm_eps_g / 100.0) * (1.0 + yr2_eps_g / 100.0) - 1.0) * 100.0, 2)
        two_yr_stack_rev_g = round(((1.0 + ntm_rev_g / 100.0) * (1.0 + yr2_rev_g / 100.0) - 1.0) * 100.0, 2)

        eps_cagr_3y = _cagr_pct(eps, hist[-4]["eps"], 3.0) if len(hist) >= 4 else None
        rev_cagr_3y = _cagr_pct(rev, hist[-4]["revenue_bn"], 3.0) if len(hist) >= 4 else None
        rev_cagr_4y = _cagr_pct(rev, earliest["revenue_bn"], max(1, len(hist) - 1))

        # PEG & Forward PEG
        peg_ratio = round(ttm_pe / ntm_eps_g, 2) if (ttm_pe is not None and ntm_eps_g > 0.5) else None
        forward_peg = round(forward_pe / yr2_eps_g, 2) if (forward_pe is not None and yr2_eps_g > 0.5) else None

        # Profitability & Returns
        gross_margin_pct = round((gp / rev) * 100.0, 2) if rev > 0 else None
        operating_margin_pct = round((op / rev) * 100.0, 2) if rev > 0 else None
        net_margin_pct = round((ni / rev) * 100.0, 2) if rev > 0 else None

        avg_eq = (eq + float(prev["equity_bn"])) / 2.0
        avg_assets = (assets + float(prev["total_assets_bn"])) / 2.0
        roe_pct = round((ni / avg_eq) * 100.0, 2) if avg_eq > 0 else None
        roa_pct = round((ni / avg_assets) * 100.0, 2) if avg_assets > 0 else None

        # Non-bank enterprise metrics (explicitly None for banks/insurers!)
        ev_bn = None if is_financial else round(mcap_bn + debt - cash, 2)
        ev_ebitda = (
            round(ev_bn / float(ebitda), 2)
            if (ev_bn is not None and ebitda is not None and float(ebitda) > 0)
            else None
        )
        invested_cap = (eq + debt - cash) if not is_financial else None
        nopat = (op * 0.70) if not is_financial else None  # Kenya 30% corporate tax rate
        roic_pct = (
            round((nopat / invested_cap) * 100.0, 2)
            if (nopat is not None and invested_cap is not None and invested_cap > 0)
            else None
        )
        fcf_yield_pct = None if is_financial else (round((fcf / mcap_bn) * 100.0, 2) if mcap_bn > 0 else None)
        fcf_margin_pct = None if is_financial else (round((fcf / rev) * 100.0, 2) if rev > 0 else None)
        debt_to_equity = round(debt / eq, 2) if eq > 0 else None
        liabilities_to_assets_pct = round((liab / assets) * 100.0, 2) if assets > 0 else None
        equity_to_assets_pct = round((eq / assets) * 100.0, 2) if assets > 0 else None
        current_ratio = (
            round(float(ca) / float(cl), 2)
            if (not is_financial and ca is not None and cl is not None and float(cl) > 0)
            else None
        )
        interest_coverage = (
            round(op / float(int_exp), 2)
            if (not is_financial and int_exp is not None and float(int_exp) > 0)
            else None
        )

        # Kenya Dividends & T-Bill Hurdle Edge
        div_yield_gross = round((dps / price) * 100.0, 2) if price > 0 else 0.0
        div_yield_net_res = round(div_yield_gross * (1.0 - KENYA_MACRO_BENCHMARKS["resident_div_wht_pct"] / 100.0), 2)
        div_yield_net_nonres = round(div_yield_gross * (1.0 - KENYA_MACRO_BENCHMARKS["non_resident_div_wht_pct"] / 100.0), 2)
        payout_ratio_pct = round((dps / eps) * 100.0, 2) if eps > 0 else 0.0
        earnings_yield_pct = round((eps / price) * 100.0, 2) if price > 0 else 0.0
        spread_vs_tbill_net = round(div_yield_net_res - KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"], 2)

        # ------------------------------------------------------------------
        # Triangulated Sector-Aware Fair Value (KES Cost of Equity Ke)
        # ------------------------------------------------------------------
        rf = KENYA_MACRO_BENCHMARKS["risk_free_rate_equity_pct"] / 100.0  # 12.5%
        erp = KENYA_MACRO_BENCHMARKS["kenya_erp_pct"] / 100.0  # 5.5%
        beta = float(prof["beta"])
        ke = _clamp(rf + beta * erp, 0.145, 0.205)  # 14.5% - 20.5% KES Cost of Equity
        ke_pct = round(ke * 100.0, 2)

        lt_g = _clamp(float(est["long_term_rev_growth_pct"]) / 100.0, 0.03, 0.13)
        g_term = _clamp(min(lt_g * 0.65, 0.075), 0.04, ke - 0.06)

        valuation_models: list[dict[str, Any]] = []

        # Helper: 2-stage DDM (applies to dividend payers across all sectors)
        def _ddm_2stage() -> float | None:
            if dps <= 0:
                return None
            div_g = _clamp(ntm_eps_g / 100.0 * 0.85, 0.03, 0.12)
            pv_divs = 0.0
            d_t = dps
            for yr in range(1, 6):
                d_t = d_t * (1.0 + div_g)
                pv_divs += d_t / ((1.0 + ke) ** yr)
            tv = (d_t * (1.0 + g_term)) / max(0.05, ke - g_term)
            return round(pv_divs + tv / ((1.0 + ke) ** 5), 2)

        if is_bank or is_insurer:
            roe_dec = _clamp((roe_pct or 12.0) / 100.0, 0.06, 0.30)
            retention = _clamp(1.0 - (payout_ratio_pct / 100.0), 0.10, 0.80)
            sust_g = _clamp(min(roe_dec * retention * 0.55, 0.085), 0.04, ke - 0.055)

            # 1. Justified P/B Model: (ROE - g) / (Ke - g)
            # Apply realistic NSE liquidity/governance hair-cut for sub-12% ROE deep-value stocks
            raw_just_pb = (roe_dec - sust_g) / max(0.05, ke - sust_g)
            # Blend 60% theoretical Justified P/B + 40% NSE historical sector multiple
            target_pb = float(est["target_exit_pb"])
            blended_pb = _clamp(0.55 * raw_just_pb + 0.45 * target_pb, 0.22, 2.20)
            fv_just_pb = round(bvps * blended_pb, 2)
            valuation_models.append(
                {
                    "model": "Justified P/B (ROE vs KES Ke)",
                    "fair_value_kes": fv_just_pb,
                    "weight": 0.35,
                    "detail": f"Blended Fair P/B {blended_pb:.2f}x × BVPS KES {bvps:.2f} (ROE {roe_pct:.1f}%, Ke {ke_pct:.1f}%)",
                }
            )

            # 2. Residual Income / Excess Return Model
            bv_curr = bvps
            pv_ri = 0.0
            for yr in range(1, 6):
                ri_t = (roe_dec - ke) * bv_curr
                pv_ri += ri_t / ((1.0 + ke) ** yr)
                bv_curr = bv_curr * (1.0 + roe_dec * retention)
            # Fade terminal excess return over 5 years
            term_ri = max(-bv_curr * 0.35, ((roe_dec - ke) * 0.40 * bv_curr) / max(0.06, ke - g_term))
            fv_ri = round(max(bvps * 0.25, bvps + pv_ri + term_ri / ((1.0 + ke) ** 5)), 2)
            valuation_models.append(
                {
                    "model": "Residual Income (Excess ROE)",
                    "fair_value_kes": fv_ri,
                    "weight": 0.25,
                    "detail": f"BVPS KES {bvps:.2f} + PV of 5Y Excess Returns above KES Ke ({ke_pct:.1f}%)",
                }
            )

            # 3. Normalized NSE Financial Forward P/E
            target_pe = float(est["target_exit_pe"])
            fv_pe = round(fwd_eps_1y * target_pe, 2)
            valuation_models.append(
                {
                    "model": "Normalized NSE Forward P/E",
                    "fair_value_kes": fv_pe,
                    "weight": 0.25,
                    "detail": f"NTM EPS KES {fwd_eps_1y:.2f} × Normalized NSE P/E {target_pe:.1f}x",
                }
            )

            # 4. 2-Stage DDM
            fv_ddm = _ddm_2stage()
            if fv_ddm is not None:
                valuation_models.append(
                    {
                        "model": "2-Stage Dividend Discount (DDM)",
                        "fair_value_kes": fv_ddm,
                        "weight": 0.15,
                        "detail": f"5Y growing dividends (DPS KES {dps:.2f}) + terminal value @ Ke {ke_pct:.1f}%",
                    }
                )
        else:
            # Non-Financial Corporate Models (1000x + DCF + DDM + Kenya Graham)
            # 1. 1000x 5-Year Discounted Earnings / Multiple Model
            rev_5y = rev * ((1.0 + lt_g) ** 5)
            lt_nm = float(est["long_term_net_margin_pct"]) / 100.0
            ni_5y = rev_5y * lt_nm
            eps_5y = (ni_5y * 1000.0) / shares_m
            exit_pe = float(est["target_exit_pe"])
            term_px_5y = eps_5y * exit_pe
            # PV of 5Y net dividends (5% WHT)
            payout_t = float(est["payout_ratio_target_pct"]) / 100.0
            pv_divs_5y = 0.0
            for yr in range(1, 6):
                eps_y = eps * ((eps_5y / max(0.01, eps)) ** (yr / 5.0))
                div_y = max(0.0, eps_y * payout_t * 0.95)
                pv_divs_5y += div_y / ((1.0 + ke) ** yr)
            fv_1000x = round(term_px_5y / ((1.0 + ke) ** 5) + pv_divs_5y, 2)
            valuation_models.append(
                {
                    "model": "1000x 5Y Earnings & Exit P/E",
                    "fair_value_kes": fv_1000x,
                    "weight": 0.40,
                    "detail": f"Y5 EPS KES {eps_5y:.2f} × {exit_pe:.1f}x exit P/E + net divs, discounted @ {ke_pct:.1f}%",
                }
            )

            # 2. 2-Stage Owner Earnings / FCF DCF
            fcf_ps = (fcf * 1000.0) / shares_m
            if fcf_ps > 0:
                pv_fcf = 0.0
                f_t = fcf_ps
                for yr in range(1, 6):
                    f_t = f_t * (1.0 + lt_g)
                    pv_fcf += f_t / ((1.0 + ke) ** yr)
                tv_fcf = (f_t * (1.0 + g_term)) / max(0.05, ke - g_term)
                net_cash_ps = ((cash - debt) * 1000.0) / shares_m
                fv_dcf = round(max(price * 0.35, pv_fcf + tv_fcf / ((1.0 + ke) ** 5) + net_cash_ps), 2)
                valuation_models.append(
                    {
                        "model": "2-Stage FCF / Owner Earnings DCF",
                        "fair_value_kes": fv_dcf,
                        "weight": 0.30,
                        "detail": f"FCF/sh KES {fcf_ps:.2f} growing {lt_g*100:.1f}% for 5Y + terminal @ Ke {ke_pct:.1f}%",
                    }
                )

            # 3. 2-Stage DDM
            fv_ddm = _ddm_2stage()
            if fv_ddm is not None:
                valuation_models.append(
                    {
                        "model": "2-Stage Dividend Discount (DDM)",
                        "fair_value_kes": fv_ddm,
                        "weight": 0.15,
                        "detail": f"5Y growing DPS (KES {dps:.2f}) + terminal value @ Ke {ke_pct:.1f}%",
                    }
                )

            # 4. Kenya-Adapted Graham Intrinsic Value: sqrt(15 * EPS * BVPS)
            # (US Graham uses 22.5 = 15 P/E × 1.5 P/B; Kenya uses 15.0 = 12.5 P/E × 1.2 P/B for higher Ke)
            if eps > 0 and bvps > 0:
                fv_graham = round(math.sqrt(15.0 * eps * bvps), 2)
                # Cap Graham influence if BVPS is distorted (e.g. KEGN/KPLC massive utility PPE)
                if fv_graham > price * 3.5:
                    fv_graham = round(min(fv_graham, fv_1000x * 1.4), 2)
                valuation_models.append(
                    {
                        "model": "Kenya-Adapted Graham Value",
                        "fair_value_kes": fv_graham,
                        "weight": 0.15,
                        "detail": f"√(15 × EPS {eps:.2f} × BVPS {bvps:.2f}) calibrated for KES rates",
                    }
                )

        # Weighted Composite Fair Value
        total_w = sum(m["weight"] for m in valuation_models) or 1.0
        composite_fv = round(sum(m["fair_value_kes"] * m["weight"] for m in valuation_models) / total_w, 2)
        for m in valuation_models:
            m["weight_pct"] = round((m["weight"] / total_w) * 100.0, 1)
            m["upside_pct"] = round(((m["fair_value_kes"] - price) / price) * 100.0, 1) if price > 0 else 0.0

        upside_pct = round(((composite_fv - price) / price) * 100.0, 1) if price > 0 else 0.0
        mos_pct = round(((composite_fv - price) / composite_fv) * 100.0, 1) if composite_fv > 0 else 0.0
        buy_zone_kes = round(composite_fv * 0.80, 2)  # 20% Margin of Safety entry zone

        if mos_pct >= 25.0:
            verdict = "STRONG BUY"
            verdict_tone = "pos"
        elif mos_pct >= 10.0:
            verdict = "UNDERVALUED"
            verdict_tone = "pos"
        elif mos_pct >= -10.0:
            verdict = "FAIR VALUE"
            verdict_tone = "warn"
        else:
            verdict = "OVERVALUED"
            verdict_tone = "neg"

        # ------------------------------------------------------------------
        # 5-Pillar Quality & Valuation Scorecard (0 - 100)
        # ------------------------------------------------------------------
        # 1. Profitability (0-20)
        p_prof = 0.0
        if roe_pct is not None:
            p_prof += _clamp((roe_pct / 24.0) * 12.0, 0.0, 12.0)
        if net_margin_pct is not None:
            p_prof += _clamp((net_margin_pct / 30.0) * 8.0, 0.0, 8.0)

        # 2. Growth Momentum (0-20)
        p_grow = 0.0
        p_grow += _clamp(((ntm_eps_g + 2.0) / 16.0) * 12.0, 0.0, 12.0)
        p_grow += _clamp(((ntm_rev_g + 2.0) / 14.0) * 8.0, 0.0, 8.0)

        # 3. Balance Sheet & Solvency (0-20)
        p_health = 0.0
        if is_bank and prof.get("bank_kpis"):
            bk = prof["bank_kpis"]
            # Core capital buffer above 10.5% CBK floor
            p_health += _clamp(((bk["core_capital_rwa_pct"] - 10.5) / 7.0) * 8.0, 0.0, 8.0)
            # NPL quality vs 15.4% industry
            p_health += _clamp(((20.0 - bk["npl_ratio_pct"]) / 12.0) * 7.0, 0.0, 7.0)
            # CIR efficiency
            p_health += _clamp(((58.0 - bk["cost_to_income_pct"]) / 20.0) * 5.0, 0.0, 5.0)
        elif is_insurer:
            p_health += _clamp(((equity_to_assets_pct or 15.0) / 35.0) * 12.0, 0.0, 12.0)
            p_health += 8.0 if (debt_to_equity or 0.0) < 0.25 else 4.0
        else:
            p_health += _clamp(((1.8 - (debt_to_equity or 0.0)) / 1.8) * 8.0, 0.0, 8.0)
            p_health += _clamp(((current_ratio or 1.0) / 1.8) * 6.0, 0.0, 6.0)
            p_health += _clamp(((interest_coverage or 3.0) / 10.0) * 6.0, 0.0, 6.0)

        # 4. Valuation & Margin of Safety (0-20)
        p_val = _clamp(((mos_pct + 15.0) / 45.0) * 20.0, 0.0, 20.0)

        # 5. Kenya Dividend & T-Bill Edge (0-20)
        p_div = _clamp((div_yield_net_res / 10.0) * 14.0, 0.0, 14.0)
        if 20.0 <= payout_ratio_pct <= 85.0:
            p_div += 6.0
        elif payout_ratio_pct > 0:
            p_div += 3.0

        score_total = int(round(_clamp(p_prof + p_grow + p_health + p_val + p_div, 0.0, 100.0)))
        score_grade = (
            "A+" if score_total >= 85 else
            "A" if score_total >= 76 else
            "B+" if score_total >= 68 else
            "B" if score_total >= 58 else
            "C+" if score_total >= 48 else "C"
        )

        # ------------------------------------------------------------------
        # Default Multi-Horizon Price Forecasts (Q+1, 1Y, 3Y, 5Y, 10Y)
        # ------------------------------------------------------------------
        multi_horizon = self._build_multi_horizon_table(
            price=price,
            rev=rev,
            eps=eps,
            bvps=bvps,
            shares_m=shares_m,
            est=est,
            is_financial=is_financial,
            resident_wht=True,
        )

        # ------------------------------------------------------------------
        # Kenya 1000x Tool Applicability Panel
        # ------------------------------------------------------------------
        if is_bank:
            tool_fit = {
                "applicable": [
                    "Justified P/B = (ROE - g) / (Ke - g)",
                    "Residual Income (Excess ROE over KES Ke)",
                    "2-Stage Dividend Discount Model (DDM)",
                    "1000x Forward P/E, 2Y Forward P/E, PEG & Bear/Base/Bull Projections",
                    "Kenya Bank KPIs: NIM, Cost-to-Income, NPL Ratio, Core Capital/RWA, LDR, NFI%",
                    "Net Dividend Yield (5% Resident WHT) vs 364-Day CBK T-Bill (7.65% Net)",
                ],
                "excluded_us_tools": [
                    "EV / EBITDA — Excluded: customer deposits are operating funding, not debt.",
                    "Current Ratio & Working Capital — Excluded: bank balance sheets do not split current/non-current assets.",
                    "Unlevered FCF DCF — Excluded: loan origination looks like negative cash flow on cash-flow statements.",
                    "US 22.5 Graham Factor & US 4% Rf — Replaced with KES 12.5% Rf + 5.5% ERP (Ke 15.5%–18.5%).",
                ],
            }
        elif is_insurer:
            tool_fit = {
                "applicable": [
                    "Justified P/B & Embedded Net Asset Value Discount",
                    "Residual Income & Normalized NSE Insurance P/E",
                    "2-Stage Dividend Discount Model (DDM)",
                    "1000x EPS/Revenue Growth Stacks & Bear/Base/Bull Multi-Horizon Predictor",
                    "Net Dividend Yield (5% Resident WHT) vs CBK T-Bill",
                ],
                "excluded_us_tools": [
                    "EV / EBITDA & Current Ratio — Excluded: insurance policy liabilities & float distort enterprise multiples.",
                    "Standard Industrial FCF — Excluded: reserve build and investment float dominate cash flows.",
                ],
            }
        else:
            tool_fit = {
                "applicable": [
                    "All 26 1000x Stocks Ratios (TTM/Fwd/2Y P/E, PEG, P/S, P/B, Margins, ROE, FCF Yield, Growth Stacks)",
                    "1000x 5-Year Discounted Earnings/Exit Multiple Model (Bear / Base / Bull)",
                    "2-Stage Free Cash Flow (Owner Earnings) DCF @ KES Cost of Equity",
                    "EV / EBITDA, ROIC, Debt-to-Equity, Current Ratio & Interest Coverage",
                    "Kenya-Adapted Graham Value √(15 × EPS × BVPS) & 5% WHT Dividend Edge vs T-Bill",
                ],
                "excluded_us_tools": [
                    "US 4% Risk-Free Rate & 22.5 Graham Constant — Replaced with Kenya 12.5% 10Y Bond Rf & 15.0 Graham Constant.",
                    "Quarterly SEC 10-Q Cadence — Adapted to NSE Semi-Annual (H1 / FY) reporting cadence.",
                ],
            }

        ratios = {
            # Exact 1000xStocks 26 Metrics
            "ttm_pe": ttm_pe,
            "forward_pe": forward_pe,
            "two_year_forward_pe": two_yr_forward_pe,
            "ttm_eps_growth_pct": ttm_eps_g,
            "next_year_eps_growth_pct": ntm_eps_g,
            "ttm_rev_growth_pct": ttm_rev_g,
            "next_year_rev_growth_pct": ntm_rev_g,
            "gross_margin_pct": gross_margin_pct,
            "net_margin_pct": net_margin_pct,
            "ttm_ps": ttm_ps,
            "forward_ps": forward_ps,
            "last_year_eps_growth_pct": last_yr_eps_g,
            "ttm_vs_ntm_eps_growth_diff_pct": ttm_vs_ntm_eps_diff,
            "current_period_eps_growth_pct": float(est["next_period_eps_growth_pct"]),
            "two_year_stack_eps_growth_pct": two_yr_stack_eps_g,
            "last_year_rev_growth_pct": last_yr_rev_g,
            "ttm_vs_ntm_rev_growth_diff_pct": ttm_vs_ntm_rev_diff,
            "current_period_rev_growth_pct": float(est["next_period_rev_growth_pct"]),
            "two_year_stack_rev_growth_pct": two_yr_stack_rev_g,
            "peg_ratio": peg_ratio,
            "roe_pct": roe_pct,
            "pb_ratio": pb_ratio,
            "fcf_yield_pct": fcf_yield_pct,
            "forward_peg": forward_peg,
            "dividend_yield_gross_pct": div_yield_gross,
            "payout_ratio_pct": payout_ratio_pct,
            # Additional Core Financial & Kenya Metrics
            "operating_margin_pct": operating_margin_pct,
            "roa_pct": roa_pct,
            "roic_pct": roic_pct,
            "ev_bn": ev_bn,
            "ev_ebitda": ev_ebitda,
            "eps_kes": eps,
            "forward_eps_1y_kes": fwd_eps_1y,
            "forward_eps_2y_kes": fwd_eps_2y,
            "dps_kes": dps,
            "bvps_kes": bvps,
            "sps_kes": sps,
            "eps_cagr_3y_pct": eps_cagr_3y,
            "rev_cagr_3y_pct": rev_cagr_3y,
            "rev_cagr_4y_pct": rev_cagr_4y,
            "earnings_yield_pct": earnings_yield_pct,
            "dividend_yield_net_resident_pct": div_yield_net_res,
            "dividend_yield_net_nonresident_pct": div_yield_net_nonres,
            "spread_vs_tbill_net_pct": spread_vs_tbill_net,
            "beats_tbill_on_div_alone": spread_vs_tbill_net >= 0.0,
            "debt_to_equity": debt_to_equity,
            "current_ratio": current_ratio,
            "interest_coverage": interest_coverage,
            "fcf_margin_pct": fcf_margin_pct,
            "liabilities_to_assets_pct": liabilities_to_assets_pct,
            "equity_to_assets_pct": equity_to_assets_pct,
        }

        balance_sheet_snapshot = {
            "period": latest["period"],
            "market_cap_bn": mcap_bn,
            "revenue_bn": rev,
            "gross_profit_bn": gp,
            "operating_profit_bn": op,
            "net_income_bn": ni,
            "total_assets_bn": assets,
            "total_liabilities_bn": liab,
            "equity_bn": eq,
            "cash_bn": cash,
            "total_debt_bn": debt,
            "net_debt_bn": round(debt - cash, 2),
            "ocf_bn": ocf,
            "capex_bn": capex,
            "fcf_bn": fcf if not is_financial else None,
            "shares_m": shares_m,
        }

        return {
            "symbol": sym,
            "name": prof["name"],
            "sector": prof["sector"],
            "industry": prof["industry"],
            "isin": prof["isin"],
            "model_type": model_type,
            "reporting_cadence": prof["reporting_cadence"],
            "is_ipo": bool(prof.get("is_ipo") or prof.get("is_auto_discovered_ipo")),
            "ipo_year": prof.get("ipo_year"),
            "is_auto_discovered_ipo": bool(prof.get("is_auto_discovered_ipo", False)),
            "beta": beta,
            "cost_of_equity_pct": ke_pct,
            "quote": quote,
            "price_kes": price,
            "market_cap_bn": mcap_bn,
            "fair_value": {
                "composite_kes": composite_fv,
                "upside_pct": upside_pct,
                "margin_of_safety_pct": mos_pct,
                "buy_zone_kes": buy_zone_kes,
                "verdict": verdict,
                "verdict_tone": verdict_tone,
                "cost_of_equity_pct": ke_pct,
                "models": valuation_models,
            },
            "scorecard": {
                "total": score_total,
                "grade": score_grade,
                "pillars": [
                    {"name": "Profitability & ROE", "score": round(p_prof, 1), "max": 20},
                    {"name": "Earnings & Rev Growth", "score": round(p_grow, 1), "max": 20},
                    {"name": "Balance Sheet & Solvency", "score": round(p_health, 1), "max": 20},
                    {"name": "Valuation & MoS", "score": round(p_val, 1), "max": 20},
                    {"name": "Dividend & T-Bill Edge", "score": round(p_div, 1), "max": 20},
                ],
            },
            "ratios": ratios,
            "balance_sheet": balance_sheet_snapshot,
            "bank_kpis": prof.get("bank_kpis"),
            "history": hist,
            "estimates": est,
            "multi_horizon": multi_horizon,
            "thesis": {
                "summary": prof["summary"],
                "moat": prof["moat"],
                "bull_case": prof["bull_case"],
                "bear_case": prof["bear_case"],
                "kenya_risks": prof["kenya_risks"],
            },
            "kenya_tool_fit": tool_fit,
            "default_projection_inputs": {
                "horizon_years": 5.0,
                "rev_growth_pct": float(est["long_term_rev_growth_pct"]),
                "net_margin_pct": float(est["long_term_net_margin_pct"]),
                "exit_multiple": float(est["target_exit_pe"]),
                "multiple_type": "PE",
                "share_change_pct": 0.0,
                "payout_ratio_pct": float(est["payout_ratio_target_pct"]),
                "reinvest_dividends": True,
                "resident_wht": True,
            },
            "updated_at": utc_now_iso(),
        }

    def _build_multi_horizon_table(
        self,
        *,
        price: float,
        rev: float,
        eps: float,
        bvps: float,
        shares_m: float,
        est: dict[str, Any],
        is_financial: bool,
        resident_wht: bool = True,
    ) -> list[dict[str, Any]]:
        """Auto-forecast Bear / Base / Bull price targets for Next Quarter, 1Y, 3Y, 5Y, and 10Y."""
        base_g = float(est["long_term_rev_growth_pct"]) / 100.0
        base_nm = float(est["long_term_net_margin_pct"]) / 100.0
        base_pe = float(est["target_exit_pe"])
        payout = float(est["payout_ratio_target_pct"]) / 100.0
        wht_mult = 0.95 if resident_wht else 0.85
        curr_pe = price / eps if eps > 0 else base_pe

        horizons: tuple[tuple[str, float], ...] = (
            ("Next Quarter (Q+1)", 0.25),
            ("1 Year", 1.0),
            ("3 Years", 3.0),
            ("5 Years", 5.0),
            ("10 Years", 10.0),
        )
        scenarios = {
            "bear": {
                "g": max(0.01, base_g - 0.035),
                "nm": max(0.015, base_nm * 0.86),
                "pe": max(2.2, base_pe * 0.78),
            },
            "base": {
                "g": base_g,
                "nm": base_nm,
                "pe": base_pe,
            },
            "bull": {
                "g": min(0.22, base_g + 0.035),
                "nm": min(0.55, base_nm * 1.12),
                "pe": base_pe * 1.22,
            },
        }

        rows: list[dict[str, Any]] = []
        for label, yrs in horizons:
            row: dict[str, Any] = {"horizon": label, "years": yrs}
            # Smooth convergence from current P/E to target exit P/E over 3 years
            blend = min(1.0, yrs / 3.0)
            for sc_name, sc in scenarios.items():
                rev_t = rev * ((1.0 + sc["g"]) ** yrs)
                # Smooth net margin transition from current margin toward scenario target margin
                curr_nm = (eps * shares_m / 1000.0) / rev if rev > 0 else sc["nm"]
                nm_t = curr_nm + (sc["nm"] - curr_nm) * min(1.0, yrs / 2.5)
                ni_t = rev_t * nm_t
                eps_t = max(0.01, (ni_t * 1000.0) / shares_m)
                eff_pe = curr_pe + (sc["pe"] - curr_pe) * blend
                px_t = round(max(0.10, eps_t * eff_pe), 2)

                # Cumulative net dividends over period
                if yrs < 1.0:
                    cum_divs = round(max(0.0, eps_t * payout * wht_mult * yrs), 2)
                else:
                    cum_divs = 0.0
                    steps = int(round(yrs))
                    for y in range(1, steps + 1):
                        rev_y = rev * ((1.0 + sc["g"]) ** y)
                        nm_y = curr_nm + (sc["nm"] - curr_nm) * min(1.0, y / 2.5)
                        eps_y = max(0.0, (rev_y * nm_y * 1000.0) / shares_m)
                        cum_divs += eps_y * payout * wht_mult
                    cum_divs = round(cum_divs, 2)

                total_val = round(px_t + cum_divs, 2)
                price_upside = round(((px_t - price) / price) * 100.0, 1) if price > 0 else 0.0
                total_upside = round(((total_val - price) / price) * 100.0, 1) if price > 0 else 0.0
                if yrs >= 1.0 and price > 0:
                    price_cagr = round(((px_t / price) ** (1.0 / yrs) - 1.0) * 100.0, 1)
                    total_cagr = round(((total_val / price) ** (1.0 / yrs) - 1.0) * 100.0, 1)
                else:
                    price_cagr = price_upside
                    total_cagr = total_upside

                row[sc_name] = {
                    "price_kes": px_t,
                    "eps_kes": round(eps_t, 2),
                    "exit_pe": round(eff_pe, 2),
                    "cum_net_divs_kes": cum_divs,
                    "total_value_kes": total_val,
                    "price_upside_pct": price_upside,
                    "total_upside_pct": total_upside,
                    "price_cagr_pct": price_cagr,
                    "total_cagr_pct": total_cagr,
                }
            rows.append(row)
        return rows

    # ------------------------------------------------------------------
    # Public API Methods
    # ------------------------------------------------------------------
    def get_screener(
        self,
        *,
        sector: str = "ALL",
        sort_by: str = "score",
        undervalued_only: bool = False,
        beat_tbill_only: bool = False,
        ipos_only: bool = False,
        search: str = "",
    ) -> dict[str, Any]:
        """Screen and rank all NSE public companies (74+ & auto-discovered IPOs) with Fair Value, MoS %, Score & T-Bill Edge."""
        profiles = self.all_profiles()
        rows: list[dict[str, Any]] = []
        sectors: set[str] = set()
        q_search = search.strip().lower()
        sec_filter = sector.strip().upper()

        for sym in profiles:
            c = self._compute_company_core(sym)
            sectors.add(c["sector"])
            if sec_filter and sec_filter != "ALL" and c["sector"].upper() != sec_filter:
                continue
            if undervalued_only and c["fair_value"]["margin_of_safety_pct"] < 10.0:
                continue
            if beat_tbill_only and not c["ratios"]["beats_tbill_on_div_alone"]:
                continue
            if ipos_only and not c.get("is_ipo"):
                continue
            if q_search and (q_search not in sym.lower() and q_search not in c["name"].lower() and q_search not in c["sector"].lower()):
                continue

            h5 = next((h for h in c["multi_horizon"] if h["years"] == 5.0), None)
            rows.append(
                {
                    "symbol": sym,
                    "name": c["name"],
                    "sector": c["sector"],
                    "model_type": c["model_type"],
                    "is_ipo": bool(c.get("is_ipo", False)),
                    "ipo_year": c.get("ipo_year"),
                    "is_auto_discovered_ipo": bool(c.get("is_auto_discovered_ipo", False)),
                    "price_kes": c["price_kes"],
                    "change_pct": c["quote"]["change_pct"],
                    "market_cap_bn": c["market_cap_bn"],
                    "fair_value_kes": c["fair_value"]["composite_kes"],
                    "upside_pct": c["fair_value"]["upside_pct"],
                    "margin_of_safety_pct": c["fair_value"]["margin_of_safety_pct"],
                    "verdict": c["fair_value"]["verdict"],
                    "verdict_tone": c["fair_value"]["verdict_tone"],
                    "score": c["scorecard"]["total"],
                    "grade": c["scorecard"]["grade"],
                    "ttm_pe": c["ratios"]["ttm_pe"],
                    "forward_pe": c["ratios"]["forward_pe"],
                    "pb_ratio": c["ratios"]["pb_ratio"],
                    "peg_ratio": c["ratios"]["peg_ratio"],
                    "roe_pct": c["ratios"]["roe_pct"],
                    "net_margin_pct": c["ratios"]["net_margin_pct"],
                    "div_yield_gross_pct": c["ratios"]["dividend_yield_gross_pct"],
                    "div_yield_net_pct": c["ratios"]["dividend_yield_net_resident_pct"],
                    "spread_vs_tbill_net_pct": c["ratios"]["spread_vs_tbill_net_pct"],
                    "beats_tbill": c["ratios"]["beats_tbill_on_div_alone"],
                    "ntm_eps_growth_pct": c["ratios"]["next_year_eps_growth_pct"],
                    "target_5y_base_kes": h5["base"]["price_kes"] if h5 else None,
                    "cagr_5y_total_pct": h5["base"]["total_cagr_pct"] if h5 else None,
                    "npl_ratio_pct": c["bank_kpis"]["npl_ratio_pct"] if c.get("bank_kpis") else None,
                }
            )

        sort_map = {
            "score": lambda r: (r["score"], r["margin_of_safety_pct"]),
            "mos": lambda r: r["margin_of_safety_pct"],
            "upside": lambda r: r["upside_pct"],
            "div_yield": lambda r: r["div_yield_net_pct"],
            "roe": lambda r: r["roe_pct"] or -999.0,
            "pe": lambda r: -(r["ttm_pe"] or 999.0),
            "pb": lambda r: -(r["pb_ratio"] or 999.0),
            "mcap": lambda r: r["market_cap_bn"],
            "cagr5y": lambda r: r["cagr_5y_total_pct"] or -999.0,
        }
        key_fn = sort_map.get(sort_by.lower(), sort_map["score"])
        rows.sort(key=key_fn, reverse=True)

        total_ipos = sum(1 for p in profiles.values() if p.get("is_ipo") or p.get("is_auto_discovered_ipo"))
        return {
            "macro": self.get_kenya_macro_context(),
            "sectors": ["ALL", *sorted(sectors)],
            "count": len(rows),
            "summary": {
                "total_companies": len(profiles),
                "ipo_count": total_ipos,
                "undervalued_count": sum(1 for r in rows if r["margin_of_safety_pct"] >= 10.0),
                "beats_tbill_count": sum(1 for r in rows if r["beats_tbill"]),
                "avg_div_yield_net_pct": round(sum(r["div_yield_net_pct"] for r in rows) / len(rows), 2) if rows else 0.0,
                "top_pick": rows[0]["symbol"] if rows else None,
            },
            "rows": rows,
        }

    def get_company_analysis(self, symbol: str, *, include_news: bool = True, refresh_news: bool = False) -> dict[str, Any]:
        """Full 1-click company deep dive: 26+ ratios, financials, Fair Value, multi-horizon targets, news & glossary."""
        core = self._compute_company_core(symbol)
        if include_news:
            core["news"] = self.get_company_news(symbol, refresh=refresh_news, limit=12)
        else:
            core["news"] = {"items": [], "announcements": [], "corporate_actions": [], "sentiment_summary": {}}
        core["macro"] = self.get_kenya_macro_context()
        core["glossary"] = METRIC_GLOSSARY
        return core

    def run_projection(
        self,
        *,
        symbol: str,
        horizon_years: float = 5.0,
        rev_growth_pct: float | None = None,
        net_margin_pct: float | None = None,
        exit_multiple: float | None = None,
        multiple_type: str = "PE",
        share_change_pct: float = 0.0,
        payout_ratio_pct: float | None = None,
        reinvest_dividends: bool = True,
        resident_wht: bool = True,
    ) -> dict[str, Any]:
        """Interactive 1000x Bear / Base / Bull Future Price & CAGR Calculator for any NSE stock."""
        core = self._compute_company_core(symbol)
        est = core["estimates"]
        price = core["price_kes"]
        rev0 = core["balance_sheet"]["revenue_bn"]
        eq0 = core["balance_sheet"]["equity_bn"]
        shares0_m = core["balance_sheet"]["shares_m"]
        m_type = multiple_type.upper().strip()
        if m_type not in ("PE", "PB"):
            m_type = "PE"

        hrs = _clamp(float(horizon_years), 0.25, 10.0)
        base_g = float(rev_growth_pct if rev_growth_pct is not None else est["long_term_rev_growth_pct"])
        base_nm = float(net_margin_pct if net_margin_pct is not None else est["long_term_net_margin_pct"])
        default_mult = float(est["target_exit_pe"] if m_type == "PE" else est["target_exit_pb"])
        base_mult = float(exit_multiple if exit_multiple is not None else default_mult)
        sh_chg = _clamp(float(share_change_pct), -5.0, 10.0)
        payout = _clamp(float(payout_ratio_pct if payout_ratio_pct is not None else est["payout_ratio_target_pct"]), 0.0, 100.0)
        wht_mult = 0.95 if resident_wht else 0.85

        scenario_cfg = {
            "bear": {
                "label": "Bear (Conservative)",
                "rev_growth_pct": round(max(-5.0, base_g - 3.5), 2),
                "net_margin_pct": round(max(1.0, base_nm * 0.85), 2),
                "exit_multiple": round(max(1.0 if m_type == "PE" else 0.15, base_mult * 0.78), 2),
            },
            "base": {
                "label": "Base (Expected)",
                "rev_growth_pct": round(base_g, 2),
                "net_margin_pct": round(base_nm, 2),
                "exit_multiple": round(base_mult, 2),
            },
            "bull": {
                "label": "Bull (Optimistic)",
                "rev_growth_pct": round(min(30.0, base_g + 3.5), 2),
                "net_margin_pct": round(min(60.0, base_nm * 1.12), 2),
                "exit_multiple": round(base_mult * 1.22, 2),
            },
        }

        curr_nm = core["ratios"]["net_margin_pct"] or base_nm
        curr_mult = (core["ratios"]["ttm_pe"] if m_type == "PE" else core["ratios"]["pb_ratio"]) or base_mult

        results: dict[str, Any] = {}
        for key, cfg in scenario_cfg.items():
            g = cfg["rev_growth_pct"] / 100.0
            nm_target = cfg["net_margin_pct"] / 100.0
            ex_m = cfg["exit_multiple"]

            yearly: list[dict[str, Any]] = []
            shares_acc = 1.0  # Start with 1 share
            cum_divs_cash = 0.0
            eq_curr = eq0
            steps = max(1, int(math.ceil(hrs)))
            frac_last = hrs - (steps - 1) if hrs < steps else 1.0

            end_price = price
            end_eps = core["ratios"]["eps_kes"]
            end_rev = rev0
            end_bvps = core["ratios"]["bvps_kes"]

            for step in range(1, steps + 1):
                t = hrs if step == steps else float(step)
                dt = frac_last if step == steps else 1.0
                rev_t = rev0 * ((1.0 + g) ** t)
                nm_t = (curr_nm / 100.0) + (nm_target - (curr_nm / 100.0)) * min(1.0, t / max(1.0, min(3.0, hrs)))
                ni_t = rev_t * nm_t
                sh_t_m = shares0_m * ((1.0 + sh_chg / 100.0) ** t)
                eps_t = max(0.01, (ni_t * 1000.0) / sh_t_m)
                dps_gross = max(0.0, eps_t * (payout / 100.0) * dt)
                dps_net = dps_gross * wht_mult
                # Retained earnings grow book equity
                retained_bn = max(0.0, ni_t * (1.0 - payout / 100.0) * dt)
                eq_curr += retained_bn
                bvps_t = (eq_curr * 1000.0) / sh_t_m

                blend = min(1.0, t / max(0.25, min(3.0, hrs)))
                eff_m = curr_mult + (ex_m - curr_mult) * blend
                px_t = round(max(0.10, (eps_t * eff_m) if m_type == "PE" else (bvps_t * eff_m)), 2)

                if reinvest_dividends and px_t > 0:
                    shares_acc += (shares_acc * dps_net) / px_t
                cum_divs_cash += dps_net

                val_with_reinv = round(shares_acc * px_t, 2) if reinvest_dividends else round(px_t + cum_divs_cash, 2)
                yearly.append(
                    {
                        "year_label": f"Q+1 ({t:.2f}Y)" if t < 1.0 else f"Year {int(round(t))}",
                        "years": round(t, 2),
                        "revenue_bn": round(rev_t, 2),
                        "net_income_bn": round(ni_t, 2),
                        "eps_kes": round(eps_t, 2),
                        "bvps_kes": round(bvps_t, 2),
                        "net_dps_kes": round(dps_net, 2),
                        "price_kes": px_t,
                        "total_value_kes": val_with_reinv,
                    }
                )
                end_price = px_t
                end_eps = eps_t
                end_rev = rev_t
                end_bvps = bvps_t

            total_val = yearly[-1]["total_value_kes"]
            price_upside = round(((end_price - price) / price) * 100.0, 1) if price > 0 else 0.0
            total_upside = round(((total_val - price) / price) * 100.0, 1) if price > 0 else 0.0
            if hrs >= 1.0 and price > 0:
                price_cagr = round(((end_price / price) ** (1.0 / hrs) - 1.0) * 100.0, 1)
                total_cagr = round(((total_val / price) ** (1.0 / hrs) - 1.0) * 100.0, 1)
            else:
                price_cagr = price_upside
                total_cagr = total_upside

            # Compare vs putting the same KES into a 364-day T-Bill at 7.65% net
            tbill_net_val = round(price * ((1.0 + KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"] / 100.0) ** hrs), 2)
            alpha_vs_tbill_pct = round(total_cagr - KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"], 1) if hrs >= 1.0 else round(total_upside - KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"] * hrs, 1)

            results[key] = {
                **cfg,
                "target_price_kes": end_price,
                "end_eps_kes": round(end_eps, 2),
                "end_bvps_kes": round(end_bvps, 2),
                "end_revenue_bn": round(end_rev, 2),
                "cum_net_divs_kes": round(cum_divs_cash, 2),
                "total_value_kes": total_val,
                "price_upside_pct": price_upside,
                "total_upside_pct": total_upside,
                "price_cagr_pct": price_cagr,
                "total_cagr_pct": total_cagr,
                "tbill_equivalent_kes": tbill_net_val,
                "alpha_vs_tbill_pct": alpha_vs_tbill_pct,
                "beats_tbill": total_val >= tbill_net_val,
                "yearly": yearly,
            }

        return {
            "symbol": core["symbol"],
            "name": core["name"],
            "sector": core["sector"],
            "model_type": core["model_type"],
            "current_price_kes": price,
            "fair_value_kes": core["fair_value"]["composite_kes"],
            "inputs": {
                "horizon_years": hrs,
                "rev_growth_pct": base_g,
                "net_margin_pct": base_nm,
                "exit_multiple": base_mult,
                "multiple_type": m_type,
                "share_change_pct": sh_chg,
                "payout_ratio_pct": payout,
                "reinvest_dividends": reinvest_dividends,
                "resident_wht": resident_wht,
            },
            "scenarios": results,
            "updated_at": utc_now_iso(),
        }

    def compare_stocks(self, symbols: list[str]) -> dict[str, Any]:
        """1000x 3-Stock Side-by-Side Comparison with automatic per-metric winner highlighting."""
        profiles = self.all_profiles()
        cleaned: list[str] = []
        for s in symbols:
            up = s.upper().strip()
            if up in profiles and up not in cleaned:
                cleaned.append(up)
        if not cleaned:
            cleaned = ["SCOM", "EQTY", "KCB"]
        cleaned = cleaned[:3]

        companies = [self._compute_company_core(sym) for sym in cleaned]

        # Comparison rows: (label, category, getter, higher_is_better, fmt)
        specs: list[tuple[str, str, Any, bool | None, str]] = [
            ("Share Price (KES)", "Valuation", lambda c: c["price_kes"], None, "kes"),
            ("Fair Value (KES)", "Valuation", lambda c: c["fair_value"]["composite_kes"], None, "kes"),
            ("Margin of Safety %", "Valuation", lambda c: c["fair_value"]["margin_of_safety_pct"], True, "pct"),
            ("1000x Quality Score", "Score", lambda c: c["scorecard"]["total"], True, "score"),
            ("TTM P/E", "Valuation", lambda c: c["ratios"]["ttm_pe"], False, "x"),
            ("Forward P/E", "Valuation", lambda c: c["ratios"]["forward_pe"], False, "x"),
            ("2-Year Forward P/E", "Valuation", lambda c: c["ratios"]["two_year_forward_pe"], False, "x"),
            ("Price-to-Book (P/B)", "Valuation", lambda c: c["ratios"]["pb_ratio"], False, "x"),
            ("TTM Price-to-Sales", "Valuation", lambda c: c["ratios"]["ttm_ps"], False, "x"),
            ("PEG Ratio", "Valuation", lambda c: c["ratios"]["peg_ratio"], False, "x"),
            ("ROE %", "Profitability", lambda c: c["ratios"]["roe_pct"], True, "pct"),
            ("ROA %", "Profitability", lambda c: c["ratios"]["roa_pct"], True, "pct"),
            ("Net Margin %", "Profitability", lambda c: c["ratios"]["net_margin_pct"], True, "pct"),
            ("TTM Rev Growth %", "Growth", lambda c: c["ratios"]["ttm_rev_growth_pct"], True, "pct"),
            ("NTM Rev Growth %", "Growth", lambda c: c["ratios"]["next_year_rev_growth_pct"], True, "pct"),
            ("TTM EPS Growth %", "Growth", lambda c: c["ratios"]["ttm_eps_growth_pct"], True, "pct"),
            ("NTM EPS Growth %", "Growth", lambda c: c["ratios"]["next_year_eps_growth_pct"], True, "pct"),
            ("2Y Stack EPS Growth %", "Growth", lambda c: c["ratios"]["two_year_stack_eps_growth_pct"], True, "pct"),
            ("Gross Dividend Yield %", "Kenya Dividends", lambda c: c["ratios"]["dividend_yield_gross_pct"], True, "pct"),
            ("Net Div Yield (5% WHT) %", "Kenya Dividends", lambda c: c["ratios"]["dividend_yield_net_resident_pct"], True, "pct"),
            ("Spread vs Net T-Bill %", "Kenya Dividends", lambda c: c["ratios"]["spread_vs_tbill_net_pct"], True, "pct"),
            ("Payout Ratio %", "Kenya Dividends", lambda c: c["ratios"]["payout_ratio_pct"], None, "pct"),
            ("Debt / Equity", "Balance Sheet", lambda c: c["ratios"]["debt_to_equity"], False, "x"),
            ("5Y Base Target (KES)", "Forecast", lambda c: next((h["base"]["price_kes"] for h in c["multi_horizon"] if h["years"] == 5.0), None), None, "kes"),
            ("5Y Base Total CAGR %", "Forecast", lambda c: next((h["base"]["total_cagr_pct"] for h in c["multi_horizon"] if h["years"] == 5.0), None), True, "pct"),
        ]

        rows: list[dict[str, Any]] = []
        win_counts = {c["symbol"]: 0 for c in companies}
        for label, cat, getter, higher_better, fmt in specs:
            vals = [getter(c) for c in companies]
            winner = None
            if higher_better is not None:
                valid = [(companies[i]["symbol"], v) for i, v in enumerate(vals) if v is not None and (higher_better or v > 0)]
                if len(valid) >= 2:
                    best_sym, _ = (max if higher_better else min)(valid, key=lambda kv: kv[1])
                    winner = best_sym
                    win_counts[best_sym] += 1
            rows.append(
                {
                    "metric": label,
                    "category": cat,
                    "format": fmt,
                    "values": {companies[i]["symbol"]: vals[i] for i in range(len(companies))},
                    "winner": winner,
                }
            )

        overall_winner = max(win_counts.items(), key=lambda kv: kv[1])[0] if win_counts else None
        return {
            "symbols": cleaned,
            "companies": [
                {
                    "symbol": c["symbol"],
                    "name": c["name"],
                    "sector": c["sector"],
                    "model_type": c["model_type"],
                    "price_kes": c["price_kes"],
                    "fair_value_kes": c["fair_value"]["composite_kes"],
                    "verdict": c["fair_value"]["verdict"],
                    "score": c["scorecard"]["total"],
                    "grade": c["scorecard"]["grade"],
                    "metric_wins": win_counts[c["symbol"]],
                }
                for c in companies
            ],
            "overall_winner": overall_winner,
            "rows": rows,
        }

    def run_compound_calculator(
        self,
        *,
        initial_kes: float = 100_000.0,
        monthly_kes: float = 20_000.0,
        years: int = 10,
        annual_return_pct: float = 16.0,
        variance_pct: float = 4.0,
        tbill_net_pct: float | None = None,
        mmf_net_pct: float | None = None,
    ) -> dict[str, Any]:
        """1000x Compound Wealth Calculator in KES with Low/Base/High bands vs Net 364d T-Bill & MMF."""
        init = max(0.0, float(initial_kes))
        monthly = max(0.0, float(monthly_kes))
        yrs = int(_clamp(float(years), 1, 30))
        r_base = _clamp(float(annual_return_pct), 0.0, 50.0)
        var = _clamp(float(variance_pct), 0.0, 15.0)
        r_low = max(0.0, r_base - var)
        r_high = r_base + var
        r_tbill = float(tbill_net_pct if tbill_net_pct is not None else KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"])
        r_mmf = float(mmf_net_pct if mmf_net_pct is not None else KENYA_MACRO_BENCHMARKS["avg_mmf_net_pct"])

        def _simulate(rate_pct: float) -> list[float]:
            r_m = (rate_pct / 100.0) / 12.0
            bal = init
            out = [round(bal, 0)]
            for _ in range(yrs):
                for _m in range(12):
                    bal = bal * (1.0 + r_m) + monthly
                out.append(round(bal, 0))
            return out

        low_s = _simulate(r_low)
        base_s = _simulate(r_base)
        high_s = _simulate(r_high)
        tbill_s = _simulate(r_tbill)
        mmf_s = _simulate(r_mmf)

        yearly: list[dict[str, Any]] = []
        for y in range(0, yrs + 1):
            contributed = round(init + monthly * 12 * y, 0)
            yearly.append(
                {
                    "year": y,
                    "contributed_kes": contributed,
                    "low_kes": low_s[y],
                    "base_kes": base_s[y],
                    "high_kes": high_s[y],
                    "tbill_net_kes": tbill_s[y],
                    "mmf_net_kes": mmf_s[y],
                    "base_gain_kes": round(base_s[y] - contributed, 0),
                }
            )

        end = yearly[-1]
        return {
            "inputs": {
                "initial_kes": init,
                "monthly_kes": monthly,
                "years": yrs,
                "annual_return_pct": r_base,
                "variance_pct": var,
                "low_return_pct": r_low,
                "high_return_pct": r_high,
                "tbill_net_pct": r_tbill,
                "mmf_net_pct": r_mmf,
            },
            "summary": {
                "total_contributed_kes": end["contributed_kes"],
                "low_final_kes": end["low_kes"],
                "base_final_kes": end["base_kes"],
                "high_final_kes": end["high_kes"],
                "base_profit_kes": end["base_gain_kes"],
                "tbill_final_kes": end["tbill_net_kes"],
                "mmf_final_kes": end["mmf_net_kes"],
                "edge_over_tbill_kes": round(end["base_kes"] - end["tbill_net_kes"], 0),
                "edge_over_mmf_kes": round(end["base_kes"] - end["mmf_net_kes"], 0),
                "nse_cgt_saved_note": "0% Capital Gains Tax on NSE equities vs 15% WHT already deducted from T-Bill & MMF lines.",
            },
            "yearly": yearly,
        }

    def compute_nse_trade_fees(
        self,
        *,
        amount_kes: float = 50_000.0,
        share_price_kes: float = 32.85,
        include_proposed_cdsc_hike: bool = False,
    ) -> dict[str, Any]:
        """Exact 2026 CMA / NSE / CDSC / Stamp Duty brokerage & round-trip breakeven calculator."""
        gross = max(100.0, float(amount_kes))
        px = max(0.05, float(share_price_kes))
        shares = int(gross // px)
        actual_gross = round(shares * px, 2) if shares > 0 else round(gross, 2)

        # Tiered CMA brokerage schedule
        broker_rate = 0.0176 if actual_gross <= 100_000.0 else 0.0150
        nse_rate = 0.0012
        cma_rate = 0.0012
        cdsc_rate = 0.0012 if include_proposed_cdsc_hike else 0.0008
        icf_gf_rate = 0.0002  # 0.01% ICF + 0.01% CDSC Guarantee Fund

        broker_fee = round(actual_gross * broker_rate, 2)
        nse_fee = round(actual_gross * nse_rate, 2)
        cma_fee = round(actual_gross * cma_rate, 2)
        cdsc_fee = round(actual_gross * cdsc_rate, 2)
        icf_fee = round(actual_gross * icf_gf_rate, 2)
        # Stamp duty: KES 2 per KES 10,000 (or part thereof)
        stamp_duty = round(math.ceil(actual_gross / 10_000.0) * 2.0, 2)

        one_side_fees = round(broker_fee + nse_fee + cma_fee + cdsc_fee + icf_fee + stamp_duty, 2)
        one_side_pct = round((one_side_fees / actual_gross) * 100.0, 3) if actual_gross > 0 else 0.0
        total_buy_cost = round(actual_gross + one_side_fees, 2)

        # Round-trip breakeven sell price
        # Sell proceeds net = P_sell * shares * (1 - fee_rate) - stamp_duty >= total_buy_cost
        total_rate = broker_rate + nse_rate + cma_rate + cdsc_rate + icf_gf_rate
        breakeven_gross = (total_buy_cost + stamp_duty) / max(0.5, 1.0 - total_rate)
        breakeven_price = round(breakeven_gross / max(1, shares), 2) if shares > 0 else round(px * (1.0 + 2 * total_rate), 2)
        breakeven_gain_pct = round(((breakeven_price - px) / px) * 100.0, 2) if px > 0 else 0.0

        return {
            "gross_trade_kes": actual_gross,
            "share_price_kes": px,
            "shares_estimated": shares,
            "tier": "≤ KES 100,000 (1.76% brokerage)" if actual_gross <= 100_000.0 else "> KES 100,000 (1.50% brokerage)",
            "breakdown_one_side": {
                "brokerage_kes": broker_fee,
                "brokerage_pct": round(broker_rate * 100.0, 2),
                "nse_levy_kes": nse_fee,
                "cma_levy_kes": cma_fee,
                "cdsc_fee_kes": cdsc_fee,
                "icf_gf_levy_kes": icf_fee,
                "stamp_duty_kes": stamp_duty,
                "total_one_side_kes": one_side_fees,
                "total_one_side_pct": one_side_pct,
            },
            "total_buy_outlay_kes": total_buy_cost,
            "round_trip_fees_est_kes": round(one_side_fees * 2.0, 2),
            "breakeven_sell_price_kes": breakeven_price,
            "breakeven_move_pct": breakeven_gain_pct,
            "cgt_kes": 0.0,
            "note": (
                f"To break even after buying & selling KES {actual_gross:,.0f} of shares at KES {px:.2f}, "
                f"price must rise +{breakeven_gain_pct:.2f}% to KES {breakeven_price:.2f}. NSE Capital Gains Tax is 0%."
            ),
        }

    # ------------------------------------------------------------------
    # Live Company-Specific News & NSE Corporate Announcements
    # ------------------------------------------------------------------
    def _fetch_rss_feed(self, url: str, source_name: str, limit: int = 8) -> list[dict[str, Any]]:
        if not self.allow_network:
            return []
        out: list[dict[str, Any]] = []
        try:
            r = httpx.get(url, headers=_HTTP_HEADERS, timeout=4.5, follow_redirects=True)
            if r.status_code != 200 or "<item" not in r.text.lower():
                return out
            root = ET.fromstring(r.text)
            for it in root.findall(".//item")[:limit]:
                title = (it.findtext("title") or "").strip()
                if not title:
                    continue
                link = (it.findtext("link") or "").strip()
                pub = (it.findtext("pubDate") or utc_now_iso()).strip()
                raw_desc = it.findtext("description") or ""
                clean_desc = re.sub(r"<[^>]+>", " ", raw_desc)
                clean_desc = re.sub(r"\s+", " ", clean_desc).strip()[:220]
                src = source_name
                src_el = it.find("source")
                if src_el is not None and (src_el.text or "").strip():
                    src = src_el.text.strip()
                tickers, tags, sent, impact = tag_kenya_headline(title)
                hid = f"ke_{hashlib.sha256(f'{src}:{title}'.encode('utf-8')).hexdigest()[:10]}"
                out.append(
                    {
                        "headline_id": hid,
                        "title": title,
                        "summary": clean_desc,
                        "source": src,
                        "url": link,
                        "published_at": pub,
                        "tickers": tickers,
                        "tags": tags,
                        "event_type": tags[0] if tags else "MARKET",
                        "sentiment": sent,
                        "impact": impact,
                        "is_live": True,
                    }
                )
        except Exception:
            return out
        return out

    def _get_kenyan_wallstreet_rss(self, *, refresh: bool = False) -> list[dict[str, Any]]:
        now_m = time.monotonic()
        with self._lock:
            if not refresh and self._kws_rss_cache is not None and (now_m - self._kws_rss_cache[0]) < 300.0:
                return list(self._kws_rss_cache[1])
        items = self._fetch_rss_feed("https://kenyanwallstreet.com/feed/", "Kenyan Wall Street", limit=12)
        with self._lock:
            self._kws_rss_cache = (now_m, items)
        return list(items)

    def _get_company_google_news_rss(self, symbol: str, *, refresh: bool = False) -> list[dict[str, Any]]:
        sym = symbol.upper().strip()
        prof = self.all_profiles().get(sym)
        if not prof or not self.allow_network:
            return []
        now_m = time.monotonic()
        with self._lock:
            cached = self._company_rss_cache.get(sym)
            if not refresh and cached is not None and (now_m - cached[0]) < 300.0:
                return list(cached[1])
        alias = prof["search_aliases"][0]
        query = urllib.parse.quote_plus(f'"{alias}" Kenya NSE OR profit OR revenue OR dividend')
        url = f"https://news.google.com/rss/search?q={query}&hl=en-KE&gl=KE&ceid=KE:en"
        items = self._fetch_rss_feed(url, "Kenya News Wire", limit=6)
        for it in items:
            if sym not in it["tickers"]:
                it["tickers"] = [sym, *it["tickers"]]
        with self._lock:
            self._company_rss_cache[sym] = (now_m, items)
        return list(items)

    def get_company_news(self, symbol: str, *, refresh: bool = False, limit: int = 12) -> dict[str, Any]:
        """Aggregate live & verified company-specific news, earnings, revenue & dividend announcements."""
        sym = symbol.upper().strip()
        prof = self.all_profiles().get(sym)
        if prof is None:
            raise KeyError(f"Unsupported NSE symbol: {sym}")

        aliases_up = [a.upper() for a in prof.get("search_aliases", [prof["name"], sym])]

        # 1. Curated verified corporate announcements (always available instantly!)
        announcements: list[dict[str, Any]] = []
        for idx, ann in enumerate(prof.get("announcements", [])):
            announcements.append(
                {
                    "headline_id": f"ann_{sym.lower()}_{idx}",
                    "symbol": sym,
                    "tickers": [sym],
                    "title": ann["title"],
                    "summary": ann["summary"],
                    "source": ann["source"],
                    "url": "",
                    "published_at": ann["date"],
                    "event_type": ann["event_type"],
                    "tags": [ann["event_type"]],
                    "sentiment": ann["sentiment"],
                    "impact": "HIGH",
                    "is_live": False,
                }
            )

        # 2. Live corporate actions calendar (filtered for this symbol + market-wide)
        all_actions = self.scraper.scrape_corporate_actions(force=refresh)
        sym_actions = [a for a in all_actions if str(a.get("symbol", "")).upper() == sym]

        # 3. Live news wire from KenyaNSEScraper + Kenyan Wall Street + Google News RSS
        live_items: list[dict[str, Any]] = []
        if self.allow_network:
            broad_news = self.scraper.scrape_kenya_news(force=refresh) + self._get_kenyan_wallstreet_rss(refresh=refresh)
            for item in broad_news:
                title_up = str(item.get("title", "")).upper()
                tks = [str(t).upper() for t in item.get("tickers", [])]
                if sym in tks or any(al in title_up for al in aliases_up):
                    live_items.append(
                        {
                            "headline_id": item.get("headline_id", ""),
                            "symbol": sym,
                            "tickers": item.get("tickers", [sym]),
                            "title": item.get("title", ""),
                            "summary": item.get("summary", ""),
                            "source": item.get("source", "Kenya Markets"),
                            "url": item.get("url", ""),
                            "published_at": item.get("published_at", utc_now_iso()),
                            "event_type": (item.get("tags") or ["MARKET"])[0],
                            "tags": item.get("tags", []),
                            "sentiment": item.get("sentiment", "NEUTRAL"),
                            "impact": item.get("impact", "MEDIUM"),
                            "is_live": True,
                        }
                    )
            # Company-targeted Google News Kenya RSS
            live_items.extend(self._get_company_google_news_rss(sym, refresh=refresh))

        # Deduplicate merged stream (live items first, then verified announcements)
        merged: list[dict[str, Any]] = []
        seen: set[str] = set()
        for it in live_items + announcements:
            k = re.sub(r"[^a-z0-9]+", "", str(it.get("title", "")).lower())[:60]
            if not k or k in seen:
                continue
            seen.add(k)
            merged.append(it)
            if len(merged) >= limit:
                break

        bull = sum(1 for x in merged if x.get("sentiment") == "BULLISH")
        bear = sum(1 for x in merged if x.get("sentiment") == "BEARISH")
        neut = len(merged) - bull - bear
        overall_sent = "BULLISH" if bull > bear else ("BEARISH" if bear > bull else "NEUTRAL")

        return {
            "symbol": sym,
            "company_name": prof["name"],
            "count": len(merged),
            "live_count": sum(1 for x in merged if x.get("is_live")),
            "sentiment_summary": {
                "overall": overall_sent,
                "bullish": bull,
                "neutral": neut,
                "bearish": bear,
            },
            "corporate_actions": sym_actions,
            "announcements": announcements,
            "items": merged,
            "updated_at": utc_now_iso(),
        }

    def get_market_news(self, *, refresh: bool = False, limit: int = 24) -> dict[str, Any]:
        """Aggregate NSE-wide market news, corporate earnings, dividends & CBK updates."""
        items: list[dict[str, Any]] = []
        if self.allow_network:
            raw = self.scraper.scrape_kenya_news(force=refresh) + self._get_kenyan_wallstreet_rss(refresh=refresh)
            for it in raw:
                items.append(
                    {
                        "headline_id": it.get("headline_id", ""),
                        "tickers": it.get("tickers", ["NASI"]),
                        "title": it.get("title", ""),
                        "summary": it.get("summary", ""),
                        "source": it.get("source", "Kenya Markets"),
                        "url": it.get("url", ""),
                        "published_at": it.get("published_at", utc_now_iso()),
                        "event_type": (it.get("tags") or ["MARKET"])[0],
                        "sentiment": it.get("sentiment", "NEUTRAL"),
                        "impact": it.get("impact", "MEDIUM"),
                        "is_live": True,
                    }
                )

        # Append curated recent 2026 corporate announcements across all NSE public companies & IPOs
        curated: list[dict[str, Any]] = []
        for sym, prof in self.all_profiles().items():
            for idx, ann in enumerate(prof.get("announcements", [])):
                curated.append(
                    {
                        "headline_id": f"ann_{sym.lower()}_{idx}",
                        "tickers": [sym],
                        "title": ann["title"],
                        "summary": ann["summary"],
                        "source": ann["source"],
                        "url": "",
                        "published_at": ann["date"],
                        "event_type": ann["event_type"],
                        "sentiment": ann["sentiment"],
                        "impact": "HIGH",
                        "is_live": False,
                    }
                )
        curated.sort(key=lambda x: str(x.get("published_at", "")), reverse=True)

        merged: list[dict[str, Any]] = []
        seen: set[str] = set()
        for it in items + curated:
            k = re.sub(r"[^a-z0-9]+", "", str(it.get("title", "")).lower())[:60]
            if not k or k in seen:
                continue
            seen.add(k)
            merged.append(it)
            if len(merged) >= limit:
                break

        actions = self.scraper.scrape_corporate_actions(force=refresh)
        return {
            "count": len(merged),
            "live_count": sum(1 for x in merged if x.get("is_live")),
            "corporate_actions": actions,
            "items": merged,
            "updated_at": utc_now_iso(),
        }

    def get_metric_glossary(self) -> list[dict[str, str]]:
        return list(METRIC_GLOSSARY)
