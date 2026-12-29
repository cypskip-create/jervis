"""Adversarial Quant Research Desk, Skeptic Critic & Pine Script v6 Exporter.

Implements the strict research discipline from @Dipper_pol, @qwinsi0x, @carm1nee & Gemini-TradingAgents:
  1. Immutable trials.csv + killed.md + research_log.md audit ledger (true trial count for DSR)
  2. Strict 70% Research / 30% Untouched Locked Hold-Out split
  3. Skeptic/Critic Stress Battery:
       - 2x transaction costs (fees + slippage)
       - +1-bar execution lag (look-ahead killer)
       - +/-20% parameter plateau stability (4 neighbors keep >=50% Sharpe)
       - Shuffled-price null test (real rule must beat permuted noise)
       - Bailey-Lopez de Prado Deflated Sharpe (DSR >= 0.95) & Harvey-Liu-Zhu t >= 3.0
  4. TradingView Pine Script v6 exporter for independent chart-tester cross-checking
  5. 4-Role Adversarial Committee (Bull, Bear, Risk, Portfolio -> ENTER / ENTER_SMALLER / PASS)
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from ..domain.models import utc_now_iso
from .quant_formulas import (
    deflated_sharpe_ratio,
    ewma_vol,
    fractional_kelly,
    kelly_continuous,
    sharpe_sortino_calmar,
)


def _simulate_rule_returns(
    closes: np.ndarray,
    positions: np.ndarray,
    *,
    cost_bps_per_side: float = 10.0,
    extra_lag_bars: int = 0,
) -> np.ndarray:
    """Strictly causal strategy return simulator: signal[t] trades bar t+1+lag with turnover cost."""
    n = min(closes.size, positions.size)
    if n < 5:
        return np.zeros(0, dtype=float)
    bar_rets = np.diff(closes[:n]) / np.maximum(closes[: n - 1], 1e-12)
    lag = 1 + max(0, int(extra_lag_bars))
    pos = np.zeros(bar_rets.size, dtype=float)
    if lag == 1:
        pos[:] = positions[: bar_rets.size]
    elif lag < positions.size:
        pos[lag - 1 :] = positions[: bar_rets.size - (lag - 1)]
    turnover = np.abs(np.diff(np.concatenate([[0.0], pos])))
    cost = turnover * (float(cost_bps_per_side) / 10_000.0)
    return pos * bar_rets - cost


def _builtin_strategy_positions(
    closes: np.ndarray,
    strategy_kind: str,
    param: int,
) -> np.ndarray:
    """Built-in paper-rebuilt rules (TSMOM, EMA Trend, Mean-Reversion Z-Score, Breakout)."""
    n = closes.size
    lb = max(3, int(param))
    pos = np.zeros(n, dtype=float)
    kind = strategy_kind.lower().strip()

    if kind in {"tsmom", "crypto_trend", "aqr_tsmom"}:
        # Moskowitz-Ooi-Pedersen / Liu-Tsyvinski vol-targeted time-series momentum
        log_r = np.diff(np.log(np.maximum(closes, 1e-12)), prepend=math.log(max(closes[0], 1e-12)))
        for i in range(lb, n):
            ret_lb = closes[i] / max(closes[i - lb], 1e-12) - 1.0
            rv = float(np.std(log_r[max(1, i - 20) : i + 1], ddof=1)) * math.sqrt(252.0)
            size = min(1.0, 0.40 / max(rv, 0.05))
            pos[i] = (1.0 if ret_lb > 0 else -1.0) * size
    elif kind in {"mean_reversion", "zscore", "stat_arb"}:
        for i in range(lb, n):
            win = closes[i - lb + 1 : i + 1]
            mu = float(np.mean(win))
            sd = float(np.std(win, ddof=1))
            z = (closes[i] - mu) / max(sd, 1e-9)
            if z < -1.5:
                pos[i] = 1.0
            elif z > 1.5:
                pos[i] = -1.0
            elif abs(z) < 0.35:
                pos[i] = 0.0
            else:
                pos[i] = pos[i - 1]
    elif kind in {"donchian", "turtle", "breakout"}:
        for i in range(lb, n):
            hi = float(np.max(closes[i - lb : i]))
            lo = float(np.min(closes[i - lb : i]))
            if closes[i] > hi:
                pos[i] = 1.0
            elif closes[i] < lo:
                pos[i] = -1.0
            else:
                pos[i] = pos[i - 1]
    else:
        # Dual EMA trend
        fast = max(3, lb // 2)
        slow = max(fast + 2, lb)
        ef = np.zeros(n, dtype=float)
        es = np.zeros(n, dtype=float)
        ef[0] = es[0] = closes[0]
        af, as_ = 2.0 / (fast + 1.0), 2.0 / (slow + 1.0)
        for i in range(1, n):
            ef[i] = af * closes[i] + (1.0 - af) * ef[i - 1]
            es[i] = as_ * closes[i] + (1.0 - as_) * es[i - 1]
            if i >= slow:
                pos[i] = 1.0 if ef[i] > es[i] else -1.0
    return pos


def export_pine_v6(
    *,
    strategy_name: str,
    strategy_kind: str,
    param: int,
    cost_bps_per_side: float = 10.0,
) -> str:
    """Generate TradingView Pine Script v6 for 1-to-1 independent Strategy Tester verification."""
    comm_pct = round(float(cost_bps_per_side) / 100.0, 4)
    lb = max(3, int(param))
    kind = strategy_kind.lower().strip()
    if kind in {"mean_reversion", "zscore", "stat_arb"}:
        body = f"""len = input.int({lb}, "Z-Score Lookback")
