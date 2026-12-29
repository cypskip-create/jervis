"""Modular FastAPI Router for Jervis Quant OS Upgrades (Phases 1–5).

Completely additive and isolated from the 3 live MT5 EAs and the jervis_os_control.cfg contract.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ...lab.institutional_strategies import (
    combine_survivor_portfolio,
    run_aqr_betting_against_beta,
    run_aqr_century_trend,
    run_avellaneda_lee_stat_arb,
    run_worldquant_alpha_scanner,
)
from ...lab.quant_formulas import (
    almgren_chriss_trajectory,
    build_quant_desk_report,
    risk_parity_weights,
)
from ...lab.research_exam import AdversarialResearchDesk, run_four_role_committee
from ...ops.mcp_bridge import dispatch_readonly_mcp_tool, get_mcp_manifest
from ...ops.morning_sheet import build_morning_sheet
from ...risk.wall import DeterministicWall
from ...terminal.institutional_feeds import InstitutionalDataHub
from ...terminal.polymarket_desk import PolymarketQuantDesk
from ...terminal.pro_indicators import (
    build_renko_bricks,
    build_teach_mode_markup,
    compute_zeiierman_fib_delta,
    optimize_atm_templates,
)

if TYPE_CHECKING:
    from ...engine.supervisor import JervisSupervisor


class AlmgrenChrissPayload(BaseModel):
    total_qty: float = Field(..., gt=0.0)
    n_steps: int = Field(default=12, ge=1, le=240)
    sigma_per_step: float = Field(default=0.0005, gt=0.0)
    eta: float = Field(default=1e-5, gt=0.0)
    risk_aversion: float = Field(default=1e-6, ge=0.0)
    horizon_minutes: float = Field(default=60.0, gt=0.0)


class RiskParityPayload(BaseModel):
    cov_matrix: list[list[float]]


class BtcWindowPricePayload(BaseModel):
    spot: float = Field(..., gt=0.0)
    strike: float = Field(..., gt=0.0)
    prices_1m: list[float] = Field(default_factory=list)
    mins_left: float = Field(default=5.0, gt=0.0, le=1440.0)
    ask_up: float = Field(default=0.52, gt=0.0, lt=1.0)
    ask_dn: float = Field(default=0.50, gt=0.0, lt=1.0)
    chainlink_spot: float | None = None
    options_iv: float | None = None
    fee_rate: float = Field(default=0.05, ge=0.0, le=0.25)
    buffer: float = Field(default=0.01, ge=0.0, le=0.25)
    student_t_df: float | None = Field(default=None, gt=2.0)


class PolyPaperTradePayload(BaseModel):
    market_id: str = Field(..., min_length=1, max_length=64)
    question: str = Field(..., min_length=2, max_length=240)
    side: str = Field(..., pattern="^(UP|DOWN|YES|NO)$")
    model_prob: float = Field(..., gt=0.0, lt=1.0)
    entry_ask: float = Field(..., gt=0.0, lt=1.0)
    stake_usd: float | None = Field(default=None, gt=0.0)
    fee_rate: float = Field(default=0.05, ge=0.0, le=0.25)
    toxic_flow_score: float = Field(default=0.0, ge=0.0, le=1.0)


class PolySettlePayload(BaseModel):
    won: bool


class ResearchExamPayload(BaseModel):
    strategy_name: str = Field(default="tsmom_28d", min_length=2, max_length=80)
    symbol: str = Field(default="BTCUSDT", min_length=2, max_length=24)
    timeframe: str = Field(default="D1", max_length=8)
    strategy_kind: str = Field(default="tsmom", max_length=32)
    param: int = Field(default=28, ge=3, le=250)
    cost_bps_per_side: float = Field(default=10.0, ge=0.0, le=100.0)
    count: int = Field(default=320, ge=80, le=1500)


class CommitteePayload(BaseModel):
    symbol: str = Field(default="XAUUSD", min_length=2, max_length=24)
    timeframe: str = Field(default="H1", max_length=8)
    max_risk_pct: float = Field(default=0.75, gt=0.05, le=2.0)


class WallCheckPayload(BaseModel):
    symbol: str = Field(default="EURUSD", min_length=2, max_length=24)
    requested_risk_pct: float = Field(default=0.5, gt=0.0, le=5.0)
    current_spread_bps: float = Field(default=1.2, ge=0.0)
    normal_spread_bps: float = Field(default=1.0, gt=0.0)
    data_age_seconds: float = Field(default=5.0, ge=0.0)
    daily_pnl_pct: float = 0.0
    current_drawdown_pct: float = 0.0
    worst_backtest_dd_pct: float = Field(default=10.0, gt=0.0)
    hmm_stress_prob: float = Field(default=0.1, ge=0.0, le=1.0)
    marginal_cvar_pct: float = Field(default=0.5, ge=0.0)
    is_legacy_mt5_ea: bool = False


class WallKillPayload(BaseModel):
    reason: str = Field(default="Manual operator KILL file trigger", max_length=240)


class WallClearPayload(BaseModel):
    confirm_phrase: str = Field(..., min_length=1, max_length=32)


class LadderPromotePayload(BaseModel):
    strategy_id: str = Field(..., min_length=2, max_length=80)
    target_rung: int = Field(..., ge=1, le=5)
    operator_signoff: str = Field(default="", max_length=32)
    evidence: str = Field(default="", max_length=240)


class McpCallPayload(BaseModel):
    tool: str = Field(..., min_length=2, max_length=80)
    arguments: dict[str, Any] = Field(default_factory=dict)


def build_quant_upgrades_router(supervisor: JervisSupervisor) -> APIRouter:
    """Create and bind all Phase 1–5 upgrade endpoints to the live JervisSupervisor."""
    router = APIRouter(prefix="/api/quant-os", tags=["quant-os"])
    data_dir = supervisor.config.data_dir
    allow_net = getattr(supervisor.market_hub, "allow_network", True)

    institutional = InstitutionalDataHub(allow_network=allow_net)
    poly_desk = PolymarketQuantDesk(data_dir / "polymarket_paper.db", allow_network=allow_net)
    research_desk = AdversarialResearchDesk(data_dir / "research")
    wall = DeterministicWall(data_dir / "wall")

    def _build_morning(write_file: bool = True) -> dict[str, Any]:
        inst = institutional.get_snapshot(force=False)
        poly = poly_desk.get_ledger_summary()
        ledger = research_desk.get_ledger_stats()
        fleet = [
            {
                "bot_id": bid,
                "enabled": b.enabled,
                "shadow_mode": getattr(b, "shadow_mode", False),
                "base_risk_pct": b.base_risk_pct,
            }
            for bid, b in supervisor.bots.items()
        ]
        vix_struct = str(inst.get("vix_curve", {}).get("structure", "CONTANGO"))
        regime = "VOLATILE" if "BACKWARDATION" in vix_struct else "TREND / NORMAL"
        mode_str = str(getattr(supervisor.kill_switch.mode, "value", "PAPER"))
        return build_morning_sheet(
            reports_dir=data_dir / "reports",
            mode=mode_str,
            regime=regime,
            ledger_stats=ledger,
            institutional_snapshot=inst,
            polymarket_summary=poly,
            fleet_summary=fleet,
            wall_status=wall.get_status(),
            write_file=write_file,
        )

    services = {
        "institutional": institutional,
        "poly_desk": poly_desk,
        "research_desk": research_desk,
        "wall": wall,
        "build_morning_sheet": lambda: _build_morning(write_file=True),
    }

    # --- Phase 1: Quant Formulas & Institutional Data Feeds ---

    @router.get("/report/{symbol}")
    def api_quant_report(
        symbol: str,
        timeframe: str = Query(default="D1"),
        n_trials: int = Query(default=10, ge=1, le=5000),
    ) -> dict[str, Any]:
        bars = supervisor.market_hub.get_historical_bars(symbol.upper(), count=240, timeframe=timeframe.upper())
        ann = 365.0 if symbol.upper().endswith("USDT") else 252.0
        return {"ok": True, **build_quant_desk_report(symbol, bars, n_trials=n_trials, ann_factor=ann)}

    @router.post("/almgren-chriss")
    def api_almgren_chriss(body: AlmgrenChrissPayload) -> dict[str, Any]:
        return {
            "ok": True,
            **almgren_chriss_trajectory(
                body.total_qty,
                n_steps=body.n_steps,
                sigma_per_step=body.sigma_per_step,
                eta=body.eta,
                risk_aversion=body.risk_aversion,
                horizon_minutes=body.horizon_minutes,
            ),
        }

    @router.post("/risk-parity")
    def api_risk_parity(body: RiskParityPayload) -> dict[str, Any]:
        return {"ok": True, **risk_parity_weights(body.cov_matrix)}

    @router.get("/institutional/snapshot")
    def api_inst_snapshot(force: bool = Query(default=False)) -> dict[str, Any]:
        return {"ok": True, **institutional.get_snapshot(force=force)}

    @router.get("/institutional/cot")
    def api_inst_cot(force: bool = Query(default=False)) -> dict[str, Any]:
        return {"ok": True, **institutional.get_cftc_cot(force=force)}

    @router.get("/institutional/vix-curve")
    def api_inst_vix(force: bool = Query(default=False)) -> dict[str, Any]:
        return {"ok": True, **institutional.get_vix_term_structure(force=force)}

    @router.get("/institutional/funding")
    def api_inst_funding(force: bool = Query(default=False)) -> dict[str, Any]:
        return {"ok": True, **institutional.get_crypto_funding_oi(force=force)}

    @router.get("/institutional/13f")
    def api_inst_13f(force: bool = Query(default=False)) -> dict[str, Any]:
        return {"ok": True, **institutional.get_sec_13f_and_insiders(force=force)}

    # --- Phase 2: Polymarket Quant Desk ---

    @router.get("/polymarket/orderbook/{token_id}")
    def api_poly_orderbook(token_id: str) -> dict[str, Any]:
        return {"ok": True, **poly_desk.fetch_clob_orderbook(token_id)}

    @router.post("/polymarket/price-btc")
    def api_poly_price_btc(body: BtcWindowPricePayload) -> dict[str, Any]:
        prices = body.prices_1m
        if len(prices) < 6:
            bars = supervisor.market_hub.get_historical_bars("BTCUSDT", count=65, timeframe="M1")
            prices = [float(b["close"]) for b in bars if float(b.get("close", 0.0)) > 0.0]
        return {
            "ok": True,
            **poly_desk.price_btc_window(
                spot=body.spot,
                strike=body.strike,
                prices_1m=prices,
                mins_left=body.mins_left,
                ask_up=body.ask_up,
                ask_dn=body.ask_dn,
                chainlink_spot=body.chainlink_spot,
                options_iv=body.options_iv,
                fee_rate=body.fee_rate,
                buffer=body.buffer,
                student_t_df=body.student_t_df,
            ),
        }

    @router.get("/polymarket/ledger")
    def api_poly_ledger(limit: int = Query(default=40, ge=1, le=200)) -> dict[str, Any]:
        return {"ok": True, **poly_desk.get_ledger_summary(limit=limit)}

    @router.post("/polymarket/paper-trade")
    def api_poly_paper_trade(body: PolyPaperTradePayload) -> dict[str, Any]:
        try:
            rec = poly_desk.place_paper_trade(
                market_id=body.market_id,
                question=body.question,
                side=body.side,
                model_prob=body.model_prob,
                entry_ask=body.entry_ask,
                stake_usd=body.stake_usd,
                fee_rate=body.fee_rate,
                toxic_flow_score=body.toxic_flow_score,
            )
            return {"ok": True, "trade": rec, "ledger": poly_desk.get_ledger_summary()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/polymarket/settle/{trade_id}")
    def api_poly_settle(trade_id: str, body: PolySettlePayload) -> dict[str, Any]:
        try:
            res = poly_desk.settle_paper_trade(trade_id, won=body.won)
            return {"ok": True, "settlement": res, "ledger": poly_desk.get_ledger_summary()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- Phase 3: Pro Chart Indicators (Zeiierman Fib-Delta, Renko, ATM Optimizer, Teach Mode) ---

    @router.get("/charts/zeiierman-fib/{symbol}")
    def api_chart_zeiierman(
        symbol: str,
        timeframe: str = Query(default="H1"),
        period: int = Query(default=60, ge=15, le=240),
        projection: float = Query(default=1.272, gt=1.0, le=3.0),
    ) -> dict[str, Any]:
        bars = supervisor.market_hub.get_historical_bars(symbol.upper(), count=max(120, period + 30), timeframe=timeframe.upper())
        return {
            "ok": True,
            "symbol": symbol.upper(),
            "timeframe": timeframe.upper(),
            **compute_zeiierman_fib_delta(bars, period=period, projection_level=projection),
        }

    @router.get("/charts/renko/{symbol}")
    def api_chart_renko(
        symbol: str,
        timeframe: str = Query(default="M15"),
        brick_size: float | None = Query(default=None, gt=0.0),
    ) -> dict[str, Any]:
        bars = supervisor.market_hub.get_historical_bars(symbol.upper(), count=260, timeframe=timeframe.upper())
        return {
            "ok": True,
            "symbol": symbol.upper(),
            "timeframe": timeframe.upper(),
            **build_renko_bricks(bars, brick_size=brick_size),
        }

    @router.get("/charts/atm-optimize/{symbol}")
    def api_chart_atm_opt(
        symbol: str,
        timeframe: str = Query(default="H1"),
        cost_r: float = Query(default=0.05, ge=0.0, le=0.5),
    ) -> dict[str, Any]:
        bars = supervisor.market_hub.get_historical_bars(symbol.upper(), count=320, timeframe=timeframe.upper())
        return {
            "ok": True,
            "symbol": symbol.upper(),
            "timeframe": timeframe.upper(),
            **optimize_atm_templates(bars, cost_r=cost_r),
        }

    @router.get("/charts/teach/{symbol}")
    def api_chart_teach(
        symbol: str,
        timeframe: str = Query(default="H1"),
    ) -> dict[str, Any]:
        bars = supervisor.market_hub.get_historical_bars(symbol.upper(), count=180, timeframe=timeframe.upper())
        return {
            "ok": True,
            "timeframe": timeframe.upper(),
            **build_teach_mode_markup(bars, symbol=symbol),
        }

    # --- Phase 4: Adversarial Research Exam, 4-Role Committee & Morning Sheet ---

    @router.post("/research/exam")
    def api_research_exam(body: ResearchExamPayload) -> dict[str, Any]:
        bars = supervisor.market_hub.get_historical_bars(
            body.symbol.upper(), count=body.count, timeframe=body.timeframe.upper()
        )
        closes = [float(b["close"]) for b in bars if float(b.get("close", 0.0)) > 0.0]
        if len(closes) < 60:
            raise HTTPException(status_code=400, detail=f"Insufficient bars for {body.symbol} ({len(closes)} < 60)")
        ann = 365.0 if body.symbol.upper().endswith("USDT") else 252.0
        report = research_desk.run_exam(
            strategy_name=body.strategy_name,
            symbol=body.symbol,
            closes=closes,
            strategy_kind=body.strategy_kind,
            param=body.param,
            cost_bps_per_side=body.cost_bps_per_side,
            ann_factor=ann,
        )
        return {"ok": True, **report}

    @router.get("/research/ledger")
    def api_research_ledger(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, Any]:
        return {"ok": True, **research_desk.get_ledger_stats(limit=limit)}

    @router.post("/research/committee")
    def api_research_committee(body: CommitteePayload) -> dict[str, Any]:
        bars = supervisor.market_hub.get_historical_bars(body.symbol.upper(), count=160, timeframe=body.timeframe.upper())
        if len(bars) < 25:
            raise HTTPException(status_code=400, detail="Insufficient bars for committee evaluation")
        vix = institutional.get_vix_term_structure(force=False)
        cot = institutional.get_cftc_cot(force=False)
        sym_u = body.symbol.upper()
        cot_sig = "NEUTRAL"
        for c in cot.get("contracts", []):
            if c["asset"] in sym_u or (c["asset"] == "GOLD" and "XAU" in sym_u):
                cot_sig = str(c["signal"])
                break
        eq = max(1_000.0, float(getattr(supervisor._last_account, "equity", 10_000.0) or 10_000.0))
        res = run_four_role_committee(
            symbol=sym_u,
            bars=bars,
            account_equity=eq,
            max_risk_pct=body.max_risk_pct,
            cot_signal=cot_sig,
            vix_structure=str(vix.get("structure", "CONTANGO")),
        )
        return {"ok": True, **res}

    @router.get("/morning-sheet")
    def api_morning_sheet(write_file: bool = Query(default=True)) -> dict[str, Any]:
        return {"ok": True, **_build_morning(write_file=write_file)}

    # --- Phase 5: Institutional Paper Desks, Deterministic Wall & Read-Only MCP Bridge ---

    @router.get("/strategies/institutional")
    def api_inst_strategies() -> dict[str, Any]:
        universe = ("BTCUSDT", "ETHUSDT", "XAUUSD", "EURUSD", "NAS100", "SPY")
        price_map: dict[str, list[float]] = {}
        ret_map: dict[str, list[float]] = {}
        ohlcv_map: dict[str, list[dict[str, Any]]] = {}
        for sym in universe:
            bars = supervisor.market_hub.get_historical_bars(sym, count=140, timeframe="D1")
            closes = [float(b["close"]) for b in bars if float(b.get("close", 0.0)) > 0.0]
            if len(closes) >= 35:
                price_map[sym] = closes
                ret_map[sym] = [(closes[i] / closes[i - 1] - 1.0) for i in range(1, len(closes))]
                ohlcv_map[sym] = list(bars)

        mkt_rets = ret_map.get("SPY") or next(iter(ret_map.values()), [])
        tsmom = run_aqr_century_trend(price_map)
        bab = run_aqr_betting_against_beta(ret_map, mkt_rets)
        stat_arb = run_avellaneda_lee_stat_arb(ret_map, use_pca=True)
        wq101 = run_worldquant_alpha_scanner(ohlcv_map)
        combo = combine_survivor_portfolio(ret_map, orders_dir=data_dir / "orders")
        return {
            "ok": True,
            "label": "PAPER",
            "aqr_century_trend": tsmom,
            "aqr_betting_against_beta": bab,
            "avellaneda_lee_stat_arb": stat_arb,
            "worldquant_101": wq101,
            "portfolio_combiner": combo,
        }

    @router.get("/wall/status")
    def api_wall_status() -> dict[str, Any]:
        return {"ok": True, **wall.get_status()}

    @router.post("/wall/check")
    def api_wall_check(body: WallCheckPayload) -> dict[str, Any]:
        return {
            "ok": True,
            **wall.check_order(
                symbol=body.symbol,
                requested_risk_pct=body.requested_risk_pct,
                current_spread_bps=body.current_spread_bps,
                normal_spread_bps=body.normal_spread_bps,
                data_age_seconds=body.data_age_seconds,
                daily_pnl_pct=body.daily_pnl_pct,
                current_drawdown_pct=body.current_drawdown_pct,
                worst_backtest_dd_pct=body.worst_backtest_dd_pct,
                hmm_stress_prob=body.hmm_stress_prob,
                marginal_cvar_pct=body.marginal_cvar_pct,
                is_legacy_mt5_ea=body.is_legacy_mt5_ea,
            ),
        }

    @router.post("/wall/kill")
    def api_wall_kill(body: WallKillPayload) -> dict[str, Any]:
        return {"ok": True, **wall.trigger_kill_file(body.reason)}

    @router.post("/wall/clear")
    def api_wall_clear(body: WallClearPayload) -> dict[str, Any]:
        try:
            return {"ok": True, **wall.clear_kill_file(confirm_phrase=body.confirm_phrase)}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/wall/ladder")
    def api_wall_ladder(body: LadderPromotePayload) -> dict[str, Any]:
        try:
            rec = wall.promote_strategy_rung(
                body.strategy_id,
                target_rung=body.target_rung,
                operator_signoff=body.operator_signoff,
                evidence=body.evidence,
            )
            return {"ok": True, "record": rec}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/indicators/lrl-ifvg")
    def api_indicator_lrl_ifvg(
        symbol: str = Query(default="NAS100"),
        timeframe: str = Query(default="M15"),
        count: int = Query(default=120, ge=30, le=400),
    ) -> dict[str, Any]:
        from ...terminal.pro_indicators import compute_lrl_ifvg

        bars = supervisor.market_hub.get_historical_bars(symbol.upper(), count=count, timeframe=timeframe)
        return {"ok": True, **compute_lrl_ifvg(bars, symbol=symbol.upper())}

    @router.get("/research/luck-bar")
    def api_research_luck_bar(trials: int | None = Query(default=None, ge=1, le=1_000_000)) -> dict[str, Any]:
        from ...lab.research_exam import compute_moving_luck_bar

        n = trials if trials is not None else max(1, int(research_desk.get_ledger_stats().get("total_trials", 1)))
        return {"ok": True, **compute_moving_luck_bar(n)}

    @router.get("/research/focus-bandit")
    def api_research_focus_bandit(record_arm: str | None = Query(default=None), won: bool | None = Query(default=None)) -> dict[str, Any]:
        from ...lab.research_exam import ResearchFocusBandit

        bandit = ResearchFocusBandit(data_dir / "research" / "focus_bandit.json")
        if record_arm is not None and won is not None:
            try:
                bandit.record_outcome(record_arm, won=won)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, **bandit.select_next_focus()}

    @router.get("/wall/kill-switches")
    def api_wall_kill_switches(
        slippage_gap_pct: float | None = Query(default=None, ge=0.0, le=5.0),
        errors_last_hour: int = Query(default=0, ge=0, le=100),
        promotions_30d: int = Query(default=0, ge=0, le=50),
    ) -> dict[str, Any]:
        acct = supervisor._last_account
        dd_pct = abs(float(getattr(acct, "drawdown_pct", 0.0) or 0.0))
        daily_pnl = float(getattr(acct, "daily_total_pnl", 0.0) or 0.0)
        eq = max(1.0, float(getattr(acct, "equity", 10_000.0) or 10_000.0))
        loss_today_pct = max(0.0, (-daily_pnl / eq) * 100.0)
        slip = float(slippage_gap_pct) if slippage_gap_pct is not None else 0.03
        return {
            "ok": True,
            **wall.evaluate_six_kill_switches(
                drawdown_pct=dd_pct,
                loss_today_pct=loss_today_pct,
                slippage_gap_pct=slip,
                minutes_since_data=0.5,
                errors_last_hour=errors_last_hour,
                promotions_30d=promotions_30d,
                auto_drop_kill_file=False,
            ),
        }

    @router.get("/research/autopsy")
    def api_research_autopsy(limit: int = Query(default=50, ge=5, le=200)) -> dict[str, Any]:
        from ...bots.manager import BotLabManager
        from ...lab.research_exam import run_coach_trade_autopsy

        mgr = getattr(supervisor, "_bots_lab_manager", None)
        if mgr is None:
            mgr = BotLabManager(supervisor=supervisor)
            supervisor._bots_lab_manager = mgr
        closed: list[dict[str, Any]] = []
        for bot in mgr.bots.values():
            st = bot.get_status()
            closed.extend(list(st.get("recent_trades") or []))
        if not closed:
            closed = list(supervisor.store.list_closed_trades(limit=limit))
        res = run_coach_trade_autopsy(
            closed[:limit],
            max_slippage_gap_pct=wall.config.max_slippage_gap_pct,
            lessons_path=data_dir / "research" / "coach_lessons.json",
        )
        return {"ok": True, **res}

    @router.get("/mcp/manifest")
    def api_mcp_manifest() -> dict[str, Any]:
        return {"ok": True, **get_mcp_manifest()}

    @router.post("/mcp/call")
    def api_mcp_call(body: McpCallPayload) -> dict[str, Any]:
        try:
            return dispatch_readonly_mcp_tool(
                body.tool, body.arguments, supervisor=supervisor, services=services
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    return router
