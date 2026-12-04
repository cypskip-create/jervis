"""Unit & API tests for the Jervis Local Trading Control Center, MT5 Report & Journal."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from trading_platform.dashboard.analytics import build_journal_summary, compute_mt5_report
from trading_platform.dashboard.models import (
    AccountSnapshot,
    ClosedTradeRecord,
    OpenPositionRecord,
    canonical_symbol_name,
    classify_bot,
    infer_trade_grade_and_reason,
)
from trading_platform.dashboard.mt5_reader import ReadOnlyMT5Reader
from trading_platform.dashboard.server import create_app
from trading_platform.dashboard.storage import DashboardStore


class _FakeMT5Reader(ReadOnlyMT5Reader):
    """Deterministic fake read-only MT5 reader for testing dashboard endpoints."""

    def __init__(self, trades: list[ClosedTradeRecord], opens: list[OpenPositionRecord]) -> None:
        super().__init__()
        self._trades = trades
        self._opens = opens

    def snapshot(
        self, *, days: int | None = None
    ) -> tuple[AccountSnapshot | None, list[OpenPositionRecord], list[ClosedTradeRecord], str]:
        acct = AccountSnapshot(
            connected=True,
            source="live_mt5",
            login=486324381,
            server="ExnessKE-MT5Trial10",
            currency="USD",
            is_demo=True,
            balance=103397.05,
            equity=103550.00,
            floating_profit=152.95,
            initial_deposit=100000.00,
            updated_at="2026-12-02T18:00:00+00:00",
        )
        return acct, list(self._opens), list(self._trades), ""

    def close_position(
        self,
        ticket: int,
        *,
        percent: float = 100.0,
        volume: float | None = None,
    ) -> dict[str, object]:
        for idx, pos in enumerate(self._opens):
            if pos.ticket == ticket:
                close_vol, rem_vol, err = self._compute_close_volume(
                    pos_volume=pos.volume,
                    percent=percent,
                    explicit_volume=volume,
                    sym_info=None,
                )
                if err:
                    return {"ok": False, "error": err}
                if rem_vol <= 0.0:
                    self._opens.pop(idx)
                else:
                    pos.volume = rem_vol
                return {
                    "ok": True,
                    "ticket": ticket,
                    "symbol": pos.symbol,
                    "volume": close_vol,
                    "closed_volume": close_vol,
                    "remaining_volume": rem_vol,
                    "is_partial": rem_vol > 0.0,
                    "direction": pos.direction,
                    "close_price": pos.current_price,
                    "retcode": 10009,
                    "comment": "Request executed",
                }
        return {"ok": False, "error": f"Position #{ticket} is no longer open."}


def _sample_trades() -> list[ClosedTradeRecord]:
    return [
        ClosedTradeRecord(
            position_id=616782957,
            bot="forex",
            magic=26092902,
            symbol="EURUSDz",
            canonical_symbol="EURUSD",
            direction="SELL",
            volume=10.0,
            open_time="2026-11-30T12:00:00+00:00",
            close_time="2026-11-30T12:58:52+00:00",
            duration_minutes=58.9,
            entry_price=1.09057,
            exit_price=1.09006,
            sl=1.09107,
            tp=1.08956,
            gross_profit=510.0,
            commission=-50.0,
            swap=0.0,
            fee=0.0,
            net_profit=460.0,
            outcome="WIN",
            partial_closes=1,
            r_multiple=1.02,
            comment="Jervis displacement",
            digits=5,
        ),
        ClosedTradeRecord(
            position_id=618099297,
            bot="forex",
            magic=26092902,
            symbol="GBPJPYz",
            canonical_symbol="GBPJPY",
            direction="SELL",
            volume=2.91,
            open_time="2026-11-30T16:30:11+00:00",
            close_time="2026-11-30T23:00:05+00:00",
            duration_minutes=389.9,
            entry_price=207.977,
            exit_price=208.248,
            sl=208.248,
            tp=207.418,
            gross_profit=-494.0,
            commission=-15.0,
            swap=0.0,
            fee=0.0,
            net_profit=-509.0,
            outcome="LOSS",
            r_multiple=-1.0,
            comment="Jervis engulfing",
            digits=3,
        ),
        ClosedTradeRecord(
            position_id=618226253,
            bot="nasdaq",
            magic=26092903,
            symbol="USTECz",
            canonical_symbol="NAS100",
            direction="BUY",
            volume=4.34,
            open_time="2026-11-30T17:05:00+00:00",
            close_time="2026-11-30T18:04:37+00:00",
            duration_minutes=59.6,
            entry_price=27039.84,
            exit_price=27150.19,
            sl=26925.0,
            tp=27291.39,
            gross_profit=478.92,
            commission=-8.0,
            swap=0.0,
            fee=0.0,
            net_profit=470.92,
            outcome="WIN",
            r_multiple=0.96,
            comment="Jervis NQ VWAP_disp",
            digits=2,
        ),
        ClosedTradeRecord(
            position_id=625375136,
            bot="forex",
            magic=26092902,
            symbol="USDCADz",
            canonical_symbol="USDCAD",
            direction="SELL",
            volume=5.73,
            open_time="2026-12-02T14:15:01+00:00",
            close_time="2026-12-02T14:53:07+00:00",
            duration_minutes=38.1,
            entry_price=1.42538,
            exit_price=1.42537,
            sl=1.42665,
            tp=1.42281,
            gross_profit=3.0,
            commission=-2.0,
            swap=0.0,
            fee=0.0,
            net_profit=1.0,
            outcome="BREAKEVEN",
            r_multiple=0.01,
            comment="Jervis pin_bar",
            digits=5,
        ),
    ]


class DashboardTests(unittest.TestCase):
    def test_bot_and_symbol_classification(self) -> None:
        self.assertEqual(classify_bot(26092902, "EURUSDz"), "forex")
        self.assertEqual(classify_bot(26092903, "USTECz"), "nasdaq")
        self.assertEqual(classify_bot(0, "EURUSDz", ""), "manual")
        self.assertEqual(canonical_symbol_name("USTECz"), "NAS100")
        self.assertEqual(canonical_symbol_name("EURUSDz"), "EURUSD")
        self.assertEqual(canonical_symbol_name("XAUUSD.raw"), "XAUUSD")

    def test_mt5_report_metrics_and_journal_rollups(self) -> None:
        trades = _sample_trades()
        report = compute_mt5_report(trades, initial_deposit=100000.0)
        s = report["summary"]
        self.assertEqual(s["total_trades"], 4)
        self.assertEqual(s["wins"], 2)
        self.assertEqual(s["losses"], 1)
        self.assertEqual(s["breakevens"], 1)
        self.assertAlmostEqual(s["total_net_profit"], 422.92, places=2)
        self.assertGreater(s["profit_factor"], 1.5)
        self.assertGreater(s["max_drawdown_cash"], 0.0)
        self.assertEqual(len(report["equity_curve"]), 5)  # Start + 4 trades

        journal = build_journal_summary(trades, period_notes={}, year=2026, month=12)
        self.assertEqual(journal["calendar"]["month_key"], "2026-12")
        self.assertEqual(len(journal["daily"]), 2)  # Nov 30 & Dec 2
        self.assertEqual(len(journal["weekly"]), 1)  # 2026-W49
        self.assertEqual(len(journal["monthly"]), 2)  # 2026-11 & 2026-12

    def test_sqlite_store_and_control_switchboard_cfg_mirror(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = DashboardStore(data_dir=Path(tmp))
            store.upsert_closed_trades(_sample_trades())
            all_trades = store.list_closed_trades(bot="all")
            self.assertEqual(len(all_trades), 4)
            nq_trades = store.list_closed_trades(bot="nasdaq")
            self.assertEqual(len(nq_trades), 1)

            store.save_trade_journal(
                616782957, grade="A+", setup_tag="Displacement", notes="Clean H1/M15", reviewed=True
            )
            reloaded = [t for t in store.list_closed_trades() if t.position_id == 616782957][0]
            self.assertEqual(reloaded.grade, "A+")
            self.assertTrue(reloaded.reviewed)

            state = store.load_control_state()
            state.forex_pairs["GBPJPY"] = False
            store.save_control_state(state)
            self.assertFalse(store.load_control_state().forex_pairs["GBPJPY"])
            cfg_text = store.control_cfg_path.read_text(encoding="utf-8")
            self.assertIn("pair_GBPJPY=0", cfg_text)
            self.assertIn("pair_EURUSD=1", cfg_text)

    def test_fastapi_endpoints_and_bot_switching(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            opens = [
                OpenPositionRecord(
                    ticket=625922729,
                    bot="forex",
                    magic=26092902,
                    symbol="USDCHFz",
                    canonical_symbol="USDCHF",
                    direction="BUY",
                    volume=3.48,
                    open_price=0.84968,
                    current_price=0.85020,
                    sl=0.84842,
                    tp=0.85221,
                    profit=152.95,
                    swap=0.0,
                    open_time="2026-12-02T17:30:00+00:00",
                    duration_minutes=30.0,
                    comment="Jervis displacement",
                    digits=5,
                )
            ]
            app = create_app(data_dir=Path(tmp), reader=_FakeMT5Reader(_sample_trades(), opens))
            client = TestClient(app)

            # Index page loads
            html_res = client.get("/")
            self.assertEqual(html_res.status_code, 200)
            self.assertIn("Trading Journal &amp; Control Center", html_res.text)

            # Bot filtering & TradeZella analytics work cleanly
            ov_all = client.get("/api/overview?bot=all").json()
            self.assertEqual(ov_all["report"]["summary"]["total_trades"], 4)
            self.assertEqual(len(ov_all["open_positions"]), 1)
            self.assertTrue(ov_all["capabilities"]["partial_close"])
            self.assertGreater(ov_all["report"]["zella_score"]["score"], 0.0)
            self.assertGreaterEqual(len(ov_all["report"]["daily_pnl_series"]), 2)
            self.assertGreaterEqual(len(ov_all["report"]["setup_stats"]), 1)

            ov_nq = client.get("/api/overview?bot=nasdaq").json()
            self.assertEqual(ov_nq["report"]["summary"]["total_trades"], 1)
            self.assertEqual(len(ov_nq["open_positions"]), 0)

            # Partial close (50%), custom lots (0.74), then full close removes position
            partial_res = client.post(
                "/api/positions/625922729/close",
                json={"percent": 50},
            ).json()
            self.assertTrue(partial_res["ok"])
            self.assertTrue(partial_res["is_partial"])
            self.assertAlmostEqual(partial_res["closed_volume"], 1.74, places=2)
            self.assertAlmostEqual(partial_res["remaining_volume"], 1.74, places=2)

            custom_res = client.post(
                "/api/positions/625922729/close",
                json={"volume": 0.74},
            ).json()
            self.assertTrue(custom_res["ok"])
            self.assertTrue(custom_res["is_partial"])
            self.assertAlmostEqual(custom_res["closed_volume"], 0.74, places=2)
            self.assertAlmostEqual(custom_res["remaining_volume"], 1.00, places=2)

            close_ok = client.post(
                "/api/positions/625922729/close",
                json={"percent": 100},
            ).json()
            self.assertTrue(close_ok["ok"])
            self.assertFalse(close_ok["is_partial"])
            self.assertEqual(close_ok["symbol"], "USDCHFz")
            close_missing = client.post("/api/positions/999999/close").json()
            self.assertFalse(close_missing["ok"])
            ov_after = client.get("/api/overview?bot=all").json()
            self.assertEqual(len(ov_after["open_positions"]), 0)

            # Pair switch toggle persists (including Jarvis Scalper live bridge switches)
            ctrl_res = client.put(
                "/api/control",
                json={
                    "forex_pairs": {"GBPJPY": False},
                    "nasdaq_engines": {"premarket": False},
                    "scalper_enabled": True,
                    "scalper_pairs": {"EURGBP": False},
                    "scalper_engines": {"sweep": False},
                },
            ).json()
            self.assertTrue(ctrl_res["ok"])
            self.assertFalse(ctrl_res["control"]["forex_pairs"]["GBPJPY"])
            self.assertFalse(ctrl_res["control"]["nasdaq_engines"]["premarket"])
            self.assertFalse(ctrl_res["control"]["scalper_pairs"]["EURGBP"])
            self.assertFalse(ctrl_res["control"]["scalper_engines"]["sweep"])
            ov_sc = client.get("/api/overview?bot=scalper").json()
            self.assertEqual(ov_sc["bot_filter"], "scalper")

            # Trade & Period journal endpoints persist
            tj = client.put(
                "/api/journal/trade/618226253",
                json={
                    "grade": "A",
                    "setup_tag": "VWAP PB",
                    "notes": "Great runner",
                    "reviewed": True,
                },
            ).json()
            self.assertTrue(tj["ok"])

            pj = client.put(
                "/api/journal/period/daily/2026-11-30",
                json={"mood": "Sharp", "plan_followed": True, "notes": "Solid Monday"},
            ).json()
            self.assertTrue(pj["ok"])

            # CSV Export works
            csv_res = client.get("/api/export/csv?bot=all")
            self.assertEqual(csv_res.status_code, 200)
            self.assertIn("618226253", csv_res.text)
            self.assertIn("Great runner", csv_res.text)

    def test_trade_grade_and_entry_reason_enrichment(self) -> None:
        g1, r1 = infer_trade_grade_and_reason("forex", "Jervis A+ 5/5 H1_DON")
        self.assertEqual(g1, "A+")
        self.assertIn("Weekly S/R clear", r1)

        g2, r2 = infer_trade_grade_and_reason("forex", "Jervis A 4/5 -ADR")
        self.assertEqual(g2, "A")
        self.assertIn("ADR stretched", r2)

        g3, r3 = infer_trade_grade_and_reason("nasdaq", "Jervis NQ CONNORS")
        self.assertEqual(g3, "A+")
        self.assertIn("Connors", r3)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            (tmp_dir / "jervis_trade_reasons.log").write_text(
                "777001\tA+\t5/5\tH1 Donchian(20) BUY | Passed 5/5 checks\n",
                encoding="utf-8",
            )
            opens = [
                OpenPositionRecord(
                    ticket=777001,
                    bot="forex",
                    magic=26092902,
                    symbol="XAUUSDz",
                    canonical_symbol="XAUUSD",
                    direction="BUY",
                    volume=0.05,
                    open_price=2650.0,
                    current_price=2665.0,
                    sl=2635.0,
                    tp=2690.5,
                    profit=75.0,
                    swap=0.0,
                    open_time="2026-12-04T09:00:00+00:00",
                    duration_minutes=45.0,
                    comment="Jervis A+ 5/5 H1_DON",
                    digits=2,
                )
            ]
            app = create_app(data_dir=tmp_dir, reader=_FakeMT5Reader(_sample_trades(), opens))
            client = TestClient(app)
            ov = client.get("/api/overview?bot=all").json()
            pos = ov["open_positions"][0]
            self.assertEqual(pos["grade"], "A+")
            self.assertEqual(pos["entry_reason"], "H1 Donchian(20) BUY | Passed 5/5 checks")


if __name__ == "__main__":
    unittest.main()
