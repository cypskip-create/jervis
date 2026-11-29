"""Typed, broker-neutral quote and OHLC bar contracts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite

from .market_structure import Candle


@dataclass(frozen=True, slots=True)
class Quote:
    symbol: str
    bid: float
    ask: float
    observed_at: datetime
    source: str

    def __post_init__(self) -> None:
        if not self.symbol.strip() or not self.source.strip():
            raise ValueError("symbol and source must not be blank")
        if not isfinite(self.bid) or not isfinite(self.ask):
            raise ValueError("quote prices must be finite")
        if self.bid <= 0 or self.ask < self.bid:
            raise ValueError("quote requires positive bid and ask >= bid")
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("observed_at must be timezone-aware")

    @property
    def spread(self) -> float:
        return self.ask - self.bid


@dataclass(frozen=True, slots=True)
class MarketBar:
    symbol: str
    timeframe: str
    opened_at: datetime
    candle: Candle
    volume: float | None = None
    source: str = ""

    def __post_init__(self) -> None:
        if not self.symbol.strip() or not self.timeframe.strip():
            raise ValueError("symbol and timeframe must not be blank")
        if self.opened_at.tzinfo is None or self.opened_at.utcoffset() is None:
            raise ValueError("opened_at must be timezone-aware")
        if self.volume is not None and (not isfinite(self.volume) or self.volume < 0):
            raise ValueError("volume must be non-negative")
