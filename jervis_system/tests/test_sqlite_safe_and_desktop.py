"""Tests for OneDrive-safe SQLite helper and native Jervis Desktop App utilities."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

from jervis_os.desktop import (
    DEFAULT_MIN_HEIGHT,
    DEFAULT_MIN_WIDTH,
    JervisDesktopBridge,
    ensure_app_icon,
    load_window_frame,
    save_window_frame,
)
from jervis_os.storage import sqlite_safe
from jervis_os.storage.sqlite_safe import connect_sqlite, is_cloud_synced_path


def test_cloud_path_detection_and_journal_mode(tmp_path: Path) -> None:
    assert is_cloud_synced_path(Path(r"C:\Users\alice\OneDrive\Desktop\Jervis\data\test.db")) is True
    assert is_cloud_synced_path(Path(r"C:\LocalData\Jervis\test.db")) is False

    # Simulate a OneDrive-synced folder path using a subdirectory named OneDrive
    od_db = tmp_path / "OneDrive" / "jervis.db"
    conn = connect_sqlite(od_db)
    try:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "delete"
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        conn.execute("INSERT INTO t (v) VALUES ('ok')")
        conn.commit()
    finally:
        conn.close()
    assert not (od_db.parent / "jervis.db-shm").exists()


def test_connect_sqlite_retries_transient_disk_io_error(tmp_path: Path) -> None:
    db = tmp_path / "retry_test.db"
    calls = {"n": 0}
    real_connect = sqlite3.connect

    def flaky_connect(*args: object, **kwargs: object) -> sqlite3.Connection:
        calls["n"] += 1
        if calls["n"] <= 2:
            raise sqlite3.OperationalError("disk I/O error")
        return real_connect(*args, **kwargs)  # type: ignore[arg-type]

    with patch.object(sqlite_safe, "_RETRY_DELAYS", (0.001, 0.001, 0.001)):
        with patch.object(sqlite3, "connect", side_effect=flaky_connect):
            conn = connect_sqlite(db)
            try:
                assert calls["n"] == 3
                assert conn.execute("SELECT 1").fetchone()[0] == 1
            finally:
                conn.close()


def test_desktop_icon_and_remembered_window_frame(tmp_path: Path) -> None:
    ico = ensure_app_icon(tmp_path / "jervis_icon.ico")
    assert ico.exists()
    raw = ico.read_bytes()
    assert raw[:4] == b"\x00\x00\x01\x00"  # Valid Windows ICO header
    assert len(raw) > 2000

    # Default frame when missing
    f0 = load_window_frame(tmp_path)
    assert f0["width"] >= DEFAULT_MIN_WIDTH
    assert f0["height"] >= DEFAULT_MIN_HEIGHT

    # Roundtrip save & clamp below min size
    save_window_frame(tmp_path, {"x": 120, "y": 80, "width": 500, "height": 400, "maximized": True})
    f1 = load_window_frame(tmp_path)
    assert f1["x"] == 120
    assert f1["y"] == 80
    assert f1["width"] == DEFAULT_MIN_WIDTH
    assert f1["height"] == DEFAULT_MIN_HEIGHT
    assert f1["maximized"] is True

    bridge = JervisDesktopBridge(
        base_url="http://127.0.0.1:8790",
        data_dir=tmp_path,
        icon_path=ico,
        account_label="ExnessKE (#486324381)",
    )
    # Regression guard: PyWebView recursively inspects all public non-callable attributes
    # on js_api; ensure NO non-callable public attributes exist on JervisDesktopBridge!
    public_non_callables = [
        k for k in dir(bridge) if not k.startswith("_") and not callable(getattr(bridge, k))
    ]
    assert public_non_callables == []
    info = bridge.get_desktop_info()
    assert info["desktop"] is True
    assert info["windows_open"] == 1
