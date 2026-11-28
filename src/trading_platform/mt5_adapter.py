"""MT5 broker adapters: strict demo adapter plus universal any-broker MT5 client.

MetaTrader5 is imported lazily so research, paper execution, tests, and CI do
not require the Windows-only MetaTrader5 package to be installed.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import math
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from .domain import TradeProposal
from .execution import ExternalPosition
from .market_data import MarketBar, Quote, require_fresh_quote
from .market_structure import Candle, Direction
from .trade_manager import ManagedPosition

LOG = logging.getLogger("jervis.mt5_adapter")

# Standard Forex, Gold, and NASDAQ-100 canonical aliases for broker symbol discovery
SYMBOL_ALIASES: dict[str, tuple[str, ...]] = {
    "XAUUSD": ("XAUUSD", "GOLD", "XAU/USD"),
    "NAS100": (
        "NAS100",
        "USTEC",
        "US100",
        "US100CASH",
        "NAS100CASH",
        "USTECH",
        "USTECH100",
        "NDX100",
        "NDX",
        "USA100",
        "NQ100",
        "TECH100",
        "NASDAQ",
    ),
    "EURUSD": ("EURUSD", "EUR/USD"),
    "GBPUSD": ("GBPUSD", "GBP/USD"),
    "USDJPY": ("USDJPY", "USD/JPY"),
    "AUDUSD": ("AUDUSD", "AUD/USD"),
    "USDCAD": ("USDCAD", "USD/CAD"),
    "USDCHF": ("USDCHF", "USD/CHF"),
    "EURGBP": ("EURGBP", "EUR/GBP"),
    "EURJPY": ("EURJPY", "EUR/JPY"),
    "GBPJPY": ("GBPJPY", "GBP/JPY"),
    "NZDUSD": ("NZDUSD", "NZD/USD"),
}

PERIOD_CONSTANTS: dict[str, str] = {
    "M1": "TIMEFRAME_M1",
    "M2": "TIMEFRAME_M2",
    "M3": "TIMEFRAME_M3",
    "M4": "TIMEFRAME_M4",
    "M5": "TIMEFRAME_M5",
    "M6": "TIMEFRAME_M6",
    "M10": "TIMEFRAME_M10",
    "M12": "TIMEFRAME_M12",
    "M15": "TIMEFRAME_M15",
    "M20": "TIMEFRAME_M20",
    "M30": "TIMEFRAME_M30",
    "H1": "TIMEFRAME_H1",
    "H2": "TIMEFRAME_H2",
    "H3": "TIMEFRAME_H3",
    "H4": "TIMEFRAME_H4",
    "H6": "TIMEFRAME_H6",
    "H8": "TIMEFRAME_H8",
    "H12": "TIMEFRAME_H12",
    "D1": "TIMEFRAME_D1",
    "W1": "TIMEFRAME_W1",
    "MN1": "TIMEFRAME_MN1",
}


class MT5AdapterError(RuntimeError):
    """Terminal, account, or broker response was not safe to use."""


@dataclass(frozen=True, slots=True)
class MT5Config:
    expected_server: str
    allowed_account_ids: frozenset[int] = frozenset()
    terminal_path: str | None = None
    max_quote_age: timedelta = timedelta(seconds=5)
    deviation_points: int = 10

    def __post_init__(self) -> None:
        if not self.expected_server.strip():
            raise ValueError("an expected demo server is required")
        if not self.allowed_account_ids or any(value <= 0 for value in self.allowed_account_ids):
            raise ValueError("at least one positive demo account id must be allow-listed")
        if self.max_quote_age <= timedelta(0):
            raise ValueError("max_quote_age must be positive")
        if self.deviation_points < 0:
            raise ValueError("deviation_points must be non-negative")


@dataclass(frozen=True, slots=True)
class MT5AccountStatus:
    login: int
    server: str
    currency: str
    balance: Decimal
    equity: Decimal
    is_demo: bool = True


# ---------------------------------------------------------------------------
# Broker-Agnostic Helpers
# ---------------------------------------------------------------------------


def _normalize_symbol_token(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", name).upper()


def resolve_broker_symbol(terminal: Any, canonical: str) -> str | None:
    """Resolve a canonical symbol (e.g. EURUSD, XAUUSD) on ANY MT5 broker.

    Handles exact names, common suffixes (.raw, z, m, .pro, .ecn, +, _i, .a,
    .c, #), and Gold aliases (XAUUSD / GOLD). Prefers full-trading symbols.
    """
    key = canonical.strip().upper()
    aliases = SYMBOL_ALIASES.get(key, (key,))
    trade_disabled = getattr(terminal, "SYMBOL_TRADE_MODE_DISABLED", 0)
    trade_closeonly = getattr(terminal, "SYMBOL_TRADE_MODE_CLOSEONLY", 3)
    trade_full = getattr(terminal, "SYMBOL_TRADE_MODE_FULL", 4)

    def _is_tradable(info: Any) -> bool:
        mode = getattr(info, "trade_mode", trade_full)
        return mode not in {trade_disabled, trade_closeonly}

    # 1. Fast direct check against exact aliases
    for alias in aliases:
        info = terminal.symbol_info(alias)
        if info is not None and _is_tradable(info):
            if terminal.symbol_select(alias, True):
                return str(getattr(info, "name", alias))

    # 2. Full broker catalog scan for suffixed/prefixed names
    all_symbols = terminal.symbols_get()
    if not all_symbols:
        return None

    normalized_aliases = tuple(_normalize_symbol_token(a) for a in aliases)
    candidates: list[tuple[int, int, str]] = []
    for item in all_symbols:
        raw_name = str(getattr(item, "name", ""))
        if not raw_name or not _is_tradable(item):
            continue
        token = _normalize_symbol_token(raw_name)
        for alias_idx, alias_tok in enumerate(normalized_aliases):
            if token == alias_tok:
                # Exact normalized match (e.g. EUR/USD or EURUSD)
                candidates.append((0, alias_idx, raw_name))
                break
            if token.startswith(alias_tok):
                suffix = raw_name[len(alias_tok) :]
                # Reject unrelated crosses/futures (e.g. XAUUSD_2026 or EURUSDX5)
                if len(suffix) <= 6 and not suffix[:1].isdigit():
                    is_full = getattr(item, "trade_mode", trade_full) == trade_full
                    full_priority = 1 if is_full else 2
                    candidates.append((full_priority, len(raw_name), raw_name))
                    break

    if not candidates:
        return None
    candidates.sort()
    chosen = candidates[0][2]
    if terminal.symbol_select(chosen, True):
        return chosen
    return None


def supported_filling_modes(terminal: Any, symbol_info: Any) -> tuple[int, ...]:
    """Return ordered MT5 ORDER_FILLING_* modes supported by this broker symbol."""
    flags = int(getattr(symbol_info, "filling_mode", 0))
    fok_flag = int(getattr(terminal, "SYMBOL_FILLING_FOK", 1))
    ioc_flag = int(getattr(terminal, "SYMBOL_FILLING_IOC", 2))
    order_fok = int(getattr(terminal, "ORDER_FILLING_FOK", 0))
    order_ioc = int(getattr(terminal, "ORDER_FILLING_IOC", 1))
    order_ret = int(getattr(terminal, "ORDER_FILLING_RETURN", 2))

    modes: list[int] = []
    if flags & ioc_flag:
        modes.append(order_ioc)
    if flags & fok_flag:
        modes.append(order_fok)
    # Always append RETURN as final fallback (exchange/ECN execution brokers)
    if order_ret not in modes:
        modes.append(order_ret)
    # If broker left flags == 0, try all three in standard order
    if flags == 0:
        return (order_ioc, order_fok, order_ret)
    return tuple(modes)


def normalize_volume(
    raw_volume: float, *, vol_min: float, vol_max: float, vol_step: float
) -> float:
    """Floor raw lot volume to broker step; return 0.0 if below broker minimum."""
    if vol_step <= 0 or vol_min <= 0 or vol_max < vol_min or not math.isfinite(raw_volume):
        return 0.0
    if raw_volume < vol_min:
        return 0.0
    capped = min(raw_volume, vol_max)
    steps = math.floor((capped + 1e-12) / vol_step)
    volume = steps * vol_step
    if volume < vol_min:
        return 0.0
    decimals = 0
    scaled = vol_step
    while decimals < 8 and abs(scaled - round(scaled)) > 1e-8:
        scaled *= 10.0
        decimals += 1
    return round(volume, decimals)


def calculate_broker_risk_volume(
    terminal: Any,
    *,
    broker_symbol: str,
    direction: Direction,
    entry: float,
    stop_loss: float,
    equity: float,
    risk_fraction: float,
    slippage_points: float = 2.0,
) -> tuple[float, float]:
    """Compute exact risk-sized lot volume on ANY MT5 broker & ANY account currency.

    Returns (normalized_volume, modeled_loss_in_account_currency).
    Uses MT5's native `order_calc_profit` first (handles currency conversion
    automatically), falling back to `trade_tick_value_loss` / `trade_tick_value`.
    """
    info = terminal.symbol_info(broker_symbol)
    if info is None or equity <= 0 or risk_fraction <= 0:
        return 0.0, 0.0

    risk_budget = equity * risk_fraction
    point = float(getattr(info, "point", 0.0))
    order_type = (
        getattr(terminal, "ORDER_TYPE_BUY", 0)
        if direction == Direction.BULLISH
        else getattr(terminal, "ORDER_TYPE_SELL", 1)
    )
    adverse_stop = (
        stop_loss - slippage_points * point
        if direction == Direction.BULLISH
        else stop_loss + slippage_points * point
    )

    loss_per_lot = 0.0
    calc_profit = getattr(terminal, "order_calc_profit", None)
    if callable(calc_profit):
        try:
            calc = calc_profit(order_type, broker_symbol, 1.0, entry, adverse_stop)
            if calc is not None and math.isfinite(float(calc)) and float(calc) != 0.0:
                loss_per_lot = abs(float(calc))
        except Exception:
            loss_per_lot = 0.0

    if loss_per_lot <= 0.0:
        tick_size = float(getattr(info, "trade_tick_size", 0.0))
        tick_value = float(
            getattr(info, "trade_tick_value_loss", 0.0) or getattr(info, "trade_tick_value", 0.0)
        )
        if tick_size <= 0.0 or tick_value <= 0.0:
            return 0.0, 0.0
        ticks = abs(entry - adverse_stop) / tick_size
        loss_per_lot = ticks * tick_value

    if loss_per_lot <= 0.0 or not math.isfinite(loss_per_lot):
        return 0.0, 0.0

    raw_vol = risk_budget / loss_per_lot

    # Margin / leverage safety cap: never let a tight stop consume > 25% of equity in margin
    calc_margin = getattr(terminal, "order_calc_margin", None)
    if callable(calc_margin):
        try:
            margin_per_lot = calc_margin(order_type, broker_symbol, 1.0, entry)
            if (
                margin_per_lot is not None
                and math.isfinite(float(margin_per_lot))
                and float(margin_per_lot) > 0.0
            ):
                max_margin_vol = (equity * 0.25) / float(margin_per_lot)
                raw_vol = min(raw_vol, max_margin_vol)
        except Exception:
            pass

    vol = normalize_volume(
        raw_vol,
        vol_min=float(getattr(info, "volume_min", 0.0)),
        vol_max=float(getattr(info, "volume_max", 0.0)),
        vol_step=float(getattr(info, "volume_step", 0.0)),
    )
    if vol <= 0.0:
        return 0.0, 0.0
    return vol, vol * loss_per_lot


def clamp_stops_for_broker(
    *,
    direction: Direction,
    entry: float,
    stop_loss: float,
    take_profit: float,
    point: float,
    digits: int,
    stops_level_points: int,
    spread: float = 0.0,
) -> tuple[float, float]:
    """Ensure SL and TP satisfy broker minimum stop distance and price rounding."""
    min_dist = max(stops_level_points * point, point * 5.0) + max(spread, 0.0)
    if direction == Direction.BULLISH:
        sl = min(stop_loss, entry - min_dist)
        tp = max(take_profit, entry + min_dist)
    else:
        sl = max(stop_loss, entry + min_dist)
        tp = min(take_profit, entry - min_dist)
    return round(sl, digits), round(tp, digits)


# ---------------------------------------------------------------------------
# Strict Demo Adapter (preserved for existing platform contracts & unit tests)
# ---------------------------------------------------------------------------


class MT5DemoAdapter:
    """Read market data and optionally route pre-approved proposals to a demo.

    The caller must still perform strategy, risk, and approval checks. No live
    accounts are accepted, and this adapter is deliberately not wired into the
    dashboard command path.
    """

    def __init__(self, config: MT5Config, terminal: Any | None = None) -> None:
        self.config = config
        self._terminal = terminal

    @property
    def terminal(self) -> Any:
        if self._terminal is None:
            try:
                self._terminal = importlib.import_module("MetaTrader5")
            except ImportError as exc:
                raise MT5AdapterError(
                    "MetaTrader5 Python package is optional and available on Windows only"
                ) from exc
        return self._terminal

    def connect(self) -> MT5AccountStatus:
        terminal = self.terminal
        initialized = (
            terminal.initialize(path=self.config.terminal_path)
            if self.config.terminal_path
            else terminal.initialize()
        )
        if not initialized:
            raise MT5AdapterError(f"MT5 initialize failed: {terminal.last_error()}")
        try:
            return self.account_status()
        except Exception:
            terminal.shutdown()
            raise

    def disconnect(self) -> None:
        self.terminal.shutdown()

    def account_status(self) -> MT5AccountStatus:
        terminal = self.terminal
        info = terminal.terminal_info()
        account = terminal.account_info()
        if info is None or account is None:
            raise MT5AdapterError("terminal or account information is unavailable")
        if not info.connected:
            raise MT5AdapterError("terminal is disconnected")
        if account.trade_mode != terminal.ACCOUNT_TRADE_MODE_DEMO:
            raise MT5AdapterError("only MT5 demo accounts are permitted")
        if account.server != self.config.expected_server:
            raise MT5AdapterError("connected account server does not match configured demo server")
        if self.config.allowed_account_ids and account.login not in self.config.allowed_account_ids:
            raise MT5AdapterError("connected demo account is not allow-listed")
        return MT5AccountStatus(
            login=int(account.login),
            server=str(account.server),
            currency=str(account.currency),
            balance=Decimal(str(account.balance)),
            equity=Decimal(str(account.equity)),
            is_demo=True,
        )

    def get_quote(self, broker_symbol: str) -> Quote:
        if not self.terminal.symbol_select(broker_symbol, True):
            raise MT5AdapterError(f"broker symbol is unavailable: {broker_symbol}")
        tick = self.terminal.symbol_info_tick(broker_symbol)
        if tick is None:
            raise MT5AdapterError(f"no quote available for {broker_symbol}")
        timestamp = datetime.fromtimestamp(tick.time_msc / 1000, tz=UTC)
        quote = Quote(
            symbol=broker_symbol,
            bid=float(tick.bid),
            ask=float(tick.ask),
            observed_at=timestamp,
            source="mt5-demo",
        )
        require_fresh_quote(quote, now=datetime.now(UTC), max_age=self.config.max_quote_age)
        return quote

    def get_bars(self, broker_symbol: str, timeframe: str, *, limit: int) -> tuple[MarketBar, ...]:
        """Read completed OHLC bars; MT5's current, still-forming bar is excluded."""
        if limit < 1 or limit > 10_000:
            raise ValueError("bar limit must be between 1 and 10000")
        constant = PERIOD_CONSTANTS.get(timeframe.upper())
        if constant is None or not hasattr(self.terminal, constant):
            raise ValueError(f"unsupported MT5 timeframe: {timeframe}")
        if not self.terminal.symbol_select(broker_symbol, True):
            raise MT5AdapterError(f"broker symbol is unavailable: {broker_symbol}")
        rates = self.terminal.copy_rates_from_pos(
            broker_symbol, getattr(self.terminal, constant), 1, limit
        )
        if rates is None:
            detail = self.terminal.last_error()
            raise MT5AdapterError(f"MT5 bars unavailable for {broker_symbol} {timeframe}: {detail}")
        result = []
        for rate in rates:
            stamp = datetime.fromtimestamp(int(rate["time"]), tz=UTC)
            result.append(
                MarketBar(
                    symbol=broker_symbol,
                    timeframe=timeframe.upper(),
                    opened_at=stamp,
                    candle=Candle(
                        float(rate["open"]),
                        float(rate["high"]),
                        float(rate["low"]),
                        float(rate["close"]),
                    ),
                    volume=float(rate["tick_volume"]),
                    source="mt5-demo",
                )
            )
        return tuple(result)

    def list_external_positions(
        self, *, account_id: str, symbol_id_by_broker_symbol: dict[str, str]
    ) -> tuple[ExternalPosition, ...]:
        """Return a demo-account position snapshot for the shared reconciler."""
        account = self.account_status()
        if not account_id.strip():
            raise MT5AdapterError("persisted account id must not be blank")
        positions = self.terminal.positions_get()
        if positions is None:
            raise MT5AdapterError("MT5 open-position snapshot is unavailable")
        observed: list[ExternalPosition] = []
        for position in positions:
            symbol_id = symbol_id_by_broker_symbol.get(str(position.symbol))
            if symbol_id is None:
                raise MT5AdapterError(f"no canonical symbol mapping for {position.symbol}")
            if position.type == self.terminal.POSITION_TYPE_BUY:
                direction = "long"
            elif position.type == self.terminal.POSITION_TYPE_SELL:
                direction = "short"
            else:
                raise MT5AdapterError(f"unsupported MT5 position type: {position.type}")
            observed.append(
                ExternalPosition(
                    account_id=account_id,
                    symbol_id=symbol_id,
                    broker_ticket=str(position.ticket),
                    direction=direction,
                    volume=Decimal(str(position.volume)),
                    entry_price=Decimal(str(position.price_open)),
                    stop_loss=Decimal(str(position.sl)) if position.sl else None,
                    take_profit=Decimal(str(position.tp)) if position.tp else None,
                    opened_at=datetime.fromtimestamp(position.time, tz=UTC),
                )
            )
        if len({item.broker_ticket for item in observed}) != len(observed):
            raise MT5AdapterError("MT5 position snapshot contains duplicate tickets")
        if str(account.login) not in {str(value) for value in self.config.allowed_account_ids}:
            raise MT5AdapterError("position snapshot account no longer matches the allow-list")
        return tuple(observed)

    def place_demo_market_order(
        self,
        proposal: TradeProposal,
        broker_symbol: str,
        volume: Decimal,
        *,
        maximum_loss_cash: Decimal | None = None,
    ) -> Any:
        """Send a market order only after demo/account/fresh-quote checks."""
        terminal = self.terminal
        self.account_status()
        info = terminal.terminal_info()
        account = terminal.account_info()
        if info is None or account is None or not info.trade_allowed:
            raise MT5AdapterError("terminal trading is disabled")
        if not getattr(account, "trade_allowed", False) or not getattr(
            account, "trade_expert", False
        ):
            raise MT5AdapterError("account does not permit expert trading")
        if not volume.is_finite() or volume <= 0:
            raise MT5AdapterError("order volume must be finite and positive")
        if not terminal.symbol_select(broker_symbol, True):
            raise MT5AdapterError(f"broker symbol is unavailable: {broker_symbol}")
        symbol = terminal.symbol_info(broker_symbol)
        if symbol is None or symbol.trade_mode == terminal.SYMBOL_TRADE_MODE_DISABLED:
            raise MT5AdapterError(f"broker symbol is not enabled for trading: {broker_symbol}")
        is_buy = proposal.direction.value in {"bullish", "long"}
        trade_mode = symbol.trade_mode
        if (
            trade_mode == terminal.SYMBOL_TRADE_MODE_CLOSEONLY
            or (trade_mode == terminal.SYMBOL_TRADE_MODE_LONGONLY and not is_buy)
            or (trade_mode == terminal.SYMBOL_TRADE_MODE_SHORTONLY and is_buy)
        ):
            raise MT5AdapterError("broker symbol does not permit the proposal direction")
        step = Decimal(str(symbol.volume_step))
        minimum = Decimal(str(symbol.volume_min))
        maximum = Decimal(str(symbol.volume_max))
        if step <= 0 or minimum <= 0 or maximum < minimum:
            raise MT5AdapterError("broker volume rules are invalid")
        if volume < minimum or volume > maximum or (volume - minimum) % step != 0:
            raise MT5AdapterError("order volume violates broker minimum, maximum, or step")
        quote = self.get_quote(broker_symbol)
        now = datetime.now(UTC)
        if proposal.expires_at <= now or proposal.generated_at > now:
            raise MT5AdapterError("proposal is expired or has a future generation time")
        executable = Decimal(str(quote.ask if is_buy else quote.bid))
        stop = proposal.stop_loss
        target = proposal.take_profit
        if not ((stop < executable < target) if is_buy else (target < executable < stop)):
            raise MT5AdapterError("current quote has crossed the proposal stop or target")
        digits = int(getattr(symbol, "digits", 5))
        if maximum_loss_cash is not None:
            tick_size = Decimal(str(getattr(symbol, "trade_tick_size", 0)))
            tick_value = Decimal(str(getattr(symbol, "trade_tick_value", 0)))
            if tick_size <= 0 or tick_value <= 0:
                raise MT5AdapterError("broker tick size or value is invalid")
            modeled_risk = (
                (abs(executable - stop) / tick_size) + Decimal("2")
            ) * tick_value * volume
            if not maximum_loss_cash.is_finite() or maximum_loss_cash <= 0:
                raise MT5AdapterError("approved maximum loss must be finite and positive")
            if modeled_risk > maximum_loss_cash:
                raise MT5AdapterError("current quote would exceed the risk-approved loss amount")
            point = Decimal(str(getattr(symbol, "point", 0)))
            stops_level = Decimal(str(getattr(symbol, "trade_stops_level", 0)))
            if point <= 0:
                raise MT5AdapterError("broker price point is invalid")
            if stops_level > 0 and min(abs(executable - stop), abs(target - executable)) < (
                point * stops_level
            ):
                raise MT5AdapterError("proposal stop or target violates broker minimum distance")
        client_tag = "J" + hashlib.sha256(proposal.signal_id.encode()).hexdigest()[:10]
        positions = terminal.positions_get()
        orders = terminal.orders_get()
        for item in (*tuple(positions or ()), *tuple(orders or ())):
            if getattr(item, "comment", "") == client_tag:
                raise MT5AdapterError("signal already has a broker position or pending order")
        history = terminal.history_orders_get(proposal.generated_at.astimezone(UTC), now)
        if history is None:
            raise MT5AdapterError(
                "broker order history is unavailable; refusing uncertain duplicate"
            )
        if any(getattr(item, "comment", "") == client_tag for item in history):
            raise MT5AdapterError("signal already exists in broker order history")
        order_type = terminal.ORDER_TYPE_BUY if is_buy else terminal.ORDER_TYPE_SELL
        filling_flags = int(symbol.filling_mode)
        if filling_flags & terminal.SYMBOL_FILLING_IOC:
            filling = terminal.ORDER_FILLING_IOC
        elif filling_flags & terminal.SYMBOL_FILLING_FOK:
            filling = terminal.ORDER_FILLING_FOK
        else:
            raise MT5AdapterError("broker symbol has no supported IOC/FOK filling mode")
        request = {
            "action": terminal.TRADE_ACTION_DEAL,
            "symbol": broker_symbol,
            "volume": float(volume),
            "type": order_type,
            "price": quote.ask if is_buy else quote.bid,
            "sl": round(float(proposal.stop_loss), digits),
            "tp": round(float(proposal.take_profit), digits),
            "deviation": self.config.deviation_points,
            "type_time": terminal.ORDER_TIME_GTC,
            "type_filling": filling,
            "comment": client_tag,
        }
        result = terminal.order_send(request)
        if result is None:
            raise MT5AdapterError(f"MT5 order_send returned no result: {terminal.last_error()}")
        if result.retcode not in {
            terminal.TRADE_RETCODE_DONE,
            getattr(terminal, "TRADE_RETCODE_DONE_PARTIAL", -1),
        }:
            raise MT5AdapterError(f"MT5 rejected order with retcode {result.retcode}")
        return result


