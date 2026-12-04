"""Monte Carlo Trade Resampling, Drawdown Percentile & Risk-of-Ruin Simulator."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from ..domain.models import utc_now_iso


def _percentile(sorted_vals: Sequence[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (p / 100.0) * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


@dataclass(slots=True)
class MonteCarloConfig:
    initial_balance: float = 100_000.0
    risk_per_trade_pct: float = 0.50
    num_simulations: int = 1000
    horizon_trades: int = 100
    method: str = "bootstrap"  # "bootstrap" | "permutation"
    max_dd_limit_pct: float = 8.0
    ruin_dd_pct: float = 25.0
    profit_target_pct: float = 8.0
    seed: int = 42


@dataclass(slots=True)
class MonteCarloResult:
    bot_id: str
    sample_trades: int
    num_simulations: int
    horizon_trades: int
    risk_per_trade_pct: float
    method: str
    initial_balance: float
    terminal_equity_p5: float
    terminal_equity_p50: float
    terminal_equity_p95: float
    return_pct_p5: float
    return_pct_p50: float
    return_pct_p95: float
    max_dd_pct_p50: float
    max_dd_pct_p95: float
    max_dd_pct_p99: float
    prob_breach_max_dd_pct: float
    prob_ruin_pct: float
    prob_hit_target_before_dd_pct: float
    recommended_safe_risk_pct: float
    evaluated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "sample_trades": self.sample_trades,
            "num_simulations": self.num_simulations,
            "horizon_trades": self.horizon_trades,
            "risk_per_trade_pct": round(self.risk_per_trade_pct, 3),
            "method": self.method,
            "initial_balance": round(self.initial_balance, 2),
            "terminal_equity_p5": round(self.terminal_equity_p5, 2),
            "terminal_equity_p50": round(self.terminal_equity_p50, 2),
            "terminal_equity_p95": round(self.terminal_equity_p95, 2),
            "return_pct_p5": round(self.return_pct_p5, 2),
            "return_pct_p50": round(self.return_pct_p50, 2),
            "return_pct_p95": round(self.return_pct_p95, 2),
            "max_dd_pct_p50": round(self.max_dd_pct_p50, 2),
            "max_dd_pct_p95": round(self.max_dd_pct_p95, 2),
            "max_dd_pct_p99": round(self.max_dd_pct_p99, 2),
            "prob_breach_max_dd_pct": round(self.prob_breach_max_dd_pct, 2),
            "prob_ruin_pct": round(self.prob_ruin_pct, 2),
            "prob_hit_target_before_dd_pct": round(self.prob_hit_target_before_dd_pct, 2),
            "recommended_safe_risk_pct": round(self.recommended_safe_risk_pct, 2),
            "evaluated_at": self.evaluated_at,
        }


class MonteCarloSimulator:
    """Fast deterministic Monte Carlo engine quantifying tail drawdown & Risk-of-Ruin."""

    def _run_paths(
        self,
        r_multiples: Sequence[float],
        *,
        initial_balance: float,
        risk_pct: float,
        num_simulations: int,
        horizon_trades: int,
        method: str,
        max_dd_limit_pct: float,
        ruin_dd_pct: float,
        profit_target_pct: float,
        seed: int,
    ) -> tuple[list[float], list[float], int, int, int]:
        rng = random.Random(seed)
        pool = list(r_multiples)
        n_pool = len(pool)
        risk_frac = risk_pct / 100.0
        target_equity = initial_balance * (1.0 + profit_target_pct / 100.0)

        terminals: list[float] = []
        max_dds: list[float] = []
        breach_cnt = 0
        ruin_cnt = 0
        target_first_cnt = 0

        for _ in range(num_simulations):
            if method == "permutation" and n_pool > 0:
                seq = list(pool)
                rng.shuffle(seq)
                if len(seq) < horizon_trades:
                    while len(seq) < horizon_trades:
                        extra = list(pool)
                        rng.shuffle(extra)
                        seq.extend(extra)
                seq = seq[:horizon_trades]
            else:
                seq = [pool[rng.randrange(n_pool)] for _ in range(horizon_trades)]

            eq = initial_balance
            peak = initial_balance
            worst_dd = 0.0
            breached = False
            ruined = False
            hit_target_first = False

            for r in seq:
                pnl = eq * risk_frac * r
                eq = max(0.0, eq + pnl)
                if eq > peak:
                    peak = eq
                dd = ((peak - eq) / peak) * 100.0 if peak > 0 else 100.0
                if dd > worst_dd:
                    worst_dd = dd
                if dd >= max_dd_limit_pct:
                    breached = True
                if dd >= ruin_dd_pct or eq <= 1.0:
                    ruined = True
                if not breached and not hit_target_first and eq >= target_equity:
                    hit_target_first = True

            terminals.append(eq)
            max_dds.append(worst_dd)
            if breached:
                breach_cnt += 1
            if ruined:
                ruin_cnt += 1
            if hit_target_first:
                target_first_cnt += 1

        terminals.sort()
        max_dds.sort()
        return terminals, max_dds, breach_cnt, ruin_cnt, target_first_cnt

    def simulate(
        self,
        r_multiples: Sequence[float],
        *,
        bot_id: str = "portfolio",
        config: MonteCarloConfig | None = None,
    ) -> MonteCarloResult:
        cfg = config or MonteCarloConfig()
        n_sims = max(50, min(cfg.num_simulations, 5000))
        horizon = max(10, min(cfg.horizon_trades, 1000))

        if not r_multiples:
            return MonteCarloResult(
                bot_id=bot_id,
                sample_trades=0,
                num_simulations=0,
                horizon_trades=horizon,
                risk_per_trade_pct=cfg.risk_per_trade_pct,
                method=cfg.method,
                initial_balance=cfg.initial_balance,
                terminal_equity_p5=cfg.initial_balance,
                terminal_equity_p50=cfg.initial_balance,
                terminal_equity_p95=cfg.initial_balance,
                return_pct_p5=0.0,
                return_pct_p50=0.0,
                return_pct_p95=0.0,
                max_dd_pct_p50=0.0,
                max_dd_pct_p95=0.0,
                max_dd_pct_p99=0.0,
                prob_breach_max_dd_pct=0.0,
                prob_ruin_pct=0.0,
                prob_hit_target_before_dd_pct=0.0,
                recommended_safe_risk_pct=cfg.risk_per_trade_pct,
            )

        terminals, max_dds, breach_cnt, ruin_cnt, target_cnt = self._run_paths(
            r_multiples,
            initial_balance=cfg.initial_balance,
            risk_pct=cfg.risk_per_trade_pct,
            num_simulations=n_sims,
            horizon_trades=horizon,
            method=cfg.method,
            max_dd_limit_pct=cfg.max_dd_limit_pct,
            ruin_dd_pct=cfg.ruin_dd_pct,
            profit_target_pct=cfg.profit_target_pct,
            seed=cfg.seed,
        )

        p5_eq = _percentile(terminals, 5.0)
        p50_eq = _percentile(terminals, 50.0)
        p95_eq = _percentile(terminals, 95.0)
        p50_dd = _percentile(max_dds, 50.0)
        p95_dd = _percentile(max_dds, 95.0)
        p99_dd = _percentile(max_dds, 99.0)

        # Recommend safe risk % keeping P95 drawdown inside 80% of hard DD limit
        safe_dd_budget = cfg.max_dd_limit_pct * 0.80
        if p95_dd > 1e-6:
            scaled_risk = cfg.risk_per_trade_pct * (safe_dd_budget / p95_dd)
            rec_risk = max(0.10, min(2.00, round(scaled_risk * 20.0) / 20.0))
        else:
            rec_risk = min(1.00, cfg.risk_per_trade_pct)

        base = max(cfg.initial_balance, 1.0)
        return MonteCarloResult(
            bot_id=bot_id,
            sample_trades=len(r_multiples),
            num_simulations=n_sims,
            horizon_trades=horizon,
            risk_per_trade_pct=cfg.risk_per_trade_pct,
            method=cfg.method,
            initial_balance=cfg.initial_balance,
            terminal_equity_p5=p5_eq,
            terminal_equity_p50=p50_eq,
            terminal_equity_p95=p95_eq,
            return_pct_p5=((p5_eq - base) / base) * 100.0,
            return_pct_p50=((p50_eq - base) / base) * 100.0,
            return_pct_p95=((p95_eq - base) / base) * 100.0,
            max_dd_pct_p50=p50_dd,
            max_dd_pct_p95=p95_dd,
            max_dd_pct_p99=p99_dd,
            prob_breach_max_dd_pct=(breach_cnt / n_sims) * 100.0,
            prob_ruin_pct=(ruin_cnt / n_sims) * 100.0,
            prob_hit_target_before_dd_pct=(target_cnt / n_sims) * 100.0,
            recommended_safe_risk_pct=rec_risk,
        )
