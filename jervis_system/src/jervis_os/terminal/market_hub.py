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

import random
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from ..domain.models import utc_now_iso
from ..venues.base import VenueAdapter
from .models import MarketQuote, MarketSegment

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
    "USDKES": "KES=X",
    "NAS100": "^NDX",
    "SPX500": "^GSPC",
    "US30": "^DJI",
    "UK100": "^FTSE",
    "DAX40": "^GDAXI",
    "DXY": "DX-Y.NYB",
    "XAUUSD": "GC=F",
    "XAGUSD": "SI=F",
    "WTI": "CL=F",
    "BRENT": "BZ=F",
    "US10Y": "^TNX",
}

_HTTP_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

# Nairobi Securities Exchange (NSE Kenya) Blue-Chip Universe & Indices
# Baseline prices in KES; updated live via pluggable NSE feed or PUT /api/terminal/nse/quotes
_NSE_SEED: tuple[tuple[str, str, str, float, float, float, float, float, float], ...] = (
    # (symbol, name, sector, price_kes, prev_kes, vol_shares, mcap_musd, pe, div_yield_pct)
    ("NASI", "NSE All-Share Index", "Index", 118.45, 117.60, 0.0, 14_800.0, 0.0, 0.0),
    ("NSE20", "NSE 20-Share Index", "Index", 1912.30, 1898.50, 0.0, 11_200.0, 0.0, 0.0),
    ("NSE25", "NSE 25-Share Index", "Index", 3240.80, 3218.40, 0.0, 12_900.0, 0.0, 0.0),
    ("NSE10", "NSE 10-Share Index", "Index", 1245.60, 1236.10, 0.0, 10_400.0, 0.0, 0.0),
    ("SCOM", "Safaricom PLC", "Telecommunication", 17.85, 17.55, 14_250_000.0, 5_495.0, 11.4, 6.72),
    ("EQTY", "Equity Group Holdings PLC", "Banking", 47.25, 46.80, 3_420_000.0, 1_370.0, 4.1, 8.47),
    ("KCB", "KCB Group PLC", "Banking", 41.50, 40.90, 4_180_000.0, 1_025.0, 3.6, 7.23),
    ("EABL", "East African Breweries PLC", "Manufacturing & Allied", 184.00, 182.25, 412_000.0, 1_120.0, 13.2, 3.80),
    ("COOP", "Co-operative Bank of Kenya", "Banking", 15.65, 15.40, 2_890_000.0, 706.0, 3.9, 9.58),
    ("ABSA", "Absa Bank Kenya PLC", "Banking", 16.40, 16.25, 1_960_000.0, 685.0, 4.6, 9.45),
    ("SCBK", "Standard Chartered Bank Kenya", "Banking", 248.50, 246.00, 148_000.0, 722.0, 6.4, 11.67),
    ("NCBA", "NCBA Group PLC", "Banking", 46.80, 46.50, 680_000.0, 593.0, 3.7, 10.15),
    ("BAT", "British American Tobacco Kenya", "Manufacturing & Allied", 362.00, 365.00, 42_000.0, 278.0, 7.2, 13.81),
    ("SBIC", "Stanbic Holdings PLC", "Banking", 136.25, 135.00, 195_000.0, 414.0, 4.5, 11.27),
    ("KEGN", "KenGen PLC", "Energy & Petroleum", 3.92, 3.85, 5_140_000.0, 199.0, 4.9, 16.58),
    ("JUB", "Jubilee Holdings Ltd", "Insurance", 174.50, 173.00, 38_000.0, 97.0, 3.2, 8.20),
    ("BKG", "BK Group PLC", "Banking", 33.40, 33.10, 115_000.0, 230.0, 3.4, 9.10),
    ("KPLC", "Kenya Power & Lighting Co", "Energy & Petroleum", 5.80, 5.64, 6_820_000.0, 87.0, 2.8, 12.07),
    ("DTK", "Diamond Trust Bank Kenya", "Banking", 62.50, 61.75, 162_000.0, 134.0, 2.5, 9.60),
    ("IMH", "I&M Group PLC", "Banking", 31.20, 30.85, 840_000.0, 396.0, 3.8, 8.17),
    ("BAMB", "Bamburi Cement PLC", "Construction & Allied", 56.00, 56.50, 65_000.0, 156.0, 9.8, 9.77),
    ("CTUM", "Centum Investment Co PLC", "Investment", 10.45, 10.30, 530_000.0, 53.0, 4.2, 5.74),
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
    ("XAUUSD", "Spot Gold (oz)", MarketSegment.COMMODITIES, "Precious Metals", 2_645.50, 2_628.40, 2),
    ("XAGUSD", "Spot Silver (oz)", MarketSegment.COMMODITIES, "Precious Metals", 31.18, 30.82, 3),
    ("WTI", "WTI Crude Oil", MarketSegment.COMMODITIES, "Energy", 69.85, 70.40, 2),
    ("BRENT", "Brent Crude Oil", MarketSegment.COMMODITIES, "Energy", 73.42, 73.95, 2),
    ("US10Y", "US 10-Year Treasury Yield (%)", MarketSegment.RATES, "Sovereign Rates", 4.24, 4.28, 3),
    ("US2Y", "US 2-Year Treasury Yield (%)", MarketSegment.RATES, "Sovereign Rates", 4.18, 4.21, 3),
    ("KE_CBR", "CBK Central Bank Rate (%)", MarketSegment.RATES, "Kenya CBK", 8.75, 8.75, 2),
    ("KE_TB91", "Kenya 91-Day T-Bill Yield (%)", MarketSegment.RATES, "Kenya CBK", 8.75, 8.76, 3),
    ("KE_TB182", "Kenya 182-Day T-Bill Yield (%)", MarketSegment.RATES, "Kenya CBK", 9.18, 9.20, 3),
    ("KE_TB364", "Kenya 364-Day T-Bill Yield (%)", MarketSegment.RATES, "Kenya CBK", 9.85, 9.88, 3),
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


class MarketDataHub:
    """Unified Multi-Asset Market Data Provider Registry with TTL caching & offline resilience."""

    def __init__(
        self,
        *,
        primary_venue: VenueAdapter | None = None,
        allow_network: bool = False,
        cache_ttl_seconds: float = 45.0,
        seed: int = 2026,
    ) -> None:
        self.primary_venue = primary_venue
        self.allow_network = allow_network
        self.cache_ttl_seconds = cache_ttl_seconds
        self._lock = threading.RLock()
        self._rng = random.Random(seed)
        self._quotes: dict[str, MarketQuote] = {}
        self._bar_cache: dict[str, tuple[float, list[dict[str, float]]]] = {}
        self._last_refresh_mono: dict[str, float] = {}
        self._last_venue_sync_mono: float = 0.0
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
                currency="KES" if sym.startswith("KE_") else "USD",
                sector=sec,
                digits=digs,
                source="baseline",
            )

    def sync_from_primary_venue(self, *, force: bool = False) -> None:
        """Overlay live quotes from connected MT5 / Simulated venue (3s throttle to keep UI snappy)."""
        if self.primary_venue is None:
            return
        now_m = time.monotonic()
        if not force and (now_m - self._last_venue_sync_mono) < 3.0:
            return
        self._last_venue_sync_mono = now_m
        with self._lock:
            target_syms = [
                sym
                for sym, q in self._quotes.items()
                if q.market in (MarketSegment.FOREX, MarketSegment.COMMODITIES, MarketSegment.INDICES)
            ]
        updates: dict[str, float] = {}
        for sym in target_syms:
            bid, ask = self.primary_venue.get_quote(sym)
            if bid > 0 and ask > 0:
                updates[sym] = (bid + ask) * 0.5
        if not updates:
            return
        now_iso = utc_now_iso()
        with self._lock:
            for sym, mid in updates.items():
                q = self._quotes.get(sym)
                if q is not None:
                    q.price = mid
                    q.change = mid - q.prev_close
                    q.change_pct = (q.change / q.prev_close) * 100.0 if q.prev_close else 0.0
                    q.high_24h = max(q.high_24h, mid)
                    q.low_24h = min(q.low_24h, mid)
                    q.source = f"venue:{self.primary_venue.venue_id}"
                    q.updated_at = now_iso

    def refresh_live_feeds(self, *, force: bool = False) -> dict[str, Any]:
        """Fetch live public keyless feeds (Binance Crypto, open.er-api FX+KES) with safe fallback."""
        self.sync_from_primary_venue()
        status: dict[str, Any] = {"crypto": "cached", "forex_kes": "cached", "nse": "baseline"}
        if not self.allow_network and not force:
            return status

        now_mono = time.monotonic()
        # 1. Binance Public 24hr Ticker (Keyless)
        if force or (now_mono - self._last_refresh_mono.get("crypto", 0.0)) >= self.cache_ttl_seconds:
            try:
                crypto_syms = [
                    q.symbol for q in self._quotes.values() if q.market is MarketSegment.CRYPTO
                ]
                sym_param = "[" + ",".join(f'"{s}"' for s in crypto_syms) + "]"
                resp = httpx.get(
                    "https://api.binance.com/api/v3/ticker/24hr",
                    params={"symbols": sym_param},
                    timeout=4.0,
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
                    status["crypto"] = "live:binance_public"
            except Exception as exc:
                status["crypto"] = f"fallback:{type(exc).__name__}"

        # 2. CoinGecko Global Crypto Stats (MCap, BTC Dominance)
        if force or (now_mono - self._last_refresh_mono.get("crypto_global", 0.0)) >= max(
            180.0, self.cache_ttl_seconds
        ):
            try:
                cg_resp = httpx.get(
                    "https://api.coingecko.com/api/v3/global",
                    headers=_HTTP_HEADERS,
                    timeout=4.0,
                )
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
            except Exception:
                pass

        # 3. Keyless Global + KES FX Rates (open.er-api.com)
        if force or (now_mono - self._last_refresh_mono.get("forex_kes", 0.0)) >= max(
            180.0, self.cache_ttl_seconds
        ):
            try:
                resp = httpx.get("https://open.er-api.com/v6/latest/USD", timeout=4.0)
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
                        status["forex_kes"] = "open_er_api"
            except Exception as exc:
                status["forex_kes"] = f"fallback:{type(exc).__name__}"

        # 4. Live Nairobi Securities Exchange (NSE Kenya) Quotes
        if force or (now_mono - self._last_refresh_mono.get("nse", 0.0)) >= max(
            300.0, self.cache_ttl_seconds
        ):
            try:
                nse_resp = httpx.get(
                    "https://afx.kwayisi.org/nse/",
                    headers=_HTTP_HEADERS,
                    timeout=5.0,
                    follow_redirects=True,
                )
                if nse_resp.status_code == 200:
                    updated_nse = 0
                    with self._lock:
                        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", nse_resp.text, re.S):
                            cells = [
                                re.sub(r"<[^>]+>", "", c).strip()
                                for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
                            ]
                            if len(cells) >= 4:
                                tk = cells[0].upper().strip()
                                if tk in self._quotes and self._quotes[tk].market is MarketSegment.NSE_KENYA:
                                    try:
                                        px = float(cells[3].replace(",", ""))
                                        if px <= 0:
                                            continue
                                        vol = float(cells[2].replace(",", "")) if cells[2].replace(",", "").replace(".", "").isdigit() else self._quotes[tk].volume
                                        chg_raw = cells[4].replace(",", "").replace("+", "") if len(cells) > 4 else "0"
                                        chg = float(chg_raw) if re.match(r"^-?\d+(\.\d+)?$", chg_raw) else 0.0
                                        q = self._quotes[tk]
                                        q.price = px
                                        q.prev_close = max(0.01, px - chg)
                                        q.change = chg
                                        q.change_pct = (chg / q.prev_close) * 100.0 if q.prev_close else 0.0
                                        q.volume = vol
                                        q.source = "nse_feed"
                                        q.updated_at = utc_now_iso()
                                        updated_nse += 1
                                    except ValueError:
                                        continue
                        if updated_nse > 0:
                            self._last_refresh_mono["nse"] = now_mono
                            status["nse"] = f"nse_feed:{updated_nse}"
            except Exception as exc:
                status["nse"] = f"fallback:{type(exc).__name__}"

        # 5. Live Global Indices & Sovereign Benchmarks via Yahoo Chart API (parallel with tight timeout)
        if force or (now_mono - self._last_refresh_mono.get("yahoo_core", 0.0)) >= max(
            120.0, self.cache_ttl_seconds
        ):
            from concurrent.futures import ThreadPoolExecutor

            yahoo_targets = ("NAS100", "SPX500", "DXY", "XAUUSD", "WTI", "US10Y", "EURUSD", "GBPUSD", "USDJPY")
            with ThreadPoolExecutor(max_workers=6) as pool:
                results = list(pool.map(lambda s: self._fetch_yahoo_bars(s, 60), yahoo_targets))
            refreshed = sum(1 for r in results if r)
            if refreshed > 0:
                self._last_refresh_mono["yahoo_core"] = now_mono
                status["indices_fx"] = f"yahoo:{refreshed}"

        return status

    def _fetch_binance_bars(self, sym: str, count: int) -> list[dict[str, float]]:
        try:
            resp = httpx.get(
                "https://api.binance.com/api/v3/klines",
                params={"symbol": sym, "interval": "1h", "limit": max(20, min(count, 120))},
                timeout=4.0,
            )
            if resp.status_code != 200:
                return []
            raw = resp.json()
            bars: list[dict[str, float]] = []
            for row in raw:
                bars.append(
                    {
                        "open": float(row[1]),
                        "high": float(row[2]),
                        "low": float(row[3]),
                        "close": float(row[4]),
                        "volume": float(row[5]),
                        "ts": float(row[0]) / 1000.0,
                    }
                )
            if bars:
                with self._lock:
                    self._bar_cache[sym] = (time.monotonic(), bars)
                    q = self._quotes.get(sym)
                    if q is not None:
                        q.price = bars[-1]["close"]
                        q.updated_at = utc_now_iso()
            return bars
        except Exception:
            return []

    def _fetch_yahoo_bars(self, sym: str, count: int) -> list[dict[str, float]]:
        y_sym = _YAHOO_SYMBOL_MAP.get(sym)
        if not y_sym:
            return []
        try:
            resp = httpx.get(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{y_sym}",
                params={"range": "5d", "interval": "1h"},
                headers=_HTTP_HEADERS,
                timeout=4.0,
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
                        "ts": float(timestamps[i]),
                    }
                )
            if bars:
                bars = bars[-max(20, count) :]
                meta = result.get("meta") or {}
                with self._lock:
                    self._bar_cache[sym] = (time.monotonic(), bars)
                    q = self._quotes.get(sym)
                    if q is not None and not q.source.startswith("venue:"):
                        px = float(meta.get("regularMarketPrice") or bars[-1]["close"])
                        prev = float(meta.get("chartPreviousClose") or meta.get("previousClose") or q.prev_close)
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

    def get_historical_bars(self, symbol: str, *, count: int = 60) -> list[dict[str, float]]:
        """Return OHLCV bars from connected MT5, Binance klines, Yahoo Chart API, or coherent fallback."""
        sym = symbol.upper().strip()
        if self.primary_venue is not None:
            venue_bars = self.primary_venue.get_ohlcv_bars(sym, timeframe="H1", count=count)
            if venue_bars:
                return venue_bars

        now_mono = time.monotonic()
        with self._lock:
            cached = self._bar_cache.get(sym)
            if cached is not None and (now_mono - cached[0]) < 90.0 and len(cached[1]) >= 15:
                return cached[1][-count:]

        q = self.get_quote(sym)
        if q is None:
            return []

        if self.allow_network:
            if q.market is MarketSegment.CRYPTO:
                live_bars = self._fetch_binance_bars(sym, count=count)
                if live_bars:
                    return live_bars[-count:]
            elif sym in _YAHOO_SYMBOL_MAP:
                live_bars = self._fetch_yahoo_bars(sym, count=count)
                if live_bars:
                    return live_bars[-count:]
        rng = random.Random(hash((sym, count)) & 0xFFFFFFFF)
        vol_frac = (
            0.022
            if q.market is MarketSegment.CRYPTO
            else (0.011 if q.market is MarketSegment.NSE_KENYA else 0.0045)
        )
        closes: list[float] = [q.price]
        for _ in range(max(15, count) - 1):
            prev = closes[-1]
            ret = rng.gauss(0.0, vol_frac)
            closes.append(max(0.01, prev / (1.0 + ret)))
        closes.reverse()
        bars: list[dict[str, float]] = []
        prev_c = closes[0]
        for idx, c in enumerate(closes):
            wick = abs(rng.gauss(0.3, 0.2)) * vol_frac * c
            bars.append(
                {
                    "open": round(prev_c, q.digits),
                    "high": round(max(prev_c, c) + wick, q.digits),
                    "low": round(max(0.0001, min(prev_c, c) - wick), q.digits),
                    "close": round(c, q.digits),
                    "volume": round(max(100.0, (q.volume / 24.0) * (0.6 + rng.random() * 0.8)), 1),
                    "ts": float(idx),
                }
            )
            prev_c = c
        return bars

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
        indices = self.list_quotes(market=MarketSegment.INDICES)
        commodities = self.list_quotes(market=MarketSegment.COMMODITIES)
        rates = self.list_quotes(market=MarketSegment.RATES)

        def _top_movers(qs: list[MarketQuote], n: int = 3) -> dict[str, list[dict[str, Any]]]:
            ordered = sorted(qs, key=lambda x: x.change_pct, reverse=True)
            return {
                "gainers": [x.to_dict() for x in ordered[:n]],
                "losers": [x.to_dict() for x in ordered[-n:][::-1]],
            }

        return {
            "forex": {
                "count": len(fx),
                "quotes": [q.to_dict() for q in fx],
                "movers": _top_movers(fx, 3),
                "fxc_matrix": self.build_fxc_matrix(),
            },
            "crypto": {
                "count": len(crypto),
                "global": dict(self._crypto_global),
                "quotes": [q.to_dict() for q in crypto],
                "movers": _top_movers(crypto, 3),
            },
            "nse_kenya": {
                "session": kenya_nse_session_status(),
                "cbk_macro": dict(self._cbk_macro),
                "indices": [q.to_dict() for q in nse_indices],
                "stocks_count": len(nse_stocks),
                "stocks": [q.to_dict() for q in nse_stocks],
                "movers": _top_movers(nse_stocks, 3),
                "sectors": sorted({q.sector for q in nse_stocks if q.sector}),
            },
            "global_indices": [q.to_dict() for q in indices],
            "commodities": [q.to_dict() for q in commodities],
            "rates": [q.to_dict() for q in rates],
            "usdkes": round(self.usdkes_rate(), 2),
            "updated_at": utc_now_iso(),
        }
