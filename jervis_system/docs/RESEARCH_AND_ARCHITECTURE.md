# Jervis Autonomous Trading System — Research & Architecture Specification

**Scope:** Full autonomous trading system blueprint (Phases 1–4) and detailed engineering specification for **Phase 1: Unified Safety & Control Core**.  
**Isolation Guarantee:** Built entirely inside `jervis_system/` with its own storage, bridge directory, port (`8790`), and tests. Zero modifications to existing running MT5 bots (`mt5/*`), runners (`src/trading_platform/*`), or live `data/jervis_control.cfg`.

---

## 1. Executive Research Summary: Why Standalone Bots Are Not a Trading System

Individual trading bots (even well-engineered ones like Jervis Forex/Gold v3.02, NASDAQ v3.10, and Scalper v2.00) optimize *local trade selection*. An institutional autonomous trading system solves a fundamentally different problem: **portfolio survival, cross-strategy coordination, operational resilience, and single-pane human command.**

Research across institutional OMS/EMS/Risk architectures and real-world retail/quant autonomous trading failures reveals five failure modes that destroy standalone bot fleets:

1. **Siloed Risk Limits Compounding:** Three bots each enforcing a `2.0%` daily loss limit actually expose the account to a **`6.0%` combined daily loss** on a single correlated macro day (e.g., surprise CPI or FOMC).
2. **Hidden Currency & Factor Concentration:** Being Long `EURUSD` (Forex EA), Long `GBPUSD` (Scalper EA), and Long `XAUUSD` (Gold slot) looks like "3 different instruments," but **currency exposure decomposition** reveals a single massive **Short-USD** directional bet (`-3× USD`). Under stress, FX correlations converge toward `1.0`.
3. **Binary Stops Without Drawdown Throttling:** Running full `0.50%–1.00%` risk right up until a hard drawdown cap maximizes the probability of hitting the cap during a regime shift. Institutional desks use **tiered drawdown throttling with hysteresis** (fast scale-down on drawdown, slow scale-up on recovery).
4. **Silent Operational Failures & Race Conditions:** Non-atomic file bridges cause torn JSON/CFG reads; frozen terminals stop reporting without throwing exceptions; partial fills or rejected SL modifications leave **unprotected ("naked") positions** live in the market.
5. **Unconstrained AI Execution Fallacy:** Viral "let an AI agent trade for me" setups that allow LLMs to directly emit prices/orders suffer from hallucinated sizes, latency drift, and non-deterministic stops. Production hybrid systems **strictly decouple deterministic risk & execution (hard math, hard gates)** from **higher-level intelligence (regime scoring, macro/news risk bias, journal analysis)**.

---

## 2. Target End-to-End Architecture (Phases 1–4)

```text
┌───────────────────────────────────────────────────────────────────────────┐
│                JERVIS UNIFIED COMMAND CENTER (Web UI + API)               │
│  Single-Pane Control · Live Risk Gauges · Currency Matrix · Kill Switch   │
│  Bot Fleet & Live Params · "Why No Trade?" Telemetry · Immutable Audit    │
└───────────────────────────────────┬───────────────────────────────────────┘
                                    │ REST + SSE Live Stream
┌───────────────────────────────────▼───────────────────────────────────────┐
│                         JERVIS SUPERVISOR CORE                            │
│  ┌──────────────────────┐  ┌─────────────────────┐  ┌──────────────────┐  │
│  │ Portfolio Risk       │  │ Global Kill Switch  │  │ Position & SL    │  │
│  │ Governor (Hard Gate) │  │ & Emergency Flatten │  │ Reconciler       │  │
│  │ · Global D/W/DD Caps │  │ · Mode State Machine│  │ · Naked SL check │  │
│  │ · Currency Decomp.   │  │ · Idempotent CxlAll │  │ · Orphan detect  │  │
│  │ · Drawdown Throttler │  │ · Retry + Verify    │  │ · Drift alerts   │  │
│  │ · Rate/Collar Checks │  └─────────────────────┘  └──────────────────┘  │
│  └──────────┬───────────┘                                                 │
│             │  (Phase 2: Watchdog, News Hub, Telegram)                    │
│             │  (Phase 3: Regime Router, Decay Monitor, AI Desk Analyst)   │
│             ▼                                                             │
│  ┌─────────────────────────────────────────────────────────────────────┐  │
│  │              TWO-WAY CONTROL & TELEMETRY BUS (v2 Protocol)          │  │
│  │  Outbound (Atomic .tmp->replace): Mode, Live Risk%, Caps, Locks     │  │
│  │  Inbound (Heartbeats + Append-Only NDJSON): Scans, Skip Reasons,ACK │  │
│  └───────────────────────────────────┬─────────────────────────────────┘  │
└──────────────────────────────────────┼────────────────────────────────────┘
                                       │
         ┌─────────────────────────────┼─────────────────────────────┐
         ▼                             ▼                             ▼
┌─────────────────┐          ┌───────────────────┐         ┌───────────────────┐
│  FOREX / METALS │          │  CRYPTO (Phase 4) │         │ EQUITIES (Phase 4)│
│  & INDICES      │          │  VenueAdapter     │         │ VenueAdapter      │
│  (Phase 1 Active│          │  CCXT / Binance / │         │ Alpaca / IBKR     │
│   MT5 + Sim)    │          │  Bybit (24/7)     │         │ (RTH / Extended)  │
└─────────────────┘          └───────────────────┘         └───────────────────┘
```

