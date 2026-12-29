"""Comprehensive offline deterministic tests for all X-research upgrades across Terminal, Polymarket Bot, Crypto Bot & Quant Lab."""

from __future__ import annotations

import base64
import math
import time
from pathlib import Path

from fastapi.testclient import TestClient

from jervis_os.bots.base import BotLabStore
from jervis_os.bots.polymarket_autobot import PolymarketAutoBot, classify_wallet_behavior
from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.lab.kronos_cone import (
    compute_opentape_analog_outlook,
    evaluate_opentape_six_strategies,
    score_probabilistic_forecasts,
    simulate_kronos_cone,
)
from jervis_os.lab.prediction_math import (
    PolymarketLatencyMonitor,
    barrier_touch_probability,
    build_clob_l2_hmac_signature,
    compute_book_vwap_entry,
    decimal_binary_ev,
    filter_ws_price_change_frame,
    polymarket_tick_size,
    validate_polymarket_order_params,
)
from jervis_os.lab.research_exam import (
    ResearchFocusBandit,
    compute_leave_best_chunk_out_tstat,
    compute_moving_luck_bar,
    effective_sample_size,
    evaluate_challenger_vs_champion,
    token_adjusted_breakeven_hit_rate,
    verify_quote_and_score,
)
from jervis_os.risk.wall import DeterministicWall
from jervis_os.terminal.polymarket_desk import PolymarketQuantDesk
from jervis_os.terminal.prediction_markets import PredictionMarketsFeed
from jervis_os.terminal.pro_indicators import compute_lrl_ifvg
from jervis_os.web.server import create_app


def _make_bars(n: int = 180, start_px: float = 50_000.0, drift: float = 0.002) -> list[dict[str, float]]:
    bars: list[dict[str, float]] = []
    px = start_px
    base_ts = 1_735_689_600.0
    for i in range(n):
        cyc = 0.012 * math.sin(i * 0.31) + drift
        o = px
        c = max(1.0, px * (1.0 + cyc))
        hi = max(o, c) * 1.009
        lo = min(o, c) * 0.991
        bars.append(
            {
                "ts": base_ts + i * 86400.0,
                "open": o,
                "high": hi,
                "low": lo,
                "close": c,
                "volume": 1000.0 + (i % 7) * 250.0,
            }
        )
        px = c
    return bars


def test_kronos_cone_and_opentape_engines() -> None:
    bars = _make_bars(160, drift=0.003)
    cone = simulate_kronos_cone(bars, horizon=24, n_paths=100, seed=7)
    assert cone["available"] is True
    assert cone["n_paths"] == 100
    assert cone["regime"] in {"VOLATILE", "TRENDING_UP", "TRENDING_DOWN", "CHOPPY"}
    assert len(cone["cone"]) == 24
    assert cone["blind_packet"]["base_index"] == 100.0
    assert len(cone["blind_packet"]["rebased_candles"]) == 20
    assert cone["best_bracket"]["side"] in {"LONG", "SHORT"}

    sc = score_probabilistic_forecasts(
        [
            {"p_up": 0.70, "p10": 95.0, "p50": 102.0, "p90": 110.0, "actual_return": 0.03, "actual_close": 103.0},
            {"p_up": 0.30, "p10": 90.0, "p50": 97.0, "p90": 103.0, "actual_return": -0.02, "actual_close": 98.0},
        ]
    )
    assert sc["count"] == 2
    assert sc["hit_rate_pct"] == 100.0
    assert sc["coverage_80_pct"] == 100.0

    closes = [b["close"] for b in bars]
    analog = compute_opentape_analog_outlook(closes, symbol="BTCUSDT")
    assert analog["available"] is True
    assert len(analog["horizons"]) >= 2

    six = evaluate_opentape_six_strategies(bars, symbol="BTCUSDT")
    assert six["available"] is True
    assert six["total_strategies"] == 6


