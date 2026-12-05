"""Tests for Kenya-first BI Spotlight, 177-Country World Macro Map, and Full Gloomberb Workbench Suite."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.web.server import create_app


def _make_sup(tmp_path: Path) -> JervisSupervisor:
    cfg = SystemConfig(
        data_dir=tmp_path / "data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    return JervisSupervisor(cfg)


def test_world_110m_paths_asset_and_maps_africa_markers(tmp_path: Path) -> None:
    static_dir = Path(__file__).resolve().parents[1] / "src" / "jervis_os" / "web" / "static"
    geo_path = static_dir / "world-110m-paths.json"
    assert geo_path.exists()
    geo = json.loads(geo_path.read_text(encoding="utf-8"))
    countries = geo["countries"]
    assert len(countries) >= 170
    ids = {c["id"] for c in countries}
    assert {"KEN", "ZAF", "NGA", "EGY", "USA", "GBR", "DEU", "JPN"}.issubset(ids)

    sup = _make_sup(tmp_path)
    try:
        maps = sup.chart_studio.build_global_maps()
        isos = {m["iso"] for m in maps["markers"]}
        assert {"KE", "TZ", "UG", "ZA", "NG", "EG", "MA", "GH"}.issubset(isos)
        ke = next(m for m in maps["markers"] if m["iso"] == "KE")
        assert ke["iso3"] == "KEN"
        assert ke["highlight"] is True
        assert len(maps["flow_corridors"]) >= 5
    finally:
        sup.stop()


def test_research_bi_is_kenya_first_africa_second(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        bi = sup.bi_engine.bi_dashboard()
        assert bi["spotlight"]["symbol"] == "SCOM"
        assert bi["featured_research"][0]["category"] == "NSE_KENYA"
        assert bi["featured_research"][1]["category"] == "AFRICA_MACRO"
        yc = bi["economics"]["yield_curves"]
        assert len(yc["kenya_sovereign"]) >= 4
        assert len(yc["africa_sovereign"]) >= 5
        assert yc["africa_avg_10y_pct"] > 5.0
    finally:
        sup.stop()


def test_gloomberb_endpoints_and_go_commands(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    try:
        app = create_app(sup)
        client = TestClient(app)

        # 1. Security Research Pack (Annual & Quarterly)
        r_ann = client.get("/api/terminal/gloom/security/SCOM?period=annual")
        assert r_ann.status_code == 200
        res_ann = r_ann.json()["research"]
        assert res_ann["symbol"] == "SCOM"
        assert res_ann["exchange"] == "NSE"
        assert res_ann["financials"]["currency"] == "KES BN"
        assert len(res_ann["financials"]["income"]) >= 6
        assert len(res_ann["financials"]["cashflow"]) >= 4
        assert len(res_ann["financials"]["balance"]) >= 4
        assert len(res_ann["options_chain"]["strikes"]) == 7
        assert any(s["is_atm"] for s in res_ann["options_chain"]["strikes"])
        assert res_ann["analysts"]["consensus"] == "STRONG BUY"
        assert len(res_ann["peers"]) >= 3
        assert len(res_ann["ownership"]["holders"]) >= 4
        assert len(res_ann["ownership"]["supply_chain"]) >= 3
        assert len(res_ann["seasonality"]) == 12

        r_qtr = client.get("/api/terminal/gloom/security/EQTY?period=quarterly")
        assert r_qtr.status_code == 200
        assert r_qtr.json()["research"]["financials"]["fy_labels"][0].startswith("Q")

        # 2. World & African Indices (Kenya & Africa FIRST)
        r_wei = client.get("/api/terminal/gloom/indices")
        assert r_wei.status_code == 200
        groups = r_wei.json()["groups"]
        assert groups[0]["region"] == "Kenya & Africa"
        assert any(it["symbol"] == "NASI" for it in groups[0]["items"])

        # 3. NSE Sectors & Macro Themes
        r_sec = client.get("/api/terminal/gloom/sectors")
        assert r_sec.status_code == 200
        assert len(r_sec.json()["sectors"]) >= 3
        assert len(r_sec.json()["themes"]) >= 5

        # 4. Macro Desk (Fear & Greed, Kenya MMF net yields, RRG, Quarter-Kelly)
        r_md = client.get("/api/terminal/gloom/macro-desk")
        assert r_md.status_code == 200
        md = r_md.json()
        assert 0.0 <= md["fear_greed"]["score"] <= 100.0
        assert len(md["kenya_mmf"]) >= 8
        for mmf in md["kenya_mmf"]:
            expected_net = round(mmf["gross_yield_pct"] * (1.0 - mmf["wht_pct"] / 100.0), 2)
            assert mmf["net_yield_pct"] == expected_net
        assert len(md["rrg"]) >= 6
        assert len(md["quarter_kelly_table"]) == 5

        # 4b. Fixed Income, Africa Sovereign CDS, Commodities & Chokepoints + Function Directory
        r_fi = client.get("/api/terminal/gloom/fixed-income")
        assert r_fi.status_code == 200
        fi = r_fi.json()
        assert fi["sovereign_cds"][0]["iso"] == "KE"
        assert len(fi["cbk_bonds"]) >= 5
        assert len(fi["commodities"]) >= 5
        assert len(fi["chokepoints"]) >= 4

        r_dir = client.get("/api/terminal/gloom/directory")
        assert r_dir.status_code == 200
        assert len(r_dir.json()["functions"]) >= 20

        # 5. <GO> Commands
        for cmd, expected_fn in (
            ("WORKBENCH", "WORKBENCH"),
            ("WEI", "WEI"),
            ("SECP", "SECP"),
            ("MMF", "MMF"),
            ("FG", "FG"),
            ("FNG", "FG"),
            ("RRG", "RRG"),
            ("KELLY", "KELLY"),
            ("FI", "FI"),
            ("SOVR", "FI"),
            ("CHOKE", "CHOKE"),
            ("DOCS", "DOCS"),
            ("SCOM ANR", "ANR"),
            ("SCOM OMON", "OMON"),
            ("SCOM RV", "RV"),
            ("SCOM ERN", "ERN"),
            ("SCOM FIL", "FIL"),
            ("SCOM HDS", "HDS"),
            ("SCOM SPLC", "HDS"),
        ):
            go = client.post("/api/terminal/command", json={"command": cmd})
            assert go.status_code == 200, f"Command {cmd} failed: {go.text}"
            assert go.json()["function"] == expected_fn

        # 6. Static UI integrity (sticky chrome, Workbench, scroll HUD, forbidden words absent)
        html = client.get("/").text
        assert "bloomberg" not in html.lower()
        assert "sandbox" not in html.lower()
        assert 'id="view-workbench"' in html
        assert 'id="wb-grid"' in html
        assert 'id="scroll-progress-rail"' in html
        assert 'id="scroll-pos-pill"' in html
        assert 'viewBox="0 0 1000 480"' in html
        assert "/static/workbench.js" in html

        css = client.get("/static/styles.css").text
        assert "height: 100dvh;" in css
        assert ".wb-grid" in css
    finally:
        sup.stop()
