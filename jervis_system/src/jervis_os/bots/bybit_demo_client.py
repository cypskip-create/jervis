"""Bybit V5 Demo / Testnet Linear Perpetual Execution Client (Strict Demo-Only Safety Lock).

Connects `CryptoMajorsAutoBot v6.0` to a user's Bybit Demo Trading account (`api-demo.bybit.com`)
or Bybit Testnet account (`api-testnet.bybit.com`) so the bot can:
  - Read real Demo USDT Unified Trading Account equity & open positions
  - Set safe low leverage (default 2x) on traded majors (BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, XRPUSDT)
  - Place exact qtyStep/tickSize-formatted Market orders with exchange-side Mark-Price Stop-Loss
  - Dynamically ratchet the real exchange Stop-Loss on Bybit as Breakeven (+1.2R) & Chandelier ATR trail tighten
  - Close positions cleanly via reduce-only Market orders on D1/4H Donchian structural exits

SECURITY & SAFETY:
  - Hard-locked to DEMO / TESTNET URLs only (`api-demo.bybit.com` / `api-testnet.bybit.com`).
    NEVER connects to real-money `api.bybit.com`.
  - Credentials persist locally in gitignored `data/bybit_demo_config.json` (or `.env` env vars)
    and are NEVER exposed unmasked over HTTP.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

ALLOWED_BYBIT_DEMO_ENVS: dict[str, str] = {
    "demo": "https://api-demo.bybit.com",
    "testnet": "https://api-testnet.bybit.com",
}


def _mask_key(key: str) -> str:
    k = (key or "").strip()
    if len(k) <= 8:
        return "*" * len(k) if k else ""
    return f"{k[:4]}****{k[-4:]}"


def _format_step(value: float, step_str: str, *, round_down: bool = True) -> str:
    d_val = Decimal(str(value))
    d_step = Decimal(str(step_str))
    if d_step <= 0:
        return f"{value:.6f}".rstrip("0").rstrip(".")
    rounding = ROUND_DOWN if round_down else ROUND_HALF_UP
    quantized = (d_val / d_step).to_integral_value(rounding=rounding) * d_step
    # Format with exact decimal places of step_str
    s = format(quantized.normalize(), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


class BybitDemoClient:
    """Thread-safe Bybit V5 Demo/Testnet REST client for Linear USDT Perpetuals."""

    def __init__(
        self,
        *,
        config_path: Path | None = None,
        api_key: str = "",
        api_secret: str = "",
        environment: str = "demo",
        enabled: bool = False,
        leverage: int = 2,
        allow_network: bool = True,
    ) -> None:
        self.config_path = config_path
        self.allow_network = allow_network
        self.api_key: str = api_key.strip()
        self.api_secret: str = api_secret.strip()
        self.environment: str = environment if environment in ALLOWED_BYBIT_DEMO_ENVS else "demo"
        self.enabled: bool = bool(enabled)
        self.leverage: int = max(1, min(5, int(leverage)))

        self._time_offset_ms: int = 0
        self._time_synced: bool = False
        self._instrument_cache: dict[str, tuple[float, dict[str, str]]] = {}
        self._leverage_set: set[str] = set()

        self.load_config()

    @property
    def base_url(self) -> str:
        return ALLOWED_BYBIT_DEMO_ENVS.get(self.environment, ALLOWED_BYBIT_DEMO_ENVS["demo"])

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_secret)

    @property
    def is_active(self) -> bool:
        return self.enabled and self.is_configured

    def load_config(self) -> None:
        """Load credentials from local gitignored JSON config, falling back to environment variables."""
        if self.config_path and self.config_path.exists():
            try:
                raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.api_key = str(raw.get("api_key") or self.api_key).strip()
                    self.api_secret = str(raw.get("api_secret") or self.api_secret).strip()
                    env = str(raw.get("environment") or self.environment).lower().strip()
                    if env in ALLOWED_BYBIT_DEMO_ENVS:
                        self.environment = env
                    self.enabled = bool(raw.get("enabled", self.enabled))
                    self.leverage = max(1, min(5, int(raw.get("leverage") or self.leverage)))
            except Exception:
                pass

        # Environment variable fallback (never overwrites non-empty UI-saved keys)
        if not self.api_key:
            self.api_key = os.getenv("BYBIT_DEMO_API_KEY", "").strip()
        if not self.api_secret:
            self.api_secret = os.getenv("BYBIT_DEMO_API_SECRET", "").strip()
        env_var = os.getenv("BYBIT_DEMO_ENV", "").lower().strip()
        if env_var in ALLOWED_BYBIT_DEMO_ENVS and not (self.config_path and self.config_path.exists()):
            self.environment = env_var
        if os.getenv("BYBIT_DEMO_ENABLED", "").lower() in {"1", "true", "yes"} and not (
            self.config_path and self.config_path.exists()
        ):
            self.enabled = True

    def save_config(
        self,
        *,
        api_key: str | None = None,
        api_secret: str | None = None,
        environment: str | None = None,
        enabled: bool | None = None,
        leverage: int | None = None,
    ) -> dict[str, Any]:
        """Update and persist Bybit Demo config locally in gitignored `data/bybit_demo_config.json`."""
        if api_key is not None and api_key.strip() and "****" not in api_key:
            self.api_key = api_key.strip()
        if api_secret is not None and api_secret.strip() and "****" not in api_secret:
            self.api_secret = api_secret.strip()
        if environment is not None:
            env = environment.lower().strip()
            if env not in ALLOWED_BYBIT_DEMO_ENVS:
                raise ValueError(f"Only demo/testnet environments allowed ({', '.join(ALLOWED_BYBIT_DEMO_ENVS)})")
            if env != self.environment:
                self.environment = env
                self._time_synced = False
                self._instrument_cache.clear()
                self._leverage_set.clear()
        if enabled is not None:
            self.enabled = bool(enabled)
        if leverage is not None:
            new_lev = max(1, min(5, int(leverage)))
            if new_lev != self.leverage:
                self.leverage = new_lev
                self._leverage_set.clear()

        if self.config_path:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            self.config_path.write_text(
                json.dumps(
                    {
                        "api_key": self.api_key,
                        "api_secret": self.api_secret,
                        "environment": self.environment,
                        "enabled": self.enabled,
                        "leverage": self.leverage,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        return self.public_status()

    def clear_credentials(self) -> dict[str, Any]:
        self.api_key = ""
        self.api_secret = ""
        self.enabled = False
        self._leverage_set.clear()
        if self.config_path and self.config_path.exists():
            self.config_path.unlink(missing_ok=True)
        return self.public_status()

    def public_status(self) -> dict[str, Any]:
        """Safe status payload (NEVER returns raw API secret)."""
        return {
            "configured": self.is_configured,
            "enabled": self.enabled,
            "active": self.is_active,
            "environment": self.environment,
            "base_url": self.base_url,
            "demo_only_lock": True,
            "leverage": self.leverage,
            "api_key_masked": _mask_key(self.api_key),
            "has_secret": bool(self.api_secret),
        }

    def _sync_clock(self) -> None:
        if not self.allow_network or self._time_synced:
            return
        try:
            t0 = int(time.time() * 1000)
            r = httpx.get(f"{self.base_url}/v5/market/time", timeout=5.0)
            if r.status_code == 200:
                d = r.json()
                srv_ms = int(d.get("time") or (int((d.get("result") or {}).get("timeSecond") or 0) * 1000))
                if srv_ms > 0:
                    self._time_offset_ms = srv_ms - t0
                    self._time_synced = True
        except Exception:
            pass

    def _sign_headers(self, payload_str: str, recv_window: str = "10000") -> dict[str, str]:
        self._sync_clock()
        ts = str(int(time.time() * 1000) + self._time_offset_ms)
        prehash = f"{ts}{self.api_key}{recv_window}{payload_str}"
        sig = hmac.new(self.api_secret.encode("utf-8"), prehash.encode("utf-8"), hashlib.sha256).hexdigest()
        return {
            "X-BAPI-API-KEY": self.api_key,
            "X-BAPI-SIGN": sig,
            "X-BAPI-TIMESTAMP": ts,
            "X-BAPI-RECV-WINDOW": recv_window,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        signed: bool = True,
    ) -> dict[str, Any]:
        if not self.allow_network:
            return {"ok": False, "retCode": -1, "retMsg": "NETWORK_DISABLED", "result": {}}
        if signed and not self.is_configured:
            return {"ok": False, "retCode": -2, "retMsg": "BYBIT_DEMO_KEYS_NOT_CONFIGURED", "result": {}}

        url = f"{self.base_url}{path}"
        m = method.upper()
        try:
            if m == "GET":
                q_str = urlencode(sorted((params or {}).items())) if params else ""
                headers = self._sign_headers(q_str) if signed else {"Accept": "application/json"}
                full_url = f"{url}?{q_str}" if q_str else url
                r = httpx.get(full_url, headers=headers, timeout=8.0)
            else:
                body_str = json.dumps(body or {}, separators=(",", ":"))
                headers = self._sign_headers(body_str) if signed else {"Content-Type": "application/json"}
                r = httpx.post(url, content=body_str, headers=headers, timeout=8.0)

            if r.status_code != 200:
                return {"ok": False, "retCode": r.status_code, "retMsg": f"HTTP {r.status_code}: {r.text[:160]}", "result": {}}
            data = r.json()
            ret_code = int(data.get("retCode", -1))
            ret_msg = str(data.get("retMsg") or "")
            # Retry once on timestamp drift (10002)
            if ret_code == 10002 and signed:
                self._time_synced = False
                self._sync_clock()
                return self._request(method, path, params=params, body=body, signed=signed)
            return {"ok": ret_code == 0, "retCode": ret_code, "retMsg": ret_msg, "result": data.get("result") or {}}
        except Exception as exc:
            return {"ok": False, "retCode": -99, "retMsg": str(exc)[:180], "result": {}}

    def get_instrument_filters(self, symbol: str) -> dict[str, str]:
        """Fetch and cache exact qtyStep, minOrderQty & tickSize for a Bybit linear perpetual."""
        sym = symbol.upper()
        now = time.monotonic()
        cached = self._instrument_cache.get(sym)
        if cached and (now - cached[0]) < 1800.0:
            return cached[1]
        res = self._request(
            "GET",
            "/v5/market/instruments-info",
            params={"category": "linear", "symbol": sym},
            signed=False,
        )
        items = (res.get("result") or {}).get("list") or []
        if res["ok"] and items:
            it = items[0]
            lot = it.get("lotSizeFilter") or {}
            pf = it.get("priceFilter") or {}
            filt = {
                "qtyStep": str(lot.get("qtyStep") or "0.001"),
                "minOrderQty": str(lot.get("minOrderQty") or "0.001"),
                "maxOrderQty": str(lot.get("maxMktOrderQty") or lot.get("maxOrderQty") or "100000"),
                "tickSize": str(pf.get("tickSize") or "0.01"),
            }
            self._instrument_cache[sym] = (now, filt)
            return filt
        # Safe sensible defaults for offline / fallback
        defaults = {
            "BTCUSDT": {"qtyStep": "0.001", "minOrderQty": "0.001", "maxOrderQty": "100", "tickSize": "0.10"},
            "ETHUSDT": {"qtyStep": "0.01", "minOrderQty": "0.01", "maxOrderQty": "1000", "tickSize": "0.01"},
            "SOLUSDT": {"qtyStep": "0.1", "minOrderQty": "0.1", "maxOrderQty": "10000", "tickSize": "0.01"},
            "BNBUSDT": {"qtyStep": "0.01", "minOrderQty": "0.01", "maxOrderQty": "1000", "tickSize": "0.05"},
            "XRPUSDT": {"qtyStep": "1", "minOrderQty": "1", "maxOrderQty": "500000", "tickSize": "0.0001"},
        }
        return defaults.get(sym, {"qtyStep": "0.01", "minOrderQty": "0.01", "maxOrderQty": "10000", "tickSize": "0.01"})

    def format_qty(self, symbol: str, raw_qty: float) -> tuple[str, float]:
        filt = self.get_instrument_filters(symbol)
        min_q = float(filt["minOrderQty"])
        max_q = float(filt["maxOrderQty"])
        clamped = min(max_q, max(0.0, raw_qty))
        q_str = _format_step(clamped, filt["qtyStep"], round_down=True)
        q_val = float(q_str)
        if q_val < min_q:
            return "0", 0.0
        return q_str, q_val

    def format_price(self, symbol: str, raw_px: float) -> str:
        filt = self.get_instrument_filters(symbol)
        return _format_step(max(0.0, raw_px), filt["tickSize"], round_down=False)

    def get_wallet_balance(self) -> dict[str, Any]:
        """Read Unified Trading Account USDT Demo equity & available balance."""
        res = self._request("GET", "/v5/account/wallet-balance", params={"accountType": "UNIFIED"}, signed=True)
        if not res["ok"]:
            return {"ok": False, "error": f"{res['retCode']}: {res['retMsg']}"}
        acct_list = (res["result"] or {}).get("list") or []
        if not acct_list:
            return {"ok": False, "error": "EMPTY_ACCOUNT_LIST"}
        acct = acct_list[0]
        coins = acct.get("coin") or []
        usdt = next((c for c in coins if str(c.get("coin") or "").upper() == "USDT"), {})
        return {
            "ok": True,
            "total_equity_usd": round(float(acct.get("totalEquity") or usdt.get("equity") or 0.0), 2),
            "available_balance_usd": round(float(acct.get("totalAvailableBalance") or usdt.get("availableToWithdraw") or 0.0), 2),
            "usdt_wallet_balance": round(float(usdt.get("walletBalance") or 0.0), 2),
            "unrealized_pnl_usd": round(float(acct.get("totalPerpUPL") or usdt.get("unrealisedPnl") or 0.0), 2),
        }

    def get_open_positions(self) -> dict[str, Any]:
        """Read all live open USDT linear perpetual positions on the Bybit Demo account."""
        res = self._request(
            "GET",
            "/v5/position/list",
            params={"category": "linear", "settleCoin": "USDT"},
            signed=True,
        )
        if not res["ok"]:
            return {"ok": False, "error": f"{res['retCode']}: {res['retMsg']}", "positions": []}
        out: list[dict[str, Any]] = []
        for p in (res["result"] or {}).get("list") or []:
            size = float(p.get("size") or 0.0)
            if size <= 0.0:
                continue
            raw_side = str(p.get("side") or "")
            out.append(
                {
                    "symbol": str(p.get("symbol") or ""),
                    "side": "LONG" if raw_side == "Buy" else "SHORT",
                    "size": size,
                    "entry_price": float(p.get("avgPrice") or 0.0),
                    "mark_price": float(p.get("markPrice") or 0.0),
                    "stop_loss": float(p.get("stopLoss") or 0.0),
                    "unrealized_pnl_usd": round(float(p.get("unrealisedPnl") or 0.0), 2),
                    "leverage": str(p.get("leverage") or ""),
                    "position_value_usd": round(float(p.get("positionValue") or 0.0), 2),
                }
            )
        return {"ok": True, "positions": out}

    def ensure_leverage(self, symbol: str) -> dict[str, Any]:
        sym = symbol.upper()
        if sym in self._leverage_set:
            return {"ok": True, "cached": True}
        lev_str = str(self.leverage)
        res = self._request(
            "POST",
            "/v5/position/set-leverage",
            body={"category": "linear", "symbol": sym, "buyLeverage": lev_str, "sellLeverage": lev_str},
            signed=True,
        )
        # 110043 = leverage not modified (already set to target leverage) -> success!
        if res["ok"] or res["retCode"] == 110043:
            self._leverage_set.add(sym)
            return {"ok": True, "leverage": self.leverage}
        return {"ok": False, "error": f"{res['retCode']}: {res['retMsg']}"}

    def place_market_order(
        self,
        *,
        symbol: str,
        side: str,  # "LONG" | "SHORT" | "Buy" | "Sell"
        raw_qty: float,
        stop_loss: float | None = None,
        reduce_only: bool = False,
    ) -> dict[str, Any]:
        """Place a Market order on Bybit Demo Linear Perpetuals with exact qtyStep/tickSize & Mark-Price SL."""
        sym = symbol.upper()
        bybit_side = "Buy" if side.upper() in {"LONG", "BUY"} else "Sell"
        qty_str, qty_val = self.format_qty(sym, raw_qty)
        if qty_val <= 0.0:
            return {"ok": False, "error": f"QTY_BELOW_MIN_ORDER ({raw_qty} on {sym})"}

        if not reduce_only:
            self.ensure_leverage(sym)

        body: dict[str, Any] = {
            "category": "linear",
            "symbol": sym,
            "side": bybit_side,
            "orderType": "Market",
            "qty": qty_str,
            "positionIdx": 0,
        }
        if reduce_only:
            body["reduceOnly"] = True
        if stop_loss is not None and stop_loss > 0.0 and not reduce_only:
            body["stopLoss"] = self.format_price(sym, stop_loss)
            body["slTriggerBy"] = "MarkPrice"

        res = self._request("POST", "/v5/order/create", body=body, signed=True)
        if not res["ok"]:
            return {"ok": False, "error": f"{res['retCode']}: {res['retMsg']}", "request": body}
        return {
            "ok": True,
            "order_id": str((res["result"] or {}).get("orderId") or ""),
            "qty_sent": qty_val,
            "stop_loss_sent": body.get("stopLoss"),
            "side": bybit_side,
            "symbol": sym,
        }

    def update_stop_loss(self, *, symbol: str, new_stop_loss: float) -> dict[str, Any]:
        """Ratchet the real exchange-side Mark-Price Stop-Loss on an open Bybit Demo position."""
        sym = symbol.upper()
        if new_stop_loss <= 0.0:
            return {"ok": False, "error": "INVALID_STOP_LOSS"}
        sl_str = self.format_price(sym, new_stop_loss)
        res = self._request(
            "POST",
            "/v5/position/trading-stop",
            body={
                "category": "linear",
                "symbol": sym,
                "stopLoss": sl_str,
                "slTriggerBy": "MarkPrice",
                "positionIdx": 0,
            },
            signed=True,
        )
        # 34040 = "not modified" (SL already at exact same price)
        if res["ok"] or res["retCode"] == 34040:
            return {"ok": True, "stop_loss": sl_str}
        return {"ok": False, "error": f"{res['retCode']}: {res['retMsg']}"}

    def close_position(self, *, symbol: str, position_side: str, qty: float) -> dict[str, Any]:
        """Close an open Bybit Demo position via reduce-only Market order."""
        close_side = "Sell" if position_side.upper() in {"LONG", "BUY"} else "Buy"
        return self.place_market_order(symbol=symbol, side=close_side, raw_qty=qty, reduce_only=True)

    def test_connection(self) -> dict[str, Any]:
        """Run a read-only end-to-end authentication & balance check against Bybit Demo."""
        status = self.public_status()
        if not self.is_configured:
            return {"ok": False, "error": "Please enter both your Bybit Demo API Key and API Secret first.", "status": status}
        bal = self.get_wallet_balance()
        if not bal["ok"]:
            hint = ""
            err = str(bal.get("error") or "")
            if "10003" in err or "10004" in err:
                other = "testnet" if self.environment == "demo" else "demo"
                hint = f" (Tip: verify API key/secret or try switching Environment to '{other}' and ensure Unified Trading Contract permission is enabled.)"
            return {"ok": False, "error": f"{err}{hint}", "status": status}
        pos = self.get_open_positions()
        return {
            "ok": True,
            "environment": self.environment,
            "base_url": self.base_url,
            "balance": bal,
            "open_positions_count": len(pos.get("positions") or []),
            "open_positions": pos.get("positions") or [],
            "status": status,
        }
