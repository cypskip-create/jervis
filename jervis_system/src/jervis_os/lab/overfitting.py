"""Marcos Lopez de Prado Anti-Overfitting Gatekeeper (DSR, CSCV PBO, Parameter Plateaus).

Prevents autonomous evolution from promoting curve-fit noise:
  1. Deflated Sharpe Ratio (DSR) correcting for multiple-testing trials N, skew, and kurtosis.
  2. Probability of Backtest Overfitting (PBO) via Combinatorially Symmetric Cross-Validation.
  3. Parameter Plateau Stability rejecting fragile knife-edge optima.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

_EULER_MASCHERONI = 0.5772156649015329


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    """Acklam's rational approximation of standard normal inverse CDF."""
    p = max(1e-12, min(1.0 - 1e-12, p))
    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (
            (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
            / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        )
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
            * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(
        (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
        / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    )


def _sample_moments(series: Sequence[float]) -> tuple[float, float, float, float]:
    """Return (mean, std, skewness, kurtosis) of a return series."""
    n = len(series)
    if n < 2:
        return (float(series[0]) if n == 1 else 0.0), 0.0, 0.0, 3.0
    mean = sum(series) / n
    diffs = [x - mean for x in series]
    var = sum(d * d for d in diffs) / (n - 1)
    std = math.sqrt(max(var, 1e-12))
    m3 = sum((d / std) ** 3 for d in diffs) / n
    m4 = sum((d / std) ** 4 for d in diffs) / n
    return mean, std, m3, m4


@dataclass(slots=True)
class DeflatedSharpeReport:
    observed_sharpe: float
    expected_max_sr0: float
    dsr_probability: float
    trials_count: int
    sample_size: int
    skewness: float
    kurtosis: float
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "observed_sharpe": round(self.observed_sharpe, 3),
            "expected_max_sr0": round(self.expected_max_sr0, 3),
            "dsr_probability": round(self.dsr_probability, 4),
            "trials_count": self.trials_count,
            "sample_size": self.sample_size,
            "skewness": round(self.skewness, 3),
            "kurtosis": round(self.kurtosis, 3),
            "passed": self.passed,
        }


def compute_deflated_sharpe_ratio(
    r_series: Sequence[float],
    *,
    num_trials: int = 1,
    trial_sharpe_variance: float = 0.08,
    min_dsr_threshold: float = 0.85,
) -> DeflatedSharpeReport:
    """Compute Lopez de Prado Deflated Sharpe Ratio (DSR) probability."""
    t = len(r_series)
    n_trials = max(1, num_trials)
    if t < 5:
        return DeflatedSharpeReport(
            observed_sharpe=0.0,
            expected_max_sr0=0.0,
            dsr_probability=0.0,
            trials_count=n_trials,
            sample_size=t,
            skewness=0.0,
            kurtosis=3.0,
            passed=False,
        )
    mean, std, skew, kurt = _sample_moments(r_series)
    sr = mean / std if std > 1e-9 else 0.0

    if n_trials <= 1:
        sr0 = 0.0
    else:
        std_trials = math.sqrt(max(trial_sharpe_variance, 1e-6))
        z1 = _norm_ppf(1.0 - 1.0 / n_trials)
        z2 = _norm_ppf(1.0 - 1.0 / (n_trials * math.e))
        sr0 = std_trials * ((1.0 - _EULER_MASCHERONI) * z1 + _EULER_MASCHERONI * z2)

    denom_sq = max(1e-6, 1.0 - skew * sr + ((kurt - 1.0) / 4.0) * (sr * sr))
    z_score = ((sr - sr0) * math.sqrt(t - 1.0)) / math.sqrt(denom_sq)
    dsr = _norm_cdf(z_score)
    return DeflatedSharpeReport(
        observed_sharpe=sr,
        expected_max_sr0=sr0,
        dsr_probability=dsr,
        trials_count=n_trials,
        sample_size=t,
        skewness=skew,
        kurtosis=kurt,
        passed=dsr >= min_dsr_threshold,
    )


@dataclass(slots=True)
class PBOReport:
    pbo_probability: float
    combinations_tested: int
    sub_blocks: int
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "pbo_probability": round(self.pbo_probability, 4),
            "combinations_tested": self.combinations_tested,
            "sub_blocks": self.sub_blocks,
            "passed": self.passed,
        }


