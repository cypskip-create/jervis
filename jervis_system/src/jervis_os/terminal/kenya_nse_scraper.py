"""Live Kenya Stock Market (NSE) & Financial News Intelligence Scraper.

Keyless, polite, TTL-cached live scraper covering:
  1. Nairobi Securities Exchange (NSE) live board prices, volumes, daily changes,
     NASI index, YTD return, total market cap & market breadth (afx.kwayisi.org/nse/)
  2. Individual NSE stock live fundamentals & 10-day real price history:
     EPS, P/E, DPS, Dividend Yield, Shares Outstanding, Market Cap (KES), Day High/Low,
     1W/4W/3M/6M/1Y/YTD returns, ISIN, Sector, Industry, Company Profile (afx.kwayisi.org/nse/<sym>.html)
  3. Live NSE Corporate Actions & Dividends Calendar (live.mystocks.co.ke/)
  4. Multi-source Kenyan Financial & Capital Markets News Wire:
     - Business Daily Africa — Markets & Capital Markets
     - Capital FM Business RSS
     - Business Today Kenya RSS
     - Soko Directory RSS
     with automatic NSE ticker tagging, corporate-action tagging, and NLP sentiment.

Every network request uses strict timeouts, polite headers, and clean fallback behavior
so the terminal works reliably both live and offline/in automated tests.
"""

from __future__ import annotations

import hashlib
import html as html_lib
from html.parser import HTMLParser
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..domain.models import utc_now_iso

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-KE,en-US;q=0.9,en;q=0.8",
}

_KENYA_RSS_SOURCES: tuple[tuple[str, str], ...] = (
    ("Capital FM Business", "https://www.capitalfm.co.ke/business/feed/"),
    ("Business Today Kenya", "https://businesstoday.co.ke/feed/"),
    ("Soko Directory", "https://sokodirectory.com/feed/"),
)

_BDA_MARKETS_URLS: tuple[tuple[str, str], ...] = (
    ("Business Daily Markets", "https://www.businessdailyafrica.com/bd/markets"),
    ("Business Daily Capital Markets", "https://www.businessdailyafrica.com/bd/markets/capital-markets"),
)

# Comprehensive NSE ticker & company keyword dictionary for news auto-tagging
_NSE_KEYWORD_MAP: dict[str, str] = {
    "SAFARICOM": "SCOM",
    "M-PESA": "SCOM",
    "MPESA": "SCOM",
    "EQUITY GROUP": "EQTY",
    "EQUITY BANK": "EQTY",
    "KCB GROUP": "KCB",
    "KCB BANK": "KCB",
    "KCB": "KCB",
    "EABL": "EABL",
    "EAST AFRICAN BREWERIES": "EABL",
    "CO-OP BANK": "COOP",
    "CO-OPERATIVE BANK": "COOP",
    "COOP BANK": "COOP",
    "ABSA BANK KENYA": "ABSA",
    "ABSA KENYA": "ABSA",
    "STANDARD CHARTERED": "SCBK",
    "STANCHART": "SCBK",
    "NCBA": "NCBA",
    "BRITISH AMERICAN TOBACCO": "BAT",
    "BAT KENYA": "BAT",
    "STANBIC": "SBIC",
    "KENGEN": "KEGN",
    "KENYA POWER": "KPLC",
    "KPLC": "KPLC",
    "JUBILEE": "JUB",
    "DIAMOND TRUST": "DTK",
    "DTB": "DTK",
    "I&M": "IMH",
    "BAMBURI": "BAMB",
    "CENTUM": "CTUM",
    "CARBACID": "CARB",
    "NATION MEDIA": "NMG",
    "TOTALENERGIES": "TOTL",
    "BRITAM": "BRIT",
    "CIC": "CIC",
    "KENYA RE": "KNRE",
    "BK GROUP": "BKG",
    "KAKUZI": "KUKZ",
    "WILLIAMSON TEA": "WTKL",
    "SASINI": "SASN",
    "UNGA": "UNGA",
    "NASI": "NASI",
    "NSE 20": "NSE20",
    "NAIROBI SECURITIES": "NASI",
    "NSE": "NASI",
    "CENTRAL BANK OF KENYA": "KE_CBR",
    "CBK": "KE_CBR",
    "T-BILL": "KE_TB91",
    "TREASURY BILL": "KE_TB91",
    "TREASURY BOND": "KE_TB364",
    "SHILLING": "USDKES",
    "KENYA PIPELINE": "KPC",
    "KPC": "KPC",
    "QUICK MART": "QMRT",
    "QUICKMART": "QMRT",
    "FAMILY BANK": "FMLY",
    "DANGOTE": "DNTE",
    "SHRI KRISHANA": "SKL",
    "HF GROUP": "HFCB",
    "HFCB": "HFCB",
    "HFCK": "HFCB",
    "BOC KENYA": "BOC",
    "CAR AND GENERAL": "CGEN",
    "CAR & GENERAL": "CGEN",
    "KENYA AIRWAYS": "KQ",
    "CROWN PAINTS": "CRWN",
    "EAST AFRICAN PORTLAND": "PORT",
    "LIBERTY KENYA": "LBTY",
    "SANLAM": "SLAM",
    "AFRICA MEGA AGRICORP": "AMAC",
    "FLAME TREE": "FTGH",
    "LAPTRUST": "LAPR",
    "SATRIX": "SMWF",
    "NEWGOLD": "GLD",
}