def test_polymarket_production_clob_guardrails_and_lag_kill_switch() -> None:
    # 1. Decimal L2 depth VWAP walks multiple ask levels
    asks = [(0.52, 50.0), (0.54, 100.0), (0.58, 200.0)]
    vwap = compute_book_vwap_entry(asks, stake_usd=50.0)
    assert vwap["fillable"] is True
    assert vwap["levels_consumed"] == 2
    assert vwap["vwap_price"] > 0.52

    ev = decimal_binary_ev(0.62, vwap["vwap_price"], fee_per_share=0.0, min_ev=0.01)
    assert ev["passed"] is True
    assert ev["ev_per_share"] > 0.05

    # 2. Barrier touch probability (far-OTM Tail-No)
    touch = barrier_touch_probability(spot=88_000.0, barrier=118_000.0, ann_vol=0.60, days_left=5.0, student_t_df=5.0)
    assert touch["z_score"] > 2.5
    assert touch["fair_no_price"] > 0.95

    # 3. 22-item CLOB API validation rules
    assert polymarket_tick_size(0.97) == 0.001
    assert polymarket_tick_size(0.50) == 0.01

    bad_cross = validate_polymarket_order_params(
        token_id="tok_1",
        side="BUY",
        price=0.55,
        shares=20.0,
        order_type="GTC",
        post_only=True,
        best_ask=0.54,
    )
    assert bad_cross["valid"] is False
    assert any("POST_ONLY_CROSSES_ASK" in v for v in bad_cross["violations"])

    bad_gtd = validate_polymarket_order_params(
        token_id="tok_1",
        side="BUY",
        price=0.50,
        shares=20.0,
        order_type="GTD",
        post_only=True,
        expiration_ts=int(time.time()) + 30,
    )
    assert bad_gtd["valid"] is False
    assert any("GTD_EXPIRATION_TOO_SOON" in v for v in bad_gtd["violations"])

    good_order = validate_polymarket_order_params(
        token_id="tok_1",
        side="BUY",
        price=0.50,
        shares=25.129,
        order_type="GTC",
        post_only=True,
        best_ask=0.52,
    )
    assert good_order["valid"] is True
    assert good_order["normalized"]["shares"] == 25.12
    assert good_order["normalized"]["order_fingerprint"].startswith("0x")

    # 4. Mirrored WS price_change filter & URL-safe base64 HMAC-SHA256 excluding query string
    filtered = filter_ws_price_change_frame(
        {"price_changes": [{"asset_id": "yes_1", "price": "0.60"}, {"asset_id": "no_1", "price": "0.40"}]},
        tracked_asset_ids={"yes_1"},
    )
    assert len(filtered) == 1 and filtered[0]["asset_id"] == "yes_1"

    sec_b64 = base64.urlsafe_b64encode(b"test-secret-key-32bytes-padding!").decode("utf-8")
    sig_no_q = build_clob_l2_hmac_signature(secret_b64=sec_b64, timestamp="1700000000", method="GET", request_path="/data/orders")
    sig_with_q = build_clob_l2_hmac_signature(secret_b64=sec_b64, timestamp="1700000000", method="GET", request_path="/data/orders?limit=50")
    assert sig_no_q == sig_with_q and sig_no_q.endswith("=")

    # 5. Worst-case WS burst lag monitor (>100ms kill-switch)
    mon = PolymarketLatencyMonitor(max_lag_ms=100.0)
    now_ms = time.time() * 1000.0
    st1 = mon.record_frame(exchange_ts_ms=now_ms - 12.0, local_rx_ms=now_ms)
    assert st1["kill_switch_active"] is False
    st2 = mon.record_frame(exchange_ts_ms=now_ms - 285.0, local_rx_ms=now_ms)
    assert st2["kill_switch_active"] is True
    assert st2["burst_frames_over_100ms"] == 1


