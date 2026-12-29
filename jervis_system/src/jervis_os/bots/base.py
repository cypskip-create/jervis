"""Shared Isolated Paper-Bot Runtime, SQLite Ledger & Mainboard Graduation Scorecard.

Guarantees:
  - Strict PAPER mode default (`armed=False`): zero live funds or exchange keys touched.
  - Zero coupling to MT5 EAs or `jervis_os_control.cfg`.
  - Every entry passes through `DeterministicWall` (KILL file, daily loss cap, max DD).
  - Transparent Graduation Gate: tracks trade count, win rate, expectancy, Sharpe, and
    max drawdown so only proven bots earn `READY_FOR_MAINBOARD`.
"""

from __future__ import annotations

import json
import math
import sqlite3
import threading
import uuid
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..domain.models import utc_now_iso
from ..risk.wall import DeterministicWall
from ..storage.sqlite_safe import connect_sqlite


@dataclass(slots=True)
class BotPaperPosition:
    position_id: str
    bot_id: str
    symbol: str
    side: str  # LONG | SHORT | YES | NO | UP | DOWN
    entry_price: float
    current_price: float
    peak_price: float
    quantity: float
    remaining_qty: float
    notional_usd: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    tp1_hit: bool = False
    tp2_hit: bool = False
    entry_liquidity_usd: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)
    opened_at: str = field(default_factory=utc_now_iso)

    @property
    def unrealized_pnl_usd(self) -> float:
        sign = -1.0 if self.side.upper() == "SHORT" else 1.0
        return sign * (self.current_price - self.entry_price) * self.remaining_qty

    @property
    def unrealized_pnl_pct(self) -> float:
        if self.entry_price <= 1e-12:
            return 0.0
        sign = -1.0 if self.side.upper() == "SHORT" else 1.0
        return sign * ((self.current_price / self.entry_price) - 1.0) * 100.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "position_id": self.position_id,
            "bot_id": self.bot_id,
            "symbol": self.symbol,
            "side": self.side,
            "entry_price": round(self.entry_price, 8),
            "current_price": round(self.current_price, 8),
            "peak_price": round(self.peak_price, 8),
            "quantity": round(self.quantity, 6),
            "remaining_qty": round(self.remaining_qty, 6),
            "notional_usd": round(self.notional_usd, 2),
            "stop_loss": round(self.stop_loss, 8),
            "take_profit_1": round(self.take_profit_1, 8),
            "take_profit_2": round(self.take_profit_2, 8),
            "tp1_hit": self.tp1_hit,
            "tp2_hit": self.tp2_hit,
            "entry_liquidity_usd": round(self.entry_liquidity_usd, 2),
            "unrealized_pnl_usd": round(self.unrealized_pnl_usd, 2),
            "unrealized_pnl_pct": round(self.unrealized_pnl_pct, 2),
            "metadata": self.metadata,
            "opened_at": self.opened_at,
        }