_NSE_DIRECT_TICKERS: frozenset[str] = frozenset(
    {
        "SCOM", "EQTY", "KCB", "EABL", "COOP", "ABSA", "SCBK", "NCBA", "BAT",
        "SBIC", "KEGN", "JUB", "BKG", "KPLC", "KPLC-P4", "KPLC-P7", "DTK", "IMH",
        "BAMB", "CTUM", "CARB", "NMG", "TOTL", "BRIT", "CIC", "KNRE", "NSE",
        "KPC", "QMRT", "FMLY", "DNTE", "SKL", "HFCB", "HFCK", "BOC", "CGEN", "KQ",
        "CRWN", "PORT", "CABL", "ARM", "UMME", "LBTY", "SLAM", "OCH", "HAFR",
        "TCL", "KURV", "UNGA", "AMAC", "FTGH", "EVRD", "MSC", "KUKZ", "WTK",
        "WTKL", "KAPC", "SASN", "EGAD", "LIMT", "SMER", "TPSE", "SCAN", "SGL",
        "LKL", "XPRS", "NBV", "UCHM", "DCON", "HBE", "LAPR", "ALP", "TRFC",
        "GLD", "SMWF", "WSAB", "NASI", "NSE20", "NSE25", "NSE10",
    }
)

_KENYA_BULLISH = frozenset(
    {
        "rise", "rises", "surge", "surges", "gain", "gains", "rally", "profit",
        "dividend", "growth", "record", "jump", "beats", "expansion", "debut",
        "oversubscribed", "rebound", "boost", "strong", "higher", "uptick",
    }
)
_KENYA_BEARISH = frozenset(
    {
        "drop", "drops", "fall", "falls", "plunge", "slump", "loss", "losses",
        "decline", "cut", "cuts", "warning", "default", "debt", "inflation",
        "selloff", "sink", "sinks", "weak", "lower", "tumble", "layoff",
    }
)

_CORP_TAG_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("DIVIDEND", ("DIVIDEND", "BOOK CLOSURE", "PAYOUT")),
    ("EARNINGS", ("PROFIT", "EARNINGS", "REVENUE", "RESULTS", "HALF-YEAR", "FULL-YEAR")),
    ("CBK_POLICY", ("CBK", "CENTRAL BANK", "CBR", "MPC", "RATE", "INFLATION")),
    ("TREASURY", ("T-BILL", "TREASURY", "BOND", "BORROWING", "EUROBOND", "MMF", "MONEY MARKET")),
    ("IPO_DEAL", ("IPO", "DEBUT", "LISTING", "ACQUISITION", "MERGER", "DEAL", "PRIVAT")),
    ("BANKING", ("BANK", "LENDER", "LOAN", "CREDIT", "BORROWER", "EQTY", "KCB", "COOP", "ABSA", "SCBK", "NCBA")),
    ("TELECOM", ("SAFARICOM", "M-PESA", "TELECOM", "SCOM", "DATA", "MOBILE")),
    ("ENERGY", ("OIL", "PIPELINE", "KPC", "KENGEN", "KENYA POWER", "KPLC", "POWER", "ENERGY")),
)

