"""Dedicated Broker-Agnostic MT5 NASDAQ-100 (NAS100 / US100 / USTEC) Trading Bot.

Independent from the Forex/Gold bot (uses Magic Number 26092903):
  - Auto-discovers ANY MT5 broker's Nasdaq-100 symbol (NAS100, USTEC, US100,
    US100.cash, NDX100, USTECH, NQ100, USA100, etc.)
  - Runs the DST-aware NY Cash Session Dual-Engine strategy:
      * Engine A (09:45-12:00 ET): 15-Min ORB + Session VWAP + Retest / Displacement
      * Engine B (10:15-15:00 ET): NY Session VWAP + EMA(20) Trend Pullback
  - Enforces daily trade cap (max 2/day) and consecutive-loss whipsaw lockout (2 losses)
  - Manages every trade from entry to exit: hard SL/TP, +1.0R 50% partial + BE,
    ATR + M5 EMA(9) runner trail, failed-breakout time stop, USD high-impact news exit,
    flash-volatility shock exit, and mandatory 15:50 ET end-of-day flatten
"""

from __future__ import annotations

import argparse
import logging
import os
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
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
)
from .strategies.mtf_pullback import (
    check_m15_trend_direction,
    ema_series,
    wilder_atr_series,
)
from .strategies.nasdaq_orb_vwap import (
    NasdaqMarketSnapshot,
    NasdaqORBVWAPStrategy,
    NasdaqStrategyConfig,
    NasdaqTradeManager,
    NasdaqTradeManagerConfig,
    compute_opening_range,
    compute_session_vwap,
    to_new_york_time,
)
from .trade_manager import ManagementActionType

LOG = logging.getLogger("jervis.nasdaq_bot")


@dataclass(frozen=True, slots=True)
class NasdaqBotConfig:
    canonical_symbol: str = "NAS100"
    broker_symbol_override: str = ""
    auto_trade: bool = False
    allow_live: bool = False
    risk_per_trade_fraction: float = 0.005  # 0.5% risk per trade
    max_trades_per_day: int = 2
    max_losses_per_day: int = 2
    max_daily_loss_fraction: float = 0.015  # 1.5% daily loss stop
    max_weekly_loss_fraction: float = 0.035  # 3.5% weekly loss stop
    max_drawdown_fraction: float = 0.07  # 7% peak-equity drawdown stop
    poll_seconds: float = 3.0
    max_bar_age_seconds: int = 45
    enable_session_filter: bool = True
    enable_news_guard: bool = True
    news_block_before_minutes: int = 30
    news_exit_before_minutes: int = 15
    news_block_after_minutes: int = 20
    enable_eod_flatten: bool = True
    post_loss_cooldown_minutes: int = 30
    magic_number: int = 26092903  # Distinct from Forex/Gold bot (26092902)
    terminal_path: str | None = None
    server_filter: str = ""
    news_cache_path: Path = Path("logs/nasdaq_news_calendar_cache.json")