def test_opus_nightdesk_gates_and_wall_guards(tmp_path: Path) -> None:
    bars = compute_moving_luck_bar(1000)
    assert bars["required_t_stat"] >= 3.2

    lbo = compute_leave_best_chunk_out_tstat([0.012, 0.008] * 40)
    assert lbo["lookahead_warning"] is True  # unrealistically huge t > 8 flagged

    challenger = [0.008, 0.004, 0.006, 0.005, -0.002, 0.007, 0.005, 0.004, 0.006, 0.005, 0.004, 0.006] * 6
    champion = [0.001, -0.001, 0.002, 0.000, -0.002, 0.001, 0.000, 0.001, 0.000, 0.001, -0.001, 0.001] * 6
    promo = evaluate_challenger_vs_champion(challenger_returns=challenger, champion_returns=champion, total_trials=10)
    assert promo["promote"] is True

    bandit = ResearchFocusBandit(tmp_path / "bandit.json")
    bandit.record_outcome("entries", won=True)
    pick = bandit.select_next_focus(seed=3)
    assert pick["chosen_focus"] in ResearchFocusBandit.ARMS

    # @kocer_eth AI signal hygiene
    qv_ok = verify_quote_and_score(source_text="Revenue beat estimates by 14% YoY.", verbatim_quote="beat estimates by 14%", score=1.5, relevance=0.9, novelty=0.8)
    qv_bad = verify_quote_and_score(source_text="Revenue beat estimates by 14% YoY.", verbatim_quote="hallucinated quote", score=1.5, relevance=0.9, novelty=0.8)
    assert qv_ok["quote_verified"] is True and qv_ok["signal"] > 1.0
    assert qv_bad["quote_verified"] is False and qv_bad["signal"] == 0.0
    assert effective_sample_size(10, 0.7) < 2.0
    be = token_adjusted_breakeven_hit_rate(win_pct=1.0, loss_pct=1.0, trade_cost_pct=0.10, token_cost_usd=2.0, position_notional_usd=10_000.0)
    assert be["breakeven_hit_rate_pct"] > 55.0

    # DeterministicWall stepped DD brake + fat-finger guard + MT5 insulation
    wall = DeterministicWall(tmp_path / "wall")
    assert wall.drawdown_brake_scalar(3.0) == 1.0
    assert wall.drawdown_brake_scalar(7.0) == 0.5
    assert wall.drawdown_brake_scalar(12.0) == 0.25
    assert wall.drawdown_brake_scalar(16.0) == 0.0

    fat = wall.check_order(symbol="BTCUSDT", requested_risk_pct=3.5, normal_risk_pct=1.0)
    assert fat["allowed"] is False and any("FAT_FINGER" in v for v in fat["violations"])
    mt5_safe = wall.check_order(symbol="EURUSD", requested_risk_pct=5.0, normal_risk_pct=0.5, is_legacy_mt5_ea=True)
    assert mt5_safe["allowed"] is True and mt5_safe["enforced"] is False


