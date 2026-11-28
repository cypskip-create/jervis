# Jervis — Broker-Agnostic MT5 Forex & Gold Trading Bot

Multi-timeframe algorithmic Forex & Gold trading system built to work with **any MetaTrader 5 broker** (auto-discovers broker symbol suffixes like `.raw`, `z`, `m`, `.pro`, `+`, `GOLD`, negotiates `IOC`/`FOK`/`RETURN` filling modes, respects `stops_level`/`freeze_level`, and sizes positions accurately in any account currency).

## What's Included

- **Researched Multi-Timeframe Strategy (`H1 + M15 → M5`)**:
  - **H1**: Macro trend alignment (`EMA 50 / EMA 200` + slope) and trend strength (`ADX 14 >= 20`, `+DI/-DI`).
  - **M15**: Intermediate structure alignment (`EMA 20 / EMA 50`) and ATR volatility health filter (avoids dead chop).
  - **M5**: Dynamic `EMA 20` value-zone pullback + `RSI 14` exhaustion & resumption + closed-candle price action confirmation (Engulfing, Rejection Pin Bar, or Displacement Close).
  - **Markets**: `EURUSD`, `GBPUSD`, `USDJPY`, `AUDUSD`, `USDCAD`, `USDCHF`, `EURGBP`, `EURJPY`, `GBPJPY`, and `XAUUSD` (Gold). *(NASDAQ will be built as a separate dedicated bot.)*
- **Full Trade Lifecycle Management (Entry to Exit)**:
  - Hard broker-side **Stop Loss** and **Take Profit** on every entry (`2.0R` Forex / `2.2R` Gold, ATR-calibrated).
  - **+1.0R**: Automatic 50% partial profit taking (when volume allows) + move SL to **Breakeven+** (`entry + 0.10R`).
  - **+1.3R+**: Dynamic **ATR Trailing Stop** ratcheting strictly in profit.
  - **Early Exit**: Exits on confirmed **M15 trend reversal**, stagnant max-hold timeout, or **Friday pre-weekend flatten** (20:30 UTC).
- **Financial News & Flash-Shock Protection**:
  - Automatically maps every pair to its currencies (`EUR`/`USD`, `GBP`/`JPY`, `USD` for Gold).
  - Blocks new entries **30 min before to 20 min after** High-Impact economic news.
  - **Actively closes open trades 15 min before** High-Impact news on affected currencies.
  - **Unscheduled Flash-Volatility Circuit Breaker**: exits open trades on sudden adverse spread/ATR shocks and enforces a 15-minute cooldown.
- **Two Dedicated Broker-Agnostic Trading Systems**:
  1. **Forex & Gold Bot** (Magic `26092902`):
     - Native MT5 EA: [mt5/JervisMultiMarketEA.mq5](mt5/JervisMultiMarketEA.mq5)
     - Python Bot: [src/trading_platform/demo_runner.py](src/trading_platform/demo_runner.py)
  2. **Dedicated NASDAQ-100 Bot** (Magic `26092903` — NY Cash Session 15m ORB + Session VWAP + Pullback + Failed-ORB Stop + 15:50 ET EOD Flatten):
     - Native MT5 EA: [mt5/JervisNasdaqEA.mq5](mt5/JervisNasdaqEA.mq5)
     - Python Bot: [src/trading_platform/nasdaq_runner.py](src/trading_platform/nasdaq_runner.py)

## Quick Start

See [docs/MT5_EA_SETUP.md](docs/MT5_EA_SETUP.md) for step-by-step MT5 EA and Python runner setup, and [STRATEGIES.md](STRATEGIES.md) for full strategy rules.

### Development & Tests

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,mt5]"
pytest -q
ruff check src tests
mypy src
```

### Run the Python Bot (Any MT5 Broker)

```powershell
# Dry-run scanner (no orders sent)
python -m trading_platform.demo_runner --poll-seconds 5

# Active demo auto-trading + full trade & news management
python -m trading_platform.demo_runner --auto-trade --poll-seconds 5
```

## Repository Map

```text
mt5/JervisMultiMarketEA.mq5                  Native broker-agnostic MT5 Expert Advisor
src/trading_platform/strategies/mtf_pullback.py  H1/M15 -> M5 strategy & Wilder indicators
src/trading_platform/news_guard.py           Economic calendar & flash-volatility guard
src/trading_platform/trade_manager.py        Full lifecycle active trade manager
src/trading_platform/mt5_adapter.py          Universal broker-agnostic MT5 client & demo adapter
src/trading_platform/demo_runner.py          Standalone / CLI Python MT5 trading bot
tests/                                       Unit & end-to-end simulation test suite
```
