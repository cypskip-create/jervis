# Jervis Autonomous Bloomberg Terminal — Research & Architecture Blueprint

> **Vision:** Evolve Jervis OS v2 from an autonomous bot controller into a **Personal Autonomous Bloomberg Terminal** — combining institutional market intelligence (Forex, Crypto, **Kenyan Stock Market / NSE**, Commodities, Global Macro, Live News Wire, Screener, Security Tearsheets, and `PORT` Portfolio/VaR/Attribution Analytics) with our **Zero-Click Self-Learning Autonomous Trading Engine** in one interconnected workspace.
> **Build Priority:** Research -> Architecture -> Complete Backend & Engine Implementation (`jervis_os/terminal/`) -> Structural Navigation Split (`Observatory` = Bloomberg Home vs. `Dashboard` = Full Bot Management Workstation). Visual UI design polish is deferred until after the full system engine is built, per user direction.

---

## 1. Bloomberg Terminal Core Functions & How Jervis Improves Every One

| Bloomberg Function | Institutional Capability | Known Bloomberg Limitation | Jervis Autonomous OS Upgrade |
|---|---|---|---|
| **Command Bar (`<TICKER> <FUNC> <GO>`)** | Instant keyboard-first navigation (`EURUSD GP`, `SCOM DES`, `PORT`, `ECO`, `FXC`, `TOP`, `EQS`). | Steep learning curve; arcane 4-letter codes only; passive lookup. | Supports **both** classic Bloomberg mnemonics (`SCOM DES`, `EURUSD GP`, `FXC`, `NSE`, `CRYP`, `PORT`, `TOP`, `ECO`, `EQS`, `CORR`, `ALRT`) **and** natural aliases (`BOTS`, `DREAM`, `MEMORY`, `RISK`), returning structured JSON payloads directly wired into live bots and portfolio state. |
| **`WEI` + `NSE` (Equities & Kenyan Stock Market)** | World Equity Indices & exchange monitors. | Weak retail accessibility for Nairobi Securities Exchange (NSE) + KES holdings. | First-class **Kenyan Stock Market (`NSE`) Engine**: tracks `NASI`, `NSE 20`, `NSE 25`, `NSE 10`, top 18 NSE blue chips (`SCOM`, `EQTY`, `KCB`, `EABL`, `COOP`, `ABSA`, `SCBK`, `NCBA`, `BAT`, `SBIC`, `KEGN`, `JUB`, `BKG`, `KPLC`, `DTK`, `IMH`, `BAMB`, `CTUM`), EAT trading session clock (`09:30–15:00 EAT`, T+3 CDSC), **CBK CBR (`8.75%`), Kenya 91/182/364-day T-Bill yields, inflation, and `USD/KES` (`~130.10`)**. |
| **`FXC` & `WCR` (Forex Cross Matrix & Sovereign Rates)** | Live FX cross-rate grid + global central bank policy rates. | Disconnected from execution bots and currency exposure caps. | Full **8×8 G10 + KES FX Cross-Rate Matrix** (`USD, EUR, GBP, JPY, CAD, AUD, CHF, KES`) fused directly with our live **Portfolio Risk Governor currency net exposure** so you see both market moves and your live bot exposure in one view. |
| **`CRYP` (Crypto Market Monitor)** | Crypto prices, market cap, volume, BTC dominance. | Secondary add-on inside traditional terminal. | Native **24/7 Crypto Market Engine** powered by keyless Binance Public API + CoinGecko global stats (with automatic offline/cached resilience): top pairs (`BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, `XRPUSDT`, `ADAUSDT`, `LINKUSDT`, `AVAXUSDT`), 24h movers, funding/volatility context, wired directly to `crypto_binance`. |
| **`TOP` & `CN` (Global & Local News Wire)** | Real-time breaking news filtered by asset/ticker. | Massive headline overload with zero connection to automated risk or memory. | **Multi-Source Keyless RSS Wire** (Federal Reserve, ECB, Yahoo Finance, CoinDesk, CoinTelegraph, Kenyan financial feeds) with automatic asset-class & ticker tagging, deterministic sentiment/impact scoring, deduplication, and 1-click indexing into **Hermes FTS5 Episodic Memory**. |
| **`DES` / `GP` / `FA` (Security Tearsheet, Charting & Fundamentals)** | Unified security "ID card", historical OHLCV with technical overlays, and financial ratios. | Static research page; no link to strategy regime or live positions. | **Unified Security Intelligence Tearsheet** for ANY ticker (Forex, Crypto, NSE Kenya stock, Gold, NASDAQ): live quote + 24h change, multi-timeframe OHLCV + RSI/SMA/ATR/Regime/FreqAI `DI` technicals, fundamental profile (Sector, P/E, Dividend Yield, Market Cap, EPS for NSE/Equities), ticker-filtered news, and **your live bot positions & historical trade P&L on that ticker**. |
| **`EQS` & `MOST` (Multi-Asset Screener & Market Movers)** | Filter securities by technical, valuation, volume, and momentum criteria. | Siloed per asset class. | **Cross-Asset Screener (`EQS`)** filtering across Forex, Crypto, and NSE Kenya simultaneously by asset class, sector, 24h % change, RSI, Regime (`TRENDING_CLEAN` / `RANGING_CHOP`), Dividend Yield (NSE), P/E ratio, and volume — plus `MOST` top gainers/losers/most active across every market. |
| **`PORT` & `CORR` (Portfolio Risk, VaR, Attribution & Correlation)** | Institutional portfolio analytics: holdings, VaR/CVaR, Brinson attribution, stress testing, correlation matrix. | Black-box factor models; doesn't unify active algorithmic FX bots with long-term NSE stocks, T-bills, and spot crypto. | **Personal Multi-Asset `PORT` Engine**: unifies **Active Autonomous Bots (MT5)** + **Long-Term Personal Holdings (NSE Kenya stocks, Kenya T-Bills/MMFs, Spot Crypto, Cash)** reported in **both `USD` and `KES`**, computing Parametric & Historical **95%/99% VaR & CVaR**, Asset-Class & Sector Allocation, Brinson-style Attribution, **Cross-Asset Pearson Correlation Matrix (`CORR`)**, Historical Stress Scenarios (e.g., *USD +5% Shock*, *Crypto -30% Crash*, *NSE -15% Pullback*, *CBK +200bps Hike*), and **AI/Deterministic Portfolio Commentary**. |
| **`ALRT` (Smart Alerts & Watchlists)** | Price and news keyword triggers. | Passive pop-up spam. | **Unified Watchlists & Condition Alerts (`ALRT`)** supporting Price Above/Below, % Move, Regime Transition, and News Keyword triggers routed cleanly through our **Management-by-Exception (`T0–T3`) Router** (no spam!). |

---

## 2. Architecture: OpenBB Provider-Registry Pattern Inside `jervis_os/terminal/`

Borrowing the cleanest architectural lesson from **OpenBB Platform** (decoupled Provider Registry + Transform-Extract-Transform normalization into strict Pydantic/Dataclass models), we introduce a clean, zero-regression `jervis_os/terminal/` package inside `jervis_system/src/jervis_os/`:

```mermaid
flowchart TB
    subgraph Providers["Pluggable Market Data Providers (Keyless Live + Offline Cache/Fallback)"]
        P1["FX Provider (MT5/Sim + Frankfurter ECB + open.er-api USD/KES)"]
        P2["Crypto Provider (Binance Public REST + CoinGecko Global)"]
        P3["NSE Kenya Provider (NSE Blue-Chips, NASI/NSE20/25/10, CBK CBR & T-Bills)"]
        P4["News & Macro RSS Provider (Fed, ECB, CoinDesk, Yahoo, Kenya Business)"]
    end

    subgraph Core["jervis_os/terminal/ Core Engine"]
        HUB["MarketDataHub (TTL Cache, Rate Guard, Normalized MarketQuote & Bars)"]
        CMD["CommandRouter (<TICKER> <FUNC> <GO> Parser & Dispatcher)"]
        SCR["MultiAssetScreener (EQS / MOST / FXC / WEI / CRYP / NSE)"]
        DES["SecurityTearsheetEngine (DES / GP / FA / Technicals + Live Bot Context)"]
        PORT["PortfolioAnalyticsEngine (PORT / CORR / VaR / CVaR / Stress / USD+KES)"]
        ALRT["WatchlistAlertEngine (ALRT / Watchlists -> T0-T3 Exception Router)"]
    end

    subgraph Auto["Existing Jervis Autonomous Trading OS v2"]
        SUP["JervisSupervisor + 4-Cadence Autopilot"]
        MEM["Hermes FTS5 Episodic Memory + Nightly Dreamer"]
        RISK["Constitutional Risk Governor + MT5/Binance/Alpaca Venues"]
    end

    Providers --> HUB
    HUB --> CMD & SCR & DES & PORT & ALRT
    Auto <--> PORT & DES & ALRT & CMD
```

### Key Reliability Engineering Principles
1. **Live-First with Zero-Crash Offline Fallback:** Every external provider uses short timeouts (`4s`), TTL response caching (`30s–300s`), and automatic graceful fallback to local cached/seeded market baselines so tests run 100% deterministically with zero flakiness and the terminal remains completely functional even if an upstream API is temporarily unreachable.
2. **Dual-Currency Reporting (`USD` & `KES`):** Every portfolio holding, bot equity balance, NSE share value, and VaR figure can be inspected natively in `USD` or `KES` via the live `USDKES` rate (`~130.10`).
3. **100% Interconnected With Autonomy:**
   - Opening `EURUSD DES` immediately shows live FX rate, regime, FreqAI `DI`, news, **and** your active `forex_core` / `forex_scalper` positions and historical P&L on `EURUSD`.
   - Opening `PORT` merges your live trading-bot equity & open positions with your personal NSE Kenya holdings (`SCOM`, `EQTY`, `KCB`, Kenya T-Bills) and spot crypto (`BTC`, `ETH`) into one unified net-worth & risk view.
   - `ALRT` price/keyword alerts flow straight through our `T0–T3` Exception Router.

---

## 3. Navigation & Information Architecture Split (Observatory vs. Dashboard)

Per your explicit layout instruction:
- **`Observatory` (Bloomberg Terminal Home Page):** Executive multi-market command overview showing:
  1. **Autonomous Bots Performance Summary** (compact KPIs + mini equity sparkline/chart + Autopilot status)
  2. **Entire Forex Market Summary** (G10 majors, USD/KES, FXC cross strip, top FX movers)
  3. **Entire Crypto Market Summary** (BTC, ETH, SOL, total market cap, BTC dominance, 24h movers)
  4. **Entire Kenyan Stock Market (`NSE`) Section** (`NASI`, `NSE 20`, `NSE 25`, top NSE stocks `SCOM`, `EQTY`, `KCB`, `EABL`, `COOP`, `ABSA`, `SCBK`, CBK CBR & 91-day T-bill yield, EAT market session status)
  5. **Global Macro, News Wire (`TOP`) & Upcoming Economic Events (`ECO`)**
  6. **Unified Portfolio Net-Worth Summary (`PORT`)** in `USD` & `KES`
- **`Dashboard` (Dedicated Trading Bot Management & Analytics Workstation):** Holds **all** full trading-bot features previously placed in Observatory (6-cell KPI ribbon, full interactive drag-scrub equity chart, 6-pillar Jervis Score radar, Bot Split strip, Live Open Positions + Partial Close, Recent Auto-Journaled Closed Trades).
- **`Daily Journal`**, **`Trade Log`**, **`Reports & MAE/MFE`**, **`Autopilot & Evolution`**, and **`Fleet & Bot Controls`** remain cleanly separated dedicated views.
- **`Terminal` / Command Bar (`<TICKER> <FUNC> <GO>`):** Accessible globally to inspect any security (`DES`/`GP`), screen markets (`EQS`), inspect `PORT`/`CORR`, or jump to any module.
