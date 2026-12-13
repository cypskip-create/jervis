"""Live Prediction Markets Feed (Gloomberb POLY <GO> / Polymarket Gamma Public API).

Streams keyless, TTL-cached macro, central bank, crypto, and geopolitical prediction
markets with YES/NO implied probabilities, 24h volume, total volume, liquidity,
spread, and market rules. Falls back deterministically when offline or in tests.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..domain.models import utc_now_iso

_HEADERS = {"User-Agent": "JervisTerminal/2.0 (MacroResearch)"}

_FINANCE_KEYWORDS = (
    "fed",
    "rate",
    "fomc",
    "inflation",
    "cpi",
    "gdp",
    "recession",
    "bitcoin",
    "btc",
    "ethereum",
    "eth",
    "crypto",
    "gold",
    "oil",
    "tariff",
    "china",
    "ecb",
    "boe",
    "boj",
    "kenya",
    "africa",
    "dollar",
    "treasury",
    "s&p",
    "nasdaq",
    "stock",
    "trump",
    "election",
    "summit",
    "ai",
    "openai",
    "nvidia",
)

_NOISE_KEYWORDS = (
    "counter-strike",
    "dota",
    "valorant",
    "league of legends",
    "nba:",
    "nfl:",
    "nhl:",
    "mlb:",
    "ufc",
    "bo3",
    "bo5",
    "esports",
)


def _baseline_markets() -> list[dict[str, Any]]:
    return [
        {
            "id": "poly_fed_25bps",
            "question": "Fed interest rate decision (+25 bps) at upcoming FOMC meeting?",
            "category": "Macro & Rates",
            "yes_pct": 64.5,
            "no_pct": 35.5,
            "volume_24h_usd": 2_560_000.0,
            "total_volume_usd": 18_420_000.0,
            "liquidity_usd": 1_850_000.0,
            "spread_cents": 0.4,
            "end_date": "2026-12-18",
            "url": "https://polymarket.com",
            "description": "Resolves YES based on the official Federal Open Market Committee target range statement.",
            "source": "baseline",
        },
        {
            "id": "poly_btc_100k",
            "question": "Will Bitcoin close above $100,000 before quarter end?",
            "category": "Crypto",
            "yes_pct": 58.2,
            "no_pct": 41.8,
            "volume_24h_usd": 1_940_000.0,
            "total_volume_usd": 14_200_000.0,
            "liquidity_usd": 1_320_000.0,
            "spread_cents": 0.3,
            "end_date": "2026-12-31",
            "url": "https://polymarket.com",
            "description": "Resolves YES if Binance BTC/USDT daily close exceeds $100,000 before expiry.",
            "source": "baseline",
        },
        {
            "id": "poly_us_recession",
            "question": "US technical recession (2 consecutive negative GDP quarters) in 2027?",
            "category": "Macro & Rates",
            "yes_pct": 24.0,
            "no_pct": 76.0,
            "volume_24h_usd": 980_000.0,
            "total_volume_usd": 9_150_000.0,
            "liquidity_usd": 840_000.0,
            "spread_cents": 0.5,
            "end_date": "2027-06-30",
            "url": "https://polymarket.com",
            "description": "Resolves YES per BEA advance/final real GDP releases showing two negative quarters.",
            "source": "baseline",
        },
        {
            "id": "poly_gold_3000",
            "question": "Will Spot Gold (XAU/USD) trade above $3,000/oz this quarter?",
            "category": "Commodities",
            "yes_pct": 47.8,
            "no_pct": 52.2,
            "volume_24h_usd": 745_000.0,
            "total_volume_usd": 5_680_000.0,
            "liquidity_usd": 620_000.0,
            "spread_cents": 0.6,
            "end_date": "2026-12-31",
            "url": "https://polymarket.com",
            "description": "Resolves YES if LBMA / spot XAUUSD reaches $3,000.00 prior to settlement.",
            "source": "baseline",
        },
    ]


def _classify_category(question: str) -> str:
    low = question.lower()
    if any(k in low for k in ("fed", "fomc", "rate", "inflation", "cpi", "gdp", "recession", "ecb", "treasury")):
        return "Macro & Rates"
    if any(k in low for k in ("bitcoin", "btc", "ethereum", "eth", "solana", "crypto", "satoshi")):
        return "Crypto"
    if any(k in low for k in ("gold", "oil", "crude", "brent", "silver", "commodity")):
        return "Commodities"
    if any(k in low for k in ("nasdaq", "s&p", "stock", "nvidia", "ipo", "earnings")):
        return "Equities"
    return "Geopolitics"


def parse_polymarket_gamma_payload(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize Polymarket Gamma API response into compact macro/finance contracts."""
    macro_list: list[dict[str, Any]] = []
    other_list: list[dict[str, Any]] = []

    for m in raw_items:
        q = str(m.get("question") or "").strip()
        if not q:
            continue
        low = q.lower()
        if any(bad in low for bad in _NOISE_KEYWORDS):
            continue

        raw_prices = m.get("outcomePrices")
        yes_p = 0.5
        no_p = 0.5
        try:
            parsed_p = json.loads(raw_prices) if isinstance(raw_prices, str) else raw_prices
            if isinstance(parsed_p, list) and len(parsed_p) >= 2:
                yes_p = max(0.0, min(1.0, float(parsed_p[0])))
                no_p = max(0.0, min(1.0, float(parsed_p[1])))
        except Exception:
            pass

        vol_24 = float(m.get("volume24hr") or 0.0)
        vol_tot = float(m.get("volumeNum") or m.get("volume") or vol_24)
        liq = float(m.get("liquidityNum") or m.get("liquidity") or 0.0)
        spread = float(m.get("spread") or 0.005) * 100.0
        slug = str(m.get("slug") or "")
        url = f"https://polymarket.com/event/{slug}" if slug else "https://polymarket.com"
        desc = str(m.get("description") or "").strip()[:320]
        end_dt = str(m.get("endDate") or "")[:10]

        raw_tokens = m.get("clobTokenIds")
        clob_tokens: list[str] = []
        try:
            parsed_t = json.loads(raw_tokens) if isinstance(raw_tokens, str) else raw_tokens
            if isinstance(parsed_t, list):
                clob_tokens = [str(t) for t in parsed_t if str(t).strip()]
        except Exception:
            pass

        rec = {
            "id": str(m.get("id") or slug or q[:24]),
            "question": q,
            "category": _classify_category(q),
            "yes_pct": round(yes_p * 100.0, 1),
            "no_pct": round(no_p * 100.0, 1),
            "volume_24h_usd": round(vol_24, 0),
            "total_volume_usd": round(vol_tot, 0),
            "liquidity_usd": round(liq, 0),
            "spread_cents": round(max(0.1, spread), 2),
            "end_date": end_dt,
            "url": url,
            "description": desc,
            "clob_token_ids": clob_tokens,
            "source": "polymarket_live",
        }
        if any(k in low for k in _FINANCE_KEYWORDS):
            macro_list.append(rec)
        else:
            other_list.append(rec)

    combined = macro_list + other_list
    return combined[:12]


