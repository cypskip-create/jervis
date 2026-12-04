"""Tests for the isolated two-way atomic file bus and Python Bot SDK."""

from __future__ import annotations

from pathlib import Path

from jervis_os.bridge.bot_client import BridgeBotClient
from jervis_os.bridge.file_bus import AtomicFileBus
from jervis_os.bridge.protocol import ControlPacket
from jervis_os.config import default_bot_fleet
from jervis_os.domain.models import (
    AssetClass,
    BridgeIsolationMode,
    ScannerAction,
    SystemMode,
)


def test_atomic_file_bus_isolation_and_round_trip(tmp_path: Path) -> None:
    bridge_dir = tmp_path / "isolated_bridge"
    bus = AtomicFileBus(bridge_dir, isolation_mode=BridgeIsolationMode.ISOLATED_SANDBOX)

    # Strict isolation: must NEVER connect to live MT5 Common dir in default mode
    assert bus.mt5_mirror_dir is None
    assert bus.status_summary()["mt5_mirror_connected"] is False

    bots = default_bot_fleet()
    packet = ControlPacket.build(
        config_version=7,
        global_mode=SystemMode.RUNNING,
        throttle_multiplier=0.75,
        throttle_label="CAUTION",
        blocked_currencies=["USD"],
        blocked_clusters=["USD_DOLLAR_INDEX"],
        bot_configs=bots,
    )
    bus.publish_control(packet)

    # Verify both JSON and MQL5-native flat CFG exist and match
    assert bus.control_json_path.exists()
    assert bus.control_cfg_path.exists()
    cfg_text = bus.control_cfg_path.read_text(encoding="utf-8")
    assert "CONFIG_VERSION=7" in cfg_text
    assert "GLOBAL_MODE=RUNNING" in cfg_text
    assert "THROTTLE_MULTIPLIER=0.750" in cfg_text
    assert "BLOCKED_CURRENCIES=USD" in cfg_text
    assert "BOT.forex_core.EFFECTIVE_RISK_PCT=0.3750" in cfg_text

    # Bot client reads control packet, emits heartbeat with ACK v7, and logs scanner decisions
    client = BridgeBotClient(
        bot_id="forex_core",
        version="v3.02-test",
        asset_class=AssetClass.FOREX,
        bus=bus,
    )
    client.sync_control()
    assert client.last_config_version == 7
    assert client.my_directive()["effective_risk_pct"] == 0.375

    client.emit_heartbeat(status="ACTIVE", open_positions=1, regime_hint="TRENDING")
    client.emit_scanner_decision(
        canonical_symbol="EURUSD",
        engine="h1_donchian",
        action=ScannerAction.SKIP,
        reason_code="H4_ADX_LOW",
        detail="H4 ADX 15.8 < 20.0",
        spread_pips=0.9,
    )

    hbs = bus.poll_heartbeats()
    assert len(hbs) == 1
    assert hbs[0].bot_id == "forex_core"
    assert hbs[0].ack_config_version == 7

    # Offset-based NDJSON polling returns decision once, then empty on second poll
    scans1 = bus.poll_scanner_decisions()
    assert len(scans1) == 1
    assert scans1[0].reason_code == "H4_ADX_LOW"

    scans2 = bus.poll_scanner_decisions()
    assert scans2 == []

    # Appending another event only reads the new line
    client.emit_scanner_decision(
        canonical_symbol="XAUUSD",
        engine="h1_donchian",
        action=ScannerAction.SIGNAL,
        reason_code="DONCHIAN_BREAK",
        detail="Clean breakout A+ 5/5",
        direction="BUY",
        confidence_grade="A+ 5/5",
    )
    scans3 = bus.poll_scanner_decisions()
    assert len(scans3) == 1
    assert scans3[0].canonical_symbol == "XAUUSD"
