"""Asset-agnostic VenueAdapter interface for Forex, Metals, Indices, Crypto, and Equities."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..domain.models import (
    AccountState,
    AssetClass,
    ClosedTrade,
    ExecutionReport,
    OrderIntent,
    PendingOrder,
    Position,
)


class VenueAdapter(ABC):
    """Unified execution & telemetry contract implemented by every broker/exchange adapter."""

    venue_id: str
    supported_assets: tuple[AssetClass, ...]
    is_live: bool
    is_armed: bool

    @abstractmethod
    def get_account_state(self) -> AccountState:
        """Fetch latest normalized account balance, equity, margin, and PnL."""

    @abstractmethod
    def list_positions(self) -> list[Position]:
        """Return all currently open positions normalized into canonical Position records."""

    @abstractmethod
    def list_pending_orders(self) -> list[PendingOrder]:
        """Return all working unfilled limit/stop orders."""

    @abstractmethod
    def get_quote(self, canonical_symbol: str) -> tuple[float, float]:
        """Return live (bid, ask) for canonical_symbol, or (0.0, 0.0) if unavailable."""

    @abstractmethod
    def get_fx_rates(self) -> dict[str, float]:
        """Return current FX mid rates for cross-currency pip/notional normalization."""

    @abstractmethod
    def execute_market_order(self, intent: OrderIntent, quantity: float) -> ExecutionReport:
        """Submit an idempotent market order with explicit SL/TP."""

    @abstractmethod
    def close_position(
        self,
        position_id: str,
        *,
        percent: float = 100.0,
        reason: str = "",
    ) -> ExecutionReport:
        """Close all or part of an open position."""

    @abstractmethod
    def cancel_order(self, order_id: str, *, reason: str = "") -> bool:
        """Cancel a working pending order. Returns True if cancelled."""

    def modify_position_sl_tp(
        self,
        position_id: str,
        *,
        stop_loss: float,
        take_profit: float | None = None,
        reason: str = "",
    ) -> ExecutionReport:
        """Modify SL/TP on an open position (used by Reflex naked-SL auto-protection)."""
        return ExecutionReport(
            ok=False,
            client_order_id=f"mod_{position_id}",
            venue=self.venue_id,
            position_id=position_id,
            message=f"SL/TP modification not supported on venue '{self.venue_id}'",
        )

    def drain_closed_trades(self) -> list[ClosedTrade]:
        """Return newly closed round-trip trades since the previous call."""
        return []

    def get_ohlcv_bars(
        self,
        canonical_symbol: str,
        timeframe: str = "H1",
        count: int = 120,
        *,
        before_ts: float | None = None,
        include_forming: bool = True,
    ) -> list[dict[str, float]]:
        """Return OHLCV bars [{open, high, low, close, volume, ts}], optionally paginated before_ts."""
        return []

    def shutdown(self) -> None:
        """Optional cleanup hook for releasing broker sessions."""
        return None
