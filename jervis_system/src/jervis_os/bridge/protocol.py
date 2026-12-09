"""Two-way Control & Telemetry Protocol v2 (JSON + MQL5 flat KEY=VALUE CFG)."""

from __future__ import annotations

import uuid
import zlib
from dataclasses import dataclass, field
from typing import Any

from ..domain.models import (
    AssetClass,
    BotControlConfig,
    BotHeartbeat,
    ScannerAction,
    ScannerDecision,
    SystemMode,
    utc_now_iso,
)


@dataclass(slots=True)
class BotOutboundDirective:
    """Computed live parameters pushed to a single bot over the two-way control bus."""

    bot_id: str
    enabled: bool
    base_risk_pct: float
    effective_risk_pct: float
    max_open_positions: int
    max_daily_trades: int
    symbols: dict[str, bool] = field(default_factory=dict)
    engines: dict[str, bool] = field(default_factory=dict)
    session_window_utc: str = "07:00-17:00"
    regime_multiplier: float = 1.0
    drift_state: str = "HEALTHY"
    shadow_mode: bool = False
    genome_version: int = 1
    genome_params: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "enabled": self.enabled,
            "base_risk_pct": round(self.base_risk_pct, 4),
            "effective_risk_pct": round(self.effective_risk_pct, 4),
            "max_open_positions": self.max_open_positions,
            "max_daily_trades": self.max_daily_trades,
            "symbols": dict(self.symbols),
            "engines": dict(self.engines),
            "session_window_utc": self.session_window_utc,
            "regime_multiplier": round(self.regime_multiplier, 3),
            "drift_state": self.drift_state,
            "shadow_mode": self.shadow_mode,
            "genome_version": self.genome_version,
            "genome_params": dict(self.genome_params),
        }


