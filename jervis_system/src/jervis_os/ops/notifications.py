"""Multi-channel Alert Dispatcher with TTL deduplication, secret hygiene, and delivery audit."""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..domain.models import AlertSeverity, utc_now_iso

_SEVERITY_RANK: dict[AlertSeverity, int] = {
    AlertSeverity.INFO: 1,
    AlertSeverity.WARNING: 2,
    AlertSeverity.CRITICAL: 3,
}


def _parse_chat_ids(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass(slots=True)
class NotificationConfig:
    """Configuration for Telegram, Discord, Webhook, and In-App notification delivery."""

    enabled: bool = True
    min_severity: AlertSeverity = AlertSeverity.INFO
    dedup_cooldown_seconds: float = 120.0
    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_allowed_chat_ids: list[str] = field(default_factory=list)
    telegram_polling_enabled: bool = False
    discord_enabled: bool = False
    discord_webhook_url: str = ""
    webhook_enabled: bool = False
    webhook_url: str = ""

    @classmethod
    def from_env_and_dict(cls, saved: dict[str, Any] | None = None) -> NotificationConfig:
        base = cls()
        data = saved or {}
        env_token = os.environ.get("JERVIS_TELEGRAM_BOT_TOKEN", "").strip()
        env_chats = _parse_chat_ids(os.environ.get("JERVIS_TELEGRAM_CHAT_IDS", ""))
        env_discord = os.environ.get("JERVIS_DISCORD_WEBHOOK_URL", "").strip()
        env_webhook = os.environ.get("JERVIS_GENERIC_WEBHOOK_URL", "").strip()

        token = str(data.get("telegram_bot_token", "") or env_token).strip()
        chats_raw = data.get("telegram_allowed_chat_ids")
        chats = (
            [str(c).strip() for c in chats_raw if str(c).strip()]
            if isinstance(chats_raw, list) and chats_raw
            else env_chats
        )
        discord_url = str(data.get("discord_webhook_url", "") or env_discord).strip()
        webhook_url = str(data.get("webhook_url", "") or env_webhook).strip()

        sev_raw = str(data.get("min_severity", base.min_severity.value)).upper()
        try:
            min_sev = AlertSeverity(sev_raw)
        except ValueError:
            min_sev = AlertSeverity.INFO

        return cls(
            enabled=bool(data.get("enabled", base.enabled)),
            min_severity=min_sev,
            dedup_cooldown_seconds=float(
                data.get("dedup_cooldown_seconds", base.dedup_cooldown_seconds)
            ),
            telegram_enabled=bool(data.get("telegram_enabled", bool(token and chats))),
            telegram_bot_token=token,
            telegram_allowed_chat_ids=chats,
            telegram_polling_enabled=bool(
                data.get("telegram_polling_enabled", bool(token and chats))
            ),
            discord_enabled=bool(data.get("discord_enabled", bool(discord_url))),
            discord_webhook_url=discord_url,
            webhook_enabled=bool(data.get("webhook_enabled", bool(webhook_url))),
            webhook_url=webhook_url,
        )

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "min_severity": self.min_severity.value,
            "dedup_cooldown_seconds": self.dedup_cooldown_seconds,
            "telegram_enabled": self.telegram_enabled,
            "telegram_bot_token": self.telegram_bot_token,
            "telegram_allowed_chat_ids": list(self.telegram_allowed_chat_ids),
            "telegram_polling_enabled": self.telegram_polling_enabled,
            "discord_enabled": self.discord_enabled,
            "discord_webhook_url": self.discord_webhook_url,
            "webhook_enabled": self.webhook_enabled,
            "webhook_url": self.webhook_url,
        }

    def to_masked_dict(self) -> dict[str, Any]:
        """Safe serialization for API & UI — NEVER exposes raw bot tokens or webhook secrets."""
        return {
            "enabled": self.enabled,
            "min_severity": self.min_severity.value,
            "dedup_cooldown_seconds": self.dedup_cooldown_seconds,
            "telegram_enabled": self.telegram_enabled,
            "telegram_configured": bool(self.telegram_bot_token and self.telegram_allowed_chat_ids),
            "telegram_chat_count": len(self.telegram_allowed_chat_ids),
            "telegram_allowed_chat_ids": list(self.telegram_allowed_chat_ids),
            "telegram_polling_enabled": self.telegram_polling_enabled,
            "discord_enabled": self.discord_enabled,
            "discord_configured": bool(self.discord_webhook_url),
            "webhook_enabled": self.webhook_enabled,
            "webhook_configured": bool(self.webhook_url),
        }


@dataclass(slots=True)
class NotificationRecord:
    notification_id: str
    alert_key: str
    channel: str  # "in_app" | "telegram" | "discord" | "webhook"
    severity: AlertSeverity
    title: str
    message: str
    delivered: bool
    suppressed: bool = False
    error: str = ""
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "notification_id": self.notification_id,
            "alert_key": self.alert_key,
            "channel": self.channel,
            "severity": self.severity.value,
            "title": self.title,
            "message": self.message,
            "delivered": self.delivered,
            "suppressed": self.suppressed,
            "error": self.error,
            "timestamp": self.timestamp,
        }


HttpPostFn = Callable[[str, dict[str, Any], float], tuple[bool, str]]


def _default_http_post(url: str, payload: dict[str, Any], timeout: float) -> tuple[bool, str]:
    try:
        resp = httpx.post(url, json=payload, timeout=timeout)
        if 200 <= resp.status_code < 300:
            return True, ""
        return False, f"HTTP {resp.status_code}: {resp.text[:160]}"
    except Exception as exc:
        return False, str(exc)


