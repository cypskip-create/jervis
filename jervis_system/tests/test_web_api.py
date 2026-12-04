"""FastAPI Control Center API & static UI integration tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.web.server import create_app


def _build_client(tmp_path: Path) -> TestClient:
    cfg = SystemConfig(
        data_dir=tmp_path / "api_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    app = create_app(sup, start_background_loop=False)
    return TestClient(app)


def test_control_center_api_full_flow(tmp_path: Path) -> None:
    with _build_client(tmp_path) as client:
        # 1. Serve index HTML + health + initial state
        idx = client.get("/")
        assert idx.status_code == 200
        assert "Jervis Autonomous Trading OS" in idx.text

        health = client.get("/api/health").json()
        assert health["ok"] is True
        assert health["mode"] == "RUNNING"

        # 2. Pause & Resume via API
        r_pause = client.post("/api/control/pause", json={"reason": "API test pause"})
        assert r_pause.status_code == 200
        assert r_pause.json()["mode"] == "PAUSED"

        r_resume = client.post("/api/control/resume", json={"reason": "API test resume"})
        assert r_resume.status_code == 200
        assert r_resume.json()["mode"] == "RUNNING"

        # 3. Update bot live params and verify reflected in MQL5 control CFG
        r_bot = client.put(
            "/api/bots/forex_core",
            json={"base_risk_pct": 0.45, "max_open_positions": 2},
        )
        assert r_bot.status_code == 200
        assert r_bot.json()["bot"]["base_risk_pct"] == 0.45

        cfg_res = client.get("/api/bridge/control-cfg").json()
        assert "BOT.forex_core.BASE_RISK_PCT=0.4500" in cfg_res["control_cfg"]
        assert cfg_res["bridge"]["isolation_mode"] == "isolated_sandbox"

        # 4. Update portfolio risk policy
        r_pol = client.put(
            "/api/policy",
            json={"max_daily_loss_pct": 2.0, "drawdown_mode": "trailing_prop"},
        )
        assert r_pol.status_code == 200
        assert r_pol.json()["policy"]["max_daily_loss_pct"] == 2.0
        assert r_pol.json()["policy"]["drawdown_mode"] == "trailing_prop"

        # 5. Evaluate & execute trade through Risk Governor API
        r_eval = client.post(
            "/api/risk/evaluate",
            json={
                "bot_id": "forex_core",
                "canonical_symbol": "EURUSD",
                "direction": "BUY",
                "stop_loss": 1.0800,
                "take_profit": 1.0940,
                "requested_risk_pct": 0.45,
            },
        )
        assert r_eval.status_code == 200
        body = r_eval.json()
        assert body["ok"] is True
        assert body["execution"]["ok"] is True
        pos_id = body["execution"]["position_id"]

        # Partial close 50%
        r_part = client.post(f"/api/positions/{pos_id}/close", json={"percent": 50.0})
        assert r_part.status_code == 200
        assert r_part.json()["ok"] is True

        # 6. Emergency Flatten rejects wrong confirmation phrase, succeeds with 'FLATTEN'
        r_bad_flat = client.post(
            "/api/control/emergency-flatten",
            json={"confirm_phrase": "WRONG", "reason": "bad test"},
        )
        assert r_bad_flat.status_code == 400

        r_flat = client.post(
            "/api/control/emergency-flatten",
            json={"confirm_phrase": "FLATTEN", "reason": "API drill"},
        )
        assert r_flat.status_code == 200
        assert r_flat.json()["report"]["verified_flat"] is True

        # 7. Sandbox reset & audit/scanner queries
        r_reset = client.post("/api/sandbox/scenario", json={"scenario": "reset_sandbox"})
        assert r_reset.status_code == 200
        assert r_reset.json()["state"]["system"]["mode"] == "RUNNING"

        r_audit = client.get("/api/audit?limit=25")
        assert r_audit.status_code == 200
        assert r_audit.json()["count"] >= 5

        r_scan = client.get("/api/scanner?limit=25")
        assert r_scan.status_code == 200
        assert r_scan.json()["count"] >= 1
