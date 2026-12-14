"""Unified CLI entrypoint for the Jervis Autonomous Trading System."""

from __future__ import annotations

import argparse
import asyncio
import threading
import time
import webbrowser
from pathlib import Path
from types import FrameType

import uvicorn

from .config import SystemConfig
from .domain.models import BridgeIsolationMode, VenueMode
from .engine.supervisor import JervisSupervisor
from .ops.connect_gateway import render_qr_terminal
from .web.server import create_app


class _JervisServer(uvicorn.Server):
    """Uvicorn server that tears down active SSE streams immediately on Ctrl+C."""

    def __init__(self, config: uvicorn.Config, supervisor: JervisSupervisor) -> None:
        super().__init__(config)
        self._supervisor = supervisor

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        if not self.should_exit:
            print("\nStopping Jervis Trading System...", flush=True)
            self._supervisor.request_shutdown()
        super().handle_exit(sig, frame)


def main() -> None:
    parser = argparse.ArgumentParser(description="Jervis Autonomous Trading System")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    parser.add_argument("--lan", action="store_true", help="Bind 0.0.0.0 for Jervis Connect LAN mobile access (like t3 serve --lan)")
    parser.add_argument("--tunnel", action="store_true", help="Start Cloudflare Quick Tunnel & print live mobile pairing code")
    parser.add_argument("--port", type=int, default=8790, help="Local port (default 8790)")
    parser.add_argument(
        "--mode",
        choices=["sandbox", "mt5_readonly", "mt5_armed"],
        default="mt5_armed",
        help="Venue mode (default: mt5_armed)",
    )
    parser.add_argument(
        "--bridge-mode",
        choices=["isolated_sandbox", "live_mt5_common"],
        default="live_mt5_common",
        help="Two-way EA control bus mode (default: live_mt5_common)",
    )
    parser.add_argument(
        "--data-dir",
        default=str(Path(__file__).resolve().parents[2] / "data"),
        help="Data directory for SQLite store and bridge files",
    )
    parser.add_argument(
        "--terminal-path",
        default=None,
        help="Optional MT5 terminal64.exe path",
    )
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    parser.add_argument("--desktop", action="store_true", help="Launch inside native Jervis Desktop App window")
    args = parser.parse_args()

    if args.desktop:
        from .desktop import run_desktop_app

        # Native desktop app always binds 0.0.0.0 so phone auto-connects with zero terminal commands
        desktop_host = "0.0.0.0" if (args.lan or args.host == "127.0.0.1") else args.host
        run_desktop_app(
            host=desktop_host,
            port=args.port,
            mode=args.mode,
            bridge_mode=args.bridge_mode,
            data_dir=Path(args.data_dir),
            terminal_path=args.terminal_path,
        )
        return

    cfg = SystemConfig(
        data_dir=Path(args.data_dir),
        venue_mode=VenueMode(args.mode),
        bridge_mode=BridgeIsolationMode(args.bridge_mode),
        mt5_terminal_path=args.terminal_path,
    )
    supervisor = JervisSupervisor(cfg)
    app = create_app(supervisor, start_background_loop=True)

    bind_host = "0.0.0.0" if args.lan else args.host
    uv_config = uvicorn.Config(
        app,
        host=bind_host,
        port=args.port,
        log_level="warning",
        timeout_graceful_shutdown=2,
    )
    server = _JervisServer(uv_config, supervisor)

    url = f"http://{bind_host if bind_host != '0.0.0.0' else '127.0.0.1'}:{args.port}"
    acct = supervisor._last_account
    acct_label = f"{acct.broker_server} (#{acct.account_login})" if acct.broker_server else acct.account_id
    print(f"Jervis Trading System running at {url}", flush=True)
    print(f"  MT5 Account: {acct_label}", flush=True)

    gw = getattr(app.state, "connect_gateway", None)
    if gw is not None:
        gw.port = args.port
        if args.tunnel:
            t_res = gw.start_cloudflare_quick_tunnel()
            if t_res.get("url"):
                print(f"  Jervis Connect Tunnel: {t_res['url']}/mobile/", flush=True)
            else:
                print(f"  Jervis Connect Tunnel Note: {t_res.get('error', 'Not started')}", flush=True)
        if args.lan or args.tunnel:
            ticket = gw.create_pairing_ticket()
            print("", flush=True)
            print("  === Jervis Connect (Scan QR with iPhone Camera, or enter 6-digit code) ===", flush=True)
            qr_ascii = render_qr_terminal(ticket["mobile_web_url"])
            if qr_ascii:
                for line in qr_ascii.splitlines():
                    print(f"  {line}", flush=True)
            print(f"  Pair Code:   {ticket['display_code']}  (valid 10 min)", flush=True)
            print(f"  1-Tap Link:  {ticket['mobile_web_url']}", flush=True)
            print(f"  Mobile App:  {ticket['primary_url']}/mobile/", flush=True)
            if ticket["primary_url"].startswith("http://"):
                print("  Tip: On local Wi-Fi use http:// (not https://) in Safari.", flush=True)
            print("", flush=True)

    print("  Press Ctrl+C to stop.", flush=True)

    if not args.no_browser:

        def _open() -> None:
            time.sleep(0.8)
            if not supervisor.is_stopping:
                webbrowser.open(url)

        threading.Thread(target=_open, daemon=True).start()

    try:
        server.run()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        supervisor.stop()
        print("Jervis stopped cleanly.", flush=True)


if __name__ == "__main__":
    main()
