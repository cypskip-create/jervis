"""Live-ready US Equities VenueAdapter for Alpaca Markets REST v2 (pure httpx).

Strictly READ-ONLY (`armed=False`) by default and defaults to Alpaca Paper Trading
(`https://paper-api.alpaca.markets`). Zero extra dependencies beyond httpx.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

import httpx

from ..domain.instruments import InstrumentRegistry, canonicalize_symbol
from ..domain.models import (
    AccountState,
    AssetClass,
    Direction,
    ExecutionReport,
    OrderIntent,
    PendingOrder,
    Position,
    utc_now_iso,
)
from .base import VenueAdapter

AlpacaHttpFn = Callable[[str, str, dict[str, str], dict[str, Any] | None, float], tuple[bool, Any]]


def _default_alpaca_http(
    method: str,
    url: str,
    headers: dict[str, str],
    json_body: dict[str, Any] | None,
    timeout: float,
) -> tuple[bool, Any]:
    try:
        resp = httpx.request(method, url, headers=headers, json=json_body, timeout=timeout)
        resp.raise_for_status()
        if not resp.text:
            return True, {}
        return True, resp.json()
    except Exception as exc:
        return False, str(exc)


class AlpacaEquitiesAdapter(VenueAdapter):
    """US Equities & ETFs adapter (Alpaca REST v2) with read-only default lock."""

    def __init__(
        self,
        *,
        registry: InstrumentRegistry,
        venue_id: str = "equities_alpaca",
        api_key: str | None = None,
        api_secret: str | None = None,
        base_url: str | None = None,
        armed: bool = False,
        http_request: AlpacaHttpFn | None = None,
    ) -> None:
        self.registry = registry
        self.venue_id = venue_id
        self.supported_assets = (AssetClass.EQUITIES,)
        self.api_key = (
            api_key if api_key is not None else os.environ.get("JERVIS_ALPACA_API_KEY", "").strip()
        )
        self.api_secret = (
            api_secret
            if api_secret is not None
            else os.environ.get("JERVIS_ALPACA_API_SECRET", "").strip()
        )
        self.base_url = (
            base_url
            or os.environ.get("JERVIS_ALPACA_BASE_URL", "https://paper-api.alpaca.markets").strip()
        ).rstrip("/")
        self.is_live = "paper-api" not in self.base_url.lower()
        self.is_armed = armed and bool(self.api_key and self.api_secret)
        self._http = http_request or _default_alpaca_http
        self._peak_equity = 0.0

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_secret)

    def _headers(self) -> dict[str, str]:
        return {
            "APCA-API-KEY-ID": self.api_key,
            "APCA-API-SECRET-KEY": self.api_secret,
        }

    def get_account_state(self) -> AccountState:
        if not self.is_configured:
            return AccountState(
                account_id="ALPACA-UNCONFIGURED",
                venue=self.venue_id,
                currency="USD",
                is_demo=not self.is_live,
                connected=False,
                balance=0.0,
                equity=0.0,
                algo_trading_enabled=False,
                updated_at=utc_now_iso(),
            )
        ok, data = self._http("GET", f"{self.base_url}/v2/account", self._headers(), None, 5.0)
        if not ok or not isinstance(data, dict):
            return AccountState(
                account_id="ALPACA-OFFLINE",
                venue=self.venue_id,
                currency="USD",
                is_demo=not self.is_live,
                connected=False,
                balance=0.0,
                equity=0.0,
                algo_trading_enabled=False,
                updated_at=utc_now_iso(),
            )
        equity = float(data.get("equity", 0.0))
        last_equity = float(data.get("last_equity", equity))
        cash = float(data.get("cash", equity))
        buying_power = float(data.get("buying_power", equity))
        self._peak_equity = max(self._peak_equity, equity)
        return AccountState(
            account_id=str(data.get("account_number", "ALPACA")),
            venue=self.venue_id,
            currency="USD",
            is_demo=not self.is_live,
            connected=True,
            balance=cash,
            equity=equity,
            margin_free=buying_power,
            floating_pnl=equity - last_equity,
            day_start_balance=last_equity,
            week_start_balance=last_equity,
            peak_equity=self._peak_equity,
            algo_trading_enabled=not bool(data.get("trading_blocked", False)),
            updated_at=utc_now_iso(),
        )

    def list_positions(self) -> list[Position]:
        if not self.is_configured:
            return []
        ok, rows = self._http("GET", f"{self.base_url}/v2/positions", self._headers(), None, 5.0)
        if not ok or not isinstance(rows, list):
            return []
        out: list[Position] = []
        for p in rows:
            sym = canonicalize_symbol(str(p.get("symbol", "")))
            qty = abs(float(p.get("qty", 0.0)))
            side = Direction.BUY if str(p.get("side", "long")).lower() == "long" else Direction.SELL
            entry = float(p.get("avg_entry_price", 0.0))
            curr = float(p.get("current_price", entry))
            pnl = float(p.get("unrealized_pl", 0.0))
            out.append(
                Position(
                    position_id=f"alpaca_{sym}",
                    venue=self.venue_id,
                    bot_id="equities_desk",
                    canonical_symbol=sym,
                    broker_symbol=sym,
                    asset_class=AssetClass.EQUITIES,
                    direction=side,
                    quantity=qty,
                    entry_price=entry,
                    current_price=curr,
                    stop_loss=0.0,
                    take_profit=0.0,
                    unrealized_pnl=pnl,
                    risk_usd=0.0,
                    risk_pct=0.0,
                    notional_usd=abs(float(p.get("market_value", qty * curr))),
                    digits=2,
                )
            )
        return out

    def list_pending_orders(self) -> list[PendingOrder]:
        if not self.is_configured:
            return []
        ok, rows = self._http(
            "GET", f"{self.base_url}/v2/orders?status=open", self._headers(), None, 5.0
        )
        if not ok or not isinstance(rows, list):
            return []
        out: list[PendingOrder] = []
        for o in rows:
            sym = canonicalize_symbol(str(o.get("symbol", "")))
            side = Direction.BUY if str(o.get("side", "buy")).lower() == "buy" else Direction.SELL
            out.append(
                PendingOrder(
                    order_id=str(o.get("id", "")),
                    venue=self.venue_id,
                    bot_id="equities_desk",
                    canonical_symbol=sym,
                    broker_symbol=sym,
                    direction=side,
                    order_type=str(o.get("type", "limit")).upper(),
                    quantity=float(o.get("qty", 0.0)),
                    price=float(o.get("limit_price") or o.get("stop_price") or 0.0),
                    stop_loss=0.0,
                    take_profit=0.0,
                )
            )
        return out

    def get_quote(self, canonical_symbol: str) -> tuple[float, float]:
        return 0.0, 0.0

    def get_fx_rates(self) -> dict[str, float]:
        return {}

    def execute_market_order(self, intent: OrderIntent, quantity: float) -> ExecutionReport:
        if not self.is_armed:
            return ExecutionReport(
                ok=False,
                client_order_id=intent.client_order_id,
                venue=self.venue_id,
                message="AlpacaEquitiesAdapter is READ-ONLY (unarmed). Set keys and arm explicitly.",
            )
        body: dict[str, Any] = {
            "symbol": canonicalize_symbol(intent.canonical_symbol),
            "qty": str(int(quantity) if quantity >= 1.0 else quantity),
            "side": intent.direction.value.lower(),
            "type": "market",
            "time_in_force": "day",
            "client_order_id": intent.client_order_id[:48],
        }
        if intent.stop_loss > 0 and intent.take_profit > 0:
            body["order_class"] = "bracket"
            body["stop_loss"] = {"stop_price": str(round(intent.stop_loss, 2))}
            body["take_profit"] = {"limit_price": str(round(intent.take_profit, 2))}

        ok, data = self._http("POST", f"{self.base_url}/v2/orders", self._headers(), body, 6.0)
        if not ok or not isinstance(data, dict):
            return ExecutionReport(
                ok=False,
                client_order_id=intent.client_order_id,
                venue=self.venue_id,
                message=f"Alpaca order failed: {data}",
            )
        return ExecutionReport(
            ok=True,
            client_order_id=intent.client_order_id,
            venue=self.venue_id,
            position_id=str(data.get("id", "")),
            filled_quantity=quantity,
            fill_price=intent.entry_price,
            message=f"Alpaca submitted {intent.direction.value} {quantity} {body['symbol']}",
        )

    def close_position(
        self, position_id: str, *, percent: float = 100.0, reason: str = ""
    ) -> ExecutionReport:
        if not self.is_armed:
            return ExecutionReport(
                ok=False,
                client_order_id=f"close_{position_id}",
                venue=self.venue_id,
                position_id=position_id,
                message="AlpacaEquitiesAdapter is READ-ONLY (unarmed).",
            )
        sym = position_id.replace("alpaca_", "")
        ok, data = self._http(
            "DELETE",
            f"{self.base_url}/v2/positions/{sym}?percentage={min(100.0, max(1.0, percent)):.1f}",
            self._headers(),
            None,
            6.0,
        )
        return ExecutionReport(
            ok=ok,
            client_order_id=f"close_{position_id}",
            venue=self.venue_id,
            position_id=position_id,
            message=f"Alpaca close {sym}: {'OK' if ok else data}",
        )

    def cancel_order(self, order_id: str, *, reason: str = "") -> bool:
        if not self.is_armed:
            return False
        ok, _ = self._http(
            "DELETE", f"{self.base_url}/v2/orders/{order_id}", self._headers(), None, 5.0
        )
        return ok
