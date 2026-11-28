"""Tests for financial news calendar guard and unscheduled flash-volatility breaker."""

from __future__ import annotations

import json
import unittest
from datetime import UTC, datetime

from trading_platform.news_guard import (
    EconomicEvent,
    EconomicNewsGuard,
    FlashVolatilityGuard,
    NewsAction,
    NewsGuardConfig,
    parse_forexfactory_json,
    symbol_currencies,
)


class NewsGuardTests(unittest.TestCase):
    def test_symbol_currency_mapping_strips_any_broker_suffix(self) -> None:
        self.assertEqual(symbol_currencies("EURUSD"), frozenset({"EUR", "USD"}))
        self.assertEqual(symbol_currencies("EURUSD.raw"), frozenset({"EUR", "USD"}))
        self.assertEqual(symbol_currencies("GBPJPYz"), frozenset({"GBP", "JPY"}))
        self.assertEqual(symbol_currencies("USDCADm+"), frozenset({"USD", "CAD"}))
        self.assertEqual(symbol_currencies("XAUUSD.pro"), frozenset({"USD"}))
        self.assertEqual(symbol_currencies("GOLD"), frozenset({"USD"}))

    def test_forexfactory_json_parsing_and_window_decisions(self) -> None:
        release = datetime(2026, 6, 10, 12, 30, tzinfo=UTC)
        payload = json.dumps(
            [
                {
                    "title": "CPI m/m",
                    "country": "USD",
                    "date": "2026-06-10T12:30:00Z",
                    "impact": "High",
                },
                {
                    "title": "Minor Survey",
                    "country": "EUR",
                    "date": "2026-06-10T12:30:00Z",
                    "impact": "Low",
                },
            ]
        )
        events = parse_forexfactory_json(payload)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0].scheduled_at, release)

        guard = EconomicNewsGuard(
            NewsGuardConfig(
                block_before_minutes=30,
                exit_before_minutes=15,
                block_after_minutes=20,
            ),
            static_events=events,
        )

        # 45 minutes before CPI -> ALLOW
        self.assertEqual(
            guard.evaluate("EURUSD.raw", datetime(2026, 6, 10, 11, 45, tzinfo=UTC)).action,
            NewsAction.ALLOW,
        )
        # 25 minutes before CPI -> BLOCK NEW ENTRIES on USD & Gold, ALLOW on EURGBP
        self.assertEqual(
            guard.evaluate("EURUSD.raw", datetime(2026, 6, 10, 12, 5, tzinfo=UTC)).action,
            NewsAction.BLOCK_NEW_ENTRIES,
        )
        self.assertEqual(
            guard.evaluate("XAUUSDz", datetime(2026, 6, 10, 12, 5, tzinfo=UTC)).action,
            NewsAction.BLOCK_NEW_ENTRIES,
        )
        self.assertEqual(
            guard.evaluate("EURGBP", datetime(2026, 6, 10, 12, 5, tzinfo=UTC)).action,
            NewsAction.ALLOW,
        )
        # 10 minutes before CPI -> EXIT OPEN TRADES on USD & Gold!
        dec_exit = guard.evaluate("XAUUSD", datetime(2026, 6, 10, 12, 20, tzinfo=UTC))
        self.assertEqual(dec_exit.action, NewsAction.EXIT_OPEN_TRADES)
        self.assertIn("CPI", dec_exit.reason)
        # 10 minutes after CPI -> still inside blackout/exit window
        self.assertEqual(
            guard.evaluate("EURUSD", datetime(2026, 6, 10, 12, 40, tzinfo=UTC)).action,
            NewsAction.EXIT_OPEN_TRADES,
        )
        # 25 minutes after CPI -> back to ALLOW
        self.assertEqual(
            guard.evaluate("EURUSD", datetime(2026, 6, 10, 12, 55, tzinfo=UTC)).action,
            NewsAction.ALLOW,
        )

    def test_fetcher_is_cached_and_does_not_hammer_endpoint(self) -> None:
        calls = 0

        def fake_fetch(_url: str, _timeout: float) -> str:
            nonlocal calls
            calls += 1
            return json.dumps(
                [
                    {
                        "title": "FOMC Statement",
                        "country": "USD",
                        "date": "2026-06-10T18:00:00Z",
                        "impact": "High",
                    }
                ]
            )

        guard = EconomicNewsGuard(
            NewsGuardConfig(refresh_interval_minutes=30),
            fetcher=fake_fetch,
        )
        t0 = datetime(2026, 6, 10, 17, 50, tzinfo=UTC)
        self.assertEqual(guard.evaluate("EURUSD", t0).action, NewsAction.EXIT_OPEN_TRADES)
        self.assertEqual(guard.evaluate("GBPUSD", t0).action, NewsAction.EXIT_OPEN_TRADES)
        self.assertEqual(calls, 1)

    def test_flash_volatility_guard_detects_shock_and_enforces_cooldown(self) -> None:
        fg = FlashVolatilityGuard(
            spread_spike_multiplier=3.5,
            range_atr_multiplier=3.0,
            cooldown_minutes=15,
        )
        t0 = datetime(2026, 6, 10, 14, 0, tzinfo=UTC)
        normal = fg.evaluate(
            symbol="EURUSD",
            now=t0,
            current_spread=0.00010,
            max_normal_spread=0.00025,
            live_bar_range=0.0005,
            m5_atr=0.0004,
        )
        self.assertFalse(normal.triggered)

        shock = fg.evaluate(
            symbol="EURUSD",
            now=t0,
            current_spread=0.00015,
            max_normal_spread=0.00025,
            live_bar_range=0.0015,
            m5_atr=0.0004,
        )
        self.assertTrue(shock.triggered)
        # Still in cooldown 5 minutes later even after bar settles
        after = fg.evaluate(
            symbol="EURUSD",
            now=datetime(2026, 6, 10, 14, 5, tzinfo=UTC),
            current_spread=0.00010,
            max_normal_spread=0.00025,
            live_bar_range=0.0002,
            m5_atr=0.0004,
        )
        self.assertTrue(after.triggered)

        # Static event validation requires timezone-aware datetime
        with self.assertRaises(ValueError):
            EconomicEvent("NFP", "USD", "High", datetime(2026, 6, 10, 12, 30))


if __name__ == "__main__":
    unittest.main()
