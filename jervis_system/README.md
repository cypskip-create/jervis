# Jervis Autonomous Trading System (`jervis_system`) — Full System (Phases 1–4)

**Unified Safety Core + 24/7 Autonomous Operations + Adaptive Intelligence + Validation Lab & Multi-Account Scaling** for the Jervis multi-asset autonomous trading platform (Forex first; live-ready adapters for Crypto & US Equities).

> **Strict Isolation Guarantee:** Everything in this folder is 100% isolated from the running MT5 bots (`mt5/`), existing runners (`src/trading_platform/`), existing dashboard (port `8787`), and live `data/jervis_control.cfg`. Nothing outside `jervis_system/` is modified or written to in default mode.

## What Phase 1 + Phase 2 Deliver

### Phase 1 — Unified Safety & Control Core
1. **Portfolio Risk Governor (`jervis_os.risk`)**
   - Unified global daily loss, weekly loss, and peak/trailing drawdown circuit breakers across all bots combined.
   - **Currency & Factor Exposure Decomposition** (`EURUSD` → `+EUR/-USD`, `XAUUSD` → `+XAU/-USD`, future `BTCUSDT` → `+BTC/-USD`, `AAPL` → `+AAPL/+US_TECH`) with cross-bot currency and correlation cluster caps.
   - **Tiered Drawdown Risk Throttler with Hysteresis** (scales risk down smoothly in drawdown, requires recovery buffer before stepping back up).
   - Mandatory stop-loss validation, spread/price collars, runaway order-rate throttling, and **Centralized Macro News Blackout gate**.
2. **Global Kill Switch & Emergency Flatten (`jervis_os.execution`)**
   - Persistent mode state machine (`RUNNING`, `PAUSED`, `HALTED_RISK`, `EMERGENCY_FLATTEN`).
   - Idempotent cancel-all + priority position liquidation with retry and post-flatten verification.
   - Continuous **Position & Safety Reconciler** detecting naked positions (`MISSING_SL`), orphan tickets, stale bot heartbeats, and config ACK drift.
3. **Two-Way Control & Telemetry Bus (`jervis_os.bridge` + `connectors/JervisSystemBridge.mqh`)**
   - Atomic `.tmp` → `os.replace()` outbound control packets (`jervis_os_control.json` + MQL5-native `jervis_os_control.cfg`) carrying live risk %, max positions, mode, blocked currencies, news blackout/exit currencies, and watchdog state.
   - Inbound bot heartbeats and append-only NDJSON **"Why No Trade?" scanner decision feed**.

### Phase 2 — 24/7 Autonomous Operations (`jervis_os.ops`)
4. **24/7 Watchdog & Bounded Self-Healing (`ops/watchdog.py`)**
   - Continuously probes venue connectivity, AlgoTrading status, control bridge integrity, bot heartbeat freshness, and position SL safety.
   - Exponential backoff recovery with rolling failure budget (`3` per 15 min) and automatic `FAIL_SAFE` auto-pause degradation to prevent restart storms.
5. **Centralized Macro & News Calendar Hub (`ops/news_hub.py`)**
   - Unified ForexFactory weekly JSON feed (with local disk cache) + custom/manual macro/earnings events.
   - Coordinated **Entry Blackout Windows** (30m before → 20m after High-Impact releases) and **Proactive Pre-News Exit Windows** (15m before) propagated to both the Risk Governor and the two-way bot bus across all asset classes.
6. **Multi-Channel Alert Dispatcher (`ops/notifications.py`)**
   - Deduplicated real-time alerts (TTL cooldown anti-spam) delivered to In-App SQLite log, **Telegram**, **Discord Webhooks**, and generic Webhooks with strict secret masking.
7. **Authenticated Telegram Remote Command Gateway (`ops/telegram_gateway.py`)**
   - Strict `chat_id` allowlist (unauthorized attempts blocked & logged to `SECURITY` audit trail), NAT-friendly long-polling, and full remote commands: `/status`, `/positions`, `/risk`, `/news`, `/alerts`, `/pause`, `/resume`, `/bot <id> on|off`, `/setrisk <id> <pct>`, and guarded `/flatten CONFIRM`.
   - Includes a built-in **Interactive Remote Command Console** in the UI to test every command before adding live Telegram credentials.

### Phase 3 — Intelligence & Adaptivity (`jervis_os.intelligence`)
8. **Market Regime Detector & Strategy Router (`intelligence/regime.py`)**
   - Classifies every tracked symbol using **Kaufman Efficiency Ratio**, **Wilder ADX(14)**, and **ATR Volatility Ratio** with dual-threshold hysteresis (`TRENDING_CLEAN`, `RANGING_CHOP`, `HIGH_VOL_SHOCK`, `DEAD_LIQUIDITY`).
   - Dynamically routes per-bot risk multipliers (e.g., auto-pausing M1 scalping during volatility shocks while letting swing/dip-buy engines adapt smoothly).
