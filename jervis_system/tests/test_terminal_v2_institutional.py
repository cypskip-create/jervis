"""Institutional Terminal v2 Certification Tests:
DuckDB+Parquet Warehouse, BQuant (GARCH 1,1 / MAC3 PCA-Shrinkage / BQL / Backtest),
BI & Economics (WIRP / WB / INDX), RMS Notes + FTS5 Memory, ASKB Copilot, Multi-TF Charts & IMAP.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, Direction, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.terminal.bquant import estimate_garch11
from jervis_os.terminal.warehouse import ParquetMarketWarehouse
from jervis_os.web.server import create_app


def _make_sup(tmp_path: Path) -> JervisSupervisor:
    cfg = SystemConfig(
        data_dir=tmp_path / "term_v2_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
        initial_sandbox_balance=100_000.0,
    )
    return JervisSupervisor(cfg)


def test_duckdb_parquet_warehouse_and_garch11(tmp_path: Path) -> None:
    wh = ParquetMarketWarehouse(tmp_path / "wh")
    bars = [
        {"ts": 1700000000.0 + i * 3600.0, "open": 1.08 + i * 0.0002, "high": 1.082 + i * 0.0002, "low": 1.078 + i * 0.0002, "close": 1.081 + i * 0.0002, "volume": 1000.0 + i * 10}
        for i in range(40)
    ]
    written = wh.write_bars("EURUSD", "H1", bars)
    assert written == 40
    loaded = wh.read_bars("EURUSD", "H1", limit=25)
    assert len(loaded) == 25
    assert loaded[-1]["close"] == bars[-1]["close"]

    stats = wh.query_universe_stats("H1")
    assert len(stats) == 1
    assert stats[0]["symbol"] == "EURUSD"
    assert stats[0]["bar_count"] == 40
    st = wh.status()
    assert st["dataset_files"] == 1
    assert st["total_bars"] == 40
    assert st["engine"] == "duckdb+parquet"

    # GARCH(1,1) stationarity & sizing scalar bounds
    rets = [(-0.004 if i % 2 else 0.005) * (1.0 + (i % 5) * 0.2) for i in range(60)]
    g = estimate_garch11(rets, timeframe="H1")
    assert g["persistence"] < 0.99
    assert g["forecast_1step_ann_vol_pct"] > 0.0
    assert 0.25 <= g["recommended_vol_scalar"] <= 1.75
    assert g["vol_regime"] in ("COMPRESSED_VOL", "NORMAL", "ELEVATED_VOL")


def test_full_institutional_terminal_v2_api_and_ui(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    app = create_app(sup, start_background_loop=False)
    try:
        assert sup.sim_fleet is not None
        prop = sup.sim_fleet.build_sample_proposal(
            bot_id="forex_core",
            canonical_symbol="EURUSD",
            direction=Direction.BUY,
            risk_pct=0.50,
        )
        v, r = sup.submit_order_intent(prop, execute_on_approve=True)
        assert v.allowed and r is not None and r.ok

        with TestClient(app) as client:
            # 1. Multi-timeframe chart with studies + live open position overlay
            for tf in ("M15", "H1", "H4", "D1", "W1"):
                rc = client.get(f"/api/terminal/chart/EURUSD?timeframe={tf}&count=60&include_studies=true")
                assert rc.status_code == 200
                body = rc.json()
                assert body["timeframe"] == tf
                assert len(body["bars"]) >= 20
                assert len(body["studies"]["ema20"]) == len(body["bars"])
                assert len(body["studies"]["rsi14"]) == len(body["bars"])
                assert len(body["open_positions"]) == 1

            # 2. COMP multi-instrument normalized return comparison
            r_comp = client.get("/api/terminal/compare?symbols=EURUSD,XAUUSD,NAS100,BTCUSDT&timeframe=H1")
            assert r_comp.status_code == 200
            assert len(r_comp.json()["compare"]["series"]) == 4

            # 3. World Clocks, IMAP Heat-Grid & Trending News (TREN)
            r_clk = client.get("/api/terminal/clocks")
            assert r_clk.status_code == 200
            assert {c["code"] for c in r_clk.json()["clocks"]} == {"NYC", "LDN", "TYO", "SYD", "NBO"}

            r_imap = client.get("/api/terminal/imap")
            assert r_imap.status_code == 200
            assert len(r_imap.json()["imap"]["groups"]) >= 7

            r_tren = client.get("/api/terminal/trending-news")
            assert r_tren.status_code == 200
            assert r_tren.json()["trending"]["total_headlines"] >= 5

            # 4. Warehouse status reflects persisted Parquet files from chart requests
            r_wh = client.get("/api/terminal/warehouse?timeframe=H1")
            assert r_wh.status_code == 200
            assert r_wh.json()["status"]["dataset_files"] >= 4

            # 5. BQuant Lab: GARCH(1,1), MAC3 PCA-Shrinkage, BQL Query & Strategy Backtests
            r_g = client.get("/api/terminal/bquant/garch")
            assert r_g.status_code == 200
            assert len(r_g.json()["garch"]["assets"]) >= 8

            r_m = client.get("/api/terminal/bquant/mac3")
            assert r_m.status_code == 200
            mac3 = r_m.json()["mac3"]
            assert len(mac3["term_structure"]) == 4
            assert len(mac3["factor_exposures"]) >= 6
            assert sum(mac3["pca_explained_variance_pct"]) > 0

            r_bql = client.post(
                "/api/terminal/bquant/bql",
                json={"query": "GET(PRICE, CHG_PCT, PE, DIV_YIELD, GARCH_VOL) FOR(NSE_KENYA) WHERE(DIV_YIELD > 7) ORDER BY(DIV_YIELD DESC)"},
            )
            assert r_bql.status_code == 200
            bql_res = r_bql.json()["result"]
            assert bql_res["count"] >= 5
            assert all(float(row["DIV_YIELD"]) > 7.0 for row in bql_res["rows"])

            for strat in ("DONCHIAN_BREAKOUT", "EMA_CROSS", "RSI_MEAN_REVERSION"):
                r_bt = client.post(
                    "/api/terminal/bquant/backtest",
                    json={"symbol": "EURUSD", "strategy": strat, "timeframe": "H1", "lookback": 20},
                )
                assert r_bt.status_code == 200
                bt = r_bt.json()["backtest"]
                assert len(bt["equity_curve"]) >= 30
                assert len(bt["parameter_plateau"]) >= 4

            # 6. BI Research, Economics (WIRP/WB) & Thematic Indices (INDX)
            r_bi = client.get("/api/terminal/bi?category=ALL")
            assert r_bi.status_code == 200
            bi = r_bi.json()["bi"]
            assert len(bi["featured_research"]) >= 5
            assert len(bi["thematic_indices"]) == 5
            assert len(bi["economics"]["wirp"]) >= 6

            # 7. RMS Research Notes CRUD + Automatic Hermes FTS5 Memory Indexing
            r_note = client.post(
                "/api/terminal/rms/notes",
                json={
                    "ticker": "XAUUSD",
                    "title": "Gold Real-Yield Breakout Watch",
                    "thesis": "Watch H1 Donchian(20) breakout above PWH with D1 EMA200 support.",
                    "stance": "BULLISH",
                    "conviction": "HIGH",
                    "target_price": 2780.0,
                    "invalidation_price": 2580.0,
                    "tags": ["gold", "macro"],
                },
            )
            assert r_note.status_code == 200
            note = r_note.json()["note"]
            assert note["upside_to_target_pct"] is not None

            # Verify RMS note automatically indexed into Hermes FTS5 memory
            mem_hits = sup.search_memory("Donchian", limit=10)
            assert any("Gold Real-Yield Breakout Watch" in str(m["title"]) for m in mem_hits)

            r_del = client.delete(f"/api/terminal/rms/notes/{note['note_id']}")
            assert r_del.status_code == 200

            # 8. ASKB Copilot Workflows & Grounded Q&A
            r_meta = client.get("/api/terminal/askb")
            assert r_meta.status_code == 200
            assert len(r_meta.json()["workflows"]) >= 8

            for wf_id in ("morning_daybreak", "portfolio_risk_audit", "alpha_setup_scan", "nse_kenya_deep_dive", "bot_fleet_health", "central_bank_watch"):
                r_wf = client.post("/api/terminal/askb/query", json={"workflow_id": wf_id})
                assert r_wf.status_code == 200
                ans = r_wf.json()["answer"]
                assert len(ans["sections"]) >= 1
                assert len(ans["citations"]) >= 2

            r_ask = client.post("/api/terminal/askb/query", json={"question": "Analyze EURUSD technicals and GARCH vol"})
            assert r_ask.status_code == 200
            assert "EURUSD" in r_ask.json()["answer"]["sections"][0]["heading"]

            # 9. Global <GO> Command Router coverage for all new mnemonics
            for cmd in ("BI", "BECO", "INDX", "IMAP", "BQNT", "BQL", "RMS", "TREN", "ASKB", "WAREHOUSE", "G", "EURUSD COMP XAUUSD NAS100"):
                r_cmd = client.post("/api/terminal/command", json={"command": cmd})
                assert r_cmd.status_code == 200, f"Command '{cmd}' failed: {r_cmd.text}"

            # 10. UI shell ships all new institutional views, Terminal Pro theme & JS asset cleanly
            html = client.get("/").text
            for marker in ('data-view="charts"', 'data-view="research"', 'data-view="quant"', 'id="global-go-form"', 'id="askb-dialog"', 'terminal_pro.js'):
                assert marker in html
            assert "bloomberg" not in html.lower()
            assert "sandbox" not in html.lower()

            css = client.get("/static/styles.css").text
            assert 'html[data-theme="terminal"]' in css
            assert "--bg: #0f1012" in css
            js_pro = client.get("/static/terminal_pro.js").text
            assert "drawCandlePanel" in js_pro
    finally:
        sup.stop()
