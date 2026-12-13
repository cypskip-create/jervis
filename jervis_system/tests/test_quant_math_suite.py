"""Unit & API integration tests for the 10-Level Quant Math Suite (`qtmath`)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from jervis_os.config import SystemConfig
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.lab.quant_math import (
    QTMATH_AVAILABLE,
    analyze_cointegration_pair,
    analyze_shrinkage_pca_var,
    compute_avellaneda_stoikov_quotes,
    compute_execution_shortfall_metrics,
    compute_vol_desk_gamma_metrics,
    evaluate_bot_edge_statistics,
    fit_causal_hmm_regime,
    fit_garch11_mle,
)
from jervis_os.web.server import create_app


def test_qtmath_core_wrappers_produce_valid_metrics() -> None:
    assert QTMATH_AVAILABLE is True

    rng = np.random.default_rng(7)
    # 1. Causal Gaussian HMM (calm first half, stressed second half)
    r_calm = rng.normal(0.0, 0.002, size=45)
    r_stress = rng.normal(0.0, 0.015, size=35)
    closes_list: list[float] = (100.0 * np.exp(np.cumsum(np.concatenate([r_calm, r_stress])))).tolist()
    hmm = fit_causal_hmm_regime(closes_list)
    assert hmm["available"] is True
    assert hmm["state"] in ("CALM", "TRANSITION", "STRESS")
    assert abs((hmm["calm_prob"] + hmm["stress_prob"]) - 1.0) < 1e-3

    # 2. GARCH(1,1) MLE
    garch = fit_garch11_mle(closes_list, ann_factor=252.0)
    assert garch["calibrated"] is True
    assert 0.0 < garch["persistence"] < 0.999
    assert garch["forecast_1_ann_pct"] > 0.0
    assert garch["forecast_5_ann_pct"] > 0.0
    assert garch["forecast_20_ann_pct"] > 0.0

    # 3. Ledoit-Wolf shrinkage + PCA + VaR/ES + vol drag
    ret_mat = rng.normal(0.0005, 0.01, size=(60, 4))
    ret_mat[:, 1] = 0.85 * ret_mat[:, 0] + 0.15 * ret_mat[:, 1]
    pca = analyze_shrinkage_pca_var(["A", "B", "C", "D"], ret_mat, portfolio_value=10_000.0)
    assert pca["available"] is True
    assert 0.0 <= pca["shrinkage_delta"] <= 1.0
    assert pca["es_95_usd"] >= pca["var_95_usd"] > 0.0
    assert len(pca["pca_factors"]) == 3

    # 4. Cointegration pair (mean-reverting spread)
    p_b = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, size=120)))
    eps = np.zeros(120)
    for i in range(1, 120):
        eps[i] = 0.55 * eps[i - 1] + rng.normal(0.0, 0.004)
    p_a = 1.2 * p_b * np.exp(eps)
    coint = analyze_cointegration_pair("PAIR_A", p_a.tolist(), "PAIR_B", p_b.tolist())
    assert coint["available"] is True
    assert math.isfinite(coint["adf_stat"])

    # 5. Bot statistical significance & Gambler's Ruin
    rs = [1.8, -1.0, 2.2, 1.5, -1.0, 2.5, -0.5, 1.9, 1.2, -1.0, 2.1, 1.6]
    edge = evaluate_bot_edge_statistics(rs, n_trials=6, risk_per_trade_pct=1.0, max_dd_pct=10.0)
    assert edge["available"] is True
    assert edge["t_stat"] > 0.0
    assert 0.0 <= edge["ruin_prob_pct"] <= 100.0

    # 6. Execution shortfall, Avellaneda-Stoikov & Vol Desk gamma metrics
    sf = compute_execution_shortfall_metrics(
        [{"canonical_symbol": "EURUSD", "commission": 0.7, "swap": -0.1, "gross_pnl": 25.0, "entry_price": 1.08, "risk_usd": 10.0}],
        live_spread_bps_by_sym={"EURUSD": 1.1},
    )
    assert sf["available"] is True and sf["avg_cost_bps"] > 0.0

    as_q = compute_avellaneda_stoikov_quotes(mid=94_000.0, inventory=0.01, sigma_ann=0.45)
    assert 1.0 < as_q["optimal_spread_bps"] < 100.0
    assert as_q["bid"] < as_q["reservation_price"] < as_q["ask"]

    gm = compute_vol_desk_gamma_metrics(spot=3000.0, strike=3000.0, rate=0.04, iv=0.18, rv=0.15)
    assert gm["breakeven_1d_px"] > 0.0
    assert abs(gm["iv_brent_check_pct"] - 18.0) < 0.05


def test_quant_math_suite_api_and_ui_integration(tmp_path: Path) -> None:
    cfg = SystemConfig(data_dir=tmp_path)
    sup = JervisSupervisor(cfg)
    app = create_app(sup)
    with TestClient(app) as client:
        html = client.get("/").text
        assert "bloomberg" not in html.lower()
        assert "quant-hmm-body" in html
        assert "v=3.6" in html

        r_suite = client.get("/api/terminal/quant/math-suite")
        assert r_suite.status_code == 200
        body = r_suite.json()
        assert body["ok"] is True
        assert body["portfolio_pca_var"]["available"] is True
        assert len(body["cointegration"]["pairs"]) >= 3
        assert len(body["bot_edge_significance"]) >= 4

        r_vol = client.get("/api/terminal/pro/vol-desk?symbol=XAUUSD").json()
        assert r_vol["ok"] is True
        assert r_vol["vol_desk"]["gamma_metrics"]["breakeven_1d_px"] > 0.0

        r_mm = client.post("/api/terminal/v3/mm-sim", json={"symbol": "BTCUSDT"}).json()
        assert r_mm["ok"] is True
        assert 1.0 < r_mm["avellaneda_stoikov"]["optimal_spread_bps"] < 100.0
