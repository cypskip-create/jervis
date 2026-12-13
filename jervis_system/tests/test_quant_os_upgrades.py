"""Comprehensive Unit & FastAPI Integration Tests for Jervis Quant OS Upgrades (Phases 1–5)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from jervis_os.config import SystemConfig
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.lab.institutional_strategies import (
    combine_survivor_portfolio,
    run_aqr_betting_against_beta,
    run_aqr_century_trend,
    run_avellaneda_lee_stat_arb,
    run_worldquant_alpha_scanner,
)
from jervis_os.lab.prediction_math import (
    anti_snipe_quote_guard,
    binary_edge_signal,
    binary_kelly_size,
    calibration_report,
    check_complement_arbitrage,
    check_dutch_book,
    evaluate_btc_window,
    fair_up,
    realized_vol_1m,
    tick_value,
)
from jervis_os.lab.quant_formulas import (
    almgren_chriss_trajectory,
    avellaneda_stoikov_quotes,
    binomial_crr,
    bridgewater_equal_risk_weights,
    build_quant_desk_report,
    deflated_sharpe_ratio,
    ewma_vol,
    fractional_kelly,
    garman_klass_vol,
    hurst_exponent,
    implementation_shortfall_bps,
    kalman_hedge_ratio,
    kelly_binary,
    kelly_continuous,
    kyle_lambda,
    microprice,
    order_book_imbalance,
    ou_half_life,
    parkinson_vol,
    put_call_parity_gap,
    risk_parity_weights,
    roll_spread,
    sqrt_impact_bps,
    tsmom_signal,
    variance_risk_premium,
)
from jervis_os.lab.research_exam import AdversarialResearchDesk, export_pine_v6, run_four_role_committee
from jervis_os.memory.episodic_store import EpisodicMemoryStore, MemoryEpisode
from jervis_os.ops.morning_sheet import build_morning_sheet
from jervis_os.risk.wall import DeterministicWall, WallConfig
from jervis_os.terminal.institutional_feeds import InstitutionalDataHub
from jervis_os.terminal.polymarket_desk import PolymarketQuantDesk
from jervis_os.terminal.pro_indicators import (
    build_renko_bricks,
    build_teach_mode_markup,
    compute_zeiierman_fib_delta,
    optimize_atm_templates,
)
from jervis_os.web.server import create_app


def _synthetic_bars(n: int = 240, drift: float = 0.0012, vol: float = 0.008, seed: int = 7) -> list[dict[str, float | str]]:
    rng = np.random.default_rng(seed)
    px = 100.0
    bars: list[dict[str, float | str]] = []
    for i in range(n):
        r = drift + vol * float(rng.normal())
        o = px
        c = max(1.0, o * math.exp(r))
        span = abs(c - o) + o * vol * 0.6
        h = max(o, c) + span * 0.4
        lo = max(0.5, min(o, c) - span * 0.4)
        bars.append(
            {
                "time": f"2026-01-{(i % 28) + 1:02d}T{i % 24:02d}:00:00Z",
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(lo, 4),
                "close": round(c, 4),
                "volume": float(1000.0 + abs(r) * 50_000.0),
            }
        )
        px = c
    return bars


# ---------------------------------------------------------------------------
# Phase 1: Quant Formulas & Institutional Data Feeds
# ---------------------------------------------------------------------------


def test_phase1_quant_formulas_textbook_accuracy() -> None:
    assert kelly_binary(0.60, 1.0) == pytest.approx(0.20, abs=1e-6)
    assert kelly_continuous(0.10, 0.02, 0.20) == pytest.approx(2.0, abs=1e-6)
    assert fractional_kelly(2.95, fraction=0.5, cap=1.0) == pytest.approx(1.0)

    # American put must be >= European BSM put
    crr_put = binomial_crr(100.0, 105.0, 1.0, 0.05, 0.25, option_type="put", american=True, steps=120)
    assert crr_put["price"] >= crr_put["european_bsm_price"] - 1e-4

    pcp = put_call_parity_gap(10.5, 5.5, 100.0, 100.0, 1.0, 0.05)
    assert "parity_gap_bps" in pcp

    rng = np.random.default_rng(11)
    rets = rng.normal(0.001, 0.01, size=260)
    ew = ewma_vol(rets)
    assert ew["current_vol_ann"] > 0.0
    dsr = deflated_sharpe_ratio(rets, n_trials=20)
    assert 0.0 <= dsr["dsr"] <= 1.0

    bars = _synthetic_bars(160)
    pk = parkinson_vol([float(b["high"]) for b in bars], [float(b["low"]) for b in bars])
    gk = garman_klass_vol(
        [float(b["open"]) for b in bars],
        [float(b["high"]) for b in bars],
        [float(b["low"]) for b in bars],
        [float(b["close"]) for b in bars],
    )
    assert pk > 0.0 and gk > 0.0

    vrp = variance_risk_premium(22.0, rets[-21:])
    assert "vrp_variance" in vrp

    assert microprice(100.0, 100.1, 10.0, 30.0) < 100.05  # leans toward bid when ask is thicker
    obi = order_book_imbalance([10, 20, 30], [5, 5, 5])
    assert obi["obi"] > 0.5 and obi["pressure"] == "BID_HEAVY"
    kl = kyle_lambda([0.01, 0.02, -0.01, 0.03, -0.02, 0.015], [100, 220, -90, 310, -180, 160])
    assert kl["lambda"] > 0.0
    rs = roll_spread([100.0, 100.2, 100.0, 100.2, 100.0, 100.2])
    assert rs["effective_spread"] > 0.0

    as_q = avellaneda_stoikov_quotes(mid=48037.0, inventory=1.0, sigma=25.0, gamma=0.01, kappa=1.5)
    assert as_q["reservation_price"] < as_q["mid"]  # long inventory shades quotes lower

    ac_twap = almgren_chriss_trajectory(500.0, n_steps=10, risk_aversion=0.0)
    ac_urg = almgren_chriss_trajectory(500.0, n_steps=10, sigma_per_step=0.01, eta=1e-5, risk_aversion=0.1)
    assert ac_twap["front_half_executed_pct"] == pytest.approx(50.0, abs=0.5)
    assert ac_urg["front_half_executed_pct"] > 55.0
    assert sum(ac_urg["slice_sizes"]) == pytest.approx(500.0, abs=1e-2)
    assert sqrt_impact_bps(500.0, 10_000.0, 0.03)["impact_bps"] > 0.0
    assert implementation_shortfall_bps(100.0, [100.1, 100.2], [50.0, 50.0], side="BUY")["implementation_shortfall_bps"] > 0.0

    x = np.linspace(10.0, 30.0, 80) + rng.normal(0.0, 0.2, 80)
    y = 2.0 * x + 1.5 + rng.normal(0.0, 0.1, 80)
    kf = kalman_hedge_ratio(y, x)
    assert 1.5 < kf["beta"] < 2.5

    # Mean-reverting OU series
    ou = np.zeros(120)
    for i in range(1, 120):
        ou[i] = 0.7 * ou[i - 1] + float(rng.normal(0.0, 0.5))
    hl = ou_half_life(ou)
    assert hl["mean_reverting"] is True and hl["half_life"] < 20.0
    assert hurst_exponent(ou)["hurst"] < 0.5

    tsm = tsmom_signal([float(b["close"]) for b in bars], lookback=28)
    assert tsm["signal"] in {"LONG", "SHORT", "FLAT"}

    cov = np.array([[0.04, 0.005, 0.002], [0.005, 0.09, 0.003], [0.002, 0.003, 0.01]])
    rp = risk_parity_weights(cov)
    assert sum(rp["weights"]) == pytest.approx(1.0, abs=1e-4)
    assert max(rp["risk_contributions"]) - min(rp["risk_contributions"]) < 0.02

    bw = bridgewater_equal_risk_weights(
        {"s1": 0.10, "s2": 0.20, "s3": 0.15},
        correlation_matrix={"s1": {"s2": 0.85, "s3": 0.10}, "s2": {"s1": 0.85, "s3": 0.10}, "s3": {"s1": 0.10, "s2": 0.10}},
        strategy_scores={"s1": 1.4, "s2": 0.8, "s3": 1.1},
        max_corr=0.60,
    )
    assert "s2" not in bw["weights"] and len(bw["dropped"]) == 1

    rep = build_quant_desk_report("BTCUSDT", bars)
    assert rep["available"] is True and "almgren_chriss_preview" in rep["execution"]


def test_phase1_institutional_feeds_offline_baselines() -> None:
    hub = InstitutionalDataHub(allow_network=False)
    snap = hub.get_snapshot()
    assert len(snap["cot"]["contracts"]) >= 6
    assert snap["vix_curve"]["curve"]["VIX"] > 0
    assert len(snap["crypto_funding"]["assets"]) >= 4
    assert len(snap["sec_13f"]["funds"]) >= 5


# ---------------------------------------------------------------------------
# Phase 2: Polymarket Digital Option Pricing, Toxic Flow & Calibration
# ---------------------------------------------------------------------------


def test_phase2_imanelose_card_examples_and_toxic_flow(tmp_path: Path) -> None:
    # Card 01 exact example: +0.10% lead, 5 min left, 50% vol -> P_up ≈ 0.742
    fv = fair_up(100.1, 100.0, 0.50, 5.0)
    assert fv["p_up"] == pytest.approx(0.742, abs=0.005)

    # Card 02 exact example: 14 min -> ~1.6c, 30s -> ~8.2c
    tv14 = tick_value(0.50, 14.0)
    tv05 = tick_value(0.50, 0.5)
    assert tv14["cents_per_bp"] == pytest.approx(1.6, abs=0.15)
    assert tv05["cents_per_bp"] == pytest.approx(8.2, abs=0.35)
    assert tv05["recommended_size_scalar"] < tv14["recommended_size_scalar"]

    # Card 04 exact example: P_up=0.742, ask_up=0.71, ask_dn=0.31 -> BUY UP (+2.2c)
    sig = binary_edge_signal(0.742, 0.71, 0.31, fee_rate=0.05, buffer=0.01)
    assert sig["side"] == "UP"
    assert sig["edge_up"] == pytest.approx(0.022, abs=0.003)

    # @0xDididi toxic-flow guard blocks taking when toxicity >= max_toxicity
    blocked = binary_edge_signal(0.742, 0.71, 0.31, toxic_flow_score=0.80, max_toxicity=0.65)
    assert blocked["side"] == "NONE" and "TOXIC_FLOW_HALT" in blocked["blocked_reason"]

    # Arbitrage & anti-snipe checks
    assert check_complement_arbitrage(0.48, 0.49)["arbitrage_available"] is True
    assert check_dutch_book([0.30, 0.30, 0.35])["dutch_book_available"] is True
    assert anti_snipe_quote_guard([0.50, 0.58], max_jump=0.04)["safe_to_quote"] is False

    # Calibration overconfidence detection
    overconf_obs = [(0.92, 0), (0.91, 1), (0.93, 0), (0.85, 1), (0.88, 0), (0.75, 0)]
    cal = calibration_report(overconf_obs)
    assert "OVERCONFIDENT" in cal["diagnosis"]

    # Realized vol + full BTC window
    px_1m = [88000.0 + i * 3.0 + ((-1) ** i) * 18.0 for i in range(65)]
    assert realized_vol_1m(px_1m)["realized_vol_ann"] > 0.10
    win = evaluate_btc_window(spot=88100.0, strike=88000.0, prices_1m=px_1m, mins_left=5.0, ask_up=0.62, ask_dn=0.40)
    assert win["label"] == "PAPER" and "fair_value" in win
    assert binary_kelly_size(0.74, 0.65)["recommended_fraction"] > 0.0

    # Paper ledger roundtrip
    desk = PolymarketQuantDesk(tmp_path / "poly.db", allow_network=False)
    tr = desk.place_paper_trade(
        market_id="btc_5m_1",
        question="BTC Up 5m?",
        side="UP",
        model_prob=0.74,
        entry_ask=0.68,
        stake_usd=50.0,
    )
    res = desk.settle_paper_trade(tr["trade_id"], won=True)
    assert res["pnl_usd"] > 0.0
    summ = desk.get_ledger_summary()
    assert summ["settled_count"] == 1 and summ["paper_bankroll_usd"] > 1000.0


# ---------------------------------------------------------------------------
# Phase 3: Zeiierman Fib-Delta, Renko, ATM Optimizer & Teach Mode
# ---------------------------------------------------------------------------


def test_phase3_pro_chart_indicators() -> None:
    bars = _synthetic_bars(220, drift=0.0015, vol=0.01)
    fib = compute_zeiierman_fib_delta(bars, period=60)
    assert fib["available"] is True
    assert len(fib["retracements"]) == 7
    assert len(fib["fib_delta_bands"]) == 6
    assert len(fib["projections"]) == 2

    renko = build_renko_bricks(bars)
    assert renko["available"] is True and renko["brick_count"] > 5

    atm = optimize_atm_templates(bars)
    assert atm["available"] is True and atm["label"] == "BACKTEST"

    teach = build_teach_mode_markup(bars, symbol="XAUUSD")
    assert teach["available"] is True and len(teach["notes"]) >= 2


# ---------------------------------------------------------------------------
# Phase 4: Adversarial Research Exam, Committee, Morning Sheet & MEMORY.md Dedup
# ---------------------------------------------------------------------------


def test_phase4_research_exam_committee_morning_and_memory_dedup(tmp_path: Path) -> None:
    bars = _synthetic_bars(260, drift=0.002, vol=0.009)
    closes = [float(b["close"]) for b in bars]
    desk = AdversarialResearchDesk(tmp_path / "research")
    rep = desk.run_exam(strategy_name="tsmom_28d_test", symbol="BTCUSDT", closes=closes, strategy_kind="tsmom", param=28)
    assert rep["verdict"] in {"SURVIVES", "PAPER_ONLY", "KILLED"}
    assert "//@version=6" in rep["pine_script_v6"]
    assert desk.trials_csv.exists()
    assert desk.get_ledger_stats()["tested"] == 1

    comm = run_four_role_committee(symbol="XAUUSD", bars=bars, cot_signal="MODERATE_LONG", vix_structure="CONTANGO")
    assert comm["decision"] in {"ENTER", "ENTER_SMALLER", "PASS"}
    assert comm["effective_risk_pct"] <= comm["hard_code_risk_cap_pct"]

    ms = build_morning_sheet(
        reports_dir=tmp_path / "reports",
        mode="PAPER",
        regime="TREND",
        ledger_stats=desk.get_ledger_stats(),
        institutional_snapshot=InstitutionalDataHub(allow_network=False).get_snapshot(),
        polymarket_summary=PolymarketQuantDesk(tmp_path / "p.db", allow_network=False).get_ledger_summary(),
        fleet_summary=[{"bot_id": "forex_core", "enabled": True, "shadow_mode": False, "base_risk_pct": 0.5}],
        setups=[comm],
    )
    assert Path(ms["path"]).exists()
    assert "# Jervis Morning Sheet" in ms["markdown"]

    # Verify MEMORY.md deduplication fix
    mem = EpisodicMemoryStore(tmp_path / "mem.db", memory_md_path=tmp_path / "MEMORY.md")
    for idx in range(4):
        mem.record(
            MemoryEpisode(
                episode_id=f"dup_{idx}",
                kind="DREAM_LESSON",
                bot_id="forex_scalper",
                canonical_symbol="PORTFOLIO",
                regime="UNKNOWN",
                title="Dup Lesson",
                content="Repeated",
                lesson="forex_scalper underperformed in UNKNOWN (-0.40R avg across 5 trades)",
                importance=0.82,
            )
        )
    md_text = mem.export_memory_md().read_text(encoding="utf-8")
    assert md_text.count("forex_scalper · UNKNOWN") == 1
    assert "//@version=6" in export_pine_v6(strategy_name="x", strategy_kind="donchian", param=20)


# ---------------------------------------------------------------------------
# Phase 5: Institutional Strategies, Deterministic Wall & FastAPI Endpoints
# ---------------------------------------------------------------------------


def test_phase5_institutional_strategies_and_wall(tmp_path: Path) -> None:
    rng = np.random.default_rng(19)
    bars_map = {s: _synthetic_bars(120, drift=0.0008, vol=0.01, seed=i + 1) for i, s in enumerate(["BTCUSDT", "ETHUSDT", "XAUUSD", "SPY"])}
    px_map = {s: [float(b["close"]) for b in bs] for s, bs in bars_map.items()}
    ret_map = {s: [(p[i] / p[i - 1] - 1.0) for i in range(1, len(p))] for s, p in px_map.items()}

    ct = run_aqr_century_trend(px_map)
    assert len(ct["positions"]) == 4
    bab = run_aqr_betting_against_beta(ret_map, ret_map["SPY"])
    assert bab["available"] is True and bab["beta_neutral_ok"] is True
    sa = run_avellaneda_lee_stat_arb(ret_map, use_pca=True)
    assert sa["available"] is True and len(sa["signals"]) == 4
    wq = run_worldquant_alpha_scanner(bars_map)
    assert wq["count"] == 4
    combo = combine_survivor_portfolio(ret_map, orders_dir=tmp_path / "orders")
    assert Path(combo["orders_csv"]).exists()

    # Deterministic Wall checks + live MT5 EA insulation
    wall = DeterministicWall(tmp_path / "wall", config=WallConfig(daily_profit_goal_lock_pct=2.0))
    # Live MT5 EA is insulated by default
    mt5_chk = wall.check_order(symbol="EURUSD", requested_risk_pct=0.5, current_spread_bps=25.0, normal_spread_bps=1.0, is_legacy_mt5_ea=True)
    assert mt5_chk["allowed"] is True and mt5_chk["enforced"] is False

    # Non-legacy desk enforces 5x spread, stale data, daily goal lock, and KILL file
    assert wall.check_order(symbol="BTCUSDT", requested_risk_pct=0.5, current_spread_bps=6.0, normal_spread_bps=1.0)["allowed"] is False
    assert wall.check_order(symbol="BTCUSDT", requested_risk_pct=0.5, data_age_seconds=1200.0)["allowed"] is False
    assert wall.check_order(symbol="BTCUSDT", requested_risk_pct=0.5, daily_pnl_pct=2.5)["allowed"] is False

    wall.trigger_kill_file("unit test")
    assert wall.check_order(symbol="BTCUSDT", requested_risk_pct=0.5)["allowed"] is False
    with pytest.raises(ValueError):
        wall.clear_kill_file(confirm_phrase="WRONG")
    wall.clear_kill_file(confirm_phrase="RESTART")
    assert wall.is_kill_file_present() is False

    with pytest.raises(ValueError):
        wall.promote_strategy_rung("tsmom_28d", target_rung=4, operator_signoff="maybe")
    rung4 = wall.promote_strategy_rung("tsmom_28d", target_rung=4, operator_signoff="GO LIVE")
    assert rung4["label"] == "REAL"


def test_phase5_fastapi_quant_os_routes_end_to_end(tmp_path: Path) -> None:
    from jervis_os.domain.models import BridgeIsolationMode, VenueMode

    cfg = SystemConfig(
        data_dir=tmp_path / "jervis_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    sup.market_hub.allow_network = False
    app = create_app(sup, start_background_loop=False)
    with TestClient(app) as client:
        assert client.get("/api/quant-os/report/EURUSD").json()["ok"] is True
        assert client.get("/api/quant-os/institutional/snapshot").json()["ok"] is True
        assert client.get("/api/quant-os/polymarket/ledger").json()["ok"] is True
        assert client.get("/api/quant-os/charts/zeiierman-fib/EURUSD").json()["ok"] is True
        assert client.get("/api/quant-os/charts/renko/EURUSD").json()["ok"] is True
        assert client.get("/api/quant-os/charts/atm-optimize/EURUSD").json()["ok"] is True
        assert client.get("/api/quant-os/charts/teach/EURUSD").json()["ok"] is True
        assert client.get("/api/quant-os/morning-sheet").json()["ok"] is True
        assert client.get("/api/quant-os/strategies/institutional").json()["ok"] is True
        assert client.get("/api/quant-os/wall/status").json()["ok"] is True

        # Verify Vela vendor script & bridge JS are served cleanly
        assert client.get("/static/vendor/vela/vela.global.min.js").status_code == 200
        assert client.get("/static/vela_chart_bridge.js").status_code == 200

        manifest = client.get("/api/quant-os/mcp/manifest").json()
        assert manifest["ok"] is True and manifest["can_place_live_orders"] is False
        mcp_res = client.post("/api/quant-os/mcp/call", json={"tool": "jervis_wall_status", "arguments": {}}).json()
        assert mcp_res["ok"] is True

        exam = client.post(
            "/api/quant-os/research/exam",
            json={"strategy_name": "api_tsmom", "symbol": "BTCUSDT", "strategy_kind": "tsmom", "param": 28, "count": 200},
        ).json()
        assert exam["ok"] is True and "//@version=6" in exam["pine_script_v6"]
