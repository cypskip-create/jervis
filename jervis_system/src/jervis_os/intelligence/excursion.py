"""Post-Trade MAE/MFE Excursion & TCA Slippage Self-Optimization Analyzer.

Extracts actionable, bounded parameter suggestions from closed trade excursion distributions
while cleanly separating broker execution drag (slippage/spread) from strategy alpha decay.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any


def _quantile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = max(0.0, min(1.0, q)) * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


@dataclass(slots=True)
class ParameterSuggestion:
    param_name: str
    direction: str  # "TIGHTEN" | "WIDEN" | "RAISE" | "LOWER"
    delta: float
    rationale: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "param_name": self.param_name,
            "direction": self.direction,
            "delta": round(self.delta, 4),
            "rationale": self.rationale,
        }


@dataclass(slots=True)
class ExcursionReport:
    bot_id: str
    sample_trades: int
    win_count: int
    loss_count: int
    winner_mae_p50: float
    winner_mae_p85: float
    winner_mae_p90: float
    winner_mfe_p50: float
    winner_mfe_p70: float
    median_mfe_capture: float
    avg_slippage_pips: float
    tca_drag_alert: bool
    suggestions: list[ParameterSuggestion] = field(default_factory=list)
    scatter_points: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "sample_trades": self.sample_trades,
            "win_count": self.win_count,
            "loss_count": self.loss_count,
            "winner_mae_p50": round(self.winner_mae_p50, 3),
            "winner_mae_p85": round(self.winner_mae_p85, 3),
            "winner_mae_p90": round(self.winner_mae_p90, 3),
            "winner_mfe_p50": round(self.winner_mfe_p50, 3),
            "winner_mfe_p70": round(self.winner_mfe_p70, 3),
            "median_mfe_capture": round(self.median_mfe_capture, 3),
            "avg_slippage_pips": round(self.avg_slippage_pips, 2),
            "tca_drag_alert": self.tca_drag_alert,
            "suggestions": [s.to_dict() for s in self.suggestions],
            "scatter_points": list(self.scatter_points),
        }


def analyze_excursions(
    bot_id: str,
    trades: Sequence[dict[str, Any]],
) -> ExcursionReport:
    """Compute MAE/MFE distributions, capture efficiency, TCA drag, and parameter proposals."""
    n = len(trades)
    if n == 0:
        return ExcursionReport(
            bot_id=bot_id,
            sample_trades=0,
            win_count=0,
            loss_count=0,
            winner_mae_p50=0.0,
            winner_mae_p85=0.0,
            winner_mae_p90=0.0,
            winner_mfe_p50=0.0,
            winner_mfe_p70=0.0,
            median_mfe_capture=0.0,
            avg_slippage_pips=0.0,
            tca_drag_alert=False,
        )

    winners = [t for t in trades if float(t.get("r_multiple", 0.0)) > 0.05]
    losers = [t for t in trades if float(t.get("r_multiple", 0.0)) < -0.05]

    win_maes = sorted(float(t.get("mae_r", 0.0)) for t in winners)
    win_mfes = sorted(float(t.get("mfe_r", 0.0)) for t in winners)
    captures = sorted(
        float(t.get("mfe_capture", 0.0))
        for t in trades
        if float(t.get("mfe_r", 0.0)) >= 0.50
    )
    slips = [max(0.0, float(t.get("slippage_pips", 0.0))) for t in trades]

    mae_p50 = _quantile(win_maes, 0.50)
    mae_p85 = _quantile(win_maes, 0.85)
    mae_p90 = _quantile(win_maes, 0.90)
    mfe_p50 = _quantile(win_mfes, 0.50)
    mfe_p70 = _quantile(win_mfes, 0.70)
    med_cap = _quantile(captures, 0.50)
    avg_slip = sum(slips) / n
    tca_drag = avg_slip > 1.0

    suggestions: list[ParameterSuggestion] = []
    if len(winners) >= 5:
        # 1. Stop-Loss Calibration from Winner MAE Q90
        sl_param = (
            "stop_atr_mult"
            if bot_id in ("forex_core", "crypto_desk", "equities_desk")
            else ("donchian_sl_atr" if bot_id == "nasdaq_core" else "trail_atr_mult")
        )
        if 0.05 < mae_p90 < 0.65:
            suggestions.append(
                ParameterSuggestion(
                    param_name=sl_param,
                    direction="TIGHTEN",
                    delta=-0.10,
                    rationale=(
                        f"90% of winners experienced MAE <= {mae_p90:.2f}R (< 0.65R); "
                        f"tightening {sl_param} improves capital efficiency without cutting winners."
                    ),
                )
            )
        elif mae_p90 > 0.90:
            suggestions.append(
                ParameterSuggestion(
                    param_name=sl_param,
                    direction="WIDEN",
                    delta=+0.10,
                    rationale=(
                        f"Winners suffer deep MAE (Q90={mae_p90:.2f}R); slightly widening {sl_param} "
                        "reduces noise stop-outs while lot sizing keeps risk-$ constant."
                    ),
                )
            )

        # 2. MFE Capture Efficiency -> Profit Lock / Trail / Target RR Calibration
        if captures and med_cap < 0.48 and mfe_p50 >= 1.40:
            lock_param = (
                "profit_lock_trigger_r"
                if bot_id == "forex_core"
                else ("trail_start_r" if bot_id in ("forex_scalper", "crypto_desk") else "crabel_rr")
            )
            suggestions.append(
                ParameterSuggestion(
                    param_name=lock_param,
                    direction="TIGHTEN",
                    delta=-0.10,
                    rationale=(
                        f"Median MFE capture is only {med_cap * 100:.0f}% despite {mfe_p50:.2f}R MFE; "
                        f"tightening {lock_param} locks unrealized gains earlier."
                    ),
                )
            )
        elif captures and med_cap > 0.85 and mfe_p70 >= 2.20:
            rr_param = (
                "target_rr"
                if bot_id in ("forex_core", "crypto_desk", "equities_desk")
                else ("donchian_rr" if bot_id == "nasdaq_core" else "trail_atr_mult")
            )
            suggestions.append(
                ParameterSuggestion(
                    param_name=rr_param,
                    direction="RAISE",
                    delta=+0.10,
                    rationale=(
                        f"High MFE capture ({med_cap * 100:.0f}%) and Q70 MFE={mfe_p70:.2f}R; "
                        f"nudging {rr_param} up captures more right-tail runner edge."
                    ),
                )
            )

    if tca_drag and bot_id == "forex_scalper":
        suggestions.append(
            ParameterSuggestion(
                param_name="max_forex_spread_pips",
                direction="LOWER",
                delta=-0.10,
                rationale=(
                    f"TCA alert: average slippage {avg_slip:.2f} pips indicates execution drag; "
                    "tightening spread collar protects M1 net expectancy."
                ),
            )
        )

    scatter = [
        {
            "position_id": str(t.get("position_id", "")),
            "symbol": str(t.get("canonical_symbol", "")),
            "r_multiple": round(float(t.get("r_multiple", 0.0)), 2),
            "mae_r": round(float(t.get("mae_r", 0.0)), 2),
            "mfe_r": round(float(t.get("mfe_r", 0.0)), 2),
            "outcome": str(t.get("outcome", "")),
        }
        for t in trades[-120:]
    ]

    return ExcursionReport(
        bot_id=bot_id,
        sample_trades=n,
        win_count=len(winners),
        loss_count=len(losers),
        winner_mae_p50=mae_p50,
        winner_mae_p85=mae_p85,
        winner_mae_p90=mae_p90,
        winner_mfe_p50=mfe_p50,
        winner_mfe_p70=mfe_p70,
        median_mfe_capture=med_cap,
        avg_slippage_pips=avg_slip,
        tca_drag_alert=tca_drag,
        suggestions=suggestions,
        scatter_points=scatter,
    )