---

## 3. Multi-Asset Unified Position & Exposure Model (UPEM)

Although Phase 1 focuses operationally on **Forex (plus Gold & NASDAQ-100 compatibility)**, every core data model is designed from Day 1 for **Crypto** and **Equities** so future expansion requires *zero* rewrite of the risk engine or UI:

| Dimension | Forex & Metals (Phase 1) | Indices CFDs (Phase 1) | Crypto Spot/Perps (Future) | Equities (Future) |
| :--- | :--- | :--- | :--- | :--- |
| **AssetClass** | `FOREX`, `METALS` | `INDICES` | `CRYPTO_SPOT`, `CRYPTO_PERP` | `EQUITIES` |
| **Quantity Unit** | Lots (`1.0 = 100k` FX, `100 oz` XAU) | Contracts / Lots | Base Coins / Contracts | Shares |
| **Risk Normalization** | Account Currency (`USD`) & `% Equity` | Account Currency & `% Equity` | Quote (`USDT/USD`) & `% Equity` | Account Currency & `% Equity` |
| **Exposure Legs** | `EURUSD BUY` → `+EUR`, `-USD` | `NAS100 BUY` → `+US_EQUITY_BETA`, `-USD` | `BTCUSDT BUY` → `+BTC`, `-USD`, `+CRYPTO_BETA` | `NVDA BUY` → `+NVDA`, `+US_TECH`, `+US_EQUITY_BETA` |
| **Trading Calendar** | 24/5 (Sun 22:00 – Fri 22:00 UTC) | Cash/Futures sessions (ET) | 24/7 continuous | RTH (09:30–16:00 ET) + Pre/Post |
| **Special Risk Fields** | Pip value drift, swap, spread collar | Opening auction gap, EOD flatten | Funding rate, liquidation distance | Pattern day trade, earnings, T+1 |

### Currency & Factor Exposure Decomposition Mathematics

Every open or proposed position $j$ with risk-at-stop $R_j$ (as `%` of equity) and signed direction $d_j \in \{+1, -1\}$ is projected onto canonical exposure factors $f$:

$$\text{NetFactorRisk}_f = \sum_{j} d_j \cdot w_{j,f} \cdot R_j$$
$$\text{GrossFactorRisk}_f = \sum_{j} |w_{j,f}| \cdot R_j$$

- Example: Long `EURUSD` risking `0.50%` and Long `GBPUSD` risking `0.50%` produce:
  - `EUR`: `+0.50%`, `GBP`: `+0.50%`, **`USD`: `-1.00%`** (same-direction USD short exposure = `1.00%`), plus `FX_EURO_BLOCK` correlation cluster = `+1.00%`.
- Adding a Long `XAUUSD` (`0.50%`) pushes `USD` net short risk to **`-1.50%`**, which the Portfolio Risk Governor immediately checks against `max_single_currency_risk_pct` (default `1.25%`) and `max_same_currency_positions` (default `2`) — **blocking the third correlated trade across separate bots**.

---

## 4. Phase 1 Core Engineering Designs

### 4.1 Portfolio Risk Governor (`jervis_os.risk.governor`)

Deterministic, synchronous, hard-blocking pre-trade and continuous portfolio gatekeeper. Every order intent receives a structured `RiskVerdict` (`APPROVE`, `APPROVE_REDUCED`, or `REJECT`) with explicit machine-readable rule codes and audit persistence.

