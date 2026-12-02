"""Comprehensive tests for the dedicated NASDAQ-100 ORB+VWAP strategy, manager, and bot."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from trading_platform.market_data import MarketBar
from trading_platform.market_structure import Candle, Direction
from trading_platform.mt5_adapter import (
    UniversalMT5Client,
    UniversalMT5Config,
    resolve_broker_symbol,
)
from trading_platform.nasdaq_runner import JervisNasdaqBot, NasdaqBotConfig
from trading_platform.news_guard import (
    EconomicEvent,
    EconomicNewsGuard,
    NewsAction,
    NewsGuardConfig,
    symbol_currencies,
)
from trading_platform.strategies.nasdaq_orb_vwap import (
    NasdaqMarketSnapshot,
    NasdaqORBVWAPStrategy,
    NasdaqTradeManager,
    OpeningRange,
    compute_opening_range,
    compute_session_vwap,
    is_us_eastern_dst,
    to_new_york_time,
)
from trading_platform.trade_manager import ManagedPosition, ManagementActionType


def _make_bars(
    start_utc: datetime,
    step_minutes: int,
    candles: list[Candle],
    symbol: str = "USTEC",
    timeframe: str = "M5",
) -> tuple[MarketBar, ...]:
    return tuple(
        MarketBar(
            symbol=symbol,
            timeframe=timeframe,
            opened_at=start_utc + timedelta(minutes=step_minutes * idx),
            candle=candle,
            volume=150.0,
            source="test",
        )
        for idx, candle in enumerate(candles)
    )


def _trend_candles(count: int, start: float, step: float, bar_size: float) -> list[Candle]:
    bars: list[Candle] = []
    p = start
    wave = (1.5, 1.1, -0.7, 1.2, -0.6, 0.9)
    for idx in range(count):
        delta = step * wave[idx % len(wave)]
        o = p
        c = p + delta
        bars.append(Candle(o, max(o, c) + bar_size * 0.75, min(o, c) - bar_size * 0.75, c))
        p = c
    return bars


class NasdaqStrategyAndBotTests(unittest.TestCase):
    def test_us_dst_and_new_york_clock_conversion(self) -> None:
        # Summer (June -> EDT = UTC-4): 13:30 UTC == 09:30 EDT
        summer_open_utc = datetime(2026, 6, 10, 13, 30, tzinfo=UTC)
        self.assertTrue(is_us_eastern_dst(summer_open_utc))
        ny_summer = to_new_york_time(summer_open_utc)
        self.assertEqual((ny_summer.hour, ny_summer.minute), (9, 30))

        # Winter (January -> EST = UTC-5): 14:30 UTC == 09:30 EST
        winter_open_utc = datetime(2026, 1, 14, 14, 30, tzinfo=UTC)
        self.assertFalse(is_us_eastern_dst(winter_open_utc))
        ny_winter = to_new_york_time(winter_open_utc)
        self.assertEqual((ny_winter.hour, ny_winter.minute), (9, 30))

    def test_nasdaq_symbol_discovery_and_usd_news_mapping(self) -> None:
        self.assertEqual(symbol_currencies("NAS100"), frozenset({"USD"}))
        self.assertEqual(symbol_currencies("USTECz"), frozenset({"USD"}))
        self.assertEqual(symbol_currencies("US100.cash"), frozenset({"USD"}))
        self.assertEqual(symbol_currencies("NDX100.pro"), frozenset({"USD"}))

        class _FakeTerm:
            SYMBOL_TRADE_MODE_DISABLED = 0
            SYMBOL_TRADE_MODE_CLOSEONLY = 3
            SYMBOL_TRADE_MODE_FULL = 4

            def __init__(self, name: str) -> None:
                self.sym = SimpleNamespace(name=name, trade_mode=self.SYMBOL_TRADE_MODE_FULL)

            def symbol_info(self, name: str) -> object | None:
                return self.sym if name == self.sym.name else None

            def symbols_get(self) -> tuple[object, ...]:
                return (self.sym,)

            def symbol_select(self, name: str, _en: bool) -> bool:
                return name == self.sym.name

        for broker_ticker in ("USTECz", "US100.cash", "NAS100.raw", "USTECH100", "NDX100m"):
            resolved = resolve_broker_symbol(_FakeTerm(broker_ticker), "NAS100")
            self.assertEqual(resolved, broker_ticker)

    def test_orb_vwap_retest_engine_emits_long_nasdaq_proposal(self) -> None:
        # Summer EDT: 09:30 ET == 13:30 UTC. We evaluate at 10:05 ET == 14:05 UTC.
        now_utc = datetime(2026, 6, 10, 14, 5, tzinfo=UTC)
        h1_candles = _trend_candles(240, start=18500.0, step=4.0, bar_size=18.0)
        m15_candles = _trend_candles(100, start=19200.0, step=3.0, bar_size=14.0)

        # Build 60 pre-market M5 bars ending at 13:25 UTC, then NY open bars 13:30..14:00 UTC
        pre_candles = _trend_candles(60, start=19400.0, step=1.0, bar_size=12.0)
        # 10m Opening Range bars (09:30, 09:35 ET): ORL=19485, ORH=19515 (height=30)
        ny_bars = [
            Candle(19495.0, 19510.0, 19485.0, 19502.0),  # 09:30 ET
            Candle(19502.0, 19515.0, 19492.0, 19508.0),  # 09:35 ET
            # 09:40 ET: Clean breakout close above ORH (19515) & VWAP
            Candle(19508.0, 19528.0, 19504.0, 19524.0),
            # 09:45 ET: Pullback bar testing ORH
            Candle(19524.0, 19525.0, 19514.0, 19517.0),
            # 09:50 ET: Bullish engulfing retest off ORH closing cleanly above ORH & VWAP
            Candle(19516.5, 19532.0, 19514.5, 19530.0),
        ]
        m5_all = pre_candles + ny_bars
        ny_open_utc = datetime(2026, 6, 10, 13, 30, tzinfo=UTC)
        m5_start = ny_open_utc - timedelta(minutes=5 * len(pre_candles))
        m5_bars = _make_bars(m5_start, 5, m5_all, timeframe="M5")
        h1_start = now_utc - timedelta(hours=len(h1_candles))
        h1_bars = _make_bars(h1_start, 60, h1_candles, timeframe="H1")
        m15_bars = _make_bars(
            now_utc - timedelta(minutes=15 * len(m15_candles)), 15, m15_candles, timeframe="M15"
        )

        # Verify 10m OR and VWAP computations
        ny_date = to_new_york_time(now_utc).date()
        or_obj = compute_opening_range(m5_bars, session_date_et=ny_date, or_minutes=10)
        assert or_obj is not None
        self.assertEqual(or_obj.high, 19515.0)
        self.assertEqual(or_obj.low, 19485.0)
        vwap_pts = compute_session_vwap(m5_bars, session_date_et=ny_date)
        self.assertEqual(len(vwap_pts), 5)

        snap = NasdaqMarketSnapshot(
            symbol="NAS100",
            timestamp=now_utc,
            bid=19530.0,
            ask=19531.5,
            h1_bars=h1_bars,
            m15_bars=m15_bars,
            m5_bars=m5_bars,
            digits=2,
        )
        decision = NasdaqORBVWAPStrategy().analyze(snap)
        self.assertEqual(decision.state, "PROPOSED", f"unexpected: {decision}")
        assert decision.proposal is not None
        self.assertEqual(decision.proposal.direction, Direction.BULLISH)
        self.assertIn("orb_vwap_retest", decision.proposal.setup_id)
        self.assertGreaterEqual(decision.proposal.reward_risk, Decimal("2.15"))

        # Verify PDH guard blocks buying directly into Prior Day High resistance
        pdh_blocked = NasdaqMarketSnapshot(
            symbol="NAS100",
            timestamp=now_utc,
            bid=19530.0,
            ask=19531.5,
            h1_bars=h1_bars,
            m15_bars=m15_bars,
            m5_bars=m5_bars,
            digits=2,
            prev_day_high=19540.0,  # Only 8.5 pts room < 1R SL (>=30 pts)
            prev_day_low=19200.0,
        )
        self.assertEqual(NasdaqORBVWAPStrategy().analyze(pdh_blocked).state, "KEY_LEVEL_BLOCKED")

    def test_session_filter_blocks_premarket_and_post_cutoff(self) -> None:
        h1_bars = _make_bars(
            datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
            60,
            _trend_candles(240, 19000.0, 2.0, 15.0),
            timeframe="H1",
        )
        m15_bars = _make_bars(
            datetime(2026, 6, 9, 0, 0, tzinfo=UTC),
            15,
            _trend_candles(100, 19400.0, 1.0, 10.0),
            timeframe="M15",
        )
        m5_bars = _make_bars(
            datetime(2026, 6, 10, 8, 0, tzinfo=UTC),
            5,
            _trend_candles(60, 19450.0, 0.5, 8.0),
            timeframe="M5",
        )
        # 08:00 ET (12:00 UTC) -> WAIT_NY_OPEN (before 08:30 ET futures open)
        early = NasdaqMarketSnapshot(
            symbol="NAS100",
            timestamp=datetime(2026, 6, 10, 12, 0, tzinfo=UTC),
            bid=19500.0,
            ask=19501.0,
            h1_bars=h1_bars,
            m15_bars=m15_bars,
            m5_bars=m5_bars,
        )
        self.assertEqual(NasdaqORBVWAPStrategy().analyze(early).state, "WAIT_NY_OPEN")

        # 08:35 ET (12:35 UTC) -> Active NY Pre-Market Futures scan (NOT blocked!)
        premarket = NasdaqMarketSnapshot(
            symbol="NAS100",
            timestamp=datetime(2026, 6, 10, 12, 35, tzinfo=UTC),
            bid=19500.0,
            ask=19501.0,
            h1_bars=h1_bars,
            m15_bars=m15_bars,
            m5_bars=m5_bars,
        )
        self.assertEqual(NasdaqORBVWAPStrategy().analyze(premarket).state, "SCANNING")

        # 09:25 ET (13:25 UTC) -> Paused before 09:30 ET cash open bell whip
        pre_bell = NasdaqMarketSnapshot(
            symbol="NAS100",
            timestamp=datetime(2026, 6, 10, 13, 25, tzinfo=UTC),
            bid=19500.0,
            ask=19501.0,
            h1_bars=h1_bars,
            m15_bars=m15_bars,
            m5_bars=m5_bars,
        )
        self.assertEqual(NasdaqORBVWAPStrategy().analyze(pre_bell).state, "WAIT_NY_OPEN")

        # 15:10 ET (19:10 UTC) -> SESSION_BLOCKED
        late = NasdaqMarketSnapshot(
            symbol="NAS100",
            timestamp=datetime(2026, 6, 10, 19, 10, tzinfo=UTC),
            bid=19500.0,
            ask=19501.0,
            h1_bars=h1_bars,
            m15_bars=m15_bars,
            m5_bars=m5_bars,
        )
        self.assertEqual(NasdaqORBVWAPStrategy().analyze(late).state, "SESSION_BLOCKED")

    def test_nasdaq_trade_manager_eod_flatten_failed_orb_and_ema9_runner(self) -> None:
        mgr = NasdaqTradeManager()
        opened = datetime(2026, 6, 10, 14, 0, tzinfo=UTC)  # 10:00 ET
        pos = ManagedPosition(
            ticket=9001,
            canonical_symbol="NAS100",
            broker_symbol="USTECz",
            direction=Direction.BULLISH,
            volume=0.20,
            entry_price=19530.0,
            current_sl=19500.0,  # 1R = 30 pts
            current_tp=19596.0,
            bid=19520.0,
            ask=19521.5,
            opened_at=opened,
            digits=2,
            point=0.01,
            volume_min=0.01,
            volume_step=0.01,
            initial_risk_price=30.0,
        )
        # 1. Failed-breakout time stop after 25m back below VWAP
        failed = mgr.evaluate(
            pos,
            now=opened + timedelta(minutes=25),
            m5_atr=15.0,
            session_vwap=19525.0,
            opening_range=OpeningRange(to_new_york_time(opened).date(), 19525.0, 19495.0, 3),
        )
        self.assertEqual(failed.action, ManagementActionType.CLOSE_FULL)
        self.assertIn("failed_breakout_time_stop", failed.reason)

        # 2. Mandatory 15:50 ET EOD flatten (19:50 UTC in June EDT)
        eod = mgr.evaluate(
            pos,
            now=datetime(2026, 6, 10, 19, 52, tzinfo=UTC),
            m5_atr=15.0,
        )
        self.assertEqual(eod.action, ManagementActionType.CLOSE_FULL)
        self.assertIn("ny_eod_flatten", eod.reason)

        # 3. Fast M5 EMA(9) runner trail at +1.8R
        runner_pos = ManagedPosition(
            ticket=9002,
            canonical_symbol="NAS100",
            broker_symbol="USTECz",
            direction=Direction.BULLISH,
            volume=0.10,
            entry_price=19530.0,
            current_sl=19555.0,  # Already trailed past BE
            current_tp=19620.0,
            bid=19585.0,  # +1.83R
            ask=19586.5,
            opened_at=opened,
            digits=2,
            point=0.01,
            volume_min=0.01,
            volume_step=0.01,
            initial_risk_price=30.0,
            partial_taken=True,
        )
        runner_act = mgr.evaluate(
            runner_pos,
            now=opened + timedelta(minutes=40),
            m5_atr=15.0,
            m5_ema9=19578.0,  # EMA9 - 0.3*ATR = 19573.5 > 19555 & tighter than ATR trail (19566.25)
            m15_direction=Direction.BULLISH,
        )
        self.assertEqual(runner_act.action, ManagementActionType.MOVE_SL)
        assert runner_act.new_sl is not None
        self.assertGreater(runner_act.new_sl, 19565.0)

    def test_nasdaq_bot_closes_open_trade_before_usd_fomc_news(self) -> None:
        now = datetime(2026, 6, 10, 17, 50, tzinfo=UTC)  # 13:50 ET (10m before 14:00 ET FOMC)

        class _FakeNqTerminal:
            ACCOUNT_TRADE_MODE_DEMO = 0
            SYMBOL_TRADE_MODE_DISABLED = 0
            SYMBOL_TRADE_MODE_CLOSEONLY = 3
            SYMBOL_TRADE_MODE_FULL = 4
            SYMBOL_FILLING_IOC = 2
            ORDER_FILLING_IOC = 1
            ORDER_FILLING_FOK = 0
            ORDER_FILLING_RETURN = 2
            ORDER_TYPE_BUY = 0
            ORDER_TYPE_SELL = 1
            POSITION_TYPE_BUY = 0
            POSITION_TYPE_SELL = 1
            TRADE_ACTION_DEAL = 1
            ORDER_TIME_GTC = 0
            TRADE_RETCODE_DONE = 10009
            TIMEFRAME_M5 = 5
            TIMEFRAME_M15 = 15
            TIMEFRAME_H1 = 16385

            def __init__(self) -> None:
                self.sym = SimpleNamespace(
                    name="US100.cash",
                    trade_mode=self.SYMBOL_TRADE_MODE_FULL,
                    digits=2,
                    point=0.01,
                    volume_min=0.01,
                    volume_max=50.0,
                    volume_step=0.01,
                    trade_stops_level=10,
                    trade_freeze_level=0,
                    filling_mode=self.SYMBOL_FILLING_IOC,
                )
                self.sent: list[dict[str, object]] = []

            def initialize(self, **_: object) -> bool:
                return True

            def shutdown(self) -> None:
                pass

            def terminal_info(self) -> object:
                return SimpleNamespace(connected=True, trade_allowed=True)

            def account_info(self) -> object:
                return SimpleNamespace(
                    login=12345,
                    server="Broker-Demo",
                    currency="USD",
                    balance=10000.0,
                    equity=10000.0,
                    trade_mode=0,
                    trade_allowed=True,
                    trade_expert=True,
                )

            def symbols_get(self) -> tuple[object, ...]:
                return (self.sym,)

            def symbol_info(self, name: str) -> object | None:
                return self.sym if name == "US100.cash" else None

            def symbol_select(self, name: str, _en: bool) -> bool:
                return name == "US100.cash"

            def symbol_info_tick(self, _name: str) -> object:
                ts = int(now.timestamp())
                return SimpleNamespace(time=ts, time_msc=ts * 1000, bid=19550.0, ask=19551.5)

            def copy_rates_from_pos(
                self, _sym: str, tf: int, _start: int, count: int
            ) -> tuple[dict[str, float | int], ...]:
                step = 3600 if tf == self.TIMEFRAME_H1 else 900 if tf == self.TIMEFRAME_M15 else 300
                base = int(now.timestamp())
                return tuple(
                    {
                        "time": base - (count - i) * step,
                        "open": 19500.0 + i,
                        "high": 19505.0 + i,
                        "low": 19495.0 + i,
                        "close": 19501.0 + i,
                        "tick_volume": 100,
                    }
                    for i in range(count)
                )

            def positions_get(self) -> tuple[object, ...]:
                return (
                    SimpleNamespace(
                        ticket=8888,
                        symbol="US100.cash",
                        type=self.POSITION_TYPE_BUY,
                        volume=0.10,
                        price_open=19520.0,
                        sl=19490.0,
                        tp=19586.0,
                        time=int((now - timedelta(minutes=30)).timestamp()),
                        magic=26092903,
                    ),
                )

            def order_send(self, req: dict[str, object]) -> object:
                self.sent.append(dict(req))
                return SimpleNamespace(retcode=self.TRADE_RETCODE_DONE, order=9999)

            def last_error(self) -> str:
                return "ok"

        term = _FakeNqTerminal()
        news = EconomicNewsGuard(
            NewsGuardConfig(exit_before_minutes=15, block_before_minutes=30),
            static_events=[
                EconomicEvent("FOMC Rate Decision", "USD", "High", now + timedelta(minutes=10))
            ],
        )
        self.assertEqual(news.evaluate("US100.cash", now).action, NewsAction.EXIT_OPEN_TRADES)

        client = UniversalMT5Client(UniversalMT5Config(magic_number=26092903), terminal=term)
        bot = JervisNasdaqBot(
            NasdaqBotConfig(auto_trade=True, magic_number=26092903),
            client=client,
            news_guard=news,
        )
        discovered = bot.connect_and_discover()
        self.assertEqual(discovered, "US100.cash")
        mgmt_events, _ = bot.run_cycle(now=now)
        self.assertTrue(any("CLOSED NAS100 #8888" in msg and "FOMC" in msg for msg in mgmt_events))
        self.assertEqual(len(term.sent), 1)
        self.assertEqual(term.sent[0]["position"], 8888)


if __name__ == "__main__":
    unittest.main()
