"""Comprehensive unit and FastAPI integration tests for Kenyan Stocks Research (NSE 1000x Suite)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.terminal.kenya_stocks import KenyaStocksResearchEngine
from jervis_os.terminal.market_hub import MarketDataHub
from jervis_os.web.server import create_app


def _make_engine() -> KenyaStocksResearchEngine:
    hub = MarketDataHub(allow_network=False)
    return KenyaStocksResearchEngine(market_hub=hub, allow_network=False)


def test_all_nse_public_companies_screener_and_ratios() -> None:
    eng = _make_engine()
    res = eng.get_screener()
    assert res["count"] >= 74
    assert res["summary"]["total_companies"] >= 74
    assert res["summary"]["ipo_count"] >= 5
    assert res["macro"]["tbill_364d_pct"] == 9.00
    assert res["macro"]["tbill_364d_net_pct"] == 7.65
    assert res["macro"]["resident_div_wht_pct"] == 5.0
    assert res["macro"]["nse_cgt_pct"] == 0.0

    # Verify key NSE sectors, mid/small caps, REITs, ETFs & 2026 IPOs are all covered
    syms = {r["symbol"] for r in res["rows"]}
    for expected in (
        "SCOM", "EQTY", "KCB", "KPC", "QMRT", "FMLY", "DNTE", "SKL",
        "KUKZ", "WTK", "HFCB", "KQ", "CRWN", "PORT", "LBTY", "SLAM",
        "BOC", "UNGA", "LAPR", "ALP", "GLD", "SMWF", "WSAB",
    ):
        assert expected in syms, f"Missing official NSE listing: {expected}"

    # Every single one of the 74 NSE securities produces valid fair value, score & 5Y target
    for row in res["rows"]:
        assert row["price_kes"] > 0
        assert row["fair_value_kes"] > 0
        assert 0 <= row["score"] <= 100
        assert row["target_5y_base_kes"] is not None and row["target_5y_base_kes"] > 0

    # IPO filter returns 2026+ listings including KPC, QMRT, FMLY, DNTE
    ipos = eng.get_screener(ipos_only=True)
    ipo_syms = {r["symbol"] for r in ipos["rows"]}
    assert {"KPC", "QMRT", "FMLY", "DNTE"}.issubset(ipo_syms)


def test_bank_vs_corporate_valuation_and_tool_separation() -> None:
    eng = _make_engine()

    # Bank: Equity Group (EQTY)
    eqty = eng.get_company_analysis("EQTY")
    assert eqty["model_type"] == "bank"
    assert eqty["ratios"]["ev_ebitda"] is None
    assert eqty["ratios"]["current_ratio"] is None
    assert eqty["ratios"]["fcf_yield_pct"] is None
    assert eqty["bank_kpis"]["npl_ratio_pct"] == 10.2
    assert eqty["bank_kpis"]["core_capital_rwa_pct"] > 10.5
    model_names = [m["model"] for m in eqty["fair_value"]["models"]]
    assert any("Justified P/B" in n for n in model_names)
    assert any("Residual Income" in n for n in model_names)
    assert len(eqty["multi_horizon"]) == 5
    assert eqty["news"]["count"] >= 1
    assert eqty["news"]["sentiment_summary"]["overall"] in ("BULLISH", "NEUTRAL", "BEARISH")

    # Non-Bank Corporate: Safaricom (SCOM)
    scom = eng.get_company_analysis("SCOM")
    assert scom["model_type"] == "corporate"
    assert scom["ratios"]["ev_ebitda"] is not None and scom["ratios"]["ev_ebitda"] > 0
    assert scom["ratios"]["current_ratio"] is not None and scom["ratios"]["current_ratio"] > 0
    assert scom["ratios"]["fcf_yield_pct"] is not None and scom["ratios"]["fcf_yield_pct"] > 0
    assert scom["ratios"]["roic_pct"] is not None and scom["ratios"]["roic_pct"] > 0
    assert scom["ratios"]["interest_coverage"] is not None and scom["ratios"]["interest_coverage"] > 0
    assert scom["bank_kpis"] is None
    scom_models = [m["model"] for m in scom["fair_value"]["models"]]
    assert any("1000x 5Y" in n for n in scom_models)
    assert any("DCF" in n for n in scom_models)
    assert any("Graham" in n for n in scom_models)
    # Verify 5% Resident WHT math
    gross_y = scom["ratios"]["dividend_yield_gross_pct"]
    net_y = scom["ratios"]["dividend_yield_net_resident_pct"]
    assert abs(net_y - round(gross_y * 0.95, 2)) <= 0.02


def test_bear_base_bull_projection_and_pb_basis() -> None:
    eng = _make_engine()
    proj = eng.run_projection(symbol="SCOM", horizon_years=5.0, multiple_type="PE")
    sc = proj["scenarios"]
    assert sc["bear"]["target_price_kes"] < sc["base"]["target_price_kes"] < sc["bull"]["target_price_kes"]
    assert len(sc["base"]["yearly"]) == 5

    # Next quarter (Q+1) Bank P/B projection
    q_proj = eng.run_projection(symbol="KCB", horizon_years=0.25, multiple_type="PB")
    assert len(q_proj["scenarios"]["base"]["yearly"]) == 1
    assert "Q+1" in q_proj["scenarios"]["base"]["yearly"][0]["year_label"]


def test_compare_compound_fees_and_news() -> None:
    eng = _make_engine()

    cmp_res = eng.compare_stocks(["SCOM", "EQTY", "KCB"])
    assert cmp_res["symbols"] == ["SCOM", "EQTY", "KCB"]
    assert cmp_res["overall_winner"] in ("SCOM", "EQTY", "KCB")
    assert len(cmp_res["rows"]) >= 20

    cmpd = eng.run_compound_calculator(initial_kes=100_000, monthly_kes=20_000, years=10, annual_return_pct=16.0, variance_pct=4.0)
    assert cmpd["summary"]["low_final_kes"] < cmpd["summary"]["base_final_kes"] < cmpd["summary"]["high_final_kes"]
    assert cmpd["summary"]["edge_over_tbill_kes"] > 0

    # Tier 1 <= 100,000 KES (1.76% brokerage) vs Tier 2 > 100,000 KES (1.50% brokerage)
    f_small = eng.compute_nse_trade_fees(amount_kes=50_000, share_price_kes=32.85)
    f_large = eng.compute_nse_trade_fees(amount_kes=250_000, share_price_kes=32.85)
    assert f_small["breakdown_one_side"]["brokerage_pct"] == 1.76
    assert f_large["breakdown_one_side"]["brokerage_pct"] == 1.50
    assert f_small["breakeven_sell_price_kes"] > 32.85
    assert f_small["cgt_kes"] == 0.0

    mkt_news = eng.get_market_news(limit=20)
    assert mkt_news["count"] >= 10
    assert len(mkt_news["corporate_actions"]) >= 3


def test_fastapi_routes_and_go_commands(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    sup.market_hub.allow_network = False
    sup.news_wire.allow_network = False
    sup.terminal.kenya_stocks.allow_network = False
    sup.terminal.kenya_stocks.scraper.allow_network = False
    app = create_app(sup, start_background_loop=False)
    client = TestClient(app)

    r1 = client.get("/api/kenya-stocks/screener?sector=Banking&sort_by=mos")
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["ok"] is True
    assert d1["count"] == 12

    r_ipos = client.get("/api/kenya-stocks/ipos")
    assert r_ipos.status_code == 200
    assert r_ipos.json()["count"] >= 5

    r_sync = client.post("/api/kenya-stocks/sync-universe?force=true")
    assert r_sync.status_code == 200
    assert r_sync.json()["total_companies"] >= 74

    r2 = client.get("/api/kenya-stocks/company/EQTY")
    assert r2.status_code == 200
    assert r2.json()["symbol"] == "EQTY"

    r3 = client.post("/api/kenya-stocks/project", json={"symbol": "SCOM", "horizon_years": 5})
    assert r3.status_code == 200
    assert r3.json()["scenarios"]["base"]["target_price_kes"] > 0

    r4 = client.get("/api/kenya-stocks/compare?symbols=EQTY,KCB,COOP")
    assert r4.status_code == 200
    assert r4.json()["symbols"] == ["EQTY", "KCB", "COOP"]

    r5 = client.get("/api/kenya-stocks/news?symbol=SCOM")
    assert r5.status_code == 200
    assert r5.json()["count"] >= 1

    r6 = client.post("/api/kenya-stocks/compound", json={"initial_kes": 50000, "monthly_kes": 10000, "years": 5})
    assert r6.status_code == 200
    assert r6.json()["summary"]["base_final_kes"] > 50000

    r7 = client.get("/api/kenya-stocks/fees?amount_kes=50000&share_price_kes=47.25")
    assert r7.status_code == 200
    assert r7.json()["breakeven_sell_price_kes"] > 47.25

    # Test <GO> commands
    for cmd in ("KSTOCK", "SCOM KVAL", "EQTY KPROJ", "KCOMP", "SCOM KNEWS", "KPORT", "KDISC"):
        rc = client.post("/api/terminal/command", json={"command": cmd})
        assert rc.status_code == 200, f"GO command failed: {cmd} -> {rc.text}"
        assert rc.json()["ok"] is True

    # Test Portfolio CRUD, weighted-average buy, sell, dividend log, benchmarks & Discovery
    p_empty = client.get("/api/kenya-stocks/portfolio?benchmark=NASI&range=6M")
    assert p_empty.status_code == 200
    assert p_empty.json()["has_holdings"] is False

    # Add SCOM lot 1 + average-in lot 2 + EQTY holding + 2026 IPO KPC holding!
    b1 = client.post(
        "/api/kenya-stocks/portfolio/holdings",
        json={"symbol": "SCOM", "shares": 1000, "avg_buy_price_kes": 25.00, "purchase_date": "2026-01-15", "include_nse_fees": True},
    )
    assert b1.status_code == 200
    b2 = client.post(
        "/api/kenya-stocks/portfolio/holdings",
        json={"symbol": "SCOM", "shares": 1000, "avg_buy_price_kes": 31.00, "purchase_date": "2026-06-15", "include_nse_fees": True},
    )
    assert b2.status_code == 200
    b3 = client.post(
        "/api/kenya-stocks/portfolio/holdings",
        json={"symbol": "KPC", "shares": 500, "avg_buy_price_kes": 9.00, "purchase_date": "2026-03-10", "include_nse_fees": True},
    )
    assert b3.status_code == 200

    # Verify weighted avg price for SCOM is 28.00 and live P&L + Snowflake + 12-month dividend calendar + S&P 500 benchmark work
    p_spx = client.get("/api/kenya-stocks/portfolio?benchmark=SPX500&range=6M")
    assert p_spx.status_code == 200
    pd = p_spx.json()
    assert pd["has_holdings"] is True
    assert pd["holdings_count"] == 2
    scom_row = next(h for h in pd["holdings"] if h["symbol"] == "SCOM")
    assert scom_row["shares"] == 2000.0
    assert abs(scom_row["avg_buy_price_kes"] - 28.0) < 0.01
    assert pd["summary"]["total_value_kes"] > 0
    assert pd["valuation"]["portfolio_fair_value_kes"] > 0
    assert 0 <= pd["snowflake"]["total"] <= 30
    assert pd["performance"]["benchmark"] == "SPX500"
    assert len(pd["performance"]["series"]) >= 20
    assert len(pd["dividends"]["monthly_calendar"]) == 12
    assert pd["dividends"]["annual_net_kes"] > 0
    assert len(pd["dividends"]["contributors"]) == 2
    assert len(pd["diversification"]["rebalance"]) == 2
    assert pd["discovery"]["count"] >= 5

    # Record dividend & partial sell + verify realized P&L & logged dividend
    d_log = client.post("/api/kenya-stocks/portfolio/dividend", json={"symbol": "SCOM", "gross_amount_kes": 4000.0})
    assert d_log.status_code == 200
    assert abs(d_log.json()["result"]["net_kes"] - 3800.0) < 0.01  # 5% Resident WHT

    s_res = client.post("/api/kenya-stocks/portfolio/sell", json={"symbol": "SCOM", "shares": 500, "sell_price_kes": 33.00})
    assert s_res.status_code == 200
    assert s_res.json()["result"]["remaining_shares"] == 1500.0
    assert s_res.json()["result"]["realized_pnl_kes"] > 0

    # Update passive income goal & benchmark settings
    st_res = client.patch("/api/kenya-stocks/portfolio/settings", json={"monthly_dividend_goal_kes": 50000, "default_benchmark": "SPX500"})
    assert st_res.status_code == 200
    assert st_res.json()["settings"]["monthly_dividend_goal_kes"] == 50000.0

    # Discovery endpoint directly
    disc_res = client.get("/api/kenya-stocks/discovery?limit=8")
    assert disc_res.status_code == 200
    assert len(disc_res.json()["picks"]) == 8


def test_automatic_ipo_detection_and_sqlite_persistence(tmp_path: Path) -> None:
    from jervis_os.terminal.kenya_nse_scraper import parse_nse_official_directory_html

    # 1. Verify official nse.co.ke/listed-companies/ HTML parser extracts new IPO cleanly
    sample_html = """
    <html><body>
    <h3>BANKING</h3>
    <table>
      <tr><th>COMPANY</th><th>ISIN CODE</th><th>Trading Symbol</th></tr>
      <tr><td>Kenya Fintech Bank PLC</td><td>KE9999000123</td><td>KFTB</td></tr>
    </table>
    </body></html>
    """
    parsed = parse_nse_official_directory_html(sample_html)
    assert any(r["symbol"] == "KFTB" and r["sector"] == "Banking" and r["isin"] == "KE9999000123" for r in parsed)

    # 2. Simulate brand-new IPOs appearing on AFX Kwayisi + official NSE directory + MarketDataHub
    from jervis_os.terminal.kenya_nse_scraper import KenyaNSEScraper

    class _StubScraper(KenyaNSEScraper):
        def scrape_nse_board(self, *, force: bool = False) -> dict:
            return {
                "stocks": [
                    {"symbol": "TESTIPO", "name": "Nairobi Solar Power PLC", "price": 18.50, "prev_close": 16.00, "change": 2.50, "change_pct": 15.63, "volume": 420000},
                    {"symbol": "SCOM", "name": "Safaricom PLC", "price": 34.00, "prev_close": 33.40, "change": 0.60, "change_pct": 1.80, "volume": 5000000},
                ]
            }

        def scrape_nse_official_directory(self, *, force: bool = False) -> list[dict[str, str]]:
            return parsed

    db_file = tmp_path / "jervis_ipo_test.db"
    hub = MarketDataHub(allow_network=False)
    eng = KenyaStocksResearchEngine(
        market_hub=hub,
        scraper=_StubScraper(allow_network=False),
        allow_network=False,
        db_path=db_file,
    )

    sync_res = eng.sync_nse_universe_and_detect_ipos(force=True)
    found_syms = {x["symbol"] for x in sync_res["newly_discovered_ipos"]}
    assert "TESTIPO" in found_syms
    assert "KFTB" in found_syms
    assert sync_res["updated_prices"] >= 1
    assert hub.get_quote("TESTIPO") is not None
    assert hub.get_quote("TESTIPO").price == 18.50
    assert hub.get_quote("SCOM").price == 34.00

    # Both new IPOs work seamlessly in 1000x Deep Dive & Screener
    test_dd = eng.get_company_analysis("TESTIPO", include_news=True)
    assert test_dd["is_ipo"] is True
    assert test_dd["is_auto_discovered_ipo"] is True
    assert test_dd["fair_value"]["composite_kes"] > 0
    assert len(test_dd["multi_horizon"]) == 5

    kftb_dd = eng.get_company_analysis("KFTB", include_news=False)
    assert kftb_dd["model_type"] == "bank"  # Auto-detected Banking sector -> Bank valuation model!
    assert kftb_dd["isin"] == "KE9999000123"

    # Passive enrollment: a new NSE quote appearing directly in MarketDataHub is auto-enrolled too!
    hub.register_nse_quote(symbol="HUBIPO", name="Mombasa Ports REIT", price=22.40, source="afx_nse_live")
    assert "HUBIPO" in eng.all_profiles()
    assert eng.get_company_analysis("HUBIPO", include_news=False)["price_kes"] == 22.40

    # 3. Verify SQLite persistence across restart (fresh engine + fresh MarketDataHub)
    hub2 = MarketDataHub(allow_network=False)
    eng2 = KenyaStocksResearchEngine(market_hub=hub2, allow_network=False, db_path=db_file)
    profs2 = eng2.all_profiles()
    assert {"TESTIPO", "KFTB", "HUBIPO"}.issubset(profs2.keys())
    assert hub2.get_quote("TESTIPO") is not None
    assert eng2.get_company_analysis("TESTIPO", include_news=False)["price_kes"] == 18.50


