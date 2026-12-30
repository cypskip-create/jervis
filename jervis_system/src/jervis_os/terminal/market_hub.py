"""Multi-Provider Market Data Hub (OpenBB Provider Registry Pattern).

Unifies live & cached market data across:
  - FOREX: G10 majors, JPY crosses, USD/KES, EUR/KES, GBP/KES + 8x8 FXC Cross-Rate Matrix
  - CRYPTO: Top 10 digital assets via keyless Binance Public API + CoinGecko Global stats
  - NSE_KENYA: Nairobi Securities Exchange indices (NASI, NSE20, NSE25, NSE10), top 18
    Kenyan blue chips (SCOM, EQTY, KCB, EABL, COOP, ABSA, SCBK, NCBA, BAT, SBIC, KEGN, ...),
    EAT trading session status, and CBK monetary indicators (CBR, 91/182/364-day T-Bills, inflation)
  - INDICES, COMMODITIES & SOVEREIGN RATES (WEI / GLCO / WCR)

Every remote call is guarded with strict timeouts, TTL caches, and deterministic offline
fallbacks so the terminal works 100% reliably both live and offline/in tests.
"""

from __future__ import annotations

import math
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx

from ..domain.models import utc_now_iso
from ..venues.base import VenueAdapter
from .kenya_nse_scraper import KenyaNSEScraper
from .models import MarketQuote, MarketSegment

