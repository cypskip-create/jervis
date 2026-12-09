"""Realistic multi-asset SimulatedVenueAdapter for isolated Phase 1 testing & stress simulations.

Simulates Forex majors, JPY crosses, Spot Gold, NASDAQ-100, and future Crypto/Equities symbols
with live bid/ask ticks, spreads, margin, SL/TP triggers, partial closes, and idempotent orders.
"""

from __future__ import annotations

import math
import random
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from ..domain.instruments import InstrumentRegistry, canonicalize_symbol
from ..domain.models import (
    AccountState,
    AssetClass,
    ClosedTrade,
    Direction,
    ExecutionReport,
    OrderIntent,
    PendingOrder,
    Position,
    utc_now_iso,
)
from .base import VenueAdapter

_INITIAL_PRICES: dict[str, tuple[float, float]] = {
    # symbol: (mid_price, default_spread_in_pips)
    "EURUSD": (1.08450, 0.8),
    "GBPUSD": (1.26820, 1.1),
    "USDJPY": (151.400, 1.0),
    "AUDUSD": (0.65480, 1.0),
    "USDCAD": (1.38250, 1.2),
    "USDCHF": (0.87940, 1.1),
    "NZDUSD": (0.59850, 1.3),
    "EURGBP": (0.85510, 1.1),
    "EURJPY": (164.190, 1.6),
    "GBPJPY": (192.010, 2.0),
    "XAUUSD": (2645.50, 22.0),  # $0.22 spread
    "NAS100": (20850.00, 1.8),
    "BTCUSDT": (94250.00, 8.0),
    "ETHUSDT": (3420.00, 5.0),
    "AAPL": (232.40, 2.0),
    "NVDA": (142.80, 3.0),
}


@dataclass(slots=True)
class _SimQuote:
    mid: float
    spread_pips: float


