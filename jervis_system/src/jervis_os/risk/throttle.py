"""Drawdown watermark tracking and hysteresis-based tiered risk throttling."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..config import DEFAULT_THROTTLE_TIERS, RiskPolicyConfig, ThrottleTier
from ..domain.models import AccountState, DrawdownMode


@dataclass(slots=True)
class ThrottleState:
    """Snapshot of the active drawdown throttle state."""

    tier_index: int
    tier_label: str
    multiplier: float
    drawdown_pct: float
    peak_equity: float
    trailing_floor_equity: float
    hard_breached: bool
    hysteresis_release_dd_pct: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "tier_index": self.tier_index,
            "tier_label": self.tier_label,
            "multiplier": round(self.multiplier, 3),
            "drawdown_pct": round(self.drawdown_pct, 3),
            "peak_equity": round(self.peak_equity, 2),
            "trailing_floor_equity": round(self.trailing_floor_equity, 2),
            "hard_breached": self.hard_breached,
            "hysteresis_release_dd_pct": round(self.hysteresis_release_dd_pct, 3),
        }


class DrawdownThrottler:
    """Tracks equity HWM / Prop-Firm trailing drawdown and computes smooth risk throttle multipliers.

    Asymmetric hysteresis:
      - Stepping DOWN (reducing risk) happens immediately when drawdown reaches a tier threshold.
      - Stepping UP (restoring risk) requires drawdown to recover by `hysteresis_pct` below the
        current tier's entry threshold, preventing rapid oscillation at boundary levels.
    """

    def __init__(
        self,
        *,
        initial_peak_equity: float = 0.0,
        current_tier_index: int = 0,
    ) -> None:
        self._peak_equity = max(0.0, initial_peak_equity)
        self._current_tier_index = max(0, current_tier_index)
        self._last_state: ThrottleState | None = None

    @property
    def peak_equity(self) -> float:
        return self._peak_equity

    @property
    def current_tier_index(self) -> int:
        return self._current_tier_index

    def reset(self, *, peak_equity: float) -> None:
        self._peak_equity = max(0.0, peak_equity)
        self._current_tier_index = 0

    def restore_state(self, *, peak_equity: float, tier_index: int) -> None:
        self._peak_equity = max(0.0, peak_equity)
        self._current_tier_index = max(0, tier_index)

    def evaluate(self, account: AccountState, policy: RiskPolicyConfig) -> ThrottleState:
        tiers: tuple[ThrottleTier, ...] = (
            tuple(sorted(policy.throttle_tiers, key=lambda t: t.min_drawdown_pct))
            if policy.throttle_tiers
            else DEFAULT_THROTTLE_TIERS
        )

        # Never compute a false 100% drawdown from disconnected / unavailable broker telemetry!
        if (not account.connected) or (
            account.equity <= 0.0 and account.balance <= 0.0 and self._peak_equity > 0.0
        ):
            peak = (
                self._peak_equity
                if self._peak_equity > 0
                else max(account.balance, account.equity, 1.0)
            )
            self._current_tier_index = min(self._current_tier_index, len(tiers) - 1)
            active_tier = tiers[self._current_tier_index]
            state = ThrottleState(
                tier_index=self._current_tier_index,
                tier_label=active_tier.label,
                multiplier=active_tier.multiplier,
                drawdown_pct=0.0,
                peak_equity=peak,
                trailing_floor_equity=peak * max(0.0, 1.0 - (policy.max_drawdown_pct / 100.0)),
                hard_breached=False,
                hysteresis_release_dd_pct=max(
                    0.0, active_tier.min_drawdown_pct - policy.throttle_hysteresis_pct
                ),
            )
            self._last_state = state
            return state

        # Update high-water mark based on drawdown mode
        candidate_peak = (
            max(account.equity, account.balance)
            if policy.drawdown_mode is DrawdownMode.TRAILING_PROP
            else max(account.equity, account.peak_equity, account.balance)
        )
        if candidate_peak > self._peak_equity:
            self._peak_equity = candidate_peak
        if account.peak_equity > self._peak_equity:
            self._peak_equity = account.peak_equity

        peak = (
            self._peak_equity
            if self._peak_equity > 0
            else max(account.balance, account.equity, 1.0)
        )
        dd_pct = max(0.0, ((peak - account.equity) / peak) * 100.0)
        trailing_floor = peak * max(0.0, 1.0 - (policy.max_drawdown_pct / 100.0))

        # Hard breach overrides all tiers -> 0.0x multiplier
        if dd_pct >= policy.max_drawdown_pct:
            self._current_tier_index = len(tiers) - 1
            state = ThrottleState(
                tier_index=len(tiers),
                tier_label="HALTED_DD",
                multiplier=0.0,
                drawdown_pct=dd_pct,
                peak_equity=peak,
                trailing_floor_equity=trailing_floor,
                hard_breached=True,
                hysteresis_release_dd_pct=max(
                    0.0, policy.max_drawdown_pct - policy.throttle_hysteresis_pct
                ),
            )
            self._last_state = state
            return state

        # Determine raw target tier index from current drawdown
        raw_index = 0
        for idx, tier in enumerate(tiers):
            if dd_pct >= tier.min_drawdown_pct:
                raw_index = idx

        # Clamp persisted tier index in case policy tier count changed
        self._current_tier_index = min(self._current_tier_index, len(tiers) - 1)

        if raw_index > self._current_tier_index:
            # Instant step-down (higher tier index = lower risk multiplier)
            self._current_tier_index = raw_index
        elif raw_index < self._current_tier_index:
            # Hysteresis step-up: only release one or more tiers when DD drops sufficiently below threshold
            while self._current_tier_index > raw_index:
                release_threshold = max(
                    0.0,
                    tiers[self._current_tier_index].min_drawdown_pct
                    - policy.throttle_hysteresis_pct,
                )
                if dd_pct <= release_threshold:
                    self._current_tier_index -= 1
                else:
                    break

        active_tier = tiers[self._current_tier_index]
        release_dd = (
            max(0.0, active_tier.min_drawdown_pct - policy.throttle_hysteresis_pct)
            if self._current_tier_index > 0
            else 0.0
        )
        state = ThrottleState(
            tier_index=self._current_tier_index,
            tier_label=active_tier.label,
            multiplier=active_tier.multiplier,
            drawdown_pct=dd_pct,
            peak_equity=peak,
            trailing_floor_equity=trailing_floor,
            hard_breached=False,
            hysteresis_release_dd_pct=release_dd,
        )
        self._last_state = state
        return state
