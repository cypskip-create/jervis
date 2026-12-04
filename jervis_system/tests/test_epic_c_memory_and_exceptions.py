"""Epic C tests: Hermes FTS5 Episodic Market Memory, Nightly Dreamer, and T0-T3 Exception Router."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from jervis_os.autonomy.dreamer import NightlyDreamer
from jervis_os.config import SystemConfig
from jervis_os.domain.models import (
    AssetClass,
    BridgeIsolationMode,
    ClosedTrade,
    Direction,
    VenueMode,
)
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.memory.episodic_store import EpisodicMemoryStore
from jervis_os.ops.exception_router import ExceptionRouter, ExceptionTier
from jervis_os.ops.notifications import AlertDispatcher, NotificationConfig


def test_fts5_episodic_memory_indexing_search_and_memory_md(tmp_path: Path) -> None:
    mem = EpisodicMemoryStore(tmp_path / "mem.db", memory_md_path=tmp_path / "MEMORY.md")
    t1 = ClosedTrade(
        trade_id="trd_001",
        position_id="pos_001",
        venue="mt5_primary",
        bot_id="forex_core",
        canonical_symbol="EURUSD",
        broker_symbol="EURUSD",
        asset_class=AssetClass.FOREX,
        direction=Direction.BUY,
        quantity=0.5,
        entry_price=1.0800,
        exit_price=1.0860,
        stop_loss=1.0775,
        take_profit=1.0870,
        gross_pnl=300.0,
        commission=0.0,
        swap=0.0,
        net_pnl=300.0,
        risk_usd=125.0,
        r_multiple=2.4,
        mae_r=0.20,
        mfe_r=2.50,
        mfe_capture=0.96,
        regime_at_entry="TRENDING_CLEAN",
        session_tag="London Open",
        engine="h1_donchian",
        mistake_tags=["CLEAN_PLAN_EXECUTION"],
    )
    mem.record_trade_episode(t1, lesson="Strong London breakout follow-through on EURUSD.")
    assert mem.count() == 1

    hits = mem.search("London breakout EURUSD")
    assert len(hits) == 1
    assert hits[0]["canonical_symbol"] == "EURUSD"

    md_path = mem.export_memory_md()
    assert md_path.exists()
    assert "Distilled Market Memory" in md_path.read_text(encoding="utf-8")


def test_nightly_dreamer_mines_givebacks_and_regime_drag(tmp_path: Path) -> None:
    mem = EpisodicMemoryStore(tmp_path / "dream.db", memory_md_path=tmp_path / "MEMORY.md")
    dreamer = NightlyDreamer(memory=mem)
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    trades = [
        {
            "position_id": f"p{i}",
            "bot_id": "forex_scalper",
            "canonical_symbol": "GBPUSD",
            "net_pnl": -120.0,
            "r_multiple": -0.60,
            "mae_r": 0.90,
            "mfe_r": 1.80,
            "mfe_capture": 0.10,
            "slippage_pips": 1.4,
            "regime_at_entry": "RANGING_CHOP",
            "mistake_tags": ["EARLY_GIVEBACK", "HIGH_SLIPPAGE"],
            "close_time": f"{today}T14:0{i}:00Z",
        }
        for i in range(4)
    ]
    rep = dreamer.consolidate_day(
        date_str=today,
        closed_trades=trades,
        autopilot_actions=[],
        allow_llm_enrichment=False,
    )
    assert rep.trades_reviewed == 4
    assert rep.provider == "deterministic"
    assert len(rep.distilled_lessons) >= 3
    # Lessons automatically indexed into FTS5 memory & MEMORY.md
    hits = mem.search("RANGING_CHOP")
    assert len(hits) >= 1
    assert (tmp_path / "MEMORY.md").exists()


def test_exception_router_enforces_t0_t3_escalation_discipline() -> None:
    dispatched: list[dict[str, object]] = []
    notifier = AlertDispatcher(
        config=NotificationConfig(enabled=True),
        on_record=lambda rec: dispatched.append(rec.to_dict()),
    )
    router = ExceptionRouter(notifier=notifier)

    # T0 Silent -> ZERO notifications, ZERO inbox clutter
    assert (
        router.route(
            tier=ExceptionTier.T0_SILENT,
            code="ROUTINE_REBALANCE",
            subject="bandit",
            title="Bandit Update",
            detail="Updated weights smoothly",
        )
        is None
    )
    assert len(dispatched) == 0
    assert router.summary()["open_total"] == 0

    # T1 Digest -> Buffered silently until daily digest flush
    router.route(
        tier=ExceptionTier.T1_DIGEST,
        code="DAILY_AUTO_RESUME",
        subject="system",
        title="Auto Resume",
        detail="Resumed at 0.50x ramp",
    )
    assert len(dispatched) == 0
    assert router.summary()["digest_buffered"] == 1

    # T2 Advisory -> Lands in Inbox silently (zero urgent push)
    adv = router.route(
        tier=ExceptionTier.T2_ADVISORY,
        code="PROMOTED_CANARY",
        subject="forex_core",
        title="Challenger Promoted",
        detail="v2 promoted to MICRO_CANARY",
    )
    assert adv is not None
    assert len(dispatched) == 0
    assert router.summary()["open_advisory_count"] == 1

    # T3 P0 Critical -> Lands in Inbox AND dispatches urgent external alert immediately!
    p0 = router.route(
        tier=ExceptionTier.T3_P0_CRITICAL,
        code="FLATTEN_FAILED",
        subject="mt5_primary",
        title="Flatten Verification Failed",
        detail="1 open position remains after retries",
    )
    assert p0 is not None
    assert len(dispatched) == 1
    assert router.summary()["open_p0_count"] == 1

    # Resolve P0 clears inbox cleanly
    router.resolve(p0.exception_id)
    assert router.summary()["open_p0_count"] == 0

    # Calm Daily Digest flushes T1 buffer into ONE concise message
    dig = router.dispatch_calm_daily_digest(
        date_str="2026-12-04",
        equity=101_250.0,
        daily_pnl=1_250.0,
        open_positions=1,
        dream_narrative="All systems nominal.",
    )
    assert dig["highlights_count"] == 1
    assert len(dispatched) == 2


def test_supervisor_e2e_memory_dreamer_and_exception_inbox(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "epic_c_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    try:
        assert sup.sim_fleet is not None
        assert sup.sim_venue is not None
        # Close a trade -> automatically indexed into FTS5 Episodic Memory
        intent = sup.sim_fleet.build_sample_proposal(
            bot_id="forex_core",
            canonical_symbol="EURUSD",
            direction=Direction.BUY,
            risk_pct=0.45,
        )
        v, rep = sup.submit_order_intent(intent, execute_on_approve=True)
        assert v.allowed and rep is not None and rep.ok
        sup.close_position(rep.position_id, percent=100.0)
        assert sup.memory.count() >= 1
        assert len(sup.search_memory("EURUSD")) >= 1

        # Trigger Daily Rollover -> runs Dreamer + dispatches Calm Daily Digest automatically!
        tomorrow = datetime.now(UTC) + timedelta(days=1)
        sup.autopilot.maybe_run_daily_rollover(now_utc=tomorrow, force=True)
        state = sup.get_dashboard_state()
        assert state["memory"]["last_dream"] is not None
        assert (tmp_path / "epic_c_data" / "MEMORY.md").exists()
    finally:
        sup.stop()
