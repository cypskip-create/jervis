"""Financial news protection and unscheduled flash-volatility circuit breaker.

Maps any broker-suffixed forex or gold symbol to its underlying currencies,
fetches and caches upcoming high-impact economic releases, blocks new entries
inside the blackout window, and triggers proactive exits on open trades just
before high-impact releases or during unexpected market shocks.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

LOG = logging.getLogger("jervis.news_guard")

DEFAULT_FOREXFACTORY_FEED = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

KNOWN_CURRENCIES: frozenset[str] = frozenset(
    {"USD", "EUR", "GBP", "JPY", "AUD", "NZD", "CAD", "CHF", "CNY"}
)


class NewsAction(StrEnum):
    ALLOW = "allow"
    BLOCK_NEW_ENTRIES = "block_new_entries"
    EXIT_OPEN_TRADES = "exit_open_trades"


@dataclass(frozen=True, slots=True)
class EconomicEvent:
    """One scheduled macroeconomic calendar release."""

    title: str
    currency: str
    impact: str  # "High", "Medium", "Low"
    scheduled_at: datetime

    def __post_init__(self) -> None:
        if self.scheduled_at.tzinfo is None or self.scheduled_at.utcoffset() is None:
            raise ValueError("scheduled_at must be timezone-aware")


@dataclass(frozen=True, slots=True)
class NewsDecision:
    """Action prescribed by the news guard for a given symbol and timestamp."""

    action: NewsAction
    reason: str
    events: tuple[EconomicEvent, ...] = ()


@dataclass(frozen=True, slots=True)
class NewsGuardConfig:
    enabled: bool = True
    block_before_minutes: int = 30
    exit_before_minutes: int = 15
    block_after_minutes: int = 20
    include_medium_impact_block: bool = False
    refresh_interval_minutes: int = 30
    feed_url: str = DEFAULT_FOREXFACTORY_FEED
    request_timeout_seconds: float = 8.0
    cache_path: Path | None = None

    def __post_init__(self) -> None:
        if self.block_before_minutes < 0 or self.exit_before_minutes < 0:
            raise ValueError("news guard minute windows must be non-negative")
        if self.exit_before_minutes > self.block_before_minutes:
            raise ValueError("exit_before_minutes should not exceed block_before_minutes")
        if self.block_after_minutes < 0:
            raise ValueError("block_after_minutes must be non-negative")


def symbol_currencies(symbol: str) -> frozenset[str]:
    """Extract relevant 3-letter currency codes from any broker symbol name.

    Examples:
        "EURUSD.raw" -> {"EUR", "USD"}
        "GBPJPYz"    -> {"GBP", "JPY"}
        "XAUUSDm"    -> {"USD"}
        "GOLD+"      -> {"USD"}
        "XAUEUR"     -> {"EUR", "USD"}
    """
    cleaned = re.sub(r"[^A-Za-z0-9]", "", symbol).upper()
    if any(
        tag in cleaned
        for tag in ("NAS100", "US100", "USTEC", "NDX", "NQ100", "USA100", "NASDAQ", "TECH100")
    ):
        return frozenset({"USD"})
    alpha = re.sub(r"[^A-Za-z]", "", symbol).upper()
    if "XAU" in alpha or "GOLD" in alpha or "XAG" in alpha or "SILVER" in alpha:
        currencies = {"USD"}
        for code in KNOWN_CURRENCIES:
            if code in alpha:
                currencies.add(code)
        return frozenset(currencies)
    if len(alpha) >= 6:
        base = alpha[:3]
        quote = alpha[3:6]
        found = {c for c in (base, quote) if c in KNOWN_CURRENCIES}
        if found:
            return frozenset(found)
    return frozenset(c for c in KNOWN_CURRENCIES if c in alpha)


def parse_forexfactory_json(raw_json: str) -> tuple[EconomicEvent, ...]:
    """Parse ForexFactory's weekly JSON feed into timezone-aware EconomicEvent objects."""
    payload = json.loads(raw_json)
    if not isinstance(payload, list):
        return ()
    events: list[EconomicEvent] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", "")).strip()
        currency = str(item.get("country", "") or item.get("currency", "")).strip().upper()
        impact = str(item.get("impact", "")).strip().title()
        date_str = str(item.get("date", "")).strip()
        if not title or not currency or not date_str:
            continue
        try:
            dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            else:
                dt = dt.astimezone(UTC)
        except ValueError:
            continue
        events.append(
            EconomicEvent(
                title=title,
                currency=currency,
                impact=impact,
                scheduled_at=dt,
            )
        )
    events.sort(key=lambda e: (e.scheduled_at, e.currency, e.title))
    return tuple(events)


def _default_fetcher(url: str, timeout: float) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "JervisTradingBot/2.0 (+economic-calendar-guard)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:  # noqa: S310
        data: bytes = response.read()
        return data.decode("utf-8", errors="replace")


