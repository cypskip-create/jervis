"""CLI entrypoint to launch the local Jervis Control Center dashboard."""

from __future__ import annotations

import argparse
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from .mt5_reader import ReadOnlyMT5Reader
from .server import create_app


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Jervis Local Trading Control Center, MT5 Report & Trading Journal"
    )
    parser.add_argument(
        "--host",
        type=str,
        default="127.0.0.1",
        help="Bind host (default 127.0.0.1)",
    )
    parser.add_argument("--port", type=int, default=8787, help="Local port (default 8787)")
    parser.add_argument(
        "--data-dir",
        type=str,
        default="data",
        help="Directory for SQLite journal DB and bot control JSON/CFG files",
    )
    parser.add_argument(
        "--terminal-path",
        type=str,
        default=None,
        help="Optional explicit MT5 terminal64.exe path (blank auto-attaches to open MT5)",
    )
    parser.add_argument(
        "--open",
        dest="open_browser",
        action="store_true",
        help="Automatically open the dashboard in your default browser",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Auto-reload server when dashboard Python files change",
    )
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}"
    print(f"Jervis Control Center starting at {url} (bots untouched)")

    if args.open_browser:
        def _open() -> None:
            time.sleep(1.2)
            webbrowser.open(url)

        threading.Thread(target=_open, daemon=True).start()

    if args.reload and args.data_dir == "data" and args.terminal_path is None:
        uvicorn.run(
            "trading_platform.dashboard.server:create_app",
            factory=True,
            host=args.host,
            port=args.port,
            reload=True,
            reload_dirs=[str(Path(__file__).resolve().parent)],
            log_level="warning",
        )
    else:
        reader = ReadOnlyMT5Reader(terminal_path=args.terminal_path)
        app = create_app(data_dir=Path(args.data_dir), reader=reader)
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
