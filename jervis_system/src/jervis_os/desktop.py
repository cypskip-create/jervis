"""Native Windows Desktop Application for Jervis Terminal (WebView2 / PyWebView).

Modeled after Gloomberb's native desktop shell:
  - Runs the Jervis FastAPI + Uvicorn + MT5 Supervisor engine in-process.
  - Opens a native Windows Edge WebView2 window (no browser tabs/URL bar, obsidian dark chrome).
  - Applies Windows 10/11 DWM Immersive Dark Titlebar, dark obsidian caption color,
    dedicated AppUserModelID taskbar identity, and custom amber/obsidian Jervis `.ico` icon.
  - Persists & restores remembered window frame (`desktop-window.json`: x, y, width, height, maximized).
  - Exposes a JS<->Python native bridge (`window.pywebview.api`) for:
      * Multi-monitor detached windows (`open_detached_window`)
      * Native fullscreen (`toggle_fullscreen`)
      * Always-on-top pinning (`toggle_always_on_top`)
      * Opening the local data folder in Explorer (`open_data_folder`)
  - Cleanly shuts down Uvicorn & JervisSupervisor when the main window closes.
"""

from __future__ import annotations

import ctypes
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import zlib
from pathlib import Path
from typing import Any

import uvicorn

from .config import SystemConfig
from .domain.models import BridgeIsolationMode, VenueMode
from .engine.supervisor import JervisSupervisor
from .web.server import create_app

APP_USER_MODEL_ID = "Jervis.AutonomousTerminal.Desktop.2"
DEFAULT_MIN_WIDTH = 1024
DEFAULT_MIN_HEIGHT = 680
DEFAULT_WIDTH = 1480
DEFAULT_HEIGHT = 920
FRAME_FILE_NAME = "desktop-window.json"