# Baseline NSE Kenya fundamentals fallback (used when offline or in sandbox tests)
_NSE_FUNDAMENTALS_BASELINE: dict[str, dict[str, Any]] = {
    "SCOM": {
        "name": "Safaricom PLC",
        "isin": "KE1000001402",
        "sector": "Telecommunication",
        "industry": "Mobile Telecommunications & FinTech (M-PESA)",
        "price": 32.85,
        "eps": 2.39,
        "pe_ratio": 13.77,
        "dps": 2.30,
        "dividend_yield_pct": 7.00,
        "shares_outstanding": "40.1B",
        "market_cap_kes": "KES 1.32T",
        "market_cap_kes_num": 1_320_000_000_000.0,
        "returns": {"1WK": "-0.3%", "4WK": "-4.5%", "3MO": "-11.2%", "6MO": "+4.8%", "1YR": "+16.5%", "YTD": "+15.9%"},
        "profile": "Safaricom PLC is Kenya's #1 listed blue chip by market cap, operating voice, mobile data, fiber, and the M-PESA mobile financial ecosystem across Kenya and Ethiopia.",
    },
    "EQTY": {
        "name": "Equity Group Holdings PLC",
        "isin": "KE0000000554",
        "sector": "Banking",
        "industry": "Regional Commercial Banking",
        "price": 47.25,
        "eps": 11.52,
        "pe_ratio": 4.10,
        "dps": 4.00,
        "dividend_yield_pct": 8.47,
        "shares_outstanding": "3.77B",
        "market_cap_kes": "KES 178.3B",
        "market_cap_kes_num": 178_300_000_000.0,
        "returns": {"1WK": "+0.9%", "4WK": "+3.1%", "3MO": "+8.4%", "6MO": "+12.0%", "1YR": "+24.2%", "YTD": "+21.5%"},
        "profile": "Equity Group Holdings is East & Central Africa's largest financial services group by customer base, operating banking subsidiaries in Kenya, DRC, Uganda, Tanzania, Rwanda, and South Sudan.",
    },
    "KCB": {
        "name": "KCB Group PLC",
        "isin": "KE0000000315",
        "sector": "Banking",
        "industry": "Regional Commercial Banking",
        "price": 41.50,
        "eps": 11.53,
        "pe_ratio": 3.60,
        "dps": 3.00,
        "dividend_yield_pct": 7.23,
        "shares_outstanding": "3.21B",
        "market_cap_kes": "KES 133.4B",
        "market_cap_kes_num": 133_400_000_000.0,
        "returns": {"1WK": "+1.5%", "4WK": "+4.2%", "3MO": "+11.0%", "6MO": "+18.5%", "1YR": "+31.0%", "YTD": "+28.4%"},
        "profile": "KCB Group PLC is East Africa's largest banking group by assets, anchoring corporate, SME, retail, and digital lending across seven regional markets.",
    },
    "EABL": {
        "name": "East African Breweries PLC",
        "isin": "KE0000000216",
        "sector": "Manufacturing & Allied",
        "industry": "Beverages & Brewing",
        "price": 184.00,
        "eps": 13.94,
        "pe_ratio": 13.20,
        "dps": 7.00,
        "dividend_yield_pct": 3.80,
        "shares_outstanding": "790.8M",
        "market_cap_kes": "KES 145.5B",
        "market_cap_kes_num": 145_500_000_000.0,
        "returns": {"1WK": "+1.0%", "4WK": "+2.8%", "3MO": "+6.5%", "6MO": "+14.2%", "1YR": "+22.0%", "YTD": "+19.8%"},
        "profile": "East African Breweries PLC (Diageo subsidiary) is the region's dominant branded beer and spirits manufacturer serving Kenya, Uganda, and Tanzania.",
    },
    "SCBK": {
        "name": "Standard Chartered Bank Kenya",
        "isin": "KE0000000448",
        "sector": "Banking",
        "industry": "Tier-1 Commercial & Wealth Banking",
        "price": 328.75,
        "eps": 48.20,
        "pe_ratio": 6.82,
        "dps": 29.00,
        "dividend_yield_pct": 8.82,
        "shares_outstanding": "377.9M",
        "market_cap_kes": "KES 124.2B",
        "market_cap_kes_num": 124_200_000_000.0,
        "returns": {"1WK": "+0.4%", "4WK": "+2.2%", "3MO": "+9.6%", "6MO": "+16.4%", "1YR": "+34.5%", "YTD": "+31.0%"},
        "profile": "Standard Chartered Bank Kenya is a premier Tier-1 dividend powerhouse focused on corporate, institutional, affluent retail, and wealth management.",
    },
    "COOP": {
        "name": "Co-operative Bank of Kenya",
        "isin": "KE1000001568",
        "sector": "Banking",
        "industry": "Commercial & Cooperative Banking",
        "price": 15.65,
        "eps": 4.01,
        "pe_ratio": 3.90,
        "dps": 1.50,
        "dividend_yield_pct": 9.58,
        "shares_outstanding": "5.87B",
        "market_cap_kes": "KES 91.8B",
        "market_cap_kes_num": 91_800_000_000.0,
        "returns": {"1WK": "+1.6%", "4WK": "+3.9%", "3MO": "+7.2%", "6MO": "+11.5%", "1YR": "+19.4%", "YTD": "+17.2%"},
        "profile": "Co-operative Bank of Kenya serves Kenya's vast SACCO and cooperative movement alongside retail, SME, and corporate banking with consistent dividend payouts.",
    },
    "ABSA": {
        "name": "Absa Bank Kenya PLC",
        "isin": "KE0000000067",
        "sector": "Banking",
        "industry": "Commercial Banking",
        "price": 16.40,
        "eps": 3.57,
        "pe_ratio": 4.60,
        "dps": 1.55,
        "dividend_yield_pct": 9.45,
        "shares_outstanding": "5.43B",
        "market_cap_kes": "KES 89.1B",
        "market_cap_kes_num": 89_100_000_000.0,
        "returns": {"1WK": "+0.9%", "4WK": "+2.5%", "3MO": "+6.8%", "6MO": "+10.4%", "1YR": "+21.1%", "YTD": "+18.6%"},
        "profile": "Absa Bank Kenya PLC is a Tier-1 commercial bank offering retail, business, corporate, investment banking, and wealth solutions across Kenya.",
    },
    "NCBA": {
        "name": "NCBA Group PLC",
        "isin": "KE0000000406",
        "sector": "Banking",
        "industry": "Asset Finance & Digital Banking",
        "price": 46.80,
        "eps": 12.65,
        "pe_ratio": 3.70,
        "dps": 4.75,
        "dividend_yield_pct": 10.15,
        "shares_outstanding": "1.65B",
        "market_cap_kes": "KES 77.1B",
        "market_cap_kes_num": 77_100_000_000.0,
        "returns": {"1WK": "+0.6%", "4WK": "+1.9%", "3MO": "+5.4%", "6MO": "+9.8%", "1YR": "+16.0%", "YTD": "+14.5%"},
        "profile": "NCBA Group leads Kenya's asset finance market and powers M-Shwari & Fuliza mobile lending partnerships across East Africa.",
    },
    "BAT": {
        "name": "British American Tobacco Kenya",
        "isin": "KE0000000075",
        "sector": "Manufacturing & Allied",
        "industry": "Consumer Goods & Exports",
        "price": 362.00,
        "eps": 50.28,
        "pe_ratio": 7.20,
        "dps": 50.00,
        "dividend_yield_pct": 13.81,
        "shares_outstanding": "100.0M",
        "market_cap_kes": "KES 36.2B",
        "market_cap_kes_num": 36_200_000_000.0,
        "returns": {"1WK": "-0.8%", "4WK": "-1.5%", "3MO": "+2.1%", "6MO": "+4.0%", "1YR": "-5.2%", "YTD": "-3.8%"},
        "profile": "BAT Kenya is a high-dividend regional export manufacturer supplying East and Horn of Africa markets from its Nairobi hub.",
    },
    "KEGN": {
        "name": "KenGen PLC",
        "isin": "KE0000000547",
        "sector": "Energy & Petroleum",
        "industry": "Geothermal & Renewable Power Generation",
        "price": 3.92,
        "eps": 0.80,
        "pe_ratio": 4.90,
        "dps": 0.65,
        "dividend_yield_pct": 16.58,
        "shares_outstanding": "6.59B",
        "market_cap_kes": "KES 25.9B",
        "market_cap_kes_num": 25_900_000_000.0,
        "returns": {"1WK": "+1.8%", "4WK": "+5.1%", "3MO": "+12.4%", "6MO": "+24.0%", "1YR": "+42.5%", "YTD": "+38.0%"},
        "profile": "Kenya Electricity Generating Company (KenGen) produces ~65% of Kenya's grid electricity led by Olkaria geothermal and hydro clean energy.",
    },
    "KPLC": {
        "name": "Kenya Power & Lighting Co",
        "isin": "KE0000000349",
        "sector": "Energy & Petroleum",
        "industry": "Electric Utility & Distribution",
        "price": 5.80,
        "eps": 2.07,
        "pe_ratio": 2.80,
        "dps": 0.70,
        "dividend_yield_pct": 12.07,
        "shares_outstanding": "1.95B",
        "market_cap_kes": "KES 11.3B",
        "market_cap_kes_num": 11_300_000_000.0,
        "returns": {"1WK": "+2.8%", "4WK": "+7.4%", "3MO": "+18.2%", "6MO": "+36.5%", "1YR": "+85.0%", "YTD": "+74.2%"},
        "profile": "Kenya Power owns and operates Kenya's national electricity transmission and distribution grid following a strong earnings and dividend turnaround.",
    },
}


