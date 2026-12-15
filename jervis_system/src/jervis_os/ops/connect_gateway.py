"""Jervis Connect Gateway — T3 Connect-Inspired Remote Host Bridge & Simple Device Pairing.

Clean, effortless pairing modeled directly on T3 Code + T3 Connect:
  1. Simple 6-digit numeric pairing code (e.g. `482 913`, 10-minute TTL) — no long secrets to type.
  2. Short 1-tap auto-pair URL (`http://<host>:<port>/m/482913`) & scannable QR code.
  3. Zero-code Host Approval flow (`request_device_access` -> host clicks Approve -> phone auto-connects).
  4. Multi-Route Hybrid Reachability:
       - Priority 1: Direct Wi-Fi LAN (`http://<lan-ip>:<port>`)
       - Priority 2: Tailscale / WireGuard Mesh (`http://100.x.y.z:<port>`)
       - Priority 3: Cloudflare Zero-Port Tunnel (`https://<slug>.trycloudflare.com` or custom domain)
       - Priority 4: Self-Hostable Jervis Connect Relay (`mobile/relay/relay_server.py`)
  5. Cryptographic Security:
       - SHA-256 hashed device bearer tokens (raw tokens never persisted)
       - 30-day rolling inactivity expiry + instant remote revocation
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ..domain.models import utc_now_iso

_TRYCLOUDFLARE_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
_SIX_DIGIT_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
_LEGACY_CODE_RE = re.compile(r"(JRV-[A-Z0-9]{4})", re.IGNORECASE)
_CLOUDFLARED_WIN_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"


def _local_cloudflared_bin_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "JervisTerminal" / "bin"
        return base / "cloudflared.exe"
    return Path.home() / ".local" / "bin" / "cloudflared"


def find_cloudflared_exe() -> str | None:
    """Locate `cloudflared` in PATH, Jervis local bin, or standard Windows install paths."""
    found = shutil.which("cloudflared")
    if found:
        return found
    candidates = [_local_cloudflared_bin_path()]
    if sys.platform == "win32":
        candidates.extend(
            [
                Path(r"C:\Program Files (x86)\cloudflared\cloudflared.exe"),
                Path(r"C:\Program Files\cloudflared\cloudflared.exe"),
            ]
        )
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def ensure_cloudflared_installed() -> str | None:
    """Return path to `cloudflared`, automatically downloading official binary if missing on Windows."""
    existing = find_cloudflared_exe()
    if existing:
        return existing
    if sys.platform != "win32":
        return None
    dest = _local_cloudflared_bin_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".exe.part")
    try:
        req = urllib.request.Request(_CLOUDFLARED_WIN_URL, headers={"User-Agent": "JervisConnect/2.0"})
        with urllib.request.urlopen(req, timeout=45.0) as resp, open(tmp, "wb") as fh:
            shutil.copyfileobj(resp, fh)
        if tmp.stat().st_size > 1_000_000:
            tmp.replace(dest)
            return str(dest)
        tmp.unlink(missing_ok=True)
    except Exception:
        tmp.unlink(missing_ok=True)
    return None


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def normalize_pairing_code(raw: str) -> str:
    """Extract a clean pairing code from raw digits, spaced digits (`482 913`), legacy `JRV-XXXX`, or a full URL."""
    text = (raw or "").strip()
    if not text:
        return ""
    # Strip query/hash wrappers if a user pasted a full URL or query fragment
    if "://" in text or "/m/" in text or "code=" in text or "token=" in text:
        try:
            parsed = urllib.parse.urlparse(text if "://" in text else f"http://local/?{text.lstrip('?#')}")
            qs = urllib.parse.parse_qs(parsed.query)
            frag = urllib.parse.parse_qs(parsed.fragment)
            for key in ("code", "token", "pair"):
                val = (qs.get(key) or frag.get(key) or [""])[0].strip()
                if val:
                    text = val
                    break
            else:
                # Check /m/<code> path
                m_path = re.search(r"/m/([A-Za-z0-9-]+)", parsed.path)
                if m_path:
                    text = m_path.group(1)
        except Exception:
            pass
    # Handle accidental trailing `&secret=...`
    if "&" in text:
        text = text.split("&", 1)[0].strip()
    compact = re.sub(r"[\s\-]+", "", text).upper()
    if re.fullmatch(r"\d{6}", compact):
        return compact
    m_legacy = _LEGACY_CODE_RE.search(text.upper())
    if m_legacy:
        return m_legacy.group(1).upper()
    m_digits = _SIX_DIGIT_RE.search(compact)
    if m_digits:
        return m_digits.group(1)
    return text.strip().upper()


def format_pairing_code(code: str) -> str:
    """Format a 6-digit code as `482 913` for easy reading."""
    clean = re.sub(r"\s+", "", code or "")
    if len(clean) == 6 and clean.isdigit():
        return f"{clean[:3]} {clean[3:]}"
    return clean


def render_qr_svg(content: str) -> str | None:
    """Render a crisp SVG QR code using optional pure-Python `segno`."""
    try:
        import segno  # type: ignore[import-untyped]

        qr = segno.make(content, error="m")
        buf = io.BytesIO()
        qr.save(buf, kind="svg", scale=6, border=2, xmldecl=False, dark="#0a0a0a", light="#ffffff")
        return buf.getvalue().decode("utf-8")
    except Exception:
        return None


def render_qr_terminal(content: str) -> str:
    """Render a compact Unicode half-block QR code for PowerShell/terminal display."""
    try:
        import segno  # type: ignore[import-untyped]

        qr = segno.make(content, error="l")
        buf = io.StringIO()
        qr.terminal(out=buf, compact=True, border=2)
        return buf.getvalue()
    except Exception:
        return ""


def _detect_lan_ipv4() -> str:
    """Detect primary LAN IPv4 address without transmitting any external packets."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = str(s.getsockname()[0])
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    try:
        host_ip = socket.gethostbyname(socket.gethostname())
        if host_ip and not host_ip.startswith("127."):
            return host_ip
    except Exception:
        pass
    return "127.0.0.1"


