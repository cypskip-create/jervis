"""Epic A tests: Zero-Click Autopilot Core, Closed Data Loops, Reflex Protections & Safe Auto-Resume."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from jervis_os.accounts.manager import AccountProfile, AccountType, PropFirmRules
from jervis_os.config import SystemConfig
from jervis_os.domain.models import (
    BridgeIsolationMode,
    Direction,
    HaltReason,
    SystemMode,
    VenueMode,
)
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.lab.promotion import PromotionStage
from jervis_os.ops.news_hub import NewsEvent


def _make_sup(tmp_path: Path) -> JervisSupervisor:
    cfg = SystemConfig(
        data_dir=tmp_path / "epic_a_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
        initial_sandbox_balance=100_000.0,
    )
    return JervisSupervisor(cfg)


def test_closed_trade_auto_ingestion_journal_and_prop_daily_ledger(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        assert sup.sim_fleet is not None
        assert sup.sim_venue is not None
        # Ensure clean starting trade count
        initial_closed = len(sup.store.list_closed_trades())
        initial_outcomes = len(sup.store.list_trade_outcomes(bot_id="forex_core"))

        intent = sup.sim_fleet.build_sample_proposal(
            bot_id="forex_core",
            canonical_symbol="EURUSD",
            direction=Direction.BUY,
            risk_pct=0.50,
            stop_pips=25.0,
            rr_ratio=2.5,
        )
        verdict, rep = sup.submit_order_intent(intent, execute_on_approve=True)
        assert verdict.allowed
        assert rep is not None and rep.ok

        # Advance price favorably then close -> should auto-ingest into closed_trades, journal, outcomes & daily PnL
        bid, _ = sup.sim_venue.get_quote("EURUSD")
        sup.sim_venue.set_quote("EURUSD", mid=bid + 0.0040)
        close_rep = sup.close_position(rep.position_id, percent=100.0)
        assert close_rep.ok

        closed_rows = sup.store.list_closed_trades()
        assert len(closed_rows) == initial_closed + 1
        row = closed_rows[0]
        assert row["position_id"] == rep.position_id
        assert row["net_pnl"] > 0
        assert row["mfe_r"] > 0
        assert row["auto_generated"] is True
        assert row["session_tag"] != ""
        assert row["lessons"] != ""
        assert "CLEAN_PLAN_EXECUTION" in row["mistake_tags"]

        # Drift/Lab trade_outcomes automatically updated
        assert len(sup.store.list_trade_outcomes(bot_id="forex_core")) == initial_outcomes + 1

        # Active primary account daily_realized_history automatically updated
        primary = sup.autopilot.get_active_primary_profile()
        assert primary is not None
        today_key = datetime.now(UTC).strftime("%Y-%m-%d")
        assert primary.daily_realized_history.get(today_key, 0.0) > 0.0
    finally:
        sup.stop()


def test_reflex_naked_sl_auto_attach_and_fallback_close(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        assert sup.sim_venue is not None
        # 1. Inject naked position -> Reflex step(advance_sim=True) auto-attaches emergency SL
        naked = sup.sim_venue.inject_naked_position(
            canonical_symbol="EURUSD", direction=Direction.BUY, quantity=0.50
        )
        assert not naked.has_stop_loss
        sup.step(advance_sim=True)
        live = [p for p in sup.sim_venue.list_positions() if p.position_id == naked.position_id]
        assert len(live) == 1
        assert live[0].has_stop_loss is True
        assert live[0].stop_loss < live[0].entry_price

        # 2. If broker rejects SL modification twice -> Reflex auto-closes naked position
        sup.sim_venue.set_fail_next_modifies(2)
        naked2 = sup.sim_venue.inject_naked_position(
            canonical_symbol="GBPUSD", direction=Direction.SELL, quantity=0.40
        )
        sup.step(advance_sim=True)
        still_open = [
            p for p in sup.sim_venue.list_positions() if p.position_id == naked2.position_id
        ]
        assert len(still_open) == 0
        actions = sup.store.list_autopilot_actions(limit=20)
        assert any(a["action_type"] == "AUTO_ATTACH_SL" for a in actions)
        assert any(a["action_type"] == "AUTO_CLOSE_NAKED_POS" for a in actions)
    finally:
        sup.stop()


def test_reflex_pre_news_auto_exit_exempts_connors(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        assert sup.sim_fleet is not None
        assert sup.sim_venue is not None
        # Open EURUSD trade (exposed to USD news) and NAS100 Connors swing trade (exempt)
        p_fx = sup.sim_fleet.build_sample_proposal(
            bot_id="forex_core",
            canonical_symbol="EURUSD",
            direction=Direction.BUY,
            risk_pct=0.40,
        )
        v1, r1 = sup.submit_order_intent(p_fx, execute_on_approve=True)
        assert v1.allowed and r1 is not None and r1.ok

        p_connors = sup.sim_fleet.build_sample_proposal(
            bot_id="nasdaq_core",
            canonical_symbol="NAS100",
            direction=Direction.BUY,
            risk_pct=0.40,
        )
        p_connors.engine_name = "connors"
        v2, r2 = sup.submit_order_intent(p_connors, execute_on_approve=True)
        assert v2.allowed and r2 is not None and r2.ok

        # Add imminent HIGH-impact USD CPI in 5 minutes (inside 15m pre-exit window)
        imminent_iso = (datetime.now(UTC) + timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
        sup.news_hub.add_event(
            NewsEvent(
                event_id="ev_cpi_test",
                title="US CPI Flash",
                currency="USD",
                impact="HIGH",
                scheduled_utc=imminent_iso,
            )
        )
        sup.step(advance_sim=True)

        open_ids = {p.position_id for p in sup.sim_venue.list_positions()}
        assert r1.position_id not in open_ids  # EURUSD auto-closed ahead of USD news
        assert r2.position_id in open_ids  # Connors swing trade exempted
    finally:
        sup.stop()


def test_daily_halt_auto_resume_vs_constitutional_locks(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        assert sup.sim_venue is not None
        # 1. Daily loss breach trips HALTED_RISK(DAILY_LOSS)
        sup.sim_venue.inject_realized_pnl(-3_000.0)
        sup.step(advance_sim=False)
        assert sup.kill_switch.mode is SystemMode.HALTED_RISK
        assert sup.kill_switch.halt_reason is HaltReason.DAILY_LOSS

        # Next UTC day rollover -> safely auto-resumes at cautious ramp (0.50x)!
        tomorrow = datetime.now(UTC) + timedelta(days=1)
        resumed = sup.autopilot.maybe_run_daily_rollover(now_utc=tomorrow, force=True)
        assert resumed is True
        assert sup.kill_switch.mode is SystemMode.RUNNING
        assert sup.autopilot.cautious_ramp == 0.50

        # Surviving another clean day restores ramp to 1.00x
        day_after = tomorrow + timedelta(days=1)
        sup.autopilot.maybe_run_daily_rollover(now_utc=day_after, force=True)
        assert sup.autopilot.cautious_ramp == 1.00

        # 2. Constitutional Lock: MAX_DRAWDOWN NEVER auto-resumes on rollover!
        sup.kill_switch.halt_risk(
            reason="MAX_DRAWDOWN_LIMIT breached",
            actor="risk_governor",
            halt_reason=HaltReason.MAX_DRAWDOWN,
        )
        sup.autopilot.maybe_run_daily_rollover(now_utc=day_after + timedelta(days=1), force=True)
        assert sup.kill_switch.mode is SystemMode.HALTED_RISK
        assert sup.kill_switch.halt_reason is HaltReason.MAX_DRAWDOWN

        # 3. Constitutional Lock: OPERATOR_KILL NEVER auto-resumes!
        sup.emergency_flatten(reason="Operator test kill", triggered_by="operator")
        sup.autopilot.maybe_run_daily_rollover(now_utc=day_after + timedelta(days=2), force=True)
        assert sup.kill_switch.mode is SystemMode.EMERGENCY_FLATTEN
    finally:
        sup.stop()


def test_watchdog_clean_probe_auto_resume(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        sup.watchdog.config.auto_resume_clean_probes = 3
        sup.kill_switch.pause_all(
            reason="Watchdog FAIL_SAFE auto-pause: transient outage",
            actor="watchdog",
            halt_reason=HaltReason.WATCHDOG_FAIL_SAFE,
        )
        assert sup.kill_switch.mode is SystemMode.PAUSED
        assert sup.kill_switch.halt_reason is HaltReason.WATCHDOG_FAIL_SAFE

        # Run 3 clean steps -> Watchdog reaches clean probe streak & Autopilot auto-resumes
        for _ in range(3):
            sup.step(advance_sim=True)
        sup.autopilot.run_tactical(wd_snap=sup._last_watchdog, now_mono=999999.0, force=True)
        assert sup.kill_switch.mode is SystemMode.RUNNING
    finally:
        sup.stop()


def test_prop_firm_enforcement_and_stage_cap_and_venue_alignment(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        # Venue alignment verified for crypto & equities desks
        assert sup.bots["crypto_desk"].venue == "crypto_binance"
        assert sup.bots["equities_desk"].venue == "equities_alpaca"
        assert sup.bots["crypto_desk"].venue in sup.venues
        assert sup.bots["equities_desk"].venue in sup.venues

        # Promotion stage cap: RESEARCH blocks orders completely
        assert sup.sim_fleet is not None
        sup.promotion_stages["forex_core"] = PromotionStage.RESEARCH
        prop = sup.sim_fleet.build_sample_proposal(
            bot_id="forex_core",
            canonical_symbol="EURUSD",
            direction=Direction.BUY,
            risk_pct=0.50,
        )
        verdict, _ = sup.submit_order_intent(prop, execute_on_approve=False)
        assert verdict.allowed is False
        assert verdict.failed_rules[0].rule_id == "PROMOTION_STAGE_LOCKED"

        # MICRO_LIVE scales approved risk down to 25% of requested
        sup.promotion_stages["forex_core"] = PromotionStage.MICRO_LIVE
        verdict_micro, _ = sup.submit_order_intent(prop, execute_on_approve=False)
        assert verdict_micro.allowed is True
        assert verdict_micro.approved_risk_pct <= 0.13  # 0.50 * 0.25 = 0.125%

        # Active Prop-Firm account breach enforces HALTED_RISK(PROP_FLOOR)
        prop_acct = AccountProfile(
            account_id="prop_live_test",
            display_name="Strict Prop Test",
            account_type=AccountType.PROP_CHALLENGE,
            venue_id="mt5_primary",
            initial_balance=100_000.0,
            enabled=True,
            is_active_primary=True,
            prop_rules=PropFirmRules(daily_loss_limit_pct=4.0, max_drawdown_pct=5.0),
        )
        sup.account_manager.upsert(prop_acct)
        assert sup.sim_venue is not None
        sup.sim_venue.inject_realized_pnl(-5_500.0)
        sup.step(advance_sim=True)
        assert sup.kill_switch.mode is SystemMode.HALTED_RISK
        assert sup.kill_switch.halt_reason is HaltReason.PROP_FLOOR
    finally:
        sup.stop()
