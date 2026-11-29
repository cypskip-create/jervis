"""Shared trade proposal and strategy decision contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from .market_structure import Direction


def _finite_positive(value: Decimal, name: str) -> None:
    if not value.is_finite() or value <= 0:
        raise ValueError(f"{name} must be finite and positive")


@dataclass(frozen=True, slots=True)
class TradeProposal:
    signal_id: str
    symbol: str
    asset_class: str
    strategy_key: str
    strategy_version: str
    setup_id: str
    direction: Direction
    entry: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    generated_at: datetime
    expires_at: datetime
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        for name in (
            "signal_id",
            "symbol",
            "asset_class",
            "strategy_key",
            "strategy_version",
            "setup_id",
        ):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} must not be blank")
        for name in ("entry", "stop_loss", "take_profit"):
            _finite_positive(getattr(self, name), name)
        if (
            self.generated_at.tzinfo is None
            or self.generated_at.utcoffset() is None
            or self.expires_at.tzinfo is None
            or self.expires_at.utcoffset() is None
        ):
            raise ValueError("proposal timestamps must be timezone-aware")
        if self.expires_at <= self.generated_at:
            raise ValueError("proposal expiry must follow generation time")
        if self.direction == Direction.BULLISH:
            if not self.stop_loss < self.entry < self.take_profit:
                raise ValueError("long proposal requires stop < entry < target")
        elif not self.take_profit < self.entry < self.stop_loss:
            raise ValueError("short proposal requires target < entry < stop")

    @property
    def reward_risk(self) -> Decimal:
        return abs(self.take_profit - self.entry) / abs(self.entry - self.stop_loss)


@dataclass(frozen=True, slots=True)
class StrategyDecision:
    state: str
    reasons: tuple[str, ...]
    proposal: TradeProposal | None = None
    evidence: dict[str, object] = field(default_factory=dict)
