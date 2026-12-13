"""Isolated Paper Bots for the X-Post Institutional Quant Strategies.

Runs each strategy from @Dipper_pol and @carm1nee as its own completely independent
PAPER-ONLY bot with its own SQLite ledger, Deterministic Wall check, and Graduation Gate —
zero interaction with your 3 live MT5 EAs until a bot proves itself and you promote it.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from ..lab.institutional_strategies import (
    run_aqr_century_trend,
    run_avellaneda_lee_stat_arb,
    run_worldquant_alpha_scanner,
)
from ..lab.quant_formulas import tsmom_signal
from ..risk.wall import DeterministicWall
from .base import BotLabStore, BotPaperPosition, IsolatedBotBase

if TYPE_CHECKING:
    from ..terminal.market_hub import MarketDataHub


class QuantStrategyPaperBot(IsolatedBotBase):
    """Generic isolated paper runner executing one specific institutional strategy family."""

    def __init__(
        self,
        *,
        bot_id: str,
        display_name: str,
        strategy_family: str,  # crypto_tsmom_28d | aqr_century_trend | avellaneda_lee_stat_arb | worldquant_101
        universe: tuple[str, ...],
        market_hub: MarketDataHub,
        store: BotLabStore,
        wall: DeterministicWall,
        initial_capital: float = 2500.0,
        poll_interval_seconds: float = 300.0,
        allow_network: bool = True,
    ) -> None:
        super().__init__(
            bot_id=bot_id,
            display_name=display_name,
            category="QUANT_INSTITUTIONAL",
            store=store,
            wall=wall,
            initial_capital=initial_capital,
            poll_interval_seconds=poll_interval_seconds,
            allow_network=allow_network,
        )
        self.strategy_family = strategy_family
        self.universe = universe
        self.market_hub = market_hub

    def _compute_target_signals(self) -> tuple[dict[str, tuple[str, float]], dict[str, float]]:
        """Return ({symbol: (LONG|SHORT|FLAT, target_weight)}, {symbol: last_close})."""
        bars_map: dict[str, list[dict[str, Any]]] = {}
        price_map: dict[str, list[float]] = {}
        ret_map: dict[str, list[float]] = {}
        last_px: dict[str, float] = {}

        for sym in self.universe:
            bars = self.market_hub.get_historical_bars(sym, count=160, timeframe="D1")
            closes = [float(b["close"]) for b in bars if float(b.get("close", 0.0)) > 0.0]
            if len(closes) >= 35:
                bars_map[sym] = list(bars)
                price_map[sym] = closes
                ret_map[sym] = [(closes[i] / closes[i - 1] - 1.0) for i in range(1, len(closes))]
                last_px[sym] = closes[-1]

        targets: dict[str, tuple[str, float]] = {}
        if self.strategy_family == "crypto_tsmom_28d":
            for sym, closes in price_map.items():
                sig = tsmom_signal(closes, lookback=28, vol_lookback=20, target_vol=0.40, max_leverage=1.0, ann_factor=365.0)
                targets[sym] = (str(sig["signal"]), abs(float(sig["position_weight"])))
        elif self.strategy_family == "aqr_century_trend":
            res = run_aqr_century_trend(price_map, target_vol=0.40, max_leverage=1.0)
            for p in res.get("positions", []):
                targets[str(p["symbol"])] = (str(p["direction"]), abs(float(p["target_weight"])))
        elif self.strategy_family == "avellaneda_lee_stat_arb":
            res = run_avellaneda_lee_stat_arb(ret_map, use_pca=True)
            for s in res.get("signals", []):
                sym = str(s["symbol"])
                sig_s = str(s["signal"])
                if sig_s == "OPEN_LONG":
                    targets[sym] = ("LONG", 0.25)
                elif sig_s == "OPEN_SHORT":
                    targets[sym] = ("SHORT", 0.25)
                else:
                    targets[sym] = ("FLAT", 0.0)
        elif self.strategy_family == "worldquant_101":
            res = run_worldquant_alpha_scanner(bars_map)
            for r in res.get("rankings", []):
                sym = str(r["symbol"])
                bkt = str(r["bucket"])
                if bkt == "LONG_TOP":
                    targets[sym] = ("LONG", 0.35)
                elif bkt == "SHORT_BOTTOM":
                    targets[sym] = ("SHORT", 0.35)
                else:
                    targets[sym] = ("FLAT", 0.0)
        return targets, last_px

    def _execute_cycle(self) -> dict[str, Any]:
        targets, last_px = self._compute_target_signals()
        positions = {p.symbol: p for p in self.store.list_positions(self.bot_id)}

        opened: list[dict[str, Any]] = []
        closed: list[dict[str, Any]] = []

        # 1. Mark-to-market & rebalance/close flipped or FLAT positions
        for sym, pos in list(positions.items()):
            px = last_px.get(sym, pos.current_price)
            pos.current_price = px
            pos.peak_price = max(pos.peak_price, px) if pos.side == "LONG" else min(pos.peak_price, px)
            tgt_side, _ = targets.get(sym, ("FLAT", 0.0))

            pnl_pct = pos.unrealized_pnl_pct
            exit_reason = ""
            if pnl_pct <= -8.0:
                exit_reason = f"PAPER_STOP_LOSS ({pnl_pct:.1f}%)"
            elif tgt_side != pos.side:
                exit_reason = f"SIGNAL_ROTATION_TO_{tgt_side}"

            if exit_reason:
                sign = -1.0 if pos.side == "SHORT" else 1.0
                realized = sign * (px - pos.entry_price) * pos.remaining_qty
                rec = self.store.record_closed_trade(
                    bot_id=self.bot_id,
                    symbol=sym,
                    side=pos.side,
                    entry_price=pos.entry_price,
                    exit_price=px,
                    quantity=pos.remaining_qty,
                    realized_pnl_usd=realized,
                    return_pct=pnl_pct,
                    exit_reason=exit_reason,
                    opened_at=pos.opened_at,
                    metadata=pos.metadata,
                )
                self.store.delete_position(pos.position_id)
                self.store.log_event(self.bot_id, "POSITION_CLOSED", f"{sym} {pos.side} closed ({exit_reason}) ${realized:+.2f}", rec)
                closed.append(rec)
                positions.pop(sym, None)
            else:
                self.store.upsert_position(pos)

        # 2. Open new paper positions for active targets (Wall-gated)
        per_slot_cap = self.initial_capital / max(2, len(self.universe))
        for sym, (side, weight) in targets.items():
            if side not in {"LONG", "SHORT"} or weight <= 0.05 or sym in positions:
                continue
            px = last_px.get(sym, 0.0)
            if px <= 0.0:
                continue
            wall_chk = self.wall.check_order(symbol=sym, requested_risk_pct=0.50)
            if not wall_chk["allowed"]:
                continue
            notional = min(per_slot_cap, per_slot_cap * min(1.0, weight)) * float(wall_chk["size_scalar"])
            qty = notional / px
            sl = px * (0.92 if side == "LONG" else 1.08)
            tp1 = px * (1.12 if side == "LONG" else 0.88)
            tp2 = px * (1.25 if side == "LONG" else 0.75)
            pos = BotPaperPosition(
                position_id=f"qs_{uuid.uuid4().hex[:10]}",
                bot_id=self.bot_id,
                symbol=sym,
                side=side,
                entry_price=px,
                current_price=px,
                peak_price=px,
                quantity=qty,
                remaining_qty=qty,
                notional_usd=notional,
                stop_loss=sl,
                take_profit_1=tp1,
                take_profit_2=tp2,
                metadata={"strategy_family": self.strategy_family, "target_weight": round(weight, 4)},
            )
            self.store.upsert_position(pos)
            self.store.log_event(self.bot_id, "POSITION_OPENED", f"PAPER {side} {sym} @ {px:.4f} (${notional:.2f})", pos.to_dict())
            opened.append(pos.to_dict())

        return {
            "strategy_family": self.strategy_family,
            "universe_size": len(self.universe),
            "signals": {k: {"side": v[0], "weight": round(v[1], 3)} for k, v in targets.items()},
            "opened_count": len(opened),
            "closed_count": len(closed),
            "opened": opened,
            "closed": closed,
        }