9. **Strategy Drift / Alpha Decay Monitor & Shadow Mode (`intelligence/drift.py`)**
   - Runs one-sided downward **CUSUM** + rolling R-expectancy, Profit Factor, and slippage diagnostics per bot.
   - Automatically throttles or demotes decaying strategies into **Shadow Mode** (`0.00×` live capital, `SHADOW_MODE=1` on the bridge) with 1-click operator promotion back to live.
10. **Safe-Mode AI Desk Analyst (`intelligence/analyst.py`)**
    - Strictly **Read-Only Advisory** engine (zero execution authority) generating structured Desk Briefings, risk posture classifications, and operator-reviewable recommendations — deterministic offline baseline + optional Gemini (`JERVIS_GEMINI_API_KEY`) or OpenAI-compatible (`JERVIS_LLM_API_KEY`) narrative enrichment.

### Phase 4 — Validation Lab, Prop-Firm Scaling & Multi-Asset Adapters (`jervis_os.lab`, `jervis_os.accounts`, `jervis_os.venues`)
11. **Monte Carlo & Walk-Forward Validation Lab (`lab/monte_carlo.py`, `lab/walk_forward.py`, `lab/promotion.py`)**
    - Runs 1,000-path bootstrap/permutation Monte Carlo simulations (P5/P50/P95 equity, P50/P95/P99 tail Max DD, Risk-of-Ruin, Target-Before-DD probability, and Recommended Safe Risk %).
    - Evaluates rolling In-Sample vs Out-of-Sample **Walk-Forward Efficiency (`WFE %`)** to catch curve-fitting (`<50%`) before live deployment.
    - Enforces deterministic strategy graduation gates (`RESEARCH → BACKTEST → SHADOW → MICRO_LIVE → FULL_LIVE`).
12. **Multi-Account & Prop-Firm Compliance Manager (`accounts/manager.py`)**
    - Manages Personal Demo/Live, Prop-Firm Challenge/Funded (Static, Intraday Trailing, EOD Trailing DD, Profit Target, Min Trading Days, Best-Day Consistency Rule), Crypto, and Equities accounts side by side.
13. **Live-Ready Multi-Asset Venue Adapters (`venues/crypto_adapter.py`, `venues/equities_adapter.py`)**
    - Pure `httpx` + HMAC-SHA256 `BinanceCryptoAdapter` (Testnet default, read-only lock) and REST v2 `AlpacaEquitiesAdapter` (Paper default, read-only lock).

### Optional Live Alerting, LLM & Multi-Asset Environment Variables
```powershell
$env:JERVIS_TELEGRAM_BOT_TOKEN  = "<bot_token>"
$env:JERVIS_TELEGRAM_CHAT_IDS   = "<your_numeric_chat_id>"
$env:JERVIS_DISCORD_WEBHOOK_URL = "https://discord.com/api/webhooks/..."
$env:JERVIS_GEMINI_API_KEY      = "<optional_gemini_key>"
$env:JERVIS_BINANCE_API_KEY     = "<optional_binance_key>"
$env:JERVIS_BINANCE_API_SECRET  = "<optional_binance_secret>"
$env:JERVIS_ALPACA_API_KEY      = "<optional_alpaca_key>"
$env:JERVIS_ALPACA_API_SECRET   = "<optional_alpaca_secret>"
```

See [docs/RESEARCH_AND_ARCHITECTURE.md](docs/RESEARCH_AND_ARCHITECTURE.md), [docs/PHASE2_OPERATIONS_RESEARCH.md](docs/PHASE2_OPERATIONS_RESEARCH.md), [docs/PHASE3_INTELLIGENCE_RESEARCH.md](docs/PHASE3_INTELLIGENCE_RESEARCH.md), [docs/PHASE4_LAB_AND_SCALING_RESEARCH.md](docs/PHASE4_LAB_AND_SCALING_RESEARCH.md), and [docs/DEPLOYMENT_AND_CUTOVER.md](docs/DEPLOYMENT_AND_CUTOVER.md) for full specifications and 24/7 VPS cutover instructions.

## Quick Start

From the repository root (`c:\Users\cypri\OneDrive\Desktop\Jervis`):

```powershell
# Launch in isolated Sandbox mode (simulated Forex/Gold/NASDAQ/Scalper fleet, zero live impact)
.\jervis_system\start_system.ps1

# Or run directly via Python
$env:PYTHONPATH = "jervis_system\src"
.\.venv\Scripts\python.exe -m jervis_os --mode sandbox --port 8790

# Read-only observation of your live MT5 terminal (still isolated bridge, zero order impact)
.\.venv\Scripts\python.exe -m jervis_os --mode mt5_readonly --port 8790
```

## Run Tests

```powershell
$env:PYTHONPATH = "jervis_system\src"
.\.venv\Scripts\python.exe -m pytest jervis_system\tests -v
```

See [docs/RESEARCH_AND_ARCHITECTURE.md](docs/RESEARCH_AND_ARCHITECTURE.md) for the complete research findings, formulas, and Phase 1–4 roadmap.
