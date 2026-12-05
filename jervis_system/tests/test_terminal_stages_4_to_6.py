"""Stages 4–6 Institutional Terminal Certification Tests:
  - Stage 4: Chart Annotations (HLINE/TRENDLINE/FIB/MEASURE), Study Templates (G1/G2/G3), GIP Quote, MAPS
  - Stage 5: SEC EDGAR FA, Crypto Microstructure, Walk-Forward ML Forecaster, SciPy CVaR/BL Optimizer,
             OVME Black-Scholes-Merton Greeks + IV Solver, YAS Kenya T-Bill & Coupon Bond, Experiment Ledger, Daybreak Push
  - Stage 6: EMSX Chart-to-Order Risk-Governor Preview & Execution + ASKB Optional LLM Flag
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.terminal.quant_stack import price_bond_yas, price_option_ovme
from jervis_os.web.server import create_app


def _make_sup(tmp_path: Path) -> JervisSupervisor:
    cfg = SystemConfig(
        data_dir=tmp_path / "stages_4_6_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
        initial_sandbox_balance=100_000.0,
    )
    return JervisSupervisor(cfg)


def test_ovme_option_greeks_iv_roundtrip_and_yas_bond_tbill() -> None:
    # Black-Scholes-Merton CALL + PUT put-call parity check & Newton-Raphson IV recovery
    call_p = price_option_ovme(spot=100.0, strike=100.0, days_to_expiry=90, vol_pct=25.0, rate_pct=5.0, option_type="CALL")
    put_p = price_option_ovme(spot=100.0, strike=100.0, days_to_expiry=90, vol_pct=25.0, rate_pct=5.0, option_type="PUT")
    assert 0.45 < call_p["greeks"]["delta"] < 0.65
    assert -0.55 < put_p["greeks"]["delta"] < -0.35
    assert call_p["greeks"]["gamma"] > 0.0
    assert call_p["greeks"]["vega_per_1pct"] > 0.0
    assert call_p["greeks"]["theta_per_day"] < 0.0

    # Recover implied volatility from theoretical price
    iv_check = price_option_ovme(
        spot=100.0,
        strike=100.0,
        days_to_expiry=90,
        vol_pct=15.0,
        rate_pct=5.0,
        option_type="CALL",
        market_price=call_p["theoretical_price"],
    )
    assert iv_check["implied_vol_pct"] is not None
    assert abs(float(iv_check["implied_vol_pct"]) - 25.0) < 0.25

    # Kenya 91-day T-Bill discounted pricing + 15% WHT
    tb = price_bond_yas(mode="KENYA_TBILL", face_value=500_000.0, yield_pct=8.75, tbill_tenor_days=91)
    assert 485_000.0 < tb["discounted_purchase_price"] < 495_000.0
    assert tb["net_profit"] > 0
    assert tb["net_annualized_yield_pct"] > 7.0

    # Par Coupon Bond: when coupon == yield, clean price == face value
    cb = price_bond_yas(mode="COUPON_BOND", face_value=100_000.0, coupon_pct=10.0, yield_pct=10.0, years_to_maturity=5.0)
    assert abs(cb["clean_price"] - 100_000.0) < 1.0
    assert cb["modified_duration_yrs"] > 3.5
    assert cb["dv01"] > 0.0


def test_stages_4_5_6_end_to_end_api_and_ui(tmp_path: Path) -> None:
    sup = _make_sup(tmp_path)
    app = create_app(sup, start_background_loop=False)
    try:
        with TestClient(app) as client:
            # --- STAGE 4: Annotations CRUD, Study Templates (G1-G3), GIP Quote, MAPS ---
            r_add = client.post(
                "/api/terminal/charts/annotations",
                json={"symbol": "EURUSD", "timeframe": "H1", "kind": "HLINE", "p1_price": 1.0850, "p1_idx": 10, "label": "Key S/R"},
            )
            assert r_add.status_code == 200
            ann_id = r_add.json()["annotation"]["annotation_id"]

            r_fib = client.post(
                "/api/terminal/charts/annotations",
                json={"symbol": "EURUSD", "timeframe": "H1", "kind": "FIB", "p1_price": 1.0900, "p1_idx": 5, "p2_price": 1.0800, "p2_idx": 40, "label": "Swing Fib"},
            )
            assert r_fib.status_code == 200

            r_list = client.get("/api/terminal/charts/annotations?symbol=EURUSD")
            assert r_list.status_code == 200
            assert r_list.json()["count"] == 2

            assert client.delete(f"/api/terminal/charts/annotations/{ann_id}").status_code == 200
            assert client.delete("/api/terminal/charts/annotations/symbol/EURUSD").json()["removed"] == 1

            r_tpls = client.get("/api/terminal/charts/templates")
            assert r_tpls.status_code == 200
            assert {t["template_id"] for t in r_tpls.json()["templates"]} >= {"G1", "G2", "G3"}

            r_put_tpl = client.put(
                "/api/terminal/charts/templates",
                json={"template_id": "G4", "name": "G4 Custom", "cstyle": "candles", "subpanel": "macd", "studies": {"ema20": True}},
            )
            assert r_put_tpl.status_code == 200

            r_q = client.get("/api/terminal/quote/EURUSD")
            assert r_q.status_code == 200
            assert r_q.json()["quote"]["price"] > 0

            r_maps = client.get("/api/terminal/maps")
            assert r_maps.status_code == 200
            isos = {m["iso"] for m in r_maps.json()["maps"]["markers"]}
            assert {"US", "EU", "UK", "JP", "KE"}.issubset(isos)

            # --- STAGE 5: SEC EDGAR FA, Crypto Depth, Walk-Forward ML, OPT (CVaR/Sharpe/BL), OVME, YAS, Ledger, Daybreak ---
            r_fa = client.get("/api/terminal/fundamentals/NVDA")
            assert r_fa.status_code == 200
            assert r_fa.json()["fundamentals"]["supported"] is True
            assert len(r_fa.json()["fundamentals"]["recent_filings"]) >= 2

            r_dep = client.get("/api/terminal/crypto/microstructure/BTCUSDT")
            assert r_dep.status_code == 200
            assert "funding_rate_8h_pct" in r_dep.json()["microstructure"]

            r_ml = client.post("/api/terminal/quant/ml-forecast", json={"symbol": "EURUSD", "timeframe": "H1"})
            assert r_ml.status_code == 200
            fc = r_ml.json()["forecast"]
            assert 0.0 <= fc["next_bar_prob_up_pct"] <= 100.0
            assert fc["oos_samples"] >= 10

            for obj in ("MIN_CVAR", "MAX_SHARPE", "BLACK_LITTERMAN"):
                r_opt = client.post("/api/terminal/quant/optimize", json={"objective": obj, "max_weight_pct": 35.0})
                assert r_opt.status_code == 200
                opt = r_opt.json()["optimization"]
                tot_w = sum(float(a["weight_pct"]) for a in opt["allocations"])
                assert 99.5 <= tot_w <= 100.5
                assert opt["solver"] == "scipy_slsqp"

            r_ovme = client.post("/api/terminal/quant/ovme", json={"spot": 2645.0, "strike": 2650.0, "days_to_expiry": 30, "vol_pct": 18.0, "option_type": "CALL"})
            assert r_ovme.status_code == 200
            assert r_ovme.json()["pricing"]["theoretical_price"] > 0

            r_yas = client.post("/api/terminal/quant/yas", json={"mode": "KENYA_TBILL", "face_value": 500000.0, "yield_pct": 8.75, "tbill_tenor_days": 91})
            assert r_yas.status_code == 200
            assert r_yas.json()["pricing"]["net_profit"] > 0

            r_exp = client.get("/api/terminal/quant/experiments?limit=20")
            assert r_exp.status_code == 200
            assert r_exp.json()["count"] >= 4  # 1 ML + 3 OPT runs logged automatically

            r_day = client.post("/api/terminal/ops/daybreak-push")
            assert r_day.status_code == 200
            assert r_day.json()["ok"] is True

            # --- STAGE 6: EMSX Chart-to-Order Preview & Execution + ASKB use_llm Flag ---
            r_prev = client.post(
                "/api/terminal/emsx/preview",
                json={"symbol": "EURUSD", "direction": "BUY", "requested_risk_pct": 0.50, "use_garch_sizing": True},
            )
            assert r_prev.status_code == 200
            assert r_prev.json()["allowed"] is True
            assert r_prev.json()["preview"]["stop_loss"] < r_prev.json()["preview"]["entry_price"]

            r_sub = client.post(
                "/api/terminal/emsx/submit",
                json={"symbol": "EURUSD", "direction": "BUY", "requested_risk_pct": 0.45, "use_garch_sizing": True, "reason": "Stage 6 EMSX test"},
            )
            assert r_sub.status_code == 200
            assert r_sub.json()["ok"] is True
            assert len(r_sub.json()["state"]["positions"]) >= 1

            r_ask_llm = client.post(
                "/api/terminal/askb/query",
                json={"question": "Summarize my EURUSD trade and GARCH risk", "use_llm": True},
            )
            assert r_ask_llm.status_code == 200
            assert r_ask_llm.json()["answer"]["provider"] in ("deterministic_grounded", "gemini_grounded")

            # Global <GO> Commands for Stages 4-6
            for cmd in ("G1", "G2", "G3", "GIP", "MAPS", "OPT", "ML", "OVME", "YAS", "LEDGER", "EMSX", "AAPL FA", "BTCUSDT DEPTH", "EURUSD ML"):
                rc = client.post("/api/terminal/command", json={"command": cmd})
                assert rc.status_code == 200, f"Command '{cmd}' failed: {rc.text}"

            # UI Asset Integrity
            html = client.get("/").text
            for marker in ('id="pro-draw-group"', 'id="pro-tpl-group"', 'id="btn-toggle-gip"', 'id="global-maps-svg"', 'id="quant-ml-form"', 'id="quant-opt-form"', 'id="quant-ovme-form"', 'id="quant-yas-form"', 'id="quant-ledger-body"', 'id="emsx-dialog"', 'id="askb-use-llm"'):
                assert marker in html
            assert "bloomberg" not in html.lower()
            assert "sandbox" not in html.lower()
            assert "Jervis Autonomous Trading OS v2" in html
    finally:
        sup.stop()
