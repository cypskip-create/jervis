"""Tests for multi-asset instrument registry, risk sizing math, and currency exposure decomposition."""

from __future__ import annotations

import pytest
from jervis_os.config import RiskPolicyConfig
from jervis_os.domain.instruments import canonicalize_symbol, default_instrument_registry
from jervis_os.domain.models import AssetClass, Direction, Position
from jervis_os.risk.exposure import ExposureAnalyzer


def test_symbol_canonicalization_across_asset_classes() -> None:
    assert canonicalize_symbol("EURUSDz") == "EURUSD"
    assert canonicalize_symbol("XAUUSD.raw") == "XAUUSD"
    assert canonicalize_symbol("GOLD") == "XAUUSD"
    assert canonicalize_symbol("USTECm") == "NAS100"
    assert canonicalize_symbol("US100.cash") == "NAS100"
    assert canonicalize_symbol("BTCUSDT") == "BTCUSDT"
    assert canonicalize_symbol("NVDA") == "NVDA"


def test_pip_value_and_position_sizing_math() -> None:
    reg = default_instrument_registry()
    rates = {"USDJPY": 150.0, "EURUSD": 1.085, "GBPUSD": 1.27}

    # Direct USD quote: EURUSD = $10/pip per standard lot
    assert reg.pip_value_usd_per_unit("EURUSD", mark_price=1.085, fx_rates=rates) == pytest.approx(
        10.0
    )
    # USDJPY @ 150.00 = 1000 JPY / 150 = $6.6667/pip per standard lot
    assert reg.pip_value_usd_per_unit("USDJPY", mark_price=150.0, fx_rates=rates) == pytest.approx(
        1000.0 / 150.0, rel=1e-4
    )
    # Cross pair EURJPY also uses USDJPY denominator = $6.6667/pip
    assert reg.pip_value_usd_per_unit("EURJPY", mark_price=162.75, fx_rates=rates) == pytest.approx(
        1000.0 / 150.0, rel=1e-4
    )
    # Gold XAUUSD: 100 oz * $0.01 pip = $1.00/pip per standard lot
    assert reg.pip_value_usd_per_unit("XAUUSD", mark_price=2650.0, fx_rates=rates) == pytest.approx(
        1.0
    )

    # Size $10,000 account at 1% risk ($100) with 50-pip SL on USDJPY -> exact 0.30 lots
    lots = reg.size_for_risk_pct(
        "USDJPY",
        equity_usd=10_000.0,
        risk_pct=1.0,
        entry_price=150.00,
        stop_loss=149.50,
        fx_rates=rates,
    )
    assert lots == pytest.approx(0.30, abs=0.001)

    # Future Crypto & Equities sizing work seamlessly on same API
    btc_qty = reg.size_for_risk_pct(
        "BTCUSDT",
        equity_usd=100_000.0,
        risk_pct=0.50,  # $500 risk
        entry_price=95_000.0,
        stop_loss=94_000.0,  # $1,000 stop
    )
    assert btc_qty == pytest.approx(0.5, abs=0.001)

    aapl_shares = reg.size_for_risk_pct(
        "AAPL",
        equity_usd=100_000.0,
        risk_pct=0.50,  # $500 risk
        entry_price=230.00,
        stop_loss=225.00,  # $5 stop -> 100 shares
    )
    assert aapl_shares == pytest.approx(100.0)


def test_cross_bot_currency_exposure_decomposition() -> None:
    reg = default_instrument_registry()
    analyzer = ExposureAnalyzer(reg)
    policy = RiskPolicyConfig(max_currency_net_risk_pct=1.25, max_currency_positions=2)

    positions = [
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
            current_price=1.086,
            stop_loss=1.080,
            take_profit=1.095,
            unrealized_pnl=100.0,
            risk_usd=500.0,
            risk_pct=0.50,
            notional_usd=108_500.0,
        ),
        Position(
            position_id="p2",
            venue="mt5_primary",
            bot_id="forex_scalper",
            canonical_symbol="GBPUSD",
            broker_symbol="GBPUSDz",
            asset_class=AssetClass.FOREX,
            direction=Direction.BUY,
            quantity=1.0,
            entry_price=1.270,
            current_price=1.271,
            stop_loss=1.265,
            take_profit=1.280,
            unrealized_pnl=100.0,
            risk_usd=500.0,
            risk_pct=0.50,
            notional_usd=127_000.0,
        ),
        Position(
            position_id="p3",
            venue="mt5_primary",
            bot_id="forex_core",
            canonical_symbol="XAUUSD",
            broker_symbol="XAUUSDz",
            asset_class=AssetClass.METALS,
            direction=Direction.BUY,
            quantity=0.5,
            entry_price=2640.0,
            current_price=2645.0,
            stop_loss=2630.0,
            take_profit=2670.0,
            unrealized_pnl=250.0,
            risk_usd=500.0,
            risk_pct=0.50,
            notional_usd=132_250.0,
        ),
    ]

    snap = analyzer.analyze(positions, policy=policy)
    assert snap.total_open_positions == 3
    assert snap.total_open_risk_pct == pytest.approx(1.50)
    # All three trades are Short USD (-0.50 * 3 = -1.50%)
    assert snap.by_currency["USD"].net_risk_pct == pytest.approx(-1.50)
    assert snap.by_currency["USD"].position_count == 3
    assert "USD" in snap.blocked_currencies
    assert "USD_DOLLAR_INDEX" in snap.blocked_clusters
