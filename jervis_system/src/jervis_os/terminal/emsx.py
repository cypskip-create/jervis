"""Stage 6 EMSX Execution Ticket (EMSX <GO>): Chart-to-Order Pre-Trade Risk & Execution.

Routes manual desk orders from Pro Charts directly through Jervis's Constitutional Risk Governor
with automatic ATR Stop/Target suggestion, GARCH(1,1) volatility sizing, and pre-trade audit preview.
"""

from __future__ import annotations

import math
import uuid
from typing import TYPE_CHECKING, Any

from ..domain.models import AssetClass, Direction, OrderIntent, utc_now_iso
from .bquant import estimate_garch11

if TYPE_CHECKING:
    from ..engine.supervisor import JervisSupervisor


class EmsxExecutionDesk:
    """Risk-Governor-protected Chart-to-Order desk ticket (EMSX / AIM equivalent)."""

    def __init__(self, *, supervisor: JervisSupervisor) -> None:
        self.supervisor = supervisor

    def _build_intent_and_context(
        self,
        *,
        symbol: str,
        direction: str,
        requested_risk_pct: float = 0.50,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        use_garch_sizing: bool = True,
        bot_id: str = "manual",
        reason: str = "EMSX Desk Ticket",
    ) -> tuple[OrderIntent, dict[str, Any]]:
        sym = symbol.upper().strip()
        spec = self.supervisor.registry.get(sym)
        bid, ask = self.supervisor.primary_venue.get_quote(spec.canonical_symbol)
        if bid <= 0 or ask <= 0:
            q = self.supervisor.market_hub.get_quote(spec.canonical_symbol)
            if q is not None and q.price > 0:
                bid = q.price
                ask = q.price * 1.0002
            else:
                raise ValueError(f"No live bid/ask available for {sym}")

        dir_enum = Direction(direction.upper().strip())
        entry = ask if dir_enum is Direction.BUY else bid

        # Compute ATR(14) & GARCH(1,1) volatility scalar from warehouse bars
        bars = self.supervisor.market_hub.get_historical_bars(spec.canonical_symbol, count=64, timeframe="H1")
        closes = [float(b["close"]) for b in bars if float(b["close"]) > 0]
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))] if len(closes) >= 3 else []
        garch = estimate_garch11(rets, timeframe="H1")
        garch_scalar = float(garch["recommended_vol_scalar"]) if use_garch_sizing else 1.0

        trs: list[float] = []
        for i in range(1, len(bars)):
            h, lo, pc = float(bars[i]["high"]), float(bars[i]["low"]), float(bars[i - 1]["close"])
            trs.append(max(h - lo, abs(h - pc), abs(lo - pc)))
        atr14 = (sum(trs[-14:]) / len(trs[-14:])) if trs else (entry * 0.004)
        atr14 = max(atr14, entry * 0.0005)

        sl = float(stop_loss) if (stop_loss is not None and stop_loss > 0) else (
            entry - 1.5 * atr14 if dir_enum is Direction.BUY else entry + 1.5 * atr14
        )
        if dir_enum is Direction.BUY and sl >= entry:
            raise ValueError(f"Invalid BUY Stop Loss ({sl}) must be strictly below entry ({entry:.{spec.digits}f})")
        if dir_enum is Direction.SELL and sl <= entry:
            raise ValueError(f"Invalid SELL Stop Loss ({sl}) must be strictly above entry ({entry:.{spec.digits}f})")
        stop_dist = abs(entry - sl)
        tp = float(take_profit) if (take_profit is not None and take_profit > 0) else (
            entry + 2.5 * stop_dist if dir_enum is Direction.BUY else entry - 2.5 * stop_dist
        )
        if dir_enum is Direction.BUY and tp <= entry:
            raise ValueError(f"Invalid BUY Take Profit ({tp}) must be strictly above entry ({entry:.{spec.digits}f})")
        if dir_enum is Direction.SELL and tp >= entry:
            raise ValueError(f"Invalid SELL Take Profit ({tp}) must be strictly below entry ({entry:.{spec.digits}f})")

        eff_risk_pct = round(max(0.05, min(3.0, requested_risk_pct * garch_scalar)), 3)
        # Map manual ticket onto a configured bot slot for governor evaluation if "manual" isn't in bots
        eval_bot_id = bot_id if bot_id in self.supervisor.bots else "forex_core"
        intent = OrderIntent(
            client_order_id=f"emsx_{uuid.uuid4().hex[:10]}",
            bot_id=eval_bot_id,
            venue=self.supervisor.primary_venue.venue_id,
            canonical_symbol=spec.canonical_symbol,
            asset_class=AssetClass(spec.asset_class.value),
            direction=dir_enum,
            entry_price=round(entry, spec.digits),
            stop_loss=round(sl, spec.digits),
            take_profit=round(tp, spec.digits),
            requested_risk_pct=eff_risk_pct,
            current_bid=bid,
            current_ask=ask,
            engine_name="emsx_ticket",
            confidence_grade="A",
            reason=reason[:200],
        )
        ctx = {
            "symbol": spec.canonical_symbol,
            "direction": dir_enum.value,
            "bid": round(bid, spec.digits),
            "ask": round(ask, spec.digits),
            "entry_price": intent.entry_price,
            "stop_loss": intent.stop_loss,
            "take_profit": intent.take_profit,
            "atr14": round(atr14, spec.digits),
            "stop_distance": round(stop_dist, spec.digits),
            "rr_ratio": round(abs(tp - entry) / max(stop_dist, 1e-9), 2),
            "requested_risk_pct": round(requested_risk_pct, 3),
            "garch_vol_pct": garch["forecast_1step_ann_vol_pct"],
            "garch_scalar": round(garch_scalar, 2),
            "effective_risk_pct": eff_risk_pct,
        }
        return intent, ctx

    def preview_order(
        self,
        *,
        symbol: str,
        direction: str,
        requested_risk_pct: float = 0.50,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        use_garch_sizing: bool = True,
        bot_id: str = "forex_core",
        reason: str = "EMSX Desk Preview",
    ) -> dict[str, Any]:
        """Dry-run pre-trade Risk Governor check + lot sizing without placing an order."""
        intent, ctx = self._build_intent_and_context(
            symbol=symbol,
            direction=direction,
            requested_risk_pct=requested_risk_pct,
            stop_loss=stop_loss,
            take_profit=take_profit,
            use_garch_sizing=use_garch_sizing,
            bot_id=bot_id,
            reason=reason,
        )
        verdict, _ = self.supervisor.submit_order_intent(intent, execute_on_approve=False)
        return {
            "preview": ctx,
            "verdict": verdict.to_dict(),
            "allowed": verdict.allowed,
            "evaluated_at": utc_now_iso(),
        }

    def submit_order(
        self,
        *,
        symbol: str,
        direction: str,
        requested_risk_pct: float = 0.50,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        use_garch_sizing: bool = True,
        bot_id: str = "forex_core",
        reason: str = "EMSX Desk Order",
    ) -> dict[str, Any]:
        """Submit a Risk-Governor-gated order directly from the Terminal chart ticket."""
        intent, ctx = self._build_intent_and_context(
            symbol=symbol,
            direction=direction,
            requested_risk_pct=requested_risk_pct,
            stop_loss=stop_loss,
            take_profit=take_profit,
            use_garch_sizing=use_garch_sizing,
            bot_id=bot_id,
            reason=reason,
        )
        verdict, exec_rep = self.supervisor.submit_order_intent(intent, execute_on_approve=True)
        return {
            "ok": verdict.allowed and (exec_rep is not None and exec_rep.ok),
            "order": ctx,
            "verdict": verdict.to_dict(),
            "execution": exec_rep.to_dict() if exec_rep else None,
            "submitted_at": utc_now_iso(),
        }
