"""Broker-agnostic MT5 Forex & Gold trading bot runner.

Works with ANY MetaTrader 5 broker:
  - Automatically discovers broker symbol names (e.g., EURUSD, EURUSDz, EURUSD.raw, GOLD)
  - Analyzes H1 (macro trend + ADX) and M15 (intermediate trend + ATR regime)
  - Executes on completed M5 pullback + RSI resumption + price-action confirmation
  - Sets hard broker SL and TP on every entry
  - Actively manages open trades every poll cycle (breakeven, partial close, ATR trailing,
    M15 trend-flip exit, Friday pre-weekend close, high-impact financial news exit, and
    flash-volatility shock circuit breaker)
"""

from __future__ import annotations

import argparse
import logging
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as datetime_time
from pathlib import Path

from dotenv import load_dotenv

from .market_structure import Direction
from .mt5_adapter import (
    MT5AdapterError,
    UniversalMT5Client,
    UniversalMT5Config,
    calculate_broker_risk_volume,
)
from .news_guard import (
    EconomicNewsGuard,
    FlashVolatilityGuard,
    NewsAction,
    NewsGuardConfig,
    symbol_currencies,
)
from .strategies.mtf_pullback import (
    MTFMarketSnapshot,
    MTFStrategyConfig,
    MTFTrendPullbackStrategy,
    check_m15_trend_direction,
    pip_size_for_symbol,
    profile_for_symbol,
    wilder_atr_series,
)
from .trade_manager import (
    ActiveTradeManager,
    ManagementActionType,
    TradeManagerConfig,
)

LOG = logging.getLogger("jervis.bot")

DEFAULT_FOREX_AND_GOLD_SYMBOLS: tuple[str, ...] = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "AUDUSD",
    "USDCAD",
    "USDCHF",
    "EURGBP",
    "EURJPY",
    "GBPJPY",
    "XAUUSD",
)


@dataclass(frozen=True, slots=True)
class BotConfig:
    symbols: tuple[str, ...] = DEFAULT_FOREX_AND_GOLD_SYMBOLS
    auto_trade: bool = False
    allow_live: bool = False
    risk_per_trade_fraction: float = 0.005  # 0.5% risk per trade
    max_open_positions: int = 2
    max_positions_per_currency: int = 1
    max_losses_per_symbol_per_day: int = 1
    max_daily_loss_fraction: float = 0.02  # 2% daily loss stop
    max_weekly_loss_fraction: float = 0.04  # 4% weekly loss stop
    max_drawdown_fraction: float = 0.08  # 8% peak-equity drawdown stop
    poll_seconds: float = 5.0
    max_bar_age_seconds: int = 45
    enable_session_filter: bool = True
    enable_news_guard: bool = True
    news_block_before_minutes: int = 30
    news_exit_before_minutes: int = 15
    news_block_after_minutes: int = 20
    enable_partial_close: bool = True
    enable_friday_close: bool = True
    post_loss_cooldown_minutes: int = 30
    magic_number: int = 26092902
    terminal_path: str | None = None
    server_filter: str = ""
    news_cache_path: Path = Path("logs/news_calendar_cache.json")


