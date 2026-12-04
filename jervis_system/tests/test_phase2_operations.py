"""Comprehensive Phase 2 tests: Macro News Hub, 24/7 Watchdog, Alert Dispatcher, Telegram Gateway & Ops API."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from jervis_os.config import RiskPolicyConfig, SystemConfig, default_bot_fleet
from jervis_os.domain.instruments import default_instrument_registry
from jervis_os.domain.models import (
    AccountState,
    AlertSeverity,
    AssetClass,
    BridgeIsolationMode,
    Direction,
    OrderIntent,
    SystemMode,
    VenueMode,
)
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.ops.news_hub import NewsCalendarHub, NewsConfig, NewsEvent
from jervis_os.ops.notifications import AlertDispatcher, NotificationConfig
from jervis_os.ops.watchdog import SystemWatchdog, WatchdogConfig, WatchdogState
from jervis_os.risk.governor import PortfolioRiskGovernor
from jervis_os.web.server import create_app


def test_news_hub_blackout_exit_windows_and_governor_gate(tmp_path: Path) -> None:
    reg = default_instrument_registry()
    hub = NewsCalendarHub(
        cache_path=tmp_path / "news_cache.json",
        config=NewsConfig(
            enabled=True,
            pre_entry_blackout_minutes=30,
            post_entry_blackout_minutes=20,
            pre_exit_minutes=15,
        ),
    )
    now = datetime(2026, 12, 4, 13, 20, 0, tzinfo=UTC)
    cpi_time = now + timedelta(minutes=10)  # 10m away -> inside BOTH 30m blackout & 15m exit!
    hub.add_event(
        NewsEvent(
            event_id="cpi_1",
            title="US CPI m/m",
            currency="USD",
            impact="HIGH",
            scheduled_utc=cpi_time.isoformat().replace("+00:00", "Z"),
            source="custom",
        )
    )

    snap = hub.evaluate(now_utc=now)
    assert snap.blackout_currencies == ["USD"]
    assert snap.exit_currencies == ["USD"]
    assert snap.next_high_impact is not None
    assert snap.next_high_impact["event_id"] == "cpi_1"

    # Multi-asset mapping: USD protects EURUSD, XAUUSD, NAS100, BTCUSDT, AAPL — NOT EURGBP
    assert "USD" in hub.affected_currencies_for_symbol("EURUSD", reg)
    assert "USD" in hub.affected_currencies_for_symbol("XAUUSD", reg)
    assert "USD" in hub.affected_currencies_for_symbol("NAS100", reg)
    assert "USD" in hub.affected_currencies_for_symbol("BTCUSDT", reg)
    assert "USD" in hub.affected_currencies_for_symbol("AAPL", reg)
    assert "USD" not in hub.affected_currencies_for_symbol("EURGBP", reg)

    # Risk Governor blocks EURUSD during USD blackout, approves EURGBP
    gov = PortfolioRiskGovernor(registry=reg, policy=RiskPolicyConfig())
    bots = default_bot_fleet()
    acct = AccountState(account_id="T1", venue="mt5_primary")

    v_eurusd = gov.evaluate_order(
        OrderIntent(
            client_order_id="o1",
            bot_id="forex_core",
            venue="mt5_primary",
            canonical_symbol="EURUSD",
            asset_class=AssetClass.FOREX,
            direction=Direction.BUY,
            entry_price=1.0850,
            stop_loss=1.0820,
            take_profit=1.0930,
            requested_risk_pct=0.50,
            current_bid=1.0849,
            current_ask=1.0850,
        ),
        system_mode=SystemMode.RUNNING,
        account=acct,
        positions=[],
        bot_config=bots["forex_core"],
        news_blackout_currencies=snap.blackout_currencies,
    )
    assert not v_eurusd.allowed
    assert v_eurusd.failed_rules[0].rule_id == "NEWS_BLACKOUT_WINDOW"

    v_eurgbp = gov.evaluate_order(
        OrderIntent(
            client_order_id="o2",
            bot_id="forex_core",
            venue="mt5_primary",
            canonical_symbol="EURGBP",
            asset_class=AssetClass.FOREX,
            direction=Direction.BUY,
            entry_price=0.8550,
            stop_loss=0.8520,
            take_profit=0.8630,
            requested_risk_pct=0.50,
            current_bid=0.8549,
            current_ask=0.8550,
        ),
        system_mode=SystemMode.RUNNING,
        account=acct,
        positions=[],
        bot_config=bots["forex_core"],
        news_blackout_currencies=snap.blackout_currencies,
    )
    assert v_eurgbp.allowed

    # 25 minutes after release -> blackout expired cleanly
    snap_after = hub.evaluate(now_utc=cpi_time + timedelta(minutes=25))
    assert snap_after.blackout_currencies == []
    assert snap_after.exit_currencies == []


def test_watchdog_bounded_backoff_and_fail_safe_degradation(tmp_path: Path) -> None:
    cfg_file = tmp_path / "control.cfg"
    cfg_file.write_text("GLOBAL_MODE=RUNNING\n", encoding="utf-8")

    wd = SystemWatchdog(
        config=WatchdogConfig(
            max_recoveries_per_window=3,
            failure_window_seconds=600.0,
            base_backoff_seconds=10.0,
            max_backoff_seconds=60.0,
        ),
        start_mono=1000.0,
    )
    disconnected_acct = AccountState(
        account_id="MT5-OFF",
        venue="mt5_primary",
        connected=False,
        algo_trading_enabled=False,
    )
    attempts: list[list[str]] = []

    def _recover(issues: list[str]) -> str:
        attempts.append(list(issues))
        return "reprobe"

    # Attempt 1 at t=1000 -> DEGRADED, backoff=10s
    s1 = wd.check(
        system_mode=SystemMode.RUNNING,
        account=disconnected_acct,
        active_alerts=[],
        control_file_path=cfg_file,
        recovery_callback=_recover,
        now_mono=1000.0,
    )
    assert s1.state is WatchdogState.DEGRADED
    assert len(attempts) == 1
    assert s1.next_recovery_in_seconds == 10.0

    # At t=1005 (still inside 10s backoff) -> does NOT retry!
    s2 = wd.check(
        system_mode=SystemMode.RUNNING,
        account=disconnected_acct,
        active_alerts=[],
        control_file_path=cfg_file,
        recovery_callback=_recover,
        now_mono=1005.0,
    )
    assert len(attempts) == 1
    assert s2.state is WatchdogState.DEGRADED

    # Attempt 2 at t=1011 -> backoff=20s
    wd.check(
        system_mode=SystemMode.RUNNING,
        account=disconnected_acct,
        active_alerts=[],
        control_file_path=cfg_file,
        recovery_callback=_recover,
        now_mono=1011.0,
    )
    assert len(attempts) == 2

    # Attempt 3 at t=1035 -> hits budget 3/3 -> FAIL_SAFE!
    s3 = wd.check(
        system_mode=SystemMode.RUNNING,
        account=disconnected_acct,
        active_alerts=[],
        control_file_path=cfg_file,
        recovery_callback=_recover,
        now_mono=1035.0,
    )
    assert len(attempts) == 3
    assert s3.state is WatchdogState.FAIL_SAFE
    assert s3.recovery_budget_exhausted is True

    # Operator resets budget and venue reconnects -> HEALTHY!
    wd.reset_budget()
    healthy_acct = AccountState(account_id="MT5-ON", venue="mt5_primary", connected=True)
    s4 = wd.check(
        system_mode=SystemMode.RUNNING,
        account=healthy_acct,
        active_alerts=[],
        control_file_path=cfg_file,
        recovery_callback=_recover,
        now_mono=1040.0,
    )
    assert s4.state is WatchdogState.HEALTHY


def test_alert_dispatcher_dedup_secret_masking_and_external_channels() -> None:
    sent_calls: list[tuple[str, dict[str, Any]]] = []

    def _fake_post(url: str, payload: dict[str, Any], _timeout: float) -> tuple[bool, str]:
        sent_calls.append((url, payload))
        return True, ""

    cfg = NotificationConfig(
        enabled=True,
        dedup_cooldown_seconds=60.0,
        telegram_enabled=True,
        telegram_bot_token="123456:SUPER_SECRET_TOKEN",
        telegram_allowed_chat_ids=["777001"],
        discord_enabled=True,
        discord_webhook_url="https://discord.com/api/webhooks/SECRET",
    )
    # Secret hygiene: masked dict must NEVER contain raw token or webhook URL
    masked = cfg.to_masked_dict()
    assert "SUPER_SECRET_TOKEN" not in str(masked)
    assert "webhooks/SECRET" not in str(masked)
    assert masked["telegram_configured"] is True
    assert masked["discord_configured"] is True

    dispatcher = AlertDispatcher(config=cfg, http_post=_fake_post)

    # First dispatch delivers to in_app + telegram + discord
    r1 = dispatcher.dispatch(
        alert_key="stale:forex_core",
        title="Bot Stale",
        message="Heartbeat aged 45s",
        severity=AlertSeverity.WARNING,
        now_mono=100.0,
    )
    assert len(r1) == 3
    assert all(r.delivered for r in r1)
    assert len(sent_calls) == 2

    # Duplicate inside 60s cooldown is cleanly suppressed (zero HTTP calls!)
    r2 = dispatcher.dispatch(
        alert_key="stale:forex_core",
        title="Bot Stale",
        message="Heartbeat aged 50s",
        severity=AlertSeverity.WARNING,
        now_mono=120.0,
    )
    assert len(r2) == 1
    assert r2[0].suppressed is True
    assert len(sent_calls) == 2

    # Bypass cooldown delivers immediately (e.g. Emergency Flatten)
    r3 = dispatcher.dispatch(
        alert_key="stale:forex_core",
        title="Emergency Flatten",
        message="All positions closed",
        severity=AlertSeverity.CRITICAL,
        bypass_cooldown=True,
        now_mono=125.0,
    )
    assert len(r3) == 3
    assert len(sent_calls) == 4


def test_telegram_gateway_allowlist_security_and_commands(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "tg_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    try:
        sup.update_ops_config(
            {
                "notifications": {
                    "telegram_allowed_chat_ids": ["111222"],
                }
            }
        )

        # 1. Unauthorized chat_id rejected & logged as SECURITY audit event
        unauth = sup.handle_remote_command("/status", chat_id="999999", allow_local_ui=False)
        assert unauth.authorized is False
        assert unauth.ok is False
        sec_events = sup.store.list_audit_events(category="SECURITY", limit=10)
        assert len(sec_events) >= 1

        # 2. Authorized chat_id executes status, pause, setrisk, resume
        st = sup.handle_remote_command("/status", chat_id="111222", allow_local_ui=False)
        assert st.ok is True and "Jervis OS Status" in st.reply_text

        p = sup.handle_remote_command("/pause maintenance", chat_id="111222", allow_local_ui=False)
        assert p.ok is True and sup.kill_switch.mode is SystemMode.PAUSED

        sr = sup.handle_remote_command(
            "/setrisk forex_core 0.35", chat_id="111222", allow_local_ui=False
        )
        assert sr.ok is True and sup.bots["forex_core"].base_risk_pct == 0.35

        res = sup.handle_remote_command("/resume", chat_id="111222", allow_local_ui=False)
        assert res.ok is True and sup.kill_switch.mode is SystemMode.RUNNING

        # 3. Bare /flatten is blocked by two-factor CONFIRM guard
        sup.run_stress_scenario("open_forex_trade")
        assert len(sup.primary_venue.list_positions()) == 1
        bad_flat = sup.handle_remote_command("/flatten", chat_id="111222", allow_local_ui=False)
        assert bad_flat.ok is False
        assert "CONFIRM" in bad_flat.reply_text
        assert len(sup.primary_venue.list_positions()) == 1

        # 4. /flatten CONFIRM liquidates and verifies flat
        ok_flat = sup.handle_remote_command(
            "/flatten CONFIRM mobile panic", chat_id="111222", allow_local_ui=False
        )
        assert ok_flat.ok is True
        assert "VERIFIED FLAT" in ok_flat.reply_text
        assert len(sup.primary_venue.list_positions()) == 0
    finally:
        sup.stop()


def test_phase2_ops_api_and_sandbox_drills_e2e(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "ops_api_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    app = create_app(sup, start_background_loop=False)

    with TestClient(app) as client:
        # 1. Inject imminent USD CPI drill -> blocks EURUSD & publishes NEWS_BLACKOUT_CURRENCIES=USD
        r_news = client.post("/api/sandbox/scenario", json={"scenario": "inject_red_news_now"})
        assert r_news.status_code == 200
        body = r_news.json()
        assert body["verdict"]["action"] == "REJECT"
        assert body["verdict"]["rules"][-1]["rule_id"] == "NEWS_BLACKOUT_WINDOW"

        cfg_resp = client.get("/api/bridge/control-cfg").json()
        assert "NEWS_BLACKOUT_CURRENCIES=USD" in cfg_resp["control_cfg"]
        assert "NEWS_EXIT_CURRENCIES=USD" in cfg_resp["control_cfg"]

        # 2. Custom macro event CRUD via API
        r_add = client.post(
            "/api/ops/news/event",
            json={
                "title": "FOMC Emergency Statement",
                "currency": "EUR",
                "impact": "HIGH",
                "minutes_from_now": 12,
            },
        )
        assert r_add.status_code == 200
        ev_id = r_add.json()["event"]["event_id"]
        assert "EUR" in r_add.json()["state"]["ops"]["news"]["blackout_currencies"]

        r_del = client.delete(f"/api/ops/news/event/{ev_id}")
        assert r_del.status_code == 200

        # 3. Freeze bot heartbeat drill -> Watchdog degrades & raises STALE_HEARTBEAT alert
        r_frz = client.post("/api/sandbox/scenario", json={"scenario": "freeze_bot_heartbeat"})
        assert r_frz.status_code == 200
        assert r_frz.json()["watchdog"]["state"] == "DEGRADED"
        assert any(a["code"] == "STALE_HEARTBEAT" for a in r_frz.json()["state"]["alerts"])

        # Unfreeze & reset watchdog budget
        client.post("/api/sandbox/scenario", json={"scenario": "unfreeze_bots"})
        r_wd_reset = client.post("/api/ops/watchdog/reset")
        assert r_wd_reset.status_code == 200
        assert r_wd_reset.json()["watchdog"]["state"] == "HEALTHY"

        # 4. Test alert dispatch + history + remote command API
        r_alert = client.post("/api/ops/alerts/test", json={"message": "Phase 2 API ping"})
        assert r_alert.status_code == 200
        hist = client.get("/api/ops/alerts/history").json()
        assert hist["count"] >= 1

        r_cmd = client.post("/api/ops/telegram/command", json={"command": "/news"})
        assert r_cmd.status_code == 200
        assert r_cmd.json()["ok"] is True
        assert "Macro News Hub" in r_cmd.json()["reply_text"]

        # 5. Update ops config cleanly
        r_cfg = client.put(
            "/api/ops/config",
            json={
                "news": {"pre_entry_blackout_minutes": 45},
                "watchdog": {"auto_pause_on_fail_safe": False},
            },
        )
        assert r_cfg.status_code == 200
        assert r_cfg.json()["news_config"]["pre_entry_blackout_minutes"] == 45
        assert r_cfg.json()["watchdog_config"]["auto_pause_on_fail_safe"] is False
