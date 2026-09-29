"""MT5 demo market scanner and optionally risk-gated order runner.

Demo order routing is opt-in through a dedicated setting, restricted to the
portable Jervis terminal, and scans enabled, explicitly mapped gold and FX
symbols. It allows one account position at a time.
"""

from __future__ import annotations

import argparse
import logging
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from datetime import time as datetime_time
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .database import make_engine, session_factory
from .domain import StrategyDecision
from .market_data import MarketBar
from .market_structure import (
    Candle,
    Direction,
    LiquiditySide,
    Pivot,
    PivotKind,
    Regime,
    classify_regime,
    close_breaks_structure,
    confirmed_pivots,
)
from .models import Account, MarketState, RiskSnapshot, Strategy, Symbol, SymbolMapping
from .mt5_adapter import MT5DemoAdapter, config_from_environment
from .risk import (
    InstrumentRiskSpec,
    PortfolioState,
    RiskEngine,
    RiskEnvironment,
    RiskLimits,
    fx_currency_exposure_per_lot,
)
from .settings import Settings, load_settings
from .strategies.engines import (
    ForexContinuationStrategy,
    ForexLiquidityStrategy,
    GoldStrategy,
    LiquidityLevel,
    StrategyConfig,
    StrategyFrame,
    StructuralEvent,
)

LOG = logging.getLogger("jervis.demo_observer")
_LAST_DECISION: dict[str, tuple[datetime, StrategyDecision]] = {}
_FX_STRATEGIES: dict[str, tuple[ForexContinuationStrategy, ForexLiquidityStrategy]] = {}
_LAST_MARKET_ERROR: dict[str, tuple[str, datetime]] = {}


def _ema(values: list[float], period: int) -> float:
    alpha = 2.0 / (period + 1)
    result = values[0]
    for value in values[1:]:
        result = alpha * value + (1 - alpha) * result
    return result


