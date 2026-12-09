"""Centralized Macro & Economic Calendar News Hub.

Provides unified high-impact news blackout windows (entry block + proactive pre-news exit)
across all bots and asset classes (Forex, Metals, Indices, Crypto, Equities).
"""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from ..domain.instruments import InstrumentRegistry
from ..domain.models import utc_now_iso

FF_CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"


def _parse_utc(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


@dataclass(slots=True)
class NewsConfig:
    """Configurable blackout and proactive pre-news exit timing windows."""

    enabled: bool = True
    pre_entry_blackout_minutes: int = 30
    post_entry_blackout_minutes: int = 20
    pre_exit_minutes: int = 15
    block_medium_impact: bool = False
    auto_fetch_remote: bool = False  # Off by default in sandbox/tests; opt-in for live ops
    cache_ttl_minutes: int = 180

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "pre_entry_blackout_minutes": self.pre_entry_blackout_minutes,
            "post_entry_blackout_minutes": self.post_entry_blackout_minutes,
            "pre_exit_minutes": self.pre_exit_minutes,
            "block_medium_impact": self.block_medium_impact,
            "auto_fetch_remote": self.auto_fetch_remote,
            "cache_ttl_minutes": self.cache_ttl_minutes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NewsConfig:
        base = cls()
        return cls(
            enabled=bool(data.get("enabled", base.enabled)),
            pre_entry_blackout_minutes=int(
                data.get("pre_entry_blackout_minutes", base.pre_entry_blackout_minutes)
            ),
            post_entry_blackout_minutes=int(
                data.get("post_entry_blackout_minutes", base.post_entry_blackout_minutes)
            ),
            pre_exit_minutes=int(data.get("pre_exit_minutes", base.pre_exit_minutes)),
            block_medium_impact=bool(data.get("block_medium_impact", base.block_medium_impact)),
            auto_fetch_remote=bool(data.get("auto_fetch_remote", base.auto_fetch_remote)),
            cache_ttl_minutes=int(data.get("cache_ttl_minutes", base.cache_ttl_minutes)),
        )


@dataclass(slots=True)
class NewsEvent:
    """Canonical macro / central bank / earnings calendar event."""

    event_id: str
    title: str
    currency: str  # "USD", "EUR", "GBP", "JPY", "CAD", "AUD", "CHF", "ALL"
    impact: str  # "HIGH" | "MEDIUM" | "LOW"
    scheduled_utc: str
    source: str = "custom"  # "forexfactory" | "custom" | "sandbox"
    forecast: str = ""
    previous: str = ""
    notes: str = ""

    def to_dict(self, *, now_utc: datetime | None = None) -> dict[str, Any]:
        dt = _parse_utc(self.scheduled_utc)
        ref = now_utc or datetime.now(UTC)
        mins = round((dt - ref).total_seconds() / 60.0, 1) if dt is not None else None
        return {
            "event_id": self.event_id,
            "title": self.title,
            "currency": self.currency.upper(),
            "impact": self.impact.upper(),
            "scheduled_utc": self.scheduled_utc,
            "minutes_until": mins,
            "source": self.source,
            "forecast": self.forecast,
            "previous": self.previous,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> NewsEvent:
        return cls(
            event_id=str(raw.get("event_id") or f"news_{uuid.uuid4().hex[:10]}"),
            title=str(raw["title"]),
            currency=str(raw.get("currency", "USD")).upper(),
            impact=str(raw.get("impact", "HIGH")).upper(),
            scheduled_utc=str(raw["scheduled_utc"]),
            source=str(raw.get("source", "custom")),
            forecast=str(raw.get("forecast", "")),
            previous=str(raw.get("previous", "")),
            notes=str(raw.get("notes", "")),
        )


@dataclass(slots=True)
class NewsHubSnapshot:
    """Evaluated live status of the centralized news calendar."""

    enabled: bool
    blackout_currencies: list[str]
    exit_currencies: list[str]
    active_events: list[dict[str, Any]]
    upcoming_events: list[dict[str, Any]]
    next_high_impact: dict[str, Any] | None
    last_refresh_utc: str
    last_refresh_error: str
    total_events_loaded: int
    evaluated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "blackout_currencies": list(self.blackout_currencies),
            "exit_currencies": list(self.exit_currencies),
            "active_events": list(self.active_events),
            "upcoming_events": list(self.upcoming_events),
            "next_high_impact": self.next_high_impact,
            "last_refresh_utc": self.last_refresh_utc,
            "last_refresh_error": self.last_refresh_error,
            "total_events_loaded": self.total_events_loaded,
            "evaluated_at": self.evaluated_at,
        }


class NewsCalendarHub:
    """Centralized economic calendar manager with disk cache and custom event support."""

    def __init__(
        self,
        *,
        cache_path: Path,
        config: NewsConfig | None = None,
        custom_events: list[NewsEvent] | None = None,
    ) -> None:
        self.cache_path = cache_path.resolve()
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.config = config or NewsConfig()
        self._lock = threading.RLock()
        self._remote_events: list[NewsEvent] = []
        self._custom_events: dict[str, NewsEvent] = {e.event_id: e for e in (custom_events or [])}
        self._last_refresh_utc: str = ""
        self._last_refresh_dt: datetime | None = None
        self._last_attempt_dt: datetime | None = None
        self._refresh_in_flight: bool = False
        self._last_refresh_error: str = ""
        self._load_disk_cache()

    def _load_disk_cache(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
            items = raw.get("events", []) if isinstance(raw, dict) else []
            self._remote_events = [NewsEvent.from_dict(x) for x in items if isinstance(x, dict)]
            self._last_refresh_utc = str(raw.get("fetched_at", ""))
            self._last_refresh_dt = _parse_utc(self._last_refresh_utc)
        except (OSError, json.JSONDecodeError, KeyError, ValueError):
            self._remote_events = []

    def _save_disk_cache(self) -> None:
        payload = {
            "fetched_at": self._last_refresh_utc,
            "events": [e.to_dict() for e in self._remote_events],
        }
        try:
            self.cache_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except OSError:
            pass

    def seed_sample_calendar(self, *, now_utc: datetime | None = None) -> None:
        """Seed realistic upcoming weekly macro events for Sandbox mode (never triggers immediate false halt)."""
        ref = now_utc or datetime.now(UTC)
        samples = [
            NewsEvent(
                event_id="sample_usd_cpi",
                title="US Core CPI m/m",
                currency="USD",
                impact="HIGH",
                scheduled_utc=(ref + timedelta(hours=5, minutes=30))
                .isoformat()
                .replace("+00:00", "Z"),
                source="sandbox",
                forecast="0.3%",
                previous="0.3%",
                notes="Major USD / Gold / NASDAQ volatility catalyst",
            ),
            NewsEvent(
                event_id="sample_eur_ecb",
                title="ECB Press Conference",
                currency="EUR",
                impact="HIGH",
                scheduled_utc=(ref + timedelta(hours=9, minutes=15))
                .isoformat()
                .replace("+00:00", "Z"),
                source="sandbox",
                notes="Affects EURUSD, EURGBP, EURJPY",
            ),
            NewsEvent(
                event_id="sample_gbp_pmi",
                title="UK Flash Services PMI",
                currency="GBP",
                impact="MEDIUM",
                scheduled_utc=(ref + timedelta(hours=3, minutes=45))
                .isoformat()
                .replace("+00:00", "Z"),
                source="sandbox",
                forecast="52.4",
                previous="52.0",
            ),
            NewsEvent(
                event_id="sample_usd_nfp",
                title="US Non-Farm Employment Change (NFP)",
                currency="USD",
                impact="HIGH",
                scheduled_utc=(ref + timedelta(hours=26)).isoformat().replace("+00:00", "Z"),
                source="sandbox",
                forecast="195K",
                previous="212K",
            ),
        ]
        with self._lock:
            for ev in samples:
                self._custom_events.setdefault(ev.event_id, ev)

    def add_event(self, event: NewsEvent) -> NewsEvent:
        with self._lock:
            self._custom_events[event.event_id] = event
            return event

    def remove_event(self, event_id: str) -> bool:
        with self._lock:
            return self._custom_events.pop(event_id, None) is not None

    def list_custom_events(self) -> list[NewsEvent]:
        with self._lock:
            return list(self._custom_events.values())

    def refresh_remote(self, *, timeout_seconds: float = 6.0) -> tuple[bool, str]:
        """Fetch live weekly ForexFactory JSON calendar and cache it locally."""
        try:
            resp = httpx.get(
                FF_CALENDAR_URL,
                timeout=timeout_seconds,
                headers={"User-Agent": "JervisTradingOS/2.0"},
            )
            resp.raise_for_status()
            rows = resp.json()
            if not isinstance(rows, list):
                raise ValueError("Unexpected calendar payload format")
            parsed: list[NewsEvent] = []
            for idx, row in enumerate(rows):
                if not isinstance(row, dict):
                    continue
                impact = str(row.get("impact", "")).upper()
                if impact not in ("HIGH", "MEDIUM", "LOW"):
                    continue
                date_raw = str(row.get("date", ""))
                dt = _parse_utc(date_raw)
                if dt is None:
                    continue
                parsed.append(
                    NewsEvent(
                        event_id=f"ff_{dt.strftime('%Y%m%d%H%M')}_{idx}",
                        title=str(row.get("title", "Economic Release")).strip(),
                        currency=str(row.get("country", "USD")).upper().strip(),
                        impact=impact,
                        scheduled_utc=dt.isoformat().replace("+00:00", "Z"),
                        source="forexfactory",
                        forecast=str(row.get("forecast", "")),
                        previous=str(row.get("previous", "")),
                    )
                )
            with self._lock:
                self._remote_events = parsed
                self._last_refresh_dt = datetime.now(UTC)
                self._last_refresh_utc = self._last_refresh_dt.isoformat().replace("+00:00", "Z")
                self._last_refresh_error = ""
                self._save_disk_cache()
            return True, f"Loaded {len(parsed)} calendar events"
        except Exception as exc:
            with self._lock:
                self._last_attempt_dt = datetime.now(UTC)
                self._last_refresh_error = str(exc)
            return False, str(exc)

    def maybe_auto_refresh(self, *, now_utc: datetime | None = None) -> None:
        """Non-blocking auto-refresh with 10-minute failure backoff so supervisor._lock never stalls."""
        if not self.config.auto_fetch_remote:
            return
        ref = now_utc or datetime.now(UTC)
        with self._lock:
            if self._refresh_in_flight:
                return
            if (
                self._last_attempt_dt is not None
                and (ref - self._last_attempt_dt).total_seconds() < 600.0
            ):
                return
            stale = (
                self._last_refresh_dt is None
                or (ref - self._last_refresh_dt).total_seconds()
                >= self.config.cache_ttl_minutes * 60
            )
            if not stale:
                return
            self._refresh_in_flight = True
            self._last_attempt_dt = ref

        def _bg_refresh() -> None:
            try:
                self.refresh_remote()
            finally:
                with self._lock:
                    self._refresh_in_flight = False

        threading.Thread(target=_bg_refresh, name="jervis-news-hub-refresh", daemon=True).start()

    def affected_currencies_for_symbol(
        self, canonical_symbol: str, registry: InstrumentRegistry
    ) -> set[str]:
        """Determine which macro calendar currencies affect a multi-asset symbol."""
        spec = registry.get(canonical_symbol)
        currencies: set[str] = set()
        for leg in spec.exposure_legs:
            if leg.kind == "currency":
                currencies.add(leg.factor.upper())
        if spec.quote_asset in ("USD", "USDT", "USDC"):
            currencies.add("USD")
        if spec.base_asset in ("EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD", "USD"):
            currencies.add(spec.base_asset)
        return currencies

    def evaluate(self, *, now_utc: datetime | None = None) -> NewsHubSnapshot:
        """Compute active blackout currencies, proactive exit currencies, and upcoming countdowns."""
        ref = now_utc or datetime.now(UTC)
        with self._lock:
            all_events = [*self._remote_events, *self._custom_events.values()]

        blackout_currencies: set[str] = set()
        exit_currencies: set[str] = set()
        active_events: list[dict[str, Any]] = []
        upcoming: list[tuple[datetime, NewsEvent]] = []

        pre_entry = timedelta(minutes=self.config.pre_entry_blackout_minutes)
        post_entry = timedelta(minutes=self.config.post_entry_blackout_minutes)
        pre_exit = timedelta(minutes=self.config.pre_exit_minutes)
        post_exit = timedelta(minutes=2)

        for ev in all_events:
            dt = _parse_utc(ev.scheduled_utc)
            if dt is None:
                continue

            impact = ev.impact.upper()
            title_u = ev.title.upper()
            is_bond_auction = any(
                skip in title_u for skip in ("AUCTION", "T-BILL", "BOND SALE", "TREASURY BILL")
            )
            is_tier1_shock = (not is_bond_auction) and (
                ev.source == "custom"
                or any(
                    kw in title_u
                    for kw in (
                        "NFP",
                        "NONFARM",
                        "NON-FARM",
                        "PAYROLL",
                        "CPI",
                        "CONSUMER PRICE",
                        "INFLATION",
                        "FOMC",
                        "INTEREST RATE",
                        "RATE DECISION",
                        "MONETARY POLICY",
                        "PRESS CONFERENCE",
                        "FED ",
                        "ECB ",
                        "BOE ",
                        "BOJ ",
                        "SNB ",
                        "BOC ",
                        "RBA ",
                        "POWELL",
                        "LAGARDE",
                        "BAILEY",
                        "UEDA",
                        "GDP",
                        "GROSS DOMESTIC",
                        "PCE",
                        "PPI",
                        "PRODUCER PRICE",
                        "RETAIL SALES",
                        "UNEMPLOYMENT",
                        "EMPLOYMENT CHANGE",
                        "JOBLESS",
                        "ISM ",
                    )
                )
            )
            blocks_entries = impact == "HIGH" or (
                self.config.block_medium_impact and impact == "MEDIUM"
            )
            triggers_exit = impact == "HIGH" and is_tier1_shock

            in_blackout = (
                self.config.enabled
                and blocks_entries
                and (dt - pre_entry) <= ref <= (dt + post_entry)
            )
            in_exit = (
                self.config.enabled and triggers_exit and (dt - pre_exit) <= ref <= (dt + post_exit)
            )

            if in_blackout or in_exit:
                cur = ev.currency.upper()
                if in_blackout:
                    blackout_currencies.add(cur)
                if in_exit:
                    exit_currencies.add(cur)
                ev_dict = ev.to_dict(now_utc=ref)
                ev_dict["in_entry_blackout"] = in_blackout
                ev_dict["in_pre_exit_window"] = in_exit
                active_events.append(ev_dict)

            # Include events from 30 min ago through next 7 days in upcoming feed
            if (ref - timedelta(minutes=30)) <= dt <= (ref + timedelta(days=7)):
                upcoming.append((dt, ev))

        upcoming.sort(key=lambda pair: pair[0])
        upcoming_dicts = [ev.to_dict(now_utc=ref) for _, ev in upcoming[:25]]

        next_high: dict[str, Any] | None = None
        for dt, ev in upcoming:
            if ev.impact.upper() == "HIGH" and dt >= (ref - post_entry):
                next_high = ev.to_dict(now_utc=ref)
                break

        return NewsHubSnapshot(
            enabled=self.config.enabled,
            blackout_currencies=sorted(blackout_currencies),
            exit_currencies=sorted(exit_currencies),
            active_events=active_events,
            upcoming_events=upcoming_dicts,
            next_high_impact=next_high,
            last_refresh_utc=self._last_refresh_utc,
            last_refresh_error=self._last_refresh_error,
            total_events_loaded=len(all_events),
        )
