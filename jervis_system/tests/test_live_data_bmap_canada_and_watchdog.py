"""Verification tests for Live-Only Portfolio, US Equities, Canada GoC Bond Curve & YAS,
BMAP Maritime/Oil Tanker Engine, <GO> Autocomplete, Upgraded ASKB, and Watchdog Resume Hardening.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, SystemMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.terminal.models import MarketSegment, PortfolioHolding
from jervis_os.terminal.quant_stack import price_bond_yas
from jervis_os.web.server import create_app


def _make_sup(tmp_path: Path) -> JervisSupervisor:
    cfg = SystemConfig(
        data_dir=tmp_path / "live_upgrade_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
        initial_sandbox_balance=100_000.0,
    )
    return JervisSupervisor(cfg)


def test_zero_demo_holdings_and_legacy_purge(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        # Fresh terminal must have ZERO seeded fake/demo personal holdings
        assert sup.port_engine.list_holdings() == []
        acct = sup.primary_venue.get_account_state()
        snap = sup.port_engine.evaluate_portfolio(
            trading_account=acct,
            open_positions=[],
            closed_trades=[],
        )
        assert snap["holdings"] == []
        assert snap["summary"]["personal_holdings_usd"] == 0.0
        assert snap["summary"]["total_nav_usd"] == snap["summary"]["bot_equity_usd"]
        assert "No personal holdings added yet" in snap["commentary"]
        assert all("impact_kes" in st for st in snap["stress_tests"])

        # Legacy demo IDs are purged on reload while real user holdings survive
        sup.port_engine.load_holdings(
            [
                {
                    "holding_id": "hld_nse_scom",
                    "symbol": "SCOM",
                    "name": "Safaricom Demo",
                    "market": "NSE_KENYA",
                    "sector": "Telecom",
                    "quantity": 1000,
                    "avg_cost": 16.5,
                    "currency": "KES",
                },
                PortfolioHolding(
                    holding_id="hld_user_nvda",
                    symbol="NVDA",
                    name="NVIDIA Corp",
                    market=MarketSegment.INDICES,
                    sector="Semiconductors",
                    quantity=10.0,
                    avg_cost=120.0,
                    currency="USD",
                ).to_dict(),
            ]
        )
        ids = [h.holding_id for h in sup.port_engine.list_holdings()]
        assert "hld_nse_scom" not in ids
        assert "hld_user_nvda" in ids
    finally:
        sup.stop()


def test_us_equities_canada_goc_curve_and_yas_pricing(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        ov = sup.market_hub.market_overview_snapshot()
        us_syms = {q["symbol"] for q in ov["us_equities"]}
        assert {"NVDA", "AAPL", "MSFT", "TSLA", "AMZN", "META", "QQQ", "SPY"}.issubset(us_syms)

        ca_macro = ov["canada_macro"]
        assert ca_macro["policy_rate_pct"] > 0
        ca10_q = sup.market_hub.get_quote("CA10Y")
        assert ca10_q is not None and ca10_q.price > 0

        # BI Yield curves include Canada GoC + BoC WIRP + full US Treasury tenors
        bi = sup.bi_engine.bi_dashboard()
        yc = bi["economics"]["yield_curves"]
        assert len(yc["canada_sovereign"]) >= 6
        assert "canada_2s10s_bps" in yc
        assert "canada_us_10y_spread_bps" in yc
        assert "canada_breakeven_inflation_pct" in yc
        assert any("Bank of Canada" in r["bank"] for r in bi["economics"]["wirp"])

        # YAS Canadian Government Bond (Actual/365F, semi-annual CAD)
        ca_bond = price_bond_yas(
            mode="CANADA_GOC",
            face_value=100_000.0,
            coupon_pct=3.50,
            yield_pct=3.35,
            years_to_maturity=10.0,
            benchmark_yield_pct=4.25,
        )
        assert ca_bond["currency"] == "CAD"
        assert ca_bond["clean_price"] > 100.0  # coupon > yield -> trades above par
        assert ca_bond["dirty_price"] >= ca_bond["clean_price"]
        assert ca_bond["modified_duration_yrs"] > 5.0
        assert ca_bond["dv01"] > 0.0
        assert ca_bond["spread_vs_benchmark_bps"] == -90.0
    finally:
        sup.stop()


def test_bmap_maritime_autocomplete_askb_and_watchdog_resume(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    app = create_app(sup, start_background_loop=False)
    try:
        with TestClient(app) as client:
            # 1. BMAP Maps include maritime chokepoints, tanker lanes, energy quotes, and 10Y yields
            r_maps = client.get("/api/terminal/maps")
            assert r_maps.status_code == 200
            maps = r_maps.json()["maps"]
            mar = maps["maritime"]
            cp_ids = {c["id"] for c in mar["chokepoints"]}
            assert {"hormuz", "suez", "bab_el_mandeb", "malacca", "mombasa"}.issubset(cp_ids)
            assert len(mar["tanker_corridors"]) >= 5
            assert "BRENT" in mar["energy_quotes"] and "WTI" in mar["energy_quotes"]
            ca_m = next(m for m in maps["markers"] if m["iso"] == "CA")
            assert ca_m["bond_10y_pct"] > 0

            # 2. BMAP / BMAP V / SHIP command routing
            for cmd in ("BMAP", "BMAP V", "SHIP", "TNKS"):
                rc = client.post("/api/terminal/command", json={"command": cmd})
                assert rc.status_code == 200, f"{cmd} failed: {rc.text}"
                assert rc.json()["function"] == "MAPS"

            # 3. Bloomberg yellow-key autocomplete endpoint
            r_ac1 = client.get("/api/terminal/autocomplete?q=NVDA")
            assert r_ac1.status_code == 200
            items1 = r_ac1.json()["items"]
            assert any(it["code"] == "NVDA" and it["badge"] == "US EQUITY" for it in items1)

            r_ac2 = client.get("/api/terminal/autocomplete?q=BMAP")
            assert r_ac2.status_code == 200
            items2 = r_ac2.json()["items"]
            assert any(it["code"] == "BMAP V" for it in items2)

            # 4. ASKB upgraded routes: maritime/oil, Canada bonds, and NVDA ticker deep-dive
            r_oil = client.post(
                "/api/terminal/askb/query",
                json={"question": "Status of oil tankers, Strait of Hormuz, and Brent crude?"},
            )
            assert r_oil.status_code == 200
            ans_oil = r_oil.json()["answer"]
            assert len(ans_oil["sections"]) >= 1
            assert any(c["command"] == "BMAP V" for c in ans_oil["citations"])
            assert len(ans_oil.get("follow_ups", [])) >= 1

            r_ca = client.post(
                "/api/terminal/askb/query",
                json={"question": "Compare Canada GoC 10Y vs US Treasury 10Y bond curve"},
            )
            assert r_ca.status_code == 200
            assert "Canada" in str(r_ca.json()["answer"])

            r_nvda = client.post(
                "/api/terminal/askb/query",
                json={"question": "Analyze NVDA technicals and AI Lens score"},
            )
            assert r_nvda.status_code == 200
            assert "NVDA" in str(r_nvda.json()["answer"])

        # 5. Watchdog recovery budget reset + immediate control packet publish on resume_all()
        import time as _time
        sup.watchdog._recovery_timestamps.extend([_time.monotonic(), _time.monotonic(), _time.monotonic()])
        assert len(sup.watchdog._recovery_timestamps) >= 3
        sup.pause_all(actor="watchdog", reason="Simulated stale heartbeat")
        assert sup.kill_switch.mode is SystemMode.PAUSED
        sup.resume_all(actor="operator", reason="Operator resumed bots")
        assert sup.kill_switch.mode is SystemMode.RUNNING
        assert len(sup.watchdog._recovery_timestamps) == 0
        pkt = sup.bus.read_control_json()
        assert pkt is not None
        assert pkt["global_mode"] == SystemMode.RUNNING.value
    finally:
        sup.stop()


def test_regime_liquidity_chop_and_di_do_not_block_live_bots() -> None:
    from jervis_os.domain.instruments import default_instrument_registry
    from jervis_os.domain.models import AssetClass, BotControlConfig
    from jervis_os.intelligence.regime import MarketRegimeDetector, RegimeConfig

    reg = default_instrument_registry()
    bots = {
        "forex_core": BotControlConfig(
            bot_id="forex_core",
            display_name="Forex Core",
            asset_class=AssetClass.FOREX,
            enabled=True,
            symbols={"EURUSD": True, "XAUUSD": True, "USDJPY": True},
        ),
        "forex_scalper": BotControlConfig(
            bot_id="forex_scalper",
            display_name="Scalper",
            asset_class=AssetClass.FOREX,
            enabled=True,
            symbols={"XAUUSD": True, "USDJPY": True, "GBPJPY": True, "EURUSD": True},
        ),
    }

    # 1. Advisory-only mode (live MT5 default): DEAD_LIQUIDITY & RANGING_CHOP keep multiplier at 1.0x
    det_live = MarketRegimeDetector(registry=reg, config=RegimeConfig(auto_apply_routing=False))
    det_live.seed_synthetic_history("EURUSD", anchor_price=1.08, profile="dead_liquidity")
    det_live.seed_synthetic_history("XAUUSD", anchor_price=2650.0, profile="ranging_chop")
    det_live.seed_synthetic_history("USDJPY", anchor_price=151.0, profile="dead_liquidity")
    det_live.seed_synthetic_history("GBPJPY", anchor_price=192.0, profile="ranging_chop")
    dirs_live = det_live.route_bots(bots)
    assert dirs_live["forex_core"].regime_multiplier == 1.0
    assert dirs_live["forex_scalper"].regime_multiplier == 1.0

    # 2. Even if auto_apply_routing is turned ON, DEAD_LIQUIDITY / RANGING_CHOP / DI > 2.5 never hard-kill to 0.0x
    det_auto = MarketRegimeDetector(registry=reg, config=RegimeConfig(auto_apply_routing=True))
    det_auto.seed_synthetic_history("EURUSD", anchor_price=1.08, profile="dead_liquidity")
    det_auto.seed_synthetic_history("XAUUSD", anchor_price=2650.0, profile="ranging_chop")
    det_auto.seed_synthetic_history("USDJPY", anchor_price=151.0, profile="dead_liquidity")
    det_auto.seed_synthetic_history("GBPJPY", anchor_price=192.0, profile="ranging_chop")
    # Force an extreme DI reading on one symbol -> must NOT zero out the bots
    det_auto._states["EURUSD"].dissimilarity_index = 4.2
    dirs_auto = det_auto.route_bots(bots)
    assert dirs_auto["forex_core"].regime_multiplier > 0.0
    assert dirs_auto["forex_scalper"].regime_multiplier > 0.0


def test_disconnected_zero_equity_never_trips_max_drawdown_halt(tmp_path: Path) -> None:
    from jervis_os.domain.models import AccountState, HaltReason

    sup = _make_sup(tmp_path)
    try:
        # Establish normal peak equity first ($100,000)
        sup.step(advance_sim=False)
        assert sup.kill_switch.mode is SystemMode.RUNNING
        assert sup.throttler.peak_equity >= 100_000.0

        # Simulate a transient MT5 disconnect returning equity=0, balance=0, connected=False
        orig_get_acct = sup.primary_venue.get_account_state

        def _disconnected_acct() -> AccountState:
            return AccountState(
                account_id="MT5-DISCONNECTED",
                venue="mt5_primary",
                connected=False,
                algo_trading_enabled=False,
                balance=0.0,
                equity=0.0,
            )

        sup.primary_venue.get_account_state = _disconnected_acct  # type: ignore[method-assign]
        try:
            health = sup.governor.evaluate_portfolio_health(
                account=_disconnected_acct(), positions=[]
            )
            assert health.hard_breach is False
            assert health.drawdown_pct == 0.0
            assert health.throttle.hard_breached is False

            sup.step(advance_sim=False)
            assert sup.kill_switch.mode is SystemMode.RUNNING
            assert sup.kill_switch.halt_reason is HaltReason.NONE
        finally:
            sup.primary_venue.get_account_state = orig_get_acct  # type: ignore[method-assign]

        # Legacy false 100.00% MAX_DRAWDOWN halt auto-heals once MT5 is connected & healthy
        sup.kill_switch.halt_risk(
            reason="MAX_DRAWDOWN_LIMIT: 100.00% >= 8.00%",
            actor="risk_governor",
            halt_reason=HaltReason.MAX_DRAWDOWN,
        )
        assert sup.kill_switch.mode is SystemMode.HALTED_RISK
        sup.step(advance_sim=False)
        assert sup.kill_switch.mode is SystemMode.RUNNING
        assert sup.kill_switch.halt_reason is HaltReason.NONE

        # Genuine connected MAX_DRAWDOWN halt MUST stay locked (never auto-heals)
        sup.kill_switch.halt_risk(
            reason="MAX_DRAWDOWN_LIMIT: 9.20% >= 8.00%",
            actor="risk_governor",
            halt_reason=HaltReason.MAX_DRAWDOWN,
        )
        sup.step(advance_sim=False)
        assert sup.kill_switch.mode is SystemMode.HALTED_RISK
        assert sup.kill_switch.halt_reason is HaltReason.MAX_DRAWDOWN
    finally:
        sup.stop()


def test_watchdog_fail_safe_auto_resumes_even_when_autopilot_disabled(tmp_path: Path) -> None:
    from jervis_os.domain.models import HaltReason

    sup = _make_sup(tmp_path)
    try:
        sup.autopilot.config.enabled = False
        sup.watchdog.config.auto_resume_clean_probes = 3
        sup.kill_switch.pause_all(
            reason="Watchdog FAIL_SAFE auto-pause: transient MT5 disconnect",
            actor="watchdog",
            halt_reason=HaltReason.WATCHDOG_FAIL_SAFE,
        )
        assert sup.kill_switch.mode is SystemMode.PAUSED
        assert sup.kill_switch.halt_reason is HaltReason.WATCHDOG_FAIL_SAFE

        for _ in range(3):
            sup.step(advance_sim=False)
        assert sup.kill_switch.mode is SystemMode.RUNNING
        assert sup.kill_switch.halt_reason is HaltReason.NONE

        # Manual OPERATOR_PAUSE must NOT auto-resume even on clean probes
        sup.kill_switch.pause_all(
            reason="Operator paused manually",
            actor="operator",
            halt_reason=HaltReason.OPERATOR_PAUSE,
        )
        for _ in range(4):
            sup.step(advance_sim=False)
        assert sup.kill_switch.mode is SystemMode.PAUSED
        assert sup.kill_switch.halt_reason is HaltReason.OPERATOR_PAUSE
    finally:
        sup.stop()


