"""Full MT5-Report-grade analytics and Daily/Weekly/Monthly journal rollup engine."""

from __future__ import annotations

import calendar
import math
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from .models import ClosedTradeRecord


def classify_outcome(net_profit: float, breakeven_threshold: float = 5.0) -> str:
    """Classify a closed trade into WIN, LOSS, or BREAKEVEN."""
    if abs(net_profit) <= breakeven_threshold:
        return "BREAKEVEN"
    return "WIN" if net_profit > 0.0 else "LOSS"


def _linear_regression_correlation(values: Sequence[float]) -> float:
    """Compute MT5 Linear Regression Correlation (r in [-1, 1]) of equity curve vs time."""
    n = len(values)
    if n < 2:
        return 0.0
    xs = list(range(1, n + 1))
    mean_x = sum(xs) / n
    mean_y = sum(values) / n
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, values, strict=True))
    var_x = sum((x - mean_x) ** 2 for x in xs)
    var_y = sum((y - mean_y) ** 2 for y in values)
    denom = math.sqrt(var_x * var_y)
    if denom <= 1e-12:
        return 0.0
    return max(-1.0, min(1.0, cov / denom))


def _z_score(outcomes: Sequence[bool]) -> tuple[float, float]:
    """Compute MT5 runs-test Z-Score and confidence % for win/loss streak clustering."""
    n = len(outcomes)
    if n < 3:
        return 0.0, 0.0
    wins = sum(1 for ok in outcomes if ok)
    losses = n - wins
    if wins == 0 or losses == 0:
        return 0.0, 0.0
    runs = 1
    for idx in range(1, n):
        if outcomes[idx] != outcomes[idx - 1]:
            runs += 1
    p = 2.0 * wins * losses
    if p <= n or n <= 1:
        return 0.0, 0.0
    denom = math.sqrt((p * (p - n)) / (n - 1))
    if denom <= 1e-12:
        return 0.0, 0.0
    z = (n * (runs - 0.5) - p) / denom
    # Convert |z| to standard normal two-tailed confidence %
    confidence = math.erf(abs(z) / math.sqrt(2.0)) * 100.0
    return z, confidence


