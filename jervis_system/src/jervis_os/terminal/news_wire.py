"""Bloomberg TOP / CN Equivalent — Multi-Source Keyless Financial News Wire.

Aggregates global macro, Forex, Crypto, and Kenyan Stock Market (NSE / CBK) headlines
via keyless RSS/Atom feeds with automatic asset tagging, sentiment classification,
deduplication, and zero-crash offline resilience.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from ..domain.models import utc_now_iso
from .kenya_nse_scraper import KenyaNSEScraper
from .models import NewsHeadline

_RSS_FEEDS: tuple[tuple[str, str, str], ...] = (
    # (source_name, category, url)
    ("Federal Reserve", "MACRO", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("ECB Press", "FOREX", "https://www.ecb.europa.eu/rss/press.html"),
    ("Bank of Canada", "MACRO", "https://www.bankofcanada.ca/content_type/press-releases/feed/"),
    ("Yahoo Finance", "MACRO", "https://finance.yahoo.com/news/rssindex"),
    ("CNBC Markets", "MACRO", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664"),
    ("CNBC World", "MACRO", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362"),
    ("MarketWatch", "MACRO", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("CoinDesk", "CRYPTO", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("CoinTelegraph", "CRYPTO", "https://cointelegraph.com/rss"),
)

_BULLISH_WORDS = frozenset(
    {
        "surge",
        "rally",
        "beats",
        "growth",
        "gain",
        "record",
        "upgrade",
        "dividend",
        "profit",
        "expansion",
        "oversubscribed",
        "rebound",
        "bullish",
        "strong",
    }
)
_BEARISH_WORDS = frozenset(
    {
        "drop",
        "fall",
        "plunge",
        "slump",
        "cut",
        "loss",
        "risk",
        "inflation",
        "default",
        "downgrade",
        "selloff",
        "crash",
        "recession",
        "bearish",
        "warning",
    }
)
_KNOWN_TICKERS: tuple[str, ...] = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "USDCAD",
    "XAUUSD",
    "NAS100",
    "SPX500",
    "WTI",
    "BRENT",
    "NVDA",
    "AAPL",
    "MSFT",
    "AMZN",
    "META",
    "GOOGL",
    "TSLA",
    "AMD",
    "AVGO",
    "CA10Y",
    "US10Y",
    "USDKES",
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "SCOM",
    "EQTY",
    "KCB",
    "EABL",
    "COOP",
    "ABSA",
    "SCBK",
    "NCBA",
    "BAT",
    "KEGN",
    "NASI",
    "NSE20",
    "CBK",
    "FED",
    "ECB",
)
_KEYWORD_TO_TICKER: dict[str, str] = {
    "SAFARICOM": "SCOM",
    "EQUITY GROUP": "EQTY",
    "EQUITY BANK": "EQTY",
    "KCB": "KCB",
    "EABL": "EABL",
    "CO-OP": "COOP",
    "ABSA": "ABSA",
    "KENGEN": "KEGN",
    "SHILLING": "USDKES",
    "KENYA": "NASI",
    "CBK": "KE_CBR",
    "T-BILL": "KE_TB91",
    "BITCOIN": "BTCUSDT",
    "ETHEREUM": "ETHUSDT",
    "SOLANA": "SOLUSDT",
    "GOLD": "XAUUSD",
    "NASDAQ": "NAS100",
    "NVIDIA": "NVDA",
    "APPLE": "AAPL",
    "MICROSOFT": "MSFT",
    "TESLA": "TSLA",
    "AMAZON": "AMZN",
    "OIL": "WTI",
    "CRUDE": "BRENT",
    "OPEC": "BRENT",
    "TANKER": "BRENT",
    "HORMUZ": "BRENT",
    "SUEZ": "BRENT",
    "RED SEA": "BRENT",
    "BANK OF CANADA": "CA10Y",
    "CANADA": "CA10Y",
    "LOONIE": "USDCAD",
    "TREASURY": "US10Y",
    "EURO": "EURUSD",
    "POUND": "GBPUSD",
    "YEN": "USDJPY",
}


def _classify_headline(title: str, default_category: str) -> tuple[str, list[str], str, str]:
    up = title.upper()
    words = {w.strip(".,:;!?()[]'\"") for w in title.lower().split()}
    bull = len(words & _BULLISH_WORDS)
    bear = len(words & _BEARISH_WORDS)
    sentiment = "BULLISH" if bull > bear else ("BEARISH" if bear > bull else "NEUTRAL")

    def _has_word(tok: str) -> bool:
        return bool(re.search(rf"\b{re.escape(tok)}\b", up))

    tickers: list[str] = []
    for tk in _KNOWN_TICKERS:
        if _has_word(tk) and tk not in tickers:
            tickers.append(tk)
    for kw, tk in _KEYWORD_TO_TICKER.items():
        if _has_word(kw) and tk not in tickers:
            tickers.append(tk)

    cat = default_category
    if any(_has_word(k) for k in ("NSE", "NAIROBI", "CBK", "SHILLING", "SAFARICOM", "KENYA")):
        cat = "NSE_KENYA"
    elif any(_has_word(k) for k in ("BITCOIN", "CRYPTO", "ETHEREUM", "SOLANA", "BINANCE")):
        cat = "CRYPTO"
    elif any(_has_word(k) for k in ("EUR", "GBP", "JPY", "FOREX", "DOLLAR", "ECB")):
        cat = "FOREX"

    high_kw = ("RATE", "CPI", "NFP", "FOMC", "MPC", "CBR", "EARNINGS", "DIVIDEND", "SURGE", "CRASH")
    impact = "HIGH" if any(k in up for k in high_kw) else "MEDIUM"
    return cat, tickers, sentiment, impact


def _baseline_headlines() -> list[NewsHeadline]:
    now = utc_now_iso()
    raw = [
        (
            "CBK Holds Central Bank Rate at 8.75% as 91-Day T-Bill Auctions Draw Strong Demand",
            "CBK / Kenyan Wall Street",
            "NSE_KENYA",
            "Kenya Treasury bill auctions remain oversubscribed near 8.75% while USD/KES holds steady around 130.12.",
        ),
        (
            "Safaricom (SCOM) and Kenyan Tier-1 Banks Lead NASI & NSE 20 Turnover in Nairobi",
            "NSE Market Wire",
            "NSE_KENYA",
            "SCOM, EQTY, KCB, and SCBK anchor foreign & local institutional flows on strong dividend yields.",
        ),
        (
            "Bitcoin Holds Above $94,000 as Institutional ETF Inflows Lift Crypto Market Cap",
            "CoinDesk Wire",
            "CRYPTO",
            "BTC dominance holds near 58.6% with ETH and SOL tracking higher across 24/7 perpetual desks.",
        ),
        (
            "EUR/USD & Gold Track US Treasury Yields Ahead of Upcoming Macro Data Prints",
            "Global FX Desk",
            "FOREX",
            "G10 volatility remains disciplined ahead of central bank communications and US inflation releases.",
        ),
        (
            "NASDAQ-100 Momentum Broadens as Tech Leaders Hold Above Institutional Weekly Anchor",
            "Global Equities Wire",
            "MACRO",
            "Post-Initial-Balance breakout breadth stays constructive while cross-asset DI stays in-distribution.",
        ),
    ]
    out: list[NewsHeadline] = []
    for title, src, cat, summ in raw:
        c, tks, sent, imp = _classify_headline(title, cat)
        hid = f"nw_{hashlib.sha256(title.encode('utf-8')).hexdigest()[:10]}"
        out.append(
            NewsHeadline(
                headline_id=hid,
                title=title,
                source=src,
                url="",
                published_at=now,
                category=c,
                tickers=tks,
                sentiment=sent,
                impact=imp,
                summary=summ,
            )
        )
    return out


class TerminalNewsWire:
    """Multi-source keyless financial news aggregator feeding TOP / CN & ALRT keyword rules."""

    def __init__(self, *, allow_network: bool = False, cache_ttl_seconds: float = 60.0) -> None:
        self.allow_network = allow_network
        self.cache_ttl_seconds = cache_ttl_seconds
        self._lock = threading.RLock()
        self._headlines: list[NewsHeadline] = _baseline_headlines()
        self._has_live_headlines: bool = False
        self._last_fetch_mono: float = 0.0
        self.kenya_scraper = KenyaNSEScraper(allow_network=allow_network)

    def refresh(self, *, force: bool = False) -> dict[str, Any]:
        if not self.allow_network and not force:
            return {"status": "cached", "count": len(self._headlines)}
        now_mono = time.monotonic()
        if not force and (now_mono - self._last_fetch_mono) < self.cache_ttl_seconds:
            return {"status": "cached", "count": len(self._headlines)}

        fetched: list[NewsHeadline] = []
        sources_ok: list[str] = []

        def _pull_feed(spec: tuple[str, str, str]) -> tuple[str | None, list[NewsHeadline]]:
            src_name, default_cat, url = spec
            out_items: list[NewsHeadline] = []
            try:
                resp = httpx.get(url, timeout=3.5, follow_redirects=True)
                if resp.status_code != 200:
                    return None, out_items
                root = ET.fromstring(resp.text)
                items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
                for item in items[:7]:
                    title_el = item.find("title")
                    if title_el is None:
                        title_el = item.find("{http://www.w3.org/2005/Atom}title")
                    title = (title_el.text or "").strip() if title_el is not None else ""
                    if not title:
                        continue
                    link_el = item.find("link")
                    if link_el is None:
                        link_el = item.find("{http://www.w3.org/2005/Atom}link")
                    link = (link_el.text or link_el.attrib.get("href", "")).strip() if link_el is not None else ""
                    pub_el = item.find("pubDate")
                    if pub_el is None:
                        pub_el = item.find("{http://www.w3.org/2005/Atom}updated")
                    pub = (pub_el.text or utc_now_iso()).strip() if pub_el is not None else utc_now_iso()
                    cat, tks, sent, imp = _classify_headline(title, default_cat)
                    hid = f"nw_{hashlib.sha256(f'{src_name}:{title}'.encode()).hexdigest()[:10]}"
                    out_items.append(
                        NewsHeadline(
                            headline_id=hid,
                            title=title,
                            source=src_name,
                            url=link,
                            published_at=pub,
                            category=cat,
                            tickers=tks,
                            sentiment=sent,
                            impact=imp,
                        )
                    )
                return src_name, out_items
            except Exception:
                return None, out_items

        def _pull_kenya() -> tuple[list[str], list[NewsHeadline]]:
            ke_rows = self.kenya_scraper.scrape_kenya_news(force=force)
            ke_heads: list[NewsHeadline] = []
            ke_srcs: list[str] = []
            for row in ke_rows:
                src = str(row.get("source", "Kenya Markets"))
                if src not in ke_srcs:
                    ke_srcs.append(src)
                tags = row.get("tags") or []
                summ = str(row.get("summary", ""))
                if tags and not summ:
                    summ = " · ".join(str(t) for t in tags)
                ke_heads.append(
                    NewsHeadline(
                        headline_id=str(row["headline_id"]),
                        title=str(row["title"]),
                        source=src,
                        url=str(row.get("url", "")),
                        published_at=str(row.get("published_at", utc_now_iso())),
                        category="NSE_KENYA",
                        tickers=list(row.get("tickers", ["NASI"])),
                        sentiment=str(row.get("sentiment", "NEUTRAL")),
                        impact=str(row.get("impact", "MEDIUM")),
                        summary=summ,
                    )
                )
            return ke_srcs, ke_heads

        # Parallel fetch of Kenya NSE news + global macro/FX/crypto/rates RSS feeds
        with ThreadPoolExecutor(max_workers=10) as pool:
            ke_fut = pool.submit(_pull_kenya)
            rss_futs = [pool.submit(_pull_feed, s) for s in _RSS_FEEDS]
            ke_srcs, ke_items = ke_fut.result()
            fetched.extend(ke_items)
            sources_ok.extend(ke_srcs)
            for fut in rss_futs:
                ok_src, items = fut.result()
                if ok_src:
                    sources_ok.append(ok_src)
                    fetched.extend(items)

        with self._lock:
            self._last_fetch_mono = now_mono
            if fetched:
                # Once real live headlines arrive, drop static offline placeholders completely
                prior_live = self._headlines if self._has_live_headlines else []
                self._has_live_headlines = True
                seen: set[str] = set()
                merged: list[NewsHeadline] = []
                for h in fetched + prior_live:
                    if h.headline_id not in seen:
                        seen.add(h.headline_id)
                        merged.append(h)
                self._headlines = merged[:140]
        return {
            "status": "live" if sources_ok else "fallback",
            "sources_ok": sources_ok,
            "count": len(self._headlines),
        }

    def add_headline(self, headline: NewsHeadline) -> NewsHeadline:
        with self._lock:
            self._headlines.insert(0, headline)
            self._headlines = self._headlines[:100]
            return headline

    def query(
        self,
        *,
        category: str | None = None,
        ticker: str | None = None,
        search: str | None = None,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        cat_f = (category or "").strip().upper()
        tk_f = (ticker or "").strip().upper()
        q_f = (search or "").strip().lower()
        with self._lock:
            out: list[dict[str, Any]] = []
            for h in self._headlines:
                if cat_f and cat_f != "ALL" and h.category.upper() != cat_f:
                    continue
                if tk_f and tk_f not in h.tickers and tk_f not in h.title.upper():
                    continue
                if q_f and q_f not in h.title.lower() and q_f not in h.summary.lower():
                    continue
                out.append(h.to_dict())
                if len(out) >= limit:
                    break
            return out

    def trending_analytics(self) -> dict[str, Any]:
        """Compute News Trends (TREN <GO>) attention volume and numeric NLP sentiment [-1, +1]."""
        with self._lock:
            items = list(self._headlines)
        ticker_stats: dict[str, dict[str, Any]] = {}
        cat_stats: dict[str, dict[str, Any]] = {}
        for h in items:
            pol = 1.0 if h.sentiment == "BULLISH" else (-1.0 if h.sentiment == "BEARISH" else 0.0)
            c = h.category.upper()
            cs = cat_stats.setdefault(c, {"category": c, "mentions": 0, "sum_pol": 0.0, "high_impact": 0})
            cs["mentions"] += 1
            cs["sum_pol"] += pol
            if h.impact == "HIGH":
                cs["high_impact"] += 1
            for tk in h.tickers:
                ts = ticker_stats.setdefault(tk, {"ticker": tk, "mentions": 0, "sum_pol": 0.0, "high_impact": 0})
                ts["mentions"] += 1
                ts["sum_pol"] += pol
                if h.impact == "HIGH":
                    ts["high_impact"] += 1

        trending_tickers = sorted(
            [
                {
                    "ticker": v["ticker"],
                    "mentions": v["mentions"],
                    "high_impact": v["high_impact"],
                    "sentiment_score": round(v["sum_pol"] / max(1, v["mentions"]), 2),
                    "bias": (
                        "BULLISH"
                        if v["sum_pol"] > 0.1
                        else ("BEARISH" if v["sum_pol"] < -0.1 else "NEUTRAL")
                    ),
                }
                for v in ticker_stats.values()
            ],
            key=lambda x: (int(x["mentions"]), abs(float(x["sentiment_score"]))),
            reverse=True,
        )[:12]
        trending_categories = [
            {
                "category": v["category"],
                "mentions": v["mentions"],
                "high_impact": v["high_impact"],
                "sentiment_score": round(v["sum_pol"] / max(1, v["mentions"]), 2),
            }
            for v in sorted(cat_stats.values(), key=lambda x: int(x["mentions"]), reverse=True)
        ]
        return {
            "total_headlines": len(items),
            "trending_tickers": trending_tickers,
            "trending_categories": trending_categories,
            "updated_at": utc_now_iso(),
        }
