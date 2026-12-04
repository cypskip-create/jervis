"""Canonical data models for the Jervis Autonomous Bloomberg Terminal subsystem."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ..domain.models import utc_now_iso


class MarketSegment(StrEnum):
    FOREX = "FOREX"
    CRYPTO = "CRYPTO"
    NSE_KENYA = "NSE_KENYA"
    INDICES = "INDICES"
    COMMODITIES = "COMMODITIES"
    RATES = "RATES"


@dataclass(slots=True)
class MarketQuote:
    """Normalized Bloomberg-style market quote across Forex, Crypto, NSE Kenya, Indices & Rates."""

    symbol: str
    name: str
    market: MarketSegment
    price: float
    prev_close: float
    change: float
    change_pct: float
    high_24h: float
    low_24h: float
    volume: float = 0.0
    market_cap_usd: float = 0.0
    currency: str = "USD"
    sector: str = ""
    pe_ratio: float | None = None
    dividend_yield_pct: float | None = None
    eps: float | None = None
    digits: int = 2
    source: str = "baseline"
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "name": self.name,
            "market": self.market.value,
            "price": round(self.price, self.digits),
            "prev_close": round(self.prev_close, self.digits),
            "change": round(self.change, self.digits),
            "change_pct": round(self.change_pct, 2),
            "high_24h": round(self.high_24h, self.digits),
            "low_24h": round(self.low_24h, self.digits),
            "volume": round(self.volume, 2),
            "market_cap_usd": round(self.market_cap_usd, 2),
            "currency": self.currency,
            "sector": self.sector,
            "pe_ratio": round(self.pe_ratio, 2) if self.pe_ratio is not None else None,
            "dividend_yield_pct": (
                round(self.dividend_yield_pct, 2)
                if self.dividend_yield_pct is not None
                else None
            ),
            "eps": round(self.eps, 2) if self.eps is not None else None,
            "digits": self.digits,
            "source": self.source,
            "updated_at": self.updated_at,
        }


@dataclass(slots=True)
class NewsHeadline:
    """Structured financial news story (Bloomberg TOP / CN equivalent)."""

    headline_id: str
    title: str
    source: str
    url: str
    published_at: str
    category: str  # "FOREX" | "CRYPTO" | "NSE_KENYA" | "MACRO" | "COMMODITIES"
    tickers: list[str] = field(default_factory=list)
    sentiment: str = "NEUTRAL"  # "BULLISH" | "BEARISH" | "NEUTRAL"
    impact: str = "MEDIUM"  # "HIGH" | "MEDIUM" | "LOW"
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "headline_id": self.headline_id,
            "title": self.title,
            "source": self.source,
            "url": self.url,
            "published_at": self.published_at,
            "category": self.category,
            "tickers": list(self.tickers),
            "sentiment": self.sentiment,
            "impact": self.impact,
            "summary": self.summary,
        }


@dataclass(slots=True)
class PortfolioHolding:
    """Personal portfolio holding (NSE Kenya shares, Kenya T-Bills, Spot Crypto, Cash, ETFs)."""

    holding_id: str
    symbol: str
    name: str
    market: MarketSegment
    sector: str
    quantity: float
    avg_cost: float
    currency: str = "USD"  # "USD" | "KES"
    annual_yield_pct: float = 0.0  # Dividend yield or T-Bill coupon
    notes: str = ""
    updated_at: str = field(default_factory=utc_now_iso)

    @classmethod
    def create(
        cls,
        *,
        symbol: str,
        name: str,
        market: MarketSegment,
        sector: str,
        quantity: float,
        avg_cost: float,
        currency: str = "USD",
        annual_yield_pct: float = 0.0,
        notes: str = "",
    ) -> PortfolioHolding:
        return cls(
            holding_id=f"hld_{uuid.uuid4().hex[:10]}",
            symbol=symbol.upper().strip(),
            name=name.strip(),
            market=market,
            sector=sector.strip(),
            quantity=quantity,
            avg_cost=avg_cost,
            currency=currency.upper().strip(),
            annual_yield_pct=annual_yield_pct,
            notes=notes.strip(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "holding_id": self.holding_id,
            "symbol": self.symbol,
            "name": self.name,
            "market": self.market.value,
            "sector": self.sector,
            "quantity": round(self.quantity, 6),
            "avg_cost": round(self.avg_cost, 4),
            "currency": self.currency,
            "annual_yield_pct": round(self.annual_yield_pct, 2),
            "notes": self.notes,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PortfolioHolding:
        return cls(
            holding_id=str(data.get("holding_id") or f"hld_{uuid.uuid4().hex[:10]}"),
            symbol=str(data["symbol"]).upper(),
            name=str(data.get("name", data["symbol"])),
            market=MarketSegment(str(data.get("market", MarketSegment.NSE_KENYA.value))),
            sector=str(data.get("sector", "General")),
            quantity=float(data.get("quantity", 0.0)),
            avg_cost=float(data.get("avg_cost", 0.0)),
            currency=str(data.get("currency", "USD")).upper(),
            annual_yield_pct=float(data.get("annual_yield_pct", 0.0)),
            notes=str(data.get("notes", "")),
            updated_at=str(data.get("updated_at", utc_now_iso())),
        )


@dataclass(slots=True)
class TerminalAlert:
    """User or autonomous price/percentage/keyword alert (Bloomberg ALRT equivalent)."""

    alert_id: str
    symbol: str
    condition: str  # "PRICE_ABOVE" | "PRICE_BELOW" | "PCT_CHANGE_ABOVE" | "PCT_CHANGE_BELOW" | "NEWS_KEYWORD"
    threshold: float = 0.0
    keyword: str = ""
    tier: str = "T2"  # "T1" | "T2" | "T3"
    active: bool = True
    triggered_count: int = 0
    last_triggered_at: str = ""
    note: str = ""
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "symbol": self.symbol,
            "condition": self.condition,
            "threshold": self.threshold,
            "keyword": self.keyword,
            "tier": self.tier,
            "active": self.active,
            "triggered_count": self.triggered_count,
            "last_triggered_at": self.last_triggered_at,
            "note": self.note,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TerminalAlert:
        return cls(
            alert_id=str(data.get("alert_id") or f"alrt_{uuid.uuid4().hex[:10]}"),
            symbol=str(data.get("symbol", "ALL")).upper(),
            condition=str(data.get("condition", "PRICE_ABOVE")).upper(),
            threshold=float(data.get("threshold", 0.0)),
            keyword=str(data.get("keyword", "")),
            tier=str(data.get("tier", "T2")).upper(),
            active=bool(data.get("active", True)),
            triggered_count=int(data.get("triggered_count", 0)),
            last_triggered_at=str(data.get("last_triggered_at", "")),
            note=str(data.get("note", "")),
            created_at=str(data.get("created_at", utc_now_iso())),
        )
