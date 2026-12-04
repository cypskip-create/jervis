"""Phase 3 tests: Market Regime Router, CUSUM Drift & Shadow Demotion, Safe AI Desk Analyst & API."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from jervis_os.config import SystemConfig, default_bot_fleet
from jervis_os.domain.instruments import default_instrument_registry
from jervis_os.domain.models import BridgeIsolationMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.intelligence.analyst import DeskPosture, SafeDeskAnalyst
from jervis_os.intelligence.drift import (
    DriftConfig,
    DriftStatus,
    StrategyDriftMonitor,
    TradeOutcome,
    compute_downward_cusum,
)
from jervis_os.intelligence.regime import (
    MarketRegime,
    MarketRegimeDetector,
    PriceBar,
    RegimeConfig,
)
from jervis_os.web.server import create_app


def test_regime_detector_classification_hysteresis_and_routing() -> None:
    reg = default_instrument_registry()
    detector = MarketRegimeDetector(registry=reg, config=RegimeConfig(auto_apply_routing=True))

    st_trend = detector.seed_synthetic_history("EURUSD", anchor_price=1.085, profile="trending")
    assert st_trend.regime is MarketRegime.TRENDING_CLEAN
    assert st_trend.efficiency_ratio >= 0.36
    assert st_trend.adx >= 25.0

    # Hysteresis check: 2 mild sideways bars at anchor price must NOT cause chatter out of TRENDING_CLEAN
    last_close = 1.085
    for _ in range(2):
        st_hold = detector.ingest_bar(
            "EURUSD",
            PriceBar(
                open=last_close,
                high=last_close + 0.0005,
                low=last_close - 0.0004,
                close=last_close + 0.0001,
            ),
        )
        last_close += 0.0001
    assert st_hold.regime is MarketRegime.TRENDING_CLEAN

    # Chop profile -> RANGING_CHOP
    st_chop = detector.seed_synthetic_history("GBPUSD", anchor_price=1.270, profile="chop")
    assert st_chop.regime is MarketRegime.RANGING_CHOP

    # Shock profile -> HIGH_VOL_SHOCK
    st_shock = detector.seed_synthetic_history("XAUUSD", anchor_price=2640.0, profile="shock")
    assert st_shock.regime is MarketRegime.HIGH_VOL_SHOCK
    assert st_shock.atr_ratio >= 2.10

    # Dead liquidity profile -> DEAD_LIQUIDITY
    st_dead = detector.seed_synthetic_history(
        "USDJPY", anchor_price=151.0, profile="dead_liquidity"
    )
    assert st_dead.regime is MarketRegime.DEAD_LIQUIDITY

    # Strategy router pauses M1 scalper (0.00x) when any active symbol is in HIGH_VOL_SHOCK
    bots = default_bot_fleet()
    directives = detector.route_bots(bots)
    assert directives["forex_scalper"].regime_multiplier == 0.0
    assert 0.0 < directives["forex_core"].regime_multiplier < 1.0


def test_cusum_drift_monitor_decay_shadow_demotion_and_promotion() -> None:
    monitor = StrategyDriftMonitor(
        config=DriftConfig(
            min_trades_required=5,
            baseline_expectancy_r=0.25,
            cusum_allowance_k=0.15,
            cusum_warn_h=2.0,
            cusum_decay_h=3.2,
            cusum_demote_h=4.6,
            auto_demote_on_decay=True,
        )
    )

    # 1. Healthy positive edge -> HEALTHY (1.0x)
    healthy = [
        TradeOutcome.create(
            bot_id="forex_core", canonical_symbol="EURUSD", r_multiple=r, net_pnl_usd=r * 500.0
        )
        for r in (2.0, -0.8, 1.5, 1.2, -0.9, 1.8)
    ]
    r_ok = monitor.evaluate_bot("forex_core", healthy)
    assert r_ok.status is DriftStatus.HEALTHY
    assert r_ok.allocation_multiplier == 1.0
    assert r_ok.shadow_mode is False

    # 2. Sustained losing streak pushes downward CUSUM past 4.6 -> AUTO SHADOW_DEMOTED!
    decaying = [
        *healthy,
        *[
            TradeOutcome.create(
                bot_id="forex_core",
                canonical_symbol="EURUSD",
                r_multiple=-1.0,
                net_pnl_usd=-500.0,
                slippage_pips=2.5,
            )
            for _ in range(6)
        ],
    ]
    cusum_val = compute_downward_cusum(
        [o.r_multiple for o in decaying], baseline_mu=0.25, allowance_k=0.15
    )
    assert cusum_val >= 4.6

    r_bad = monitor.evaluate_bot("forex_core", decaying)
    assert r_bad.status is DriftStatus.SHADOW_DEMOTED
    assert r_bad.shadow_mode is True
    assert r_bad.allocation_multiplier == 0.0

    # 3. Operator promotes bot back to live -> fresh post-promotion evaluation window!
    monitor.promote_to_live("forex_core", current_total_trades=len(decaying))
    r_prom = monitor.evaluate_bot("forex_core", decaying)
    assert r_prom.shadow_mode is False
    assert r_prom.status is DriftStatus.INSUFFICIENT_DATA
    assert r_prom.allocation_multiplier == 1.0


def test_safe_desk_analyst_read_only_boundary_and_postures() -> None:
    analyst = SafeDeskAnalyst(gemini_api_key="", llm_api_key="")
    status = analyst.status_summary()
    assert status["mode"] == "READ_ONLY_ADVISORY"
    assert status["execution_authority"] is False

    # Clean constructive desk -> RISK_ON
    clean_state = {
        "system": {"mode": "RUNNING", "mode_reason": "Normal"},
        "account": {"equity": 102_500.0},
        "policy": {"max_drawdown_pct": 8.0},
        "health": {
            "drawdown_pct": 0.2,
            "daily_loss_pct": 0.0,
            "throttle": {"multiplier": 1.0},
            "exposure": {"total_open_risk_pct": 0.5, "blocked_currencies": []},
        },
        "alerts": [],
        "ops": {"watchdog": {"state": "HEALTHY"}, "news": {"blackout_currencies": []}},
        "intelligence": {
            "portfolio_regime": "TRENDING_CLEAN",
            "symbol_regimes": {"EURUSD": {"regime": "TRENDING_CLEAN"}},
            "bot_drifts": {"forex_core": {"status": "HEALTHY", "shadow_mode": False}},
        },
        "scanner_feed": [],
    }
    b_clean = analyst.generate_briefing(clean_state)
    assert b_clean.posture is DeskPosture.RISK_ON
    assert b_clean.provider == "deterministic_quant"

    # Crisis desk -> CAPITAL_PRESERVATION with high-priority recommendations
    crisis_state = {
        "system": {"mode": "HALTED_RISK", "mode_reason": "Daily loss cap"},
        "account": {"equity": 94_000.0},
        "policy": {"max_drawdown_pct": 8.0},
        "health": {
            "drawdown_pct": 6.0,
            "daily_loss_pct": 2.7,
            "throttle": {"multiplier": 0.25},
            "exposure": {"total_open_risk_pct": 1.5, "blocked_currencies": ["USD"]},
        },
        "alerts": [{"code": "MISSING_SL", "severity": "CRITICAL"}],
        "ops": {
            "watchdog": {"state": "FAIL_SAFE", "fail_safe_reason": "Venue offline"},
            "news": {"blackout_currencies": ["USD"]},
        },
        "intelligence": {
            "portfolio_regime": "HIGH_VOL_SHOCK",
            "symbol_regimes": {"EURUSD": {"regime": "HIGH_VOL_SHOCK"}},
            "bot_drifts": {"forex_scalper": {"status": "SHADOW_DEMOTED", "shadow_mode": True}},
        },
        "scanner_feed": [{"action": "SKIP", "reason_code": "H4_ADX_LOW"}],
    }
    b_crisis = analyst.generate_briefing(crisis_state)
    assert b_crisis.posture is DeskPosture.CAPITAL_PRESERVATION
    assert any(r.priority == "HIGH" for r in b_crisis.recommendations)
    assert len(b_crisis.key_findings) >= 5


def test_phase3_intelligence_supervisor_and_api_e2e(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "intel_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    app = create_app(sup, start_background_loop=False)

    with TestClient(app) as client:
        # 1. Boot status shows clean trending regimes & healthy CUSUM drifts
        st = client.get("/api/intelligence/status").json()
        assert st["ok"] is True
        assert st["intelligence"]["portfolio_regime"] == "TRENDING_CLEAN"
        assert st["intelligence"]["bot_drifts"]["forex_core"]["status"] == "HEALTHY"

        # 2. Volatility shock drill pauses forex_scalper (0.00x) and rejects its order
        r_shock = client.post("/api/sandbox/scenario", json={"scenario": "trigger_market_shock"})
        assert r_shock.status_code == 200
        assert r_shock.json()["scalper_routing"]["regime_multiplier"] == 0.0
        assert r_shock.json()["verdict"]["action"] == "REJECT"
        assert r_shock.json()["verdict"]["rules"][-1]["rule_id"] == "REGIME_ROUTING_PAUSED"

        cfg_shock = client.get("/api/bridge/control-cfg").json()["control_cfg"]
        assert "PORTFOLIO_REGIME=HIGH_VOL_SHOCK" in cfg_shock

        # 3. Alpha decay drill auto-demotes forex_scalper to SHADOW_DEMOTED & rejects live orders
        client.post("/api/sandbox/scenario", json={"scenario": "reset_sandbox"})
        r_decay = client.post("/api/sandbox/scenario", json={"scenario": "simulate_alpha_decay"})
        assert r_decay.status_code == 200
        assert r_decay.json()["drift"]["status"] == "SHADOW_DEMOTED"
        assert r_decay.json()["verdict"]["action"] == "REJECT"
        assert r_decay.json()["verdict"]["rules"][-1]["rule_id"] == "STRATEGY_SHADOW_DEMOTED"

        cfg_shadow = client.get("/api/bridge/control-cfg").json()["control_cfg"]
        assert "BOT.forex_scalper.SHADOW_MODE=1" in cfg_shadow
        assert "BOT.forex_scalper.ENABLED=0" in cfg_shadow

        # 4. Promote bot back from Shadow Mode -> live restored!
        r_prom = client.post("/api/intelligence/bots/forex_scalper/promote")
        assert r_prom.status_code == 200
        assert r_prom.json()["drift"]["shadow_mode"] is False

        # 5. Generate & persist Safe Desk Analyst Briefing
        r_brf = client.post("/api/intelligence/briefing", json={"allow_llm_call": False})
        assert r_brf.status_code == 200
        assert r_brf.json()["briefing"]["provider"] == "deterministic_quant"
        assert len(r_brf.json()["state"]["intelligence"]["recent_briefings"]) >= 1

        # 6. Update intelligence config toggles
        r_cfg = client.put(
            "/api/intelligence/config",
            json={
                "regime": {"auto_apply_routing": False},
                "drift": {"auto_demote_on_decay": False},
            },
        )
        assert r_cfg.status_code == 200
        assert r_cfg.json()["regime_config"]["auto_apply_routing"] is False
        assert r_cfg.json()["drift_config"]["auto_demote_on_decay"] is False
