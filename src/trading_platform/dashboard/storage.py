"""Local SQLite persistence for synced MT5 trades, trading journal, and bot control state."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .models import (
    DEFAULT_FOREX_PAIRS,
    DEFAULT_NASDAQ_PAIRS,
    AccountSnapshot,
    ClosedTradeRecord,
    ControlState,
)


def _default_mt5_common_files_dir() -> Path | None:
    """Locate MT5 Common\\Files directory on Windows for live EA control bridge."""
    appdata = os.environ.get("APPDATA", "").strip()
    if not appdata:
        return None
    candidate = Path(appdata) / "MetaQuotes" / "Terminal" / "Common" / "Files"
    if candidate.parent.exists():
        return candidate
    return None


class DashboardStore:
    """Stores synced closed trades, trader journal notes, and bot switchboard settings locally."""

    def __init__(
        self,
        data_dir: Path | None = None,
        *,
        mt5_common_dir: Path | None = None,
    ) -> None:
        self.data_dir = (data_dir or Path("data")).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "jervis_dashboard.db"
        self.control_json_path = self.data_dir / "bot_control.json"
        self.control_cfg_path = self.data_dir / "jervis_control.cfg"
        # Only auto-mirror to live MT5 Common\Files when running against real workspace data dir
        if mt5_common_dir is not None:
            self.mt5_common_dir: Path | None = mt5_common_dir
        elif data_dir is None or data_dir == Path("data"):
            self.mt5_common_dir = _default_mt5_common_files_dir()
        else:
            self.mt5_common_dir = None
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS closed_trades (
                    position_id INTEGER PRIMARY KEY,
                    bot TEXT NOT NULL,
                    magic INTEGER NOT NULL,
                    symbol TEXT NOT NULL,
                    canonical_symbol TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    volume REAL NOT NULL,
                    open_time TEXT NOT NULL,
                    close_time TEXT NOT NULL,
                    duration_minutes REAL NOT NULL,
                    entry_price REAL NOT NULL,
                    exit_price REAL NOT NULL,
                    sl REAL NOT NULL,
                    tp REAL NOT NULL,
                    gross_profit REAL NOT NULL,
                    commission REAL NOT NULL,
                    swap REAL NOT NULL,
                    fee REAL NOT NULL,
                    net_profit REAL NOT NULL,
                    outcome TEXT NOT NULL,
                    partial_closes INTEGER NOT NULL DEFAULT 0,
                    r_multiple REAL,
                    comment TEXT NOT NULL DEFAULT '',
                    digits INTEGER NOT NULL DEFAULT 5
                );

                CREATE TABLE IF NOT EXISTS trade_journal (
                    position_id INTEGER PRIMARY KEY,
                    grade TEXT NOT NULL DEFAULT '',
                    setup_tag TEXT NOT NULL DEFAULT '',
                    emotion_tag TEXT NOT NULL DEFAULT '',
                    session_tag TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    lessons TEXT NOT NULL DEFAULT '',
                    reviewed INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS period_journal (
                    period_type TEXT NOT NULL,
                    period_key TEXT NOT NULL,
                    mood TEXT NOT NULL DEFAULT '',
                    plan_followed INTEGER NOT NULL DEFAULT 1,
                    notes TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (period_type, period_key)
                );

                CREATE TABLE IF NOT EXISTS account_cache (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def upsert_closed_trades(self, trades: Sequence[ClosedTradeRecord]) -> int:
        if not trades:
            return 0
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO closed_trades (
                    position_id, bot, magic, symbol, canonical_symbol, direction,
                    volume, open_time, close_time, duration_minutes, entry_price,
                    exit_price, sl, tp, gross_profit, commission, swap, fee,
                    net_profit, outcome, partial_closes, r_multiple, comment, digits
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                ON CONFLICT(position_id) DO UPDATE SET
                    bot=excluded.bot,
                    magic=excluded.magic,
                    symbol=excluded.symbol,
                    canonical_symbol=excluded.canonical_symbol,
                    direction=excluded.direction,
                    volume=excluded.volume,
                    open_time=excluded.open_time,
                    close_time=excluded.close_time,
                    duration_minutes=excluded.duration_minutes,
                    entry_price=excluded.entry_price,
                    exit_price=excluded.exit_price,
                    sl=excluded.sl,
                    tp=excluded.tp,
                    gross_profit=excluded.gross_profit,
                    commission=excluded.commission,
                    swap=excluded.swap,
                    fee=excluded.fee,
                    net_profit=excluded.net_profit,
                    outcome=excluded.outcome,
                    partial_closes=excluded.partial_closes,
                    r_multiple=excluded.r_multiple,
                    comment=excluded.comment,
                    digits=excluded.digits
                """,
                [
                    (
                        t.position_id,
                        t.bot,
                        t.magic,
                        t.symbol,
                        t.canonical_symbol,
                        t.direction,
                        t.volume,
                        t.open_time,
                        t.close_time,
                        t.duration_minutes,
                        t.entry_price,
                        t.exit_price,
                        t.sl,
                        t.tp,
                        t.gross_profit,
                        t.commission,
                        t.swap,
                        t.fee,
                        t.net_profit,
                        t.outcome,
                        t.partial_closes,
                        t.r_multiple,
                        t.comment,
                        t.digits,
                    )
                    for t in trades
                ],
            )
        return len(trades)

    def list_closed_trades(self, *, bot: str = "all") -> list[ClosedTradeRecord]:
        sql = """
            SELECT
                c.*,
                COALESCE(j.grade, '') AS grade,
                COALESCE(j.setup_tag, '') AS setup_tag,
                COALESCE(j.emotion_tag, '') AS emotion_tag,
                COALESCE(j.session_tag, '') AS session_tag,
                COALESCE(j.notes, '') AS notes,
                COALESCE(j.lessons, '') AS lessons,
                COALESCE(j.reviewed, 0) AS reviewed
            FROM closed_trades c
            LEFT JOIN trade_journal j ON j.position_id = c.position_id
        """
        params: list[Any] = []
        if bot != "all":
            sql += " WHERE c.bot = ?"
            params.append(bot)
        sql += " ORDER BY c.close_time DESC"

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [
            ClosedTradeRecord(
                position_id=int(r["position_id"]),
                bot=str(r["bot"]),
                magic=int(r["magic"]),
                symbol=str(r["symbol"]),
                canonical_symbol=str(r["canonical_symbol"]),
                direction=str(r["direction"]),
                volume=float(r["volume"]),
                open_time=str(r["open_time"]),
                close_time=str(r["close_time"]),
                duration_minutes=float(r["duration_minutes"]),
                entry_price=float(r["entry_price"]),
                exit_price=float(r["exit_price"]),
                sl=float(r["sl"]),
                tp=float(r["tp"]),
                gross_profit=float(r["gross_profit"]),
                commission=float(r["commission"]),
                swap=float(r["swap"]),
                fee=float(r["fee"]),
                net_profit=float(r["net_profit"]),
                outcome=str(r["outcome"]),
                partial_closes=int(r["partial_closes"]),
                r_multiple=float(r["r_multiple"]) if r["r_multiple"] is not None else None,
                comment=str(r["comment"]),
                digits=int(r["digits"]),
                grade=str(r["grade"]),
                setup_tag=str(r["setup_tag"]),
                emotion_tag=str(r["emotion_tag"]),
                session_tag=str(r["session_tag"]),
                notes=str(r["notes"]),
                lessons=str(r["lessons"]),
                reviewed=bool(r["reviewed"]),
            )
            for r in rows
        ]

    def save_trade_journal(
        self,
        position_id: int,
        *,
        grade: str = "",
        setup_tag: str = "",
        emotion_tag: str = "",
        session_tag: str = "",
        notes: str = "",
        lessons: str = "",
        reviewed: bool = False,
    ) -> dict[str, Any]:
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO trade_journal (
                    position_id, grade, setup_tag, emotion_tag, session_tag,
                    notes, lessons, reviewed, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(position_id) DO UPDATE SET
                    grade=excluded.grade,
                    setup_tag=excluded.setup_tag,
                    emotion_tag=excluded.emotion_tag,
                    session_tag=excluded.session_tag,
                    notes=excluded.notes,
                    lessons=excluded.lessons,
                    reviewed=excluded.reviewed,
                    updated_at=excluded.updated_at
                """,
                (
                    position_id,
                    grade.strip(),
                    setup_tag.strip(),
                    emotion_tag.strip(),
                    session_tag.strip(),
                    notes.strip(),
                    lessons.strip(),
                    1 if reviewed else 0,
                    now_iso,
                ),
            )
        return {
            "position_id": position_id,
            "grade": grade.strip(),
            "setup_tag": setup_tag.strip(),
            "emotion_tag": emotion_tag.strip(),
            "session_tag": session_tag.strip(),
            "notes": notes.strip(),
            "lessons": lessons.strip(),
            "reviewed": reviewed,
            "updated_at": now_iso,
        }

    def save_period_journal(
        self,
        period_type: str,
        period_key: str,
        *,
        mood: str = "",
        plan_followed: bool = True,
        notes: str = "",
    ) -> dict[str, Any]:
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO period_journal (
                    period_type, period_key, mood, plan_followed, notes, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(period_type, period_key) DO UPDATE SET
                    mood=excluded.mood,
                    plan_followed=excluded.plan_followed,
                    notes=excluded.notes,
                    updated_at=excluded.updated_at
                """,
                (
                    period_type,
                    period_key,
                    mood.strip(),
                    1 if plan_followed else 0,
                    notes.strip(),
                    now_iso,
                ),
            )
        return {
            "period_type": period_type,
            "period_key": period_key,
            "mood": mood.strip(),
            "plan_followed": plan_followed,
            "notes": notes.strip(),
            "updated_at": now_iso,
        }

    def load_period_journals(self) -> dict[tuple[str, str], dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM period_journal").fetchall()
        out: dict[tuple[str, str], dict[str, Any]] = {}
        for r in rows:
            out[(str(r["period_type"]), str(r["period_key"]))] = {
                "mood": str(r["mood"]),
                "plan_followed": bool(r["plan_followed"]),
                "notes": str(r["notes"]),
                "updated_at": str(r["updated_at"]),
            }
        return out

    def save_account_cache(self, account: AccountSnapshot) -> None:
        now_iso = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO account_cache (id, payload_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    payload_json=excluded.payload_json,
                    updated_at=excluded.updated_at
                """,
                (json.dumps(account.to_dict()), now_iso),
            )

    def load_account_cache(self) -> AccountSnapshot:
        with self._connect() as conn:
            row = conn.execute("SELECT payload_json FROM account_cache WHERE id = 1").fetchone()
        if row is None:
            return AccountSnapshot(connected=False, source="cached")
        data = json.loads(str(row["payload_json"]))
        return AccountSnapshot(
            connected=False,
            source="cached",
            login=int(data.get("login", 0)),
            server=str(data.get("server", "")),
            currency=str(data.get("currency", "USD")),
            is_demo=bool(data.get("is_demo", True)),
            balance=float(data.get("balance", 0.0)),
            equity=float(data.get("equity", 0.0)),
            margin=float(data.get("margin", 0.0)),
            margin_free=float(data.get("margin_free", 0.0)),
            margin_level=float(data.get("margin_level", 0.0)),
            floating_profit=float(data.get("floating_profit", 0.0)),
            initial_deposit=float(data.get("initial_deposit", 0.0)),
            updated_at=str(data.get("updated_at", "")),
        )

    def load_control_state(self) -> ControlState:
        if not self.control_json_path.is_file():
            state = ControlState(updated_at=datetime.now(UTC).isoformat())
            self.save_control_state(state)
            return state
        try:
            raw = json.loads(self.control_json_path.read_text(encoding="utf-8"))
        except Exception:
            state = ControlState(updated_at=datetime.now(UTC).isoformat())
            self.save_control_state(state)
            return state

        fx_pairs = {p: True for p in DEFAULT_FOREX_PAIRS}
        fx_pairs.update({str(k).upper(): bool(v) for k, v in raw.get("forex_pairs", {}).items()})
        nq_pairs = {p: True for p in DEFAULT_NASDAQ_PAIRS}
        nq_pairs.update({str(k).upper(): bool(v) for k, v in raw.get("nasdaq_pairs", {}).items()})
        nq_engines = {"premarket": True, "orb": True, "vwap_pullback": True}
        nq_engines.update({str(k): bool(v) for k, v in raw.get("nasdaq_engines", {}).items()})
        sc_pairs = {p: True for p in DEFAULT_FOREX_PAIRS}
        sc_pairs.update({str(k).upper(): bool(v) for k, v in raw.get("scalper_pairs", {}).items()})
        sc_engines = {"sweep": True, "pullback": True}
        sc_engines.update({str(k): bool(v) for k, v in raw.get("scalper_engines", {}).items()})
        notes = {str(k).upper(): str(v) for k, v in raw.get("pair_notes", {}).items()}

        return ControlState(
            forex_enabled=bool(raw.get("forex_enabled", True)),
            nasdaq_enabled=bool(raw.get("nasdaq_enabled", True)),
            scalper_enabled=bool(raw.get("scalper_enabled", True)),
            forex_pairs=fx_pairs,
            nasdaq_pairs=nq_pairs,
            nasdaq_engines=nq_engines,
            scalper_pairs=sc_pairs,
            scalper_engines=sc_engines,
            pair_notes=notes,
            ea_bridge_connected=self.mt5_common_dir is not None,
            updated_at=str(raw.get("updated_at", "")),
        )

    def save_control_state(self, state: ControlState) -> ControlState:
        state.updated_at = datetime.now(UTC).isoformat()
        state.ea_bridge_connected = self.mt5_common_dir is not None
        payload = state.to_dict()
        self.control_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        # Flat key=value config read live by JarvisScalperEA (and ready for other EAs)
        lines = [
            f"updated_at={state.updated_at}",
            f"forex_enabled={1 if state.forex_enabled else 0}",
            f"nasdaq_enabled={1 if state.nasdaq_enabled else 0}",
            f"scalper_enabled={1 if state.scalper_enabled else 0}",
        ]
        for pair, enabled in sorted(state.forex_pairs.items()):
            lines.append(f"pair_{pair}={1 if enabled else 0}")
        for pair, enabled in sorted(state.nasdaq_pairs.items()):
            lines.append(f"pair_{pair}={1 if enabled else 0}")
        for eng, enabled in sorted(state.nasdaq_engines.items()):
            lines.append(f"nasdaq_engine_{eng}={1 if enabled else 0}")
        for pair, enabled in sorted(state.scalper_pairs.items()):
            lines.append(f"scalper_pair_{pair}={1 if enabled else 0}")
        for eng, enabled in sorted(state.scalper_engines.items()):
            lines.append(f"scalper_engine_{eng}={1 if enabled else 0}")
        cfg_content = "\n".join(lines) + "\n"
        self.control_cfg_path.write_text(cfg_content, encoding="utf-8")

        # Mirror directly into MT5 Common\Files\jervis_control.cfg for live EA switching
        if self.mt5_common_dir is not None:
            try:
                self.mt5_common_dir.mkdir(parents=True, exist_ok=True)
                (self.mt5_common_dir / "jervis_control.cfg").write_text(
                    cfg_content, encoding="utf-8"
                )
            except OSError:
                pass
        return state

    def load_trade_reasons(self) -> dict[int, tuple[str, str]]:
        """Read structured trade grades & entry reasons logged by live Jervis EAs."""
        out: dict[int, tuple[str, str]] = {}
        candidates: list[Path] = [self.data_dir / "jervis_trade_reasons.log"]
        if self.mt5_common_dir is not None:
            candidates.append(self.mt5_common_dir / "jervis_trade_reasons.log")
        for path in candidates:
            if not path.exists():
                continue
            try:
                for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                    parts = raw_line.strip().split("\t")
                    if len(parts) < 4:
                        continue
                    try:
                        ticket = int(parts[0])
                    except ValueError:
                        continue
                    grade = parts[1].strip()
                    reason = parts[3].strip()
                    if ticket > 0 and (grade or reason):
                        out[ticket] = (grade, reason)
            except OSError:
                continue
        return out
