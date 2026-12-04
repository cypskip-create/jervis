"""End-to-end integration tests for JervisSupervisor across risk, bridge, kill switch, and persistence."""

from __future__ import annotations

from pathlib import Path

from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, SystemMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor


def _make_supervisor(tmp_path: Path) -> JervisSupervisor:
    cfg = SystemConfig(
        data_dir=tmp_path / "data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
        initial_sandbox_balance=100_000.0,
    )
    return JervisSupervisor(cfg)


def test_supervisor_full_safety_lifecycle(tmp_path: Path) -> None:
    sup = _make_supervisor(tmp_path)
    try:
        # 1. Cross-bot correlated USD stack drill: 3 trades across forex_core + forex_scalper
        #    3rd trade MUST be blocked by cross-bot USD currency position cap (max 2)!
        res = sup.run_stress_scenario("correlated_usd_stack")
        assert res["ok"] is True
        actions = [r["action"] for r in res["results"]]
        assert actions[0] in ("APPROVE", "APPROVE_REDUCED")
        assert actions[1] in ("APPROVE", "APPROVE_REDUCED")
        assert actions[2] == "REJECT"

        # 2. Live bot config update pushes new config version to atomic bridge CFG
        sup.update_bot_config("forex_core", {"base_risk_pct": 0.40, "symbols": {"AUDUSD": True}})
        cfg_text = sup.bus.control_cfg_path.read_text(encoding="utf-8")
        assert "BOT.forex_core.BASE_RISK_PCT=0.4000" in cfg_text
        assert "BOT.forex_core.SYM.AUDUSD=1" in cfg_text

        # 3. Naked position injection raises CRITICAL MISSING_SL alert; closing resolves it
        naked = sup.run_stress_scenario("naked_position_test")
        pid = naked["position"]["position_id"]
        alerts = sup.store.list_reconciliation_alerts(include_resolved=False)
        assert any(a["code"] == "MISSING_SL" and a["subject"] == pid for a in alerts)

        sup.close_position(pid, percent=100.0)
        alerts_after = sup.store.list_reconciliation_alerts(include_resolved=False)
        assert not any(a["subject"] == pid for a in alerts_after)

        # 4. Daily loss circuit breaker automatically trips HALTED_RISK & disables entries on bus
        sup.run_stress_scenario("daily_loss_circuit_breaker")
        assert sup.kill_switch.mode is SystemMode.HALTED_RISK
        cfg_halted = sup.bus.control_cfg_path.read_text(encoding="utf-8")
        assert "GLOBAL_MODE=HALTED_RISK" in cfg_halted
        assert "ALLOW_NEW_ENTRIES=0" in cfg_halted

        # 5. Emergency Flatten closes all remaining open positions and verifies flat
        flat = sup.emergency_flatten(reason="E2E verification", triggered_by="pytest")
        assert flat.verified_flat is True
        assert flat.positions_remaining == 0
        assert sup.kill_switch.mode is SystemMode.EMERGENCY_FLATTEN
    finally:
        sup.stop()

    # 6. Restart supervisor on same data dir -> persists EMERGENCY_FLATTEN & custom bot risk
    sup2 = _make_supervisor(tmp_path)
    try:
        assert sup2.kill_switch.mode is SystemMode.EMERGENCY_FLATTEN
        assert sup2.bots["forex_core"].base_risk_pct == 0.40
        assert sup2.bots["forex_core"].symbols["AUDUSD"] is True
    finally:
        sup2.stop()
