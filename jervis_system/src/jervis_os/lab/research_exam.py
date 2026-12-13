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
