"""Non-destructive read-only migration from the legacy Jervis Dashboard SQLite DB.

Copies historical closed trades, trade journal notes/grades/lessons, and daily/weekly/monthly
period reflections from `<repo_root>/data/jervis_dashboard.db` into `AuditStore` without ever
writing to or locking the legacy database.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from ..domain.instruments import InstrumentRegistry, canonicalize_symbol
from ..domain.models import ClosedTrade, Direction
from .audit_store import AuditStore

_LEGACY_BOT_MAP: dict[str, str] = {
    "forex": "forex_core",
    "forex_core": "forex_core",
    "nasdaq": "nasdaq_core",
    "nasdaq_core": "nasdaq_core",
    "scalper": "forex_scalper",
    "forex_scalper": "forex_scalper",
    "manual": "manual",
}


def default_legacy_dashboard_db() -> Path | None:
    """Locate `<repo_root>/data/jervis_dashboard.db` if present."""
    # jervis_system/src/jervis_os/storage/legacy_migrator.py -> parents[4] == repo root
    repo_root = Path(__file__).resolve().parents[4]
    candidate = repo_root / "data" / "jervis_dashboard.db"
    return candidate if candidate.is_file() else None


def migrate_legacy_dashboard_db(
    store: AuditStore,
    registry: InstrumentRegistry,
    *,
    legacy_db_path: Path | None = None,
) -> dict[str, int]:
    """Read-only migration of closed trades, trade journals, and period reflections."""
    path = legacy_db_path if legacy_db_path is not None else default_legacy_dashboard_db()
    stats = {"trades_migrated": 0, "trade_journals_migrated": 0, "period_journals_migrated": 0}
    if path is None or not path.is_file():
        return stats

    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error:
        return stats

    try:
        tables = {
            str(r[0])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }

        if "closed_trades" in tables:
            rows = conn.execute("SELECT * FROM closed_trades ORDER BY close_time ASC").fetchall()
            for r in rows:
                pid_str = str(r["position_id"])
                broker_sym = str(r["symbol"] or "")
                canonical = canonicalize_symbol(str(r["canonical_symbol"] or broker_sym))
                spec = registry.get(canonical)
                raw_bot = str(r["bot"] or "manual").lower().strip()
                bot_id = _LEGACY_BOT_MAP.get(raw_bot, "manual")
                dir_raw = str(r["direction"] or "BUY").upper()
                direction = Direction.BUY if dir_raw == "BUY" else Direction.SELL
                net = float(r["net_profit"] or 0.0)
                gross = float(r["gross_profit"] or net)
                comm = float(r["commission"] or 0.0) + float(r["fee"] or 0.0)
                swap = float(r["swap"] or 0.0)
                entry_px = float(r["entry_price"] or 0.0)
                exit_px = float(r["exit_price"] or 0.0)
                sl = float(r["sl"] or 0.0)
                tp = float(r["tp"] or 0.0)
                vol = float(r["volume"] or 0.0)
                r_raw = r["r_multiple"]
                r_mult = float(r_raw) if r_raw is not None else 0.0
                risk_usd = abs(net / r_mult) if abs(r_mult) > 1e-4 else max(abs(net), 100.0)
                dur_sec = max(0.0, float(r["duration_minutes"] or 0.0) * 60.0)
                comment = str(r["comment"] or "").strip()

                trade = ClosedTrade(
                    trade_id=f"mt5_{pid_str}",
                    position_id=pid_str,
                    venue="mt5_primary",
                    bot_id=bot_id,
                    canonical_symbol=canonical,
                    broker_symbol=broker_sym or canonical,
                    asset_class=spec.asset_class,
                    direction=direction,
                    quantity=round(vol, 4),
                    entry_price=entry_px,
                    exit_price=exit_px,
                    stop_loss=sl,
                    take_profit=tp,
                    gross_pnl=gross,
                    commission=comm,
                    swap=swap,
                    net_pnl=net,
                    risk_usd=round(risk_usd, 2),
                    r_multiple=round(r_mult, 3),
                    mae_r=abs(min(0.0, r_mult)),
                    mfe_r=max(0.0, r_mult),
                    mfe_capture=1.0 if r_mult > 0 else 0.0,
                    open_time=str(r["open_time"] or ""),
                    close_time=str(r["close_time"] or ""),
                    hold_seconds=dur_sec,
                    close_reason=comment or "MT5_CLOSED",
                    entry_reason=comment,
                    magic=int(r["magic"] or 0),
                    comment=comment,
                    digits=int(r["digits"] or spec.digits),
                )
                store.save_closed_trade(trade)
                stats["trades_migrated"] += 1

        if "trade_journal" in tables:
            jrows: list[Any] = conn.execute("SELECT * FROM trade_journal").fetchall()
            for jr in jrows:
                store.upsert_trade_journal(
                    str(jr["position_id"]),
                    grade=str(jr["grade"] or ""),
                    setup_tag=str(jr["setup_tag"] or ""),
                    emotion_tag=str(jr["emotion_tag"] or "Disciplined / Automated"),
                    session_tag=str(jr["session_tag"] or ""),
                    notes=str(jr["notes"] or ""),
                    lessons=str(jr["lessons"] or ""),
                    auto_generated=False,
                    reviewed=bool(jr["reviewed"]),
                )
                stats["trade_journals_migrated"] += 1

        if "period_journal" in tables:
            prows: list[Any] = conn.execute("SELECT * FROM period_journal").fetchall()
            for pr in prows:
                store.upsert_period_journal(
                    str(pr["period_type"]),
                    str(pr["period_key"]),
                    mood=str(pr["mood"] or "Disciplined"),
                    plan_followed=bool(pr["plan_followed"]),
                    notes=str(pr["notes"] or ""),
                    auto_generated=False,
                )
                stats["period_journals_migrated"] += 1
    finally:
        conn.close()

    return stats