@dataclass(slots=True)
class PredictionMarketsFeed:
    """Thread-safe, TTL-cached Polymarket prediction markets provider."""

    allow_network: bool = True
    cache_ttl_seconds: float = 120.0
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _cache: tuple[float, list[dict[str, Any]]] | None = field(default=None, init=False, repr=False)

    def fetch_markets(self, *, force: bool = False) -> dict[str, Any]:
        now_m = time.monotonic()
        with self._lock:
            if not force and self._cache is not None and (now_m - self._cache[0]) < self.cache_ttl_seconds:
                items = list(self._cache[1])
                return {
                    "source": items[0].get("source", "baseline") if items else "baseline",
                    "count": len(items),
                    "markets": items,
                    "updated_at": utc_now_iso(),
                }

        if not self.allow_network:
            base = _baseline_markets()
            return {"source": "baseline", "count": len(base), "markets": base, "updated_at": utc_now_iso()}

        try:
            resp = httpx.get(
                "https://gamma-api.polymarket.com/markets",
                params={
                    "active": "true",
                    "closed": "false",
                    "limit": 30,
                    "order": "volume24hr",
                    "ascending": "false",
                },
                headers=_HEADERS,
                timeout=4.5,
            )
            if resp.status_code == 200:
                payload = resp.json()
                if isinstance(payload, list):
                    parsed = parse_polymarket_gamma_payload(payload)
                    if parsed:
                        with self._lock:
                            self._cache = (now_m, parsed)
                        return {
                            "source": "polymarket_live",
                            "count": len(parsed),
                            "markets": parsed,
                            "updated_at": utc_now_iso(),
                        }
        except Exception:
            pass

        with self._lock:
            if self._cache is not None:
                items = list(self._cache[1])
                return {
                    "source": "polymarket_cached",
                    "count": len(items),
                    "markets": items,
                    "updated_at": utc_now_iso(),
                }
        base = _baseline_markets()
        return {"source": "baseline", "count": len(base), "markets": base, "updated_at": utc_now_iso()}
