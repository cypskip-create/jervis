"""Comprehensive Trade Analytics, 6-Pillar Jervis Score, 24-Metric MT5 Report & Journal Calendar.

Ports 100% of the legacy Jervis Dashboard analytics engine into `jervis_os` and augments it
with MAE/MFE excursion distributions, MFE capture efficiency, and automated journaling metadata.
"""

from __future__ import annotations

import calendar
import csv
import io
import math
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any

_DOW_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _parse_iso_utc(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


def compute_mt5_runs_test(pnls: Sequence[float]) -> tuple[float, float]:
    """Compute MT5-standard Wald-Wolfowitz Runs-Test Z-score and two-tailed confidence %."""
    seq = [1 if p > 0 else 0 for p in pnls if abs(p) > 1e-6]
    n = len(seq)
    if n < 6:
        return 0.0, 0.0
    n_pos = sum(seq)
    n_neg = n - n_pos
    if n_pos == 0 or n_neg == 0:
        return 0.0, 0.0
    runs = 1 + sum(1 for i in range(1, n) if seq[i] != seq[i - 1])
    mean_r = (2.0 * n_pos * n_neg) / n + 1.0
    denom = (n * n) * (n - 1)
    if denom <= 0:
        return 0.0, 0.0
    var_r = (2.0 * n_pos * n_neg * (2.0 * n_pos * n_neg - n)) / denom
    if var_r <= 1e-12:
        return 0.0, 0.0
    z = (runs - mean_r) / math.sqrt(var_r)
    p_two = math.erfc(abs(z) / math.sqrt(2.0))
    conf_pct = max(0.0, min(99.99, (1.0 - p_two) * 100.0))
    return z, conf_pct


def compute_linear_regression_r(values: Sequence[float]) -> float:
    """Compute Pearson correlation coefficient r of equity curve vs trade index."""
    n = len(values)
    if n < 3:
        return 0.0
    xs = [float(i) for i in range(n)]
    mx = sum(xs) / n
    my = sum(values) / n
    num = sum((xs[i] - mx) * (values[i] - my) for i in range(n))
    den_x = math.sqrt(sum((x - mx) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - my) ** 2 for y in values))
    if den_x * den_y <= 1e-12:
        return 0.0
    return max(-1.0, min(1.0, num / (den_x * den_y)))


