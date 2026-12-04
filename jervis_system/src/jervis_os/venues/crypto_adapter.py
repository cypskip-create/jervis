"""Live-ready Crypto VenueAdapter for Binance Spot/Testnet (pure httpx + HMAC-SHA256).

Strictly READ-ONLY (`armed=False`) by default and defaults to Binance Testnet URL
(`https://testnet.binance.vision`). Zero extra dependencies beyond httpx + Python stdlib.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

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

HttpRequestFn = Callable[[str, str, dict[str, str], dict[str, Any] | None, float], tuple[bool, Any]]


def _default_http_request(
    method: str,
    url: str,
    headers: dict[str, str],
    params: dict[str, Any] | None,
    timeout: float,
) -> tuple[bool, Any]:
    try:
        resp = httpx.request(method, url, headers=headers, params=params, timeout=timeout)
        resp.raise_for_status()
        return True, resp.json()
    except Exception as exc:
        return False, str(exc)


class BinanceCryptoAdapter(VenueAdapter):
    """Multi-asset 24/7 Crypto Spot/Perp adapter with HMAC-SHA256 signing and read-only lock."""

    def __init__(
        self,
        *,
        registry: InstrumentRegistry,
        venue_id: str = "crypto_binance",
        api_key: str | None = None,
        api_secret: str | None = None,
        base_url: str | None = None,
        armed: bool = False,
        http_request: HttpRequestFn | None = None,
    ) -> None:
        self.registry = registry
        self.venue_id = venue_id
        self.supported_assets = (AssetClass.CRYPTO_SPOT, AssetClass.CRYPTO_PERP)
        self.api_key = (
            api_key if api_key is not None else os.environ.get("JERVIS_BINANCE_API_KEY", "").strip()
        )
        self.api_secret = (
            api_secret
            if api_secret is not None
            else os.environ.get("JERVIS_BINANCE_API_SECRET", "").strip()
        )
        self.base_url = (
            base_url
            or os.environ.get("JERVIS_BINANCE_BASE_URL", "https://testnet.binance.vision").strip()
        ).rstrip("/")
        self.is_live = "testnet" not in self.base_url.lower()
        self.is_armed = armed and bool(self.api_key and self.api_secret)
        self._http = http_request or _default_http_request
        self._peak_equity = 0.0

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_secret)

    def sign_params(self, params: dict[str, Any]) -> dict[str, Any]:
        signed = dict(params)
        signed["timestamp"] = int(time.time() * 1000)
        query = urlencode(signed)
        sig = hmac.new(
            self.api_secret.encode("utf-8"), query.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        signed["signature"] = sig
        return signed

    def _headers(self) -> dict[str, str]:
        return {"X-MBX-APIKEY": self.api_key} if self.api_key else {}

    def get_account_state(self) -> AccountState:
        if not self.is_configured:
            return AccountState(
                account_id="BINANCE-UNCONFIGURED",
                venue=self.venue_id,
                currency="USDT",
                is_demo=not self.is_live,
                connected=False,
                balance=0.0,
                equity=0.0,
                algo_trading_enabled=False,
                updated_at=utc_now_iso(),
            )
        ok, data = self._http(
            "GET",
            f"{self.base_url}/api/v3/account",
            self._headers(),
            self.sign_params({}),
            5.0,
        )
        if not ok or not isinstance(data, dict):
            return AccountState(
                account_id="BINANCE-OFFLINE",
                venue=self.venue_id,
                currency="USDT",
                is_demo=not self.is_live,
                connected=False,
                balance=0.0,
                equity=0.0,
                algo_trading_enabled=False,
                updated_at=utc_now_iso(),
            )
        usdt_total = 0.0
        for bal in data.get("balances", []):
            if str(bal.get("asset", "")).upper() in ("USDT", "USDC", "USD"):
                usdt_total += float(bal.get("free", 0.0)) + float(bal.get("locked", 0.0))
        self._peak_equity = max(self._peak_equity, usdt_total)
        return AccountState(
            account_id=f"BINANCE-{'LIVE' if self.is_live else 'TESTNET'}",
            venue=self.venue_id,
            currency="USDT",
            is_demo=not self.is_live,
            connected=True,
            balance=usdt_total,
            equity=usdt_total,
            margin_free=usdt_total,
            peak_equity=self._peak_equity,
            algo_trading_enabled=bool(data.get("canTrade", False)),
            updated_at=utc_now_iso(),
        )

    def get_quote(self, canonical_symbol: str) -> tuple[float, float]:
        sym = canonicalize_symbol(canonical_symbol)
        ok, data = self._http(
            "GET",
            f"{self.base_url}/api/v3/ticker/bookTicker",
            {},
            {"symbol": sym},
            4.0,
        )
        if not ok or not isinstance(data, dict):
            return 0.0, 0.0
        return float(data.get("bidPrice", 0.0)), float(data.get("askPrice", 0.0))

    def get_fx_rates(self) -> dict[str, float]:
        return {}

    def list_positions(self) -> list[Position]:
        if not self.is_configured:
            return []
        ok, data = self._http(
            "GET",
            f"{self.base_url}/api/v3/account",
            self._headers(),
            self.sign_params({}),
            5.0,
        )
        if not ok or not isinstance(data, dict):
            return []
        positions: list[Position] = []
        for bal in data.get("balances", []):
            asset = str(bal.get("asset", "")).upper()
            qty = float(bal.get("free", 0.0)) + float(bal.get("locked", 0.0))
            if asset in ("USDT", "USDC", "USD", "BUSD") or qty <= 1e-8:
                continue
            sym = f"{asset}USDT"
            bid, ask = self.get_quote(sym)
            mark = bid if bid > 0 else ask
            if mark <= 0:
                continue
            spec = self.registry.get(sym)
            positions.append(
                Position(
                    position_id=f"binance_{asset}",
                    venue=self.venue_id,
                    bot_id="crypto_desk",
                    canonical_symbol=sym,
                    broker_symbol=sym,
                    asset_class=AssetClass.CRYPTO_SPOT,
                    direction=Direction.BUY,
                    quantity=qty,
                    entry_price=mark,
                    current_price=mark,
                    stop_loss=0.0,
                    take_profit=0.0,
                    unrealized_pnl=0.0,
                    risk_usd=0.0,
                    risk_pct=0.0,
                    notional_usd=qty * mark,
                    digits=spec.digits,
                )
            )
        return positions

    def list_pending_orders(self) -> list[PendingOrder]:
        if not self.is_configured:
            return []
        ok, rows = self._http(
            "GET",
            f"{self.base_url}/api/v3/openOrders",
            self._headers(),
            self.sign_params({}),
            5.0,
        )
        if not ok or not isinstance(rows, list):
            return []
        out: list[PendingOrder] = []
        for o in rows:
            sym = str(o.get("symbol", "")).upper()
            side = Direction.BUY if str(o.get("side", "BUY")).upper() == "BUY" else Direction.SELL
            out.append(
                PendingOrder(
                    order_id=str(o.get("orderId", "")),
                    venue=self.venue_id,
                    bot_id="crypto_desk",
                    canonical_symbol=canonicalize_symbol(sym),
                    broker_symbol=sym,
                    direction=side,
                    order_type=str(o.get("type", "LIMIT")),
                    quantity=float(o.get("origQty", 0.0)),
                    price=float(o.get("price", 0.0)),
                    stop_loss=0.0,
                    take_profit=0.0,
                )
            )
        return out

    def execute_market_order(self, intent: OrderIntent, quantity: float) -> ExecutionReport:
        if not self.is_armed:
            return ExecutionReport(
                ok=False,
                client_order_id=intent.client_order_id,
                venue=self.venue_id,
                message="BinanceCryptoAdapter is READ-ONLY (unarmed). Set keys and arm explicitly.",
            )
        sym = canonicalize_symbol(intent.canonical_symbol)
        ok, data = self._http(
            "POST",
            f"{self.base_url}/api/v3/order",
            self._headers(),
            self.sign_params(
                {
                    "symbol": sym,
                    "side": intent.direction.value,
                    "type": "MARKET",
                    "quantity": f"{quantity:.6f}".rstrip("0").rstrip("."),
                    "newClientOrderId": intent.client_order_id[:32],
                }
            ),
            6.0,
        )
        if not ok or not isinstance(data, dict):
            return ExecutionReport(
                ok=False,
                client_order_id=intent.client_order_id,
                venue=self.venue_id,
                message=f"Binance order failed: {data}",
            )
        return ExecutionReport(
            ok=True,
            client_order_id=intent.client_order_id,
            venue=self.venue_id,
            position_id=str(data.get("orderId", "")),
            filled_quantity=float(data.get("executedQty", quantity)),
            fill_price=float(data.get("price", 0.0)),
            message=f"Binance filled {intent.direction.value} {sym}",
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
                message="BinanceCryptoAdapter is READ-ONLY (unarmed).",
            )
        return ExecutionReport(
            ok=False,
            client_order_id=f"close_{position_id}",
            venue=self.venue_id,
            position_id=position_id,
            message="Spot asset liquidation requires symbol/qty market sell via execute_market_order.",
        )

    def cancel_order(self, order_id: str, *, reason: str = "") -> bool:
        return False
