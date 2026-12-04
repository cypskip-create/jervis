"""Phase 4 tests: Monte Carlo, Walk-Forward WFE, Promotion Pipeline, Prop-Firm Rules & Crypto/Equities Adapters."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from jervis_os.accounts.manager import (
    AccountManager,
    AccountProfile,
    AccountType,
    PropDrawdownType,
    PropFirmRules,
)
from jervis_os.config import SystemConfig
from jervis_os.domain.instruments import default_instrument_registry
from jervis_os.domain.models import (
    AccountState,
    AssetClass,
    BridgeIsolationMode,
    Direction,
    OrderIntent,
    VenueMode,
)
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.intelligence.drift import TradeOutcome
from jervis_os.lab.monte_carlo import MonteCarloConfig, MonteCarloSimulator
from jervis_os.lab.promotion import PromotionStage, evaluate_promotion
from jervis_os.lab.walk_forward import WalkForwardValidator
from jervis_os.venues.crypto_adapter import BinanceCryptoAdapter
from jervis_os.venues.equities_adapter import AlpacaEquitiesAdapter
from jervis_os.web.server import create_app


def test_monte_carlo_percentiles_and_safe_risk_sizing() -> None:
    sim = MonteCarloSimulator()
    good_edge = [2.2, -1.0, 1.8, -0.8, 2.5, -1.0, 1.5, 1.2, -1.0, 2.0] * 3

    res = sim.simulate(
        good_edge,
        bot_id="forex_core",
        config=MonteCarloConfig(
            initial_balance=100_000.0,
            risk_per_trade_pct=0.50,
            num_simulations=400,
            horizon_trades=100,
            method="bootstrap",
            max_dd_limit_pct=8.0,
            profit_target_pct=8.0,
            seed=42,
        ),
    )
    assert res.terminal_equity_p5 <= res.terminal_equity_p50 <= res.terminal_equity_p95
    assert res.max_dd_pct_p50 <= res.max_dd_pct_p95 <= res.max_dd_pct_p99
    assert res.terminal_equity_p50 > 100_000.0
    assert res.prob_hit_target_before_dd_pct > 50.0
    assert 0.10 <= res.recommended_safe_risk_pct <= 2.00

    # Permutation mode runs deterministically too
    res_perm = sim.simulate(
        good_edge,
        bot_id="forex_core",
        config=MonteCarloConfig(num_simulations=200, horizon_trades=60, method="permutation"),
    )
    assert res_perm.sample_trades == len(good_edge)
    assert res_perm.max_dd_pct_p95 >= res_perm.max_dd_pct_p50


def test_walk_forward_efficiency_robust_vs_overfit() -> None:
    wf = WalkForwardValidator()

    # Consistently profitable IS and OOS across folds -> ROBUST (WFE >= 70%)
    robust_series = [1.8, -0.9, 1.6, 1.4, -1.0, 1.5, 1.7, -0.8, 1.9, 1.3] * 4
    rep_ok = wf.evaluate(robust_series, bot_id="forex_core", num_folds=4)
    assert rep_ok.verdict == "ROBUST"
    assert rep_ok.wfe_pct >= 70.0
    assert len(rep_ok.folds) == 4

    # Curve-fit pattern: strong IS first 70% of each fold, terrible OOS last 30% -> OVERFIT_RISK
    overfit_series: list[float] = []
    for _ in range(4):
        overfit_series.extend([2.0, 1.8, 1.5, 2.2, 1.6, 1.4, 1.7, -1.0, -1.0, -1.0])
    rep_bad = wf.evaluate(overfit_series, bot_id="bad_bot", num_folds=4)
    assert rep_bad.verdict == "OVERFIT_RISK"
    assert rep_bad.wfe_pct < 50.0


def test_promotion_pipeline_gates() -> None:
    sim = MonteCarloSimulator()
    wf = WalkForwardValidator()
    series = [2.0, -0.8, 1.8, 1.2, -0.9, 1.9, 1.4, -0.7, 2.1, 1.5] * 4

    mc = sim.simulate(series, bot_id="forex_core", config=MonteCarloConfig(num_simulations=250))
    wfr = wf.evaluate(series, bot_id="forex_core", num_folds=4)

    # All gates pass -> eligible to graduate SHADOW -> MICRO_LIVE
    ok_promo = evaluate_promotion(
        bot_id="forex_core",
        current_stage=PromotionStage.SHADOW,
        monte_carlo=mc,
        walk_forward=wfr,
        rolling_expectancy_r=0.85,
        rolling_profit_factor=2.6,
        shadow_demoted=False,
        max_dd_limit_pct=8.0,
    )
    assert ok_promo.eligible_for_promotion is True
    assert ok_promo.next_stage is PromotionStage.MICRO_LIVE

    # Shadow-demoted bot is blocked from graduating!
    blocked = evaluate_promotion(
        bot_id="forex_core",
        current_stage=PromotionStage.SHADOW,
        monte_carlo=mc,
        walk_forward=wfr,
        rolling_expectancy_r=0.85,
        rolling_profit_factor=2.6,
        shadow_demoted=True,
        max_dd_limit_pct=8.0,
    )
    assert blocked.eligible_for_promotion is False


def test_prop_firm_compliance_trailing_dd_and_consistency_rule() -> None:
    mgr = AccountManager()
    prof = AccountProfile(
        account_id="prop_test",
        display_name="Prop $100k",
        account_type=AccountType.PROP_CHALLENGE,
        initial_balance=100_000.0,
        prop_rules=PropFirmRules(
            daily_loss_limit_pct=4.5,
            max_drawdown_pct=8.0,
            drawdown_type=PropDrawdownType.INTRADAY_TRAILING,
            profit_target_pct=8.0,
            min_trading_days=5,
            consistency_rule_enabled=True,
            max_best_day_share_pct=30.0,
        ),
        daily_realized_history={
            "2026-12-01": 4000.0,  # 80% of total 5000 profit -> violates 30% consistency rule!
            "2026-12-02": 500.0,
            "2026-12-03": 500.0,
        },
    )
    live = AccountState(
        account_id="prop_test",
        venue="mt5_primary",
        balance=105_000.0,
        equity=105_000.0,
        peak_equity=106_000.0,
        day_start_balance=104_500.0,
    )
    rep = mgr.evaluate_compliance(prof, live)
    assert rep.compliant is True
    assert rep.consistency_ok is False
    assert rep.best_day_share_pct == 80.0
    assert rep.trading_days_completed == 3
    assert rep.hard_floor_equity == 106_000.0 * 0.92


def test_binance_and_alpaca_adapters_read_only_and_parsing() -> None:
    reg = default_instrument_registry()

    def _fake_binance(
        method: str,
        url: str,
        headers: dict[str, str],
        params: dict[str, Any] | None,
        _timeout: float,
    ) -> tuple[bool, Any]:
        if url.endswith("/api/v3/ticker/bookTicker"):
            return True, {"symbol": "BTCUSDT", "bidPrice": "94200.00", "askPrice": "94205.00"}
        if url.endswith("/api/v3/account"):
            assert "X-MBX-APIKEY" in headers
            assert params and "signature" in params
            return True, {
                "canTrade": True,
                "balances": [
                    {"asset": "USDT", "free": "24000.0", "locked": "1000.0"},
                    {"asset": "BTC", "free": "0.10", "locked": "0.0"},
                ],
            }
        return False, "unexpected"

    binance = BinanceCryptoAdapter(
        registry=reg,
        api_key="test_k",
        api_secret="test_s",
        armed=False,
        http_request=_fake_binance,
    )
    assert binance.is_armed is False
    b_acct = binance.get_account_state()
    assert b_acct.connected is True and b_acct.balance == 25_000.0
    bid, ask = binance.get_quote("BTCUSDT")
    assert bid == 94_200.0 and ask == 94_205.0
    b_pos = binance.list_positions()
    assert len(b_pos) == 1 and b_pos[0].canonical_symbol == "BTCUSDT"

    # Unarmed Binance refuses live order
    b_exec = binance.execute_market_order(
        OrderIntent(
            client_order_id="c1",
            bot_id="crypto_desk",
            venue="crypto_binance",
            canonical_symbol="BTCUSDT",
            asset_class=AssetClass.CRYPTO_SPOT,
            direction=Direction.BUY,
            entry_price=94_205.0,
            stop_loss=93_000.0,
            take_profit=97_000.0,
            requested_risk_pct=0.5,
        ),
        0.05,
    )
    assert b_exec.ok is False and "READ-ONLY" in b_exec.message

    def _fake_alpaca(
        method: str,
        url: str,
        headers: dict[str, str],
        _body: dict[str, Any] | None,
        _timeout: float,
    ) -> tuple[bool, Any]:
        assert headers["APCA-API-KEY-ID"] == "alp_k"
        if url.endswith("/v2/account"):
            return True, {
                "account_number": "PA12345",
                "equity": "51200.00",
                "last_equity": "50000.00",
                "cash": "41200.00",
                "buying_power": "82400.00",
                "trading_blocked": False,
            }
        if url.endswith("/v2/positions"):
            return True, [
                {
                    "symbol": "NVDA",
                    "qty": "50",
                    "side": "long",
                    "avg_entry_price": "140.00",
                    "current_price": "144.00",
                    "unrealized_pl": "200.00",
                    "market_value": "7200.00",
                }
            ]
        return False, "unexpected"

    alpaca = AlpacaEquitiesAdapter(
        registry=reg,
        api_key="alp_k",
        api_secret="alp_s",
        armed=False,
        http_request=_fake_alpaca,
    )
    assert alpaca.is_armed is False
    a_acct = alpaca.get_account_state()
    assert a_acct.connected is True and a_acct.equity == 51_200.0
    a_pos = alpaca.list_positions()
    assert (
        len(a_pos) == 1 and a_pos[0].canonical_symbol == "NVDA" and a_pos[0].unrealized_pnl == 200.0
    )


def test_phase4_lab_and_accounts_api_e2e(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "p4_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    # Add enough positive-edge trades on forex_core so it can legitimately graduate SHADOW -> MICRO_LIVE
    for r in [2.0, -0.8, 1.8, 1.4, -0.9, 1.9, 1.5, -0.7] * 3:
        sup.record_trade_outcome(
            TradeOutcome.create(
                bot_id="forex_core",
                canonical_symbol="EURUSD",
                engine="h1_donchian",
                r_multiple=r,
                net_pnl_usd=r * 500.0,
            ),
            step_after=False,
        )
    sup.step(advance_sim=False)
    app = create_app(sup, start_background_loop=False)

    with TestClient(app) as client:
        # 1. Run Validation Lab
        r_lab = client.post(
            "/api/lab/run",
            json={"bot_id": "forex_core", "risk_per_trade_pct": 0.5, "num_simulations": 300},
        )
        assert r_lab.status_code == 200
        rep = r_lab.json()["report"]
        assert rep["walk_forward"]["verdict"] == "ROBUST"
        assert rep["promotion"]["eligible_for_promotion"] is True

        # 2. Graduate forex_core from SHADOW -> MICRO_LIVE
        r_grad = client.post("/api/lab/bots/forex_core/graduate", json={"force": False})
        assert r_grad.status_code == 200
        assert r_grad.json()["previous_stage"] == "SHADOW"
        assert r_grad.json()["new_stage"] == "MICRO_LIVE"

        # 3. Multi-Account & Prop-Firm API
        r_accts = client.get("/api/accounts").json()
        assert r_accts["ok"] is True
        assert len(r_accts["accounts"]) >= 4

        r_new = client.post(
            "/api/accounts",
            json={
                "account_id": "ftmo_200k",
                "display_name": "FTMO $200k Challenge",
                "account_type": "PROP_CHALLENGE",
                "initial_balance": 200_000.0,
                "daily_loss_limit_pct": 5.0,
                "max_drawdown_pct": 10.0,
                "max_best_day_share_pct": 30.0,
            },
        )
        assert r_new.status_code == 200

        r_pnl = client.post(
            "/api/accounts/ftmo_200k/daily-pnl",
            json={"date": "2026-12-04", "pnl_usd": 3500.0},
        )
        assert r_pnl.status_code == 200
        assert r_pnl.json()["compliance"]["trading_days_completed"] == 1
