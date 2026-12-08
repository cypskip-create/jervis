"""Crash-safe atomic file bus for two-way Python <-> MT5/Bot IPC.

Safety Isolation:
  - Default mode `ISOLATED_SANDBOX` writes ONLY inside `jervis_system/data/bridge/`.
  - Opt-in mode `LIVE_MT5_COMMON` mirrors into `<MT5 Common\\Files>\\jervis_os\\`, NEVER
    overwriting existing running bots' `jervis_control.cfg`.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from ..domain.models import BotHeartbeat, BridgeIsolationMode, ScannerDecision
from .protocol import ControlPacket, parse_heartbeat_dict, parse_scanner_dict


def _default_mt5_common_jervis_os_dir() -> Path | None:
    appdata = os.environ.get("APPDATA", "").strip()
    if not appdata:
        return None
    base = Path(appdata) / "MetaQuotes" / "Terminal" / "Common" / "Files"
    if base.parent.exists():
        return base / "jervis_os"
    return None


def atomic_write_text(path: Path, text: str) -> None:
    """Write text to a same-directory temp file and atomically replace target with Windows retry."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        last_exc: OSError | None = None
        for attempt in range(8):
            try:
                os.replace(tmp_name, path)
                last_exc = None
                break
            except (PermissionError, OSError) as exc:
                last_exc = exc
                time.sleep(0.015 * (attempt + 1))
        if last_exc is not None:
            raise last_exc
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class AtomicFileBus:
    """Atomic two-way IPC bus: outbound control packets + inbound heartbeats & scanner log."""

    def __init__(
        self,
        bridge_dir: Path,
        *,
        isolation_mode: BridgeIsolationMode = BridgeIsolationMode.ISOLATED_SANDBOX,
        mt5_common_subdir: Path | None = None,
        mirror_legacy_cfg: bool = False,
    ) -> None:
        self.bridge_dir = bridge_dir.resolve()
        self.isolation_mode = isolation_mode
        self.mirror_legacy_cfg = mirror_legacy_cfg
        self.heartbeats_dir = self.bridge_dir / "heartbeats"
        self.control_json_path = self.bridge_dir / "jervis_os_control.json"
        self.control_cfg_path = self.bridge_dir / "jervis_os_control.cfg"
        self.legacy_cfg_path = self.bridge_dir / "jervis_control_compat.cfg"
        self.scanner_log_path = self.bridge_dir / "scanner_events.ndjson"

        self.bridge_dir.mkdir(parents=True, exist_ok=True)
        self.heartbeats_dir.mkdir(parents=True, exist_ok=True)

        self.mt5_mirror_dir: Path | None = None
        if isolation_mode is BridgeIsolationMode.LIVE_MT5_COMMON:
            self.mt5_mirror_dir = mt5_common_subdir or _default_mt5_common_jervis_os_dir()
            if self.mt5_mirror_dir is not None:
                self.mt5_mirror_dir.mkdir(parents=True, exist_ok=True)
                (self.mt5_mirror_dir / "heartbeats").mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._scanner_offsets: dict[Path, int] = {}

    def publish_control(self, packet: ControlPacket) -> None:
        """Atomically publish outbound JSON, v3 checksummed CFG, and backward-compat legacy CFG."""
        json_text = json.dumps(packet.to_dict(), indent=2)
        cfg_text = packet.to_mql5_cfg()
        legacy_text = packet.to_legacy_control_cfg()
        with self._lock:
            atomic_write_text(self.control_json_path, json_text)
            atomic_write_text(self.control_cfg_path, cfg_text)
            atomic_write_text(self.legacy_cfg_path, legacy_text)
            if self.mt5_mirror_dir is not None:
                atomic_write_text(self.mt5_mirror_dir / "jervis_os_control.json", json_text)
                atomic_write_text(self.mt5_mirror_dir / "jervis_os_control.cfg", cfg_text)
                if self.mirror_legacy_cfg:
                    # Only writes Common\Files\jervis_control.cfg when explicitly opted in at cutover
                    atomic_write_text(self.mt5_mirror_dir.parent / "jervis_control.cfg", legacy_text)

    def read_legacy_control_cfg(self) -> dict[str, bool]:
        """Read existing MT5 Common\\Files\\jervis_control.cfg flags so cutover preserves live EA state."""
        if self.mt5_mirror_dir is None:
            return {}
        cfg_path = self.mt5_mirror_dir.parent / "jervis_control.cfg"
        if not cfg_path.exists():
            return {}
        flags: dict[str, bool] = {}
        try:
            for raw in cfg_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw.strip()
                if not line or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().lower()
                if v in ("1", "true", "yes", "on"):
                    flags[k] = True
                elif v in ("0", "false", "no", "off"):
                    flags[k] = False
        except OSError:
            return {}
        return flags

    def read_control_json(self) -> dict[str, Any] | None:
        if not self.control_json_path.exists():
            return None
        try:
            return dict(json.loads(self.control_json_path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            return None

    def write_heartbeat(self, hb: BotHeartbeat) -> None:
        """Used by Python bots (or tests) to atomically write an inbound heartbeat file."""
        target = self.heartbeats_dir / f"{hb.bot_id}.json"
        atomic_write_text(target, json.dumps(hb.to_dict(), indent=2))

    def append_scanner_decision(self, decision: ScannerDecision) -> None:
        """Used by Python bots (or tests) to append a single NDJSON scanner telemetry line."""
        line = json.dumps(decision.to_dict(), separators=(",", ":")) + "\n"
        with self._lock:
            with self.scanner_log_path.open("a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()

    def poll_heartbeats(self) -> list[BotHeartbeat]:
        """Read all inbound bot heartbeat files across local bridge (and optional MT5 mirror)."""
        dirs = [self.heartbeats_dir]
        if self.mt5_mirror_dir is not None:
            mirror_hb = self.mt5_mirror_dir / "heartbeats"
            if mirror_hb.exists():
                dirs.append(mirror_hb)

        latest: dict[str, BotHeartbeat] = {}
        with self._lock:
            for d in dirs:
                for path in sorted(d.glob("*.json")):
                    try:
                        raw = json.loads(path.read_text(encoding="utf-8"))
                        hb = parse_heartbeat_dict(raw)
                        existing = latest.get(hb.bot_id)
                        if existing is None or hb.timestamp >= existing.timestamp:
                            latest[hb.bot_id] = hb
                    except (OSError, json.JSONDecodeError, KeyError, ValueError):
                        continue
        return list(latest.values())

    def poll_scanner_decisions(self) -> list[ScannerDecision]:
        """Incrementally tail append-only NDJSON scanner logs using tracked byte offsets."""
        files = [self.scanner_log_path]
        if self.mt5_mirror_dir is not None:
            files.append(self.mt5_mirror_dir / "scanner_events.ndjson")

        decisions: list[ScannerDecision] = []
        with self._lock:
            for path in files:
                if not path.exists():
                    continue
                size = path.stat().st_size
                offset = self._scanner_offsets.get(path, 0)
                if size < offset:
                    # Log was rotated/truncated -> reset offset
                    offset = 0
                if size == offset:
                    continue
                try:
                    with path.open("rb") as handle:
                        handle.seek(offset)
                        consumed = offset
                        while True:
                            raw_line = handle.readline()
                            if not raw_line:
                                break
                            if not raw_line.endswith(b"\n"):
                                # Partial/torn line still being written; wait for newline on next poll
                                break
                            consumed += len(raw_line)
                            text = raw_line.decode("utf-8", errors="ignore").strip()
                            if not text:
                                continue
                            try:
                                raw = json.loads(text)
                                decisions.append(parse_scanner_dict(raw))
                            except (json.JSONDecodeError, KeyError, ValueError):
                                continue
                        self._scanner_offsets[path] = consumed
                except OSError:
                    continue
        return decisions

    def status_summary(self) -> dict[str, Any]:
        return {
            "isolation_mode": self.isolation_mode.value,
            "bridge_dir": str(self.bridge_dir),
            "control_json_path": str(self.control_json_path),
            "control_cfg_path": str(self.control_cfg_path),
            "mt5_mirror_connected": self.mt5_mirror_dir is not None,
            "mt5_mirror_dir": str(self.mt5_mirror_dir) if self.mt5_mirror_dir else None,
            "mirror_legacy_cfg": self.mirror_legacy_cfg,
        }
