"""FastAPI local server for the Jervis Control Center, MT5 Report & Trading Journal."""

from __future__ import annotations

import csv
import io
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .analytics import build_journal_summary, compute_mt5_report
from .models import (
    DEFAULT_FOREX_PAIRS,
    DEFAULT_NASDAQ_PAIRS,
    AccountSnapshot,
    ClosedTradeRecord,
    ControlState,
    OpenPositionRecord,
    infer_trade_grade_and_reason,
)
from .mt5_reader import ReadOnlyMT5Reader
from .storage import DashboardStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


class TradeJournalPayload(BaseModel):
    grade: str = Field(default="", max_length=8)
    setup_tag: str = Field(default="", max_length=64)
    emotion_tag: str = Field(default="", max_length=64)
    session_tag: str = Field(default="", max_length=64)
    notes: str = Field(default="", max_length=4000)
    lessons: str = Field(default="", max_length=2000)
    reviewed: bool = False


class PeriodJournalPayload(BaseModel):
    mood: str = Field(default="", max_length=40)
    plan_followed: bool = True
    notes: str = Field(default="", max_length=4000)


class ControlUpdatePayload(BaseModel):
    forex_enabled: bool | None = None
    nasdaq_enabled: bool | None = None
    scalper_enabled: bool | None = None
    forex_pairs: dict[str, bool] | None = None
    nasdaq_pairs: dict[str, bool] | None = None
    nasdaq_engines: dict[str, bool] | None = None
    scalper_pairs: dict[str, bool] | None = None
    scalper_engines: dict[str, bool] | None = None
    pair_notes: dict[str, str] | None = None


class ClosePositionPayload(BaseModel):
    percent: float | None = Field(default=None, gt=0.0, le=100.0)
    volume: float | None = Field(default=None, gt=0.0)


