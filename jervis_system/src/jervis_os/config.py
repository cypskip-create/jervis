"""Strongly typed configuration models for the Jervis Autonomous Trading System."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .domain.models import (
    AssetClass,
    BotControlConfig,
    BridgeIsolationMode,
    DrawdownMode,
    VenueMode,
)


@dataclass(frozen=True, slots=True)
class ThrottleTier:
    """Single tier in the drawdown risk throttling ladder."""

    min_drawdown_pct: float
    multiplier: float
    label: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_drawdown_pct": self.min_drawdown_pct,
            "multiplier": self.multiplier,
            "label": self.label,
        }


DEFAULT_THROTTLE_TIERS: tuple[ThrottleTier, ...] = (
    ThrottleTier(min_drawdown_pct=0.0, multiplier=1.00, label="NORMAL"),
    ThrottleTier(min_drawdown_pct=2.0, multiplier=0.75, label="CAUTION"),
    ThrottleTier(min_drawdown_pct=4.0, multiplier=0.50, label="DEFENSIVE"),
    ThrottleTier(min_drawdown_pct=6.0, multiplier=0.25, label="SURVIVAL"),
)


@dataclass(slots=True)
class RiskPolicyConfig:
    """Portfolio-wide deterministic risk limits enforced above all bots."""

    # Global Loss & Drawdown Circuit Breakers
    max_daily_loss_pct: float = 2.50
    max_weekly_loss_pct: float = 5.50
    max_drawdown_pct: float = 8.00
    drawdown_mode: DrawdownMode = DrawdownMode.PEAK_EQUITY
    auto_flatten_on_hard_breach: bool = True

    # Position & Total Open Risk Limits
    max_total_open_risk_pct: float = 2.00
    max_single_trade_risk_pct: float = 1.00
    max_global_open_positions: int = 5
    max_positions_per_symbol: int = 1
    max_positions_per_asset_class: dict[str, int] = field(
        default_factory=lambda: {
            AssetClass.FOREX.value: 3,
            AssetClass.METALS.value: 1,
            AssetClass.INDICES.value: 2,
            AssetClass.CRYPTO_SPOT.value: 2,
            AssetClass.CRYPTO_PERP.value: 2,
            AssetClass.EQUITIES.value: 4,
        }
    )

    # Cross-Bot Currency & Correlation Cluster Caps
    max_currency_net_risk_pct: float = 1.25
    max_currency_positions: int = 2
    max_cluster_risk_pct: float = 1.50
    allow_risk_scale_down: bool = True

    # Execution Safety Collars & Runaway Rate Limiting
    require_stop_loss: bool = True
    max_entry_price_deviation_pct: float = 0.75
    max_spread_multiplier: float = 1.0
    max_orders_per_minute: int = 6
    max_orders_per_hour: int = 25

    # Drawdown Risk Throttling with Hysteresis
    throttle_tiers: tuple[ThrottleTier, ...] = DEFAULT_THROTTLE_TIERS
    throttle_hysteresis_pct: float = 0.50

    # Operational Health & Reconciliation
    heartbeat_timeout_seconds: float = 30.0
    risk_drift_tolerance_ratio: float = 1.35

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_daily_loss_pct": self.max_daily_loss_pct,
            "max_weekly_loss_pct": self.max_weekly_loss_pct,
            "max_drawdown_pct": self.max_drawdown_pct,
            "drawdown_mode": self.drawdown_mode.value,
            "auto_flatten_on_hard_breach": self.auto_flatten_on_hard_breach,
            "max_total_open_risk_pct": self.max_total_open_risk_pct,
            "max_single_trade_risk_pct": self.max_single_trade_risk_pct,
            "max_global_open_positions": self.max_global_open_positions,
            "max_positions_per_symbol": self.max_positions_per_symbol,
            "max_positions_per_asset_class": dict(self.max_positions_per_asset_class),
            "max_currency_net_risk_pct": self.max_currency_net_risk_pct,
            "max_currency_positions": self.max_currency_positions,
            "max_cluster_risk_pct": self.max_cluster_risk_pct,
            "allow_risk_scale_down": self.allow_risk_scale_down,
            "require_stop_loss": self.require_stop_loss,
            "max_entry_price_deviation_pct": self.max_entry_price_deviation_pct,
            "max_spread_multiplier": self.max_spread_multiplier,
            "max_orders_per_minute": self.max_orders_per_minute,
            "max_orders_per_hour": self.max_orders_per_hour,
            "throttle_tiers": [t.to_dict() for t in self.throttle_tiers],
            "throttle_hysteresis_pct": self.throttle_hysteresis_pct,
            "heartbeat_timeout_seconds": self.heartbeat_timeout_seconds,
            "risk_drift_tolerance_ratio": self.risk_drift_tolerance_ratio,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RiskPolicyConfig:
        tiers_raw = data.get("throttle_tiers")
        tiers = (
            tuple(
                ThrottleTier(
                    min_drawdown_pct=float(t["min_drawdown_pct"]),
                    multiplier=float(t["multiplier"]),
                    label=str(t["label"]),
                )
                for t in tiers_raw
            )
            if isinstance(tiers_raw, list) and tiers_raw
            else DEFAULT_THROTTLE_TIERS
        )
        cfg = cls()
        return cls(
            max_daily_loss_pct=float(data.get("max_daily_loss_pct", cfg.max_daily_loss_pct)),
            max_weekly_loss_pct=float(data.get("max_weekly_loss_pct", cfg.max_weekly_loss_pct)),
            max_drawdown_pct=float(data.get("max_drawdown_pct", cfg.max_drawdown_pct)),
            drawdown_mode=DrawdownMode(str(data.get("drawdown_mode", cfg.drawdown_mode.value))),
            auto_flatten_on_hard_breach=bool(
                data.get("auto_flatten_on_hard_breach", cfg.auto_flatten_on_hard_breach)
            ),
            max_total_open_risk_pct=float(
                data.get("max_total_open_risk_pct", cfg.max_total_open_risk_pct)
            ),
            max_single_trade_risk_pct=float(
                data.get("max_single_trade_risk_pct", cfg.max_single_trade_risk_pct)
            ),
            max_global_open_positions=int(
                data.get("max_global_open_positions", cfg.max_global_open_positions)
            ),
            max_positions_per_symbol=int(
                data.get("max_positions_per_symbol", cfg.max_positions_per_symbol)
            ),
            max_positions_per_asset_class={
                str(k): int(v)
                for k, v in dict(
                    data.get("max_positions_per_asset_class", cfg.max_positions_per_asset_class)
                ).items()
            },
            max_currency_net_risk_pct=float(
                data.get("max_currency_net_risk_pct", cfg.max_currency_net_risk_pct)
            ),
            max_currency_positions=int(
                data.get("max_currency_positions", cfg.max_currency_positions)
            ),
            max_cluster_risk_pct=float(data.get("max_cluster_risk_pct", cfg.max_cluster_risk_pct)),
            allow_risk_scale_down=bool(
                data.get("allow_risk_scale_down", cfg.allow_risk_scale_down)
            ),
            require_stop_loss=bool(data.get("require_stop_loss", cfg.require_stop_loss)),
            max_entry_price_deviation_pct=float(
                data.get("max_entry_price_deviation_pct", cfg.max_entry_price_deviation_pct)
            ),
            max_spread_multiplier=float(
                data.get("max_spread_multiplier", cfg.max_spread_multiplier)
            ),
            max_orders_per_minute=int(data.get("max_orders_per_minute", cfg.max_orders_per_minute)),
            max_orders_per_hour=int(data.get("max_orders_per_hour", cfg.max_orders_per_hour)),
            throttle_tiers=tiers,
            throttle_hysteresis_pct=float(
                data.get("throttle_hysteresis_pct", cfg.throttle_hysteresis_pct)
            ),
            heartbeat_timeout_seconds=float(
                data.get("heartbeat_timeout_seconds", cfg.heartbeat_timeout_seconds)
            ),
            risk_drift_tolerance_ratio=float(
                data.get("risk_drift_tolerance_ratio", cfg.risk_drift_tolerance_ratio)
            ),
        )


def default_bot_fleet() -> dict[str, BotControlConfig]:
    """Default fleet reflecting existing Jervis Forex/Gold/NASDAQ/Scalper bots + future asset slots."""
    return {
        "forex_core": BotControlConfig(
            bot_id="forex_core",
            display_name="Jervis Forex & Gold (H1 Donchian)",
            asset_class=AssetClass.FOREX,
            venue="mt5_primary",
            magic=26092902,
            enabled=True,
            base_risk_pct=0.50,
            max_open_positions=4,
            max_daily_trades=5,
            symbols={
                "EURUSD": True,
                "GBPUSD": True,
                "USDJPY": True,
                "AUDJPY": True,
                "USDCHF": True,
                "XAUUSD": True,
                "USDCAD": False,
                "AUDUSD": False,
                "EURJPY": False,
                "GBPJPY": False,
            },
            engines={"h1_donchian": True},
            session_window_utc="06:00-19:00",
            notes="v3.25 H1 Donchian(20) on 6 Trend Leaders (06:00-19:00 UTC / 09:00-22:00 EAT, Strict D1 EMA200, D1 ER>=0.20, 2-Step Ratchet + 4.0R TP)",
        ),
        "forex_scalper": BotControlConfig(
            bot_id="forex_scalper",
            display_name="Jarvis Scalper (Tri-Session VolExp)",
            asset_class=AssetClass.FOREX,
            venue="mt5_primary",
            magic=26092904,
            enabled=True,
            base_risk_pct=1.00,
            max_open_positions=3,
            max_daily_trades=5,
            symbols={
                "XAUUSD": True,
                "USDJPY": True,
                "GBPJPY": True,
                "EURUSD": True,
            },
            engines={"asia_gold_volexp": True, "london_jpy_volexp": True, "ny_volexp": True},
            session_window_utc="00-07, 07-12:30 & 13-20",
            notes="v4.30 M15 Tri-Session VolExp (Asia Gold + London USDJPY + NY XAU/GBPJPY/EURUSD, CLV>=0.50)",
        ),
        "nasdaq_core": BotControlConfig(
            bot_id="nasdaq_core",
            display_name="NASDAQ-100",
            asset_class=AssetClass.INDICES,
            venue="mt5_primary",
            magic=26092903,
            enabled=True,
            base_risk_pct=0.50,
            max_open_positions=2,
            max_daily_trades=3,
            symbols={"NAS100": True},
            engines={"crabel": True, "connors": True, "donchian": True},
            session_window_utc="13:30-20:00",
            notes="NY cash session NASDAQ-100 bot",
        ),
        "crypto_desk": BotControlConfig(
            bot_id="crypto_desk",
            display_name="Crypto Desk",
            asset_class=AssetClass.CRYPTO_PERP,
            venue="crypto_binance",
            magic=0,
            enabled=False,
            base_risk_pct=0.40,
            max_open_positions=2,
            max_daily_trades=6,
            symbols={"BTCUSDT": False, "ETHUSDT": False},
            engines={"trend_breakout": False},
            session_window_utc="00:00-24:00",
            notes="Pre-registered multi-asset slot wired to BinanceCryptoAdapter",
        ),
        "equities_desk": BotControlConfig(
            bot_id="equities_desk",
            display_name="US Equities",
            asset_class=AssetClass.EQUITIES,
            venue="equities_alpaca",
            magic=0,
            enabled=False,
            base_risk_pct=0.50,
            max_open_positions=3,
            max_daily_trades=5,
            symbols={"AAPL": False, "NVDA": False},
            engines={"orb_momentum": False},
            session_window_utc="14:30-21:00",
            notes="Pre-registered multi-asset slot wired to AlpacaEquitiesAdapter",
        ),
    }


@dataclass(slots=True)
class AutopilotConfig:
    """Zero-click autonomous operations, self-healing, and continuous-learning controls."""

    enabled: bool = True
    auto_protect_naked_sl: bool = True
    auto_close_naked_on_reject: bool = True
    naked_sl_emergency_pips_fx: float = 35.0
    naked_sl_emergency_pct_non_fx: float = 0.65
    auto_exit_pre_news: bool = True
    auto_enforce_prop_rules: bool = True
    prop_consistency_pause_ratio: float = 0.85
    auto_enforce_promotion_stages: bool = True
    auto_resume_daily_halt: bool = True
    auto_resume_weekly_halt: bool = True
    auto_resume_cautious_ramp: float = 0.50
    auto_resume_watchdog_clean_probes: int = 6
    auto_rehabilitate_shadow: bool = True
    auto_promote_full_live: bool = True
    autonomous_sandbox_trading: bool = True
    llm_dreaming_enrichment: bool = True
    tactical_interval_seconds: float = 30.0
    daily_rollover_hour_utc: int = 0
    weekend_evolution_day_utc: int = 5  # Saturday

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "auto_protect_naked_sl": self.auto_protect_naked_sl,
            "auto_close_naked_on_reject": self.auto_close_naked_on_reject,
            "naked_sl_emergency_pips_fx": self.naked_sl_emergency_pips_fx,
            "naked_sl_emergency_pct_non_fx": self.naked_sl_emergency_pct_non_fx,
            "auto_exit_pre_news": self.auto_exit_pre_news,
            "auto_enforce_prop_rules": self.auto_enforce_prop_rules,
            "prop_consistency_pause_ratio": self.prop_consistency_pause_ratio,
            "auto_enforce_promotion_stages": self.auto_enforce_promotion_stages,
            "auto_resume_daily_halt": self.auto_resume_daily_halt,
            "auto_resume_weekly_halt": self.auto_resume_weekly_halt,
            "auto_resume_cautious_ramp": self.auto_resume_cautious_ramp,
            "auto_resume_watchdog_clean_probes": self.auto_resume_watchdog_clean_probes,
            "auto_rehabilitate_shadow": self.auto_rehabilitate_shadow,
            "auto_promote_full_live": self.auto_promote_full_live,
            "autonomous_sandbox_trading": self.autonomous_sandbox_trading,
            "llm_dreaming_enrichment": self.llm_dreaming_enrichment,
            "tactical_interval_seconds": self.tactical_interval_seconds,
            "daily_rollover_hour_utc": self.daily_rollover_hour_utc,
            "weekend_evolution_day_utc": self.weekend_evolution_day_utc,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AutopilotConfig:
        base = cls()
        return cls(
            enabled=bool(data.get("enabled", base.enabled)),
            auto_protect_naked_sl=bool(
                data.get("auto_protect_naked_sl", base.auto_protect_naked_sl)
            ),
            auto_close_naked_on_reject=bool(
                data.get("auto_close_naked_on_reject", base.auto_close_naked_on_reject)
            ),
            naked_sl_emergency_pips_fx=float(
                data.get("naked_sl_emergency_pips_fx", base.naked_sl_emergency_pips_fx)
            ),
            naked_sl_emergency_pct_non_fx=float(
                data.get("naked_sl_emergency_pct_non_fx", base.naked_sl_emergency_pct_non_fx)
            ),
            auto_exit_pre_news=bool(data.get("auto_exit_pre_news", base.auto_exit_pre_news)),
            auto_enforce_prop_rules=bool(
                data.get("auto_enforce_prop_rules", base.auto_enforce_prop_rules)
            ),
            prop_consistency_pause_ratio=float(
                data.get("prop_consistency_pause_ratio", base.prop_consistency_pause_ratio)
            ),
            auto_enforce_promotion_stages=bool(
                data.get("auto_enforce_promotion_stages", base.auto_enforce_promotion_stages)
            ),
            auto_resume_daily_halt=bool(
                data.get("auto_resume_daily_halt", base.auto_resume_daily_halt)
            ),
            auto_resume_weekly_halt=bool(
                data.get("auto_resume_weekly_halt", base.auto_resume_weekly_halt)
            ),
            auto_resume_cautious_ramp=float(
                data.get("auto_resume_cautious_ramp", base.auto_resume_cautious_ramp)
            ),
            auto_resume_watchdog_clean_probes=int(
                data.get(
                    "auto_resume_watchdog_clean_probes",
                    base.auto_resume_watchdog_clean_probes,
                )
            ),
            auto_rehabilitate_shadow=bool(
                data.get("auto_rehabilitate_shadow", base.auto_rehabilitate_shadow)
            ),
            auto_promote_full_live=bool(
                data.get("auto_promote_full_live", base.auto_promote_full_live)
            ),
            autonomous_sandbox_trading=bool(
                data.get("autonomous_sandbox_trading", base.autonomous_sandbox_trading)
            ),
            llm_dreaming_enrichment=bool(
                data.get("llm_dreaming_enrichment", base.llm_dreaming_enrichment)
            ),
            tactical_interval_seconds=float(
                data.get("tactical_interval_seconds", base.tactical_interval_seconds)
            ),
            daily_rollover_hour_utc=int(
                data.get("daily_rollover_hour_utc", base.daily_rollover_hour_utc)
            ),
            weekend_evolution_day_utc=int(
                data.get("weekend_evolution_day_utc", base.weekend_evolution_day_utc)
            ),
        )


@dataclass(slots=True)
class SystemConfig:
    """Top-level configuration for a Jervis Autonomous System instance."""

    data_dir: Path = field(default_factory=lambda: Path("jervis_system/data"))
    venue_mode: VenueMode = VenueMode.SANDBOX
    bridge_mode: BridgeIsolationMode = BridgeIsolationMode.ISOLATED_SANDBOX
    mt5_terminal_path: str | None = None
    mt5_common_dir: Path | None = None
    initial_sandbox_balance: float = 100_000.0
    supervisor_tick_seconds: float = 1.5
    risk_policy: RiskPolicyConfig = field(default_factory=RiskPolicyConfig)
    autopilot: AutopilotConfig = field(default_factory=AutopilotConfig)
    bots: dict[str, BotControlConfig] = field(default_factory=default_bot_fleet)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "jervis_system.db"

    @property
    def bridge_dir(self) -> Path:
        return self.data_dir / "bridge"