class JervisNasdaqBot:
    """Full-lifecycle broker-agnostic MT5 NASDAQ-100 trading engine."""

    def __init__(
        self,
        config: NasdaqBotConfig,
        *,
        client: UniversalMT5Client | None = None,
        strategy: NasdaqORBVWAPStrategy | None = None,
        news_guard: EconomicNewsGuard | None = None,
        flash_guard: FlashVolatilityGuard | None = None,
        trade_manager: NasdaqTradeManager | None = None,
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
        self.strategy = strategy or NasdaqORBVWAPStrategy(
            NasdaqStrategyConfig(enable_session_filter=config.enable_session_filter)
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
        self.flash_guard = flash_guard or FlashVolatilityGuard(
            spread_spike_multiplier=3.5,
            range_atr_multiplier=3.0,
            cooldown_minutes=15,
        )
        self.trade_manager = trade_manager or NasdaqTradeManager(
            NasdaqTradeManagerConfig(enable_eod_flatten=config.enable_eod_flatten)
        )
        self.broker_symbol: str = ""
        self._last_m5_bar_seen: datetime | None = None
        self._peak_equity: float = 0.0
        self._session_date_et: date | None = None
        self._trades_today: int = 0

    def connect_and_discover(self) -> str:
        account = self.client.connect()
        self._peak_equity = float(account.equity)
        if self.config.broker_symbol_override.strip():
            sym = self.config.broker_symbol_override.strip()
            if not self.client.terminal.symbol_select(sym, True):
                raise MT5AdapterError(f"configured NASDAQ symbol '{sym}' not available on broker")
            self.broker_symbol = sym
        else:
            resolved = self.client.discover_symbols((self.config.canonical_symbol,))
            if self.config.canonical_symbol not in resolved:
                raise MT5AdapterError(
                    "Could not auto-discover a NASDAQ-100 symbol (NAS100/USTEC/US100/NDX100) "
                    "on this MT5 broker. Pass --broker-symbol if your broker uses a custom name."
                )
            self.broker_symbol = resolved[self.config.canonical_symbol]
        LOG.info(
            "Connected Jervis NASDAQ Bot to server=%s login=%d (%s, %s, equity=%.2f) "
            "| symbol=%s->%s | auto_trade=%s",
            account.server,
            account.login,
            "DEMO" if account.is_demo else "LIVE",
            account.currency,
            float(account.equity),
            self.config.canonical_symbol,
            self.broker_symbol,
            self.config.auto_trade,
        )
        return self.broker_symbol

    def _reset_daily_counters_if_new_session(self, now: datetime) -> None:
        ny_date = to_new_york_time(now).date()
        if self._session_date_et != ny_date:
            self._session_date_et = ny_date
            self._trades_today = 0

    def _ny_session_day_start_utc(self, now: datetime) -> datetime:
        ny_now = to_new_york_time(now)
        ny_midnight = datetime(
            ny_now.year, ny_now.month, ny_now.day, 0, 0, tzinfo=ny_now.tzinfo
        )
        return ny_midnight.astimezone(UTC)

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

        ny_day_start = self._ny_session_day_start_utc(now)
        today_start = datetime.combine(now.astimezone(UTC).date(), datetime_time.min, tzinfo=UTC)
        week_start = today_start - timedelta(days=today_start.weekday())
        daily_pnl = self.client.closed_pnl_since(ny_day_start, now)
        if daily_pnl <= -balance * self.config.max_daily_loss_fraction:
            return False, f"daily loss limit hit ({daily_pnl:.2f})"
        weekly_pnl = self.client.closed_pnl_since(week_start, now)
        if weekly_pnl <= -balance * self.config.max_weekly_loss_fraction:
            return False, f"weekly loss limit hit ({weekly_pnl:.2f})"

        broker_entries_today = self.client.count_entries_since(
            ny_day_start, now, magic_number=self.config.magic_number
        )
        self._trades_today = max(self._trades_today, broker_entries_today)
        if self._trades_today >= self.config.max_trades_per_day:
            cap = self.config.max_trades_per_day
            return False, f"daily trade cap reached ({self._trades_today}/{cap})"
        if self.config.max_losses_per_day > 0:
            losses_today = self.client.count_losses_since(
                ny_day_start, now, magic_number=self.config.magic_number
            )
            if losses_today >= self.config.max_losses_per_day:
                return False, f"daily loss lockout reached ({losses_today} losses)"
        return True, "ok"

    def manage_open_positions(self, now: datetime) -> list[str]:
        """Manage all open NASDAQ positions (USD news exit, EOD flatten, BE, partial, trail)."""
        events: list[str] = []
        positions = self.client.get_managed_positions(
            canonical_by_broker={self.broker_symbol: self.config.canonical_symbol},
            only_own_magic=True,
        )
        self.trade_manager.forget_closed_tickets({p.ticket for p in positions})
        if not positions:
            return events

        m5_bars = self.client.get_bars(self.broker_symbol, "M5", limit=120, include_forming=True)
        m15_bars = self.client.get_bars(self.broker_symbol, "M15", limit=70)
        if len(m5_bars) < 20 or len(m15_bars) < 55:
            return events

        completed_m5 = m5_bars[:-1]
        forming_m5 = m5_bars[-1].candle
        completed_candles = [b.candle for b in completed_m5]
        atr_list = wilder_atr_series(completed_candles, 14)
        m5_atr = atr_list[-1] if atr_list else 0.0
        ema9_list = ema_series([c.close for c in completed_candles], 9)
        m5_ema9 = ema9_list[-1] if ema9_list else None
        m15_dir = check_m15_trend_direction([b.candle for b in m15_bars])

        session_date = to_new_york_time(now).date()
        vwap_pts = compute_session_vwap(completed_m5, session_date_et=session_date)
        session_vwap = vwap_pts[-1][1] if vwap_pts else None
        opening_range = compute_opening_range(completed_m5, session_date_et=session_date)
        news_dec = self.news_guard.evaluate(self.config.canonical_symbol, now)

        for pos in positions:
            try:
                shock = self.flash_guard.evaluate(
                    symbol=self.config.canonical_symbol,
                    now=now,
                    current_spread=pos.ask - pos.bid,
                    max_normal_spread=self.strategy.config.max_spread_points,
                    live_bar_range=forming_m5.high - forming_m5.low,
                    m5_atr=m5_atr,
                )
                adverse_shock = shock.triggered and (
                    (pos.direction == Direction.BULLISH and forming_m5.close < forming_m5.open)
                    or (pos.direction == Direction.BEARISH and forming_m5.close > forming_m5.open)
                )
                recent_5 = completed_candles[-5:]
                chandelier = (
                    max(c.high for c in recent_5)
                    if pos.direction == Direction.BULLISH
                    else min(c.low for c in recent_5)
                )
                action = self.trade_manager.evaluate(
                    pos,
                    now=now,
                    m5_atr=m5_atr,
                    session_vwap=session_vwap,
                    opening_range=opening_range,
                    m5_ema9=m5_ema9,
                    m15_direction=m15_dir,
                    news_decision=news_dec,
                    flash_shock_adverse=adverse_shock,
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
                    msg = f"CLOSED {pos.canonical_symbol} #{pos.ticket}: {action.reason}"
                    LOG.warning(msg)
                    events.append(msg)

                elif action.action == ManagementActionType.PARTIAL_CLOSE_AND_BE:
                    if action.close_volume and action.close_volume > 0:
                        self.client.close_position(
                            ticket=pos.ticket,
                            broker_symbol=pos.broker_symbol,
                            direction=pos.direction,
                            volume=action.close_volume,
                            comment="Jervis NQ Partial",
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
                        f"PARTIAL+BE {pos.canonical_symbol} #{pos.ticket}: "
                        f"closed {action.close_volume}, SL->{action.new_sl}"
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
                LOG.warning("NASDAQ management error #%d: %s", pos.ticket, exc)
        return events

    def scan_for_entry(self, now: datetime) -> list[str]:
        """Evaluate completed M5 bar for NASDAQ ORB+VWAP or VWAP pullback setup."""
        events: list[str] = []
        self._reset_daily_counters_if_new_session(now)

        # Only allow one open NASDAQ position at a time
        existing = self.client.get_managed_positions(
            canonical_by_broker={self.broker_symbol: self.config.canonical_symbol},
            only_own_magic=True,
        )
        if existing:
            return events

        news_dec = self.news_guard.evaluate(self.config.canonical_symbol, now)
        if news_dec.action != NewsAction.ALLOW:
            LOG.info("NASDAQ entry blocked by news guard: %s", news_dec.reason)
            return events
        if self.client.last_loss_closed_within(
            self.broker_symbol,
            now_utc=now,
            cooldown_minutes=self.config.post_loss_cooldown_minutes,
        ):
            LOG.info("NASDAQ entry paused: post-loss cooldown active")
            return events

        m5_bars = self.client.get_bars(self.broker_symbol, "M5", limit=140)
        if len(m5_bars) < 60:
            return events
        latest_bar_time = m5_bars[-1].opened_at
        if self._last_m5_bar_seen == latest_bar_time:
            return events
        self._last_m5_bar_seen = latest_bar_time

        if self.config.max_bar_age_seconds > 0:
            bar_age = (now - (latest_bar_time + timedelta(minutes=5))).total_seconds()
            if bar_age > self.config.max_bar_age_seconds:
                LOG.info(
                    "Skipping stale NASDAQ M5 bar (age=%.0fs > %ds)",
                    bar_age,
                    self.config.max_bar_age_seconds,
                )
                return events

        h1_bars = self.client.get_bars(self.broker_symbol, "H1", limit=260)
        m15_bars = self.client.get_bars(self.broker_symbol, "M15", limit=120)
        pdh: float | None = None
        pdl: float | None = None
        try:
            d1_bars = self.client.get_bars(self.broker_symbol, "D1", limit=2)
            if d1_bars:
                pdh = d1_bars[-1].candle.high
                pdl = d1_bars[-1].candle.low
        except Exception:
            pass
        quote = self.client.get_live_quote(self.broker_symbol)
        info = self.client.terminal.symbol_info(self.broker_symbol)
        digits = int(getattr(info, "digits", 2)) if info is not None else 2

        snapshot = NasdaqMarketSnapshot(
            symbol=self.config.canonical_symbol,
            timestamp=now,
            bid=quote.bid,
            ask=quote.ask,
            h1_bars=h1_bars,
            m15_bars=m15_bars,
            m5_bars=m5_bars,
            digits=digits,
            prev_day_high=pdh,
            prev_day_low=pdl,
        )
        decision = self.strategy.analyze(snapshot)
        LOG.info(
            "NASDAQ M5 %s state=%s vwap=%s or=%s-%s reasons=%s",
            self.broker_symbol,
            decision.state,
            decision.evidence.get("session_vwap", "-"),
            decision.evidence.get("or_low", "-"),
            decision.evidence.get("or_high", "-"),
            decision.reasons,
        )
        if decision.proposal is None:
            return events

        # Re-check open positions right before sending order to guard against duplicates
        if self.client.get_managed_positions(
            canonical_by_broker={self.broker_symbol: self.config.canonical_symbol},
            only_own_magic=True,
        ):
            return events

        proposal = decision.proposal
        risk_ok, risk_reason = self._risk_circuit_breakers_ok(now)
        if not risk_ok:
            msg = f"NASDAQ entry blocked by risk gate: {risk_reason}"
            LOG.warning(msg)
            events.append(msg)
            return events

        account = self.client.account_status()
        entry_f = float(proposal.entry)
        sl_f = float(proposal.stop_loss)
        tp_f = float(proposal.take_profit)
        volume, risk_cash = calculate_broker_risk_volume(
            self.client.terminal,
            broker_symbol=self.broker_symbol,
            direction=proposal.direction,
            entry=entry_f,
            stop_loss=sl_f,
            equity=float(account.equity),
            risk_fraction=self.config.risk_per_trade_fraction,
        )
        if volume <= 0:
            LOG.warning("NASDAQ skipped: broker minimum volume exceeds risk budget")
            return events

        if not self.config.auto_trade:
            msg = (
                f"[DRY-RUN NASDAQ] {proposal.direction.value.upper()} {self.broker_symbol} "
                f"vol={volume:.2f} entry={entry_f} SL={sl_f} TP={tp_f} "
                f"setup={proposal.setup_id} risk={risk_cash:.2f} {account.currency}"
            )
            LOG.info(msg)
            events.append(msg)
            return events

        res = self.client.open_position(
            broker_symbol=self.broker_symbol,
            direction=proposal.direction,
            volume=volume,
            stop_loss=sl_f,
            take_profit=tp_f,
            comment=f"Jervis NQ {proposal.setup_id}"[:31],
        )
        ticket = int(getattr(res, "order", 0) or getattr(res, "deal", 0))
        if ticket > 0:
            self.trade_manager.register_position(ticket, abs(entry_f - sl_f))
        self._trades_today += 1
        msg = (
            f"OPENED NASDAQ {proposal.direction.value.upper()} {self.broker_symbol} "
            f"ticket={ticket} vol={volume:.2f} entry={entry_f} SL={sl_f} TP={tp_f} "
            f"risk={risk_cash:.2f} {account.currency}"
        )
        LOG.info(msg)
        events.append(msg)
        return events

    def run_cycle(self, now: datetime | None = None) -> tuple[list[str], list[str]]:
        ts = (now or datetime.now(UTC)).astimezone(UTC)
        mgmt = self.manage_open_positions(ts)
        entries = self.scan_for_entry(ts)
        return mgmt, entries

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
        description="Jervis Dedicated Broker-Agnostic MT5 NASDAQ-100 Trading Bot"
    )
    parser.add_argument("--once", action="store_true", help="Run one cycle and exit")
    parser.add_argument("--poll-seconds", type=float, default=3.0)
    parser.add_argument(
        "--auto-trade",
        action="store_true",
        default=os.getenv("TRADING_PLATFORM_DEMO_AUTO_TRADE", "").lower() == "true",
        help="Enable live order execution & trade management",
    )
    parser.add_argument(
        "--allow-live",
        action="store_true",
        default=os.getenv("JERVIS_ALLOW_LIVE", "").lower() == "true",
        help="Allow real/live MT5 accounts (default: Demo-only safety lock)",
    )
    parser.add_argument(
        "--broker-symbol",
        type=str,
        default="",
        help="Optional explicit broker symbol (leave blank to auto-discover NAS100/USTEC/US100)",
    )
    parser.add_argument(
        "--risk", type=float, default=0.005, help="Equity fraction risked per trade"
    )
    parser.add_argument("--max-trades-day", type=int, default=2, help="Max trades per NY session")
    parser.add_argument("--no-session-filter", action="store_true")
    parser.add_argument("--no-news-guard", action="store_true")
    parser.add_argument(
        "--terminal-path",
        type=str,
        default=os.getenv("TRADING_PLATFORM_MT5_TERMINAL_PATH") or None,
    )
    parser.add_argument("--server", type=str, default="")
    args = parser.parse_args()

    if not 1.0 <= args.poll_seconds <= 300.0:
        parser.error("--poll-seconds must be between 1 and 300")
    if not 0.0005 <= args.risk <= 0.02:
        parser.error("--risk must be between 0.0005 and 0.02")

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
    )
    cfg = NasdaqBotConfig(
        broker_symbol_override=args.broker_symbol,
        auto_trade=args.auto_trade,
        allow_live=args.allow_live,
        risk_per_trade_fraction=args.risk,
        max_trades_per_day=args.max_trades_day,
        poll_seconds=args.poll_seconds,
        enable_session_filter=not args.no_session_filter,
        enable_news_guard=not args.no_news_guard,
        terminal_path=args.terminal_path,
        server_filter=args.server,
    )
    JervisNasdaqBot(cfg).run_forever(once=args.once)


if __name__ == "__main__":
    main()
