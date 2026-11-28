"""Unit and synthetic multi-timeframe tests for MTFTrendPullbackStrategy."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from decimal import Decimal

from trading_platform.market_structure import Candle, Direction
from trading_platform.strategies import (
    GOLD_PROFILE,
    MTFMarketSnapshot,
    MTFStrategyConfig,
    MTFTrendPullbackStrategy,
    check_m15_trend_direction,
    detect_entry_confirmation,
    ema_series,
    is_in_active_session,
    profile_for_symbol,
    wilder_adx_series,
    wilder_atr_series,
    wilder_rsi_series,
)

LONDON_NY_TIME = datetime(2026, 6, 10, 13, 15, tzinfo=UTC)  # Wednesday 13:15 UTC


def _trend_candles(
    count: int,
    *,
    start: float,
    step: float,
    spread_bar: float,
) -> list[Candle]:
    """Generate clean directional trending OHLC bars."""
    candles: list[Candle] = []
    price = start
    for _ in range(count):
        o = price
        c = price + step
        hi = max(o, c) + spread_bar * 0.4
        lo = min(o, c) - spread_bar * 0.4
        candles.append(Candle(o, hi, lo, c))
        price = c
    return candles


def _bullish_pullback_m5(
    *,
    base: float = 1.1000,
    step: float = 0.00025,
    bar_size: float = 0.0005,
) -> list[Candle]:
    """Build a realistic oscillating M5 uptrend with a pullback into EMA20 + engulfing turn."""
    bars: list[Candle] = []
    price = base
    # 72 oscillating bullish-trend bars (realistic swings so RSI hovers ~55-65)
    pattern = (step * 1.6, step * 1.2, -step * 0.9, step * 1.1, -step * 0.7, step * 0.9)
    for i in range(72):
        delta = pattern[i % len(pattern)]
        o = price
        c = price + delta
        bars.append(Candle(o, max(o, c) + bar_size * 0.3, min(o, c) - bar_size * 0.3, c))
        price = c
    # 4-bar corrective pullback dipping into EMA20 and pushing RSI <= 48
    for d in (-0.0005, -0.0006, -0.0006, -0.0004):
        o = price
        c = price + d
        bars.append(Candle(o, o + 0.00015, c - 0.00020, c))
        price = c
    # Final confirmation bar: strong bullish engulfing reclaiming EMA20 cleanly
    prev = bars[-1]
    confirm = Candle(
        open=prev.close - 0.00005,
        high=prev.open + 0.00110,
        low=prev.low - 0.00010,
        close=prev.open + 0.00100,
    )
    bars.append(confirm)
    return bars


def _bearish_pullback_m5(
    *,
    base: float = 1.1500,
    step: float = -0.00025,
    bar_size: float = 0.0005,
) -> list[Candle]:
    """Build a realistic oscillating M5 downtrend with a rally into EMA20 + bearish engulfing."""
    bars: list[Candle] = []
    price = base
    pattern = (step * 1.6, step * 1.2, -step * 0.9, step * 1.1, -step * 0.7, step * 0.9)
    for i in range(72):
        delta = pattern[i % len(pattern)]
        o = price
        c = price + delta
        bars.append(Candle(o, max(o, c) + bar_size * 0.3, min(o, c) - bar_size * 0.3, c))
        price = c
    for rise in (0.0005, 0.0006, 0.0006, 0.0004):
        o = price
        c = price + rise
        bars.append(Candle(o, c + 0.00020, o - 0.00015, c))
        price = c
    prev = bars[-1]
    confirm = Candle(
        open=prev.close + 0.00005,
        high=prev.high + 0.00010,
        low=prev.open - 0.00110,
        close=prev.open - 0.00100,
    )
    bars.append(confirm)
    return bars


class MTFStrategyTests(unittest.TestCase):
    def test_wilder_indicators_produce_expected_directional_values(self) -> None:
        up = _trend_candles(240, start=1.0500, step=0.0004, spread_bar=0.0008)
        closes = [c.close for c in up]
        e50 = ema_series(closes, 50)
        e200 = ema_series(closes, 200)
        self.assertGreater(e50[-1], e200[-1])

        atr = wilder_atr_series(up, 14)
        self.assertGreater(atr[-1], 0.0)

        rsi = wilder_rsi_series(closes, 14)
        self.assertGreater(rsi[-1], 80.0)

        adx = wilder_adx_series(up, 14)
        self.assertGreater(adx[-1].adx, 25.0)
        self.assertGreater(adx[-1].plus_di, adx[-1].minus_di)

    def test_session_filter_allows_london_ny_and_blocks_asian_and_weekend(self) -> None:
        cfg = MTFStrategyConfig(enable_session_filter=True)
        self.assertTrue(is_in_active_session(datetime(2026, 6, 10, 8, 0, tzinfo=UTC), cfg)[0])
        self.assertTrue(is_in_active_session(datetime(2026, 6, 10, 15, 30, tzinfo=UTC), cfg)[0])
        self.assertFalse(is_in_active_session(datetime(2026, 6, 10, 3, 0, tzinfo=UTC), cfg)[0])
        self.assertFalse(is_in_active_session(datetime(2026, 6, 12, 19, 0, tzinfo=UTC), cfg)[0])
        self.assertFalse(is_in_active_session(datetime(2026, 6, 13, 12, 0, tzinfo=UTC), cfg)[0])

    def test_bullish_eurusd_mtf_pullback_emits_valid_proposal(self) -> None:
        h1 = tuple(_trend_candles(240, start=1.0500, step=0.0003, spread_bar=0.0008))
        m15 = tuple(_trend_candles(100, start=1.1000, step=0.0002, spread_bar=0.0006))
        m5 = tuple(_bullish_pullback_m5(base=1.1050))
        last_close = m5[-1].close
        snap = MTFMarketSnapshot(
            symbol="EURUSD",
            asset_class="forex",
            timestamp=LONDON_NY_TIME,
            bid=last_close,
            ask=last_close + 0.00008,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=m5,
            digits=5,
        )
        decision = MTFTrendPullbackStrategy().analyze(snap)
        self.assertEqual(decision.state, "PROPOSED", f"unexpected: {decision}")
        assert decision.proposal is not None
        self.assertEqual(decision.proposal.direction, Direction.BULLISH)
        self.assertLess(decision.proposal.stop_loss, decision.proposal.entry)
        self.assertGreater(decision.proposal.take_profit, decision.proposal.entry)
        self.assertGreaterEqual(decision.proposal.reward_risk, Decimal("1.95"))

    def test_bearish_gbpusd_mtf_pullback_emits_valid_short_proposal(self) -> None:
        h1 = tuple(_trend_candles(240, start=1.3500, step=-0.0003, spread_bar=0.0008))
        m15 = tuple(_trend_candles(100, start=1.2900, step=-0.0002, spread_bar=0.0006))
        m5 = tuple(_bearish_pullback_m5(base=1.2800))
        last_close = m5[-1].close
        snap = MTFMarketSnapshot(
            symbol="GBPUSD",
            asset_class="forex",
            timestamp=LONDON_NY_TIME,
            bid=last_close,
            ask=last_close + 0.00010,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=m5,
            digits=5,
        )
        decision = MTFTrendPullbackStrategy().analyze(snap)
        self.assertEqual(decision.state, "PROPOSED", f"unexpected: {decision}")
        assert decision.proposal is not None
        self.assertEqual(decision.proposal.direction, Direction.BEARISH)
        self.assertGreater(decision.proposal.stop_loss, decision.proposal.entry)
        self.assertLess(decision.proposal.take_profit, decision.proposal.entry)
        self.assertGreaterEqual(decision.proposal.reward_risk, Decimal("1.95"))

    def test_gold_profile_uses_gold_rr_and_spread_rules(self) -> None:
        self.assertEqual(profile_for_symbol("XAUUSD"), GOLD_PROFILE)
        self.assertEqual(profile_for_symbol("GOLD"), GOLD_PROFILE)
        h1 = tuple(_trend_candles(240, start=2300.0, step=0.6, spread_bar=2.0))
        m15 = tuple(_trend_candles(100, start=2400.0, step=0.4, spread_bar=1.5))
        # Build scaled oscillating gold M5 pullback
        bars: list[Candle] = []
        p = 2420.0
        gold_pat = (0.70, 0.55, -0.40, 0.50, -0.35, 0.45)
        for i in range(72):
            delta = gold_pat[i % len(gold_pat)]
            bars.append(Candle(p, max(p, p + delta) + 0.4, min(p, p + delta) - 0.4, p + delta))
            p += delta
        for d in (-0.9, -1.0, -1.0, -0.7):
            bars.append(Candle(p, p + 0.25, p + d - 0.3, p + d))
            p += d
        prev = bars[-1]
        bars.append(Candle(prev.close - 0.1, prev.open + 1.0, prev.low - 0.1, prev.open + 0.9))
        last_close = bars[-1].close

        # Wide spread on Gold is blocked
        wide_snap = MTFMarketSnapshot(
            symbol="XAUUSD",
            asset_class="gold",
            timestamp=LONDON_NY_TIME,
            bid=last_close,
            ask=last_close + 1.20,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=tuple(bars),
            digits=2,
        )
        self.assertEqual(MTFTrendPullbackStrategy().analyze(wide_snap).state, "SPREAD_BLOCKED")

        # Normal tight spread emits Gold 2.2R proposal
        tight_snap = MTFMarketSnapshot(
            symbol="XAUUSD",
            asset_class="gold",
            timestamp=LONDON_NY_TIME,
            bid=last_close,
            ask=last_close + 0.25,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=tuple(bars),
            digits=2,
        )
        decision = MTFTrendPullbackStrategy().analyze(tight_snap)
        self.assertEqual(decision.state, "PROPOSED", f"unexpected: {decision}")
        assert decision.proposal is not None
        self.assertGreaterEqual(decision.proposal.reward_risk, Decimal("2.15"))

    def test_m15_misalignment_blocks_entry(self) -> None:
        h1 = tuple(_trend_candles(240, start=1.0500, step=0.0003, spread_bar=0.0008))
        # M15 trending DOWN against H1 UP
        m15 = tuple(_trend_candles(100, start=1.1500, step=-0.0002, spread_bar=0.0006))
        m5 = tuple(_bullish_pullback_m5(base=1.1050))
        self.assertEqual(check_m15_trend_direction(m15), Direction.BEARISH)
        snap = MTFMarketSnapshot(
            symbol="EURUSD",
            asset_class="forex",
            timestamp=LONDON_NY_TIME,
            bid=m5[-1].close,
            ask=m5[-1].close + 0.00008,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=m5,
        )
        self.assertEqual(MTFTrendPullbackStrategy().analyze(snap).state, "M15_MISALIGNED")

    def test_confirmation_patterns_detect_pin_bar_engulfing_and_displacement(self) -> None:
        prev_bear = Candle(1.1020, 1.1025, 1.1005, 1.1010)
        self.assertEqual(
            detect_entry_confirmation(
                Candle(1.1009, 1.1028, 1.1004, 1.1025), prev_bear, Direction.BULLISH
            ),
            "bullish_engulfing",
        )
        self.assertEqual(
            detect_entry_confirmation(
                Candle(1.1015, 1.1020, 1.0990, 1.1018), prev_bear, Direction.BULLISH
            ),
            "bullish_rejection_pin",
        )
        self.assertEqual(
            detect_entry_confirmation(
                Candle(1.1015, 1.1035, 1.1014, 1.1033), prev_bear, Direction.BULLISH
            ),
            "bullish_displacement",
        )

    def test_key_level_pdh_blocks_long_entry_with_insufficient_room(self) -> None:
        h1 = tuple(_trend_candles(240, start=1.0500, step=0.0003, spread_bar=0.0008))
        m15 = tuple(_trend_candles(100, start=1.1000, step=0.0002, spread_bar=0.0006))
        m5 = tuple(_bullish_pullback_m5(base=1.1050))
        last_close = m5[-1].close
        # Place Prior Day High right above entry (only 0.0003 room < 1R)
        blocked_snap = MTFMarketSnapshot(
            symbol="EURUSD",
            asset_class="forex",
            timestamp=LONDON_NY_TIME,
            bid=last_close,
            ask=last_close + 0.00008,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=m5,
            digits=5,
            prev_day_high=last_close + 0.00030,
            prev_day_low=last_close - 0.01000,
        )
        blocked_dec = MTFTrendPullbackStrategy().analyze(blocked_snap)
        self.assertEqual(blocked_dec.state, "KEY_LEVEL_BLOCKED")

        # When PDH is far above (> 1R room), entry is allowed
        clear_snap = MTFMarketSnapshot(
            symbol="EURUSD",
            asset_class="forex",
            timestamp=LONDON_NY_TIME,
            bid=last_close,
            ask=last_close + 0.00008,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=m5,
            digits=5,
            prev_day_high=last_close + 0.00800,
            prev_day_low=last_close - 0.01000,
        )
        self.assertEqual(MTFTrendPullbackStrategy().analyze(clear_snap).state, "PROPOSED")

    def test_m5_ema_misalignment_blocks_v_reversal_trap(self) -> None:
        h1 = tuple(_trend_candles(240, start=1.0500, step=0.0003, spread_bar=0.0008))
        m15 = tuple(_trend_candles(100, start=1.1000, step=0.0002, spread_bar=0.0006))
        # M5 falling hard below EMA20 so EMA20 slopes down against H1/M15 bull bias
        m5 = tuple(_trend_candles(75, start=1.1200, step=-0.0002, spread_bar=0.0005))
        snap = MTFMarketSnapshot(
            symbol="EURUSD",
            asset_class="forex",
            timestamp=LONDON_NY_TIME,
            bid=m5[-1].close,
            ask=m5[-1].close + 0.00008,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=m5,
            digits=5,
        )
        self.assertEqual(MTFTrendPullbackStrategy().analyze(snap).state, "M5_EMA_MISALIGNED")


if __name__ == "__main__":
    unittest.main()