# ---------------------------------------------------------------------- Icon Generation (Pure Stdlib PNG-in-ICO)
def _make_png_rgba(size: int) -> bytes:
    """Render a crisp obsidian + amber institutional 'J' icon PNG at *size* x *size*."""
    bg = (15, 16, 18, 255)        # #0f1012
    panel = (22, 25, 31, 255)     # #16191f
    amber = (255, 153, 0, 255)    # #ff9900
    amber_hi = (255, 190, 72, 255)
    green = (0, 210, 106, 255)    # #00d26a live status dot

    rows = bytearray()
    pad = max(1, size // 12)
    border = max(1, size // 18)
    radius = max(2, size // 5)

    for y in range(size):
        rows.append(0)  # PNG filter type 0
        for x in range(size):
            # Rounded square mask
            dx = max(0, max(pad + radius - x, x - (size - 1 - pad - radius)))
            dy = max(0, max(pad + radius - y, y - (size - 1 - pad - radius)))
            in_box = (x >= pad and x < size - pad and y >= pad and y < size - pad) and (
                dx * dx + dy * dy <= radius * radius
            )
            if not in_box:
                rows.extend((0, 0, 0, 0))
                continue

            # Outer amber accent ring
            in_inner = (
                x >= pad + border
                and x < size - pad - border
                and y >= pad + border
                and y < size - pad - border
                and (
                    max(0, max(pad + radius - x, x - (size - 1 - pad - radius))) ** 2
                    + max(0, max(pad + radius - y, y - (size - 1 - pad - radius))) ** 2
                    <= max(1, radius - border) ** 2
                )
            )
            if not in_inner:
                rows.extend(amber)
                continue

            # Normalized coordinates [0..1] inside icon
            nx = x / float(size)
            ny = y / float(size)

            # Geometric 'J' glyph: top bar + right stem + lower hook
            in_j_top = 0.34 <= nx <= 0.69 and 0.25 <= ny <= 0.35
            in_j_stem = 0.54 <= nx <= 0.66 and 0.25 <= ny <= 0.68
            in_j_base = 0.34 <= nx <= 0.66 and 0.62 <= ny <= 0.74
            in_j_hook = 0.30 <= nx <= 0.42 and 0.54 <= ny <= 0.72
            # Live green pulse dot in top-right corner
            dot_dx = nx - 0.75
            dot_dy = ny - 0.25
            in_dot = (dot_dx * dot_dx + dot_dy * dot_dy) <= (0.055 * 0.055)

            if in_dot:
                rows.extend(green)
            elif in_j_top or in_j_stem or in_j_base or in_j_hook:
                rows.extend(amber_hi if ny < 0.42 else amber)
            else:
                rows.extend(panel if (x + y) % 2 == 0 else bg)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=9)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def ensure_app_icon(icon_path: Path) -> Path:
    """Ensure a valid multi-resolution Windows `.ico` file exists at *icon_path*."""
    if icon_path.exists() and icon_path.stat().st_size > 200:
        return icon_path
    icon_path.parent.mkdir(parents=True, exist_ok=True)
    sizes = (16, 32, 48, 64, 128, 256)
    images = [_make_png_rgba(s) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = bytearray()
    for sz, png in zip(sizes, images, strict=True):
        dim = 0 if sz >= 256 else sz
        entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset))
        offset += len(png)
    icon_path.write_bytes(header + bytes(entries) + b"".join(images))
    return icon_path


# ---------------------------------------------------------------------- Remembered Window Frame
def load_window_frame(data_dir: Path) -> dict[str, Any]:
    """Load last saved window geometry (`desktop-window.json`), falling back to clean defaults."""
    defaults: dict[str, Any] = {
        "x": None,
        "y": None,
        "width": DEFAULT_WIDTH,
        "height": DEFAULT_HEIGHT,
        "maximized": False,
    }
    path = data_dir / FRAME_FILE_NAME
    try:
        if not path.exists():
            return defaults
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return defaults
        w = int(raw.get("width", DEFAULT_WIDTH))
        h = int(raw.get("height", DEFAULT_HEIGHT))
        x = raw.get("x")
        y = raw.get("y")
        return {
            "x": int(x) if isinstance(x, (int, float)) and -2000 <= x <= 8000 else None,
            "y": int(y) if isinstance(y, (int, float)) and -1000 <= y <= 4000 else None,
            "width": max(DEFAULT_MIN_WIDTH, min(3840, w)),
            "height": max(DEFAULT_MIN_HEIGHT, min(2160, h)),
            "maximized": bool(raw.get("maximized", False)),
        }
    except Exception:
        return defaults


def save_window_frame(data_dir: Path, frame: dict[str, Any]) -> None:
    """Persist window geometry cleanly to `<data_dir>/desktop-window.json`."""
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        path = data_dir / FRAME_FILE_NAME
        tmp = data_dir / f".{FRAME_FILE_NAME}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(frame, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


# ---------------------------------------------------------------------- Windows Native Dark Chrome & Icon
def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def _apply_windows_dark_chrome(
    window_title: str, icon_path: Path, hwnd_override: int = 0
) -> None:
    """Apply Windows 10/11 immersive dark titlebar, obsidian caption color, and custom `.ico`."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi

        hwnd = int(hwnd_override or 0)
        if not hwnd:
            for _ in range(30):
                hwnd = int(user32.FindWindowW(None, window_title))
                if hwnd:
                    break
                time.sleep(0.08)
        if not hwnd:
            return

        # DWMWA_USE_IMMERSIVE_DARK_MODE (20 for Win10 20H1+/Win11, 19 fallback)
        dark_val = ctypes.c_int(1)
        for attr in (20, 19):
            dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(dark_val), ctypes.sizeof(dark_val)
            )
        # DWMWA_CAPTION_COLOR (35): COLORREF 0x00BBGGRR -> #0f1012 => 0x0012100F
        caption_color = ctypes.c_int(0x0012100F)
        dwmapi.DwmSetWindowAttribute(
            hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color)
        )
        # DWMWA_TEXT_COLOR (36): #e6edf3 => 0x00F3EDE6
        text_color = ctypes.c_int(0x00F3EDE6)
        dwmapi.DwmSetWindowAttribute(
            hwnd, 36, ctypes.byref(text_color), ctypes.sizeof(text_color)
        )

        # Apply custom .ico for taskbar (ICON_BIG=1) and titlebar (ICON_SMALL=0)
        if icon_path.exists():
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            LR_DEFAULTSIZE = 0x0040
            WM_SETICON = 0x0080
            hicon_big = user32.LoadImageW(
                0, str(icon_path), IMAGE_ICON, 48, 48, LR_LOADFROMFILE
            )
            hicon_small = user32.LoadImageW(
                0, str(icon_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE | LR_DEFAULTSIZE
            )
            if hicon_big:
                user32.SendMessageW(hwnd, WM_SETICON, 1, hicon_big)
            if hicon_small:
                user32.SendMessageW(hwnd, WM_SETICON, 0, hicon_small)

        # Force non-client frame repaint so dark caption renders immediately
        SWP_FLAGS = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_FLAGS)
    except Exception:
        pass


def _extract_hwnd(win: Any) -> int:
    try:
        native = getattr(win, "native", None)
        handle = getattr(native, "Handle", None)
        if handle is not None:
            return int(handle.ToInt64())
    except Exception:
        pass
    return 0


# ---------------------------------------------------------------------- Port & Health Utilities
def _pick_available_port(host: str, preferred_port: int) -> int:
    for candidate in range(preferred_port, preferred_port + 16):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, candidate))
                return candidate
            except OSError:
                continue
    return preferred_port


def _wait_for_server(url: str, timeout_s: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/state", timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


# ---------------------------------------------------------------------- Native JS <-> Python Bridge
class JervisDesktopBridge:
    """Exposed inside the Desktop WebView as `window.pywebview.api`.

    CRITICAL: Every internal attribute MUST be prefixed with `_` so PyWebView's
    recursive JS-API introspector ONLY exposes the public RPC methods below and
    never traverses WinForms `.native` window handles!
    """

    def __init__(
        self,
        *,
        base_url: str,
        data_dir: Path,
        icon_path: Path,
        account_label: str,
    ) -> None:
        self._base_url = base_url
        self._data_dir = data_dir
        self._icon_path = icon_path
        self._account_label = account_label
        self._main_window: Any = None
        self._detached_windows: list[Any] = []
        self._on_top = False

    def get_desktop_info(self) -> dict[str, Any]:
        return {
            "desktop": True,
            "runtime": "Windows WebView2 (PyWebView)",
            "base_url": self._base_url,
            "account": self._account_label,
            "windows_open": 1 + len(self._detached_windows),
            "always_on_top": self._on_top,
        }

    def open_detached_window(
        self,
        view_id: str = "workbench",
        title: str = "",
    ) -> dict[str, Any]:
        """Pop out any Jervis view into an independent multi-monitor desktop window."""
        import webview

        clean_view = (view_id or "workbench").strip().lower()
        win_title = title.strip() or f"Jervis Terminal — {clean_view.upper()}"
        target_url = f"{self._base_url}/?desktop=1&view={clean_view}"
        win = webview.create_window(
            title=win_title,
            url=target_url,
            width=1280,
            height=820,
            min_size=(960, 620),
            background_color="#0f1012",
            js_api=self,
        )
        if win is None:
            return {"ok": False, "error": "Failed to create detached window"}
        self._detached_windows.append(win)

        def _on_closed() -> None:
            if win in self._detached_windows:
                self._detached_windows.remove(win)

        def _on_child_shown() -> None:
            threading.Thread(
                target=_apply_windows_dark_chrome,
                args=(win_title, self._icon_path, _extract_hwnd(win)),
                daemon=True,
            ).start()

        win.events.closed += _on_closed
        win.events.shown += _on_child_shown
        return {"ok": True, "title": win_title, "view": clean_view}

    def toggle_fullscreen(self) -> dict[str, Any]:
        if self._main_window is not None:
            self._main_window.toggle_fullscreen()
        return {"ok": True}

    def toggle_always_on_top(self) -> dict[str, Any]:
        self._on_top = not self._on_top
        if self._main_window is not None:
            self._main_window.on_top = self._on_top
        return {"ok": True, "always_on_top": self._on_top}

    def open_data_folder(self) -> dict[str, Any]:
        try:
            if sys.platform == "win32":
                os.startfile(str(self._data_dir))
            return {"ok": True, "path": str(self._data_dir)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def save_text_file(self, filename: str, content: str) -> dict[str, Any]:
        """Save exported CSV/Pine/text content cleanly from WebView2 without broken blob links."""
        safe_name = Path(filename or "jervis_export.csv").name
        try:
            target: Path | None = None
            if self._main_window is not None:
                try:
                    import webview

                    save_mode = getattr(getattr(webview, "FileDialog", None), "SAVE", None)
                    if save_mode is None:
                        save_mode = getattr(webview, "SAVE_DIALOG", None)
                    if save_mode is not None:
                        chosen = self._main_window.create_file_dialog(
                            save_mode,
                            directory=str(Path.home() / "Downloads"),
                            save_filename=safe_name,
                        )
                        if chosen is None or (isinstance(chosen, (list, tuple)) and not chosen):
                            return {"ok": False, "cancelled": True}
                        chosen_path = chosen[0] if isinstance(chosen, (list, tuple)) else chosen
                        if chosen_path:
                            target = Path(str(chosen_path))
                except Exception:
                    target = None
            if target is None:
                dl_dir = Path.home() / "Downloads"
                dl_dir.mkdir(parents=True, exist_ok=True)
                target = dl_dir / safe_name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(str(content or ""), encoding="utf-8")
            return {"ok": True, "path": str(target)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------- Edge/Chrome --app Fallback
def _launch_chromium_app_fallback(url: str, data_dir: Path) -> bool:
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    ]
    exe = next((p for p in candidates if p.exists()), None)
    if exe is None:
        return False
    profile_dir = data_dir / "desktop_app_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [
            str(exe),
            f"--app={url}/?desktop=1",
            f"--user-data-dir={profile_dir}",
            "--window-size=1480,920",
        ]
    )
    proc.wait()
    return True


def _ensure_std_streams(log_dir: Path) -> Path:
    """Ensure `sys.stdout` & `sys.stderr` are valid writable streams under `pythonw.exe`."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "desktop.log"
    if sys.stdout is None or sys.stderr is None:
        fh = open(log_path, "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        if sys.stdout is None:
            sys.stdout = fh
        if sys.stderr is None:
            sys.stderr = fh
    return log_path


def _show_error_dialog(title: str, message: str) -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x00000010)
    except Exception:
        pass


# ---------------------------------------------------------------------- Main Desktop Entrypoint
def run_desktop_app(
    *,
    host: str = "0.0.0.0",
    port: int = 8790,
    mode: str = "mt5_armed",
    bridge_mode: str = "live_mt5_common",
    data_dir: Path | None = None,
    terminal_path: str | None = None,
    initial_view: str = "dashboard",
    auto_connect_mobile: bool = True,
) -> None:
    """Start Jervis engine in-process and open the native Windows WebView2 Desktop App."""
    _set_windows_app_id()
    local_app_data = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "JervisTerminal"
    log_path = _ensure_std_streams(local_app_data)
    resolved_data = (data_dir or (Path(__file__).resolve().parents[2] / "data")).resolve()
    icon_path = ensure_app_icon(
        Path(__file__).resolve().parent / "web" / "static" / "jervis_icon.ico"
    )
    actual_port = _pick_available_port(host, port)
    client_host = "127.0.0.1" if host in {"0.0.0.0", "::", ""} else host
    base_url = f"http://{client_host}:{actual_port}"

    try:
        cfg = SystemConfig(
            data_dir=resolved_data,
            venue_mode=VenueMode(mode),
            bridge_mode=BridgeIsolationMode(bridge_mode),
            mt5_terminal_path=terminal_path,
        )
        supervisor = JervisSupervisor(cfg)
        app = create_app(supervisor, start_background_loop=True)
        gw = getattr(app.state, "connect_gateway", None)
        if gw is not None:
            gw.port = actual_port
            # Pre-warm outbound cloudflared HTTP/2 tunnel IN PARALLEL while uvicorn boots (~5s faster reconnect!)
            if auto_connect_mobile:
                gw.start_background_connect(auto_tunnel=True)
        uv_config = uvicorn.Config(
            app,
            host=host,
            port=actual_port,
            log_level="warning",
            log_config=None,
            use_colors=False,
            access_log=False,
            timeout_graceful_shutdown=2,
        )
        server = uvicorn.Server(uv_config)
    except Exception as exc:
        print(f"[Jervis Desktop] Fatal startup error: {exc}", flush=True)
        _show_error_dialog(
            "Jervis Terminal — Startup Error",
            f"Could not start Jervis Terminal:\n\n{exc}\n\nLog: {log_path}",
        )
        raise

    server_thread = threading.Thread(
        target=server.run,
        name="jervis-desktop-uvicorn",
        daemon=True,
    )
    server_thread.start()

    acct = supervisor._last_account
    acct_label = f"{acct.broker_server} (#{acct.account_login})" if acct.broker_server else acct.account_id
    print(f"Jervis Terminal Desktop starting at {base_url} ({acct_label})", flush=True)
    if not _wait_for_server(base_url, timeout_s=20.0):
        print(f"[Jervis Desktop] Local server did not respond within 20s at {base_url}", flush=True)
    elif auto_connect_mobile and gw is not None:
        # Server is ready — immediately push fresh heartbeat so watching phones reconnect in <1s!
        threading.Thread(target=gw.push_discovery_heartbeat, kwargs={"online": True}, daemon=True).start()

    win_title = f"Jervis Terminal — {acct_label}"
    frame = load_window_frame(resolved_data)
    start_url = (
        f"{base_url}/?desktop=1&view={initial_view}"
        if initial_view and initial_view != "dashboard"
        else f"{base_url}/?desktop=1"
    )

    try:
        import webview

        bridge = JervisDesktopBridge(
            base_url=base_url,
            data_dir=resolved_data,
            icon_path=icon_path,
            account_label=acct_label,
        )
        window = webview.create_window(
            title=win_title,
            url=start_url,
            width=int(frame["width"]),
            height=int(frame["height"]),
            x=frame["x"],
            y=frame["y"],
            min_size=(DEFAULT_MIN_WIDTH, DEFAULT_MIN_HEIGHT),
            maximized=bool(frame["maximized"]),
            background_color="#0f1012",
            js_api=bridge,
        )
        if window is None:
            raise RuntimeError("WebView2 failed to initialize main desktop window")
        bridge._main_window = window

        def _persist_frame() -> None:
            try:
                save_window_frame(
                    resolved_data,
                    {
                        "x": int(window.x),
                        "y": int(window.y),
                        "width": max(DEFAULT_MIN_WIDTH, int(window.width)),
                        "height": max(DEFAULT_MIN_HEIGHT, int(window.height)),
                        "maximized": False,
                    },
                )
            except Exception:
                pass

        def _on_shown() -> None:
            threading.Thread(
                target=_apply_windows_dark_chrome,
                args=(win_title, icon_path, _extract_hwnd(window)),
                daemon=True,
            ).start()

        def _on_closing() -> None:
            _persist_frame()
            for child in list(bridge._detached_windows):
                try:
                    child.destroy()
                except Exception:
                    pass

        window.events.shown += _on_shown
        window.events.closing += _on_closing

        storage_dir = resolved_data / "desktop_webview2_profile"
        storage_dir.mkdir(parents=True, exist_ok=True)
        webview.start(
            gui="edgechromium" if sys.platform == "win32" else None,
            private_mode=False,
            storage_path=str(storage_dir),
            icon=str(icon_path),
        )
    except Exception as exc:
        print(f"[Jervis Desktop] WebView2 fallback ({exc}); launching Chromium app window...", flush=True)
        _launch_chromium_app_fallback(base_url, resolved_data)
    finally:
        if gw is not None:
            gw.stop_background_connect()
        server.should_exit = True
        supervisor.request_shutdown()
        supervisor.stop()
        server_thread.join(timeout=3.0)
        print("Jervis Desktop stopped cleanly.", flush=True)
