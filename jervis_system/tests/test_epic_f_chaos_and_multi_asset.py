"""Epic F: End-to-End Autonomous Chaos Endurance & Multi-Asset Certification Suite."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from jervis_os.config import SystemConfig
from jervis_os.domain.models import (
    AssetClass,
    BridgeIsolationMode,
    ClosedTrade,
    Direction,
    VenueMode,
)
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.intelligence.drift import DriftStatus, TradeOutcome
from jervis_os.lab.promotion import PromotionStage
from jervis_os.risk.constitution import BOT_GENOME_BOUNDS, default_genome


def _make_sup(tmp_path: Path, name: str) -> JervisSupervisor:
    cfg = SystemConfig(
        data_dir=tmp_path / name,
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
        initial_sandbox_balance=100_000.0,
    )
    return JervisSupervisor(cfg)


def test_chaos_zero_click_autonomous_sandbox_endurance(tmp_path: Path) -> None:
    """System boots and trades, manages risk, updates Regime+DI, Bandit, Journal & Memory with ZERO clicks."""
    sup = _make_sup(tmp_path, "chaos_endurance")
    try:
        assert sup.sim_venue is not None
        # Advance 25 ticks purely autonomously (no drill clicks, no manual orders)
        for _ in range(25):
            sup.step(advance_sim=True)

        # Autonomous sandbox fleet proposed & executed at least 1 real trade through Risk Governor
        verdicts = sup.store.list_risk_verdicts(limit=50)
        assert len(verdicts) >= 1

        # Close any open trades via price movement / flatten and verify complete closed-loop ingestion
        for pos in list(sup.sim_venue.list_positions()):
            sup.close_position(pos.position_id, percent=100.0)
        sup.step(advance_sim=True)

        assert len(sup.store.list_closed_trades()) >= 1
        assert sup.memory.count() >= 1

        # Verify real OHLCV Regime + FreqAI DI populated across active symbols
        regimes = sup.regime_detector.get_symbol_states()
        assert "EURUSD" in regimes
        assert regimes["EURUSD"].di_status in ("IN_DISTRIBUTION", "CAUTION_OOD", "EXTREME_OOD")

        # Daily rollover runs Dreamer + writes MEMORY.md + dispatches Calm Daily Digest
        tomorrow = datetime.now(UTC) + timedelta(days=1)
        sup.autopilot.maybe_run_daily_rollover(now_utc=tomorrow, force=True)
        assert (tmp_path / "chaos_endurance" / "MEMORY.md").exists()
    finally:
        sup.stop()


def test_chaos_drift_shadow_demotion_to_automatic_rehabilitation(tmp_path: Path) -> None:
    """Drifted bot auto-demotes to SHADOW, recovers edge via shadow trades, and auto-rehabilitates to MICRO_LIVE."""
    sup = _make_sup(tmp_path, "chaos_rehab")
    try:
        # 1. Feed losing streak to force CUSUM auto-demotion to SHADOW_DEMOTED
        for _ in range(10):
            sup.record_trade_outcome(
                TradeOutcome.create(
                    bot_id="forex_scalper",
                    canonical_symbol="EURUSD",
                    engine="sweep_engulf",
                    r_multiple=-1.0,
                    net_pnl_usd=-350.0,
                ),
                step_after=False,
            )
        sup._evaluate_intelligence_unlocked()
        assert sup._last_drifts["forex_scalper"].status is DriftStatus.SHADOW_DEMOTED
        assert sup._last_drifts["forex_scalper"].shadow_mode is True

        # 2. Stream 15 positive shadow paper trades -> Autopilot auto-rehabilitates to MICRO_LIVE!
        for idx, r in enumerate([1.5, -0.6, 1.4, 1.6, -0.5] * 3):
            sh_trade = ClosedTrade(
                trade_id=f"sh_{idx}",
                position_id=f"sh_pos_{idx}",
                venue="mt5_primary",
                bot_id="forex_scalper",
                canonical_symbol="EURUSD",
                broker_symbol="EURUSD",
                asset_class=AssetClass.FOREX,
                direction=Direction.BUY,
                quantity=0.25,
                entry_price=1.0800,
                exit_price=1.0830 if r > 0 else 1.0788,
                stop_loss=1.0785,
                take_profit=1.0835,
                gross_pnl=r * 250.0,
                commission=0.0,
                swap=0.0,
                net_pnl=r * 250.0,
                risk_usd=250.0,
                r_multiple=r,
                is_shadow=True,
            )
            sup._on_closed_trade_learn(sh_trade)

        sup._evaluate_intelligence_unlocked()
        assert sup._last_drifts["forex_scalper"].shadow_mode is False
        assert sup.promotion_stages["forex_scalper"] is PromotionStage.MICRO_LIVE
        actions = sup.store.list_autopilot_actions(limit=30)
        assert any(a["action_type"] == "AUTO_REHAB_SHADOW" for a in actions)
    finally:
        sup.stop()


def test_chaos_evolution_bridge_propagation_and_rollback_postmortem(tmp_path: Path) -> None:
    """Weekend Evolution promotes v2 -> publishes v2 genome to Bridge v3 -> live drift triggers atomic rollback + FTS5 postmortem."""
    sup = _make_sup(tmp_path, "chaos_evo")
    try:
        # Seed 32 healthy closed trades with tight winner MAE so evolution proposes tighter stop_atr_mult
        for idx, r in enumerate([1.9, -0.8, 1.7, 1.5, -0.7, 2.1, 1.6, -0.8] * 4):
            sup.store.save_closed_trade(
                ClosedTrade(
                    trade_id=f"evo_{idx}",
                    position_id=f"evo_pos_{idx}",
                    venue="mt5_primary",
                    bot_id="forex_core",
                    canonical_symbol="EURUSD",
                    broker_symbol="EURUSD",
                    asset_class=AssetClass.FOREX,
                    direction=Direction.BUY,
                    quantity=0.5,
                    entry_price=1.0800,
                    exit_price=1.0850 if r > 0 else 1.0775,
                    stop_loss=1.0775,
                    take_profit=1.0865,
                    gross_pnl=r * 500.0,
                    commission=0.0,
                    swap=0.0,
                    net_pnl=r * 500.0,
                    risk_usd=500.0,
                    r_multiple=r,
                    mae_r=0.22 if r > 0 else 1.0,
                    mfe_r=max(0.0, r) + 0.3,
                    mfe_capture=0.78 if r > 0 else 0.0,
                    slippage_pips=0.15,
                    regime_at_entry="TRENDING_CLEAN",
                )
            )

        # Trigger Weekend Evolution -> v2 Challenger spawned
        evo_res = sup.autopilot.maybe_run_weekend_evolution(force=True)
        assert evo_res is not None
        assert evo_res["runs"][0]["forex_core"]["status"] == "CHALLENGER_SPAWNED"

        # Win Shadow Race -> promotes v2 to MICRO_CANARY and pushes v2 genome to Bridge v3 CFG
        for r in [1.6, -0.6, 1.4, 1.3, -0.5] * 3:
            sup.evolution.record_shadow_trade("forex_core", r_multiple=r)
        sup._publish_control_packet(force=True)
        cfg_text = sup.bus.control_cfg_path.read_text(encoding="utf-8")
        assert "BOT.forex_core.GENOME_VERSION=2" in cfg_text

        # Induce severe live losses on v2 -> Atomic Rollback to v1 + FTS5 ROLLBACK_POSTMORTEM!
        for idx in range(6):
            bad_trade = ClosedTrade(
                trade_id=f"bad_{idx}",
                position_id=f"bad_pos_{idx}",
                venue="mt5_primary",
                bot_id="forex_core",
                canonical_symbol="EURUSD",
                broker_symbol="EURUSD",
                asset_class=AssetClass.FOREX,
                direction=Direction.BUY,
                quantity=0.25,
                entry_price=1.0800,
                exit_price=1.0775,
                stop_loss=1.0775,
                take_profit=1.0860,
                gross_pnl=-250.0,
                commission=0.0,
                swap=0.0,
                net_pnl=-250.0,
                risk_usd=250.0,
                r_multiple=-1.0,
                regime_at_entry="TRENDING_CLEAN",
            )
            sup._on_closed_trade_learn(bad_trade)

        assert sup.evolution.get_active_champion("forex_core").version == 1
        postmortems = sup.search_memory("Rollback forex_core", kind="ROLLBACK_POSTMORTEM")
        assert len(postmortems) >= 1
    finally:
        sup.stop()


def test_multi_asset_forex_crypto_equities_readiness(tmp_path: Path) -> None:
    """All 3 asset classes (MT5 Forex/Gold/NASDAQ, Binance Crypto, Alpaca Equities) share unified risk & genome bounds."""
    sup = _make_sup(tmp_path, "chaos_multi_asset")
    try:
        assert set(sup.venues.keys()) == {"mt5_primary", "crypto_binance", "equities_alpaca"}
        for bot_id in ("forex_core", "nasdaq_core", "forex_scalper", "crypto_desk", "equities_desk"):
            assert bot_id in BOT_GENOME_BOUNDS
            assert len(default_genome(bot_id)) >= 3
        # Registry resolves multi-asset instruments uniformly
        for sym in ("EURUSD", "XAUUSD", "NAS100", "BTCUSDT", "ETHUSDT", "AAPL", "NVDA"):
            spec = sup.registry.get(sym)
            assert spec.canonical_symbol == sym
            assert spec.contract_size > 0
    finally:
        sup.stop()
