# Jervis Terminal — Institutional Architecture & Staged Build Plan

> Complete research & architecture reference stored in the workspace alongside `jervis_system/docs/BLOOMBERG_TERMINAL_RESEARCH.md`.

## Summary of Architecture Layers (Open Source Quant Stack × Terminal Functions)

1. **Data & Market Hub (`jervis_os.terminal.market_hub`, `jervis_os.terminal.news_wire`)**
   - Live multi-provider feeds (MT5 venue, Binance public klines/tickers, CoinGecko global, Yahoo Finance multi-timeframe charts, open.er-api USD/KES, NSE Kenya feed, multi-source RSS news wire) with deterministic offline fallbacks.
   - Multi-timeframe OHLCV bars (`M15`, `H1`, `H4`, `D1`, `W1`) + server-computed technical study overlays (`EMA20`, `EMA50`, `EMA200`, `Donchian20`, `Bollinger20`, `RSI14`, `MACD`, `ATR14`, `Weekly Open`, `PWH/PWL`) + `IMAP` heat-grid + `TREN` news velocity/sentiment.
2. **Single-Copy-of-Truth Warehouse (`jervis_os.terminal.warehouse`)**
   - Columnar **Apache Arrow / Parquet** time-series storage (`jervis_system/data/warehouse/`) queried in-place via **DuckDB** SQL (with graceful automatic fallback).
3. **Quant Lab (`jervis_os.terminal.bquant` — `BQNT <GO>`)**
   - **GARCH(1,1)** volatility forecasting (`sigma_t^2 = omega + alpha * eps_{t-1}^2 + beta * sigma_{t-1}^2`).
   - **MAC3-inspired PCA-Shrinkage Covariance & Multi-Factor Risk Decomposition**.
   - **Declarative BQL Query Engine** & **Interactive Strategy Backtest Sweep** (Donchian Breakout, EMA Cross, RSI Mean-Reversion).
4. **Intelligence, Economics & Indices (`jervis_os.terminal.intelligence_bi` — `BI`, `BECO`, `WIRP`, `WB`, `INDX`)**
   - Sector & macro primers, Central Bank policy NLP trackers (`Fedspeak`/`ECBspeak`/`CBKspeak`), World Bond yield curves (`WB`), WIRP rate probability tables, and rules-based multi-asset thematic indices (`INDX` including BNEF-style energy transition & Kenya banking composites).
5. **Research Management (`jervis_os.terminal.rms` — `RMS`, `NOTE`)**
   - SQLite-persisted research notes & investment theses tagged by ticker/conviction/horizon, linked to live positions & holdings, and indexed in Hermes FTS5 episodic memory.
6. **Conversational Terminal Copilot (`jervis_os.terminal.askb` — `ASKB`)**
   - Grounded natural-language Q&A + 6 reusable agentic workflows + history/favorites + citations across live market data, news, portfolio risk, and RMS notes.
7. **Terminal Pro UI (`jervis_os.web.static`)**
   - Global `<GO>` command bar (`Ctrl+K` / `/`), World Session Clocks (`NYC`, `LDN`, `TYO`, `SYD`, `NBO`), 3 themes (`Dark`, `Terminal Obsidian-Amber`, `Light`), Pro Multi-Chart Workbench (`G <GO>` candlesticks/OHLC/volume/RSI/MACD/studies/MT5 SL-TP overlays/2×2 Quad/COMP), `IMAP` Heat-Grid, `Research & BI`, `Quant Lab`, `PORT` Holdings Manager, and `ASKB` Copilot drawer.
