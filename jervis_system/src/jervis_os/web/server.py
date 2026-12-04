"""FastAPI Unified Command Center API + real-time Server-Sent Events (SSE) stream."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..accounts.manager import AccountProfile, AccountType, PropDrawdownType, PropFirmRules
from ..domain.models import AssetClass, Direction, OrderIntent
from ..engine.supervisor import JervisSupervisor
from ..intelligence.drift import TradeOutcome
from ..ops.news_hub import NewsEvent
from ..ops.telegram_gateway import TelegramCommandGateway
from ..terminal.models import MarketSegment, PortfolioHolding, TerminalAlert
from .analytics import (
    build_calendar_month,
    compute_observatory_analytics,
    export_trades_csv,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


class ModeChangePayload(BaseModel):
    reason: str = Field(default="Operator action", max_length=256)
    actor: str = Field(default="operator", max_length=64)


class EmergencyFlattenPayload(BaseModel):
    confirm_phrase: str = Field(..., min_length=1, max_length=32)
    reason: str = Field(default="Manual Emergency Flatten", max_length=256)
    actor: str = Field(default="operator", max_length=64)


class BotPatchPayload(BaseModel):
    enabled: bool | None = None
    base_risk_pct: float | None = Field(default=None, ge=0.05, le=5.0)
    max_open_positions: int | None = Field(default=None, ge=1, le=20)
    max_daily_trades: int | None = Field(default=None, ge=1, le=100)
    symbols: dict[str, bool] | None = None
    engines: dict[str, bool] | None = None
    session_window_utc: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=500)


class RiskPolicyPatchPayload(BaseModel):
    max_daily_loss_pct: float | None = Field(default=None, ge=0.25, le=25.0)
    max_weekly_loss_pct: float | None = Field(default=None, ge=0.5, le=50.0)
    max_drawdown_pct: float | None = Field(default=None, ge=1.0, le=50.0)
    drawdown_mode: str | None = None
    auto_flatten_on_hard_breach: bool | None = None
    max_total_open_risk_pct: float | None = Field(default=None, ge=0.25, le=20.0)
    max_single_trade_risk_pct: float | None = Field(default=None, ge=0.05, le=5.0)
    max_global_open_positions: int | None = Field(default=None, ge=1, le=50)
    max_currency_net_risk_pct: float | None = Field(default=None, ge=0.25, le=10.0)
    max_currency_positions: int | None = Field(default=None, ge=1, le=10)
    max_cluster_risk_pct: float | None = Field(default=None, ge=0.25, le=15.0)
    allow_risk_scale_down: bool | None = None
    max_orders_per_minute: int | None = Field(default=None, ge=1, le=120)
    throttle_hysteresis_pct: float | None = Field(default=None, ge=0.0, le=5.0)


class ClosePositionPayload(BaseModel):
    percent: float = Field(default=100.0, gt=0.0, le=100.0)


class OrderIntentPayload(BaseModel):
    bot_id: str = Field(..., min_length=1, max_length=64)
    canonical_symbol: str = Field(..., min_length=2, max_length=24)
    direction: str = Field(..., pattern="^(BUY|SELL)$")
    entry_price: float | None = None
    stop_loss: float = 0.0
    take_profit: float = 0.0
    requested_risk_pct: float = Field(default=0.50, gt=0.0, le=5.0)
    engine_name: str = Field(default="manual_api", max_length=64)
    confidence_grade: str = Field(default="A", max_length=16)
    reason: str = Field(default="", max_length=256)
    execute_on_approve: bool = True


class StressScenarioPayload(BaseModel):
    scenario: str = Field(..., min_length=2, max_length=64)


class OpsConfigPatchPayload(BaseModel):
    news: dict[str, Any] | None = None
    watchdog: dict[str, Any] | None = None
    notifications: dict[str, Any] | None = None


class AddNewsEventPayload(BaseModel):
    title: str = Field(..., min_length=2, max_length=120)
    currency: str = Field(default="USD", min_length=3, max_length=6)
    impact: str = Field(default="HIGH", pattern="^(HIGH|MEDIUM|LOW)$")
    minutes_from_now: float | None = Field(default=None, ge=-30.0, le=10080.0)
    scheduled_utc: str | None = None
    forecast: str = Field(default="", max_length=32)
    previous: str = Field(default="", max_length=32)
    notes: str = Field(default="", max_length=256)


class TestAlertPayload(BaseModel):
    message: str = Field(default="Test alert from Jervis OS Control Center", max_length=400)


class RemoteCommandPayload(BaseModel):
    command: str = Field(..., min_length=1, max_length=256)
    chat_id: str = Field(default=TelegramCommandGateway.LOCAL_SIMULATOR_CHAT_ID, max_length=64)
    allow_local_ui: bool = True


class IntelligenceConfigPatchPayload(BaseModel):
    regime: dict[str, Any] | None = None
    drift: dict[str, Any] | None = None


class RecordOutcomePayload(BaseModel):
    bot_id: str = Field(..., min_length=1, max_length=64)
    canonical_symbol: str = Field(..., min_length=2, max_length=24)
    engine: str = Field(default="default", max_length=64)
    r_multiple: float = Field(..., ge=-10.0, le=20.0)
    net_pnl_usd: float = 0.0
    slippage_pips: float = Field(default=0.2, ge=0.0, le=50.0)
    is_shadow: bool = False


class ShadowReasonPayload(BaseModel):
    reason: str = Field(default="Operator shadow demotion", max_length=256)


class BriefingRequestPayload(BaseModel):
    allow_llm_call: bool = False


class LabRunPayload(BaseModel):
    bot_id: str = Field(default="forex_core", min_length=1, max_length=64)
    risk_per_trade_pct: float | None = Field(default=None, gt=0.0, le=5.0)
    num_simulations: int = Field(default=1000, ge=50, le=5000)
    horizon_trades: int = Field(default=100, ge=10, le=1000)
    method: str = Field(default="bootstrap", pattern="^(bootstrap|permutation)$")
    custom_r_series: list[float] | None = None


class GraduatePayload(BaseModel):
    force: bool = False


class AccountUpsertPayload(BaseModel):
    account_id: str = Field(..., min_length=2, max_length=64)
    display_name: str = Field(..., min_length=2, max_length=120)
    account_type: str = Field(default="PROP_CHALLENGE")
    venue_id: str = Field(default="mt5_primary", max_length=64)
    initial_balance: float = Field(default=100_000.0, gt=0.0)
    risk_scale_multiplier: float = Field(default=1.0, gt=0.0, le=2.0)
    daily_loss_limit_pct: float | None = Field(default=None, gt=0.0, le=25.0)
    max_drawdown_pct: float | None = Field(default=None, gt=0.0, le=50.0)
    drawdown_type: str = Field(default="INTRADAY_TRAILING")
    profit_target_pct: float = Field(default=8.0, ge=0.0, le=50.0)
    min_trading_days: int = Field(default=5, ge=0, le=60)
    max_best_day_share_pct: float = Field(default=30.0, gt=0.0, le=100.0)
    notes: str = Field(default="", max_length=400)


class DailyPnlPayload(BaseModel):
    date: str = Field(..., min_length=8, max_length=16)
    pnl_usd: float


class TradeJournalPayload(BaseModel):
    grade: str = Field(default="", max_length=16)
    setup_tag: str = Field(default="", max_length=64)
    emotion_tag: str = Field(default="Disciplined / Automated", max_length=64)
    session_tag: str = Field(default="", max_length=64)
    notes: str = Field(default="", max_length=2000)
    lessons: str = Field(default="", max_length=2000)
    mistake_tags: list[str] = Field(default_factory=list)
    reviewed: bool = True


class PeriodJournalPayload(BaseModel):
    mood: str = Field(default="Disciplined", max_length=64)
    plan_followed: bool = True
    notes: str = Field(default="", max_length=2000)


class AutopilotConfigPatchPayload(BaseModel):
    patch: dict[str, Any] = Field(default_factory=dict)


class DreamRequestPayload(BaseModel):
    date_str: str | None = None
    allow_llm: bool = False


class TerminalCommandPayload(BaseModel):
    command: str = Field(..., min_length=1, max_length=128)


class QuoteOverridePayload(BaseModel):
    price: float = Field(..., gt=0.0)
    volume: float | None = Field(default=None, ge=0.0)
    source: str = Field(default="live_feed", max_length=64)


class HoldingUpsertPayload(BaseModel):
    holding_id: str | None = None
    symbol: str = Field(..., min_length=1, max_length=24)
    name: str = Field(..., min_length=1, max_length=96)
    market: str = Field(default="NSE_KENYA")
    sector: str = Field(default="General", max_length=64)
    quantity: float = Field(..., gt=0.0)
    avg_cost: float = Field(..., ge=0.0)
    currency: str = Field(default="KES", max_length=8)
    annual_yield_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    notes: str = Field(default="", max_length=256)


class WatchlistUpsertPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    symbols: list[str] = Field(default_factory=list)


class TerminalAlertPayload(BaseModel):
    symbol: str = Field(default="ALL", min_length=1, max_length=24)
    condition: str = Field(default="PRICE_ABOVE")
    threshold: float = 0.0
    keyword: str = Field(default="", max_length=64)
    tier: str = Field(default="T2", pattern="^(T1|T2|T3)$")
    note: str = Field(default="", max_length=200)


class ContagionShockPayload(BaseModel):
    shock_id: str = Field(default="US_CPI_HOT", min_length=2, max_length=64)
    magnitude: float = Field(default=1.0, gt=0.05, le=5.0)


def create_app(
    supervisor: JervisSupervisor,
    *,
    start_background_loop: bool = True,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if start_background_loop:
            supervisor.start_background_loop()
        try:
            yield
        finally:
            supervisor.stop()

    app = FastAPI(
        title="Jervis Autonomous Trading System — Phase 1 Control Core",
        version="1.0.0",
        lifespan=lifespan,
    )

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def serve_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        state = supervisor.get_dashboard_state()
        return {
            "ok": True,
            "mode": state["system"]["mode"],
            "venue_mode": state["system"]["venue_mode"],
            "config_version": state["system"]["config_version"],
            "active_alerts": len(state["alerts"]),
        }

    @app.get("/api/state")
    def api_state() -> dict[str, Any]:
        return supervisor.get_dashboard_state()

    @app.get("/api/stream")
    async def api_stream() -> StreamingResponse:
        loop = asyncio.get_running_loop()
        queue = supervisor.subscribe(loop)

        async def event_generator() -> AsyncIterator[str]:
            try:
                initial = supervisor.get_dashboard_state()
                yield f"event: state\ndata: {json.dumps(initial)}\n\n"
                while True:
                    try:
                        payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                        yield f"event: state\ndata: {json.dumps(payload)}\n\n"
                    except TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                supervisor.unsubscribe(loop, queue)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/control/pause")
    @app.post("/api/system/pause")
    def api_pause(body: ModeChangePayload | None = None) -> dict[str, Any]:
        payload = body or ModeChangePayload(reason="Paused from UI")
        mode = supervisor.pause_all(reason=payload.reason, actor=payload.actor)
        return {"ok": True, "mode": mode.value, "state": supervisor.get_dashboard_state()}

    @app.post("/api/control/resume")
    @app.post("/api/system/resume")
    def api_resume(body: ModeChangePayload | None = None) -> dict[str, Any]:
        payload = body or ModeChangePayload(reason="Resumed from UI")
        mode = supervisor.resume_all(reason=payload.reason, actor=payload.actor)
        return {"ok": True, "mode": mode.value, "state": supervisor.get_dashboard_state()}

    @app.post("/api/control/emergency-flatten")
    @app.post("/api/system/emergency-flatten")
    def api_emergency_flatten(body: EmergencyFlattenPayload) -> dict[str, Any]:
        if body.confirm_phrase.strip().upper() != "FLATTEN":
            raise HTTPException(
                status_code=400,
                detail="Confirmation phrase must be 'FLATTEN'",
            )
        report = supervisor.emergency_flatten(
            reason=body.reason,
            triggered_by=body.actor,
        )
        return {"ok": True, "report": report.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.put("/api/bots/{bot_id}")
    @app.patch("/api/bots/{bot_id}")
    def api_update_bot(bot_id: str, body: BotPatchPayload) -> dict[str, Any]:
        try:
            updated = supervisor.update_bot_config(
                bot_id,
                body.model_dump(exclude_none=True),
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "bot": updated.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.put("/api/policy")
    def api_update_policy(body: RiskPolicyPatchPayload) -> dict[str, Any]:
        try:
            updated = supervisor.update_risk_policy(body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "policy": updated.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.post("/api/positions/{position_id}/close")
    def api_close_position(
        position_id: str,
        body: ClosePositionPayload | None = None,
    ) -> dict[str, Any]:
        payload = body or ClosePositionPayload()
        rep = supervisor.close_position(position_id, percent=payload.percent)
        return {"ok": rep.ok, "report": rep.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.post("/api/risk/evaluate")
    def api_evaluate_order(body: OrderIntentPayload) -> dict[str, Any]:
        spec = supervisor.registry.get(body.canonical_symbol)
        bid, ask = supervisor.primary_venue.get_quote(spec.canonical_symbol)
        direction = Direction(body.direction)
        entry = body.entry_price
        if entry is None or entry <= 0:
            entry = ask if direction is Direction.BUY else bid
        intent = OrderIntent(
            client_order_id=f"api_{uuid.uuid4().hex[:10]}",
            bot_id=body.bot_id,
            venue=supervisor.primary_venue.venue_id,
            canonical_symbol=spec.canonical_symbol,
            asset_class=AssetClass(spec.asset_class.value),
            direction=direction,
            entry_price=entry,
            stop_loss=body.stop_loss,
            take_profit=body.take_profit,
            requested_risk_pct=body.requested_risk_pct,
            current_bid=bid,
            current_ask=ask,
            engine_name=body.engine_name,
            confidence_grade=body.confidence_grade,
            reason=body.reason,
        )
        verdict, exec_rep = supervisor.submit_order_intent(
            intent,
            execute_on_approve=body.execute_on_approve,
        )
        return {
            "ok": verdict.allowed,
            "verdict": verdict.to_dict(),
            "execution": exec_rep.to_dict() if exec_rep else None,
            "state": supervisor.get_dashboard_state(),
        }

    @app.get("/api/scanner")
    def api_scanner(
        bot_id: str = Query(default="all"),
        action: str = Query(default="ALL"),
        symbol: str = Query(default="ALL"),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        items = supervisor.store.list_scanner_decisions(
            bot_id=bot_id,
            action=action,
            symbol=symbol,
            limit=limit,
        )
        return {"count": len(items), "items": items}

    @app.get("/api/audit")
    def api_audit(
        category: str = Query(default="ALL"),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        items = supervisor.store.list_audit_events(category=category, limit=limit)
        return {"count": len(items), "items": items}

    @app.get("/api/bridge/control-cfg")
    def api_bridge_cfg() -> dict[str, Any]:
        cfg_path = supervisor.bus.control_cfg_path
        cfg_text = cfg_path.read_text(encoding="utf-8") if cfg_path.exists() else ""
        return {
            "bridge": supervisor.bus.status_summary(),
            "control_cfg": cfg_text,
            "control_json": supervisor.bus.read_control_json(),
        }

    @app.post("/api/sandbox/scenario")
    @app.post("/api/stress/run")
    def api_sandbox_scenario(body: StressScenarioPayload) -> dict[str, Any]:
        res = supervisor.run_stress_scenario(body.scenario)
        if not res.get("ok") and "error" in res:
            raise HTTPException(status_code=400, detail=str(res["error"]))
        return {**res, "state": supervisor.get_dashboard_state()}

    # ------------------------------------------------------------------ Phase 2 Operations API
    @app.get("/api/ops/status")
    def api_ops_status() -> dict[str, Any]:
        st = supervisor.get_dashboard_state()
        return {"ok": True, "ops": st["ops"]}

    @app.put("/api/ops/config")
    def api_ops_config(body: OpsConfigPatchPayload) -> dict[str, Any]:
        patch = body.model_dump(exclude_none=True)
        updated = supervisor.update_ops_config(patch)
        return {"ok": True, **updated, "state": supervisor.get_dashboard_state()}

    @app.post("/api/ops/news/refresh")
    def api_ops_news_refresh() -> dict[str, Any]:
        ok, msg = supervisor.refresh_news_calendar()
        return {"ok": ok, "message": msg, "state": supervisor.get_dashboard_state()}

    @app.post("/api/ops/news/event")
    def api_ops_add_news_event(body: AddNewsEventPayload) -> dict[str, Any]:
        from datetime import UTC, datetime, timedelta

        sched = body.scheduled_utc
        if not sched:
            mins = 10.0 if body.minutes_from_now is None else body.minutes_from_now
            sched = (datetime.now(UTC) + timedelta(minutes=mins)).isoformat().replace("+00:00", "Z")
        ev = NewsEvent(
            event_id=f"custom_{uuid.uuid4().hex[:8]}",
            title=body.title.strip(),
            currency=body.currency.strip().upper(),
            impact=body.impact.strip().upper(),
            scheduled_utc=sched,
            source="custom",
            forecast=body.forecast.strip(),
            previous=body.previous.strip(),
            notes=body.notes.strip(),
        )
        saved = supervisor.add_news_event(ev)
        return {"ok": True, "event": saved.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.delete("/api/ops/news/event/{event_id}")
    def api_ops_delete_news_event(event_id: str) -> dict[str, Any]:
        removed = supervisor.remove_news_event(event_id)
        if not removed:
            raise HTTPException(status_code=404, detail=f"News event '{event_id}' not found")
        return {"ok": True, "removed": event_id, "state": supervisor.get_dashboard_state()}

    @app.post("/api/ops/watchdog/reset")
    def api_ops_watchdog_reset() -> dict[str, Any]:
        snap = supervisor.reset_watchdog()
        return {"ok": True, "watchdog": snap.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.post("/api/ops/alerts/test")
    def api_ops_test_alert(body: TestAlertPayload | None = None) -> dict[str, Any]:
        payload = body or TestAlertPayload()
        recs = supervisor.send_test_alert(payload.message)
        return {
            "ok": True,
            "records": [r.to_dict() for r in recs],
            "state": supervisor.get_dashboard_state(),
        }

    @app.get("/api/ops/alerts/history")
    def api_ops_alerts_history(limit: int = Query(default=60, ge=1, le=500)) -> dict[str, Any]:
        items = supervisor.store.list_notifications(limit=limit)
        return {"count": len(items), "items": items}

    @app.post("/api/ops/telegram/command")
    def api_ops_telegram_command(body: RemoteCommandPayload) -> dict[str, Any]:
        res = supervisor.handle_remote_command(
            body.command,
            chat_id=body.chat_id,
            allow_local_ui=body.allow_local_ui,
        )
        return {**res.to_dict(), "state": supervisor.get_dashboard_state()}

    # ------------------------------------------------------------------ Phase 3 Intelligence API
    @app.get("/api/intelligence/status")
    def api_intelligence_status() -> dict[str, Any]:
        st = supervisor.get_dashboard_state()
        return {"ok": True, "intelligence": st["intelligence"]}

    @app.put("/api/intelligence/config")
    def api_intelligence_config(body: IntelligenceConfigPatchPayload) -> dict[str, Any]:
        updated = supervisor.update_intelligence_config(body.model_dump(exclude_none=True))
        return {"ok": True, **updated, "state": supervisor.get_dashboard_state()}

    @app.post("/api/intelligence/outcomes")
    def api_intelligence_record_outcome(body: RecordOutcomePayload) -> dict[str, Any]:
        if body.bot_id not in supervisor.bots:
            raise HTTPException(status_code=404, detail=f"Unknown bot_id '{body.bot_id}'")
        outcome = TradeOutcome.create(
            bot_id=body.bot_id,
            canonical_symbol=body.canonical_symbol,
            engine=body.engine,
            r_multiple=body.r_multiple,
            net_pnl_usd=body.net_pnl_usd,
            slippage_pips=body.slippage_pips,
            is_shadow=body.is_shadow,
        )
        drift_rep = supervisor.record_trade_outcome(outcome)
        return {
            "ok": True,
            "outcome": outcome.to_dict(),
            "drift": drift_rep.to_dict(),
            "state": supervisor.get_dashboard_state(),
        }

    @app.post("/api/intelligence/bots/{bot_id}/shadow")
    def api_intelligence_demote_shadow(
        bot_id: str, body: ShadowReasonPayload | None = None
    ) -> dict[str, Any]:
        payload = body or ShadowReasonPayload()
        try:
            rep = supervisor.demote_bot_to_shadow(bot_id, reason=payload.reason)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"ok": True, "drift": rep.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.post("/api/intelligence/bots/{bot_id}/promote")
    def api_intelligence_promote_live(bot_id: str) -> dict[str, Any]:
        try:
            rep = supervisor.promote_bot_from_shadow(bot_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"ok": True, "drift": rep.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.post("/api/intelligence/briefing")
    def api_intelligence_briefing(body: BriefingRequestPayload | None = None) -> dict[str, Any]:
        payload = body or BriefingRequestPayload()
        brf = supervisor.generate_desk_briefing(allow_llm_call=payload.allow_llm_call)
        return {"ok": True, "briefing": brf.to_dict(), "state": supervisor.get_dashboard_state()}

    # ------------------------------------------------------------------ Phase 4 Lab & Accounts API
    @app.post("/api/lab/run")
    def api_lab_run(body: LabRunPayload) -> dict[str, Any]:
        report = supervisor.run_validation_lab(
            body.bot_id,
            risk_per_trade_pct=body.risk_per_trade_pct,
            num_simulations=body.num_simulations,
            horizon_trades=body.horizon_trades,
            method=body.method,
            custom_r_series=body.custom_r_series,
        )
        return {"ok": True, "report": report, "state": supervisor.get_dashboard_state()}

    @app.post("/api/lab/bots/{bot_id}/graduate")
    def api_lab_graduate(bot_id: str, body: GraduatePayload | None = None) -> dict[str, Any]:
        payload = body or GraduatePayload()
        try:
            res = supervisor.graduate_bot_stage(bot_id, force=payload.force)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if not res.get("ok"):
            raise HTTPException(status_code=400, detail=str(res.get("error", "Not eligible")))
        return {**res, "state": supervisor.get_dashboard_state()}

    @app.get("/api/accounts")
    def api_accounts_list() -> dict[str, Any]:
        st = supervisor.get_dashboard_state()
        return {"ok": True, "accounts": st["accounts"]}

    @app.post("/api/accounts")
    def api_accounts_upsert(body: AccountUpsertPayload) -> dict[str, Any]:
        try:
            acct_type = AccountType(body.account_type)
            dd_type = PropDrawdownType(body.drawdown_type)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        prop_rules = (
            PropFirmRules(
                daily_loss_limit_pct=body.daily_loss_limit_pct or 4.5,
                max_drawdown_pct=body.max_drawdown_pct or 8.0,
                drawdown_type=dd_type,
                profit_target_pct=body.profit_target_pct,
                min_trading_days=body.min_trading_days,
                consistency_rule_enabled=True,
                max_best_day_share_pct=body.max_best_day_share_pct,
            )
            if acct_type in (AccountType.PROP_CHALLENGE, AccountType.PROP_FUNDED)
            else None
        )
        prof = AccountProfile(
            account_id=body.account_id.strip(),
            display_name=body.display_name.strip(),
            account_type=acct_type,
            venue_id=body.venue_id.strip(),
            initial_balance=body.initial_balance,
            risk_scale_multiplier=body.risk_scale_multiplier,
            prop_rules=prop_rules,
            notes=body.notes.strip(),
        )
        saved = supervisor.upsert_account_profile(prof)
        return {"ok": True, "profile": saved, "state": supervisor.get_dashboard_state()}

    @app.post("/api/accounts/{account_id}/daily-pnl")
    def api_accounts_daily_pnl(account_id: str, body: DailyPnlPayload) -> dict[str, Any]:
        try:
            res = supervisor.record_account_daily_pnl(account_id, body.date, body.pnl_usd)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"ok": True, **res, "state": supervisor.get_dashboard_state()}

    # ------------------------------------------------------------------ Autonomous OS v2 Observatory & Journaling API
    @app.post("/api/sync")
    def api_sync_now() -> dict[str, Any]:
        info = supervisor.sync_now()
        return {"ok": True, **info, "state": supervisor.get_dashboard_state()}

    @app.get("/api/observatory/analytics")
    def api_observatory_analytics(
        bot: str = Query(default="all"),
        include_shadow: bool = Query(default=False),
    ) -> dict[str, Any]:
        trades = supervisor.store.list_closed_trades(
            bot_id=bot, include_shadow=include_shadow, limit=2000
        )
        p_journals = supervisor.store.list_period_journals()
        primary = supervisor.autopilot.get_active_primary_profile()
        acct_deposit = float(supervisor._last_account.initial_deposit or 0.0)
        init_bal = (
            acct_deposit
            if acct_deposit > 0.0
            else (
                primary.initial_balance
                if primary is not None
                else supervisor.config.initial_sandbox_balance
            )
        )
        analytics = compute_observatory_analytics(
            trades, initial_balance=init_bal, period_journals=p_journals
        )
        return {"ok": True, "bot": bot, "analytics": analytics}

    @app.get("/api/observatory/trades")
    def api_observatory_trades(
        bot: str = Query(default="all"),
        symbol: str = Query(default="all"),
        outcome: str = Query(default=""),
        direction: str = Query(default=""),
        search: str = Query(default=""),
        include_shadow: bool = Query(default=False),
        limit: int = Query(default=500, ge=1, le=2000),
    ) -> dict[str, Any]:
        trades = supervisor.store.list_closed_trades(
            bot_id=bot,
            symbol=symbol,
            outcome=outcome,
            direction=direction,
            search=search,
            include_shadow=include_shadow,
            limit=limit,
        )
        return {"ok": True, "count": len(trades), "trades": trades}

    @app.get("/api/observatory/calendar")
    def api_observatory_calendar(
        bot: str = Query(default="all"),
        year: int | None = Query(default=None),
        month: int | None = Query(default=None),
    ) -> dict[str, Any]:
        now = datetime.now(UTC)
        y = year or now.year
        m = month or now.month
        m = max(1, min(12, m))
        trades = supervisor.store.list_closed_trades(bot_id=bot, limit=2000)
        p_journals = supervisor.store.list_period_journals()
        cal = build_calendar_month(trades, year=y, month=m, period_journals=p_journals)
        return {"ok": True, "calendar": cal}

    @app.get("/api/observatory/export/csv")
    def api_observatory_export_csv(bot: str = Query(default="all")) -> PlainTextResponse:
        trades = supervisor.store.list_closed_trades(bot_id=bot, limit=5000)
        csv_text = export_trades_csv(trades)
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="jervis_trades_{bot}.csv"'},
        )

    @app.put("/api/journal/trade/{position_id}")
    def api_upsert_trade_journal(
        position_id: str, body: TradeJournalPayload
    ) -> dict[str, Any]:
        saved = supervisor.store.upsert_trade_journal(
            position_id,
            grade=body.grade,
            setup_tag=body.setup_tag,
            emotion_tag=body.emotion_tag,
            session_tag=body.session_tag,
            notes=body.notes,
            lessons=body.lessons,
            mistake_tags=body.mistake_tags,
            auto_generated=False,
            reviewed=body.reviewed,
        )
        return {"ok": True, "journal": saved}

    @app.put("/api/journal/period/{period_type}/{period_key}")
    def api_upsert_period_journal(
        period_type: str, period_key: str, body: PeriodJournalPayload
    ) -> dict[str, Any]:
        if period_type not in ("daily", "weekly", "monthly"):
            raise HTTPException(status_code=400, detail="period_type must be daily|weekly|monthly")
        saved = supervisor.store.upsert_period_journal(
            period_type,
            period_key,
            mood=body.mood,
            plan_followed=body.plan_followed,
            notes=body.notes,
            auto_generated=False,
        )
        return {"ok": True, "journal": saved}

    @app.put("/api/autopilot/config")
    def api_autopilot_config(body: AutopilotConfigPatchPayload) -> dict[str, Any]:
        cfg = supervisor.update_autopilot_config(body.patch)
        return {"ok": True, "config": cfg.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.post("/api/autopilot/rollover")
    def api_autopilot_rollover() -> dict[str, Any]:
        ran = supervisor.autopilot.maybe_run_daily_rollover(force=True)
        return {"ok": ran, "state": supervisor.get_dashboard_state()}

    @app.post("/api/autopilot/evolution")
    def api_autopilot_evolution() -> dict[str, Any]:
        res = supervisor.autopilot.maybe_run_weekend_evolution(force=True)
        return {"ok": True, "evolution": res, "state": supervisor.get_dashboard_state()}

    @app.get("/api/memory/search")
    def api_memory_search(
        q: str = Query(default=""),
        bot_id: str | None = Query(default=None),
        kind: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=200),
    ) -> dict[str, Any]:
        episodes = supervisor.search_memory(q, bot_id=bot_id, kind=kind, limit=limit)
        return {"ok": True, "count": len(episodes), "episodes": episodes}

    @app.post("/api/memory/dream")
    def api_memory_dream(body: DreamRequestPayload | None = None) -> dict[str, Any]:
        payload = body or DreamRequestPayload()
        rep = supervisor.run_dream_consolidation(
            date_str=payload.date_str, allow_llm=payload.allow_llm
        )
        return {"ok": True, "dream": rep.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.post("/api/exceptions/{exception_id}/ack")
    def api_exception_ack(exception_id: str) -> dict[str, Any]:
        item = supervisor.acknowledge_exception(exception_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Unknown exception '{exception_id}'")
        return {"ok": True, "exception": item.to_dict(), "state": supervisor.get_dashboard_state()}

    @app.post("/api/exceptions/{exception_id}/resolve")
    def api_exception_resolve(exception_id: str) -> dict[str, Any]:
        item = supervisor.resolve_exception(exception_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Unknown exception '{exception_id}'")
        return {"ok": True, "exception": item.to_dict(), "state": supervisor.get_dashboard_state()}

    # ------------------------------------------------------------------ Personal Autonomous Bloomberg Terminal API
    @app.get("/api/terminal/home")
    def api_terminal_home() -> dict[str, Any]:
        return {"ok": True, "home": supervisor.terminal.observatory_home_snapshot()}

    @app.post("/api/terminal/command")
    def api_terminal_command(body: TerminalCommandPayload) -> dict[str, Any]:
        try:
            return supervisor.terminal.execute_command(body.command)
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/terminal/markets")
    def api_terminal_markets(market: str = Query(default="ALL")) -> dict[str, Any]:
        if market.upper() == "ALL":
            return {"ok": True, "markets": supervisor.market_hub.market_overview_snapshot()}
        try:
            seg = MarketSegment(market.upper())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Unknown market '{market}'") from exc
        quotes = [q.to_dict() for q in supervisor.market_hub.list_quotes(market=seg)]
        return {"ok": True, "market": seg.value, "count": len(quotes), "quotes": quotes}

    @app.post("/api/terminal/markets/refresh")
    def api_terminal_markets_refresh() -> dict[str, Any]:
        mkt_status = supervisor.market_hub.refresh_live_feeds(force=True)
        news_status = supervisor.news_wire.refresh(force=True)
        return {
            "ok": True,
            "market_status": mkt_status,
            "news_status": news_status,
            "home": supervisor.terminal.observatory_home_snapshot(),
        }

    @app.put("/api/terminal/markets/{symbol}")
    def api_terminal_quote_override(symbol: str, body: QuoteOverridePayload) -> dict[str, Any]:
        try:
            q = supervisor.market_hub.update_quote_override(
                symbol, price=body.price, volume=body.volume, source=body.source
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"ok": True, "quote": q.to_dict()}

    @app.get("/api/terminal/chart/{symbol}")
    def api_terminal_chart(
        symbol: str,
        count: int = Query(default=60, ge=15, le=120),
    ) -> dict[str, Any]:
        q = supervisor.market_hub.get_quote(symbol)
        if q is None:
            raise HTTPException(status_code=404, detail=f"Unknown symbol '{symbol}'")
        bars = supervisor.market_hub.get_historical_bars(q.symbol, count=count)
        return {"ok": True, "symbol": q.symbol, "quote": q.to_dict(), "bars": bars}

    @app.get("/api/terminal/security/{symbol}")
    def api_terminal_security(symbol: str) -> dict[str, Any]:
        try:
            sheet = supervisor.terminal.security_tearsheet(symbol)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"ok": True, "security": sheet}

    @app.get("/api/terminal/screener")
    def api_terminal_screener(
        market: str = Query(default="ALL"),
        sector: str = Query(default="ALL"),
        min_change_pct: float | None = Query(default=None),
        max_change_pct: float | None = Query(default=None),
        min_dividend_yield: float | None = Query(default=None),
        max_pe: float | None = Query(default=None),
        sort_by: str = Query(default="change_pct"),
        descending: bool = Query(default=True),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        try:
            res = supervisor.terminal.screen_markets(
                market=market,
                sector=sector,
                min_change_pct=min_change_pct,
                max_change_pct=max_change_pct,
                min_dividend_yield=min_dividend_yield,
                max_pe=max_pe,
                sort_by=sort_by,
                descending=descending,
                limit=limit,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, **res}

    @app.get("/api/terminal/news")
    def api_terminal_news(
        category: str = Query(default="ALL"),
        ticker: str = Query(default=""),
        search: str = Query(default=""),
        limit: int = Query(default=30, ge=1, le=100),
    ) -> dict[str, Any]:
        items = supervisor.news_wire.query(
            category=category, ticker=ticker, search=search, limit=limit
        )
        return {"ok": True, "count": len(items), "headlines": items}

    @app.get("/api/terminal/port")
    def api_terminal_port() -> dict[str, Any]:
        port = supervisor.port_engine.evaluate_portfolio(
            trading_account=supervisor._last_account,
            open_positions=supervisor._all_open_positions(),
            closed_trades=supervisor.store.list_closed_trades(limit=500),
        )
        return {"ok": True, "port": port}

    @app.post("/api/terminal/port/holdings")
    def api_terminal_holding_upsert(body: HoldingUpsertPayload) -> dict[str, Any]:
        try:
            seg = MarketSegment(body.market.upper())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Unknown market '{body.market}'") from exc
        holding = (
            PortfolioHolding(
                holding_id=body.holding_id,
                symbol=body.symbol.upper().strip(),
                name=body.name.strip(),
                market=seg,
                sector=body.sector.strip(),
                quantity=body.quantity,
                avg_cost=body.avg_cost,
                currency=body.currency.upper().strip(),
                annual_yield_pct=body.annual_yield_pct,
                notes=body.notes.strip(),
            )
            if body.holding_id
            else PortfolioHolding.create(
                symbol=body.symbol,
                name=body.name,
                market=seg,
                sector=body.sector,
                quantity=body.quantity,
                avg_cost=body.avg_cost,
                currency=body.currency,
                annual_yield_pct=body.annual_yield_pct,
                notes=body.notes,
            )
        )
        saved = supervisor.port_engine.upsert_holding(holding)
        supervisor.store.set_kv("personal_holdings", supervisor.port_engine.export_holdings())
        return {"ok": True, "holding": saved.to_dict()}

    @app.delete("/api/terminal/port/holdings/{holding_id}")
    def api_terminal_holding_delete(holding_id: str) -> dict[str, Any]:
        ok = supervisor.port_engine.delete_holding(holding_id)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Holding '{holding_id}' not found")
        supervisor.store.set_kv("personal_holdings", supervisor.port_engine.export_holdings())
        return {"ok": True, "deleted": holding_id}

    @app.get("/api/terminal/corr")
    def api_terminal_corr(symbols: str = Query(default="")) -> dict[str, Any]:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()] or None
        corr = supervisor.port_engine.compute_correlation_matrix(sym_list)
        return {"ok": True, "corr": corr}

    @app.get("/api/terminal/intelligence")
    def api_terminal_intelligence() -> dict[str, Any]:
        return {"ok": True, "intelligence": supervisor.deep_intel.scan_institutional_signals()}

    @app.get("/api/terminal/macro")
    def api_terminal_macro() -> dict[str, Any]:
        return {"ok": True, "macro": supervisor.deep_intel.compute_macro_and_carry()}

    @app.get("/api/terminal/vol-cones")
    def api_terminal_vol_cones(symbols: str = Query(default="")) -> dict[str, Any]:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()] or None
        return {"ok": True, "volatility_cones": supervisor.deep_intel.compute_volatility_cones(sym_list)}

    @app.get("/api/terminal/hrp")
    def api_terminal_hrp(symbols: str = Query(default="")) -> dict[str, Any]:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()] or None
        return {"ok": True, "hrp": supervisor.deep_intel.compute_hrp_and_mctr(sym_list)}

    @app.post("/api/terminal/contagion")
    def api_terminal_contagion(body: ContagionShockPayload) -> dict[str, Any]:
        try:
            res = supervisor.deep_intel.simulate_contagion_shock(
                shock_id=body.shock_id,
                magnitude=body.magnitude,
                open_positions=supervisor._all_open_positions(),
                holdings=supervisor.port_engine.list_holdings(),
            )
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "contagion": res}

    @app.get("/api/terminal/watchlists")
    def api_terminal_watchlists_get() -> dict[str, Any]:
        return {"ok": True, "watchlists": supervisor.terminal.list_watchlists()}

    @app.post("/api/terminal/watchlists")
    def api_terminal_watchlists_upsert(body: WatchlistUpsertPayload) -> dict[str, Any]:
        syms = supervisor.terminal.upsert_watchlist(body.name, body.symbols)
        supervisor.store.set_kv("terminal_state", supervisor.terminal.export_state())
        return {"ok": True, "name": body.name, "symbols": syms}

    @app.get("/api/terminal/alerts")
    def api_terminal_alerts_list() -> dict[str, Any]:
        return {"ok": True, "alerts": supervisor.terminal.list_alerts()}

    @app.post("/api/terminal/alerts")
    def api_terminal_alerts_add(body: TerminalAlertPayload) -> dict[str, Any]:
        alrt = TerminalAlert(
            alert_id=f"alrt_{uuid.uuid4().hex[:10]}",
            symbol=body.symbol.upper().strip(),
            condition=body.condition.upper().strip(),
            threshold=body.threshold,
            keyword=body.keyword.strip(),
            tier=body.tier.upper(),
            note=body.note.strip(),
        )
        saved = supervisor.terminal.add_alert(alrt)
        supervisor.store.set_kv("terminal_state", supervisor.terminal.export_state())
        return {"ok": True, "alert": saved.to_dict()}

    @app.delete("/api/terminal/alerts/{alert_id}")
    def api_terminal_alerts_delete(alert_id: str) -> dict[str, Any]:
        ok = supervisor.terminal.delete_alert(alert_id)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Alert '{alert_id}' not found")
        supervisor.store.set_kv("terminal_state", supervisor.terminal.export_state())
        return {"ok": True, "deleted": alert_id}

    return app
