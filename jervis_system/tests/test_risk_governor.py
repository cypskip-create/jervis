"""Adversarial & edge-case tests for the Portfolio Risk Governor and Drawdown Throttler."""

from __future__ import annotations

import pytest
from jervis_os.config import RiskPolicyConfig, default_bot_fleet
from jervis_os.domain.instruments import default_instrument_registry
from jervis_os.domain.models import (
    AccountState,
    AssetClass,
    Direction,
    DrawdownMode,
    OrderIntent,
    Position,
    RiskDecisionAction,
    SystemMode,
)
from jervis_os.risk.governor import PortfolioRiskGovernor
from jervis_os.risk.throttle import DrawdownThrottler


def _acct(
    *,
    equity: float = 100_000.0,
    balance: float = 100_000.0,
    daily_realized: float = 0.0,
    weekly_realized: float = 0.0,
    peak: float = 100_000.0,
) -> AccountState:
    return AccountState(
        account_id="TEST-1",
        venue="mt5_primary",
        balance=balance,
        equity=equity,
        floating_pnl=equity - balance,
        daily_realized_pnl=daily_realized,
        weekly_realized_pnl=weekly_realized,
        day_start_balance=100_000.0,
        week_start_balance=100_000.0,
        peak_equity=peak,
    )


def _intent(
    *,
    bot_id: str = "forex_core",
    symbol: str = "EURUSD",
    direction: Direction = Direction.BUY,
    entry: float = 1.0850,
    sl: float = 1.0820,
    tp: float = 1.0925,
    risk_pct: float = 0.50,
    bid: float = 1.0849,
    ask: float = 1.0850,
    engine: str = "h1_donchian",
) -> OrderIntent:
    return OrderIntent(
        client_order_id="ord_test_1",
        bot_id=bot_id,
        venue="mt5_primary",
        canonical_symbol=symbol,
        asset_class=AssetClass.FOREX if symbol != "XAUUSD" else AssetClass.METALS,
        direction=direction,
        entry_price=entry,
        stop_loss=sl,
        take_profit=tp,
        requested_risk_pct=risk_pct,
        current_bid=bid,
        current_ask=ask,
        engine_name=engine,
    )


def test_drawdown_throttler_hysteresis_and_prop_mode() -> None:
    policy = RiskPolicyConfig(max_drawdown_pct=8.0, throttle_hysteresis_pct=0.50)
    throttler = DrawdownThrottler(initial_peak_equity=100_000.0)

    # Normal at 0% DD -> 1.00x
    s0 = throttler.evaluate(_acct(equity=100_000.0), policy)
    assert s0.multiplier == 1.00
    assert s0.tier_label == "NORMAL"

    # Drop to 2.2% DD -> immediate step-down to 0.75x CAUTION
    s1 = throttler.evaluate(_acct(equity=97_800.0, balance=97_800.0), policy)
    assert s1.multiplier == 0.75
    assert s1.tier_label == "CAUTION"

    # Slight bounce to 1.8% DD (above 2.0 - 0.5 = 1.5% hysteresis release) -> stays at 0.75x!
    s2 = throttler.evaluate(_acct(equity=98_200.0, balance=98_200.0), policy)
    assert s2.multiplier == 0.75

    # Recover to 1.4% DD (<= 1.5% release threshold) -> steps back up to 1.00x!
    s3 = throttler.evaluate(_acct(equity=98_600.0, balance=98_600.0), policy)
    assert s3.multiplier == 1.00

    # Deep drawdown to 8.1% -> HALTED_DD hard breach
    s4 = throttler.evaluate(_acct(equity=91_900.0, balance=91_900.0), policy)
    assert s4.hard_breached is True
    assert s4.multiplier == 0.0

    # Trailing Prop mode raises peak equity on unrealized profit
    prop_policy = RiskPolicyConfig(max_drawdown_pct=6.0, drawdown_mode=DrawdownMode.TRAILING_PROP)
    prop_throttler = DrawdownThrottler(initial_peak_equity=100_000.0)
    p1 = prop_throttler.evaluate(_acct(equity=105_000.0, balance=100_000.0), prop_policy)
    assert p1.peak_equity == pytest.approx(105_000.0)
    assert p1.trailing_floor_equity == pytest.approx(105_000.0 * 0.94)


def test_governor_system_mode_and_mandatory_collars() -> None:
    reg = default_instrument_registry()
    policy = RiskPolicyConfig()
    gov = PortfolioRiskGovernor(registry=reg, policy=policy)
    bots = default_bot_fleet()

    # Paused mode blocks all orders
    v_paused = gov.evaluate_order(
        _intent(),
        system_mode=SystemMode.PAUSED,
        account=_acct(),
        positions=[],
        bot_config=bots["forex_core"],
    )
    assert not v_paused.allowed
    assert v_paused.failed_rules[0].rule_id == "SYSTEM_MODE_GATE"

    # Missing stop loss rejected
    v_no_sl = gov.evaluate_order(
        _intent(sl=0.0),
        system_mode=SystemMode.RUNNING,
        account=_acct(),
        positions=[],
        bot_config=bots["forex_core"],
    )
    assert not v_no_sl.allowed
    assert v_no_sl.failed_rules[0].rule_id == "MANDATORY_STOP_LOSS"

    # Inverted SL geometry rejected
    v_bad_sl = gov.evaluate_order(
        _intent(direction=Direction.BUY, entry=1.0850, sl=1.0890),
        system_mode=SystemMode.RUNNING,
        account=_acct(),
        positions=[],
        bot_config=bots["forex_core"],
    )
    assert not v_bad_sl.allowed
    assert v_bad_sl.failed_rules[0].rule_id == "STOP_LOSS_GEOMETRY"

    # Fat-finger price collar rejected (valid SL/TP geometry, but entry 3.2% away from live mid)
    v_fat = gov.evaluate_order(
        _intent(entry=1.1200, sl=1.1150, tp=1.1350, bid=1.0849, ask=1.0850),
        system_mode=SystemMode.RUNNING,
        account=_acct(),
        positions=[],
        bot_config=bots["forex_core"],
    )
    assert not v_fat.allowed
    assert v_fat.failed_rules[0].rule_id == "FAT_FINGER_PRICE_COLLAR"

    # Excessive spread collar rejected (EURUSD max 2.5 pips, giving 8 pips)
    v_spread = gov.evaluate_order(
        _intent(entry=1.0858, sl=1.0820, bid=1.0850, ask=1.0858),
        system_mode=SystemMode.RUNNING,
        account=_acct(),
        positions=[],
        bot_config=bots["forex_core"],
    )
    assert not v_spread.allowed
    assert v_spread.failed_rules[0].rule_id == "SPREAD_COLLAR"


