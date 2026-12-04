"""Epic D tests: Unified Glass-Box Observatory Analytics, Calendar Heatmap, Journaling & API."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, Direction, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.web.analytics import compute_mt5_runs_test, compute_observatory_analytics
from jervis_os.web.server import create_app


def test_observatory_analytics_jervis_score_and_runs_test() -> None:
    trades = [
        {
            "position_id": f"p{i}",
            "bot_id": "forex_core" if i % 2 == 0 else "nasdaq_core",
            "canonical_symbol": "EURUSD" if i % 2 == 0 else "NAS100",
            "direction": "BUY" if i % 3 != 0 else "SELL",
            "net_pnl": 420.0 if i % 3 != 0 else -190.0,
            "gross_pnl": 425.0 if i % 3 != 0 else -185.0,
            "commission": -5.0,
            "swap": 0.0,
            "r_multiple": 2.1 if i % 3 != 0 else -0.95,
            "hold_seconds": 3600.0,
            "engine": "h1_donchian",
            "close_time": f"2026-12-{(i % 5) + 1:02d}T14:00:00Z",
        }
        for i in range(12)
    ]
    an = compute_observatory_analytics(trades, initial_balance=100_000.0)
    k = an["kpis"]
    assert k["total_trades"] == 12
    assert k["wins"] == 8
    assert k["losses"] == 4
    assert k["net_pnl"] > 0
    assert k["profit_factor"] > 2.0
    assert 0.0 <= an["jervis_score"]["total"] <= 100.0
    assert len(an["jervis_score"]["pillars"]) == 6
    assert len(an["equity_curve"]) == 12
    assert len(an["by_day_of_week"]) == 7
    assert len(an["by_hour_utc"]) == 24
    assert len(an["by_bot"]) == 2

    z, conf = compute_mt5_runs_test([100, -50, 100, -50, 100, -50, 100, -50])
    assert z > 1.5
    assert conf > 80.0


def test_observatory_api_journal_calendar_memory_and_csv(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "epic_d_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    assert sup.sim_fleet is not None
    assert sup.sim_venue is not None

    # Create and close 2 trades so analytics, calendar, trade log, and CSV have live data
    pos_ids: list[str] = []
    for sym, delta in (("EURUSD", 0.0035), ("GBPUSD", -0.0020)):
        prop = sup.sim_fleet.build_sample_proposal(
            bot_id="forex_core",
            canonical_symbol=sym,
            direction=Direction.BUY,
            risk_pct=0.45,
        )
        v, r = sup.submit_order_intent(prop, execute_on_approve=True)
        assert v.allowed and r is not None and r.ok
        bid, _ = sup.sim_venue.get_quote(sym)
        sup.sim_venue.set_quote(sym, mid=bid + delta)
        sup.close_position(r.position_id, percent=100.0)
        pos_ids.append(r.position_id)

    app = create_app(sup, start_background_loop=False)
    with TestClient(app) as client:
        # Static Observatory shell loads cleanly
        r_idx = client.get("/")
        assert r_idx.status_code == 200
        assert "Jervis Autonomous Trading OS v2" in r_idx.text

        # Analytics endpoint
        r_an = client.get("/api/observatory/analytics?bot=all")
        assert r_an.status_code == 200
        an = r_an.json()["analytics"]
        assert an["kpis"]["total_trades"] >= 2
        assert len(an["jervis_score"]["pillars"]) == 6

        # Trade Log + Search
        r_tr = client.get("/api/observatory/trades?bot=all&search=EURUSD")
        assert r_tr.status_code == 200
        assert r_tr.json()["count"] >= 1

        # Save Trade Journal override & verify persisted
        r_tj = client.put(
            f"/api/journal/trade/{pos_ids[0]}",
            json={
                "grade": "A+",
                "setup_tag": "h1_donchian_clean",
                "emotion_tag": "Disciplined / Automated",
                "session_tag": "London Open",
                "notes": "Textbook H1 expansion breakout",
                "lessons": "Hold full runner in trending regime",
                "reviewed": True,
            },
        )
        assert r_tj.status_code == 200
        r_tr2 = client.get(f"/api/observatory/trades?search={pos_ids[0]}")
        assert r_tr2.json()["trades"][0]["confidence_grade"] == "A+"
        assert r_tr2.json()["trades"][0]["reviewed"] is True

        # Calendar Heatmap + Period Reflection
        now = datetime.now(UTC)
        r_cal = client.get(f"/api/observatory/calendar?year={now.year}&month={now.month}")
        assert r_cal.status_code == 200
        cal = r_cal.json()["calendar"]
        assert cal["month_trades"] >= 2
        assert len(cal["weeks"]) >= 4

        day_key = now.strftime("%Y-%m-%d")
        r_pj = client.put(
            f"/api/journal/period/daily/{day_key}",
            json={"mood": "Disciplined", "plan_followed": True, "notes": "Autopilot clean day"},
        )
        assert r_pj.status_code == 200

        # 28-column CSV export
        r_csv = client.get("/api/observatory/export/csv?bot=all")
        assert r_csv.status_code == 200
        header = r_csv.text.splitlines()[0]
        assert len(header.split(",")) == 28
        assert "mae_r" in header and "mfe_capture" in header

        # Autopilot config, Dreamer, Evolution & Memory Search endpoints
        r_ap = client.put("/api/autopilot/config", json={"patch": {"auto_exit_pre_news": True}})
        assert r_ap.status_code == 200
        r_drm = client.post("/api/memory/dream", json={"allow_llm": False})
        assert r_drm.status_code == 200
        assert r_drm.json()["dream"]["provider"] == "deterministic"
        r_mem = client.get("/api/memory/search?q=EURUSD")
        assert r_mem.status_code == 200
        assert r_mem.json()["count"] >= 1
        r_evo = client.post("/api/autopilot/evolution")
        assert r_evo.status_code == 200
