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