class EconomicNewsGuard:
    """Cached economic calendar guard with proactive pre-news exit triggers."""

    def __init__(
        self,
        config: NewsGuardConfig | None = None,
        *,
        fetcher: Callable[[str, float], str] | None = None,
        static_events: Sequence[EconomicEvent] | None = None,
    ) -> None:
        self.config = config or NewsGuardConfig()
        self._fetcher = fetcher or _default_fetcher
        self._events: tuple[EconomicEvent, ...] = tuple(static_events or ())
        self._last_refresh: datetime | None = (
            datetime.now(UTC) if static_events is not None else None
        )
        self._static_only = static_events is not None

    def set_events(
        self, events: Sequence[EconomicEvent], *, refreshed_at: datetime | None = None
    ) -> None:
        """Replace cached events manually (useful for testing or offline schedules)."""
        self._events = tuple(sorted(events, key=lambda e: (e.scheduled_at, e.currency, e.title)))
        self._last_refresh = (refreshed_at or datetime.now(UTC)).astimezone(UTC)

    def refresh_if_needed(self, now: datetime) -> None:
        """Refresh the remote feed only when cache TTL has expired."""
        if not self.config.enabled or self._static_only:
            return
        utc_now = now.astimezone(UTC)
        if self._last_refresh is not None:
            age = (utc_now - self._last_refresh).total_seconds()
            if age < self.config.refresh_interval_minutes * 60:
                return
        try:
            raw = self._fetcher(self.config.feed_url, self.config.request_timeout_seconds)
            parsed = parse_forexfactory_json(raw)
            if parsed:
                self._events = parsed
                self._last_refresh = utc_now
                if self.config.cache_path is not None:
                    self.config.cache_path.parent.mkdir(parents=True, exist_ok=True)
                    self.config.cache_path.write_text(raw, encoding="utf-8")
                LOG.info("Refreshed economic calendar: %d events loaded", len(parsed))
        except Exception as exc:
            LOG.warning("Economic calendar refresh failed (%s); using cached events", exc)
            if not self._events and self.config.cache_path and self.config.cache_path.is_file():
                try:
                    self._events = parse_forexfactory_json(
                        self.config.cache_path.read_text(encoding="utf-8")
                    )
                except Exception:
                    pass
            # Avoid hammering endpoint on every tick if offline; retry in 5 minutes
            self._last_refresh = utc_now - timedelta(
                minutes=max(0, self.config.refresh_interval_minutes - 5)
            )

    def evaluate(self, symbol: str, now: datetime) -> NewsDecision:
        """Return whether trading on `symbol` is allowed, entry-blocked, or exit-required."""
        if not self.config.enabled:
            return NewsDecision(NewsAction.ALLOW, "news guard disabled")

        utc_now = now.astimezone(UTC)
        self.refresh_if_needed(utc_now)
        currencies = symbol_currencies(symbol)
        if not currencies:
            return NewsDecision(NewsAction.ALLOW, "no mapped news currencies")

        exit_events: list[EconomicEvent] = []
        block_events: list[EconomicEvent] = []

        for event in self._events:
            if event.currency not in currencies:
                continue
            is_high = event.impact == "High"
            is_med = event.impact == "Medium"
            if not is_high and not (self.config.include_medium_impact_block and is_med):
                continue

            minutes_until = (event.scheduled_at - utc_now).total_seconds() / 60.0
            after_min = self.config.block_after_minutes
            if is_high and -after_min <= minutes_until <= self.config.exit_before_minutes:
                exit_events.append(event)
            elif -after_min <= minutes_until <= self.config.block_before_minutes:
                block_events.append(event)

        if exit_events:
            primary = exit_events[0]
            delta = (primary.scheduled_at - utc_now).total_seconds() / 60.0
            return NewsDecision(
                action=NewsAction.EXIT_OPEN_TRADES,
                reason=f"High-impact {primary.currency} news ({primary.title}) in {delta:+.1f}m",
                events=tuple(exit_events),
            )
        if block_events:
            primary = block_events[0]
            delta = (primary.scheduled_at - utc_now).total_seconds() / 60.0
            return NewsDecision(
                action=NewsAction.BLOCK_NEW_ENTRIES,
                reason=(
                    f"{primary.impact}-impact {primary.currency} news "
                    f"({primary.title}) in {delta:+.1f}m"
                ),
                events=tuple(block_events),
            )
        return NewsDecision(NewsAction.ALLOW, "no imminent high-impact news")


@dataclass(frozen=True, slots=True)
class FlashShockStatus:
    triggered: bool
    reason: str
    cooldown_until: datetime | None = None


class FlashVolatilityGuard:
    """Detects unscheduled breaking news / sudden flash shocks via spread & bar range."""

    def __init__(
        self,
        *,
        spread_spike_multiplier: float = 3.5,
        range_atr_multiplier: float = 3.0,
        cooldown_minutes: int = 15,
    ) -> None:
        self.spread_spike_multiplier = spread_spike_multiplier
        self.range_atr_multiplier = range_atr_multiplier
        self.cooldown_minutes = cooldown_minutes
        self._cooldowns: dict[str, datetime] = {}

    def evaluate(
        self,
        *,
        symbol: str,
        now: datetime,
        current_spread: float,
        max_normal_spread: float,
        live_bar_range: float,
        m5_atr: float,
    ) -> FlashShockStatus:
        """Check for abnormal spread explosion or single-bar shock move."""
        utc_now = now.astimezone(UTC)
        spike_limit = max_normal_spread * self.spread_spike_multiplier
        if max_normal_spread > 0 and current_spread >= spike_limit:
            until = utc_now + timedelta(minutes=self.cooldown_minutes)
            self._cooldowns[symbol] = until
            return FlashShockStatus(
                True,
                (
                    f"flash spread spike ({current_spread:.5f} >= "
                    f"{self.spread_spike_multiplier}x limit)"
                ),
                until,
            )
        if m5_atr > 0 and live_bar_range >= m5_atr * self.range_atr_multiplier:
            until = utc_now + timedelta(minutes=self.cooldown_minutes)
            self._cooldowns[symbol] = until
            return FlashShockStatus(
                True,
                f"flash volatility bar ({live_bar_range / m5_atr:.1f}x M5 ATR)",
                until,
            )
        cooldown_until = self._cooldowns.get(symbol)
        if cooldown_until is not None and utc_now < cooldown_until:
            return FlashShockStatus(True, "post-shock cooldown active", cooldown_until)
        return FlashShockStatus(False, "volatility normal")
