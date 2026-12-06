"""Comprehensive Unit & API Integration Tests for Jervis Terminal v3 Wall Street Multi-Desk Suite."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.web.server import create_app


@pytest.fixture()
def v3_client(tmp_path: Path) -> tuple[TestClient, JervisSupervisor]:
    cfg = SystemConfig(
        data_dir=tmp_path / "data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    sup.market_hub.allow_network = False
    sup.terminal.quant_mind.allow_network = False
    sup.sync_now()
    app = create_app(sup)
    return TestClient(app), sup


def test_altd_and_custom_callout(v3_client: tuple[TestClient, JervisSupervisor]) -> None:
    client, _ = v3_client
    r = client.get("/api/terminal/v3/altd?preset=US_RETAIL")
    assert r.status_code == 200
    body = r.json()
    assert body["preset_id"] == "US_RETAIL"
    assert len(body["foot_series"]) == 3
    assert len(body["web_series"]) == 3
    assert len(body["callouts"]) >= 2
    assert len(body["windows"]) >= 1

    # Add custom analyst callout and verify persistence
    r2 = client.post(
        "/api/terminal/v3/altd/callout",
        json={
            "preset_id": "US_RETAIL",
            "label": "Holiday Earnings Surprise",
            "date_frac": 0.82,
            "target_symbol": "ANF",
            "target_layer": "web",
        },
    )
    assert r2.status_code == 200
    assert any(c["label"] == "Holiday Earnings Surprise" for c in r2.json()["chart"]["callouts"])

    # Kenya NSE auto-routing via symbol param
    r_ke = client.get("/api/terminal/v3/altd?symbol=SCOM")
    assert r_ke.status_code == 200
    assert r_ke.json()["preset_id"] == "KENYA_NSE"


def test_myq_imap_treemap_regional_wei_and_futuretest(v3_client: tuple[TestClient, JervisSupervisor]) -> None:
    client, _ = v3_client

    r_myq = client.get("/api/terminal/v3/myq?pair=USDKES&room=ALL")
    assert r_myq.status_code == 200
    myq = r_myq.json()
    assert myq["pair"] == "USDKES"
    assert len(myq["standard_swaps"]) == 10
    assert myq["standard_swaps"][0]["tenor"] == "TOD/TOM"
    assert len(myq["market_depth"]) == 6

    r_imap = client.get("/api/terminal/v3/imap-treemap?universe=ALL")
    assert r_imap.status_code == 200
    imap = r_imap.json()
    assert imap["tile_count"] >= 20
    for sec in imap["sectors"]:
        assert sec["rect"]["w"] > 0 and sec["rect"]["h"] > 0

    r_wei = client.get("/api/terminal/v3/regional-wei")
    assert r_wei.status_code == 200
    wei = r_wei.json()
    assert len(wei["regions"]) == 4
    assert len(wei["extended_23_5"]) == 4

    r_ft = client.post("/api/terminal/v3/futuretest", json={"event_id": "KENYA_EUROBOND_FX_SHOCK"})
    assert r_ft.status_code == 200
    ft = r_ft.json()
    assert ft["event"]["id"] == "KENYA_EUROBOND_FX_SHOCK"
    assert ft["survival_verdict"] in ("SURVIVES_CLEANLY", "RISK_TRIM_REQUIRED", "GOVERNOR_HALT_TRIGGERED")


def test_hedge_fund_debate_smc_lens_and_mm(v3_client: tuple[TestClient, JervisSupervisor]) -> None:
    client, _ = v3_client

    # Desk 01: Hedge Fund Debate + Pine v6 + Vol-Scaled Sizing
    r_deb = client.post("/api/terminal/v3/debate", json={"symbol": "XAUUSD", "equity_usd": 10000.0, "base_risk_pct": 0.5})
    assert r_deb.status_code == 200
    deb = r_deb.json()
    assert deb["verdict"] in ("GO", "GO SMALLER", "NO-GO")
    assert 0.25 <= deb["vol_sizing"]["vol_scalar"] <= 1.0
    assert "//@version=6" in deb["pine_script_v6"]
    assert len(deb["efficient_frontier"]) >= 4

    # Desk 03: SMC Waves, Liquidity Map, Hologram
    r_smc = client.get("/api/terminal/v3/smc/BTCUSDT?timeframe=H1&count=120")
    assert r_smc.status_code == 200
    smc = r_smc.json()
    assert smc["closed_candles_only"] is True
    assert len(smc["waves"]["targets_2atr"]) == 3
    assert len(smc["hologram"]["blocks"]) >= 4
    assert smc["confluence"]["score"] in (0, 1, 2, 3)

    # Desk 04: AI Agent Lens + Scanner + SQLite Paper Ledger + CSV export
    r_lens = client.get("/api/terminal/v3/lens/EURUSD?timeframe=H1")
    assert r_lens.status_code == 200
    pkt = r_lens.json()
    assert pkt["decision"] in ("LONG", "SHORT", "WAIT")
    assert len(pkt["last_5_candles"]) == 5
    assert 0 <= pkt["long_score"] <= 100 and 0 <= pkt["short_score"] <= 100

    r_log = client.post("/api/terminal/v3/lens/log?symbol=EURUSD&timeframe=H1")
    assert r_log.status_code == 200
    assert len(r_log.json()["decisions"]) >= 1

    r_csv = client.get("/api/terminal/v3/lens/decisions.csv")
    assert r_csv.status_code == 200
    assert "symbol,timeframe,decision,score" in r_csv.text

    # Desk 05: Jane Street Market Maker + Fee Sweep + Vol Surface
    r_mm = client.post(
        "/api/terminal/v3/mm-sim",
        json={"symbol": "BTCUSDT", "offset_bps": 12.0, "order_size": 0.005, "max_inventory": 0.03, "fee_bps": 2.0},
    )
    assert r_mm.status_code == 200
    mm = r_mm.json()
    assert len(mm["fee_breakeven_sweep"]) == 5
    assert len(mm["vol_surface"]["grid"]) == 6


def test_forecast_fan_lie_detector_order_flow_tearsheet_factors_zbot_and_quantmind(
    v3_client: tuple[TestClient, JervisSupervisor],
) -> None:
    client, _ = v3_client

    # Desk 06A: 1,000-Path Forecast Fan + Pre-Trade Replay
    r_fan = client.post("/api/terminal/v3/fan-replay", json={"symbol": "BTCUSDT", "horizon": 48, "n_paths": 1000, "side": "LONG"})
    assert r_fan.status_code == 200
    fan = r_fan.json()
    assert fan["n_paths"] == 1000
    assert len(fan["quantiles"]["p50"]) == 48
    assert fan["replay"]["verdict"] in ("PASS", "CAUTION", "BLOCK")
    sim_sum = (
        fan["replay"]["simulated_1000"]["target_first_pct"]
        + fan["replay"]["simulated_1000"]["stop_first_pct"]
        + fan["replay"]["simulated_1000"]["still_open_pct"]
    )
    assert 99.0 <= sim_sum <= 101.0

    # Desk 06B: 10,000-Path Block-Bootstrap Lie Detector + Fragility Sweep Grid
    r_sw = client.post("/api/terminal/v3/lie-detector", json={"symbol": "BTCUSDT", "ma_window": 200, "n_paths": 2000})
    assert r_sw.status_code == 200
    sw = r_sw.json()
    assert len(sw["fragility_sweep"]["rows"]) == 11
    assert len(sw["fragility_sweep"]["start_years"]) == 8

    # Desk 07: Order Flow Heatmap, 3/3 Confluence & Wall Spoofing
    r_flow = client.get("/api/terminal/v3/order-flow/BTCUSDT")
    assert r_flow.status_code == 200
    fl = r_flow.json()
    assert len(fl["dom_asks"]) > 0 and len(fl["dom_bids"]) > 0
    assert len(fl["flow_series"]) > 10
    assert len(fl["wall_events"]) >= 1

    # Desk 08A: QF-Lib 5-Chart Tearsheet
    r_tear = client.get("/api/terminal/v3/tearsheet?bot_id=all")
    assert r_tear.status_code == 200
    tear = r_tear.json()
    assert len(tear["monthly_heatmap"]) >= 1
    assert len(tear["histogram"]) >= 4
    assert len(tear["qq_plot"]) >= 6

    # Desk 08B: 24-Factor 6-Category Walk-Forward Lab + CoinFull Neutral
    r_fac = client.get("/api/terminal/v3/factor-lab?symbol=XAUUSD&timeframe=H4")
    assert r_fac.status_code == 200
    fac = r_fac.json()
    assert fac["summary"]["total_tested"] == 24
    assert len(fac["cross_sectional_neutral"]["legs"]) >= 6

    # Desk 08C: Z-Score Mean Reversion + Fractional Kelly + DECISION TRACE
    r_zb = client.post("/api/terminal/v3/zbot", json={"equity_usd": 20000.0, "risk_per_trade_pct": 0.57, "z_threshold": 1.65})
    assert r_zb.status_code == 200
    zb = r_zb.json()
    assert len(zb["decision_trace"]) >= 5
    assert zb["risk_1r_usd"] == pytest.approx(114.0, abs=1.0)

    # QuantMind RAG + Ingest + Wall St Playbook Vault
    r_qm = client.get("/api/terminal/v3/quantmind?q=volatility+TimesFM")
    assert r_qm.status_code == 200
    qm = r_qm.json()
    assert qm["total_indexed"] >= 6
    assert len(qm["playbooks"]) == 8
    assert len(qm["graph"]["nodes"]) >= 3

    r_ing = client.post("/api/terminal/v3/quantmind/ingest", json={"max_arxiv": 2})
    assert r_ing.status_code == 200
    assert r_ing.json()["ok"] is True


def test_all_v3_go_commands_dispatch(v3_client: tuple[TestClient, JervisSupervisor]) -> None:
    client, _ = v3_client
    commands = [
        "ALTD",
        "SCOM ALTD",
        "MYQ",
        "USDKES MYQ",
        "EXT",
        "EVENTS",
        "XAUUSD DEBATE",
        "BTCUSDT SMC",
        "EURUSD LENS",
        "BTCUSDT MM",
        "BTCUSDT FAN",
        "BTCUSDT SWEEP",
        "BTCUSDT FLOW",
        "TEAR",
        "XAUUSD FACTORS",
        "ZBOT",
        "QMIND",
    ]
    for cmd in commands:
        resp = client.post("/api/terminal/command", json={"command": cmd})
        assert resp.status_code == 200, f"Command {cmd} failed: {resp.text}"
        data = resp.json()
        assert data["ok"] is True
        assert data["payload"] is not None
