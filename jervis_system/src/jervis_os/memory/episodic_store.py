"""SQLite FTS5 Episodic Market Memory Store & MEMORY.md Consolidator (Hermes + FinMem Pattern).

Indexes closed trade episodes, regime transitions, rollback postmortems, TCA anomalies,
and nightly Dreamer lessons with full-text BM25 retrieval so the autonomous system
remembers what worked and what failed across sessions.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..domain.models import ClosedTrade, utc_now_iso
from ..storage.sqlite_safe import connect_sqlite

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


@dataclass(slots=True)
class MemoryEpisode:
    episode_id: str
    kind: str  # "TRADE_EPISODE" | "DREAM_LESSON" | "ROLLBACK_POSTMORTEM" | "TCA_ANOMALY" | "REGIME_SHIFT"
    bot_id: str
    canonical_symbol: str
    regime: str
    title: str
    content: str
    lesson: str
    tags: list[str] = field(default_factory=list)
    importance: float = 0.5  # [0.0, 1.0]
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "kind": self.kind,
            "bot_id": self.bot_id,
            "canonical_symbol": self.canonical_symbol,
            "regime": self.regime,
            "title": self.title,
            "content": self.content,
            "lesson": self.lesson,
            "tags": list(self.tags),
            "importance": round(self.importance, 2),
            "created_at": self.created_at,
        }


class EpisodicMemoryStore:
    """Thread-safe SQLite FTS5 episodic market memory with BM25 search and MEMORY.md export."""

    def __init__(self, db_path: Path, *, memory_md_path: Path | None = None) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.memory_md_path = (memory_md_path or (self.db_path.parent / "MEMORY.md")).resolve()
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = connect_sqlite(self.db_path, timeout=15.0)
            try:
                with conn:
                    yield conn
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS market_episodes (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    episode_id TEXT NOT NULL UNIQUE,
                    kind TEXT NOT NULL,
                    bot_id TEXT NOT NULL,
                    canonical_symbol TEXT NOT NULL,
                    regime TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    lesson TEXT NOT NULL,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    importance REAL NOT NULL DEFAULT 0.5,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ep_bot_seq ON market_episodes(bot_id, seq DESC);
                CREATE INDEX IF NOT EXISTS idx_ep_kind_seq ON market_episodes(kind, seq DESC);

                CREATE VIRTUAL TABLE IF NOT EXISTS market_episodes_fts USING fts5(
                    episode_id UNINDEXED,
                    bot_id,
                    canonical_symbol,
                    regime,
                    title,
                    content,
                    lesson,
                    tags
                );
                """
            )

    def record(self, ep: MemoryEpisode) -> MemoryEpisode:
        tags_str = " ".join(ep.tags)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO market_episodes(
                    episode_id, kind, bot_id, canonical_symbol, regime,
                    title, content, lesson, tags_json, importance, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ep.episode_id,
                    ep.kind,
                    ep.bot_id,
                    ep.canonical_symbol,
                    ep.regime,
                    ep.title,
                    ep.content,
                    ep.lesson,
                    json.dumps(ep.tags),
                    max(0.0, min(1.0, ep.importance)),
                    ep.created_at,
                ),
            )
            conn.execute(
                "DELETE FROM market_episodes_fts WHERE episode_id = ?", (ep.episode_id,)
            )
            conn.execute(
                """
                INSERT INTO market_episodes_fts(
                    episode_id, bot_id, canonical_symbol, regime, title, content, lesson, tags
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ep.episode_id,
                    ep.bot_id,
                    ep.canonical_symbol,
                    ep.regime,
                    ep.title,
                    ep.content,
                    ep.lesson,
                    tags_str,
                ),
            )
        return ep

    def record_trade_episode(self, trade: ClosedTrade, *, lesson: str = "") -> MemoryEpisode:
        """Index a closed trade into FTS5 episodic memory weighted by R magnitude & mistakes."""
        importance = min(
            1.0,
            0.35
            + min(0.45, abs(trade.r_multiple) * 0.15)
            + (0.20 if any(t != "CLEAN_PLAN_EXECUTION" for t in trade.mistake_tags) else 0.0),
        )
        title = (
            f"{trade.bot_id} {trade.direction.value} {trade.canonical_symbol} "
            f"{trade.r_multiple:+.2f}R ({trade.close_reason})"
        )
        content = (
            f"Entry {trade.entry_price} -> Exit {trade.exit_price} | Net {trade.net_pnl:+.2f} USD | "
            f"MAE {trade.mae_r:.2f}R | MFE {trade.mfe_r:.2f}R | Capture {trade.mfe_capture * 100:.0f}% | "
            f"Slippage {trade.slippage_pips:.2f}p | Regime {trade.regime_at_entry} (DI={trade.di_at_entry:.2f}) | "
            f"Session {trade.session_tag}"
        )
        ep = MemoryEpisode(
            episode_id=f"ep_{trade.trade_id}",
            kind="TRADE_EPISODE",
            bot_id=trade.bot_id,
            canonical_symbol=trade.canonical_symbol,
            regime=trade.regime_at_entry,
            title=title,
            content=content,
            lesson=lesson or f"Recorded {trade.outcome} in {trade.regime_at_entry} ({trade.session_tag}).",
            tags=list(trade.mistake_tags) + [trade.outcome, trade.session_tag, trade.engine],
            importance=importance,
            created_at=trade.close_time,
        )
        return self.record(ep)

    def search(
        self,
        query: str,
        *,
        bot_id: str | None = None,
        kind: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        tokens = _TOKEN_RE.findall(query)
        if not tokens:
            return self.list_recent(bot_id=bot_id, kind=kind, limit=limit)
        fts_expr = " OR ".join(f'"{t}"' for t in tokens[:8])
        sql = """
            SELECT e.*
            FROM market_episodes_fts f
            JOIN market_episodes e ON e.episode_id = f.episode_id
            WHERE market_episodes_fts MATCH ?
        """
        params: list[Any] = [fts_expr]
        if bot_id and bot_id.lower() != "all":
            sql += " AND e.bot_id = ?"
            params.append(bot_id)
        if kind and kind.upper() != "ALL":
            sql += " AND e.kind = ?"
            params.append(kind.upper())
        sql += " ORDER BY bm25(market_episodes_fts), e.importance DESC, e.seq DESC LIMIT ?"
        params.append(max(1, min(limit, 200)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def list_recent(
        self,
        *,
        bot_id: str | None = None,
        kind: str | None = None,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM market_episodes WHERE 1=1"
        params: list[Any] = []
        if bot_id and bot_id.lower() != "all":
            sql += " AND bot_id = ?"
            params.append(bot_id)
        if kind and kind.upper() != "ALL":
            sql += " AND kind = ?"
            params.append(kind.upper())
        sql += " ORDER BY seq DESC LIMIT ?"
        params.append(max(1, min(limit, 300)))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM market_episodes").fetchone()
            return int(row["cnt"]) if row is not None else 0

    def export_memory_md(self) -> Path:
        """Render distilled high-importance lessons into MEMORY.md (Hermes durable memory file)."""
        lessons = self.list_recent(kind="DREAM_LESSON", limit=25)
        postmortems = self.list_recent(kind="ROLLBACK_POSTMORTEM", limit=10)
        lines = [
            "# Jervis Autonomous Trading OS — Distilled Market Memory (`MEMORY.md`)",
            "",
            f"_Updated: {utc_now_iso()} · Total Indexed Episodes: {self.count()}_",
            "",
            "## Durable Lessons Learned",
            "",
        ]
        if not lessons:
            lines.append("- _(Awaiting first Nightly Dreaming consolidation cycle.)_")
        else:
            seen_keys: set[tuple[str, str, str]] = set()
            for ep in lessons:
                dedup_key = (
                    str(ep["bot_id"]).strip().lower(),
                    str(ep["regime"]).strip().upper(),
                    str(ep["lesson"]).strip()[:80].lower(),
                )
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                lines.append(
                    f"- **[{ep['bot_id']} · {ep['regime']}]** {ep['lesson']} _(imp={ep['importance']})_"
                )
        if postmortems:
            lines.extend(["", "## Rollback Postmortems (Avoid Repeating)", ""])
            for ep in postmortems:
                lines.append(f"- **[{ep['bot_id']}]** {ep['title']}: {ep['lesson']}")
        self.memory_md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return self.memory_md_path

    @staticmethod
    def _row_to_dict(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "episode_id": str(r["episode_id"]),
            "kind": str(r["kind"]),
            "bot_id": str(r["bot_id"]),
            "canonical_symbol": str(r["canonical_symbol"]),
            "regime": str(r["regime"]),
            "title": str(r["title"]),
            "content": str(r["content"]),
            "lesson": str(r["lesson"]),
            "tags": json.loads(str(r["tags_json"])),
            "importance": round(float(r["importance"]), 2),
            "created_at": str(r["created_at"]),
        }
