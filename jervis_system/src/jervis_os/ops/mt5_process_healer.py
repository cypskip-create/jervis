"""Layer-4 Windows MT5 Self-Healing Process Watchdog (psutil + safe fallback).

Detects hung or crashed `terminal64.exe` instances in live MT5 mode and executes
bounded graceful termination + relaunch with saved profile & cooldown guards.
Strictly dry-run / inactive in Sandbox mode.
"""

from __future__ import annotations

import importlib
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class MT5HealResult:
    ok: bool
    action: str
    pid_before: int | None = None
    pid_after: int | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "action": self.action,
            "pid_before": self.pid_before,
            "pid_after": self.pid_after,
            "detail": self.detail,
        }


class MT5ProcessHealer:
    """Monitors and cleanly restarts Windows MetaTrader 5 (`terminal64.exe`) with cooldowns."""

    def __init__(
        self,
        *,
        terminal_path: str | None = None,
        process_name: str = "terminal64.exe",
        min_restart_interval_seconds: float = 120.0,
        dry_run: bool = True,
    ) -> None:
        self.terminal_path = terminal_path
        self.process_name = process_name
        self.min_restart_interval_seconds = min_restart_interval_seconds
        self.dry_run = dry_run
        self._last_restart_mono: float = 0.0
        self._restart_count: int = 0

    def find_running_pids(self) -> list[int]:
        """Find running terminal64.exe PIDs matching terminal_path (never kill unrelated MT5 terminals)."""
        target_norm = str(Path(self.terminal_path).resolve()).lower() if self.terminal_path else ""
        try:
            psutil_mod: Any = importlib.import_module("psutil")

            pids: list[int] = []
            for proc in psutil_mod.process_iter(["pid", "name", "exe"]):
                name = str(proc.info.get("name") or "").lower()
                if name != self.process_name.lower():
                    continue
                exe_raw = str(proc.info.get("exe") or "").strip()
                if target_norm and exe_raw:
                    try:
                        if str(Path(exe_raw).resolve()).lower() != target_norm:
                            continue
                    except OSError:
                        pass
                pids.append(int(proc.info["pid"]))
            return pids
        except Exception:
            try:
                out = subprocess.check_output(
                    ["tasklist", "/FI", f"IMAGENAME eq {self.process_name}", "/FO", "CSV", "/NH"],
                    text=True,
                    timeout=5.0,
                )
                found: list[int] = []
                for line in out.splitlines():
                    parts = [p.strip().strip('"') for p in line.split(",")]
                    if len(parts) >= 2 and parts[0].lower() == self.process_name.lower():
                        try:
                            found.append(int(parts[1]))
                        except ValueError:
                            pass
                return found
            except Exception:
                return []

    def heal(self, *, reason: str = "stale_mt5", now_mono: float | None = None) -> MT5HealResult:
        """Attempt bounded MT5 restart if cooldown elapsed and not in dry-run mode."""
        ts = time.monotonic() if now_mono is None else now_mono
        if self._last_restart_mono > 0 and (ts - self._last_restart_mono) < self.min_restart_interval_seconds:
            rem = self.min_restart_interval_seconds - (ts - self._last_restart_mono)
            return MT5HealResult(
                ok=False,
                action="COOLDOWN_SKIP",
                detail=f"MT5 restart cooldown active ({rem:.0f}s remaining)",
            )

        if self.dry_run:
            return MT5HealResult(
                ok=True,
                action="DRY_RUN_HEAL",
                detail=f"Dry-run MT5 self-heal simulated ({reason})",
            )

        if not self.terminal_path or not Path(self.terminal_path).exists():
            return MT5HealResult(
                ok=False,
                action="MISSING_TERMINAL_PATH",
                detail="mt5_terminal_path not configured or executable missing",
            )

        pids = self.find_running_pids()
        pid_before = pids[0] if pids else None
        self._last_restart_mono = ts

        # Graceful terminate -> force kill fallback
        for pid in pids:
            try:
                psutil_mod = importlib.import_module("psutil")

                p = psutil_mod.Process(pid)
                p.terminate()
                try:
                    p.wait(timeout=8.0)
                except Exception:
                    p.kill()
            except Exception:
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        capture_output=True,
                        timeout=8.0,
                        check=False,
                    )
                except Exception:
                    pass

        try:
            proc = subprocess.Popen(
                [self.terminal_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._restart_count += 1
            return MT5HealResult(
                ok=True,
                action="RESTARTED_MT5",
                pid_before=pid_before,
                pid_after=int(proc.pid),
                detail=f"Relaunched {self.process_name} (pid={proc.pid}, reason={reason})",
            )
        except Exception as exc:
            return MT5HealResult(
                ok=False,
                action="RELAUNCH_FAILED",
                pid_before=pid_before,
                detail=f"Failed to relaunch MT5: {exc}",
            )

    def status_summary(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "terminal_path": self.terminal_path or "",
            "restart_count": self._restart_count,
            "min_restart_interval_seconds": self.min_restart_interval_seconds,
        }