**Ordered Hard Checks:**
1. **System Mode Gate:** Must be `RUNNING` (rejects in `PAUSED`, `HALTED_RISK`, `EMERGENCY_FLATTEN`).
2. **Global Realized + Floating Daily Loss Stop:** `(daily_realized_pnl + floating_pnl) / day_start_balance <= -max_daily_loss_pct` → trips `HALTED_RISK`.
3. **Global Weekly Loss Stop:** Weekly equity loss beyond `max_weekly_loss_pct` → trips `HALTED_RISK`.
4. **Peak-Equity / Prop-Firm Trailing Drawdown Circuit Breaker:**
   - Supports **Static Peak-Equity HWM** (`(peak_equity - current_equity) / peak_equity`) and **Trailing Equity/Balance DD** modes.
   - Reaching `max_drawdown_pct` automatically trips `HALTED_RISK` (and optionally auto-flattens if `auto_flatten_on_hard_breach=True`).
5. **Mandatory Stop-Loss & Fat-Finger Collar Check:** Rejects any order missing a valid stop-loss, inverted SL/TP, entry price deviating beyond collar from live mid-price, or spread exceeding asset-class spread cap.
6. **Runaway Order Rate Limiter:** Rolling sliding-window cap (`max_orders_per_minute`, `max_orders_per_hour`) to stop infinite loops.
7. **Concurrent Position Caps:** Global max open positions, per-asset-class cap, per-bot cap, and per-symbol cap.
8. **Total Portfolio Open Risk Cap:** Sums true worst-case stop-loss risk (`%` of equity) across *all* open positions + proposed order. Rejects or scales down if exceeding `max_total_open_risk_pct`.
9. **Cross-Bot Currency & Factor Correlation Cap:** Blocks orders breaching `max_currency_risk_pct`, `max_currency_positions`, or `max_cluster_risk_pct` (e.g., `EUR_GBP_CLUSTER`, `JPY_CARRY_CLUSTER`, `USD_DOLLAR_INDEX`).
10. **Dynamic Drawdown Risk Throttler (with Hysteresis):**
    - Default schedule:
      - `DD < 2.0%` → `1.00×` risk multiplier
      - `2.0% ≤ DD < 4.0%` → `0.75×`
      - `4.0% ≤ DD < 6.0%` → `0.50×`
      - `6.0% ≤ DD < max_dd` → `0.25×`
      - `DD ≥ max_dd` → `0.00×` (`HALTED_RISK`)
    - **Hysteresis Buffer (`0.5%` default):** Once throttled down to `0.50×` at `4.0%` DD, equity must recover below `3.5%` DD before stepping back up to `0.75×`, preventing rapid oscillation at tier boundaries.

### 4.2 Global Kill Switch & Idempotent Emergency Flatten (`jervis_os.execution.kill_switch`)

- **System Modes:** `RUNNING` · `PAUSED` · `HALTED_RISK` · `EMERGENCY_FLATTEN`
- **Emergency Flatten Sequence:**
  1. Immediately transitions persistent system state to `EMERGENCY_FLATTEN` and atomically publishes `GLOBAL_MODE=EMERGENCY_FLATTEN` to the control bus so every bot freezes entries on its very next tick/timer.
  2. Cancels all working pending orders across every connected venue.
  3. Closes all open positions (prioritizing highest notional / volatility exposure first) using idempotent `flatten_run_id` tags and bounded retry with short backoff.
  4. Re-queries venues to verify `open_positions == 0` and `pending_orders == 0`. If any position remains open (e.g., market closed or broker reject), records an explicit `CRITICAL` reconciliation alert instead of silently claiming success.
  5. Writes full immutable audit records for every step.

### 4.3 Position & Safety Reconciliation Engine (`jervis_os.execution.reconciler`)

Runs continuously on the supervisor loop and on-demand via API:
- **Unprotected Position Check (`MISSING_SL`):** Flags any open position with `sl <= 0` (naked market exposure).
- **Orphan / Unassigned Position Check (`ORPHAN_POSITION`):** Flags live positions whose bot/magic ID does not match a registered bot in the fleet.
- **Stale Heartbeat Check (`STALE_HEARTBEAT`):** Flags any enabled bot whose last heartbeat exceeds `heartbeat_timeout_seconds` (default `30s`).
- **Config Drift Check (`CONFIG_ACK_LAG`):** Flags any bot whose reported `ack_config_version` lags behind the latest published `config_version`.
- **Excessive Risk Drift (`RISK_DRIFT`):** Flags any open position whose current stop-loss risk exceeds its bot's configured max risk per trade (e.g., due to JPY pip-value drift or manual resize).