basis = ta.sma(close, len)
dev = ta.stdev(close, len)
z = (close - basis) / math.max(dev, 1e-9)
if z < -1.5
    strategy.entry("LONG", strategy.long)
if z > 1.5
    strategy.entry("SHORT", strategy.short)
if math.abs(z) < 0.35
    strategy.close_all()"""
    elif kind in {"donchian", "turtle", "breakout"}:
        body = f"""len = input.int({lb}, "Donchian Lookback")
hi = ta.highest(close[1], len)
lo = ta.lowest(close[1], len)
if close > hi
    strategy.entry("LONG", strategy.long)
if close < lo
    strategy.entry("SHORT", strategy.short)"""
    else:
        body = f"""len = input.int({lb}, "TSMOM Lookback")
mom = close / close[len] - 1.0
if mom > 0
    strategy.entry("LONG", strategy.long)
else
    strategy.entry("SHORT", strategy.short)"""

    return f"""//@version=6
strategy("{strategy_name} [Jervis Exam Verify]", overlay=true, commission_type=strategy.commission.percent, commission_value={comm_pct}, slippage=1, process_orders_on_close=false)
// Strictly causal: signals computed on bar close execute on next bar open.
{body}
"""


class AdversarialResearchDesk:
    """Runs formal quant exams, Skeptic attacks, ledger persistence & 4-role debate verdicts."""

    def __init__(self, research_dir: Path) -> None:
        self.research_dir = research_dir.resolve()
        self.research_dir.mkdir(parents=True, exist_ok=True)
        self.trials_csv = self.research_dir / "trials.csv"
        self.killed_md = self.research_dir / "killed.md"
        self.log_md = self.research_dir / "research_log.md"

    def _count_logged_trials(self) -> int:
        if not self.trials_csv.exists():
            return 0
        try:
            with self.trials_csv.open("r", encoding="utf-8", newline="") as f:
                return max(0, sum(1 for _ in csv.reader(f)) - 1)
        except Exception:
            return 0

    def _append_trial(self, row: dict[str, Any]) -> None:
        exists = self.trials_csv.exists()
        cols = [
            "timestamp",
            "strategy_name",
            "symbol",
            "strategy_kind",
            "param",
            "verdict",
            "is_sharpe",
            "oos_sharpe",
            "cost2x_sharpe",
            "lag1_sharpe",
            "dsr",
            "t_stat",
            "max_dd",
            "failed_gates",
        ]
        with self.trials_csv.open("a", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=cols)
            if not exists:
                writer.writeheader()
            writer.writerow({k: row.get(k, "") for k in cols})

    def _append_markdown_logs(self, report: dict[str, Any]) -> None:
        v_line = (
            f"{report['strategy_name']} | {report['verdict']} | "
            f"SHARPE IS {report['in_sample']['sharpe']:.2f} / LOCKED {report['locked_oos']['sharpe']:.2f} | "
            f"MAX DD {report['in_sample']['max_drawdown']*100:.1f}% | "
            f"T-STAT {report['deflated_sharpe']['t_stat']:.2f} | "
            f"DSR {report['deflated_sharpe']['dsr']:.2f} | "
            f"{', '.join(report['failed_gates']) if report['failed_gates'] else 'ALL GATES PASSED'}"
        )
        with self.log_md.open("a", encoding="utf-8") as f:
            f.write(f"- `{report['evaluated_at']}` — {v_line}\n")
        if report["verdict"] == "KILLED":
            with self.killed_md.open("a", encoding="utf-8") as f:
                f.write(
                    f"- **{report['strategy_name']}** ({report['symbol']}, param={report['param']}) — "
                    f"KILLED on `{report['evaluated_at']}`: failed {', '.join(report['failed_gates'])}\n"
                )

    def run_exam(
        self,
        *,
        strategy_name: str,
        symbol: str,
        closes: Sequence[float],
        strategy_kind: str = "tsmom",
        param: int = 28,
        cost_bps_per_side: float = 10.0,
        ann_factor: float = 252.0,
        custom_position_fn: Callable[[np.ndarray, int], np.ndarray] | None = None,
        persist_ledger: bool = True,
    ) -> dict[str, Any]:
        """Run the full 70/30 locked hold-out exam + Skeptic stress attacks + DSR gate."""
        px = np.asarray([float(c) for c in closes if float(c) > 0.0], dtype=float)
        if px.size < 60:
            raise ValueError(f"At least 60 price bars required for research exam (got {px.size})")

        split = int(px.size * 0.70)
        is_px = px[:split]
        oos_px = px[split:]

        pos_fn = custom_position_fn or (lambda arr, p: _builtin_strategy_positions(arr, strategy_kind, p))

        # 1. Research 70% In-Sample Performance
        is_pos = pos_fn(is_px, param)
        is_rets = _simulate_rule_returns(is_px, is_pos, cost_bps_per_side=cost_bps_per_side, extra_lag_bars=0)
        is_perf = sharpe_sortino_calmar(is_rets, ann_factor=ann_factor)

        # Benchmark Buy & Hold on IS
        bh_rets = np.diff(is_px) / np.maximum(is_px[:-1], 1e-12)
        bh_perf = sharpe_sortino_calmar(bh_rets, ann_factor=ann_factor)

        # 2. Skeptic Attack A: 2x Transaction Costs
        cost2x_rets = _simulate_rule_returns(is_px, is_pos, cost_bps_per_side=cost_bps_per_side * 2.0, extra_lag_bars=0)
        cost2x_perf = sharpe_sortino_calmar(cost2x_rets, ann_factor=ann_factor)

        # 3. Skeptic Attack B: +1-Bar Execution Delay (look-ahead killer)
        lag1_rets = _simulate_rule_returns(is_px, is_pos, cost_bps_per_side=cost_bps_per_side, extra_lag_bars=1)
        lag1_perf = sharpe_sortino_calmar(lag1_rets, ann_factor=ann_factor)

        # 4. Skeptic Attack C: +/-20% Parameter Plateau (4 nearest neighbors retain >=50% Sharpe)
        neighbor_params = sorted({max(3, int(round(param * m))) for m in (0.80, 0.90, 1.10, 1.20) if int(round(param * m)) != param})
        neighbor_sharpes: list[dict[str, Any]] = []
        for np_val in neighbor_params:
            n_pos = pos_fn(is_px, np_val)
            n_rets = _simulate_rule_returns(is_px, n_pos, cost_bps_per_side=cost_bps_per_side)
            n_perf = sharpe_sortino_calmar(n_rets, ann_factor=ann_factor)
            neighbor_sharpes.append({"param": np_val, "sharpe": n_perf["sharpe"]})
        plateau_floor = 0.5 * max(0.0, is_perf["sharpe"])
        plateau_ok = bool(neighbor_sharpes) and is_perf["sharpe"] > 0.0 and all(
            ns["sharpe"] >= plateau_floor for ns in neighbor_sharpes
        )

        # 5. Skeptic Attack D: Shuffled-Price Null Test (20 deterministic permutations)
        rng = np.random.default_rng(42)
        shuf_sharpes: list[float] = []
        for _ in range(20):
            perm_r = rng.permutation(bh_rets)
            syn_px = np.concatenate([[is_px[0]], is_px[0] * np.cumprod(1.0 + perm_r)])
            s_pos = pos_fn(syn_px, param)
            s_rets = _simulate_rule_returns(syn_px, s_pos, cost_bps_per_side=cost_bps_per_side)
            shuf_sharpes.append(sharpe_sortino_calmar(s_rets, ann_factor=ann_factor)["sharpe"])
        shuffled_mean_sharpe = float(np.mean(shuf_sharpes)) if shuf_sharpes else 0.0
        beats_shuffled = is_perf["sharpe"] > max(0.0, shuffled_mean_sharpe)

        # 6. Locked 30% Out-of-Sample Hold-Out (evaluated once)
        oos_pos = pos_fn(oos_px, param)
        oos_rets = _simulate_rule_returns(oos_px, oos_pos, cost_bps_per_side=cost_bps_per_side, extra_lag_bars=0)
        oos_perf = sharpe_sortino_calmar(oos_rets, ann_factor=ann_factor)

        # 7. Deflated Sharpe Ratio using true cumulative trial count + current neighbors
        prior_trials = self._count_logged_trials()
        total_trials = max(1, prior_trials + 1 + len(neighbor_params))
        all_rets = np.concatenate([is_rets, oos_rets])
        dsr = deflated_sharpe_ratio(all_rets, n_trials=total_trials, ann_factor=ann_factor)

        # Gate Evaluation
        failed_gates: list[str] = []
        if is_perf["sharpe"] <= 0.0:
            failed_gates.append("IS_SHARPE_NON_POSITIVE")
        if oos_perf["sharpe"] <= 0.0:
            failed_gates.append("LOCKED_30PCT_OOS_FAILED")
        if cost2x_perf["sharpe"] <= 0.0:
            failed_gates.append("2X_COSTS_KILLED")
        if lag1_perf["sharpe"] <= 0.0:
            failed_gates.append("PLUS_1_BAR_LAG_KILLED")
        if not plateau_ok:
            failed_gates.append("PARAMETER_SPIKE_NO_PLATEAU")
        if not beats_shuffled:
            failed_gates.append("FAILED_SHUFFLED_NULL_TEST")
        if not dsr["passes_dsr_95"]:
            failed_gates.append(f"DSR_BELOW_0.95 ({dsr['dsr']:.2f})")
        if not dsr["passes_hlz_t3"]:
            failed_gates.append(f"T_STAT_BELOW_3.0 ({dsr['t_stat']:.2f})")

        hard_core_ok = (
            is_perf["sharpe"] > 0.0
            and oos_perf["sharpe"] > 0.0
            and cost2x_perf["sharpe"] > 0.0
            and lag1_perf["sharpe"] > 0.0
            and beats_shuffled
        )
        if not failed_gates:
            verdict = "SURVIVES"
            ladder_rung = "RUNG_2_PAPER_ELIGIBLE"
        elif hard_core_ok and dsr["dsr"] >= 0.75:
            verdict = "PAPER_ONLY"
            ladder_rung = "RUNG_1_PAPER_WATCH"
        else:
            verdict = "KILLED"
            ladder_rung = "REJECTED"

        critic_opinion = (
            "CRITIC | AGREE | Survived 2x costs, +1-bar lag, plateau, shuffled null & locked 30% OOS."
            if verdict == "SURVIVES"
            else f"CRITIC | DISAGREE | Failed gates: {', '.join(failed_gates[:4])} | Next: rerun on longer multi-regime sample."
        )

        pine_code = export_pine_v6(
            strategy_name=strategy_name,
            strategy_kind=strategy_kind,
            param=param,
            cost_bps_per_side=cost_bps_per_side,
        )
        now = utc_now_iso()
        report = {
            "label": "BACKTEST",
            "strategy_name": strategy_name,
            "symbol": symbol.upper(),
            "strategy_kind": strategy_kind,
            "param": param,
            "bars_total": int(px.size),
            "bars_research_70pct": int(is_px.size),
            "bars_locked_30pct": int(oos_px.size),
            "verdict": verdict,
            "ladder_rung": ladder_rung,
            "critic_review": critic_opinion,
            "failed_gates": failed_gates,
            "in_sample": is_perf,
            "buy_and_hold_is": bh_perf,
            "locked_oos": oos_perf,
            "skeptic_attacks": {
                "costs_2x": cost2x_perf,
                "lag_plus_1_bar": lag1_perf,
                "parameter_plateau": {"passed": plateau_ok, "neighbors": neighbor_sharpes},
                "shuffled_null": {"passed": beats_shuffled, "shuffled_mean_sharpe": round(shuffled_mean_sharpe, 4)},
            },
            "deflated_sharpe": dsr,
            "pine_script_v6": pine_code,
            "evaluated_at": now,
        }

        if persist_ledger:
            self._append_trial(
                {
                    "timestamp": now,
                    "strategy_name": strategy_name,
                    "symbol": symbol.upper(),
                    "strategy_kind": strategy_kind,
                    "param": param,
                    "verdict": verdict,
                    "is_sharpe": is_perf["sharpe"],
                    "oos_sharpe": oos_perf["sharpe"],
                    "cost2x_sharpe": cost2x_perf["sharpe"],
                    "lag1_sharpe": lag1_perf["sharpe"],
                    "dsr": dsr["dsr"],
                    "t_stat": dsr["t_stat"],
                    "max_dd": is_perf["max_drawdown"],
                    "failed_gates": ";".join(failed_gates),
                }
            )
            self._append_markdown_logs(report)

        return report

    def get_ledger_stats(self, *, limit: int = 30) -> dict[str, Any]:
        """Summarize trials.csv: total tested, survived, paper_only, killed & top kill reason."""
        if not self.trials_csv.exists():
            return {"tested": 0, "survived": 0, "paper_only": 0, "killed": 0, "top_kill_reason": "none", "recent": []}
        rows: list[dict[str, Any]] = []
        with self.trials_csv.open("r", encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                rows.append(dict(r))
        survived = sum(1 for r in rows if r.get("verdict") == "SURVIVES")
        paper = sum(1 for r in rows if r.get("verdict") == "PAPER_ONLY")
        killed = sum(1 for r in rows if r.get("verdict") == "KILLED")
        reason_counts: dict[str, int] = {}
        for r in rows:
            for g in str(r.get("failed_gates", "")).split(";"):
                g_clean = g.strip().split(" ")[0]
                if g_clean:
                    reason_counts[g_clean] = reason_counts.get(g_clean, 0) + 1
        top_reason = max(reason_counts.items(), key=lambda kv: kv[1])[0] if reason_counts else "none"
        return {
            "tested": len(rows),
            "survived": survived,
            "paper_only": paper,
            "killed": killed,
            "top_kill_reason": top_reason,
            "recent": rows[-limit:][::-1],
        }


def run_four_role_committee(
    *,
    symbol: str,
    bars: Sequence[dict[str, Any]],
    account_equity: float = 10_000.0,
    max_risk_pct: float = 1.0,
    cot_signal: str = "NEUTRAL",
    vix_structure: str = "CONTANGO",
) -> dict[str, Any]:
    """4-Role Adversarial Debate Committee (Gemini-TradingAgents / TradingAgents spec).

    Roles: Bull Researcher, Bear Researcher, Risk Manager, Asset Manager ->
    Judge outputs ENTER / ENTER_SMALLER / PASS with Entry, SL, TP1, TP2, Size,
    Invalidation Conditions, and explicit Points of Disagreement.
    """
    closed = list(bars[:-1]) if len(bars) > 25 else list(bars)
    if len(closed) < 25:
        raise ValueError("Need at least 25 bars for 4-role committee")

    closes = np.asarray([float(b["close"]) for b in closed], dtype=float)
    highs = np.asarray([float(b["high"]) for b in closed], dtype=float)
    lows = np.asarray([float(b["low"]) for b in closed], dtype=float)
    last_c = float(closes[-1])
    rets = np.diff(np.log(np.maximum(closes, 1e-12)))
    vol_info = ewma_vol(rets, ann_factor=252.0)
    ann_vol = max(0.05, float(vol_info["current_vol_ann"]))
    atr14 = float(np.mean(highs[-14:] - lows[-14:]))
    atr14 = max(atr14, last_c * 0.002)

    ret_20 = float(closes[-1] / max(closes[-21], 1e-12) - 1.0)
    ret_5 = float(closes[-1] / max(closes[-6], 1e-12) - 1.0)
    sma20 = float(np.mean(closes[-20:]))
    sma50 = float(np.mean(closes[-min(50, closes.size) :]))

    bull_score = 0
    bear_score = 0
    bull_args: list[str] = []
    bear_args: list[str] = []

    if last_c > sma20 and sma20 >= sma50:
        bull_score += 2
        bull_args.append(f"Price ({last_c:.4f}) trades above rising SMA20 ({sma20:.4f}) & SMA50 ({sma50:.4f}).")
    else:
        bear_score += 2
        bear_args.append(f"Price ({last_c:.4f}) is below trend stack SMA20 ({sma20:.4f}) / SMA50 ({sma50:.4f}).")

    if ret_20 > 0.01:
        bull_score += 1
        bull_args.append(f"20-bar momentum positive ({ret_20*100:+.2f}%).")
    elif ret_20 < -0.01:
        bear_score += 1
        bear_args.append(f"20-bar momentum negative ({ret_20*100:+.2f}%).")

    if ret_5 < -0.015 and ret_20 > 0:
        bear_args.append(f"Short-term pullback ({ret_5*100:+.2f}% over 5 bars) risks momentum fade.")
    elif ret_5 > 0.015 and ret_20 < 0:
        bull_args.append(f"Short-term rebound ({ret_5*100:+.2f}% over 5 bars) challenges bearish trend.")

    if "LONG" in cot_signal:
        bull_score += 1
        bull_args.append(f"Institutional CFTC COT positioning supportive ({cot_signal}).")
    elif "SHORT" in cot_signal:
        bear_score += 1
        bear_args.append(f"Institutional CFTC COT positioning bearish ({cot_signal}).")

    if vix_structure == "BACKWARDATION_STRESS":
        bear_score += 1
        bear_args.append("VIX term structure in BACKWARDATION_STRESS — elevated tail-risk regime.")

    # Risk & Asset Manager constraints (strict <= max_risk_pct cap in code)
    risk_pct_cap = min(1.0, max(0.10, float(max_risk_pct)))
    vol_scalar = min(1.0, 0.25 / max(ann_vol, 0.05))
    kelly_raw = kelly_continuous(abs(ret_20) * 6.0, 0.04, ann_vol)
    q_kelly = fractional_kelly(kelly_raw, fraction=0.25, cap=1.0)
    disagreements: list[str] = []
    if bull_score > 0 and bear_score > 0:
        disagreements.append(
            f"Bull ({bull_score}) vs Bear ({bear_score}) split: trend/COT vs short-term counter-move or vol regime."
        )
    if vix_structure == "BACKWARDATION_STRESS":
        disagreements.append("Risk Manager demands half-size due to VIX backwardation.")

    net = bull_score - bear_score
    if abs(net) >= 2 and vix_structure != "BACKWARDATION_STRESS":
        decision = "ENTER"
        eff_risk_pct = round(risk_pct_cap * vol_scalar, 3)
    elif abs(net) >= 1:
        decision = "ENTER_SMALLER"
        eff_risk_pct = round(risk_pct_cap * vol_scalar * 0.5, 3)
    else:
        decision = "PASS"
        eff_risk_pct = 0.0

    direction = "LONG" if net >= 0 else "SHORT"
    sl_dist = 1.5 * atr14
    sl = last_c - sl_dist if direction == "LONG" else last_c + sl_dist
    tp1 = last_c + 1.5 * sl_dist if direction == "LONG" else last_c - 1.5 * sl_dist
    tp2 = last_c + 3.0 * sl_dist if direction == "LONG" else last_c - 3.0 * sl_dist
    risk_usd = account_equity * (eff_risk_pct / 100.0)
    qty = risk_usd / max(sl_dist, 1e-9)

    invalidation = (
        f"Invalidate {direction} thesis if closed bar breaks {'below' if direction == 'LONG' else 'above'} "
        f"SL {sl:.5f} or EWMA vol spikes above {ann_vol*140:.1f}% ann."
    )
    return {
        "label": "PAPER",
        "symbol": symbol.upper(),
        "decision": decision,
        "direction": direction if decision != "PASS" else "FLAT",
        "entry": round(last_c, 6),
        "stop_loss": round(sl, 6),
        "take_profit_1": round(tp1, 6),
        "take_profit_2": round(tp2, 6),
        "position_size_units": round(qty, 4),
        "effective_risk_pct": eff_risk_pct,
        "hard_code_risk_cap_pct": risk_pct_cap,
        "quarter_kelly_leverage": round(q_kelly, 3),
        "ewma_vol_ann_pct": round(ann_vol * 100.0, 2),
        "roles": {
            "bull": {"score": bull_score, "arguments": bull_args},
            "bear": {"score": bear_score, "arguments": bear_args},
            "risk_manager": {
                "vol_scalar": round(vol_scalar, 3),
                "vix_structure": vix_structure,
                "verdict": "REDUCE_50PCT" if vix_structure == "BACKWARDATION_STRESS" else "APPROVED_WITH_CAP",
            },
            "asset_manager": {"risk_usd": round(risk_usd, 2), "max_risk_pct": risk_pct_cap},
        },
        "disagreements": disagreements,
        "invalidation_condition": invalidation,
        "evaluated_at": utc_now_iso(),
    }


# ---------------------------------------------------------------------------
# Opus-5.6 & Night-Desk Anti-Overfitting Gates + @kocer_eth AI Signal Hygiene
# ---------------------------------------------------------------------------

import json
import random
from statistics import NormalDist

_EULER_GAMMA = 0.5772156649015329


def compute_moving_luck_bar(num_trials: int) -> dict[str, float]:
    """Bailey-Borwein-Lopez de Prado-Zhu moving luck bar + Night-Desk Bonferroni moving bar."""
    n = max(1, int(num_trials))
    nd = NormalDist()
    if n <= 1:
        luck_bar = 0.0
        bonf_bar = 1.6449
    else:
        p1 = max(1e-12, min(1.0 - 1e-12, 1.0 - 1.0 / n))
        p2 = max(1e-12, min(1.0 - 1e-12, 1.0 - 1.0 / (n * math.e)))
        luck_bar = (1.0 - _EULER_GAMMA) * nd.inv_cdf(p1) + _EULER_GAMMA * nd.inv_cdf(p2)
        bonf_p = max(1e-12, min(1.0 - 1e-12, 0.95 ** (1.0 / n)))
        bonf_bar = nd.inv_cdf(bonf_p)
    required_t = max(3.0, luck_bar, bonf_bar)
    return {
        "trials_count": float(n),
        "luck_bar_t": round(luck_bar, 4),
        "bonferroni_t": round(bonf_bar, 4),
        "required_t_stat": round(required_t, 4),
    }


def compute_leave_best_chunk_out_tstat(
    returns: Sequence[float],
    *,
    chunk_size: int = 21,
) -> dict[str, Any]:
    """Night-Desk single-lucky-month check + t > 8 lookahead leakage warning."""
    arr = np.asarray([float(r) for r in returns], dtype=float)
    if arr.size < 10:
        return {"full_t_stat": 0.0, "leave_best_out_t_stat": 0.0, "lookahead_warning": False, "passed": False}

    def _tstat(x: np.ndarray) -> float:
        if x.size < 3:
            return 0.0
        sd = float(np.std(x, ddof=1))
        return float(np.mean(x) / sd * math.sqrt(x.size)) if sd > 1e-12 else 0.0

    full_t = _tstat(arr)
    cs = max(5, min(int(chunk_size), max(5, arr.size // 4)))
    best_idx = 0
    best_sum = -1e18
    for i in range(0, arr.size, cs):
        s = float(np.sum(arr[i : i + cs]))
        if s > best_sum:
            best_sum = s
            best_idx = i
    trimmed = np.concatenate([arr[:best_idx], arr[best_idx + cs :]])
    lbo_t = _tstat(trimmed)
    return {
        "full_t_stat": round(full_t, 3),
        "leave_best_out_t_stat": round(lbo_t, 3),
        "best_chunk_return_pct": round(best_sum * 100.0, 2),
        "lookahead_warning": full_t > 8.0,
        "passed": (lbo_t >= 1.5) and (full_t <= 8.0),
    }


def evaluate_challenger_vs_champion(
    *,
    challenger_returns: Sequence[float],
    champion_returns: Sequence[float],
    total_trials: int,
) -> dict[str, Any]:
    """Opus-5.6 3-part Challenger vs Champion promotion gate (`coach/promote.py`).

    Promotes ONLY if:
      1. t(challenger) > max(3.0, luck_bar(total_trials))
      2. t(challenger - champion) > 2.0 (paired return outperformance)
      3. max_drawdown(challenger) <= 1.2 * max_drawdown(champion)
    """
    ch = np.asarray([float(x) for x in challenger_returns], dtype=float)
    cp = np.asarray([float(x) for x in champion_returns], dtype=float)
    m = min(ch.size, cp.size)
    if m < 10:
        return {"promote": False, "reason": "INSUFFICIENT_PAIRED_SAMPLES", "samples": int(m)}

    ch = ch[:m]
    cp = cp[:m]
    diff = ch - cp

    def _t(x: np.ndarray) -> float:
        sd = float(np.std(x, ddof=1))
        return float(np.mean(x) / sd * math.sqrt(x.size)) if sd > 1e-12 else 0.0

    def _mdd(x: np.ndarray) -> float:
        eq = np.cumprod(1.0 + np.clip(x, -0.95, 5.0))
        peak = np.maximum.accumulate(eq)
        dd = (peak - eq) / np.maximum(peak, 1e-12)
        return float(np.max(dd)) if dd.size else 0.0

    bars = compute_moving_luck_bar(total_trials)
    t_ch = _t(ch)
    t_diff = _t(diff)
    mdd_ch = _mdd(ch)
    mdd_cp = max(_mdd(cp), 1e-4)

    g1 = t_ch > bars["required_t_stat"]
    g2 = t_diff > 2.0
    g3 = mdd_ch <= 1.2 * mdd_cp
    promote = g1 and g2 and g3
    failed = []
    if not g1:
        failed.append(f"t_challenger({t_ch:.2f}) <= required({bars['required_t_stat']:.2f})")
    if not g2:
        failed.append(f"t_diff({t_diff:.2f}) <= 2.00")
    if not g3:
        failed.append(f"mdd_challenger({mdd_ch*100:.1f}%) > 1.2x champion({mdd_cp*100:.1f}%)")

    return {
        "promote": promote,
        "samples": int(m),
        "t_challenger": round(t_ch, 3),
        "required_t_stat": bars["required_t_stat"],
        "t_diff_vs_champion": round(t_diff, 3),
        "challenger_max_dd_pct": round(mdd_ch * 100.0, 2),
        "champion_max_dd_pct": round(mdd_cp * 100.0, 2),
        "gates": {"beats_luck_bar": g1, "beats_champion_t2": g2, "drawdown_within_120pct": g3},
        "failed_reasons": failed,
    }


class ResearchFocusBandit:
    """Thompson-sampling research focus selector over ['new_ideas', 'entries', 'exits', 'costs']."""

    ARMS: tuple[str, ...] = ("new_ideas", "entries", "exits", "costs")

    def __init__(self, state_path: Path) -> None:
        self.state_path = state_path.resolve()
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self._state: dict[str, dict[str, int]] = self._load()

    def _load(self) -> dict[str, dict[str, int]]:
        default = {arm: {"wins": 0, "losses": 0} for arm in self.ARMS}
        if not self.state_path.exists():
            return default
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            for arm in self.ARMS:
                if arm in raw and isinstance(raw[arm], dict):
                    default[arm] = {
                        "wins": max(0, int(raw[arm].get("wins", 0))),
                        "losses": max(0, int(raw[arm].get("losses", 0))),
                    }
        except Exception:
            pass
        return default

    def _save(self) -> None:
        self.state_path.write_text(json.dumps(self._state, indent=2), encoding="utf-8")

    def record_outcome(self, arm: str, *, won: bool) -> dict[str, Any]:
        if arm not in self._state:
            raise ValueError(f"Unknown research focus arm: {arm}")
        key = "wins" if won else "losses"
        self._state[arm][key] += 1
        self._save()
        return self.get_status()

    def select_next_focus(self, *, seed: int | None = None) -> dict[str, Any]:
        rng = random.Random(seed) if seed is not None else random.Random()
        draws: dict[str, float] = {}
        for arm, stats in self._state.items():
            draws[arm] = round(rng.betavariate(1 + stats["wins"], 1 + stats["losses"]), 4)
        chosen = max(draws, key=lambda a: draws[a])
        return {
            "chosen_focus": chosen,
            "thompson_draws": draws,
            "arms": dict(self._state),
        }

    def get_status(self) -> dict[str, Any]:
        return {"arms": dict(self._state), "updated_at": utc_now_iso()}


def verify_quote_and_score(
    *,
    source_text: str,
    verbatim_quote: str,
    score: float,
    relevance: float,
    novelty: float,
    model_version: str = "deterministic",
) -> dict[str, Any]:
    """@kocer_eth quote-verification rule: `No match, no score`. Signal = score * relevance * novelty."""
    quote_clean = verbatim_quote.strip()
    matched = bool(quote_clean) and (quote_clean.lower() in source_text.lower())
    s_clamped = max(-2.0, min(2.0, float(score)))
    rel_clamped = max(0.0, min(1.0, float(relevance)))
    nov_clamped = max(0.0, min(1.0, float(novelty)))
    signal = (s_clamped * rel_clamped * nov_clamped) if matched else 0.0
    return {
        "quote_verified": matched,
        "signal": round(signal, 4),
        "score": round(s_clamped, 3),
        "relevance": round(rel_clamped, 3),
        "novelty": round(nov_clamped, 3),
        "model_version": model_version,
        "reason": "VERIFIED" if matched else "REJECTED_QUOTE_NOT_FOUND_IN_SOURCE",
    }


def effective_sample_size(n_runs: int, error_correlation: float) -> float:
    """@kocer_eth repeated-LLM opinion correlation adjustment: n_eff = n / (1 + (n - 1) * rho)."""
    n = max(1, int(n_runs))
    rho = max(0.0, min(0.99, float(error_correlation)))
    return round(n / (1.0 + (n - 1) * rho), 3)


def token_adjusted_breakeven_hit_rate(
    *,
    win_pct: float,
    loss_pct: float,
    trade_cost_pct: float,
    token_cost_usd: float,
    position_notional_usd: float,
) -> dict[str, Any]:
    """@kocer_eth break-even hit rate including fees, slippage AND fixed LLM token cost per trade."""
    w = max(1e-6, float(win_pct) / 100.0)
    l_val = max(1e-6, float(loss_pct) / 100.0)
    notional = max(1.0, float(position_notional_usd))
    token_pct = max(0.0, float(token_cost_usd)) / notional
    total_cost = max(0.0, float(trade_cost_pct) / 100.0) + token_pct
    p_be = min(1.0, (l_val + total_cost) / (w + l_val))
    return {
        "win_pct": round(w * 100.0, 3),
        "loss_pct": round(l_val * 100.0, 3),
        "trade_cost_pct": round(float(trade_cost_pct), 4),
        "token_cost_pct": round(token_pct * 100.0, 4),
        "total_cost_pct": round(total_cost * 100.0, 4),
        "breakeven_hit_rate_pct": round(p_be * 100.0, 2),
    }


EXAM_CUTOFF_DATE = "2026-11-01"


def sharpe_losing_year_probability(sharpe: float) -> float:
    """Probability of a losing year for a Gaussian return stream with annualized Sharpe ratio (@0xNevsky Part 2)."""
    return round(NormalDist().cdf(-float(sharpe)) * 100.0, 2)


def run_coach_trade_autopsy(
    closed_trades: Sequence[dict[str, Any]],
    *,
    max_slippage_gap_pct: float = 0.10,
    lessons_path: Path | None = None,
) -> dict[str, Any]:
    """Coach Nightly Trade Autopsy (@0xNevsky Part 4: slippage gap, win/PF, 1 testable lesson, 3-win skill graduation)."""
    trades = list(closed_trades)
    total = len(trades)
    if total == 0:
        return {
            "trades_analyzed": 0,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "net_pnl_usd": 0.0,
            "avg_slippage_gap_pct": 0.0,
            "slippage_kill_switch_tripped": False,
            "exam_cutoff_date": EXAM_CUTOFF_DATE,
            "top_exit_reason": "NONE",
            "lesson_of_the_day": "No closed isolated-lab paper trades yet — run paper cycles to build a statistically valid autopsy sample.",
            "graduated_skills": [],
            "sharpe_losing_year_ref": {
                "sharpe_0_5": sharpe_losing_year_probability(0.5),
                "sharpe_1_0": sharpe_losing_year_probability(1.0),
                "sharpe_2_0": sharpe_losing_year_probability(2.0),
                "sharpe_3_0": sharpe_losing_year_probability(3.0),
            },
            "updated_at": utc_now_iso(),
        }

    pnls = [float(t.get("realized_pnl_usd", t.get("net_pnl_usd", 0.0)) or 0.0) for t in trades]
    wins = [p for p in pnls if p > 0.0]
    losses = [abs(p) for p in pnls if p < 0.0]
    win_rate = (len(wins) / total) * 100.0
    gross_win = sum(wins)
    gross_loss = sum(losses)
    pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (3.0 if gross_win > 0 else 0.0)
    net_pnl = sum(pnls)

    # Measure expected vs actual fill drift if present; else infer conservative 0.03% paper baseline
    slip_gaps: list[float] = []
    exit_counts: dict[str, int] = {}
    for t in trades:
        exp_px = float(t.get("expected_fill_price") or 0.0)
        act_px = float(t.get("entry_price") or 0.0)
        if exp_px > 0.0 and act_px > 0.0:
            slip_gaps.append(abs(act_px - exp_px) / exp_px * 100.0)
        elif t.get("slippage_pct") is not None:
            slip_gaps.append(abs(float(t["slippage_pct"])))
        reason = str(t.get("exit_reason") or "CLOSED").upper()
        exit_counts[reason] = exit_counts.get(reason, 0) + 1

    avg_slip = sum(slip_gaps) / len(slip_gaps) if slip_gaps else 0.03
    slip_tripped = avg_slip > float(max_slippage_gap_pct)
    top_exit = max(exit_counts, key=lambda k: exit_counts[k]) if exit_counts else "CLOSED"

    # Generate ONE concrete, testable Coach lesson (per @0xNevsky Part 4)
    if slip_tripped:
        lesson = f"Slippage gap ({avg_slip:.3f}%) breached {max_slippage_gap_pct:.2f}% kill bar — switch entries to passive post-only limit orders or tighten max spread cap."
        lesson_key = "PASSIVE_MAKER_SLIPPAGE_GUARD"
    elif win_rate < 40.0 and pf < 1.1:
        lesson = f"Win rate ({win_rate:.1f}%) & PF ({pf:.2f}) are below hurdle — raise closed-candle confluence entry floor from 70 to 78 and block VOLATILE cones."
        lesson_key = "RAISE_CONFLUENCE_THRESHOLD"
    elif "STOP" in top_exit and len(losses) >= len(wins):
        lesson = f"Most exits hit {top_exit} — widen initial stop to 1.5× ATR14 and auto-trail SL to entry once T1 (+1.5R) fills."
        lesson_key = "T1_BREAKEVEN_AUTO_TRAIL"
    else:
        lesson = f"Edge holding (WR {win_rate:.1f}%, PF {pf:.2f}) — preserve Champion parameters and hold 5/5 confluence runners to T2 (+3.6R)."
        lesson_key = "HOLD_5OF5_RUNNERS_TO_T2"

    # Track 3-win skill graduation if a writable path is supplied
    graduated: list[dict[str, Any]] = []
    if lessons_path is not None:
        try:
            lessons_path.parent.mkdir(parents=True, exist_ok=True)
            ledger = json.loads(lessons_path.read_text(encoding="utf-8")) if lessons_path.exists() else {}
            rec = ledger.get(lesson_key, {"lesson": lesson, "wins": 0, "runs": 0, "graduated": False})
            rec["runs"] = int(rec.get("runs", 0)) + 1
            if net_pnl > 0.0 and not slip_tripped:
                rec["wins"] = int(rec.get("wins", 0)) + 1
            rec["graduated"] = rec["wins"] >= 3
            rec["lesson"] = lesson
            rec["updated_at"] = utc_now_iso()
            ledger[lesson_key] = rec
            lessons_path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
            graduated = [{"id": k, **v} for k, v in ledger.items() if v.get("graduated")]
        except Exception:
            pass

    return {
        "trades_analyzed": total,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(win_rate, 1),
        "profit_factor": round(pf, 2),
        "net_pnl_usd": round(net_pnl, 2),
        "avg_slippage_gap_pct": round(avg_slip, 3),
        "max_slippage_gap_pct": float(max_slippage_gap_pct),
        "slippage_kill_switch_tripped": slip_tripped,
        "exam_cutoff_date": EXAM_CUTOFF_DATE,
        "top_exit_reason": top_exit,
        "exit_breakdown": exit_counts,
        "lesson_key": lesson_key,
        "lesson_of_the_day": lesson,
        "graduated_skills": graduated,
        "sharpe_losing_year_ref": {
            "sharpe_0_5": sharpe_losing_year_probability(0.5),
            "sharpe_1_0": sharpe_losing_year_probability(1.0),
            "sharpe_2_0": sharpe_losing_year_probability(2.0),
            "sharpe_3_0": sharpe_losing_year_probability(3.0),
        },
        "updated_at": utc_now_iso(),
    }