_US_SINGLE_STOCKS = frozenset(
    {"AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "AVGO", "AMD", "NFLX", "QQQ", "SPY"}
)

if TYPE_CHECKING:
    from .warehouse import ParquetMarketWarehouse

_YAHOO_SYMBOL_MAP: dict[str, str] = {
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "USDCAD": "USDCAD=X",
    "AUDUSD": "AUDUSD=X",
    "USDCHF": "USDCHF=X",
    "NZDUSD": "NZDUSD=X",
    "EURGBP": "EURGBP=X",
    "EURJPY": "EURJPY=X",
    "GBPJPY": "GBPJPY=X",
    "AUDJPY": "AUDJPY=X",
    "USDKES": "KES=X",
    "NAS100": "^NDX",
    "SPX500": "^GSPC",
    "US30": "^DJI",
    "UK100": "^FTSE",
    "DAX40": "^GDAXI",
    "DXY": "DX-Y.NYB",
    "VIX": "^VIX",
    "XAUUSD": "GC=F",
    "XAGUSD": "SI=F",
    "WTI": "CL=F",
    "BRENT": "BZ=F",
    "NATGAS": "NG=F",
    "US3M": "^IRX",
    "US5Y": "^FVX",
    "US10Y": "^TNX",
    "US30Y": "^TYX",
    "AAPL": "AAPL",
    "MSFT": "MSFT",
    "NVDA": "NVDA",
    "GOOGL": "GOOGL",
    "AMZN": "AMZN",
    "META": "META",
    "TSLA": "TSLA",
    "AVGO": "AVGO",
    "AMD": "AMD",
    "NFLX": "NFLX",
    "QQQ": "QQQ",
    "SPY": "SPY",
}

_HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

# Nairobi Securities Exchange (NSE Kenya) Blue-Chip Universe & Indices
# Baseline prices in KES; updated live via pluggable NSE feed or PUT /api/terminal/nse/quotes
_NSE_SEED: tuple[tuple[str, str, str, float, float, float, float, float, float], ...] = (
    # (symbol, name, sector, price_kes, prev_kes, vol_shares, mcap_musd, pe, div_yield_pct)
    ("NASI", "NSE All-Share Index", "Index", 231.74, 229.78, 0.0, 30_500.0, 0.0, 0.0),
    ("NSE20", "NSE 20-Share Index", "Index", 2_485.40, 2_468.10, 0.0, 21_200.0, 0.0, 0.0),
    ("NSE25", "NSE 25-Share Index", "Index", 4_120.80, 4_092.40, 0.0, 24_900.0, 0.0, 0.0),
    ("NSE10", "NSE 10-Share Index", "Index", 1_645.60, 1_632.10, 0.0, 18_400.0, 0.0, 0.0),
    ("SCOM", "Safaricom PLC", "Telecommunication", 32.85, 32.25, 4_503_896.0, 10_140.0, 13.77, 7.00),
    ("EQTY", "Equity Group Holdings PLC", "Banking", 47.25, 46.80, 3_420_000.0, 1_370.0, 4.10, 8.47),
    ("KCB", "KCB Group PLC", "Banking", 41.50, 40.90, 4_180_000.0, 1_025.0, 3.60, 7.23),
    ("EABL", "East African Breweries PLC", "Manufacturing & Allied", 184.00, 182.25, 412_000.0, 1_120.0, 13.20, 3.80),
    ("COOP", "Co-operative Bank of Kenya", "Banking", 15.65, 15.40, 2_890_000.0, 706.0, 3.90, 9.58),
    ("ABSA", "Absa Bank Kenya PLC", "Banking", 16.40, 16.25, 1_960_000.0, 685.0, 4.60, 9.45),
    ("SCBK", "Standard Chartered Bank Kenya", "Banking", 328.75, 328.75, 173_869.0, 955.0, 6.82, 8.82),
    ("NCBA", "NCBA Group PLC", "Banking", 46.80, 46.50, 680_000.0, 593.0, 3.70, 10.15),
    ("BAT", "British American Tobacco Kenya", "Manufacturing & Allied", 362.00, 365.00, 42_000.0, 278.0, 7.20, 13.81),
    ("SBIC", "Stanbic Holdings PLC", "Banking", 136.25, 135.00, 195_000.0, 414.0, 4.50, 11.27),
    ("KEGN", "KenGen PLC", "Energy & Petroleum", 3.92, 3.85, 5_140_000.0, 199.0, 4.90, 16.58),
    ("JUB", "Jubilee Holdings Ltd", "Insurance", 174.50, 173.00, 38_000.0, 97.0, 3.20, 8.20),
    ("BKG", "BK Group PLC", "Banking", 33.40, 33.10, 115_000.0, 230.0, 3.40, 9.10),
    ("KPLC", "Kenya Power & Lighting Co", "Energy & Petroleum", 5.80, 5.64, 6_820_000.0, 87.0, 2.80, 12.07),
    ("DTK", "Diamond Trust Bank Kenya", "Banking", 62.50, 61.75, 162_000.0, 134.0, 2.50, 9.60),
    ("IMH", "I&M Group PLC", "Banking", 31.20, 30.85, 840_000.0, 396.0, 3.80, 8.17),
    ("BAMB", "Bamburi Cement PLC", "Construction & Allied", 56.00, 56.50, 65_000.0, 156.0, 9.80, 9.77),
    ("CTUM", "Centum Investment Co PLC", "Investment", 10.45, 10.30, 530_000.0, 53.0, 4.20, 5.74),
    ("CARB", "Carbacid Investments PLC", "Manufacturing & Allied", 21.80, 21.50, 145_000.0, 43.0, 6.10, 9.17),
    ("NMG", "Nation Media Group PLC", "Commercial & Services", 14.90, 15.10, 82_000.0, 22.0, 8.40, 5.20),
    ("TOTL", "TotalEnergies Marketing Kenya", "Energy & Petroleum", 22.50, 22.20, 95_000.0, 109.0, 5.10, 8.53),
    ("BRIT", "Britam Holdings PLC", "Insurance", 6.20, 6.12, 420_000.0, 120.0, 4.80, 0.0),
    ("CIC", "CIC Insurance Group PLC", "Insurance", 2.38, 2.35, 610_000.0, 48.0, 4.10, 5.46),
    ("KNRE", "Kenya Re-Insurance Corp", "Insurance", 1.48, 1.45, 1_850_000.0, 64.0, 2.20, 10.14),
    ("NSE", "Nairobi Securities Exchange PLC", "Investment Services", 6.45, 6.38, 180_000.0, 13.0, 12.10, 3.10),
)

_CRYPTO_SEED: tuple[tuple[str, str, float, float, float, float], ...] = (
    # (symbol, name, price_usd, prev_usd, vol_24h_usd, mcap_busd)
    ("BTCUSDT", "Bitcoin", 94_250.0, 92_880.0, 38_400_000_000.0, 1865.0),
    ("ETHUSDT", "Ethereum", 3_420.0, 3_355.0, 19_200_000_000.0, 412.0),
    ("SOLUSDT", "Solana", 218.40, 211.90, 6_450_000_000.0, 103.5),
    ("BNBUSDT", "BNB", 654.20, 648.10, 2_180_000_000.0, 94.8),
    ("XRPUSDT", "XRP", 2.18, 2.11, 5_920_000_000.0, 124.2),
    ("ADAUSDT", "Cardano", 1.04, 0.99, 1_840_000_000.0, 36.6),
    ("DOGEUSDT", "Dogecoin", 0.392, 0.381, 3_120_000_000.0, 57.4),
    ("LINKUSDT", "Chainlink", 23.85, 22.90, 1_190_000_000.0, 14.9),
    ("AVAXUSDT", "Avalanche", 46.20, 45.10, 890_000_000.0, 18.8),
    ("SUIUSDT", "Sui", 4.42, 4.18, 1_650_000_000.0, 13.2),
    ("TONUSDT", "Toncoin", 6.18, 6.09, 410_000_000.0, 15.7),
)

_FOREX_SEED: tuple[tuple[str, str, float, float, int], ...] = (
    ("EURUSD", "Euro / US Dollar", 1.0845, 1.0818, 5),
    ("GBPUSD", "British Pound / US Dollar", 1.2682, 1.2649, 5),
    ("USDJPY", "US Dollar / Japanese Yen", 151.40, 151.95, 3),
    ("USDCAD", "US Dollar / Canadian Dollar", 1.3825, 1.3852, 5),
    ("AUDUSD", "Australian Dollar / US Dollar", 0.6548, 0.6524, 5),
    ("USDCHF", "US Dollar / Swiss Franc", 0.8794, 0.8812, 5),
    ("NZDUSD", "New Zealand Dollar / US Dollar", 0.5985, 0.5968, 5),
    ("EURGBP", "Euro / British Pound", 0.8551, 0.8553, 5),
    ("EURJPY", "Euro / Japanese Yen", 164.19, 164.38, 3),
    ("GBPJPY", "British Pound / Japanese Yen", 192.01, 192.20, 3),
    ("AUDJPY", "Australian Dollar / Japanese Yen", 99.15, 98.85, 3),
    ("USDKES", "US Dollar / Kenyan Shilling", 130.12, 130.08, 2),
    ("EURKES", "Euro / Kenyan Shilling", 141.12, 140.72, 2),
    ("GBPKES", "British Pound / Kenyan Shilling", 165.02, 164.54, 2),
)

_MACRO_INDICES_COMMODITIES_SEED: tuple[tuple[str, str, MarketSegment, str, float, float, int], ...] = (
    ("NAS100", "NASDAQ-100 Index", MarketSegment.INDICES, "US Tech", 20_850.0, 20_695.0, 2),
    ("SPX500", "S&P 500 Index", MarketSegment.INDICES, "US Broad", 6_042.50, 6_018.20, 2),
    ("US30", "Dow Jones Industrial 30", MarketSegment.INDICES, "US Large Cap", 44_710.0, 44_590.0, 2),
    ("UK100", "FTSE 100 Index", MarketSegment.INDICES, "Europe", 8_312.40, 8_289.00, 2),
    ("DAX40", "DAX 40 Index", MarketSegment.INDICES, "Europe", 19_985.0, 19_860.0, 2),
    ("DXY", "US Dollar Index", MarketSegment.INDICES, "FX Benchmark", 106.15, 106.42, 2),
    ("VIX", "CBOE Volatility Index (VIX)", MarketSegment.INDICES, "Volatility", 15.80, 16.20, 2),
    ("XAUUSD", "Spot Gold (oz)", MarketSegment.COMMODITIES, "Precious Metals", 2_645.50, 2_628.40, 2),
    ("XAGUSD", "Spot Silver (oz)", MarketSegment.COMMODITIES, "Precious Metals", 31.18, 30.82, 3),
    ("WTI", "WTI Crude Oil", MarketSegment.COMMODITIES, "Energy", 69.85, 70.40, 2),
    ("BRENT", "Brent Crude Oil", MarketSegment.COMMODITIES, "Energy", 73.42, 73.95, 2),
    ("NATGAS", "Henry Hub Natural Gas", MarketSegment.COMMODITIES, "Energy", 3.12, 3.06, 3),
    ("US3M", "US 3-Month Treasury Bill (%)", MarketSegment.RATES, "US Treasury", 4.32, 4.34, 3),
    ("US2Y", "US 2-Year Treasury Yield (%)", MarketSegment.RATES, "US Treasury", 4.18, 4.21, 3),
    ("US5Y", "US 5-Year Treasury Yield (%)", MarketSegment.RATES, "US Treasury", 4.14, 4.17, 3),
    ("US10Y", "US 10-Year Treasury Yield (%)", MarketSegment.RATES, "US Treasury", 4.24, 4.28, 3),
    ("US30Y", "US 30-Year Treasury Yield (%)", MarketSegment.RATES, "US Treasury", 4.46, 4.50, 3),
    ("CA_POL", "Bank of Canada Policy Rate (%)", MarketSegment.RATES, "Canada GoC", 2.50, 2.50, 2),
    ("CA2Y", "Canada 2-Year GoC Benchmark (%)", MarketSegment.RATES, "Canada GoC", 3.44, 3.44, 3),
    ("CA3Y", "Canada 3-Year GoC Benchmark (%)", MarketSegment.RATES, "Canada GoC", 3.52, 3.52, 3),
    ("CA5Y", "Canada 5-Year GoC Benchmark (%)", MarketSegment.RATES, "Canada GoC", 3.61, 3.61, 3),
    ("CA7Y", "Canada 7-Year GoC Benchmark (%)", MarketSegment.RATES, "Canada GoC", 3.68, 3.68, 3),
    ("CA10Y", "Canada 10-Year GoC Benchmark (%)", MarketSegment.RATES, "Canada GoC", 3.84, 3.84, 3),
    ("CA30Y", "Canada Long-Term GoC Benchmark (%)", MarketSegment.RATES, "Canada GoC", 4.18, 4.18, 3),
    ("CA_RRB", "Canada Real Return Bond (%)", MarketSegment.RATES, "Canada GoC", 2.03, 2.03, 3),
    ("KE_CBR", "CBK Central Bank Rate (%)", MarketSegment.RATES, "Kenya CBK", 8.75, 8.75, 2),
    ("KE_TB91", "Kenya 91-Day T-Bill Yield (%)", MarketSegment.RATES, "Kenya CBK", 8.75, 8.76, 3),
    ("KE_TB182", "Kenya 182-Day T-Bill Yield (%)", MarketSegment.RATES, "Kenya CBK", 9.18, 9.20, 3),
    ("KE_TB364", "Kenya 364-Day T-Bill Yield (%)", MarketSegment.RATES, "Kenya CBK", 9.85, 9.88, 3),
    ("AAPL", "Apple Inc.", MarketSegment.INDICES, "US Mega-Cap Tech", 229.40, 227.10, 2),
    ("MSFT", "Microsoft Corp.", MarketSegment.INDICES, "US Mega-Cap Tech", 428.60, 425.20, 2),
    ("NVDA", "NVIDIA Corp.", MarketSegment.INDICES, "US Semiconductors", 142.80, 139.90, 2),
    ("GOOGL", "Alphabet Inc.", MarketSegment.INDICES, "US Mega-Cap Tech", 176.50, 174.90, 2),
    ("AMZN", "Amazon.com Inc.", MarketSegment.INDICES, "US Consumer Tech", 208.30, 205.80, 2),
    ("META", "Meta Platforms Inc.", MarketSegment.INDICES, "US Comm Services", 594.20, 588.40, 2),
    ("TSLA", "Tesla Inc.", MarketSegment.INDICES, "US Auto / AI", 352.40, 346.10, 2),
    ("AVGO", "Broadcom Inc.", MarketSegment.INDICES, "US Semiconductors", 174.80, 171.90, 2),
    ("AMD", "Advanced Micro Devices", MarketSegment.INDICES, "US Semiconductors", 141.20, 139.40, 2),
    ("NFLX", "Netflix Inc.", MarketSegment.INDICES, "US Comm Services", 885.50, 879.00, 2),
    ("QQQ", "Invesco QQQ Trust (NASDAQ-100 ETF)", MarketSegment.INDICES, "US Tech ETF", 509.20, 505.80, 2),
    ("SPY", "SPDR S&P 500 ETF Trust", MarketSegment.INDICES, "US Broad ETF", 603.40, 601.10, 2),
)


def kenya_nse_session_status(now_utc: datetime | None = None) -> dict[str, Any]:
    """Compute exact Nairobi Securities Exchange (EAT = UTC+3) trading session status."""
    utc_dt = now_utc or datetime.now(UTC)
    eat_dt = utc_dt + timedelta(hours=3)
    wd = eat_dt.weekday()
    hm = eat_dt.hour * 60 + eat_dt.minute
    if wd >= 5:
        phase = "WEEKEND_CLOSED"
        is_open = False
    elif 8 * 60 <= hm < 9 * 60 + 30:
        phase = "PRE_OPEN"
        is_open = False
    elif 9 * 60 + 30 <= hm < 15 * 60:
        phase = "CONTINUOUS_TRADING"
        is_open = True
    elif 15 * 60 <= hm < 15 * 60 + 30:
        phase = "POST_CLOSE"
        is_open = False
    else:
        phase = "CLOSED"
        is_open = False
    return {
        "exchange": "Nairobi Securities Exchange (NSE)",
        "timezone": "EAT (UTC+3)",
        "local_time": eat_dt.strftime("%Y-%m-%d %H:%M:%S EAT"),
        "phase": phase,
        "is_open": is_open,
        "hours": "09:30–15:00 EAT (Mon–Fri)",
        "settlement": "T+3 (CDSC)",
    }


def world_market_clocks(now_utc: datetime | None = None) -> list[dict[str, Any]]:
    """Return live status of major global financial centers (NYC, LDN, TYO, SYD, NBO) with DST awareness."""
    utc_dt = now_utc or datetime.now(UTC)
    specs = (
        ("NYC", "New York", "America/New_York", -5, 9 * 60 + 30, 16 * 60, "US Equities & NY FX"),
        ("LDN", "London", "Europe/London", 0, 8 * 60, 16 * 60 + 30, "London FX & FTSE"),
        ("TYO", "Tokyo", "Asia/Tokyo", 9, 9 * 60, 15 * 60, "Asia Session & Nikkei"),
        ("SYD", "Sydney", "Australia/Sydney", 11, 10 * 60, 16 * 60, "Pacific Open"),
        ("NBO", "Nairobi", "Africa/Nairobi", 3, 9 * 60 + 30, 15 * 60, "NSE Kenya (EAT)"),
    )
    out: list[dict[str, Any]] = []
    for code, city, tz_name, off_h, open_m, close_m, desc in specs:
        try:
            from zoneinfo import ZoneInfo

            local = utc_dt.astimezone(ZoneInfo(tz_name))
        except Exception:
            local = utc_dt + timedelta(hours=off_h)
        wd = local.weekday()
        hm = local.hour * 60 + local.minute
        is_open = wd < 5 and (open_m <= hm < close_m)
        out.append(
            {
                "code": code,
                "city": city,
                "local_time": local.strftime("%H:%M"),
                "date": local.strftime("%a %d %b"),
                "is_open": is_open,
                "status": "OPEN" if is_open else "CLOSED",
                "desc": desc,
            }
        )
    return out


def compute_chart_studies(bars: list[dict[str, float]], *, digits: int = 2) -> dict[str, Any]:
    """Compute technical overlays (EMA20/50/200, Donchian20, Bollinger20, RSI14, MACD, PWH/PWL)."""
    n = len(bars)
    if n == 0:
        return {}
    closes = [float(b["close"]) for b in bars]
    highs = [float(b["high"]) for b in bars]
    lows = [float(b["low"]) for b in bars]

    def _ema(vals: list[float], period: int) -> list[float]:
        k = 2.0 / (period + 1.0)
        res = [vals[0]]
        for v in vals[1:]:
            res.append(v * k + res[-1] * (1.0 - k))
        return [round(x, digits) for x in res]

    ema20 = _ema(closes, 20)
    ema50 = _ema(closes, 50)
    ema200 = _ema(closes, min(200, max(20, n)))
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    macd_line = [round(ema12[i] - ema26[i], max(4, digits)) for i in range(n)]
    macd_sig = _ema(macd_line, 9)
    macd_hist = [round(macd_line[i] - macd_sig[i], max(4, digits)) for i in range(n)]

    donch_hi: list[float] = []
    donch_lo: list[float] = []
    bb_up: list[float] = []
    bb_lo: list[float] = []
    ret_hist: list[float] = [0.0]
    for i in range(n):
        w_start = max(0, i - 19)
        donch_hi.append(round(max(highs[w_start : i + 1]), digits))
        donch_lo.append(round(min(lows[w_start : i + 1]), digits))
        win = closes[w_start : i + 1]
        mean = sum(win) / len(win)
        var = sum((x - mean) ** 2 for x in win) / max(1, len(win))
        sd = var**0.5
        bb_up.append(round(mean + 2.0 * sd, digits))
        bb_lo.append(round(mean - 2.0 * sd, digits))
        if i > 0:
            prev_c = closes[i - 1]
            ret_hist.append(round(((closes[i] - prev_c) / prev_c) * 100.0, 3) if prev_c > 0 else 0.0)

    # RSI(14)
    rsi14 = [50.0] * n
    if n > 14:
        gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, n)]
        losses = [abs(min(0.0, closes[i] - closes[i - 1])) for i in range(1, n)]
        ag = sum(gains[:14]) / 14.0
        al = sum(losses[:14]) / 14.0
        for i in range(14, n):
            if i > 14:
                ag = (ag * 13.0 + gains[i - 1]) / 14.0
                al = (al * 13.0 + losses[i - 1]) / 14.0
            rsi14[i] = round(100.0 if al <= 1e-12 else 100.0 - (100.0 / (1.0 + ag / al)), 1)

    # Rolling Session/Anchored VWAP + +/- 1.5 sigma bands (Quantower / Institutional)
    vwap: list[float] = []
    vwap_up: list[float] = []
    vwap_lo: list[float] = []
    cum_pv = 0.0
    cum_v = 0.0
    cum_p2v = 0.0
    last_day = -1
    for i in range(n):
        tp_i = (highs[i] + lows[i] + closes[i]) / 3.0
        vol_i = max(1.0, float(bars[i].get("volume", 1.0) or 1.0))
        ts_i = float(bars[i].get("ts", 0.0) or 0.0)
        day_k = int(ts_i // 86400) if ts_i > 1e8 else (i // 24)
        if day_k != last_day and n >= 30:
            cum_pv = 0.0
            cum_v = 0.0
            cum_p2v = 0.0
            last_day = day_k
        cum_pv += tp_i * vol_i
        cum_v += vol_i
        cum_p2v += (tp_i * tp_i) * vol_i
        vw = cum_pv / max(cum_v, 1e-9)
        var_vw = max(0.0, (cum_p2v / max(cum_v, 1e-9)) - (vw * vw))
        sd_vw = var_vw**0.5
        vwap.append(round(vw, digits))
        vwap_up.append(round(vw + 1.5 * sd_vw, digits))
        vwap_lo.append(round(vw - 1.5 * sd_vw, digits))

    # LuxAlgo-inspired Oscillator Matrix (HyperWave normalized momentum + Signal + Money Flow)
    lux_raw: list[float] = []
    for i in range(n):
        w0 = max(0, i - 13)
        hi_w = max(highs[w0 : i + 1])
        lo_w = min(lows[w0 : i + 1])
        stoch = 50.0 if (hi_w - lo_w) <= 1e-12 else ((closes[i] - lo_w) / (hi_w - lo_w)) * 100.0
        lux_raw.append(0.55 * rsi14[i] + 0.45 * stoch)
    lux_hw = [round(x, 1) for x in _ema(lux_raw, 5)]
    lux_sig = [round(x, 1) for x in _ema(lux_hw, 8)]
    lux_flow: list[float] = []
    for i in range(n):
        rng_i = max(1e-9, highs[i] - lows[i])
        clv_i = ((closes[i] - lows[i]) - (highs[i] - closes[i])) / rng_i  # [-1, +1]
        lux_flow.append(round(50.0 + clv_i * 40.0, 1))
    lux_flow = [round(x, 1) for x in _ema(lux_flow, 9)]

    # LuxAlgo-inspired Smart Money Concepts (Strictly Causal BOS/CHoCH, Order Blocks & FVGs)
    smc_breaks: list[dict[str, Any]] = []
    smc_obs: list[dict[str, Any]] = []
    smc_fvgs: list[dict[str, Any]] = []
    if n >= 20:
        piv = 4
        last_sh: tuple[int, float] | None = None
        last_sl: tuple[int, float] | None = None
        trend_dir = 0
        for i in range(piv * 2, n):
            c_idx = i - piv
            ch = highs[c_idx]
            cl = lows[c_idx]
            if all(highs[j] <= ch for j in range(c_idx - piv, c_idx + piv + 1)):
                last_sh = (c_idx, ch)
            if all(lows[j] >= cl for j in range(c_idx - piv, c_idx + piv + 1)):
                last_sl = (c_idx, cl)
            if last_sh is not None and closes[i] > last_sh[1] and closes[i - 1] <= last_sh[1]:
                kind = "CHoCH" if trend_dir == -1 else "BOS"
                trend_dir = 1
                smc_breaks.append({"kind": kind, "dir": "BULL", "from_idx": last_sh[0], "to_idx": i, "price": round(last_sh[1], digits)})
                # Last bearish candle before impulse = Bullish Order Block
                for k in range(i - 1, max(last_sh[0] - 1, i - 10), -1):
                    if float(bars[k]["close"]) < float(bars[k]["open"]):
                        smc_obs.append({"dir": "BULL", "idx": k, "high": round(highs[k], digits), "low": round(lows[k], digits)})
                        break
                last_sh = None
            elif last_sl is not None and closes[i] < last_sl[1] and closes[i - 1] >= last_sl[1]:
                kind = "CHoCH" if trend_dir == 1 else "BOS"
                trend_dir = -1
                smc_breaks.append({"kind": kind, "dir": "BEAR", "from_idx": last_sl[0], "to_idx": i, "price": round(last_sl[1], digits)})
                for k in range(i - 1, max(last_sl[0] - 1, i - 10), -1):
                    if float(bars[k]["close"]) > float(bars[k]["open"]):
                        smc_obs.append({"dir": "BEAR", "idx": k, "high": round(highs[k], digits), "low": round(lows[k], digits)})
                        break
                last_sl = None
        # Fair Value Gaps (unmitigated recent FVGs)
        for i in range(max(2, n - 80), n):
            if lows[i] > highs[i - 2]:
                gap_lo, gap_hi = highs[i - 2], lows[i]
                if not any(lows[m] <= gap_lo for m in range(i + 1, n)):
                    smc_fvgs.append({"dir": "BULL", "idx": i - 1, "high": round(gap_hi, digits), "low": round(gap_lo, digits)})
            elif highs[i] < lows[i - 2]:
                gap_lo, gap_hi = highs[i], lows[i - 2]
                if not any(highs[m] >= gap_hi for m in range(i + 1, n)):
                    smc_fvgs.append({"dir": "BEAR", "idx": i - 1, "high": round(gap_hi, digits), "low": round(gap_lo, digits)})

    split = max(1, n // 2)
    pwh = round(max(highs[:split]), digits)
    pwl = round(min(lows[:split]), digits)
    weekly_open = round(float(bars[max(0, n - min(24, n))]["open"]), digits)

    return {
        "ema20": ema20,
        "ema50": ema50,
        "ema200": ema200,
        "vwap": vwap,
        "vwap_upper": vwap_up,
        "vwap_lower": vwap_lo,
        "donchian_high": donch_hi,
        "donchian_low": donch_lo,
        "bb_upper": bb_up,
        "bb_lower": bb_lo,
        "rsi14": rsi14,
        "macd_line": macd_line,
        "macd_signal": macd_sig,
        "macd_hist": macd_hist,
        "ret_pct_hist": ret_hist,
        "lux_hyperwave": lux_hw,
        "lux_signal": lux_sig,
        "lux_flow": lux_flow,
        "smc_breaks": smc_breaks[-12:],
        "smc_obs": smc_obs[-6:],
        "smc_fvgs": smc_fvgs[-8:],
        "levels": {
            "weekly_open": weekly_open,
            "pwh": pwh,
            "pwl": pwl,
        },
    }


class MarketDataHub:
    """Unified Multi-Asset Market Data Provider Registry with TTL caching & offline resilience."""

    def __init__(
        self,
        *,
        primary_venue: VenueAdapter | None = None,
        warehouse: ParquetMarketWarehouse | None = None,
        allow_network: bool = False,
        cache_ttl_seconds: float = 45.0,
        seed: int = 2026,
    ) -> None:
        self.primary_venue = primary_venue
        self.warehouse = warehouse
        self.allow_network = allow_network
        self.cache_ttl_seconds = cache_ttl_seconds
        self._lock = threading.RLock()
        self._rng = random.Random(seed)
        self._quotes: dict[str, MarketQuote] = {}
        self._live_bid_ask: dict[str, tuple[float, float]] = {}
        self._bar_cache: dict[tuple[str, str], tuple[float, list[dict[str, float]]]] = {}
        self._last_refresh_mono: dict[str, float] = {}
        self._last_venue_sync_mono: float = 0.0
        self._http = httpx.Client(
            headers=_HTTP_HEADERS,
            timeout=4.0,
            follow_redirects=True,
            limits=httpx.Limits(max_connections=24, max_keepalive_connections=12),
        )
        self._canada_macro: dict[str, Any] = {
            "central_bank": "Bank of Canada (BoC)",
            "policy_rate_pct": 2.50,
            "obs_date": "",
            "source": "boc_baseline",
        }
        self._crypto_global: dict[str, Any] = {
            "total_market_cap_usd": 3_180_000_000_000.0,
            "total_volume_24h_usd": 112_500_000_000.0,
            "btc_dominance_pct": 58.6,
            "eth_dominance_pct": 12.9,
            "market_cap_change_24h_pct": 1.48,
            "source": "baseline",
        }
        self._cbk_macro: dict[str, Any] = {
            "central_bank": "Central Bank of Kenya (CBK)",
            "cbr_pct": 8.75,
            "tbill_91d_pct": 8.75,
            "tbill_182d_pct": 9.18,
            "tbill_364d_pct": 9.85,
            "inflation_yoy_pct": 7.60,
            "usdkes_indicative": 130.12,
            "source": "cbk_baseline",
        }
        self.kenya_scraper = KenyaNSEScraper(allow_network=allow_network)
        self._nse_meta: dict[str, Any] = {
            "nasi_ytd": "+45.16 (+24.2%)",
            "total_mcap_kes": "KES 3.97Tr",
            "source": "nse_baseline",
            "breadth": {"total": 25, "advancers": 18, "decliners": 5, "unchanged": 2, "total_volume": 32_500_000},
            "corporate_actions": [],
        }
        self._seed_all_markets()

    def _seed_all_markets(self) -> None:
        for sym, name, px, prev, digs in _FOREX_SEED:
            chg = px - prev
            pct = (chg / prev) * 100.0 if prev else 0.0
            self._quotes[sym] = MarketQuote(
                symbol=sym,
                name=name,
                market=MarketSegment.FOREX,
                price=px,
                prev_close=prev,
                change=chg,
                change_pct=pct,
                high_24h=max(px, prev) * 1.0035,
                low_24h=min(px, prev) * 0.9965,
                currency=sym[-3:],
                sector="G10 / East Africa FX",
                digits=digs,
                source="baseline",
            )
        for sym, name, px, prev, vol, mcap_b in _CRYPTO_SEED:
            chg = px - prev
            pct = (chg / prev) * 100.0 if prev else 0.0
            digs = 2 if px >= 10 else 4
            self._quotes[sym] = MarketQuote(
                symbol=sym,
                name=name,
                market=MarketSegment.CRYPTO,
                price=px,
                prev_close=prev,
                change=chg,
                change_pct=pct,
                high_24h=max(px, prev) * 1.024,
                low_24h=min(px, prev) * 0.976,
                volume=vol,
                market_cap_usd=mcap_b * 1_000_000_000.0,
                currency="USD",
                sector="Digital Assets",
                digits=digs,
                source="baseline",
            )
        for sym, name, sec, px, prev, vol, mcap_m, pe, dy in _NSE_SEED:
            chg = px - prev
            pct = (chg / prev) * 100.0 if prev else 0.0
            eps = (px / pe) if pe > 0 else None
            self._quotes[sym] = MarketQuote(
                symbol=sym,
                name=name,
                market=MarketSegment.NSE_KENYA,
                price=px,
                prev_close=prev,
                change=chg,
                change_pct=pct,
                high_24h=max(px, prev) * 1.015,
                low_24h=min(px, prev) * 0.985,
                volume=vol,
                market_cap_usd=mcap_m * 1_000_000.0,
                currency="KES",
                sector=sec,
                pe_ratio=pe if pe > 0 else None,
                dividend_yield_pct=dy if dy > 0 else None,
                eps=eps,
                digits=2,
                source="nse_baseline",
            )
        # Seed all 74 official NSE listed equities, 2026 IPOs, REITs, ETFs & GDRs
        try:
            from .kenya_nse_universe import EXTENDED_NSE_PROFILES, LIVE_DEC2026_PRICES_TOP25

            for sym, live_px in LIVE_DEC2026_PRICES_TOP25.items():
                if sym in self._quotes and live_px > 0:
                    q = self._quotes[sym]
                    q.price = float(live_px)
                    q.prev_close = round(float(live_px) * 0.996, 2)
                    q.change = round(q.price - q.prev_close, 2)
                    q.change_pct = round((q.change / q.prev_close) * 100.0, 2) if q.prev_close else 0.0
                    q.high_24h = round(q.price * 1.015, 2)
                    q.low_24h = round(q.price * 0.985, 2)
            for sym, prof in EXTENDED_NSE_PROFILES.items():
                if sym in self._quotes:
                    continue
                px = float(prof.get("default_price", 10.0))
                prev = round(px * 0.996, 2)
                chg = round(px - prev, 2)
                pct = round((chg / prev) * 100.0, 2) if prev else 0.0
                shares_m = float(prof.get("shares_m", 100.0))
                self._quotes[sym] = MarketQuote(
                    symbol=sym,
                    name=str(prof.get("name", sym)),
                    market=MarketSegment.NSE_KENYA,
                    price=px,
                    prev_close=prev,
                    change=chg,
                    change_pct=pct,
                    high_24h=round(px * 1.015, 2),
                    low_24h=round(px * 0.985, 2),
                    volume=25_000.0,
                    market_cap_usd=((px * shares_m) / 130.12) * 1_000_000.0,
                    currency="KES",
                    sector=str(prof.get("sector", "NSE Listed Equity")),
                    digits=2,
                    source="nse_baseline_all",
                )
        except Exception:
            pass
        for sym, name, seg, sec, px, prev, digs in _MACRO_INDICES_COMMODITIES_SEED:
            chg = px - prev
            pct = (chg / prev) * 100.0 if prev else 0.0
            self._quotes[sym] = MarketQuote(
                symbol=sym,
                name=name,
                market=seg,
                price=px,
                prev_close=prev,
                change=chg,
                change_pct=pct,
                high_24h=max(px, prev) * 1.006,
                low_24h=min(px, prev) * 0.994,
                currency="KES" if sym.startswith("KE_") else ("CAD" if sym.startswith("CA") else "USD"),
                sector=sec,
                digits=digs,
                source="baseline",
            )

    def sync_from_primary_venue(self, *, force: bool = False) -> None:
        """Overlay live quotes (bid/ask/mid) from connected MT5 / Simulated venue (0.5s throttle)."""
        if self.primary_venue is None:
            return
        now_m = time.monotonic()
        if not force and (now_m - self._last_venue_sync_mono) < 0.5:
            return
        self._last_venue_sync_mono = now_m
        with self._lock:
            target_syms = [
                sym
                for sym, q in self._quotes.items()
                if q.market in (MarketSegment.FOREX, MarketSegment.COMMODITIES, MarketSegment.INDICES)
            ]
        updates: dict[str, tuple[float, float, float]] = {}
        prev_updates: dict[str, float] = {}
        now_mono = time.monotonic()
        need_prev_sync = (now_mono - self._last_refresh_mono.get("mt5_prev_close", 0.0)) >= 900.0
        for sym in target_syms:
            bid, ask = self.primary_venue.get_quote(sym)
            if bid > 0 and ask > 0:
                updates[sym] = (bid, ask, (bid + ask) * 0.5)
                if need_prev_sync:
                    try:
                        d1 = self.primary_venue.get_ohlcv_bars(sym, timeframe="D1", count=2)
                        if d1 and len(d1) >= 2 and float(d1[-2].get("close", 0.0)) > 0.0:
                            prev_updates[sym] = float(d1[-2]["close"])
                    except Exception:
                        pass
        if not updates:
            return
        now_iso = utc_now_iso()
        with self._lock:
            if need_prev_sync and prev_updates:
                self._last_refresh_mono["mt5_prev_close"] = now_mono
            for sym, (bid, ask, mid) in updates.items():
                self._live_bid_ask[sym] = (bid, ask)
                q = self._quotes.get(sym)
                if q is not None:
                    if sym in prev_updates:
                        q.prev_close = prev_updates[sym]
                    q.price = mid
                    q.change = mid - q.prev_close
                    q.change_pct = (q.change / q.prev_close) * 100.0 if q.prev_close else 0.0
                    q.high_24h = max(q.high_24h, mid) if q.high_24h > 0 else mid
                    q.low_24h = min(q.low_24h, mid) if q.low_24h > 0 else mid
                    q.source = f"venue:{self.primary_venue.venue_id}"
                    q.updated_at = now_iso

    def refresh_live_feeds(self, *, force: bool = False) -> dict[str, Any]:
        """Fetch all live public keyless feeds IN PARALLEL (Binance, CoinGecko, FX/KES, NSE Kenya, Yahoo, FRED)."""
        self.sync_from_primary_venue()
        status: dict[str, Any] = {"crypto": "cached", "forex_kes": "cached", "nse": "cached"}
        if not self.allow_network and not force:
            return status

        now_mono = time.monotonic()

        def _fetch_crypto() -> str:
            if not force and (now_mono - self._last_refresh_mono.get("crypto", 0.0)) < min(2.5, self.cache_ttl_seconds):
                return "cached"
            try:
                with self._lock:
                    crypto_syms = [q.symbol for q in self._quotes.values() if q.market is MarketSegment.CRYPTO]
                sym_param = "[" + ",".join(f'"{s}"' for s in crypto_syms) + "]"
                resp = self._http.get(
                    "https://api.binance.com/api/v3/ticker/24hr",
                    params={"symbols": sym_param},
                    timeout=3.0,
                )
                if resp.status_code == 200:
                    rows = resp.json()
                    with self._lock:
                        for row in rows:
                            s = str(row.get("symbol", "")).upper()
                            if s in self._quotes:
                                q = self._quotes[s]
                                q.price = float(row.get("lastPrice", q.price))
                                q.prev_close = float(row.get("prevClosePrice", q.prev_close))
                                q.change = float(row.get("priceChange", q.price - q.prev_close))
                                q.change_pct = float(row.get("priceChangePercent", q.change_pct))
                                q.high_24h = float(row.get("highPrice", q.high_24h))
                                q.low_24h = float(row.get("lowPrice", q.low_24h))
                                q.volume = float(row.get("quoteVolume", q.volume))
                                q.source = "binance_public"
                                q.updated_at = utc_now_iso()
                        self._last_refresh_mono["crypto"] = now_mono
                    return "live:binance_public"
            except Exception as exc:
                return f"fallback:{type(exc).__name__}"
            return "cached"

        def _fetch_coingecko() -> str:
            if not force and (now_mono - self._last_refresh_mono.get("crypto_global", 0.0)) < max(180.0, self.cache_ttl_seconds):
                return "cached"
            try:
                cg_resp = httpx.get("https://api.coingecko.com/api/v3/global", headers=_HTTP_HEADERS, timeout=3.5)
                if cg_resp.status_code == 200:
                    gd = cg_resp.json().get("data", {})
                    if isinstance(gd, dict):
                        with self._lock:
                            mcap = gd.get("total_market_cap", {})
                            vol = gd.get("total_volume", {})
                            dom = gd.get("market_cap_percentage", {})
                            if "usd" in mcap:
                                self._crypto_global["total_market_cap_usd"] = float(mcap["usd"])
                            if "usd" in vol:
                                self._crypto_global["total_volume_24h_usd"] = float(vol["usd"])
                            if "btc" in dom:
                                self._crypto_global["btc_dominance_pct"] = round(float(dom["btc"]), 1)
                            if "eth" in dom:
                                self._crypto_global["eth_dominance_pct"] = round(float(dom["eth"]), 1)
                            if "market_cap_change_percentage_24h_usd" in gd:
                                self._crypto_global["market_cap_change_24h_pct"] = round(
                                    float(gd["market_cap_change_percentage_24h_usd"]), 2
                                )
                            self._crypto_global["source"] = "coingecko"
                            self._last_refresh_mono["crypto_global"] = now_mono
                        return "live:coingecko"
            except Exception:
                pass
            return "cached"

        def _fetch_forex_kes() -> str:
            if not force and (now_mono - self._last_refresh_mono.get("forex_kes", 0.0)) < max(180.0, self.cache_ttl_seconds):
                return "cached"
            try:
                resp = httpx.get("https://open.er-api.com/v6/latest/USD", timeout=3.5)
                if resp.status_code == 200:
                    rates = resp.json().get("rates", {})
                    if isinstance(rates, dict) and "KES" in rates:
                        usdkes = float(rates["KES"])
                        eur_per_usd = float(rates.get("EUR", 0.922))
                        gbp_per_usd = float(rates.get("GBP", 0.788))
                        with self._lock:
                            self._cbk_macro["usdkes_indicative"] = round(usdkes, 2)
                            for sym, px in (
                                ("USDKES", usdkes),
                                ("EURKES", usdkes / max(eur_per_usd, 1e-6)),
                                ("GBPKES", usdkes / max(gbp_per_usd, 1e-6)),
                            ):
                                if sym in self._quotes:
                                    q = self._quotes[sym]
                                    q.price = px
                                    q.change = px - q.prev_close
                                    q.change_pct = (q.change / q.prev_close) * 100.0 if q.prev_close else 0.0
                                    q.source = "open_er_api"
                                    q.updated_at = utc_now_iso()
                            self._last_refresh_mono["forex_kes"] = now_mono
                        return "open_er_api"
            except Exception as exc:
                return f"fallback:{type(exc).__name__}"
            return "cached"

        def _fetch_nse_kenya() -> str:
            if not force and (now_mono - self._last_refresh_mono.get("nse", 0.0)) < max(180.0, self.cache_ttl_seconds):
                return "cached"
            board = self.kenya_scraper.scrape_nse_board(force=force)
            actions = self.kenya_scraper.scrape_corporate_actions(force=force)
            stocks = board.get("stocks") or []
            updated_nse = 0
            now_iso = utc_now_iso()
            with self._lock:
                if actions:
                    self._nse_meta["corporate_actions"] = actions
                if board.get("nasi_ytd"):
                    self._nse_meta["nasi_ytd"] = board["nasi_ytd"]
                if board.get("total_mcap_kes"):
                    self._nse_meta["total_mcap_kes"] = board["total_mcap_kes"]
                if board.get("nasi_price") and "NASI" in self._quotes:
                    nq = self._quotes["NASI"]
                    nq.price = float(board["nasi_price"])
                    n_chg = float(board.get("nasi_change") or 0.0)
                    nq.prev_close = max(1.0, nq.price - n_chg)
                    nq.change = n_chg
                    nq.change_pct = (n_chg / nq.prev_close) * 100.0 if nq.prev_close else 0.0
                    nq.source = "afx_nse_live"
                    nq.updated_at = now_iso
                for row in stocks:
                    tk = str(row["symbol"]).upper()
                    px = float(row["price"])
                    if px <= 0:
                        continue
                    if tk in self._quotes:
                        q = self._quotes[tk]
                        q.price = px
                        q.prev_close = float(row["prev_close"])
                        q.change = float(row["change"])
                        q.change_pct = float(row["change_pct"])
                        q.volume = float(row["volume"])
                        q.high_24h = max(q.high_24h, px)
                        q.low_24h = min(q.low_24h, px) if q.low_24h > 0 else px
                        q.source = "afx_nse_live"
                        q.updated_at = now_iso
                    else:
                        self._quotes[tk] = MarketQuote(
                            symbol=tk,
                            name=str(row.get("name", tk)),
                            market=MarketSegment.NSE_KENYA,
                            price=px,
                            prev_close=float(row["prev_close"]),
                            change=float(row["change"]),
                            change_pct=float(row["change_pct"]),
                            high_24h=px,
                            low_24h=px,
                            volume=float(row["volume"]),
                            currency="KES",
                            sector="NSE Listed Equity",
                            digits=2,
                            source="afx_nse_live",
                            updated_at=now_iso,
                        )
                    updated_nse += 1
                if updated_nse > 0:
                    self._nse_meta["breadth"] = board.get("breadth", self._nse_meta["breadth"])
                    self._nse_meta["source"] = "afx_nse_live"
                    self._last_refresh_mono["nse"] = now_mono
                    return f"afx_nse_live:{updated_nse}"
            return "baseline"

        def _fetch_yahoo_core() -> str:
            if not force and (now_mono - self._last_refresh_mono.get("yahoo_core", 0.0)) < min(25.0, self.cache_ttl_seconds):
                return "cached"
            yahoo_targets = (
                "NAS100", "SPX500", "US30", "UK100", "DAX40", "DXY", "VIX",
                "XAUUSD", "XAGUSD", "WTI", "BRENT", "NATGAS",
                "US3M", "US5Y", "US10Y", "US30Y",
                "EURUSD", "GBPUSD", "USDJPY", "USDCAD", "AUDUSD", "AUDJPY", "USDCHF",
                "NVDA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "TSLA", "AVGO", "AMD", "QQQ", "SPY",
            )
            with ThreadPoolExecutor(max_workers=12) as pool:
                results = list(pool.map(lambda s: self._fetch_yahoo_bars(s, 60), yahoo_targets))
            refreshed = sum(1 for r in results if r)
            if refreshed > 0:
                with self._lock:
                    self._last_refresh_mono["yahoo_core"] = now_mono
                return f"yahoo:{refreshed}"
            return "cached"

        def _fetch_fred() -> str:
            if not force and (now_mono - self._last_refresh_mono.get("fred_rates", 0.0)) < max(180.0, self.cache_ttl_seconds):
                return "cached"
            fred_ok = 0
            for sym, series_id in (("US2Y", "DGS2"), ("US5Y", "DGS5"), ("US10Y", "DGS10"), ("US30Y", "DGS30")):
                try:
                    fr = self._http.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}", timeout=3.0)
                    if fr.status_code == 200:
                        lines = [
                            ln.strip()
                            for ln in fr.text.splitlines()
                            if ln.strip() and len(ln.strip()) >= 4 and ln.strip()[:4].isdigit()
                        ]
                        vals = [float(ln.split(",")[1]) for ln in lines[-10:] if "," in ln and ln.split(",")[1] not in (".", "")]
                        if vals:
                            with self._lock:
                                fq = self._quotes.get(sym)
                                if fq is not None:
                                    fq.price = vals[-1]
                                    if len(vals) >= 2:
                                        fq.prev_close = vals[-2]
                                    fq.change = fq.price - fq.prev_close
                                    fq.change_pct = (fq.change / fq.prev_close) * 100.0 if fq.prev_close else 0.0
                                    fq.source = "fred_live"
                                    fq.updated_at = utc_now_iso()
                            fred_ok += 1
                except Exception:
                    continue
            if fred_ok > 0:
                with self._lock:
                    self._last_refresh_mono["fred_rates"] = now_mono
                return f"fred:{fred_ok}"
            return "cached"

        def _fetch_bank_of_canada() -> str:
            """Fetch LIVE official Canadian Government benchmark bond yields & BoC policy rate via Valet API."""
            if not force and (now_mono - self._last_refresh_mono.get("boc_bonds", 0.0)) < max(180.0, self.cache_ttl_seconds):
                return "cached"
            boc_map = {
                "BD.CDN.2YR.DQ.YLD": "CA2Y",
                "BD.CDN.3YR.DQ.YLD": "CA3Y",
                "BD.CDN.5YR.DQ.YLD": "CA5Y",
                "BD.CDN.7YR.DQ.YLD": "CA7Y",
                "BD.CDN.10YR.DQ.YLD": "CA10Y",
                "BD.CDN.LONG.DQ.YLD": "CA30Y",
                "BD.CDN.RRB.DQ.YLD": "CA_RRB",
            }
            updated = 0
            try:
                rb = self._http.get(
                    "https://www.bankofcanada.ca/valet/observations/group/bond_yields_benchmark/json?recent=5",
                    timeout=4.5,
                )
                if rb.status_code == 200:
                    obs = rb.json().get("observations") or []
                    if obs:
                        now_iso = utc_now_iso()
                        latest_d = str(obs[-1].get("d", ""))
                        with self._lock:
                            for s_key, q_sym in boc_map.items():
                                series_vals = [
                                    float(o[s_key]["v"])
                                    for o in obs
                                    if s_key in o and isinstance(o[s_key], dict) and o[s_key].get("v") not in (None, "")
                                ]
                                if series_vals and q_sym in self._quotes:
                                    q = self._quotes[q_sym]
                                    q.price = series_vals[-1]
                                    if len(series_vals) >= 2:
                                        q.prev_close = series_vals[-2]
                                    q.change = q.price - q.prev_close
                                    q.change_pct = (q.change / q.prev_close) * 100.0 if q.prev_close else 0.0
                                    q.source = "bank_of_canada_valet"
                                    q.updated_at = now_iso
                                    updated += 1
                            self._canada_macro["obs_date"] = latest_d
                            self._canada_macro["source"] = "bank_of_canada_valet"
            except Exception:
                pass
            try:
                rp = self._http.get(
                    "https://www.bankofcanada.ca/valet/observations/V39079/json?recent=3",
                    timeout=4.0,
                )
                if rp.status_code == 200:
                    obs_p = rp.json().get("observations") or []
                    p_vals = [
                        float(o["V39079"]["v"])
                        for o in obs_p
                        if "V39079" in o and isinstance(o["V39079"], dict) and o["V39079"].get("v") not in (None, "")
                    ]
                    if p_vals and "CA_POL" in self._quotes:
                        with self._lock:
                            q = self._quotes["CA_POL"]
                            q.price = p_vals[-1]
                            if len(p_vals) >= 2:
                                q.prev_close = p_vals[-2]
                            q.change = q.price - q.prev_close
                            q.change_pct = (q.change / q.prev_close) * 100.0 if q.prev_close else 0.0
                            q.source = "bank_of_canada_valet"
                            q.updated_at = utc_now_iso()
                            self._canada_macro["policy_rate_pct"] = p_vals[-1]
                            updated += 1
            except Exception:
                pass
            if updated > 0:
                with self._lock:
                    self._last_refresh_mono["boc_bonds"] = now_mono
                return f"bank_of_canada_valet:{updated}"
            return "cached"

        # Execute all 7 independent provider groups concurrently for ultra-fast live refresh
        with ThreadPoolExecutor(max_workers=7) as pool:
            f_crypto = pool.submit(_fetch_crypto)
            f_cg = pool.submit(_fetch_coingecko)
            f_fx = pool.submit(_fetch_forex_kes)
            f_nse = pool.submit(_fetch_nse_kenya)
            f_yh = pool.submit(_fetch_yahoo_core)
            f_fred = pool.submit(_fetch_fred)
            f_boc = pool.submit(_fetch_bank_of_canada)
            status["crypto"] = f_crypto.result()
            status["crypto_global"] = f_cg.result()
            status["forex_kes"] = f_fx.result()
            status["nse"] = f_nse.result()
            status["indices_fx"] = f_yh.result()
            status["fred_rates"] = f_fred.result()
            status["boc_canada_bonds"] = f_boc.result()

        return status

    def get_live_tick_snapshot(self) -> dict[str, dict[str, Any]]:
        """Lightweight quote snapshot (with live bid/ask/spread) for 1s SSE streaming in the terminal UI."""
        self.sync_from_primary_venue()
        # Fast non-blocking Binance crypto tick refresh if stale > 3s
        now_m = time.monotonic()
        if self.allow_network and (now_m - self._last_refresh_mono.get("crypto", 0.0)) >= 3.0:
            try:
                with self._lock:
                    crypto_syms = [q.symbol for q in self._quotes.values() if q.market is MarketSegment.CRYPTO]
                sym_param = "[" + ",".join(f'"{s}"' for s in crypto_syms) + "]"
                resp = self._http.get(
                    "https://api.binance.com/api/v3/ticker/bookTicker",
                    params={"symbols": sym_param},
                    timeout=1.5,
                )
                if resp.status_code == 200:
                    rows = resp.json()
                    now_iso = utc_now_iso()
                    with self._lock:
                        for row in rows:
                            s = str(row.get("symbol", "")).upper()
                            b = float(row.get("bidPrice") or 0.0)
                            a = float(row.get("askPrice") or 0.0)
                            if s in self._quotes and b > 0 and a > 0:
                                mid = (b + a) * 0.5
                                self._live_bid_ask[s] = (b, a)
                                q = self._quotes[s]
                                q.price = mid
                                q.change = mid - q.prev_close
                                q.change_pct = (q.change / q.prev_close) * 100.0 if q.prev_close else 0.0
                                q.source = "binance_book"
                                q.updated_at = now_iso
                        self._last_refresh_mono["crypto"] = now_m
            except Exception:
                pass
        with self._lock:
            out: dict[str, dict[str, Any]] = {}
            for sym, q in self._quotes.items():
                ba = self._live_bid_ask.get(sym)
                if ba is not None:
                    bid, ask = ba
                else:
                    half_sp = q.price * (0.00012 if q.market is MarketSegment.FOREX else 0.00025)
                    bid, ask = max(0.0, q.price - half_sp), q.price + half_sp
                out[sym] = {
                    "price": round(q.price, q.digits),
                    "bid": round(bid, q.digits),
                    "ask": round(ask, q.digits),
                    "spread": round(max(0.0, ask - bid), q.digits),
                    "change": round(q.change, q.digits),
                    "change_pct": round(q.change_pct, 2),
                    "digits": q.digits,
                    "currency": q.currency,
                    "source": q.source,
                    "updated_at": q.updated_at,
                }
            return out

    def _fetch_binance_bars(
        self, sym: str, count: int, *, timeframe: str = "H1", before_ts: float | None = None
    ) -> list[dict[str, float]]:
        interval_map = {
            "M1": "1m",
            "M5": "5m",
            "M15": "15m",
            "M30": "30m",
            "H1": "1h",
            "H4": "4h",
            "D1": "1d",
            "W1": "1w",
        }
        tf = timeframe.upper().strip()
        b_int = interval_map.get(tf, "1h")
        params: dict[str, Any] = {"symbol": sym, "interval": b_int, "limit": max(20, min(count, 500))}
        if before_ts is not None and before_ts > 0:
            params["endTime"] = int(before_ts * 1000) - 1
        try:
            resp = self._http.get(
                "https://api.binance.com/api/v3/klines",
                params=params,
                timeout=3.5,
            )
            if resp.status_code != 200:
                return []
            raw = resp.json()
            bars: list[dict[str, float]] = []
            for row in raw:
                ts_s = float(row[0]) / 1000.0
                if before_ts is not None and ts_s >= before_ts:
                    continue
                bars.append(
                    {
                        "open": float(row[1]),
                        "high": float(row[2]),
                        "low": float(row[3]),
                        "close": float(row[4]),
                        "volume": float(row[5]),
                        "ts": ts_s,
                    }
                )
            if bars and before_ts is None:
                with self._lock:
                    self._bar_cache[(sym, tf)] = (time.monotonic(), bars)
                    q = self._quotes.get(sym)
                    if q is not None:
                        q.price = bars[-1]["close"]
                        q.change = q.price - q.prev_close
                        q.change_pct = (q.change / q.prev_close) * 100.0 if q.prev_close else 0.0
                        q.updated_at = utc_now_iso()
                if self.warehouse is not None:
                    self.warehouse.write_bars(sym, tf, bars)
            return bars
        except Exception:
            return []

    def _fetch_yahoo_bars(
        self, sym: str, count: int, *, timeframe: str = "H1", before_ts: float | None = None
    ) -> list[dict[str, float]]:
        y_sym = _YAHOO_SYMBOL_MAP.get(sym)
        if not y_sym:
            return []
        tf = timeframe.upper().strip()
        y_params = {
            "M1": ("5d", "1m", 60),
            "M5": ("1mo", "5m", 300),
            "M15": ("1mo", "15m", 900),
            "M30": ("1mo", "30m", 1800),
            "H1": ("3mo", "1h", 3600),
            "H4": ("6mo", "1h", 14400),
            "D1": ("2y", "1d", 86400),
            "W1": ("10y", "1wk", 604800),
        }.get(tf, ("1mo", "1h", 3600))
        req_params: dict[str, Any] = {"interval": y_params[1]}
        if before_ts is not None and before_ts > 0:
            p2 = int(before_ts) - 1
            lookback_sec = max(int(count) * y_params[2] * 2, 86400 * 7)
            p1 = max(946684800, p2 - lookback_sec)
            req_params["period1"] = p1
            req_params["period2"] = p2
        else:
            req_params["range"] = y_params[0]
        try:
            resp = self._http.get(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{y_sym}",
                params=req_params,
                timeout=3.5,
            )
            if resp.status_code != 200:
                return []
            data = resp.json()
            result = (data.get("chart", {}).get("result") or [None])[0]
            if not result:
                return []
            timestamps = result.get("timestamp") or []
            quote_obj = (result.get("indicators", {}).get("quote") or [{}])[0]
            opens = quote_obj.get("open") or []
            highs = quote_obj.get("high") or []
            lows = quote_obj.get("low") or []
            closes = quote_obj.get("close") or []
            vols = quote_obj.get("volume") or []
            bars: list[dict[str, float]] = []
            for i in range(min(len(timestamps), len(closes))):
                c = closes[i]
                if c is None or float(c) <= 0:
                    continue
                ts_v = float(timestamps[i])
                if before_ts is not None and ts_v >= before_ts:
                    continue
                o = float(opens[i]) if i < len(opens) and opens[i] is not None else float(c)
                h = float(highs[i]) if i < len(highs) and highs[i] is not None else max(o, float(c))
                lo = float(lows[i]) if i < len(lows) and lows[i] is not None else min(o, float(c))
                v = float(vols[i]) if i < len(vols) and vols[i] is not None else 0.0
                bars.append(
                    {
                        "open": o,
                        "high": h,
                        "low": lo,
                        "close": float(c),
                        "volume": v,
                        "ts": ts_v,
                    }
                )
            if bars and tf == "H4":
                # Aggregate H1 bars into clean 4H candles
                agg: list[dict[str, float]] = []
                for idx in range(0, len(bars), 4):
                    chunk = bars[idx : idx + 4]
                    if chunk:
                        agg.append(
                            {
                                "open": chunk[0]["open"],
                                "high": max(x["high"] for x in chunk),
                                "low": min(x["low"] for x in chunk),
                                "close": chunk[-1]["close"],
                                "volume": sum(x["volume"] for x in chunk),
                                "ts": chunk[0]["ts"],
                            }
                        )
                bars = agg
            if bars:
                bars = bars[-max(20, count) :]
                if before_ts is None:
                    meta = result.get("meta") or {}
                    with self._lock:
                        self._bar_cache[(sym, tf)] = (time.monotonic(), bars)
                        q = self._quotes.get(sym)
                        if q is not None:
                            prev_raw = meta.get("regularMarketPreviousClose") or meta.get("previousClose")
                            if prev_raw and float(prev_raw) > 0:
                                prev = float(prev_raw)
                            elif len(bars) >= 2:
                                back_idx = -2 if tf in ("D1", "W1") else max(-len(bars), -min(len(bars), 8))
                                prev = float(bars[back_idx]["close"])
                            else:
                                prev = q.prev_close
                            if q.source.startswith("venue:"):
                                if prev > 0 and q.price > 0:
                                    q.prev_close = prev
                                    q.change = q.price - q.prev_close
                                    q.change_pct = (q.change / q.prev_close) * 100.0 if q.prev_close else 0.0
                            else:
                                px = float(meta.get("regularMarketPrice") or bars[-1]["close"])
                                if px > 0:
                                    q.price = px
                                    if prev > 0:
                                        q.prev_close = prev
                                    q.change = q.price - q.prev_close
                                    q.change_pct = (q.change / q.prev_close) * 100.0 if q.prev_close else 0.0
                                    q.high_24h = max(b["high"] for b in bars[-24:])
                                    q.low_24h = min(b["low"] for b in bars[-24:])
                                    q.source = "yahoo_chart"
                                q.updated_at = utc_now_iso()
                    if self.warehouse is not None:
                        self.warehouse.write_bars(sym, tf, bars)
            return bars
        except Exception:
            return []

    def update_quote_override(
        self,
        symbol: str,
        *,
        price: float,
        volume: float | None = None,
        source: str = "manual_feed",
    ) -> MarketQuote:
        """Allow live feed push (e.g. NSE Kenya feed webhook or manual quote update)."""
        sym = symbol.upper().strip()
        with self._lock:
            if sym not in self._quotes:
                raise KeyError(f"Unknown terminal symbol '{sym}'")
            q = self._quotes[sym]
            q.price = price
            q.change = price - q.prev_close
            q.change_pct = (q.change / q.prev_close) * 100.0 if q.prev_close else 0.0
            q.high_24h = max(q.high_24h, price)
            q.low_24h = min(q.low_24h, price)
            if volume is not None:
                q.volume = volume
            q.source = source
            q.updated_at = utc_now_iso()
            if sym == "USDKES":
                self._cbk_macro["usdkes_indicative"] = round(price, 2)
            return q

    def register_nse_quote(
        self,
        *,
        symbol: str,
        name: str,
        price: float,
        sector: str = "New NSE Listing (IPO)",
        prev_close: float | None = None,
        volume: float = 0.0,
        source: str = "nse_ipo_auto",
    ) -> MarketQuote:
        """Register or update a newly discovered NSE equity / IPO quote in MarketDataHub."""
        sym = symbol.upper().strip()
        px = max(0.05, float(price))
        prev = float(prev_close) if prev_close and prev_close > 0 else round(px * 0.996, 2)
        chg = round(px - prev, 2)
        chg_pct = round((chg / prev) * 100.0, 2) if prev > 0 else 0.0
        now_iso = utc_now_iso()
        with self._lock:
            if sym in self._quotes:
                q = self._quotes[sym]
                q.price = px
                q.prev_close = prev
                q.change = chg
                q.change_pct = chg_pct
                q.high_24h = max(q.high_24h, px)
                q.low_24h = min(q.low_24h, px) if q.low_24h > 0 else px
                if volume > 0:
                    q.volume = volume
                if sector:
                    q.sector = sector
                q.source = source
                q.updated_at = now_iso
                return q
            q = MarketQuote(
                symbol=sym,
                name=name or sym,
                market=MarketSegment.NSE_KENYA,
                price=px,
                prev_close=prev,
                change=chg,
                change_pct=chg_pct,
                high_24h=round(px * 1.015, 2),
                low_24h=round(px * 0.985, 2),
                volume=volume,
                currency="KES",
                sector=sector or "New NSE Listing (IPO)",
                digits=2,
                source=source,
                updated_at=now_iso,
            )
            self._quotes[sym] = q
            return q

    def get_quote(self, symbol: str) -> MarketQuote | None:
        self.sync_from_primary_venue()
        with self._lock:
            return self._quotes.get(symbol.upper().strip())

    def usdkes_rate(self) -> float:
        q = self.get_quote("USDKES")
        return q.price if q is not None and q.price > 0 else 130.12

    def list_quotes(self, *, market: MarketSegment | None = None) -> list[MarketQuote]:
        self.sync_from_primary_venue()
        with self._lock:
            items = list(self._quotes.values())
            if market is not None:
                items = [q for q in items if q.market is market]
            return items

    def get_historical_bars(
        self,
        symbol: str,
        *,
        count: int = 60,
        timeframe: str = "H1",
        before_ts: float | None = None,
    ) -> list[dict[str, float]]:
        """Return multi-TF OHLCV bars (M1..W1) with infinite before_ts pagination across MT5, Binance, Yahoo & Parquet."""
        sym = symbol.upper().strip()
        tf = timeframe.upper().strip() or "H1"
        if tf not in ("M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"):
            tf = "H1"

        now_mono = time.monotonic()
        if before_ts is None:
            with self._lock:
                cached = self._bar_cache.get((sym, tf))
                cache_ttl = 4.0 if tf in ("M1", "M5") else (10.0 if tf in ("M15", "M30") else 18.0)
                if cached is not None and (now_mono - cached[0]) < cache_ttl and len(cached[1]) >= count:
                    return cached[1][-count:]

        if self.primary_venue is not None:
            venue_bars = self.primary_venue.get_ohlcv_bars(
                sym,
                timeframe=tf,
                count=max(count, 120),
                before_ts=before_ts,
                include_forming=True,
            )
            if venue_bars:
                if before_ts is None:
                    with self._lock:
                        self._bar_cache[(sym, tf)] = (now_mono, venue_bars)
                    if self.warehouse is not None:
                        self.warehouse.write_bars(sym, tf, venue_bars)
                return venue_bars[-count:]

        q = self.get_quote(sym)
        if q is None:
            return []

        if self.allow_network:
            if q.market is MarketSegment.CRYPTO:
                live_bars = self._fetch_binance_bars(sym, count=count, timeframe=tf, before_ts=before_ts)
                if live_bars:
                    return live_bars[-count:]
            elif sym in _YAHOO_SYMBOL_MAP:
                live_bars = self._fetch_yahoo_bars(sym, count=count, timeframe=tf, before_ts=before_ts)
                if live_bars:
                    return live_bars[-count:]

        # Try local Parquet warehouse before deterministic fallback (reject stale scale drift > 12% vs live quote)
        if self.warehouse is not None:
            stored = self.warehouse.read_bars(sym, tf, limit=max(count * 3, 400))
            if before_ts is not None:
                stored = [b for b in stored if float(b.get("ts", 0.0)) < before_ts]
            if len(stored) >= min(count, 20):
                last_c = float(stored[-1].get("close", 0.0))
                if before_ts is not None or (last_c > 0 and abs(last_c - q.price) / max(q.price, 1e-6) <= 0.12):
                    return stored[-count:]

        tf_scale = {"M1": 0.16, "M5": 0.34, "M15": 0.55, "M30": 0.75, "H1": 1.0, "H4": 1.85, "D1": 3.2, "W1": 6.5}.get(tf, 1.0)
        tf_sec = {"M1": 60.0, "M5": 300.0, "M15": 900.0, "M30": 1800.0, "H1": 3600.0, "H4": 14400.0, "D1": 86400.0, "W1": 604800.0}.get(tf, 3600.0)
        anchor_ts = float(before_ts - tf_sec) if (before_ts is not None and before_ts > 0) else datetime.now(UTC).timestamp()
        seed_bucket = int(anchor_ts // max(tf_sec * max(20, count), 3600.0))
        rng = random.Random(hash((sym, tf, max(60, count), seed_bucket)) & 0xFFFFFFFF)
        vol_frac = (
            0.022
            if q.market is MarketSegment.CRYPTO
            else (0.011 if q.market is MarketSegment.NSE_KENYA else 0.0045)
        ) * tf_scale
        n_bars = max(15, count)
        closes: list[float] = [q.price]
        for _ in range(n_bars - 1):
            prev = closes[-1]
            ret = rng.gauss(0.0, vol_frac)
            closes.append(max(0.01, prev * math.exp(-ret)))
        closes.reverse()
        bars: list[dict[str, float]] = []
        prev_c = closes[0]
        for idx, c in enumerate(closes):
            wick = abs(rng.gauss(0.3, 0.2)) * vol_frac * c
            bar_ts = anchor_ts - (n_bars - 1 - idx) * tf_sec
            bars.append(
                {
                    "open": round(prev_c, q.digits),
                    "high": round(max(prev_c, c) + wick, q.digits),
                    "low": round(max(0.0001, min(prev_c, c) - wick), q.digits),
                    "close": round(c, q.digits),
                    "volume": round(max(100.0, (q.volume / 24.0) * (0.6 + rng.random() * 0.8)), 1),
                    "ts": round(bar_ts, 1),
                }
            )
            prev_c = c
        if before_ts is None and self.warehouse is not None:
            self.warehouse.write_bars(sym, tf, bars)
        return bars

    def build_imap_heatgrid(self) -> dict[str, Any]:
        """Build Intraday Market Map (IMAP <GO>) heat-grid tiles across all asset classes."""
        self.sync_from_primary_venue()
        groups: list[dict[str, Any]] = []
        group_specs = (
            ("FOREX", "G10 & East Africa FX", MarketSegment.FOREX),
            ("INDICES", "Global Equity Indices", MarketSegment.INDICES),
            ("COMMODITIES", "Metals & Energy", MarketSegment.COMMODITIES),
            ("CRYPTO", "Digital Assets (24/7)", MarketSegment.CRYPTO),
            ("US_EQUITIES", "NASDAQ-100 & US Mega-Cap Equities", MarketSegment.INDICES),
            ("NSE_KENYA", "NSE Kenya Blue Chips", MarketSegment.NSE_KENYA),
            ("RATES", "Sovereign Yields (US / Canada GoC / CBK)", MarketSegment.RATES),
        )
        all_tiles: list[dict[str, Any]] = []
        for gid, label, seg in group_specs:
            qs = self.list_quotes(market=seg)
            if seg is MarketSegment.NSE_KENYA:
                qs = [q for q in qs if q.sector != "Index"][:16]
            elif gid == "US_EQUITIES":
                qs = [q for q in qs if q.symbol in _US_SINGLE_STOCKS]
            elif seg is MarketSegment.INDICES:
                qs = [q for q in qs if q.symbol not in _US_SINGLE_STOCKS]
            tiles = [
                {
                    "symbol": q.symbol,
                    "name": q.name,
                    "market": q.market.value,
                    "price": round(q.price, q.digits),
                    "change_pct": round(q.change_pct, 2),
                    "currency": q.currency,
                    "sector": q.sector,
                }
                for q in sorted(qs, key=lambda x: x.change_pct, reverse=True)
            ]
            all_tiles.extend(tiles)
            avg_chg = (sum(float(t["change_pct"]) for t in tiles) / len(tiles)) if tiles else 0.0
            groups.append(
                {
                    "id": gid,
                    "label": label,
                    "avg_change_pct": round(avg_chg, 2),
                    "tiles": tiles,
                }
            )
        ranked = sorted(all_tiles, key=lambda t: float(t["change_pct"]), reverse=True)
        return {
            "clocks": world_market_clocks(),
            "groups": groups,
            "top_gainers": ranked[:5],
            "top_losers": ranked[-5:][::-1],
            "updated_at": utc_now_iso(),
        }

    def build_fxc_matrix(self) -> dict[str, Any]:
        """Build 8x8 Bloomberg FXC Cross-Rate Matrix (USD, EUR, GBP, JPY, CAD, AUD, CHF, KES)."""
        self.sync_from_primary_venue()
        ccys = ["USD", "EUR", "GBP", "JPY", "CAD", "AUD", "CHF", "KES"]
        # USD value of 1 unit of currency
        with self._lock:
            usd_per: dict[str, float] = {
                "USD": 1.0,
                "EUR": self._quotes["EURUSD"].price,
                "GBP": self._quotes["GBPUSD"].price,
                "AUD": self._quotes["AUDUSD"].price,
                "JPY": 1.0 / max(self._quotes["USDJPY"].price, 1e-6),
                "CAD": 1.0 / max(self._quotes["USDCAD"].price, 1e-6),
                "CHF": 1.0 / max(self._quotes["USDCHF"].price, 1e-6),
                "KES": 1.0 / max(self._quotes["USDKES"].price, 1e-6),
            }
        matrix: dict[str, dict[str, float]] = {}
        for base in ccys:
            matrix[base] = {}
            for quote in ccys:
                rate = 1.0 if base == quote else usd_per[base] / max(usd_per[quote], 1e-9)
                digs = 2 if quote in ("JPY", "KES") else 4
                matrix[base][quote] = round(rate, digs)
        return {"currencies": ccys, "matrix": matrix, "updated_at": utc_now_iso()}

    def market_overview_snapshot(self) -> dict[str, Any]:
        """Compact Bloomberg Home Page (Observatory) summary across FX, Crypto, NSE Kenya & Macro."""
        self.sync_from_primary_venue()
        fx = self.list_quotes(market=MarketSegment.FOREX)
        crypto = self.list_quotes(market=MarketSegment.CRYPTO)
        nse_all = self.list_quotes(market=MarketSegment.NSE_KENYA)
        nse_indices = [q for q in nse_all if q.sector == "Index"]
        nse_stocks = [q for q in nse_all if q.sector != "Index"]
        indices = [
            q for q in self.list_quotes(market=MarketSegment.INDICES)
            if q.symbol not in _US_SINGLE_STOCKS
        ]
        us_equities = [
            q for q in self.list_quotes(market=MarketSegment.INDICES)
            if q.symbol in _US_SINGLE_STOCKS
        ]
        commodities = self.list_quotes(market=MarketSegment.COMMODITIES)
        rates = self.list_quotes(market=MarketSegment.RATES)

        def _top_movers(qs: list[MarketQuote], n: int = 5) -> dict[str, list[dict[str, Any]]]:
            ordered = sorted(qs, key=lambda x: x.change_pct, reverse=True)
            most_act = sorted(qs, key=lambda x: x.volume, reverse=True)
            return {
                "gainers": [x.to_dict() for x in ordered[:n]],
                "losers": [x.to_dict() for x in ordered[-n:][::-1]],
                "most_active": [x.to_dict() for x in most_act[:n]],
            }

        nse_adv = sum(1 for q in nse_stocks if q.change > 1e-6)
        nse_dec = sum(1 for q in nse_stocks if q.change < -1e-6)
        nse_unch = max(0, len(nse_stocks) - nse_adv - nse_dec)

        with self._lock:
            crypto_global = dict(self._crypto_global)
            cbk_macro = dict(self._cbk_macro)
            nse_meta = dict(self._nse_meta)
            canada_macro = dict(self._canada_macro)

        return {
            "forex": {
                "count": len(fx),
                "quotes": [q.to_dict() for q in fx],
                "movers": _top_movers(fx, 4),
                "fxc_matrix": self.build_fxc_matrix(),
            },
            "crypto": {
                "count": len(crypto),
                "global": crypto_global,
                "quotes": [q.to_dict() for q in crypto],
                "movers": _top_movers(crypto, 4),
            },
            "nse_kenya": {
                "session": kenya_nse_session_status(),
                "cbk_macro": cbk_macro,
                "nasi_ytd": nse_meta.get("nasi_ytd", ""),
                "total_mcap_kes": nse_meta.get("total_mcap_kes", ""),
                "source": nse_meta.get("source", "nse_baseline"),
                "breadth": {
                    "total": len(nse_stocks),
                    "advancers": nse_adv,
                    "decliners": nse_dec,
                    "unchanged": nse_unch,
                    "total_volume": round(sum(q.volume for q in nse_stocks), 0),
                },
                "corporate_actions": list(nse_meta.get("corporate_actions", [])),
                "indices": [q.to_dict() for q in nse_indices],
                "stocks_count": len(nse_stocks),
                "stocks": [q.to_dict() for q in sorted(nse_stocks, key=lambda x: x.volume, reverse=True)],
                "movers": _top_movers(nse_stocks, 6),
                "sectors": sorted({q.sector for q in nse_stocks if q.sector}),
            },
            "global_indices": [q.to_dict() for q in indices],
            "us_equities": [q.to_dict() for q in sorted(us_equities, key=lambda x: abs(x.change_pct), reverse=True)],
            "commodities": [q.to_dict() for q in commodities],
            "rates": [q.to_dict() for q in rates],
            "canada_macro": canada_macro,
            "usdkes": round(self.usdkes_rate(), 2),
            "updated_at": utc_now_iso(),
        }