class JervisForexGoldBot:
    """Full-lifecycle broker-agnostic MT5 Forex & Gold trading engine."""

    def __init__(
        self,
        config: BotConfig,
        *,
        client: UniversalMT5Client | None = None,
        strategy: MTFTrendPullbackStrategy | None = None,
        news_guard: EconomicNewsGuard | None = None,
        flash_guard: FlashVolatilityGuard | None = None,
        trade_manager: ActiveTradeManager | None = None,
    ) -> None:
        self.config = config
        self.client = client or UniversalMT5Client(
            UniversalMT5Config(
                terminal_path=config.terminal_path,
                allow_live=config.allow_live,
                server_filter=config.server_filter,
                magic_number=config.magic_number,
            )
        )
        self.strategy = strategy or MTFTrendPullbackStrategy(
            MTFStrategyConfig(enable_session_filter=config.enable_session_filter)
        )
        self.news_guard = news_guard or EconomicNewsGuard(
            NewsGuardConfig(
                enabled=config.enable_news_guard,
                block_before_minutes=config.news_block_before_minutes,
                exit_before_minutes=config.news_exit_before_minutes,
                block_after_minutes=config.news_block_after_minutes,
                cache_path=config.news_cache_path,
            )
        )
        self.flash_guard = flash_guard or FlashVolatilityGuard()
        self.trade_manager = trade_manager or ActiveTradeManager(
            TradeManagerConfig(
                enable_partial_close=config.enable_partial_close,
                enable_friday_close=config.enable_friday_close,
                exit_on_high_impact_news=config.enable_news_guard,
            )
        )
        self._broker_by_canonical: dict[str, str] = {}
        self._canonical_by_broker: dict[str, str] = {}
        self._last_m5_bar_seen: dict[str, datetime] = {}
        self._peak_equity: float = 0.0

    def connect_and_discover(self) -> dict[str, str]:
        account = self.client.connect()
        self._peak_equity = float(account.equity)
        resolved = self.client.discover_symbols(self.config.symbols)
        if not resolved:
            raise MT5AdapterError(
                "None of the configured Forex/Gold symbols could be resolved on this MT5 broker."
            )
        self._broker_by_canonical = resolved
        self._canonical_by_broker = {broker: canonical for canonical, broker in resolved.items()}
        LOG.info(
            "Connected to MT5 server=%s login=%d (%s, %s, equity=%.2f) "
            "| auto_trade=%s | symbols=%s",
            account.server,
            account.login,
            "DEMO" if account.is_demo else "LIVE",
            account.currency,
            float(account.equity),
            self.config.auto_trade,
            resolved,
        )
        return resolved

    def _risk_circuit_breakers_ok(self, now: datetime) -> tuple[bool, str]:
        account = self.client.account_status()
        equity = float(account.equity)
        balance = float(account.balance)
        if equity > self._peak_equity:
            self._peak_equity = equity
        if balance <= 0 or equity <= 0:
            return False, "invalid account balance/equity"
        if self._peak_equity > 0:
            dd = (self._peak_equity - equity) / self._peak_equity
            if dd >= self.config.max_drawdown_fraction:
                return False, f"max drawdown reached ({dd * 100:.2f}%)"
        today_start = datetime.combine(now.astimezone(UTC).date(), datetime_time.min, tzinfo=UTC)
        week_start = today_start - timedelta(days=today_start.weekday())
        daily_pnl = self.client.closed_pnl_since(today_start, now)
        if daily_pnl <= -balance * self.config.max_daily_loss_fraction:
            return False, f"daily loss limit hit ({daily_pnl:.2f})"
        weekly_pnl = self.client.closed_pnl_since(week_start, now)
        if weekly_pnl <= -balance * self.config.max_weekly_loss_fraction:
            return False, f"weekly loss limit hit ({weekly_pnl:.2f})"
        return True, "ok"

    def manage_open_positions(self, now: datetime) -> list[str]:
        """Supervise open positions (news exit, BE, partial, trailing, reversal)."""
        events: list[str] = []
        positions = self.client.get_managed_positions(
            canonical_by_broker=self._canonical_by_broker,
            only_own_magic=True,
        )
        self.trade_manager.forget_closed_tickets({p.ticket for p in positions})

        for pos in positions:
            try:
                m5_bars = self.client.get_bars(
                    pos.broker_symbol, "M5", limit=30, include_forming=True
                )
                m15_bars = self.client.get_bars(pos.broker_symbol, "M15", limit=70)
                if len(m5_bars) < 16 or len(m15_bars) < 55:
                    continue
                completed_m5 = [b.candle for b in m5_bars[:-1]]
                forming_m5 = m5_bars[-1].candle
                atr_series = wilder_atr_series(completed_m5, 14)
                m5_atr = atr_series[-1] if atr_series else 0.0
                m15_dir = check_m15_trend_direction([b.candle for b in m15_bars])
                news_dec = self.news_guard.evaluate(pos.canonical_symbol, now)

                profile = profile_for_symbol(pos.canonical_symbol)
                pip = pip_size_for_symbol(pos.canonical_symbol, pos.digits)
                max_spread = (
                    profile.max_spread_price
                    if profile.max_spread_price is not None
                    else profile.max_spread_pips * pip
                )
                shock = self.flash_guard.evaluate(
                    symbol=pos.canonical_symbol,
                    now=now,
                    current_spread=pos.ask - pos.bid,
                    max_normal_spread=max_spread,
                    live_bar_range=forming_m5.high - forming_m5.low,
                    m5_atr=m5_atr,
                )
                # Only flash-exit if the shock bar moved adversely against our direction
                adverse_shock = shock.triggered and (
                    (pos.direction == Direction.BULLISH and forming_m5.close < forming_m5.open)
                    or (pos.direction == Direction.BEARISH and forming_m5.close > forming_m5.open)
                )
                recent_5 = completed_m5[-5:]
                chandelier = (
                    max(c.high for c in recent_5)
                    if pos.direction == Direction.BULLISH
                    else min(c.low for c in recent_5)
                )

                action = self.trade_manager.evaluate(
                    pos,
                    now=now,
                    m5_atr=m5_atr,
                    m15_direction=m15_dir,
                    news_decision=news_dec,
                    flash_shock_adverse=adverse_shock,
                    trail_atr_multiplier_override=profile.trail_atr_multiplier,
                    chandelier_anchor=chandelier,
                )

                if action.action == ManagementActionType.HOLD:
                    continue

                if not self.config.auto_trade:
                    msg = (
                        f"[DRY-RUN] {pos.canonical_symbol} #{pos.ticket} "
                        f"-> {action.action.value}: {action.reason}"
                    )
                    LOG.info(msg)
                    events.append(msg)
                    continue

                if action.action == ManagementActionType.CLOSE_FULL:
                    self.client.close_position(
                        ticket=pos.ticket,
                        broker_symbol=pos.broker_symbol,
                        direction=pos.direction,
                        volume=pos.volume,
                        comment=action.reason[:31],
                    )
                    msg = (
                        f"CLOSED {pos.canonical_symbol} #{pos.ticket} "
                        f"({pos.volume:.2f} lots): {action.reason}"
                    )
                    LOG.warning(msg)
                    events.append(msg)

                elif action.action == ManagementActionType.PARTIAL_CLOSE_AND_BE:
                    if action.close_volume and action.close_volume > 0:
                        self.client.close_position(
                            ticket=pos.ticket,
                            broker_symbol=pos.broker_symbol,
                            direction=pos.direction,
                            volume=action.close_volume,
                            comment="Jervis Partial TP",
                        )
                        self.trade_manager.mark_partial_taken(pos.ticket)
                    if action.new_sl is not None:
                        self.client.modify_position_sl_tp(
                            ticket=pos.ticket,
                            broker_symbol=pos.broker_symbol,
                            stop_loss=action.new_sl,
                            take_profit=action.new_tp or pos.current_tp,
                        )
                    msg = (
                        f"PARTIAL+BE {pos.canonical_symbol} #{pos.ticket}: closed "
                        f"{action.close_volume} lots, SL->{action.new_sl} ({action.reason})"
                    )
                    LOG.info(msg)
                    events.append(msg)

                elif action.action == ManagementActionType.MOVE_SL and action.new_sl is not None:
                    self.client.modify_position_sl_tp(
                        ticket=pos.ticket,
                        broker_symbol=pos.broker_symbol,
                        stop_loss=action.new_sl,
                        take_profit=action.new_tp or pos.current_tp,
                    )
                    msg = (
                        f"MODIFY_SL {pos.canonical_symbol} #{pos.ticket}: "
                        f"SL->{action.new_sl} ({action.reason})"
                    )
                    LOG.info(msg)
                    events.append(msg)

            except Exception as exc:
                LOG.warning(
                    "Trade management error for %s #%d: %s", pos.canonical_symbol, pos.ticket, exc
                )
        return events

    def scan_for_entries(self, now: datetime) -> list[str]:
        """Scan all discovered symbols on newly completed M5 bars and route approved setups."""
        events: list[str] = []
        candidates = []
        today_start_utc = datetime.combine(
            now.astimezone(UTC).date(), datetime_time.min, tzinfo=UTC
        )
        for canonical, broker_sym in sorted(self._broker_by_canonical.items()):
            try:
                news_dec = self.news_guard.evaluate(canonical, now)
                if news_dec.action != NewsAction.ALLOW:
                    continue
                if self.client.last_loss_closed_within(
                    broker_sym,
                    now_utc=now,
                    cooldown_minutes=self.config.post_loss_cooldown_minutes,
                ):
                    continue
                if self.config.max_losses_per_symbol_per_day > 0:
                    losses_today = self.client.count_losses_since(
                        today_start_utc, now, broker_symbol=broker_sym
                    )
                    if losses_today >= self.config.max_losses_per_symbol_per_day:
                        continue

                m5_bars = self.client.get_bars(broker_sym, "M5", limit=120)
                if len(m5_bars) < 60:
                    continue
                latest_bar_time = m5_bars[-1].opened_at
                if self._last_m5_bar_seen.get(canonical) == latest_bar_time:
                    continue
                self._last_m5_bar_seen[canonical] = latest_bar_time

                if self.config.max_bar_age_seconds > 0:
                    bar_age = (now - (latest_bar_time + timedelta(minutes=5))).total_seconds()
                    if bar_age > self.config.max_bar_age_seconds:
                        LOG.info(
                            "Skipping stale M5 bar for %s (age=%.0fs > %ds)",
                            canonical,
                            bar_age,
                            self.config.max_bar_age_seconds,
                        )
                        continue

                h1_bars = self.client.get_bars(broker_sym, "H1", limit=260)
                m15_bars = self.client.get_bars(broker_sym, "M15", limit=120)
                pdh: float | None = None
                pdl: float | None = None
                try:
                    d1_bars = self.client.get_bars(broker_sym, "D1", limit=2)
                    if d1_bars:
                        pdh = d1_bars[-1].candle.high
                        pdl = d1_bars[-1].candle.low
                except Exception:
                    pass
                quote = self.client.get_live_quote(broker_sym)
                info = self.client.terminal.symbol_info(broker_sym)
                digits = int(getattr(info, "digits", 5)) if info is not None else 5

                asset_class = "gold" if ("XAU" in canonical or "GOLD" in canonical) else "forex"
                snapshot = MTFMarketSnapshot(
                    symbol=canonical,
                    asset_class=asset_class,
                    timestamp=now,
                    bid=quote.bid,
                    ask=quote.ask,
                    h1_candles=tuple(b.candle for b in h1_bars),
                    m15_candles=tuple(b.candle for b in m15_bars),
                    m5_candles=tuple(b.candle for b in m5_bars),
                    digits=digits,
                    prev_day_high=pdh,
                    prev_day_low=pdl,
                )
                decision = self.strategy.analyze(snapshot)
                LOG.info(
                    "M5 %s (%s) state=%s h1_bias=%s adx=%s score=%s reasons=%s",
                    canonical,
                    broker_sym,
                    decision.state,
                    decision.evidence.get("h1_bias", "-"),
                    decision.evidence.get("h1_adx", "-"),
                    decision.evidence.get("quality_score", "-"),
                    decision.reasons,
                )
                if decision.proposal is not None:
                    score_raw = decision.evidence.get("quality_score", 0.0)
                    score_val = (
                        float(score_raw) if isinstance(score_raw, int | float | str) else 0.0
                    )
                    candidates.append((decision.proposal, broker_sym, score_val))
            except Exception as exc:
                LOG.warning("Scan failed for %s (%s): %s", canonical, broker_sym, exc)

        if not candidates:
            return events

        # Prioritize highest composite setup quality score (matches MQL5 ranked scan)
        candidates.sort(key=lambda item: item[2], reverse=True)

        risk_ok, risk_reason = self._risk_circuit_breakers_ok(now)
        if not risk_ok:
            msg = f"Entry blocked by account risk circuit breaker: {risk_reason}"
            LOG.warning(msg)
            events.append(msg)
            return events

        account = self.client.account_status()

        for proposal, broker_sym, _ in candidates:
            # Re-check live broker positions right before routing to prevent duplicates
            live_positions = self.client.get_managed_positions(
                canonical_by_broker=self._canonical_by_broker,
                only_own_magic=False,
            )
            if len(live_positions) >= self.config.max_open_positions:
                break
            if any(p.broker_symbol == broker_sym for p in live_positions):
                continue
            live_ccys: dict[str, int] = {}
            for pos in live_positions:
                for ccy in symbol_currencies(pos.canonical_symbol):
                    live_ccys[ccy] = live_ccys.get(ccy, 0) + 1
            ccys = symbol_currencies(proposal.symbol)
            if any(live_ccys.get(c, 0) >= self.config.max_positions_per_currency for c in ccys):
                LOG.info(
                    "Skipping %s: per-currency exposure cap reached (%s)",
                    proposal.symbol,
                    ccys,
                )
                continue

            entry_f = float(proposal.entry)
            sl_f = float(proposal.stop_loss)
            tp_f = float(proposal.take_profit)
            volume, risk_cash = calculate_broker_risk_volume(
                self.client.terminal,
                broker_symbol=broker_sym,
                direction=proposal.direction,
                entry=entry_f,
                stop_loss=sl_f,
                equity=float(account.equity),
                risk_fraction=self.config.risk_per_trade_fraction,
            )
            if volume <= 0:
                LOG.warning(
                    "Skipping %s: broker minimum volume exceeds %.2f%% risk budget",
                    proposal.symbol,
                    self.config.risk_per_trade_fraction * 100.0,
                )
                continue

            if not self.config.auto_trade:
                msg = (
                    f"[DRY-RUN SIGNAL] {proposal.direction.value.upper()} {proposal.symbol} "
                    f"({broker_sym}) vol={volume:.2f} entry={entry_f} SL={sl_f} TP={tp_f} "
                    f"RR={proposal.reward_risk:.2f} risk={risk_cash:.2f} {account.currency}"
                )
                LOG.info(msg)
                events.append(msg)
                continue

            try:
                res = self.client.open_position(
                    broker_symbol=broker_sym,
                    direction=proposal.direction,
                    volume=volume,
                    stop_loss=sl_f,
                    take_profit=tp_f,
                    comment=f"Jervis {proposal.setup_id}"[:31],
                )
                ticket = int(getattr(res, "order", 0) or getattr(res, "deal", 0))
                if ticket > 0:
                    self.trade_manager.register_position(ticket, abs(entry_f - sl_f))
                msg = (
                    f"OPENED {proposal.direction.value.upper()} {proposal.symbol} ({broker_sym}) "
                    f"ticket={ticket} vol={volume:.2f} entry={entry_f} SL={sl_f} TP={tp_f} "
                    f"risk={risk_cash:.2f} {account.currency}"
                )
                LOG.info(msg)
                events.append(msg)
            except Exception as exc:
                LOG.error(
                    "Order execution failed for %s (%s): %s", proposal.symbol, broker_sym, exc
                )

        return events

    def run_cycle(self, now: datetime | None = None) -> tuple[list[str], list[str]]:
        """Run one complete management + entry scan cycle."""
        ts = (now or datetime.now(UTC)).astimezone(UTC)
        mgmt_events = self.manage_open_positions(ts)
        entry_events = self.scan_for_entries(ts)
        return mgmt_events, entry_events

    def run_forever(self, *, once: bool = False) -> None:
        self.connect_and_discover()
        try:
            while True:
                self.run_cycle()
                if once:
                    break
                time.sleep(self.config.poll_seconds)
        finally:
            self.client.disconnect()


