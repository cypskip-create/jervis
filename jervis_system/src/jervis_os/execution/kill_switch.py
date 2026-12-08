"""Persistent System Mode State Machine and Idempotent Emergency Flatten Engine."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable, Mapping

from ..domain.models import AlertSeverity, FlattenReport, HaltReason, SystemMode, utc_now_iso
from ..storage.audit_store import AuditStore
from ..venues.base import VenueAdapter


class KillSwitchController:
    """Manages global trading mode transitions and verified multi-venue emergency liquidation."""

    def __init__(
        self,
        *,
        store: AuditStore,
        on_mode_change: Callable[[SystemMode, str], None] | None = None,
    ) -> None:
        self.store = store
        self._on_mode_change = on_mode_change
        self._lock = threading.RLock()
        saved_mode = self.store.get_kv("system_mode", SystemMode.RUNNING.value)
        try:
            self._mode = SystemMode(str(saved_mode))
        except ValueError:
            self._mode = SystemMode.PAUSED
        self._mode_reason = str(self.store.get_kv("system_mode_reason", "Initial boot"))
        self._mode_updated_at = str(self.store.get_kv("system_mode_updated_at", utc_now_iso()))
        saved_halt_reason = str(self.store.get_kv("halt_reason", HaltReason.NONE.value))
        try:
            self._halt_reason = HaltReason(saved_halt_reason)
        except ValueError:
            self._halt_reason = HaltReason.NONE
        self._flatten_history_ids: set[str] = set()

    @property
    def mode(self) -> SystemMode:
        with self._lock:
            return self._mode

    @property
    def mode_reason(self) -> str:
        with self._lock:
            return self._mode_reason

    @property
    def mode_updated_at(self) -> str:
        with self._lock:
            return self._mode_updated_at

    @property
    def halt_reason(self) -> HaltReason:
        with self._lock:
            return self._halt_reason

    def can_auto_resume(
        self,
        *,
        for_day_rollover: bool = False,
        for_week_rollover: bool = False,
        watchdog_clean: bool = False,
    ) -> bool:
        """Constitutional invariant: operator kills & max-DD breaches NEVER auto-resume."""
        with self._lock:
            if self._mode is SystemMode.RUNNING:
                return False
            if self._halt_reason in (
                HaltReason.OPERATOR_KILL,
                HaltReason.OPERATOR_PAUSE,
                HaltReason.MAX_DRAWDOWN,
                HaltReason.PROP_FLOOR,
            ):
                return False
            if self._mode is SystemMode.EMERGENCY_FLATTEN:
                return False
            if for_day_rollover and self._halt_reason in (
                HaltReason.DAILY_LOSS,
                HaltReason.PROP_CONSISTENCY,
            ):
                return True
            if for_week_rollover and self._halt_reason in (
                HaltReason.DAILY_LOSS,
                HaltReason.WEEKLY_LOSS,
                HaltReason.PROP_CONSISTENCY,
            ):
                return True
            if watchdog_clean and self._halt_reason is HaltReason.WATCHDOG_FAIL_SAFE:
                return True
            return False

    def transition(
        self,
        new_mode: SystemMode,
        *,
        reason: str,
        actor: str = "operator",
        severity: AlertSeverity | None = None,
        halt_reason: HaltReason | None = None,
    ) -> SystemMode:
        with self._lock:
            prev = self._mode
            self._mode = new_mode
            self._mode_reason = reason
            self._mode_updated_at = utc_now_iso()
            if new_mode is SystemMode.RUNNING:
                self._halt_reason = HaltReason.NONE
            elif halt_reason is not None:
                self._halt_reason = halt_reason
            elif new_mode is SystemMode.EMERGENCY_FLATTEN:
                self._halt_reason = HaltReason.OPERATOR_KILL
            elif new_mode is SystemMode.PAUSED:
                self._halt_reason = (
                    HaltReason.WATCHDOG_FAIL_SAFE
                    if actor == "watchdog"
                    else HaltReason.OPERATOR_PAUSE
                )
            elif new_mode is SystemMode.HALTED_RISK:
                self._halt_reason = HaltReason.DAILY_LOSS
            self.store.set_kv("system_mode", new_mode.value)
            self.store.set_kv("system_mode_reason", reason)
            self.store.set_kv("system_mode_updated_at", self._mode_updated_at)
            self.store.set_kv("halt_reason", self._halt_reason.value)

            sev = severity or (
                AlertSeverity.CRITICAL
                if new_mode in (SystemMode.HALTED_RISK, SystemMode.EMERGENCY_FLATTEN)
                else (
                    AlertSeverity.WARNING if new_mode is SystemMode.PAUSED else AlertSeverity.INFO
                )
            )
            self.store.append_audit(
                category="KILL_SWITCH",
                severity=sev,
                actor=actor,
                summary=f"System mode {prev.value} -> {new_mode.value}: {reason}",
                payload={
                    "previous_mode": prev.value,
                    "new_mode": new_mode.value,
                    "halt_reason": self._halt_reason.value,
                    "reason": reason,
                },
            )
            if self._on_mode_change is not None:
                try:
                    self._on_mode_change(new_mode, reason)
                except Exception:
                    # Never allow a bridge I/O transient to abort kill-switch / emergency_flatten
                    pass
            return self._mode

    def pause_all(
        self,
        *,
        reason: str = "Operator paused all bots",
        actor: str = "operator",
        halt_reason: HaltReason | None = None,
    ) -> SystemMode:
        resolved = halt_reason or (
            HaltReason.WATCHDOG_FAIL_SAFE if actor == "watchdog" else HaltReason.OPERATOR_PAUSE
        )
        return self.transition(
            SystemMode.PAUSED,
            reason=reason,
            actor=actor,
            halt_reason=resolved,
        )

    def halt_risk(
        self,
        *,
        reason: str,
        actor: str = "risk_governor",
        halt_reason: HaltReason = HaltReason.DAILY_LOSS,
    ) -> SystemMode:
        return self.transition(
            SystemMode.HALTED_RISK,
            reason=reason,
            actor=actor,
            severity=AlertSeverity.CRITICAL,
            halt_reason=halt_reason,
        )

    def resume(
        self, *, reason: str = "Operator resumed trading", actor: str = "operator"
    ) -> SystemMode:
        return self.transition(
            SystemMode.RUNNING,
            reason=reason,
            actor=actor,
            severity=AlertSeverity.INFO,
            halt_reason=HaltReason.NONE,
        )

    def emergency_flatten(
        self,
        venues: Mapping[str, VenueAdapter],
        *,
        reason: str,
        triggered_by: str = "operator",
        flatten_run_id: str | None = None,
        max_retries: int = 3,
        retry_delay_seconds: float = 0.05,
        post_mode: SystemMode | None = None,
        halt_reason: HaltReason | None = None,
    ) -> FlattenReport:
        """Freeze all bots, cancel all pending orders, liquidate all open positions, and verify flat."""
        with self._lock:
            run_id = flatten_run_id or f"flat_{uuid.uuid4().hex[:10]}"
            started_at = utc_now_iso()
            resolved_halt = halt_reason or HaltReason.OPERATOR_KILL

            # 1. Immediately transition to EMERGENCY_FLATTEN and broadcast to bridge
            self.transition(
                SystemMode.EMERGENCY_FLATTEN,
                reason=f"EMERGENCY FLATTEN ({run_id}): {reason}",
                actor=triggered_by,
                severity=AlertSeverity.CRITICAL,
                halt_reason=resolved_halt,
            )

            orders_cancelled = 0
            positions_closed = 0
            errors: list[str] = []

            # 2. Cancel all working pending orders first to prevent phantom fills
            for venue_id, venue in venues.items():
                if not venue.is_armed:
                    pending = venue.list_pending_orders()
                    if pending:
                        errors.append(
                            f"Venue '{venue_id}' is READ-ONLY (unarmed): {len(pending)} pending order(s) not cancelled"
                        )
                    continue
                for order in venue.list_pending_orders():
                    ok = venue.cancel_order(order.order_id, reason=f"flatten:{run_id}")
                    if ok:
                        orders_cancelled += 1
                    else:
                        errors.append(f"Failed to cancel order {order.order_id} on {venue_id}")

            # 3. Close all open positions (highest notional risk first) with bounded retries
            for venue_id, venue in venues.items():
                live_positions = venue.list_positions()
                if not live_positions:
                    continue
                if not venue.is_armed:
                    errors.append(
                        f"Venue '{venue_id}' is READ-ONLY (unarmed): {len(live_positions)} open position(s) require manual close or armed venue"
                    )
                    continue

                prioritized = sorted(live_positions, key=lambda p: p.notional_usd, reverse=True)
                for pos in prioritized:
                    closed_ok = False
                    last_msg = ""
                    for attempt in range(1, max(1, max_retries) + 1):
                        rep = venue.close_position(
                            pos.position_id,
                            percent=100.0,
                            reason=f"flatten:{run_id}:try{attempt}",
                        )
                        if rep.ok:
                            closed_ok = True
                            positions_closed += 1
                            break
                        last_msg = rep.message
                        if attempt < max_retries and retry_delay_seconds > 0:
                            time.sleep(retry_delay_seconds)
                    if not closed_ok:
                        errors.append(
                            f"Failed to close {pos.canonical_symbol} ({pos.position_id}) on {venue_id}: {last_msg}"
                        )

            # 4. Post-flatten verification across all venues
            remaining_positions = 0
            for venue in venues.values():
                remaining_positions += len(venue.list_positions())

            verified_flat = remaining_positions == 0 and len(errors) == 0
            completed_at = utc_now_iso()
            report = FlattenReport(
                flatten_run_id=run_id,
                reason=reason,
                triggered_by=triggered_by,
                orders_cancelled=orders_cancelled,
                positions_closed=positions_closed,
                positions_remaining=remaining_positions,
                verified_flat=verified_flat,
                errors=errors,
                started_at=started_at,
                completed_at=completed_at,
            )
            self.store.save_flatten_report(report)
            self.store.append_audit(
                category="KILL_SWITCH",
                severity=AlertSeverity.INFO if verified_flat else AlertSeverity.CRITICAL,
                actor=triggered_by,
                summary=(
                    f"Emergency Flatten {run_id} VERIFIED FLAT "
                    f"(closed={positions_closed}, cancelled={orders_cancelled})"
                    if verified_flat
                    else f"Emergency Flatten {run_id} INCOMPLETE "
                    f"(closed={positions_closed}, remaining={remaining_positions}, errors={len(errors)})"
                ),
                payload=report.to_dict(),
            )
            self._flatten_history_ids.add(run_id)
            if verified_flat and post_mode is not None and post_mode is not SystemMode.EMERGENCY_FLATTEN:
                self.transition(
                    post_mode,
                    reason=reason,
                    actor=triggered_by,
                    severity=AlertSeverity.CRITICAL,
                    halt_reason=resolved_halt,
                )
            return report