def create_app(
    *,
    data_dir: Path | None = None,
    reader: ReadOnlyMT5Reader | None = None,
) -> FastAPI:
    store = DashboardStore(data_dir=data_dir)
    mt5_reader = reader or ReadOnlyMT5Reader()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):  # type: ignore[no-untyped-def]
        yield
        mt5_reader.shutdown()

    app = FastAPI(title="Jervis Trading Control Center", version="1.0.0", lifespan=lifespan)

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    def _sync_live(
        *, bot: str = "all", days: int = 180
    ) -> tuple[AccountSnapshot, list[OpenPositionRecord], list[ClosedTradeRecord], str]:
        account, open_pos, closed, err = mt5_reader.snapshot(days=days)
        if account is not None:
            store.save_account_cache(account)
            if closed:
                store.upsert_closed_trades(closed)
        else:
            account = store.load_account_cache()

        stored_trades = store.list_closed_trades(bot=bot)
        filtered_open = (
            open_pos if bot == "all" else [p for p in open_pos if p.bot == bot]
        )
        reason_map = store.load_trade_reasons()
        for pos in filtered_open:
            inferred_grade, inferred_reason = infer_trade_grade_and_reason(
                pos.bot, pos.comment, ticket=pos.ticket, reason_map=reason_map
            )
            if not pos.grade:
                pos.grade = inferred_grade
            if not pos.entry_reason:
                pos.entry_reason = inferred_reason
        for tr in stored_trades:
            inferred_grade, inferred_reason = infer_trade_grade_and_reason(
                tr.bot, tr.comment, ticket=tr.position_id, reason_map=reason_map
            )
            if not tr.grade:
                tr.grade = inferred_grade
            if not tr.entry_reason:
                tr.entry_reason = inferred_reason
        return account, filtered_open, stored_trades, err

    @app.get("/")
    def serve_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/overview")
    def get_overview(
        bot: str = Query(default="all", pattern="^(all|forex|nasdaq|scalper|manual)$"),
        days: int = Query(default=180, ge=1, le=3650),
    ) -> dict[str, Any]:
        account, open_pos, trades, err = _sync_live(bot=bot, days=days)
        report = compute_mt5_report(trades, initial_deposit=account.initial_deposit)
        control = store.load_control_state()
        return {
            "bot_filter": bot,
            "capabilities": {"partial_close": True},
            "account": account.to_dict(),
            "connection_error": err,
            "open_positions": [p.to_dict() for p in open_pos],
            "report": report,
            "control": control.to_dict(),
            "recent_trades": [t.to_dict() for t in trades[:10]],
        }

    @app.get("/api/trades")
    def get_trades(
        bot: str = Query(default="all", pattern="^(all|forex|nasdaq|scalper|manual)$"),
        symbol: str = Query(default="all"),
        outcome: str = Query(default="all", pattern="^(all|WIN|LOSS|BREAKEVEN)$"),
        direction: str = Query(default="all", pattern="^(all|BUY|SELL)$"),
        search: str = Query(default=""),
        days: int = Query(default=180, ge=1, le=3650),
    ) -> dict[str, Any]:
        _account, _open, trades, err = _sync_live(bot=bot, days=days)
        q = search.strip().lower()
        sym_up = symbol.strip().upper()
        filtered: list[ClosedTradeRecord] = []
        for t in trades:
            if sym_up != "ALL" and t.canonical_symbol != sym_up and t.symbol.upper() != sym_up:
                continue
            if outcome != "all" and t.outcome != outcome:
                continue
            if direction != "all" and t.direction != direction:
                continue
            if q and not any(
                q in field.lower()
                for field in (
                    str(t.position_id),
                    t.symbol,
                    t.canonical_symbol,
                    t.comment,
                    t.grade,
                    t.entry_reason,
                    t.setup_tag,
                    t.emotion_tag,
                    t.notes,
                    t.lessons,
                )
            ):
                continue
            filtered.append(t)

        symbols = sorted({t.canonical_symbol for t in trades})
        return {
            "count": len(filtered),
            "symbols": symbols,
            "connection_error": err,
            "trades": [t.to_dict() for t in filtered],
        }

    @app.get("/api/journal")
    def get_journal(
        bot: str = Query(default="all", pattern="^(all|forex|nasdaq|scalper|manual)$"),
        year: int | None = Query(default=None, ge=2020, le=2050),
        month: int | None = Query(default=None, ge=1, le=12),
        days: int = Query(default=365, ge=1, le=3650),
    ) -> dict[str, Any]:
        _account, _open, trades, err = _sync_live(bot=bot, days=days)
        period_notes = store.load_period_journals()
        journal = build_journal_summary(
            trades, period_notes=period_notes, year=year, month=month
        )
        return {
            "bot_filter": bot,
            "connection_error": err,
            "journal": journal,
            "trades": [t.to_dict() for t in trades],
        }

    @app.put("/api/journal/trade/{position_id}")
    def update_trade_journal(position_id: int, body: TradeJournalPayload) -> dict[str, Any]:
        saved = store.save_trade_journal(
            position_id,
            grade=body.grade,
            setup_tag=body.setup_tag,
            emotion_tag=body.emotion_tag,
            session_tag=body.session_tag,
            notes=body.notes,
            lessons=body.lessons,
            reviewed=body.reviewed,
        )
        return {"ok": True, "entry": saved}

    @app.put("/api/journal/period/{period_type}/{period_key}")
    def update_period_journal(
        period_type: str,
        period_key: str,
        body: PeriodJournalPayload,
    ) -> dict[str, Any]:
        if period_type not in {"daily", "weekly", "monthly"}:
            return {"ok": False, "error": "period_type must be daily, weekly, or monthly"}
        saved = store.save_period_journal(
            period_type,
            period_key,
            mood=body.mood,
            plan_followed=body.plan_followed,
            notes=body.notes,
        )
        return {"ok": True, "entry": saved}

    @app.get("/api/control")
    def get_control() -> dict[str, Any]:
        state = store.load_control_state()
        return {
            "control": state.to_dict(),
            "control_json_path": str(store.control_json_path),
            "control_cfg_path": str(store.control_cfg_path),
        }

    @app.put("/api/control")
    def update_control(body: ControlUpdatePayload) -> dict[str, Any]:
        current = store.load_control_state()
        fx_pairs = dict(current.forex_pairs)
        if body.forex_pairs is not None:
            for k, v in body.forex_pairs.items():
                key = k.strip().upper()
                if key in DEFAULT_FOREX_PAIRS or key:
                    fx_pairs[key] = bool(v)

        nq_pairs = dict(current.nasdaq_pairs)
        if body.nasdaq_pairs is not None:
            for k, v in body.nasdaq_pairs.items():
                key = k.strip().upper()
                if key in DEFAULT_NASDAQ_PAIRS or key:
                    nq_pairs[key] = bool(v)

        nq_engines = dict(current.nasdaq_engines)
        if body.nasdaq_engines is not None:
            for k, v in body.nasdaq_engines.items():
                nq_engines[k.strip()] = bool(v)

        sc_pairs = dict(current.scalper_pairs)
        if body.scalper_pairs is not None:
            for k, v in body.scalper_pairs.items():
                key = k.strip().upper()
                if key in DEFAULT_FOREX_PAIRS or key:
                    sc_pairs[key] = bool(v)

        sc_engines = dict(current.scalper_engines)
        if body.scalper_engines is not None:
            for k, v in body.scalper_engines.items():
                sc_engines[k.strip()] = bool(v)

        pair_notes = dict(current.pair_notes)
        if body.pair_notes is not None:
            for k, note_val in body.pair_notes.items():
                pair_notes[k.strip().upper()] = note_val.strip()

        updated = ControlState(
            forex_enabled=(
                current.forex_enabled if body.forex_enabled is None else body.forex_enabled
            ),
            nasdaq_enabled=(
                current.nasdaq_enabled if body.nasdaq_enabled is None else body.nasdaq_enabled
            ),
            scalper_enabled=(
                current.scalper_enabled if body.scalper_enabled is None else body.scalper_enabled
            ),
            forex_pairs=fx_pairs,
            nasdaq_pairs=nq_pairs,
            nasdaq_engines=nq_engines,
            scalper_pairs=sc_pairs,
            scalper_engines=sc_engines,
            pair_notes=pair_notes,
            ea_bridge_connected=current.ea_bridge_connected,
        )
        saved = store.save_control_state(updated)
        return {
            "ok": True,
            "control": saved.to_dict(),
            "control_json_path": str(store.control_json_path),
            "control_cfg_path": str(store.control_cfg_path),
        }

    @app.post("/api/positions/{ticket}/close")
    def close_open_position(
        ticket: int,
        body: ClosePositionPayload | None = None,
    ) -> dict[str, Any]:
        payload = body or ClosePositionPayload()
        pct = 100.0 if payload.percent is None else payload.percent
        result = mt5_reader.close_position(
            ticket,
            percent=pct,
            volume=payload.volume,
        )
        if result.get("ok"):
            _sync_live(bot="all", days=180)
        return result

    @app.post("/api/sync")
    def trigger_sync(days: int = Query(default=180, ge=1, le=3650)) -> dict[str, Any]:
        account, open_pos, trades, err = _sync_live(bot="all", days=days)
        return {
            "ok": account.connected,
            "connection_error": err,
            "open_count": len(open_pos),
            "closed_count": len(trades),
            "updated_at": account.updated_at,
        }

    @app.get("/api/export/csv")
    def export_csv(
        bot: str = Query(default="all", pattern="^(all|forex|nasdaq|scalper|manual)$"),
    ) -> Response:
        trades = store.list_closed_trades(bot=bot)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "PositionID",
                "Bot",
                "Magic",
                "Symbol",
                "Canonical",
                "Direction",
                "Volume",
                "OpenTimeUTC",
                "CloseTimeUTC",
                "DurationMin",
                "EntryPrice",
                "ExitPrice",
                "SL",
                "TP",
                "GrossProfit",
                "Commission",
                "Swap",
                "NetProfit",
                "Outcome",
                "RMultiple",
                "Comment",
                "Grade",
                "SetupTag",
                "EmotionTag",
                "SessionTag",
                "Notes",
                "Lessons",
                "Reviewed",
            ]
        )
        for t in trades:
            writer.writerow(
                [
                    t.position_id,
                    t.bot,
                    t.magic,
                    t.symbol,
                    t.canonical_symbol,
                    t.direction,
                    t.volume,
                    t.open_time,
                    t.close_time,
                    round(t.duration_minutes, 1),
                    t.entry_price,
                    t.exit_price,
                    t.sl,
                    t.tp,
                    round(t.gross_profit, 2),
                    round(t.commission, 2),
                    round(t.swap, 2),
                    round(t.net_profit, 2),
                    t.outcome,
                    round(t.r_multiple, 2) if t.r_multiple is not None else "",
                    t.comment,
                    t.grade,
                    t.setup_tag,
                    t.emotion_tag,
                    t.session_tag,
                    t.notes,
                    t.lessons,
                    "Yes" if t.reviewed else "No",
                ]
            )
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="jervis_{bot}_journal.csv"'},
        )

    return app