class BotLabStore:
    """Thread-safe SQLite store for all isolated paper bots in the Bots Lab."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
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
                CREATE TABLE IF NOT EXISTS lab_positions (
                    position_id TEXT PRIMARY KEY,
                    bot_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    current_price REAL NOT NULL,
                    peak_price REAL NOT NULL,
                    quantity REAL NOT NULL,
                    remaining_qty REAL NOT NULL,
                    notional_usd REAL NOT NULL,
                    stop_loss REAL NOT NULL,
                    take_profit_1 REAL NOT NULL,
                    take_profit_2 REAL NOT NULL,
                    tp1_hit INTEGER NOT NULL DEFAULT 0,
                    tp2_hit INTEGER NOT NULL DEFAULT 0,
                    entry_liquidity_usd REAL NOT NULL DEFAULT 0.0,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    opened_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_lab_pos_bot ON lab_positions(bot_id);

                CREATE TABLE IF NOT EXISTS lab_trades (
                    trade_id TEXT PRIMARY KEY,
                    bot_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    exit_price REAL NOT NULL,
                    quantity REAL NOT NULL,
                    realized_pnl_usd REAL NOT NULL,
                    return_pct REAL NOT NULL,
                    exit_reason TEXT NOT NULL,
                    label TEXT NOT NULL DEFAULT 'PAPER',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    opened_at TEXT NOT NULL,
                    closed_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_lab_tr_bot ON lab_trades(bot_id, closed_at DESC);

                CREATE TABLE IF NOT EXISTS lab_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    bot_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_lab_ev_bot ON lab_events(bot_id, seq DESC);

                CREATE TABLE IF NOT EXISTS lab_seen_keys (
                    bot_id TEXT NOT NULL,
                    dedup_key TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (bot_id, dedup_key)
                );

                CREATE TABLE IF NOT EXISTS lab_bot_configs (
                    bot_id TEXT PRIMARY KEY,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                );
                """
            )

    def save_bot_config(self, bot_id: str, config_dict: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO lab_bot_configs (bot_id, config_json, updated_at) VALUES (?, ?, ?)",
                (bot_id, json.dumps(config_dict), utc_now_iso()),
            )

    def load_bot_config(self, bot_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT config_json FROM lab_bot_configs WHERE bot_id = ?", (bot_id,)
            ).fetchone()
        if row is None:
            return {}
        try:
            data = json.loads(str(row["config_json"] or "{}"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def has_seen(self, bot_id: str, dedup_key: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM lab_seen_keys WHERE bot_id = ? AND dedup_key = ?",
                (bot_id, dedup_key),
            ).fetchone()
            return row is not None

    def mark_seen(self, bot_id: str, dedup_key: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO lab_seen_keys (bot_id, dedup_key, created_at) VALUES (?, ?, ?)",
                (bot_id, dedup_key, utc_now_iso()),
            )

    def try_claim_seen(self, bot_id: str, dedup_key: str) -> bool:
        """Atomically claim a dedup key; returns True ONLY for the single winner across threads/processes."""
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO lab_seen_keys (bot_id, dedup_key, created_at) VALUES (?, ?, ?)",
                (bot_id, dedup_key, utc_now_iso()),
            )
            return cur.rowcount == 1

    def reset_bot_ledger(self, bot_id: str, *, keep_blacklists: bool = True) -> dict[str, int]:
        """Cleanly reset one isolated paper bot's positions, trades, events & entry dedup keys."""
        with self._connect() as conn:
            p_cnt = conn.execute("DELETE FROM lab_positions WHERE bot_id = ?", (bot_id,)).rowcount
            t_cnt = conn.execute("DELETE FROM lab_trades WHERE bot_id = ?", (bot_id,)).rowcount
            e_cnt = conn.execute("DELETE FROM lab_events WHERE bot_id = ?", (bot_id,)).rowcount
            if keep_blacklists:
                k_cnt = conn.execute(
                    "DELETE FROM lab_seen_keys WHERE bot_id = ? AND dedup_key NOT LIKE 'rug_%'",
                    (bot_id,),
                ).rowcount
            else:
                k_cnt = conn.execute("DELETE FROM lab_seen_keys WHERE bot_id = ?", (bot_id,)).rowcount
        return {"positions_cleared": p_cnt, "trades_cleared": t_cnt, "events_cleared": e_cnt, "keys_cleared": k_cnt}

    def upsert_position(self, pos: BotPaperPosition) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO lab_positions (
                    position_id, bot_id, symbol, side, entry_price, current_price, peak_price,
                    quantity, remaining_qty, notional_usd, stop_loss, take_profit_1, take_profit_2,
                    tp1_hit, tp2_hit, entry_liquidity_usd, metadata_json, opened_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pos.position_id,
                    pos.bot_id,
                    pos.symbol,
                    pos.side,
                    pos.entry_price,
                    pos.current_price,
                    pos.peak_price,
                    pos.quantity,
                    pos.remaining_qty,
                    pos.notional_usd,
                    pos.stop_loss,
                    pos.take_profit_1,
                    pos.take_profit_2,
                    1 if pos.tp1_hit else 0,
                    1 if pos.tp2_hit else 0,
                    pos.entry_liquidity_usd,
                    json.dumps(pos.metadata),
                    pos.opened_at,
                ),
            )

    def delete_position(self, position_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM lab_positions WHERE position_id = ?", (position_id,))

    def list_positions(self, bot_id: str) -> list[BotPaperPosition]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM lab_positions WHERE bot_id = ? ORDER BY opened_at DESC", (bot_id,)
            ).fetchall()
        out: list[BotPaperPosition] = []
        for r in rows:
            out.append(
                BotPaperPosition(
                    position_id=str(r["position_id"]),
                    bot_id=str(r["bot_id"]),
                    symbol=str(r["symbol"]),
                    side=str(r["side"]),
                    entry_price=float(r["entry_price"]),
                    current_price=float(r["current_price"]),
                    peak_price=float(r["peak_price"]),
                    quantity=float(r["quantity"]),
                    remaining_qty=float(r["remaining_qty"]),
                    notional_usd=float(r["notional_usd"]),
                    stop_loss=float(r["stop_loss"]),
                    take_profit_1=float(r["take_profit_1"]),
                    take_profit_2=float(r["take_profit_2"]),
                    tp1_hit=bool(r["tp1_hit"]),
                    tp2_hit=bool(r["tp2_hit"]),
                    entry_liquidity_usd=float(r["entry_liquidity_usd"]),
                    metadata=json.loads(str(r["metadata_json"] or "{}")),
                    opened_at=str(r["opened_at"]),
                )
            )
        return out

    def record_closed_trade(
        self,
        *,
        bot_id: str,
        symbol: str,
        side: str,
        entry_price: float,
        exit_price: float,
        quantity: float,
        realized_pnl_usd: float,
        return_pct: float,
        exit_reason: str,
        opened_at: str,
        metadata: dict[str, Any] | None = None,
        label: str = "PAPER",
    ) -> dict[str, Any]:
        tid = f"tr_{uuid.uuid4().hex[:10]}"
        closed_at = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lab_trades (
                    trade_id, bot_id, symbol, side, entry_price, exit_price, quantity,
                    realized_pnl_usd, return_pct, exit_reason, label, metadata_json, opened_at, closed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    bot_id,
                    symbol,
                    side,
                    entry_price,
                    exit_price,
                    quantity,
                    round(realized_pnl_usd, 4),
                    round(return_pct, 3),
                    exit_reason,
                    label,
                    json.dumps(metadata or {}),
                    opened_at,
                    closed_at,
                ),
            )
        return {
            "trade_id": tid,
            "bot_id": bot_id,
            "symbol": symbol,
            "side": side,
            "realized_pnl_usd": round(realized_pnl_usd, 2),
            "return_pct": round(return_pct, 2),
            "exit_reason": exit_reason,
            "label": label,
            "closed_at": closed_at,
        }

    def list_trades(self, bot_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM lab_trades WHERE bot_id = ? ORDER BY closed_at DESC LIMIT ?",
                (bot_id, max(1, min(limit, 500))),
            ).fetchall()
        return [
            {
                "trade_id": str(r["trade_id"]),
                "bot_id": str(r["bot_id"]),
                "symbol": str(r["symbol"]),
                "side": str(r["side"]),
                "entry_price": float(r["entry_price"]),
                "exit_price": float(r["exit_price"]),
                "quantity": float(r["quantity"]),
                "realized_pnl_usd": round(float(r["realized_pnl_usd"]), 2),
                "return_pct": round(float(r["return_pct"]), 2),
                "exit_reason": str(r["exit_reason"]),
                "label": str(r["label"]),
                "metadata": json.loads(str(r["metadata_json"] or "{}")),
                "opened_at": str(r["opened_at"]),
                "closed_at": str(r["closed_at"]),
            }
            for r in rows
        ]

    def log_event(self, bot_id: str, event_type: str, summary: str, payload: dict[str, Any] | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO lab_events (bot_id, event_type, summary, payload_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (bot_id, event_type, summary[:300], json.dumps(payload or {}), utc_now_iso()),
            )

    def list_events(self, bot_id: str, *, limit: int = 40) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM lab_events WHERE bot_id = ? ORDER BY seq DESC LIMIT ?",
                (bot_id, max(1, min(limit, 200))),
            ).fetchall()
        return [
            {
                "seq": int(r["seq"]),
                "bot_id": str(r["bot_id"]),
                "event_type": str(r["event_type"]),
                "summary": str(r["summary"]),
                "payload": json.loads(str(r["payload_json"] or "{}")),
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ]


def compute_graduation_scorecard(
    trades: list[dict[str, Any]],
    *,
    initial_capital: float,
    min_trades: int = 30,
) -> dict[str, Any]:
    """Evaluate whether an isolated paper bot is statistically ready for Mainboard promotion."""
    n = len(trades)
    if n == 0:
        return {
            "status": "AWAITING_PAPER_TRADES",
            "ready_for_mainboard": False,
            "trades": 0,
            "min_trades_required": min_trades,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "expectancy_usd": 0.0,
            "max_drawdown_pct": 0.0,
            "realized_pnl_usd": 0.0,
            "blockers": [f"Need at least {min_trades} settled paper trades (have 0)"],
        }

    pnls = [float(t["realized_pnl_usd"]) for t in reversed(trades)]  # chronological
    wins = [p for p in pnls if p > 0.0]
    losses = [p for p in pnls if p <= 0.0]
    win_rate = (len(wins) / n) * 100.0
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (gross_win if gross_win > 0 else 0.0)
    realized = sum(pnls)
    expectancy = realized / n

    eq = initial_capital
    peak = initial_capital
    max_dd = 0.0
    for p in pnls:
        eq += p
        peak = max(peak, eq)
        dd = ((eq / max(peak, 1e-9)) - 1.0) * 100.0
        max_dd = min(max_dd, dd)

    rets = [p / max(initial_capital, 1.0) for p in pnls]
    mean_r = sum(rets) / n
    var_r = sum((r - mean_r) ** 2 for r in rets) / max(1, n - 1) if n > 1 else 0.0
    sharpe_approx = (mean_r / math.sqrt(var_r) * math.sqrt(min(252.0, float(n)))) if var_r > 1e-12 else 0.0

    blockers: list[str] = []
    if n < min_trades:
        blockers.append(f"Need >= {min_trades} paper trades (have {n})")
    if realized <= 0.0:
        blockers.append("Realized paper PnL is not positive")
    if pf < 1.25:
        blockers.append(f"Profit Factor {pf:.2f} < 1.25")
    if abs(max_dd) > 15.0:
        blockers.append(f"Max Drawdown {max_dd:.1f}% exceeds -15% ceiling")

    ready = len(blockers) == 0
    return {
        "status": "READY_FOR_MAINBOARD" if ready else "PAPER_TESTING",
        "ready_for_mainboard": ready,
        "trades": n,
        "min_trades_required": min_trades,
        "win_rate_pct": round(win_rate, 1),
        "profit_factor": round(pf, 2),
        "expectancy_usd": round(expectancy, 2),
        "sharpe_proxy": round(sharpe_approx, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "realized_pnl_usd": round(realized, 2),
        "blockers": blockers,
    }


class IsolatedBotBase(ABC):
    """Base class for every isolated standalone paper bot in Jervis Bots Lab."""

    def __init__(
        self,
        *,
        bot_id: str,
        display_name: str,
        category: str,
        store: BotLabStore,
        wall: DeterministicWall,
        initial_capital: float = 1000.0,
        poll_interval_seconds: float = 60.0,
        allow_network: bool = True,
    ) -> None:
        self.bot_id = bot_id
        self.display_name = display_name
        self.category = category
        self.store = store
        self.wall = wall
        self.initial_capital = max(50.0, float(initial_capital))
        self.poll_interval_seconds = max(5.0, float(poll_interval_seconds))
        self.allow_network = allow_network
        self.armed: bool = False  # HARD DEFAULT: PAPER ONLY
        self._running = False
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._last_cycle: dict[str, Any] | None = None
        self._cycle_count: int = 0

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._running:
                return {"bot_id": self.bot_id, "running": True, "note": "Already running"}
            self._stop_evt.clear()
            self._running = True
            self._thread = threading.Thread(
                target=self._loop, name=f"jervis-bot-{self.bot_id}", daemon=True
            )
            self._thread.start()
            self.store.log_event(self.bot_id, "BOT_STARTED", f"{self.display_name} started in PAPER mode")
            return {"bot_id": self.bot_id, "running": True, "label": "PAPER"}

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._running = False
            self._stop_evt.set()
            self.store.log_event(self.bot_id, "BOT_STOPPED", f"{self.display_name} stopped")
            return {"bot_id": self.bot_id, "running": False}

    def _loop(self) -> None:
        while not self._stop_evt.is_set():
            try:
                self.run_once()
            except Exception as exc:
                self.store.log_event(self.bot_id, "CYCLE_ERROR", f"Cycle error: {exc}")
            self._stop_evt.wait(self.poll_interval_seconds)

    def run_once(self) -> dict[str, Any]:
        """Run one deterministic scan -> Wall check -> paper entry/exit cycle."""
        with self._lock:
            if self.wall.is_kill_file_present():
                res = {"bot_id": self.bot_id, "skipped": True, "reason": "KILL_FILE_ACTIVE", "at": utc_now_iso()}
                self._last_cycle = res
                return res
            res = self._execute_cycle()
            self._cycle_count += 1
            res["cycle_number"] = self._cycle_count
            res["label"] = "PAPER"
            res["at"] = utc_now_iso()
            self._last_cycle = res
            return res

    def reset_runtime_counters(self) -> None:
        """Reset in-memory cycle counter and cached last-cycle snapshot."""
        with self._lock:
            self._cycle_count = 0
            self._last_cycle = None

    @abstractmethod
    def _execute_cycle(self) -> dict[str, Any]:
        """Subclasses implement one scan + entry/exit management tick."""

    def get_status(self) -> dict[str, Any]:
        positions = self.store.list_positions(self.bot_id)
        trades = self.store.list_trades(self.bot_id, limit=100)
        realized = sum(float(t["realized_pnl_usd"]) for t in trades)
        unrealized = sum(p.unrealized_pnl_usd for p in positions)
        equity = self.initial_capital + realized + unrealized
        open_notional = sum(p.notional_usd for p in positions)
        grad = compute_graduation_scorecard(trades, initial_capital=self.initial_capital)
        return {
            "bot_id": self.bot_id,
            "display_name": self.display_name,
            "category": self.category,
            "label": "PAPER",
            "armed": self.armed,
            "running": self._running,
            "poll_interval_seconds": self.poll_interval_seconds,
            "cycle_count": self._cycle_count,
            "initial_capital_usd": round(self.initial_capital, 2),
            "equity_usd": round(equity, 2),
            "realized_pnl_usd": round(realized, 2),
            "unrealized_pnl_usd": round(unrealized, 2),
            "open_notional_usd": round(open_notional, 2),
            "open_positions_count": len(positions),
            "open_positions": [p.to_dict() for p in positions],
            "recent_trades": trades[:20],
            "recent_events": self.store.list_events(self.bot_id, limit=20),
            "graduation": grad,
            "last_cycle": self._last_cycle,
        }
