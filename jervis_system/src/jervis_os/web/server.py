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

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..accounts.manager import AccountProfile, AccountType, PropDrawdownType, PropFirmRules
from ..domain.models import AlertSeverity, AssetClass, Direction, OrderIntent
from ..engine.supervisor import JervisSupervisor
from ..intelligence.drift import TradeOutcome
from ..ops.connect_gateway import JervisConnectGateway
from ..ops.news_hub import NewsEvent
from ..ops.telegram_gateway import TelegramCommandGateway
from ..terminal.market_hub import compute_chart_studies, world_market_clocks
from ..terminal.models import MarketSegment, PortfolioHolding, TerminalAlert
from ..terminal.quant_stack import price_bond_yas, price_option_ovme
from .analytics import (
    build_calendar_month,
    compute_observatory_analytics,
    export_trades_csv,
)
from .routes.bots_lab import build_bots_lab_router
from .routes.connect_gateway import build_connect_gateway_router
from .routes.kenya_stocks import build_kenya_stocks_router
from .routes.quant_upgrades import build_quant_upgrades_router

STATIC_DIR = Path(__file__).resolve().parent / "static"
MOBILE_DIST_DIR = Path(__file__).resolve().parents[4] / "mobile" / "dist"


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


class AltdCalloutPayload(BaseModel):
    preset_id: str = Field(default="US_RETAIL", max_length=32)
    label: str = Field(..., min_length=2, max_length=140)
    date_frac: float = Field(default=0.78, ge=0.05, le=0.95)
    target_symbol: str = Field(default="AEO", max_length=24)
    target_layer: str = Field(default="web", pattern="^(web|foot)$")
    color: str = Field(default="#f59e0b", max_length=24)
    impact_note: str = Field(default="", max_length=240)


class FuturetestPayload(BaseModel):
    event_id: str = Field(default="OIL_SHOCK_40", max_length=64)


class DebatePayload(BaseModel):
    symbol: str = Field(default="XAUUSD", max_length=24)
    equity_usd: float | None = Field(default=None, gt=0.0, le=100_000_000.0)
    base_risk_pct: float = Field(default=0.5, ge=0.1, le=2.0)
    timeframe: str = Field(default="H1", max_length=8)


class MarketMakerSimPayload(BaseModel):
    symbol: str = Field(default="BTCUSDT", max_length=24)
    offset_bps: float = Field(default=12.0, ge=1.0, le=200.0)
    order_size: float = Field(default=0.005, gt=0.0, le=100.0)
    max_inventory: float = Field(default=0.03, gt=0.0, le=1000.0)
    fee_bps: float = Field(default=2.0, ge=0.0, le=50.0)


class FanReplayPayload(BaseModel):
    symbol: str = Field(default="BTCUSDT", max_length=24)
    timeframe: str = Field(default="H1", max_length=8)
    horizon: int = Field(default=48, ge=12, le=96)
    n_paths: int = Field(default=1000, ge=200, le=2000)
    side: str = Field(default="LONG", pattern="^(LONG|SHORT)$")
    entry: float | None = None
    stop: float | None = None
    target: float | None = None


class LieDetectorPayload(BaseModel):
    symbol: str = Field(default="BTCUSDT", max_length=24)
    ma_window: int = Field(default=200, ge=20, le=300)
    fee_pct: float = Field(default=0.05, ge=0.0, le=1.0)
    n_paths: int = Field(default=10_000, ge=1000, le=10_000)
    block_days: int = Field(default=5, ge=3, le=20)


class ZBotPayload(BaseModel):
    equity_usd: float | None = Field(default=None, gt=0.0, le=100_000_000.0)
    risk_per_trade_pct: float = Field(default=0.57, ge=0.1, le=2.5)
    z_threshold: float = Field(default=1.65, ge=0.8, le=3.5)


class QuantMindIngestPayload(BaseModel):
    arxiv_query: str = Field(default="cat:q-fin.TR OR cat:q-fin.PM", max_length=160)
    max_arxiv: int = Field(default=8, ge=1, le=15)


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


class BqlQueryPayload(BaseModel):
    query: str = Field(default="", max_length=500)


class BacktestRunPayload(BaseModel):
    symbol: str = Field(default="EURUSD", min_length=2, max_length=24)
    strategy: str = Field(default="DONCHIAN_BREAKOUT", pattern="^(DONCHIAN_BREAKOUT|EMA_CROSS|RSI_MEAN_REVERSION)$")
    timeframe: str = Field(default="H1", pattern="^(M15|H1|H4|D1|W1)$")
    lookback: int = Field(default=20, ge=6, le=60)
    stop_atr_mult: float = Field(default=1.8, ge=0.5, le=5.0)
    tp_r_mult: float = Field(default=2.5, ge=0.5, le=8.0)
    risk_pct: float = Field(default=1.0, gt=0.05, le=5.0)


class RmsNotePayload(BaseModel):
    note_id: str | None = None
    ticker: str = Field(default="MACRO", min_length=1, max_length=24)
    title: str = Field(..., min_length=2, max_length=160)
    thesis: str = Field(..., min_length=2, max_length=4000)
    stance: str = Field(default="WATCH", pattern="^(BULLISH|BEARISH|NEUTRAL|WATCH)$")
    conviction: str = Field(default="MEDIUM", pattern="^(HIGH|MEDIUM|LOW)$")
    target_price: float | None = Field(default=None, gt=0.0)
    invalidation_price: float | None = Field(default=None, gt=0.0)
    horizon: str = Field(default="SWING", max_length=32)
    tags: list[str] = Field(default_factory=list)
    author: str = Field(default="Desk", max_length=64)


class AskBQueryPayload(BaseModel):
    question: str = Field(default="", max_length=600)
    workflow_id: str | None = Field(default=None, max_length=64)
    use_llm: bool = False


class AskBFavoritePayload(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=300)


class ChartAnnotationPayload(BaseModel):
    symbol: str = Field(..., min_length=2, max_length=24)
    timeframe: str = Field(default="H1", pattern="^(M1|M5|M15|M30|H1|H4|D1|W1)$")
    kind: str = Field(default="HLINE", pattern="^(HLINE|TRENDLINE|FIB|NOTE|MEASURE)$")
    p1_price: float = Field(..., gt=0.0)
    p1_idx: int = Field(default=0, ge=0, le=5000)
    p2_price: float | None = Field(default=None, gt=0.0)
    p2_idx: int | None = Field(default=None, ge=0, le=5000)
    label: str = Field(default="", max_length=120)
    color: str = Field(default="#ff9900", max_length=24)


class ChartTemplatePayload(BaseModel):
    template_id: str = Field(..., min_length=2, max_length=16)
    name: str = Field(..., min_length=2, max_length=64)
    cstyle: str = Field(default="candles", pattern="^(candles|ohlc|line)$")
    subpanel: str = Field(default="volume", pattern="^(volume|rsi|macd|ret)$")
    studies: dict[str, bool] = Field(default_factory=dict)


class MlForecastPayload(BaseModel):
    symbol: str = Field(default="EURUSD", min_length=2, max_length=24)
    timeframe: str = Field(default="H1", pattern="^(M15|H1|H4|D1|W1)$")


class PortfolioOptPayload(BaseModel):
    symbols: list[str] | None = None
    objective: str = Field(default="MIN_CVAR", pattern="^(MAX_SHARPE|MIN_CVAR|BLACK_LITTERMAN)$")
    max_weight_pct: float = Field(default=35.0, ge=10.0, le=100.0)


class OvmeOptionPayload(BaseModel):
    spot: float = Field(..., gt=0.0)
    strike: float = Field(..., gt=0.0)
    days_to_expiry: float = Field(default=30.0, gt=0.0, le=3650.0)
    vol_pct: float = Field(default=18.0, gt=0.5, le=400.0)
    rate_pct: float = Field(default=4.50, ge=-5.0, le=40.0)
    dividend_yield_pct: float = Field(default=0.0, ge=0.0, le=30.0)
    option_type: str = Field(default="CALL", pattern="^(CALL|PUT)$")
    market_price: float | None = Field(default=None, gt=0.0)


class YasBondPayload(BaseModel):
    mode: str = Field(default="KENYA_TBILL", pattern="^(KENYA_TBILL|COUPON_BOND|CANADA_GOC|CANADA_BOND|GOC)$")
    face_value: float = Field(default=500_000.0, gt=0.0)
    yield_pct: float = Field(default=8.75, gt=0.01, le=50.0)
    coupon_pct: float = Field(default=12.50, ge=0.0, le=40.0)
    years_to_maturity: float = Field(default=5.0, gt=0.1, le=50.0)
    tbill_tenor_days: int = Field(default=91, ge=30, le=365)
    withholding_tax_pct: float = Field(default=15.0, ge=0.0, le=50.0)