@dataclass(slots=True)
class ControlPacket:
    """Atomic outbound control packet published from Jervis Supervisor to all bots."""

    schema_version: str
    config_version: int
    global_mode: SystemMode
    throttle_multiplier: float
    throttle_label: str
    blocked_currencies: list[str]
    blocked_clusters: list[str]
    bots: dict[str, BotOutboundDirective]
    news_blackout_currencies: list[str] = field(default_factory=list)
    news_exit_currencies: list[str] = field(default_factory=list)
    watchdog_state: str = "HEALTHY"
    portfolio_regime: str = "UNKNOWN"
    allow_new_entries: bool = True
    published_at: str = field(default_factory=utc_now_iso)

    @classmethod
    def build(
        cls,
        *,
        config_version: int,
        global_mode: SystemMode,
        throttle_multiplier: float,
        throttle_label: str,
        blocked_currencies: list[str],
        blocked_clusters: list[str],
        bot_configs: dict[str, BotControlConfig],
        news_blackout_currencies: list[str] | None = None,
        news_exit_currencies: list[str] | None = None,
        watchdog_state: str = "HEALTHY",
        portfolio_regime: str = "UNKNOWN",
        bot_intelligence: dict[str, tuple[float, str, bool]] | None = None,
        bot_genomes: dict[str, tuple[int, dict[str, float]]] | None = None,
        prop_consistency_paused: bool = False,
        max_single_trade_risk_pct: float = 1.0,
    ) -> ControlPacket:
        directives: dict[str, BotOutboundDirective] = {}
        allow_entries = (global_mode is SystemMode.RUNNING) and (not prop_consistency_paused)
        risk_cap = max(0.1, float(max_single_trade_risk_pct))
        intel_map = bot_intelligence or {}
        genome_map = bot_genomes or {}
        for bot_id, cfg in bot_configs.items():
            intel_mult, drift_state, shadow_mode = intel_map.get(bot_id, (1.0, "HEALTHY", False))
            g_ver, g_params = genome_map.get(bot_id, (1, {}))
            combined_mult = min(throttle_multiplier, max(0.0, min(1.35, intel_mult)))
            bot_live = allow_entries and cfg.enabled and (not shadow_mode) and (combined_mult > 0.0)
            eff_risk = round(min(risk_cap, cfg.base_risk_pct * combined_mult), 4) if bot_live else 0.0
            directives[bot_id] = BotOutboundDirective(
                bot_id=bot_id,
                enabled=bot_live,
                base_risk_pct=cfg.base_risk_pct,
                effective_risk_pct=eff_risk,
                max_open_positions=cfg.max_open_positions,
                max_daily_trades=cfg.max_daily_trades,
                symbols=dict(cfg.symbols),
                engines=dict(cfg.engines),
                session_window_utc=cfg.session_window_utc,
                regime_multiplier=intel_mult,
                drift_state=drift_state,
                shadow_mode=shadow_mode,
                genome_version=g_ver,
                genome_params=dict(g_params),
            )
        return cls(
            schema_version="3.0",
            config_version=config_version,
            global_mode=global_mode,
            throttle_multiplier=throttle_multiplier,
            throttle_label=throttle_label,
            blocked_currencies=list(blocked_currencies),
            blocked_clusters=list(blocked_clusters),
            bots=directives,
            news_blackout_currencies=list(news_blackout_currencies or []),
            news_exit_currencies=list(news_exit_currencies or []),
            watchdog_state=watchdog_state,
            portfolio_regime=portfolio_regime,
            allow_new_entries=allow_entries,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "config_version": self.config_version,
            "global_mode": self.global_mode.value,
            "throttle_multiplier": round(self.throttle_multiplier, 3),
            "throttle_label": self.throttle_label,
            "blocked_currencies": list(self.blocked_currencies),
            "blocked_clusters": list(self.blocked_clusters),
            "news_blackout_currencies": list(self.news_blackout_currencies),
            "news_exit_currencies": list(self.news_exit_currencies),
            "watchdog_state": self.watchdog_state,
            "portfolio_regime": self.portfolio_regime,
            "bots": {k: v.to_dict() for k, v in self.bots.items()},
            "published_at": self.published_at,
        }

    def to_mql5_cfg(self) -> str:
        """Render deterministic flat KEY=VALUE format for zero-dependency MQL5 FileReadString parsing."""
        lines: list[str] = [
            f"SCHEMA_VERSION={self.schema_version}",
            f"CONFIG_VERSION={self.config_version}",
            f"GLOBAL_MODE={self.global_mode.value}",
            f"ALLOW_NEW_ENTRIES={1 if (self.global_mode is SystemMode.RUNNING and self.allow_new_entries) else 0}",
            f"EMERGENCY_FLATTEN={1 if self.global_mode is SystemMode.EMERGENCY_FLATTEN else 0}",
            f"WATCHDOG_STATE={self.watchdog_state}",
            f"PORTFOLIO_REGIME={self.portfolio_regime}",
            f"THROTTLE_MULTIPLIER={self.throttle_multiplier:.3f}",
            f"THROTTLE_LABEL={self.throttle_label}",
            f"BLOCKED_CURRENCIES={','.join(self.blocked_currencies)}",
            f"BLOCKED_CLUSTERS={','.join(self.blocked_clusters)}",
            f"NEWS_BLACKOUT_CURRENCIES={','.join(self.news_blackout_currencies)}",
            f"NEWS_EXIT_CURRENCIES={','.join(self.news_exit_currencies)}",
            f"PUBLISHED_AT={self.published_at}",
        ]
        for bot_id in sorted(self.bots.keys()):
            d = self.bots[bot_id]
            prefix = f"BOT.{bot_id}"
            lines.append(f"{prefix}.ENABLED={1 if d.enabled else 0}")
            lines.append(f"{prefix}.SHADOW_MODE={1 if d.shadow_mode else 0}")
            lines.append(f"{prefix}.DRIFT_STATE={d.drift_state}")
            lines.append(f"{prefix}.REGIME_MULT={d.regime_multiplier:.3f}")
            lines.append(f"{prefix}.BASE_RISK_PCT={d.base_risk_pct:.4f}")
            lines.append(f"{prefix}.EFFECTIVE_RISK_PCT={d.effective_risk_pct:.4f}")
            lines.append(f"{prefix}.MAX_OPEN={d.max_open_positions}")
            lines.append(f"{prefix}.MAX_DAILY={d.max_daily_trades}")
            lines.append(f"{prefix}.GENOME_VERSION={d.genome_version}")
            for sym, enabled in sorted(d.symbols.items()):
                lines.append(f"{prefix}.SYM.{sym}={1 if enabled else 0}")
            for eng, enabled in sorted(d.engines.items()):
                lines.append(f"{prefix}.ENG.{eng}={1 if enabled else 0}")
            for pname, pval in sorted(d.genome_params.items()):
                lines.append(f"{prefix}.PARAM.{pname}={pval:.4f}")
        body = "\n".join(lines) + "\n"
        crc = zlib.crc32(body.encode("utf-8")) & 0xFFFFFFFF
        return body + f"CRC32={crc:08X}\n"

    def to_legacy_control_cfg(self) -> str:
        """Render 100% compatible legacy `jervis_control.cfg` format read live by running MT5 EAs."""
        fx = self.bots.get("forex_core")
        nq = self.bots.get("nasdaq_core")
        sc = self.bots.get("forex_scalper")
        lines = [
            f"updated_at={self.published_at}",
            f"config_version={self.config_version}",
            f"forex_enabled={1 if (fx and fx.enabled) else 0}",
            f"nasdaq_enabled={1 if (nq and nq.enabled) else 0}",
            f"scalper_enabled={1 if (sc and sc.enabled) else 0}",
        ]
        if fx:
            for sym, on in sorted(fx.symbols.items()):
                lines.append(f"pair_{sym.upper()}={1 if on else 0}")
            for eng, on in sorted(fx.engines.items()):
                lines.append(f"forex_engine_{eng.lower()}={1 if on else 0}")
        if nq:
            for sym, on in sorted(nq.symbols.items()):
                up = sym.upper()
                lines.append(f"pair_{up}={1 if on else 0}")
                if up == "NAS100":
                    lines.append(f"pair_USTEC={1 if on else 0}")
            for eng, on in sorted(nq.engines.items()):
                lines.append(f"nasdaq_engine_{eng.lower()}={1 if on else 0}")
        if sc:
            for sym, on in sorted(sc.symbols.items()):
                lines.append(f"scalper_pair_{sym.upper()}={1 if on else 0}")
            for eng, on in sorted(sc.engines.items()):
                low = eng.lower()
                lines.append(f"scalper_engine_{low}={1 if on else 0}")
                if low == "asia_gold_volexp":
                    lines.append(f"scalper_engine_asia_gold={1 if on else 0}")
                elif low == "london_jpy_volexp":
                    lines.append(f"scalper_engine_london_jpy={1 if on else 0}")
                elif low == "ny_volexp":
                    lines.append(f"scalper_engine_ny={1 if on else 0}")
                elif low == "sweep_engulf":
                    lines.append(f"scalper_engine_sweep={1 if on else 0}")
                elif low == "pullback_bos":
                    lines.append(f"scalper_engine_pullback={1 if on else 0}")
        return "\n".join(lines) + "\n"