class SimulatedVenueAdapter(VenueAdapter):
    """Thread-safe simulated multi-asset broker with deterministic stress-test hooks."""

    def __init__(
        self,
        *,
        registry: InstrumentRegistry,
        venue_id: str = "mt5_primary",
        initial_balance: float = 100_000.0,
        seed: int = 42,
    ) -> None:
        self.registry = registry
        self.venue_id = venue_id
        self.supported_assets = (
            AssetClass.FOREX,
            AssetClass.METALS,
            AssetClass.INDICES,
            AssetClass.CRYPTO_PERP,
            AssetClass.EQUITIES,
        )
        self.is_live = False
        self.is_armed = True

        self._lock = threading.RLock()
        self._rng = random.Random(seed)
        self._balance = initial_balance
        self._day_start_balance = initial_balance
        self._week_start_balance = initial_balance
        self._peak_equity = initial_balance
        self._daily_realized_pnl = 0.0
        self._weekly_realized_pnl = 0.0
        self._connected = True
        self._algo_enabled = True
        self._fail_next_close_count = 0
        self._fail_next_modify_count = 0

        self._quotes: dict[str, _SimQuote] = {
            sym: _SimQuote(mid=mid, spread_pips=spr) for sym, (mid, spr) in _INITIAL_PRICES.items()
        }
        self._positions: dict[str, Position] = {}
        self._pending: dict[str, PendingOrder] = {}
        self._idempotency_cache: dict[str, ExecutionReport] = {}
        self._closed_trades_queue: list[ClosedTrade] = []
        self._price_history: dict[str, list[float]] = {
            sym: [mid] for sym, (mid, _) in _INITIAL_PRICES.items()
        }

    def _quote_bid_ask(self, canonical_symbol: str) -> tuple[float, float]:
        sym = canonicalize_symbol(canonical_symbol)
        spec = self.registry.get(sym)
        q = self._quotes.get(sym)
        if q is None:
            return 0.0, 0.0
        half_spread = (q.spread_pips * spec.pip_size) * 0.5
        bid = round(q.mid - half_spread, spec.digits)
        ask = round(q.mid + half_spread, spec.digits)
        return bid, ask

    def _fx_rates_unlocked(self) -> dict[str, float]:
        return {sym: q.mid for sym, q in self._quotes.items()}

    def _revalue_positions_unlocked(self) -> None:
        rates = self._fx_rates_unlocked()
        equity = self._balance + sum(p.unrealized_pnl for p in self._positions.values())
        equity_base = max(equity, self._balance, 1.0)
        for pos in self._positions.values():
            spec = self.registry.get(pos.canonical_symbol)
            bid, ask = self._quote_bid_ask(pos.canonical_symbol)
            if bid <= 0 or ask <= 0:
                continue
            mark = bid if pos.direction is Direction.BUY else ask
            pos.current_price = mark
            delta_pips = ((mark - pos.entry_price) * pos.direction.sign) / max(spec.pip_size, 1e-12)
            pip_val = self.registry.pip_value_usd_per_unit(
                pos.canonical_symbol, mark_price=mark, fx_rates=rates
            )
            pos.unrealized_pnl = delta_pips * pip_val * pos.quantity
            pos.risk_usd = self.registry.compute_risk_usd(
                pos.canonical_symbol,
                entry_price=pos.entry_price,
                stop_loss=pos.stop_loss,
                quantity=pos.quantity,
                fx_rates=rates,
            )
            pos.risk_pct = (pos.risk_usd / equity_base) * 100.0 if pos.risk_usd > 0 else 0.0
            pos.notional_usd = self.registry.compute_notional_usd(
                pos.canonical_symbol, mark_price=mark, quantity=pos.quantity, fx_rates=rates
            )
            # Live MAE / MFE excursion tracking in R-multiples
            r_now = pos.r_multiple
            if r_now is not None:
                if r_now > pos.peak_favorable_r:
                    pos.peak_favorable_r = r_now
                if r_now < 0 and abs(r_now) > pos.peak_adverse_r:
                    pos.peak_adverse_r = abs(r_now)

        live_equity = self._balance + sum(p.unrealized_pnl for p in self._positions.values())
        if live_equity > self._peak_equity:
            self._peak_equity = live_equity

    def step_market(self, volatility_scale: float = 1.0) -> list[str]:
        """Advance simulated quotes by one tick and trigger any SL/TP hits."""
        closed_events: list[str] = []
        with self._lock:
            for sym, q in self._quotes.items():
                spec = self.registry.get(sym)
                # Realistic per-tick drift scaled to asset pip size
                base_step_pips = (
                    2.5
                    if spec.asset_class is AssetClass.FOREX
                    else (18.0 if sym == "XAUUSD" else 8.0)
                )
                move_pips = self._rng.gauss(0.0, base_step_pips * volatility_scale)
                q.mid = max(spec.pip_size * 10.0, q.mid + move_pips * spec.pip_size)
                hist = self._price_history.setdefault(sym, [])
                hist.append(q.mid)
                if len(hist) > 600:
                    del hist[: len(hist) - 600]
                # Mild realistic spread variation
                base_spr = _INITIAL_PRICES.get(sym, (q.mid, 1.5))[1]
                q.spread_pips = max(0.3, base_spr * (0.85 + self._rng.random() * 0.35))

            self._revalue_positions_unlocked()

            # Check SL/TP hits
            to_close: list[tuple[str, str]] = []
            for pid, pos in self._positions.items():
                if pos.stop_loss > 0:
                    if (pos.direction is Direction.BUY and pos.current_price <= pos.stop_loss) or (
                        pos.direction is Direction.SELL and pos.current_price >= pos.stop_loss
                    ):
                        to_close.append((pid, "SL_HIT"))
                        continue
                if pos.take_profit > 0:
                    if (
                        pos.direction is Direction.BUY and pos.current_price >= pos.take_profit
                    ) or (pos.direction is Direction.SELL and pos.current_price <= pos.take_profit):
                        to_close.append((pid, "TP_HIT"))

            for pid, reason in to_close:
                rep = self.close_position(pid, percent=100.0, reason=reason)
                if rep.ok:
                    closed_events.append(f"{pid}:{reason}")
        return closed_events

    # ------------------------------------------------------------------ Stress-test hooks
    def set_quote(
        self, canonical_symbol: str, *, mid: float, spread_pips: float | None = None
    ) -> None:
        sym = canonicalize_symbol(canonical_symbol)
        with self._lock:
            existing = self._quotes.get(sym)
            spr = (
                spread_pips
                if spread_pips is not None
                else (existing.spread_pips if existing else 1.2)
            )
            self._quotes[sym] = _SimQuote(mid=mid, spread_pips=spr)
            self._revalue_positions_unlocked()

    def inject_realized_pnl(self, pnl_usd: float) -> None:
        """Simulate realized profit/loss to test daily/weekly/drawdown circuit breakers."""
        with self._lock:
            self._balance = max(100.0, self._balance + pnl_usd)
            self._daily_realized_pnl += pnl_usd
            self._weekly_realized_pnl += pnl_usd
            self._revalue_positions_unlocked()

    def inject_naked_position(
        self,
        *,
        canonical_symbol: str = "EURUSD",
        direction: Direction = Direction.BUY,
        quantity: float = 0.50,
        bot_id: str = "unknown_manual",
    ) -> Position:
        """Create an unprotected position (SL=0) directly on the venue to test reconciliation."""
        sym = canonicalize_symbol(canonical_symbol)
        spec = self.registry.get(sym)
        with self._lock:
            bid, ask = self._quote_bid_ask(sym)
            fill = ask if direction is Direction.BUY else bid
            pid = f"sim_naked_{uuid.uuid4().hex[:8]}"
            pos = Position(
                position_id=pid,
                venue=self.venue_id,
                bot_id=bot_id,
                canonical_symbol=sym,
                broker_symbol=f"{sym}.sim",
                asset_class=spec.asset_class,
                direction=direction,
                quantity=quantity,
                entry_price=fill,
                current_price=fill,
                stop_loss=0.0,
                take_profit=0.0,
                unrealized_pnl=0.0,
                risk_usd=0.0,
                risk_pct=0.0,
                notional_usd=self.registry.compute_notional_usd(
                    sym, mark_price=fill, quantity=quantity, fx_rates=self._fx_rates_unlocked()
                ),
                comment="Injected naked/orphan test position",
                digits=spec.digits,
            )
            self._positions[pid] = pos
            self._revalue_positions_unlocked()
            return pos

    def add_pending_order(
        self,
        *,
        bot_id: str,
        canonical_symbol: str,
        direction: Direction,
        quantity: float,
        price: float,
        stop_loss: float,
        take_profit: float,
    ) -> PendingOrder:
        sym = canonicalize_symbol(canonical_symbol)
        with self._lock:
            oid = f"sim_ord_{uuid.uuid4().hex[:8]}"
            order = PendingOrder(
                order_id=oid,
                venue=self.venue_id,
                bot_id=bot_id,
                canonical_symbol=sym,
                broker_symbol=f"{sym}.sim",
                direction=direction,
                order_type="BUY_LIMIT" if direction is Direction.BUY else "SELL_LIMIT",
                quantity=quantity,
                price=price,
                stop_loss=stop_loss,
                take_profit=take_profit,
            )
            self._pending[oid] = order
            return order

    def set_fail_next_closes(self, count: int) -> None:
        """Simulate transient broker close rejections to verify Emergency Flatten retry logic."""
        with self._lock:
            self._fail_next_close_count = max(0, count)

    def set_fail_next_modifies(self, count: int) -> None:
        """Simulate broker SL modification rejections to test naked-SL fallback auto-close."""
        with self._lock:
            self._fail_next_modify_count = max(0, count)

    def rollover_day(self) -> None:
        """Simulate UTC midnight day rollover resetting daily realized P&L."""
        with self._lock:
            self._daily_realized_pnl = 0.0
            self._day_start_balance = self._balance

    def rollover_week(self) -> None:
        """Simulate UTC weekly rollover resetting weekly & daily realized P&L."""
        with self._lock:
            self._daily_realized_pnl = 0.0
            self._weekly_realized_pnl = 0.0
            self._day_start_balance = self._balance
            self._week_start_balance = self._balance

    def reset_account(self, initial_balance: float = 100_000.0) -> None:
        with self._lock:
            self._balance = initial_balance
            self._day_start_balance = initial_balance
            self._week_start_balance = initial_balance
            self._peak_equity = initial_balance
            self._daily_realized_pnl = 0.0
            self._weekly_realized_pnl = 0.0
            self._positions.clear()
            self._pending.clear()
            self._idempotency_cache.clear()
            self._closed_trades_queue.clear()
            self._quotes = {
                sym: _SimQuote(mid=mid, spread_pips=spr)
                for sym, (mid, spr) in _INITIAL_PRICES.items()
            }
            self._price_history = {sym: [mid] for sym, (mid, _) in _INITIAL_PRICES.items()}

    # ------------------------------------------------------------------ VenueAdapter API
    def get_account_state(self) -> AccountState:
        with self._lock:
            self._revalue_positions_unlocked()
            floating = sum(p.unrealized_pnl for p in self._positions.values())
            equity = self._balance + floating
            margin_used = sum(
                p.notional_usd / max(self.registry.get(p.canonical_symbol).default_leverage, 1.0)
                for p in self._positions.values()
            )
            if equity > self._peak_equity:
                self._peak_equity = equity
            return AccountState(
                account_id="SIM-JERVIS-001",
                venue=self.venue_id,
                currency="USD",
                is_demo=True,
                connected=self._connected,
                balance=self._balance,
                equity=equity,
                margin_used=margin_used,
                margin_free=max(0.0, equity - margin_used),
                floating_pnl=floating,
                daily_realized_pnl=self._daily_realized_pnl,
                weekly_realized_pnl=self._weekly_realized_pnl,
                day_start_balance=self._day_start_balance,
                week_start_balance=self._week_start_balance,
                peak_equity=self._peak_equity,
                algo_trading_enabled=self._algo_enabled,
                updated_at=utc_now_iso(),
            )

    def list_positions(self) -> list[Position]:
        with self._lock:
            self._revalue_positions_unlocked()
            return list(self._positions.values())

    def list_pending_orders(self) -> list[PendingOrder]:
        with self._lock:
            return list(self._pending.values())

    def get_quote(self, canonical_symbol: str) -> tuple[float, float]:
        with self._lock:
            return self._quote_bid_ask(canonical_symbol)

    def get_fx_rates(self) -> dict[str, float]:
        with self._lock:
            return self._fx_rates_unlocked()

    def execute_market_order(self, intent: OrderIntent, quantity: float) -> ExecutionReport:
        with self._lock:
            # Strict idempotency by client_order_id
            if intent.client_order_id in self._idempotency_cache:
                return self._idempotency_cache[intent.client_order_id]

            sym = canonicalize_symbol(intent.canonical_symbol)
            spec = self.registry.get(sym)
            bid, ask = self._quote_bid_ask(sym)
            fill_price = (ask if intent.direction is Direction.BUY else bid) or intent.entry_price
            if quantity < spec.min_quantity:
                rep = ExecutionReport(
                    ok=False,
                    client_order_id=intent.client_order_id,
                    venue=self.venue_id,
                    message=f"Quantity {quantity} below min {spec.min_quantity}",
                )
                self._idempotency_cache[intent.client_order_id] = rep
                return rep

            pid = f"sim_{uuid.uuid4().hex[:10]}"
            rates = self._fx_rates_unlocked()
            risk_usd = self.registry.compute_risk_usd(
                sym,
                entry_price=fill_price,
                stop_loss=intent.stop_loss,
                quantity=quantity,
                fx_rates=rates,
            )
            equity = max(self.get_account_state().equity, 1.0)
            pos = Position(
                position_id=pid,
                venue=self.venue_id,
                bot_id=intent.bot_id,
                canonical_symbol=sym,
                broker_symbol=f"{sym}.sim",
                asset_class=spec.asset_class,
                direction=intent.direction,
                quantity=quantity,
                entry_price=fill_price,
                current_price=fill_price,
                stop_loss=intent.stop_loss,
                take_profit=intent.take_profit,
                unrealized_pnl=0.0,
                risk_usd=risk_usd,
                risk_pct=(risk_usd / equity) * 100.0,
                notional_usd=self.registry.compute_notional_usd(
                    sym, mark_price=fill_price, quantity=quantity, fx_rates=rates
                ),
                comment=f"{intent.engine_name} {intent.confidence_grade} {intent.reason}".strip(),
                digits=spec.digits,
                initial_stop_loss=intent.stop_loss,
                engine=intent.engine_name,
                confidence_grade=intent.confidence_grade,
                entry_reason=intent.reason,
            )
            self._positions[pid] = pos
            self._revalue_positions_unlocked()

            rep = ExecutionReport(
                ok=True,
                client_order_id=intent.client_order_id,
                venue=self.venue_id,
                position_id=pid,
                filled_quantity=quantity,
                fill_price=fill_price,
                message=f"Filled {intent.direction.value} {quantity} {sym} @ {fill_price}",
            )
            self._idempotency_cache[intent.client_order_id] = rep
            return rep

    def close_position(
        self,
        position_id: str,
        *,
        percent: float = 100.0,
        reason: str = "",
    ) -> ExecutionReport:
        with self._lock:
            if self._fail_next_close_count > 0:
                self._fail_next_close_count -= 1
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"close_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message="Simulated transient broker requote during close",
                )
            pos = self._positions.get(position_id)
            if pos is None:
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"close_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message=f"Position {position_id} not found",
                )
            self._revalue_positions_unlocked()
            spec = self.registry.get(pos.canonical_symbol)
            frac = min(1.0, max(0.01, percent / 100.0))
            fully_closed = False
            if frac >= 0.999:
                close_qty = pos.quantity
                realized = pos.unrealized_pnl
                del self._positions[position_id]
                fully_closed = True
            else:
                steps = max(1, math.floor((pos.quantity * frac) / spec.quantity_step))
                close_qty = min(pos.quantity, round(steps * spec.quantity_step, 6))
                actual_frac = close_qty / max(pos.quantity, 1e-9)
                realized = pos.unrealized_pnl * actual_frac
                pos.quantity = round(pos.quantity - close_qty, 6)
                if pos.quantity < spec.min_quantity:
                    close_qty += pos.quantity
                    realized = pos.unrealized_pnl
                    del self._positions[position_id]
                    fully_closed = True

            self._balance += realized
            self._daily_realized_pnl += realized
            self._weekly_realized_pnl += realized
            if fully_closed:
                now_iso = utc_now_iso()
                hold_sec = 0.0
                try:
                    t0 = datetime.fromisoformat(pos.open_time.replace("Z", "+00:00")).astimezone(UTC)
                    t1 = datetime.fromisoformat(now_iso.replace("Z", "+00:00")).astimezone(UTC)
                    hold_sec = max(0.0, (t1 - t0).total_seconds())
                except ValueError:
                    hold_sec = 0.0
                risk_denom = pos.risk_usd if pos.risk_usd > 1e-6 else max(abs(realized), 250.0)
                r_mult = realized / risk_denom
                mfe_r = max(pos.peak_favorable_r, max(0.0, r_mult))
                mae_r = max(pos.peak_adverse_r, abs(min(0.0, r_mult)))
                mfe_cap = (r_mult / mfe_r) if mfe_r > 1e-6 else 0.0
                self._closed_trades_queue.append(
                    ClosedTrade(
                        trade_id=f"trd_{uuid.uuid4().hex[:10]}",
                        position_id=pos.position_id,
                        venue=self.venue_id,
                        bot_id=pos.bot_id,
                        canonical_symbol=pos.canonical_symbol,
                        broker_symbol=pos.broker_symbol,
                        asset_class=pos.asset_class,
                        direction=pos.direction,
                        quantity=close_qty,
                        entry_price=pos.entry_price,
                        exit_price=pos.current_price,
                        stop_loss=pos.initial_stop_loss or pos.stop_loss,
                        take_profit=pos.take_profit,
                        gross_pnl=realized,
                        commission=pos.commission,
                        swap=pos.swap,
                        net_pnl=realized + pos.commission + pos.swap,
                        risk_usd=risk_denom,
                        r_multiple=r_mult,
                        mae_r=mae_r,
                        mfe_r=mfe_r,
                        mfe_capture=mfe_cap,
                        slippage_pips=round(self._rng.uniform(0.0, 0.35), 2),
                        open_time=pos.open_time,
                        close_time=now_iso,
                        hold_seconds=hold_sec,
                        close_reason=reason or "MANUAL_CLOSE",
                        engine=pos.engine,
                        confidence_grade=pos.confidence_grade,
                        entry_reason=pos.entry_reason or pos.comment,
                        regime_at_entry=pos.regime_at_entry,
                        di_at_entry=pos.di_at_entry,
                        magic=pos.magic,
                        comment=pos.comment,
                        digits=pos.digits,
                    )
                )
            self._revalue_positions_unlocked()
            return ExecutionReport(
                ok=True,
                client_order_id=f"close_{position_id}",
                venue=self.venue_id,
                position_id=position_id,
                filled_quantity=close_qty,
                fill_price=pos.current_price,
                message=f"Closed {close_qty} {pos.canonical_symbol} ({reason or 'manual'}) PnL {realized:+.2f}",
            )

    def modify_position_sl_tp(
        self,
        position_id: str,
        *,
        stop_loss: float,
        take_profit: float | None = None,
        reason: str = "",
    ) -> ExecutionReport:
        with self._lock:
            if self._fail_next_modify_count > 0:
                self._fail_next_modify_count -= 1
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"mod_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message="Simulated broker SL modification rejected (freeze level)",
                )
            pos = self._positions.get(position_id)
            if pos is None:
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"mod_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message=f"Position {position_id} not found",
                )
            spec = self.registry.get(pos.canonical_symbol)
            pos.stop_loss = round(stop_loss, spec.digits)
            if pos.initial_stop_loss <= 0:
                pos.initial_stop_loss = pos.stop_loss
            if take_profit is not None:
                pos.take_profit = round(take_profit, spec.digits)
            self._revalue_positions_unlocked()
            return ExecutionReport(
                ok=True,
                client_order_id=f"mod_{position_id}",
                venue=self.venue_id,
                position_id=position_id,
                filled_quantity=pos.quantity,
                fill_price=pos.stop_loss,
                message=f"Modified SL={pos.stop_loss} on {pos.canonical_symbol} ({reason or 'auto'})",
            )

    def drain_closed_trades(self) -> list[ClosedTrade]:
        with self._lock:
            drained = list(self._closed_trades_queue)
            self._closed_trades_queue.clear()
            return drained

    def get_ohlcv_bars(
        self,
        canonical_symbol: str,
        timeframe: str = "H1",
        count: int = 120,
        *,
        before_ts: float | None = None,
        include_forming: bool = True,
    ) -> list[dict[str, float]]:
        sym = canonicalize_symbol(canonical_symbol)
        spec = self.registry.get(sym)
        with self._lock:
            q = self._quotes.get(sym)
            if q is None:
                return []
            anchor = q.mid
            tf_u = timeframe.upper().strip()
            tf_mult = {"M1": 0.16, "M5": 0.30, "M15": 0.45, "M30": 0.70, "H1": 1.0, "H4": 2.1, "D1": 4.2, "W1": 7.5}.get(tf_u, 1.0)
            base_pip_vol = (
                12.0 if spec.asset_class is AssetClass.FOREX else (80.0 if sym == "XAUUSD" else 45.0)
            ) * tf_mult
            seed_b = int(before_ts // 3600) if before_ts else 0
            local_rng = random.Random(hash((sym, tf_u, seed_b)) & 0xFFFFFFFF)
            closes: list[float] = [anchor]
            for _ in range(max(20, count) - 1):
                prev = closes[-1]
                step = local_rng.gauss(0.0, base_pip_vol * spec.pip_size)
                closes.append(max(spec.pip_size * 10.0, prev - step))
            closes.reverse()
            # Blend recent live price history into tail if available
            hist = self._price_history.get(sym, [])
            if len(hist) >= 3:
                closes[-1] = anchor
            tf_sec = {"M1": 60.0, "M5": 300.0, "M15": 900.0, "M30": 1800.0, "H1": 3600.0, "H4": 14400.0, "D1": 86400.0, "W1": 604800.0}.get(tf_u, 3600.0)
            now_ep = datetime.now(UTC).timestamp()
            end_ep = float(before_ts - tf_sec) if (before_ts is not None and before_ts > 1e8) else now_ep
            n_tot = len(closes)
            bars: list[dict[str, float]] = []
            prev_c = closes[0]
            for idx, c in enumerate(closes):
                wick = abs(local_rng.gauss(0.35, 0.2)) * base_pip_vol * spec.pip_size
                hi = max(prev_c, c) + wick
                lo = max(spec.pip_size, min(prev_c, c) - wick)
                bar_ts = end_ep - (n_tot - 1 - idx) * tf_sec
                bars.append(
                    {
                        "open": round(prev_c, spec.digits),
                        "high": round(hi, spec.digits),
                        "low": round(lo, spec.digits),
                        "close": round(c, spec.digits),
                        "volume": float(round(100.0 + local_rng.random() * 400.0, 1)),
                        "ts": round(bar_ts, 1),
                    }
                )
                prev_c = c
            return bars

    def cancel_order(self, order_id: str, *, reason: str = "") -> bool:
        with self._lock:
            return self._pending.pop(order_id, None) is not None
