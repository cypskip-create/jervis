"""Single-Copy-of-Truth Columnar Market Warehouse (Apache Arrow Parquet + DuckDB).

Implements Layer 2 of the Open Source Quant Stack:
  - Stores normalized multi-timeframe OHLCV bars in atomic Parquet files under <data_dir>/warehouse/
  - Queries Parquet datasets in-place using DuckDB with zero external server required
  - Gracefully falls back to JSON snapshots if DuckDB/PyArrow are unavailable in a minimal runtime
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..domain.models import utc_now_iso

duckdb: Any
pa: Any
pq: Any

try:
    import duckdb as _duckdb
    import pyarrow as _pa
    import pyarrow.parquet as _pq

    duckdb = _duckdb
    pa = _pa
    pq = _pq
    _HAS_PARQUET_STACK = True
except Exception:  # pragma: no cover - fallback when optional deps not installed
    duckdb = None
    pa = None
    pq = None
    _HAS_PARQUET_STACK = False


def _sanitize_token(raw: str) -> str:
    return "".join(ch for ch in raw.upper().strip() if ch.isalnum() or ch in ("_", "-")) or "UNK"


class ParquetMarketWarehouse:
    """Thread-safe columnar OHLCV store backed by Apache Parquet + DuckDB."""

    def __init__(self, warehouse_dir: Path) -> None:
        self.warehouse_dir = warehouse_dir.resolve()
        self.warehouse_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._last_write_mono: dict[tuple[str, str], tuple[float, int]] = {}
        self.engine_name = "duckdb+parquet" if _HAS_PARQUET_STACK else "json_fallback"

    def _file_path(self, symbol: str, timeframe: str) -> Path:
        sym = _sanitize_token(symbol)
        tf = _sanitize_token(timeframe)
        ext = "parquet" if _HAS_PARQUET_STACK else "json"
        return self.warehouse_dir / f"ohlcv_{sym}_{tf}.{ext}"

    def write_bars(
        self,
        symbol: str,
        timeframe: str,
        bars: Sequence[dict[str, Any]],
    ) -> int:
        """Persist OHLCV bars atomically into the single-source-of-truth columnar store."""
        if not bars:
            return 0
        sym = _sanitize_token(symbol)
        tf = _sanitize_token(timeframe)
        rows: list[dict[str, Any]] = []
        for idx, b in enumerate(bars):
            close_v = float(b.get("close", 0.0))
            if close_v <= 0:
                continue
            open_v = float(b.get("open", close_v))
            high_v = max(open_v, close_v, float(b.get("high", close_v)))
            low_v = min(open_v, close_v, float(b.get("low", close_v)))
            vol_v = max(0.0, float(b.get("volume", 0.0)))
            ts_v = float(b.get("ts", float(idx)))
            rows.append(
                {
                    "symbol": sym,
                    "timeframe": tf,
                    "ts": ts_v,
                    "open": open_v,
                    "high": high_v,
                    "low": low_v,
                    "close": close_v,
                    "volume": vol_v,
                }
            )
        if not rows:
            return 0

        target = self._file_path(sym, tf)
        now_m = time.monotonic()
        with self._lock:
            prev_w = self._last_write_mono.get((sym, tf))
            # Skip redundant disk rewrites within 45s when target already exists with same bar count
            if (
                prev_w is not None
                and target.exists()
                and (now_m - prev_w[0]) < 45.0
                and prev_w[1] == len(rows)
            ):
                return len(rows)

            tmp = target.parent / f".{target.name}.{uuid.uuid4().hex[:8]}.tmp"
            try:
                if _HAS_PARQUET_STACK and pa is not None and pq is not None:
                    table = pa.table(
                        {
                            "symbol": pa.array([r["symbol"] for r in rows], type=pa.string()),
                            "timeframe": pa.array([r["timeframe"] for r in rows], type=pa.string()),
                            "ts": pa.array([r["ts"] for r in rows], type=pa.float64()),
                            "open": pa.array([r["open"] for r in rows], type=pa.float64()),
                            "high": pa.array([r["high"] for r in rows], type=pa.float64()),
                            "low": pa.array([r["low"] for r in rows], type=pa.float64()),
                            "close": pa.array([r["close"] for r in rows], type=pa.float64()),
                            "volume": pa.array([r["volume"] for r in rows], type=pa.float64()),
                        }
                    )
                    pq.write_table(table, tmp, compression="snappy")
                else:
                    tmp.write_text(json.dumps(rows), encoding="utf-8")

                # Windows / OneDrive safe atomic replace with brief retry backoff
                replaced = False
                for attempt in range(4):
                    try:
                        os.replace(tmp, target)
                        replaced = True
                        break
                    except PermissionError:
                        if attempt < 3:
                            time.sleep(0.03 * (attempt + 1))
                if replaced:
                    self._last_write_mono[(sym, tf)] = (now_m, len(rows))
            except OSError:
                # Never crash API requests if OneDrive/AV briefly locks a Parquet file
                pass
            finally:
                if tmp.exists():
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
        return len(rows)

    def read_bars(
        self,
        symbol: str,
        timeframe: str = "H1",
        *,
        limit: int = 200,
    ) -> list[dict[str, float]]:
        """Read normalized OHLCV bars from Parquet (or fallback JSON) in ascending ts order."""
        target = self._file_path(symbol, timeframe)
        if not target.exists():
            return []
        with self._lock:
            try:
                if _HAS_PARQUET_STACK and duckdb is not None:
                    con = duckdb.connect(":memory:")
                    try:
                        q = (
                            "SELECT ts, open, high, low, close, volume "
                            "FROM read_parquet(?) "
                            "ORDER BY ts ASC"
                        )
                        res = con.execute(q, [str(target)]).fetchall()
                    finally:
                        con.close()
                    bars = [
                        {
                            "ts": float(r[0]),
                            "open": float(r[1]),
                            "high": float(r[2]),
                            "low": float(r[3]),
                            "close": float(r[4]),
                            "volume": float(r[5]),
                        }
                        for r in res
                    ]
                    return bars[-max(1, limit) :]
                raw = json.loads(target.read_text(encoding="utf-8"))
                if not isinstance(raw, list):
                    return []
                bars = [
                    {
                        "ts": float(r["ts"]),
                        "open": float(r["open"]),
                        "high": float(r["high"]),
                        "low": float(r["low"]),
                        "close": float(r["close"]),
                        "volume": float(r["volume"]),
                    }
                    for r in raw
                ]
                bars.sort(key=lambda x: x["ts"])
                return bars[-max(1, limit) :]
            except Exception:
                return []

    def query_universe_stats(self, timeframe: str = "H1") -> list[dict[str, Any]]:
        """Run an in-place DuckDB SQL aggregation across all stored Parquet files for a timeframe."""
        tf = _sanitize_token(timeframe)
        with self._lock:
            if _HAS_PARQUET_STACK and duckdb is not None:
                files = sorted(self.warehouse_dir.glob(f"ohlcv_*_{tf}.parquet"))
                if not files:
                    return []
                con = duckdb.connect(":memory:")
                try:
                    file_list = [str(p) for p in files]
                    sql = """
                        SELECT
                            symbol,
                            timeframe,
                            COUNT(*) AS bar_count,
                            MIN(low) AS period_low,
                            MAX(high) AS period_high,
                            ARG_MAX(close, ts) AS last_close,
                            ARG_MIN(open, ts) AS first_open,
                            SUM(volume) AS total_volume
                        FROM read_parquet(?)
                        GROUP BY symbol, timeframe
                        ORDER BY symbol ASC
                    """
                    rows = con.execute(sql, [file_list]).fetchall()
                finally:
                    con.close()
                out: list[dict[str, Any]] = []
                for r in rows:
                    first_o = float(r[6]) if r[6] else 1.0
                    last_c = float(r[5]) if r[5] else 0.0
                    ret_pct = ((last_c - first_o) / first_o) * 100.0 if first_o > 0 else 0.0
                    out.append(
                        {
                            "symbol": str(r[0]),
                            "timeframe": str(r[1]),
                            "bar_count": int(r[2]),
                            "period_low": round(float(r[3]), 5),
                            "period_high": round(float(r[4]), 5),
                            "last_close": round(last_c, 5),
                            "period_return_pct": round(ret_pct, 2),
                            "total_volume": round(float(r[7]), 2),
                        }
                    )
                return out

            # JSON fallback
            out = []
            for p in sorted(self.warehouse_dir.glob(f"ohlcv_*_{tf}.json")):
                raw = json.loads(p.read_text(encoding="utf-8"))
                if not raw:
                    continue
                first_o = float(raw[0]["open"])
                last_c = float(raw[-1]["close"])
                ret_pct = ((last_c - first_o) / first_o) * 100.0 if first_o > 0 else 0.0
                out.append(
                    {
                        "symbol": str(raw[0]["symbol"]),
                        "timeframe": tf,
                        "bar_count": len(raw),
                        "period_low": round(min(float(x["low"]) for x in raw), 5),
                        "period_high": round(max(float(x["high"]) for x in raw), 5),
                        "last_close": round(last_c, 5),
                        "period_return_pct": round(ret_pct, 2),
                        "total_volume": round(sum(float(x["volume"]) for x in raw), 2),
                    }
                )
            return out

    def status(self) -> dict[str, Any]:
        """Return warehouse health, engine versions, dataset count, and disk usage."""
        with self._lock:
            ext = "parquet" if _HAS_PARQUET_STACK else "json"
            files = sorted(self.warehouse_dir.glob(f"ohlcv_*.{ext}"))
            total_bytes = sum(p.stat().st_size for p in files)
            total_bars = 0
            if files and _HAS_PARQUET_STACK and duckdb is not None:
                con = duckdb.connect(":memory:")
                try:
                    r = con.execute(
                        "SELECT COUNT(*) FROM read_parquet(?)", [[str(p) for p in files]]
                    ).fetchone()
                    total_bars = int(r[0]) if r else 0
                except Exception:
                    total_bars = 0
                finally:
                    con.close()
            elif files:
                for p in files:
                    try:
                        total_bars += len(json.loads(p.read_text(encoding="utf-8")))
                    except Exception:
                        continue
            return {
                "engine": self.engine_name,
                "duckdb_version": getattr(duckdb, "__version__", None),
                "pyarrow_version": getattr(pa, "__version__", None),
                "warehouse_dir": str(self.warehouse_dir),
                "dataset_files": len(files),
                "total_bars": total_bars,
                "disk_kb": round(total_bytes / 1024.0, 2),
                "checked_at": utc_now_iso(),
            }
