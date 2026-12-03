"""MetaTrader 5 telemetry, history reader, and explicit manual close bridge for the dashboard.

Telemetry snapshots are strictly read-only. Orders are never placed automatically; a position
is only closed when the user explicitly confirms closing it via the dashboard UI.
"""

from __future__ import annotations

import importlib
import logging
import math
import threading
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from .analytics import classify_outcome
from .models import (
    AccountSnapshot,
    ClosedTradeRecord,
    OpenPositionRecord,
    canonical_symbol_name,
    classify_bot,
)

LOG = logging.getLogger("jervis.dashboard.mt5")


class ReadOnlyMT5Reader:
    """Thread-safe read-only reader pulling account, positions, and closed trades from MT5."""

    def __init__(self, *, terminal_path: str | None = None, history_days: int = 180) -> None:
        self._terminal_path = terminal_path
        self._history_days = history_days
        self._lock = threading.Lock()
        self._mt5: Any | None = None
        self._connected = False
        self._last_error = ""

    def _load_module(self) -> Any | None:
        if self._mt5 is not None:
            return self._mt5
        try:
            self._mt5 = importlib.import_module("MetaTrader5")
            return self._mt5
        except ImportError as exc:
            self._last_error = f"MetaTrader5 package unavailable: {exc}"
            return None

    def _ensure_connected(self) -> Any | None:
        mt5 = self._load_module()
        if mt5 is None:
            return None
        if self._connected:
            info = mt5.terminal_info()
            if info is not None and getattr(info, "connected", False):
                return mt5
            self._connected = False
        ok = (
            mt5.initialize(path=self._terminal_path)
            if self._terminal_path
            else mt5.initialize()
        )
        if not ok:
            self._last_error = f"MT5 initialize failed: {mt5.last_error()}"
            self._connected = False
            return None
        self._connected = True
        self._last_error = ""
        return mt5

    def shutdown(self) -> None:
        with self._lock:
            if self._mt5 is not None and self._connected:
                try:
                    self._mt5.shutdown()
                except Exception:
                    pass
                self._connected = False

    def _server_offset_seconds(self, mt5: Any, symbols: list[str]) -> float:
        now_utc = datetime.now(UTC).timestamp()
        for sym in symbols:
            tick = mt5.symbol_info_tick(sym)
            if tick is not None and getattr(tick, "time", 0) > 0:
                raw = float(tick.time) - now_utc
                return round(raw / 900.0) * 900.0
        return 0.0

    def _digits_for(self, mt5: Any, symbol: str, cache: dict[str, int]) -> int:
        if symbol in cache:
            return cache[symbol]
        info = mt5.symbol_info(symbol)
        digits = int(getattr(info, "digits", 5)) if info is not None else 5
        cache[symbol] = digits
        return digits

    def snapshot(
        self, *, days: int | None = None
    ) -> tuple[AccountSnapshot | None, list[OpenPositionRecord], list[ClosedTradeRecord], str]:
        """Pull live account info, open positions, and reconstructed closed trades."""
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return None, [], [], self._last_error or "MT5 terminal not connected"

            acct_raw = mt5.account_info()
            if acct_raw is None:
                self._connected = False
                return None, [], [], "MT5 account_info() unavailable"

            now_utc = datetime.now(UTC)
            lookback = days if (days is not None and days > 0) else self._history_days
            from_dt = now_utc - timedelta(days=lookback)
            to_dt = now_utc + timedelta(days=2)

            raw_positions = mt5.positions_get() or ()
            raw_deals = mt5.history_deals_get(from_dt, to_dt) or ()
            raw_orders = mt5.history_orders_get(from_dt, to_dt) or ()

            sample_syms: list[str] = []
            for p in raw_positions:
                sym = str(getattr(p, "symbol", ""))
                if sym and sym not in sample_syms:
                    sample_syms.append(sym)
            if not sample_syms:
                for d in reversed(raw_deals):
                    sym = str(getattr(d, "symbol", ""))
                    if sym:
                        sample_syms.append(sym)
                        break
            srv_offset = self._server_offset_seconds(mt5, sample_syms)

            digits_cache: dict[str, int] = {}

            # 1. Calculate initial deposit from balance deals
            deal_balance = int(getattr(mt5, "DEAL_TYPE_BALANCE", 2))
            initial_deposit = 0.0
            for d in raw_deals:
                if int(getattr(d, "type", -1)) == deal_balance:
                    profit_val = float(getattr(d, "profit", 0.0))
                    if profit_val > 0:
                        initial_deposit += profit_val

            demo_mode = int(getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 0))
            term_raw = mt5.terminal_info()
            term_trade_allowed = (
                bool(getattr(term_raw, "trade_allowed", False)) if term_raw else False
            )
            term_api_disabled = (
                bool(getattr(term_raw, "tradeapi_disabled", False)) if term_raw else False
            )
            account = AccountSnapshot(
                connected=True,
                source="live_mt5",
                login=int(getattr(acct_raw, "login", 0)),
                server=str(getattr(acct_raw, "server", "")),
                currency=str(getattr(acct_raw, "currency", "USD")),
                is_demo=int(getattr(acct_raw, "trade_mode", demo_mode)) == demo_mode,
                balance=float(getattr(acct_raw, "balance", 0.0)),
                equity=float(getattr(acct_raw, "equity", 0.0)),
                margin=float(getattr(acct_raw, "margin", 0.0)),
                margin_free=float(getattr(acct_raw, "margin_free", 0.0)),
                margin_level=float(getattr(acct_raw, "margin_level", 0.0)),
                floating_profit=float(getattr(acct_raw, "profit", 0.0)),
                initial_deposit=initial_deposit,
                trade_allowed=term_trade_allowed,
                tradeapi_disabled=term_api_disabled,
                updated_at=now_utc.isoformat(),
            )

            # 2. Open positions
            buy_pos = int(getattr(mt5, "POSITION_TYPE_BUY", 0))
            open_positions: list[OpenPositionRecord] = []
            for p in raw_positions:
                sym = str(getattr(p, "symbol", ""))
                magic = int(getattr(p, "magic", 0))
                comment = str(getattr(p, "comment", "") or "")
                open_ts = float(getattr(p, "time", 0)) - srv_offset
                open_dt = datetime.fromtimestamp(open_ts, tz=UTC)
                dur_min = max(0.0, (now_utc - open_dt).total_seconds() / 60.0)
                sinfo = mt5.symbol_info(sym)
                v_min = float(getattr(sinfo, "volume_min", 0.01) or 0.01) if sinfo else 0.01
                v_step = float(getattr(sinfo, "volume_step", 0.01) or 0.01) if sinfo else 0.01
                open_positions.append(
                    OpenPositionRecord(
                        ticket=int(getattr(p, "ticket", 0)),
                        bot=classify_bot(magic, sym, comment),
                        magic=magic,
                        symbol=sym,
                        canonical_symbol=canonical_symbol_name(sym),
                        direction="BUY" if int(getattr(p, "type", 0)) == buy_pos else "SELL",
                        volume=float(getattr(p, "volume", 0.0)),
                        open_price=float(getattr(p, "price_open", 0.0)),
                        current_price=float(getattr(p, "price_current", 0.0)),
                        sl=float(getattr(p, "sl", 0.0) or 0.0),
                        tp=float(getattr(p, "tp", 0.0) or 0.0),
                        profit=float(getattr(p, "profit", 0.0)),
                        swap=float(getattr(p, "swap", 0.0)),
                        open_time=open_dt.isoformat(),
                        duration_minutes=dur_min,
                        comment=comment,
                        digits=self._digits_for(mt5, sym, digits_cache),
                        volume_min=v_min,
                        volume_step=v_step,
                    )
                )
            open_positions.sort(key=lambda item: item.open_time, reverse=True)

            # 3. Map historical orders by position_id to recover initial SL & TP
            orders_by_pos: dict[int, list[Any]] = defaultdict(list)
            for order in raw_orders:
                pid = int(getattr(order, "position_id", 0) or 0)
                if pid > 0:
                    orders_by_pos[pid].append(order)

            # 4. Reconstruct closed round-trip trades grouped by position_id
            open_ticket_set = {p.ticket for p in open_positions}
            deals_by_pos: dict[int, list[Any]] = defaultdict(list)
            deal_buy = int(getattr(mt5, "DEAL_TYPE_BUY", 0))
            deal_sell = int(getattr(mt5, "DEAL_TYPE_SELL", 1))
            deal_in = int(getattr(mt5, "DEAL_ENTRY_IN", 0))
            deal_out = int(getattr(mt5, "DEAL_ENTRY_OUT", 1))
            deal_inout = int(getattr(mt5, "DEAL_ENTRY_INOUT", 2))
            deal_out_by = int(getattr(mt5, "DEAL_ENTRY_OUT_BY", 3))

            for d in raw_deals:
                dtype = int(getattr(d, "type", -1))
                pid = int(getattr(d, "position_id", 0) or 0)
                if pid > 0 and dtype in {deal_buy, deal_sell}:
                    deals_by_pos[pid].append(d)

            closed_trades: list[ClosedTradeRecord] = []
            for pid, pdeals in deals_by_pos.items():
                if pid in open_ticket_set:
                    continue
                pdeals.sort(
                    key=lambda x: (
                        int(getattr(x, "time_msc", 0)),
                        int(getattr(x, "ticket", 0)),
                    )
                )
                in_deals = [d for d in pdeals if int(getattr(d, "entry", -1)) == deal_in]
                out_deals = [
                    d
                    for d in pdeals
                    if int(getattr(d, "entry", -1)) in {deal_out, deal_inout, deal_out_by}
                ]
                if not in_deals or not out_deals:
                    continue

                first_in = in_deals[0]
                last_out = out_deals[-1]
                sym = str(getattr(first_in, "symbol", ""))
                magic = int(getattr(first_in, "magic", 0))
                if magic == 0:
                    for d in pdeals:
                        m = int(getattr(d, "magic", 0))
                        if m != 0:
                            magic = m
                            break

                in_vol = sum(float(getattr(d, "volume", 0.0)) for d in in_deals)
                out_vol = sum(float(getattr(d, "volume", 0.0)) for d in out_deals)
                if in_vol <= 0 or out_vol <= 0:
                    continue

                entry_price = (
                    sum(
                        float(getattr(d, "price", 0.0)) * float(getattr(d, "volume", 0.0))
                        for d in in_deals
                    )
                    / in_vol
                )
                exit_price = (
                    sum(
                        float(getattr(d, "price", 0.0)) * float(getattr(d, "volume", 0.0))
                        for d in out_deals
                    )
                    / out_vol
                )

                direction = "BUY" if int(getattr(first_in, "type", 0)) == deal_buy else "SELL"
                open_ts = float(getattr(first_in, "time", 0)) - srv_offset
                close_ts = float(getattr(last_out, "time", 0)) - srv_offset
                open_dt = datetime.fromtimestamp(open_ts, tz=UTC)
                close_dt = datetime.fromtimestamp(close_ts, tz=UTC)
                dur_min = max(0.0, (close_dt - open_dt).total_seconds() / 60.0)

                gross_profit = sum(float(getattr(d, "profit", 0.0)) for d in pdeals)
                commission = sum(float(getattr(d, "commission", 0.0)) for d in pdeals)
                swap = sum(float(getattr(d, "swap", 0.0)) for d in pdeals)
                fee = sum(float(getattr(d, "fee", 0.0)) for d in pdeals)
                net_profit = gross_profit + commission + swap + fee

                comment = str(getattr(first_in, "comment", "") or "").strip()
                if not comment:
                    for d in pdeals:
                        c = str(getattr(d, "comment", "") or "").strip()
                        if c:
                            comment = c
                            break

                # Recover initial SL & TP from earliest historical order on this position
                init_sl = 0.0
                init_tp = 0.0
                pos_orders = orders_by_pos.get(pid, [])
                if pos_orders:
                    pos_orders.sort(key=lambda o: int(getattr(o, "time_setup_msc", 0)))
                    for ord_item in pos_orders:
                        sl_v = float(getattr(ord_item, "sl", 0.0) or 0.0)
                        tp_v = float(getattr(ord_item, "tp", 0.0) or 0.0)
                        if init_sl == 0.0 and sl_v > 0.0:
                            init_sl = sl_v
                        if init_tp == 0.0 and tp_v > 0.0:
                            init_tp = tp_v
                        if init_sl > 0.0 and init_tp > 0.0:
                            break

                # Estimate realized R-multiple when initial SL was on the risk side of entry
                r_mult: float | None = None
                if init_sl > 0.0:
                    risk_dist = (
                        (entry_price - init_sl)
                        if direction == "BUY"
                        else (init_sl - entry_price)
                    )
                    if risk_dist > 1e-9:
                        price_move = (
                            (exit_price - entry_price)
                            if direction == "BUY"
                            else (entry_price - exit_price)
                        )
                        r_mult = price_move / risk_dist

                closed_trades.append(
                    ClosedTradeRecord(
                        position_id=pid,
                        bot=classify_bot(magic, sym, comment),
                        magic=magic,
                        symbol=sym,
                        canonical_symbol=canonical_symbol_name(sym),
                        direction=direction,
                        volume=in_vol,
                        open_time=open_dt.isoformat(),
                        close_time=close_dt.isoformat(),
                        duration_minutes=dur_min,
                        entry_price=entry_price,
                        exit_price=exit_price,
                        sl=init_sl,
                        tp=init_tp,
                        gross_profit=gross_profit,
                        commission=commission,
                        swap=swap,
                        fee=fee,
                        net_profit=net_profit,
                        outcome=classify_outcome(net_profit),
                        partial_closes=max(0, len(out_deals) - 1),
                        r_multiple=r_mult,
                        comment=comment,
                        digits=self._digits_for(mt5, sym, digits_cache),
                    )
                )

            closed_trades.sort(key=lambda t: t.close_time, reverse=True)
            return account, open_positions, closed_trades, ""

    def close_position(
        self,
        ticket: int,
        *,
        percent: float = 100.0,
        volume: float | None = None,
    ) -> dict[str, Any]:
        """Explicitly close a full or partial MT5 position by ticket with broker-safe lot math."""
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return {"ok": False, "error": self._last_error or "MT5 terminal is not connected."}

            term_info = mt5.terminal_info()
            if term_info is not None:
                if getattr(term_info, "tradeapi_disabled", False):
                    return {
                        "ok": False,
                        "code": "PYTHON_API_DISABLED",
                        "error": (
                            'MT5 blocks external Python trades ("Disable algorithmic trading via '
                            'external Python API" is checked). In MT5 press Ctrl+O -> Expert '
                            "Advisors -> uncheck that box -> click OK."
                        ),
                    }
                if not getattr(term_info, "trade_allowed", True):
                    return {
                        "ok": False,
                        "code": "ALGO_TRADING_OFF",
                        "error": (
                            "MT5 Algo Trading is currently OFF in the terminal toolbar. "
                            "Press Ctrl+E (or click Algo Trading green) in MT5 and retry."
                        ),
                    }

            positions = mt5.positions_get(ticket=ticket)
            if not positions:
                return {"ok": False, "error": f"Position #{ticket} is no longer open."}

            pos = positions[0]
            symbol = str(getattr(pos, "symbol", ""))
            pos_volume = float(getattr(pos, "volume", 0.0))
            magic = int(getattr(pos, "magic", 0))
            pos_type = int(getattr(pos, "type", 0))
            pos_buy = int(getattr(mt5, "POSITION_TYPE_BUY", 0))

            tick = mt5.symbol_info_tick(symbol)
            if tick is None:
                return {"ok": False, "error": f"No live market tick available for {symbol}."}

            sym_info = mt5.symbol_info(symbol)
            close_vol, remaining_vol, vol_err = self._compute_close_volume(
                pos_volume=pos_volume,
                percent=percent,
                explicit_volume=volume,
                sym_info=sym_info,
            )
            if vol_err:
                return {"ok": False, "ticket": ticket, "symbol": symbol, "error": vol_err}

            is_buy = pos_type == pos_buy
            close_type = (
                int(getattr(mt5, "ORDER_TYPE_SELL", 1))
                if is_buy
                else int(getattr(mt5, "ORDER_TYPE_BUY", 0))
            )
            close_price = float(getattr(tick, "bid", 0.0) if is_buy else getattr(tick, "ask", 0.0))
            if close_price <= 0.0:
                return {"ok": False, "error": f"Invalid live quote for {symbol}."}

            filling_modes = self._filling_candidates(mt5, sym_info)
            action_deal = int(getattr(mt5, "TRADE_ACTION_DEAL", 1))
            order_time_gtc = int(getattr(mt5, "ORDER_TIME_GTC", 0))
            done_codes = {
                int(getattr(mt5, "TRADE_RETCODE_DONE", 10009)),
                int(getattr(mt5, "TRADE_RETCODE_DONE_PARTIAL", 10010)),
            }
            is_partial = remaining_vol > 0.0

            last_retcode = 0
            last_comment = ""
            for fill_mode in filling_modes:
                req = {
                    "action": action_deal,
                    "symbol": symbol,
                    "volume": close_vol,
                    "type": close_type,
                    "position": ticket,
                    "price": close_price,
                    "deviation": 30,
                    "magic": magic,
                    "comment": "Jervis partial close" if is_partial else "Jervis Dashboard close",
                    "type_time": order_time_gtc,
                    "type_filling": fill_mode,
                }
                result = mt5.order_send(req)
                if result is None:
                    last_comment = f"order_send returned None ({mt5.last_error()})"
                    continue
                last_retcode = int(getattr(result, "retcode", 0))
                last_comment = str(getattr(result, "comment", "") or "")
                if last_retcode in done_codes:
                    return {
                        "ok": True,
                        "ticket": ticket,
                        "symbol": symbol,
                        "volume": close_vol,
                        "closed_volume": close_vol,
                        "remaining_volume": remaining_vol,
                        "is_partial": is_partial,
                        "direction": "BUY" if is_buy else "SELL",
                        "close_price": float(getattr(result, "price", close_price) or close_price),
                        "retcode": last_retcode,
                        "comment": last_comment,
                    }

            extra_hint = (
                'In MT5 press Ctrl+O -> Expert Advisors -> uncheck "Disable algorithmic '
                'trading via external Python API" and keep Algo Trading green.'
                if last_retcode == 10027
                else "Ensure Algo Trading is enabled in MT5."
            )
            return {
                "ok": False,
                "ticket": ticket,
                "symbol": symbol,
                "retcode": last_retcode,
                "error": f"MT5 rejected close ({last_retcode}: {last_comment}). {extra_hint}",
            }

    @staticmethod
    def _compute_close_volume(
        *,
        pos_volume: float,
        percent: float,
        explicit_volume: float | None,
        sym_info: Any,
    ) -> tuple[float, float, str]:
        """Normalize partial or full close lot size against symbol volume_min/volume_step."""
        v_min = float(getattr(sym_info, "volume_min", 0.01) or 0.01) if sym_info else 0.01
        v_max = float(getattr(sym_info, "volume_max", 1000.0) or 1000.0) if sym_info else 1000.0
        v_step = float(getattr(sym_info, "volume_step", 0.01) or 0.01) if sym_info else 0.01
        precision = max(0, int(round(-math.log10(v_step)))) if 0 < v_step < 1 else 0

        if explicit_volume is None and percent >= 99.99:
            return round(pos_volume, precision), 0.0, ""

        target = (
            float(explicit_volume)
            if explicit_volume is not None
            else pos_volume * (max(0.0, min(100.0, float(percent))) / 100.0)
        )
        if target >= pos_volume - (v_step * 0.5):
            return round(pos_volume, precision), 0.0, ""

        norm = round(round(target / v_step) * v_step, precision)
        if norm < v_min:
            return (
                0.0,
                pos_volume,
                f"Partial volume ({norm:.{precision}f}) is below minimum lot ({v_min}).",
            )
        if norm > v_max:
            norm = round(math.floor(v_max / v_step) * v_step, precision)

        remainder = round(pos_volume - norm, precision)
        if 0.0 < remainder < v_min:
            # Step down by one increment so remainder stays >= v_min if possible
            adjusted = round(norm - v_step, precision)
            adj_rem = round(pos_volume - adjusted, precision)
            if adjusted >= v_min and adj_rem >= v_min:
                norm = adjusted
                remainder = adj_rem
            else:
                return (
                    0.0,
                    pos_volume,
                    (
                        f"Remaining volume ({remainder:.{precision}f}) would be below minimum "
                        f"lot ({v_min}). Close 100% instead."
                    ),
                )

        return norm, max(0.0, remainder), ""

    @staticmethod
    def _filling_candidates(mt5: Any, sym_info: Any) -> list[int]:
        """Return broker-compatible order filling modes in priority order."""
        fok = int(getattr(mt5, "ORDER_FILLING_FOK", 0))
        ioc = int(getattr(mt5, "ORDER_FILLING_IOC", 1))
        ret = int(getattr(mt5, "ORDER_FILLING_RETURN", 2))
        mask = int(getattr(sym_info, "filling_mode", 0) or 0) if sym_info is not None else 0
        candidates: list[int] = []
        if mask & 1:
            candidates.append(fok)
        if mask & 2:
            candidates.append(ioc)
        for fallback in (ioc, fok, ret):
            if fallback not in candidates:
                candidates.append(fallback)
        return candidates
