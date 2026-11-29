"""Core OHLC candle and directional bias primitives."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from math import isfinite


class Direction(StrEnum):
    BULLISH = "bullish"
    BEARISH = "bearish"


@dataclass(frozen=True, slots=True)
class Candle:
    """One completed OHLC candle."""

    open: float
    high: float
    low: float
    close: float

    def __post_init__(self) -> None:
        if not all(isfinite(v) for v in (self.open, self.high, self.low, self.close)):
            raise ValueError("OHLC values must be finite")
        if self.high < self.low:
            raise ValueError("high must be greater than or equal to low")
        if self.high < max(self.open, self.close) or self.low > min(self.open, self.close):
            raise ValueError("high/low must contain open and close")