def main() -> None:
    load_dotenv(override=False)
    parser = argparse.ArgumentParser(
        description="Jervis Broker-Agnostic MT5 Forex & Gold Trading Bot (H1/M15 -> M5)"
    )
    parser.add_argument(
        "--once", action="store_true", help="Run a single scan+manage cycle and exit"
    )
    parser.add_argument("--poll-seconds", type=float, default=5.0, help="Loop interval in seconds")
    parser.add_argument(
        "--auto-trade",
        action="store_true",
        default=os.getenv("TRADING_PLATFORM_DEMO_AUTO_TRADE", "").lower() == "true",
        help="Enable live order execution & trade management (otherwise dry-run scanner)",
    )
    parser.add_argument(
        "--allow-live",
        action="store_true",
        default=os.getenv("JERVIS_ALLOW_LIVE", "").lower() == "true",
        help="Allow connecting to a real/live MT5 account (default: demo accounts only)",
    )
    parser.add_argument(
        "--symbols",
        type=str,
        default=",".join(DEFAULT_FOREX_AND_GOLD_SYMBOLS),
        help="Comma-separated canonical FX/Gold symbols (broker suffixes auto-discovered)",
    )
    parser.add_argument(
        "--risk",
        type=float,
        default=0.005,
        help="Equity fraction risked per trade (default: 0.005 = 0.5%%)",
    )
    parser.add_argument(
        "--max-positions",
        type=int,
        default=2,
        help="Maximum simultaneous open positions across all pairs (default: 2)",
    )
    parser.add_argument(
        "--no-session-filter",
        action="store_true",
        help="Disable UTC London/NY session window filter",
    )
    parser.add_argument(
        "--no-news-guard",
        action="store_true",
        help="Disable economic calendar news filter & pre-news exit",
    )
    parser.add_argument(
        "--terminal-path",
        type=str,
        default=os.getenv("TRADING_PLATFORM_MT5_TERMINAL_PATH") or None,
        help="Optional path to terminal64.exe (leave blank to auto-attach to open MT5)",
    )
    parser.add_argument(
        "--server",
        type=str,
        default="",
        help="Optional broker server substring filter (leave blank for ANY broker)",
    )
    args = parser.parse_args()

    if not 1.0 <= args.poll_seconds <= 300.0:
        parser.error("--poll-seconds must be between 1 and 300")
    if not 0.0005 <= args.risk <= 0.02:
        parser.error("--risk must be between 0.0005 (0.05%) and 0.02 (2.0%)")

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
    )
    symbols = tuple(s.strip().upper() for s in args.symbols.split(",") if s.strip())
    cfg = BotConfig(
        symbols=symbols,
        auto_trade=args.auto_trade,
        allow_live=args.allow_live,
        risk_per_trade_fraction=args.risk,
        max_open_positions=args.max_positions,
        poll_seconds=args.poll_seconds,
        enable_session_filter=not args.no_session_filter,
        enable_news_guard=not args.no_news_guard,
        terminal_path=args.terminal_path,
        server_filter=args.server,
    )
    bot = JervisForexGoldBot(cfg)
    bot.run_forever(once=args.once)


if __name__ == "__main__":
    main()
