"""Tests for full-lifecycle ActiveTradeManager (BE, partial, trail, reversal, news)."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

from trading_platform.market_structure import Direction
from trading_platform.news_guard import NewsAction, NewsDecision
from trading_platform.trade_manager import (
    ActiveTradeManager,
    ManagedPosition,
    ManagementActionType,
    TradeManagerConfig,
)


def _pos(
    *,
    direction: Direction = Direction.BULLISH,
    volume: float = 0.10,
    entry: float = 1.10000,
    sl: float = 1.09800,
    tp: float = 1.10400,
    bid: float = 1.10050,
    ask: float = 1.10060,
    opened_at: datetime | None = None,
    stops_level: int = 10,
    freeze_level: int = 0,
    initial_risk: float | None = 0.00200,
    partial_taken: bool = False,
) -> ManagedPosition:
    return ManagedPosition(
        ticket=1001,
        canonical_symbol="EURUSD",
        broker_symbol="EURUSD.raw",
        direction=direction,
        volume=volume,
        entry_price=entry,
        current_sl=sl,
        current_tp=tp,
        bid=bid,
        ask=ask,
        opened_at=opened_at or datetime(2026, 6, 10, 10, 0, tzinfo=UTC),
        digits=5,
        point=0.00001,
        volume_min=0.01,
        volume_step=0.01,
        stops_level_points=stops_level,
        freeze_level_points=freeze_level,
        initial_risk_price=initial_risk,
        partial_taken=partial_taken,
    )


class TradeManagerTests(unittest.TestCase):
    def test_high_impact_news_triggers_immediate_full_exit(self) -> None:
        mgr = ActiveTradeManager()
        now = datetime(2026, 6, 10, 12, 20, tzinfo=UTC)
        action = mgr.evaluate(
            _pos(),
            now=now,
            m5_atr=0.0010,
            news_decision=NewsDecision(NewsAction.EXIT_OPEN_TRADES, "High-impact USD CPI in +10m"),
        )
        self.assertEqual(action.action, ManagementActionType.CLOSE_FULL)
        self.assertIn("high_impact_news_exit", action.reason)

    def test_flash_volatility_shock_triggers_emergency_exit(self) -> None:
        mgr = ActiveTradeManager()
        action = mgr.evaluate(
            _pos(),
            now=datetime(2026, 6, 10, 10, 30, tzinfo=UTC),
            m5_atr=0.0010,
            flash_shock_adverse=True,
        )
        self.assertEqual(action.action, ManagementActionType.CLOSE_FULL)
        self.assertIn("flash_volatility", action.reason)

    def test_partial_close_and_breakeven_at_1r(self) -> None:
        mgr = ActiveTradeManager()
        # Entry 1.1000, SL 1.0980 (1R = 0.0020). Bid at 1.1021 -> +1.05R!
        action = mgr.evaluate(
            _pos(volume=0.10, bid=1.10210, ask=1.10220),
            now=datetime(2026, 6, 10, 10, 30, tzinfo=UTC),
            m5_atr=0.0008,
            m15_direction=Direction.BULLISH,
        )
        self.assertEqual(action.action, ManagementActionType.PARTIAL_CLOSE_AND_BE)
        self.assertEqual(action.close_volume, 0.05)
        self.assertEqual(action.new_sl, 1.10020)  # entry + 0.10R

    def test_small_minimum_lot_skips_partial_and_moves_to_breakeven(self) -> None:
        mgr = ActiveTradeManager()
        action = mgr.evaluate(
            _pos(volume=0.01, bid=1.10210, ask=1.10220),
            now=datetime(2026, 6, 10, 10, 30, tzinfo=UTC),
            m5_atr=0.0008,
            m15_direction=Direction.BULLISH,
        )
        self.assertEqual(action.action, ManagementActionType.MOVE_SL)
        self.assertEqual(action.new_sl, 1.10020)

    def test_dynamic_atr_trailing_stop_ratchets_only_in_profit(self) -> None:
        mgr = ActiveTradeManager(TradeManagerConfig(trail_start_r=1.3, trail_atr_multiplier=1.2))
        # Already at breakeven (SL=1.1002), partial already taken, price at +1.8R (1.1036)
        action = mgr.evaluate(
            _pos(
                volume=0.05,
                sl=1.10020,
                bid=1.10360,
                ask=1.10370,
                partial_taken=True,
            ),
            now=datetime(2026, 6, 10, 11, 0, tzinfo=UTC),
            m5_atr=0.0010,
            m15_direction=Direction.BULLISH,
        )
        self.assertEqual(action.action, ManagementActionType.MOVE_SL)
        self.assertEqual(action.new_sl, 1.10240)  # 1.1036 - 1.2*0.0010

        # If SL is already tighter (1.1026), it MUST hold and never widen SL
        hold = mgr.evaluate(
            _pos(
                volume=0.05,
                sl=1.10260,
                bid=1.10360,
                ask=1.10370,
                partial_taken=True,
            ),
            now=datetime(2026, 6, 10, 11, 5, tzinfo=UTC),
            m5_atr=0.0010,
            m15_direction=Direction.BULLISH,
        )
        self.assertEqual(hold.action, ManagementActionType.HOLD)

    def test_m15_trend_reversal_exits_loser_but_lets_winning_runner_trail(self) -> None:
        mgr = ActiveTradeManager()
        # Below +0.8R -> exit early on M15 trend reversal
        action = mgr.evaluate(
            _pos(direction=Direction.BULLISH, bid=1.09950, ask=1.09960),
            now=datetime(2026, 6, 10, 11, 0, tzinfo=UTC),
            m5_atr=0.0008,
            m15_direction=Direction.BEARISH,
        )
        self.assertEqual(action.action, ManagementActionType.CLOSE_FULL)
        self.assertIn("m15_trend_reversal_exit", action.reason)

        # Above +1.5R -> DO NOT prematurely close on M15 micro-dip; let Chandelier trail manage it
        runner = mgr.evaluate(
            _pos(
                direction=Direction.BULLISH,
                volume=0.05,
                sl=1.10020,
                bid=1.10320,  # +1.6R
                ask=1.10330,
                partial_taken=True,
            ),
            now=datetime(2026, 6, 10, 11, 10, tzinfo=UTC),
            m5_atr=0.0008,
            m15_direction=Direction.BEARISH,
            chandelier_anchor=1.10360,
        )
        self.assertEqual(runner.action, ManagementActionType.MOVE_SL)
        assert runner.new_sl is not None
        self.assertAlmostEqual(runner.new_sl, 1.10260, places=5)  # 1.10360 - 1.25 * 0.0008

    def test_friday_flatten_and_max_hold_exit(self) -> None:
        mgr = ActiveTradeManager()
        friday_evening = datetime(2026, 6, 12, 20, 35, tzinfo=UTC)
        fri_action = mgr.evaluate(_pos(), now=friday_evening, m5_atr=0.0008)
        self.assertEqual(fri_action.action, ManagementActionType.CLOSE_FULL)
        self.assertIn("friday", fri_action.reason)

        opened = datetime(2026, 6, 10, 8, 0, tzinfo=UTC)
        stagnant_now = opened + timedelta(hours=9)
        stag_action = mgr.evaluate(
            _pos(opened_at=opened, bid=1.10020, ask=1.10030),
            now=stagnant_now,
            m5_atr=0.0008,
            m15_direction=Direction.BULLISH,
        )
        self.assertEqual(stag_action.action, ManagementActionType.CLOSE_FULL)
        self.assertIn("max_hold_stagnant_exit", stag_action.reason)


if __name__ == "__main__":
    unittest.main()