def compute_pbo_cscv(
    candidate_return_matrix: Sequence[Sequence[float]],
    *,
    num_sub_blocks: int = 6,
    max_pbo_threshold: float = 0.25,
) -> PBOReport:
    """Compute Probability of Backtest Overfitting (PBO) via CSCV.

    `candidate_return_matrix` has shape [num_candidates][T] of chronological trade R-multiples.
    """
    m = len(candidate_return_matrix)
    if m < 2:
        return PBOReport(pbo_probability=0.0, combinations_tested=0, sub_blocks=0, passed=True)
    t_len = min(len(row) for row in candidate_return_matrix)
    s = max(4, num_sub_blocks - (num_sub_blocks % 2))
    if t_len < s * 2:
        return PBOReport(pbo_probability=0.5, combinations_tested=0, sub_blocks=0, passed=False)

    block_size = t_len // s
    blocks: list[list[list[float]]] = []
    for b_idx in range(s):
        start = b_idx * block_size
        end = start + block_size
        blocks.append([list(candidate_return_matrix[c][start:end]) for c in range(m)])

    half = s // 2
    all_indices = list(range(s))
    overfit_count = 0
    total_combos = 0

    def _sharpe(vals: list[float]) -> float:
        mean, std, _, _ = _sample_moments(vals)
        return mean / std if std > 1e-9 else 0.0

    for is_combo in itertools.combinations(all_indices, half):
        is_set = set(is_combo)
        oos_combo = [idx for idx in all_indices if idx not in is_set]
        is_scores: list[float] = []
        oos_scores: list[float] = []
        for c in range(m):
            is_series = [v for b in is_combo for v in blocks[b][c]]
            oos_series = [v for b in oos_combo for v in blocks[b][c]]
            is_scores.append(_sharpe(is_series))
            oos_scores.append(_sharpe(oos_series))
        best_is_c = max(range(m), key=lambda c: is_scores[c])
        best_oos_score = oos_scores[best_is_c]
        sorted_oos = sorted(oos_scores)
        median_oos = sorted_oos[m // 2]
        if best_oos_score < median_oos:
            overfit_count += 1
        total_combos += 1

    pbo = (overfit_count / total_combos) if total_combos > 0 else 1.0
    return PBOReport(
        pbo_probability=pbo,
        combinations_tested=total_combos,
        sub_blocks=s,
        passed=pbo < max_pbo_threshold,
    )


@dataclass(slots=True)
class PlateauReport:
    center_score: float
    neighbors_tested: int
    neighbors_stable: int
    stability_ratio: float
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "center_score": round(self.center_score, 4),
            "neighbors_tested": self.neighbors_tested,
            "neighbors_stable": self.neighbors_stable,
            "stability_ratio": round(self.stability_ratio, 3),
            "passed": self.passed,
        }


def evaluate_parameter_plateau(
    center_params: dict[str, float],
    steps: dict[str, float],
    score_fn: Callable[[dict[str, float]], float],
    *,
    min_neighbor_fraction: float = 0.75,
    min_score_retention: float = 0.70,
) -> PlateauReport:
    """Verify candidate sits on a stable parameter plateau rather than a knife-edge spike."""
    center_score = score_fn(center_params)
    if center_score <= 0.0:
        return PlateauReport(
            center_score=center_score,
            neighbors_tested=0,
            neighbors_stable=0,
            stability_ratio=0.0,
            passed=False,
        )
    tested = 0
    stable = 0
    threshold = center_score * min_score_retention
    for key, step in steps.items():
        if key not in center_params or step <= 0:
            continue
        for sign in (-1.0, 1.0):
            neighbor = dict(center_params)
            neighbor[key] = center_params[key] + sign * step
            sc = score_fn(neighbor)
            tested += 1
            if sc > 0.0 and sc >= threshold:
                stable += 1
    ratio = (stable / tested) if tested > 0 else 1.0
    return PlateauReport(
        center_score=center_score,
        neighbors_tested=tested,
        neighbors_stable=stable,
        stability_ratio=ratio,
        passed=ratio >= min_neighbor_fraction,
    )
