# Jervis Autonomous Trading System — Phase 2: Autonomous Operations Specification

**Scope:** 24/7 Watchdog & Self-Healing, Centralized Macro & News Hub, Multi-Channel Real-Time Alerting (with Deduplication), and Authenticated Telegram Remote Control.  
**Isolation Guarantee:** Built strictly inside `jervis_system/`. Existing running MT5 bots (`mt5/*`), runners (`src/trading_platform/*`), and port-`8787` dashboard remain 100% untouched.

---

## 1. Operational Reliability Research Findings

Running an autonomous trading desk 24/5 (Forex/Gold/Indices) and eventually 24/7 (Crypto) requires four operational defenses beyond pre-trade risk limits:

### 1.1 Watchdog & Bounded Self-Healing (No "Spawn Storms")
- **PID Liveness ≠ Application Health:** A frozen MT5 terminal or stalled EA still has an OS process ID. The watchdog monitors *application-level* signals: venue connection state, `algo_trading_enabled`, per-bot heartbeat age, bridge write freshness, and open critical reconciliation alerts.
- **Exponential Backoff & Failure Budget:** Automated recovery actions (reconnecting venues, refreshing bridge state, or executing configured restart hooks) use exponential backoff (`base * 2^attempt`) capped at `max_backoff_seconds` with a rolling failure budget (`max_recoveries_per_window`, e.g. `3` within `15 minutes`).
- **Fail-Safe Degradation:** If critical health failures persist past the failure budget (or a live venue loses connectivity beyond the grace period), the watchdog transitions state `HEALTHY -> DEGRADED -> FAIL_SAFE`, optionally auto-pauses new entries (`SystemMode.PAUSED`), stops restart attempts, and fires a `CRITICAL` operator alert.

### 1.2 Centralized Macro & Economic News Hub
- **Single Source of Truth Across All Bots & Asset Classes:** Instead of each EA independently fetching or disagreeing on news times, the central `NewsCalendarHub` maintains one unified economic calendar (ForexFactory weekly JSON feed with resilient disk cache + custom/manual macro/earnings/FOMC events).
- **Two-Stage Currency Protection Windows:**
  1. **Entry Blackout Window** (default `30m before` → `20m after` High-Impact release): published to the Portfolio Risk Governor (`NEWS_BLACKOUT_WINDOW` hard reject) AND onto the two-way bus (`NEWS_BLACKOUT_CURRENCIES=USD,EUR`).
  2. **Proactive Pre-News Exit Window** (default `15m before` High-Impact release): published onto the two-way bus (`NEWS_EXIT_CURRENCIES=USD`) so active bots can flatten or tighten stops ahead of spread explosions.
- **Multi-Asset Currency Mapping:** A `USD` CPI/FOMC event automatically protects `EURUSD`, `GBPUSD`, `USDJPY`, `XAUUSD`, `NAS100`, and future `BTCUSDT` / US Equities via the Phase 1 `InstrumentRegistry` exposure legs.

### 1.3 Multi-Channel Alerting with Deduplication & Cooldowns
- **Anti-Spam Deduplication:** Repetitive state alerts (e.g., stale heartbeat ticking every 1.5s) are gated by `(alert_key, cooldown_seconds)` TTL memory so Telegram/Discord never get rate-limited or cause alert fatigue. State transitions (e.g., `HEALTHY -> FAIL_SAFE` or `RUNNING -> EMERGENCY_FLATTEN`) bypass cooldowns immediately.
- **Zero-Dependency HTTP Delivery:** Uses `httpx` directly against Telegram Bot API (`sendMessage`), Discord Webhooks, and generic JSON Webhooks, plus a built-in `in_app` channel recorded in SQLite `notification_log` for instant local verification even without external credentials.
- **Secret Hygiene:** Bot tokens and webhook URLs are loaded from environment variables (`JERVIS_TELEGRAM_BOT_TOKEN`, `JERVIS_TELEGRAM_CHAT_IDS`, `JERVIS_DISCORD_WEBHOOK_URL`) or persisted securely on the backend and **always masked** in API responses (`***configured***`).

### 1.4 Authenticated Telegram Remote Command Gateway
- **Strict Chat ID Allowlist:** Every incoming Telegram update checks `chat_id` against `allowed_chat_ids`. Unauthorized senders are immediately rejected and logged to `audit_events` (`SECURITY`).
- **NAT-Friendly Long Polling:** Uses Telegram `getUpdates` long polling with persisted `update_id` offset — zero public ports, zero TLS certs, zero attack surface.
- **Guardrailed Command Set:**
  - Read-only: `/status`, `/positions`, `/risk`, `/news`, `/alerts`, `/help`
  - Control: `/pause [reason]`, `/resume [reason]`, `/bot <bot_id> on|off`, `/setrisk <bot_id> <pct>`
  - Destructive (Two-Factor Phrase Guard): `/flatten CONFIRM [reason]` — refuses bare `/flatten` to prevent pocket/fat-finger liquidations.
  - **Built-in UI Command Simulator:** Operators can execute and verify the exact same command router directly inside the Control Center's **Operations (24/7)** tab before connecting a live Telegram bot token.

---

## 2. Phase 2 Architecture Additions (`jervis_system/src/jervis_os/ops/`)

```text
jervis_os/ops/
├── news_hub.py          # NewsCalendarHub (ForexFactory cache + custom events + blackout/exit windows)
├── watchdog.py          # SystemWatchdog (component health checks + bounded exponential backoff + fail-safe)
├── notifications.py     # AlertDispatcher (dedup TTL + Telegram/Discord/Webhook/In-App + SQLite delivery log)
└── telegram_gateway.py  # TelegramCommandGateway (allowlist auth + command router + optional background long-poller)
```

### Wire-Up Into Phase 1 Core
1. `RiskPolicyConfig` + `OpsConfig` persisted in `AuditStore`.
2. `PortfolioRiskGovernor.evaluate_order()` enforces `NEWS_BLACKOUT_WINDOW` whenever an order touches an active news-blackout currency.
3. `ControlPacket` (JSON + MQL5 `.cfg`) & `connectors/JervisSystemBridge.mqh` publish `NEWS_BLACKOUT_CURRENCIES`, `NEWS_EXIT_CURRENCIES`, and `WATCHDOG_STATE`.
4. `JervisSupervisor.step()` runs `NewsCalendarHub.evaluate()` + `SystemWatchdog.check()` + automatic alert dispatch every cycle.
5. FastAPI Control Center adds `/api/ops/*` endpoints and a dedicated **Operations (24/7)** UI view.
