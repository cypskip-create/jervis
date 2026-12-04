# Jervis Autonomous Trading System — 24/7 Deployment & Safe Cutover Guide

This guide explains how to move from **Isolated Sandbox Testing** to **24/7 Live Autonomous Operations** without risking your currently running bots.

---

## Stage 1: Isolated Sandbox Validation (Default — Zero Live Impact)

```powershell
.\jervis_system\start_system.ps1
```
Open **`http://127.0.0.1:8790`** and verify all 12 Sandbox Safety Drills across:
- **Command Overview**: Cross-bot USD correlation cap, Drawdown Throttler, Daily Loss circuit breaker, Naked SL alert, Emergency Flatten modal.
- **Operations (24/7)**: Imminent USD CPI news blackout, Watchdog stale-heartbeat recovery, Deduplicated alerts, Telegram Remote Command Console.
- **Intelligence & AI**: Volatility shock routing, CUSUM alpha decay → Shadow auto-demotion, Safe Desk Briefing.
- **Validation Lab & Accounts**: Monte Carlo P95 drawdown sizing, Walk-Forward Efficiency (`WFE`), Strategy Promotion gates, Prop-Firm Consistency Rule tracking.

---

## Stage 2: Safe Read-Only Observation of Your Live MT5 Terminal

Run Jervis OS alongside your existing running bots with **zero write access** to MT5 orders or existing control files:

```powershell
.\jervis_system\start_system.ps1 -Mode mt5_readonly -BridgeMode isolated_sandbox -Port 8790
```

Verify that live balance, equity, open positions, and the Cross-Bot Currency Exposure Matrix match your MT5 terminal 100%.

---

## Stage 3: Opt-In Two-Way Connection to Demo EAs (When You Are Ready)

1. Copy [JervisSystemBridge.mqh](file:///c:/Users/cypri/OneDrive/Desktop/Jervis/jervis_system/connectors/JervisSystemBridge.mqh) into your MT5 `MQL5\Include\` folder.
2. In your Demo EA (e.g., `JervisMultiMarketEA.mq5`), include the header and call:
   - `g_bridge.SyncControl(InpRiskPercent, InpMaxOpenFX);` on timer
   - `if(!g_bridge.CanOpenNewTrades()) return;` before opening trades
   - `if(g_bridge.IsCurrencyBlocked("USD") || g_bridge.IsCurrencyInNewsBlackout("USD")) return;`
   - `double live_risk = g_bridge.EffectiveRiskPercent(InpRiskPercent);`
   - `g_bridge.WriteHeartbeat("ACTIVE", open_cnt, latency_ms, regime, msg);`
   - `g_bridge.LogScannerDecision(sym, engine, "SKIP", code, detail, spread);`
3. Launch Jervis OS with the dedicated MT5 Common subfolder mirror (`Common\Files\jervis_os\` — never overwrites legacy `jervis_control.cfg`):

```powershell
.\jervis_system\start_system.ps1 -Mode mt5_armed -BridgeMode live_mt5_common -Port 8790
```

---

## Stage 4: 24/7 VPS Hosting & Secure Remote Access (No Public Ports)

1. **Dedicated Windows VPS:** Host MT5 + `jervis_system` on a low-latency Windows VPS close to your broker server (e.g., London LD4 or New York NY4).
2. **Process Persistence:** Register `start_system.ps1 -NoBrowser` as a Windows Service via **NSSM** (Non-Sucking Service Manager) or Windows Task Scheduler ("At startup", restart on failure every 1 minute).
3. **Private Remote Dashboard Access (Tailscale / WireGuard):**
   - Install **Tailscale** on the VPS and your phone/laptop.
   - Bind Jervis OS to your Tailscale IP (`--host <tailscale_ip> --port 8790`) — **never expose port 8790 directly to the public internet.**
4. **Live Mobile Alerts & Remote Control via Telegram:**
   Set environment variables before launch (or inside a local `.env` file):
   ```powershell
   $env:JERVIS_TELEGRAM_BOT_TOKEN = "<token from @BotFather>"
   $env:JERVIS_TELEGRAM_CHAT_IDS  = "<your numeric chat_id>"
   $env:JERVIS_DISCORD_WEBHOOK_URL = "<optional discord webhook>"
   ```
   Enable `telegram_polling_enabled` via `PUT /api/ops/config` — Telegram long-polling works cleanly behind NAT with zero inbound firewall ports!

---

## Stage 5: Enabling Crypto (Binance) & US Equities (Alpaca)

When ready to expand beyond Forex/Gold/NASDAQ:
```powershell
# Binance Testnet (default safe URL) or Live
$env:JERVIS_BINANCE_API_KEY    = "<key>"
$env:JERVIS_BINANCE_API_SECRET = "<secret>"
$env:JERVIS_BINANCE_BASE_URL   = "https://testnet.binance.vision"

# Alpaca US Equities Paper (default safe URL) or Live
$env:JERVIS_ALPACA_API_KEY     = "<key>"
$env:JERVIS_ALPACA_API_SECRET  = "<secret>"
$env:JERVIS_ALPACA_BASE_URL    = "https://paper-api.alpaca.markets"
```
Both adapters default strictly to `armed=False` (read-only) until explicitly armed.
