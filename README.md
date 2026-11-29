# Jervis — Broker-Agnostic MT5 Trading Bots (Forex, Gold & NASDAQ-100)

Multi-timeframe algorithmic trading bots built to work with **any MetaTrader 5 broker** (auto-discovers broker symbol suffixes like `.raw`, `z`, `m`, `.pro`, `+`, `GOLD`, `USTEC`, `US100.cash`, negotiates `IOC`/`FOK`/`RETURN` filling modes, respects `stops_level`/`freeze_level`, and sizes positions accurately in any account currency).

## Two Dedicated Trading Systems

1. **Forex & Gold Bot** (Magic `26092902`) — `EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, EURGBP, EURJPY, GBPJPY, XAUUSD`
   - **Strategy (`H1 + M15 → M5`)**: H1 macro trend (`EMA 50/200` + slope + `ADX 14 >= 20` + `+DI/-DI`), M15 structure (`EMA 20/50`) & ATR volatility filter, M5 `EMA 20` pullback + `EMA 20` slope alignment + `RSI 14` exhaustion/resumption + closed-candle confirmation + PDH/PDL room-to-run guard.
   - **Active Management**: Hard SL/TP (`2.0R` Forex / `2.2R` Gold), `+1.0R` 50% partial close + Breakeven+, `+1.3R` 5-bar Chandelier ATR trailing stop, winner-protected M15 trend-flip exit (`< +0.8R`), margin safety cap (`25%`), 15m post-loss cooldown, Friday `20:30 UTC` flatten, high-impact financial news exit, and flash-volatility circuit breaker.
   - **Native MT5 EA**: [mt5/JervisMultiMarketEA.mq5](mt5/JervisMultiMarketEA.mq5)
   - **Python Runner**: [src/trading_platform/demo_runner.py](src/trading_platform/demo_runner.py)
   - **OpenMarket Visual Script**: [openmarket/jervis_forex_gold.wrun.ts](openmarket/jervis_forex_gold.wrun.ts)

2. **NASDAQ-100 Bot** (Magic `26092903`) — `NAS100 / US100 / USTEC`
   - **Strategy (NY Cash Session, DST-aware)**: Dual-engine **15m Opening Range Breakout (`09:45–12:00 ET`)** + **Session-Anchored VWAP Pullback (`10:15–15:00 ET`)** with H1/M15 trend alignment, `EMA 20` slope alignment, and PDH/PDL room-to-run guard.
   - **Active Management**: Hard SL/TP, `+1.0R` 50% partial + Breakeven+, failed-breakout time stop, 5-bar Chandelier + `M5 EMA(9)` runner trail, USD high-impact news exit, flash-volatility guard, 15m post-loss cooldown, and mandatory `15:50 ET` EOD flatten.
   - **Native MT5 EA**: [mt5/JervisNasdaqEA.mq5](mt5/JervisNasdaqEA.mq5)
   - **Python Runner**: [src/trading_platform/nasdaq_runner.py](src/trading_platform/nasdaq_runner.py)
   - **OpenMarket Visual Script**: [openmarket/jervis_nasdaq_orb_vwap.wrun.ts](openmarket/jervis_nasdaq_orb_vwap.wrun.ts)

## Quick Start

See [docs/MT5_EA_SETUP.md](docs/MT5_EA_SETUP.md) for MT5 Expert Advisor & Python setup, and [STRATEGIES.md](STRATEGIES.md) for full strategy rules.

### Install & Verify

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,mt5]"
pytest -q
ruff check src tests
mypy src
```

### Run Python Bots (Any MT5 Broker)

```powershell
# Forex & Gold (dry-run, then demo auto-trade)
python -m trading_platform.demo_runner --poll-seconds 5
python -m trading_platform.demo_runner --auto-trade --poll-seconds 5

# NASDAQ-100 (dry-run, then demo auto-trade)
python -m trading_platform.nasdaq_runner --poll-seconds 3
python -m trading_platform.nasdaq_runner --auto-trade --poll-seconds 3
```

## Repository Structure

```text
mt5/
  JervisMultiMarketEA.mq5         Native MT5 EA — Forex & Gold (Magic 26092902)
  JervisNasdaqEA.mq5              Native MT5 EA — NASDAQ-100 (Magic 26092903)
openmarket/
  jervis_forex_gold.wrun.ts       OpenMarket visual strategy — Forex & Gold
  jervis_nasdaq_orb_vwap.wrun.ts  OpenMarket visual strategy — NASDAQ-100
src/trading_platform/
  domain.py                       TradeProposal & StrategyDecision models
  market_data.py                  Quote & MarketBar models
  market_structure.py             Direction & Candle models
  mt5_adapter.py                  Universal broker-agnostic MT5 client
  news_guard.py                   Economic calendar & flash-volatility guard
  trade_manager.py                Full lifecycle active trade manager
  demo_runner.py                  CLI Python bot — Forex & Gold
  nasdaq_runner.py                CLI Python bot — NASDAQ-100
  strategies/
    mtf_pullback.py               H1/M15 -> M5 Forex & Gold strategy + Wilder indicators
    nasdaq_orb_vwap.py            NY Cash Session ORB + VWAP NASDAQ-100 strategy
tests/                            Unit & simulation test suite
docs/MT5_EA_SETUP.md              MT5 EA & Python bot setup guide
STRATEGIES.md                     Strategy specification
```
