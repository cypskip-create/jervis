"""Continuous Position, Heartbeat, and Configuration Safety Reconciler."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from ..config import RiskPolicyConfig
from ..domain.models import (
    AccountState,
    AlertSeverity,
    BotControlConfig,
    Position,
    ReconciliationAlert,
    SystemMode,
)


def _parse_iso_utc(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


class SafetyReconciler:
    """Detects naked positions, orphan tickets, risk drift, stale heartbeats, and config lag."""

    def reconcile(
        self,
        *,
        system_mode: SystemMode,
        account: AccountState,
        positions: Sequence[Position],
        bots: Mapping[str, BotControlConfig],
        heartbeats: Mapping[str, dict[str, object]],
        current_config_version: int,
        policy: RiskPolicyConfig,
        now_utc: datetime | None = None,
    ) -> list[ReconciliationAlert]:
        now = now_utc or datetime.now(UTC)
        alerts: list[ReconciliationAlert] = []
        known_bots = set(bots.keys())

        # 1. Venue / AlgoTrading connectivity check
        if not account.connected:
            alerts.append(
                ReconciliationAlert(
                    alert_id=f"VENUE_DISCONNECTED:{account.venue}",
                    code="VENUE_DISCONNECTED",
                    severity=AlertSeverity.CRITICAL,
                    subject=account.venue,
                    message=f"Venue '{account.venue}' is disconnected; telemetry may be stale",
                    details={"account_id": account.account_id},
                )
            )
        elif system_mode is SystemMode.RUNNING and not account.algo_trading_enabled:
            alerts.append(
                ReconciliationAlert(
                    alert_id=f"ALGO_TRADING_DISABLED:{account.venue}",
                    code="ALGO_TRADING_DISABLED",
                    severity=AlertSeverity.CRITICAL,
                    subject=account.venue,
                    message=f"Venue '{account.venue}' reports AlgoTrading DISABLED while system is RUNNING",
                    details={"account_id": account.account_id},
                )
            )

        # 2. Position safety checks: Missing SL, Orphan Bot Attribution, Excessive Risk Drift
        for pos in positions:
            if pos.stop_loss <= 0:
                alerts.append(
                    ReconciliationAlert(
                        alert_id=f"MISSING_SL:{pos.position_id}",
                        code="MISSING_SL",
                        severity=AlertSeverity.CRITICAL,
                        subject=pos.position_id,
                        message=(
                            f"NAKED POSITION: {pos.canonical_symbol} {pos.direction.value} "
                            f"{pos.quantity} ({pos.position_id}) has NO Stop Loss!"
                        ),
                        details={
                            "symbol": pos.canonical_symbol,
                            "bot_id": pos.bot_id,
                            "quantity": pos.quantity,
                            "notional_usd": round(pos.notional_usd, 2),
                        },
                    )
                )

            if pos.bot_id not in known_bots:
                alerts.append(
                    ReconciliationAlert(
                        alert_id=f"ORPHAN_POSITION:{pos.position_id}",
                        code="ORPHAN_POSITION",
                        severity=AlertSeverity.WARNING,
                        subject=pos.position_id,
                        message=(
                            f"Unassigned/manual position {pos.position_id} ({pos.canonical_symbol}) "
                            f"attributed to '{pos.bot_id}' (not a registered fleet bot)"
                        ),
                        details={
                            "symbol": pos.canonical_symbol,
                            "bot_id": pos.bot_id,
                            "magic": pos.magic,
                        },
                    )
                )
            else:
                bot_cfg = bots[pos.bot_id]
                max_expected_risk = (
                    max(bot_cfg.base_risk_pct, 0.10) * policy.risk_drift_tolerance_ratio
                )
                if pos.risk_pct > max_expected_risk:
                    alerts.append(
                        ReconciliationAlert(
                            alert_id=f"RISK_DRIFT:{pos.position_id}",
                            code="RISK_DRIFT",
                            severity=AlertSeverity.WARNING,
                            subject=pos.position_id,
                            message=(
                                f"Risk drift on {pos.canonical_symbol} ({pos.position_id}): "
                                f"live SL risk {pos.risk_pct:.2f}% exceeds expected cap {max_expected_risk:.2f}%"
                            ),
                            details={
                                "bot_id": pos.bot_id,
                                "live_risk_pct": round(pos.risk_pct, 3),
                                "expected_cap_pct": round(max_expected_risk, 3),
                            },
                        )
                    )

        # 3. Bot Heartbeat Freshness & Config Version ACK checks
        for bot_id, cfg in bots.items():
            if not cfg.enabled:
                continue
            hb = heartbeats.get(bot_id)
            if hb is None:
                alerts.append(
                    ReconciliationAlert(
                        alert_id=f"STALE_HEARTBEAT:{bot_id}",
                        code="STALE_HEARTBEAT",
                        severity=AlertSeverity.WARNING,
                        subject=bot_id,
                        message=f"Enabled bot '{cfg.display_name}' has never sent a heartbeat yet",
                        details={"bot_id": bot_id},
                    )
                )
                continue

            hb_ts = _parse_iso_utc(str(hb.get("timestamp", "")))
            age_sec = (now - hb_ts).total_seconds() if hb_ts is not None else 9999.0
            if age_sec > policy.heartbeat_timeout_seconds:
                alerts.append(
                    ReconciliationAlert(
                        alert_id=f"STALE_HEARTBEAT:{bot_id}",
                        code="STALE_HEARTBEAT",
                        severity=AlertSeverity.CRITICAL,
                        subject=bot_id,
                        message=(
                            f"Bot '{cfg.display_name}' heartbeat is STALE "
                            f"({age_sec:.0f}s old > {policy.heartbeat_timeout_seconds:.0f}s timeout)"
                        ),
                        details={"bot_id": bot_id, "age_seconds": round(age_sec, 1)},
                    )
                )

            ack_ver = int(hb.get("ack_config_version", 0))  # type: ignore[call-overload]
            if current_config_version > 0 and ack_ver < current_config_version:
                alerts.append(
                    ReconciliationAlert(
                        alert_id=f"CONFIG_ACK_LAG:{bot_id}",
                        code="CONFIG_ACK_LAG",
                        severity=AlertSeverity.WARNING,
                        subject=bot_id,
                        message=(
                            f"Bot '{cfg.display_name}' on config v{ack_ver}, "
                            f"behind latest v{current_config_version}"
                        ),
                        details={
                            "bot_id": bot_id,
                            "ack_config_version": ack_ver,
                            "expected_config_version": current_config_version,
                        },
                    )
                )

        return alerts
