"""Deterministic Portfolio Risk Governor sitting above all trading bots.

Every order intent passes synchronously through hard portfolio limits:
  1. Global system mode gate
  2. Global daily loss / weekly loss / peak-or-trailing drawdown circuit breakers
  3. Mandatory stop-loss, valid SL/TP geometry, price collar, and spread collar
  4. Rolling order-rate throttling (anti-runaway-loop protection)
  5. Global, asset-class, per-bot, and per-symbol concurrent position limits
  6. Drawdown risk throttling with hysteresis
  7. Total open portfolio risk cap (with optional clean size scale-down)
  8. Cross-bot currency exposure & correlation cluster caps
"""

from __future__ import annotations

import time
import uuid
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..accounts.manager import PropComplianceReport

from ..config import RiskPolicyConfig
from ..domain.instruments import InstrumentRegistry
from ..domain.models import (
    AccountState,
    AlertSeverity,
    BotControlConfig,
    Direction,
    OrderIntent,
    Position,
    RiskDecisionAction,
    RiskRuleResult,
    RiskVerdict,
    SystemMode,
    utc_now_iso,
)
from .exposure import ExposureAnalyzer, PortfolioExposureSnapshot
from .throttle import DrawdownThrottler, ThrottleState


@dataclass(slots=True)
class PortfolioHealthReport:
    """Continuous portfolio risk evaluation across all open positions and equity limits."""

    healthy: bool
    hard_breach: bool
    breach_reasons: list[str]
    warnings: list[str]
    exposure: PortfolioExposureSnapshot
    throttle: ThrottleState
    daily_loss_pct: float
    weekly_loss_pct: float
    drawdown_pct: float
    orders_last_minute: int
    orders_last_hour: int
    evaluated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "healthy": self.healthy,
            "hard_breach": self.hard_breach,
            "breach_reasons": list(self.breach_reasons),
            "warnings": list(self.warnings),
            "exposure": self.exposure.to_dict(),
            "throttle": self.throttle.to_dict(),
            "daily_loss_pct": round(self.daily_loss_pct, 3),
            "weekly_loss_pct": round(self.weekly_loss_pct, 3),
            "drawdown_pct": round(self.drawdown_pct, 3),
            "orders_last_minute": self.orders_last_minute,
            "orders_last_hour": self.orders_last_hour,
            "evaluated_at": self.evaluated_at,
        }


