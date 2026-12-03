"""Unit & regression tests for Jarvis Scalper v2.00 (H1/M15/M5 Anti-Reversal -> M1 BOS & Sweep)."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from trading_platform.market_structure import Candle, Direction
from trading_platform.strategies.scalper import (
    JarvisScalperStrategy,
    ScalperSnapshot,
    scalper_profile_for_symbol,
)

LONDON_ACTIVE = datetime(2026, 12, 3, 9, 30, tzinfo=UTC)
ASIAN_OFF = datetime(2026, 12, 3, 2, 15, tzinfo=UTC)


def _trend_bars(count: int, *, start: float, step: float, spread: float = 0.0003) -> list[Candle]:
    bars: list[Candle] = []
    price = start
    wave = (1.5, 1.1, -0.7, 1.2, -0.6, 0.9)
    for i in range(count):
        delta = step * wave[i % len(wave)]
        o = price
        c = price + delta
        hi = max(o, c) + spread * 0.75
        lo = min(o, c) - spread * 0.75
        bars.append(Candle(o, hi, lo, c))
        price = c
    return bars


def _bullish_m1_sweep_engulf_bars(base: float = 1.1050) -> list[Candle]:
    bars = _trend_bars(32, start=base - 0.0018, step=0.00006, spread=0.00025)
    lvl = bars[-1].close
    for i in range(12):
        off = 0.00008 if i % 2 == 0 else -0.00004
        bars.append(Candle(lvl, lvl + 0.00022, lvl - 0.00018, lvl + off))
    floor_low = min(b.low for b in bars[-12:])
    # Bar -2 sweeps liquidity below 12-bar floor
    bars.append(Candle(lvl + 0.00002, lvl + 0.00008, floor_low - 0.00006, lvl - 0.00010))
    # Bar -1 prints a full-bodied bullish engulfing impulse closing near its high
    bars.append(Candle(lvl - 0.00011, lvl + 0.00024, lvl - 0.00013, lvl + 0.00021))
    return bars


def _bullish_m1_bos_pullback_bars(base: float = 1.1050) -> list[Candle]:
    bars = _trend_bars(36, start=base - 0.0020, step=0.00007, spread=0.00025)
    top = bars[-1].close
    # 3-bar pullback touching EMA(9/21)
    bars.append(Candle(top, top + 0.00004, top - 0.00015, top - 0.00012))
    p1 = bars[-1].close
    bars.append(Candle(p1, p1 + 0.00003, p1 - 0.00014, p1 - 0.00010))
    p2 = bars[-1].close
    bars.append(Candle(p2, p2 + 0.00004, p2 - 0.00010, p2 - 0.00005))
    p3 = bars[-1].close
    # Full-bodied bullish displacement breaking cleanly above all 3 pullback highs (BOS!)
    bars.append(Candle(p3 - 0.00002, top + 0.00016, p3 - 0.00004, top + 0.00014))
    return bars


class JarvisScalperV2Tests(unittest.TestCase):
    def test_v2_profiles_have_calibrated_m1_sl_floors(self) -> None:
        self.assertEqual(scalper_profile_for_symbol("EURUSDz").min_sl_pips, 5.0)
        self.assertEqual(scalper_profile_for_symbol("GBPJPYz").min_sl_pips, 7.5)
        self.assertEqual(scalper_profile_for_symbol("XAUUSDz").min_sl_price, 1.80)

    def test_sweep_engulf_engine_emits_valid_long_scalp(self) -> None:
        h1 = tuple(_trend_bars(80, start=1.0800, step=0.00020, spread=0.0008))
        m15 = tuple(_trend_bars(90, start=1.0900, step=0.00012, spread=0.0006))
        m5 = tuple(_trend_bars(60, start=1.1000, step=0.00008, spread=0.0004))
        m1 = tuple(_bullish_m1_sweep_engulf_bars(base=1.1050))
        close_p = m1[-1].close
        snap = ScalperSnapshot(
            symbol="EURUSDz",
            asset_class="forex",
            timestamp=LONDON_ACTIVE,
            bid=close_p,
            ask=close_p + 0.00002,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=m5,
            m1_candles=m1,
            session_vwap=close_p - 0.00050,
            digits=5,
        )
        dec = JarvisScalperStrategy(enable_pullback_engine=False).analyze(snap)
        self.assertEqual(dec.state, "PROPOSED", f"unexpected: {dec}")
        assert dec.proposal is not None
        self.assertEqual(dec.proposal.direction, Direction.BULLISH)
        self.assertEqual(dec.proposal.setup_id, "sweep_engulf")
        self.assertGreaterEqual(float(dec.proposal.entry - dec.proposal.stop_loss), 0.00049)

    def test_bos_displacement_engine_emits_valid_long_scalp(self) -> None:
        h1 = tuple(_trend_bars(80, start=1.0800, step=0.00020, spread=0.0008))
        m15 = tuple(_trend_bars(90, start=1.0900, step=0.00012, spread=0.0006))
        m5 = tuple(_trend_bars(60, start=1.1000, step=0.00008, spread=0.0004))
        m1 = tuple(_bullish_m1_bos_pullback_bars(base=1.1050))
        close_p = m1[-1].close
        snap = ScalperSnapshot(
            symbol="EURUSDz",
            asset_class="forex",
            timestamp=LONDON_ACTIVE,
            bid=close_p,
            ask=close_p + 0.00002,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=m5,
            m1_candles=m1,
            session_vwap=close_p - 0.00040,
            digits=5,
        )
        dec = JarvisScalperStrategy(enable_sweep_engine=False).analyze(snap)
        self.assertEqual(dec.state, "PROPOSED", f"unexpected: {dec}")
        assert dec.proposal is not None
        self.assertEqual(dec.proposal.direction, Direction.BULLISH)
        self.assertEqual(dec.proposal.setup_id, "bos_disp")

    def test_regression_blocks_weak_doji_pin_and_counter_m5_reversal(self) -> None:
        h1 = tuple(_trend_bars(80, start=1.0800, step=0.00020, spread=0.0008))
        m15 = tuple(_trend_bars(90, start=1.0900, step=0.00012, spread=0.0006))
        m5 = _trend_bars(60, start=1.1000, step=0.00008, spread=0.0004)
        m1 = _bullish_m1_bos_pullback_bars(base=1.1050)
        # Replace trigger candle with a tiny 0.1p doji pin (like today's losing AUDUSDz trade)
        p = m1[-2].close
        doji_m1 = tuple(m1[:-1] + [Candle(p, p + 0.00012, p - 0.00002, p + 0.00001)])
        close_p = doji_m1[-1].close
        doji_snap = ScalperSnapshot(
            symbol="EURUSDz",
            asset_class="forex",
            timestamp=LONDON_ACTIVE,
            bid=close_p,
            ask=close_p + 0.00002,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=tuple(m5),
            m1_candles=doji_m1,
            session_vwap=close_p - 0.00040,
        )
        self.assertEqual(JarvisScalperStrategy().analyze(doji_snap).state, "WAIT_IMPULSE")

        # Counter-trend M5 reversal bar (like today's GBPJPYz M5 12:15 bar) blocked immediately
        m5_rev = list(m5)
        last_m5 = m5_rev[-1]
        m5_rev[-1] = Candle(
            last_m5.high + 0.0005, last_m5.high + 0.0006, last_m5.low, last_m5.close
        )
        rev_snap = ScalperSnapshot(
            symbol="EURUSDz",
            asset_class="forex",
            timestamp=LONDON_ACTIVE,
            bid=m1[-1].close,
            ask=m1[-1].close + 0.00002,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=tuple(m5_rev),
            m1_candles=tuple(m1),
            session_vwap=m1[-1].close - 0.00040,
        )
        self.assertEqual(JarvisScalperStrategy().analyze(rev_snap).state, "M5_COUNTER_IMPULSE")

        # Off-session Asian hours blocked
        asian_snap = ScalperSnapshot(
            symbol="EURUSDz",
            asset_class="forex",
            timestamp=ASIAN_OFF,
            bid=m1[-1].close,
            ask=m1[-1].close + 0.00002,
            h1_candles=h1,
            m15_candles=m15,
            m5_candles=tuple(m5),
            m1_candles=tuple(m1),
            session_vwap=m1[-1].close - 0.00040,
        )
        self.assertEqual(JarvisScalperStrategy().analyze(asian_snap).state, "OFF_SESSION")


if __name__ == "__main__":
    unittest.main()
