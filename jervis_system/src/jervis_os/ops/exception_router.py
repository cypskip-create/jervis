"""Management-by-Exception 4-Tier Escalation Router (T0 Silent -> T3 P0 Human Page).

Eliminates alert fatigue by ensuring:
  - T0: Silent autonomous handling (timeline log only, zero pings)
  - T1: Batched into ONE calm daily/weekly digest
  - T2: Silent Advisory Inbox item (visible in Observatory, no urgent phone buzz)
  - T3: Immediate P0 Critical Human Escalation (only for genuine emergencies)
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ..domain.models import AlertSeverity, utc_now_iso
from .notifications import AlertDispatcher


class ExceptionTier(StrEnum):
    T0_SILENT = "T0"
    T1_DIGEST = "T1"
    T2_ADVISORY = "T2"
    T3_P0_CRITICAL = "T3"


@dataclass(slots=True)
class ExceptionItem:
    exception_id: str
    tier: ExceptionTier
    code: str
    subject: str
    title: str
    detail: str
    status: str = "OPEN"  # "OPEN" | "ACKNOWLEDGED" | "RESOLVED"
    created_at: str = field(default_factory=utc_now_iso)
    resolved_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "exception_id": self.exception_id,
            "tier": self.tier.value,
            "code": self.code,
            "subject": self.subject,
            "title": self.title,
            "detail": self.detail,
            "status": self.status,
            "created_at": self.created_at,
            "resolved_at": self.resolved_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExceptionItem:
        return cls(
            exception_id=str(data["exception_id"]),
            tier=ExceptionTier(str(data.get("tier", "T2"))),
            code=str(data.get("code", "GENERAL")),
            subject=str(data.get("subject", "system")),
            title=str(data.get("title", "")),
            detail=str(data.get("detail", "")),
            status=str(data.get("status", "OPEN")),
            created_at=str(data.get("created_at", utc_now_iso())),
            resolved_at=str(data.get("resolved_at", "")),
        )


class ExceptionRouter:
    """Routes system events strictly by T0-T3 tier and manages the Exception-Only Inbox."""

    def __init__(self, *, notifier: AlertDispatcher) -> None:
        self.notifier = notifier
        self._lock = threading.RLock()
        self._inbox: dict[str, ExceptionItem] = {}
        self._digest_buffer: list[str] = []
        self._tier_counts: dict[str, int] = {"T0": 0, "T1": 0, "T2": 0, "T3": 0}

    def route(
        self,
        *,
        tier: str | ExceptionTier,
        code: str,
        subject: str,
        title: str,
        detail: str,
    ) -> ExceptionItem | None:
        resolved_tier = tier if isinstance(tier, ExceptionTier) else ExceptionTier(str(tier).upper())
        with self._lock:
            self._tier_counts[resolved_tier.value] = (
                self._tier_counts.get(resolved_tier.value, 0) + 1
            )
            if resolved_tier is ExceptionTier.T0_SILENT:
                return None

            if resolved_tier is ExceptionTier.T1_DIGEST:
                self._digest_buffer.append(f"[{code}] {title}: {detail}")
                if len(self._digest_buffer) > 80:
                    self._digest_buffer = self._digest_buffer[-80:]
                return None

            # T2 Advisory & T3 P0 Critical land in the Exception-Only Inbox (deduped by code+subject)
            dedup_key = f"{resolved_tier.value}:{code}:{subject}"
            existing = self._inbox.get(dedup_key)
            if existing is not None and existing.status == "OPEN":
                existing.detail = detail
                return existing

            item = ExceptionItem(
                exception_id=f"exc_{uuid.uuid4().hex[:10]}",
                tier=resolved_tier,
                code=code,
                subject=subject,
                title=title,
                detail=detail,
            )
            self._inbox[dedup_key] = item

            # ONLY T3 P0 Critical triggers an immediate urgent external page!
            if resolved_tier is ExceptionTier.T3_P0_CRITICAL:
                self.notifier.dispatch(
                    alert_key=f"p0:{dedup_key}",
                    title=f"P0 ACTION REQUIRED: {title}",
                    message=f"[{subject}] {detail}",
                    severity=AlertSeverity.CRITICAL,
                    bypass_cooldown=True,
                )
            return item

    def acknowledge(self, exception_id: str) -> ExceptionItem | None:
        with self._lock:
            for item in self._inbox.values():
                if item.exception_id == exception_id:
                    item.status = "ACKNOWLEDGED"
                    return item
            return None

    def resolve(self, exception_id: str) -> ExceptionItem | None:
        with self._lock:
            for item in self._inbox.values():
                if item.exception_id == exception_id:
                    item.status = "RESOLVED"
                    item.resolved_at = utc_now_iso()
                    return item
            return None

    def dispatch_calm_daily_digest(
        self,
        *,
        date_str: str,
        equity: float,
        daily_pnl: float,
        open_positions: int,
        dream_narrative: str,
    ) -> dict[str, Any]:
        """Flush buffered T1 items into ONE calm evening digest message."""
        with self._lock:
            highlights = list(self._digest_buffer[-8:])
            self._digest_buffer.clear()
            open_p0 = sum(
                1
                for i in self._inbox.values()
                if i.status == "OPEN" and i.tier is ExceptionTier.T3_P0_CRITICAL
            )
            open_adv = sum(
                1
                for i in self._inbox.values()
                if i.status == "OPEN" and i.tier is ExceptionTier.T2_ADVISORY
            )

        body_lines = [
            f"Date: {date_str} | Equity: ${equity:,.2f} | Day P&L: {daily_pnl:+,.2f} | Open: {open_positions}",
            f"Inbox: {open_p0} P0 Critical · {open_adv} Advisories",
            dream_narrative,
        ]
        if highlights:
            body_lines.append("Autopilot Highlights: " + " | ".join(highlights[:4]))
        message = "\n".join(body_lines)
        self.notifier.dispatch(
            alert_key=f"daily_digest:{date_str}",
            title=f"Jervis Calm Daily Digest ({date_str})",
            message=message,
            severity=AlertSeverity.INFO,
            bypass_cooldown=True,
        )
        return {
            "date_str": date_str,
            "message": message,
            "highlights_count": len(highlights),
            "open_p0": open_p0,
            "open_advisories": open_adv,
            "sent_at": utc_now_iso(),
        }

    def list_inbox(self, *, include_resolved: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            items = [
                i
                for i in self._inbox.values()
                if include_resolved or i.status != "RESOLVED"
            ]
            # Sort T3 P0 Critical first, then newest
            items.sort(
                key=lambda x: (
                    0 if x.tier is ExceptionTier.T3_P0_CRITICAL else 1,
                    0 if x.status == "OPEN" else 1,
                    x.created_at,
                )
            )
            return [i.to_dict() for i in items]

    def summary(self) -> dict[str, Any]:
        with self._lock:
            open_items = [i for i in self._inbox.values() if i.status == "OPEN"]
            p0 = sum(1 for i in open_items if i.tier is ExceptionTier.T3_P0_CRITICAL)
            adv = sum(1 for i in open_items if i.tier is ExceptionTier.T2_ADVISORY)
            return {
                "open_p0_count": p0,
                "open_advisory_count": adv,
                "open_total": len(open_items),
                "digest_buffered": len(self._digest_buffer),
                "tier_counts": dict(self._tier_counts),
                "inbox": self.list_inbox(include_resolved=False),
            }

    def export_state(self) -> list[dict[str, Any]]:
        with self._lock:
            return [i.to_dict() for i in self._inbox.values()]

    def load_state(self, raw: Any) -> None:
        if not isinstance(raw, list):
            return
        with self._lock:
            for item_dict in raw:
                if isinstance(item_dict, dict) and "exception_id" in item_dict:
                    it = ExceptionItem.from_dict(item_dict)
                    key = f"{it.tier.value}:{it.code}:{it.subject}"
                    self._inbox[key] = it
