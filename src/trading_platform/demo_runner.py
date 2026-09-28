"""MT5 demo market observer and optionally risk-gated gold order runner.

Demo order routing is opt-in through a dedicated setting, restricted to the
portable Jervis terminal, and blocks whenever any broker position is open.
"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import UTC, datetime, time as datetime_time, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from dotenv import load_dotenv
from sqlalchemy import select

from .database import make_engine, session_factory
from .domain import StrategyDecision
from .market_structure import (
    Direction,
    PivotKind,
    Regime,
    classify_regime,
    confirmed_pivots,
)
from .models import MarketState, RiskSnapshot, Symbol
from .mt5_adapter import MT5DemoAdapter, config_from_environment
from .risk import InstrumentRiskSpec, PortfolioState, RiskEngine, RiskEnvironment, RiskLimits
from .settings import Settings, load_settings
from .strategies.engines import GoldStrategy, StrategyConfig, StrategyFrame

LOG = logging.getLogger("jervis.demo_observer")
_LAST_DECISION: dict[str, tuple[datetime, StrategyDecision]] = {}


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
        "execution": "disabled_observe_only",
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
    """Submit one risk-approved gold proposal; any existing broker position blocks it."""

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
    now = datetime.now(UTC)
    today = datetime.combine(now.date(), datetime_time.min, tzinfo=UTC)
    week_start = today - timedelta(days=now.weekday())
    daily_pnl = _closed_pnl_since(adapter, today, now)
    weekly_pnl = _closed_pnl_since(adapter, week_start, now)
    account = adapter.account_status()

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
        maximum_spread=Decimal(str(settings.maximum_gold_spread)),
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
    adapter = MT5DemoAdapter(config_from_environment())
    factory = session_factory(make_engine(settings))
    strategy = GoldStrategy(StrategyConfig(minimum_rr=Decimal("1.5"), zone_tolerance=0.5))
    try:
        account = adapter.connect()
        with factory() as session:
            symbol = session.scalar(select(Symbol).where(Symbol.canonical == "XAUUSD"))
            if symbol is None:
                raise RuntimeError(
                    "XAUUSD canonical symbol is missing; run seed_reference_data first"
                )
            from .models import Account, SymbolMapping

            account_row = session.scalar(
                select(Account).where(
                    Account.server == account.server,
                    Account.account_ref == str(account.login),
                    Account.mode == "demo",
                )
            )
            if account_row is None:
                raise RuntimeError("connected demo account is not registered in the local database")
            mapping = session.scalar(
                select(SymbolMapping).where(
                    SymbolMapping.account_id == account_row.id,
                    SymbolMapping.symbol_id == symbol.id,
                    SymbolMapping.enabled.is_(True),
                    SymbolMapping.valid_until.is_(None),
                )
            )
            if mapping is None:
                raise RuntimeError("no active XAUUSD broker symbol mapping exists for this demo")
            symbol_id, broker = symbol.id, mapping.broker_symbol
        LOG.info(
            "Connected Jervis demo runner to demo server %s; symbol %s -> %s (auto-trade=%s)",
            account.server,
            "XAUUSD",
            broker,
            settings.demo_auto_trade,
        )
        previous_bar: str | None = None
        while True:
            observed_at = datetime.now(UTC)
            try:
                result = analyze_gold(adapter, "XAUUSD", broker, strategy)
            except Exception:
                LOG.exception("Demo runner cycle failed; no order was submitted")
                if once:
                    raise
                time.sleep(poll_seconds)
                continue
            bar_at = str(result["bar_at"])
            if bar_at != previous_bar:
                if settings.demo_auto_trade:
                    _capture_risk_snapshot(adapter, account_row.id, factory)
                proposal = result.pop("proposal_object", None)
                if settings.demo_auto_trade and proposal is not None:
                    result["execution"] = _route_demo_proposal(
                        adapter,
                        proposal,
                        broker_symbol=broker,
                        account_id=account_row.id,
                        factory=factory,
                        settings=settings,
                    )
                with factory.begin() as session:
                    session.add(
                        MarketState(
                            symbol_id=symbol_id,
                            timeframe="M5",
                            state=str(result["state"]),
                            evidence=result,
                            observed_at=observed_at,
                        )
                    )
                LOG.info(
                    "M5 %s regime=%s context=%s state=%s candidate=%s execution=%s",
                    bar_at,
                    result["regime"],
                    result["context"],
                    result["state"],
                    result["proposal_candidate"],
                    result["execution"],
                )
                previous_bar = bar_at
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
