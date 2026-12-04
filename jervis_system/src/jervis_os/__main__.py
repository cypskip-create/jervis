"""CLI entrypoint for Jervis Autonomous Trading System (Phase 1 Control Core)."""

from __future__ import annotations

import argparse
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from .config import SystemConfig
from .domain.models import BridgeIsolationMode, VenueMode
from .engine.supervisor import JervisSupervisor
from .web.server import create_app


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Jervis Autonomous Trading System — Phase 1 Unified Safety & Control Core"
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8790, help="Local port (default 8790)")
    parser.add_argument(
        "--mode",
        choices=["sandbox", "mt5_readonly", "mt5_armed"],
        default="mt5_armed",
        help="Venue mode: mt5_armed (default), mt5_readonly, or sandbox",
    )
    parser.add_argument(
        "--bridge-mode",
        choices=["isolated_sandbox", "live_mt5_common"],
        default="live_mt5_common",
        help="Two-way control bus mode (default: live_mt5_common)",
    )
    parser.add_argument(
        "--data-dir",
        default=str(Path(__file__).resolve().parents[2] / "data"),
        help="Isolated data directory for SQLite audit store and bridge files",
    )
    parser.add_argument(
        "--terminal-path",
        default=None,
        help="Optional MT5 terminal64.exe path (used in mt5_readonly / mt5_armed modes)",
    )
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    args = parser.parse_args()

    cfg = SystemConfig(
        data_dir=Path(args.data_dir),
        venue_mode=VenueMode(args.mode),
        bridge_mode=BridgeIsolationMode(args.bridge_mode),
        mt5_terminal_path=args.terminal_path,
    )
    supervisor = JervisSupervisor(cfg)
    app = create_app(supervisor, start_background_loop=True)

    url = f"http://{args.host}:{args.port}"
    print(f"Jervis Autonomous Trading OS & Terminal running at {url}")
    print(f"  Venue Mode:  {cfg.venue_mode.value}")
    print(f"  Bridge Mode: {cfg.bridge_mode.value} ({cfg.bridge_dir})")
    if cfg.bridge_mode is BridgeIsolationMode.LIVE_MT5_COMMON:
        print("  Live Bot Control: ACTIVE (syncing MT5 history + mirroring jervis_control.cfg)")
    else:
        print("  Live Bot Control: ISOLATED SANDBOX")

    if not args.no_browser:

        def _open() -> None:
            time.sleep(0.9)
            webbrowser.open(url)

        threading.Thread(target=_open, daemon=True).start()

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