# ---------------------------------------------------------------------------
# Universal Broker-Agnostic MT5 Client (Any Broker Inside MT5)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class UniversalMT5Config:
    """Configuration for the broker-agnostic MT5 client.

    Leave `server_filter` empty and `allowed_account_ids` empty to work with
    ANY logged-in MT5 broker automatically. `allow_live` defaults to False so
    it runs safely on demo accounts until explicitly opted in.
    """

    terminal_path: str | None = None
    allow_live: bool = False
    server_filter: str = ""
    allowed_account_ids: frozenset[int] = frozenset()
    magic_number: int = 26092902
    deviation_points: int = 25
    max_quote_age_seconds: float = 90.0
    order_retries: int = 3


class UniversalMT5Client:
    """Broker-agnostic MT5 execution, market data, and position-lifecycle client."""

    def __init__(self, config: UniversalMT5Config, terminal: Any | None = None) -> None:
        self.config = config
        self._terminal = terminal
        self._server_offset_seconds: float | None = None

    @property
    def terminal(self) -> Any:
        if self._terminal is None:
            try:
                self._terminal = importlib.import_module("MetaTrader5")
            except ImportError as exc:
                raise MT5AdapterError(
                    "MetaTrader5 Python package is required on Windows (pip install MetaTrader5)"
                ) from exc
        return self._terminal

    def connect(self) -> MT5AccountStatus:
        terminal = self.terminal
        initialized = (
            terminal.initialize(path=self.config.terminal_path)
            if self.config.terminal_path
            else terminal.initialize()
        )
        if not initialized:
            raise MT5AdapterError(f"MT5 initialize failed: {terminal.last_error()}")
        try:
            return self.account_status()
        except Exception:
            terminal.shutdown()
            raise

    def disconnect(self) -> None:
        self.terminal.shutdown()

    def account_status(self) -> MT5AccountStatus:
        terminal = self.terminal
        info = terminal.terminal_info()
        account = terminal.account_info()
        if info is None or account is None:
            raise MT5AdapterError("MT5 terminal or account info unavailable")
        if not info.connected:
            raise MT5AdapterError("MT5 terminal is disconnected from broker server")
        demo_mode = getattr(terminal, "ACCOUNT_TRADE_MODE_DEMO", 0)
        is_demo = int(account.trade_mode) == demo_mode
        if not is_demo and not self.config.allow_live:
            raise MT5AdapterError(
                "connected account is REAL/LIVE; pass --allow-live or allow_live=True to trade live"
            )
        if self.config.server_filter and self.config.server_filter.lower() not in str(
            account.server
        ).lower():
            raise MT5AdapterError(
                f"broker server '{account.server}' does not match '{self.config.server_filter}'"
            )
        if (
            self.config.allowed_account_ids
            and int(account.login) not in self.config.allowed_account_ids
        ):
            raise MT5AdapterError(f"account {account.login} is not in allowed_account_ids")
        return MT5AccountStatus(
            login=int(account.login),
            server=str(account.server),
            currency=str(account.currency),
            balance=Decimal(str(account.balance)),
            equity=Decimal(str(account.equity)),
            is_demo=is_demo,
        )

    def discover_symbols(self, canonical_symbols: Sequence[str]) -> dict[str, str]:
        """Auto-discover broker-specific symbols on ANY MT5 broker."""
        resolved: dict[str, str] = {}
        for canonical in canonical_symbols:
            key = canonical.strip().upper()
            if not key:
                continue
            broker_name = resolve_broker_symbol(self.terminal, key)
            if broker_name is not None:
                resolved[key] = broker_name
            else:
                LOG.warning("Symbol %s not found on connected broker; skipping", key)
        return resolved

    def _calibrate_server_offset(self, tick_time_seconds: float, local_utc_seconds: float) -> float:
        """Estimate broker server timezone offset rounded to nearest 15 minutes."""
        raw_offset = tick_time_seconds - local_utc_seconds
        # MT5 brokers run server clocks at UTC+0, UTC+2, UTC+3, UTC-5, etc.
        rounded = round(raw_offset / 900.0) * 900.0
        if (
            self._server_offset_seconds is None
            or abs(rounded - self._server_offset_seconds) >= 900.0
        ):
            self._server_offset_seconds = rounded
        return self._server_offset_seconds

    def get_live_quote(self, broker_symbol: str) -> Quote:
        """Fetch latest bid/ask with broker server-clock offset calibration."""
        if not self.terminal.symbol_select(broker_symbol, True):
            raise MT5AdapterError(f"broker symbol unavailable: {broker_symbol}")
        tick = self.terminal.symbol_info_tick(broker_symbol)
        if tick is None or float(tick.bid) <= 0 or float(tick.ask) <= 0:
            raise MT5AdapterError(f"no valid quote for {broker_symbol}")
        now_utc = datetime.now(UTC)
        tick_sec = float(getattr(tick, "time_msc", 0)) / 1000.0
        if tick_sec <= 0:
            tick_sec = float(getattr(tick, "time", 0))
        offset = self._calibrate_server_offset(tick_sec, now_utc.timestamp())
        estimated_utc = datetime.fromtimestamp(tick_sec - offset, tz=UTC)
        age = (now_utc - estimated_utc).total_seconds()
        if age > self.config.max_quote_age_seconds:
            raise MT5AdapterError(
                f"stale quote for {broker_symbol}: age {age:.1f}s "
                f"exceeds {self.config.max_quote_age_seconds}s"
            )
        return Quote(
            symbol=broker_symbol,
            bid=float(tick.bid),
            ask=float(tick.ask),
            observed_at=min(estimated_utc, now_utc),
            source="mt5-universal",
        )

    def get_bars(
        self,
        broker_symbol: str,
        timeframe: str,
        *,
        limit: int,
        include_forming: bool = False,
    ) -> tuple[MarketBar, ...]:
        """Read OHLC bars from MT5 (position 1 = completed bars by default)."""
        constant = PERIOD_CONSTANTS.get(timeframe.upper())
        if constant is None or not hasattr(self.terminal, constant):
            raise ValueError(f"unsupported timeframe: {timeframe}")
        if not self.terminal.symbol_select(broker_symbol, True):
            raise MT5AdapterError(f"broker symbol unavailable: {broker_symbol}")
        start_pos = 0 if include_forming else 1
        rates = self.terminal.copy_rates_from_pos(
            broker_symbol, getattr(self.terminal, constant), start_pos, limit
        )
        if rates is None:
            err = self.terminal.last_error()
            raise MT5AdapterError(
                f"MT5 bars unavailable for {broker_symbol} {timeframe}: {err}"
            )
        bars: list[MarketBar] = []
        offset = self._server_offset_seconds or 0.0
        for rate in rates:
            ts = int(rate["time"]) - int(offset)
            bars.append(
                MarketBar(
                    symbol=broker_symbol,
                    timeframe=timeframe.upper(),
                    opened_at=datetime.fromtimestamp(ts, tz=UTC),
                    candle=Candle(
                        float(rate["open"]),
                        float(rate["high"]),
                        float(rate["low"]),
                        float(rate["close"]),
                    ),
                    volume=float(rate["tick_volume"]),
                    source="mt5-universal",
                )
            )
        return tuple(bars)

    def get_managed_positions(
        self,
        *,
        canonical_by_broker: dict[str, str],
        only_own_magic: bool = True,
    ) -> tuple[ManagedPosition, ...]:
        """Return currently open positions formatted for ActiveTradeManager."""
        raw = self.terminal.positions_get()
        if raw is None:
            raise MT5AdapterError("MT5 positions_get() returned None")
        buy_type = getattr(self.terminal, "POSITION_TYPE_BUY", 0)
        offset = self._server_offset_seconds or 0.0
        managed: list[ManagedPosition] = []
        for pos in raw:
            if only_own_magic and int(getattr(pos, "magic", 0)) != self.config.magic_number:
                continue
            broker_sym = str(pos.symbol)
            canonical = canonical_by_broker.get(broker_sym, broker_sym)
            info = self.terminal.symbol_info(broker_sym)
            tick = self.terminal.symbol_info_tick(broker_sym)
            if info is None or tick is None:
                continue
            direction = Direction.BULLISH if int(pos.type) == buy_type else Direction.BEARISH
            opened_ts = int(getattr(pos, "time", 0)) - int(offset)
            managed.append(
                ManagedPosition(
                    ticket=int(pos.ticket),
                    canonical_symbol=canonical,
                    broker_symbol=broker_sym,
                    direction=direction,
                    volume=float(pos.volume),
                    entry_price=float(pos.price_open),
                    current_sl=float(getattr(pos, "sl", 0.0) or 0.0),
                    current_tp=float(getattr(pos, "tp", 0.0) or 0.0),
                    bid=float(tick.bid),
                    ask=float(tick.ask),
                    opened_at=datetime.fromtimestamp(opened_ts, tz=UTC),
                    digits=int(getattr(info, "digits", 5)),
                    point=float(getattr(info, "point", 0.00001)),
                    volume_min=float(getattr(info, "volume_min", 0.01)),
                    volume_step=float(getattr(info, "volume_step", 0.01)),
                    stops_level_points=int(getattr(info, "trade_stops_level", 0) or 0),
                    freeze_level_points=int(getattr(info, "trade_freeze_level", 0) or 0),
                )
            )
        return tuple(managed)

    def _send_with_fill_fallback(
        self,
        request: dict[str, Any],
        symbol_info: Any,
        *,
        is_deal: bool = True,
    ) -> Any:
        """Send an MT5 order request with filling-mode fallback & transient retries."""
        terminal = self.terminal
        done_codes = {
            int(getattr(terminal, "TRADE_RETCODE_DONE", 10009)),
            int(getattr(terminal, "TRADE_RETCODE_DONE_PARTIAL", 10010)),
            int(getattr(terminal, "TRADE_RETCODE_PLACED", 10008)),
        }
        invalid_fill = int(getattr(terminal, "TRADE_RETCODE_INVALID_FILL", 10030))
        retryable_codes = {
            int(getattr(terminal, "TRADE_RETCODE_REQUOTE", 10004)),
            int(getattr(terminal, "TRADE_RETCODE_PRICE_CHANGED", 10020)),
            int(getattr(terminal, "TRADE_RETCODE_PRICE_OFF", 10021)),
            int(getattr(terminal, "TRADE_RETCODE_TIMEOUT", 10012)),
            int(getattr(terminal, "TRADE_RETCODE_CONNECTION", 10031)),
        }

        fill_modes = supported_filling_modes(terminal, symbol_info) if is_deal else (0,)
        last_result: Any = None
        for attempt in range(max(1, self.config.order_retries)):
            for fill in fill_modes:
                req = dict(request)
                if is_deal:
                    req["type_filling"] = fill
                res = terminal.order_send(req)
                last_result = res
                if res is None:
                    continue
                code = int(getattr(res, "retcode", -1))
                if code in done_codes:
                    return res
                if is_deal and code == invalid_fill:
                    continue  # Try next supported filling mode immediately
                if code in retryable_codes:
                    break  # Refresh price on next attempt
                raise MT5AdapterError(
                    f"MT5 rejected order (retcode={code}, comment={getattr(res, 'comment', '')})"
                )
            if attempt + 1 < self.config.order_retries:
                time.sleep(0.25)
                if is_deal and "symbol" in request:
                    tick = terminal.symbol_info_tick(request["symbol"])
                    if tick is not None:
                        buy_type = int(getattr(terminal, "ORDER_TYPE_BUY", 0))
                        request["price"] = (
                            float(tick.ask) if request.get("type") == buy_type else float(tick.bid)
                        )
        code = int(getattr(last_result, "retcode", -1)) if last_result is not None else -1
        raise MT5AdapterError(
            f"MT5 order failed after retries (retcode={code}, last_error={terminal.last_error()})"
        )

    def open_position(
        self,
        *,
        broker_symbol: str,
        direction: Direction,
        volume: float,
        stop_loss: float,
        take_profit: float,
        comment: str = "Jervis MTF",
    ) -> Any:
        """Open a market position with broker-validated SL, TP, and filling mode."""
        terminal = self.terminal
        self.account_status()
        info_term = terminal.terminal_info()
        acct = terminal.account_info()
        if info_term is None or not getattr(info_term, "trade_allowed", False):
            raise MT5AdapterError("MT5 Algo Trading is disabled on toolbar")
        if acct is None or not getattr(acct, "trade_allowed", False):
            raise MT5AdapterError("Broker account does not permit automated trading")
        sym_info = terminal.symbol_info(broker_symbol)
        if sym_info is None:
            raise MT5AdapterError(f"symbol info unavailable for {broker_symbol}")
        tick = terminal.symbol_info_tick(broker_symbol)
        if tick is None:
            raise MT5AdapterError(f"tick unavailable for {broker_symbol}")

        digits = int(getattr(sym_info, "digits", 5))
        point = float(getattr(sym_info, "point", 0.00001))
        stops_lvl = int(getattr(sym_info, "trade_stops_level", 0) or 0)
        is_buy = direction == Direction.BULLISH
        price = float(tick.ask if is_buy else tick.bid)
        spread = float(tick.ask - tick.bid)
        safe_sl, safe_tp = clamp_stops_for_broker(
            direction=direction,
            entry=price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            point=point,
            digits=digits,
            stops_level_points=stops_lvl,
            spread=spread,
        )
        request: dict[str, Any] = {
            "action": getattr(terminal, "TRADE_ACTION_DEAL", 1),
            "symbol": broker_symbol,
            "volume": float(volume),
            "type": (
                getattr(terminal, "ORDER_TYPE_BUY", 0)
                if is_buy
                else getattr(terminal, "ORDER_TYPE_SELL", 1)
            ),
            "price": price,
            "sl": safe_sl,
            "tp": safe_tp,
            "deviation": self.config.deviation_points,
            "magic": self.config.magic_number,
            "comment": comment[:31],
            "type_time": getattr(terminal, "ORDER_TIME_GTC", 0),
        }
        return self._send_with_fill_fallback(request, sym_info, is_deal=True)

    def modify_position_sl_tp(
        self,
        *,
        ticket: int,
        broker_symbol: str,
        stop_loss: float,
        take_profit: float,
    ) -> Any:
        """Modify SL and TP of an open position safely."""
        terminal = self.terminal
        sym_info = terminal.symbol_info(broker_symbol)
        if sym_info is None:
            raise MT5AdapterError(f"symbol info unavailable for {broker_symbol}")
        digits = int(getattr(sym_info, "digits", 5))
        request: dict[str, Any] = {
            "action": getattr(terminal, "TRADE_ACTION_SLTP", 6),
            "position": int(ticket),
            "symbol": broker_symbol,
            "sl": round(float(stop_loss), digits) if stop_loss > 0 else 0.0,
            "tp": round(float(take_profit), digits) if take_profit > 0 else 0.0,
            "magic": self.config.magic_number,
        }
        return self._send_with_fill_fallback(request, sym_info, is_deal=False)

    def close_position(
        self,
        *,
        ticket: int,
        broker_symbol: str,
        direction: Direction,
        volume: float,
        comment: str = "Jervis Close",
    ) -> Any:
        """Close full or partial volume of an open position at market."""
        terminal = self.terminal
        sym_info = terminal.symbol_info(broker_symbol)
        tick = terminal.symbol_info_tick(broker_symbol)
        if sym_info is None or tick is None:
            raise MT5AdapterError(f"symbol/tick unavailable to close {broker_symbol}")
        # Closing a BUY sends a SELL at Bid; closing a SELL sends a BUY at Ask
        close_is_sell = direction == Direction.BULLISH
        order_type = (
            getattr(terminal, "ORDER_TYPE_SELL", 1)
            if close_is_sell
            else getattr(terminal, "ORDER_TYPE_BUY", 0)
        )
        price = float(tick.bid if close_is_sell else tick.ask)
        request: dict[str, Any] = {
            "action": getattr(terminal, "TRADE_ACTION_DEAL", 1),
            "position": int(ticket),
            "symbol": broker_symbol,
            "volume": float(volume),
            "type": order_type,
            "price": price,
            "deviation": self.config.deviation_points,
            "magic": self.config.magic_number,
            "comment": comment[:31],
            "type_time": getattr(terminal, "ORDER_TIME_GTC", 0),
        }
        return self._send_with_fill_fallback(request, sym_info, is_deal=True)

    def closed_pnl_since(self, since_utc: datetime, until_utc: datetime) -> float:
        """Sum realized trading PnL (profit + swap + commission + fee) over window."""
        terminal = self.terminal
        offset = timedelta(seconds=self._server_offset_seconds or 0.0)
        deals = terminal.history_deals_get(since_utc + offset, until_utc + offset)
        if deals is None:
            return 0.0
        buy_deal = int(getattr(terminal, "DEAL_TYPE_BUY", 0))
        sell_deal = int(getattr(terminal, "DEAL_TYPE_SELL", 1))
        total = 0.0
        for deal in deals:
            if int(getattr(deal, "type", -1)) in {buy_deal, sell_deal}:
                total += (
                    float(getattr(deal, "profit", 0.0))
                    + float(getattr(deal, "swap", 0.0))
                    + float(getattr(deal, "commission", 0.0))
                    + float(getattr(deal, "fee", 0.0))
                )
        return total

    def last_loss_closed_within(
        self, broker_symbol: str, *, now_utc: datetime, cooldown_minutes: int = 15
    ) -> bool:
        """Return True if a deal on `broker_symbol` closed at a net loss within cooldown."""
        if cooldown_minutes <= 0:
            return False
        terminal = self.terminal
        offset = timedelta(seconds=self._server_offset_seconds or 0.0)
        since = now_utc - timedelta(minutes=cooldown_minutes)
        deals = terminal.history_deals_get(since + offset, now_utc + offset)
        if not deals:
            return False
        deal_out = int(getattr(terminal, "DEAL_ENTRY_OUT", 1))
        for deal in deals:
            if str(getattr(deal, "symbol", "")) != broker_symbol:
                continue
            entry_kind = int(getattr(deal, "entry", deal_out))
            if entry_kind != deal_out:
                continue
            net = (
                float(getattr(deal, "profit", 0.0))
                + float(getattr(deal, "swap", 0.0))
                + float(getattr(deal, "commission", 0.0))
                + float(getattr(deal, "fee", 0.0))
            )
            if net < 0.0:
                return True
        return False


