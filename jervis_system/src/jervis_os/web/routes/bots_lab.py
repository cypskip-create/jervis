"""Modular FastAPI Router for Jervis Isolated Bots Lab (/api/bots-lab/*)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ...bots.manager import BotLabManager

if TYPE_CHECKING:
    from ...engine.supervisor import JervisSupervisor


class TrackWalletPayload(BaseModel):
    wallet: str = Field(..., min_length=6, max_length=80)


class PolymarketConfigPatch(BaseModel):
    auto_discover_top_n: int | None = Field(default=None, ge=1, le=20)
    max_stake_per_trade_usd: float | None = Field(default=None, ge=5.0, le=2000.0)
    max_open_positions: int | None = Field(default=None, ge=1, le=25)
    take_profit_pct: float | None = Field(default=None, ge=5.0, le=300.0)
    stop_loss_pct: float | None = Field(default=None, ge=5.0, le=90.0)
    max_spread_cents: float | None = Field(default=None, ge=0.5, le=20.0)
    max_slippage_vs_whale_cents: float | None = Field(default=None, ge=0.2, le=15.0)
    execution_mode: str | None = Field(default=None, pattern="^(PASSIVE_MAKER|FOK_TAKER_CAPPED)$")
    max_ws_lag_ms: float | None = Field(default=None, ge=10.0, le=2000.0)
    enable_parity_arb_execution: bool | None = None
    enable_split_trim_5m: bool | None = None
    split_trim_clip_usd: float | None = Field(default=None, ge=5.0, le=1000.0)
    enable_tail_no_harvester: bool | None = None
    tail_no_max_stake_usd: float | None = Field(default=None, ge=5.0, le=500.0)


class PolymarketOrderValidatePayload(BaseModel):
    token_id: str = Field(..., min_length=2, max_length=128)
    side: str = Field(..., pattern="^(BUY|SELL)$")
    price: float = Field(..., gt=0.0, lt=1.0)
    shares: float = Field(..., gt=0.0)
    order_type: str = Field(default="GTC", pattern="^(GTC|GTD|FOK|FAK)$")
    post_only: bool = True
    best_bid: float | None = None
    best_ask: float | None = None
    expiration_ts: int = 0


class MemecoinConfigPatch(BaseModel):
    min_liquidity_usd: float | None = Field(default=None, ge=5_000.0, le=1_000_000.0)
    stake_per_trade_usd: float | None = Field(default=None, ge=5.0, le=2000.0)
    max_open_positions: int | None = Field(default=None, ge=1, le=15)
    max_positions_per_chain: int | None = Field(default=None, ge=1, le=8)
    profit_lock_arm_pct: float | None = Field(default=None, ge=10.0, le=100.0)
    tp1_pct: float | None = Field(default=None, ge=15.0, le=500.0)
    tp2_pct: float | None = Field(default=None, ge=30.0, le=1000.0)
    trailing_stop_from_peak_pct: float | None = Field(default=None, ge=5.0, le=60.0)
    hard_stop_loss_pct: float | None = Field(default=None, ge=5.0, le=60.0)
    liquidity_pull_exit_pct: float | None = Field(default=None, ge=10.0, le=80.0)
    stale_exit_hours: float | None = Field(default=None, ge=1.0, le=72.0)
    min_lp_locked_pct: float | None = Field(default=None, ge=50.0, le=100.0)
    min_solana_lp_locked_pct: float | None = Field(default=None, ge=50.0, le=100.0)
    max_jupiter_price_impact_pct: float | None = Field(default=None, ge=0.2, le=15.0)
    min_composite_score: float | None = Field(default=None, ge=40.0, le=95.0)


class CryptoMajorsConfigPatch(BaseModel):
    min_funding_arb_ann_pct: float | None = Field(default=None, ge=3.0, le=120.0)
    min_oi_surge_pct: float | None = Field(default=None, ge=0.3, le=15.0)
    target_vol_ann: float | None = Field(default=None, ge=0.10, le=1.0)
    max_gross_leverage: float | None = Field(default=None, ge=0.25, le=2.0)
    max_open_positions: int | None = Field(default=None, ge=1, le=12)
    stop_loss_pct: float | None = Field(default=None, ge=1.0, le=20.0)
    trailing_tp_pct: float | None = Field(default=None, ge=0.5, le=15.0)
    risk_per_trade_pct: float | None = Field(default=None, ge=0.25, le=3.0)
    enable_kronos_vol_brake: bool | None = None


class BybitDemoConfigPayload(BaseModel):
    api_key: str | None = Field(default=None, max_length=128)
    api_secret: str | None = Field(default=None, max_length=128)
    environment: str | None = Field(default=None, pattern="^(demo|testnet)$")
    enabled: bool | None = None
    leverage: int | None = Field(default=None, ge=1, le=5)


def _poly_cfg_dict(manager: BotLabManager) -> dict[str, Any]:
    cfg = manager.polymarket_bot.config
    return {
        "auto_discover_top_n": cfg.auto_discover_top_n,
        "max_stake_per_trade_usd": cfg.max_stake_per_trade_usd,
        "max_open_positions": cfg.max_open_positions,
        "take_profit_pct": cfg.take_profit_pct,
        "stop_loss_pct": cfg.stop_loss_pct,
        "max_spread_cents": cfg.max_spread_cents,
        "max_slippage_vs_whale_cents": cfg.max_slippage_vs_whale_cents,
        "execution_mode": cfg.execution_mode,
        "follow_wallets": list(cfg.follow_wallets),
        "max_ws_lag_ms": cfg.max_ws_lag_ms,
        "enable_parity_arb_execution": cfg.enable_parity_arb_execution,
        "enable_split_trim_5m": cfg.enable_split_trim_5m,
        "split_trim_clip_usd": cfg.split_trim_clip_usd,
        "enable_tail_no_harvester": cfg.enable_tail_no_harvester,
        "tail_no_max_stake_usd": cfg.tail_no_max_stake_usd,
    }


def _meme_cfg_dict(manager: BotLabManager) -> dict[str, Any]:
    cfg = manager.memecoin_bot.config
    return {
        "min_liquidity_usd": cfg.min_liquidity_usd,
        "stake_per_trade_usd": cfg.stake_per_trade_usd,
        "max_open_positions": cfg.max_open_positions,
        "max_positions_per_chain": cfg.max_positions_per_chain,
        "profit_lock_arm_pct": cfg.profit_lock_arm_pct,
        "tp1_pct": cfg.tp1_pct,
        "tp2_pct": cfg.tp2_pct,
        "trailing_stop_from_peak_pct": cfg.trailing_stop_from_peak_pct,
        "hard_stop_loss_pct": cfg.hard_stop_loss_pct,
        "liquidity_pull_exit_pct": cfg.liquidity_pull_exit_pct,
        "stale_exit_hours": cfg.stale_exit_hours,
        "min_lp_locked_pct": cfg.min_lp_locked_pct,
        "min_solana_lp_locked_pct": cfg.min_solana_lp_locked_pct,
        "max_jupiter_price_impact_pct": cfg.max_jupiter_price_impact_pct,
        "min_composite_score": cfg.min_composite_score,
    }


def _majors_cfg_dict(manager: BotLabManager) -> dict[str, Any]:
    cfg = manager.crypto_majors_bot.config
    return {
        "majors": list(cfg.majors),
        "risk_per_trade_pct": cfg.risk_per_trade_pct,
        "min_funding_arb_ann_pct": cfg.min_funding_arb_ann_pct,
        "min_oi_surge_pct": cfg.min_oi_surge_pct,
        "target_vol_ann": cfg.target_vol_ann,
        "max_gross_leverage": cfg.max_gross_leverage,
        "max_open_positions": cfg.max_open_positions,
        "stop_loss_pct": cfg.stop_loss_pct,
        "trailing_tp_pct": cfg.trailing_tp_pct,
        "enable_kronos_vol_brake": cfg.enable_kronos_vol_brake,
    }


def build_bots_lab_router(supervisor: JervisSupervisor) -> APIRouter:
    """Mount all Isolated Paper Bot endpoints (Polymarket, Memecoin, Crypto Majors, Quant Bots)."""
    router = APIRouter(prefix="/api/bots-lab", tags=["bots-lab"])
    manager = getattr(supervisor, "_bots_lab_manager", None)
    if manager is None:
        manager = BotLabManager(supervisor=supervisor)
        supervisor._bots_lab_manager = manager

    @router.get("/status")
    def api_bots_lab_status() -> dict[str, Any]:
        return {
            "ok": True,
            **manager.list_status(),
            "polymarket_config": _poly_cfg_dict(manager),
            "memecoin_config": _meme_cfg_dict(manager),
            "crypto_majors_config": _majors_cfg_dict(manager),
            "bybit_demo": manager.bybit_demo.public_status(),
            "polymarket_latency": manager.poly_desk.get_latency_status(),
        }

    @router.get("/deployment-blueprint")
    def api_deployment_blueprint() -> dict[str, Any]:
        return {"ok": True, **manager.get_deployment_blueprint()}

    @router.post("/start-all")
    def api_bots_lab_start_all() -> dict[str, Any]:
        started = [manager.start_bot(bid) for bid in manager.bots]
        return {"ok": True, "started": started, **manager.list_status()}

    @router.post("/stop-all")
    def api_bots_lab_stop_all() -> dict[str, Any]:
        manager.stop_all()
        return {"ok": True, **manager.list_status()}

    @router.patch("/polymarket/config")
    def api_poly_patch_config(body: PolymarketConfigPatch) -> dict[str, Any]:
        cfg = manager.polymarket_bot.config
        for field_name, val in body.model_dump(exclude_none=True).items():
            setattr(cfg, field_name, val)
        manager.polymarket_bot.save_config()
        return {"ok": True, "polymarket_config": _poly_cfg_dict(manager)}

    @router.patch("/memecoin/config")
    def api_memecoin_patch_config(body: MemecoinConfigPatch) -> dict[str, Any]:
        cfg = manager.memecoin_bot.config
        for field_name, val in body.model_dump(exclude_none=True).items():
            setattr(cfg, field_name, val)
        manager.store.save_bot_config(manager.memecoin_bot.bot_id, _meme_cfg_dict(manager))
        return {"ok": True, "memecoin_config": _meme_cfg_dict(manager)}

    @router.patch("/crypto-majors/config")
    def api_crypto_majors_patch_config(body: CryptoMajorsConfigPatch) -> dict[str, Any]:
        cfg = manager.crypto_majors_bot.config
        for field_name, val in body.model_dump(exclude_none=True).items():
            setattr(cfg, field_name, val)
        manager.crypto_majors_bot.save_config()
        return {"ok": True, "crypto_majors_config": _majors_cfg_dict(manager)}

    @router.get("/bot/{bot_id}")
    def api_bot_detail(bot_id: str) -> dict[str, Any]:
        try:
            return {"ok": True, "bot": manager.get_bot(bot_id).get_status()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/bot/{bot_id}/start")
    def api_bot_start(bot_id: str) -> dict[str, Any]:
        try:
            res = manager.start_bot(bot_id)
            return {"ok": True, **res}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/bot/{bot_id}/stop")
    def api_bot_stop(bot_id: str) -> dict[str, Any]:
        try:
            res = manager.stop_bot(bot_id)
            return {"ok": True, **res}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/bot/{bot_id}/run-once")
    def api_bot_run_once(bot_id: str) -> dict[str, Any]:
        try:
            cycle = manager.run_once(bot_id)
            return {"ok": True, "cycle": cycle, "bot": manager.get_bot(bot_id).get_status()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/bot/{bot_id}/reset")
    def api_bot_reset(bot_id: str, keep_blacklists: bool = Query(default=True)) -> dict[str, Any]:
        """Cleanly reset an isolated PAPER bot ledger back to initial capital without touching other bots or MT5."""
        try:
            bot = manager.get_bot(bot_id)
            cleared = bot.store.reset_bot_ledger(bot.bot_id, keep_blacklists=keep_blacklists)
            bot.reset_runtime_counters()
            return {"ok": True, "cleared": cleared, "bot": bot.get_status()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- Crypto Majors Pro Bot Specific Endpoints ---

    @router.get("/crypto-majors/scan")
    def api_crypto_majors_scan() -> dict[str, Any]:
        scan = manager.crypto_majors_bot.scan_three_engines()
        return {"ok": True, **scan}

    @router.get("/crypto-majors/cone/{coin}")
    def api_crypto_majors_cone(
        coin: str,
        horizon: int = Query(default=24, ge=4, le=96),
        n_paths: int = Query(default=100, ge=20, le=300),
    ) -> dict[str, Any]:
        return {"ok": True, **manager.crypto_majors_bot.evaluate_kronos_cone(coin, horizon=horizon, n_paths=n_paths)}

    @router.get("/crypto-majors/opentape/{coin}")
    def api_crypto_majors_opentape(coin: str) -> dict[str, Any]:
        return {"ok": True, **manager.crypto_majors_bot.evaluate_opentape_signals(coin)}

    @router.get("/crypto-majors/pine-scan")
    def api_crypto_majors_pine_scan(
        timeframe: str = Query(default="M15"),
        min_score: int = Query(default=70, ge=40, le=95),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            **manager.crypto_majors_bot.scan_six_pair_confluence(timeframe=timeframe, min_score=min_score),
        }

    @router.get("/crypto-majors/bybit-demo")
    def api_bybit_demo_status() -> dict[str, Any]:
        return {"ok": True, "bybit_demo": manager.bybit_demo.public_status()}

    @router.post("/crypto-majors/bybit-demo/config")
    def api_bybit_demo_save(body: BybitDemoConfigPayload) -> dict[str, Any]:
        try:
            st = manager.bybit_demo.save_config(
                api_key=body.api_key,
                api_secret=body.api_secret,
                environment=body.environment,
                enabled=body.enabled,
                leverage=body.leverage,
            )
            return {"ok": True, "bybit_demo": st}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/crypto-majors/bybit-demo/test")
    def api_bybit_demo_test() -> dict[str, Any]:
        return manager.bybit_demo.test_connection()

    @router.delete("/crypto-majors/bybit-demo")
    def api_bybit_demo_clear() -> dict[str, Any]:
        return {"ok": True, "bybit_demo": manager.bybit_demo.clear_credentials()}

    # --- Polymarket Pro Bot Specific Endpoints ---

    @router.get("/polymarket/leaderboard")
    def api_poly_leaderboard(
        time_period: str = Query(default="month"),
        limit: int = Query(default=15, ge=5, le=50),
    ) -> dict[str, Any]:
        traders = manager.polymarket_bot.fetch_top_traders(time_period=time_period, limit=limit)
        return {
            "ok": True,
            "count": len(traders),
            "copy_eligible_count": sum(1 for t in traders if t.get("copy_eligible")),
            "filtered_mm_or_arb_count": sum(1 for t in traders if not t.get("copy_eligible")),
            "followed_wallets": list(manager.polymarket_bot.config.follow_wallets),
            "traders": traders,
        }

    @router.get("/polymarket/classify/{wallet}")
    def api_poly_classify_wallet(wallet: str) -> dict[str, Any]:
        return {"ok": True, **manager.polymarket_bot.audit_wallet(wallet)}

    @router.post("/polymarket/follow-wallet")
    def api_poly_follow_wallet(body: TrackWalletPayload) -> dict[str, Any]:
        wallets = manager.polymarket_bot.add_tracked_wallet(body.wallet)
        return {"ok": True, "followed_wallets": wallets}

    @router.get("/polymarket/split-trim")
    def api_poly_split_trim(clip_usd: float | None = Query(default=None, ge=5.0, le=1000.0)) -> dict[str, Any]:
        return {"ok": True, **manager.polymarket_bot.scan_split_trim_5m(clip_usd=clip_usd)}

    @router.get("/polymarket/tail-no")
    def api_poly_tail_no() -> dict[str, Any]:
        opps = manager.polymarket_bot.scan_tail_no_markets()
        return {"ok": True, "count": len(opps), "opportunities": opps}

    @router.get("/polymarket/latency")
    def api_poly_latency() -> dict[str, Any]:
        return {"ok": True, "latency": manager.poly_desk.get_latency_status()}

    @router.post("/polymarket/validate-order")
    def api_poly_validate_order(body: PolymarketOrderValidatePayload) -> dict[str, Any]:
        return {
            "ok": True,
            **manager.poly_desk.validate_order(
                token_id=body.token_id,
                side=body.side,
                price=body.price,
                shares=body.shares,
                order_type=body.order_type,
                post_only=body.post_only,
                best_bid=body.best_bid,
                best_ask=body.best_ask,
                expiration_ts=body.expiration_ts,
            ),
        }

    # --- Memecoin Pro Bot Specific Endpoints ---

    @router.get("/memecoin/scan")
    def api_memecoin_scan(limit: int = Query(default=10, ge=2, le=20)) -> dict[str, Any]:
        raw = manager.memecoin_bot.discover_candidates(limit=limit)
        scored = [manager.memecoin_bot.score_candidate(c) for c in raw]
        scored.sort(key=lambda x: (x["passed_all_gates"], x["composite_score"]), reverse=True)
        return {
            "ok": True,
            "count": len(scored),
            "passed_count": sum(1 for x in scored if x["passed_all_gates"]),
            "blocked_rug_count": sum(1 for x in scored if not x["security"].get("safe", False)),
            "candidates": scored,
        }

    @router.get("/memecoin/pump-stream")
    def api_memecoin_pump_stream(
        max_seconds: float = Query(default=3.0, ge=1.0, le=7.0),
        max_events: int = Query(default=6, ge=1, le=12),
    ) -> dict[str, Any]:
        events = manager.memecoin_bot.capture_pumpportal_events(max_seconds=max_seconds, max_events=max_events)
        return {
            "ok": True,
            "count": len(events),
            "clean_count": sum(1 for e in events if e["early_verdict"] == "CLEAN_WATCH"),
            "blocked_count": sum(1 for e in events if e["early_verdict"] != "CLEAN_WATCH"),
            "events": events,
        }

    @router.get("/memecoin/audit/{chain}/{address}")
    def api_memecoin_audit(chain: str, address: str) -> dict[str, Any]:
        ch = chain.lower()
        sec = manager.memecoin_bot.check_contract_security(ch, address)
        rugcheck = manager.memecoin_bot.check_solana_rugcheck(address) if ch == "solana" else None
        jup = manager.memecoin_bot.quote_jupiter_impact(address) if ch == "solana" else None
        return {
            "ok": True,
            "chain": ch,
            "address": address,
            "security": sec,
            "rugcheck": rugcheck,
            "jupiter_quote": jup,
        }

    return router
