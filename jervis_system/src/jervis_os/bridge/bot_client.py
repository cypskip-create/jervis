"""Python Bot Bridge SDK and Sandbox Simulated Bot Fleet for end-to-end Phase 1 testing."""

from __future__ import annotations

import random
import uuid
from typing import Any

from ..domain.instruments import InstrumentRegistry
from ..domain.models import (
    AssetClass,
    BotHeartbeat,
    Direction,
    OrderIntent,
    ScannerAction,
    ScannerDecision,
    utc_now_iso,
)
from ..venues.simulated import SimulatedVenueAdapter
from .file_bus import AtomicFileBus


class BridgeBotClient:
    """Reusable client SDK for Python trading bots to connect to the two-way Jervis Bus."""

    def __init__(
        self,
        *,
        bot_id: str,
        version: str,
        asset_class: AssetClass,
        bus: AtomicFileBus,
    ) -> None:
        self.bot_id = bot_id
        self.version = version
        self.asset_class = asset_class
        self.bus = bus
        self.last_config_version = 0
        self.last_control: dict[str, Any] = {}

    def sync_control(self) -> dict[str, Any]:
        data = self.bus.read_control_json()
        if data is not None:
            self.last_control = data
            self.last_config_version = int(data.get("config_version", 0))
        return self.last_control

    def my_directive(self) -> dict[str, Any]:
        bots = self.last_control.get("bots", {})
        if isinstance(bots, dict) and self.bot_id in bots:
            return dict(bots[self.bot_id])
        return {}

    def emit_heartbeat(
        self,
        *,
        status: str = "ACTIVE",
        open_positions: int = 0,
        scan_latency_ms: float = 4.2,
        regime_hint: str = "TRENDING",
        spreads_pips: dict[str, float] | None = None,
        last_message: str = "",
        broker_connected: bool = True,
        algo_trading_enabled: bool = True,
    ) -> BotHeartbeat:
        hb = BotHeartbeat(
            bot_id=self.bot_id,
            version=self.version,
            asset_class=self.asset_class,
            status=status,
            broker_connected=broker_connected,
            algo_trading_enabled=algo_trading_enabled,
            ack_config_version=self.last_config_version,
            open_positions=open_positions,
            scan_latency_ms=scan_latency_ms,
            regime_hint=regime_hint,
            spreads_pips=spreads_pips or {},
            last_message=last_message,
            timestamp=utc_now_iso(),
        )
        self.bus.write_heartbeat(hb)
        return hb

    def emit_scanner_decision(
        self,
        *,
        canonical_symbol: str,
        engine: str,
        action: ScannerAction,
        reason_code: str,
        detail: str,
        direction: str = "",
        confidence_grade: str = "",
        spread_pips: float = 0.0,
        metrics: dict[str, float] | None = None,
    ) -> ScannerDecision:
        dec = ScannerDecision(
            event_id=f"scn_{uuid.uuid4().hex[:12]}",
            bot_id=self.bot_id,
            canonical_symbol=canonical_symbol,
            engine=engine,
            action=action,
            reason_code=reason_code,
            detail=detail,
            direction=direction,
            confidence_grade=confidence_grade,
            spread_pips=spread_pips,
            metrics=metrics or {},
            timestamp=utc_now_iso(),
        )
        self.bus.append_scanner_decision(dec)
        return dec


_SKIP_TEMPLATES: dict[str, list[tuple[str, str]]] = {
    "forex_core": [
        ("H4_ADX_LOW", "H4 ADX(14)=16.4 < 20.0 (choppy range, waiting for trend expansion)"),
        ("NO_DONCHIAN_BREAK", "H1 Close inside 20-bar Donchian channel (no breakout)"),
        ("CONFIDENCE_LT_4", "Confidence rubric 3/5 (-ADR stretched, -PWH resistance overhead)"),
        ("WEEKLY_OPEN_MISMATCH", "H1 breakout counter to Weekly Open institutional flow anchor"),
    ],
    "forex_scalper": [
        ("M15_ADX_WEAK", "M15 ADX(14)=18.1 < 22.0 (insufficient scalp momentum)"),
        ("M1_V_REVERSAL_VETO", "M1 rising-lows micro-structure vetoed short entry"),
        ("SPREAD_ELEVATED", "Live spread 2.1 pips > M1 scalp cap 1.5 pips"),
    ],
    "nasdaq_core": [
        ("PRE_IB_WINDOW", "Waiting for 11:00 ET Post-Initial-Balance breakout window"),
        ("NO_CRABEL_TRIGGER", "Price within +/-0.60x D1 ATR Crabel breakout band"),
        ("CONNORS_RSI2_HIGH", "D1 RSI(2)=48.2 >= 15.0 (no oversold bull dip)"),
    ],
}


