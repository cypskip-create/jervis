"""Tests for broker-agnostic UniversalMT5Client and full JervisForexGoldBot lifecycle."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from trading_platform.demo_runner import BotConfig, JervisForexGoldBot
from trading_platform.market_structure import Direction
from trading_platform.mt5_adapter import (
    UniversalMT5Client,
    UniversalMT5Config,
    calculate_broker_risk_volume,
    resolve_broker_symbol,
)
from trading_platform.news_guard import EconomicEvent, EconomicNewsGuard, NewsGuardConfig


class FakeBrokerTerminal:
    """Simulates ANY MT5 broker (custom suffix, UTC+3 clock, RETURN-only fill, etc.)."""

    ACCOUNT_TRADE_MODE_DEMO = 0
    ACCOUNT_TRADE_MODE_REAL = 2
    SYMBOL_TRADE_MODE_DISABLED = 0
    SYMBOL_TRADE_MODE_CLOSEONLY = 3
    SYMBOL_TRADE_MODE_FULL = 4
    SYMBOL_FILLING_FOK = 1
    SYMBOL_FILLING_IOC = 2
    ORDER_FILLING_FOK = 0
    ORDER_FILLING_IOC = 1
    ORDER_FILLING_RETURN = 2
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1
    POSITION_TYPE_BUY = 0
    POSITION_TYPE_SELL = 1
    TRADE_ACTION_DEAL = 1
    TRADE_ACTION_SLTP = 6
    ORDER_TIME_GTC = 0
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_INVALID_FILL = 10030
    DEAL_TYPE_BUY = 0
    DEAL_TYPE_SELL = 1
    TIMEFRAME_M5 = 5
    TIMEFRAME_M15 = 15
    TIMEFRAME_H1 = 16385

    def __init__(
        self,
        *,
        suffix: str = ".raw",
        gold_name: str = "GOLD",
        server_utc_offset_hours: int = 3,
        accept_only_return_fill: bool = False,
        currency: str = "EUR",
    ) -> None:
        self.suffix = suffix
        self.gold_name = gold_name
        self.server_offset = server_utc_offset_hours * 3600
        self.accept_only_return_fill = accept_only_return_fill
        self.currency = currency
        self.sent_requests: list[dict[str, object]] = []
        self.open_positions: list[SimpleNamespace] = []
        self._next_ticket = 5000
        self._catalog = [
            SimpleNamespace(
                name=f"EURUSD{suffix}",
                trade_mode=self.SYMBOL_TRADE_MODE_FULL,
                digits=5,
                point=0.00001,
                volume_min=0.01,
                volume_max=100.0,
                volume_step=0.01,
                trade_stops_level=10,
                trade_freeze_level=0,
                trade_tick_size=0.00001,
                trade_tick_value=0.92,
                filling_mode=self.SYMBOL_FILLING_IOC,
            ),
            SimpleNamespace(
                name=gold_name,
                trade_mode=self.SYMBOL_TRADE_MODE_FULL,
                digits=2,
                point=0.01,
                volume_min=0.01,
                volume_max=50.0,
                volume_step=0.01,
                trade_stops_level=20,
                trade_freeze_level=0,
                trade_tick_size=0.01,
                trade_tick_value=0.92,
                filling_mode=self.SYMBOL_FILLING_FOK,
            ),
            SimpleNamespace(
                name=f"GBPJPY{suffix}",
                trade_mode=self.SYMBOL_TRADE_MODE_FULL,
                digits=3,
                point=0.001,
                volume_min=0.01,
                volume_max=100.0,
                volume_step=0.01,
                trade_stops_level=15,
                trade_freeze_level=0,
                trade_tick_size=0.001,
                trade_tick_value=0.60,
                filling_mode=0,
            ),
        ]
        self._by_name = {s.name: s for s in self._catalog}

    def initialize(self, **_: object) -> bool:
        return True

    def shutdown(self) -> None:
        pass

    def terminal_info(self) -> object:
        return SimpleNamespace(connected=True, trade_allowed=True)

    def account_info(self) -> object:
        return SimpleNamespace(
            login=987654,
            server="AnyBroker-ECN-Demo",
            currency=self.currency,
            balance=10000.0,
            equity=10000.0,
            trade_mode=self.ACCOUNT_TRADE_MODE_DEMO,
            trade_allowed=True,
            trade_expert=True,
        )

    def symbols_get(self) -> tuple[object, ...]:
        return tuple(self._catalog)

    def symbol_info(self, name: str) -> object | None:
        return self._by_name.get(name)

    def symbol_select(self, name: str, _enable: bool) -> bool:
        return name in self._by_name

    def symbol_info_tick(self, name: str) -> object | None:
        if name not in self._by_name:
            return None
        now_srv = int(datetime.now(UTC).timestamp()) + self.server_offset
        if "GOLD" in name or "XAU" in name:
            return SimpleNamespace(time=now_srv, time_msc=now_srv * 1000, bid=2450.00, ask=2450.25)
        if "JPY" in name:
            return SimpleNamespace(time=now_srv, time_msc=now_srv * 1000, bid=195.500, ask=195.515)
        return SimpleNamespace(time=now_srv, time_msc=now_srv * 1000, bid=1.11600, ask=1.11608)

    def order_calc_profit(
        self, order_type: int, symbol: str, volume: float, price_open: float, price_close: float
    ) -> float:
        sign = 1.0 if order_type == self.ORDER_TYPE_BUY else -1.0
        # Realistic EUR-denominated loss per lot
        contract = 100.0 if ("GOLD" in symbol or "XAU" in symbol) else 100000.0
        rate = 0.92 if "JPY" not in symbol else 0.006
        return (price_close - price_open) * sign * contract * volume * rate

    def copy_rates_from_pos(
        self, symbol: str, timeframe: int, start_pos: int, count: int
    ) -> tuple[dict[str, float | int], ...]:
        base_ts = int(datetime(2026, 6, 10, 12, 0, tzinfo=UTC).timestamp()) + self.server_offset
        step_sec = (
            3600
            if timeframe == self.TIMEFRAME_H1
            else 900
            if timeframe == self.TIMEFRAME_M15
            else 300
        )
        bars: list[dict[str, float | int]] = []
        price = 1.0500 if timeframe == self.TIMEFRAME_H1 else 1.1000
        step = 0.0003 if timeframe == self.TIMEFRAME_H1 else 0.0002
        for idx in range(count):
            t = base_ts - (count - idx + start_pos) * step_sec
            o = price
            c = price + step
            bars.append(
                {
                    "time": t,
                    "open": o,
                    "high": max(o, c) + 0.0003,
                    "low": min(o, c) - 0.0003,
                    "close": c,
                    "tick_volume": 100,
                }
            )
            price = c
        return tuple(bars)

    def positions_get(self) -> tuple[object, ...]:
        return tuple(self.open_positions)

    def history_deals_get(self, *_: object) -> tuple[object, ...]:
        return ()

    def order_send(self, request: dict[str, object]) -> object:
        self.sent_requests.append(dict(request))
        if (
            request.get("action") == self.TRADE_ACTION_DEAL
            and self.accept_only_return_fill
            and request.get("type_filling") != self.ORDER_FILLING_RETURN
        ):
            return SimpleNamespace(retcode=self.TRADE_RETCODE_INVALID_FILL, comment="invalid fill")
        self._next_ticket += 1
        return SimpleNamespace(
            retcode=self.TRADE_RETCODE_DONE, order=self._next_ticket, comment="ok"
        )

    def last_error(self) -> str:
        return "ok"


class UniversalMT5Tests(unittest.TestCase):
    def test_auto_discovers_symbols_across_any_broker_suffix_or_alias(self) -> None:
        term = FakeBrokerTerminal(suffix=".raw", gold_name="GOLD")
        self.assertEqual(resolve_broker_symbol(term, "EURUSD"), "EURUSD.raw")
        self.assertEqual(resolve_broker_symbol(term, "GBPJPY"), "GBPJPY.raw")
        self.assertEqual(resolve_broker_symbol(term, "XAUUSD"), "GOLD")
        self.assertIsNone(resolve_broker_symbol(term, "USDCHF"))

        exness = FakeBrokerTerminal(suffix="z", gold_name="XAUUSDz")
        self.assertEqual(resolve_broker_symbol(exness, "EURUSD"), "EURUSDz")
        self.assertEqual(resolve_broker_symbol(exness, "XAUUSD"), "XAUUSDz")

    def test_server_timezone_offset_does_not_cause_false_stale_quotes(self) -> None:
        # Broker running on UTC+3 server clock!
        term = FakeBrokerTerminal(server_utc_offset_hours=3)
        client = UniversalMT5Client(UniversalMT5Config(), terminal=term)
        quote = client.get_live_quote("EURUSD.raw")
        self.assertAlmostEqual(quote.bid, 1.11600)
        self.assertAlmostEqual(quote.ask, 1.11608)

    def test_filling_mode_automatically_falls_back_to_return(self) -> None:
        term = FakeBrokerTerminal(accept_only_return_fill=True)
        client = UniversalMT5Client(UniversalMT5Config(), terminal=term)
        res = client.open_position(
            broker_symbol="EURUSD.raw",
            direction=Direction.BULLISH,
            volume=0.10,
            stop_loss=1.11400,
            take_profit=1.12000,
        )
        self.assertEqual(res.retcode, term.TRADE_RETCODE_DONE)
        # First tried IOC (rejected 10030), automatically succeeded with RETURN
        self.assertEqual(term.sent_requests[-1]["type_filling"], term.ORDER_FILLING_RETURN)

    def test_broker_risk_volume_works_on_non_usd_account_currency(self) -> None:
        term = FakeBrokerTerminal(currency="EUR")
        vol, loss = calculate_broker_risk_volume(
            term,
            broker_symbol="EURUSD.raw",
            direction=Direction.BULLISH,
            entry=1.11600,
            stop_loss=1.11400,
            equity=10000.0,
            risk_fraction=0.005,  # 50 EUR risk budget
        )
        self.assertGreater(vol, 0.0)
        self.assertLessEqual(loss, 50.0)

    def test_bot_proactively_closes_open_position_before_high_impact_news(self) -> None:
        term = FakeBrokerTerminal(suffix=".raw")
        now = datetime(2026, 6, 10, 12, 20, tzinfo=UTC)
        # Simulate an open EURUSD position managed by Jervis
        term.open_positions.append(
            SimpleNamespace(
                ticket=7777,
                symbol="EURUSD.raw",
                type=term.POSITION_TYPE_BUY,
                volume=0.10,
                price_open=1.11500,
                sl=1.11300,
                tp=1.11900,
                time=int((now - timedelta(minutes=25)).timestamp()) + term.server_offset,
                magic=26092902,
            )
        )
        news_guard = EconomicNewsGuard(
            NewsGuardConfig(exit_before_minutes=15, block_before_minutes=30),
            static_events=[
                EconomicEvent(
                    title="US CPI m/m",
                    currency="USD",
                    impact="High",
                    scheduled_at=datetime(2026, 6, 10, 12, 30, tzinfo=UTC),
                )
            ],
        )
        client = UniversalMT5Client(UniversalMT5Config(magic_number=26092902), terminal=term)
        bot = JervisForexGoldBot(
            BotConfig(symbols=("EURUSD",), auto_trade=True, magic_number=26092902),
            client=client,
            news_guard=news_guard,
        )
        bot.connect_and_discover()
        mgmt_events, _ = bot.run_cycle(now=now)
        self.assertTrue(any("CLOSED EURUSD #7777" in msg and "CPI" in msg for msg in mgmt_events))
        # Verify an opposite SELL deal was sent to close ticket 7777
        self.assertEqual(len(term.sent_requests), 1)
        self.assertEqual(term.sent_requests[0]["position"], 7777)
        self.assertEqual(term.sent_requests[0]["type"], term.ORDER_TYPE_SELL)

    def test_post_loss_cooldown_blocks_reentry_after_recent_stop_out(self) -> None:
        term = FakeBrokerTerminal(suffix=".raw")
        now = datetime(2026, 6, 10, 13, 0, tzinfo=UTC)
        term.history_deals_get = lambda *_: (  # type: ignore[method-assign]
            SimpleNamespace(
                symbol="EURUSD.raw",
                entry=1,
                profit=-45.0,
                swap=0.0,
                commission=-2.0,
                fee=0.0,
            ),
        )
        client = UniversalMT5Client(UniversalMT5Config(), terminal=term)
        self.assertTrue(
            client.last_loss_closed_within("EURUSD.raw", now_utc=now, cooldown_minutes=15)
        )
        self.assertFalse(
            client.last_loss_closed_within("GBPJPY.raw", now_utc=now, cooldown_minutes=15)
        )


if __name__ == "__main__":
    unittest.main()