def _detect_tailscale_ip() -> str | None:
    """Detect a local Tailscale CGNAT IPv4 (100.64.0.0/10) if active on the host."""
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        for info in infos:
            ip = str(info[4][0])
            parts = ip.split(".")
            if len(parts) == 4 and parts[0] == "100":
                second = int(parts[1])
                if 64 <= second <= 127:
                    return ip
    except Exception:
        pass
    return None


class JervisConnectGateway:
    """Persistent device-pairing, zero-code approval queue, token verification & tunnel manager."""

    PAIRING_TTL_SECONDS = 600  # 10 minutes (matches T3 Connect)
    ACCESS_REQUEST_TTL_SECONDS = 300  # 5 minutes for tap-to-approve requests
    SESSION_IDLE_DAYS = 30  # 30-day rolling inactivity expiry

    def __init__(self, db_path: Path, *, port: int = 8790) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.port = int(port)
        self._lock = threading.RLock()
        self._tunnel_proc: subprocess.Popen[str] | None = None
        self._tunnel_live_url: str = os.getenv("JERVIS_TUNNEL_URL", "").strip()
        self._tunnel_verified_url: str = self._tunnel_live_url
        self._tunnel_error: str = ""
        self._direct_ws_thread: threading.Thread | None = None
        self._direct_tunnel_connected: bool = False
        self._direct_proxy_url: str = ""
        self._direct_tunnel_error: str = ""
        self._beacon_stop = threading.Event()
        self._beacon_thread: threading.Thread | None = None
        self._beacon_last_ok_at: str = ""
        self._beacon_last_error: str = ""
        # Short-lived in-memory claimable tokens for zero-code host-approved access requests
        self._pending_claims: dict[str, dict[str, Any]] = {}
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS connect_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pairing_tickets (
                    code TEXT PRIMARY KEY,
                    secret_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    auto_approve INTEGER NOT NULL DEFAULT 1,
                    used_at TEXT,
                    used_by_device_id TEXT
                );
                CREATE TABLE IF NOT EXISTS paired_devices (
                    device_id TEXT PRIMARY KEY,
                    device_name TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    last_ip TEXT NOT NULL DEFAULT '',
                    expires_at REAL NOT NULL
                );
                """
            )
            if not self._get_meta(conn, "host_id"):
                self._set_meta(conn, "host_id", f"jrv-host-{uuid.uuid4().hex[:10]}")
            if not self._get_meta(conn, "host_name"):
                self._set_meta(conn, "host_name", socket.gethostname() or "Jervis-Host")
            if not self._get_meta(conn, "require_device_approval"):
                self._set_meta(conn, "require_device_approval", "0")
            if not self._get_meta(conn, "custom_tunnel_url"):
                self._set_meta(conn, "custom_tunnel_url", os.getenv("JERVIS_TUNNEL_URL", "").strip())
            if not self._get_meta(conn, "custom_relay_url"):
                self._set_meta(conn, "custom_relay_url", os.getenv("JERVIS_RELAY_URL", "").strip())
            if not self._get_meta(conn, "discovery_worker_url"):
                self._set_meta(conn, "discovery_worker_url", os.getenv("JERVIS_DISCOVERY_URL", "").strip().rstrip("/"))
            if not self._get_meta(conn, "beacon_secret"):
                self._set_meta(conn, "beacon_secret", secrets.token_urlsafe(24))
            conn.commit()

    @staticmethod
    def _get_meta(conn: sqlite3.Connection, key: str, default: str = "") -> str:
        row = conn.execute("SELECT value FROM connect_meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default

    @staticmethod
    def _set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            "INSERT INTO connect_meta(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def get_host_identity(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            return {
                "host_id": self._get_meta(conn, "host_id"),
                "host_name": self._get_meta(conn, "host_name"),
                "require_device_approval": self._get_meta(conn, "require_device_approval") == "1",
                "custom_tunnel_url": self._get_meta(conn, "custom_tunnel_url"),
                "custom_relay_url": self._get_meta(conn, "custom_relay_url"),
                "discovery_worker_url": self._get_meta(conn, "discovery_worker_url"),
            }

    def _get_beacon_secret(self) -> str:
        with self._lock, self._connect() as conn:
            return self._get_meta(conn, "beacon_secret")

    def register_discovery_worker(self, url: str) -> None:
        """Auto-save the Cloudflare Worker origin when a remote phone pairs from it."""
        clean = (url or "").strip().rstrip("/")
        if not clean.startswith("https://"):
            return
        # Never register ephemeral trycloudflare tunnel URLs or localhost as the persistent discovery worker
        lower = clean.lower()
        if "trycloudflare.com" in lower or "localhost" in lower or "127.0.0.1" in lower:
            return
        with self._lock, self._connect() as conn:
            self._set_meta(conn, "discovery_worker_url", clean)
            conn.commit()
        threading.Thread(target=self.push_discovery_heartbeat, daemon=True).start()

    def update_settings(
        self,
        *,
        host_name: str | None = None,
        require_device_approval: bool | None = None,
        custom_tunnel_url: str | None = None,
        custom_relay_url: str | None = None,
        discovery_worker_url: str | None = None,
    ) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            if host_name is not None and host_name.strip():
                self._set_meta(conn, "host_name", host_name.strip()[:64])
            if require_device_approval is not None:
                self._set_meta(conn, "require_device_approval", "1" if require_device_approval else "0")
            if custom_tunnel_url is not None:
                self._set_meta(conn, "custom_tunnel_url", custom_tunnel_url.strip().rstrip("/"))
            if custom_relay_url is not None:
                self._set_meta(conn, "custom_relay_url", custom_relay_url.strip().rstrip("/"))
            if discovery_worker_url is not None:
                self._set_meta(conn, "discovery_worker_url", discovery_worker_url.strip().rstrip("/"))
            conn.commit()
        if discovery_worker_url:
            threading.Thread(target=self.push_discovery_heartbeat, daemon=True).start()
        return self.get_host_identity()

    def discover_routes(self, *, request_base_url: str | None = None) -> list[dict[str, Any]]:
        """Return prioritized T3-Connect-style multi-route table for the phone client."""
        ident = self.get_host_identity()
        lan_ip = _detect_lan_ipv4()
        ts_ip = _detect_tailscale_ip()
        routes: list[dict[str, Any]] = []

        if self._direct_proxy_url:
            routes.append(
                {
                    "id": "direct_ws_relay",
                    "kind": "DIRECT_WS_RELAY",
                    "label": "Jervis Instant Tunnel",
                    "url": self._direct_proxy_url.rstrip("/"),
                    "priority": 1,
                    "encrypted": True,
                    "active": self._direct_tunnel_connected,
                }
            )
        if lan_ip != "127.0.0.1":
            routes.append(
                {
                    "id": "lan",
                    "kind": "DIRECT_LAN",
                    "label": "Wi-Fi (Local Network)",
                    "url": f"http://{lan_ip}:{self.port}",
                    "priority": 2,
                    "encrypted": False,
                    "active": True,
                }
            )
        if ts_ip:
            routes.append(
                {
                    "id": "tailscale",
                    "kind": "TAILSCALE_MESH",
                    "label": "Tailscale",
                    "url": f"http://{ts_ip}:{self.port}",
                    "priority": 3,
                    "encrypted": True,
                    "active": True,
                }
            )

        live_tunnel = self._tunnel_live_url or ident["custom_tunnel_url"]
        if live_tunnel:
            routes.append(
                {
                    "id": "cloudflare_tunnel",
                    "kind": "CLOUDFLARE_TUNNEL",
                    "label": "Cloudflare Tunnel",
                    "url": live_tunnel.rstrip("/"),
                    "priority": 4,
                    "encrypted": True,
                    "active": True,
                }
            )

        if ident["custom_relay_url"]:
            routes.append(
                {
                    "id": "jervis_relay",
                    "kind": "JERVIS_RELAY",
                    "label": "Jervis Relay",
                    "url": ident["custom_relay_url"].rstrip("/"),
                    "priority": 4,
                    "encrypted": True,
                    "active": True,
                }
            )

        if not routes and request_base_url:
            routes.append(
                {
                    "id": "local",
                    "kind": "LOOPBACK",
                    "label": "Local Host",
                    "url": request_base_url.rstrip("/"),
                    "priority": 5,
                    "encrypted": False,
                    "active": True,
                }
            )
        return routes

    def create_pairing_ticket(
        self,
        *,
        preferred_base_url: str | None = None,
        auto_approve: bool | None = None,
    ) -> dict[str, Any]:
        """Generate a simple 6-digit pairing code (e.g. `482 913`) + short 1-tap `/m/<code>` URL."""
        ident = self.get_host_identity()
        now_ts = time.time()
        expires_ts = now_ts + self.PAIRING_TTL_SECONDS
        approve_flag = (not ident["require_device_approval"]) if auto_approve is None else bool(auto_approve)

        with self._lock, self._connect() as conn:
            # Prune expired tickets to keep codes clean
            conn.execute("DELETE FROM pairing_tickets WHERE expires_at < ?", (now_ts,))
            # Generate collision-free 6-digit code
            code = ""
            for _ in range(12):
                candidate = f"{secrets.randbelow(900000) + 100000}"
                exists = conn.execute("SELECT 1 FROM pairing_tickets WHERE code = ?", (candidate,)).fetchone()
                if exists is None:
                    code = candidate
                    break
            if not code:
                code = f"{secrets.randbelow(900000) + 100000}"

            conn.execute(
                "INSERT INTO pairing_tickets(code, secret_hash, created_at, expires_at, auto_approve) "
                "VALUES (?, ?, ?, ?, ?)",
                (code, "", utc_now_iso(), expires_ts, 1 if approve_flag else 0),
            )
            conn.commit()

        routes = self.discover_routes(request_base_url=preferred_base_url)
        # Prefer HTTPS remote tunnel if active, otherwise LAN URL
        remote_first = next(
            (r["url"] for r in routes if r["kind"] in {"CLOUDFLARE_TUNNEL", "JERVIS_RELAY", "TAILSCALE_MESH"}),
            None,
        )
        primary_url = (preferred_base_url.rstrip("/") if preferred_base_url else None) or remote_first or (
            routes[0]["url"] if routes else f"http://127.0.0.1:{self.port}"
        )

        discovery_url = (ident.get("discovery_worker_url") or "").strip().rstrip("/")
        if discovery_url.startswith("https://") and primary_url.startswith("https://"):
            short_url = f"{discovery_url}/#code={code}&host={urllib.parse.quote(primary_url, safe='')}"
        else:
            short_url = f"{primary_url}/m/{code}"
        deep_link = f"jervis://pair?{urllib.parse.urlencode({'url': short_url})}"

        # Publish short-lived 6-digit code -> live tunnel mapping so phone can pair with 6 digits ONLY!
        if discovery_url.startswith("https://"):
            threading.Thread(
                target=self._publish_code_to_discovery,
                args=(code, discovery_url, primary_url),
                daemon=True,
            ).start()

        return {
            "code": code,
            "display_code": format_pairing_code(code),
            "host_id": ident["host_id"],
            "host_name": ident["host_name"],
            "primary_url": primary_url,
            "routes": routes,
            "deep_link": deep_link,
            "mobile_web_url": short_url,
            "qr_svg_url": f"/api/connect/pair/qr.svg?code={code}",
            "auto_approve": approve_flag,
            "expires_in_seconds": self.PAIRING_TTL_SECONDS,
            "expires_at": datetime.fromtimestamp(expires_ts, tz=UTC).isoformat(),
        }

    def redeem_pairing_ticket(
        self,
        *,
        code: str,
        device_name: str,
        platform: str = "mobile",
        fingerprint: str = "",
        secret: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        """Exchange a valid 6-digit pairing code for a device-bound bearer token."""
        norm_code = normalize_pairing_code(code)
        if not norm_code:
            raise ValueError("Enter the 6-digit pairing code shown on your computer.")
        now_ts = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM pairing_tickets WHERE code = ?", (norm_code,)).fetchone()
            if row is None:
                raise ValueError("Invalid pairing code. Check the 6-digit code on your computer.")
            if row["used_at"] is not None:
                raise ValueError("This pairing code was already used. Generate a new code on your computer.")
            if float(row["expires_at"]) < now_ts:
                raise ValueError("Pairing code expired (10-minute limit). Generate a new one on your computer.")
            stored_secret_hash = str(row["secret_hash"] or "")
            if stored_secret_hash and secret and _sha256_hex(secret.strip()) != stored_secret_hash:
                raise ValueError("Pairing secret mismatch.")

            device_id = f"dev_{uuid.uuid4().hex[:12]}"
            raw_token = f"jrv_dev_{secrets.token_urlsafe(32)}"
            token_hash = _sha256_hex(raw_token)
            fp = fingerprint.strip()[:128] or _sha256_hex(f"{device_id}:{device_name}:{platform}")[:24]
            auto_ok = int(row["auto_approve"]) == 1
            status = "ACTIVE" if auto_ok else "PENDING_APPROVAL"
            now_iso = utc_now_iso()
            exp_ts = (datetime.now(UTC) + timedelta(days=self.SESSION_IDLE_DAYS)).timestamp()

            conn.execute(
                "INSERT INTO paired_devices(device_id, device_name, platform, fingerprint, token_hash, status, created_at, last_seen_at, last_ip, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    device_id,
                    device_name.strip()[:64] or "iPhone",
                    platform.strip().lower()[:24] or "mobile",
                    fp,
                    token_hash,
                    status,
                    now_iso,
                    now_iso,
                    client_ip[:64],
                    exp_ts,
                ),
            )
            conn.execute(
                "UPDATE pairing_tickets SET used_at = ?, used_by_device_id = ? WHERE code = ?",
                (now_iso, device_id, norm_code),
            )
            conn.commit()

        ident = self.get_host_identity()
        return {
            "device_id": device_id,
            "device_name": device_name.strip()[:64] or "iPhone",
            "status": status,
            "requires_host_approval": status == "PENDING_APPROVAL",
            "device_token": raw_token,
            "fingerprint": fp,
            "host_id": ident["host_id"],
            "host_name": ident["host_name"],
            "routes": self.discover_routes(),
        }

    def request_device_access(
        self,
        *,
        device_name: str,
        platform: str = "mobile",
        fingerprint: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        """Zero-code T3-Connect-style tap-to-approve flow: phone requests access, host clicks Approve."""
        now_ts = time.time()
        device_id = f"dev_{uuid.uuid4().hex[:12]}"
        request_id = f"req_{secrets.token_urlsafe(16)}"
        verify_digits = f"{secrets.randbelow(9000) + 1000}"
        raw_token = f"jrv_dev_{secrets.token_urlsafe(32)}"
        token_hash = _sha256_hex(raw_token)
        clean_name = (device_name.strip()[:56] or "iPhone")
        label = f"{clean_name} (#{verify_digits})"
        fp = fingerprint.strip()[:128] or _sha256_hex(f"{device_id}:{clean_name}:{platform}")[:24]
        now_iso = utc_now_iso()
        exp_ts = (datetime.now(UTC) + timedelta(days=self.SESSION_IDLE_DAYS)).timestamp()

        with self._lock, self._connect() as conn:
            # Prune expired in-memory pending claims
            stale = [k for k, v in self._pending_claims.items() if float(v["expires_at"]) < now_ts]
            for k in stale:
                self._pending_claims.pop(k, None)

            conn.execute(
                "INSERT INTO paired_devices(device_id, device_name, platform, fingerprint, token_hash, status, created_at, last_seen_at, last_ip, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    device_id,
                    label,
                    platform.strip().lower()[:24] or "mobile",
                    fp,
                    token_hash,
                    "PENDING_APPROVAL",
                    now_iso,
                    now_iso,
                    client_ip[:64],
                    exp_ts,
                ),
            )
            conn.commit()
            self._pending_claims[request_id] = {
                "device_id": device_id,
                "device_name": label,
                "raw_token": raw_token,
                "fingerprint": fp,
                "verify_code": verify_digits,
                "expires_at": now_ts + self.ACCESS_REQUEST_TTL_SECONDS,
            }

        ident = self.get_host_identity()
        return {
            "request_id": request_id,
            "device_id": device_id,
            "device_name": label,
            "verify_code": verify_digits,
            "status": "PENDING_APPROVAL",
            "host_id": ident["host_id"],
            "host_name": ident["host_name"],
            "expires_in_seconds": self.ACCESS_REQUEST_TTL_SECONDS,
        }

    def poll_device_access(self, request_id: str) -> dict[str, Any]:
        """Poll a zero-code access request; delivers the device token once after host approves."""
        now_ts = time.time()
        with self._lock:
            claim = self._pending_claims.get(request_id)
            if claim is None:
                raise KeyError("Access request expired or not found. Tap Request Access again.")
            if float(claim["expires_at"]) < now_ts:
                self._pending_claims.pop(request_id, None)
                raise KeyError("Access request timed out. Tap Request Access again.")

            with self._connect() as conn:
                row = conn.execute(
                    "SELECT status, device_name FROM paired_devices WHERE device_id = ?",
                    (claim["device_id"],),
                ).fetchone()
            if row is None:
                self._pending_claims.pop(request_id, None)
                raise KeyError("Device request was removed on host.")

            status = str(row["status"])
            if status == "PENDING_APPROVAL":
                return {
                    "status": "PENDING_APPROVAL",
                    "device_id": claim["device_id"],
                    "verify_code": claim["verify_code"],
                }
            if status == "REVOKED":
                self._pending_claims.pop(request_id, None)
                return {"status": "REVOKED", "device_id": claim["device_id"]}

            # Approved! Consume the claim and hand over the token once.
            self._pending_claims.pop(request_id, None)
            ident = self.get_host_identity()
            return {
                "status": "ACTIVE",
                "device_id": claim["device_id"],
                "device_name": str(row["device_name"]),
                "device_token": claim["raw_token"],
                "fingerprint": claim["fingerprint"],
                "host_id": ident["host_id"],
                "host_name": ident["host_name"],
                "routes": self.discover_routes(),
            }

    def verify_device_token(self, raw_token: str, *, client_ip: str = "") -> tuple[bool, str, dict[str, Any] | None]:
        """Validate bearer/cookie token against SQLite hashes, rolling 30-day TTL & revocation state."""
        tok = raw_token.strip()
        if not tok:
            return False, "MISSING_TOKEN", None
        th = _sha256_hex(tok)
        now_ts = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM paired_devices WHERE token_hash = ?", (th,)).fetchone()
            if row is None:
                return False, "INVALID_TOKEN", None
            status = str(row["status"])
            if status == "REVOKED":
                return False, "DEVICE_REVOKED", None
            if status == "PENDING_APPROVAL":
                return False, "PENDING_HOST_APPROVAL", None
            if float(row["expires_at"]) < now_ts:
                return False, "SESSION_EXPIRED_REPAIR_REQUIRED", None
            new_exp = (datetime.now(UTC) + timedelta(days=self.SESSION_IDLE_DAYS)).timestamp()
            conn.execute(
                "UPDATE paired_devices SET last_seen_at = ?, last_ip = ?, expires_at = ? WHERE device_id = ?",
                (utc_now_iso(), client_ip[:64], new_exp, row["device_id"]),
            )
            conn.commit()
            return True, "OK", {
                "device_id": row["device_id"],
                "device_name": row["device_name"],
                "platform": row["platform"],
                "fingerprint": row["fingerprint"],
            }

    def list_devices(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT device_id, device_name, platform, fingerprint, status, created_at, last_seen_at, last_ip, expires_at "
                "FROM paired_devices ORDER BY created_at DESC"
            ).fetchall()
            return [
                {
                    "device_id": r["device_id"],
                    "device_name": r["device_name"],
                    "platform": r["platform"],
                    "fingerprint": r["fingerprint"],
                    "status": r["status"],
                    "created_at": r["created_at"],
                    "last_seen_at": r["last_seen_at"],
                    "last_ip": r["last_ip"],
                    "expires_at": datetime.fromtimestamp(float(r["expires_at"]), tz=UTC).isoformat(),
                }
                for r in rows
            ]

    def set_device_status(self, device_id: str, status: str) -> dict[str, Any]:
        if status not in {"ACTIVE", "REVOKED"}:
            raise ValueError("Status must be ACTIVE or REVOKED")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE paired_devices SET status = ? WHERE device_id = ?",
                (status, device_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"Unknown device_id: {device_id}")
            conn.commit()
        return next(d for d in self.list_devices() if d["device_id"] == device_id)

    def start_cloudflare_quick_tunnel(self, *, auto_install: bool = True) -> dict[str, Any]:
        """Spawn a zero-config outbound `cloudflared` tunnel to expose localhost securely anywhere."""
        with self._lock:
            if self._tunnel_proc is not None and self._tunnel_proc.poll() is None and self._tunnel_live_url:
                return {"running": True, "installed": True, "url": self._tunnel_live_url, "provider": "cloudflared"}
            # Reap any dead/stale child process cleanly before spawning a fresh tunnel
            if self._tunnel_proc is not None:
                try:
                    self._tunnel_proc.terminate()
                except Exception:
                    pass
                self._tunnel_proc = None

            exe = ensure_cloudflared_installed() if auto_install else find_cloudflared_exe()
            if not exe:
                self._tunnel_error = "cloudflared CLI not installed. Install with: winget install Cloudflare.cloudflared"
                return {
                    "running": False,
                    "installed": False,
                    "url": "",
                    "error": self._tunnel_error,
                    "install_hint": "winget install Cloudflare.cloudflared",
                }
            self._tunnel_error = ""
            self._tunnel_live_url = ""
            self._tunnel_verified_url = ""
            popen_kwargs: dict[str, Any] = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "text": True,
                "bufsize": 1,
            }
            if sys.platform == "win32":
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

            proc = subprocess.Popen(
                [
                    exe,
                    "tunnel",
                    "--url",
                    f"http://127.0.0.1:{self.port}",
                    "--protocol",
                    "http2",
                    "--edge-ip-version",
                    "4",
                    "--no-autoupdate",
                ],
                **popen_kwargs,
            )
            self._tunnel_proc = proc

            def _is_dns_globally_propagated(hostname: str) -> bool:
                """Verify via Google/Cloudflare DoH that the fresh trycloudflare hostname resolves globally (prevents iOS 120s NXDOMAIN cache!)."""
                for doh_url in (
                    f"https://dns.google/resolve?name={urllib.parse.quote(hostname)}&type=A",
                    f"https://cloudflare-dns.com/dns-query?name={urllib.parse.quote(hostname)}&type=A",
                ):
                    try:
                        req = urllib.request.Request(
                            doh_url,
                            headers={"Accept": "application/dns-json", "User-Agent": "JervisConnect/2.0"},
                        )
                        with urllib.request.urlopen(req, timeout=2.0) as resp:
                            if resp.status == 200:
                                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                                if int(data.get("Status", 3)) == 0 and data.get("Answer"):
                                    return True
                                return False
                    except Exception:
                        continue
                return True  # DoH unreachable -> rely on direct HTTPS 200 OK check

            def _verify_and_beacon(candidate_url: str) -> None:
                """Check DoH FIRST (prevents Windows local DNS from caching NXDOMAIN!), then verify HTTPS 200 OK before beaconing."""
                parsed = urllib.parse.urlparse(candidate_url)
                hostname = parsed.hostname or ""
                ping_url = f"{candidate_url.rstrip('/')}/api/connect/ping"
                deadline_v = time.monotonic() + 30.0
                dns_ok = False
                while time.monotonic() < deadline_v and not self._beacon_stop.is_set():
                    # Step 1: Check global DNS via DoH FIRST so Windows OS resolver never caches premature NXDOMAIN!
                    if not dns_ok and hostname:
                        dns_ok = _is_dns_globally_propagated(hostname)
                        if not dns_ok:
                            time.sleep(0.5)
                            continue
                    # Step 2: Now probe HTTPS /api/connect/ping cleanly
                    try:
                        req = urllib.request.Request(ping_url, headers={"User-Agent": "JervisConnect/2.0"})
                        with urllib.request.urlopen(req, timeout=2.5) as resp:
                            if 200 <= resp.status < 300:
                                with self._lock:
                                    if self._tunnel_live_url == candidate_url:
                                        self._tunnel_verified_url = candidate_url
                                self.push_discovery_heartbeat(online=True)
                                return
                    except Exception:
                        pass
                    time.sleep(0.5)

            def _watch_stdout() -> None:
                if proc.stdout is None:
                    return
                for line in proc.stdout:
                    m = _TRYCLOUDFLARE_RE.search(line)
                    if m:
                        new_url = m.group(0)
                        changed = False
                        with self._lock:
                            if self._tunnel_live_url != new_url:
                                self._tunnel_live_url = new_url
                                changed = True
                        if changed:
                            threading.Thread(target=_verify_and_beacon, args=(new_url,), daemon=True).start()

            threading.Thread(target=_watch_stdout, name="jervis-cloudflared-watch", daemon=True).start()

        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            if self._tunnel_live_url:
                break
            time.sleep(0.15)
        return {
            "running": self._tunnel_proc is not None and self._tunnel_proc.poll() is None,
            "installed": True,
            "url": self._tunnel_live_url,
            "provider": "cloudflared",
        }

    def stop_cloudflare_quick_tunnel(self) -> dict[str, Any]:
        with self._lock:
            if self._tunnel_proc is not None and self._tunnel_proc.poll() is None:
                self._tunnel_proc.terminate()
                try:
                    self._tunnel_proc.wait(timeout=3.0)
                except Exception:
                    self._tunnel_proc.kill()
            self._tunnel_proc = None
            self._tunnel_live_url = ""
            self._tunnel_verified_url = ""
        return {"running": False, "url": ""}

    def _publish_code_to_discovery(self, code: str, discovery_url: str, primary_url: str) -> None:
        """Publish ephemeral 6-digit code -> live tunnel route to Cloudflare Worker for code-only pairing."""
        ident = self.get_host_identity()
        lan_ip = _detect_lan_ipv4()
        tunnel_url = (
            self._direct_proxy_url
            or self._tunnel_verified_url
            or self._tunnel_live_url
            or ident.get("custom_tunnel_url")
            or (primary_url if primary_url.startswith("https://") else "")
        )
        payload = {
            "code": code,
            "host_id": ident["host_id"],
            "host_name": ident["host_name"],
            "tunnel_url": tunnel_url,
            "lan_url": f"http://{lan_ip}:{self.port}" if lan_ip != "127.0.0.1" else "",
        }
        try:
            req = urllib.request.Request(
                f"{discovery_url.rstrip('/')}/_connect/register-code",
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json", "User-Agent": "JervisConnect/2.0"},
            )
            with urllib.request.urlopen(req, timeout=4.0):
                pass
        except Exception:
            pass

    def push_discovery_heartbeat(self, *, online: bool = True) -> bool:
        """Beacon live host routes (tunnel + LAN) to the Cloudflare Worker discovery registry."""
        ident = self.get_host_identity()
        worker_url = (ident.get("discovery_worker_url") or "").strip().rstrip("/")
        if not worker_url.startswith("https://"):
            return False
        secret = self._get_beacon_secret()
        lan_ip = _detect_lan_ipv4()
        ts_ip = _detect_tailscale_ip()
        # Prefer permanent zero-DNS Direct WebSocket Proxy URL; otherwise only verified trycloudflare URL!
        tunnel_url = self._direct_proxy_url or self._tunnel_verified_url or ident.get("custom_tunnel_url") or ""
        if online and not tunnel_url and self._tunnel_live_url:
            return False
        payload = {
            "host_id": ident["host_id"],
            "host_name": ident["host_name"],
            "beacon_secret": secret,
            "online": online,
            "tunnel_url": tunnel_url,
            "lan_url": f"http://{lan_ip}:{self.port}" if lan_ip != "127.0.0.1" else "",
            "tailscale_url": f"http://{ts_ip}:{self.port}" if ts_ip else "",
            "port": self.port,
            "updated_at": utc_now_iso(),
        }
        endpoint = f"{worker_url}/_connect/{'heartbeat' if online else 'offline'}"
        try:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                endpoint,
                data=data,
                method="POST",
                headers={"Content-Type": "application/json", "User-Agent": "JervisConnect/2.0"},
            )
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                ok = 200 <= resp.status < 300
                if ok:
                    self._beacon_last_ok_at = utc_now_iso()
                    self._beacon_last_error = ""
                return ok
        except Exception as exc:
            self._beacon_last_error = str(exc)[:140]
            return False

    def _start_direct_ws_tunnel(self) -> None:
        """Maintain a persistent sub-second outbound WebSocket tunnel to the user's Cloudflare Worker Durable Object.

        Eliminates random trycloudflare subdomains, DNS propagation delays, iOS NXDOMAIN lockouts, and CORS preflights!
        """
        if self._direct_ws_thread is not None and self._direct_ws_thread.is_alive():
            return

        def _thread_main() -> None:
            import asyncio

            try:
                import httpx
                import websockets
            except Exception as exc:
                self._direct_tunnel_error = f"Missing ws/httpx dep: {exc}"
                return

            async def _runner() -> None:
                backoff = 0.5
                while not self._beacon_stop.is_set():
                    ident = self.get_host_identity()
                    worker_url = (ident.get("discovery_worker_url") or "").strip().rstrip("/")
                    if not worker_url.startswith("https://"):
                        await asyncio.sleep(3.0)
                        continue

                    host_id = ident["host_id"]
                    secret = self._get_beacon_secret()
                    lan_ip = _detect_lan_ipv4()
                    lan_url = f"http://{lan_ip}:{self.port}" if lan_ip != "127.0.0.1" else ""
                    qs = urllib.parse.urlencode(
                        {
                            "secret": secret,
                            "host_name": ident["host_name"],
                            "lan_url": lan_url,
                            "port": str(self.port),
                        }
                    )
                    ws_url = f"{worker_url.replace('https://', 'wss://', 1)}/_connect/tunnel/{urllib.parse.quote(host_id)}?{qs}"
                    local_base = f"http://127.0.0.1:{self.port}"

                    # Wait until local FastAPI/Uvicorn is actually listening before announcing host online!
                    local_ready = False
                    try:
                        async with httpx.AsyncClient(base_url=local_base, timeout=1.2) as probe_http:
                            r_p = await probe_http.get("/api/connect/ping")
                            local_ready = 200 <= r_p.status_code < 300
                    except Exception:
                        local_ready = False
                    if not local_ready:
                        await asyncio.sleep(0.15)
                        continue

                    try:
                        async with (
                            httpx.AsyncClient(base_url=local_base, timeout=22.0) as local_http,
                            websockets.connect(ws_url, ping_interval=20, ping_timeout=15, max_size=8 * 1024 * 1024) as ws,
                        ):
                            backoff = 0.5
                            self._direct_tunnel_connected = True
                            self._direct_proxy_url = f"{worker_url}/_connect/proxy/{host_id}"
                            self._direct_tunnel_error = ""
                            self._beacon_last_ok_at = utc_now_iso()
                            self._beacon_last_error = ""
                            watcher_count = 0
                            live_task: asyncio.Task[None] | None = None

                            async def _handle_http_req(msg: dict[str, Any]) -> None:
                                req_id = str(msg.get("id") or "")
                                method = str(msg.get("method") or "GET").upper()
                                path = str(msg.get("path") or "/")
                                fwd_hdrs = dict(msg.get("headers") or {})
                                fwd_hdrs["x-jervis-remote"] = "1"
                                body_str = msg.get("body") or ""
                                try:
                                    r = await local_http.request(
                                        method,
                                        path,
                                        headers=fwd_hdrs,
                                        content=body_str.encode("utf-8") if (body_str and method not in {"GET", "HEAD"}) else None,
                                    )
                                    resp_hdrs = {}
                                    ct = r.headers.get("content-type")
                                    if ct:
                                        resp_hdrs["Content-Type"] = ct
                                    payload = {
                                        "type": "http_res",
                                        "id": req_id,
                                        "status": r.status_code,
                                        "headers": resp_hdrs,
                                        "body": r.text,
                                    }
                                except Exception as exc:
                                    payload = {
                                        "type": "http_res",
                                        "id": req_id,
                                        "status": 502,
                                        "headers": {"Content-Type": "application/json"},
                                        "body": json.dumps({"ok": False, "error": f"LOCAL_PROXY_ERROR: {exc}"}),
                                    }
                                try:
                                    await ws.send(json.dumps(payload))
                                except Exception:
                                    pass

                            async def _live_pusher() -> None:
                                """Push live lightweight state ticks ONLY while at least one phone is actively watching!"""
                                last_sig = ""
                                while not self._beacon_stop.is_set() and watcher_count > 0:
                                    try:
                                        r = await local_http.get("/api/state", timeout=4.0)
                                        if r.status_code == 200:
                                            st = r.json()
                                            acct = st.get("account") or {}
                                            pos = st.get("positions") or []
                                            sig = f"{acct.get('equity')}|{acct.get('floating_pnl')}|{len(pos)}|{(st.get('system') or {}).get('mode')}"
                                            if sig != last_sig:
                                                last_sig = sig
                                                await ws.send(
                                                    json.dumps(
                                                        {
                                                            "type": "live_event",
                                                            "event": "quotes_tick",
                                                            "data": {
                                                                "account": acct,
                                                                "positions": pos,
                                                                "system": st.get("system"),
                                                                "timestamp": st.get("timestamp"),
                                                            },
                                                        }
                                                    )
                                                )
                                    except Exception:
                                        pass
                                    await asyncio.sleep(2.0)

                            try:
                                while not self._beacon_stop.is_set():
                                    try:
                                        raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                                    except TimeoutError:
                                        continue
                                    if isinstance(raw, bytes):
                                        raw = raw.decode("utf-8", errors="ignore")
                                    if raw == "pong":
                                        continue
                                    try:
                                        msg = json.loads(raw)
                                    except Exception:
                                        continue
                                    if not isinstance(msg, dict):
                                        continue
                                    mtype = msg.get("type")
                                    if mtype == "http_req":
                                        asyncio.create_task(_handle_http_req(msg))
                                    elif mtype in {"tunnel_ready", "watchers"}:
                                        watcher_count = int(msg.get("watchers", msg.get("count", 0)) or 0)
                                        if watcher_count > 0 and (live_task is None or live_task.done()):
                                            live_task = asyncio.create_task(_live_pusher())
                                        elif watcher_count <= 0 and live_task is not None and not live_task.done():
                                            live_task.cancel()
                            finally:
                                if live_task is not None and not live_task.done():
                                    live_task.cancel()
                    except Exception as exc:
                        self._direct_tunnel_error = str(exc)[:140]
                    finally:
                        self._direct_tunnel_connected = False

                    if not self._beacon_stop.is_set():
                        await asyncio.sleep(backoff)
                        backoff = min(3.0, backoff * 1.6)

            try:
                asyncio.run(_runner())
            except Exception:
                pass

        self._direct_ws_thread = threading.Thread(target=_thread_main, name="jervis-direct-ws-tunnel", daemon=True)
        self._direct_ws_thread.start()

    def start_background_connect(self, *, auto_tunnel: bool = True) -> None:
        """Auto-manage instant Direct WebSocket Tunnel (zero DNS!) + optional cloudflared fallback."""
        self._beacon_stop.clear()
        # 1. Start Direct Durable Object WebSocket Tunnel immediately (~250ms, zero DNS, zero trycloudflare!)
        self._start_direct_ws_tunnel()

        if self._beacon_thread is not None and self._beacon_thread.is_alive():
            return

        def _loop() -> None:
            while not self._beacon_stop.is_set():
                try:
                    # Only spawn cloudflared backup if user hasn't configured a discovery worker OR direct tunnel isn't connected after initial grace
                    ident = self.get_host_identity()
                    has_worker = (ident.get("discovery_worker_url") or "").startswith("https://")
                    if auto_tunnel and not has_worker:
                        proc_dead = self._tunnel_proc is None or self._tunnel_proc.poll() is not None
                        if proc_dead:
                            self.start_cloudflare_quick_tunnel(auto_install=True)
                    if self._direct_tunnel_connected or self._tunnel_verified_url or not auto_tunnel:
                        self.push_discovery_heartbeat(online=True)
                except Exception:
                    pass
                self._beacon_stop.wait(15.0)

        self._beacon_thread = threading.Thread(target=_loop, name="jervis-connect-beacon", daemon=True)
        self._beacon_thread.start()

    def stop_background_connect(self) -> None:
        """Gracefully notify discovery worker offline and terminate managed tunnels."""
        self._beacon_stop.set()
        self._direct_tunnel_connected = False
        try:
            self.push_discovery_heartbeat(online=False)
        except Exception:
            pass
        self.stop_cloudflare_quick_tunnel()

    def get_status(self, *, request_base_url: str | None = None) -> dict[str, Any]:
        ident = self.get_host_identity()
        devices = self.list_devices()
        cf_running = self._tunnel_proc is not None and self._tunnel_proc.poll() is None
        tunnel_running = self._direct_tunnel_connected or cf_running
        active_tunnel_url = (
            self._direct_proxy_url
            if self._direct_tunnel_connected
            else (self._tunnel_verified_url or self._tunnel_live_url or ident["custom_tunnel_url"])
        )
        return {
            **ident,
            "port": self.port,
            "routes": self.discover_routes(request_base_url=request_base_url),
            "cloudflared_installed": find_cloudflared_exe() is not None,
            "direct_tunnel_connected": self._direct_tunnel_connected,
            "direct_tunnel_error": self._direct_tunnel_error,
            "tunnel_running": tunnel_running,
            "tunnel_provider": "direct_ws_relay" if self._direct_tunnel_connected else ("cloudflared" if cf_running else "none"),
            "tunnel_url": active_tunnel_url,
            "tunnel_error": self._tunnel_error or (self._direct_tunnel_error if not tunnel_running else ""),
            "beacon_last_ok_at": self._beacon_last_ok_at,
            "beacon_last_error": self._beacon_last_error,
            "devices_total": len(devices),
            "devices_active": sum(1 for d in devices if d["status"] == "ACTIVE"),
            "devices_pending": sum(1 for d in devices if d["status"] == "PENDING_APPROVAL"),
            "devices": devices,
            "updated_at": utc_now_iso(),
        }