class SimulatedBotFleet:
    """Runs realistic simulated Forex/Gold, Scalper, and NASDAQ bots over the two-way FileBus."""

    def __init__(
        self,
        *,
        bus: AtomicFileBus,
        venue: SimulatedVenueAdapter,
        registry: InstrumentRegistry,
        seed: int = 101,
    ) -> None:
        self.bus = bus
        self.venue = venue
        self.registry = registry
        self._rng = random.Random(seed)
        self.clients: dict[str, BridgeBotClient] = {
            "forex_core": BridgeBotClient(
                bot_id="forex_core",
                version="v3.02-sim",
                asset_class=AssetClass.FOREX,
                bus=bus,
            ),
            "forex_scalper": BridgeBotClient(
                bot_id="forex_scalper",
                version="v2.00-sim",
                asset_class=AssetClass.FOREX,
                bus=bus,
            ),
            "nasdaq_core": BridgeBotClient(
                bot_id="nasdaq_core",
                version="v3.10-sim",
                asset_class=AssetClass.INDICES,
                bus=bus,
            ),
        }
        self._stale_override: set[str] = set()
        self._tick_count = 0
        self._price_window: dict[str, list[float]] = {}

    def set_bot_frozen(self, bot_id: str, frozen: bool) -> None:
        """Simulate a frozen/crashed EA that stops emitting heartbeats."""
        if frozen:
            self._stale_override.add(bot_id)
        else:
            self._stale_override.discard(bot_id)

    def tick(
        self,
        *,
        emit_scan_event: bool = True,
        allow_autonomous_proposals: bool = False,
    ) -> list[OrderIntent]:
        """Sync live control packet, publish heartbeats & scan reasons, and optionally propose setups."""
        self._tick_count += 1
        positions = self.venue.list_positions()
        open_symbols = {p.canonical_symbol for p in positions}
        proposals: list[OrderIntent] = []

        for bot_id, client in self.clients.items():
            if bot_id in self._stale_override:
                continue
            ctrl = client.sync_control()
            directive = client.my_directive()
            global_mode = str(ctrl.get("global_mode", "RUNNING"))
            is_enabled = bool(directive.get("enabled", True)) and global_mode == "RUNNING"
            bot_pos_count = sum(1 for p in positions if p.bot_id == bot_id)

            symbols_map = directive.get("symbols", {})
            enabled_syms = [s for s, on in symbols_map.items() if on] or (
                ["NAS100"] if bot_id == "nasdaq_core" else ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD"]
            )
            spreads: dict[str, float] = {}
            for sym in enabled_syms[:4]:
                bid, ask = self.venue.get_quote(sym)
                spec = self.registry.get(sym)
                if bid > 0 and ask > 0:
                    spreads[sym] = round((ask - bid) / max(spec.pip_size, 1e-12), 2)

            status = "ACTIVE" if is_enabled else "PAUSED"
            regime = self._rng.choice(["TRENDING", "TRENDING", "RANGING", "HIGH_VOL"])
            client.emit_heartbeat(
                status=status,
                open_positions=bot_pos_count,
                scan_latency_ms=round(self._rng.uniform(2.1, 11.4), 2),
                regime_hint=regime,
                spreads_pips=spreads,
                last_message=(
                    f"Scanning {len(enabled_syms)} symbol(s) @ eff risk {directive.get('effective_risk_pct', 0.5):.2f}%"
                    if is_enabled
                    else f"Paused (mode={global_mode})"
                ),
            )

            if emit_scan_event and enabled_syms:
                sym = self._rng.choice(enabled_syms)
                engine = (
                    "h1_donchian"
                    if bot_id == "forex_core"
                    else ("sweep_engulf" if bot_id == "forex_scalper" else "crabel")
                )
                if not is_enabled:
                    client.emit_scanner_decision(
                        canonical_symbol=sym,
                        engine=engine,
                        action=ScannerAction.SKIP,
                        reason_code="CONTROL_PAUSED",
                        detail=f"Entries paused by Jervis Control Center (mode={global_mode})",
                        spread_pips=spreads.get(sym, 1.0),
                    )
                else:
                    reason_code, detail = self._rng.choice(_SKIP_TEMPLATES[bot_id])
                    client.emit_scanner_decision(
                        canonical_symbol=sym,
                        engine=engine,
                        action=ScannerAction.SKIP,
                        reason_code=reason_code,
                        detail=detail,
                        spread_pips=spreads.get(sym, 1.0),
                        metrics={"adx": round(self._rng.uniform(14.0, 28.0), 1)},
                    )

            # Autonomous Sandbox Signal Generator (drives closed-loop paper trading without drill clicks)
            if (
                allow_autonomous_proposals
                and is_enabled
                and not bool(directive.get("shadow_mode", False))
                and enabled_syms
                and bot_pos_count < int(directive.get("max_open_positions", 2))
                and self._tick_count % 5 == 0
            ):
                candidate_syms = [s for s in enabled_syms if s not in open_symbols]
                if candidate_syms:
                    sym = self._rng.choice(candidate_syms)
                    bid, ask = self.venue.get_quote(sym)
                    if bid > 0 and ask > 0:
                        mid = (bid + ask) * 0.5
                        win = self._price_window.setdefault(sym, [])
                        win.append(mid)
                        if len(win) > 12:
                            del win[:-12]
                        # Momentum breakout / pullback trigger
                        if len(win) >= 3:
                            delta = win[-1] - win[0]
                            direction = Direction.BUY if delta >= 0 else Direction.SELL
                        else:
                            direction = self._rng.choice([Direction.BUY, Direction.SELL])
                        stop_pips = (
                            18.0
                            if bot_id == "forex_scalper"
                            else (40.0 if sym in ("XAUUSD", "NAS100") else 24.0)
                        )
                        rr = 1.9 if bot_id == "forex_scalper" else 2.5
                        eff_risk = float(directive.get("effective_risk_pct", 0.35))
                        if eff_risk >= 0.05:
                            intent = self.build_sample_proposal(
                                bot_id=bot_id,
                                canonical_symbol=sym,
                                direction=direction,
                                risk_pct=eff_risk,
                                stop_pips=stop_pips,
                                rr_ratio=rr,
                            )
                            proposals.append(intent)
                            open_symbols.add(sym)
        return proposals

    def build_sample_proposal(
        self,
        *,
        bot_id: str,
        canonical_symbol: str,
        direction: Direction,
        risk_pct: float = 0.50,
        stop_pips: float = 25.0,
        rr_ratio: float = 2.5,
        missing_sl: bool = False,
        wide_spread_override: float | None = None,
    ) -> OrderIntent:
        """Create a realistic OrderIntent priced off live simulated quotes."""
        spec = self.registry.get(canonical_symbol)
        bid, ask = self.venue.get_quote(spec.canonical_symbol)
        if wide_spread_override is not None and bid > 0:
            ask = round(bid + wide_spread_override * spec.pip_size, spec.digits)
        entry = ask if direction is Direction.BUY else bid
        sl_dist = stop_pips * spec.pip_size
        if missing_sl:
            sl = 0.0
            tp = 0.0
        elif direction is Direction.BUY:
            sl = round(entry - sl_dist, spec.digits)
            tp = round(entry + sl_dist * rr_ratio, spec.digits)
        else:
            sl = round(entry + sl_dist, spec.digits)
            tp = round(entry - sl_dist * rr_ratio, spec.digits)

        engine = (
            "h1_donchian"
            if bot_id == "forex_core"
            else ("sweep_engulf" if bot_id == "forex_scalper" else "crabel")
        )
        return OrderIntent(
            client_order_id=f"ord_{uuid.uuid4().hex[:10]}",
            bot_id=bot_id,
            venue=self.venue.venue_id,
            canonical_symbol=spec.canonical_symbol,
            asset_class=spec.asset_class,
            direction=direction,
            entry_price=entry,
            stop_loss=sl,
            take_profit=tp,
            requested_risk_pct=risk_pct,
            current_bid=bid,
            current_ask=ask,
            engine_name=engine,
            confidence_grade="A+ 5/5",
            reason=f"{engine} {direction.value} signal on {spec.canonical_symbol}",
        )
