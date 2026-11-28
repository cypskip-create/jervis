"""Full-lifecycle active trade manager from entry to final exit.

Every trade carries broker-side hard SL and TP from the moment it opens.
On top of that, ActiveTradeManager continuously supervises each open position:
  1. Emergency exit before scheduled high-impact news (or flash volatility shock)
  2. Friday pre-weekend close protection & max-stagnant-hold timeout
  3. Early exit on confirmed M15 intermediate trend reversal
  4. Breakeven + optional 50% partial profit taking at +1.0R
  5. Dynamic ATR trailing stop after +1.3R (strictly respecting broker stop/freeze levels)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from math import floor

from .market_structure import Direction
from .news_guard import NewsAction, NewsDecision


class ManagementActionType(StrEnum):
    HOLD = "hold"
    MOVE_SL = "move_sl"
    PARTIAL_CLOSE_AND_BE = "partial_close_and_be"
    CLOSE_FULL = "close_full"


@dataclass(frozen=True, slots=True)
class ManagedPosition:
    """Live broker position state needed by the trade manager."""

    ticket: int
    canonical_symbol: str
    broker_symbol: str
    direction: Direction
    volume: float
    entry_price: float
    current_sl: float
    current_tp: float
    bid: float
    ask: float
    opened_at: datetime
    digits: int
    point: float
    volume_min: float
    volume_step: float
    stops_level_points: int = 0
    freeze_level_points: int = 0
    initial_risk_price: float | None = None
    partial_taken: bool = False


@dataclass(frozen=True, slots=True)
class TradeManagerConfig:
    breakeven_trigger_r: float = 1.0
    breakeven_lock_r: float = 0.10
    enable_partial_close: bool = True
    partial_close_fraction: float = 0.50
    trail_start_r: float = 1.30
    trail_atr_multiplier: float = 1.25
    min_sl_step_atr: float = 0.15
    exit_on_high_impact_news: bool = True
    exit_on_flash_shock: bool = True
    exit_on_m15_trend_flip: bool = True
    m15_flip_max_r: float = 0.80  # Only early-exit losers/flat trades; let +0.8R+ winners trail!
    enable_friday_close: bool = True
    friday_close_hour_utc: int = 20
    friday_close_minute_utc: int = 30
    max_hold_minutes: int = 480  # 8 hours max for stagnant intraday trades
    stagnant_exit_max_r: float = 0.50


@dataclass(frozen=True, slots=True)
class TradeManagementAction:
    """Deterministic instruction returned by ActiveTradeManager.evaluate()."""

    action: ManagementActionType
    ticket: int
    reason: str
    new_sl: float | None = None
    new_tp: float | None = None
    close_volume: float | None = None


def _round_volume_step(raw_volume: float, step: float, minimum: float) -> float:
    if step <= 0 or minimum <= 0 or raw_volume < minimum:
        return 0.0
    steps = floor((raw_volume + 1e-12) / step)
    vol = steps * step
    if vol < minimum:
        return 0.0
    decimals = 0
    scaled = step
    while decimals < 8 and abs(scaled - round(scaled)) > 1e-8:
        scaled *= 10.0
        decimals += 1
    return round(vol, decimals)


def _sl_respects_broker_distances(
    *,
    direction: Direction,
    candidate_sl: float,
    bid: float,
    ask: float,
    point: float,
    stops_level_points: int,
    freeze_level_points: int,
) -> bool:
    """Verify candidate SL is safely outside broker stops_level and freeze_level."""
    min_distance = max(stops_level_points, freeze_level_points, 2) * point
    if direction == Direction.BULLISH:
        return candidate_sl < bid - min_distance
    return candidate_sl > ask + min_distance


class ActiveTradeManager:
    """Stateful helper tracking per-ticket initial risk and partial-close flags."""

    def __init__(self, config: TradeManagerConfig | None = None) -> None:
        self.config = config or TradeManagerConfig()
        self._initial_risk: dict[int, float] = {}
        self._partial_done: set[int] = set()

    def register_position(self, ticket: int, initial_risk_price: float) -> None:
        """Record the initial 1R distance in price units when a position opens."""
        if initial_risk_price > 0:
            self._initial_risk[ticket] = initial_risk_price

    def mark_partial_taken(self, ticket: int) -> None:
        self._partial_done.add(ticket)

    def forget_closed_tickets(self, active_tickets: set[int]) -> None:
        for stale in set(self._initial_risk) - active_tickets:
            self._initial_risk.pop(stale, None)
        self._partial_done.intersection_update(active_tickets)

    def evaluate(
        self,
        position: ManagedPosition,
        *,
        now: datetime,
        m5_atr: float,
        m15_direction: Direction | None = None,
        news_decision: NewsDecision | None = None,
        flash_shock_adverse: bool = False,
        trail_atr_multiplier_override: float | None = None,
        chandelier_anchor: float | None = None,
    ) -> TradeManagementAction:
        """Inspect one open position and return the single highest-priority action."""
        cfg = self.config
        utc_now = now.astimezone(UTC)

        # Recover or record initial 1R distance
        initial_r = position.initial_risk_price or self._initial_risk.get(position.ticket)
        if initial_r is None or initial_r <= 0:
            if position.current_sl > 0:
                initial_r = abs(position.entry_price - position.current_sl)
            elif m5_atr > 0:
                initial_r = 1.5 * m5_atr
            else:
                initial_r = 0.0
            if initial_r > 0:
                self._initial_risk[position.ticket] = initial_r

        # 1. Imminent High-Impact News Protection -> Exit immediately
        if (
            cfg.exit_on_high_impact_news
            and news_decision is not None
            and news_decision.action == NewsAction.EXIT_OPEN_TRADES
        ):
            return TradeManagementAction(
                action=ManagementActionType.CLOSE_FULL,
                ticket=position.ticket,
                reason=f"high_impact_news_exit: {news_decision.reason}",
            )

        # 2. Unscheduled Flash Volatility Shock Against Position -> Emergency Exit
        if cfg.exit_on_flash_shock and flash_shock_adverse:
            return TradeManagementAction(
                action=ManagementActionType.CLOSE_FULL,
                ticket=position.ticket,
                reason="flash_volatility_adverse_shock_exit",
            )

        # 3. Friday Pre-Weekend Flatten (avoid weekend gaps)
        if cfg.enable_friday_close and utc_now.weekday() == 4:
            if (utc_now.hour, utc_now.minute) >= (
                cfg.friday_close_hour_utc,
                cfg.friday_close_minute_utc,
            ):
                return TradeManagementAction(
                    action=ManagementActionType.CLOSE_FULL,
                    ticket=position.ticket,
                    reason="friday_pre_weekend_flatten",
                )

        # Current unrealized R-multiple
        mark_price = position.bid if position.direction == Direction.BULLISH else position.ask
        price_gain = (
            mark_price - position.entry_price
            if position.direction == Direction.BULLISH
            else position.entry_price - mark_price
        )
        r_multiple = (price_gain / initial_r) if initial_r > 1e-12 else 0.0

        # 4. Max Hold Time Exit for stagnant trades
        held_minutes = (utc_now - position.opened_at.astimezone(UTC)).total_seconds() / 60.0
        if (
            cfg.max_hold_minutes > 0
            and held_minutes >= cfg.max_hold_minutes
            and r_multiple < cfg.stagnant_exit_max_r
        ):
            return TradeManagementAction(
                action=ManagementActionType.CLOSE_FULL,
                ticket=position.ticket,
                reason=f"max_hold_stagnant_exit ({held_minutes:.0f}m, {r_multiple:+.2f}R)",
            )

        # 5. Confirmed M15 Trend Flip Exit (only below +0.8R; let runners trail)
        if (
            cfg.exit_on_m15_trend_flip
            and m15_direction is not None
            and m15_direction != position.direction
            and r_multiple < cfg.m15_flip_max_r
        ):
            return TradeManagementAction(
                action=ManagementActionType.CLOSE_FULL,
                ticket=position.ticket,
                reason=f"m15_trend_reversal_exit ({m15_direction.value}, {r_multiple:+.2f}R)",
            )

        # Ensure SL modification won't violate broker freeze_level around current SL
        freeze_dist = position.freeze_level_points * position.point
        if freeze_dist > 0 and position.current_sl > 0:
            if abs(mark_price - position.current_sl) <= freeze_dist:
                return TradeManagementAction(
                    action=ManagementActionType.HOLD,
                    ticket=position.ticket,
                    reason="within_broker_freeze_level",
                )

        # 6. Stage 1: Breakeven + Optional Partial Close at +1.0R
        partial_done = position.partial_taken or (position.ticket in self._partial_done)
        if initial_r > 0 and r_multiple >= cfg.breakeven_trigger_r:
            be_offset = initial_r * cfg.breakeven_lock_r
            be_sl = round(
                position.entry_price + be_offset
                if position.direction == Direction.BULLISH
                else position.entry_price - be_offset,
                position.digits,
            )
            be_improves_sl = (
                (position.current_sl <= 0 or be_sl > position.current_sl + position.point)
                if position.direction == Direction.BULLISH
                else (position.current_sl <= 0 or be_sl < position.current_sl - position.point)
            )
            be_valid = _sl_respects_broker_distances(
                direction=position.direction,
                candidate_sl=be_sl,
                bid=position.bid,
                ask=position.ask,
                point=position.point,
                stops_level_points=position.stops_level_points,
                freeze_level_points=position.freeze_level_points,
            )
            if cfg.enable_partial_close and not partial_done:
                close_vol = _round_volume_step(
                    position.volume * cfg.partial_close_fraction,
                    position.volume_step,
                    position.volume_min,
                )
                remaining_vol = round(position.volume - close_vol, 8)
                if close_vol >= position.volume_min and remaining_vol >= position.volume_min:
                    return TradeManagementAction(
                        action=ManagementActionType.PARTIAL_CLOSE_AND_BE,
                        ticket=position.ticket,
                        reason=f"partial_profit_and_breakeven ({r_multiple:+.2f}R)",
                        new_sl=be_sl if (be_improves_sl and be_valid) else None,
                        new_tp=position.current_tp if position.current_tp > 0 else None,
                        close_volume=close_vol,
                    )
            if be_improves_sl and be_valid:
                return TradeManagementAction(
                    action=ManagementActionType.MOVE_SL,
                    ticket=position.ticket,
                    reason=f"move_to_breakeven ({r_multiple:+.2f}R)",
                    new_sl=be_sl,
                    new_tp=position.current_tp if position.current_tp > 0 else None,
                )

        # 7. Stage 2: Adaptive Chandelier / ATR Trailing Stop after +1.3R
        if initial_r > 0 and m5_atr > 0 and r_multiple >= cfg.trail_start_r:
            trail_mult = trail_atr_multiplier_override or cfg.trail_atr_multiplier
            trail_dist = m5_atr * trail_mult
            # Use smooth 5-bar Chandelier extreme when supplied, else live mark price
            anchor = mark_price
            if chandelier_anchor is not None:
                anchor = (
                    max(mark_price, chandelier_anchor)
                    if position.direction == Direction.BULLISH
                    else min(mark_price, chandelier_anchor)
                )
            candidate_sl = round(
                anchor - trail_dist
                if position.direction == Direction.BULLISH
                else anchor + trail_dist,
                position.digits,
            )
            min_step = max(cfg.min_sl_step_atr * m5_atr, position.point * 2)
            improves = (
                (position.current_sl <= 0 or candidate_sl >= position.current_sl + min_step)
                if position.direction == Direction.BULLISH
                else (position.current_sl <= 0 or candidate_sl <= position.current_sl - min_step)
            )
            if improves and _sl_respects_broker_distances(
                direction=position.direction,
                candidate_sl=candidate_sl,
                bid=position.bid,
                ask=position.ask,
                point=position.point,
                stops_level_points=position.stops_level_points,
                freeze_level_points=position.freeze_level_points,
            ):
                return TradeManagementAction(
                    action=ManagementActionType.MOVE_SL,
                    ticket=position.ticket,
                    reason=f"atr_trailing_stop ({r_multiple:+.2f}R)",
                    new_sl=candidate_sl,
                    new_tp=position.current_tp if position.current_tp > 0 else None,
                )

        return TradeManagementAction(
            action=ManagementActionType.HOLD,
            ticket=position.ticket,
            reason=f"holding ({r_multiple:+.2f}R)",
        )
