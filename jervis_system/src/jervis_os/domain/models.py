"""Canonical multi-asset data models for the Jervis Autonomous Trading System.

Designed for Forex (Phase 1 primary), Metals, and Indices today, while natively
supporting Crypto (spot/perp) and Equities without schema or risk-engine rewrites.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class AssetClass(StrEnum):
    FOREX = "forex"
    METALS = "metals"
    INDICES = "indices"
    CRYPTO_SPOT = "crypto_spot"
    CRYPTO_PERP = "crypto_perp"
    EQUITIES = "equities"


class Direction(StrEnum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def sign(self) -> float:
        return 1.0 if self is Direction.BUY else -1.0


class SystemMode(StrEnum):
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    HALTED_RISK = "HALTED_RISK"
    EMERGENCY_FLATTEN = "EMERGENCY_FLATTEN"


class HaltReason(StrEnum):
    """Typed cause of a halt/pause so Autopilot knows what may safely auto-resume vs what is locked."""

    NONE = "NONE"
    DAILY_LOSS = "DAILY_LOSS"
    WEEKLY_LOSS = "WEEKLY_LOSS"
    MAX_DRAWDOWN = "MAX_DRAWDOWN"
    PROP_FLOOR = "PROP_FLOOR"
    PROP_CONSISTENCY = "PROP_CONSISTENCY"
    WATCHDOG_FAIL_SAFE = "WATCHDOG_FAIL_SAFE"
    OPERATOR_PAUSE = "OPERATOR_PAUSE"
    OPERATOR_KILL = "OPERATOR_KILL"


class VenueMode(StrEnum):
    SANDBOX = "sandbox"
    MT5_READONLY = "mt5_readonly"
    MT5_ARMED = "mt5_armed"


class BridgeIsolationMode(StrEnum):
    ISOLATED_SANDBOX = "isolated_sandbox"
    LIVE_MT5_COMMON = "live_mt5_common"


class DrawdownMode(StrEnum):
    PEAK_EQUITY = "peak_equity"
    TRAILING_PROP = "trailing_prop"


class RiskDecisionAction(StrEnum):
    APPROVE = "APPROVE"
    APPROVE_REDUCED = "APPROVE_REDUCED"
    REJECT = "REJECT"


class ScannerAction(StrEnum):
    SIGNAL = "SIGNAL"
    SKIP = "SKIP"
    BLOCKED_BY_GOVERNOR = "BLOCKED_BY_GOVERNOR"
    EXECUTED = "EXECUTED"
    ERROR = "ERROR"


class AlertSeverity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


@dataclass(frozen=True, slots=True)
class ExposureLeg:
    """Directional factor leg for portfolio correlation and currency decomposition.

    Example: BUY EURUSD -> ExposureLeg('EUR', +1.0), ExposureLeg('USD', -1.0).
    """

    factor: str
    weight: float  # +1.0 for long base, -1.0 for short quote, or beta weight
    kind: str = "currency"  # "currency" | "cluster" | "sector" | "asset"

    def to_dict(self) -> dict[str, Any]:
        return {"factor": self.factor, "weight": self.weight, "kind": self.kind}


@dataclass(frozen=True, slots=True)
class InstrumentSpec:
    """Canonical instrument metadata normalized across Forex, Metals, Indices, Crypto, Equities."""

    canonical_symbol: str
    asset_class: AssetClass
    base_asset: str
    quote_asset: str
    contract_size: float  # 100_000 FX, 100 XAU, 1 CFD/share/coin
    pip_size: float  # 0.0001 FX, 0.01 JPY/XAU, 1.0 index/crypto, 0.01 equity
    digits: int
    min_quantity: float
    quantity_step: float
    max_spread_pips: float
    default_leverage: float
    exposure_legs: tuple[ExposureLeg, ...] = ()
    correlation_clusters: tuple[str, ...] = ()
    broker_aliases: tuple[str, ...] = ()
    trading_session: str = "24x5"  # "24x5" | "24x7" | "ny_rth" | "ny_cash"

    def to_dict(self) -> dict[str, Any]:
        return {
            "canonical_symbol": self.canonical_symbol,
            "asset_class": self.asset_class.value,
            "base_asset": self.base_asset,
            "quote_asset": self.quote_asset,
            "contract_size": self.contract_size,
            "pip_size": self.pip_size,
            "digits": self.digits,
            "min_quantity": self.min_quantity,
            "quantity_step": self.quantity_step,
            "max_spread_pips": self.max_spread_pips,
            "default_leverage": self.default_leverage,
            "exposure_legs": [leg.to_dict() for leg in self.exposure_legs],
            "correlation_clusters": list(self.correlation_clusters),
            "trading_session": self.trading_session,
        }


@dataclass(slots=True)
class AccountState:
    """Unified multi-venue account snapshot normalized to reporting currency (USD)."""

    account_id: str
    venue: str
    currency: str = "USD"
    is_demo: bool = True
    connected: bool = True
    balance: float = 100_000.0
    equity: float = 100_000.0
    margin_used: float = 0.0
    margin_free: float = 100_000.0
    floating_pnl: float = 0.0
    daily_realized_pnl: float = 0.0
    weekly_realized_pnl: float = 0.0
    day_start_balance: float = 100_000.0
    week_start_balance: float = 100_000.0
    peak_equity: float = 100_000.0
    algo_trading_enabled: bool = True
    broker_server: str = ""
    account_login: int = 0
    initial_deposit: float = 0.0
    tradeapi_disabled: bool = False
    updated_at: str = field(default_factory=utc_now_iso)

    @property
    def daily_total_pnl(self) -> float:
        return self.daily_realized_pnl + self.floating_pnl

    @property
    def daily_loss_pct(self) -> float:
        base = self.day_start_balance if self.day_start_balance > 0 else self.balance
        if base <= 0:
            return 0.0
        return max(0.0, (-self.daily_total_pnl / base) * 100.0)

    @property
    def weekly_loss_pct(self) -> float:
        base = self.week_start_balance if self.week_start_balance > 0 else self.balance
        if base <= 0:
            return 0.0
        total_week_pnl = self.weekly_realized_pnl + self.floating_pnl
        return max(0.0, (-total_week_pnl / base) * 100.0)

    @property
    def drawdown_pct(self) -> float:
        peak = max(self.peak_equity, self.balance, self.equity)
        if peak <= 0:
            return 0.0
        return max(0.0, ((peak - self.equity) / peak) * 100.0)

    @property
    def account_mode(self) -> str:
        if self.account_id.startswith("SIM-"):
            return "SANDBOX"
        return "DEMO" if self.is_demo else "LIVE"

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "venue": self.venue,
            "currency": self.currency,
            "is_demo": self.is_demo,
            "account_mode": self.account_mode,
            "connected": self.connected,
            "balance": round(self.balance, 2),
            "equity": round(self.equity, 2),
            "margin_used": round(self.margin_used, 2),
            "margin_free": round(self.margin_free, 2),
            "floating_pnl": round(self.floating_pnl, 2),
            "daily_realized_pnl": round(self.daily_realized_pnl, 2),
            "weekly_realized_pnl": round(self.weekly_realized_pnl, 2),
            "daily_total_pnl": round(self.daily_total_pnl, 2),
            "day_start_balance": round(self.day_start_balance, 2),
            "week_start_balance": round(self.week_start_balance, 2),
            "peak_equity": round(self.peak_equity, 2),
            "daily_loss_pct": round(self.daily_loss_pct, 3),
            "weekly_loss_pct": round(self.weekly_loss_pct, 3),
            "drawdown_pct": round(self.drawdown_pct, 3),
            "algo_trading_enabled": self.algo_trading_enabled,
            "broker_server": self.broker_server,
            "account_login": self.account_login,
            "initial_deposit": round(self.initial_deposit, 2),
            "tradeapi_disabled": self.tradeapi_disabled,
            "updated_at": self.updated_at,
        }


@dataclass(slots=True)
class Position:
    """Unified open position across any venue and asset class."""

    position_id: str
    venue: str
    bot_id: str
    canonical_symbol: str
    broker_symbol: str
    asset_class: AssetClass
    direction: Direction
    quantity: float
    entry_price: float
    current_price: float
    stop_loss: float
    take_profit: float
    unrealized_pnl: float
    risk_usd: float
    risk_pct: float
    notional_usd: float
    open_time: str = field(default_factory=utc_now_iso)
    magic: int = 0
    comment: str = ""
    swap: float = 0.0
    commission: float = 0.0
    digits: int = 5
    initial_stop_loss: float = 0.0
    peak_favorable_r: float = 0.0
    peak_adverse_r: float = 0.0
    engine: str = ""
    confidence_grade: str = ""
    entry_reason: str = ""
    regime_at_entry: str = "UNKNOWN"
    di_at_entry: float = 0.0

    @property
    def has_stop_loss(self) -> bool:
        if self.stop_loss <= 0:
            return False
        if self.direction is Direction.BUY:
            return self.stop_loss < self.entry_price or self.stop_loss < self.current_price
        return self.stop_loss > self.entry_price or self.stop_loss > self.current_price

    @property
    def r_multiple(self) -> float | None:
        if self.risk_usd <= 1e-6:
            return None
        return self.unrealized_pnl / self.risk_usd

    @property
    def progress_pct(self) -> float | None:
        """Signed progress toward Take-Profit (+100%) or Stop-Loss (-100%) for UI progress bars."""
        if self.take_profit <= 0 and self.stop_loss <= 0:
            return None
        delta = (self.current_price - self.entry_price) * self.direction.sign
        if delta >= 0 and self.take_profit > 0:
            dist = abs(self.take_profit - self.entry_price)
            return min(100.0, (delta / max(dist, 1e-12)) * 100.0)
        if delta < 0 and self.stop_loss > 0:
            dist = abs(self.entry_price - self.stop_loss)
            return max(-100.0, (delta / max(dist, 1e-12)) * 100.0)
        return 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "position_id": self.position_id,
            "venue": self.venue,
            "bot_id": self.bot_id,
            "canonical_symbol": self.canonical_symbol,
            "broker_symbol": self.broker_symbol,
            "asset_class": self.asset_class.value,
            "direction": self.direction.value,
            "quantity": round(self.quantity, 4),
            "entry_price": round(self.entry_price, self.digits),
            "current_price": round(self.current_price, self.digits),
            "stop_loss": round(self.stop_loss, self.digits) if self.stop_loss > 0 else 0.0,
            "take_profit": round(self.take_profit, self.digits) if self.take_profit > 0 else 0.0,
            "has_stop_loss": self.stop_loss > 0,
            "unrealized_pnl": round(self.unrealized_pnl, 2),
            "risk_usd": round(self.risk_usd, 2),
            "risk_pct": round(self.risk_pct, 3),
            "notional_usd": round(self.notional_usd, 2),
            "r_multiple": round(self.r_multiple, 2) if self.r_multiple is not None else None,
            "progress_pct": round(self.progress_pct, 1) if self.progress_pct is not None else None,
            "peak_favorable_r": round(self.peak_favorable_r, 3),
            "peak_adverse_r": round(self.peak_adverse_r, 3),
            "open_time": self.open_time,
            "magic": self.magic,
            "comment": self.comment,
            "engine": self.engine,
            "confidence_grade": self.confidence_grade,
            "entry_reason": self.entry_reason,
            "regime_at_entry": self.regime_at_entry,
            "di_at_entry": round(self.di_at_entry, 3),
            "swap": round(self.swap, 2),
            "commission": round(self.commission, 2),
        }


@dataclass(slots=True)
class PendingOrder:
    """Working unfilled limit/stop order on a venue."""

    order_id: str
    venue: str
    bot_id: str
    canonical_symbol: str
    broker_symbol: str
    direction: Direction
    order_type: str  # "BUY_LIMIT" | "SELL_LIMIT" | "BUY_STOP" | "SELL_STOP"
    quantity: float
    price: float
    stop_loss: float
    take_profit: float
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "venue": self.venue,
            "bot_id": self.bot_id,
            "canonical_symbol": self.canonical_symbol,
            "broker_symbol": self.broker_symbol,
            "direction": self.direction.value,
            "order_type": self.order_type,
            "quantity": round(self.quantity, 4),
            "price": self.price,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,
            "created_at": self.created_at,
        }


@dataclass(slots=True)
class OrderIntent:
    """Pre-trade proposal submitted by a bot to the Portfolio Risk Governor."""

    client_order_id: str
    bot_id: str
    venue: str
    canonical_symbol: str
    asset_class: AssetClass
    direction: Direction
    entry_price: float
    stop_loss: float
    take_profit: float
    requested_risk_pct: float
    requested_quantity: float | None = None
    current_bid: float = 0.0
    current_ask: float = 0.0
    engine_name: str = ""
    confidence_grade: str = ""
    reason: str = ""
    created_at: str = field(default_factory=utc_now_iso)

    @property
    def mid_price(self) -> float:
        if self.current_bid > 0 and self.current_ask > 0:
            return (self.current_bid + self.current_ask) * 0.5
        return self.entry_price

    @property
    def spread_price(self) -> float:
        if self.current_bid > 0 and self.current_ask > 0:
            return max(0.0, self.current_ask - self.current_bid)
        return 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "client_order_id": self.client_order_id,
            "bot_id": self.bot_id,
            "venue": self.venue,
            "canonical_symbol": self.canonical_symbol,
            "asset_class": self.asset_class.value,
            "direction": self.direction.value,
            "entry_price": self.entry_price,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,
            "requested_risk_pct": round(self.requested_risk_pct, 4),
            "requested_quantity": self.requested_quantity,
            "current_bid": self.current_bid,
            "current_ask": self.current_ask,
            "engine_name": self.engine_name,
            "confidence_grade": self.confidence_grade,
            "reason": self.reason,
            "created_at": self.created_at,
        }


@dataclass(slots=True)
class RiskRuleResult:
    rule_id: str
    passed: bool
    message: str
    severity: AlertSeverity = AlertSeverity.INFO
    metric_value: float | None = None
    limit_value: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "passed": self.passed,
            "message": self.message,
            "severity": self.severity.value,
            "metric_value": round(self.metric_value, 4) if self.metric_value is not None else None,
            "limit_value": round(self.limit_value, 4) if self.limit_value is not None else None,
        }


@dataclass(slots=True)
class RiskVerdict:
    """Deterministic pre-trade decision returned by the Portfolio Risk Governor."""

    verdict_id: str
    client_order_id: str
    bot_id: str
    canonical_symbol: str
    action: RiskDecisionAction
    approved_risk_pct: float
    approved_quantity: float
    throttle_multiplier: float
    rules: list[RiskRuleResult] = field(default_factory=list)
    summary: str = ""
    trip_system_halt: bool = False
    evaluated_at: str = field(default_factory=utc_now_iso)

    @property
    def allowed(self) -> bool:
        return self.action in (RiskDecisionAction.APPROVE, RiskDecisionAction.APPROVE_REDUCED)

    @property
    def failed_rules(self) -> list[RiskRuleResult]:
        return [r for r in self.rules if not r.passed]

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict_id": self.verdict_id,
            "client_order_id": self.client_order_id,
            "bot_id": self.bot_id,
            "canonical_symbol": self.canonical_symbol,
            "action": self.action.value,
            "allowed": self.allowed,
            "approved_risk_pct": round(self.approved_risk_pct, 4),
            "approved_quantity": round(self.approved_quantity, 4),
            "throttle_multiplier": round(self.throttle_multiplier, 3),
            "summary": self.summary,
            "trip_system_halt": self.trip_system_halt,
            "rules": [r.to_dict() for r in self.rules],
            "evaluated_at": self.evaluated_at,
        }


@dataclass(slots=True)
class ExecutionReport:
    ok: bool
    client_order_id: str
    venue: str
    position_id: str = ""
    filled_quantity: float = 0.0
    fill_price: float = 0.0
    message: str = ""
    executed_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "client_order_id": self.client_order_id,
            "venue": self.venue,
            "position_id": self.position_id,
            "filled_quantity": round(self.filled_quantity, 4),
            "fill_price": self.fill_price,
            "message": self.message,
            "executed_at": self.executed_at,
        }


@dataclass(slots=True)
class FlattenReport:
    """Result of an Emergency Flatten execution across all connected venues."""

    flatten_run_id: str
    reason: str
    triggered_by: str
    orders_cancelled: int
    positions_closed: int
    positions_remaining: int
    verified_flat: bool
    errors: list[str] = field(default_factory=list)
    started_at: str = field(default_factory=utc_now_iso)
    completed_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "flatten_run_id": self.flatten_run_id,
            "reason": self.reason,
            "triggered_by": self.triggered_by,
            "orders_cancelled": self.orders_cancelled,
            "positions_closed": self.positions_closed,
            "positions_remaining": self.positions_remaining,
            "verified_flat": self.verified_flat,
            "errors": list(self.errors),
            "started_at": self.started_at,
            "completed_at": self.completed_at,
        }


@dataclass(slots=True)
class BotControlConfig:
    """Live editable configuration for a single bot in the fleet."""

    bot_id: str
    display_name: str
    asset_class: AssetClass
    venue: str = "mt5_forex"
    magic: int = 0
    enabled: bool = True
    base_risk_pct: float = 0.50
    max_open_positions: int = 2
    max_daily_trades: int = 6
    symbols: dict[str, bool] = field(default_factory=dict)
    engines: dict[str, bool] = field(default_factory=dict)
    session_window_utc: str = "07:00-17:00"
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "display_name": self.display_name,
            "asset_class": self.asset_class.value,
            "venue": self.venue,
            "magic": self.magic,
            "enabled": self.enabled,
            "base_risk_pct": round(self.base_risk_pct, 3),
            "max_open_positions": self.max_open_positions,
            "max_daily_trades": self.max_daily_trades,
            "symbols": dict(self.symbols),
            "engines": dict(self.engines),
            "session_window_utc": self.session_window_utc,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BotControlConfig:
        return cls(
            bot_id=str(data["bot_id"]),
            display_name=str(data.get("display_name", data["bot_id"])),
            asset_class=AssetClass(str(data.get("asset_class", AssetClass.FOREX.value))),
            venue=str(data.get("venue", "mt5_forex")),
            magic=int(data.get("magic", 0)),
            enabled=bool(data.get("enabled", True)),
            base_risk_pct=float(data.get("base_risk_pct", 0.50)),
            max_open_positions=int(data.get("max_open_positions", 2)),
            max_daily_trades=int(data.get("max_daily_trades", 6)),
            symbols={str(k): bool(v) for k, v in dict(data.get("symbols", {})).items()},
            engines={str(k): bool(v) for k, v in dict(data.get("engines", {})).items()},
            session_window_utc=str(data.get("session_window_utc", "07:00-17:00")),
            notes=str(data.get("notes", "")),
        )


@dataclass(slots=True)
class BotHeartbeat:
    """Inbound live health telemetry emitted by each bot on its scan loop."""

    bot_id: str
    version: str
    asset_class: AssetClass
    status: str  # "ACTIVE" | "PAUSED" | "DEGRADED" | "OFFLINE"
    broker_connected: bool
    algo_trading_enabled: bool
    ack_config_version: int
    open_positions: int = 0
    scan_latency_ms: float = 0.0
    regime_hint: str = "UNKNOWN"
    spreads_pips: dict[str, float] = field(default_factory=dict)
    last_message: str = ""
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "version": self.version,
            "asset_class": self.asset_class.value,
            "status": self.status,
            "broker_connected": self.broker_connected,
            "algo_trading_enabled": self.algo_trading_enabled,
            "ack_config_version": self.ack_config_version,
            "open_positions": self.open_positions,
            "scan_latency_ms": round(self.scan_latency_ms, 2),
            "regime_hint": self.regime_hint,
            "spreads_pips": {k: round(v, 2) for k, v in self.spreads_pips.items()},
            "last_message": self.last_message,
            "timestamp": self.timestamp,
        }


@dataclass(slots=True)
class ScannerDecision:
    """Inbound 'Why No Trade?' telemetry emitted whenever a bot evaluates a symbol."""

    event_id: str
    bot_id: str
    canonical_symbol: str
    engine: str
    action: ScannerAction
    reason_code: str
    detail: str
    direction: str = ""
    confidence_grade: str = ""
    spread_pips: float = 0.0
    metrics: dict[str, float] = field(default_factory=dict)
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "bot_id": self.bot_id,
            "canonical_symbol": self.canonical_symbol,
            "engine": self.engine,
            "action": self.action.value,
            "reason_code": self.reason_code,
            "detail": self.detail,
            "direction": self.direction,
            "confidence_grade": self.confidence_grade,
            "spread_pips": round(self.spread_pips, 2),
            "metrics": {k: round(v, 4) for k, v in self.metrics.items()},
            "timestamp": self.timestamp,
        }


@dataclass(slots=True)
class ReconciliationAlert:
    """Safety discrepancy detected between expected fleet state and live broker state."""

    alert_id: str
    code: str  # "MISSING_SL" | "ORPHAN_POSITION" | "STALE_HEARTBEAT" | "CONFIG_ACK_LAG" | "RISK_DRIFT" | "FLATTEN_INCOMPLETE"
    severity: AlertSeverity
    subject: str  # position_id or bot_id
    message: str
    resolved: bool = False
    details: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)
    resolved_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "code": self.code,
            "severity": self.severity.value,
            "subject": self.subject,
            "message": self.message,
            "resolved": self.resolved,
            "details": dict(self.details),
            "created_at": self.created_at,
            "resolved_at": self.resolved_at,
        }


@dataclass(slots=True)
class AuditEvent:
    """Immutable append-only operational audit record."""

    event_id: str
    category: str  # "SYSTEM" | "RISK" | "KILL_SWITCH" | "CONTROL" | "EXECUTION" | "RECONCILIATION"
    severity: AlertSeverity
    actor: str
    summary: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "category": self.category,
            "severity": self.severity.value,
            "actor": self.actor,
            "summary": self.summary,
            "payload": dict(self.payload),
            "timestamp": self.timestamp,
        }


@dataclass(slots=True)
class ClosedTrade:
    """Complete round-trip closed trade record feeding Analytics, Auto-Journal, Drift & Lab."""

    trade_id: str
    position_id: str
    venue: str
    bot_id: str
    canonical_symbol: str
    broker_symbol: str
    asset_class: AssetClass
    direction: Direction
    quantity: float
    entry_price: float
    exit_price: float
    stop_loss: float
    take_profit: float
    gross_pnl: float
    commission: float
    swap: float
    net_pnl: float
    risk_usd: float
    r_multiple: float
    mae_r: float = 0.0
    mfe_r: float = 0.0
    mfe_capture: float = 0.0
    slippage_pips: float = 0.0
    open_time: str = field(default_factory=utc_now_iso)
    close_time: str = field(default_factory=utc_now_iso)
    hold_seconds: float = 0.0
    close_reason: str = "CLOSED"
    engine: str = ""
    confidence_grade: str = ""
    entry_reason: str = ""
    regime_at_entry: str = "UNKNOWN"
    di_at_entry: float = 0.0
    session_tag: str = ""
    setup_tag: str = ""
    mistake_tags: list[str] = field(default_factory=list)
    is_shadow: bool = False
    magic: int = 0
    comment: str = ""
    digits: int = 5

    @property
    def outcome(self) -> str:
        if self.net_pnl > 1e-2:
            return "WIN"
        if self.net_pnl < -1e-2:
            return "LOSS"
        return "BREAKEVEN"

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_id": self.trade_id,
            "position_id": self.position_id,
            "venue": self.venue,
            "bot_id": self.bot_id,
            "canonical_symbol": self.canonical_symbol,
            "broker_symbol": self.broker_symbol,
            "asset_class": self.asset_class.value,
            "direction": self.direction.value,
            "quantity": round(self.quantity, 4),
            "entry_price": round(self.entry_price, self.digits),
            "exit_price": round(self.exit_price, self.digits),
            "stop_loss": round(self.stop_loss, self.digits) if self.stop_loss > 0 else 0.0,
            "take_profit": round(self.take_profit, self.digits) if self.take_profit > 0 else 0.0,
            "gross_pnl": round(self.gross_pnl, 2),
            "commission": round(self.commission, 2),
            "swap": round(self.swap, 2),
            "net_pnl": round(self.net_pnl, 2),
            "risk_usd": round(self.risk_usd, 2),
            "r_multiple": round(self.r_multiple, 3),
            "mae_r": round(self.mae_r, 3),
            "mfe_r": round(self.mfe_r, 3),
            "mfe_capture": round(self.mfe_capture, 3),
            "slippage_pips": round(self.slippage_pips, 2),
            "open_time": self.open_time,
            "close_time": self.close_time,
            "hold_seconds": round(self.hold_seconds, 1),
            "close_reason": self.close_reason,
            "outcome": self.outcome,
            "engine": self.engine,
            "confidence_grade": self.confidence_grade,
            "entry_reason": self.entry_reason,
            "regime_at_entry": self.regime_at_entry,
            "di_at_entry": round(self.di_at_entry, 3),
            "session_tag": self.session_tag,
            "setup_tag": self.setup_tag,
            "mistake_tags": list(self.mistake_tags),
            "is_shadow": self.is_shadow,
            "magic": self.magic,
            "comment": self.comment,
        }


@dataclass(slots=True)
class AutopilotAction:
    """Transparent glass-box record of an autonomous decision executed without human clicks."""

    action_id: str
    cadence: str  # "REFLEX" | "TACTICAL" | "DAILY_ROLLOVER" | "WEEKEND_EVOLUTION"
    action_type: str
    subject: str
    detail: str
    tier: str = "T0"  # "T0" | "T1" | "T2" | "T3"
    outcome: str = "OK"
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "action_id": self.action_id,
            "cadence": self.cadence,
            "action_type": self.action_type,
            "subject": self.subject,
            "detail": self.detail,
            "tier": self.tier,
            "outcome": self.outcome,
            "timestamp": self.timestamp,
        }