def parse_heartbeat_dict(raw: dict[str, Any]) -> BotHeartbeat:
    """Safely parse an inbound bot heartbeat JSON dict."""
    ac_raw = str(raw.get("asset_class", AssetClass.FOREX.value)).strip().lower()
    try:
        ac = AssetClass(ac_raw)
    except ValueError:
        ac = AssetClass.FOREX
    spreads = {str(k): float(v) for k, v in dict(raw.get("spreads_pips", {})).items()}
    return BotHeartbeat(
        bot_id=str(raw["bot_id"]),
        version=str(raw.get("version", "unknown")),
        asset_class=ac,
        status=str(raw.get("status", "ACTIVE")),
        broker_connected=bool(raw.get("broker_connected", True)),
        algo_trading_enabled=bool(raw.get("algo_trading_enabled", True)),
        ack_config_version=int(raw.get("ack_config_version", 0)),
        open_positions=int(raw.get("open_positions", 0)),
        scan_latency_ms=float(raw.get("scan_latency_ms", 0.0)),
        regime_hint=str(raw.get("regime_hint", "UNKNOWN")),
        spreads_pips=spreads,
        last_message=str(raw.get("last_message", "")),
        timestamp=str(raw.get("timestamp", utc_now_iso())),
    )


def parse_scanner_dict(raw: dict[str, Any]) -> ScannerDecision:
    """Safely parse an inbound NDJSON scanner decision record."""
    act_raw = str(raw.get("action", ScannerAction.SKIP.value)).upper()
    try:
        action = ScannerAction(act_raw)
    except ValueError:
        action = ScannerAction.SKIP
    metrics = {str(k): float(v) for k, v in dict(raw.get("metrics", {})).items()}
    return ScannerDecision(
        event_id=str(raw.get("event_id") or f"scn_{uuid.uuid4().hex[:12]}"),
        bot_id=str(raw.get("bot_id", "unknown")),
        canonical_symbol=str(raw.get("canonical_symbol", "")).upper(),
        engine=str(raw.get("engine", "")),
        action=action,
        reason_code=str(raw.get("reason_code", "UNSPECIFIED")),
        detail=str(raw.get("detail", "")),
        direction=str(raw.get("direction", "")).upper(),
        confidence_grade=str(raw.get("confidence_grade", "")),
        spread_pips=float(raw.get("spread_pips", 0.0)),
        metrics=metrics,
        timestamp=str(raw.get("timestamp", utc_now_iso())),
    )
