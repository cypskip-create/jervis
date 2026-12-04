"""Verification tests for Deep Bloomberg Institutional Engines, Live MT5 Parity & Unified Controls."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
from jervis_os.config import SystemConfig
from jervis_os.domain.instruments import default_instrument_registry
from jervis_os.domain.models import (
    AssetClass,
    BridgeIsolationMode,
    Direction,
    Position,
    VenueMode,
)
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.terminal.deep_engines import BloombergDeepIntelligence
from jervis_os.terminal.market_hub import MarketDataHub
from jervis_os.terminal.models import MarketSegment, PortfolioHolding
from jervis_os.terminal.news_wire import TerminalNewsWire
from jervis_os.venues.mt5_adapter import MT5VenueAdapter
from jervis_os.web.server import create_app


class _FakeMT5:
    """Deterministic fake MetaTrader5 module for testing 180d sync, reasons log & partial close."""

    DEAL_TYPE_BUY = 0
    DEAL_TYPE_SELL = 1
    DEAL_TYPE_BALANCE = 2
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1
    TRADE_ACTION_DEAL = 1
    ORDER_TIME_GTC = 0
    ORDER_FILLING_FOK = 0
    ORDER_FILLING_IOC = 1
    ORDER_FILLING_RETURN = 2

    def __init__(self) -> None:
        self.now_ts = int(datetime.now(UTC).timestamp())
        self.sent_orders: list[dict[str, Any]] = []

    def initialize(self, path: str | None = None) -> bool:
        return True

    def shutdown(self) -> None:
        return None

    def last_error(self) -> tuple[int, str]:
        return (0, "OK")

    def terminal_info(self) -> Any:
        return SimpleNamespace(connected=True, trade_allowed=True, tradeapi_disabled=False)

    def account_info(self) -> Any:
        return SimpleNamespace(
            login=260929,
            server="ExnessKE-MT5Trial10",
            currency="USD",
            trade_mode=0,
            balance=100_980.07,
            equity=100_980.07,
            margin=0.0,
            margin_free=100_980.07,
            profit=0.0,
        )

    def symbol_info_tick(self, sym: str) -> Any:
        prices = {
            "EURUSD": (1.0840, 1.0842),
            "XAUUSDz": (2648.0, 2648.5),
            "GBPUSD": (1.2650, 1.2652),
        }
        bid, ask = prices.get(sym, (1.1000, 1.1002))
        return SimpleNamespace(bid=bid, ask=ask, time=self.now_ts)

    def symbol_info(self, sym: str) -> Any:
        return SimpleNamespace(
            name=sym,
            visible=True,
            digits=2 if "XAU" in sym else 5,
            volume_min=0.01,
            volume_max=100.0,
            volume_step=0.01,
            filling_mode=2,  # IOC supported
        )

    def positions_get(self, ticket: int | None = None) -> tuple[Any, ...]:
        pos = SimpleNamespace(
            ticket=99001,
            symbol="XAUUSDz",
            type=0,
            volume=0.25,
            price_open=2640.0,
            price_current=2648.0,
            sl=2630.0,
            tp=2665.0,
            profit=200.0,
            swap=-1.5,
            magic=26092902,
            comment="Jervis A+ engulfing",
            time=self.now_ts - 1800,
        )
        if ticket is not None:
            return (pos,) if ticket == 99001 else ()
        return (pos,)

    def orders_get(self) -> tuple[Any, ...]:
        return ()

    def history_deals_get(self, dt_from: datetime, dt_to: datetime) -> tuple[Any, ...]:
        t_dep = int((datetime.now(UTC) - timedelta(days=60)).timestamp())
        t_in1 = int((datetime.now(UTC) - timedelta(days=35)).timestamp())
        t_out1 = t_in1 + 3600
        t_in2 = int((datetime.now(UTC) - timedelta(days=2)).timestamp())
        t_out2 = t_in2 + 1800
        return (
            # Initial $100,000 balance deposit
            SimpleNamespace(type=2, entry=0, position_id=0, profit=100_000.0, commission=0.0, swap=0.0, fee=0.0, time=t_dep, time_msc=t_dep * 1000, ticket=1, symbol="", magic=0, comment="Deposit"),
            # 35-day-old Forex Core winning trade
            SimpleNamespace(type=0, entry=0, position_id=7701, volume=0.50, price=1.0800, profit=0.0, commission=-3.5, swap=0.0, fee=0.0, time=t_in1, time_msc=t_in1 * 1000, ticket=101, order=101, symbol="EURUSDz", magic=26092902, comment="Jervis BOS"),
            SimpleNamespace(type=1, entry=1, position_id=7701, volume=0.50, price=1.0840, profit=200.0, commission=0.0, swap=-1.0, fee=0.0, time=t_out1, time_msc=t_out1 * 1000, ticket=102, order=102, symbol="EURUSDz", magic=26092902, comment="TP"),
            # Manual trade (magic=0)
            SimpleNamespace(type=1, entry=0, position_id=7702, volume=0.10, price=2650.0, profit=0.0, commission=-1.0, swap=0.0, fee=0.0, time=t_in2, time_msc=t_in2 * 1000, ticket=201, order=201, symbol="XAUUSDz", magic=0, comment="manual scalp"),
            SimpleNamespace(type=0, entry=1, position_id=7702, volume=0.10, price=2640.0, profit=100.0, commission=0.0, swap=0.0, fee=0.0, time=t_out2, time_msc=t_out2 * 1000, ticket=202, order=202, symbol="XAUUSDz", magic=0, comment="closed"),
        )

    def history_orders_get(self, position: int = 0) -> tuple[Any, ...]:
        if position == 7701:
            return (SimpleNamespace(time_setup=100, sl=1.0780, tp=1.0840),)
        if position == 7702:
            return (SimpleNamespace(time_setup=100, sl=2660.0, tp=2640.0),)
        return ()

    def order_send(self, req: dict[str, Any]) -> Any:
        self.sent_orders.append(req)
        return SimpleNamespace(retcode=10009, price=req["price"], volume=req["volume"], order=8888)


def test_bloomberg_deep_intelligence_engines() -> None:
    hub = MarketDataHub(allow_network=False)
    wire = TerminalNewsWire(allow_network=False)
    deep = BloombergDeepIntelligence(market_hub=hub, news_wire=wire)

    # 1. Macro Regime & FX Carry Engine
    macro = deep.compute_macro_and_carry()
    assert -100.0 <= macro["risk_score"] <= 100.0
    assert macro["risk_regime"] in ("RISK_ON", "BALANCED_NEUTRAL", "RISK_OFF")
    assert macro["cbk_cbr_pct"] > 0
    assert len(macro["fx_carry_rankings"]) >= 6

    # 2. MAC3 / SPLC Cross-Asset Contagion Shock Simulator (Bots + NSE Holdings)
    open_pos = [
        Position(
            position_id="p1",
            venue="mt5_primary",
            bot_id="forex_core",
            canonical_symbol="XAUUSD",
            broker_symbol="XAUUSDz",
            asset_class=AssetClass.METALS,
            direction=Direction.BUY,
            quantity=0.5,
            entry_price=2640.0,
            current_price=2650.0,
            stop_loss=2620.0,
            take_profit=2680.0,
            unrealized_pnl=500.0,
            risk_usd=1000.0,
            risk_pct=1.0,
            notional_usd=132_500.0,
        )
    ]
    holdings = [
        PortfolioHolding.create(
            symbol="EQTY",
            name="Equity Group Holdings",
            market=MarketSegment.NSE_KENYA,
            sector="Banking",
            quantity=10_000,
            avg_cost=45.0,
            currency="KES",
            annual_yield_pct=8.5,
        )
    ]
    shock = deep.simulate_contagion_shock(
        "CBK_RATE_HIKE",
        magnitude=1.0,
        open_positions=open_pos,
        holdings=holdings,
    )
    assert shock["shock_id"] == "CBK_RATE_HIKE"
    assert len(shock["asset_impacts"]) >= 8
    # CBK rate hike lifts Equity Bank NIM (+1.85%) -> positive personal holding impact
    assert shock["portfolio_impact"]["personal_holdings_impact_usd"] > 0

    cpi_shock = deep.simulate_contagion_shock(
        "US_CPI_HOT",
        magnitude=1.0,
        open_positions=open_pos,
        holdings=holdings,
    )
    # Hot US CPI weighs on Gold (-1.60%) -> negative impact on Long XAUUSD position
    assert cpi_shock["portfolio_impact"]["open_bots_impact_usd"] < 0

    # 3. Garman-Klass Volatility Cones
    cones = deep.compute_volatility_cones()
    assert len(cones) >= 8
    for c in cones:
        assert 0.0 <= c["percentile_rank"] <= 100.0
        assert c["vol_10_pct"] >= 0.0
        assert c["vol_60_pct"] >= 0.0

    # 4. Hierarchical Risk Parity (HRP) & MCTR
    hrp = deep.compute_hrp_and_mctr()
    allocs = hrp["allocations"]
    assert len(allocs) >= 6
    total_wt = sum(float(a["hrp_weight_pct"]) for a in allocs)
    total_rc = sum(float(a["risk_contribution_pct"]) for a in allocs)
    assert 99.5 <= total_wt <= 100.5
    assert 99.0 <= total_rc <= 101.0
    assert 0.0 <= hrp["avg_pairwise_correlation"] <= 1.0

    # 5. Composite Alpha Scanner & News NLP Sentiment Pulse
    intel = deep.scan_institutional_signals()
    assert set(intel["news_sentiment_pulse"].keys()) == {"FOREX", "CRYPTO", "NSE_KENYA", "MACRO"}
    assert len(intel["contagion_scenarios"]) == 4


def test_mt5_180d_sync_reasons_log_manual_and_partial_close(tmp_path: Path) -> None:
    common_dir = tmp_path / "MT5Common" / "Files"
    common_dir.mkdir(parents=True, exist_ok=True)
    # Write structured EA reasons log just like live MT5 EAs
    (common_dir / "jervis_trade_reasons.log").write_text(
        "99001\tA+\t94\tLondon BOS + Engulfing\n7701\tA\t88\tHTF Trend Pullback\n",
        encoding="utf-8",
    )

    fake_mt5 = _FakeMT5()
    adapter = MT5VenueAdapter(
        registry=default_instrument_registry(),
        armed=True,
        history_days=180,
        common_files_dir=common_dir,
    )
    adapter._mt5 = fake_mt5
    adapter._connected = True

    # Account metadata & initial deposit
    acct = adapter.get_account_state()
    assert acct.connected is True
    assert acct.broker_server == "ExnessKE-MT5Trial10"
    assert acct.account_login == 260929
    assert acct.initial_deposit == 100_000.0
    assert acct.tradeapi_disabled is False

    # Open position enriched from jervis_trade_reasons.log
    positions = adapter.list_positions()
    assert len(positions) == 1
    assert positions[0].confidence_grade == "A+"
    assert positions[0].entry_reason == "London BOS + Engulfing"

    # Full 180-day closed history captures 35-day-old trade + classifies magic=0 as "manual"
    trades = adapter.drain_closed_trades()
    assert len(trades) == 2
    by_pid = {t.position_id: t for t in trades}
    assert by_pid["7701"].bot_id == "forex_core"
    assert by_pid["7701"].confidence_grade == "A"
    assert by_pid["7701"].entry_reason == "HTF Trend Pullback"
    assert abs(by_pid["7701"].r_multiple - 2.0) < 0.05  # +40 pips on 20 pip SL = +2.0R
    assert by_pid["7702"].bot_id == "manual"

    # Force resync replays 180d cleanly
    resynced = adapter.force_resync_history()
    assert len(resynced) == 2

    # Broker-safe 50% partial close of 0.25 lot -> rounds to 0.12 (step 0.01, rem 0.13 >= 0.01)
    rep = adapter.close_position("99001", percent=50.0, reason="scale_out")
    assert rep.ok is True
    assert rep.filled_quantity in (0.12, 0.13)
    assert len(fake_mt5.sent_orders) == 1
    assert fake_mt5.sent_orders[0]["type_filling"] == fake_mt5.ORDER_FILLING_IOC


def test_live_bridge_legacy_mirroring_and_deep_terminal_api(tmp_path: Path) -> None:
    mt5_common_files = tmp_path / "MT5Common" / "Files"
    mt5_common_files.mkdir(parents=True, exist_ok=True)
    # Seed existing live EA jervis_control.cfg before Jervis OS starts
    legacy_cfg = mt5_common_files / "jervis_control.cfg"
    legacy_cfg.write_text(
        "forex_enabled=1\nnasdaq_enabled=1\nscalper_enabled=0\npair_EURUSD=0\nnasdaq_engine_orb=0\n",
        encoding="utf-8",
    )

    cfg = SystemConfig(
        data_dir=tmp_path / "data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.LIVE_MT5_COMMON,
        mt5_common_dir=mt5_common_files / "jervis_os",
    )
    sup = JervisSupervisor(cfg)
    try:
        # Imported existing live EA toggles on first boot!
        assert sup.bots["forex_scalper"].enabled is False
        assert sup.bots["forex_core"].symbols["EURUSD"] is False
        assert sup.bots["nasdaq_core"].engines["orb"] is False

        app = create_app(sup, start_background_loop=False)
        with TestClient(app) as client:
            # Toggle pair/bot via API -> immediately mirrors exact keys to Common\Files\jervis_control.cfg!
            r_patch = client.patch(
                "/api/bots/forex_core",
                json={"symbols": {"EURUSD": True}},
            )
            assert r_patch.status_code == 200
            written = legacy_cfg.read_text(encoding="utf-8")
            assert "pair_EURUSD=1" in written
            assert "pair_USTEC=1" in written
            assert "scalper_enabled=0" in written
            assert "nasdaq_engine_orb=0" in written

            # Sync endpoint works end-to-end
            r_sync = client.post("/api/sync")
            assert r_sync.status_code == 200
            assert r_sync.json()["ok"] is True

            # Deep Bloomberg REST APIs
            r_intel = client.get("/api/terminal/intelligence")
            assert r_intel.status_code == 200
            assert "macro_and_carry" in r_intel.json()["intelligence"]

            r_cont = client.post(
                "/api/terminal/contagion",
                json={"shock_id": "US_CPI_HOT", "magnitude": 1.5},
            )
            assert r_cont.status_code == 200
            assert r_cont.json()["contagion"]["magnitude"] == 1.5

            for cmd in ("MACRO", "VOL", "HRP", "ALPHA", "SHOCK CBK_RATE_HIKE"):
                rc = client.post("/api/terminal/command", json={"command": cmd})
                assert rc.status_code == 200, f"Command {cmd} failed: {rc.text}"

            # Market chart API for Forex, Crypto & Stocks
            for sym in ("EURUSD", "BTCUSDT", "NAS100", "SCOM"):
                rch = client.get(f"/api/terminal/chart/{sym}?count=40")
                assert rch.status_code == 200
                assert len(rch.json()["bars"]) >= 20

            # UI matches uploaded screenshot + clean Observatory (zero Bloomberg/sandbox/verbose hint text)
            html = client.get("/").text
            assert 'data-bot="manual"' in html
            assert 'data-view="dashboard"' in html
            assert 'data-view="observatory"' in html
            assert "obs-macro-ribbon" in html
            assert "contagion-sim-form" in html
            assert "fx-chart-svg" in html
            assert "crypto-chart-svg" in html
            assert "stock-chart-svg" in html
            assert "Kenyan Stock Market (NSE)" in html
            low_html = html.lower()
            assert "bloomberg" not in low_html
            assert "sandbox" not in low_html
            assert "auto-syncs every" not in low_html
            css = client.get("/static/styles.css").text
            assert "--bg: #0f1012" in css
            assert "--bg-sidebar: #121316" in css
    finally:
        sup.stop()


def test_legacy_dashboard_db_readonly_migration(tmp_path: Path) -> None:
    import sqlite3

    from jervis_os.storage.audit_store import AuditStore
    from jervis_os.storage.legacy_migrator import migrate_legacy_dashboard_db

    legacy_db = tmp_path / "jervis_dashboard.db"
    conn = sqlite3.connect(legacy_db)
    conn.executescript(
        """
        CREATE TABLE closed_trades (
            position_id INTEGER PRIMARY KEY, bot TEXT, magic INTEGER, symbol TEXT,
            canonical_symbol TEXT, direction TEXT, volume REAL, open_time TEXT, close_time TEXT,
            duration_minutes REAL, entry_price REAL, exit_price REAL, sl REAL, tp REAL,
            gross_profit REAL, commission REAL, swap REAL, fee REAL, net_profit REAL,
            outcome TEXT, partial_closes INTEGER, r_multiple REAL, comment TEXT, digits INTEGER
        );
        CREATE TABLE trade_journal (
            position_id INTEGER PRIMARY KEY, grade TEXT, setup_tag TEXT, emotion_tag TEXT,
            session_tag TEXT, notes TEXT, lessons TEXT, reviewed INTEGER, updated_at TEXT
        );
        CREATE TABLE period_journal (
            period_type TEXT, period_key TEXT, mood TEXT, plan_followed INTEGER, notes TEXT, updated_at TEXT
        );
        INSERT INTO closed_trades VALUES (
            5001, 'forex', 26092902, 'XAUUSDz', 'XAUUSD', 'BUY', 0.25,
            '2026-11-30T10:00:00Z', '2026-11-30T11:30:00Z', 90.0,
            2640.0, 2655.0, 2630.0, 2660.0, 375.0, -4.0, 0.0, 0.0, 371.0,
            'WIN', 0, 1.5, 'Jervis engulfing', 2
        );
        INSERT INTO trade_journal VALUES (
            5001, 'A+', 'BOS Pullback', 'Disciplined', 'London Open',
            'Clean liquidity sweep entry', 'Hold to full TP', 1, '2026-11-30T12:00:00Z'
        );
        INSERT INTO period_journal VALUES (
            'daily', '2026-11-30', 'Confident', 1, 'Followed rules all day', '2026-11-30T21:00:00Z'
        );
        """
    )
    conn.commit()
    conn.close()

    store = AuditStore(tmp_path / "new.db")
    stats = migrate_legacy_dashboard_db(
        store, default_instrument_registry(), legacy_db_path=legacy_db
    )
    assert stats["trades_migrated"] == 1
    assert stats["trade_journals_migrated"] == 1
    assert stats["period_journals_migrated"] == 1
    loaded = store.list_closed_trades(limit=50)
    assert len(loaded) == 1
    assert loaded[0]["bot_id"] == "forex_core"
    assert loaded[0]["confidence_grade"] == "A+"
    assert loaded[0]["notes"] == "Clean liquidity sweep entry"
