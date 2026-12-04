"""Constitutional Safety Boundaries — Hard Immutable Kernel vs. Bounded Evolvable Genome.

Guarantees that autonomous self-optimization (Bandits, MAE/MFE optimizers, Challengers, or LLMs)
can NEVER raise hard risk ceilings, disable stop-losses, or modify live safety code.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class ConstitutionalLimits:
    """Hard-locked safety ceilings that no autonomous process may ever loosen."""

    max_daily_loss_pct_ceiling: float = 3.50
    max_weekly_loss_pct_ceiling: float = 7.00
    max_drawdown_pct_ceiling: float = 12.00
    max_single_trade_risk_pct_ceiling: float = 1.00
    min_effective_risk_pct: float = 0.10
    min_bandit_multiplier: float = 0.25
    max_bandit_multiplier: float = 1.35
    require_stop_loss: bool = True
    allow_martingale: bool = False
    allow_code_self_modification: bool = False


CONSTITUTION = ConstitutionalLimits()

IMMUTABLE_KEYS: frozenset[str] = frozenset(
    {
        "max_daily_loss_pct",
        "max_weekly_loss_pct",
        "max_drawdown_pct",
        "max_single_trade_risk_pct",
        "max_total_open_risk_pct",
        "require_stop_loss",
        "auto_flatten_on_hard_breach",
        "allow_martingale",
        "is_armed",
    }
)


@dataclass(frozen=True, slots=True)
class ParamBound:
    """Allowed evolutionary range and step for a single strategy genome parameter."""

    name: str
    default: float
    min_val: float
    max_val: float
    step: float
    is_int: bool = False

    def clamp(self, value: float) -> float:
        clamped = max(self.min_val, min(self.max_val, value))
        if self.step > 0:
            steps = round((clamped - self.min_val) / self.step)
            clamped = min(self.max_val, self.min_val + steps * self.step)
        return float(int(round(clamped))) if self.is_int else round(clamped, 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "default": self.default,
            "min": self.min_val,
            "max": self.max_val,
            "step": self.step,
            "is_int": self.is_int,
        }


# Exact bounded optimization genomes mapped from MT5 EA forensic audit (Section 4.6)
BOT_GENOME_BOUNDS: dict[str, tuple[ParamBound, ...]] = {
    "forex_core": (
        ParamBound("donchian_period", 20.0, 15.0, 28.0, 1.0, is_int=True),
        ParamBound("min_h4_adx", 20.0, 16.0, 28.0, 2.0),
        ParamBound("min_confidence_score", 4.0, 4.0, 5.0, 1.0, is_int=True),
        ParamBound("stop_atr_mult", 2.0, 1.6, 2.5, 0.1),
        ParamBound("target_rr", 2.7, 2.2, 3.2, 0.1),
        ParamBound("synth_be_trigger_r", 1.15, 0.95, 1.40, 0.05),
        ParamBound("profit_lock_trigger_r", 1.75, 1.50, 2.10, 0.05),
        ParamBound("failed_break_hours", 6.0, 4.0, 10.0, 2.0, is_int=True),
        ParamBound("max_hold_hours", 72.0, 48.0, 96.0, 12.0, is_int=True),
    ),
    "nasdaq_core": (
        ParamBound("crabel_atr_mult", 0.60, 0.45, 0.80, 0.05),
        ParamBound("crabel_sl_d1_atr", 0.45, 0.35, 0.65, 0.05),
        ParamBound("crabel_rr", 2.50, 2.00, 3.00, 0.10),
        ParamBound("connors_rsi2_max", 15.0, 8.0, 22.0, 2.0),
        ParamBound("connors_ibs_max", 0.20, 0.15, 0.30, 0.05),
        ParamBound("connors_max_days", 8.0, 5.0, 10.0, 1.0, is_int=True),
        ParamBound("donchian_period", 20.0, 15.0, 28.0, 1.0, is_int=True),
        ParamBound("donchian_sl_atr", 2.00, 1.60, 2.50, 0.10),
        ParamBound("donchian_rr", 2.50, 2.00, 3.00, 0.10),
    ),
    "forex_scalper": (
        ParamBound("min_m15_adx", 22.0, 18.0, 28.0, 2.0),
        ParamBound("min_m5_atr_ratio", 0.60, 0.50, 0.85, 0.05),
        ParamBound("max_forex_spread_pips", 1.50, 0.80, 1.80, 0.10),
        ParamBound("max_gold_spread", 0.45, 0.25, 0.55, 0.05),
        ParamBound("be_trigger_r", 1.00, 0.85, 1.25, 0.05),
        ParamBound("trail_start_r", 1.45, 1.25, 1.75, 0.05),
        ParamBound("trail_atr_mult", 2.20, 1.80, 2.80, 0.10),
        ParamBound("max_hold_minutes", 45.0, 30.0, 65.0, 5.0, is_int=True),
    ),
    "crypto_desk": (
        ParamBound("donchian_period", 20.0, 14.0, 30.0, 2.0, is_int=True),
        ParamBound("stop_atr_mult", 2.20, 1.80, 3.00, 0.10),
        ParamBound("target_rr", 2.50, 2.00, 3.20, 0.10),
        ParamBound("trail_start_r", 1.50, 1.20, 2.00, 0.10),
    ),
    "equities_desk": (
        ParamBound("orb_minutes", 30.0, 15.0, 45.0, 5.0, is_int=True),
        ParamBound("stop_atr_mult", 1.80, 1.40, 2.40, 0.10),
        ParamBound("target_rr", 2.40, 1.80, 3.00, 0.10),
    ),
}


def default_genome(bot_id: str) -> dict[str, float]:
    bounds = BOT_GENOME_BOUNDS.get(bot_id, ())
    return {b.name: b.default for b in bounds}


def validate_challenger_params(
    bot_id: str,
    candidate_params: dict[str, Any],
) -> tuple[bool, dict[str, float], list[str]]:
    """Enforce Constitutional bounds on any self-proposed strategy genome."""
    violations: list[str] = []
    sanitized: dict[str, float] = default_genome(bot_id)
    bound_map = {b.name: b for b in BOT_GENOME_BOUNDS.get(bot_id, ())}

    for key, raw_val in candidate_params.items():
        if key in IMMUTABLE_KEYS:
            violations.append(f"CONSTITUTION_VIOLATION: immutable key '{key}' cannot be modified")
            continue
        if key not in bound_map:
            violations.append(f"UNKNOWN_GENOME_KEY: '{key}' not in evolvable genome for '{bot_id}'")
            continue
        try:
            fval = float(raw_val)
        except (TypeError, ValueError):
            violations.append(f"INVALID_TYPE: '{key}' must be numeric")
            continue
        b = bound_map[key]
        if fval < b.min_val - 1e-9 or fval > b.max_val + 1e-9:
            violations.append(
                f"OUT_OF_BOUNDS: '{key}'={fval} outside [{b.min_val}, {b.max_val}]"
            )
            continue
        sanitized[key] = b.clamp(fval)

    return len(violations) == 0, sanitized, violations


def clamp_risk_policy_dict(patch: dict[str, Any]) -> dict[str, Any]:
    """Ensure no autonomous agent can loosen RiskPolicy beyond constitutional ceilings."""
    out = dict(patch)
    if "max_daily_loss_pct" in out:
        out["max_daily_loss_pct"] = min(
            float(out["max_daily_loss_pct"]), CONSTITUTION.max_daily_loss_pct_ceiling
        )
    if "max_weekly_loss_pct" in out:
        out["max_weekly_loss_pct"] = min(
            float(out["max_weekly_loss_pct"]), CONSTITUTION.max_weekly_loss_pct_ceiling
        )
    if "max_drawdown_pct" in out:
        out["max_drawdown_pct"] = min(
            float(out["max_drawdown_pct"]), CONSTITUTION.max_drawdown_pct_ceiling
        )
    if "max_single_trade_risk_pct" in out:
        out["max_single_trade_risk_pct"] = min(
            float(out["max_single_trade_risk_pct"]), CONSTITUTION.max_single_trade_risk_pct_ceiling
        )
    out["require_stop_loss"] = True
    return out