### 4.4 Two-Way Control & Telemetry Bridge (`jervis_os.bridge`)

Solves the one-way limitation of `jervis_control.cfg` while staying **100% compatible with MQL5's sandboxed file I/O**:
- **Isolation Modes:**
  - `ISOLATED_SANDBOX` *(default)*: writes strictly inside `jervis_system/data/bridge/`. Never touches existing `data/` or MT5 `Common\Files`.
  - `LIVE_MT5_COMMON` *(explicit opt-in later)*: mirrors atomic files into MT5 `Common\Files\jervis_os\` when ready to connect live EAs.
- **Outbound (System → Bots):**
  - `jervis_os_control.json` (for Python bots & future crypto/stock bots) + `jervis_os_control.cfg` (flat `KEY=VALUE` format for zero-dependency MQL5 parsing).
  - Written via **same-directory temp file + `os.replace()`** for guaranteed crash/read atomicity.
  - Carries monotonic `config_version`, `global_mode`, `risk_throttle_multiplier`, per-bot `enabled`, `risk_pct` (base & effective), `max_open_positions`, per-symbol toggles, per-engine toggles, `blocked_currencies`, and `blocked_clusters`.
- **Inbound (Bots → System):**
  - `heartbeats/<bot_id>.json`: written periodically by each bot with `bot_id`, `asset_class`, `status`, `broker_connected`, `algo_trading_enabled`, `ack_config_version`, `last_scan_utc`, `scan_latency_ms`, `open_positions`, `current_spreads`, and `regime_hint`.
  - `scanner_events.ndjson`: **append-only NDJSON** log written by bots and tailed by `FileBus` via persistent byte offset, recording every scan evaluation (`SIGNAL`, `SKIP`, `BLOCKED_BY_GOVERNOR`, `EXECUTED`, `ERROR`) with human-readable reasons (e.g., `EURUSD SKIP: H4 ADX 15.2 < 20.0`).
- **Drop-In MQL5 Connector (`jervis_system/connectors/JervisSystemBridge.mqh`):**
  - Ready-to-include MQL5 library header so existing EAs can adopt two-way telemetry & live risk parameters with ~10 lines of code whenever the user decides to connect them.

### 4.5 Immutable Audit Store (`jervis_os.storage.audit_store`)

SQLite in **WAL mode** (`jervis_system/data/jervis_system.db`) with indexed append-only tables:
- `audit_events` — every state transition, kill switch action, parameter change, venue action, and system lifecycle event.
- `risk_verdicts` — every pre-trade evaluation with full input snapshot, triggered rules, and approve/reduce/reject verdict.
- `bot_heartbeats` — latest state + heartbeat history per bot.
- `scanner_decisions` — live "why no trade?" telemetry stream.
- `equity_snapshots` — balance, equity, floating PnL, daily/weekly PnL, drawdown %, and active throttle multiplier over time.
- `reconciliation_alerts` — open/resolved safety incidents.
- `system_state` — persisted system mode, watermarks, config version, and live control configuration so restarts never lose safety state.

---

## 5. Phased Connection Strategy (Zero-Downtime Cutover Plan)

1. **Stage A — Isolated Sandbox Validation (Now):** Run `jervis_system` in `SANDBOX` mode with simulated Forex/Gold/NASDAQ/Scalper bots and stress-test correlated trades, daily loss trips, drawdown throttling, naked-SL reconciliation, and Emergency Flatten.
2. **Stage B — Read-Only Live MT5 Shadowing:** Launch `jervis_system` with `--venue mt5_readonly` while existing EAs continue untouched. Verify live MT5 positions, currency exposure matrix, and real equity/drawdown calculations match the broker terminal 100%.
3. **Stage C — Opt-In Two-Way Connection:** Include `JervisSystemBridge.mqh` in the EAs (on Demo first) and switch `--bridge-mode live_mt5_common` to unlock live parameter pushing, cross-bot correlation lockouts, and one-click Emergency Flatten across the entire fleet.
4. **Stage D — Multi-Asset Expansion (Phases 2–4):** Add Watchdog + Telegram Alerts + News Hub (Phase 2), Regime Router + Drift Monitor + AI Analyst (Phase 3), and plug in `CryptoVenueAdapter` (CCXT) & `EquitiesVenueAdapter` (Alpaca/IBKR) (Phase 4).