class AlertDispatcher:
    """Routes deduplicated alerts to In-App store, Telegram, Discord, and Webhooks."""

    def __init__(
        self,
        *,
        config: NotificationConfig | None = None,
        on_record: Callable[[NotificationRecord], None] | None = None,
        http_post: HttpPostFn | None = None,
    ) -> None:
        self.config = config or NotificationConfig()
        self._on_record = on_record
        self._http_post = http_post or _default_http_post
        self._lock = threading.RLock()
        self._last_sent_mono: dict[str, float] = {}
        self._suppressed_count = 0
        self._delivered_count = 0

    @property
    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "delivered_count": self._delivered_count,
                "suppressed_count": self._suppressed_count,
            }

    def clear_dedup_cache(self) -> None:
        with self._lock:
            self._last_sent_mono.clear()

    def dispatch(
        self,
        *,
        alert_key: str,
        title: str,
        message: str,
        severity: AlertSeverity = AlertSeverity.INFO,
        bypass_cooldown: bool = False,
        now_mono: float | None = None,
    ) -> list[NotificationRecord]:
        """Deliver an alert across enabled channels unless deduplicated or below min_severity."""
        if not self.config.enabled:
            return []
        if _SEVERITY_RANK[severity] < _SEVERITY_RANK[self.config.min_severity]:
            return []

        ts = time.monotonic() if now_mono is None else now_mono
        with self._lock:
            last_ts = self._last_sent_mono.get(alert_key)
            if (
                not bypass_cooldown
                and last_ts is not None
                and (ts - last_ts) < self.config.dedup_cooldown_seconds
            ):
                self._suppressed_count += 1
                return [
                    NotificationRecord(
                        notification_id=f"ntf_{uuid.uuid4().hex[:10]}",
                        alert_key=alert_key,
                        channel="dedup_filter",
                        severity=severity,
                        title=title,
                        message=message,
                        delivered=False,
                        suppressed=True,
                        error="Suppressed by deduplication cooldown",
                    )
                ]
            self._last_sent_mono[alert_key] = ts
            if len(self._last_sent_mono) > 2000:
                cutoff = ts - max(60.0, float(self.config.dedup_cooldown_seconds) * 2.0)
                self._last_sent_mono = {
                    k: v for k, v in self._last_sent_mono.items() if v >= cutoff
                }

        records: list[NotificationRecord] = []

        # 1. Always deliver to built-in In-App channel
        in_app = NotificationRecord(
            notification_id=f"ntf_{uuid.uuid4().hex[:10]}",
            alert_key=alert_key,
            channel="in_app",
            severity=severity,
            title=title,
            message=message,
            delivered=True,
        )
        records.append(in_app)

        icon = {"INFO": "[INFO]", "WARNING": "[WARN]", "CRITICAL": "[CRITICAL]"}[severity.value]
        formatted_text = f"{icon} Jervis OS — {title}\n{message}"

        # 2. Telegram Bot API delivery
        if (
            self.config.telegram_enabled
            and self.config.telegram_bot_token
            and self.config.telegram_allowed_chat_ids
        ):
            tg_url = f"https://api.telegram.org/bot{self.config.telegram_bot_token}/sendMessage"
            for chat_id in self.config.telegram_allowed_chat_ids:
                ok, err = self._http_post(
                    tg_url,
                    {"chat_id": chat_id, "text": formatted_text},
                    5.0,
                )
                records.append(
                    NotificationRecord(
                        notification_id=f"ntf_{uuid.uuid4().hex[:10]}",
                        alert_key=alert_key,
                        channel="telegram",
                        severity=severity,
                        title=title,
                        message=f"(chat {chat_id}) {message}",
                        delivered=ok,
                        error=err,
                    )
                )

        # 3. Discord Webhook delivery
        if self.config.discord_enabled and self.config.discord_webhook_url:
            color = {"INFO": 3899894, "WARNING": 16098851, "CRITICAL": 15680580}[severity.value]
            ok, err = self._http_post(
                self.config.discord_webhook_url,
                {
                    "embeds": [
                        {
                            "title": f"{icon} {title}",
                            "description": message,
                            "color": color,
                        }
                    ]
                },
                5.0,
            )
            records.append(
                NotificationRecord(
                    notification_id=f"ntf_{uuid.uuid4().hex[:10]}",
                    alert_key=alert_key,
                    channel="discord",
                    severity=severity,
                    title=title,
                    message=message,
                    delivered=ok,
                    error=err,
                )
            )

        # 4. Generic Webhook delivery
        if self.config.webhook_enabled and self.config.webhook_url:
            ok, err = self._http_post(
                self.config.webhook_url,
                {
                    "source": "jervis_os",
                    "alert_key": alert_key,
                    "severity": severity.value,
                    "title": title,
                    "message": message,
                    "timestamp": utc_now_iso(),
                },
                5.0,
            )
            records.append(
                NotificationRecord(
                    notification_id=f"ntf_{uuid.uuid4().hex[:10]}",
                    alert_key=alert_key,
                    channel="webhook",
                    severity=severity,
                    title=title,
                    message=message,
                    delivered=ok,
                    error=err,
                )
            )

        with self._lock:
            self._delivered_count += sum(1 for r in records if r.delivered)

        if self._on_record is not None:
            for rec in records:
                self._on_record(rec)

        return records
