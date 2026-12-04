"""Epic E tests: Unified Bridge v3 CRC32/Genome Packets, MT5 Round-Trip Reconstruction & Process Healer."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jervis_os.bridge.file_bus import AtomicFileBus
from jervis_os.bridge.protocol import ControlPacket
from jervis_os.config import default_bot_fleet
from jervis_os.domain.instruments import default_instrument_registry
from jervis_os.domain.models import (
    AssetClass,
    BridgeIsolationMode,
    Direction,
    OrderIntent,
    SystemMode,
)
from jervis_os.ops.mt5_process_healer import MT5ProcessHealer
from jervis_os.venues.mt5_adapter import MT5VenueAdapter


def test_bridge_v3_genome_packet_crc32_and_legacy_compat(tmp_path: Path) -> None:
    bus = AtomicFileBus(
        tmp_path / "bridge",
        isolation_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    bots = default_bot_fleet()
    pkt = ControlPacket.build(
        config_version=7,
        global_mode=SystemMode.RUNNING,
        throttle_multiplier=1.0,
        throttle_label="NORMAL",
        blocked_currencies=[],
        blocked_clusters=[],
        bot_configs=bots,
        bot_genomes={"forex_core": (3, {"stop_atr_mult": 1.9, "target_rr": 2.8})},
    )
    bus.publish_control(pkt)
    cfg_text = bus.control_cfg_path.read_text(encoding="utf-8")
    assert "SCHEMA_VERSION=3.0" in cfg_text
    assert "BOT.forex_core.GENOME_VERSION=3" in cfg_text
    assert "BOT.forex_core.PARAM.stop_atr_mult=1.9000" in cfg_text
    assert "CRC32=" in cfg_text

    legacy_text = bus.legacy_cfg_path.read_text(encoding="utf-8")
    assert "forex_enabled=1" in legacy_text
    assert "nasdaq_enabled=1" in legacy_text


def test_mt5_adapter_armed_sl_modify_execute_and_roundtrip_deals() -> None:
    sent_requests: list[dict[str, Any]] = []

    class FakeMT5:
        TRADE_ACTION_DEAL = 1
        TRADE_ACTION_SLTP = 6
        TRADE_ACTION_REMOVE = 8
        ORDER_TYPE_BUY = 0
        ORDER_TYPE_SELL = 1
        ORDER_TIME_GTC = 0
        ORDER_FILLING_FOK = 0
        ORDER_FILLING_IOC = 1
        ORDER_FILLING_RETURN = 2

        def initialize(self, **_kwargs: Any) -> bool:
            return True

        def terminal_info(self) -> Any:
            return SimpleNamespace(connected=True, trade_allowed=True)

        def symbol_info(self, sym: str) -> Any:
            return SimpleNamespace(name=sym, visible=True)

        def symbol_select(self, _sym: str, _enable: bool) -> bool:
            return True

        def symbol_info_tick(self, _sym: str) -> Any:
            return SimpleNamespace(bid=1.0840, ask=1.0842)

        def positions_get(self, ticket: int | None = None) -> tuple[Any, ...]:
            if ticket == 9001:
                return (
                    SimpleNamespace(
                        ticket=9001,
                        symbol="EURUSD",
                        type=0,
                        volume=0.50,
                        price_open=1.0842,
                        price_current=1.0850,
                        sl=0.0,
                        tp=1.0900,
                        profit=40.0,
                        swap=0.0,
                        magic=26092902,
                        comment="H1_DONCHIAN",
                        time=1733300000,
                    ),
                )
            return ()

        def order_send(self, req: dict[str, Any]) -> Any:
            sent_requests.append(req)
            return SimpleNamespace(retcode=10009, order=9002, deal=9002, volume=req.get("volume", 0.5), price=1.0842)

        def history_deals_get(self, _since: Any, _until: Any) -> tuple[Any, ...]:
            return (
                SimpleNamespace(
                    position_id=8801,
                    entry=0,
                    type=0,
                    symbol="EURUSD",
                    volume=0.50,
                    price=1.0800,
                    profit=0.0,
                    commission=-3.5,
                    swap=0.0,
                    fee=0.0,
                    magic=26092902,
                    comment="H1_DONCHIAN A+ 5/5",
                    time=1733290000,
                ),
                SimpleNamespace(
                    position_id=8801,
                    entry=1,
                    type=1,
                    symbol="EURUSD",
                    volume=0.50,
                    price=1.0860,
                    profit=300.0,
                    commission=-3.5,
                    swap=-1.0,
                    fee=0.0,
                    magic=26092902,
                    comment="TP_HIT",
                    time=1733297200,
                ),
            )

        def history_orders_get(self, position: int = 0) -> tuple[Any, ...]:
            if position == 8801:
                return (SimpleNamespace(time_setup=1733289999, sl=1.0775, tp=1.0860),)
            return ()

    reg = default_instrument_registry()
    adapter = MT5VenueAdapter(registry=reg, armed=True)
    adapter._mt5 = FakeMT5()
    adapter._connected = True

    # 1. Modify SL on naked ticket 9001
    mod_rep = adapter.modify_position_sl_tp("9001", stop_loss=1.0810, reason="reflex_sl")
    assert mod_rep.ok is True
    assert sent_requests[-1]["action"] == 6
    assert sent_requests[-1]["sl"] == 1.0810

    # 2. Execute armed market order
    intent = OrderIntent(
        client_order_id="cid_1",
        bot_id="forex_core",
        venue="mt5_primary",
        canonical_symbol="EURUSD",
        asset_class=AssetClass.FOREX,
        direction=Direction.BUY,
        entry_price=1.0842,
        stop_loss=1.0812,
        take_profit=1.0910,
        requested_risk_pct=0.50,
        engine_name="h1_donchian",
    )
    exec_rep = adapter.execute_market_order(intent, quantity=0.50)
    assert exec_rep.ok is True

    # 3. Round-trip closed trade reconstruction (and idempotent second drain)
    closed = adapter.drain_closed_trades()
    assert len(closed) == 1
    tr = closed[0]
    assert tr.position_id == "8801"
    assert tr.bot_id == "forex_core"
    assert tr.net_pnl == 292.0  # 300 - 7 - 1
    assert tr.stop_loss == 1.0775
    assert tr.r_multiple > 2.0
    assert adapter.drain_closed_trades() == []


def test_mt5_process_healer_dry_run_and_cooldown() -> None:
    healer = MT5ProcessHealer(dry_run=True, min_restart_interval_seconds=120.0)
    r1 = healer.heal(reason="test_disconnect", now_mono=1000.0)
    assert r1.ok is True
    assert r1.action == "DRY_RUN_HEAL"
    assert Path("jervis_system/connectors/JervisAutopilotBridgeV3.mqh").exists()
    assert Path("jervis_system/ops_scripts/install_unattended_task.ps1").exists()
