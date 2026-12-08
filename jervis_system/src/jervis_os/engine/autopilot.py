"""4-Cadence Zero-Click Autopilot Engine (Reflex, Tactical, Daily Rollover, Weekend Evolution).

Eliminates manual babysitting by automating:
  - Closed round-trip trade auto-ingestion into Analytics, Auto-Journal, Drift Monitor, and Prop-Firm ledger
  - Reflex naked-SL auto-attachment (with broker verification + fallback auto-close)
  - Reflex pre-news auto-exit for exposed intraday positions
  - Live Prop-Firm compliance enforcement (trailing floor, daily cap, consistency pacing, Friday flatten)
  - Typed HaltReason classification + Safe Daily/Weekly Auto-Resume with cautious ramp
  - Watchdog clean-probe auto-resume from transient FAIL_SAFE pauses
  - Enforced promotion stage multipliers + automatic stage graduation
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from ..accounts.manager import AccountProfile, PropComplianceReport
from ..config import AutopilotConfig
from ..domain.models import (
    AccountState,
    AlertSeverity,
    AssetClass,
    AutopilotAction,
    ClosedTrade,
    Direction,
    HaltReason,
    Position,
    SystemMode,
    utc_now_iso,
)
from ..intelligence.drift import TradeOutcome
from ..lab.promotion import PromotionStage, evaluate_promotion
from ..ops.news_hub import NewsHubSnapshot
from ..ops.watchdog import WatchdogSnapshot
from ..risk.governor import PortfolioHealthReport
from ..venues.base import VenueAdapter

if TYPE_CHECKING:
    from .supervisor import JervisSupervisor


def infer_session_tag(iso_timestamp: str) -> str:
    """Classify trading session strictly from UTC timestamp."""
    try:
        dt = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00")).astimezone(UTC)
        h = dt.hour
    except ValueError:
        return "Off-Session"
    if 7 <= h < 12:
        return "London Open"
    if 12 <= h < 16:
        return "London/NY Overlap"
    if 16 <= h < 21:
        return "NY Cash Session"
    if 0 <= h < 7:
        return "Asia Session"
    return "Off-Session"


def infer_mistake_tags(trade: ClosedTrade) -> list[str]:
    """Deterministic AST-style post-trade execution tagging (TradeZella/Edgewonk pattern)."""
    tags: list[str] = []
    if trade.slippage_pips >= 1.2:
        tags.append("HIGH_SLIPPAGE")
    if trade.mfe_r >= 1.5 and trade.r_multiple <= 0.25:
        tags.append("EARLY_GIVEBACK")
    if trade.stop_loss <= 0:
        tags.append("MISSING_INITIAL_SL")
    if trade.regime_at_entry == "HIGH_VOL_SHOCK":
        tags.append("SHOCK_REGIME_ENTRY")
    if trade.close_reason.startswith("PRE_NEWS"):
        tags.append("NEWS_PROTECTED_EXIT")
    if trade.close_reason.startswith("NAKED_"):
        tags.append("NAKED_SL_FALLBACK_CLOSE")
    if not tags:
        tags.append("CLEAN_PLAN_EXECUTION")
    return tags


def classify_hard_breach_reason(breach_reasons: list[str]) -> HaltReason:
    """Classify breach priority: MAX_DRAWDOWN (locked) > WEEKLY_LOSS > DAILY_LOSS."""
    joined = " ".join(breach_reasons).upper()
    if "MAX_DRAWDOWN" in joined or "HARD_FLOOR" in joined:
        return HaltReason.MAX_DRAWDOWN
    if "WEEKLY_LOSS" in joined:
        return HaltReason.WEEKLY_LOSS
    return HaltReason.DAILY_LOSS


@dataclass(slots=True)
class AutopilotStatus:
    """Live glass-box status snapshot for the Observatory top bar and Autopilot tab."""

    enabled: bool
    cautious_ramp: float
    last_reflex_at: str = ""
    last_tactical_at: str = ""
    last_daily_rollover_date: str = ""
    last_weekend_evolution_key: str = ""
    reflex_runs: int = 0
    tactical_runs: int = 0
    daily_rollovers: int = 0
    weekend_evolutions: int = 0
    trades_auto_ingested: int = 0
    naked_sl_auto_protected: int = 0
    pre_news_auto_exits: int = 0
    auto_resumes: int = 0
    prop_consistency_paused: bool = False
    active_exceptions_count: int = 0
    recent_actions: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "cautious_ramp": round(self.cautious_ramp, 2),
            "last_reflex_at": self.last_reflex_at,
            "last_tactical_at": self.last_tactical_at,
            "last_daily_rollover_date": self.last_daily_rollover_date,
            "last_weekend_evolution_key": self.last_weekend_evolution_key,
            "reflex_runs": self.reflex_runs,
            "tactical_runs": self.tactical_runs,
            "daily_rollovers": self.daily_rollovers,
            "weekend_evolutions": self.weekend_evolutions,
            "trades_auto_ingested": self.trades_auto_ingested,
            "naked_sl_auto_protected": self.naked_sl_auto_protected,
            "pre_news_auto_exits": self.pre_news_auto_exits,
            "auto_resumes": self.auto_resumes,
            "prop_consistency_paused": self.prop_consistency_paused,
            "active_exceptions_count": self.active_exceptions_count,
            "recent_actions": list(self.recent_actions),
        }


class AutopilotEngine:
    """Coordinates all four autonomous operational cadences for JervisSupervisor."""

    def __init__(
        self,
        *,
        supervisor: JervisSupervisor,
        config: AutopilotConfig | None = None,
    ) -> None:
        self.supervisor = supervisor
        self.config = config or AutopilotConfig()
        self.cautious_ramp: float = float(
            self.supervisor.store.get_kv("autopilot_cautious_ramp", 1.0)
        )
        self._last_tactical_mono: float = 0.0
        self._last_rollover_date: str = str(
            self.supervisor.store.get_kv(
                "autopilot_last_rollover_date",
                datetime.now(UTC).strftime("%Y-%m-%d"),
            )
        )
        self._last_evolution_week: str = str(
            self.supervisor.store.get_kv("autopilot_last_evolution_week", "")
        )
        self._prop_consistency_paused: bool = False
        self._status = AutopilotStatus(
            enabled=self.config.enabled,
            cautious_ramp=self.cautious_ramp,
            last_daily_rollover_date=self._last_rollover_date,
            last_weekend_evolution_key=self._last_evolution_week,
        )
        # Extensible hooks subscribed to by Epics B & C
        self.on_trade_closed_hooks: list[Callable[[ClosedTrade], None]] = []
        self.on_daily_rollover_hooks: list[Callable[[str], None]] = []
        self.on_weekend_evolution_hooks: list[Callable[[], dict[str, Any]]] = []
        self.on_exception_hook: Callable[[str, str, str, str], None] | None = None

    @property
    def prop_consistency_paused(self) -> bool:
        return self._prop_consistency_paused

    def _record_action(
        self,
        *,
        cadence: str,
        action_type: str,
        subject: str,
        detail: str,
        tier: str = "T0",
        outcome: str = "OK",
    ) -> AutopilotAction:
        act = AutopilotAction(
            action_id=f"ap_{uuid.uuid4().hex[:10]}",
            cadence=cadence,
            action_type=action_type,
            subject=subject,
            detail=detail,
            tier=tier,
            outcome=outcome,
        )
        self.supervisor.store.save_autopilot_action(act)
        if tier in ("T2", "T3") and self.on_exception_hook is not None:
            self.on_exception_hook(tier, action_type, subject, detail)
        return act

    def get_active_primary_profile(self) -> AccountProfile | None:
        profiles = self.supervisor.account_manager.list_profiles()
        for prof in profiles:
            if prof.is_active_primary and prof.enabled:
                return prof
        return profiles[0] if profiles else None

    def effective_stage_multiplier(self, bot_id: str, venue: VenueAdapter) -> float:
        """Enforce promotion stage capital caps (SHADOW=0.0 on live armed venues, MICRO_LIVE=0.25)."""
        if not self.config.auto_enforce_promotion_stages:
            return 1.0
        stage = self.supervisor.promotion_stages.get(bot_id, PromotionStage.SHADOW)
        if stage in (PromotionStage.RESEARCH, PromotionStage.BACKTEST):
            return 0.0
        if stage is PromotionStage.SHADOW:
            # Shadow trades paper freely on simulated venues; strictly blocked on live armed brokers
            return 0.0 if (venue.is_live and venue.is_armed) else 1.0
        if stage is PromotionStage.MICRO_LIVE:
            return 0.25
        return 1.0

    # ------------------------------------------------------------------ Closed-Trade Auto-Ingestion
    def ingest_closed_trades(self) -> list[ClosedTrade]:
        """Drain newly closed round-trip trades from every venue and feed all downstream engines."""
        ingested: list[ClosedTrade] = []
        active_profile = self.get_active_primary_profile()
        for venue in self.supervisor.venues.values():
            for trade in venue.drain_closed_trades():
                if not trade.session_tag:
                    trade.session_tag = infer_session_tag(trade.open_time)
                if not trade.setup_tag:
                    trade.setup_tag = trade.engine or trade.bot_id
                if not trade.mistake_tags:
                    trade.mistake_tags = infer_mistake_tags(trade)

                self.supervisor.store.save_closed_trade(trade)
                # Auto-generate trade journal record (zero manual typing required)
                auto_lesson = self._build_auto_lesson(trade)
                self.supervisor.store.upsert_trade_journal(
                    trade.position_id,
                    grade=trade.confidence_grade or "B",
                    setup_tag=trade.setup_tag,
                    emotion_tag="Disciplined / Automated",
                    session_tag=trade.session_tag,
                    notes=(
                        f"[Auto-Journal] {trade.direction.value} {trade.canonical_symbol} "
                        f"({trade.close_reason}) | R={trade.r_multiple:+.2f} | "
                        f"MAE={trade.mae_r:.2f}R MFE={trade.mfe_r:.2f}R "
                        f"Capture={trade.mfe_capture * 100:.0f}% | Regime={trade.regime_at_entry}"
                    ),
                    lessons=auto_lesson,
                    mistake_tags=trade.mistake_tags,
                    auto_generated=True,
                    reviewed=False,
                )

                # Feed Drift Monitor + Validation Lab via trade_outcomes
                outcome = TradeOutcome(
                    outcome_id=trade.trade_id,
                    bot_id=trade.bot_id,
                    canonical_symbol=trade.canonical_symbol,
                    engine=trade.engine or "default",
                    r_multiple=trade.r_multiple,
                    net_pnl_usd=trade.net_pnl,
                    slippage_pips=trade.slippage_pips,
                    is_shadow=trade.is_shadow,
                    closed_at=trade.close_time,
                )
                self.supervisor.store.save_trade_outcome(outcome.to_dict())

                # Auto-record daily realized PnL into active AccountProfile (Prop-Firm consistency)
                if not trade.is_shadow and active_profile is not None:
                    day_key = trade.close_time[:10] if len(trade.close_time) >= 10 else datetime.now(UTC).strftime("%Y-%m-%d")
                    self.supervisor.account_manager.record_daily_pnl(
                        active_profile.account_id, day_key, trade.net_pnl
                    )
                    self.supervisor.store.set_kv(
                        "account_profiles", self.supervisor.account_manager.export_dict()
                    )

                self._status.trades_auto_ingested += 1
                self._record_action(
                    cadence="REFLEX",
                    action_type="AUTO_INGEST_TRADE",
                    subject=f"{trade.bot_id}:{trade.canonical_symbol}",
                    detail=(
                        f"Auto-journaled closed trade {trade.position_id}: "
                        f"{trade.net_pnl:+.2f} USD ({trade.r_multiple:+.2f}R, "
                        f"MAE={trade.mae_r:.2f}R, MFE={trade.mfe_r:.2f}R)"
                    ),
                    tier="T0",
                )
                for hook in self.on_trade_closed_hooks:
                    try:
                        hook(trade)
                    except Exception:
                        pass
                ingested.append(trade)
        return ingested

    @staticmethod
    def _build_auto_lesson(trade: ClosedTrade) -> str:
        if "EARLY_GIVEBACK" in trade.mistake_tags:
            return (
                f"Reached +{trade.mfe_r:.2f}R MFE before closing at {trade.r_multiple:+.2f}R; "
                "review Profit-Lock / Chandelier trail trigger for this regime."
            )
        if "HIGH_SLIPPAGE" in trade.mistake_tags:
            return (
                f"Elevated execution slippage ({trade.slippage_pips:.2f} pips); "
                "monitor spread collar during this session."
            )
        if trade.r_multiple >= 1.5:
            return (
                f"Strong follow-through (+{trade.r_multiple:.2f}R) in {trade.regime_at_entry} "
                f"during {trade.session_tag}; reinforces current playbook."
            )
        if trade.r_multiple < 0:
            return (
                f"Controlled stop loss ({trade.r_multiple:+.2f}R, MAE={trade.mae_r:.2f}R) "
                f"within risk cap during {trade.regime_at_entry}."
            )
        return "Execution matched automated playbook rules."

    # ------------------------------------------------------------------ Cadence 1: Reflex Loop
    def run_reflex(
        self,
        *,
        account: AccountState,
        positions: list[Position],
        health: PortfolioHealthReport,
        news_snap: NewsHubSnapshot,
        execute_protections: bool = True,
    ) -> PropComplianceReport | None:
        """Execute deterministic sub-second safety reflexes (SL attach, news exit, prop guard)."""
        self._status.enabled = self.config.enabled
        self._status.cautious_ramp = self.cautious_ramp
        self._status.reflex_runs += 1
        self._status.last_reflex_at = utc_now_iso()

        # 1. Always auto-ingest closed round-trip trades into Drift/Lab/Journal/Prop ledger
        self.ingest_closed_trades()

        # 2. Evaluate active account Prop-Firm compliance
        active_profile = self.get_active_primary_profile()
        prop_report: PropComplianceReport | None = None
        self._prop_consistency_paused = False
        if active_profile is not None:
            prop_report = self.supervisor.account_manager.evaluate_compliance(
                active_profile, account
            )
            if (
                self.config.enabled
                and self.config.auto_enforce_prop_rules
                and prop_report.is_prop_account
                and active_profile.prop_rules is not None
            ):
                rules = active_profile.prop_rules
                # Consistency pacing check: pause new entries if today's realized+floating hits 85% of best-day cap
                if rules.consistency_rule_enabled and rules.profit_target_pct > 0:
                    target_usd = active_profile.initial_balance * (rules.profit_target_pct / 100.0)
                    max_single_day_usd = target_usd * (rules.max_best_day_share_pct / 100.0)
                    today_pnl = account.daily_total_pnl
                    if (
                        max_single_day_usd > 0
                        and today_pnl >= max_single_day_usd * self.config.prop_consistency_pause_ratio
                    ):
                        self._prop_consistency_paused = True

        if not self.config.enabled or not execute_protections:
            self._status.prop_consistency_paused = self._prop_consistency_paused
            return prop_report

        # 3. Reflex Naked Position (MISSING_SL) Auto-Protection
        if self.config.auto_protect_naked_sl:
            now_utc_ref = datetime.now(UTC)
            for pos in list(positions):
                if pos.has_stop_loss:
                    continue
                venue = self.supervisor.venues.get(pos.venue)
                if venue is None or not venue.is_armed:
                    continue
                # On live venues, give freshly opened positions a 5s grace window for 2-step EA SL attachment
                if self.supervisor.sim_venue is None and pos.open_time:
                    try:
                        op_dt = datetime.fromisoformat(pos.open_time.replace("Z", "+00:00"))
                        if (now_utc_ref - op_dt).total_seconds() < 5.0:
                            continue
                    except ValueError:
                        pass
                emergency_sl = self._compute_emergency_sl(pos, account)
                attached = False
                last_err = ""
                for _attempt in range(2):
                    rep = venue.modify_position_sl_tp(
                        pos.position_id,
                        stop_loss=emergency_sl,
                        reason="autopilot:reflex_naked_sl",
                    )
                    if rep.ok:
                        live_after = [
                            p for p in venue.list_positions() if p.position_id == pos.position_id
                        ]
                        if live_after and live_after[0].has_stop_loss:
                            attached = True
                            break
                    last_err = rep.message

                if attached:
                    self._status.naked_sl_auto_protected += 1
                    self._record_action(
                        cadence="REFLEX",
                        action_type="AUTO_ATTACH_SL",
                        subject=pos.position_id,
                        detail=(
                            f"Auto-attached emergency SL={emergency_sl} on naked "
                            f"{pos.direction.value} {pos.canonical_symbol}"
                        ),
                        tier="T2",
                    )
                elif self.config.auto_close_naked_on_reject:
                    # Never market-liquidate if SL modify only failed because MT5 Algo/API is disabled or venue lacks SL modify
                    err_low = last_err.lower()
                    if any(
                        tok in err_low
                        for tok in ("tradeapi_disabled", "trade_allowed=false", "not implemented", "not supported", "market closed")
                    ):
                        continue
                    close_rep = venue.close_position(
                        pos.position_id,
                        percent=100.0,
                        reason="NAKED_SL_REJECTED_AUTO_CLOSE",
                    )
                    if close_rep.ok:
                        self._record_action(
                            cadence="REFLEX",
                            action_type="AUTO_CLOSE_NAKED_POS",
                            subject=pos.position_id,
                            detail=(
                                f"SL attach rejected ({last_err}); auto-closed naked "
                                f"{pos.canonical_symbol} to protect capital"
                            ),
                            tier="T2",
                        )
                    else:
                        self._record_action(
                            cadence="REFLEX",
                            action_type="NAKED_SL_CRITICAL_FAIL",
                            subject=pos.position_id,
                            detail=(
                                f"P0: Failed BOTH SL attach ({last_err}) AND fallback close "
                                f"({close_rep.message}) on {pos.canonical_symbol}"
                            ),
                            tier="T3",
                            outcome="FAILED",
                        )
                        self.supervisor.notifier.dispatch(
                            alert_key=f"p0_naked_fail:{pos.position_id}",
                            title="P0 CRITICAL: Naked Position Unprotectable",
                            message=(
                                f"Broker rejected both emergency SL and close on "
                                f"{pos.canonical_symbol} ({pos.position_id}). Manual intervention required."
                            ),
                            severity=AlertSeverity.CRITICAL,
                            bypass_cooldown=True,
                        )

        # 4. Reflex Pre-News Auto-Exit for Exposed Intraday Positions
        if self.config.auto_exit_pre_news and news_snap.exit_currencies:
            exit_cur_set = {c.upper() for c in news_snap.exit_currencies}
            for pos in list(self.supervisor._all_open_positions()):
                # Exempt multi-day swing strategies (Connors) and manual user trades
                eng_low = (pos.engine or "").lower()
                if "connors" in eng_low or pos.bot_id in ("manual", "manual_unregistered"):
                    continue
                if self.supervisor.sim_venue is None and pos.bot_id == "forex_core":
                    # Live JervisMultiMarketEA manages its own H1 news guard natively
                    continue
                venue = self.supervisor.venues.get(pos.venue)
                if venue is None or not venue.is_armed:
                    continue
                spec = self.supervisor.registry.get(pos.canonical_symbol)
                pos_currencies = {
                    leg.factor.upper() for leg in spec.exposure_legs if leg.kind == "currency"
                }
                if spec.quote_asset in ("USD", "USDT", "USDC"):
                    pos_currencies.add("USD")
                if "ALL" in exit_cur_set or (pos_currencies & exit_cur_set):
                    rep = venue.close_position(
                        pos.position_id,
                        percent=100.0,
                        reason=f"PRE_NEWS_EXIT:{','.join(sorted(pos_currencies & exit_cur_set) or ['ALL'])}",
                    )
                    if rep.ok:
                        self._status.pre_news_auto_exits += 1
                        self._record_action(
                            cadence="REFLEX",
                            action_type="AUTO_PRE_NEWS_EXIT",
                            subject=pos.position_id,
                            detail=(
                                f"Auto-closed {pos.canonical_symbol} ahead of HIGH-impact "
                                f"{','.join(sorted(exit_cur_set))} news"
                            ),
                            tier="T0",
                        )

        # 5. Live Prop-Firm Hard Breach & Weekend Flatten Enforcement
        if (
            self.config.auto_enforce_prop_rules
            and prop_report is not None
            and prop_report.is_prop_account
            and active_profile is not None
            and active_profile.prop_rules is not None
        ):
            if not prop_report.compliant:
                reason = f"Prop-Firm Breach ({active_profile.account_id}): {'; '.join(prop_report.breached_rules)}"
                is_floor = any("MAX_DD" in r for r in prop_report.breached_rules)
                halt_reason = HaltReason.PROP_FLOOR if is_floor else HaltReason.DAILY_LOSS
                should_escalate = (
                    self.supervisor.kill_switch.mode is SystemMode.RUNNING
                    or (
                        is_floor
                        and self.supervisor.kill_switch.halt_reason
                        not in (HaltReason.PROP_FLOOR, HaltReason.MAX_DRAWDOWN, HaltReason.OPERATOR_KILL)
                    )
                )
                if should_escalate:
                    self.supervisor.kill_switch.halt_risk(
                        reason=reason,
                        actor="prop_guard",
                        halt_reason=halt_reason,
                    )
                    live_pos = self.supervisor._all_open_positions()
                    if live_pos:
                        self.supervisor.kill_switch.emergency_flatten(
                            self.supervisor.venues,
                            reason=f"Prop-Firm Auto-Flatten: {reason}",
                            triggered_by="prop_guard",
                            post_mode=SystemMode.HALTED_RISK,
                            halt_reason=halt_reason,
                        )
                    self._record_action(
                        cadence="REFLEX",
                        action_type="PROP_BREACH_ENFORCED",
                        subject=active_profile.account_id,
                        detail=reason,
                        tier="T3" if is_floor else "T2",
                    )

            # Friday pre-weekend flatten if weekend holding prohibited
            now_utc = datetime.now(UTC)
            if (
                not active_profile.prop_rules.weekend_holding_allowed
                and now_utc.weekday() == 4
                and (now_utc.hour > 20 or (now_utc.hour == 20 and now_utc.minute >= 30))
            ):
                open_pos = self.supervisor._all_open_positions()
                for pos in open_pos:
                    venue = self.supervisor.venues.get(pos.venue)
                    if venue is not None and venue.is_armed:
                        rep = venue.close_position(
                            pos.position_id,
                            percent=100.0,
                            reason="PROP_WEEKEND_FLATTEN",
                        )
                        if rep.ok:
                            self._record_action(
                                cadence="REFLEX",
                                action_type="PROP_WEEKEND_FLATTEN",
                                subject=pos.position_id,
                                detail=f"Closed {pos.canonical_symbol} before weekend cutoff (prop rule)",
                                tier="T0",
                            )

        self._status.prop_consistency_paused = self._prop_consistency_paused
        # Drain any trades closed by our reflex actions immediately
        self.ingest_closed_trades()
        return prop_report

    def _compute_emergency_sl(self, pos: Position, account: AccountState) -> float:
        spec = self.supervisor.registry.get(pos.canonical_symbol)
        if spec.asset_class is AssetClass.FOREX:
            sl_dist = self.config.naked_sl_emergency_pips_fx * spec.pip_size
        else:
            sl_dist = pos.current_price * (self.config.naked_sl_emergency_pct_non_fx / 100.0)
        # Also clamp to max single-trade risk cap if quantity is large
        rates = self.supervisor.primary_venue.get_fx_rates()
        pip_val = self.supervisor.registry.pip_value_usd_per_unit(
            pos.canonical_symbol, mark_price=pos.current_price, fx_rates=rates
        )
        max_risk_usd = max(account.equity, 1000.0) * (
            self.supervisor.policy.max_single_trade_risk_pct / 100.0
        )
        if pip_val > 1e-9 and pos.quantity > 1e-9:
            max_pips = max_risk_usd / (pip_val * pos.quantity)
            sl_dist = min(sl_dist, max(5.0 * spec.pip_size, max_pips * spec.pip_size))
        ref_price = pos.current_price if pos.current_price > 0 else pos.entry_price
        if pos.direction is Direction.BUY:
            return round(max(spec.pip_size, ref_price - sl_dist), spec.digits)
        return round(ref_price + sl_dist, spec.digits)

    # ------------------------------------------------------------------ Cadence 2: Tactical Loop
    def run_tactical(
        self,
        *,
        wd_snap: WatchdogSnapshot | None,
        now_mono: float,
        force: bool = False,
    ) -> None:
        """Periodic tactical autonomy: Watchdog auto-resume, stage auto-graduation."""
        if not self.config.enabled:
            return
        if not force and (now_mono - self._last_tactical_mono) < max(
            1.0, self.config.tactical_interval_seconds
        ):
            return
        self._last_tactical_mono = now_mono
        self._status.tactical_runs += 1
        self._status.last_tactical_at = utc_now_iso()

        # 1. Watchdog Clean-Probe Auto-Resume
        if (
            wd_snap is not None
            and wd_snap.ready_for_auto_resume
            and self.supervisor.kill_switch.can_auto_resume(watchdog_clean=True)
        ):
            self.supervisor.kill_switch.resume(
                reason=(
                    f"Autopilot auto-resumed after {wd_snap.clean_probes_streak} consecutive "
                    "clean Watchdog health probes"
                ),
                actor="autopilot",
            )
            self._status.auto_resumes += 1
            self._record_action(
                cadence="TACTICAL",
                action_type="AUTO_RESUME_WATCHDOG",
                subject="system",
                detail=f"Auto-resumed RUNNING after {wd_snap.clean_probes_streak} clean health probes",
                tier="T2",
            )

        # 2. Automatic Promotion Stage Graduation (when quantitative gates pass)
        if self.config.auto_enforce_promotion_stages:
            self._evaluate_auto_graduations()

    def _evaluate_auto_graduations(self) -> None:
        for bot_id, stage in list(self.supervisor.promotion_stages.items()):
            if stage in (PromotionStage.RESEARCH, PromotionStage.BACKTEST, PromotionStage.FULL_LIVE):
                continue
            if stage is PromotionStage.MICRO_LIVE and not self.config.auto_promote_full_live:
                continue
            drift_rep = self.supervisor._last_drifts.get(bot_id)
            shadow_demoted = drift_rep.shadow_mode if drift_rep is not None else False
            if shadow_demoted:
                continue
            raw = self.supervisor.store.list_trade_outcomes(bot_id=bot_id, limit=500)
            r_list = [float(o["r_multiple"]) for o in raw]
            if len(r_list) < 20:
                continue
            mc = self.supervisor.mc_simulator.simulate(r_list, bot_id=bot_id)
            wf = self.supervisor.wf_validator.evaluate(r_list, bot_id=bot_id)
            exp_r = sum(r_list) / len(r_list)
            gross_win = sum(r for r in r_list if r > 0)
            gross_loss = abs(sum(r for r in r_list if r < 0))
            pf = (gross_win / gross_loss) if gross_loss > 1e-6 else (9.9 if gross_win > 0 else 0.0)
            promo = evaluate_promotion(
                bot_id=bot_id,
                current_stage=stage,
                monte_carlo=mc,
                walk_forward=wf,
                rolling_expectancy_r=exp_r,
                rolling_profit_factor=pf,
                shadow_demoted=shadow_demoted,
                max_dd_limit_pct=self.supervisor.policy.max_drawdown_pct,
            )
            if promo.eligible_for_promotion and promo.next_stage is not None:
                prev = stage
                self.supervisor.promotion_stages[bot_id] = promo.next_stage
                self.supervisor.store.set_kv(
                    "promotion_stages",
                    {k: v.value for k, v in self.supervisor.promotion_stages.items()},
                )
                self._record_action(
                    cadence="TACTICAL",
                    action_type="AUTO_GRADUATE_STAGE",
                    subject=bot_id,
                    detail=(
                        f"Auto-graduated {bot_id}: {prev.value} -> {promo.next_stage.value} "
                        f"(WFE={wf.wfe_pct:.1f}%, P95 DD={mc.max_dd_pct_p95:.1f}%)"
                    ),
                    tier="T2",
                )

    # ------------------------------------------------------------------ Cadence 3: Daily Rollover
    def maybe_run_daily_rollover(self, *, now_utc: datetime | None = None, force: bool = False) -> bool:
        """Detect UTC midnight rollover: reset daily loss, auto-resume safe halts, trigger Dreamer."""
        if not self.config.enabled:
            return False
        now = now_utc or datetime.now(UTC)
        rollover_hour = max(0, min(23, int(self.config.daily_rollover_hour_utc)))
        if not force and now.hour < rollover_hour:
            return False
        today_str = now.strftime("%Y-%m-%d")
        if not force and today_str == self._last_rollover_date:
            return False

        prev_date = self._last_rollover_date
        self._last_rollover_date = today_str
        self.supervisor.store.set_kv("autopilot_last_rollover_date", today_str)
        self._status.last_daily_rollover_date = today_str
        self._status.daily_rollovers += 1
        is_monday = now.weekday() == 0

        # 1. Reset simulated venue day/week counters on rollover
        if self.supervisor.sim_venue is not None:
            if is_monday:
                self.supervisor.sim_venue.rollover_week()
            else:
                self.supervisor.sim_venue.rollover_day()

        # 2. Refresh account state after rollover
        account = self.supervisor.primary_venue.get_account_state()
        self._prop_consistency_paused = False

        # 3. Safe Auto-Resume for DAILY_LOSS / PROP_CONSISTENCY / Monday WEEKLY_LOSS
        #    Constitutional Lock: NEVER auto-resumes OPERATOR_KILL, OPERATOR_PAUSE, MAX_DRAWDOWN, PROP_FLOOR
        ks = self.supervisor.kill_switch
        can_resume = ks.can_auto_resume(
            for_day_rollover=self.config.auto_resume_daily_halt,
            for_week_rollover=(is_monday and self.config.auto_resume_weekly_halt),
        )
        if can_resume:
            acct_ok = account.connected and account.equity > 0.0
            daily_safe = account.daily_loss_pct < self.supervisor.policy.max_daily_loss_pct
            weekly_safe = account.weekly_loss_pct < self.supervisor.policy.max_weekly_loss_pct
            th_dd = self.supervisor.throttler.evaluate(account, self.supervisor.policy).drawdown_pct
            dd_safe = max(account.drawdown_pct, th_dd) < self.supervisor.policy.max_drawdown_pct
            if acct_ok and daily_safe and weekly_safe and dd_safe:
                prev_reason = ks.halt_reason.value
                self.cautious_ramp = max(0.25, min(1.0, self.config.auto_resume_cautious_ramp))
                self.supervisor.store.set_kv("autopilot_cautious_ramp", self.cautious_ramp)
                ks.resume(
                    reason=(
                        f"Autopilot UTC rollover auto-resume from {prev_reason} "
                        f"(cautious ramp {self.cautious_ramp:.2f}x)"
                    ),
                    actor="autopilot",
                )
                self._status.auto_resumes += 1
                self._record_action(
                    cadence="DAILY_ROLLOVER",
                    action_type="AUTO_RESUME_ROLLOVER",
                    subject="system",
                    detail=(
                        f"New UTC day {today_str}: auto-resumed from {prev_reason} at "
                        f"{self.cautious_ramp:.2f}x cautious risk ramp"
                    ),
                    tier="T1",
                )
        elif ks.mode is SystemMode.RUNNING and self.cautious_ramp < 1.0:
            # Survived a full clean trading day -> restore 1.00x ramp automatically
            self.cautious_ramp = 1.0
            self.supervisor.store.set_kv("autopilot_cautious_ramp", 1.0)
            self._record_action(
                cadence="DAILY_ROLLOVER",
                action_type="RESTORE_FULL_RAMP",
                subject="system",
                detail="Clean trading day completed; restored risk ramp to 1.00x",
                tier="T0",
            )

        # 4. Auto-generate Daily Period Journal entry for previous day
        day_trades = [
            t
            for t in self.supervisor.store.list_closed_trades(limit=500)
            if str(t.get("close_time", "")).startswith(prev_date)
        ]
        net_day = sum(float(t["net_pnl"]) for t in day_trades)
        wins = sum(1 for t in day_trades if float(t["net_pnl"]) > 0)
        self.supervisor.store.upsert_period_journal(
            "daily",
            prev_date,
            mood="Disciplined" if net_day >= 0 else "Defensive",
            plan_followed=True,
            notes=(
                f"[Auto-Rollover] {len(day_trades)} trades ({wins}W) | "
                f"Net {net_day:+.2f} USD | Mode={ks.mode.value} | Ramp={self.cautious_ramp:.2f}x"
            ),
            auto_generated=True,
        )

        # 5. Notify subscribed Daily Rollover hooks (Epic C Dreamer & Calm Digest)
        for hook in self.on_daily_rollover_hooks:
            try:
                hook(prev_date)
            except Exception:
                pass
        return True

    # ------------------------------------------------------------------ Cadence 4: Weekend Evolution
    def maybe_run_weekend_evolution(
        self, *, now_utc: datetime | None = None, force: bool = False
    ) -> dict[str, Any] | None:
        """Trigger Saturday UTC self-optimization & Champion-Challenger tournament."""
        if not self.config.enabled:
            return None
        now = now_utc or datetime.now(UTC)
        iso_year, iso_week, _ = now.isocalendar()
        week_key = f"{iso_year}-W{iso_week:02d}"
        if not force:
            if now.weekday() != self.config.weekend_evolution_day_utc:
                return None
            if week_key == self._last_evolution_week:
                return None

        self._last_evolution_week = week_key
        self.supervisor.store.set_kv("autopilot_last_evolution_week", week_key)
        self._status.last_weekend_evolution_key = week_key
        self._status.weekend_evolutions += 1

        results: dict[str, Any] = {"week": week_key, "runs": []}
        for hook in self.on_weekend_evolution_hooks:
            try:
                results["runs"].append(hook())
            except Exception as exc:
                results["runs"].append({"error": str(exc)})
        self._record_action(
            cadence="WEEKEND_EVOLUTION",
            action_type="WEEKEND_EVOLUTION_CYCLE",
            subject=week_key,
            detail=f"Completed autonomous weekend evolution cycle ({len(results['runs'])} modules)",
            tier="T1",
        )
        return results

    def status_snapshot(self) -> AutopilotStatus:
        self._status.enabled = self.config.enabled
        self._status.cautious_ramp = self.cautious_ramp
        self._status.prop_consistency_paused = self._prop_consistency_paused
        self._status.recent_actions = self.supervisor.store.list_autopilot_actions(limit=25)
        self._status.active_exceptions_count = sum(
            1 for a in self._status.recent_actions if a.get("tier") in ("T2", "T3")
        )
        return self._status