def config_from_environment() -> MT5Config:
    """Build strict demo-only configuration from non-secret environment variables."""
    import os

    account_ids = frozenset(
        int(item.strip())
        for item in os.environ.get("TRADING_PLATFORM_MT5_DEMO_ACCOUNT_IDS", "").split(",")
        if item.strip()
    )
    server = os.environ.get("TRADING_PLATFORM_MT5_DEMO_SERVER", "")
    if not server.strip():
        raise MT5AdapterError("TRADING_PLATFORM_MT5_DEMO_SERVER must name the demo server")
    try:
        max_quote_age_seconds = float(
            os.environ.get("TRADING_PLATFORM_MT5_MAX_QUOTE_AGE_SECONDS", "5")
        )
    except ValueError as exc:
        raise MT5AdapterError("MT5 maximum quote age must be a number from 0 to 60") from exc
    if not math.isfinite(max_quote_age_seconds) or not 0 < max_quote_age_seconds <= 60:
        raise MT5AdapterError("MT5 maximum quote age must be greater than 0 and at most 60")
    return MT5Config(
        expected_server=server,
        allowed_account_ids=account_ids,
        terminal_path=os.environ.get("TRADING_PLATFORM_MT5_TERMINAL_PATH") or None,
        max_quote_age=timedelta(seconds=max_quote_age_seconds),
    )
