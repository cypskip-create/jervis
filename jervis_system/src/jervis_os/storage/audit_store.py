"""Thread-safe SQLite WAL immutable audit trail and persisted operational state."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ..domain.models import (
    AccountState,
    AlertSeverity,
    AuditEvent,
    AutopilotAction,
    BotHeartbeat,
    ClosedTrade,
    FlattenReport,
    ReconciliationAlert,
    RiskVerdict,
    ScannerDecision,
    utc_now_iso,
)
from .sqlite_safe import connect_sqlite


class AuditStore:
    """Stores append-only audit logs, risk verdicts, telemetry, and persisted safety state."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = connect_sqlite(self.db_path, timeout=15.0)
            try:
                with conn:
                    yield conn
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS system_kv (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_audit_cat_ts ON audit_events(category, seq DESC);

                CREATE TABLE IF NOT EXISTS risk_verdicts (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    verdict_id TEXT NOT NULL UNIQUE,
                    client_order_id TEXT NOT NULL,
                    bot_id TEXT NOT NULL,
                    canonical_symbol TEXT NOT NULL,
                    action TEXT NOT NULL,
                    approved_risk_pct REAL NOT NULL,
                    approved_quantity REAL NOT NULL,
                    throttle_multiplier REAL NOT NULL,
                    summary TEXT NOT NULL,
                    trip_system_halt INTEGER NOT NULL DEFAULT 0,
                    rules_json TEXT NOT NULL,
                    evaluated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_verdicts_bot_seq ON risk_verdicts(bot_id, seq DESC);

                CREATE TABLE IF NOT EXISTS bot_heartbeats (
                    bot_id TEXT PRIMARY KEY,
                    version TEXT NOT NULL,
                    asset_class TEXT NOT NULL,
                    status TEXT NOT NULL,
                    broker_connected INTEGER NOT NULL,
                    algo_trading_enabled INTEGER NOT NULL,
                    ack_config_version INTEGER NOT NULL,
                    open_positions INTEGER NOT NULL,
                    scan_latency_ms REAL NOT NULL,
                    regime_hint TEXT NOT NULL,
                    spreads_json TEXT NOT NULL,
                    last_message TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS scanner_decisions (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    bot_id TEXT NOT NULL,
                    canonical_symbol TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    action TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    confidence_grade TEXT NOT NULL,
                    spread_pips REAL NOT NULL,
                    metrics_json TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_scanner_bot_seq ON scanner_decisions(bot_id, seq DESC);
                CREATE INDEX IF NOT EXISTS idx_scanner_action_seq ON scanner_decisions(action, seq DESC);

                CREATE TABLE IF NOT EXISTS equity_snapshots (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id TEXT NOT NULL,
                    venue TEXT NOT NULL,
                    balance REAL NOT NULL,
                    equity REAL NOT NULL,
                    floating_pnl REAL NOT NULL,
                    daily_loss_pct REAL NOT NULL,
                    weekly_loss_pct REAL NOT NULL,
                    drawdown_pct REAL NOT NULL,
                    throttle_multiplier REAL NOT NULL,
                    open_positions INTEGER NOT NULL,
                    total_open_risk_pct REAL NOT NULL,
                    timestamp TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reconciliation_alerts (
                    alert_id TEXT PRIMARY KEY,
                    code TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    message TEXT NOT NULL,
                    resolved INTEGER NOT NULL DEFAULT 0,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_recon_active ON reconciliation_alerts(resolved, created_at DESC);

                CREATE TABLE IF NOT EXISTS flatten_reports (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    flatten_run_id TEXT NOT NULL UNIQUE,
                    reason TEXT NOT NULL,
                    triggered_by TEXT NOT NULL,
                    orders_cancelled INTEGER NOT NULL,
                    positions_closed INTEGER NOT NULL,
                    positions_remaining INTEGER NOT NULL,
                    verified_flat INTEGER NOT NULL,
                    errors_json TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notification_log (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    notification_id TEXT NOT NULL UNIQUE,
                    alert_key TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    delivered INTEGER NOT NULL,
                    suppressed INTEGER NOT NULL DEFAULT 0,
                    error TEXT NOT NULL DEFAULT '',
                    timestamp TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_notif_seq ON notification_log(seq DESC);

                CREATE TABLE IF NOT EXISTS trade_outcomes (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    outcome_id TEXT NOT NULL UNIQUE,
                    bot_id TEXT NOT NULL,
                    canonical_symbol TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    r_multiple REAL NOT NULL,
                    net_pnl_usd REAL NOT NULL,
                    slippage_pips REAL NOT NULL,
                    is_shadow INTEGER NOT NULL DEFAULT 0,
                    closed_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_outcomes_bot_seq ON trade_outcomes(bot_id, seq ASC);

                CREATE TABLE IF NOT EXISTS desk_briefings (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    briefing_id TEXT NOT NULL UNIQUE,
                    provider TEXT NOT NULL,
                    posture TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    headline TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    generated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS closed_trades (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    trade_id TEXT NOT NULL UNIQUE,
                    position_id TEXT NOT NULL,
                    venue TEXT NOT NULL,
                    bot_id TEXT NOT NULL,
                    canonical_symbol TEXT NOT NULL,
                    broker_symbol TEXT NOT NULL,
                    asset_class TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    entry_price REAL NOT NULL,
                    exit_price REAL NOT NULL,
                    stop_loss REAL NOT NULL,
                    take_profit REAL NOT NULL,
                    gross_pnl REAL NOT NULL,
                    commission REAL NOT NULL,
                    swap REAL NOT NULL,
                    net_pnl REAL NOT NULL,
                    risk_usd REAL NOT NULL,
                    r_multiple REAL NOT NULL,
                    mae_r REAL NOT NULL DEFAULT 0.0,
                    mfe_r REAL NOT NULL DEFAULT 0.0,
                    mfe_capture REAL NOT NULL DEFAULT 0.0,
                    slippage_pips REAL NOT NULL DEFAULT 0.0,
                    open_time TEXT NOT NULL,
                    close_time TEXT NOT NULL,
                    hold_seconds REAL NOT NULL DEFAULT 0.0,
                    close_reason TEXT NOT NULL DEFAULT 'CLOSED',
                    engine TEXT NOT NULL DEFAULT '',
                    confidence_grade TEXT NOT NULL DEFAULT '',
                    entry_reason TEXT NOT NULL DEFAULT '',
                    regime_at_entry TEXT NOT NULL DEFAULT 'UNKNOWN',
                    di_at_entry REAL NOT NULL DEFAULT 0.0,
                    session_tag TEXT NOT NULL DEFAULT '',
                    setup_tag TEXT NOT NULL DEFAULT '',
                    mistake_tags_json TEXT NOT NULL DEFAULT '[]',
                    is_shadow INTEGER NOT NULL DEFAULT 0,
                    magic INTEGER NOT NULL DEFAULT 0,
                    comment TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_closed_trades_bot_time ON closed_trades(bot_id, close_time DESC);
                CREATE INDEX IF NOT EXISTS idx_closed_trades_pos ON closed_trades(position_id);

                CREATE TABLE IF NOT EXISTS trade_journal (
                    position_id TEXT PRIMARY KEY,
                    grade TEXT NOT NULL DEFAULT '',
                    setup_tag TEXT NOT NULL DEFAULT '',
                    emotion_tag TEXT NOT NULL DEFAULT 'Disciplined / Automated',
                    session_tag TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    lessons TEXT NOT NULL DEFAULT '',
                    mistake_tags_json TEXT NOT NULL DEFAULT '[]',
                    auto_generated INTEGER NOT NULL DEFAULT 1,
                    reviewed INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS period_journal (
                    period_type TEXT NOT NULL,
                    period_key TEXT NOT NULL,
                    mood TEXT NOT NULL DEFAULT 'Disciplined',
                    plan_followed INTEGER NOT NULL DEFAULT 1,
                    notes TEXT NOT NULL DEFAULT '',
                    auto_generated INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (period_type, period_key)
                );

                CREATE TABLE IF NOT EXISTS autopilot_actions (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    action_id TEXT NOT NULL UNIQUE,
                    cadence TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    tier TEXT NOT NULL DEFAULT 'T0',
                    outcome TEXT NOT NULL DEFAULT 'OK',
                    timestamp TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_autopilot_seq ON autopilot_actions(seq DESC);
                """
            )

    # ------------------------------------------------------------------ KV state
    def set_kv(self, key: str, value: Any) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO system_kv(key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value, default=str), now),
            )

    def get_kv(self, key: str, default: Any = None) -> Any:
        with self._connect() as conn:
            row = conn.execute("SELECT value_json FROM system_kv WHERE key = ?", (key,)).fetchone()
            if row is None:
                return default
            return json.loads(str(row["value_json"]))

    # ------------------------------------------------------------------ Audit events
    def append_audit(
        self,
        *,
        category: str,
        summary: str,
        actor: str = "system",
        severity: AlertSeverity = AlertSeverity.INFO,
        payload: dict[str, Any] | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            event_id=f"aud_{uuid.uuid4().hex[:12]}",
            category=category,
            severity=severity,
            actor=actor,
            summary=summary,
            payload=payload or {},
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_events(event_id, category, severity, actor, summary, payload_json, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.category,
                    event.severity.value,
                    event.actor,
                    event.summary,
                    json.dumps(event.payload, default=str),
                    event.timestamp,
                ),
            )
        return event

    def list_audit_events(
        self,
        *,
        category: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM audit_events"
        params: list[Any] = []
        if category and category.upper() != "ALL":
            query += " WHERE category = ?"
            params.append(category.upper())
        query += " ORDER BY seq DESC LIMIT ?"
        params.append(max(1, min(limit, 1000)))
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            {
                "event_id": str(r["event_id"]),
                "category": str(r["category"]),
                "severity": str(r["severity"]),
                "actor": str(r["actor"]),
                "summary": str(r["summary"]),
                "payload": json.loads(str(r["payload_json"])),
                "timestamp": str(r["timestamp"]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ Risk verdicts
    def save_risk_verdict(self, verdict: RiskVerdict) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO risk_verdicts(
                    verdict_id, client_order_id, bot_id, canonical_symbol, action,
                    approved_risk_pct, approved_quantity, throttle_multiplier,
                    summary, trip_system_halt, rules_json, evaluated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    verdict.verdict_id,
                    verdict.client_order_id,
                    verdict.bot_id,
                    verdict.canonical_symbol,
                    verdict.action.value,
                    verdict.approved_risk_pct,
                    verdict.approved_quantity,
                    verdict.throttle_multiplier,
                    verdict.summary,
                    1 if verdict.trip_system_halt else 0,
                    json.dumps([r.to_dict() for r in verdict.rules]),
                    verdict.evaluated_at,
                ),
            )

    def list_risk_verdicts(
        self,
        *,
        bot_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM risk_verdicts"
        params: list[Any] = []
        if bot_id and bot_id != "all":
            query += " WHERE bot_id = ?"
            params.append(bot_id)
        query += " ORDER BY seq DESC LIMIT ?"
        params.append(max(1, min(limit, 1000)))
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            {
                "verdict_id": str(r["verdict_id"]),
                "client_order_id": str(r["client_order_id"]),
                "bot_id": str(r["bot_id"]),
                "canonical_symbol": str(r["canonical_symbol"]),
                "action": str(r["action"]),
                "allowed": str(r["action"]) in ("APPROVE", "APPROVE_REDUCED"),
                "approved_risk_pct": float(r["approved_risk_pct"]),
                "approved_quantity": float(r["approved_quantity"]),
                "throttle_multiplier": float(r["throttle_multiplier"]),
                "summary": str(r["summary"]),
                "trip_system_halt": bool(r["trip_system_halt"]),
                "rules": json.loads(str(r["rules_json"])),
                "evaluated_at": str(r["evaluated_at"]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ Heartbeats
    def upsert_heartbeat(self, hb: BotHeartbeat) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO bot_heartbeats(
                    bot_id, version, asset_class, status, broker_connected,
                    algo_trading_enabled, ack_config_version, open_positions,
                    scan_latency_ms, regime_hint, spreads_json, last_message, timestamp
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(bot_id) DO UPDATE SET
                    version = excluded.version,
                    asset_class = excluded.asset_class,
                    status = excluded.status,
                    broker_connected = excluded.broker_connected,
                    algo_trading_enabled = excluded.algo_trading_enabled,
                    ack_config_version = excluded.ack_config_version,
                    open_positions = excluded.open_positions,
                    scan_latency_ms = excluded.scan_latency_ms,
                    regime_hint = excluded.regime_hint,
                    spreads_json = excluded.spreads_json,
                    last_message = excluded.last_message,
                    timestamp = excluded.timestamp
                """,
                (
                    hb.bot_id,
                    hb.version,
                    hb.asset_class.value,
                    hb.status,
                    1 if hb.broker_connected else 0,
                    1 if hb.algo_trading_enabled else 0,
                    hb.ack_config_version,
                    hb.open_positions,
                    hb.scan_latency_ms,
                    hb.regime_hint,
                    json.dumps(hb.spreads_pips),
                    hb.last_message,
                    hb.timestamp,
                ),
            )

    def list_heartbeats(self) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM bot_heartbeats ORDER BY bot_id ASC").fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            out[str(r["bot_id"])] = {
                "bot_id": str(r["bot_id"]),
                "version": str(r["version"]),
                "asset_class": str(r["asset_class"]),
                "status": str(r["status"]),
                "broker_connected": bool(r["broker_connected"]),
                "algo_trading_enabled": bool(r["algo_trading_enabled"]),
                "ack_config_version": int(r["ack_config_version"]),
                "open_positions": int(r["open_positions"]),
                "scan_latency_ms": float(r["scan_latency_ms"]),
                "regime_hint": str(r["regime_hint"]),
                "spreads_pips": json.loads(str(r["spreads_json"])),
                "last_message": str(r["last_message"]),
                "timestamp": str(r["timestamp"]),
            }
        return out

    # ------------------------------------------------------------------ Scanner telemetry
    def save_scanner_decision(self, dec: ScannerDecision) -> None:
        self.save_scanner_decisions([dec])

    def save_scanner_decisions(self, decisions: Sequence[ScannerDecision]) -> None:
        if not decisions:
            return
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO scanner_decisions(
                    event_id, bot_id, canonical_symbol, engine, action, reason_code,
                    detail, direction, confidence_grade, spread_pips, metrics_json, timestamp
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        dec.event_id,
                        dec.bot_id,
                        dec.canonical_symbol,
                        dec.engine,
                        dec.action.value,
                        dec.reason_code,
                        dec.detail,
                        dec.direction,
                        dec.confidence_grade,
                        dec.spread_pips,
                        json.dumps(dec.metrics),
                        dec.timestamp,
                    )
                    for dec in decisions
                ],
            )

    def list_scanner_decisions(
        self,
        *,
        bot_id: str | None = None,
        action: str | None = None,
        symbol: str | None = None,
        limit: int = 120,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if bot_id and bot_id != "all":
            clauses.append("bot_id = ?")
            params.append(bot_id)
        if action and action.upper() != "ALL":
            clauses.append("action = ?")
            params.append(action.upper())
        if symbol and symbol.upper() != "ALL":
            clauses.append("canonical_symbol = ?")
            params.append(symbol.upper())
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"SELECT * FROM scanner_decisions{where} ORDER BY seq DESC LIMIT ?"
        params.append(max(1, min(limit, 1000)))
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            {
                "event_id": str(r["event_id"]),
                "bot_id": str(r["bot_id"]),
                "canonical_symbol": str(r["canonical_symbol"]),
                "engine": str(r["engine"]),
                "action": str(r["action"]),
                "reason_code": str(r["reason_code"]),
                "detail": str(r["detail"]),
                "direction": str(r["direction"]),
                "confidence_grade": str(r["confidence_grade"]),
                "spread_pips": float(r["spread_pips"]),
                "metrics": json.loads(str(r["metrics_json"])),
                "timestamp": str(r["timestamp"]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ Equity snapshots
    def record_equity_snapshot(
        self,
        account: AccountState,
        *,
        throttle_multiplier: float,
        open_positions: int,
        total_open_risk_pct: float,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO equity_snapshots(
                    account_id, venue, balance, equity, floating_pnl,
                    daily_loss_pct, weekly_loss_pct, drawdown_pct,
                    throttle_multiplier, open_positions, total_open_risk_pct, timestamp
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    account.account_id,
                    account.venue,
                    account.balance,
                    account.equity,
                    account.floating_pnl,
                    account.daily_loss_pct,
                    account.weekly_loss_pct,
                    account.drawdown_pct,
                    throttle_multiplier,
                    open_positions,
                    total_open_risk_pct,
                    account.updated_at,
                ),
            )

    def list_equity_snapshots(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM equity_snapshots ORDER BY seq DESC LIMIT ?",
                (max(1, min(limit, 2000)),),
            ).fetchall()
        items = [
            {
                "account_id": str(r["account_id"]),
                "venue": str(r["venue"]),
                "balance": round(float(r["balance"]), 2),
                "equity": round(float(r["equity"]), 2),
                "floating_pnl": round(float(r["floating_pnl"]), 2),
                "daily_loss_pct": round(float(r["daily_loss_pct"]), 3),
                "weekly_loss_pct": round(float(r["weekly_loss_pct"]), 3),
                "drawdown_pct": round(float(r["drawdown_pct"]), 3),
                "throttle_multiplier": round(float(r["throttle_multiplier"]), 3),
                "open_positions": int(r["open_positions"]),
                "total_open_risk_pct": round(float(r["total_open_risk_pct"]), 3),
                "timestamp": str(r["timestamp"]),
            }
            for r in rows
        ]
        items.reverse()
        return items

    # ------------------------------------------------------------------ Reconciliation alerts
    def sync_reconciliation_alerts(self, active_alerts: list[ReconciliationAlert]) -> None:
        """Persist currently active reconciliation alerts and mark vanished ones resolved."""
        now = utc_now_iso()
        active_ids = {a.alert_id for a in active_alerts}
        with self._connect() as conn:
            existing_rows = conn.execute(
                "SELECT alert_id FROM reconciliation_alerts WHERE resolved = 0"
            ).fetchall()
            for row in existing_rows:
                aid = str(row["alert_id"])
                if aid not in active_ids:
                    conn.execute(
                        "UPDATE reconciliation_alerts SET resolved = 1, resolved_at = ? WHERE alert_id = ?",
                        (now, aid),
                    )
            for alert in active_alerts:
                conn.execute(
                    """
                    INSERT INTO reconciliation_alerts(
                        alert_id, code, severity, subject, message, resolved, details_json, created_at, resolved_at
                    )
                    VALUES (?, ?, ?, ?, ?, 0, ?, ?, '')
                    ON CONFLICT(alert_id) DO UPDATE SET
                        severity = excluded.severity,
                        message = excluded.message,
                        resolved = 0,
                        details_json = excluded.details_json,
                        resolved_at = ''
                    """,
                    (
                        alert.alert_id,
                        alert.code,
                        alert.severity.value,
                        alert.subject,
                        alert.message,
                        json.dumps(alert.details, default=str),
                        alert.created_at,
                    ),
                )

    def list_reconciliation_alerts(
        self,
        *,
        include_resolved: bool = False,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        where = "" if include_resolved else " WHERE resolved = 0"
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM reconciliation_alerts{where} ORDER BY resolved ASC, created_at DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [
            {
                "alert_id": str(r["alert_id"]),
                "code": str(r["code"]),
                "severity": str(r["severity"]),
                "subject": str(r["subject"]),
                "message": str(r["message"]),
                "resolved": bool(r["resolved"]),
                "details": json.loads(str(r["details_json"])),
                "created_at": str(r["created_at"]),
                "resolved_at": str(r["resolved_at"]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ Flatten reports
    def save_flatten_report(self, report: FlattenReport) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO flatten_reports(
                    flatten_run_id, reason, triggered_by, orders_cancelled,
                    positions_closed, positions_remaining, verified_flat,
                    errors_json, started_at, completed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.flatten_run_id,
                    report.reason,
                    report.triggered_by,
                    report.orders_cancelled,
                    report.positions_closed,
                    report.positions_remaining,
                    1 if report.verified_flat else 0,
                    json.dumps(report.errors),
                    report.started_at,
                    report.completed_at,
                ),
            )

    def list_flatten_reports(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM flatten_reports ORDER BY seq DESC LIMIT ?",
                (max(1, min(limit, 100)),),
            ).fetchall()
        return [
            {
                "flatten_run_id": str(r["flatten_run_id"]),
                "reason": str(r["reason"]),
                "triggered_by": str(r["triggered_by"]),
                "orders_cancelled": int(r["orders_cancelled"]),
                "positions_closed": int(r["positions_closed"]),
                "positions_remaining": int(r["positions_remaining"]),
                "verified_flat": bool(r["verified_flat"]),
                "errors": json.loads(str(r["errors_json"])),
                "started_at": str(r["started_at"]),
                "completed_at": str(r["completed_at"]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ Notification delivery log
    def save_notification(self, record: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO notification_log(
                    notification_id, alert_key, channel, severity, title,
                    message, delivered, suppressed, error, timestamp
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(record["notification_id"]),
                    str(record["alert_key"]),
                    str(record["channel"]),
                    str(record["severity"]),
                    str(record["title"]),
                    str(record["message"]),
                    1 if record.get("delivered") else 0,
                    1 if record.get("suppressed") else 0,
                    str(record.get("error", "")),
                    str(record["timestamp"]),
                ),
            )

    def list_notifications(self, *, limit: int = 80) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM notification_log ORDER BY seq DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [
            {
                "notification_id": str(r["notification_id"]),
                "alert_key": str(r["alert_key"]),
                "channel": str(r["channel"]),
                "severity": str(r["severity"]),
                "title": str(r["title"]),
                "message": str(r["message"]),
                "delivered": bool(r["delivered"]),
                "suppressed": bool(r["suppressed"]),
                "error": str(r["error"]),
                "timestamp": str(r["timestamp"]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ Trade outcomes (Phase 3 Drift)
    def save_trade_outcome(self, outcome: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO trade_outcomes(
                    outcome_id, bot_id, canonical_symbol, engine, r_multiple,
                    net_pnl_usd, slippage_pips, is_shadow, closed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(outcome["outcome_id"]),
                    str(outcome["bot_id"]),
                    str(outcome["canonical_symbol"]),
                    str(outcome.get("engine", "default")),
                    float(outcome["r_multiple"]),
                    float(outcome["net_pnl_usd"]),
                    float(outcome.get("slippage_pips", 0.2)),
                    1 if outcome.get("is_shadow") else 0,
                    str(outcome["closed_at"]),
                ),
            )

    def list_trade_outcomes(
        self, *, bot_id: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM trade_outcomes"
        params: list[Any] = []
        if bot_id and bot_id != "all":
            query += " WHERE bot_id = ?"
            params.append(bot_id)
        query += " ORDER BY seq DESC LIMIT ?"
        params.append(max(1, min(limit, 2000)))
        with self._connect() as conn:
            rows = list(reversed(conn.execute(query, params).fetchall()))
        return [
            {
                "outcome_id": str(r["outcome_id"]),
                "bot_id": str(r["bot_id"]),
                "canonical_symbol": str(r["canonical_symbol"]),
                "engine": str(r["engine"]),
                "r_multiple": float(r["r_multiple"]),
                "net_pnl_usd": float(r["net_pnl_usd"]),
                "slippage_pips": float(r["slippage_pips"]),
                "is_shadow": bool(r["is_shadow"]),
                "closed_at": str(r["closed_at"]),
            }
            for r in rows
        ]

    def clear_trade_outcomes(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM trade_outcomes")

    # ------------------------------------------------------------------ Desk Briefings (Phase 3 Analyst)
    def save_desk_briefing(self, briefing: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO desk_briefings(
                    briefing_id, provider, posture, confidence, headline, payload_json, generated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(briefing["briefing_id"]),
                    str(briefing["provider"]),
                    str(briefing["posture"]),
                    float(briefing["confidence"]),
                    str(briefing["headline"]),
                    json.dumps(briefing, default=str),
                    str(briefing["generated_at"]),
                ),
            )

    def list_desk_briefings(self, *, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM desk_briefings ORDER BY seq DESC LIMIT ?",
                (max(1, min(limit, 100)),),
            ).fetchall()
        return [dict(json.loads(str(r["payload_json"]))) for r in rows]

    # ------------------------------------------------------------------ Closed Trades & Journaling
    def count_closed_trades(self, *, include_shadow: bool = False) -> int:
        query = "SELECT COUNT(*) AS cnt FROM closed_trades"
        if not include_shadow:
            query += " WHERE is_shadow = 0"
        with self._connect() as conn:
            row = conn.execute(query).fetchone()
        return int(row["cnt"]) if row is not None else 0

    def clear_venue_closed_trades(self, venue: str) -> int:
        """Remove closed trades belonging to a specific venue (e.g. when MT5 account login switches)."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM closed_trades WHERE venue = ?", (venue,))
            return int(cur.rowcount)

    def purge_empty_auto_period_journals(self) -> int:
        """Remove auto-generated daily period journal rows that have zero matching closed trades."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                DELETE FROM period_journal
                WHERE period_type = 'daily'
                  AND auto_generated = 1
                  AND period_key NOT IN (
                      SELECT DISTINCT substr(close_time, 1, 10) FROM closed_trades WHERE is_shadow = 0
                  )
                """
            )
            return int(cur.rowcount)

    def save_closed_trade(self, trade: ClosedTrade) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO closed_trades(
                    trade_id, position_id, venue, bot_id, canonical_symbol, broker_symbol,
                    asset_class, direction, quantity, entry_price, exit_price, stop_loss,
                    take_profit, gross_pnl, commission, swap, net_pnl, risk_usd, r_multiple,
                    mae_r, mfe_r, mfe_capture, slippage_pips, open_time, close_time,
                    hold_seconds, close_reason, engine, confidence_grade, entry_reason,
                    regime_at_entry, di_at_entry, session_tag, setup_tag, mistake_tags_json,
                    is_shadow, magic, comment
                )
                VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    trade.trade_id,
                    trade.position_id,
                    trade.venue,
                    trade.bot_id,
                    trade.canonical_symbol,
                    trade.broker_symbol,
                    trade.asset_class.value,
                    trade.direction.value,
                    trade.quantity,
                    trade.entry_price,
                    trade.exit_price,
                    trade.stop_loss,
                    trade.take_profit,
                    trade.gross_pnl,
                    trade.commission,
                    trade.swap,
                    trade.net_pnl,
                    trade.risk_usd,
                    trade.r_multiple,
                    trade.mae_r,
                    trade.mfe_r,
                    trade.mfe_capture,
                    trade.slippage_pips,
                    trade.open_time,
                    trade.close_time,
                    trade.hold_seconds,
                    trade.close_reason,
                    trade.engine,
                    trade.confidence_grade,
                    trade.entry_reason,
                    trade.regime_at_entry,
                    trade.di_at_entry,
                    trade.session_tag,
                    trade.setup_tag,
                    json.dumps(trade.mistake_tags),
                    1 if trade.is_shadow else 0,
                    trade.magic,
                    trade.comment,
                ),
            )

    def list_closed_trades(
        self,
        *,
        bot_id: str | None = None,
        symbol: str | None = None,
        outcome: str | None = None,
        direction: str | None = None,
        search: str | None = None,
        include_shadow: bool = False,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        query = """
            SELECT c.*, j.grade AS j_grade, j.setup_tag AS j_setup_tag,
                   j.emotion_tag AS j_emotion_tag, j.session_tag AS j_session_tag,
                   j.notes AS j_notes, j.lessons AS j_lessons,
                   j.mistake_tags_json AS j_mistakes, j.reviewed AS j_reviewed,
                   j.auto_generated AS j_auto_generated
            FROM closed_trades c
            LEFT JOIN trade_journal j ON j.position_id = c.position_id
            WHERE 1=1
        """
        params: list[Any] = []
        if not include_shadow:
            query += " AND c.is_shadow = 0"
        if bot_id and bot_id.lower() != "all":
            query += " AND c.bot_id = ?"
            params.append(bot_id)
        if symbol and symbol.lower() != "all":
            query += " AND c.canonical_symbol = ?"
            params.append(symbol.upper())
        if direction and direction.upper() in ("BUY", "SELL"):
            query += " AND c.direction = ?"
            params.append(direction.upper())
        query += " ORDER BY c.close_time DESC, c.seq DESC LIMIT ?"
        params.append(max(1, min(limit, 5000)))
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()

        out: list[dict[str, Any]] = []
        needle = (search or "").strip().lower()
        out_filter = (outcome or "").strip().upper()
        for r in rows:
            net = float(r["net_pnl"])
            tr_outcome = "WIN" if net > 1e-2 else ("LOSS" if net < -1e-2 else "BREAKEVEN")
            if out_filter in ("WIN", "LOSS", "BREAKEVEN") and tr_outcome != out_filter:
                continue
            j_mistakes = r["j_mistakes"]
            mistakes = (
                json.loads(str(j_mistakes))
                if j_mistakes
                else json.loads(str(r["mistake_tags_json"]))
            )
            rec: dict[str, Any] = {
                "trade_id": str(r["trade_id"]),
                "position_id": str(r["position_id"]),
                "venue": str(r["venue"]),
                "bot_id": str(r["bot_id"]),
                "canonical_symbol": str(r["canonical_symbol"]),
                "broker_symbol": str(r["broker_symbol"]),
                "asset_class": str(r["asset_class"]),
                "direction": str(r["direction"]),
                "quantity": round(float(r["quantity"]), 4),
                "entry_price": float(r["entry_price"]),
                "exit_price": float(r["exit_price"]),
                "stop_loss": float(r["stop_loss"]),
                "take_profit": float(r["take_profit"]),
                "gross_pnl": round(float(r["gross_pnl"]), 2),
                "commission": round(float(r["commission"]), 2),
                "swap": round(float(r["swap"]), 2),
                "net_pnl": round(net, 2),
                "risk_usd": round(float(r["risk_usd"]), 2),
                "r_multiple": round(float(r["r_multiple"]), 3),
                "mae_r": round(float(r["mae_r"]), 3),
                "mfe_r": round(float(r["mfe_r"]), 3),
                "mfe_capture": round(float(r["mfe_capture"]), 3),
                "slippage_pips": round(float(r["slippage_pips"]), 2),
                "open_time": str(r["open_time"]),
                "close_time": str(r["close_time"]),
                "hold_seconds": round(float(r["hold_seconds"]), 1),
                "close_reason": str(r["close_reason"]),
                "outcome": tr_outcome,
                "engine": str(r["engine"]),
                "confidence_grade": str(r["j_grade"] or r["confidence_grade"]),
                "entry_reason": str(r["entry_reason"]),
                "regime_at_entry": str(r["regime_at_entry"]),
                "di_at_entry": round(float(r["di_at_entry"]), 3),
                "session_tag": str(r["j_session_tag"] or r["session_tag"]),
                "setup_tag": str(r["j_setup_tag"] or r["setup_tag"] or r["engine"]),
                "emotion_tag": str(r["j_emotion_tag"] or "Disciplined / Automated"),
                "notes": str(r["j_notes"] or ""),
                "lessons": str(r["j_lessons"] or ""),
                "mistake_tags": mistakes,
                "reviewed": bool(r["j_reviewed"]) if r["j_reviewed"] is not None else False,
                "auto_generated": bool(r["j_auto_generated"]) if r["j_auto_generated"] is not None else True,
                "is_shadow": bool(r["is_shadow"]),
                "magic": int(r["magic"]),
                "comment": str(r["comment"]),
            }
            if needle:
                hay = " ".join(
                    str(rec.get(k, ""))
                    for k in (
                        "position_id",
                        "bot_id",
                        "canonical_symbol",
                        "engine",
                        "confidence_grade",
                        "entry_reason",
                        "setup_tag",
                        "session_tag",
                        "emotion_tag",
                        "notes",
                        "lessons",
                        "comment",
                        "regime_at_entry",
                    )
                ).lower()
                if needle not in hay:
                    continue
            out.append(rec)
        return out

    def upsert_trade_journal(
        self,
        position_id: str,
        *,
        grade: str = "",
        setup_tag: str = "",
        emotion_tag: str = "Disciplined / Automated",
        session_tag: str = "",
        notes: str = "",
        lessons: str = "",
        mistake_tags: list[str] | None = None,
        auto_generated: bool = False,
        reviewed: bool = True,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        tags = list(mistake_tags or [])
        with self._connect() as conn:
            if auto_generated:
                existing = conn.execute(
                    "SELECT auto_generated, reviewed FROM trade_journal WHERE position_id = ?",
                    (position_id,),
                ).fetchone()
                if existing is not None and (int(existing["auto_generated"]) == 0 or int(existing["reviewed"]) == 1):
                    return {
                        "position_id": position_id,
                        "grade": grade,
                        "setup_tag": setup_tag,
                        "emotion_tag": emotion_tag,
                        "session_tag": session_tag,
                        "notes": notes,
                        "lessons": lessons,
                        "mistake_tags": tags,
                        "auto_generated": False,
                        "reviewed": True,
                        "updated_at": now,
                    }
            conn.execute(
                """
                INSERT INTO trade_journal(
                    position_id, grade, setup_tag, emotion_tag, session_tag,
                    notes, lessons, mistake_tags_json, auto_generated, reviewed, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(position_id) DO UPDATE SET
                    grade = excluded.grade,
                    setup_tag = excluded.setup_tag,
                    emotion_tag = excluded.emotion_tag,
                    session_tag = excluded.session_tag,
                    notes = excluded.notes,
                    lessons = excluded.lessons,
                    mistake_tags_json = excluded.mistake_tags_json,
                    auto_generated = excluded.auto_generated,
                    reviewed = excluded.reviewed,
                    updated_at = excluded.updated_at
                """,
                (
                    position_id,
                    grade,
                    setup_tag,
                    emotion_tag,
                    session_tag,
                    notes,
                    lessons,
                    json.dumps(tags),
                    1 if auto_generated else 0,
                    1 if reviewed else 0,
                    now,
                ),
            )
        return {
            "position_id": position_id,
            "grade": grade,
            "setup_tag": setup_tag,
            "emotion_tag": emotion_tag,
            "session_tag": session_tag,
            "notes": notes,
            "lessons": lessons,
            "mistake_tags": tags,
            "auto_generated": auto_generated,
            "reviewed": reviewed,
            "updated_at": now,
        }

    def upsert_period_journal(
        self,
        period_type: str,
        period_key: str,
        *,
        mood: str = "Disciplined",
        plan_followed: bool = True,
        notes: str = "",
        auto_generated: bool = False,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO period_journal(
                    period_type, period_key, mood, plan_followed, notes, auto_generated, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(period_type, period_key) DO UPDATE SET
                    mood = excluded.mood,
                    plan_followed = excluded.plan_followed,
                    notes = excluded.notes,
                    auto_generated = excluded.auto_generated,
                    updated_at = excluded.updated_at
                """,
                (
                    period_type,
                    period_key,
                    mood,
                    1 if plan_followed else 0,
                    notes,
                    1 if auto_generated else 0,
                    now,
                ),
            )
        return {
            "period_type": period_type,
            "period_key": period_key,
            "mood": mood,
            "plan_followed": plan_followed,
            "notes": notes,
            "auto_generated": auto_generated,
            "updated_at": now,
        }

    def purge_sandbox_records(self) -> int:
        """Remove synthetic sandbox rows when operating on a real MT5 account."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM closed_trades WHERE trade_id LIKE 'sim_%' OR position_id LIKE 'SIM-%'"
            )
            deleted = int(cur.rowcount or 0)
            conn.execute("DELETE FROM equity_snapshots WHERE account_id LIKE 'SIM-%'")
            conn.execute("DELETE FROM bot_heartbeats WHERE last_message LIKE '%sandbox%'")
            return deleted

    def list_period_journals(
        self, *, period_type: str | None = None
    ) -> dict[str, dict[str, Any]]:
        query = "SELECT * FROM period_journal"
        params: list[Any] = []
        if period_type:
            query += " WHERE period_type = ?"
            params.append(period_type)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return {
            f"{r['period_type']}:{r['period_key']}": {
                "period_type": str(r["period_type"]),
                "period_key": str(r["period_key"]),
                "mood": str(r["mood"]),
                "plan_followed": bool(r["plan_followed"]),
                "notes": str(r["notes"]),
                "auto_generated": bool(r["auto_generated"]),
                "updated_at": str(r["updated_at"]),
            }
            for r in rows
        }

    # ------------------------------------------------------------------ Autopilot Action Timeline
    def save_autopilot_action(self, action: AutopilotAction) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO autopilot_actions(
                    action_id, cadence, action_type, subject, detail, tier, outcome, timestamp
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    action.action_id,
                    action.cadence,
                    action.action_type,
                    action.subject,
                    action.detail,
                    action.tier,
                    action.outcome,
                    action.timestamp,
                ),
            )

    def list_autopilot_actions(
        self, *, cadence: str | None = None, tier: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM autopilot_actions WHERE 1=1"
        params: list[Any] = []
        if cadence and cadence.upper() != "ALL":
            query += " AND cadence = ?"
            params.append(cadence.upper())
        if tier and tier.upper() != "ALL":
            query += " AND tier = ?"
            params.append(tier.upper())
        query += " ORDER BY seq DESC LIMIT ?"
        params.append(max(1, min(limit, 500)))
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            {
                "action_id": str(r["action_id"]),
                "cadence": str(r["cadence"]),
                "action_type": str(r["action_type"]),
                "subject": str(r["subject"]),
                "detail": str(r["detail"]),
                "tier": str(r["tier"]),
                "outcome": str(r["outcome"]),
                "timestamp": str(r["timestamp"]),
            }
            for r in rows
        ]
