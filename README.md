# Quant MT5 Platform

Research-first multi-market trading platform centered on MT5. Dashboard execution remains paper-only by default. Broker demo orders require an explicit call to the optional Windows adapter and a validated demo-account allow-list.

## Project status

Phases 0 through 11 have implementation baselines: centralized risk, proposal-only strategy engines, paper execution/reconciliation, deterministic backtesting, an authenticated operations API and React dashboard, an isolated demo-only MT5 adapter, and Docker/operations scaffolding. Broker and deployment acceptance checks remain outstanding. Phase 12 is **NOT READY**; live mode is unsupported and cannot be enabled. See [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), the [deployment runbook](docs/DEPLOYMENT_OPERATIONS.md), and the [live readiness review](docs/LIVE_READINESS.md).

## Requirements

- Python 3.12+
- Git
- Node.js 20+ for the dashboard
- PostgreSQL and a Windows MT5 terminal only for later integration/deployment phases

## Development setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Configuration reads `config/defaults.toml`, then optional `.env`, then process environment. Copy `.env.example` to `.env` for local overrides; never put secrets in tracked files. Execution mode is `paper` by default. Live mode is intentionally unsupported.

Apply the local database migration with `alembic upgrade head`. Set `TRADING_PLATFORM_DATABASE_URL` to use a PostgreSQL URL and install `.[postgres]`; local development defaults to SQLite.

## API and dashboard

Copy `.env.example` to `.env`, replace `TRADING_PLATFORM_AUTH_SIGNING_KEY` with at least 32 random bytes, and set the database URL and allowed dashboard origin. Apply migrations and seed disabled reference records:

```powershell
alembic upgrade head
python -m trading_platform.seed_reference_data
python -m trading_platform.create_admin
uvicorn trading_platform.api:app --host 127.0.0.1 --port 8000
```

In another terminal:

```powershell
cd dashboard
npm install
npm run dev
```

The initial admin is created interactively; its password is stored as a scrypt hash. API tokens expire after eight hours. Keep the API bound to localhost behind an HTTPS reverse proxy when accessed remotely, restrict CORS to the dashboard origin, and keep the signing key outside source control. Emergency-stop reset requires an administrator. The “disable and close” policy remains unavailable until a broker execution adapter can safely validate and perform closes.

### MT5 multi-market demo scanner

On Windows, log in to the allow-listed demo account in the isolated portable MT5 terminal. The Jervis Python runner scans enabled, explicitly mapped gold and FX symbols on completed M5 bars, applying the gold structural strategy or the FX continuation/liquidity strategies. If multiple candidates appear on a scan, it selects the highest reward/risk candidate. It allows one account position at a time, requires the terminal's **Algo Trading** switch, checks the demo account allow-list, and routes orders through the risk gate. Auto-trading remains opt-in with `TRADING_PLATFORM_DEMO_AUTO_TRADE=true`; keep dashboard global execution disabled. This is a demo validation tool, not proof of profitability.

To start the Python observer/runner manually, open **Jervis MT5 Demo Portable**, confirm the demo account is connected, and enable **Algo Trading** on MT5's toolbar (the icon should be green). If the toggle will not stay enabled, open **Tools → Options → Expert Advisors**, check **Allow algorithmic trading**, and apply. Then open PowerShell in the repository root and run:

```powershell
.\.venv\Scripts\python.exe -m trading_platform.demo_runner --poll-seconds 5
```

The native chart-attached EA is `mt5/JervisMultiMarketEA.mq5`. Compile it in MetaEditor (F7), then attach **JervisMultiMarketEA** to any one chart; it scans the configured `InpSymbols` list on a timer, so one chart is enough. The default list is XAUUSDz plus nine FX pairs. It requires a demo account on the configured Exness demo server, Algo Trading enabled, SL/TP on every order, 0.25% equity risk, spread filters and at most one account-wide open position. Review its Experts log and chart status panel. Remove the EA from the chart to stop it. Do not run the Python auto-trader and this EA together: both can otherwise submit orders. The Python scanner remains available as an alternative; broker-specific mappings are stored locally in the database and must match the names shown by that broker's MT5 terminal.

For the optional Docker Compose deployment, see [docs/DEPLOYMENT_OPERATIONS.md](docs/DEPLOYMENT_OPERATIONS.md). Do not expose its loopback-only ports directly to the internet.

## Optional MT5 demo adapter

The adapter is an explicit Python API, isolated from dashboard commands. On Windows, install `pip install -e '.[mt5]'`, log in to the MT5 terminal UI with a demo account, and set `TRADING_PLATFORM_MT5_DEMO_SERVER` plus the positive, comma-separated `TRADING_PLATFORM_MT5_DEMO_ACCOUNT_IDS` allow-list. `TRADING_PLATFORM_MT5_MAX_QUOTE_AGE_SECONDS` defaults to 5 and is bounded to 60 seconds. See the deployment runbook for other configuration. The adapter refuses real accounts, stale quotes, unknown symbols, unsupported volume/fill settings and known duplicate signal tags. It is not validated with a broker and has no durable order-intent ledger; do not use it unattended. All settings continue to reject live mode.

Run `python -m trading_platform.readiness` to see the fail-closed evidence checklist. A completed checklist only permits a separate review and never enables live trading.

## Backtesting

Use `trading_platform.backtesting.run_backtest` with timezone-aware, bid OHLC bars and an explicit proposal callback. The callback receives only history through the current timestamp. Proposals fill at the next bar open, spread is applied to executable sides, slippage and round-trip commission are modeled, and when a bar touches both stop and target the stop wins. Remaining trades are marked out at the last available close. Each result includes a canonical input data hash, trade journal, portfolio/trade/day/week/drawdown risk gates, chronological IS/OOS/final splitting helpers, rolling walk-forward windows, and return/drawdown/cost metrics grouped by instrument, strategy, session, and regime. It is a bar-based research simulator, not tick-level fill modeling. Maximum drawdown uses closed trade equity and can understate intratrade drawdown; CAGR is omitted for periods shorter than a year. Persist results with `persist_backtest` inside the caller's database transaction.

## Repository map

```text
src/trading_platform/  shared package and validated settings
migrations/            Alembic migration environment and revisions
config/                safe non-secret defaults
docs/                  future runbooks and design references
tests/                 deterministic unit/integration tests
mt5/                   future native MT5 artifacts/adapters
dashboard/             React/TypeScript operations interface
```

See [STRATEGIES.md](STRATEGIES.md), [RISK_MANAGEMENT.md](RISK_MANAGEMENT.md), and [DATABASE_DESIGN.md](DATABASE_DESIGN.md) for the initial contracts.
See [MARKET_STRUCTURE.md](MARKET_STRUCTURE.md) for exact pivot, sweep, retest and regime definitions.
