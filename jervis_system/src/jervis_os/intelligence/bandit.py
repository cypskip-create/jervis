"""Non-Stationary Discounted Linear Thompson Sampling Contextual Bandit Capital Allocator.

Replaces static hardcoded bot routing weights with continuous online learning:
  A_{a,t} = gamma * A_{a,t-1} + x_t x_t^T + lambda * (1 - gamma) * I
  b_{a,t} = gamma * b_{a,t-1} + r_{a,t} * x_t

Smoothly shifts capital multipliers within constitutional bounds [0.25x, 1.35x]
using L1 turnover regularization to avoid allocation whiplash.
"""

from __future__ import annotations

import math
import random
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from ..risk.constitution import CONSTITUTION

_CONTEXT_DIM = 6  # [bias, trending, ranging, shock, dead, norm_di]


def _identity(n: int, scale: float = 1.0) -> list[list[float]]:
    return [[scale if i == j else 0.0 for j in range(n)] for i in range(n)]


def _invert_spd(matrix: Sequence[Sequence[float]]) -> list[list[float]]:
    """Gauss-Jordan inversion for small symmetric positive-definite matrices (d=6)."""
    n = len(matrix)
    aug = [
        [float(matrix[i][j]) for j in range(n)] + [1.0 if i == j else 0.0 for j in range(n)]
        for i in range(n)
    ]
    for col in range(n):
        pivot_row = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot_row][col]) < 1e-12:
            return _identity(n, 1.0)
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
        piv = aug[col][col]
        aug[col] = [v / piv for v in aug[col]]
        for r in range(n):
            if r == col:
                continue
            factor = aug[r][col]
            if abs(factor) > 1e-15:
                aug[r] = [aug[r][c] - factor * aug[col][c] for c in range(2 * n)]
    return [row[n:] for row in aug]


def _cholesky(matrix: Sequence[Sequence[float]]) -> list[list[float]]:
    n = len(matrix)
    lower = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            s = sum(lower[i][k] * lower[j][k] for k in range(j))
            if i == j:
                val = max(1e-9, float(matrix[i][i]) - s)
                lower[i][j] = math.sqrt(val)
            else:
                lower[i][j] = (float(matrix[i][j]) - s) / max(lower[j][j], 1e-9)
    return lower


def _matvec(mat: Sequence[Sequence[float]], vec: Sequence[float]) -> list[float]:
    return [sum(mat[i][j] * vec[j] for j in range(len(vec))) for i in range(len(mat))]


def encode_market_context(regime: str, dissimilarity_index: float = 0.0) -> list[float]:
    """Encode structural regime + FreqAI DI into a fixed 6D feature vector."""
    r = regime.upper()
    norm_di = min(3.0, max(0.0, dissimilarity_index)) / 3.0
    return [
        1.0,
        1.0 if r == "TRENDING_CLEAN" else 0.0,
        1.0 if r == "RANGING_CHOP" else 0.0,
        1.0 if r == "HIGH_VOL_SHOCK" else 0.0,
        1.0 if r == "DEAD_LIQUIDITY" else 0.0,
        norm_di,
    ]


@dataclass(slots=True)
class BanditConfig:
    enabled: bool = True
    discount_gamma: float = 0.96
    ridge_lambda: float = 1.0
    exploration_v: float = 0.18
    turnover_inertia: float = 0.35
    min_observations_to_boost: int = 5
    seed: int = 77

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "discount_gamma": self.discount_gamma,
            "ridge_lambda": self.ridge_lambda,
            "exploration_v": self.exploration_v,
            "turnover_inertia": self.turnover_inertia,
            "min_observations_to_boost": self.min_observations_to_boost,
            "seed": self.seed,
        }


@dataclass(slots=True)
class ArmPosterior:
    bot_id: str
    a_mat: list[list[float]] = field(default_factory=lambda: _identity(_CONTEXT_DIM, 1.0))
    b_vec: list[float] = field(default_factory=lambda: [0.0] * _CONTEXT_DIM)
    observations: int = 0
    discounted_observations: float = 0.0
    last_multiplier: float = 1.0
    last_expected_edge: float = 0.0
    last_ucb: float = 0.25

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "a_mat": [[round(v, 6) for v in row] for row in self.a_mat],
            "b_vec": [round(v, 6) for v in self.b_vec],
            "observations": self.observations,
            "discounted_observations": round(self.discounted_observations, 3),
            "last_multiplier": round(self.last_multiplier, 3),
            "last_expected_edge": round(self.last_expected_edge, 4),
            "last_ucb": round(self.last_ucb, 4),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ArmPosterior:
        raw_a = data.get("a_mat")
        raw_b = data.get("b_vec")
        a_mat = (
            [[float(v) for v in row] for row in raw_a]
            if isinstance(raw_a, list) and len(raw_a) == _CONTEXT_DIM
            else _identity(_CONTEXT_DIM, 1.0)
        )
        b_vec = (
            [float(v) for v in raw_b]
            if isinstance(raw_b, list) and len(raw_b) == _CONTEXT_DIM
            else [0.0] * _CONTEXT_DIM
        )
        return cls(
            bot_id=str(data["bot_id"]),
            a_mat=a_mat,
            b_vec=b_vec,
            observations=int(data.get("observations", 0)),
            discounted_observations=float(data.get("discounted_observations", 0.0)),
            last_multiplier=float(data.get("last_multiplier", 1.0)),
            last_expected_edge=float(data.get("last_expected_edge", 0.0)),
            last_ucb=float(data.get("last_ucb", 0.25)),
        )


