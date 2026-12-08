"""Authenticated Telegram Remote Command Gateway & Optional Background Long-Poller.

Security Model:
  - Strict `allowed_chat_ids` allowlist checked before parsing any command.
  - Unauthorized attempts are rejected and recorded as SECURITY audit events.
  - Destructive `/flatten` strictly requires `/flatten CONFIRM [reason]`.
  - Also powers the Control Center's built-in interactive Remote Command Console so every
    command can be verified safely before connecting a live Telegram bot token.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from ..domain.models import AlertSeverity
from .notifications import NotificationConfig


class CommandSupervisorPort(Protocol):
    """Minimal supervisor contract used by TelegramCommandGateway (avoids circular imports)."""

    def get_dashboard_state(self) -> dict[str, Any]: ...
    def pause_all(self, *, reason: str, actor: str) -> Any: ...
    def resume_all(self, *, reason: str, actor: str) -> Any: ...
    def emergency_flatten(self, *, reason: str, triggered_by: str) -> Any: ...
    def update_bot_config(self, bot_id: str, patch: dict[str, Any], *, actor: str) -> Any: ...
    def log_security_event(self, summary: str, payload: dict[str, Any]) -> None: ...


@dataclass(slots=True)
class CommandResponse:
    ok: bool
    authorized: bool
    command: str
    reply_text: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "authorized": self.authorized,
            "command": self.command,
            "reply_text": self.reply_text,
        }


class TelegramCommandGateway:
    """Processes authenticated remote trading commands and optional Telegram getUpdates polling."""

    LOCAL_SIMULATOR_CHAT_ID = "local_ui_operator"

    def __init__(
        self,
        *,
        supervisor: CommandSupervisorPort,
        config: NotificationConfig,
    ) -> None:
        self.supervisor = supervisor
        self.config = config
        self._stop_event = threading.Event()
        self._poll_thread: threading.Thread | None = None
        self._last_update_id: int = 0
        self._commands_executed: int = 0
        self._unauthorized_attempts: int = 0
        self._last_poll_error: str = ""

    def is_authorized(self, chat_id: str, *, allow_local_ui: bool = False) -> bool:
        cid = str(chat_id).strip()
        if allow_local_ui and cid == self.LOCAL_SIMULATOR_CHAT_ID:
            return True
        return cid in set(self.config.telegram_allowed_chat_ids)

    def handle_command(
        self,
        text: str,
        *,
        chat_id: str,
        allow_local_ui: bool = False,
    ) -> CommandResponse:
        """Authenticate sender and execute a single remote operator command."""
        raw = text.strip()
        actor = f"telegram:{chat_id}"

        if not self.is_authorized(chat_id, allow_local_ui=allow_local_ui):
            self._unauthorized_attempts += 1
            self.supervisor.log_security_event(
                f"Rejected unauthorized Telegram command from chat_id={chat_id}",
                {"chat_id": chat_id, "text": raw[:120]},
            )
            return CommandResponse(
                ok=False,
                authorized=False,
                command=raw.split()[0] if raw else "",
                reply_text="Unauthorized chat_id. Access denied and logged.",
            )

        if not raw:
            return CommandResponse(True, True, "", self._help_text())

        parts = raw.split()
        cmd = parts[0].lower().split("@")[0]
        args = parts[1:]
        self._commands_executed += 1

        if cmd in ("/help", "help", "/start"):
            return CommandResponse(True, True, "/help", self._help_text())

        if cmd == "/status":
            st = self.supervisor.get_dashboard_state()
            sys_info = st["system"]
            acct = st["account"]
            h = st["health"]
            ops = st.get("ops", {})
            wd = ops.get("watchdog", {})
            news = ops.get("news", {})
            blackouts = news.get("blackout_currencies", [])
            reply = (
                f"Jervis OS Status ({sys_info['venue_mode'].upper()})\n"
                f"Mode: {sys_info['mode']} | Watchdog: {wd.get('state', 'HEALTHY')}\n"
                f"Equity: ${acct['equity']:,.2f} (Bal ${acct['balance']:,.2f}, Float {acct['floating_pnl']:+,.2f})\n"
                f"Daily Loss: {h['daily_loss_pct']:.2f}% | DD: {h['drawdown_pct']:.2f}% "
                f"| Throttle: {h['throttle']['multiplier']:.2f}x ({h['throttle']['tier_label']})\n"
                f"Open Positions: {len(st['positions'])} | Open Risk: {h['exposure']['total_open_risk_pct']:.2f}%\n"
                f"Active Alerts: {len(st['alerts'])} | News Blackouts: {', '.join(blackouts) if blackouts else 'None'}"
            )
            return CommandResponse(True, True, "/status", reply)

        if cmd == "/positions":
            st = self.supervisor.get_dashboard_state()
            positions = st["positions"]
            if not positions:
                return CommandResponse(True, True, "/positions", "Flat — 0 open positions.")
            lines = [f"Open Positions ({len(positions)}):"]
            for p in positions:
                sl_tag = f"SL {p['stop_loss']}" if p["has_stop_loss"] else "NO SL!"
                lines.append(
                    f"- {p['canonical_symbol']} {p['direction']} {p['quantity']} ({p['bot_id']}) "
                    f"| PnL {p['unrealized_pnl']:+.2f} | Risk {p['risk_pct']:.2f}% | {sl_tag}"
                )
            return CommandResponse(True, True, "/positions", "\n".join(lines))

        if cmd == "/risk":
            st = self.supervisor.get_dashboard_state()
            exp = st["health"]["exposure"]
            pol = st["policy"]
            cur_lines = [
                f"  {c['factor']}: {c['net_risk_pct']:+.2f}% ({c['position_count']} pos)"
                for c in exp.get("currencies", [])
            ]
            reply = (
                f"Portfolio Risk Envelope:\n"
                f"Open Risk: {exp['total_open_risk_pct']:.2f}% / {pol['max_total_open_risk_pct']:.2f}%\n"
                f"Blocked Currencies: {', '.join(exp['blocked_currencies']) or 'None'}\n"
                f"Currency Exposure:\n" + ("\n".join(cur_lines) if cur_lines else "  Flat (0.00%)")
            )
            return CommandResponse(True, True, "/risk", reply)

        if cmd == "/news":
            st = self.supervisor.get_dashboard_state()
            news = st.get("ops", {}).get("news", {})
            bl = news.get("blackout_currencies", [])
            ex = news.get("exit_currencies", [])
            upcoming = news.get("upcoming_events", [])[:5]
            lines = [
                f"Macro News Hub (Enabled={news.get('enabled', True)}):",
                f"Entry Blackouts: {', '.join(bl) if bl else 'None'}",
                f"Pre-News Exit Currencies: {', '.join(ex) if ex else 'None'}",
            ]
            if upcoming:
                lines.append("Next Events:")
                for ev in upcoming:
                    mins = ev.get("minutes_until")
                    eta = (
                        f"in {mins:.0f}m"
                        if isinstance(mins, (int, float)) and mins >= 0
                        else "LIVE/RECENT"
                    )
                    lines.append(f"- [{ev['impact']}] {ev['currency']} {ev['title']} ({eta})")
            return CommandResponse(True, True, "/news", "\n".join(lines))

        if cmd == "/alerts":
            st = self.supervisor.get_dashboard_state()
            alerts = st["alerts"]
            if not alerts:
                return CommandResponse(True, True, "/alerts", "All clear — 0 active safety alerts.")
            lines = [f"Active Safety Alerts ({len(alerts)}):"]
            for a in alerts[:10]:
                lines.append(f"- [{a['severity']}] {a['code']}: {a['message']}")
            return CommandResponse(True, True, "/alerts", "\n".join(lines))

        if cmd == "/pause":
            reason = " ".join(args) if args else "Remote /pause command"
            self.supervisor.pause_all(reason=reason, actor=actor)
            return CommandResponse(True, True, "/pause", f"All bots PAUSED ({reason}).")

        if cmd == "/resume":
            reason = " ".join(args) if args else "Remote /resume command"
            self.supervisor.resume_all(reason=reason, actor=actor)
            return CommandResponse(True, True, "/resume", f"Trading RESUMED ({reason}).")

        if cmd == "/bot":
            if len(args) != 2 or args[1].lower() not in ("on", "off"):
                return CommandResponse(False, True, "/bot", "Usage: /bot <bot_id> on|off")
            bot_id = args[0].strip()
            enabled = args[1].lower() == "on"
            try:
                self.supervisor.update_bot_config(bot_id, {"enabled": enabled}, actor=actor)
                return CommandResponse(
                    True,
                    True,
                    "/bot",
                    f"Bot '{bot_id}' set to {'ENABLED' if enabled else 'PAUSED'}.",
                )
            except (KeyError, ValueError) as exc:
                return CommandResponse(False, True, "/bot", f"Error: {exc}")

        if cmd == "/setrisk":
            if len(args) != 2:
                return CommandResponse(
                    False, True, "/setrisk", "Usage: /setrisk <bot_id> <risk_pct>"
                )
            bot_id = args[0].strip()
            try:
                pct = float(args[1])
                self.supervisor.update_bot_config(bot_id, {"base_risk_pct": pct}, actor=actor)
                return CommandResponse(
                    True, True, "/setrisk", f"Bot '{bot_id}' base risk updated to {pct:.2f}%."
                )
            except (KeyError, ValueError) as exc:
                return CommandResponse(False, True, "/setrisk", f"Error: {exc}")

        if cmd == "/flatten":
            if not args or args[0].upper() != "CONFIRM":
                return CommandResponse(
                    False,
                    True,
                    "/flatten",
                    "SAFETY GUARD: To liquidate all open positions and cancel all orders, send:\n/flatten CONFIRM [reason]",
                )
            reason = " ".join(args[1:]) if len(args) > 1 else "Remote /flatten CONFIRM"
            rep = self.supervisor.emergency_flatten(reason=reason, triggered_by=actor)
            return CommandResponse(
                True,
                True,
                "/flatten",
                f"EMERGENCY FLATTEN {'VERIFIED FLAT' if rep.verified_flat else 'INCOMPLETE'} "
                f"(closed={rep.positions_closed}, cancelled={rep.orders_cancelled}, remaining={rep.positions_remaining})",
            )

        return CommandResponse(
            False,
            True,
            cmd,
            f"Unknown command '{cmd}'. Send /help for supported commands.",
        )

    def _help_text(self) -> str:
        return (
            "Jervis OS Remote Commands:\n"
            "/status — Account, mode, watchdog & risk summary\n"
            "/positions — List open positions & SL status\n"
            "/risk — Currency exposure & open risk envelope\n"
            "/news — Active macro blackouts & upcoming events\n"
            "/alerts — Active safety/reconciliation alerts\n"
            "/pause [reason] — Pause all bots\n"
            "/resume [reason] — Resume trading\n"
            "/bot <bot_id> on|off — Toggle one bot\n"
            "/setrisk <bot_id> <pct> — Update live bot risk %\n"
            "/flatten CONFIRM [reason] — Emergency Flatten All"
        )

    # ------------------------------------------------------------------ Optional Live Long-Polling
    def start_polling(self) -> bool:
        """Start Telegram getUpdates long-polling only if explicitly enabled & configured."""
        if not (
            self.config.telegram_enabled
            and self.config.telegram_polling_enabled
            and self.config.telegram_bot_token
            and self.config.telegram_allowed_chat_ids
        ):
            return False
        if self._poll_thread is not None and self._poll_thread.is_alive():
            if not self._stop_event.is_set():
                return True
            self._poll_thread.join(timeout=2.0)
        self._stop_event.clear()
        self._poll_thread = threading.Thread(
            target=self._poll_loop,
            name="jervis-telegram-poller",
            daemon=True,
        )
        self._poll_thread.start()
        return True

    def stop(self) -> None:
        self._stop_event.set()
        if self._poll_thread is not None and self._poll_thread.is_alive():
            self._poll_thread.join(timeout=2.0)

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            token = (self.config.telegram_bot_token or "").strip()
            if not token:
                self._stop_event.wait(5.0)
                continue
            base_url = f"https://api.telegram.org/bot{token}"
            try:
                resp = httpx.get(
                    f"{base_url}/getUpdates",
                    params={"offset": self._last_update_id + 1, "timeout": 15},
                    timeout=20.0,
                )
                resp.raise_for_status()
                payload = resp.json()
                for upd in payload.get("result", []):
                    uid = int(upd.get("update_id", 0))
                    if uid > self._last_update_id:
                        self._last_update_id = uid
                    msg = upd.get("message") or {}
                    text = str(msg.get("text", "")).strip()
                    chat_id = str((msg.get("chat") or {}).get("id", ""))
                    if not text or not chat_id:
                        continue
                    res = self.handle_command(text, chat_id=chat_id, allow_local_ui=False)
                    if res.authorized:
                        httpx.post(
                            f"{base_url}/sendMessage",
                            json={"chat_id": chat_id, "text": res.reply_text},
                            timeout=5.0,
                        )
                self._last_poll_error = ""
            except Exception as exc:
                self._last_poll_error = str(exc)
                self._stop_event.wait(5.0)

    def status_summary(self) -> dict[str, Any]:
        return {
            "polling_active": bool(self._poll_thread is not None and self._poll_thread.is_alive()),
            "configured": bool(
                self.config.telegram_bot_token and self.config.telegram_allowed_chat_ids
            ),
            "commands_executed": self._commands_executed,
            "unauthorized_attempts": self._unauthorized_attempts,
            "last_poll_error": self._last_poll_error,
        }


# Export severity for callers importing from ops
__all__ = ["AlertSeverity", "CommandResponse", "TelegramCommandGateway"]