def compute_mt5_report(
    trades: Sequence[ClosedTradeRecord],
    *,
    initial_deposit: float = 0.0,
) -> dict[str, Any]:
    """Compute full MT5 Trading Report metrics, curves, and dimensional breakdowns."""
    ordered = sorted(trades, key=lambda t: t.close_time)
    total = len(ordered)
    base_balance = initial_deposit if initial_deposit > 0 else 100000.0

    gross_profit = sum(t.net_profit for t in ordered if t.net_profit > 0)
    gross_loss = sum(t.net_profit for t in ordered if t.net_profit < 0)  # negative
    total_net = sum(t.net_profit for t in ordered)
    total_raw_gross = sum(t.gross_profit for t in ordered)
    total_commission = sum(t.commission for t in ordered)
    total_swap = sum(t.swap for t in ordered)
    total_fee = sum(t.fee for t in ordered)
    total_costs = total_commission + total_swap + total_fee

    wins = [t for t in ordered if t.outcome == "WIN"]
    losses = [t for t in ordered if t.outcome == "LOSS"]
    breakevens = [t for t in ordered if t.outcome == "BREAKEVEN"]

    win_count = len(wins)
    loss_count = len(losses)
    be_count = len(breakevens)
    win_rate = (win_count / total * 100.0) if total else 0.0
    loss_rate = (loss_count / total * 100.0) if total else 0.0
    be_rate = (be_count / total * 100.0) if total else 0.0

    profit_factor = (
        (gross_profit / abs(gross_loss))
        if abs(gross_loss) > 1e-9
        else (99.99 if gross_profit > 0 else 0.0)
    )
    expected_payoff = (total_net / total) if total else 0.0
    avg_win = (sum(t.net_profit for t in wins) / win_count) if win_count else 0.0
    avg_loss = (sum(t.net_profit for t in losses) / loss_count) if loss_count else 0.0
    payoff_ratio = (avg_win / abs(avg_loss)) if abs(avg_loss) > 1e-9 else 0.0
    largest_win = max((t.net_profit for t in wins), default=0.0)
    largest_loss = min((t.net_profit for t in losses), default=0.0)
    avg_duration = (sum(t.duration_minutes for t in ordered) / total) if total else 0.0

    r_vals = [t.r_multiple for t in ordered if t.r_multiple is not None]
    avg_r = (sum(r_vals) / len(r_vals)) if r_vals else 0.0
    total_r = sum(r_vals)

    # Equity curve, drawdown, and consecutive streaks
    running = base_balance
    peak = base_balance
    max_dd_cash = 0.0
    max_dd_pct = 0.0
    equity_curve: list[dict[str, Any]] = []
    balance_series: list[float] = [base_balance]
    if ordered:
        equity_curve.append(
            {
                "index": 0,
                "position_id": 0,
                "time": ordered[0].open_time,
                "label": ordered[0].open_time[:16].replace("T", " "),
                "balance": round(base_balance, 2),
                "cum_pnl": 0.0,
                "cum_r": 0.0,
                "return_pct": 0.0,
                "drawdown_pct": 0.0,
                "drawdown_cash": 0.0,
                "trade_pnl": 0.0,
                "r_multiple": 0.0,
                "symbol": "Start",
                "direction": "",
                "outcome": "START",
                "bot": "",
            }
        )

    cur_win_streak = 0
    cur_win_cash = 0.0
    max_consec_wins = 0
    max_consec_wins_cash = 0.0
    cur_loss_streak = 0
    cur_loss_cash = 0.0
    max_consec_losses = 0
    max_consec_losses_cash = 0.0

    returns: list[float] = []
    cum_r = 0.0
    for idx, trade in enumerate(ordered, start=1):
        prev_bal = running
        running += trade.net_profit
        cum_r += float(trade.r_multiple or 0.0)
        balance_series.append(running)
        if prev_bal > 0:
            returns.append(trade.net_profit / prev_bal)
        if running > peak:
            peak = running
        dd_cash = peak - running
        dd_pct = (dd_cash / peak * 100.0) if peak > 0 else 0.0
        if dd_cash > max_dd_cash:
            max_dd_cash = dd_cash
        if dd_pct > max_dd_pct:
            max_dd_pct = dd_pct

        equity_curve.append(
            {
                "index": idx,
                "position_id": trade.position_id,
                "time": trade.close_time,
                "label": trade.close_time[:16].replace("T", " "),
                "balance": round(running, 2),
                "cum_pnl": round(running - base_balance, 2),
                "cum_r": round(cum_r, 2),
                "return_pct": round(((running - base_balance) / base_balance) * 100.0, 2)
                if base_balance > 0
                else 0.0,
                "drawdown_pct": round(-dd_pct, 2),
                "drawdown_cash": round(-dd_cash, 2),
                "trade_pnl": round(trade.net_profit, 2),
                "r_multiple": trade.r_multiple,
                "symbol": trade.canonical_symbol or trade.symbol,
                "direction": trade.direction,
                "outcome": trade.outcome,
                "bot": trade.bot,
            }
        )

        if trade.net_profit > 0:
            cur_win_streak += 1
            cur_win_cash += trade.net_profit
            cur_loss_streak = 0
            cur_loss_cash = 0.0
            if cur_win_streak > max_consec_wins or (
                cur_win_streak == max_consec_wins and cur_win_cash > max_consec_wins_cash
            ):
                max_consec_wins = cur_win_streak
                max_consec_wins_cash = cur_win_cash
        elif trade.net_profit < 0:
            cur_loss_streak += 1
            cur_loss_cash += trade.net_profit
            cur_win_streak = 0
            cur_win_cash = 0.0
            if cur_loss_streak > max_consec_losses or (
                cur_loss_streak == max_consec_losses and cur_loss_cash < max_consec_losses_cash
            ):
                max_consec_losses = cur_loss_streak
                max_consec_losses_cash = cur_loss_cash

    recovery_factor = (total_net / max_dd_cash) if max_dd_cash > 1e-9 else (
        99.99 if total_net > 0 else 0.0
    )
    sharpe = 0.0
    if len(returns) >= 2:
        mean_r = sum(returns) / len(returns)
        var_r = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)
        std_r = math.sqrt(var_r)
        if std_r > 1e-12:
            sharpe = (mean_r / std_r) * math.sqrt(len(returns))

    lr_corr = _linear_regression_correlation(balance_series)
    z_val, z_conf = _z_score([t.net_profit > 0 for t in ordered if t.net_profit != 0])

    # Long vs Short
    longs = [t for t in ordered if t.direction == "BUY"]
    shorts = [t for t in ordered if t.direction == "SELL"]
    long_wins = sum(1 for t in longs if t.outcome == "WIN")
    short_wins = sum(1 for t in shorts if t.outcome == "WIN")

    # Symbol breakdown
    by_sym: dict[str, list[ClosedTradeRecord]] = defaultdict(list)
    for t in ordered:
        by_sym[t.canonical_symbol or t.symbol].append(t)

    symbol_stats: list[dict[str, Any]] = []
    for sym, sym_trades in sorted(by_sym.items()):
        s_net = sum(x.net_profit for x in sym_trades)
        s_gp = sum(x.net_profit for x in sym_trades if x.net_profit > 0)
        s_gl = sum(x.net_profit for x in sym_trades if x.net_profit < 0)
        s_wins = sum(1 for x in sym_trades if x.outcome == "WIN")
        s_losses = sum(1 for x in sym_trades if x.outcome == "LOSS")
        s_be = sum(1 for x in sym_trades if x.outcome == "BREAKEVEN")
        s_comm = sum(x.commission + x.swap + x.fee for x in sym_trades)
        s_pf = (s_gp / abs(s_gl)) if abs(s_gl) > 1e-9 else (99.99 if s_gp > 0 else 0.0)
        symbol_stats.append(
            {
                "symbol": sym,
                "trades": len(sym_trades),
                "wins": s_wins,
                "losses": s_losses,
                "breakevens": s_be,
                "win_rate": round((s_wins / len(sym_trades)) * 100.0, 1),
                "net_profit": round(s_net, 2),
                "avg_profit": round(s_net / len(sym_trades), 2),
                "profit_factor": round(s_pf, 2),
                "costs": round(s_comm, 2),
            }
        )
    symbol_stats.sort(key=lambda r: float(r["net_profit"]), reverse=True)

    # Hourly (UTC open hour) & Weekday breakdowns
    hourly: dict[int, list[ClosedTradeRecord]] = defaultdict(list)
    weekdays: dict[int, list[ClosedTradeRecord]] = defaultdict(list)
    for t in ordered:
        try:
            dt = datetime.fromisoformat(t.open_time.replace("Z", "+00:00")).astimezone(UTC)
            hourly[dt.hour].append(t)
            weekdays[dt.weekday()].append(t)
        except ValueError:
            continue

    hourly_stats = [
        {
            "hour_utc": h,
            "label": f"{h:02d}:00",
            "trades": len(hourly[h]),
            "wins": sum(1 for x in hourly[h] if x.outcome == "WIN"),
            "net_profit": round(sum(x.net_profit for x in hourly[h]), 2),
        }
        for h in range(24)
        if hourly[h]
    ]

    day_names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    weekday_stats = [
        {
            "weekday": d,
            "label": day_names[d],
            "trades": len(weekdays[d]),
            "wins": sum(1 for x in weekdays[d] if x.outcome == "WIN"),
            "net_profit": round(sum(x.net_profit for x in weekdays[d]), 2),
        }
        for d in range(7)
        if weekdays[d]
    ]

    # Bot comparison breakdown
    by_bot: dict[str, list[ClosedTradeRecord]] = defaultdict(list)
    for t in ordered:
        by_bot[t.bot].append(t)
    bot_breakdown = {
        b: {
            "trades": len(items),
            "wins": sum(1 for x in items if x.outcome == "WIN"),
            "losses": sum(1 for x in items if x.outcome == "LOSS"),
            "breakevens": sum(1 for x in items if x.outcome == "BREAKEVEN"),
            "win_rate": round(
                (
                    (sum(1 for x in items if x.outcome == "WIN") / len(items) * 100.0)
                    if items
                    else 0.0
                ),
                1,
            ),
            "net_profit": round(sum(x.net_profit for x in items), 2),
        }
        for b, items in by_bot.items()
    }

    # Daily P&L series + Day Win % (TradeZella-style daily stats)
    by_day_map: dict[str, list[ClosedTradeRecord]] = defaultdict(list)
    for t in ordered:
        day_str = t.close_time[:10]
        if day_str:
            by_day_map[day_str].append(t)

    daily_pnl_series: list[dict[str, Any]] = []
    running_daily_pnl = 0.0
    winning_days = 0
    losing_days = 0
    be_days = 0
    for day_str in sorted(by_day_map.keys()):
        ditems = by_day_map[day_str]
        dnet = sum(x.net_profit for x in ditems)
        running_daily_pnl += dnet
        dr = sum(float(x.r_multiple or 0.0) for x in ditems)
        dwins = sum(1 for x in ditems if x.outcome == "WIN")
        dlosses = sum(1 for x in ditems if x.outcome == "LOSS")
        if dnet > 5.0:
            winning_days += 1
        elif dnet < -5.0:
            losing_days += 1
        else:
            be_days += 1
        daily_pnl_series.append(
            {
                "date": day_str,
                "trades": len(ditems),
                "wins": dwins,
                "losses": dlosses,
                "win_rate": round((dwins / len(ditems)) * 100.0, 1) if ditems else 0.0,
                "net_profit": round(dnet, 2),
                "cum_pnl": round(running_daily_pnl, 2),
                "balance": round(base_balance + running_daily_pnl, 2),
                "return_pct": round((dnet / base_balance) * 100.0, 2)
                if base_balance > 0
                else 0.0,
                "r_total": round(dr, 2),
            }
        )

    trading_days = len(daily_pnl_series)
    day_win_rate = (winning_days / trading_days * 100.0) if trading_days else 0.0
    avg_daily_pnl = (total_net / trading_days) if trading_days else 0.0
    best_day = max((d["net_profit"] for d in daily_pnl_series), default=0.0)
    worst_day = min((d["net_profit"] for d in daily_pnl_series), default=0.0)

    # Playbook / Setup breakdown
    by_setup: dict[str, list[ClosedTradeRecord]] = defaultdict(list)
    for t in ordered:
        label = (t.setup_tag or t.comment or "Unlabeled").strip() or "Unlabeled"
        by_setup[label].append(t)

    setup_stats: list[dict[str, Any]] = []
    for setup_name, sitems in by_setup.items():
        s_net = sum(x.net_profit for x in sitems)
        s_gp = sum(x.net_profit for x in sitems if x.net_profit > 0)
        s_gl = sum(x.net_profit for x in sitems if x.net_profit < 0)
        s_wins = sum(1 for x in sitems if x.outcome == "WIN")
        s_losses = sum(1 for x in sitems if x.outcome == "LOSS")
        s_rvals = [x.r_multiple for x in sitems if x.r_multiple is not None]
        s_pf = (s_gp / abs(s_gl)) if abs(s_gl) > 1e-9 else (99.99 if s_gp > 0 else 0.0)
        setup_stats.append(
            {
                "setup": setup_name,
                "trades": len(sitems),
                "wins": s_wins,
                "losses": s_losses,
                "win_rate": round((s_wins / len(sitems)) * 100.0, 1) if sitems else 0.0,
                "avg_r": round(sum(s_rvals) / len(s_rvals), 2) if s_rvals else 0.0,
                "profit_factor": round(s_pf, 2),
                "net_profit": round(s_net, 2),
            }
        )
    setup_stats.sort(key=lambda r: float(r["net_profit"]), reverse=True)

    # 6-Pillar Performance Score (TradeZella-style composite 0..100)
    if total == 0:
        zella_score: dict[str, Any] = {
            "score": 0.0,
            "win_pct": 0.0,
            "profit_factor": 0.0,
            "avg_win_loss": 0.0,
            "recovery_factor": 0.0,
            "max_drawdown": 0.0,
            "consistency": 0.0,
        }
    else:
        sc_win = min(100.0, max(0.0, (win_rate / 65.0) * 100.0))
        sc_pf = min(100.0, max(0.0, (min(profit_factor, 3.5) / 2.6) * 100.0))
        effective_ratio = payoff_ratio if payoff_ratio > 0 else (2.5 if win_count > 0 else 0.0)
        sc_ratio = min(100.0, max(0.0, (effective_ratio / 2.0) * 100.0))
        sc_rf = min(100.0, max(0.0, (min(recovery_factor, 5.0) / 3.5) * 100.0))
        sc_dd = min(100.0, max(0.0, 100.0 - (max_dd_pct * 7.5)))
        sc_cons = min(
            100.0,
            max(
                0.0,
                ((max(0.0, lr_corr) * 60.0) + (day_win_rate * 0.4)),
            ),
        )
        composite = (
            sc_win * 0.18
            + sc_pf * 0.22
            + sc_ratio * 0.16
            + sc_rf * 0.14
            + sc_dd * 0.15
            + sc_cons * 0.15
        )
        zella_score = {
            "score": round(composite, 1),
            "win_pct": round(sc_win, 1),
            "profit_factor": round(sc_pf, 1),
            "avg_win_loss": round(sc_ratio, 1),
            "recovery_factor": round(sc_rf, 1),
            "max_drawdown": round(sc_dd, 1),
            "consistency": round(sc_cons, 1),
        }

    return {
        "summary": {
            "base_balance": round(base_balance, 2),
            "total_trades": total,
            "wins": win_count,
            "losses": loss_count,
            "breakevens": be_count,
            "win_rate": round(win_rate, 2),
            "loss_rate": round(loss_rate, 2),
            "breakeven_rate": round(be_rate, 2),
            "total_net_profit": round(total_net, 2),
            "return_pct": round((total_net / base_balance) * 100.0, 2) if base_balance > 0 else 0.0,
            "gross_profit": round(gross_profit, 2),
            "gross_loss": round(gross_loss, 2),
            "raw_gross_profit": round(total_raw_gross, 2),
            "total_commission": round(total_commission, 2),
            "total_swap": round(total_swap, 2),
            "total_costs": round(total_costs, 2),
            "profit_factor": round(profit_factor, 2),
            "expected_payoff": round(expected_payoff, 2),
            "recovery_factor": round(recovery_factor, 2),
            "sharpe_ratio": round(sharpe, 2),
            "lr_correlation": round(lr_corr, 3),
            "z_score": round(z_val, 2),
            "z_confidence": round(z_conf, 1),
            "avg_win": round(avg_win, 2),
            "avg_loss": round(avg_loss, 2),
            "payoff_ratio": round(payoff_ratio, 2),
            "largest_win": round(largest_win, 2),
            "largest_loss": round(largest_loss, 2),
            "max_drawdown_cash": round(max_dd_cash, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "max_consec_wins": max_consec_wins,
            "max_consec_wins_cash": round(max_consec_wins_cash, 2),
            "max_consec_losses": max_consec_losses,
            "max_consec_losses_cash": round(max_consec_losses_cash, 2),
            "avg_duration_minutes": round(avg_duration, 1),
            "avg_r": round(avg_r, 2),
            "total_r": round(total_r, 2),
            "trading_days": trading_days,
            "winning_days": winning_days,
            "losing_days": losing_days,
            "breakeven_days": be_days,
            "day_win_rate": round(day_win_rate, 1),
            "avg_daily_pnl": round(avg_daily_pnl, 2),
            "best_day": round(best_day, 2),
            "worst_day": round(worst_day, 2),
            "long_trades": len(longs),
            "long_win_rate": round((long_wins / len(longs) * 100.0) if longs else 0.0, 1),
            "long_net_profit": round(sum(t.net_profit for t in longs), 2),
            "short_trades": len(shorts),
            "short_win_rate": round((short_wins / len(shorts) * 100.0) if shorts else 0.0, 1),
            "short_net_profit": round(sum(t.net_profit for t in shorts), 2),
        },
        "zella_score": zella_score,
        "equity_curve": equity_curve,
        "daily_pnl_series": daily_pnl_series,
        "symbol_stats": symbol_stats,
        "setup_stats": setup_stats,
        "hourly_stats": hourly_stats,
        "weekday_stats": weekday_stats,
        "bot_breakdown": bot_breakdown,
    }


def _aggregate_period(items: Sequence[ClosedTradeRecord]) -> dict[str, Any]:
    total = len(items)
    wins = sum(1 for t in items if t.outcome == "WIN")
    losses = sum(1 for t in items if t.outcome == "LOSS")
    bes = sum(1 for t in items if t.outcome == "BREAKEVEN")
    net = sum(t.net_profit for t in items)
    gross = sum(t.gross_profit for t in items)
    costs = sum(t.commission + t.swap + t.fee for t in items)
    r_total = sum(float(t.r_multiple or 0.0) for t in items)
    reviewed = sum(1 for t in items if t.reviewed)
    return {
        "trades": total,
        "wins": wins,
        "losses": losses,
        "breakevens": bes,
        "win_rate": round((wins / total * 100.0) if total else 0.0, 1),
        "gross_profit": round(gross, 2),
        "costs": round(costs, 2),
        "net_profit": round(net, 2),
        "r_total": round(r_total, 2),
        "reviewed": reviewed,
    }


def build_journal_summary(
    trades: Sequence[ClosedTradeRecord],
    *,
    period_notes: dict[tuple[str, str], dict[str, Any]],
    year: int | None = None,
    month: int | None = None,
) -> dict[str, Any]:
    """Build Daily, Weekly, and Monthly journal rollups plus interactive calendar matrix."""
    by_day: dict[str, list[ClosedTradeRecord]] = defaultdict(list)
    by_week: dict[str, list[ClosedTradeRecord]] = defaultdict(list)
    by_month: dict[str, list[ClosedTradeRecord]] = defaultdict(list)

    latest_dt: datetime | None = None
    for t in trades:
        try:
            dt = datetime.fromisoformat(t.close_time.replace("Z", "+00:00")).astimezone(UTC)
        except ValueError:
            continue
        if latest_dt is None or dt > latest_dt:
            latest_dt = dt
        day_key = dt.strftime("%Y-%m-%d")
        iso = dt.isocalendar()
        week_key = f"{iso.year}-W{iso.week:02d}"
        month_key = dt.strftime("%Y-%m")
        by_day[day_key].append(t)
        by_week[week_key].append(t)
        by_month[month_key].append(t)

    ref_dt = latest_dt or datetime.now(UTC)
    cal_year = year or ref_dt.year
    cal_month = month or ref_dt.month

    daily_rows: list[dict[str, Any]] = []
    for day_key in sorted(by_day.keys(), reverse=True):
        agg = _aggregate_period(by_day[day_key])
        note_obj = period_notes.get(("daily", day_key), {})
        daily_rows.append(
            {
                "period_key": day_key,
                "label": day_key,
                **agg,
                "note": note_obj.get("notes", ""),
                "mood": note_obj.get("mood", ""),
                "plan_followed": bool(note_obj.get("plan_followed", True)),
                "trade_ids": [t.position_id for t in by_day[day_key]],
            }
        )

    weekly_rows: list[dict[str, Any]] = []
    for week_key in sorted(by_week.keys(), reverse=True):
        agg = _aggregate_period(by_week[week_key])
        note_obj = period_notes.get(("weekly", week_key), {})
        weekly_rows.append(
            {
                "period_key": week_key,
                "label": week_key,
                **agg,
                "note": note_obj.get("notes", ""),
                "mood": note_obj.get("mood", ""),
                "plan_followed": bool(note_obj.get("plan_followed", True)),
            }
        )

    monthly_rows: list[dict[str, Any]] = []
    for month_key in sorted(by_month.keys(), reverse=True):
        agg = _aggregate_period(by_month[month_key])
        note_obj = period_notes.get(("monthly", month_key), {})
        monthly_rows.append(
            {
                "period_key": month_key,
                "label": month_key,
                **agg,
                "note": note_obj.get("notes", ""),
                "mood": note_obj.get("mood", ""),
                "plan_followed": bool(note_obj.get("plan_followed", True)),
            }
        )

    # Calendar matrix (Mon..Sun + Weekly Rollup summary per row)
    cal = calendar.Calendar(firstweekday=0)
    weeks_matrix: list[dict[str, Any]] = []
    for week_dates in cal.monthdatescalendar(cal_year, cal_month):
        row_days: list[dict[str, Any]] = []
        week_trades: list[ClosedTradeRecord] = []
        iso = week_dates[0].isocalendar()
        week_key = f"{iso.year}-W{iso.week:02d}"
        for d in week_dates:
            dk = d.strftime("%Y-%m-%d")
            day_items = by_day.get(dk, [])
            if d.month == cal_month:
                week_trades.extend(day_items)
            agg = _aggregate_period(day_items)
            has_note = bool(period_notes.get(("daily", dk), {}).get("notes", "").strip())
            row_days.append(
                {
                    "date": dk,
                    "day": d.day,
                    "in_month": d.month == cal_month,
                    "has_note": has_note,
                    **agg,
                }
            )
        weeks_matrix.append(
            {
                "week_key": week_key,
                "days": row_days,
                "summary": _aggregate_period(week_trades),
            }
        )

    month_key_str = f"{cal_year}-{cal_month:02d}"
    return {
        "calendar": {
            "year": cal_year,
            "month": cal_month,
            "month_key": month_key_str,
            "month_label": datetime(cal_year, cal_month, 1, tzinfo=UTC).strftime("%B %Y"),
            "summary": _aggregate_period(by_month.get(month_key_str, [])),
            "weeks": weeks_matrix,
        },
        "daily": daily_rows,
        "weekly": weekly_rows,
        "monthly": monthly_rows,
    }