class ContextualBanditAllocator:
    """Online non-stationary bandit adjusting bot risk multipliers by observed contextual edge."""

    def __init__(self, *, config: BanditConfig | None = None) -> None:
        self.config = config or BanditConfig()
        self._lock = threading.RLock()
        self._rng = random.Random(self.config.seed)
        self._arms: dict[str, ArmPosterior] = {}

    def _ensure_arm(self, bot_id: str) -> ArmPosterior:
        arm = self._arms.get(bot_id)
        if arm is None:
            arm = ArmPosterior(
                bot_id=bot_id,
                a_mat=_identity(_CONTEXT_DIM, self.config.ridge_lambda),
                b_vec=[0.0] * _CONTEXT_DIM,
            )
            self._arms[bot_id] = arm
        return arm

    def record_outcome(
        self,
        *,
        bot_id: str,
        regime: str,
        dissimilarity_index: float,
        r_multiple: float,
        slippage_pips: float = 0.0,
    ) -> ArmPosterior:
        """Discounted ridge update from a closed trade's net risk-adjusted reward."""
        x = encode_market_context(regime, dissimilarity_index)
        # Winsorized net reward penalizing slippage
        reward = max(-2.5, min(4.0, r_multiple - 0.05 * max(0.0, slippage_pips)))
        gamma = max(0.80, min(0.999, self.config.discount_gamma))
        reg = self.config.ridge_lambda * (1.0 - gamma)

        with self._lock:
            arm = self._ensure_arm(bot_id)
            for i in range(_CONTEXT_DIM):
                for j in range(_CONTEXT_DIM):
                    diag = reg if i == j else 0.0
                    arm.a_mat[i][j] = gamma * arm.a_mat[i][j] + x[i] * x[j] + diag
                arm.b_vec[i] = gamma * arm.b_vec[i] + reward * x[i]
            arm.observations += 1
            arm.discounted_observations = gamma * arm.discounted_observations + 1.0
            return arm

    def compute_multipliers(
        self,
        bot_contexts: dict[str, tuple[str, float]],
        *,
        deterministic: bool = False,
    ) -> dict[str, float]:
        """Sample Thompson posteriors and return constitutionally bounded risk multipliers."""
        with self._lock:
            out: dict[str, float] = {}
            if not self.config.enabled:
                return {b: 1.0 for b in bot_contexts}

            for bot_id, (regime, di) in bot_contexts.items():
                arm = self._ensure_arm(bot_id)
                x = encode_market_context(regime, di)
                a_inv = _invert_spd(arm.a_mat)
                theta_hat = _matvec(a_inv, arm.b_vec)
                mean_edge = sum(theta_hat[i] * x[i] for i in range(_CONTEXT_DIM))

                # Posterior predictive standard deviation sqrt(x^T A^{-1} x)
                ax = _matvec(a_inv, x)
                var_x = max(1e-9, sum(x[i] * ax[i] for i in range(_CONTEXT_DIM)))
                std_x = math.sqrt(var_x)
                ucb = mean_edge + 1.25 * std_x

                if deterministic or arm.observations < 2:
                    sampled_edge = mean_edge
                else:
                    chol = _cholesky(a_inv)
                    z = [self._rng.gauss(0.0, 1.0) for _ in range(_CONTEXT_DIM)]
                    noise = _matvec(chol, z)
                    theta_tilde = [
                        theta_hat[i] + self.config.exploration_v * noise[i]
                        for i in range(_CONTEXT_DIM)
                    ]
                    sampled_edge = sum(theta_tilde[i] * x[i] for i in range(_CONTEXT_DIM))

                # Map contextual edge into constitutional multiplier range [0.25, 1.35]
                if arm.observations < self.config.min_observations_to_boost:
                    raw_mult = 1.0 if mean_edge >= -0.20 else 0.70
                elif ucb < -0.15:
                    # Statistically negative upper confidence bound -> minimum defensive cap
                    raw_mult = CONSTITUTION.min_bandit_multiplier
                else:
                    # Sigmoid-like mapping centered at 0.20R baseline edge -> 1.0x
                    shifted = (sampled_edge - 0.20) * 1.4
                    raw_mult = 1.0 + 0.35 * math.tanh(shifted)
                    raw_mult = max(
                        CONSTITUTION.min_bandit_multiplier,
                        min(CONSTITUTION.max_bandit_multiplier, raw_mult),
                    )

                # Turnover inertia smoothing (reduces allocation churn)
                alpha = max(0.10, min(1.0, 1.0 - self.config.turnover_inertia))
                smoothed = (1.0 - alpha) * arm.last_multiplier + alpha * raw_mult
                smoothed = max(
                    CONSTITUTION.min_bandit_multiplier,
                    min(CONSTITUTION.max_bandit_multiplier, smoothed),
                )

                arm.last_expected_edge = mean_edge
                arm.last_ucb = ucb
                arm.last_multiplier = smoothed
                out[bot_id] = round(smoothed, 3)
            return out

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {
                bot_id: {
                    "bot_id": arm.bot_id,
                    "observations": arm.observations,
                    "discounted_observations": round(arm.discounted_observations, 2),
                    "multiplier": round(arm.last_multiplier, 3),
                    "expected_edge_r": round(arm.last_expected_edge, 3),
                    "ucb_r": round(arm.last_ucb, 3),
                }
                for bot_id, arm in sorted(self._arms.items())
            }

    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "config": self.config.to_dict(),
                "arms": {k: v.to_dict() for k, v in self._arms.items()},
            }

    def load_state(self, state: dict[str, Any] | None) -> None:
        if not isinstance(state, dict):
            return
        with self._lock:
            arms_raw = state.get("arms")
            if isinstance(arms_raw, dict):
                self._arms = {
                    str(k): ArmPosterior.from_dict(v)
                    for k, v in arms_raw.items()
                    if isinstance(v, dict)
                }
