"""OneDrive-safe, thread-safe SQLite connection helper with retry backoff.

Windows OneDrive background sync frequently locks SQLite `-wal` and `-shm`
sidecar files, triggering `sqlite3.OperationalError: disk I/O error` when
`PRAGMA journal_mode=WAL;` is executed repeatedly inside a synced folder.

This helper:
  1. Detects cloud-synced folders (OneDrive / Dropbox / Google Drive / iCloud)
     and uses `journal_mode=DELETE` + `temp_store=MEMORY` instead of WAL+SHM.
  2. Applies `PRAGMA journal_mode=...` ONCE per resolved DB path per process
     (instead of hammering it on every query).
  3. Retries transient `disk I/O error` / `database is locked` errors with
     short exponential backoff so background sync scans never crash threads.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

_CLOUD_MARKERS = ("onedrive", "dropbox", "googledrive", "google drive", "icloud")
_INIT_LOCK = threading.Lock()
_CONFIGURED_DBS: set[str] = set()
_RETRY_DELAYS = (0.03, 0.07, 0.14, 0.25, 0.45, 0.70)


def is_cloud_synced_path(db_path: Path) -> bool:
    """Return True if *db_path* resides inside a cloud-synced directory such as OneDrive."""
    parts = [p.lower() for p in db_path.resolve().parts]
    return any(any(marker in part for marker in _CLOUD_MARKERS) for part in parts)


def _is_transient_sqlite_error(exc: sqlite3.OperationalError) -> bool:
    msg = str(exc).lower()
    return any(
        needle in msg
        for needle in (
            "disk i/o",
            "locked",
            "busy",
            "unable to open",
            "protocol error",
            "readonly",
        )
    )


def connect_sqlite(db_path: Path, *, timeout: float = 15.0) -> sqlite3.Connection:
    """Open a resilient SQLite connection with OneDrive-safe PRAGMAs and retry backoff."""
    resolved = db_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    key = str(resolved).lower()
    cloud = is_cloud_synced_path(resolved)

    last_exc: sqlite3.OperationalError | None = None
    for attempt in range(len(_RETRY_DELAYS) + 1):
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(resolved, timeout=timeout)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=15000;")
            conn.execute("PRAGMA temp_store=MEMORY;")
            conn.execute("PRAGMA synchronous=NORMAL;")

            if key not in _CONFIGURED_DBS:
                with _INIT_LOCK:
                    if key not in _CONFIGURED_DBS:
                        target_mode = "DELETE" if cloud else "WAL"
                        try:
                            conn.execute(f"PRAGMA journal_mode={target_mode};")
                        except sqlite3.OperationalError:
                            # Fallback cleanly to DELETE if WAL/SHM is blocked by filesystem
                            conn.execute("PRAGMA journal_mode=DELETE;")
                        _CONFIGURED_DBS.add(key)
            return conn
        except sqlite3.OperationalError as exc:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            last_exc = exc
            if not _is_transient_sqlite_error(exc) or attempt >= len(_RETRY_DELAYS):
                raise
            time.sleep(_RETRY_DELAYS[attempt])

    assert last_exc is not None
    raise last_exc
