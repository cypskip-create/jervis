"""Multi-Account Manager & Prop-Firm Rule Compliance Enforcer.

Tracks Personal Demo/Live and Prop-Firm Challenge/Funded accounts side by side, enforcing:
  - Daily Loss Limit (realized + floating)
  - Static, Intraday Trailing, or EOD Trailing Max Drawdown
  - Profit Target Progress & Minimum Trading Days
  - Consistency Rule (best single trading day <= X% of total realized profit)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ..domain.models import AccountState, utc_now_iso


class AccountType(StrEnum):
    PERSONAL_DEMO = "PERSONAL_DEMO"
    PERSONAL_LIVE = "PERSONAL_LIVE"
    PROP_CHALLENGE = "PROP_CHALLENGE"
    PROP_FUNDED = "PROP_FUNDED"


class PropDrawdownType(StrEnum):
    STATIC = "STATIC"
    INTRADAY_TRAILING = "INTRADAY_TRAILING"
    EOD_TRAILING = "EOD_TRAILING"


@dataclass(slots=True)
class PropFirmRules:
    daily_loss_limit_pct: float = 5.0
    max_drawdown_pct: float = 10.0
    drawdown_type: PropDrawdownType = PropDrawdownType.STATIC
    profit_target_pct: float = 8.0
    min_trading_days: int = 5
    consistency_rule_enabled: bool = True
    max_best_day_share_pct: float = 30.0
    weekend_holding_allowed: bool = False
    news_trading_allowed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "daily_loss_limit_pct": self.daily_loss_limit_pct,
            "max_drawdown_pct": self.max_drawdown_pct,
            "drawdown_type": self.drawdown_type.value,
            "profit_target_pct": self.profit_target_pct,
            "min_trading_days": self.min_trading_days,
            "consistency_rule_enabled": self.consistency_rule_enabled,
            "max_best_day_share_pct": self.max_best_day_share_pct,
            "weekend_holding_allowed": self.weekend_holding_allowed,
            "news_trading_allowed": self.news_trading_allowed,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PropFirmRules:
        base = cls()
        return cls(
            daily_loss_limit_pct=float(data.get("daily_loss_limit_pct", base.daily_loss_limit_pct)),
            max_drawdown_pct=float(data.get("max_drawdown_pct", base.max_drawdown_pct)),
            drawdown_type=PropDrawdownType(
                str(data.get("drawdown_type", base.drawdown_type.value))
            ),
            profit_target_pct=float(data.get("profit_target_pct", base.profit_target_pct)),
            min_trading_days=int(data.get("min_trading_days", base.min_trading_days)),
            consistency_rule_enabled=bool(
                data.get("consistency_rule_enabled", base.consistency_rule_enabled)
            ),
            max_best_day_share_pct=float(
                data.get("max_best_day_share_pct", base.max_best_day_share_pct)
            ),
            weekend_holding_allowed=bool(
                data.get("weekend_holding_allowed", base.weekend_holding_allowed)
            ),
            news_trading_allowed=bool(data.get("news_trading_allowed", base.news_trading_allowed)),
        )


@dataclass(slots=True)
class AccountProfile:
    account_id: str
    display_name: str
    account_type: AccountType
    venue_id: str = "mt5_primary"
    initial_balance: float = 100_000.0
    enabled: bool = True
    is_active_primary: bool = False
    risk_scale_multiplier: float = 1.0
    prop_rules: PropFirmRules | None = None
    daily_realized_history: dict[str, float] = field(default_factory=dict)
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "display_name": self.display_name,
            "account_type": self.account_type.value,
            "venue_id": self.venue_id,
            "initial_balance": round(self.initial_balance, 2),
            "enabled": self.enabled,
            "is_active_primary": self.is_active_primary,
            "risk_scale_multiplier": round(self.risk_scale_multiplier, 3),
            "prop_rules": self.prop_rules.to_dict() if self.prop_rules else None,
            "daily_realized_history": {
                k: round(v, 2) for k, v in sorted(self.daily_realized_history.items())
            },
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AccountProfile:
        rules_raw = data.get("prop_rules")
        return cls(
            account_id=str(data["account_id"]),
            display_name=str(data.get("display_name", data["account_id"])),
            account_type=AccountType(
                str(data.get("account_type", AccountType.PERSONAL_DEMO.value))
            ),
            venue_id=str(data.get("venue_id", "mt5_primary")),
            initial_balance=float(data.get("initial_balance", 100_000.0)),
            enabled=bool(data.get("enabled", True)),
            is_active_primary=bool(data.get("is_active_primary", False)),
            risk_scale_multiplier=float(data.get("risk_scale_multiplier", 1.0)),
            prop_rules=PropFirmRules.from_dict(rules_raw) if isinstance(rules_raw, dict) else None,
            daily_realized_history={
                str(k): float(v) for k, v in dict(data.get("daily_realized_history", {})).items()
            },
            notes=str(data.get("notes", "")),
        )


@dataclass(slots=True)
class PropComplianceReport:
    account_id: str
    is_prop_account: bool
    compliant: bool
    breached_rules: list[str]
    warnings: list[str]
    daily_loss_used_pct: float
    daily_loss_remaining_pct: float
    max_dd_used_pct: float
    max_dd_remaining_pct: float
    hard_floor_equity: float
    net_return_pct: float
    profit_target_pct: float
    profit_target_progress_pct: float
    trading_days_completed: int
    min_trading_days: int
    best_day_pnl: float
    best_day_share_pct: float
    consistency_ok: bool
    evaluated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "is_prop_account": self.is_prop_account,
            "compliant": self.compliant,
            "breached_rules": list(self.breached_rules),
            "warnings": list(self.warnings),
            "daily_loss_used_pct": round(self.daily_loss_used_pct, 3),
            "daily_loss_remaining_pct": round(self.daily_loss_remaining_pct, 3),
            "max_dd_used_pct": round(self.max_dd_used_pct, 3),
            "max_dd_remaining_pct": round(self.max_dd_remaining_pct, 3),
            "hard_floor_equity": round(self.hard_floor_equity, 2),
            "net_return_pct": round(self.net_return_pct, 2),
            "profit_target_pct": round(self.profit_target_pct, 2),
            "profit_target_progress_pct": round(self.profit_target_progress_pct, 1),
            "trading_days_completed": self.trading_days_completed,
            "min_trading_days": self.min_trading_days,
            "best_day_pnl": round(self.best_day_pnl, 2),
            "best_day_share_pct": round(self.best_day_share_pct, 1),
            "consistency_ok": self.consistency_ok,
            "evaluated_at": self.evaluated_at,
        }


def default_account_profiles() -> dict[str, AccountProfile]:
    return {
        "personal_demo": AccountProfile(
            account_id="personal_demo",
            display_name="Jervis Personal MT5 (Demo/Sandbox)",
            account_type=AccountType.PERSONAL_DEMO,
            venue_id="mt5_primary",
            initial_balance=100_000.0,
            enabled=True,
            is_active_primary=True,
            risk_scale_multiplier=1.0,
            notes="Primary Forex/Gold/NASDAQ account governed by Phase 1-3 Risk Policy",
        ),
        "prop_100k_eval": AccountProfile(
            account_id="prop_100k_eval",
            display_name="Prop-Firm $100k Challenge Template",
            account_type=AccountType.PROP_CHALLENGE,
            venue_id="mt5_primary",
            initial_balance=100_000.0,
            enabled=True,
            is_active_primary=False,
            risk_scale_multiplier=0.75,
            prop_rules=PropFirmRules(
                daily_loss_limit_pct=4.5,
                max_drawdown_pct=8.0,
                drawdown_type=PropDrawdownType.INTRADAY_TRAILING,
                profit_target_pct=8.0,
                min_trading_days=5,
                consistency_rule_enabled=True,
                max_best_day_share_pct=30.0,
            ),
            daily_realized_history={
                "2026-12-01": 950.0,
                "2026-12-02": 1120.0,
                "2026-12-03": 840.0,
            },
            notes="Strict Prop-Firm profile (4.5% daily cap, 8% trailing DD, 30% consistency guard)",
        ),
        "crypto_binance_testnet": AccountProfile(
            account_id="crypto_binance_testnet",
            display_name="Binance Crypto Desk (Testnet / Read-Only)",
            account_type=AccountType.PERSONAL_DEMO,
            venue_id="crypto_binance",
            initial_balance=25_000.0,
            enabled=False,
            risk_scale_multiplier=0.50,
            notes="Set JERVIS_BINANCE_API_KEY + JERVIS_BINANCE_API_SECRET to connect live",
        ),
        "equities_alpaca_paper": AccountProfile(
            account_id="equities_alpaca_paper",
            display_name="Alpaca US Equities Desk (Paper / Read-Only)",
            account_type=AccountType.PERSONAL_DEMO,
            venue_id="equities_alpaca",
            initial_balance=50_000.0,
            enabled=False,
            risk_scale_multiplier=0.50,
            notes="Set JERVIS_ALPACA_API_KEY + JERVIS_ALPACA_API_SECRET to connect live",
        ),
    }


class AccountManager:
    """Manages multi-account registry and evaluates Prop-Firm rule compliance."""

    def __init__(self, profiles: dict[str, AccountProfile] | None = None) -> None:
        self._lock = threading.RLock()
        self._profiles: dict[str, AccountProfile] = (
            dict(profiles) if profiles else default_account_profiles()
        )

    def list_profiles(self) -> list[AccountProfile]:
        with self._lock:
            return list(self._profiles.values())

    def get(self, account_id: str) -> AccountProfile:
        with self._lock:
            if account_id not in self._profiles:
                raise KeyError(f"Unknown account_id '{account_id}'")
            return self._profiles[account_id]

    def upsert(self, profile: AccountProfile) -> AccountProfile:
        with self._lock:
            if profile.is_active_primary:
                for p in self._profiles.values():
                    p.is_active_primary = False
            self._profiles[profile.account_id] = profile
            return profile

    def record_daily_pnl(self, account_id: str, date_str: str, pnl_usd: float) -> AccountProfile:
        with self._lock:
            prof = self.get(account_id)
            prof.daily_realized_history[date_str] = (
                prof.daily_realized_history.get(date_str, 0.0) + pnl_usd
            )
            return prof

    def export_dict(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {k: v.to_dict() for k, v in self._profiles.items()}

    def evaluate_compliance(
        self,
        profile: AccountProfile,
        live_state: AccountState,
    ) -> PropComplianceReport:
        """Compute exact Prop-Firm / Personal rule compliance and consistency metrics."""
        rules = profile.prop_rules
        is_prop = rules is not None and profile.account_type in (
            AccountType.PROP_CHALLENGE,
            AccountType.PROP_FUNDED,
        )
        init_bal = max(profile.initial_balance, 1.0)
        equity = live_state.equity if live_state.connected and live_state.equity > 0 else init_bal
        net_pnl = equity - init_bal
        net_ret_pct = (net_pnl / init_bal) * 100.0

        daily_cap = rules.daily_loss_limit_pct if rules else 2.5
        max_dd_cap = rules.max_drawdown_pct if rules else 8.0
        target_pct = rules.profit_target_pct if rules else 0.0
        min_days = rules.min_trading_days if rules else 0

        daily_used = live_state.daily_loss_pct
        daily_rem = max(0.0, daily_cap - daily_used)

        if rules and rules.drawdown_type is PropDrawdownType.STATIC:
            ref_base = init_bal
            hard_floor = init_bal * (1.0 - max_dd_cap / 100.0)
            max_dd_used = max(0.0, ((init_bal - equity) / init_bal) * 100.0)
        elif rules and rules.drawdown_type is PropDrawdownType.EOD_TRAILING:
            ref_base = max(init_bal, live_state.balance)
            hard_floor = ref_base * (1.0 - max_dd_cap / 100.0)
            max_dd_used = max(0.0, ((ref_base - equity) / ref_base) * 100.0)
        else:
            ref_base = max(init_bal, live_state.peak_equity, equity)
            hard_floor = ref_base * (1.0 - max_dd_cap / 100.0)
            max_dd_used = max(0.0, ((ref_base - equity) / ref_base) * 100.0)

        max_dd_rem = max(0.0, max_dd_cap - max_dd_used)

        # Trading days & Consistency Rule (best single day <= max_best_day_share_pct of total profit)
        day_pnls = list(profile.daily_realized_history.values())
        days_completed = len(day_pnls)
        total_realized = sum(day_pnls)
        best_day = max((p for p in day_pnls if p > 0), default=0.0)
        best_share = (best_day / total_realized * 100.0) if total_realized > 1e-6 else 0.0
        consistency_ok = True
        breached: list[str] = []
        warnings: list[str] = []

        if daily_used >= daily_cap:
            breached.append(f"DAILY_LOSS_BREACH ({daily_used:.2f}% >= {daily_cap:.2f}%)")
        elif daily_used >= daily_cap * 0.75:
            warnings.append(f"Daily loss buffer tight ({daily_rem:.2f}% left)")

        if max_dd_used >= max_dd_cap or equity <= hard_floor:
            breached.append(f"MAX_DD_BREACH ({max_dd_used:.2f}% >= {max_dd_cap:.2f}%)")
        elif max_dd_used >= max_dd_cap * 0.75:
            warnings.append(f"Max drawdown buffer tight ({max_dd_rem:.2f}% left)")

        if is_prop and rules and rules.consistency_rule_enabled and total_realized > 0:
            if best_share > rules.max_best_day_share_pct + 1e-6:
                consistency_ok = False
                warnings.append(
                    f"Consistency rule: best day is {best_share:.1f}% of profit (limit {rules.max_best_day_share_pct:.0f}% — keep pacing)"
                )

        if is_prop and days_completed < min_days:
            warnings.append(f"Min trading days: {days_completed}/{min_days} completed")

        progress = (
            min(100.0, max(0.0, (net_ret_pct / target_pct) * 100.0)) if target_pct > 0 else 0.0
        )

        return PropComplianceReport(
            account_id=profile.account_id,
            is_prop_account=is_prop,
            compliant=len(breached) == 0,
            breached_rules=breached,
            warnings=warnings,
            daily_loss_used_pct=daily_used,
            daily_loss_remaining_pct=daily_rem,
            max_dd_used_pct=max_dd_used,
            max_dd_remaining_pct=max_dd_rem,
            hard_floor_equity=hard_floor,
            net_return_pct=net_ret_pct,
            profit_target_pct=target_pct,
            profit_target_progress_pct=progress,
            trading_days_completed=days_completed,
            min_trading_days=min_days,
            best_day_pnl=best_day,
            best_day_share_pct=best_share,
            consistency_ok=consistency_ok,
        )
