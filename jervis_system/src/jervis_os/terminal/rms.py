"""Research Management Solutions (RMS <GO> / NOTE <GO>) & Desk Collaboration Log.

Persists structured investment theses, analyst notes, target/invalidation levels, and desk
commentary in SQLite, automatically enriches each note with live quote + distance-to-target
and links notes directly to active portfolio holdings & Hermes FTS5 episodic memory.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..domain.models import utc_now_iso
from ..storage.sqlite_safe import connect_sqlite
from .market_hub import MarketDataHub


@dataclass(slots=True)
class ResearchNote:
    note_id: str
    ticker: str
    title: str
    thesis: str
    stance: str = "WATCH"  # BULLISH | BEARISH | NEUTRAL | WATCH
    conviction: str = "MEDIUM"  # HIGH | MEDIUM | LOW
    target_price: float | None = None
    invalidation_price: float | None = None
    horizon: str = "SWING"  # INTRADAY | SWING | CORE_LONG_TERM
    tags: list[str] = field(default_factory=list)
    author: str = "Desk"
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "note_id": self.note_id,
            "ticker": self.ticker,
            "title": self.title,
            "thesis": self.thesis,
            "stance": self.stance,
            "conviction": self.conviction,
            "target_price": self.target_price,
            "invalidation_price": self.invalidation_price,
            "horizon": self.horizon,
            "tags": list(self.tags),
            "author": self.author,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class ResearchManagementStore:
    """Thread-safe SQLite repository for RMS research notes & investment theses."""

    def __init__(
        self,
        db_path: Path,
        *,
        market_hub: MarketDataHub,
        on_note_saved: Callable[[ResearchNote], None] | None = None,
    ) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.market_hub = market_hub
        self._on_note_saved = on_note_saved
        self._lock = threading.RLock()
        self._init_schema()
        self._seed_if_empty()

    def _connect(self) -> sqlite3.Connection:
        return connect_sqlite(self.db_path, timeout=15.0)

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS rms_research_notes (
                            note_id TEXT PRIMARY KEY,
                            ticker TEXT NOT NULL,
                            title TEXT NOT NULL,
                            thesis TEXT NOT NULL,
                            stance TEXT NOT NULL,
                            conviction TEXT NOT NULL,
                            target_price REAL,
                            invalidation_price REAL,
                            horizon TEXT NOT NULL,
                            tags_json TEXT NOT NULL,
                            author TEXT NOT NULL,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        );
                        """
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_rms_ticker ON rms_research_notes(ticker, updated_at DESC);"
                    )
            finally:
                conn.close()

    def _seed_if_empty(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("SELECT COUNT(*) FROM rms_research_notes").fetchone()
                if cur and int(cur[0]) > 0:
                    return
                now = utc_now_iso()
                starters = [
                    ResearchNote(
                        note_id="rms_seed_xau",
                        ticker="XAUUSD",
                        title="Gold Structural Safe-Haven & Real-Yield Breakout Thesis",
                        thesis=(
                            "Sovereign reserve diversification and geopolitical tail hedging support "
                            "H1 Donchian(20) upside continuations when D1 > EMA200 and PWH headroom > 1.2x ATR."
                        ),
                        stance="BULLISH",
                        conviction="HIGH",
                        target_price=2750.0,
                        invalidation_price=2560.0,
                        horizon="SWING",
                        tags=["macro", "safe-haven", "forex_core"],
                        author="Jervis Research",
                        created_at=now,
                        updated_at=now,
                    ),
                    ResearchNote(
                        note_id="rms_seed_scom",
                        ticker="SCOM",
                        title="Safaricom PLC Core Dividend & M-Pesa Cashflow Anchor",
                        thesis=(
                            "Market-leading East African telecom and M-Pesa fintech rails trading near 11x P/E "
                            "with ~6.7% dividend yield; attractive core KES compounding sleeve alongside CBK T-Bills."
                        ),
                        stance="BULLISH",
                        conviction="HIGH",
                        target_price=21.50,
                        invalidation_price=15.20,
                        horizon="CORE_LONG_TERM",
                        tags=["nse_kenya", "dividend", "telecom"],
                        author="Jervis Research",
                        created_at=now,
                        updated_at=now,
                    ),
                    ResearchNote(
                        note_id="rms_seed_nas100",
                        ticker="NAS100",
                        title="NASDAQ-100 Post-11:00 ET Breakout + Connors Bull Dip Playbook",
                        thesis=(
                            "NY cash open noise settles after Initial Balance (11:00 ET). Dual-engine "
                            "post-IB volatility expansion + D1 bull dip-buy delivers 1.57 PF with <6% balance DD."
                        ),
                        stance="BULLISH",
                        conviction="HIGH",
                        target_price=22000.0,
                        invalidation_price=19800.0,
                        horizon="SWING",
                        tags=["nasdaq_core", "indices", "quant"],
                        author="Jervis Research",
                        created_at=now,
                        updated_at=now,
                    ),
                ]
                with conn:
                    for n in starters:
                        conn.execute(
                            """
                            INSERT INTO rms_research_notes
                            (note_id, ticker, title, thesis, stance, conviction, target_price,
                             invalidation_price, horizon, tags_json, author, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                n.note_id,
                                n.ticker,
                                n.title,
                                n.thesis,
                                n.stance,
                                n.conviction,
                                n.target_price,
                                n.invalidation_price,
                                n.horizon,
                                json.dumps(n.tags),
                                n.author,
                                n.created_at,
                                n.updated_at,
                            ),
                        )
            finally:
                conn.close()

    def _enrich(self, row: sqlite3.Row) -> dict[str, Any]:
        tk = str(row["ticker"]).upper()
        q = self.market_hub.get_quote(tk)
        live_px = q.price if q is not None else None
        tgt = float(row["target_price"]) if row["target_price"] is not None else None
        upside_pct: float | None = None
        if live_px is not None and live_px > 0 and tgt is not None:
            upside_pct = round(((tgt - live_px) / live_px) * 100.0, 2)
        return {
            "note_id": str(row["note_id"]),
            "ticker": tk,
            "title": str(row["title"]),
            "thesis": str(row["thesis"]),
            "stance": str(row["stance"]),
            "conviction": str(row["conviction"]),
            "target_price": tgt,
            "invalidation_price": float(row["invalidation_price"]) if row["invalidation_price"] is not None else None,
            "horizon": str(row["horizon"]),
            "tags": json.loads(str(row["tags_json"]) or "[]"),
            "author": str(row["author"]),
            "live_price": round(live_px, q.digits) if (live_px is not None and q is not None) else None,
            "upside_to_target_pct": upside_pct,
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def list_notes(
        self,
        *,
        ticker: str = "",
        stance: str = "",
        search: str = "",
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        tk_f = ticker.strip().upper()
        st_f = stance.strip().upper()
        q_f = search.strip().lower()
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM rms_research_notes ORDER BY updated_at DESC LIMIT ?",
                    (max(1, min(limit * 3, 300)),),
                ).fetchall()
            finally:
                conn.close()

        out: list[dict[str, Any]] = []
        for r in rows:
            item = self._enrich(r)
            if tk_f and tk_f != "ALL" and item["ticker"] != tk_f:
                continue
            if st_f and st_f != "ALL" and item["stance"] != st_f:
                continue
            if q_f:
                hay = f"{item['ticker']} {item['title']} {item['thesis']} {' '.join(item['tags'])}".lower()
                if q_f not in hay:
                    continue
            out.append(item)
            if len(out) >= limit:
                break
        return out

    def upsert_note(
        self,
        *,
        ticker: str,
        title: str,
        thesis: str,
        stance: str = "WATCH",
        conviction: str = "MEDIUM",
        target_price: float | None = None,
        invalidation_price: float | None = None,
        horizon: str = "SWING",
        tags: list[str] | None = None,
        author: str = "Desk",
        note_id: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        nid = (note_id or "").strip() or f"rms_{uuid.uuid4().hex[:10]}"
        note = ResearchNote(
            note_id=nid,
            ticker=ticker.strip().upper() or "MACRO",
            title=title.strip(),
            thesis=thesis.strip(),
            stance=stance.strip().upper() if stance.strip().upper() in ("BULLISH", "BEARISH", "NEUTRAL", "WATCH") else "WATCH",
            conviction=conviction.strip().upper() if conviction.strip().upper() in ("HIGH", "MEDIUM", "LOW") else "MEDIUM",
            target_price=target_price,
            invalidation_price=invalidation_price,
            horizon=horizon.strip().upper() or "SWING",
            tags=[t.strip().lower() for t in (tags or []) if t.strip()],
            author=author.strip() or "Desk",
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO rms_research_notes
                        (note_id, ticker, title, thesis, stance, conviction, target_price,
                         invalidation_price, horizon, tags_json, author, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(note_id) DO UPDATE SET
                            ticker=excluded.ticker,
                            title=excluded.title,
                            thesis=excluded.thesis,
                            stance=excluded.stance,
                            conviction=excluded.conviction,
                            target_price=excluded.target_price,
                            invalidation_price=excluded.invalidation_price,
                            horizon=excluded.horizon,
                            tags_json=excluded.tags_json,
                            author=excluded.author,
                            updated_at=excluded.updated_at
                        """,
                        (
                            note.note_id,
                            note.ticker,
                            note.title,
                            note.thesis,
                            note.stance,
                            note.conviction,
                            note.target_price,
                            note.invalidation_price,
                            note.horizon,
                            json.dumps(note.tags),
                            note.author,
                            note.created_at,
                            note.updated_at,
                        ),
                    )
                row = conn.execute(
                    "SELECT * FROM rms_research_notes WHERE note_id = ?", (note.note_id,)
                ).fetchone()
            finally:
                conn.close()
        if self._on_note_saved is not None:
            self._on_note_saved(note)
        return self._enrich(row) if row is not None else note.to_dict()

    def delete_note(self, note_id: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    cur = conn.execute("DELETE FROM rms_research_notes WHERE note_id = ?", (note_id,))
                    return cur.rowcount > 0
            finally:
                conn.close()
