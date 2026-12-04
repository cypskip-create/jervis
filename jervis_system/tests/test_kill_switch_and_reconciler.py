"""Tests for Global Kill Switch, Emergency Flatten retries/verification, and Safety Reconciler."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from jervis_os.config import RiskPolicyConfig, default_bot_fleet
from jervis_os.domain.instruments import default_instrument_registry
from jervis_os.domain.models import Direction, SystemMode
from jervis_os.execution.kill_switch import KillSwitchController
from jervis_os.execution.reconciler import SafetyReconciler
from jervis_os.storage.audit_store import AuditStore
from jervis_os.venues.mt5_adapter import MT5VenueAdapter
from jervis_os.venues.simulated import SimulatedVenueAdapter


def test_kill_switch_persistence_and_emergency_flatten_with_retries(tmp_path: Path) -> None:
    store = AuditStore(tmp_path / "audit.db")
    reg = default_instrument_registry()
    venue = SimulatedVenueAdapter(registry=reg, initial_balance=100_000.0)

    # Open 2 positions + 1 pending order
    venue.inject_naked_position(
        canonical_symbol="EURUSD", direction=Direction.BUY, quantity=1.0, bot_id="forex_core"
    )
    venue.inject_naked_position(
        canonical_symbol="XAUUSD", direction=Direction.SELL, quantity=0.5, bot_id="forex_core"
    )
    venue.add_pending_order(
        bot_id="forex_core",
        canonical_symbol="USDJPY",
        direction=Direction.BUY,
        quantity=0.5,
        price=150.0,
        stop_loss=149.5,
        take_profit=151.0,
    )
    # Force first 2 close attempts to fail transiently -> retry engine must recover!
    venue.set_fail_next_closes(2)

    ks = KillSwitchController(store=store)
    report = ks.emergency_flatten(
        {"mt5_primary": venue},
        reason="Test flash crash flatten",
        triggered_by="pytest",
        max_retries=4,
        retry_delay_seconds=0.0,
    )

    assert ks.mode is SystemMode.EMERGENCY_FLATTEN
    assert report.orders_cancelled == 1
    assert report.positions_closed == 2
    assert report.positions_remaining == 0
    assert report.verified_flat is True
    assert len(venue.list_positions()) == 0
    assert len(venue.list_pending_orders()) == 0

    # Restarting controller must preserve EMERGENCY_FLATTEN mode from SQLite!
    ks_reloaded = KillSwitchController(store=store)
    assert ks_reloaded.mode is SystemMode.EMERGENCY_FLATTEN


def test_unarmed_mt5_adapter_refuses_live_close() -> None:
    reg = default_instrument_registry()
    readonly_mt5 = MT5VenueAdapter(registry=reg, armed=False)
    assert readonly_mt5.is_armed is False
    rep = readonly_mt5.close_position("12345")
    assert rep.ok is False
    assert "READ-ONLY" in rep.message


def test_safety_reconciler_detects_missing_sl_orphan_stale_hb_and_config_lag() -> None:
    reg = default_instrument_registry()
    venue = SimulatedVenueAdapter(registry=reg, initial_balance=100_000.0)
    bots = default_bot_fleet()
    policy = RiskPolicyConfig(heartbeat_timeout_seconds=30.0)
    reconciler = SafetyReconciler()

    # Inject a naked position owned by unknown bot
    venue.inject_naked_position(
        canonical_symbol="EURUSD", direction=Direction.BUY, quantity=0.5, bot_id="rogue_manual"
    )

    now = datetime.now(UTC)
    stale_ts = (now - timedelta(seconds=90)).isoformat().replace("+00:00", "Z")
    fresh_ts = now.isoformat().replace("+00:00", "Z")

    heartbeats = {
        "forex_core": {"bot_id": "forex_core", "timestamp": stale_ts, "ack_config_version": 5},
        "forex_scalper": {
            "bot_id": "forex_scalper",
            "timestamp": fresh_ts,
            "ack_config_version": 2,
        },
        "nasdaq_core": {"bot_id": "nasdaq_core", "timestamp": fresh_ts, "ack_config_version": 5},
    }

    alerts = reconciler.reconcile(
        system_mode=SystemMode.RUNNING,
        account=venue.get_account_state(),
        positions=venue.list_positions(),
        bots=bots,
        heartbeats=heartbeats,
        current_config_version=5,
        policy=policy,
        now_utc=now,
    )

    codes = {a.code for a in alerts}
    assert "MISSING_SL" in codes
    assert "ORPHAN_POSITION" in codes
    assert "STALE_HEARTBEAT" in codes
    assert "CONFIG_ACK_LAG" in codes
