"""Personal Autonomous Bloomberg Terminal Certification Tests (FX, Crypto, NSE Kenya, PORT, CORR, EQS, DES, ALRT, Command Bar)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, Direction, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.web.server import create_app


def _make_sup(tmp_path: Path) -> JervisSupervisor:
    cfg = SystemConfig(
        data_dir=tmp_path / "bloomberg_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
        initial_sandbox_balance=100_000.0,
    )
    return JervisSupervisor(cfg)


def test_bloomberg_terminal_markets_nse_kenya_fxc_and_screener(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        ov = sup.market_hub.market_overview_snapshot()
        assert ov["forex"]["count"] >= 10
        assert "KES" in ov["forex"]["fxc_matrix"]["currencies"]
        assert ov["crypto"]["count"] >= 8
        assert ov["crypto"]["global"]["btc_dominance_pct"] > 0

        # Kenyan Stock Market (NSE) indices, blue chips & CBK macro verified
        nse = ov["nse_kenya"]
        assert nse["cbk_macro"]["cbr_pct"] > 0
        assert nse["cbk_macro"]["tbill_91d_pct"] > 0
        idx_syms = {x["symbol"] for x in nse["indices"]}
        assert {"NASI", "NSE20", "NSE25", "NSE10"}.issubset(idx_syms)
        stock_syms = {x["symbol"] for x in nse["stocks"]}
        assert {"SCOM", "EQTY", "KCB", "EABL", "COOP", "ABSA", "SCBK"}.issubset(stock_syms)

        # Cross-Asset Screener (EQS): High-dividend NSE Kenya Banking stocks
        scr = sup.terminal.screen_markets(
            market="NSE_KENYA",
            sector="Banking",
            min_dividend_yield=8.0,
            max_pe=7.0,
            sort_by="dividend_yield_pct",
        )
        assert scr["count"] >= 4
        assert all(r["market"] == "NSE_KENYA" for r in scr["results"])
        assert all(r["dividend_yield_pct"] >= 8.0 for r in scr["results"])
    finally:
        sup.stop()


def test_bloomberg_command_bar_tearsheet_port_corr_and_alerts(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    app = create_app(sup, start_background_loop=False)
    try:
        # Open a live EURUSD trade so EURUSD DES tearsheet shows interconnected Jervis bot context
        assert sup.sim_fleet is not None
        prop = sup.sim_fleet.build_sample_proposal(
            bot_id="forex_core",
            canonical_symbol="EURUSD",
            direction=Direction.BUY,
            risk_pct=0.45,
        )
        v, r = sup.submit_order_intent(prop, execute_on_approve=True)
        assert v.allowed and r is not None and r.ok

        with TestClient(app) as client:
            # 1. Observatory Bloomberg Home endpoint
            r_home = client.get("/api/terminal/home")
            assert r_home.status_code == 200
            home = r_home.json()["home"]
            assert home["bots_summary"]["open_positions_count"] >= 1
            assert home["markets"]["nse_kenya"]["stocks_count"] >= 15
            assert home["portfolio_summary"]["total_nav_kes"] > home["portfolio_summary"]["total_nav_usd"]

            # 2. Bloomberg Command Bar (<TICKER> <FUNC> <GO>)
            for cmd, expected_fn in (
                ("SCOM DES", "DES"),
                ("EURUSD GP", "GP"),
                ("BTCUSDT CN", "CN"),
                ("FXC", "FXC"),
                ("NSE", "NSE"),
                ("CRYP", "CRYP"),
                ("PORT", "PORT"),
                ("CORR", "CORR"),
                ("TOP", "TOP"),
                ("EQS NSE_KENYA", "EQS"),
                ("BOTS", "BOTS"),
            ):
                rc = client.post("/api/terminal/command", json={"command": cmd})
                assert rc.status_code == 200, f"Command {cmd} failed: {rc.text}"
                assert rc.json()["function"] == expected_fn

            # 3. Security Tearsheet interconnects EURUSD with live Jervis position
            r_eur = client.get("/api/terminal/security/EURUSD")
            assert r_eur.status_code == 200
            eur = r_eur.json()["security"]
            assert len(eur["jervis_context"]["open_positions"]) == 1
            assert eur["technicals"]["rsi_14"] >= 0.0
            assert len(eur["bars"]) >= 30

            # 4. Security Tearsheet for Kenyan Stock (Safaricom SCOM)
            r_scom = client.get("/api/terminal/security/SCOM")
            assert r_scom.status_code == 200
            scom = r_scom.json()["security"]
            assert scom["quote"]["currency"] == "KES"
            assert scom["fundamentals"]["dividend_yield_pct"] > 0

            # 5. PORT Holding Upsert + VaR + Stress Tests + CORR Matrix
            r_hld = client.post(
                "/api/terminal/port/holdings",
                json={
                    "symbol": "EABL",
                    "name": "East African Breweries PLC",
                    "market": "NSE_KENYA",
                    "sector": "Manufacturing & Allied",
                    "quantity": 1000,
                    "avg_cost": 175.0,
                    "currency": "KES",
                    "annual_yield_pct": 3.80,
                },
            )
            assert r_hld.status_code == 200
            hld_id = r_hld.json()["holding"]["holding_id"]

            r_port = client.get("/api/terminal/port")
            assert r_port.status_code == 200
            port = r_port.json()["port"]
            assert port["risk_metrics"]["var_95_1d_usd"] > 0
            assert len(port["stress_tests"]) == 4
            assert any(h["holding_id"] == hld_id for h in port["holdings"])

            r_del = client.delete(f"/api/terminal/port/holdings/{hld_id}")
            assert r_del.status_code == 200

            r_corr = client.get("/api/terminal/corr?symbols=EURUSD,XAUUSD,BTCUSDT,SCOM")
            assert r_corr.status_code == 200
            assert r_corr.json()["corr"]["matrix"]["SCOM"]["SCOM"] == 1.0

            # 6. ALRT price trigger routes into Exception Inbox cleanly
            r_alrt = client.post(
                "/api/terminal/alerts",
                json={
                    "symbol": "SCOM",
                    "condition": "PRICE_ABOVE",
                    "threshold": 18.00,
                    "tier": "T2",
                    "note": "Safaricom breakout alert",
                },
            )
            assert r_alrt.status_code == 200
            # Push live SCOM quote above 18.00 -> next step fires alert into Exception Inbox!
            r_q = client.put("/api/terminal/markets/SCOM", json={"price": 18.50, "source": "nse_live"})
            assert r_q.status_code == 200
            sup.step(advance_sim=True)
            inbox = sup.exception_router.list_inbox()
            assert any(it["code"] == "TERMINAL_ALERT" and it["subject"] == "SCOM" for it in inbox)

            # 7. Structural Navigation Split verified in HTML shell
            html = client.get("/").text
            assert 'data-view="observatory"' in html
            assert 'data-view="dashboard"' in html
            assert "Kenyan Stock Market (NSE)" in html
    finally:
        sup.stop()