class PortfolioRiskGovernor:
    """Hard deterministic gatekeeper governing all bots across all asset classes."""

    def __init__(
        self,
        *,
        registry: InstrumentRegistry,
        policy: RiskPolicyConfig,
        throttler: DrawdownThrottler | None = None,
    ) -> None:
        self.registry = registry
        self.policy = policy
        self.exposure_analyzer = ExposureAnalyzer(registry)
        self.throttler = throttler or DrawdownThrottler()
        self._order_timestamps: deque[float] = deque()

    def _prune_rate_window(self, now_ts: float) -> tuple[int, int]:
        cutoff_hour = now_ts - 3600.0
        while self._order_timestamps and self._order_timestamps[0] < cutoff_hour:
            self._order_timestamps.popleft()
        cutoff_min = now_ts - 60.0
        per_min = sum(1 for ts in self._order_timestamps if ts >= cutoff_min)
        per_hour = len(self._order_timestamps)
        return per_min, per_hour

    def record_order_submission(self, now_ts: float | None = None) -> None:
        ts = time.monotonic() if now_ts is None else now_ts
        self._order_timestamps.append(ts)
        self._prune_rate_window(ts)

    def evaluate_portfolio_health(
        self,
        *,
        account: AccountState,
        positions: Sequence[Position],
        now_ts: float | None = None,
    ) -> PortfolioHealthReport:
        """Continuously assess portfolio risk limits even when no order is being submitted."""
        ts = time.monotonic() if now_ts is None else now_ts
        per_min, per_hour = self._prune_rate_window(ts)
        throttle = self.throttler.evaluate(account, self.policy)
        exposure = self.exposure_analyzer.analyze(positions, policy=self.policy)

        breaches: list[str] = []
        warnings: list[str] = []

        # Never trip financial loss/drawdown circuit breakers when broker telemetry is offline/0.0
        if not account.connected or (account.equity <= 0.0 and account.balance <= 0.0):
            warnings.append(
                "Broker telemetry disconnected — financial drawdown/loss halts suspended until MT5 reconnects"
            )
            return PortfolioHealthReport(
                healthy=True,
                hard_breach=False,
                breach_reasons=[],
                warnings=warnings,
                exposure=exposure,
                throttle=throttle,
                daily_loss_pct=0.0,
                weekly_loss_pct=0.0,
                drawdown_pct=0.0,
                orders_last_minute=per_min,
                orders_last_hour=per_hour,
            )

        if account.daily_loss_pct >= self.policy.max_daily_loss_pct:
            breaches.append(
                f"DAILY_LOSS_LIMIT: {account.daily_loss_pct:.2f}% >= {self.policy.max_daily_loss_pct:.2f}%"
            )
        elif account.daily_loss_pct >= self.policy.max_daily_loss_pct * 0.75:
            warnings.append(
                f"Daily loss approaching limit ({account.daily_loss_pct:.2f}% / {self.policy.max_daily_loss_pct:.2f}%)"
            )

        if account.weekly_loss_pct >= self.policy.max_weekly_loss_pct:
            breaches.append(
                f"WEEKLY_LOSS_LIMIT: {account.weekly_loss_pct:.2f}% >= {self.policy.max_weekly_loss_pct:.2f}%"
            )
        elif account.weekly_loss_pct >= self.policy.max_weekly_loss_pct * 0.75:
            warnings.append(
                f"Weekly loss approaching limit ({account.weekly_loss_pct:.2f}% / {self.policy.max_weekly_loss_pct:.2f}%)"
            )

        if throttle.hard_breached:
            breaches.append(
                f"MAX_DRAWDOWN_LIMIT: {throttle.drawdown_pct:.2f}% >= {self.policy.max_drawdown_pct:.2f}%"
            )
        elif throttle.multiplier < 1.0:
            warnings.append(
                f"Drawdown throttle active: {throttle.tier_label} ({throttle.multiplier:.2f}x at {throttle.drawdown_pct:.2f}% DD)"
            )

        if exposure.total_open_risk_pct > self.policy.max_total_open_risk_pct:
            warnings.append(
                f"Open risk ({exposure.total_open_risk_pct:.2f}%) exceeds cap ({self.policy.max_total_open_risk_pct:.2f}%)"
            )

        if exposure.blocked_currencies:
            warnings.append(f"Currency cap reached: {', '.join(exposure.blocked_currencies)}")

        return PortfolioHealthReport(
            healthy=len(breaches) == 0,
            hard_breach=len(breaches) > 0,
            breach_reasons=breaches,
            warnings=warnings,
            exposure=exposure,
            throttle=throttle,
            daily_loss_pct=account.daily_loss_pct,
            weekly_loss_pct=account.weekly_loss_pct,
            drawdown_pct=throttle.drawdown_pct,
            orders_last_minute=per_min,
            orders_last_hour=per_hour,
        )

    def evaluate_order(
        self,
        intent: OrderIntent,
        *,
        system_mode: SystemMode,
        account: AccountState,
        positions: Sequence[Position],
        bot_config: BotControlConfig | None = None,
        fx_rates: dict[str, float] | None = None,
        news_blackout_currencies: Sequence[str] | None = None,
        shadow_demoted: bool = False,
        intelligence_multiplier: float = 1.0,
        stage_multiplier: float = 1.0,
        cautious_ramp: float = 1.0,
        prop_compliance: PropComplianceReport | None = None,
        prop_consistency_paused: bool = False,
        now_ts: float | None = None,
    ) -> RiskVerdict:
        """Synchronously evaluate an OrderIntent against every portfolio risk rule."""
        ts = time.monotonic() if now_ts is None else now_ts
        verdict_id = f"rv_{uuid.uuid4().hex[:12]}"
        rules: list[RiskRuleResult] = []
        spec = self.registry.get(intent.canonical_symbol)

        throttle = self.throttler.evaluate(account, self.policy)
        exposure = self.exposure_analyzer.analyze(positions, policy=self.policy)
        per_min, per_hour = self._prune_rate_window(ts)

        def reject(
            rule_id: str,
            msg: str,
            *,
            severity: AlertSeverity = AlertSeverity.WARNING,
            metric: float | None = None,
            limit: float | None = None,
            trip_halt: bool = False,
        ) -> RiskVerdict:
            rules.append(
                RiskRuleResult(
                    rule_id=rule_id,
                    passed=False,
                    message=msg,
                    severity=severity,
                    metric_value=metric,
                    limit_value=limit,
                )
            )
            return RiskVerdict(
                verdict_id=verdict_id,
                client_order_id=intent.client_order_id,
                bot_id=intent.bot_id,
                canonical_symbol=spec.canonical_symbol,
                action=RiskDecisionAction.REJECT,
                approved_risk_pct=0.0,
                approved_quantity=0.0,
                throttle_multiplier=throttle.multiplier,
                rules=rules,
                summary=msg,
                trip_system_halt=trip_halt,
            )

        # 1. System Mode Gate
        if system_mode is not SystemMode.RUNNING:
            return reject(
                "SYSTEM_MODE_GATE",
                f"System mode is {system_mode.value}; new entries blocked",
                severity=AlertSeverity.CRITICAL
                if system_mode is SystemMode.EMERGENCY_FLATTEN
                else AlertSeverity.WARNING,
            )
        rules.append(RiskRuleResult("SYSTEM_MODE_GATE", True, "System mode RUNNING"))

        # 2. Bot / Symbol / Engine Enablement Gate
        if bot_config is not None:
            if not bot_config.enabled:
                return reject(
                    "BOT_ENABLED", f"Bot '{bot_config.bot_id}' is paused in Control Center"
                )
            if bot_config.symbols and not bot_config.symbols.get(spec.canonical_symbol, True):
                return reject(
                    "SYMBOL_ENABLED",
                    f"Symbol {spec.canonical_symbol} is disabled for bot '{bot_config.bot_id}'",
                )
            if (
                intent.engine_name
                and bot_config.engines
                and not bot_config.engines.get(intent.engine_name, True)
            ):
                return reject(
                    "ENGINE_ENABLED",
                    f"Engine '{intent.engine_name}' is disabled for bot '{bot_config.bot_id}'",
                )
        rules.append(RiskRuleResult("BOT_CONTROL_GATE", True, "Bot, symbol, and engine enabled"))

        # 2B. Centralized Macro News Blackout Gate
        if news_blackout_currencies:
            blocked_set = {c.upper() for c in news_blackout_currencies}
            affected: set[str] = set()
            for leg in spec.exposure_legs:
                if leg.kind == "currency":
                    affected.add(leg.factor.upper())
            if spec.quote_asset in ("USD", "USDT", "USDC"):
                affected.add("USD")
            if spec.base_asset in ("EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD", "USD"):
                affected.add(spec.base_asset)
            overlap = sorted(affected & blocked_set)
            if "ALL" in blocked_set or overlap:
                hit_label = "ALL" if "ALL" in blocked_set else ", ".join(overlap)
                return reject(
                    "NEWS_BLACKOUT_WINDOW",
                    f"High-impact macro news blackout active for {hit_label} (blocks {spec.canonical_symbol})",
                    severity=AlertSeverity.WARNING,
                )
        rules.append(RiskRuleResult("NEWS_BLACKOUT_WINDOW", True, "No active macro news blackout"))

        # 2C. Phase 3 Strategy Shadow Demotion & Regime Routing Gate
        if shadow_demoted:
            return reject(
                "STRATEGY_SHADOW_DEMOTED",
                f"Bot '{intent.bot_id}' is in SHADOW MODE (alpha decay demotion); live entries blocked",
                severity=AlertSeverity.WARNING,
            )
        if stage_multiplier <= 0.0:
            return reject(
                "PROMOTION_STAGE_LOCKED",
                f"Bot '{intent.bot_id}' promotion stage blocks live capital (multiplier 0.00x)",
                severity=AlertSeverity.WARNING,
            )
        if intelligence_multiplier <= 0.0:
            return reject(
                "REGIME_ROUTING_PAUSED",
                f"Bot '{intent.bot_id}' paused by Market Regime Router (multiplier 0.00x)",
                severity=AlertSeverity.WARNING,
            )
        if prop_compliance is not None and prop_compliance.is_prop_account:
            if not prop_compliance.compliant:
                return reject(
                    "PROP_COMPLIANCE_BREACH",
                    f"Prop-Firm rule breach on '{prop_compliance.account_id}': {'; '.join(prop_compliance.breached_rules)}",
                    severity=AlertSeverity.CRITICAL,
                    trip_halt=True,
                )
            if prop_consistency_paused:
                return reject(
                    "PROP_CONSISTENCY_PACE",
                    f"Prop-Firm consistency pacing active on '{prop_compliance.account_id}'; new entries paused until UTC rollover",
                    severity=AlertSeverity.WARNING,
                )
        rules.append(
            RiskRuleResult(
                "INTELLIGENCE_GATE",
                True,
                f"Bot live & intel={intelligence_multiplier:.2f}x stage={stage_multiplier:.2f}x ramp={cautious_ramp:.2f}x",
                metric_value=intelligence_multiplier,
            )
        )

        # 3. Global Daily / Weekly / Drawdown Circuit Breakers
        if account.daily_loss_pct >= self.policy.max_daily_loss_pct:
            return reject(
                "GLOBAL_DAILY_LOSS",
                f"Global daily loss {account.daily_loss_pct:.2f}% reached cap {self.policy.max_daily_loss_pct:.2f}%",
                severity=AlertSeverity.CRITICAL,
                metric=account.daily_loss_pct,
                limit=self.policy.max_daily_loss_pct,
                trip_halt=True,
            )
        if account.weekly_loss_pct >= self.policy.max_weekly_loss_pct:
            return reject(
                "GLOBAL_WEEKLY_LOSS",
                f"Global weekly loss {account.weekly_loss_pct:.2f}% reached cap {self.policy.max_weekly_loss_pct:.2f}%",
                severity=AlertSeverity.CRITICAL,
                metric=account.weekly_loss_pct,
                limit=self.policy.max_weekly_loss_pct,
                trip_halt=True,
            )
        if throttle.hard_breached or throttle.multiplier <= 0.0:
            return reject(
                "GLOBAL_MAX_DRAWDOWN",
                f"Portfolio drawdown {throttle.drawdown_pct:.2f}% breached hard cap {self.policy.max_drawdown_pct:.2f}%",
                severity=AlertSeverity.CRITICAL,
                metric=throttle.drawdown_pct,
                limit=self.policy.max_drawdown_pct,
                trip_halt=True,
            )
        rules.append(
            RiskRuleResult(
                "GLOBAL_LOSS_CIRCUIT_BREAKERS",
                True,
                f"Daily {account.daily_loss_pct:.2f}% / Weekly {account.weekly_loss_pct:.2f}% / DD {throttle.drawdown_pct:.2f}% OK",
                metric_value=throttle.drawdown_pct,
                limit_value=self.policy.max_drawdown_pct,
            )
        )

        # 4. Mandatory Stop-Loss, Valid Geometry, Price Collar & Spread Collar
        if self.policy.require_stop_loss and intent.stop_loss <= 0:
            return reject(
                "MANDATORY_STOP_LOSS",
                "Order rejected: mandatory stop-loss missing (sl <= 0)",
                severity=AlertSeverity.CRITICAL,
            )
        if intent.stop_loss > 0:
            if intent.direction is Direction.BUY and intent.stop_loss >= intent.entry_price:
                return reject(
                    "STOP_LOSS_GEOMETRY",
                    f"BUY stop-loss ({intent.stop_loss}) must be below entry ({intent.entry_price})",
                )
            if intent.direction is Direction.SELL and intent.stop_loss <= intent.entry_price:
                return reject(
                    "STOP_LOSS_GEOMETRY",
                    f"SELL stop-loss ({intent.stop_loss}) must be above entry ({intent.entry_price})",
                )
        if intent.take_profit > 0:
            if intent.direction is Direction.BUY and intent.take_profit <= intent.entry_price:
                return reject(
                    "TAKE_PROFIT_GEOMETRY",
                    f"BUY take-profit ({intent.take_profit}) must be above entry ({intent.entry_price})",
                )
            if intent.direction is Direction.SELL and intent.take_profit >= intent.entry_price:
                return reject(
                    "TAKE_PROFIT_GEOMETRY",
                    f"SELL take-profit ({intent.take_profit}) must be below entry ({intent.entry_price})",
                )

        if intent.current_bid > 0 and intent.current_ask > 0:
            mid = intent.mid_price
            dev_pct = (abs(intent.entry_price - mid) / max(mid, 1e-9)) * 100.0
            if dev_pct > self.policy.max_entry_price_deviation_pct:
                return reject(
                    "FAT_FINGER_PRICE_COLLAR",
                    f"Entry deviates {dev_pct:.3f}% from live mid {mid:.5f} (collar {self.policy.max_entry_price_deviation_pct:.2f}%)",
                    severity=AlertSeverity.CRITICAL,
                    metric=dev_pct,
                    limit=self.policy.max_entry_price_deviation_pct,
                )
            spread_pips = intent.spread_price / max(spec.pip_size, 1e-12)
            max_spread = spec.max_spread_pips * self.policy.max_spread_multiplier
            if spread_pips > max_spread:
                return reject(
                    "SPREAD_COLLAR",
                    f"{spec.canonical_symbol} spread {spread_pips:.2f} pips exceeds max {max_spread:.2f} pips",
                    metric=spread_pips,
                    limit=max_spread,
                )
        rules.append(
            RiskRuleResult("EXECUTION_COLLARS", True, "SL/TP geometry, price collar, and spread OK")
        )

        # 5. Runaway Order-Rate Limit
        if per_min >= self.policy.max_orders_per_minute:
            return reject(
                "RATE_LIMIT_MINUTE",
                f"Order rate {per_min}/min reached cap {self.policy.max_orders_per_minute}/min",
                severity=AlertSeverity.CRITICAL,
                metric=float(per_min),
                limit=float(self.policy.max_orders_per_minute),
            )
        if per_hour >= self.policy.max_orders_per_hour:
            return reject(
                "RATE_LIMIT_HOUR",
                f"Order rate {per_hour}/hr reached cap {self.policy.max_orders_per_hour}/hr",
                metric=float(per_hour),
                limit=float(self.policy.max_orders_per_hour),
            )
        rules.append(
            RiskRuleResult("ORDER_RATE_LIMIT", True, f"Order rate {per_min}/min, {per_hour}/hr OK")
        )

        # 6. Concurrent Position Limits (Global, Asset Class, Bot, Symbol)
        if exposure.total_open_positions >= self.policy.max_global_open_positions:
            return reject(
                "MAX_GLOBAL_POSITIONS",
                f"Global open positions {exposure.total_open_positions} at cap {self.policy.max_global_open_positions}",
                metric=float(exposure.total_open_positions),
                limit=float(self.policy.max_global_open_positions),
            )
        ac_cap = self.policy.max_positions_per_asset_class.get(spec.asset_class.value, 99)
        ac_open = exposure.by_asset_class.get(spec.asset_class.value, 0)
        if ac_open >= ac_cap:
            return reject(
                "MAX_ASSET_CLASS_POSITIONS",
                f"{spec.asset_class.value} positions {ac_open} at cap {ac_cap}",
                metric=float(ac_open),
                limit=float(ac_cap),
            )
        if bot_config is not None:
            bot_open = exposure.by_bot.get(bot_config.bot_id, 0)
            if bot_open >= bot_config.max_open_positions:
                return reject(
                    "MAX_BOT_POSITIONS",
                    f"Bot '{bot_config.bot_id}' open positions {bot_open} at cap {bot_config.max_open_positions}",
                    metric=float(bot_open),
                    limit=float(bot_config.max_open_positions),
                )
        sym_open = exposure.by_symbol.get(spec.canonical_symbol, 0)
        if sym_open >= self.policy.max_positions_per_symbol:
            return reject(
                "MAX_SYMBOL_POSITIONS",
                f"{spec.canonical_symbol} already has {sym_open} open position(s) (cap {self.policy.max_positions_per_symbol})",
                metric=float(sym_open),
                limit=float(self.policy.max_positions_per_symbol),
            )
        rules.append(
            RiskRuleResult(
                "CONCURRENT_POSITION_CAPS", True, "Global/asset/bot/symbol position counts OK"
            )
        )

        # 7. Compute Effective Risk Budget (Base Cap * Drawdown * Intel * Stage * Cautious Ramp)
        base_risk = intent.requested_risk_pct
        if bot_config is not None:
            base_risk = min(base_risk, bot_config.base_risk_pct)
        base_risk = min(base_risk, self.policy.max_single_trade_risk_pct)
        clamped_intel = max(0.0, min(1.35, intelligence_multiplier))
        clamped_stage = max(0.0, min(1.0, stage_multiplier))
        clamped_ramp = max(0.1, min(1.0, cautious_ramp))
        combined_mult = min(throttle.multiplier, clamped_intel) * clamped_stage * clamped_ramp
        throttled_risk = min(base_risk * combined_mult, self.policy.max_single_trade_risk_pct)
        scaled_down = throttled_risk < intent.requested_risk_pct - 1e-6

        rules.append(
            RiskRuleResult(
                "DRAWDOWN_THROTTLE",
                True,
                f"Tier {throttle.tier_label} ({throttle.multiplier:.2f}x) & Intel ({intelligence_multiplier:.2f}x) -> candidate risk {throttled_risk:.3f}%",
                metric_value=throttled_risk,
                limit_value=self.policy.max_single_trade_risk_pct,
            )
        )

        # 8. Total Portfolio Open Risk Cap
        remaining_portfolio_risk = (
            self.policy.max_total_open_risk_pct - exposure.total_open_risk_pct
        )
        if remaining_portfolio_risk <= 1e-6:
            return reject(
                "MAX_TOTAL_OPEN_RISK",
                f"Total open risk {exposure.total_open_risk_pct:.2f}% already at cap {self.policy.max_total_open_risk_pct:.2f}%",
                metric=exposure.total_open_risk_pct,
                limit=self.policy.max_total_open_risk_pct,
            )
        if throttled_risk > remaining_portfolio_risk:
            if not self.policy.allow_risk_scale_down:
                return reject(
                    "MAX_TOTAL_OPEN_RISK",
                    f"Order pushes total open risk to {exposure.total_open_risk_pct + throttled_risk:.2f}% > {self.policy.max_total_open_risk_pct:.2f}%",
                    metric=exposure.total_open_risk_pct + throttled_risk,
                    limit=self.policy.max_total_open_risk_pct,
                )
            throttled_risk = remaining_portfolio_risk
            scaled_down = True
        rules.append(
            RiskRuleResult(
                "TOTAL_OPEN_RISK",
                True,
                f"Projected open risk {exposure.total_open_risk_pct + throttled_risk:.2f}% / {self.policy.max_total_open_risk_pct:.2f}%",
                metric_value=exposure.total_open_risk_pct + throttled_risk,
                limit_value=self.policy.max_total_open_risk_pct,
            )
        )

        # 9. Cross-Bot Currency & Correlation Cluster Caps
        proj_currencies, proj_clusters = self.exposure_analyzer.project_candidate(
            exposure,
            symbol=spec.canonical_symbol,
            direction=intent.direction,
            candidate_risk_pct=throttled_risk,
        )
        for currency, (proj_net, proj_cnt) in proj_currencies.items():
            if proj_cnt > self.policy.max_currency_positions:
                return reject(
                    "MAX_CURRENCY_POSITIONS",
                    f"Cross-bot currency limit: {currency} would have {proj_cnt} positions (cap {self.policy.max_currency_positions})",
                    metric=float(proj_cnt),
                    limit=float(self.policy.max_currency_positions),
                )
            if abs(proj_net) > self.policy.max_currency_net_risk_pct + 1e-6:
                # Check if scaling down fits cleanly, otherwise reject (handles both same-dir & opposite-dir flips!)
                existing_net = (
                    exposure.by_currency[currency].net_risk_pct
                    if currency in exposure.by_currency
                    else 0.0
                )
                delta = proj_net - existing_net
                leg_weight = abs(delta) / max(throttled_risk, 1e-9)
                same_dir = (existing_net == 0.0) or (delta * existing_net > 0)
                if same_dir:
                    headroom = (self.policy.max_currency_net_risk_pct - abs(existing_net)) / max(leg_weight, 1e-9)
                else:
                    headroom = (self.policy.max_currency_net_risk_pct + abs(existing_net)) / max(leg_weight, 1e-9)
                if not self.policy.allow_risk_scale_down or headroom <= 0.05:
                    return reject(
                        "MAX_CURRENCY_NET_RISK",
                        f"Cross-bot {currency} net risk {abs(proj_net):.2f}% exceeds cap {self.policy.max_currency_net_risk_pct:.2f}%",
                        metric=abs(proj_net),
                        limit=self.policy.max_currency_net_risk_pct,
                    )
                throttled_risk = min(throttled_risk, headroom)
                scaled_down = True

        # Re-evaluate clusters after any currency scale-down
        _, proj_clusters = self.exposure_analyzer.project_candidate(
            exposure,
            symbol=spec.canonical_symbol,
            direction=intent.direction,
            candidate_risk_pct=throttled_risk,
        )
        for cluster, proj_cluster_risk in proj_clusters.items():
            if proj_cluster_risk > self.policy.max_cluster_risk_pct + 1e-6:
                existing_cl = exposure.by_cluster.get(cluster, 0.0)
                headroom = self.policy.max_cluster_risk_pct - existing_cl
                if not self.policy.allow_risk_scale_down or headroom <= 0.05:
                    return reject(
                        "MAX_CLUSTER_RISK",
                        f"Correlation cluster '{cluster}' risk {proj_cluster_risk:.2f}% exceeds cap {self.policy.max_cluster_risk_pct:.2f}%",
                        metric=proj_cluster_risk,
                        limit=self.policy.max_cluster_risk_pct,
                    )
                throttled_risk = min(throttled_risk, headroom)
                scaled_down = True

        rules.append(
            RiskRuleResult(
                "CURRENCY_AND_CLUSTER_CAPS",
                True,
                f"Cross-bot currency & cluster exposure within limits ({throttled_risk:.3f}% approved)",
            )
        )

        # 10. Compute Final Approved Quantity
        approved_qty = self.registry.size_for_risk_pct(
            spec.canonical_symbol,
            equity_usd=account.equity,
            risk_pct=throttled_risk,
            entry_price=intent.entry_price,
            stop_loss=intent.stop_loss,
            fx_rates=fx_rates,
        )
        if approved_qty < spec.min_quantity:
            return reject(
                "MIN_LOT_SIZE",
                f"Calculated size {approved_qty} below broker minimum {spec.min_quantity} for {spec.canonical_symbol}",
                metric=approved_qty,
                limit=spec.min_quantity,
            )

        action = RiskDecisionAction.APPROVE_REDUCED if scaled_down else RiskDecisionAction.APPROVE
        summary = (
            f"APPROVED (scaled {intent.requested_risk_pct:.2f}% -> {throttled_risk:.2f}%, qty {approved_qty})"
            if scaled_down
            else f"APPROVED ({throttled_risk:.2f}% risk, qty {approved_qty})"
        )
        return RiskVerdict(
            verdict_id=verdict_id,
            client_order_id=intent.client_order_id,
            bot_id=intent.bot_id,
            canonical_symbol=spec.canonical_symbol,
            action=action,
            approved_risk_pct=throttled_risk,
            approved_quantity=approved_qty,
            throttle_multiplier=throttle.multiplier,
            rules=rules,
            summary=summary,
        )