def test_polymarket_wallet_archetypes_and_lag_pause(tmp_path: Path) -> None:
    split_mm = classify_wallet_behavior(
        pnl_usd=78_000.0,
        volume_usd=12_000_000.0,
        activities=[{"type": "SPLIT"}, {"type": "SPLIT"}, {"type": "TRADE"}, {"type": "TRADE"}],
        trades=[{"side": "SELL", "price": 0.52}, {"side": "SELL", "price": 0.49}, {"side": "BUY", "price": 0.02}],
    )
    assert split_mm["archetype"] == "SPLIT_INVENTORY_MM" and split_mm["copy_eligible"] is False

    sports_mm = classify_wallet_behavior(
        pnl_usd=14_000_000.0,
        volume_usd=1_600_000_000.0,
        activities=[{"type": "TRADE"}],
        trades=[
            {"side": "BUY", "price": 0.50, "title": "Arsenal vs Chelsea EPL"},
            {"side": "BUY", "price": 0.50, "title": "Chiefs vs Bills NFL Spread"},
            {"side": "BUY", "price": 0.50, "title": "Lakers vs Celtics NBA O/U"},
        ],
    )
    assert sports_mm["archetype"] == "HIGH_VELOCITY_SPORTS_MM" and sports_mm["copy_eligible"] is False

    tail_no = classify_wallet_behavior(
        pnl_usd=39_000.0,
        volume_usd=2_000_000.0,
        activities=[{"type": "REDEEM"}, {"type": "TRADE"}],
        trades=[
            {"side": "BUY", "outcome": "No", "price": 0.97, "title": "Will BTC reach 120k?"},
            {"side": "BUY", "outcome": "No", "price": 0.98, "title": "Will ETH reach 5k?"},
            {"side": "BUY", "outcome": "No", "price": 0.96, "title": "Will BTC dip to 50k?"},
        ],
    )
    assert tail_no["archetype"] == "TAIL_NO_HARVESTER" and tail_no["copy_eligible"] is False

    # Verify burst-lag kill-switch pauses new PolymarketAutoBot entries
    store = BotLabStore(tmp_path / "lab.db")
    wall = DeterministicWall(tmp_path / "wall")
    desk = PolymarketQuantDesk(tmp_path / "pm.db", allow_network=False, max_ws_lag_ms=100.0)
    feed = PredictionMarketsFeed(allow_network=False)
    bot = PolymarketAutoBot(store=store, wall=wall, poly_desk=desk, markets_feed=feed, allow_network=False)

    now_ms = time.time() * 1000.0
    desk.record_ws_frame(exchange_ts_ms=now_ms - 450.0, local_rx_ms=now_ms)
    cycle = bot.run_once()
    assert cycle["paused_by_lag_kill_switch"] is True
    assert cycle["opened_count"] == 0


