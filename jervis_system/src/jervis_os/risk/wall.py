"""The Wall — Deterministic Non-AI Pre-Trade Risk Guard & 5-Rung Ladder.

Implements the hard code-only safety layer extracted from @qwinsi0x, @carm1nee,
@foodloss_otoko (KILL sentinel file), and @zoofxing (daily profit goal lock):
  - Strictly deterministic plain Python — NEVER calls any AI/LLM
  - Monotonic tightening only: can block or shrink size, never loosen limits
  - Opt-in for existing live MT5 bots (`apply_to_live_mt5_eas=False` by default)
    so working MT5 EAs remain 100% insulated unless explicitly opted in.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..domain.models import utc_now_iso


LADDER_RUNGS: tuple[dict[str, str], ...] = (
    {"rung": "1", "code": "RESEARCH_ONLY", "desc": "Verdicts in research_log.md + trials.csv; nothing traded"},
    {"rung": "2", "code": "PAPER_30D", "desc": "Daily paper orders logged for 30 days with fills.csv"},
    {"rung": "3", "code": "PAPER_MATCHES_BACKTEST", "desc": "Paper Sharpe & DD inside backtest confidence band + TradingView Pine match"},
    {"rung": "4", "code": "LIVE_10PCT_SIZE", "desc": "10% size live with explicit operator GO LIVE sign-off"},
    {"rung": "5", "code": "LIVE_FULL_BOOK", "desc": "Full allocation after 1 month of clean live reconciliation logs"},
)


@dataclass(slots=True)
class WallConfig:
    """Deterministic hard guard parameters for The Wall."""

    kill_file_name: str = "KILL"
    max_spread_multiple: float = 5.0
    max_stale_bar_seconds: float = 900.0  # 15 minutes default
    max_drawdown_vs_backtest_mult: float = 1.5
    max_daily_loss_pct: float = 2.0
    daily_profit_goal_lock_pct: float = 0.0  # 0 = disabled; e.g. 2.5 locks green day
    max_hmm_stress_prob: float = 0.85  # opt-in HMM stress block for EMSX / new desks
    max_marginal_cvar_pct: float = 3.0
    fat_finger_size_multiple: float = 3.0  # Reject orders > 3x normal risk size (Opus-5.6 guard)
    enable_stepped_dd_brake: bool = True  # <5%:1x | 5-10%:0.5x | 10-15%:0.25x | >=15%:0x
    hard_dd_flat_pct: float = 15.0
    max_slippage_gap_pct: float = 0.10  # >0.10% live-vs-backtest fill drift trips kill switch
    max_stale_minutes_kill: float = 5.0  # >5 min stale market feed trips kill switch
    max_errors_per_hour_kill: int = 3  # >=3 order errors/hr trips kill switch
    max_promotions_30d_kill: int = 2  # >2 strategy promotions/30d trips kill switch
    coach_promotion_cooldown_days: float = 7.0  # Max 1 strategy promotion per week
    apply_to_live_mt5_eas: bool = False  # NEVER interferes with working MT5 EAs by default


@dataclass(slots=True)
class DeterministicWall:
    """Code-only, non-AI pre-trade safety wall + 5-rung promotion ladder."""

    sentinel_dir: Path
    config: WallConfig = field(default_factory=WallConfig)
    _state_path: Path = field(init=False)
    _ladder_state: dict[str, dict[str, Any]] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self.sentinel_dir = self.sentinel_dir.resolve()
        self.sentinel_dir.mkdir(parents=True, exist_ok=True)
        self._state_path = self.sentinel_dir / "ladder_state.json"
        self._load_ladder()

    @property
    def kill_file_path(self) -> Path:
        return self.sentinel_dir / self.config.kill_file_name

    def is_kill_file_present(self) -> bool:
        return self.kill_file_path.exists()

    def trigger_kill_file(self, reason: str = "Operator KILL trigger") -> dict[str, Any]:
        """Drop the KILL sentinel file so all guarded order flows halt immediately."""
        self.kill_file_path.write_text(f"HALTED at {utc_now_iso()}\nReason: {reason}\n", encoding="utf-8")
        return {"halted": True, "kill_file": str(self.kill_file_path), "reason": reason, "at": utc_now_iso()}

    def clear_kill_file(self, *, confirm_phrase: str) -> dict[str, Any]:
        """Require explicit RESTART phrase to remove the KILL sentinel file."""
        if confirm_phrase.strip().upper() != "RESTART":
            raise ValueError("Must supply confirm_phrase='RESTART' to clear the KILL file.")
        if self.kill_file_path.exists():
            self.kill_file_path.unlink()
        return {"halted": False, "kill_file": str(self.kill_file_path), "cleared_at": utc_now_iso()}

    def drawdown_brake_scalar(self, current_drawdown_pct: float) -> float:
        """Opus-5.6 stepped drawdown brake: <5% -> 1.0x, 5-10% -> 0.5x, 10-15% -> 0.25x, >=15% -> 0.0x."""
        dd = abs(float(current_drawdown_pct))
        if not self.config.enable_stepped_dd_brake:
            return 1.0
        if dd >= self.config.hard_dd_flat_pct:
            return 0.0
        if dd >= 10.0:
            return 0.25
        if dd >= 5.0:
            return 0.50
        return 1.0

    def evaluate_six_kill_switches(
        self,
        *,
        drawdown_pct: float = 0.0,
        loss_today_pct: float = 0.0,
        slippage_gap_pct: float = 0.0,
        minutes_since_data: float = 0.0,
        errors_last_hour: int = 0,
        promotions_30d: int = 0,
        auto_drop_kill_file: bool = False,
    ) -> dict[str, Any]:
        """Deterministic 6-Trigger Kill Switch (@0xNevsky Part 6 — code decides, never AI)."""
        checks = [
            {
                "id": "DRAWDOWN_15PCT",
                "label": "Portfolio Drawdown >= 15%",
                "value": round(abs(float(drawdown_pct)), 2),
                "limit": self.config.hard_dd_flat_pct,
                "unit": "%",
                "tripped": abs(float(drawdown_pct)) >= self.config.hard_dd_flat_pct,
            },
            {
                "id": "DAILY_LOSS_2PCT",
                "label": "Daily Loss > 2.0%",
                "value": round(abs(float(loss_today_pct)), 2),
                "limit": self.config.max_daily_loss_pct,
                "unit": "%",
                "tripped": abs(float(loss_today_pct)) > self.config.max_daily_loss_pct,
            },
            {
                "id": "SLIPPAGE_DRIFT_10BPS",
                "label": "Live vs Backtest Fill Drift > 0.10%",
                "value": round(abs(float(slippage_gap_pct)), 3),
                "limit": self.config.max_slippage_gap_pct,
                "unit": "%",
                "tripped": abs(float(slippage_gap_pct)) > self.config.max_slippage_gap_pct,
            },
            {
                "id": "STALE_FEED_5M",
                "label": "Stale Market Feed > 5 min",
                "value": round(max(0.0, float(minutes_since_data)), 2),
                "limit": self.config.max_stale_minutes_kill,
                "unit": "min",
                "tripped": float(minutes_since_data) > self.config.max_stale_minutes_kill,
            },
            {
                "id": "ORDER_ERRORS_3HR",
                "label": "Order Errors >= 3 / hour",
                "value": int(errors_last_hour),
                "limit": self.config.max_errors_per_hour_kill,
                "unit": "err/hr",
                "tripped": int(errors_last_hour) >= self.config.max_errors_per_hour_kill,
            },
            {
                "id": "PROMOTION_CHURN_30D",
                "label": "Strategy Promotions > 2 / 30d",
                "value": int(promotions_30d),
                "limit": self.config.max_promotions_30d_kill,
                "unit": "promos",
                "tripped": int(promotions_30d) > self.config.max_promotions_30d_kill,
            },
        ]
        tripped = [c for c in checks if c["tripped"]]
        should_flatten = len(tripped) > 0 or self.is_kill_file_present()
        if auto_drop_kill_file and tripped and not self.is_kill_file_present():
            reasons = ", ".join(c["id"] for c in tripped)
            self.trigger_kill_file(f"Auto 6-Trigger Kill Switch: {reasons}")
        return {
            "should_flatten_all": should_flatten,
            "kill_file_present": self.is_kill_file_present(),
            "tripped_count": len(tripped),
            "tripped_ids": [c["id"] for c in tripped],
            "checks": checks,
            "apply_to_live_mt5_eas": self.config.apply_to_live_mt5_eas,
            "checked_at": utc_now_iso(),
        }

    def token_bucket_microprice_gate(
        self,
        *,
        bid_px: float,
        ask_px: float,
        bid_sz: float,
        ask_sz: float,
        normal_spread_bps: float = 2.0,
        tokens_available: float = 1.0,
    ) -> dict[str, Any]:
        """Stoikov microprice + 5x spread anomaly + token-bucket order throttle gate (@0xNevsky Part 5)."""
        denom = max(float(bid_sz) + float(ask_sz), 1e-12)
        mpx = (float(bid_px) * float(ask_sz) + float(ask_px) * float(bid_sz)) / denom
        mid = 0.5 * (float(bid_px) + float(ask_px))
        spread_bps = ((float(ask_px) - float(bid_px)) / max(mid, 1e-12)) * 10_000.0
        if spread_bps > self.config.max_spread_multiple * max(float(normal_spread_bps), 0.1):
            verdict = "SPREAD_TOO_WIDE"
        elif float(tokens_available) < 1.0:
            verdict = "THROTTLED"
        else:
            verdict = "SEND"
        return {
            "verdict": verdict,
            "microprice": round(mpx, 6),
            "mid": round(mid, 6),
            "microprice_edge_bps": round(((mpx - mid) / max(mid, 1e-12)) * 10_000.0, 3),
            "spread_bps": round(spread_bps, 3),
            "max_spread_bps": round(self.config.max_spread_multiple * max(float(normal_spread_bps), 0.1), 3),
        }

    def check_order(
        self,
        *,
        symbol: str,
        requested_risk_pct: float,
        current_spread_bps: float = 1.0,
        normal_spread_bps: float = 1.0,
        data_age_seconds: float = 0.0,
        daily_pnl_pct: float = 0.0,
        current_drawdown_pct: float = 0.0,
        worst_backtest_dd_pct: float = 10.0,
        hmm_stress_prob: float = 0.0,
        marginal_cvar_pct: float = 0.0,
        normal_risk_pct: float | None = None,
        is_legacy_mt5_ea: bool = False,
    ) -> dict[str, Any]:
        """Evaluate every hard Wall invariant; returns allowed + violations + monotonic size scalar."""
        if is_legacy_mt5_ea and not self.config.apply_to_live_mt5_eas:
            return {
                "allowed": True,
                "enforced": False,
                "size_scalar": 1.0,
                "violations": [],
                "advisory_note": "Opt-out active for live MT5 EAs; existing Constitution governs.",
                "checked_at": utc_now_iso(),
            }

        violations: list[str] = []
        size_scalar = 1.0

        if self.is_kill_file_present():
            violations.append(f"KILL_FILE_ACTIVE ({self.kill_file_path.name})")

        if daily_pnl_pct <= -abs(self.config.max_daily_loss_pct):
            violations.append(
                f"DAILY_LOSS_CAP ({daily_pnl_pct:.2f}% <= -{self.config.max_daily_loss_pct:.2f}%)"
            )

        if self.config.daily_profit_goal_lock_pct > 0.0 and daily_pnl_pct >= self.config.daily_profit_goal_lock_pct:
            violations.append(
                f"DAILY_PROFIT_GOAL_LOCKED ({daily_pnl_pct:+.2f}% >= +{self.config.daily_profit_goal_lock_pct:.2f}%)"
            )

        if normal_spread_bps > 0.0 and current_spread_bps > (normal_spread_bps * self.config.max_spread_multiple):
            violations.append(
                f"SPREAD_ANOMALY_5X ({current_spread_bps:.2f}bps > {normal_spread_bps * self.config.max_spread_multiple:.2f}bps)"
            )

        if data_age_seconds > self.config.max_stale_bar_seconds:
            violations.append(
                f"STALE_MARKET_DATA ({data_age_seconds:.0f}s > {self.config.max_stale_bar_seconds:.0f}s)"
            )

        if normal_risk_pct is not None and normal_risk_pct > 0.0:
            if requested_risk_pct > (normal_risk_pct * self.config.fat_finger_size_multiple):
                violations.append(
                    f"FAT_FINGER_SIZE_3X ({requested_risk_pct:.2f}% > {normal_risk_pct * self.config.fat_finger_size_multiple:.2f}%)"
                )

        dd_ceiling = abs(worst_backtest_dd_pct) * self.config.max_drawdown_vs_backtest_mult
        if dd_ceiling > 0.0 and abs(current_drawdown_pct) >= dd_ceiling:
            violations.append(
                f"DRAWDOWN_1.5X_BACKTEST_PAUSE ({abs(current_drawdown_pct):.2f}% >= {dd_ceiling:.2f}%)"
            )

        dd_brake = self.drawdown_brake_scalar(current_drawdown_pct)
        if dd_brake <= 0.0:
            violations.append(
                f"DRAWDOWN_BRAKE_FLAT ({abs(current_drawdown_pct):.2f}% >= {self.config.hard_dd_flat_pct:.1f}%)"
            )
        else:
            size_scalar = min(size_scalar, dd_brake)

        if hmm_stress_prob >= self.config.max_hmm_stress_prob:
            violations.append(f"HMM_STRESS_GATE ({hmm_stress_prob:.2f} >= {self.config.max_hmm_stress_prob:.2f})")
        elif hmm_stress_prob >= 0.60:
            size_scalar = min(size_scalar, 0.5)

        if marginal_cvar_pct > self.config.max_marginal_cvar_pct:
            violations.append(
                f"MARGINAL_CVAR_CAP ({marginal_cvar_pct:.2f}% > {self.config.max_marginal_cvar_pct:.2f}%)"
            )

        return {
            "allowed": len(violations) == 0,
            "enforced": True,
            "symbol": symbol.upper(),
            "requested_risk_pct": round(requested_risk_pct, 3),
            "approved_risk_pct": round(requested_risk_pct * size_scalar, 3) if not violations else 0.0,
            "size_scalar": round(size_scalar, 3) if not violations else 0.0,
            "dd_brake_scalar": round(dd_brake, 3),
            "violations": violations,
            "checked_at": utc_now_iso(),
        }

    def _load_ladder(self) -> None:
        if self._state_path.exists():
            try:
                self._ladder_state = json.loads(self._state_path.read_text(encoding="utf-8"))
            except Exception:
                self._ladder_state = {}

    def _save_ladder(self) -> None:
        self._state_path.write_text(json.dumps(self._ladder_state, indent=2), encoding="utf-8")

    def promote_strategy_rung(
        self,
        strategy_id: str,
        *,
        target_rung: int,
        operator_signoff: str = "",
        evidence: str = "",
        enforce_coach_lock: bool = False,
    ) -> dict[str, Any]:
        """Advance a strategy along the 5-Rung Ladder; Rungs 4–5 require explicit 'GO LIVE' sign-off."""
        from datetime import UTC, datetime

        r = max(1, min(5, int(target_rung)))
        if r >= 4 and operator_signoff.strip().upper() != "GO LIVE":
            raise ValueError("Promoting to Rung 4/5 (Live Capital) requires explicit operator_signoff='GO LIVE'.")
        if enforce_coach_lock and self.config.coach_promotion_cooldown_days > 0:
            prev = self._ladder_state.get(strategy_id)
            if prev and prev.get("updated_at"):
                try:
                    prev_dt = datetime.fromisoformat(str(prev["updated_at"]).replace("Z", "+00:00"))
                    elapsed_days = (datetime.now(UTC) - prev_dt).total_seconds() / 86400.0
                    if elapsed_days < self.config.coach_promotion_cooldown_days:
                        raise ValueError(
                            f"COACH_LOCK: {strategy_id} promoted {elapsed_days:.1f}d ago "
                            f"(min {self.config.coach_promotion_cooldown_days:.0f}d cooldown)."
                        )
                except ValueError:
                    raise
                except Exception:
                    pass
        rec = {
            "strategy_id": strategy_id,
            "rung": r,
            "stage": LADDER_RUNGS[r - 1]["code"],
            "label": "REAL" if r >= 4 else ("PAPER" if r >= 2 else "BACKTEST"),
            "evidence": evidence[:240],
            "updated_at": utc_now_iso(),
        }
        self._ladder_state[strategy_id] = rec
        self._save_ladder()
        return rec

    def get_status(self) -> dict[str, Any]:
        return {
            "kill_file_present": self.is_kill_file_present(),
            "kill_file_path": str(self.kill_file_path),
            "apply_to_live_mt5_eas": self.config.apply_to_live_mt5_eas,
            "rules": {
                "max_spread_multiple": self.config.max_spread_multiple,
                "max_stale_bar_seconds": self.config.max_stale_bar_seconds,
                "max_drawdown_vs_backtest_mult": self.config.max_drawdown_vs_backtest_mult,
                "max_daily_loss_pct": self.config.max_daily_loss_pct,
                "daily_profit_goal_lock_pct": self.config.daily_profit_goal_lock_pct,
                "max_hmm_stress_prob": self.config.max_hmm_stress_prob,
                "max_marginal_cvar_pct": self.config.max_marginal_cvar_pct,
                "fat_finger_size_multiple": self.config.fat_finger_size_multiple,
                "hard_dd_flat_pct": self.config.hard_dd_flat_pct,
                "max_slippage_gap_pct": self.config.max_slippage_gap_pct,
                "max_stale_minutes_kill": self.config.max_stale_minutes_kill,
                "max_errors_per_hour_kill": self.config.max_errors_per_hour_kill,
                "max_promotions_30d_kill": self.config.max_promotions_30d_kill,
                "coach_promotion_cooldown_days": self.config.coach_promotion_cooldown_days,
            },
            "ladder_definitions": list(LADDER_RUNGS),
            "tracked_strategies": dict(self._ladder_state),
            "checked_at": utc_now_iso(),
        }
