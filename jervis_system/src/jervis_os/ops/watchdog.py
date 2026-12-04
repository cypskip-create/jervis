"""24/7 System Watchdog & Bounded Self-Healing Engine.

Continuously monitors venue connectivity, AlgoTrading status, bot heartbeats, bridge file
freshness, and critical position safety alerts. Applies exponential backoff with a rolling
failure budget to prevent restart storms, degrading cleanly into FAIL_SAFE when limits hit.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from ..domain.models import (
    AccountState,
    AlertSeverity,
    ReconciliationAlert,
    SystemMode,
    utc_now_iso,
)


class WatchdogState(StrEnum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    FAIL_SAFE = "FAIL_SAFE"


@dataclass(slots=True)
class WatchdogConfig:
    enabled: bool = True
    auto_recover: bool = True
    auto_pause_on_fail_safe: bool = True
    max_recoveries_per_window: int = 3
    failure_window_seconds: float = 900.0  # 15 minutes
    base_backoff_seconds: float = 10.0
    max_backoff_seconds: float = 180.0
    auto_resume_clean_probes: int = 6

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "auto_recover": self.auto_recover,
            "auto_pause_on_fail_safe": self.auto_pause_on_fail_safe,
            "max_recoveries_per_window": self.max_recoveries_per_window,
            "failure_window_seconds": self.failure_window_seconds,
            "base_backoff_seconds": self.base_backoff_seconds,
            "max_backoff_seconds": self.max_backoff_seconds,
            "auto_resume_clean_probes": self.auto_resume_clean_probes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WatchdogConfig:
        base = cls()
        return cls(
            enabled=bool(data.get("enabled", base.enabled)),
            auto_recover=bool(data.get("auto_recover", base.auto_recover)),
            auto_pause_on_fail_safe=bool(
                data.get("auto_pause_on_fail_safe", base.auto_pause_on_fail_safe)
            ),
            max_recoveries_per_window=int(
                data.get("max_recoveries_per_window", base.max_recoveries_per_window)
            ),
            failure_window_seconds=float(
                data.get("failure_window_seconds", base.failure_window_seconds)
            ),
            base_backoff_seconds=float(data.get("base_backoff_seconds", base.base_backoff_seconds)),
            max_backoff_seconds=float(data.get("max_backoff_seconds", base.max_backoff_seconds)),
            auto_resume_clean_probes=int(
                data.get("auto_resume_clean_probes", base.auto_resume_clean_probes)
            ),
        )


@dataclass(slots=True)
class ProbeStatus:
    name: str
    ok: bool
    severity: AlertSeverity
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "severity": self.severity.value,
            "detail": self.detail,
        }


@dataclass(slots=True)
class WatchdogSnapshot:
    state: WatchdogState
    previous_state: WatchdogState
    state_changed: bool
    uptime_seconds: float
    checks_total: int
    recoveries_in_window: int
    max_recoveries_per_window: int
    recovery_budget_exhausted: bool
    next_recovery_in_seconds: float
    last_recovery_action: str
    fail_safe_reason: str
    probes: list[ProbeStatus] = field(default_factory=list)
    clean_probes_streak: int = 0
    ready_for_auto_resume: bool = False
    checked_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "previous_state": self.previous_state.value,
            "state_changed": self.state_changed,
            "uptime_seconds": round(self.uptime_seconds, 1),
            "checks_total": self.checks_total,
            "recoveries_in_window": self.recoveries_in_window,
            "max_recoveries_per_window": self.max_recoveries_per_window,
            "recovery_budget_exhausted": self.recovery_budget_exhausted,
            "next_recovery_in_seconds": round(self.next_recovery_in_seconds, 1),
            "last_recovery_action": self.last_recovery_action,
            "fail_safe_reason": self.fail_safe_reason,
            "clean_probes_streak": self.clean_probes_streak,
            "ready_for_auto_resume": self.ready_for_auto_resume,
            "probes": [p.to_dict() for p in self.probes],
            "checked_at": self.checked_at,
        }


class SystemWatchdog:
    """Monitors operational health and performs bounded self-healing with fail-safe protection."""

    def __init__(
        self,
        *,
        config: WatchdogConfig | None = None,
        start_mono: float | None = None,
    ) -> None:
        self.config = config or WatchdogConfig()
        self._lock = threading.RLock()
        self._start_mono = time.monotonic() if start_mono is None else start_mono
        self._state = WatchdogState.HEALTHY
        self._checks_total = 0
        self._recovery_timestamps: deque[float] = deque()
        self._next_recovery_mono = 0.0
        self._last_recovery_action = ""
        self._fail_safe_reason = ""
        self._clean_probes_streak = 0
        self._last_snapshot: WatchdogSnapshot | None = None

    @property
    def state(self) -> WatchdogState:
        with self._lock:
            return self._state

    def reset_budget(self) -> None:
        """Manually clear recovery backoff & failure budget after operator intervention."""
        with self._lock:
            self._recovery_timestamps.clear()
            self._next_recovery_mono = 0.0
            self._fail_safe_reason = ""
            if self._state is WatchdogState.FAIL_SAFE:
                self._state = WatchdogState.DEGRADED

    def _prune_window(self, now_mono: float) -> None:
        cutoff = now_mono - self.config.failure_window_seconds
        while self._recovery_timestamps and self._recovery_timestamps[0] < cutoff:
            self._recovery_timestamps.popleft()

    def check(
        self,
        *,
        system_mode: SystemMode,
        account: AccountState,
        active_alerts: Sequence[ReconciliationAlert],
        control_file_path: Path,
        recovery_callback: Callable[[list[str]], str] | None = None,
        now_mono: float | None = None,
    ) -> WatchdogSnapshot:
        """Run all operational health probes and execute bounded recovery if degraded."""
        ts = time.monotonic() if now_mono is None else now_mono
        with self._lock:
            self._checks_total += 1
            self._prune_window(ts)
            prev_state = self._state

            probes: list[ProbeStatus] = []
            recoverable_issues: list[str] = []
            critical_issues: list[str] = []

            # 1. Venue connectivity probe
            if account.connected:
                probes.append(
                    ProbeStatus(
                        "venue_connectivity",
                        True,
                        AlertSeverity.INFO,
                        f"{account.venue} connected ({account.account_id})",
                    )
                )
            else:
                msg = f"Venue '{account.venue}' disconnected"
                probes.append(ProbeStatus("venue_connectivity", False, AlertSeverity.CRITICAL, msg))
                recoverable_issues.append("venue_disconnected")
                critical_issues.append(msg)

            # 2. AlgoTrading probe
            if account.algo_trading_enabled or system_mode is not SystemMode.RUNNING:
                probes.append(
                    ProbeStatus(
                        "algo_trading",
                        True,
                        AlertSeverity.INFO,
                        "AlgoTrading enabled"
                        if account.algo_trading_enabled
                        else f"Standby ({system_mode.value})",
                    )
                )
            else:
                msg = f"AlgoTrading disabled on '{account.venue}' while RUNNING"
                probes.append(ProbeStatus("algo_trading", False, AlertSeverity.CRITICAL, msg))
                critical_issues.append(msg)

            # 3. Two-way bridge file integrity probe
            if control_file_path.exists() and control_file_path.stat().st_size > 0:
                probes.append(
                    ProbeStatus(
                        "control_bridge",
                        True,
                        AlertSeverity.INFO,
                        f"Control packet present ({control_file_path.name})",
                    )
                )
            else:
                msg = "Control packet missing or empty on disk"
                probes.append(ProbeStatus("control_bridge", False, AlertSeverity.CRITICAL, msg))
                recoverable_issues.append("bridge_missing")
                critical_issues.append(msg)

            # 4. Bot heartbeat freshness probe
            stale_bots = [
                a
                for a in active_alerts
                if a.code == "STALE_HEARTBEAT" and a.severity is AlertSeverity.CRITICAL
            ]
            if not stale_bots:
                probes.append(
                    ProbeStatus(
                        "bot_heartbeats",
                        True,
                        AlertSeverity.INFO,
                        "All active bots reporting on time",
                    )
                )
            else:
                names = ", ".join(a.subject for a in stale_bots)
                msg = f"Stale bot heartbeat(s): {names}"
                probes.append(ProbeStatus("bot_heartbeats", False, AlertSeverity.CRITICAL, msg))
                recoverable_issues.append(f"stale_bots:{names}")
                critical_issues.append(msg)

            # 5. Naked position / safety probe
            naked = [a for a in active_alerts if a.code == "MISSING_SL"]
            if not naked:
                probes.append(
                    ProbeStatus(
                        "position_safety",
                        True,
                        AlertSeverity.INFO,
                        "All open positions SL-protected",
                    )
                )
            else:
                msg = f"{len(naked)} unprotected position(s) missing Stop Loss"
                probes.append(ProbeStatus("position_safety", False, AlertSeverity.CRITICAL, msg))
                recoverable_issues.append("naked_positions")
                critical_issues.append(msg)

            # Evaluate recovery & state transition
            budget_exhausted = (
                len(self._recovery_timestamps) >= self.config.max_recoveries_per_window
            )

            ready_for_auto_resume = False
            if not self.config.enabled:
                self._state = WatchdogState.HEALTHY
                self._fail_safe_reason = ""
                self._clean_probes_streak += 1
            elif not critical_issues:
                self._clean_probes_streak += 1
                self._state = WatchdogState.HEALTHY
                self._fail_safe_reason = ""
                if self._clean_probes_streak >= max(1, self.config.auto_resume_clean_probes):
                    if budget_exhausted:
                        self._recovery_timestamps.clear()
                        self._next_recovery_mono = 0.0
                        budget_exhausted = False
                    ready_for_auto_resume = True
            else:
                self._clean_probes_streak = 0
                # Attempt bounded self-healing if recoverable issues exist and backoff elapsed
                if (
                    self.config.auto_recover
                    and recoverable_issues
                    and recovery_callback is not None
                    and not budget_exhausted
                    and ts >= self._next_recovery_mono
                ):
                    attempt_num = len(self._recovery_timestamps) + 1
                    self._recovery_timestamps.append(ts)
                    backoff = min(
                        self.config.max_backoff_seconds,
                        self.config.base_backoff_seconds * (2 ** (attempt_num - 1)),
                    )
                    self._next_recovery_mono = ts + backoff
                    self._last_recovery_action = (
                        f"Attempt #{attempt_num}: {recovery_callback(recoverable_issues)}"
                    )
                    budget_exhausted = (
                        len(self._recovery_timestamps) >= self.config.max_recoveries_per_window
                    )

                if budget_exhausted:
                    self._state = WatchdogState.FAIL_SAFE
                    self._fail_safe_reason = (
                        f"Recovery budget exhausted ({len(self._recovery_timestamps)}/"
                        f"{self.config.max_recoveries_per_window}): {'; '.join(critical_issues)}"
                    )
                else:
                    self._state = WatchdogState.DEGRADED
                    self._fail_safe_reason = "; ".join(critical_issues)

            next_wait = max(0.0, self._next_recovery_mono - ts)
            snap = WatchdogSnapshot(
                state=self._state,
                previous_state=prev_state,
                state_changed=(self._state is not prev_state),
                uptime_seconds=max(0.0, ts - self._start_mono),
                checks_total=self._checks_total,
                recoveries_in_window=len(self._recovery_timestamps),
                max_recoveries_per_window=self.config.max_recoveries_per_window,
                recovery_budget_exhausted=budget_exhausted,
                next_recovery_in_seconds=next_wait,
                last_recovery_action=self._last_recovery_action,
                fail_safe_reason=self._fail_safe_reason,
                clean_probes_streak=self._clean_probes_streak,
                ready_for_auto_resume=ready_for_auto_resume,
                probes=probes,
            )
            self._last_snapshot = snap
            return snap