def _strip_tags(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw)
    txt = html_lib.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def _parse_float(raw: str) -> float | None:
    cleaned = raw.replace(",", "").replace("+", "").replace("%", "").replace("KES", "").strip()
    if not cleaned or cleaned in ("-", "—", "N/A"):
        return None
    m = re.match(r"^-?\d+(?:\.\d+)?", cleaned)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _parse_compact_number(raw: str) -> float | None:
    """Parse '1.32T', '40.1B', '148M', '4,503,896' into raw numeric float."""
    s = raw.upper().replace("KES", "").replace(",", "").strip()
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*([TBMK]|TR)?", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2) or ""
    mult = {"T": 1e12, "TR": 1e12, "B": 1e9, "M": 1e6, "K": 1e3}.get(unit, 1.0)
    return val * mult


class _TableRowExtractor(HTMLParser):
    """HTML5-tolerant table row/cell extractor (handles omitted </td> and </tr> closing tags)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._in_tr = False
        self._in_cell = False
        self._cur_row: list[str] = []
        self._cur_buf: list[str] = []

    def _flush_cell(self) -> None:
        if self._in_cell:
            txt = re.sub(r"\s+", " ", "".join(self._cur_buf)).strip()
            self._cur_row.append(txt)
            self._cur_buf = []
            self._in_cell = False

    def _flush_row(self) -> None:
        self._flush_cell()
        if self._in_tr and self._cur_row:
            self.rows.append(self._cur_row)
        self._cur_row = []
        self._in_tr = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "tr":
            self._flush_row()
            self._in_tr = True
        elif t in ("td", "th"):
            if not self._in_tr:
                self._in_tr = True
            self._flush_cell()
            self._in_cell = True

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th"):
            self._flush_cell()
        elif t in ("tr", "table"):
            self._flush_row()

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cur_buf.append(data)


def _extract_html_table_rows(html_text: str) -> list[list[str]]:
    parser = _TableRowExtractor()
    parser.feed(html_text)
    parser._flush_row()
    return parser.rows


def parse_afx_nse_board_html(html_text: str) -> dict[str, Any]:
    """Deterministically parse afx.kwayisi.org/nse/ live market board HTML (HTML5 tolerant)."""
    plain = _strip_tags(
        re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html_text, flags=re.S | re.I)
    )

    nasi_price: float | None = None
    nasi_chg: float | None = None
    nasi_ytd: str = ""
    total_mcap_kes: str = ""

    m_nasi = re.search(
        r"NASI Index.*?(\d{2,4}\.\d{1,2})\s*\(\s*([+-]?\d+\.\d+)\s*\)",
        plain,
        flags=re.I,
    )
    if m_nasi:
        nasi_price = float(m_nasi.group(1))
        nasi_chg = float(m_nasi.group(2))

    m_ytd = re.search(r"([+-]?\d+\.\d+)\s*\(\s*([+-]?\d+(?:\.\d+)?%)\s*\)", plain)
    if m_ytd:
        nasi_ytd = f"{m_ytd.group(1)} ({m_ytd.group(2)})"

    m_mcap = re.search(r"KES\s*(\d+(?:\.\d+)?\s*(?:Tr|T|B))", plain, flags=re.I)
    if m_mcap:
        total_mcap_kes = f"KES {m_mcap.group(1)}"

    stocks: list[dict[str, Any]] = []
    seen: set[str] = set()
    for cells in _extract_html_table_rows(html_text):
        if len(cells) < 4:
            continue
        tk = cells[0].upper().strip()
        if not re.match(r"^[A-Z0-9.-]{2,8}$", tk) or tk in seen:
            continue
        name = cells[1].strip()
        if not name or len(name) < 2:
            continue
        px = _parse_float(cells[3])
        if px is None or px <= 0:
            continue
        vol = _parse_float(cells[2]) or 0.0
        chg = _parse_float(cells[4]) if len(cells) > 4 else 0.0
        chg_val = chg if chg is not None else 0.0
        prev = max(0.01, px - chg_val)
        chg_pct = (chg_val / prev) * 100.0 if prev > 0 else 0.0
        seen.add(tk)
        stocks.append(
            {
                "symbol": tk,
                "name": name,
                "volume": vol,
                "price": round(px, 2),
                "prev_close": round(prev, 2),
                "change": round(chg_val, 2),
                "change_pct": round(chg_pct, 2),
            }
        )

    adv = sum(1 for s in stocks if float(s["change"]) > 1e-6)
    dec = sum(1 for s in stocks if float(s["change"]) < -1e-6)
    unch = max(0, len(stocks) - adv - dec)
    total_vol = sum(float(s["volume"]) for s in stocks)
    return {
        "nasi_price": nasi_price,
        "nasi_change": nasi_chg,
        "nasi_ytd": nasi_ytd,
        "total_mcap_kes": total_mcap_kes,
        "stocks": stocks,
        "breadth": {
            "total": len(stocks),
            "advancers": adv,
            "decliners": dec,
            "unchanged": unch,
            "total_volume": round(total_vol, 0),
        },
    }


def parse_afx_stock_profile_html(symbol: str, html_text: str) -> dict[str, Any]:
    """Deterministically parse afx.kwayisi.org/nse/<sym>.html fundamentals & 10-day history (HTML5 tolerant)."""
    sym = symbol.upper().strip()
    plain = _strip_tags(
        re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html_text, flags=re.S | re.I)
    )

    kv: dict[str, str] = {}
    history: list[dict[str, Any]] = []
    returns: dict[str, str] = {}

    for cells in _extract_html_table_rows(html_text):
        if not cells:
            continue
        if len(cells) == 2 and cells[0] and cells[1]:
            kv[cells[0].lower()] = cells[1]
        elif len(cells) >= 3 and re.match(r"^\d{4}-\d{2}-\d{2}$", cells[0]):
            vol = _parse_float(cells[1]) or 0.0
            cls = _parse_float(cells[2])
            chg = _parse_float(cells[3]) if len(cells) > 3 else 0.0
            chg_p = _parse_float(cells[4]) if len(cells) > 4 else 0.0
            if cls is not None and cls > 0:
                history.append(
                    {
                        "date": cells[0],
                        "volume": vol,
                        "close": round(cls, 2),
                        "change": round(chg or 0.0, 2),
                        "change_pct": round(chg_p or 0.0, 2),
                    }
                )

    # Extract 1WK / 4WK / 3MO / 6MO / 1YR / YTD performance table
    for key in ("1WK", "4WK", "3MO", "6MO", "1YR", "YTD"):
        m_r = re.search(rf"\b{key}\b.*?\n?", plain)
        _ = m_r
    m_ret1 = re.search(r"1WK\s+4WK\s+3MO\s+([+-]?\d+(?:\.\d+)?%)\s+([+-]?\d+(?:\.\d+)?%)\s+([+-]?\d+(?:\.\d+)?%)", plain)
    if m_ret1:
        returns["1WK"], returns["4WK"], returns["3MO"] = m_ret1.group(1), m_ret1.group(2), m_ret1.group(3)
    m_ret2 = re.search(r"6MO\s+1YR\s+YTD\s+([+-]?\d+(?:\.\d+)?%)\s+([+-]?\d+(?:\.\d+)?%)\s+([+-]?\d+(?:\.\d+)?%)", plain)
    if m_ret2:
        returns["6MO"], returns["1YR"], returns["YTD"] = m_ret2.group(1), m_ret2.group(2), m_ret2.group(3)

    m_isin = re.search(r"\b(KE[0-9A-Z]{10})\b", plain)
    m_px = re.search(rf"\b{re.escape(sym)}\s*[•·]\s*(\d+(?:,\d+)*(?:\.\d+)?)", plain)
    price = _parse_float(m_px.group(1)) if m_px else (history[0]["close"] if history else None)

    m_title = re.search(rf"{re.escape(sym)}\s*-\s*([A-Za-z0-9 &.,'()-]+?)(?:\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d|\s*\|)", plain)
    name = m_title.group(1).strip() if m_title else sym

    # Extract first clean profile paragraph mentioning the company
    prof_m = re.search(
        r"share price on Nairobi Securities Exchange\s+(.{60,420}?\.)",
        plain,
        flags=re.I,
    )
    profile = prof_m.group(1).strip() if prof_m else ""

    mcap_str = kv.get("market capitalization", "")
    mcap_num = _parse_compact_number(mcap_str) if mcap_str else None

    return {
        "symbol": sym,
        "name": name,
        "isin": m_isin.group(1) if m_isin else "",
        "sector": kv.get("sector", ""),
        "industry": kv.get("industry", ""),
        "price": price,
        "day_low": _parse_float(kv.get("day’s low price", kv.get("day's low price", ""))),
        "day_high": _parse_float(kv.get("day’s high price", kv.get("day's high price", ""))),
        "traded_volume": kv.get("traded volume", ""),
        "deals_count": kv.get("number of deals", ""),
        "gross_turnover": kv.get("gross turnover", ""),
        "eps": _parse_float(kv.get("earnings per share", "")),
        "pe_ratio": _parse_float(kv.get("price/earning ratio", "")),
        "dps": _parse_float(kv.get("dividend per share", "")),
        "dividend_yield_pct": _parse_float(kv.get("dividend yield", "")),
        "shares_outstanding": kv.get("shares outstanding", ""),
        "market_cap_kes": f"KES {mcap_str}" if mcap_str and not mcap_str.startswith("KES") else mcap_str,
        "market_cap_kes_num": mcap_num,
        "returns": returns,
        "history": history,
        "profile": profile,
    }


def parse_mystocks_corporate_actions_html(html_text: str) -> list[dict[str, str]]:
    """Parse upcoming/recent NSE Kenya dividends & book closures from live.mystocks.co.ke."""
    actions: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html_text, flags=re.S | re.I):
        cells = [_strip_tags(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S | re.I)]
        if len(cells) < 3:
            continue
        tk = cells[0].upper().strip()
        desc = cells[1].strip()
        dt_str = cells[2].strip()
        if not re.match(r"^[A-Z0-9]{2,6}$", tk):
            continue
        if not any(k in desc.lower() for k in ("dividend", "book closure", "bonus", "split", "agm", "rights")):
            continue
        key = (tk, desc, dt_str)
        if key in seen:
            continue
        seen.add(key)
        actions.append({"symbol": tk, "action": desc, "date": dt_str})
        if len(actions) >= 16:
            break
    return actions


def parse_business_daily_markets_html(html_text: str, source_name: str) -> list[dict[str, Any]]:
    """Parse live Kenyan capital-markets & NSE headlines from Business Daily Africa HTML."""
    items: list[dict[str, Any]] = []
    seen_hrefs: set[str] = set()
    for href, inner in re.findall(
        r'<a[^>]+href="(/bd/markets/[^"]+)"[^>]*>(.*?)</a>',
        html_text,
        flags=re.S | re.I,
    ):
        if href in seen_hrefs or href.rstrip("/") in ("/bd/markets", "/bd/markets/capital-markets"):
            continue
        raw_txt = _strip_tags(inner)
        # Strip leading section badge / PRIME / trailing read-time clutter cleanly
        title = re.sub(
            r"^(?:Market News|Capital Markets|Commodities|Real Estate|Global Markets|Currencies)\s+",
            "",
            raw_txt,
            flags=re.I,
        )
        title = re.sub(r"^PRIME\s+", "", title, flags=re.I)
        title = re.sub(
            r"\s+(?:Yesterday|Today|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2})\s*-\s*\d+\s*min\s*read.*$",
            "",
            title,
            flags=re.I,
        ).strip()
        if len(title) < 22 or len(title) > 190:
            continue
        seen_hrefs.add(href)
        items.append(
            {
                "title": title,
                "source": source_name,
                "url": f"https://www.businessdailyafrica.com{href}",
                "published_at": utc_now_iso(),
            }
        )
        if len(items) >= 12:
            break
    return items


def tag_kenya_headline(title: str) -> tuple[list[str], list[str], str, str]:
    """Tag Kenyan headline with NSE tickers, corporate-action labels, sentiment, and impact."""
    up = title.upper()
    tickers: list[str] = []
    for kw, tk in _NSE_KEYWORD_MAP.items():
        if kw in up and tk not in tickers:
            tickers.append(tk)
    for tok in re.findall(r"\b[A-Z]{3,5}\b", up):
        if tok in _NSE_DIRECT_TICKERS and tok not in tickers:
            tickers.append(tok)
    if not tickers:
        tickers.append("NASI")

    tags: list[str] = []
    for tag_name, kws in _CORP_TAG_RULES:
        if any(k in up for k in kws):
            tags.append(tag_name)

    words = {w.strip(".,:;!?()[]'\"“”’") for w in title.lower().split()}
    bull = len(words & _KENYA_BULLISH)
    bear = len(words & _KENYA_BEARISH)
    sentiment = "BULLISH" if bull > bear else ("BEARISH" if bear > bull else "NEUTRAL")
    high_kw = ("DIVIDEND", "PROFIT", "CBK", "CBR", "TREASURY", "NSE", "SAFARICOM", "DEBUT", "SH", "KSH", "BN", "BILLION")
    impact = "HIGH" if any(k in up for k in high_kw) else "MEDIUM"
    return tickers[:5], tags[:3], sentiment, impact


@dataclass(slots=True)
class KenyaNSEScraper:
    """Thread-safe, TTL-cached live scraper for NSE Kenya prices, fundamentals, dividends & news."""

    allow_network: bool = True
    board_ttl_seconds: float = 180.0
    stock_ttl_seconds: float = 600.0
    news_ttl_seconds: float = 240.0
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _board_cache: tuple[float, dict[str, Any]] | None = field(default=None, init=False, repr=False)
    _stock_cache: dict[str, tuple[float, dict[str, Any]]] = field(default_factory=dict, init=False, repr=False)
    _actions_cache: tuple[float, list[dict[str, str]]] | None = field(default=None, init=False, repr=False)
    _news_cache: tuple[float, list[dict[str, Any]]] | None = field(default=None, init=False, repr=False)

    def scrape_nse_board(self, *, force: bool = False) -> dict[str, Any]:
        """Fetch live NSE Kenya board (NASI + all listed equities + breadth)."""
        now_m = time.monotonic()
        with self._lock:
            if not force and self._board_cache is not None and (now_m - self._board_cache[0]) < self.board_ttl_seconds:
                return dict(self._board_cache[1])
        if not self.allow_network:
            return {"source": "offline", "stocks": [], "breadth": {"total": 0, "advancers": 0, "decliners": 0, "unchanged": 0, "total_volume": 0}}

        try:
            resp = httpx.get(
                "https://afx.kwayisi.org/nse/",
                headers=_HEADERS,
                timeout=7.5,
                follow_redirects=True,
            )
            if resp.status_code == 200 and len(resp.text) > 1000:
                parsed = parse_afx_nse_board_html(resp.text)
                parsed["source"] = "afx_nse_live"
                parsed["fetched_at"] = utc_now_iso()
                with self._lock:
                    self._board_cache = (now_m, parsed)
                return dict(parsed)
        except Exception:
            pass
        with self._lock:
            if self._board_cache is not None:
                return dict(self._board_cache[1])
        return {"source": "fallback", "stocks": [], "breadth": {"total": 0, "advancers": 0, "decliners": 0, "unchanged": 0, "total_volume": 0}}

    def scrape_stock_fundamentals(self, symbol: str, *, force: bool = False) -> dict[str, Any]:
        """Fetch live scraped fundamentals & 10-day real price history for an NSE Kenya ticker."""
        sym = symbol.upper().strip()
        now_m = time.monotonic()
        with self._lock:
            cached = self._stock_cache.get(sym)
            if not force and cached is not None and (now_m - cached[0]) < self.stock_ttl_seconds:
                return dict(cached[1])

        base = dict(_NSE_FUNDAMENTALS_BASELINE.get(sym, {}))
        result: dict[str, Any] = {
            "symbol": sym,
            "exchange": "NSE Kenya",
            "currency": "KES",
            "supported": bool(base or sym in _NSE_DIRECT_TICKERS),
            "name": base.get("name", sym),
            "isin": base.get("isin", ""),
            "sector": base.get("sector", "NSE Kenya Equity"),
            "industry": base.get("industry", ""),
            "price": base.get("price"),
            "day_low": None,
            "day_high": None,
            "traded_volume": "",
            "deals_count": "",
            "gross_turnover": "",
            "eps": base.get("eps"),
            "pe_ratio": base.get("pe_ratio"),
            "dps": base.get("dps"),
            "dividend_yield_pct": base.get("dividend_yield_pct"),
            "shares_outstanding": base.get("shares_outstanding", ""),
            "market_cap_kes": base.get("market_cap_kes", ""),
            "market_cap_kes_num": base.get("market_cap_kes_num"),
            "returns": dict(base.get("returns", {})),
            "history": [],
            "profile": base.get("profile", ""),
            "source": "nse_baseline",
            "updated_at": utc_now_iso(),
        }

        if self.allow_network and re.match(r"^[A-Z0-9]{2,6}$", sym):
            try:
                url = f"https://afx.kwayisi.org/nse/{sym.lower()}.html"
                resp = httpx.get(url, headers=_HEADERS, timeout=6.5, follow_redirects=True)
                if resp.status_code == 200 and "Nairobi Securities Exchange" in resp.text:
                    live = parse_afx_stock_profile_html(sym, resp.text)
                    for k, v in live.items():
                        if v not in (None, "", [], {}):
                            result[k] = v
                    result["supported"] = True
                    result["source"] = "afx_nse_live"
                    result["updated_at"] = utc_now_iso()
            except Exception:
                pass

        with self._lock:
            self._stock_cache[sym] = (now_m, result)
        return dict(result)

    def scrape_corporate_actions(self, *, force: bool = False) -> list[dict[str, str]]:
        """Fetch live NSE Kenya upcoming/recent dividends & book closures."""
        now_m = time.monotonic()
        with self._lock:
            if not force and self._actions_cache is not None and (now_m - self._actions_cache[0]) < 900.0:
                return list(self._actions_cache[1])
        fallback = [
            {"symbol": "CTUM", "action": "Payment of KES 0.42 final & KES 0.36 special dividend", "date": "Dec 18 2026"},
            {"symbol": "CARB", "action": "Payment of KES 2.00 final dividend", "date": "Dec 17 2026"},
            {"symbol": "IMH", "action": "Book closure KES 1.75 interim dividend", "date": "Dec 15 2026"},
            {"symbol": "COOP", "action": "Payment of KES 1.50 interim dividend", "date": "Dec 04 2026"},
            {"symbol": "KPLC", "action": "Book closure KES 1.20 final dividend", "date": "Nov 27 2026"},
        ]
        if not self.allow_network:
            return fallback
        try:
            resp = httpx.get(
                "https://live.mystocks.co.ke/",
                headers=_HEADERS,
                timeout=6.0,
                follow_redirects=True,
            )
            if resp.status_code == 200:
                parsed = parse_mystocks_corporate_actions_html(resp.text)
                if parsed:
                    with self._lock:
                        self._actions_cache = (now_m, parsed)
                    return parsed
        except Exception:
            pass
        return fallback

    def scrape_kenya_news(self, *, force: bool = False) -> list[dict[str, Any]]:
        """Aggregate live Kenyan capital-markets & business news across verified KE sources."""
        now_m = time.monotonic()
        with self._lock:
            if not force and self._news_cache is not None and (now_m - self._news_cache[0]) < self.news_ttl_seconds:
                return list(self._news_cache[1])
        if not self.allow_network:
            return []

        raw_items: list[dict[str, Any]] = []

        def _fetch_bda(pair: tuple[str, str]) -> list[dict[str, Any]]:
            src_name, url = pair
            try:
                r = httpx.get(url, headers=_HEADERS, timeout=6.0, follow_redirects=True)
                if r.status_code == 200:
                    return parse_business_daily_markets_html(r.text, src_name)
            except Exception:
                pass
            return []

        def _fetch_rss(pair: tuple[str, str]) -> list[dict[str, Any]]:
            src_name, url = pair
            out: list[dict[str, Any]] = []
            try:
                r = httpx.get(url, headers=_HEADERS, timeout=5.5, follow_redirects=True)
                if r.status_code != 200:
                    return out
                root = ET.fromstring(r.text)
                for it in root.findall(".//item")[:8]:
                    title = (it.findtext("title") or "").strip()
                    if not title:
                        continue
                    link = (it.findtext("link") or "").strip()
                    pub = (it.findtext("pubDate") or utc_now_iso()).strip()
                    desc = _strip_tags(it.findtext("description") or "")[:220]
                    out.append(
                        {
                            "title": title,
                            "source": src_name,
                            "url": link,
                            "published_at": pub,
                            "summary": desc,
                        }
                    )
            except Exception:
                pass
            return out

        with ThreadPoolExecutor(max_workers=5) as pool:
            bda_futs = [pool.submit(_fetch_bda, p) for p in _BDA_MARKETS_URLS]
            rss_futs = [pool.submit(_fetch_rss, p) for p in _KENYA_RSS_SOURCES]
            for f in bda_futs + rss_futs:
                try:
                    raw_items.extend(f.result())
                except Exception:
                    continue

        dedup: list[dict[str, Any]] = []
        seen_titles: set[str] = set()
        for item in raw_items:
            t_key = re.sub(r"[^a-z0-9]+", "", str(item["title"]).lower())[:64]
            if not t_key or t_key in seen_titles:
                continue
            seen_titles.add(t_key)
            tickers, tags, sent, impact = tag_kenya_headline(str(item["title"]))
            raw_key = f"{item['source']}:{item['title']}"
            hid = f"ke_{hashlib.sha256(raw_key.encode('utf-8')).hexdigest()[:10]}"
            dedup.append(
                {
                    "headline_id": hid,
                    "title": item["title"],
                    "source": item["source"],
                    "url": item.get("url", ""),
                    "published_at": item.get("published_at", utc_now_iso()),
                    "category": "NSE_KENYA",
                    "tickers": tickers,
                    "tags": tags,
                    "sentiment": sent,
                    "impact": impact,
                    "summary": item.get("summary", ""),
                }
            )

        with self._lock:
            self._news_cache = (now_m, dedup)
        return list(dedup)

    def scrape_nse_official_directory(self, *, force: bool = False) -> list[dict[str, str]]:
        """Scrape official nse.co.ke/listed-companies/ issuer directory to auto-detect new NSE IPOs."""
        if not self.allow_network:
            return []
        try:
            resp = httpx.get(
                "https://www.nse.co.ke/listed-companies/",
                headers=_HEADERS,
                timeout=8.0,
                follow_redirects=True,
            )
            if resp.status_code == 200 and "Trading Symbol" in resp.text:
                return parse_nse_official_directory_html(resp.text)
        except Exception:
            pass
        return []


def parse_nse_official_directory_html(html_text: str) -> list[dict[str, str]]:
    """Parse Trading Symbol, Company Name, Sector and ISIN from nse.co.ke/listed-companies/ HTML."""
    plain = _strip_tags(
        re.sub(r"<(script|style)[^>]*>.*?</\1>", "\n", html_text, flags=re.S | re.I)
    )
    known_sectors = {
        "AGRICULTURAL": "Agricultural",
        "AUTOMOBILES AND ACCESSORIES": "Automobiles & Accessories",
        "BANKING": "Banking",
        "COMMERCIAL AND SERVICES": "Commercial & Services",
        "CONSTRUCTION AND ALLIED": "Construction & Allied",
        "ENERGY AND PETROLEUM": "Energy & Petroleum",
        "INSURANCE": "Insurance",
        "INVESTMENT": "Investment",
        "INVESTMENT SERVICES": "Investment Services",
        "MANUFACTURING AND ALLIED": "Manufacturing & Allied",
        "TELECOMMUNICATION AND TECHNOLOGY": "Telecommunication",
        "REAL ESTATE INVESTMENT TRUST": "Real Estate Investment Trust",
        "EXCHANGE TRADED FUND": "Exchange Traded Fund",
        "GLOBAL DEPOSITORY RECEIPTS": "Global Depository Receipts",
    }
    current_sector = "New NSE Listing (IPO)"
    entries: list[dict[str, str]] = []
    seen: set[str] = set()

    # Match patterns like: "<Name> Trading Symbol: <SYM> ISIN CODE: <ISIN>"
    for m in re.finditer(
        r"([A-Za-z0-9 &.,'()/-]{3,90}?)\s+Trading\s+Symbol\s*:\s*([A-Z0-9.-]{2,12})(?:\s+ISIN(?:\s+CODE)?\s*:\s*([A-Z0-9]{10,14}))?",
        plain,
        flags=re.I,
    ):
        # Detect most recent sector heading before this match
        prefix = plain[max(0, m.start() - 600): m.start()].upper()
        best_pos = -1
        for k, nice in known_sectors.items():
            pos = prefix.rfind(k)
            if pos > best_pos:
                best_pos = pos
                current_sector = nice

        raw_name = m.group(1).strip(" -|:\n\t")
        # Strip trailing sector label glued to start of name
        for k in known_sectors:
            if raw_name.upper().startswith(k):
                raw_name = raw_name[len(k):].strip(" -|:")
        sym = m.group(2).upper().split(".")[0].strip()
        isin = (m.group(3) or "").upper().strip()
        if not re.match(r"^[A-Z0-9-]{2,8}$", sym) or sym in seen:
            continue
        seen.add(sym)
        entries.append(
            {
                "symbol": sym,
                "name": raw_name or sym,
                "sector": current_sector,
                "isin": isin,
            }
        )

    # Also support HTML table rows: <tr><td>Company</td><td>ISIN</td><td>Symbol</td></tr>
    for tr in re.finditer(r"<tr[^>]*>(.*?)</tr>", html_text, flags=re.S | re.I):
        cells = [
            _strip_tags(c).strip()
            for c in re.findall(r"<td[^>]*>(.*?)</td>", tr.group(1), flags=re.S | re.I)
        ]
        if len(cells) < 2:
            continue
        isin_val = ""
        sym_val = ""
        name_val = ""
        for c in cells:
            cu = c.upper().strip()
            if not isin_val and re.match(r"^[A-Z]{2}[A-Z0-9]{10}$", cu):
                isin_val = cu
            elif not sym_val and re.match(r"^[A-Z][A-Z0-9-]{1,7}$", cu) and cu == c.strip():
                sym_val = cu
            elif not name_val and len(c) >= 3:
                name_val = c
        if not sym_val or sym_val in seen:
            continue
        prefix = _strip_tags(html_text[max(0, tr.start() - 600): tr.start()]).upper()
        sec = current_sector
        best_pos = -1
        for k, nice in known_sectors.items():
            pos = prefix.rfind(k)
            if pos > best_pos:
                best_pos = pos
                sec = nice
        seen.add(sym_val)
        entries.append(
            {
                "symbol": sym_val,
                "name": name_val or sym_val,
                "sector": sec,
                "isin": isin_val,
            }
        )
    return entries