def test_bloomberg_suite_terminal_commands_and_bots_lab_api(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    sup.market_hub.allow_network = False
    sup.news_wire.allow_network = False
    sup.terminal.predictions.allow_network = False

    app = create_app(sup, start_background_loop=False)
    client = TestClient(app)

    # 1. Verify all new Bloomberg Pro Suite <GO> commands
    commands = [
        "MON",
        "MON CRYPTO",
        "BTCUSDT BOOK",
        "BTCUSDT VAP",
        "BTCUSDT HVT",
        "ETHUSDT BETA BTCUSDT",
        "BTCUSDT SEAG",
        "BTCUSDT CALC",
        "SPY OVOL",
        "OPENTAPE",
        "PIT",
        "PROP",
        "VCP",
        "NAS100 LRL",
        "BTCUSDT CONE",
        "BTCUSDT ANALOG",
        "PLAYBOOK",
        "LAYOUT 6",
        "LAYOUT 7",
    ]
    for cmd in commands:
        r = client.post("/api/terminal/command", json={"command": cmd})
        assert r.status_code == 200, f"Command {cmd} failed: {r.text}"
        body = r.json()
        assert body["ok"] is True

    # 2. Verify REST suite endpoints
    for url in (
        "/api/terminal/suite/mon?sector=ALL",
        "/api/terminal/suite/book/BTCUSDT",
        "/api/terminal/suite/vap/BTCUSDT",
        "/api/terminal/suite/hvt/BTCUSDT",
        "/api/terminal/suite/beta/ETHUSDT",
        "/api/terminal/suite/seag/BTCUSDT",
        "/api/terminal/suite/calc?symbol=BTCUSDT&annual_borrow_pct=365&token_cost_usd=2",
        "/api/terminal/suite/ovol/SPY",
        "/api/terminal/suite/opentape",
        "/api/terminal/suite/pit",
        "/api/terminal/suite/prop?n_sims=400",
        "/api/terminal/suite/vcp",
        "/api/terminal/suite/playbook",
        "/api/terminal/suite/cone/BTCUSDT",
        "/api/terminal/suite/analog/BTCUSDT",
        "/api/quant-os/indicators/lrl-ifvg?symbol=NAS100",
        "/api/quant-os/research/luck-bar?trials=500",
        "/api/quant-os/research/focus-bandit",
    ):
        r = client.get(url)
        assert r.status_code == 200 and r.json()["ok"] is True, f"GET {url} failed: {r.text}"

    # 3. Verify Bots Lab bugfixes (reset cycle_count == 0, config persistence, risk_per_trade_pct) & new endpoints
    r_run = client.post("/api/bots-lab/bot/polymarket_autobot/run-once")
    assert r_run.status_code == 200 and r_run.json()["bot"]["cycle_count"] == 1

    r_reset = client.post("/api/bots-lab/bot/polymarket_autobot/reset")
    assert r_reset.status_code == 200 and r_reset.json()["bot"]["cycle_count"] == 0

    r_patch = client.patch("/api/bots-lab/crypto-majors/config", json={"risk_per_trade_pct": 1.5, "enable_kronos_vol_brake": True})
    assert r_patch.status_code == 200
    assert r_patch.json()["crypto_majors_config"]["risk_per_trade_pct"] == 1.5

    r_pm_patch = client.patch("/api/bots-lab/polymarket/config", json={"max_ws_lag_ms": 120.0})
    assert r_pm_patch.status_code == 200 and r_pm_patch.json()["polymarket_config"]["max_ws_lag_ms"] == 120.0

    for url in (
        "/api/bots-lab/polymarket/split-trim",
        "/api/bots-lab/polymarket/tail-no",
        "/api/bots-lab/polymarket/latency",
        "/api/bots-lab/crypto-majors/cone/BTC",
        "/api/bots-lab/crypto-majors/opentape/BTC",
    ):
        r = client.get(url)
        assert r.status_code == 200 and r.json()["ok"] is True, f"GET {url} failed"

    r_val = client.post(
        "/api/bots-lab/polymarket/validate-order",
        json={"token_id": "tok_abc", "side": "BUY", "price": 0.50, "shares": 20.0, "order_type": "GTC", "post_only": True, "best_ask": 0.52},
    )
    assert r_val.status_code == 200 and r_val.json()["valid"] is True

    # 4. Verify LRL + iFVG standalone function
    lrl = compute_lrl_ifvg(_make_bars(80), symbol="NAS100")
    assert lrl["available"] is True and len(lrl["condition_dashboard"]) == 5


def test_framexin_pinets_confluence_coach_autopsy_and_six_kill_switches(tmp_path: Path) -> None:
    from jervis_os.lab.research_exam import run_coach_trade_autopsy, sharpe_losing_year_probability
    from jervis_os.terminal.pro_indicators import evaluate_closed_candle_confluence

    # 1. Strong bullish closed-candle breakout -> high 5-factor score (>=70) & LONG bracket
    bars = _make_bars(90, drift=0.004)
    # Construct a decisive closed bullish engulfing + volume surge + BOS bar at index -2 (since _closed_bars drops last forming bar)
    prev_h = max(b["high"] for b in bars[-15:-2])
    bars[-3]["open"] = prev_h - 0.1
    bars[-3]["close"] = prev_h - 0.6
    bars[-2]["open"] = prev_h - 0.7
    bars[-2]["low"] = prev_h - 0.8
    bars[-2]["high"] = prev_h + 2.6
    bars[-2]["close"] = prev_h + 2.4
    bars[-2]["volume"] = 9000.0
    ev = evaluate_closed_candle_confluence(bars, symbol="SOLUSDT", timeframe="M15")
    assert ev["available"] is True
    assert ev["signal"] == "LONG"
    assert ev["confluence_score"] >= 70
    assert ev["trade_plan"]["stop_loss_1r"] < ev["trade_plan"]["entry"] < ev["trade_plan"]["t1_be_trail"] < ev["trade_plan"]["t2_runner"]
    assert ev["candle_json_packet"]["bar_closed"] is True
    assert "ta.ema(close, 9)" in ev["pinets_script"]

    # 2. 6-Trigger Kill Switches + Stoikov Microprice Token-Bucket Gate
    wall = DeterministicWall(tmp_path / "wall_ks")
    clean_ks = wall.evaluate_six_kill_switches(drawdown_pct=2.0, loss_today_pct=0.5, slippage_gap_pct=0.02, minutes_since_data=1.0)
    assert clean_ks["should_flatten_all"] is False and clean_ks["tripped_count"] == 0

    tripped_ks = wall.evaluate_six_kill_switches(drawdown_pct=15.5, slippage_gap_pct=0.14, errors_last_hour=3)
    assert tripped_ks["should_flatten_all"] is True and tripped_ks["tripped_count"] == 3
    assert set(tripped_ks["tripped_ids"]) == {"DRAWDOWN_15PCT", "SLIPPAGE_DRIFT_10BPS", "ORDER_ERRORS_3HR"}

    gate_ok = wall.token_bucket_microprice_gate(bid_px=100.00, ask_px=100.10, bid_sz=9.0, ask_sz=1.0, normal_spread_bps=5.0, tokens_available=2.0)
    assert gate_ok["verdict"] == "SEND" and abs(gate_ok["microprice"] - 100.09) < 1e-4
    gate_wide = wall.token_bucket_microprice_gate(bid_px=100.00, ask_px=101.00, bid_sz=5.0, ask_sz=5.0, normal_spread_bps=5.0)
    assert gate_wide["verdict"] == "SPREAD_TOO_WIDE"

    # 3. Coach Nightly Trade Autopsy + 3-win skill graduation + Sharpe losing-year odds
    assert abs(sharpe_losing_year_probability(1.0) - 15.87) < 0.1
    assert abs(sharpe_losing_year_probability(2.0) - 2.28) < 0.1
    lessons_file = tmp_path / "coach_lessons.json"
    sample_trades = [
        {"realized_pnl_usd": 45.0, "expected_fill_price": 100.0, "entry_price": 100.02, "exit_reason": "TAKE_PROFIT"},
        {"realized_pnl_usd": -15.0, "expected_fill_price": 100.0, "entry_price": 100.03, "exit_reason": "STOP_LOSS"},
        {"realized_pnl_usd": 60.0, "expected_fill_price": 100.0, "entry_price": 100.02, "exit_reason": "TAKE_PROFIT"},
    ]
    for _ in range(3):
        aut = run_coach_trade_autopsy(sample_trades, lessons_path=lessons_file)
    assert aut["trades_analyzed"] == 3 and aut["slippage_kill_switch_tripped"] is False
    assert len(aut["graduated_skills"]) >= 1

    # 4. End-to-end API & <GO> command verification (PINE, SCAN6, AUTOPSY, KILLSW, CALC 4-tolls)
    cfg = SystemConfig(
        data_dir=tmp_path / "data_fx",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    sup.market_hub.allow_network = False
    sup.news_wire.allow_network = False
    sup.terminal.predictions.allow_network = False
    app = create_app(sup, start_background_loop=False)
    client = TestClient(app)

    for cmd in ("PINE", "SCAN6", "BTCUSDT PINE", "AUTOPSY", "KILLSW"):
        r = client.post("/api/terminal/command", json={"command": cmd})
        assert r.status_code == 200 and r.json()["ok"] is True, f"Command {cmd} failed: {r.text}"

    r_pine = client.get("/api/terminal/suite/pine?timeframe=M15")
    assert r_pine.status_code == 200 and r_pine.json()["pairs_scanned"] == 6
    assert any(s["symbol"] == "SUIUSDT" for s in r_pine.json()["setups"])

    r_calc = client.get("/api/terminal/suite/calc?symbol=BTCUSDT")
    assert r_calc.status_code == 200 and "market_impact_tolls" in r_calc.json()
    assert r_calc.json()["market_impact_tolls"]["total_four_tolls_pct"] > 0.0

    for url in (
        "/api/quant-os/wall/kill-switches",
        "/api/quant-os/research/autopsy",
        "/api/bots-lab/crypto-majors/pine-scan",
    ):
        r = client.get(url)
        assert r.status_code == 200 and r.json()["ok"] is True, f"GET {url} failed: {r.text}"

