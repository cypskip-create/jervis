"""Deterministic Strategy Promotion Pipeline (RESEARCH -> BACKTEST -> SHADOW -> MICRO_LIVE -> FULL_LIVE)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ..domain.models import utc_now_iso
from .monte_carlo import MonteCarloResult
from .walk_forward import WalkForwardReport


class PromotionStage(StrEnum):
    RESEARCH = "RESEARCH"
    BACKTEST = "BACKTEST"
    SHADOW = "SHADOW"
    MICRO_LIVE = "MICRO_LIVE"
    FULL_LIVE = "FULL_LIVE"


_STAGE_ORDER: tuple[PromotionStage, ...] = (
    PromotionStage.RESEARCH,
    PromotionStage.BACKTEST,
    PromotionStage.SHADOW,
    PromotionStage.MICRO_LIVE,
    PromotionStage.FULL_LIVE,
)

_STAGE_CAP_MULT: dict[PromotionStage, float] = {
    PromotionStage.RESEARCH: 0.0,
    PromotionStage.BACKTEST: 0.0,
    PromotionStage.SHADOW: 0.0,
    PromotionStage.MICRO_LIVE: 0.25,
    PromotionStage.FULL_LIVE: 1.00,
}


@dataclass(slots=True)
class PromotionGateCheck:
    gate_id: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"gate_id": self.gate_id, "passed": self.passed, "detail": self.detail}


@dataclass(slots=True)
class PromotionReport:
    bot_id: str
    current_stage: PromotionStage
    next_stage: PromotionStage | None
    eligible_for_promotion: bool
    stage_capital_cap_multiplier: float
    checks: list[PromotionGateCheck] = field(default_factory=list)
    summary: str = ""
    evaluated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "current_stage": self.current_stage.value,
            "next_stage": self.next_stage.value if self.next_stage else None,
            "eligible_for_promotion": self.eligible_for_promotion,
            "stage_capital_cap_multiplier": self.stage_capital_cap_multiplier,
            "checks": [c.to_dict() for c in self.checks],
            "summary": self.summary,
            "evaluated_at": self.evaluated_at,
        }


def next_promotion_stage(stage: PromotionStage) -> PromotionStage | None:
    idx = _STAGE_ORDER.index(stage)
    if idx + 1 >= len(_STAGE_ORDER):
        return None
    return _STAGE_ORDER[idx + 1]


def evaluate_promotion(
    *,
    bot_id: str,
    current_stage: PromotionStage,
    monte_carlo: MonteCarloResult,
    walk_forward: WalkForwardReport,
    rolling_expectancy_r: float,
    rolling_profit_factor: float,
    shadow_demoted: bool,
    max_dd_limit_pct: float = 8.0,
) -> PromotionReport:
    """Evaluate quantitative readiness gates for graduating a strategy to its next stage."""
    nxt = next_promotion_stage(current_stage)
    cap_mult = _STAGE_CAP_MULT[current_stage]

    if nxt is None:
        return PromotionReport(
            bot_id=bot_id,
            current_stage=current_stage,
            next_stage=None,
            eligible_for_promotion=False,
            stage_capital_cap_multiplier=cap_mult,
            checks=[PromotionGateCheck("MAX_STAGE", True, "Already at FULL_LIVE stage")],
            summary="Strategy is at FULL_LIVE maturity.",
        )

    min_trades_by_target = {
        PromotionStage.BACKTEST: 5,
        PromotionStage.SHADOW: 8,
        PromotionStage.MICRO_LIVE: 15,
        PromotionStage.FULL_LIVE: 30,
    }
    req_trades = min_trades_by_target[nxt]
    checks: list[PromotionGateCheck] = [
        PromotionGateCheck(
            "SAMPLE_SIZE",
            monte_carlo.sample_trades >= req_trades,
            f"Trades {monte_carlo.sample_trades} / {req_trades} required for {nxt.value}",
        ),
        PromotionGateCheck(
            "POSITIVE_EDGE",
            rolling_expectancy_r > 0.05 and rolling_profit_factor >= 1.20,
            f"Expectancy {rolling_expectancy_r:+.2f}R (>+0.05R) & PF {rolling_profit_factor:.2f} (>=1.20)",
        ),
        PromotionGateCheck(
            "MONTE_CARLO_P95_DD",
            monte_carlo.max_dd_pct_p95 < max_dd_limit_pct
            and monte_carlo.prob_breach_max_dd_pct <= 5.0,
            f"MC P95 DD {monte_carlo.max_dd_pct_p95:.2f}% (<{max_dd_limit_pct:.1f}%) & breach prob {monte_carlo.prob_breach_max_dd_pct:.1f}% (<=5%)",
        ),
        PromotionGateCheck(
            "DRIFT_HEALTHY",
            not shadow_demoted,
            "No active CUSUM Shadow Demotion"
            if not shadow_demoted
            else "Blocked: bot is SHADOW_DEMOTED",
        ),
    ]

    if nxt in (PromotionStage.MICRO_LIVE, PromotionStage.FULL_LIVE):
        checks.append(
            PromotionGateCheck(
                "WALK_FORWARD_EFFICIENCY",
                walk_forward.verdict in ("ROBUST", "ACCEPTABLE") and walk_forward.wfe_pct >= 50.0,
                f"WFE {walk_forward.wfe_pct:.1f}% ({walk_forward.verdict}, need >=50%)",
            )
        )

    eligible = all(c.passed for c in checks)
    failed = [c.gate_id for c in checks if not c.passed]
    summary = (
        f"READY to graduate {current_stage.value} -> {nxt.value}"
        if eligible
        else f"Blocked for {nxt.value}: failing {', '.join(failed)}"
    )
    return PromotionReport(
        bot_id=bot_id,
        current_stage=current_stage,
        next_stage=nxt,
        eligible_for_promotion=eligible,
        stage_capital_cap_multiplier=cap_mult,
        checks=checks,
        summary=summary,
    )