def analyze_gold(
    adapter: MT5DemoAdapter, canonical: str, broker: str, strategy: GoldStrategy
) -> dict[str, object]:
    quote = adapter.get_quote(broker)
    htf = adapter.get_bars(broker, "M15", limit=250)
    ltf = adapter.get_bars(broker, "M5", limit=250)
    if len(htf) < 30 or len(ltf) < 30:
        raise RuntimeError("MT5 returned fewer than 30 completed bars for M5 or M15")
    htf_candles = [bar.candle for bar in htf]
    ltf_candles = [bar.candle for bar in ltf]
    regime = classify_regime(htf_candles)
    closes = [c.close for c in htf_candles]
    fast = _ema(closes[-100:], 9)
    slow = _ema(closes[-100:], 21)
    previous_slow = _ema(closes[-101:-1], 21)
    direction: Direction | None = None
    if regime.regime == Regime.TRENDING:
        if fast > slow and slow > previous_slow:
            direction = Direction.BULLISH
        elif fast < slow and slow < previous_slow:
            direction = Direction.BEARISH

    htf_pivots = confirmed_pivots(htf_candles, left=2, right=2)
    ltf_pivots = confirmed_pivots(ltf_candles, left=2, right=2)
    supports = tuple(p.price for p in htf_pivots if p.kind == PivotKind.LOW)[-12:]
    resistances = tuple(p.price for p in htf_pivots if p.kind == PivotKind.HIGH)[-12:]
    candle = ltf_candles[-1]
    long_stops = [p for p in htf_pivots if p.kind == PivotKind.LOW and p.price < candle.close]
    short_stops = [p for p in htf_pivots if p.kind == PivotKind.HIGH and p.price > candle.close]
    long_targets = [p for p in htf_pivots if p.kind == PivotKind.HIGH and p.price > candle.close]
    short_targets = [p for p in htf_pivots if p.kind == PivotKind.LOW and p.price < candle.close]
    confirm_kind = PivotKind.HIGH if direction == Direction.BULLISH else PivotKind.LOW
    confirmation = [p for p in ltf_pivots if p.kind == confirm_kind and p.price != candle.close]
    stop = (
        max(long_stops, key=lambda p: p.price).price
        if direction == Direction.BULLISH and long_stops
        else min(short_stops, key=lambda p: p.price).price
        if direction == Direction.BEARISH and short_stops
        else None
    )
    target = (
        min(long_targets, key=lambda p: p.price).price
        if direction == Direction.BULLISH and long_targets
        else max(short_targets, key=lambda p: p.price).price
        if direction == Direction.BEARISH and short_targets
        else None
    )
    frame = StrategyFrame(
        symbol=canonical,
        asset_class="gold",
        timestamp=ltf[-1].opened_at,
        bar_index=int(ltf[-1].opened_at.timestamp() // 300),
        timeframe="M5",
        candle=candle,
        previous_candle=ltf_candles[-2],
        context_direction=direction,
        ema_fast=fast,
        ema_slow=slow,
        ema_slope=slow - previous_slow,
        support_levels=supports,
        resistance_levels=resistances,
        confirmation_level=confirmation[-1].price if confirmation else None,
        structural_invalidation=stop,
        target_level=target,
    )
    previous = _LAST_DECISION.get(canonical)
    if previous is not None and previous[0] == frame.timestamp:
        decision = previous[1]
    else:
        decision = strategy.analyze(frame)
        _LAST_DECISION[canonical] = (frame.timestamp, decision)
    proposal = decision.proposal
    return {
        "state": decision.state,
        "reasons": list(decision.reasons),
        "evidence": decision.evidence,
        "regime": regime.regime.value,
        "context": direction.value if direction else "neutral",
        "quote_bid": quote.bid,
        "quote_ask": quote.ask,
        "quote_at": quote.observed_at.isoformat(),
        "bar_at": ltf[-1].opened_at.isoformat(),
        "close": candle.close,
        "proposal_candidate": (
            {
                "direction": proposal.direction.value,
                "entry": str(proposal.entry),
                "stop_loss": str(proposal.stop_loss),
                "take_profit": str(proposal.take_profit),
                "reward_risk": str(proposal.reward_risk),
                "expires_at": proposal.expires_at.isoformat(),
            }
            if proposal
            else None
        ),
        "proposal_object": proposal,
        "execution": "awaiting_risk_gate" if proposal else "no_setup",
    }


def _ema_context(
    candles: list[Candle], regime: Regime
) -> tuple[float, float, float, Direction | None]:
    closes = [c.close for c in candles]
    fast = _ema(closes[-100:], 9)
    slow = _ema(closes[-100:], 21)
    previous_slow = _ema(closes[-101:-1], 21)
    direction: Direction | None = None
    if regime == Regime.TRENDING:
        if fast > slow and slow > previous_slow:
            direction = Direction.BULLISH
        elif fast < slow and slow < previous_slow:
            direction = Direction.BEARISH
    return fast, slow, slow - previous_slow, direction


def _break_event(
    bars: tuple[MarketBar, ...],
    pivots: list[Pivot],
    *,
    timeframe: str,
    minutes: int,
    direction: Direction | None,
    kind: str,
) -> StructuralEvent | None:
    if direction is None or len(bars) < 2:
        return None
    previous, current = bars[-2:]
    if direction == Direction.BULLISH:
        levels = [
            p.price for p in pivots
            if p.kind == PivotKind.HIGH and previous.candle.close <= p.price < current.candle.close
        ]
        level = min(levels) if levels else None
    else:
        levels = [
            p.price for p in pivots
            if p.kind == PivotKind.LOW and previous.candle.close >= p.price > current.candle.close
        ]
        level = max(levels) if levels else None
    if level is None or not close_breaks_structure(
        current.candle, level=level, direction=direction
    ):
        return None
    return StructuralEvent(
        kind=kind,
        direction=direction,
        level=level,
        bar_index=int(current.opened_at.timestamp() // (minutes * 60)),
        confirmed_at=current.opened_at + timedelta(minutes=minutes),
        timeframe=timeframe,
    )


def analyze_forex(
    adapter: MT5DemoAdapter,
    canonical: str,
    broker: str,
    enabled_strategy_keys: frozenset[str],
) -> dict[str, object]:
    """Analyze a mapped USD major or supported cross with the FX state machines."""
    quote = adapter.get_quote(broker)
    htf = adapter.get_bars(broker, "M15", limit=250)
    ltf = adapter.get_bars(broker, "M5", limit=250)
    if len(htf) < 30 or len(ltf) < 30:
        raise RuntimeError(f"MT5 returned too few completed bars for {broker}")
    htf_candles = [bar.candle for bar in htf]
    ltf_candles = [bar.candle for bar in ltf]
    regime = classify_regime(htf_candles)
    fast, slow, slope, direction = _ema_context(htf_candles, regime.regime)
    htf_pivots = confirmed_pivots(htf_candles, left=2, right=2)
    ltf_pivots = confirmed_pivots(ltf_candles, left=2, right=2)
    supports = tuple(p.price for p in htf_pivots if p.kind == PivotKind.LOW)[-12:]
    resistances = tuple(p.price for p in htf_pivots if p.kind == PivotKind.HIGH)[-12:]
    current = ltf[-1]
    close = current.candle.close
    pip = 0.01 if canonical.endswith("JPY") else 0.0001
    long_stops = [p.price for p in htf_pivots if p.kind == PivotKind.LOW and p.price < close]
    short_stops = [p.price for p in htf_pivots if p.kind == PivotKind.HIGH and p.price > close]
    long_targets = [p.price for p in htf_pivots if p.kind == PivotKind.HIGH and p.price > close]
    short_targets = [p.price for p in htf_pivots if p.kind == PivotKind.LOW and p.price < close]
    if direction == Direction.BULLISH:
        stop = max(long_stops) - pip if long_stops else None
        target = min(long_targets) if long_targets else None
    elif direction == Direction.BEARISH:
        stop = min(short_stops) + pip if short_stops else None
        target = max(short_targets) if short_targets else None
    else:
        stop = target = None
    ranges = [
        max(c.high - c.low, abs(c.high - prev.close), abs(c.low - prev.close))
        for c, prev in zip(ltf_candles[1:], ltf_candles[:-1], strict=True)
    ]
    atr = sum(ranges[-14:]) / min(len(ranges), 14)
    compression = (sum(ranges[-4:]) / 4 / atr) if atr > 0 else None
    liquidity = tuple(
        LiquidityLevel(
            price=p.price,
            side=LiquiditySide.BUY_SIDE if p.kind == PivotKind.HIGH else LiquiditySide.SELL_SIDE,
            label="M15 swing high" if p.kind == PivotKind.HIGH else "M15 swing low",
        )
        for p in htf_pivots[-24:]
    )
    bar_index = int(current.opened_at.timestamp() // 300)
    frame = StrategyFrame(
        symbol=canonical,
        asset_class="forex",
        # Strategies compare event confirmation timestamps to the close time.
        timestamp=current.opened_at + timedelta(minutes=5),
        bar_index=bar_index,
        timeframe="M5",
        candle=current.candle,
        previous_candle=ltf_candles[-2],
        context_direction=direction,
        ema_fast=fast,
        ema_slow=slow,
        ema_slope=slope,
        support_levels=supports,
        resistance_levels=resistances,
        liquidity_levels=liquidity,
        choch=_break_event(
            htf, htf_pivots, timeframe="M15", minutes=15, direction=direction, kind="choch"
        ),
        bos=_break_event(
            ltf, ltf_pivots, timeframe="M5", minutes=5, direction=direction, kind="bos"
        ),
        target_level=target,
        structural_invalidation=stop,
        compression_atr=compression,
    )
    strategies = _FX_STRATEGIES.get(canonical)
    if strategies is None:
        config = StrategyConfig(
            minimum_rr=Decimal("1.5"),
            zone_tolerance=12 * pip,
            sweep_penetration=pip,
            stop_buffer=pip,
            retest_tolerance=3 * pip,
            break_buffer=0.2 * pip,
        )
        strategies = (
            ForexContinuationStrategy(config),
            ForexLiquidityStrategy(config),
        )
        _FX_STRATEGIES[canonical] = strategies
    results = []
    proposals = []
    reasons: dict[str, list[str]] = {}
    for strategy in strategies:
        if strategy.key not in enabled_strategy_keys:
            continue
        cache_key = f"{canonical}:{strategy.key}"
        previous = _LAST_DECISION.get(cache_key)
        decision = (
            previous[1]
            if previous is not None and previous[0] == frame.timestamp
            else strategy.analyze(frame)
        )
        _LAST_DECISION[cache_key] = (frame.timestamp, decision)
        reasons[strategy.key] = list(decision.reasons)
        if decision.proposal is not None:
            proposals.append(decision.proposal)
            results.append({
                "strategy": strategy.key,
                "direction": decision.proposal.direction.value,
                "entry": str(decision.proposal.entry),
                "stop_loss": str(decision.proposal.stop_loss),
                "take_profit": str(decision.proposal.take_profit),
                "reward_risk": str(decision.proposal.reward_risk),
                "expires_at": decision.proposal.expires_at.isoformat(),
            })
    return {
        "state": ",".join(
            f"{strategy.key}:{strategy.state}"
            for strategy in strategies
            if strategy.key in enabled_strategy_keys
        ),
        "reasons": reasons,
        "regime": regime.regime.value,
        "context": direction.value if direction else "neutral",
        "quote_bid": quote.bid,
        "quote_ask": quote.ask,
        "quote_at": quote.observed_at.isoformat(),
        "bar_at": current.opened_at.isoformat(),
        "close": close,
        "spread_pips": (quote.ask - quote.bid) / pip,
        "proposal_candidates": results,
        "proposal_objects": proposals,
        "execution": "awaiting_risk_gate" if proposals else "no_setup",
    }


def _closed_pnl_since(adapter: MT5DemoAdapter, start: datetime, end: datetime) -> Decimal:
    terminal = adapter.terminal
    deals = terminal.history_deals_get(start, end)
    if deals is None:
        raise RuntimeError("MT5 deal history unavailable; demo risk checks cannot be completed")
    trading_types = {terminal.DEAL_TYPE_BUY, terminal.DEAL_TYPE_SELL}
    return sum(
        (
            Decimal(str(deal.profit))
            + Decimal(str(deal.swap))
            + Decimal(str(deal.commission))
            + Decimal(str(getattr(deal, "fee", 0)))
            for deal in deals
            if deal.type in trading_types
        ),
        start=Decimal("0"),
    )


def _capture_risk_snapshot(
    adapter: MT5DemoAdapter, account_id: str, factory: sessionmaker[Session]
) -> None:
    account = adapter.account_status()
    positions = adapter.terminal.positions_get()
    if positions is None:
        raise RuntimeError("MT5 position snapshot unavailable; risk snapshot cannot be recorded")
    open_risk = account.equity if positions else Decimal("0")
    with factory.begin() as session:
        session.add(
            RiskSnapshot(account_id=account_id, equity=account.equity, open_risk=open_risk)
        )


def _route_demo_proposal(
    adapter: MT5DemoAdapter,
    proposal: object,
    *,
    broker_symbol: str,
    account_id: str,
    factory: sessionmaker[Session],
    settings: Settings,
) -> str:
    """Submit one risk-approved proposal; any existing broker position blocks it."""

    from .domain import TradeProposal

    if not isinstance(proposal, TradeProposal):
        return "blocked: no valid strategy proposal"
    mt5_config = adapter.config
    expected_terminal = (Path.cwd() / ".mt5-jervis-demo" / "terminal64.exe").resolve()
    configured_terminal = Path(mt5_config.terminal_path or "").resolve()
    if configured_terminal != expected_terminal:
        return "blocked: MT5 path is not the isolated portable terminal"

    terminal = adapter.terminal
    positions = terminal.positions_get()
    if positions is None:
        return "blocked: MT5 position snapshot unavailable"
    if positions:
        return f"blocked: {len(positions)} open MT5 position(s); close or reconcile them first"

    info = terminal.symbol_info(broker_symbol)
    if info is None or info.trade_mode == terminal.SYMBOL_TRADE_MODE_DISABLED:
        return "blocked: broker symbol is disabled"
    required = ("trade_tick_size", "trade_tick_value", "volume_min", "volume_max", "volume_step")
    if any(not getattr(info, name, None) for name in required):
        return "blocked: broker risk metadata is incomplete"

    quote = adapter.get_quote(broker_symbol)
    account = adapter.account_status()
    if proposal.asset_class == "gold":
        maximum_spread = Decimal(str(settings.maximum_gold_spread))
    elif proposal.asset_class == "forex" and len(proposal.symbol) == 6:
        pip = Decimal("0.01") if proposal.symbol.endswith("JPY") else Decimal("0.0001")
        maximum_spread = Decimal(str(settings.maximum_forex_spread_pips)) * pip
        base, counter = proposal.symbol[:3], proposal.symbol[3:]
        account_currency = account.currency.upper()
        midpoint = (Decimal(str(quote.bid)) + Decimal(str(quote.ask))) / Decimal("2")
        if account_currency != "USD":
            return "blocked: FX cross-pair exposure conversion requires a USD demo account"
        conversion = {"USD": Decimal("1")}
        usd_major_symbols = {
            "EURUSD": "EURUSDz",
            "GBPUSD": "GBPUSDz",
            "AUDUSD": "AUDUSDz",
            "USDCAD": "USDCADz",
            "USDCHF": "USDCHFz",
            "USDJPY": "USDJPYz",
        }
        for major, conversion_symbol in usd_major_symbols.items():
            try:
                conversion_quote = adapter.get_quote(conversion_symbol)
            except Exception:
                continue
            conversion_mid = (
                Decimal(str(conversion_quote.bid)) + Decimal(str(conversion_quote.ask))
            ) / Decimal("2")
            major_base, major_counter = major[:3], major[3:]
            if major_counter == "USD":
                conversion[major_base] = conversion_mid
            elif major_base == "USD":
                conversion[major_counter] = Decimal("1") / conversion_mid
        if base not in conversion or counter not in conversion:
            return "blocked: fresh USD conversion quote unavailable for FX exposure check"
        contract_size = Decimal(str(getattr(info, "trade_contract_size", 0)))
        try:
            exposures = fx_currency_exposure_per_lot(
                canonical_symbol=proposal.symbol,
                direction=proposal.direction,
                price=midpoint,
                contract_size=contract_size,
                account_conversion=conversion,
            )
        except ValueError as exc:
            return f"blocked: FX exposure check failed: {exc}"
        proposal = replace(
            proposal,
            currency_exposure_per_lot=exposures,
            correlation_groups=(f"fx:{base}", f"fx:{counter}"),
        )
    else:
        return f"blocked: unsupported asset class {proposal.asset_class}"
    now = datetime.now(UTC)
    today = datetime.combine(now.date(), datetime_time.min, tzinfo=UTC)
    week_start = today - timedelta(days=now.weekday())
    daily_pnl = _closed_pnl_since(adapter, today, now)
    weekly_pnl = _closed_pnl_since(adapter, week_start, now)
    with factory() as session:
        snapshots = session.scalars(
            select(RiskSnapshot)
            .where(RiskSnapshot.account_id == account_id)
            .order_by(RiskSnapshot.captured_at.asc())
        ).all()
        daily_baseline = next(
            (row.equity for row in snapshots if row.captured_at.replace(tzinfo=UTC) >= today),
            account.equity - daily_pnl,
        )
        weekly_baseline = next(
            (row.equity for row in snapshots if row.captured_at.replace(tzinfo=UTC) >= week_start),
            account.equity - weekly_pnl,
        )
        peak_equity = max((row.equity for row in snapshots), default=account.equity)
    instrument = InstrumentRiskSpec(
        tick_size=Decimal(str(info.trade_tick_size)),
        tick_value_per_lot=Decimal(str(info.trade_tick_value)),
        minimum_volume=Decimal(str(info.volume_min)),
        maximum_volume=Decimal(str(info.volume_max)),
        volume_step=Decimal(str(info.volume_step)),
        slippage_ticks=Decimal("2"),
    )
    limits = RiskLimits(
        risk_per_trade_fraction=Decimal(str(settings.risk_per_trade_fraction)),
        maximum_daily_loss_fraction=Decimal(str(settings.max_daily_loss_fraction)),
        maximum_weekly_loss_fraction=Decimal(str(settings.max_weekly_loss_fraction)),
        maximum_drawdown_fraction=Decimal(str(settings.max_drawdown_fraction)),
        maximum_open_positions=1,
        maximum_portfolio_risk_fraction=Decimal(str(settings.max_total_open_risk_fraction)),
        maximum_symbol_risk_fraction=Decimal("0.005"),
        maximum_asset_risk_fraction=Decimal("0.005"),
        minimum_reward_risk=Decimal("2.0"),
    )
    spread = Decimal(str(quote.ask - quote.bid))
    environment = RiskEnvironment(
        now=now,
        mode="demo",
        global_enabled=True,
        emergency_stop=False,
        symbol_enabled=True,
        strategy_enabled=True,
        market_open=True,
        quote_fresh=True,
        spread=spread,
        maximum_spread=maximum_spread,
    )
    portfolio = PortfolioState(
        equity=account.equity,
        daily_loss_cash=max(Decimal("0"), -daily_pnl),
        weekly_loss_cash=max(Decimal("0"), -weekly_pnl),
        peak_equity=peak_equity,
        daily_reference_equity=max(daily_baseline, Decimal("0.01")),
        weekly_reference_equity=max(weekly_baseline, Decimal("0.01")),
    )
    decision = RiskEngine().evaluate(
        proposal,
        limits=limits,
        portfolio=portfolio,
        environment=environment,
        instrument=instrument,
    )
    if not decision.approved:
        return f"rejected by risk: {decision.reason}"
    result = adapter.place_demo_market_order(
        proposal,
        broker_symbol,
        decision.volume,
        maximum_loss_cash=decision.risk_cash,
    )
    return (
        f"submitted demo order={getattr(result, 'order', 'unknown')} "
        f"volume={decision.volume} risk={decision.risk_cash}"
    )


def run(*, once: bool = False, poll_seconds: float = 5.0) -> None:
    load_dotenv(override=False)
    settings = load_settings()
    if settings.global_enabled:
        raise RuntimeError("observer refuses to start while dashboard global execution is enabled")
    config = config_from_environment()
    adapter = MT5DemoAdapter(config)
    factory = session_factory(make_engine(settings))
    try:
        account = adapter.connect()
        with factory() as session:
            account_row = session.scalar(
                select(Account).where(
                    Account.server == account.server,
                    Account.account_ref == str(account.login),
                    Account.mode == "demo",
                )
            )
            if account_row is None:
                raise RuntimeError("connected demo account is not registered in the local database")
            strategies_enabled = frozenset(
                strategy.key for strategy in session.scalars(
                    select(Strategy).where(Strategy.enabled.is_(True))
                ).all()
            )
            symbols = session.scalars(
                select(Symbol).where(Symbol.enabled.is_(True))
            ).all()
            markets = []
            missing_mappings = []
            for symbol in sorted(symbols, key=lambda item: item.canonical):
                if symbol.asset_class == "gold" and "gold" not in strategies_enabled:
                    continue
                if symbol.asset_class == "forex" and not (
                    {"fx_trend_continuation", "fx_liquidity_pullback"} & strategies_enabled
                ):
                    continue
                # This runner currently has validated analyzers for gold and FX.
                if symbol.asset_class not in {"gold", "forex"}:
                    continue
                mapping = session.scalar(
                    select(SymbolMapping).where(
                        SymbolMapping.account_id == account_row.id,
                        SymbolMapping.symbol_id == symbol.id,
                        SymbolMapping.enabled.is_(True),
                        SymbolMapping.valid_until.is_(None),
                    )
                )
                if mapping is None:
                    missing_mappings.append(symbol.canonical)
                    continue
                enabled_keys = (
                    frozenset({"gold"})
                    if symbol.asset_class == "gold"
                    else strategies_enabled & {"fx_trend_continuation", "fx_liquidity_pullback"}
                )
                markets.append(
                    {
                        "canonical": symbol.canonical,
                        "asset_class": symbol.asset_class,
                        "symbol_id": symbol.id,
                        "broker": mapping.broker_symbol,
                        "strategies": frozenset(enabled_keys),
                    }
                )
            if not markets:
                raise RuntimeError(
                    "no enabled, broker-mapped gold or FX symbols are available for this demo"
                )
        if missing_mappings:
            LOG.warning(
                "Enabled symbols skipped because no active broker mapping exists: %s",
                missing_mappings,
            )
        LOG.info(
            "Connected Jervis demo scanner to %s; markets=%s (auto-trade=%s; max-open=1)",
            account.server,
            [f"{item['canonical']}->{item['broker']}" for item in markets],
            settings.demo_auto_trade,
        )
        gold_strategy = GoldStrategy(
            StrategyConfig(minimum_rr=Decimal("1.5"), zone_tolerance=0.5)
        )
        previous_bars: dict[str, str] = {}
        LOG.info(
            "Scanner orders markets deterministically and takes at most one candidate per cycle"
        )
        while True:
            observed_at = datetime.now(UTC)
            scans: list[tuple[dict[str, object], dict[str, object], str]] = []
            candidates = []
            updated = False
            for market in markets:
                canonical = str(market["canonical"])
                broker = str(market["broker"])
                try:
                    if market["asset_class"] == "gold":
                        result = analyze_gold(adapter, canonical, broker, gold_strategy)
                        proposal_objects = [result.pop("proposal_object", None)]
                        proposal_objects = [proposal for proposal in proposal_objects if proposal]
                        if "proposal_candidate" in result:
                            result["proposal_candidates"] = (
                                [result.pop("proposal_candidate")]
                                if proposal_objects else []
                            )
                    else:
                        result = analyze_forex(
                            adapter,
                            canonical,
                            broker,
                            market["strategies"],
                        )
                        proposal_objects = result.pop("proposal_objects", [])
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    error_key = "stale_quote" if "stale quote:" in error else error
                    previous_error = _LAST_MARKET_ERROR.get(canonical)
                    if (
                        previous_error is None
                        or previous_error[0] != error_key
                        or (observed_at - previous_error[1]).total_seconds() >= 60
                    ):
                        LOG.warning(
                            "Market analysis failed for %s; continuing to the next market: %s",
                            canonical,
                            error,
                        )
                        _LAST_MARKET_ERROR[canonical] = (error_key, observed_at)
                    if once:
                        raise
                    continue
                _LAST_MARKET_ERROR.pop(canonical, None)
                result.setdefault("execution", "no_setup")
                bar_at = str(result["bar_at"])
                if bar_at == previous_bars.get(canonical):
                    continue
                updated = True
                previous_bars[canonical] = bar_at
                scans.append((market, result, bar_at))
                for proposal in proposal_objects:
                    candidates.append((proposal.reward_risk, proposal, market, result))

            if updated and settings.demo_auto_trade:
                _capture_risk_snapshot(adapter, account_row.id, factory)
            if settings.demo_auto_trade and candidates:
                _, proposal, market, result = max(
                    candidates, key=lambda item: (item[0], str(item[2]["canonical"]))
                )
                try:
                    result["execution"] = _route_demo_proposal(
                        adapter,
                        proposal,
                        broker_symbol=str(market["broker"]),
                        account_id=account_row.id,
                        factory=factory,
                        settings=settings,
                    )
                except Exception as exc:
                    result["execution"] = f"route_error: {type(exc).__name__}: {exc}"
                    LOG.exception(
                        "Demo order route failed for %s; remaining markets will still be scanned",
                        market["canonical"],
                    )
            for market, result, bar_at in scans:
                evidence = {
                    key: value
                    for key, value in result.items()
                    if key not in {"proposal_objects", "proposal_object"}
                }
                with factory.begin() as session:
                    session.add(
                        MarketState(
                            symbol_id=str(market["symbol_id"]),
                            timeframe="M5",
                            state=str(result["state"]),
                            evidence=evidence,
                            observed_at=observed_at,
                        )
                    )
                LOG.info(
                    "M5 %s %s regime=%s context=%s state=%s candidates=%s execution=%s",
                    market["canonical"],
                    bar_at,
                    result["regime"],
                    result["context"],
                    result["state"],
                    result.get("proposal_candidates", []),
                    result.get("execution", "no_setup"),
                )
            if once:
                break
            time.sleep(poll_seconds)
    finally:
        adapter.disconnect()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Observe XAUUSD on the allow-listed MT5 demo account"
    )
    parser.add_argument("--once", action="store_true", help="read one market snapshot and exit")
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    args = parser.parse_args()
    if args.poll_seconds < 1 or args.poll_seconds > 300:
        parser.error("--poll-seconds must be between 1 and 300")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(once=args.once, poll_seconds=args.poll_seconds)


if __name__ == "__main__":
    main()
