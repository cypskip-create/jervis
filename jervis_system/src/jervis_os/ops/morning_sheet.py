"""Institutional Morning Sheet Generator (reports/morning.md + Telegram Ready).

Produces the concise, zero-fluff daily operator brief inspired by @qwinsi0x & @carm1nee:
  [DATE] | MODE | Regime
  Tested / Survived / Killed (top kill reason)
  Macro Positioning (CFTC COT extremes, VIX Term Structure & VRP, Crypto Funding)
  Polymarket Calibration & Edge Status
  Active MT5 Bot Fleet & Risk Wall Status
  Top Setups with "What would kill it" (or explicit "no setups today")
  Decision needed from operator
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..domain.models import utc_now_iso


def build_morning_sheet(
    *,
    reports_dir: Path,
    mode: str,
    regime: str,
    ledger_stats: dict[str, Any],
    institutional_snapshot: dict[str, Any],
    polymarket_summary: dict[str, Any],
    fleet_summary: list[dict[str, Any]],
    setups: list[dict[str, Any]] | None = None,
    wall_status: dict[str, Any] | None = None,
    write_file: bool = True,
) -> dict[str, Any]:
    """Build structured Morning Sheet + write deterministic reports/morning.md."""
    date_str = datetime.now(UTC).strftime("%Y-%m-%d")
    cot_items = institutional_snapshot.get("cot", {}).get("contracts", [])
    crowded_cot = [
        f"{c['asset']} ({c['signal']}, {c['pct_3y']}th pct)"
        for c in cot_items
        if "CROWDED" in str(c.get("signal", ""))
    ]
    vix = institutional_snapshot.get("vix_curve", {})
    vix_struct = str(vix.get("structure", "CONTANGO"))
    vix_lvl = vix.get("curve", {}).get("VIX", "N/A")
    vrp_pts = vix.get("vrp", {}).get("vol_spread_pts", 0.0)

    funding_items = institutional_snapshot.get("crypto_funding", {}).get("assets", [])
    crowded_funding = [
        f"{f['symbol']} ({f['mean_ann_pct']}% ann)"
        for f in funding_items
        if "CROWDED" in str(f.get("regime", ""))
    ]

    cal = polymarket_summary.get("calibration", {})
    brier = cal.get("brier_score")
    brier_txt = f"{brier:.4f}" if isinstance(brier, (int, float)) else "not measured"

    active_setups = [s for s in (setups or []) if s.get("decision") in {"ENTER", "ENTER_SMALLER"}]
    wall_killed = bool((wall_status or {}).get("kill_file_present", False))

    lines = [
        f"# Jervis Morning Sheet — {date_str}",
        "",
        f"`{date_str} | MODE: {mode} | Regime: {regime}`",
        (
            f"Tested: `{ledger_stats.get('tested', 0)}` | "
            f"Survived: `{ledger_stats.get('survived', 0)}` | "
            f"Paper-Watch: `{ledger_stats.get('paper_only', 0)}` | "
            f"Killed: `{ledger_stats.get('killed', 0)}`, "
            f"top reason: `{ledger_stats.get('top_kill_reason', 'none')}`"
        ),
        "",
        "## Macro & Positioning",
        f"- **VIX Curve**: `{vix_struct}` (VIX={vix_lvl}, VRP spread={vrp_pts:+.2f} vol pts)",
        f"- **CFTC COT Extremes**: {', '.join(crowded_cot) if crowded_cot else 'None (balanced)'}",
        f"- **Crypto Perp Funding Extremes**: {', '.join(crowded_funding) if crowded_funding else 'None (neutral)'}",
        f"- **Polymarket Paper Desk**: Bankroll `${polymarket_summary.get('paper_bankroll_usd', 0):.2f}` | Brier: `{brier_txt}` | `{cal.get('diagnosis', 'N/A')}`",
        "",
        "## Live Bot Fleet (Read-Only Telemetry)",
    ]
    if not fleet_summary:
        lines.append("- No active bots reported.")
    else:
        for b in fleet_summary:
            lines.append(
                f"- **{b.get('bot_id', '?')}**: enabled=`{b.get('enabled')}` shadow=`{b.get('shadow_mode')}` "
                f"risk=`{b.get('effective_risk_pct', b.get('base_risk_pct', 0))}%`"
            )

    lines.extend(["", "## Candidate Setups (Paper / Research Only)"])
    if not active_setups:
        lines.append("- **no setups today** (valid result — never force trades).")
    else:
        for idx, st in enumerate(active_setups[:3], start=1):
            lines.append(
                f"- **Setup {idx} [{st.get('label', 'PAPER')}]**: `{st.get('symbol')}` `{st.get('direction')}` "
                f"(`{st.get('decision')}`) | entry `{st.get('entry')}` | stop `{st.get('stop_loss')}` | "
                f"TP1 `{st.get('take_profit_1')}` / TP2 `{st.get('take_profit_2')}` | risk `{st.get('effective_risk_pct')}%`"
            )
            lines.append(f"  - *What would kill it*: {st.get('invalidation_condition', 'Stop loss or vol spike')}")

    decision_prompt = (
        "KILL sentinel file detected — verify safety and remove KILL file before resuming."
        if wall_killed
        else (
            "Review surviving candidate setups for Paper Desk promotion (no live orders placed automatically)."
            if active_setups
            else "No action needed — live MT5 bots continue under existing Risk Constitution."
        )
    )
    lines.extend(["", f"**Decision needed from me**: {decision_prompt}", ""])

    markdown = "\n".join(lines)
    out_path = (reports_dir / "morning.md").resolve()
    if write_file:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(markdown, encoding="utf-8")

    return {
        "date": date_str,
        "mode": mode,
        "regime": regime,
        "path": str(out_path),
        "markdown": markdown,
        "decision_needed": decision_prompt,
        "setups_count": len(active_setups),
        "generated_at": utc_now_iso(),
    }