class EmsxOrderPayload(BaseModel):
    symbol: str = Field(..., min_length=2, max_length=24)
    direction: str = Field(..., pattern="^(BUY|SELL)$")
    requested_risk_pct: float = Field(default=0.50, ge=0.05, le=5.0)
    stop_loss: float | None = Field(default=None, gt=0.0)
    take_profit: float | None = Field(default=None, gt=0.0)
    use_garch_sizing: bool = True
    bot_id: str = Field(default="forex_core", max_length=64)
    reason: str = Field(default="EMSX Desk Ticket", max_length=200)


def create_app(
    supervisor: JervisSupervisor,
    *,
    start_background_loop: bool = True,
    connect_gateway: JervisConnectGateway | None = None,
) -> FastAPI:
    connect_gateway = connect_gateway or JervisConnectGateway(supervisor.config.data_dir / "connect_gateway.db")

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # Silence harmless Windows ProactorEventLoop WinError 10054 browser disconnect noise
        try:
            loop = asyncio.get_running_loop()
            prev_handler = loop.get_exception_handler()

            def _quiet_win_reset(
                ev_loop: asyncio.AbstractEventLoop, context: dict[str, Any]
            ) -> None:
                exc = context.get("exception")
                if isinstance(exc, (ConnectionResetError, BrokenPipeError)):
                    return
                if prev_handler is not None:
                    prev_handler(ev_loop, context)
                else:
                    ev_loop.default_exception_handler(context)

            loop.set_exception_handler(_quiet_win_reset)
        except Exception:
            pass
        feed_task: asyncio.Task[None] | None = None
        if start_background_loop:
            supervisor.start_background_loop()

            async def _live_market_news_poller() -> None:
                """Continuously refresh live prices (8s crypto / 25s FX+US / 180s BoC+FRED+NSE) & RSS news (60s)."""
                tick = 0
                while not supervisor.is_stopping:
                    try:
                        if supervisor.market_hub.allow_network:
                            await asyncio.to_thread(supervisor.market_hub.refresh_live_feeds, force=False)
                        if tick % 6 == 0 and supervisor.news_wire.allow_network:
                            await asyncio.to_thread(supervisor.news_wire.refresh, force=False)
                    except Exception:
                        pass
                    tick += 1
                    await asyncio.sleep(10.0)

            feed_task = asyncio.create_task(_live_market_news_poller())
        try:
            yield
        finally:
            if feed_task is not None:
                feed_task.cancel()
            connect_gateway.stop_background_connect()
            supervisor.stop()

    app = FastAPI(
        title="Jervis Autonomous Trading System — Phase 1 Control Core",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.connect_gateway = connect_gateway
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    _PUBLIC_REMOTE_PATHS = frozenset({
        "/api/health",
        "/api/connect/ping",
        "/api/connect/pair/redeem",
        "/api/connect/pair/request",
    })

    class _JervisConnectAndCacheMiddleware:
        """Pure ASGI middleware (replaces Starlette BaseHTTPMiddleware to eliminate `No response returned.` drops on SSE & mobile POSTs)."""

        def __init__(self, asgi_app: Any) -> None:
            self.asgi_app = asgi_app

        async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
            if scope.get("type") != "http":
                await self.asgi_app(scope, receive, send)
                return

            path = str(scope.get("path") or "")
            method = str(scope.get("method") or "GET").upper()
            raw_headers = {
                k.decode("latin1").lower(): v.decode("latin1")
                for k, v in (scope.get("headers") or [])
            }

            # 1. Remote Auth Guard (zero friction on localhost, strict token/cookie gate on LAN/Cloudflare Tunnel)
            needs_auth = (
                method != "OPTIONS"
                and path.startswith("/api/")
                and path not in _PUBLIC_REMOTE_PATHS
                and not path.startswith("/api/connect/pair/poll/")
            )
            if needs_auth:
                client = scope.get("client")
                client_host = str(client[0]) if client else ""
                has_proxy_hdr = bool(
                    raw_headers.get("cf-connecting-ip")
                    or raw_headers.get("x-forwarded-for")
                    or raw_headers.get("x-jervis-remote")
                )
                is_local = client_host in {"127.0.0.1", "::1", "localhost", "testclient"} and not has_proxy_hdr
                if not is_local:
                    auth_hdr = raw_headers.get("authorization", "")
                    token = ""
                    if auth_hdr.lower().startswith("bearer "):
                        token = auth_hdr[7:].strip()
                    else:
                        qs = (scope.get("query_string") or b"").decode("latin1")
                        if "device_token=" in qs:
                            from urllib.parse import parse_qs

                            token = (parse_qs(qs).get("device_token") or [""])[0].strip()
                        if not token and "cookie" in raw_headers:
                            for part in raw_headers["cookie"].split(";"):
                                k_c, _, v_c = part.strip().partition("=")
                                if k_c == "jervis_device_token" and v_c.strip():
                                    token = v_c.strip()
                                    break
                    remote_ip = (
                        raw_headers.get("cf-connecting-ip")
                        or raw_headers.get("x-forwarded-for", "").split(",")[0].strip()
                        or client_host
                    )
                    ok, reason, dev = connect_gateway.verify_device_token(token, client_ip=remote_ip)
                    if not ok:
                        resp = JSONResponse(
                            status_code=401,
                            content={
                                "ok": False,
                                "error": "JERVIS_CONNECT_AUTH_REQUIRED",
                                "reason": reason,
                                "detail": "Pair this device with the 6-digit code or tap Request Access.",
                            },
                            headers={
                                "Access-Control-Allow-Origin": "*",
                                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                            },
                        )
                        await resp(scope, receive, send)
                        return
                    scope.setdefault("state", {})["connected_device"] = dev

            # 2. Inject strict no-store cache headers on API responses (fixes iOS Safari stale response cache!)
            async def _send_with_cache_headers(message: dict[str, Any]) -> None:
                if message.get("type") == "http.response.start":
                    hdrs = list(message.get("headers") or [])
                    existing_keys = {k.lower() for k, _ in hdrs}
                    if path.startswith("/api/") and path != "/api/stream":
                        if b"cache-control" not in existing_keys:
                            hdrs.append((b"cache-control", b"no-store, no-cache, must-revalidate, max-age=0"))
                        if b"pragma" not in existing_keys:
                            hdrs.append((b"pragma", b"no-cache"))
                    elif path == "/" or path.startswith("/static/") or path.startswith("/mobile"):
                        if b"cache-control" not in existing_keys:
                            hdrs.append((b"cache-control", b"no-cache, must-revalidate"))
                    message = {**message, "headers": hdrs}
                await send(message)

            await self.asgi_app(scope, receive, _send_with_cache_headers)

    app.add_middleware(_JervisConnectAndCacheMiddleware)

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def serve_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/m/{pair_code}")
    def serve_mobile_short_pair(pair_code: str) -> RedirectResponse:
        """Short 1-tap auto-pair redirect: `/m/482913` -> `/mobile/#code=482913`."""
        clean = "".join(ch for ch in pair_code if ch.isalnum() or ch == "-")[:24]
        return RedirectResponse(url=f"/mobile/#code={clean}", status_code=302)

    @app.get("/mobile")
    @app.get("/mobile/")
    @app.get("/mobile/{full_path:path}")
    def serve_mobile_app(full_path: str = "") -> FileResponse:
        """Serve the built mobile/ PWA bundle directly from the Jervis host (LAN, Tailscale, or Tunnel)."""
        if not MOBILE_DIST_DIR.is_dir():
            raise HTTPException(
                status_code=503,
                detail="Jervis Mobile bundle not built yet. Run: cd mobile && npm install && npm run build",
            )
        if full_path:
            candidate = (MOBILE_DIST_DIR / full_path).resolve()
            if str(candidate).startswith(str(MOBILE_DIST_DIR.resolve())) and candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(MOBILE_DIST_DIR / "index.html")

    @app.get("/api/terminal/autocomplete")
    def api_terminal_autocomplete(q: str = Query(default="")) -> dict[str, Any]:
        """Bloomberg-style yellow-key <GO> command bar instant autocomplete (securities + functions)."""
        needle = q.strip().upper()
        fns = [
            ("GP", "FUNC", "Pro Interactive Price & Study Chart", "EURUSD GP"),
            ("DES", "FUNC", "Security Tearsheet & Fundamentals", "NVDA DES"),
            ("BMAP", "FUNC", "Global Live Maritime Tankers, Oil, FX & Yields Map", "BMAP"),
            ("BMAP V", "FUNC", "Live AIS Vessels & Oil Tanker Chokepoints Map", "BMAP V"),
            ("WB", "FUNC", "World Sovereign Bonds (Canada GoC, US Treasury, Kenya CBK)", "WB"),
            ("YAS", "FUNC", "Bond Yield & Spread Pricer (Canada GoC / Kenya T-Bill / Coupon)", "YAS"),
            ("TOP", "FUNC", "Live Auto-Updating Breaking Financial News Wire", "TOP"),
            ("PORT", "FUNC", "Live Multi-Asset Portfolio & Risk Analytics", "PORT"),
            ("IMAP", "FUNC", "Intraday Market Treemap & Sector Heatgrid", "IMAP"),
            ("WEI", "FUNC", "World Equity Indices & 23/5 Extended Hours", "WEI"),
            ("ALTD", "FUNC", "Alternative Data Foot vs Web Traffic Divergence", "ALTD"),
            ("MYQ", "FUNC", "FX Swaps & Forward Dealer Quotes", "MYQ EURUSD"),
            ("DEBATE", "FUNC", "4-Agent Hedge Fund Committee & Pine Script v6", "XAUUSD DEBATE"),
            ("SMC", "FUNC", "Zero-Repaint Waves, Liquidity Map & Hologram Volume", "BTCUSDT SMC"),
            ("LENS", "FUNC", "AI Agent Closed-Candle Lens & Paper Ledger", "EURUSD LENS"),
            ("FAN", "FUNC", "1,000-Path Forecast Fan & Pre-Trade Replay", "BTCUSDT FAN"),
            ("FLOW", "FUNC", "Order-Book Heatmap, Spoofing & 3/3 Confluence", "BTCUSDT FLOW"),
            ("TEAR", "FUNC", "QF-Lib 5-Chart Institutional Tearsheet", "TEAR"),
            ("FACTORS", "FUNC", "24-Factor Walk-Forward Research Lab", "XAUUSD FACTORS"),
            ("MM", "FUNC", "Jane Street Market Maker & Implied Vol Surface", "BTCUSDT MM"),
            ("QMIND", "FUNC", "QuantMind Knowledge Graph & Playbook Vault", "QMIND"),
            ("ASKB", "FUNC", "Conversational Market & Portfolio Copilot", "ASKB"),
            ("COMP", "FUNC", "Multi-Asset Normalized Relative Comparison", "COMP"),
            ("OVME", "FUNC", "Black-Scholes Options Pricer & Greeks", "OVME"),
            ("MON", "FUNC", "Hyperliquid & Multi-Asset Bloomberg Monitor (Sector Filters)", "MON"),
            ("BOOK", "FUNC", "Live L2 Order Book, Microprice, OBI & Large Trade Tape", "BTCUSDT BOOK"),
            ("VAP", "FUNC", "7-Day Volume-at-Price Profile, VPOC & 70% Value Area", "BTCUSDT VAP"),
            ("HVT", "FUNC", "Historical Realized Volatility Cones (10d-90d)", "BTCUSDT HVT"),
            ("BETA", "FUNC", "Rolling Beta, Correlation, Sortino & Calmar Analytics", "ETHUSDT BETA"),
            ("SEAG", "FUNC", "Calendar-Month Seasonality Matrix (Jan-Dec)", "BTCUSDT SEAG"),
            ("CALC", "FUNC", "Position Sizer, Short Borrow Drag & Token Breakeven", "BTCUSDT CALC"),
            ("OVOL", "FUNC", "Options Volatility, VRP, Forward Vol & BSM Theo Desk", "SPY OVOL"),
            ("OPENTAPE", "FUNC", "42+ Free Keyless Data Endpoints & Firecrawl Alexandria", "OPENTAPE"),
            ("PIT", "FUNC", "Sterling-Style Cited AI Trading Pit & Price Targets", "PIT"),
            ("PROP", "FUNC", "Prop-Firm Evaluation Monte Carlo & 2-Bullet Optimizer", "PROP"),
            ("VCP", "FUNC", "Weekly Base-Breakout & VCP Swing Scanner", "VCP"),
            ("LRL", "FUNC", "Low Resistance Liquidity + iFVG 1:1 Condition Dashboard", "NAS100 LRL"),
            ("CONE", "FUNC", "Kronos 100-Path Probabilistic Cone & Bracket-EV Filter", "BTCUSDT CONE"),
            ("ANALOG", "FUNC", "OpenTape 6D k-NN Historical Analog Outlook & 6 Spot Rules", "BTCUSDT ANALOG"),
            ("PLAYBOOK", "FUNC", "7 Out-of-Sample Verified Futures ORB & IB Algo Templates", "PLAYBOOK"),
            ("PINE", "FUNC", "6-Pair Closed-Candle 5-Factor Confluence Desk (LuxAlgo/PineTS JSON)", "PINE"),
            ("SCAN6", "FUNC", "Scan BTC/ETH/SOL/LINK/AVAX/SUI Closed-Candle Confluence (0-100)", "SCAN6"),
            ("AUTOPSY", "FUNC", "Coach Nightly Trade Autopsy & 3-Win Skill Graduation", "AUTOPSY"),
            ("KILLSW", "FUNC", "Deterministic 6-Trigger Kill Switches (DD, Daily Loss, Drift, Stale)", "KILLSW"),
            ("KSTOCK", "FUNC", "Kenyan Stocks 1000x Research Screener (25 NSE Companies & Fair Value)", "KSTOCK"),
            ("KVAL", "FUNC", "Kenyan Stock 1000x Deep Dive, Fair Value, Ratios & News", "SCOM KVAL"),
            ("KPROJ", "FUNC", "Kenyan Stock Bear/Base/Bull 5Y Fair Value Predictor", "EQTY KPROJ"),
            ("KCOMP", "FUNC", "Compare 3 Kenyan NSE Stocks Side-by-Side (1000x Matrix)", "KCOMP"),
            ("KNEWS", "FUNC", "Kenyan NSE Company News, Earnings & Dividend Announcements", "SCOM KNEWS"),
            ("KPORT", "FUNC", "Kenyan Stocks Portfolio Tracker, Snowflake, Dividends & Benchmark Alpha", "KPORT"),
            ("KDISC", "FUNC", "Kenyan Stocks Discovery & Opportunity Radar (What to Buy Next)", "KDISC"),
            ("LAYOUT 6", "LAYOUT", "Switch Workbench to Hyperliquid Multi-Panel Terminal", "LAYOUT 6"),
            ("LAYOUT 7", "LAYOUT", "Switch Workbench to AI Trading Pit & Options Vol Desk", "LAYOUT 7"),
            ("BOTS", "FUNC", "Autonomous MT5 Bot Fleet & Controls", "BOTS"),
            ("AUTO", "FUNC", "Autopilot, Risk Governor & Watchdog", "AUTO"),
        ]
        items: list[dict[str, Any]] = []
        # Match securities first with live quotes & Bloomberg yellow-key asset badges
        for qt in supervisor.market_hub.list_quotes():
            hay = f"{qt.symbol} {qt.name} {qt.sector}".upper()
            if needle and needle not in hay:
                continue
            badge = (
                "US EQUITY"
                if qt.sector.startswith("US ")
                else (
                    "GOVT"
                    if qt.market.value == "RATES"
                    else (
                        "NSE KE"
                        if qt.market.value == "NSE_KENYA"
                        else (
                            "CURNCY"
                            if qt.market.value == "FOREX"
                            else ("COMDTY" if qt.market.value == "COMMODITIES" else qt.market.value)
                        )
                    )
                )
            )
            items.append(
                {
                    "kind": "SECURITY",
                    "code": qt.symbol,
                    "badge": badge,
                    "label": qt.name,
                    "price": round(qt.price, qt.digits),
                    "change_pct": round(qt.change_pct, 2),
                    "command": f"{qt.symbol} GP",
                    "score": 100 if qt.symbol == needle else (85 if qt.symbol.startswith(needle) else 50),
                }
            )
        for code, badge, desc, cmd in fns:
            hay = f"{code} {desc}".upper()
            if needle and needle not in hay:
                continue
            items.append(
                {
                    "kind": "FUNCTION",
                    "code": code,
                    "badge": badge,
                    "label": desc,
                    "price": None,
                    "change_pct": None,
                    "command": cmd,
                    "score": 95 if code == needle else (80 if code.startswith(needle) else 45),
                }
            )
        items.sort(key=lambda x: (-int(x["score"]), str(x["code"])))
        return {"ok": True, "query": needle, "items": items[:14]}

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
    async def api_stream(request: Request) -> StreamingResponse:
        loop = asyncio.get_running_loop()
        queue = supervisor.subscribe(loop)

        async def event_generator() -> AsyncIterator[str]:
            try:
                if supervisor.is_stopping:
                    return
                initial = await asyncio.to_thread(supervisor.get_dashboard_state)
                yield f"event: state\ndata: {json.dumps(initial)}\n\n"
                idle_ticks = 0
                quote_ticks = 0
                last_news_head = ""
                while not supervisor.is_stopping:
                    if await request.is_disconnected():
                        break
                    try:
                        payload = await asyncio.wait_for(queue.get(), timeout=1.0)
                        if payload is None:
                            break
                        idle_ticks = 0
                        yield f"event: state\ndata: {json.dumps(payload)}\n\n"
                    except TimeoutError:
                        idle_ticks += 1
                        quote_ticks += 1
                        # Sub-second / 1s real-time tick stream (live bid/ask + open position PnL + account!)
                        q_snap = await asyncio.to_thread(supervisor.market_hub.get_live_tick_snapshot)
                        open_pos_raw = await asyncio.to_thread(supervisor._all_open_positions)
                        open_pos_live = [p.to_dict() for p in open_pos_raw]
                        acct_snap = supervisor._last_account.to_dict()
                        yield f"event: quotes_tick\ndata: {json.dumps({'quotes': q_snap, 'open_positions': open_pos_live, 'positions': open_pos_live, 'account': acct_snap, 'timestamp': datetime.now(UTC).isoformat().replace('+00:00', 'Z')})}\n\n"
                        if quote_ticks >= 4:
                            quote_ticks = 0
                            top_h = await asyncio.to_thread(supervisor.news_wire.query, limit=1)
                            cur_head = str(top_h[0]["headline_id"]) if top_h else ""
                            if cur_head and cur_head != last_news_head:
                                last_news_head = cur_head
                                latest_news = await asyncio.to_thread(supervisor.news_wire.query, limit=25)
                                yield f"event: news_tick\ndata: {json.dumps({'headlines': latest_news})}\n\n"
                        if idle_ticks >= 15:
                            idle_ticks = 0
                            yield ": keepalive\n\n"
            except asyncio.CancelledError:
                return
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
        try:
            patch = body.model_dump(exclude_none=True)
            updated = supervisor.update_ops_config(patch)
            return {"ok": True, **updated, "state": supervisor.get_dashboard_state()}
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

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
        try:
            updated = supervisor.update_intelligence_config(body.model_dump(exclude_none=True))
            return {"ok": True, **updated, "state": supervisor.get_dashboard_state()}
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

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
        year: int | None = Query(default=None, ge=1970, le=2100),
        month: int | None = Query(default=None, ge=1, le=12),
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
        safe_bot = "".join(ch for ch in bot if ch.isalnum() or ch in ("_", "-"))[:40] or "all"
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="jervis_trades_{safe_bot}.csv"'},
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
        try:
            cfg = supervisor.update_autopilot_config(body.patch)
            return {"ok": True, "config": cfg.to_dict(), "state": supervisor.get_dashboard_state()}
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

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
        count: int = Query(default=240, ge=15, le=1000),
        timeframe: str = Query(default="H1"),
        before_ts: float | None = Query(default=None),
        include_studies: bool = Query(default=True),
    ) -> dict[str, Any]:
        q = supervisor.market_hub.get_quote(symbol)
        if q is None:
            raise HTTPException(status_code=404, detail=f"Unknown symbol '{symbol}'")
        tf = timeframe.upper().strip()
        if tf not in ("M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"):
            tf = "H1"
        bars = supervisor.market_hub.get_historical_bars(
            q.symbol, count=count, timeframe=tf, before_ts=before_ts
        )
        open_pos = [
            p.to_dict()
            for p in supervisor._all_open_positions()
            if p.canonical_symbol == q.symbol
        ]
        recent_closed: list[dict[str, Any]] = []
        if before_ts is None:
            try:
                all_closed = supervisor.store.list_closed_trades(limit=120)
                for ct in all_closed:
                    ct_sym = str(
                        (ct.get("canonical_symbol") or ct.get("symbol") or "")
                        if isinstance(ct, dict)
                        else (getattr(ct, "canonical_symbol", None) or getattr(ct, "symbol", ""))
                    ).upper()
                    if ct_sym == q.symbol:
                        recent_closed.append(ct.to_dict() if hasattr(ct, "to_dict") else dict(ct))
                        if len(recent_closed) >= 20:
                            break
            except Exception:
                recent_closed = []
        tick_info = supervisor.market_hub.get_live_tick_snapshot().get(q.symbol, {})
        return {
            "ok": True,
            "symbol": q.symbol,
            "timeframe": tf,
            "before_ts": before_ts,
            "has_more": len(bars) >= min(count, 20),
            "quote": {**q.to_dict(), "bid": tick_info.get("bid", q.price), "ask": tick_info.get("ask", q.price), "spread": tick_info.get("spread", 0.0)},
            "bars": bars,
            "studies": compute_chart_studies(bars, digits=q.digits) if (include_studies and before_ts is None) else {},
            "open_positions": open_pos,
            "recent_closed_trades": recent_closed,
        }

    @app.get("/api/terminal/compare")
    def api_terminal_compare(
        symbols: str = Query(default="EURUSD,XAUUSD,NAS100,BTCUSDT"),
        timeframe: str = Query(default="H1"),
        count: int = Query(default=60, ge=15, le=180),
    ) -> dict[str, Any]:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
        return {
            "ok": True,
            "compare": supervisor.terminal.compare_securities(
                sym_list, timeframe=timeframe, count=count
            ),
        }

    @app.get("/api/terminal/nse/live")
    def api_terminal_nse_live() -> dict[str, Any]:
        ov = supervisor.market_hub.market_overview_snapshot()
        return {
            "ok": True,
            "nse": ov["nse_kenya"],
            "usdkes": ov["usdkes"],
            "movers": supervisor.terminal.build_market_movers(scope="NSE", tab="gainers", limit=20),
            "news": supervisor.news_wire.query(category="NSE_KENYA", limit=20),
            "updated_at": ov["updated_at"],
        }

    @app.get("/api/terminal/nse/stock/{symbol}")
    def api_terminal_nse_stock(symbol: str) -> dict[str, Any]:
        sym = symbol.upper().strip()
        fund = supervisor.quant_stack.fetch_sec_fundamentals(sym)
        news = supervisor.news_wire.query(ticker=sym, limit=8)
        if not news:
            news = supervisor.news_wire.query(category="NSE_KENYA", limit=6)
        return {
            "ok": True,
            "symbol": sym,
            "fundamentals": fund,
            "news": news,
        }

    @app.get("/api/terminal/predictions")
    def api_terminal_predictions(force: bool = Query(default=False)) -> dict[str, Any]:
        return {"ok": True, "predictions": supervisor.terminal.predictions.fetch_markets(force=force)}

    @app.get("/api/terminal/movers")
    def api_terminal_movers(
        scope: str = Query(default="NSE"),
        tab: str = Query(default="gainers"),
        limit: int = Query(default=18, ge=1, le=40),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            "movers": supervisor.terminal.build_market_movers(scope=scope, tab=tab, limit=limit),
        }

    @app.get("/api/terminal/clocks")
    def api_terminal_clocks() -> dict[str, Any]:
        return {"ok": True, "clocks": world_market_clocks()}

    @app.get("/api/terminal/imap")
    def api_terminal_imap() -> dict[str, Any]:
        return {"ok": True, "imap": supervisor.market_hub.build_imap_heatgrid()}

    @app.get("/api/terminal/trending-news")
    def api_terminal_trending_news() -> dict[str, Any]:
        return {"ok": True, "trending": supervisor.news_wire.trending_analytics()}

    @app.get("/api/terminal/warehouse")
    def api_terminal_warehouse(timeframe: str = Query(default="H1")) -> dict[str, Any]:
        return {
            "ok": True,
            "status": supervisor.warehouse.status(),
            "universe": supervisor.warehouse.query_universe_stats(timeframe=timeframe),
        }

    @app.get("/api/terminal/bquant/garch")
    def api_terminal_bquant_garch(
        symbols: str = Query(default=""),
        timeframe: str = Query(default="H1"),
    ) -> dict[str, Any]:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()] or None
        return {
            "ok": True,
            "garch": supervisor.bquant.compute_garch_board(sym_list, timeframe=timeframe),
        }

    @app.get("/api/terminal/bquant/mac3")
    def api_terminal_bquant_mac3(
        symbols: str = Query(default=""),
        timeframe: str = Query(default="H1"),
        shrinkage: float = Query(default=0.25, ge=0.05, le=0.75),
    ) -> dict[str, Any]:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()] or None
        return {
            "ok": True,
            "mac3": supervisor.bquant.compute_mac3_factor_risk(
                sym_list, timeframe=timeframe, shrinkage=shrinkage
            ),
        }

    @app.get("/api/terminal/quant/math-suite")
    def api_terminal_quant_math_suite(
        timeframe: str = Query(default="H1"),
    ) -> dict[str, Any]:
        """Unified 10-Level Quant Math Suite: Causal HMM, Ledoit-Wolf PCA/VaR, ADF Cointegration & Bot Edge Stats."""
        states = supervisor.regime_detector.get_symbol_states()
        hmm_rows = [
            {
                "symbol": st.canonical_symbol,
                "regime": st.regime.value,
                "hmm_state": st.hmm_state,
                "calm_prob_pct": round(st.hmm_calm_prob * 100.0, 1),
                "stress_prob_pct": round(st.hmm_stress_prob * 100.0, 1),
                "expected_duration_bars": round(st.hmm_expected_duration_bars, 1),
                "efficiency_ratio": round(st.efficiency_ratio, 3),
                "adx": round(st.adx, 1),
            }
            for st in sorted(states.values(), key=lambda s: s.hmm_stress_prob, reverse=True)
        ]
        nav = max(1_000.0, float(supervisor._last_account.equity or 10_000.0))
        corr_pack = supervisor.port_engine.compute_correlation_matrix(bars_count=60, portfolio_value=nav)
        coint_pack = supervisor.bquant.compute_cointegration_scanner(timeframe=timeframe)
        live_spreads_bps: dict[str, float] = {}
        for sym, st in states.items():
            q_s = supervisor.market_hub.get_quote(sym)
            if q_s is not None and q_s.price > 0 and st.spread_pips > 0:
                spec = supervisor.registry.get(sym)
                live_spreads_bps[sym] = round(((st.spread_pips * spec.pip_size) / q_s.price) * 1e4, 2)
        closed_trades = supervisor.store.list_closed_trades(limit=500)
        fleet_edge = supervisor.terminal.qflib.build_fleet_edge_significance(
            closed_trades, live_spreads_bps=live_spreads_bps
        )
        return {
            "ok": True,
            "hmm_regimes": hmm_rows,
            "portfolio_pca_var": corr_pack.get("quant_risk", {}),
            "cointegration": coint_pack,
            "bot_edge_significance": fleet_edge.get("bots", []),
            "execution_shortfall": fleet_edge.get("execution_shortfall", {}),
            "live_spreads_bps": fleet_edge.get("live_spreads_bps", {}),
        }

    @app.get("/api/terminal/bquant/presets")
    def api_terminal_bquant_presets() -> dict[str, Any]:
        return {"ok": True, "presets": supervisor.bquant.list_bql_presets()}

    @app.post("/api/terminal/bquant/bql")
    def api_terminal_bquant_bql(body: BqlQueryPayload) -> dict[str, Any]:
        return {"ok": True, "result": supervisor.bquant.execute_bql(body.query)}

    @app.post("/api/terminal/bquant/backtest")
    def api_terminal_bquant_backtest(body: BacktestRunPayload) -> dict[str, Any]:
        try:
            res = supervisor.bquant.run_backtest(
                symbol=body.symbol,
                strategy=body.strategy,
                timeframe=body.timeframe,
                lookback=body.lookback,
                stop_atr_mult=body.stop_atr_mult,
                tp_r_mult=body.tp_r_mult,
                risk_pct=body.risk_pct,
            )
            supervisor.quant_stack.ledger.log_run(
                kind="BACKTEST",
                symbol=body.symbol,
                label=f"{body.strategy} ({body.timeframe}, lb={body.lookback})",
                params=res["params"],
                metrics=res["metrics"],
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "backtest": res}

    @app.get("/api/terminal/bi")
    def api_terminal_bi(category: str = Query(default="ALL")) -> dict[str, Any]:
        return {"ok": True, "bi": supervisor.bi_engine.bi_dashboard(category=category)}

    @app.get("/api/terminal/economics")
    def api_terminal_economics() -> dict[str, Any]:
        return {"ok": True, "economics": supervisor.bi_engine.compute_economics_and_curves()}

    @app.get("/api/terminal/indices")
    def api_terminal_indices() -> dict[str, Any]:
        return {"ok": True, "indices": supervisor.bi_engine.compute_thematic_indices()}

    @app.get("/api/terminal/rms/notes")
    def api_terminal_rms_list(
        ticker: str = Query(default=""),
        stance: str = Query(default=""),
        search: str = Query(default=""),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        notes = supervisor.rms.list_notes(ticker=ticker, stance=stance, search=search, limit=limit)
        return {"ok": True, "count": len(notes), "notes": notes}

    @app.post("/api/terminal/rms/notes")
    def api_terminal_rms_upsert(body: RmsNotePayload) -> dict[str, Any]:
        saved = supervisor.rms.upsert_note(
            note_id=body.note_id,
            ticker=body.ticker,
            title=body.title,
            thesis=body.thesis,
            stance=body.stance,
            conviction=body.conviction,
            target_price=body.target_price,
            invalidation_price=body.invalidation_price,
            horizon=body.horizon,
            tags=body.tags,
            author=body.author,
        )
        return {"ok": True, "note": saved}

    @app.delete("/api/terminal/rms/notes/{note_id}")
    def api_terminal_rms_delete(note_id: str) -> dict[str, Any]:
        ok = supervisor.rms.delete_note(note_id)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Research note '{note_id}' not found")
        return {"ok": True, "deleted": note_id}

    @app.get("/api/terminal/askb")
    def api_terminal_askb_meta() -> dict[str, Any]:
        return {"ok": True, **supervisor.askb.metadata()}

    @app.post("/api/terminal/askb/query")
    def api_terminal_askb_query(body: AskBQueryPayload) -> dict[str, Any]:
        ans = supervisor.askb.ask(body.question, workflow_id=body.workflow_id, use_llm=body.use_llm)
        return {"ok": True, "answer": ans, "history": supervisor.askb.metadata()["history"]}

    @app.post("/api/terminal/askb/favorite")
    def api_terminal_askb_favorite(body: AskBFavoritePayload) -> dict[str, Any]:
        favs = supervisor.askb.toggle_favorite(body.prompt)
        return {"ok": True, "favorites": favs}

    # ------------------------------------------------------------------ Stage 4: Chart Annotations, Templates & MAPS
    @app.get("/api/terminal/quote/{symbol}")
    def api_terminal_live_quote(symbol: str) -> dict[str, Any]:
        q = supervisor.market_hub.get_quote(symbol)
        if q is None:
            raise HTTPException(status_code=404, detail=f"Unknown symbol '{symbol}'")
        return {"ok": True, "quote": q.to_dict()}

    @app.get("/api/terminal/charts/annotations")
    def api_chart_annotations_list(
        symbol: str = Query(default="EURUSD"),
        timeframe: str = Query(default=""),
    ) -> dict[str, Any]:
        items = supervisor.chart_studio.list_annotations(symbol, timeframe=timeframe)
        return {"ok": True, "count": len(items), "annotations": items}

    @app.post("/api/terminal/charts/annotations")
    def api_chart_annotations_add(body: ChartAnnotationPayload) -> dict[str, Any]:
        try:
            saved = supervisor.chart_studio.add_annotation(
                symbol=body.symbol,
                timeframe=body.timeframe,
                kind=body.kind,
                p1_price=body.p1_price,
                p1_idx=body.p1_idx,
                p2_price=body.p2_price,
                p2_idx=body.p2_idx,
                label=body.label,
                color=body.color,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "annotation": saved}

    @app.delete("/api/terminal/charts/annotations/symbol/{symbol}")
    def api_chart_annotations_clear(symbol: str) -> dict[str, Any]:
        removed = supervisor.chart_studio.clear_annotations(symbol)
        return {"ok": True, "symbol": symbol.upper(), "removed": removed}

    @app.delete("/api/terminal/charts/annotations/{annotation_id}")
    def api_chart_annotations_delete(annotation_id: str) -> dict[str, Any]:
        ok = supervisor.chart_studio.delete_annotation(annotation_id)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Annotation '{annotation_id}' not found")
        return {"ok": True, "deleted": annotation_id}

    @app.get("/api/terminal/charts/templates")
    def api_chart_templates_list() -> dict[str, Any]:
        return {"ok": True, "templates": supervisor.chart_studio.list_templates()}

    @app.put("/api/terminal/charts/templates")
    def api_chart_templates_upsert(body: ChartTemplatePayload) -> dict[str, Any]:
        saved = supervisor.chart_studio.upsert_template(
            template_id=body.template_id,
            name=body.name,
            cstyle=body.cstyle,
            subpanel=body.subpanel,
            studies=body.studies,
        )
        return {"ok": True, "template": saved, "templates": supervisor.chart_studio.list_templates()}

    @app.get("/api/terminal/maps")
    def api_terminal_maps() -> dict[str, Any]:
        return {"ok": True, "maps": supervisor.chart_studio.build_global_maps()}

    # ------------------------------------------------------------------ Stage 5: Full Quant Stack (FA/EDGAR, Depth, ML, OPT, OVME, YAS, Ledger, Daybreak Push)
    @app.get("/api/terminal/fundamentals/{symbol}")
    def api_terminal_fundamentals(symbol: str) -> dict[str, Any]:
        return {"ok": True, "fundamentals": supervisor.quant_stack.fetch_sec_fundamentals(symbol)}

    @app.get("/api/terminal/crypto/microstructure/{symbol}")
    def api_terminal_crypto_micro(symbol: str) -> dict[str, Any]:
        return {"ok": True, "microstructure": supervisor.quant_stack.fetch_crypto_microstructure(symbol)}

    @app.post("/api/terminal/quant/ml-forecast")
    def api_terminal_ml_forecast(body: MlForecastPayload) -> dict[str, Any]:
        try:
            res = supervisor.quant_stack.run_ml_forecast(symbol=body.symbol, timeframe=body.timeframe)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "forecast": res}

    @app.post("/api/terminal/quant/optimize")
    def api_terminal_optimize(body: PortfolioOptPayload) -> dict[str, Any]:
        try:
            res = supervisor.quant_stack.optimize_portfolio(
                symbols=body.symbols,
                objective=body.objective,
                max_weight_pct=body.max_weight_pct,
                rms_notes=supervisor.rms.list_notes(limit=30),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "optimization": res}

    @app.post("/api/terminal/quant/ovme")
    def api_terminal_ovme(body: OvmeOptionPayload) -> dict[str, Any]:
        return {
            "ok": True,
            "pricing": price_option_ovme(
                spot=body.spot,
                strike=body.strike,
                days_to_expiry=body.days_to_expiry,
                vol_pct=body.vol_pct,
                rate_pct=body.rate_pct,
                dividend_yield_pct=body.dividend_yield_pct,
                option_type=body.option_type,
                market_price=body.market_price,
            ),
        }

    @app.post("/api/terminal/quant/yas")
    def api_terminal_yas(body: YasBondPayload) -> dict[str, Any]:
        us10 = supervisor.market_hub.get_quote("US10Y")
        return {
            "ok": True,
            "pricing": price_bond_yas(
                mode=body.mode,
                face_value=body.face_value,
                yield_pct=body.yield_pct,
                coupon_pct=body.coupon_pct,
                years_to_maturity=body.years_to_maturity,
                tbill_tenor_days=body.tbill_tenor_days,
                withholding_tax_pct=body.withholding_tax_pct,
                benchmark_yield_pct=us10.price if us10 else 4.24,
            ),
        }

    @app.get("/api/terminal/quant/experiments")
    def api_terminal_experiments(
        kind: str = Query(default="ALL"),
        limit: int = Query(default=30, ge=1, le=100),
    ) -> dict[str, Any]:
        runs = supervisor.quant_stack.ledger.list_runs(kind=kind, limit=limit)
        return {"ok": True, "count": len(runs), "experiments": runs}

    @app.post("/api/terminal/ops/daybreak-push")
    def api_terminal_daybreak_push() -> dict[str, Any]:
        brief = supervisor.askb.ask("", workflow_id="morning_daybreak")
        summary_lines = [b for s in brief["sections"][:2] for b in s.get("bullets", [])[:3]]
        msg = " | ".join(summary_lines)[:800]
        recs = supervisor.notifier.dispatch(
            alert_key=f"daybreak_briefing:{uuid.uuid4().hex[:6]}",
            title="Jervis Morning Daybreak Briefing",
            message=msg,
            severity=AlertSeverity.INFO,
        )
        return {
            "ok": True,
            "briefing": brief,
            "notifications": [r.to_dict() for r in recs],
        }

    # ------------------------------------------------------------------ Stage 6: EMSX Chart-to-Order Execution Ticket
    @app.post("/api/terminal/emsx/preview")
    def api_terminal_emsx_preview(body: EmsxOrderPayload) -> dict[str, Any]:
        try:
            res = supervisor.emsx.preview_order(
                symbol=body.symbol,
                direction=body.direction,
                requested_risk_pct=body.requested_risk_pct,
                stop_loss=body.stop_loss,
                take_profit=body.take_profit,
                use_garch_sizing=body.use_garch_sizing,
                bot_id=body.bot_id,
                reason=body.reason,
            )
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, **res}

    @app.post("/api/terminal/emsx/submit")
    def api_terminal_emsx_submit(body: EmsxOrderPayload) -> dict[str, Any]:
        try:
            res = supervisor.emsx.submit_order(
                symbol=body.symbol,
                direction=body.direction,
                requested_risk_pct=body.requested_risk_pct,
                stop_loss=body.stop_loss,
                take_profit=body.take_profit,
                use_garch_sizing=body.use_garch_sizing,
                bot_id=body.bot_id,
                reason=body.reason,
            )
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {**res, "state": supervisor.get_dashboard_state()}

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

    @app.get("/api/terminal/news/read")
    def api_terminal_news_read(url: str = Query(..., min_length=8, max_length=1024)) -> dict[str, Any]:
        """Fetch and extract clean readable paragraphs from a financial news article URL for in-app mobile reading."""
        import html as html_lib
        import re as re_lib
        import urllib.parse
        import urllib.request

        parsed = urllib.parse.urlparse(url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HTTPException(status_code=400, detail="Valid http/https article URL required")
        host_l = (parsed.hostname or "").lower()
        if host_l in {"localhost", "127.0.0.1", "::1"} or host_l.startswith(("10.", "192.168.", "169.254.")):
            raise HTTPException(status_code=400, detail="Private network URLs are blocked")

        try:
            req = urllib.request.Request(
                url.strip(),
                headers={
                    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
                    "Accept": "text/html,application/xhtml+xml",
                },
            )
            with urllib.request.urlopen(req, timeout=7.0) as resp:
                raw_html = resp.read(350_000).decode("utf-8", errors="ignore")
        except Exception as exc:
            return {"ok": True, "extracted": False, "url": url.strip(), "paragraphs": [], "error": str(exc)[:140]}

        cleaned = re_lib.sub(r"(?is)<(script|style|noscript|svg|nav|header|footer|aside|form)[^>]*>.*?</\1>", " ", raw_html)
        meta_desc = ""
        m_desc = re_lib.search(r'(?is)<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\']([^"\']+)["\']', raw_html)
        if m_desc:
            meta_desc = html_lib.unescape(m_desc.group(1)).strip()

        raw_ps = re_lib.findall(r"(?is)<p[^>]*>(.*?)</p>", cleaned)
        paragraphs: list[str] = []
        seen: set[str] = set()
        for p_html in raw_ps:
            txt = re_lib.sub(r"(?is)<[^>]+>", " ", p_html)
            txt = html_lib.unescape(re_lib.sub(r"\s+", " ", txt)).strip()
            if len(txt) < 45 or txt.lower() in seen:
                continue
            if any(junk in txt.lower() for junk in ("cookie", "subscribe to continue", "all rights reserved", "sign up for our newsletter")):
                continue
            seen.add(txt.lower())
            paragraphs.append(txt)
            if len(paragraphs) >= 14:
                break

        return {
            "ok": True,
            "extracted": len(paragraphs) > 0 or bool(meta_desc),
            "url": url.strip(),
            "description": meta_desc,
            "paragraphs": paragraphs,
        }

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

    @app.get("/api/terminal/gloom/security/{symbol}")
    def api_terminal_gloom_security(
        symbol: str,
        period: str = Query(default="annual"),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            "research": supervisor.gloom.build_security_research(symbol, period=period),
        }

    @app.get("/api/terminal/gloom/indices")
    def api_terminal_gloom_indices() -> dict[str, Any]:
        return {"ok": True, **supervisor.gloom.build_world_indices_board()}

    @app.get("/api/terminal/gloom/sectors")
    def api_terminal_gloom_sectors() -> dict[str, Any]:
        return {"ok": True, **supervisor.gloom.build_sector_theme_board()}

    @app.get("/api/terminal/gloom/macro-desk")
    def api_terminal_gloom_macro_desk() -> dict[str, Any]:
        return {"ok": True, **supervisor.gloom.build_macro_desk_extras()}

    @app.get("/api/terminal/gloom/fixed-income")
    def api_terminal_gloom_fixed_income() -> dict[str, Any]:
        return {"ok": True, **supervisor.gloom.build_fixed_income_and_commodities()}

    @app.get("/api/terminal/gloom/directory")
    def api_terminal_gloom_directory() -> dict[str, Any]:
        return {"ok": True, "functions": supervisor.gloom.list_function_directory()}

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

    # ------------------------------------------------------------------ Terminal v3 Wall Street Desks & Quant Suite
    @app.get("/api/terminal/v3/altd")
    def api_v3_altd(
        preset: str = Query(default="US_RETAIL"),
        symbol: str | None = Query(default=None),
    ) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.alt_data.get_altd_chart(preset_id=preset, symbol=symbol)}

    @app.post("/api/terminal/v3/altd/callout")
    def api_v3_altd_callout(body: AltdCalloutPayload) -> dict[str, Any]:
        ev = supervisor.terminal.alt_data.add_callout(
            preset_id=body.preset_id,
            label=body.label,
            date_frac=body.date_frac,
            target_symbol=body.target_symbol,
            target_layer=body.target_layer,
            color=body.color,
            impact_note=body.impact_note,
        )
        return {"ok": True, "callout": ev, "chart": supervisor.terminal.alt_data.get_altd_chart(preset_id=body.preset_id)}

    @app.get("/api/terminal/v3/myq")
    def api_v3_myq(
        pair: str = Query(default="EURUSD"),
        room: str = Query(default="ALL"),
    ) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.fx_myq.build_myq_board(pair=pair, room_filter=room)}

    @app.get("/api/terminal/v3/imap-treemap")
    def api_v3_imap_treemap(universe: str = Query(default="ALL")) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.imap_tree.build_treemap(universe=universe)}

    @app.get("/api/terminal/v3/regional-wei")
    def api_v3_regional_wei() -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.regional_wei.build_regional_wei()}

    @app.post("/api/terminal/v3/futuretest")
    def api_v3_futuretest(body: FuturetestPayload) -> dict[str, Any]:
        eq = max(1_000.0, float(supervisor._last_account.equity))
        res = supervisor.terminal.world_events.run_futuretest(
            event_id=body.event_id,
            equity_usd=eq,
            open_positions=[p.to_dict() for p in supervisor._all_open_positions()],
            holdings=[h.to_dict() for h in supervisor.terminal.port_engine.list_holdings()],
        )
        return {"ok": True, **res}

    @app.post("/api/terminal/v3/debate")
    def api_v3_debate(body: DebatePayload) -> dict[str, Any]:
        eq = float(body.equity_usd) if body.equity_usd is not None else max(1_000.0, float(supervisor._last_account.equity))
        res = supervisor.terminal.hf_debate.run_debate(
            symbol=body.symbol,
            equity_usd=eq,
            base_risk_pct=body.base_risk_pct,
            timeframe=body.timeframe,
        )
        return {"ok": True, **res}

    @app.get("/api/terminal/v3/smc/{symbol}")
    def api_v3_smc(
        symbol: str,
        timeframe: str = Query(default="H1"),
        count: int = Query(default=120, ge=60, le=300),
    ) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.smc_engine.analyze(symbol=symbol, timeframe=timeframe, count=count)}

    @app.get("/api/terminal/v3/lens-scan")
    def api_v3_lens_scan(timeframe: str = Query(default="H1")) -> dict[str, Any]:
        return {"ok": True, "timeframe": timeframe, "rows": supervisor.terminal.ai_lens.scan_universe(timeframe=timeframe)}

    @app.post("/api/terminal/v3/lens/log")
    def api_v3_lens_log(symbol: str = Query(default="EURUSD"), timeframe: str = Query(default="H1")) -> dict[str, Any]:
        pkt = supervisor.terminal.ai_lens.build_packet(symbol=symbol, timeframe=timeframe)
        saved = supervisor.terminal.ai_lens.log_decision(pkt)
        return {"ok": True, "logged": saved, "decisions": supervisor.terminal.ai_lens.list_decisions(limit=30)}

    @app.get("/api/terminal/v3/lens/decisions")
    def api_v3_lens_decisions(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, Any]:
        return {"ok": True, "decisions": supervisor.terminal.ai_lens.list_decisions(limit=limit)}

    @app.get("/api/terminal/v3/lens/decisions.csv")
    def api_v3_lens_decisions_csv() -> PlainTextResponse:
        csv_text = supervisor.terminal.ai_lens.export_decisions_csv()
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="jervis_ai_lens_decisions.csv"'},
        )

    @app.get("/api/terminal/v3/lens/{symbol}")
    def api_v3_lens(symbol: str, timeframe: str = Query(default="H1")) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.ai_lens.build_packet(symbol=symbol, timeframe=timeframe)}

    @app.post("/api/terminal/v3/mm-sim")
    def api_v3_mm_sim(body: MarketMakerSimPayload) -> dict[str, Any]:
        res = supervisor.terminal.market_maker.simulate(
            symbol=body.symbol,
            offset_bps=body.offset_bps,
            order_size=body.order_size,
            max_inventory=body.max_inventory,
            fee_bps=body.fee_bps,
        )
        return {"ok": True, **res}

    @app.post("/api/terminal/v3/fan-replay")
    def api_v3_fan_replay(body: FanReplayPayload) -> dict[str, Any]:
        res = supervisor.terminal.mc_replay.forecast_and_replay(
            symbol=body.symbol,
            timeframe=body.timeframe,
            horizon=body.horizon,
            n_paths=body.n_paths,
            side=body.side,
            entry=body.entry,
            stop=body.stop,
            target=body.target,
        )
        return {"ok": True, **res}

    @app.post("/api/terminal/v3/lie-detector")
    def api_v3_lie_detector(body: LieDetectorPayload) -> dict[str, Any]:
        res = supervisor.terminal.mc_replay.run_lie_detector_and_sweep(
            symbol=body.symbol,
            ma_window=body.ma_window,
            fee_pct=body.fee_pct,
            n_paths=body.n_paths,
            block_days=body.block_days,
        )
        return {"ok": True, **res}

    @app.get("/api/terminal/v3/order-flow/{symbol}")
    def api_v3_order_flow(symbol: str, force: bool = Query(default=False)) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.order_flow.get_order_flow(symbol=symbol, force=force)}

    @app.get("/api/terminal/v3/tearsheet")
    def api_v3_tearsheet(
        bot_id: str = Query(default="all"),
        strategy_symbol: str | None = Query(default=None),
    ) -> dict[str, Any]:
        acct = supervisor._last_account
        prim = supervisor.autopilot.get_active_primary_profile()
        init_eq = (
            float(acct.initial_deposit)
            if getattr(acct, "initial_deposit", 0.0) > 0
            else (
                float(prim.initial_balance)
                if prim is not None and prim.initial_balance > 0
                else max(1_000.0, float(acct.equity))
            )
        )
        trades = supervisor.store.list_closed_trades(limit=500)
        res = supervisor.terminal.qflib.build_tearsheet(
            closed_trades=trades,
            initial_equity=init_eq,
            bot_filter=bot_id,
            strategy_symbol=strategy_symbol,
        )
        return {"ok": True, **res}

    @app.get("/api/terminal/v3/factor-lab")
    def api_v3_factor_lab(
        symbol: str = Query(default="XAUUSD"),
        timeframe: str = Query(default="H4"),
        fee_pct: float = Query(default=0.05, ge=0.0, le=1.0),
    ) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.factor_lab.run_factor_lab(symbol=symbol, timeframe=timeframe, fee_pct=fee_pct)}

    @app.post("/api/terminal/v3/zbot")
    def api_v3_zbot(body: ZBotPayload) -> dict[str, Any]:
        eq = float(body.equity_usd) if body.equity_usd is not None else max(1_000.0, float(supervisor._last_account.equity))
        return {
            "ok": True,
            **supervisor.terminal.zbot.run_zbot_dashboard(
                equity_usd=eq,
                risk_per_trade_pct=body.risk_per_trade_pct,
                z_threshold=body.z_threshold,
            ),
        }

    @app.get("/api/terminal/pro/vol-desk")
    def api_pro_vol_desk(symbol: str = Query(default="NVDA")) -> dict[str, Any]:
        return {"ok": True, "vol_desk": supervisor.terminal.bloomberg_pro.build_vol_desk(symbol)}

    @app.get("/api/terminal/pro/drsk")
    def api_pro_drsk(
        symbol: str = Query(default="TSLA"),
        vol_override: float | None = Query(default=None),
        debt_mult: float = Query(default=1.0, ge=0.2, le=4.0),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            "drsk": supervisor.terminal.bloomberg_pro.build_drsk(
                symbol, vol_override_pct=vol_override, debt_mult=debt_mult
            ),
        }

    @app.get("/api/terminal/pro/macro-overlay")
    def api_pro_macro_overlay(
        symbols: str = Query(default="SPX500,XAUUSD,US10Y,DXY,WTI"),
        timeframe: str = Query(default="D1"),
        count: int = Query(default=240, ge=30, le=600),
        normalize: bool = Query(default=True),
    ) -> dict[str, Any]:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
        return {
            "ok": True,
            "overlay": supervisor.terminal.bloomberg_pro.build_macro_overlay(
                sym_list, timeframe=timeframe, count=count, normalize=normalize
            ),
        }

    @app.get("/api/terminal/pro/fear-greed")
    def api_pro_fear_greed() -> dict[str, Any]:
        return {"ok": True, "fear_greed": supervisor.terminal.bloomberg_pro.build_fear_greed()}

    @app.get("/api/terminal/pro/fxip")
    def api_pro_fxip() -> dict[str, Any]:
        open_pos = [p.to_dict() for p in supervisor._all_open_positions()]
        return {"ok": True, "fxip": supervisor.terminal.bloomberg_pro.build_fxip_board(open_pos)}

    @app.get("/api/terminal/pro/sector-wheel")
    def api_pro_sector_wheel(scope: str = Query(default="NSE")) -> dict[str, Any]:
        return {"ok": True, "wheel": supervisor.terminal.bloomberg_pro.build_sector_wheel(scope)}

    @app.get("/api/terminal/pro/trade-viz")
    def api_pro_trade_viz(hub: str = Query(default="US")) -> dict[str, Any]:
        return {"ok": True, "trade_viz": supervisor.terminal.bloomberg_pro.build_trade_viz(hub)}

    @app.get("/api/terminal/v3/quantmind")
    def api_v3_quantmind(
        q: str = Query(default=""),
        source: str = Query(default="ALL"),
        limit: int = Query(default=12, ge=1, le=50),
    ) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.quant_mind.query_knowledge(query=q, source_filter=source, limit=limit)}

    @app.post("/api/terminal/v3/quantmind/ingest")
    def api_v3_quantmind_ingest(body: QuantMindIngestPayload) -> dict[str, Any]:
        stats = supervisor.terminal.quant_mind.ingest_sources(
            arxiv_query=body.arxiv_query,
            max_arxiv=body.max_arxiv,
        )
        return {"ok": True, **stats, "kb": supervisor.terminal.quant_mind.query_knowledge()}

    @app.get("/api/terminal/suite/mon")
    def api_suite_mon(sector: str = Query(default="ALL"), limit: int = Query(default=40, ge=5, le=100)) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.build_perp_monitor(sector=sector, limit=limit)}

    @app.get("/api/terminal/suite/book/{symbol}")
    def api_suite_book(symbol: str) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.build_orderbook_and_tape(symbol)}

    @app.get("/api/terminal/suite/vap/{symbol}")
    def api_suite_vap(symbol: str, bins: int = Query(default=20, ge=8, le=40)) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.build_volume_at_price(symbol, bins=bins)}

    @app.get("/api/terminal/suite/hvt/{symbol}")
    def api_suite_hvt(symbol: str) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.build_historical_vol_cones(symbol)}

    @app.get("/api/terminal/suite/beta/{symbol}")
    def api_suite_beta(symbol: str, benchmark: str = Query(default="BTCUSDT")) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.build_beta_analysis(symbol, benchmark=benchmark)}

    @app.get("/api/terminal/suite/seag/{symbol}")
    def api_suite_seag(symbol: str) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.build_calendar_seasonality(symbol)}

    @app.get("/api/terminal/suite/calc")
    def api_suite_calc(
        symbol: str = Query(default="BTCUSDT"),
        equity_usd: float = Query(default=10_000.0, gt=0.0),
        risk_pct: float = Query(default=1.0, gt=0.0, le=10.0),
        entry: float | None = Query(default=None),
        stop: float | None = Query(default=None),
        target: float | None = Query(default=None),
        leverage: float = Query(default=2.0, ge=1.0, le=50.0),
        annual_borrow_pct: float = Query(default=0.0, ge=0.0, le=5000.0),
        fee_roundtrip_pct: float = Query(default=0.10, ge=0.0, le=5.0),
        token_cost_usd: float = Query(default=0.0, ge=0.0, le=500.0),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            **supervisor.terminal.suite.compute_position_calculator(
                symbol=symbol,
                equity_usd=equity_usd,
                risk_pct=risk_pct,
                entry=entry,
                stop=stop,
                target=target,
                leverage=leverage,
                annual_borrow_pct=annual_borrow_pct,
                fee_roundtrip_pct=fee_roundtrip_pct,
                token_cost_usd=token_cost_usd,
            ),
        }

    @app.get("/api/terminal/suite/ovol/{symbol}")
    def api_suite_ovol(
        symbol: str,
        iv_front_pct: float | None = Query(default=None),
        iv_back_pct: float | None = Query(default=None),
        dte_front: int = Query(default=7, ge=1, le=90),
        dte_back: int = Query(default=30, ge=2, le=365),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            **supervisor.terminal.suite.build_options_vol_desk(
                symbol,
                iv_front_pct=iv_front_pct,
                iv_back_pct=iv_back_pct,
                dte_front=dte_front,
                dte_back=dte_back,
            ),
        }

    @app.get("/api/terminal/suite/opentape")
    def api_suite_opentape(probe_live: bool = Query(default=False)) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.build_opentape_hub(probe_live=probe_live)}

    @app.get("/api/terminal/suite/pit")
    def api_suite_pit() -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.build_trading_pit()}

    @app.get("/api/terminal/suite/prop")
    def api_suite_prop(
        account_size: float = Query(default=50_000.0, gt=0.0),
        ticket_cost_usd: float = Query(default=100.0, gt=0.0),
        profit_target_usd: float = Query(default=3_000.0, gt=0.0),
        max_drawdown_usd: float = Query(default=2_000.0, gt=0.0),
        consistency_cap_pct: float = Query(default=50.0, ge=10.0, le=100.0),
        n_sims: int = Query(default=1500, ge=200, le=5000),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            **supervisor.terminal.suite.simulate_prop_firm_optimizer(
                account_size=account_size,
                ticket_cost_usd=ticket_cost_usd,
                profit_target_usd=profit_target_usd,
                max_drawdown_usd=max_drawdown_usd,
                consistency_cap_pct=consistency_cap_pct,
                n_sims=n_sims,
            ),
        }

    @app.get("/api/terminal/suite/vcp")
    def api_suite_vcp(scope: str = Query(default="ALL"), limit: int = Query(default=15, ge=3, le=30)) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.scan_vcp_weekly_bases(scope=scope, limit=limit)}

    @app.get("/api/terminal/suite/playbook")
    def api_suite_playbook() -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.get_futures_orb_playbook()}

    @app.get("/api/terminal/suite/cone/{symbol}")
    def api_suite_cone(
        symbol: str,
        timeframe: str = Query(default="H4"),
        horizon: int = Query(default=24, ge=4, le=96),
        n_paths: int = Query(default=100, ge=20, le=300),
    ) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.run_kronos_cone(symbol, timeframe=timeframe, horizon=horizon, n_paths=n_paths)}

    @app.get("/api/terminal/suite/analog/{symbol}")
    def api_suite_analog(symbol: str) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.suite.run_analog_outlook(symbol)}

    @app.get("/api/terminal/suite/pine")
    def api_suite_pine(
        symbol: str | None = Query(default=None),
        timeframe: str = Query(default="M15"),
        min_score: int = Query(default=70, ge=40, le=95),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            **supervisor.terminal.suite.scan_six_pair_confluence(
                symbol=symbol, timeframe=timeframe, min_score=min_score
            ),
        }

    app.include_router(build_quant_upgrades_router(supervisor))
    app.include_router(build_bots_lab_router(supervisor))
    app.include_router(build_connect_gateway_router(supervisor, connect_gateway))
    app.include_router(build_kenya_stocks_router(supervisor))

    return app
