"""Strategy Alpha Decay & Drift Monitor (Downward CUSUM + Rolling Expectancy + Shadow Mode).

Continuously tracks realized R-multiples, Profit Factor, and execution slippage per bot.
When statistical alpha decay breaches thresholds, scales allocation down or auto-demotes the
bot into Shadow Mode (`0.00x` live capital) until edge recovers or operator promotes it back.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ..domain.models import utc_now_iso


class DriftStatus(StrEnum):
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    HEALTHY = "HEALTHY"
    WATCH = "WATCH"
    DECAYING = "DECAYING"
    SHADOW_DEMOTED = "SHADOW_DEMOTED"


@dataclass(slots=True)
class DriftConfig:
    enabled: bool = True
    window_size: int = 25
    min_trades_required: int = 6
    baseline_expectancy_r: float = 0.25
    cusum_allowance_k: float = 0.15
    cusum_warn_h: float = 2.0
    cusum_decay_h: float = 3.2
    cusum_demote_h: float = 4.6
    min_profit_factor: float = 1.15
    max_avg_slippage_pips: float = 2.0
    auto_throttle_on_decay: bool = True
    auto_demote_on_decay: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "window_size": self.window_size,
            "min_trades_required": self.min_trades_required,
            "baseline_expectancy_r": self.baseline_expectancy_r,
            "cusum_allowance_k": self.cusum_allowance_k,
            "cusum_warn_h": self.cusum_warn_h,
            "cusum_decay_h": self.cusum_decay_h,
            "cusum_demote_h": self.cusum_demote_h,
            "min_profit_factor": self.min_profit_factor,
            "max_avg_slippage_pips": self.max_avg_slippage_pips,
            "auto_throttle_on_decay": self.auto_throttle_on_decay,
            "auto_demote_on_decay": self.auto_demote_on_decay,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DriftConfig:
        base = cls()
        return cls(
            enabled=bool(data.get("enabled", base.enabled)),
            window_size=max(1, int(data.get("window_size", base.window_size))),
            min_trades_required=max(1, int(data.get("min_trades_required", base.min_trades_required))),
            baseline_expectancy_r=float(
                data.get("baseline_expectancy_r", base.baseline_expectancy_r)
            ),
            cusum_allowance_k=float(data.get("cusum_allowance_k", base.cusum_allowance_k)),
            cusum_warn_h=float(data.get("cusum_warn_h", base.cusum_warn_h)),
            cusum_decay_h=float(data.get("cusum_decay_h", base.cusum_decay_h)),
            cusum_demote_h=float(data.get("cusum_demote_h", base.cusum_demote_h)),
            min_profit_factor=float(data.get("min_profit_factor", base.min_profit_factor)),
            max_avg_slippage_pips=float(
                data.get("max_avg_slippage_pips", base.max_avg_slippage_pips)
            ),
            auto_throttle_on_decay=bool(
                data.get("auto_throttle_on_decay", base.auto_throttle_on_decay)
            ),
            auto_demote_on_decay=bool(data.get("auto_demote_on_decay", base.auto_demote_on_decay)),
        )


@dataclass(slots=True)
class TradeOutcome:
    """Normalized closed trade performance point fed into the Drift Monitor."""

    outcome_id: str
    bot_id: str
    canonical_symbol: str
    engine: str
    r_multiple: float
    net_pnl_usd: float
    slippage_pips: float = 0.2
    is_shadow: bool = False
    closed_at: str = field(default_factory=utc_now_iso)

    @classmethod
    def create(
        cls,
        *,
        bot_id: str,
        canonical_symbol: str,
        r_multiple: float,
        net_pnl_usd: float,
        engine: str = "default",
        slippage_pips: float = 0.2,
        is_shadow: bool = False,
    ) -> TradeOutcome:
        return cls(
            outcome_id=f"out_{uuid.uuid4().hex[:10]}",
            bot_id=bot_id,
            canonical_symbol=canonical_symbol.upper(),
            engine=engine,
            r_multiple=r_multiple,
            net_pnl_usd=net_pnl_usd,
            slippage_pips=slippage_pips,
            is_shadow=is_shadow,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "outcome_id": self.outcome_id,
            "bot_id": self.bot_id,
            "canonical_symbol": self.canonical_symbol,
            "engine": self.engine,
            "r_multiple": round(self.r_multiple, 3),
            "net_pnl_usd": round(self.net_pnl_usd, 2),
            "slippage_pips": round(self.slippage_pips, 2),
            "is_shadow": self.is_shadow,
            "closed_at": self.closed_at,
        }


@dataclass(slots=True)
class BotDriftReport:
    """Statistical alpha-health & shadow-demotion status for a single bot."""

    bot_id: str
    status: DriftStatus
    allocation_multiplier: float
    shadow_mode: bool
    trade_count: int
    rolling_win_rate: float
    rolling_expectancy_r: float
    rolling_profit_factor: float
    avg_slippage_pips: float
    cusum_score: float
    reason: str
    manual_override: str = ""  # "" | "SHADOW" | "PROMOTED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "status": self.status.value,
            "allocation_multiplier": round(self.allocation_multiplier, 3),
            "shadow_mode": self.shadow_mode,
            "trade_count": self.trade_count,
            "rolling_win_rate": round(self.rolling_win_rate, 1),
            "rolling_expectancy_r": round(self.rolling_expectancy_r, 3),
            "rolling_profit_factor": round(self.rolling_profit_factor, 2),
            "avg_slippage_pips": round(self.avg_slippage_pips, 2),
            "cusum_score": round(self.cusum_score, 3),
            "reason": self.reason,
            "manual_override": self.manual_override,
        }


def compute_downward_cusum(
    r_series: Sequence[float],
    *,
    baseline_mu: float,
    allowance_k: float,
) -> float:
    """Compute one-sided downward CUSUM statistic S_t = max(0, S_{t-1} + (mu_0 - r_t - k))."""
    s = 0.0
    for r in r_series:
        s = max(0.0, s + (baseline_mu - r - allowance_k))
    return s


class StrategyDriftMonitor:
    """Evaluates rolling alpha decay per bot and governs Shadow Mode demotion / promotion."""

    def __init__(
        self,
        *,
        config: DriftConfig | None = None,
        manual_shadow_bots: Iterable[str] = (),
        promoted_cutoffs: dict[str, int] | None = None,
    ) -> None:
        self.config = config or DriftConfig()
        self._lock = threading.RLock()
        self._manual_shadow: dict[str, str] = {
            b: "Manual shadow demotion" for b in manual_shadow_bots
        }
        self._promoted_cutoffs: dict[str, int] = dict(promoted_cutoffs or {})

    def demote_to_shadow(self, bot_id: str, *, reason: str = "Operator shadow demotion") -> None:
        with self._lock:
            self._manual_shadow[bot_id] = reason

    def promote_to_live(self, bot_id: str, *, current_total_trades: int) -> None:
        """Promote a bot back to live allocation and start a fresh post-promotion evaluation window."""
        with self._lock:
            self._manual_shadow.pop(bot_id, None)
            self._promoted_cutoffs[bot_id] = max(0, current_total_trades)

    def reset_all(self) -> None:
        with self._lock:
            self._manual_shadow.clear()
            self._promoted_cutoffs.clear()

    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "manual_shadow": dict(self._manual_shadow),
                "promoted_cutoffs": dict(self._promoted_cutoffs),
            }

    def evaluate_bot(
        self,
        bot_id: str,
        outcomes_chronological: Sequence[TradeOutcome],
    ) -> BotDriftReport:
        """Compute rolling expectancy, PF, slippage, CUSUM, and shadow governance for one bot."""
        with self._lock:
            manual_reason = self._manual_shadow.get(bot_id)
            cutoff = self._promoted_cutoffs.get(bot_id, 0)

        relevant = list(outcomes_chronological[cutoff:])
        window = relevant[-self.config.window_size :]
        n = len(window)

        if n > 0:
            r_vals = [o.r_multiple for o in window]
            wins = sum(1 for r in r_vals if r > 0.05)
            win_rate = (wins / n) * 100.0
            exp_r = sum(r_vals) / n
            gross_win = sum(r for r in r_vals if r > 0.0)
            gross_loss = abs(sum(r for r in r_vals if r < 0.0))
            pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (9.99 if gross_win > 0 else 0.0)
            avg_slip = sum(max(0.0, o.slippage_pips) for o in window) / n
            cusum = compute_downward_cusum(
                r_vals,
                baseline_mu=self.config.baseline_expectancy_r,
                allowance_k=self.config.cusum_allowance_k,
            )
        else:
            win_rate = 0.0
            exp_r = 0.0
            pf = 0.0
            avg_slip = 0.0
            cusum = 0.0

        # Explicit operator shadow override always takes precedence
        if manual_reason is not None:
            return BotDriftReport(
                bot_id=bot_id,
                status=DriftStatus.SHADOW_DEMOTED,
                allocation_multiplier=0.0,
                shadow_mode=True,
                trade_count=n,
                rolling_win_rate=win_rate,
                rolling_expectancy_r=exp_r,
                rolling_profit_factor=pf,
                avg_slippage_pips=avg_slip,
                cusum_score=cusum,
                reason=f"SHADOW (manual): {manual_reason}",
                manual_override="SHADOW",
            )

        if not self.config.enabled or n < self.config.min_trades_required:
            return BotDriftReport(
                bot_id=bot_id,
                status=DriftStatus.INSUFFICIENT_DATA,
                allocation_multiplier=1.0,
                shadow_mode=False,
                trade_count=n,
                rolling_win_rate=win_rate,
                rolling_expectancy_r=exp_r,
                rolling_profit_factor=pf,
                avg_slippage_pips=avg_slip,
                cusum_score=cusum,
                reason=f"Collecting baseline ({n}/{self.config.min_trades_required} trades)",
            )

        # Evaluate statistical decay severity
        slip_bad = avg_slip > self.config.max_avg_slippage_pips
        if cusum >= self.config.cusum_demote_h:
            if self.config.auto_demote_on_decay:
                return BotDriftReport(
                    bot_id=bot_id,
                    status=DriftStatus.SHADOW_DEMOTED,
                    allocation_multiplier=0.0,
                    shadow_mode=True,
                    trade_count=n,
                    rolling_win_rate=win_rate,
                    rolling_expectancy_r=exp_r,
                    rolling_profit_factor=pf,
                    avg_slippage_pips=avg_slip,
                    cusum_score=cusum,
                    reason=(
                        f"AUTO-DEMOTED TO SHADOW: CUSUM {cusum:.2f} >= {self.config.cusum_demote_h:.1f} "
                        f"(Exp {exp_r:+.2f}R, PF {pf:.2f})"
                    ),
                )
            return BotDriftReport(
                bot_id=bot_id,
                status=DriftStatus.DECAYING,
                allocation_multiplier=0.50 if self.config.auto_throttle_on_decay else 1.0,
                shadow_mode=False,
                trade_count=n,
                rolling_win_rate=win_rate,
                rolling_expectancy_r=exp_r,
                rolling_profit_factor=pf,
                avg_slippage_pips=avg_slip,
                cusum_score=cusum,
                reason=f"SEVERE DECAY (auto-demote off): CUSUM {cusum:.2f}, Exp {exp_r:+.2f}R",
            )

        if cusum >= self.config.cusum_decay_h or (exp_r < 0.0 and pf < 0.95):
            mult = 0.50 if self.config.auto_throttle_on_decay else 1.0
            return BotDriftReport(
                bot_id=bot_id,
                status=DriftStatus.DECAYING,
                allocation_multiplier=mult,
                shadow_mode=False,
                trade_count=n,
                rolling_win_rate=win_rate,
                rolling_expectancy_r=exp_r,
                rolling_profit_factor=pf,
                avg_slippage_pips=avg_slip,
                cusum_score=cusum,
                reason=(
                    f"ALPHA DECAY: CUSUM {cusum:.2f}, Exp {exp_r:+.2f}R, PF {pf:.2f}"
                    + (" + high slippage drag" if slip_bad else "")
                ),
            )

        if cusum >= self.config.cusum_warn_h or pf < self.config.min_profit_factor or slip_bad:
            mult = 0.75 if self.config.auto_throttle_on_decay else 1.0
            reasons: list[str] = []
            if cusum >= self.config.cusum_warn_h:
                reasons.append(f"CUSUM {cusum:.2f} >= {self.config.cusum_warn_h:.1f}")
            if pf < self.config.min_profit_factor:
                reasons.append(f"PF {pf:.2f} < {self.config.min_profit_factor:.2f}")
            if slip_bad:
                reasons.append(
                    f"Slippage {avg_slip:.2f}p > {self.config.max_avg_slippage_pips:.1f}p"
                )
            return BotDriftReport(
                bot_id=bot_id,
                status=DriftStatus.WATCH,
                allocation_multiplier=mult,
                shadow_mode=False,
                trade_count=n,
                rolling_win_rate=win_rate,
                rolling_expectancy_r=exp_r,
                rolling_profit_factor=pf,
                avg_slippage_pips=avg_slip,
                cusum_score=cusum,
                reason=f"WATCH: {', '.join(reasons)}",
            )

        return BotDriftReport(
            bot_id=bot_id,
            status=DriftStatus.HEALTHY,
            allocation_multiplier=1.0,
            shadow_mode=False,
            trade_count=n,
            rolling_win_rate=win_rate,
            rolling_expectancy_r=exp_r,
            rolling_profit_factor=pf,
            avg_slippage_pips=avg_slip,
            cusum_score=cusum,
            reason=f"Edge healthy (Exp {exp_r:+.2f}R, PF {pf:.2f}, CUSUM {cusum:.2f})",
        )