def test_governor_global_loss_breakers_and_rate_limiter() -> None:
    reg = default_instrument_registry()
    policy = RiskPolicyConfig(max_daily_loss_pct=2.5, max_orders_per_minute=2)
    gov = PortfolioRiskGovernor(registry=reg, policy=policy)
    bots = default_bot_fleet()

    # Daily loss >= 2.5% trips system halt
    v_daily = gov.evaluate_order(
        _intent(),
        system_mode=SystemMode.RUNNING,
        account=_acct(equity=97_400.0, balance=97_400.0, daily_realized=-2_600.0),
        positions=[],
        bot_config=bots["forex_core"],
    )
    assert not v_daily.allowed
    assert v_daily.trip_system_halt is True
    assert v_daily.failed_rules[0].rule_id == "GLOBAL_DAILY_LOSS"

    # Rate limit blocks 3rd order inside same minute
    now = 1000.0
    gov.record_order_submission(now)
    gov.record_order_submission(now + 5.0)
    v_rate = gov.evaluate_order(
        _intent(),
        system_mode=SystemMode.RUNNING,
        account=_acct(),
        positions=[],
        bot_config=bots["forex_core"],
        now_ts=now + 10.0,
    )
    assert not v_rate.allowed
    assert v_rate.failed_rules[0].rule_id == "RATE_LIMIT_MINUTE"


def test_governor_cross_bot_currency_cap_and_scale_down() -> None:
    reg = default_instrument_registry()
    policy = RiskPolicyConfig(
        max_currency_net_risk_pct=1.00,
        max_currency_positions=2,
        max_cluster_risk_pct=1.25,
        allow_risk_scale_down=True,
    )
    gov = PortfolioRiskGovernor(registry=reg, policy=policy)
    bots = default_bot_fleet()

    open_pos = [
        Position(
            position_id="p1",
            venue="mt5_primary",
            bot_id="forex_core",
            canonical_symbol="EURUSD",
            broker_symbol="EURUSDz",
            asset_class=AssetClass.FOREX,
            direction=Direction.BUY,
            quantity=1.0,
            entry_price=1.085,
            current_price=1.085,
            stop_loss=1.080,
            take_profit=1.095,
            unrealized_pnl=0.0,
            risk_usd=700.0,
            risk_pct=0.70,
            notional_usd=108_500.0,
        )
    ]

    # Second bot (forex_scalper) requests 0.50% BUY GBPUSD -> USD net would be -1.20% > 1.00%
    # With allow_risk_scale_down=True, governor smoothly scales risk down to remaining 0.30% headroom!
    v_scaled = gov.evaluate_order(
        _intent(
            bot_id="forex_scalper",
            symbol="GBPUSD",
            direction=Direction.BUY,
            entry=1.2700,
            sl=1.2670,
            tp=1.2760,
            bid=1.2699,
            ask=1.2700,
            risk_pct=0.50,
            engine="sweep_engulf",
        ),
        system_mode=SystemMode.RUNNING,
        account=_acct(),
        positions=open_pos,
        bot_config=bots["forex_scalper"],
    )
    assert v_scaled.action is RiskDecisionAction.APPROVE_REDUCED
    assert v_scaled.approved_risk_pct == pytest.approx(0.30, abs=1e-4)

    # Third USD position (XAUUSD) hits max_currency_positions=2 -> hard REJECT!
    open_pos.append(
        Position(
            position_id="p2",
            venue="mt5_primary",
            bot_id="forex_scalper",
            canonical_symbol="GBPUSD",
            broker_symbol="GBPUSDz",
            asset_class=AssetClass.FOREX,
            direction=Direction.BUY,
            quantity=0.6,
            entry_price=1.270,
            current_price=1.270,
            stop_loss=1.267,
            take_profit=1.276,
            unrealized_pnl=0.0,
            risk_usd=300.0,
            risk_pct=0.30,
            notional_usd=76_200.0,
        )
    )
    v_block = gov.evaluate_order(
        _intent(
            bot_id="forex_core",
            symbol="XAUUSD",
            direction=Direction.BUY,
            entry=2645.0,
            sl=2635.0,
            tp=2670.0,
            bid=2644.8,
            ask=2645.0,
            risk_pct=0.50,
        ),
        system_mode=SystemMode.RUNNING,
        account=_acct(),
        positions=open_pos,
        bot_config=bots["forex_core"],
    )
    assert not v_block.allowed
    assert v_block.failed_rules[0].rule_id == "MAX_CURRENCY_POSITIONS"
