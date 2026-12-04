"""Future Phase 4 venue adapter contracts for Crypto (CCXT/Binance/Bybit) and Equities (Alpaca/IBKR).

Registered cleanly in the multi-asset architecture so plugging in live crypto or stock brokers
requires zero changes to the Portfolio Risk Governor, Kill Switch, Reconciler, or Dashboard UI.
"""

from __future__ import annotations

from ..domain.models import (
    AccountState,
    AssetClass,
    ExecutionReport,
    OrderIntent,
    PendingOrder,
    Position,
    utc_now_iso,
)
from .base import VenueAdapter


class _DisconnectedStubVenue(VenueAdapter):
    """Base stub for future multi-asset venues awaiting API credentials in Phase 4."""

    def __init__(
        self,
        *,
        venue_id: str,
        supported_assets: tuple[AssetClass, ...],
        provider_hint: str,
    ) -> None:
        self.venue_id = venue_id
        self.supported_assets = supported_assets
        self.is_live = False
        self.is_armed = False
        self.provider_hint = provider_hint

    def get_account_state(self) -> AccountState:
        return AccountState(
            account_id=f"{self.venue_id.upper()}-NOT-CONFIGURED",
            venue=self.venue_id,
            connected=False,
            balance=0.0,
            equity=0.0,
            algo_trading_enabled=False,
            updated_at=utc_now_iso(),
        )

    def list_positions(self) -> list[Position]:
        return []

    def list_pending_orders(self) -> list[PendingOrder]:
        return []

    def get_quote(self, canonical_symbol: str) -> tuple[float, float]:
        return 0.0, 0.0

    def get_fx_rates(self) -> dict[str, float]:
        return {}

    def execute_market_order(self, intent: OrderIntent, quantity: float) -> ExecutionReport:
        return ExecutionReport(
            ok=False,
            client_order_id=intent.client_order_id,
            venue=self.venue_id,
            message=f"{self.venue_id} not connected yet (Phase 4 {self.provider_hint} integration)",
        )

    def close_position(
        self,
        position_id: str,
        *,
        percent: float = 100.0,
        reason: str = "",
    ) -> ExecutionReport:
        return ExecutionReport(
            ok=False,
            client_order_id=f"close_{position_id}",
            venue=self.venue_id,
            position_id=position_id,
            message=f"{self.venue_id} not connected yet",
        )

    def cancel_order(self, order_id: str, *, reason: str = "") -> bool:
        return False


class CryptoVenueStub(_DisconnectedStubVenue):
    """Extension contract for 24/7 Crypto Spot & Perpetual Futures (CCXT / Binance / Bybit)."""

    def __init__(self, venue_id: str = "crypto_stub") -> None:
        super().__init__(
            venue_id=venue_id,
            supported_assets=(AssetClass.CRYPTO_SPOT, AssetClass.CRYPTO_PERP),
            provider_hint="CCXT / Binance / Bybit",
        )


class EquitiesVenueStub(_DisconnectedStubVenue):
    """Extension contract for US Equities & ETFs (Alpaca / Interactive Brokers)."""

    def __init__(self, venue_id: str = "equities_stub") -> None:
        super().__init__(
            venue_id=venue_id,
            supported_assets=(AssetClass.EQUITIES,),
            provider_hint="Alpaca / Interactive Brokers",
        )