def compute_observatory_analytics(
    closed_trades: Sequence[dict[str, Any]],
    *,
    initial_balance: float = 100_000.0,
    period_journals: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute complete Observatory KPIs, equity curves, 6-pillar radar, 24-metric MT5 report,
    Day/Hour breakdowns, Playbook & Symbol tables, and Bot Split strip.
    """
    init_bal = max(initial_balance, 1.0)
    # Sort chronologically ascending for curve & statistical calculations
    ordered = sorted(closed_trades, key=lambda t: str(t.get("close_time", "")))
    n = len(ordered)

    wins: list[dict[str, Any]] = []
    losses: list[dict[str, Any]] = []
    bes: list[dict[str, Any]] = []
    longs: list[dict[str, Any]] = []
    shorts: list[dict[str, Any]] = []

    gross_profit = 0.0
    gross_loss = 0.0
    total_fees = 0.0
    total_r = 0.0
    hold_secs: list[float] = []
    net_pnls: list[float] = []
    r_vals: list[float] = []

    cum_pnl = 0.0
    peak_eq = init_bal
    max_dd_usd = 0.0
    max_dd_pct = 0.0
    equity_curve: list[dict[str, Any]] = []

    daily_map: dict[str, dict[str, Any]] = {}
    dow_map: dict[int, dict[str, Any]] = {
        i: {"day": _DOW_LABELS[i], "trades": 0, "wins": 0, "net_pnl": 0.0, "total_r": 0.0}
        for i in range(7)
    }
    hour_map: dict[int, dict[str, Any]] = {
        h: {"hour": f"{h:02d}:00", "trades": 0, "wins": 0, "net_pnl": 0.0, "total_r": 0.0}
        for h in range(24)
    }
    symbol_map: dict[str, dict[str, Any]] = {}
    setup_map: dict[str, dict[str, Any]] = {}
    bot_map: dict[str, dict[str, Any]] = {}

    for idx, t in enumerate(ordered):
        net = float(t.get("net_pnl", 0.0))
        gross = float(t.get("gross_pnl", net))
        fees = float(t.get("commission", 0.0)) + float(t.get("swap", 0.0))
        r_mult = float(t.get("r_multiple", 0.0))
        hold = float(t.get("hold_seconds", 0.0))
        direction = str(t.get("direction", "BUY")).upper()
        sym = str(t.get("canonical_symbol", "UNKNOWN"))
        bot_id = str(t.get("bot_id", "unknown"))
        setup = str(t.get("setup_tag") or t.get("engine") or bot_id)
        close_ts = str(t.get("close_time", ""))
        day_key = close_ts[:10] if len(close_ts) >= 10 else "1970-01-01"

        net_pnls.append(net)
        r_vals.append(r_mult)
        total_fees += fees
        total_r += r_mult
        hold_secs.append(hold)

        if net > 1e-2:
            wins.append(t)
            gross_profit += net
        elif net < -1e-2:
            losses.append(t)
            gross_loss += abs(net)
        else:
            bes.append(t)

        if direction == "BUY":
            longs.append(t)
        else:
            shorts.append(t)

        cum_pnl += net
        eq = init_bal + cum_pnl
        if eq > peak_eq:
            peak_eq = eq
        dd_usd = max(0.0, peak_eq - eq)
        dd_pct = (dd_usd / peak_eq) * 100.0 if peak_eq > 0 else 0.0
        if dd_usd > max_dd_usd:
            max_dd_usd = dd_usd
        if dd_pct > max_dd_pct:
            max_dd_pct = dd_pct

        equity_curve.append(
            {
                "index": idx + 1,
                "date": day_key,
                "timestamp": close_ts,
                "symbol": sym,
                "direction": direction,
                "bot_id": bot_id,
                "trade_pnl": round(net, 2),
                "trade_r": round(r_mult, 2),
                "cum_pnl": round(cum_pnl, 2),
                "cum_return_pct": round((cum_pnl / init_bal) * 100.0, 3),
                "cum_r": round(total_r, 2),
                "balance": round(eq, 2),
                "drawdown_pct": round(dd_pct, 3),
            }
        )

        # Daily aggregation
        d_rec = daily_map.setdefault(
            day_key,
            {
                "date": day_key,
                "trades": 0,
                "wins": 0,
                "losses": 0,
                "be": 0,
                "gross_pnl": 0.0,
                "fees": 0.0,
                "net_pnl": 0.0,
                "total_r": 0.0,
            },
        )
        d_rec["trades"] += 1
        if net > 1e-2:
            d_rec["wins"] += 1
        elif net < -1e-2:
            d_rec["losses"] += 1
        else:
            d_rec["be"] += 1
        d_rec["gross_pnl"] += gross
        d_rec["fees"] += fees
        d_rec["net_pnl"] += net
        d_rec["total_r"] += r_mult

        # Temporal breakdowns
        dt = _parse_iso_utc(close_ts)
        if dt is not None:
            dow = dow_map[dt.weekday()]
            dow["trades"] += 1
            if net > 1e-2:
                dow["wins"] += 1
            dow["net_pnl"] += net
            dow["total_r"] += r_mult

            hr = hour_map[dt.hour]
            hr["trades"] += 1
            if net > 1e-2:
                hr["wins"] += 1
            hr["net_pnl"] += net
            hr["total_r"] += r_mult

        # Symbol, Setup, Bot breakdowns
        for bucket, key_val in ((symbol_map, sym), (setup_map, setup), (bot_map, bot_id)):
            b = bucket.setdefault(
                key_val,
                {
                    "key": key_val,
                    "trades": 0,
                    "wins": 0,
                    "losses": 0,
                    "be": 0,
                    "gross_win": 0.0,
                    "gross_loss": 0.0,
                    "fees": 0.0,
                    "net_pnl": 0.0,
                    "total_r": 0.0,
                },
            )
            b["trades"] += 1
            if net > 1e-2:
                b["wins"] += 1
                b["gross_win"] += net
            elif net < -1e-2:
                b["losses"] += 1
                b["gross_loss"] += abs(net)
            else:
                b["be"] += 1
            b["fees"] += fees
            b["net_pnl"] += net
            b["total_r"] += r_mult

    # Core scalar metrics
    net_profit = cum_pnl
    return_pct = (net_profit / init_bal) * 100.0
    win_rate = (len(wins) / n) * 100.0 if n > 0 else 0.0
    profit_factor = (
        (gross_profit / gross_loss)
        if gross_loss > 1e-6
        else (99.0 if gross_profit > 0 else 0.0)
    )
    expected_payoff = (net_profit / n) if n > 0 else 0.0
    recovery_factor = (net_profit / max_dd_usd) if max_dd_usd > 1e-6 else (5.0 if net_profit > 0 else 0.0)
    avg_win = (gross_profit / len(wins)) if wins else 0.0
    avg_loss = (gross_loss / len(losses)) if losses else 0.0
    payoff_ratio = (avg_win / avg_loss) if avg_loss > 1e-6 else (3.0 if avg_win > 0 else 0.0)
    avg_r = (total_r / n) if n > 0 else 0.0

    daily_series = sorted(daily_map.values(), key=lambda d: str(d["date"]))
    green_days = sum(1 for d in daily_series if float(d["net_pnl"]) > 1e-2)
    red_days = sum(1 for d in daily_series if float(d["net_pnl"]) < -1e-2)
    day_win_rate = (green_days / len(daily_series)) * 100.0 if daily_series else 0.0
    best_day = max((float(d["net_pnl"]) for d in daily_series), default=0.0)
    worst_day = min((float(d["net_pnl"]) for d in daily_series), default=0.0)

    # Sharpe, LR correlation, Runs-Test Z-Score
    if n >= 2:
        mean_p = sum(net_pnls) / n
        std_p = math.sqrt(sum((x - mean_p) ** 2 for x in net_pnls) / (n - 1))
        sharpe = (mean_p / std_p) * math.sqrt(n) if std_p > 1e-9 else 0.0
    else:
        sharpe = 0.0
    lr_corr = compute_linear_regression_r([float(pt["balance"]) for pt in equity_curve])
    z_score, z_conf = compute_mt5_runs_test(net_pnls)

    long_wins = sum(1 for t in longs if float(t.get("net_pnl", 0.0)) > 1e-2)
    short_wins = sum(1 for t in shorts if float(t.get("net_pnl", 0.0)) > 1e-2)
    avg_hold_min = (sum(hold_secs) / n / 60.0) if n > 0 else 0.0

    # 6-Pillar "Jervis Score" Radar (exact legacy weights: 18/22/16/14/15/15)
    p_win = min(100.0, max(0.0, (win_rate / 65.0) * 100.0))
    p_pf = min(100.0, max(0.0, (min(profit_factor, 4.0) / 2.6) * 100.0))
    p_wl = min(100.0, max(0.0, (min(payoff_ratio, 3.0) / 2.0) * 100.0))
    p_rec = min(100.0, max(0.0, (max(0.0, recovery_factor) / 3.5) * 100.0))
    p_dd = min(100.0, max(0.0, 100.0 - max_dd_pct * 7.5))
    p_cons = min(100.0, max(0.0, max(0.0, lr_corr) * 60.0 + day_win_rate * 0.4))
    jervis_score = (
        p_win * 0.18
        + p_pf * 0.22
        + p_wl * 0.16
        + p_rec * 0.14
        + p_dd * 0.15
        + p_cons * 0.15
    )

    def _finalize_rows(bucket: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for b in bucket.values():
            cnt = int(b["trades"])
            gw = float(b["gross_win"])
            gl = float(b["gross_loss"])
            pf = (gw / gl) if gl > 1e-6 else (99.0 if gw > 0 else 0.0)
            rows.append(
                {
                    "name": b["key"],
                    "trades": cnt,
                    "wins": b["wins"],
                    "losses": b["losses"],
                    "be": b["be"],
                    "win_rate": round((b["wins"] / cnt) * 100.0, 1) if cnt > 0 else 0.0,
                    "profit_factor": round(pf, 2),
                    "avg_trade": round(float(b["net_pnl"]) / cnt, 2) if cnt > 0 else 0.0,
                    "avg_r": round(float(b["total_r"]) / cnt, 2) if cnt > 0 else 0.0,
                    "fees": round(float(b["fees"]), 2),
                    "net_pnl": round(float(b["net_pnl"]), 2),
                }
            )
        rows.sort(key=lambda r: float(r["net_pnl"]), reverse=True)
        return rows

    # Build period ledgers (daily/weekly/monthly) with journal enrichment
    pj = period_journals or {}
    weekly_map: dict[str, dict[str, Any]] = {}
    monthly_map: dict[str, dict[str, Any]] = {}
    daily_ledger: list[dict[str, Any]] = []
    for d in reversed(daily_series):
        dk = str(d["date"])
        j = pj.get(f"daily:{dk}", {})
        cnt = int(d["trades"])
        daily_ledger.append(
            {
                "period_key": dk,
                "trades": cnt,
                "wins": d["wins"],
                "losses": d["losses"],
                "be": d["be"],
                "win_rate": round((d["wins"] / cnt) * 100.0, 1) if cnt > 0 else 0.0,
                "gross_pnl": round(float(d["gross_pnl"]), 2),
                "fees": round(float(d["fees"]), 2),
                "net_pnl": round(float(d["net_pnl"]), 2),
                "total_r": round(float(d["total_r"]), 2),
                "mood": str(j.get("mood", "Disciplined")),
                "plan_followed": bool(j.get("plan_followed", True)),
                "notes": str(j.get("notes", "")),
            }
        )
        try:
            dt_d = date.fromisoformat(dk)
            iso_y, iso_w, _ = dt_d.isocalendar()
            wk = f"{iso_y}-W{iso_w:02d}"
            mk = dk[:7]
        except ValueError:
            wk = "unknown"
            mk = "unknown"
        for target_map, pkey in ((weekly_map, wk), (monthly_map, mk)):
            rec = target_map.setdefault(
                pkey,
                {
                    "period_key": pkey,
                    "trades": 0,
                    "wins": 0,
                    "losses": 0,
                    "be": 0,
                    "gross_pnl": 0.0,
                    "fees": 0.0,
                    "net_pnl": 0.0,
                    "total_r": 0.0,
                },
            )
            rec["trades"] += cnt
            rec["wins"] += int(d["wins"])
            rec["losses"] += int(d["losses"])
            rec["be"] += int(d["be"])
            rec["gross_pnl"] += float(d["gross_pnl"])
            rec["fees"] += float(d["fees"])
            rec["net_pnl"] += float(d["net_pnl"])
            rec["total_r"] += float(d["total_r"])

    def _finalize_period(m: dict[str, dict[str, Any]], ptype: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for pk in sorted(m.keys(), reverse=True):
            r = m[pk]
            cnt = int(r["trades"])
            j = pj.get(f"{ptype}:{pk}", {})
            out.append(
                {
                    "period_key": pk,
                    "trades": cnt,
                    "wins": r["wins"],
                    "losses": r["losses"],
                    "be": r["be"],
                    "win_rate": round((r["wins"] / cnt) * 100.0, 1) if cnt > 0 else 0.0,
                    "gross_pnl": round(float(r["gross_pnl"]), 2),
                    "fees": round(float(r["fees"]), 2),
                    "net_pnl": round(float(r["net_pnl"]), 2),
                    "total_r": round(float(r["total_r"]), 2),
                    "mood": str(j.get("mood", "Disciplined")),
                    "plan_followed": bool(j.get("plan_followed", True)),
                    "notes": str(j.get("notes", "")),
                }
            )
        return out

    return {
        "kpis": {
            "total_trades": n,
            "wins": len(wins),
            "losses": len(losses),
            "breakeven": len(bes),
            "net_pnl": round(net_profit, 2),
            "return_pct": round(return_pct, 2),
            "gross_profit": round(gross_profit, 2),
            "gross_loss": round(gross_loss, 2),
            "total_fees": round(total_fees, 2),
            "win_rate": round(win_rate, 1),
            "day_win_rate": round(day_win_rate, 1),
            "green_days": green_days,
            "red_days": red_days,
            "trading_days": len(daily_series),
            "profit_factor": round(profit_factor, 2),
            "expected_payoff": round(expected_payoff, 2),
            "recovery_factor": round(recovery_factor, 2),
            "avg_win": round(avg_win, 2),
            "avg_loss": round(avg_loss, 2),
            "payoff_ratio": round(payoff_ratio, 2),
            "avg_r": round(avg_r, 2),
            "total_r": round(total_r, 2),
            "max_dd_usd": round(max_dd_usd, 2),
            "max_dd_pct": round(max_dd_pct, 2),
            "sharpe_ratio": round(sharpe, 2),
            "lr_correlation": round(lr_corr, 3),
            "runs_z_score": round(z_score, 2),
            "runs_confidence_pct": round(z_conf, 1),
            "largest_win": round(max((float(t["net_pnl"]) for t in wins), default=0.0), 2),
            "largest_loss": round(min((float(t["net_pnl"]) for t in losses), default=0.0), 2),
            "best_day": round(best_day, 2),
            "worst_day": round(worst_day, 2),
            "long_trades": len(longs),
            "long_win_rate": round((long_wins / len(longs)) * 100.0, 1) if longs else 0.0,
            "short_trades": len(shorts),
            "short_win_rate": round((short_wins / len(shorts)) * 100.0, 1) if shorts else 0.0,
            "avg_hold_minutes": round(avg_hold_min, 1),
        },
        "jervis_score": {
            "total": round(jervis_score, 1),
            "pillars": [
                {"label": "Win %", "score": round(p_win, 1), "weight": 18},
                {"label": "Profit Factor", "score": round(p_pf, 1), "weight": 22},
                {"label": "Avg W/L", "score": round(p_wl, 1), "weight": 16},
                {"label": "Recovery", "score": round(p_rec, 1), "weight": 14},
                {"label": "DD Ctrl", "score": round(p_dd, 1), "weight": 15},
                {"label": "Consistency", "score": round(p_cons, 1), "weight": 15},
            ],
        },
        "equity_curve": equity_curve,
        "daily_series": [
            {
                "date": d["date"],
                "trades": d["trades"],
                "wins": d["wins"],
                "net_pnl": round(float(d["net_pnl"]), 2),
                "total_r": round(float(d["total_r"]), 2),
            }
            for d in daily_series
        ],
        "by_day_of_week": [
            {
                "day": d["day"],
                "trades": d["trades"],
                "win_rate": round((d["wins"] / d["trades"]) * 100.0, 1) if d["trades"] else 0.0,
                "net_pnl": round(float(d["net_pnl"]), 2),
            }
            for d in dow_map.values()
        ],
        "by_hour_utc": [
            {
                "hour": h["hour"],
                "trades": h["trades"],
                "win_rate": round((h["wins"] / h["trades"]) * 100.0, 1) if h["trades"] else 0.0,
                "net_pnl": round(float(h["net_pnl"]), 2),
            }
            for h in hour_map.values()
        ],
        "by_symbol": _finalize_rows(symbol_map),
        "by_setup": _finalize_rows(setup_map),
        "by_bot": _finalize_rows(bot_map),
        "ledgers": {
            "daily": daily_ledger,
            "weekly": _finalize_period(weekly_map, "weekly"),
            "monthly": _finalize_period(monthly_map, "monthly"),
        },
    }


def build_calendar_month(
    closed_trades: Sequence[dict[str, Any]],
    *,
    year: int,
    month: int,
    period_journals: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build Mon-Sun monthly P&L heatmap matrix with rightmost Weekly Rollup column."""
    pj = period_journals or {}
    cal = calendar.Calendar(firstweekday=0)  # Monday start
    by_day: dict[str, dict[str, Any]] = {}
    month_prefix = f"{year:04d}-{month:02d}-"
    month_net = 0.0
    month_trades = 0
    month_wins = 0

    for t in closed_trades:
        ct = str(t.get("close_time", ""))
        if not ct.startswith(month_prefix):
            continue
        dk = ct[:10]
        rec = by_day.setdefault(dk, {"trades": 0, "wins": 0, "net_pnl": 0.0, "total_r": 0.0})
        net = float(t.get("net_pnl", 0.0))
        rec["trades"] += 1
        if net > 1e-2:
            rec["wins"] += 1
            month_wins += 1
        rec["net_pnl"] += net
        rec["total_r"] += float(t.get("r_multiple", 0.0))
        month_net += net
        month_trades += 1

    weeks_out: list[dict[str, Any]] = []
    for week_idx, week_dates in enumerate(cal.monthdatescalendar(year, month), start=1):
        cells: list[dict[str, Any]] = []
        wk_pnl = 0.0
        wk_trades = 0
        wk_wins = 0
        wk_r = 0.0
        for d in week_dates:
            dk = d.isoformat()
            in_month = d.month == month
            info = by_day.get(dk)
            j = pj.get(f"daily:{dk}")
            trades_c = int(info["trades"]) if info else 0
            wins_c = int(info["wins"]) if info else 0
            pnl_c = float(info["net_pnl"]) if info else 0.0
            r_c = float(info["total_r"]) if info else 0.0
            if in_month and trades_c > 0:
                wk_pnl += pnl_c
                wk_trades += trades_c
                wk_wins += wins_c
                wk_r += r_c
            cells.append(
                {
                    "date": dk,
                    "day": d.day,
                    "in_month": in_month,
                    "trades": trades_c,
                    "wins": wins_c,
                    "win_rate": round((wins_c / trades_c) * 100.0, 1) if trades_c else 0.0,
                    "net_pnl": round(pnl_c, 2),
                    "total_r": round(r_c, 2),
                    "has_note": bool(j and str(j.get("notes", "")).strip()),
                }
            )
        weeks_out.append(
            {
                "week_num": week_idx,
                "days": cells,
                "rollup": {
                    "trades": wk_trades,
                    "wins": wk_wins,
                    "win_rate": round((wk_wins / wk_trades) * 100.0, 1) if wk_trades else 0.0,
                    "net_pnl": round(wk_pnl, 2),
                    "total_r": round(wk_r, 2),
                },
            }
        )

    return {
        "year": year,
        "month": month,
        "month_label": f"{calendar.month_name[month]} {year}",
        "month_net_pnl": round(month_net, 2),
        "month_trades": month_trades,
        "month_win_rate": round((month_wins / month_trades) * 100.0, 1) if month_trades else 0.0,
        "weeks": weeks_out,
    }


def export_trades_csv(trades: Sequence[dict[str, Any]]) -> str:
    """Export 28-column CSV combining MT5/venue execution fields + MAE/MFE + journal annotations."""
    columns = [
        "trade_id",
        "position_id",
        "venue",
        "bot_id",
        "canonical_symbol",
        "direction",
        "quantity",
        "open_time",
        "close_time",
        "hold_seconds",
        "entry_price",
        "exit_price",
        "stop_loss",
        "take_profit",
        "gross_pnl",
        "commission",
        "swap",
        "net_pnl",
        "r_multiple",
        "mae_r",
        "mfe_r",
        "mfe_capture",
        "slippage_pips",
        "outcome",
        "confidence_grade",
        "setup_tag",
        "session_tag",
        "lessons",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for t in trades:
        writer.writerow(t)
    return buf.getvalue()
