"""Walk-Forward Efficiency (WFE) Out-of-Sample Generalization Validator."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from ..domain.models import utc_now_iso


@dataclass(slots=True)
class WalkForwardFold:
    fold_index: int
    is_trades: int
    oos_trades: int
    is_expectancy_r: float
    oos_expectancy_r: float
    is_win_rate: float
    oos_win_rate: float
    fold_wfe_pct: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "fold_index": self.fold_index,
            "is_trades": self.is_trades,
            "oos_trades": self.oos_trades,
            "is_expectancy_r": round(self.is_expectancy_r, 3),
            "oos_expectancy_r": round(self.oos_expectancy_r, 3),
            "is_win_rate": round(self.is_win_rate, 1),
            "oos_win_rate": round(self.oos_win_rate, 1),
            "fold_wfe_pct": round(self.fold_wfe_pct, 1),
        }


@dataclass(slots=True)
class WalkForwardReport:
    bot_id: str
    total_trades: int
    num_folds: int
    is_mean_expectancy_r: float
    oos_mean_expectancy_r: float
    wfe_pct: float
    verdict: str  # "ROBUST" | "ACCEPTABLE" | "OVERFIT_RISK" | "INSUFFICIENT_DATA"
    summary: str
    folds: list[WalkForwardFold] = field(default_factory=list)
    evaluated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "total_trades": self.total_trades,
            "num_folds": self.num_folds,
            "is_mean_expectancy_r": round(self.is_mean_expectancy_r, 3),
            "oos_mean_expectancy_r": round(self.oos_mean_expectancy_r, 3),
            "wfe_pct": round(self.wfe_pct, 1),
            "verdict": self.verdict,
            "summary": self.summary,
            "folds": [f.to_dict() for f in self.folds],
            "evaluated_at": self.evaluated_at,
        }


def _stats(rs: Sequence[float]) -> tuple[float, float]:
    if not rs:
        return 0.0, 0.0
    exp = sum(rs) / len(rs)
    wr = (sum(1 for x in rs if x > 0.05) / len(rs)) * 100.0
    return exp, wr


class WalkForwardValidator:
    """Computes rolling In-Sample vs Out-of-Sample Walk-Forward Efficiency (WFE)."""

    def evaluate(
        self,
        r_multiples: Sequence[float],
        *,
        bot_id: str = "portfolio",
        num_folds: int = 4,
        is_ratio: float = 0.70,
    ) -> WalkForwardReport:
        n = len(r_multiples)
        folds_req = max(2, min(num_folds, 10))
        min_needed = folds_req * 3

        if n < min_needed:
            return WalkForwardReport(
                bot_id=bot_id,
                total_trades=n,
                num_folds=0,
                is_mean_expectancy_r=0.0,
                oos_mean_expectancy_r=0.0,
                wfe_pct=0.0,
                verdict="INSUFFICIENT_DATA",
                summary=f"Need at least {min_needed} trades for {folds_req}-fold walk-forward validation (have {n})",
            )

        # Rolling anchored windows across chronological trade history
        chunk = n // folds_req
        folds: list[WalkForwardFold] = []
        is_exps: list[float] = []
        oos_exps: list[float] = []

        for idx in range(folds_req):
            start = idx * chunk
            end = n if idx == folds_req - 1 else (idx + 1) * chunk
            seg = list(r_multiples[start:end])
            split = max(1, min(len(seg) - 1, int(len(seg) * is_ratio)))
            is_seg = seg[:split]
            oos_seg = seg[split:]

            is_exp, is_wr = _stats(is_seg)
            oos_exp, oos_wr = _stats(oos_seg)
            is_exps.append(is_exp)
            oos_exps.append(oos_exp)

            if is_exp > 1e-6:
                fold_wfe = max(-100.0, min(200.0, (oos_exp / is_exp) * 100.0))
            else:
                fold_wfe = 0.0

            folds.append(
                WalkForwardFold(
                    fold_index=idx + 1,
                    is_trades=len(is_seg),
                    oos_trades=len(oos_seg),
                    is_expectancy_r=is_exp,
                    oos_expectancy_r=oos_exp,
                    is_win_rate=is_wr,
                    oos_win_rate=oos_wr,
                    fold_wfe_pct=fold_wfe,
                )
            )

        mean_is = sum(is_exps) / len(is_exps)
        mean_oos = sum(oos_exps) / len(oos_exps)
        if mean_is > 1e-6:
            wfe = max(-100.0, min(200.0, (mean_oos / mean_is) * 100.0))
        else:
            wfe = 0.0

        if mean_oos <= 0.0 or wfe < 50.0:
            verdict = "OVERFIT_RISK"
            summary = f"WFE {wfe:.1f}% < 50% (IS {mean_is:+.2f}R -> OOS {mean_oos:+.2f}R): high curve-fit risk"
        elif wfe >= 70.0:
            verdict = "ROBUST"
            summary = f"WFE {wfe:.1f}% >= 70% (IS {mean_is:+.2f}R -> OOS {mean_oos:+.2f}R): strong OOS generalization"
        else:
            verdict = "ACCEPTABLE"
            summary = f"WFE {wfe:.1f}% (IS {mean_is:+.2f}R -> OOS {mean_oos:+.2f}R): acceptable, monitor drift"

        return WalkForwardReport(
            bot_id=bot_id,
            total_trades=n,
            num_folds=len(folds),
            is_mean_expectancy_r=mean_is,
            oos_mean_expectancy_r=mean_oos,
            wfe_pct=wfe,
            verdict=verdict,
            summary=summary,
            folds=folds,
        )
