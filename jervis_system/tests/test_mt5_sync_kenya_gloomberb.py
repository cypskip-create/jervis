"""Regression & integration tests for:
  - MT5 weekend stale-tick server-offset fix (preventing Thursday->Friday trade shifts)
  - Windows/OneDrive safe concurrent Parquet warehouse writes
  - Live Kenya NSE scraper HTML/RSS parsers (board, fundamentals, dividends, Business Daily)
  - Prediction Markets (POLY) & Market Movers (MOST) Gloomberb widgets
  - Upgraded Global Macro Map (MAPS) & Kenya-first API/UI endpoints
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from jervis_os.config import SystemConfig
from jervis_os.domain.instruments import default_instrument_registry
from jervis_os.domain.models import BridgeIsolationMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.terminal.kenya_nse_scraper import (
    parse_afx_nse_board_html,
    parse_afx_stock_profile_html,
    parse_business_daily_markets_html,
    parse_mystocks_corporate_actions_html,
    tag_kenya_headline,
)
from jervis_os.terminal.prediction_markets import parse_polymarket_gamma_payload
from jervis_os.terminal.warehouse import ParquetMarketWarehouse
from jervis_os.venues.mt5_adapter import MT5VenueAdapter
from jervis_os.web.server import create_app


class _FakeMT5:
    def __init__(self, ticks: dict[str, float]) -> None:
        self._ticks = ticks

    def symbol_info_tick(self, sym: str) -> SimpleNamespace | None:
        ts = self._ticks.get(sym)
        return SimpleNamespace(time=ts) if ts is not None else None


def test_mt5_server_offset_ignores_stale_weekend_fx_tick() -> None:
    """Regression test: Saturday sync with Friday-close FX tick (-13.2h) MUST return 0.0, NOT -47700."""
    adapter = MT5VenueAdapter(registry=default_instrument_registry())
    sat_now = datetime(2026, 12, 5, 11, 10, 55, tzinfo=UTC)
    fri_close_ts = datetime(2026, 12, 4, 21, 58, 44, tzinfo=UTC).timestamp()

    mt5_weekend = _FakeMT5({"EURUSDz": fri_close_ts, "XAUUSDz": fri_close_ts - 45.0})
    off = adapter._server_offset_seconds(mt5_weekend, ["EURUSDz", "XAUUSDz"], now_dt=sat_now)
    assert off == 0.0

    # Active weekday tick from a UTC+2 broker MUST calibrate cleanly to +7200.0
    wed_now = datetime(2026, 12, 2, 14, 0, 10, tzinfo=UTC)
    mt5_live_utc2 = _FakeMT5({"EURUSDz": wed_now.timestamp() + 7200.0 - 5.0})
    off_live = adapter._server_offset_seconds(mt5_live_utc2, ["EURUSDz"], now_dt=wed_now)
    assert off_live == 7200.0

    # Weekend sync WITH live 24/7 BTCUSDz tick at UTC+3 calibrates accurately to +10800.0
    adapter2 = MT5VenueAdapter(registry=default_instrument_registry())
    mt5_crypto_utc3 = _FakeMT5({"EURUSDz": fri_close_ts, "BTCUSDz": sat_now.timestamp() + 10800.0 - 3.0})
    off_btc = adapter2._server_offset_seconds(mt5_crypto_utc3, ["EURUSDz"], now_dt=sat_now)
    assert off_btc == 10800.0


def test_warehouse_concurrent_safe_write_and_throttle(tmp_path: Path) -> None:
    wh = ParquetMarketWarehouse(tmp_path / "warehouse")
    bars = [
        {"ts": 1700000000.0 + i * 3600.0, "open": 100.0 + i, "high": 101.0 + i, "low": 99.0 + i, "close": 100.5 + i, "volume": 500.0}
        for i in range(30)
    ]
    n1 = wh.write_bars("NAS100", "H1", bars)
    n2 = wh.write_bars("NAS100", "H1", bars)  # Throttled safely without rewriting
    assert n1 == 30
    assert n2 == 30
    read_back = wh.read_bars("NAS100", "H1", limit=50)
    assert len(read_back) == 30


def test_kenya_nse_html_parsers_and_news_tagging() -> None:
    board_html = """
    <html><body>
      <div>NASI Index 231.74 (+1.96) +45.16 (24.2%) KES 3.97Tr</div>
      <table>
        <tr><td>SCOM</td><td>Safaricom Plc</td><td>4,503,896</td><td>32.85</td><td>+0.60</td></tr>
        <tr><td>SCBK</td><td>Standard Chartered Bank Ltd</td><td>173,869</td><td>328.75</td><td>+0.00</td></tr>
        <tr><td>BAT</td><td>British American Tobacco</td><td>42,000</td><td>360.00</td><td>-2.00</td></tr>
      </table>
    </body></html>
    """
    board = parse_afx_nse_board_html(board_html)
    assert board["nasi_price"] == 231.74
    assert board["nasi_change"] == 1.96
    assert board["total_mcap_kes"] == "KES 3.97Tr"
    assert len(board["stocks"]) == 3
    assert board["breadth"]["advancers"] == 1
    assert board["breadth"]["decliners"] == 1
    assert board["stocks"][0]["symbol"] == "SCOM"
    assert board["stocks"][0]["price"] == 32.85

    profile_html = """
    <html><body>
      <h1>SCOM - Safaricom Plc Dec 4, 2026</h1>
      <p>SCOM share price on Nairobi Securities Exchange Safaricom Plc is Kenya's largest telecom and M-PESA fintech group serving East Africa. ISIN KE1000001402.</p>
      <div>SCOM • 32.85</div>
      <table>
        <tr><td>Earnings Per Share</td><td>2.3863</td></tr>
        <tr><td>Price/Earning Ratio</td><td>13.77</td></tr>
        <tr><td>Dividend Per Share</td><td>2.30</td></tr>
        <tr><td>Dividend Yield</td><td>7%</td></tr>
        <tr><td>Shares Outstanding</td><td>40.1B</td></tr>
        <tr><td>Market Capitalization</td><td>1.32T</td></tr>
        <tr><td>Sector</td><td>Telecommunications</td></tr>
      </table>
      <div>1WK 4WK 3MO -0.3% -4.51% -11.2% 6MO 1YR YTD +4.78% +16.5% +15.9%</div>
      <table>
        <tr><td>2026-12-04</td><td>4,503,896</td><td>32.85</td><td>+0.60</td><td>+1.86%</td></tr>
        <tr><td>2026-12-03</td><td>13,090,608</td><td>32.25</td><td>-0.30</td><td>-0.92%</td></tr>
      </table>
    </body></html>
    """
    prof = parse_afx_stock_profile_html("SCOM", profile_html)
    assert prof["isin"] == "KE1000001402"
    assert prof["pe_ratio"] == 13.77
    assert prof["dividend_yield_pct"] == 7.0
    assert prof["returns"]["YTD"] == "+15.9%"
    assert len(prof["history"]) == 2

    actions_html = """
    <table>
      <tr><td>CTUM</td><td>Payment of KES 0.36 special dividend</td><td>Dec 18 2026</td></tr>
      <tr><td>CTUM</td><td>Payment of KES 0.36 special dividend</td><td>Dec 18 2026</td></tr>
      <tr><td>CARB</td><td>Payment of KES 2.00 final dividend</td><td>Dec 17 2026</td></tr>
    </table>
    """
    acts = parse_mystocks_corporate_actions_html(actions_html)
    assert len(acts) == 2
    assert acts[0]["symbol"] == "CTUM"

    bda_html = """
    <a href="/bd/markets/capital-markets/safaricom-dividend-boost">Capital Markets PRIME Safaricom boosts dividend payout as M-PESA profit surges Dec 04 - 4 min read</a>
    """
    bda_items = parse_business_daily_markets_html(bda_html, "Business Daily Markets")
    assert len(bda_items) == 1
    assert "Safaricom boosts dividend payout" in bda_items[0]["title"]
    tickers, tags, sent, impact = tag_kenya_headline(bda_items[0]["title"])
    assert "SCOM" in tickers
    assert "DIVIDEND" in tags
    assert sent == "BULLISH"
    assert impact == "HIGH"


def test_polymarket_parser_filters_esports_and_keeps_macro() -> None:
    raw = [
        {"id": "1", "question": "Counter-Strike: TEAM A vs TEAM B (BO3)", "outcomePrices": '["0.8", "0.2"]', "volume24hr": 5000000},
        {"id": "2", "question": "Will the Fed increase interest rates by 25 bps?", "outcomePrices": '["0.65", "0.35"]', "volume24hr": 2500000, "slug": "fed-25bps"},
    ]
    parsed = parse_polymarket_gamma_payload(raw)
    assert len(parsed) == 1
    assert parsed[0]["category"] == "Macro & Rates"
    assert parsed[0]["yes_pct"] == 65.0
    assert parsed[0]["no_pct"] == 35.0


def test_kenya_nse_gloomberb_endpoints_and_ui_markers(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    app = create_app(sup, start_background_loop=False)
    try:
        with TestClient(app) as client:
            r_nse = client.get("/api/terminal/nse/live")
            assert r_nse.status_code == 200
            nse_body = r_nse.json()
            assert nse_body["nse"]["stocks_count"] >= 20
            assert "breadth" in nse_body["nse"]

            r_scom = client.get("/api/terminal/nse/stock/SCOM")
            assert r_scom.status_code == 200
            assert r_scom.json()["fundamentals"]["exchange"] == "NSE Kenya"

            r_poly = client.get("/api/terminal/predictions")
            assert r_poly.status_code == 200
            assert len(r_poly.json()["predictions"]["markets"]) >= 3

            r_mov = client.get("/api/terminal/movers?scope=NSE&tab=gainers")
            assert r_mov.status_code == 200
            assert r_mov.json()["movers"]["scope"] == "NSE"
            assert len(r_mov.json()["movers"]["rows"]) >= 10

            r_maps = client.get("/api/terminal/maps")
            assert r_maps.status_code == 200
            isos = {m["iso"] for m in r_maps.json()["maps"]["markers"]}
            assert {"KE", "ZA", "NG", "EG", "US", "EU", "UK", "JP", "AU"}.issubset(isos)

            for cmd in ("POLY", "MOST", "SCOM FA", "NSE"):
                rc = client.post("/api/terminal/command", json={"command": cmd})
                assert rc.status_code == 200, f"Command {cmd} failed: {rc.text}"

            html = client.get("/").text
            assert "bloomberg" not in html.lower()
            assert "sandbox" not in html.lower()
            for marker in (
                'id="live-ticker-tape"',
                'id="autosync-status-badge"',
                'id="obs-movers-body"',
                'id="obs-poly-list"',
                'id="obs-kenya-news-wire"',
                'id="maps-layer-group"',
                'id="maps-inspector-card"',
                'id="ap-guardrails-grid"',
                'id="ap-scanner-feed"',
                'id="gloom-status-bar"',
            ):
                assert marker in html, f"Missing UI marker {marker}"
    finally:
        sup.stop()
