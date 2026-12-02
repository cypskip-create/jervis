# Strategy Specification: Multi-Timeframe Trend Pullback (`mtf_trend_pullback_v2.1.0`)

Designed specifically for liquid **Forex pairs** (`EURUSD`, `GBPUSD`, `USDJPY`, `AUDUSD`, `USDCAD`, `USDCHF`, `EURGBP`, `EURJPY`, `GBPJPY`) and **Spot Gold** (`XAUUSD`). *(NASDAQ / US100 runs as a separate dedicated bot with index-specific logic.)*

## 1. Multi-Timeframe Architecture

| Timeframe | Role | Rules |
| :--- | :--- | :--- |
| **H1** | Macro Trend, Strength & Exhaustion | **Bullish:** `Close > EMA(50) > EMA(200)`, `EMA(50)` sloping up over 3 bars, `ADX(14) >= 22`, `+DI > -DI`, minimum EMA separation `>= 0.25 × H1 ATR` (blocks noisy flat crossovers), and H1 overextension cap `|Close - EMA(50)| <= 4.0 × H1 ATR` (blocks parabolic blow-offs). **Bearish:** inverse. Otherwise **Neutral** (no trades). |
| **M15** | Intermediate Alignment & Volatility Regime | `EMA(20)` aligned with H1 trend vs `EMA(50)` and `M15 Close` holding beyond `EMA(50)`. M15 `ATR(14) / SMA(ATR, 20) >= 0.55` (blocks dead/choppy ranges). |
| **M5** | Precision Execution & Quality Ranking | **Fresh-bar guard** (`<= 45s` into new M5 bar), **M5 EMA(20) aligned & sloping with trend** vs `EMA(50)` (V-reversal guard), pullback into `EMA(20)` value zone (`±0.35 × ATR`) within the last 4 closed bars, signal bar must **reclaim EMA(20)** on the trend side without chasing (`<= 1.25 × ATR` from EMA 20), short-term `RSI(14)` pullback (`<= 48` long / `>= 52` short) turning back in trend direction, quality closed-bar candle confirmation (**Engulfing**, **Pin-Bar Rejection**, or **Displacement Close** with `range >= 0.50 × ATR`), structural SL **rejected if overextended** (never silently clamped inside the swing), **>= 1.0R room** before Prior Day High/Low (`PDH`/`PDL`), and **2-pass quality-score ranking** across all pairs inside an **atomic cross-chart mutex & bar-dedup lock**. |

## 2. Asset-Calibrated Volatility, SL Floor & Spread Parameters

| Profile | Symbols | SL Bounds (M5 ATR) | Min SL Floor | Target R:R | Max Spread | Trail Multiplier |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `forex_major` | EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, EURGBP | `1.3 – 3.0 × ATR` | `8.0 pips` | `2.0R` | `2.5 pips` & `<= 0.25 × ATR` | `1.20 × ATR` |
| `forex_jpy_cross` | GBPJPY, EURJPY | `1.6 – 3.4 × ATR` | `12.0 pips` | `2.0R` | `3.5 pips` & `<= 0.25 × ATR` | `1.40 × ATR` |
| `gold` | XAUUSD / GOLD | `1.8 – 3.6 × ATR` | `$2.00` | `2.2R` | `0.65 price` & `<= 0.25 × ATR` | `1.50 × ATR` |

## 3. Auto-DST Session Liquidity Filter

- Automatically tracks **UK DST (`BST`/`GMT`)** and **US Eastern DST (`EDT`/`EST`)** so the bot starts right at European/London liquidity open and stretches through the full London/NY overlap + NY momentum:
  - **Summer (UK BST / US EDT, late Mar – late Oct):** **06:00 – 17:00 UTC** *(09:00 – 20:00 EAT Kenya; catches Frankfurt 06:00 UTC, London Open 07:00 UTC, full overlap, through 13:00 EDT)*
  - **Winter (UK GMT / US EST, late Oct – late Mar):** **07:00 – 18:00 UTC** *(10:00 – 21:00 EAT Kenya; catches Frankfurt 07:00 UTC, London Open 08:00 UTC, full overlap, through 13:00 EST)*
- Portfolio diversification & anti-chop guardrails: `max_positions_per_currency = 1`, `post_loss_cooldown = 30m`, `max_losses_per_symbol_per_day = 1`, and Friday entry cutoff **18:00 UTC**.

## 4. Full Active Trade Lifecycle Management (Entry to Close)

Every order carries a broker-side **hard Stop Loss** and **hard Take Profit** at entry as a permanent fail-safe. In addition, the active trade manager supervises every open position continuously:

1. **High-Impact Financial News Protection:**
   - Blocks new entries **30 minutes before** through **20 minutes after** high-impact economic releases matching the symbol's currencies (`EUR`/`USD` for EURUSD, `GBP`/`JPY` for GBPJPY, `USD` for XAUUSD).
   - **Proactively closes open positions 15 minutes before** a high-impact release on an affected currency so trades are not caught in news whipsaws or spread explosions.
   - **MQL5 EA:** uses MT5's built-in Economic Calendar (`CalendarValueHistory`).
   - **Python Bot:** uses cached ForexFactory weekly JSON feed (`ff_calendar_thisweek.json`) with offline cache fallback.
2. **Unscheduled Flash-Volatility Circuit Breaker:**
   - Detects sudden breaking news shocks (spread `>= 3.5×` limit or forming M5 bar `>= 3.0× ATR` moving adversely against the position) -> exits immediately and enforces a 15-minute cooldown.
3. **Breakeven + 50% Partial Profit at `+1.0R`:**
   - At `+1.0R`, closes 50% of volume (when volume allows splitting above broker `volume_min`) and moves SL to `entry + 0.10R` (risk-free).
4. **Adaptive 5-Bar Chandelier Trailing Stop after `+1.3R`:**
   - Smoothly trails SL behind the 5-bar high/low extreme using asset-calibrated M5 ATR, strictly respecting broker `stops_level` and `freeze_level`.
5. **Winner-Protected M15 Trend Reversal Early Exit:**
   - Closes losing or stagnant open positions (`< +0.8R`) early if the M15 `EMA(20)/EMA(50)` trend flips decisively against the trade, while letting `+0.8R+` winners trail smoothly.
6. **Pre-Weekend, Margin Cap & Post-Loss Cooldown Protection:**
   - Flattens open trades Friday at **20:30 UTC**, closes stagnant trades (`< +0.5R`) held longer than 8 hours, caps per-trade margin usage at 25% of equity (`OrderCalcMargin`), and pauses re-entries on a symbol for **15 minutes** after a losing close.

---

# Dedicated NASDAQ-100 Bot (`nasdaq_orb_vwap_v2.1.0`)

Because NASDAQ-100 (`NAS100` / `US100` / `USTEC` / `NDX100`) exhibits sharp New York equities open auction sweeps, strong intraday trend extensions, and overnight gap risk, it runs as a **separate dedicated bot** (distinct Magic Number `26092903`) with exact **US DST-aware New York (`America/New_York`)** timing.

## 1. Triple-Engine NY Session Architecture

| Engine | Window (New York ET) | Setup Rules |
| :--- | :--- | :--- |
| **Engine 0 (`ny_premarket_pullback`)** | `08:30 – 09:20 ET` *(3:30–4:20 PM EAT summer / 4:30–5:20 PM EAT winter)* | Captures US futures & macro-open institutional trend flow before the cash bell (pauses `09:20–09:30 ET` to avoid open-bell whipsaw). Requires full H1 (`EMA 50/200` + separation + overextension guard + `ADX >= 22` + `+DI/-DI`) + M15 + M5 alignment, EMA(20) reclaim without chasing (`<= 1.25 × ATR`), RSI turn, quality candle (`range >= 0.50 × ATR`), and PDH/PDL clearance. |
| **Engine A (`orb_vwap_retest`)** | `09:40 – 12:00 ET` | Measures the **10-minute Opening Range** (`09:30–09:40 ET`, `ORH`/`ORL`) for earlier institutional open capture while filtering the chaotic opening 5m spike. Validates range sanity (`0.30–2.60 × M15 ATR`), blocks counter-H1 traps, requires a clean M5 breakout close outside `ORH`/`ORL` on the correct side of **Session-Anchored VWAP** (`09:30 ET`), then triggers on a **retest + quality candle** or high-conviction displacement bar. |
| **Engine B (`ny_vwap_pullback`)** | `09:45 – 15:00 ET` *(unlocked 30m earlier)* | Requires full **H1 (`EMA 50/200` + `ADX >= 22`) + M15 + M5 alignment**. Enters on an M5 pullback into the **Session VWAP / EMA(20)** confluence zone with EMA(20)/VWAP reclaim, anti-chase (`<= 1.25 × ATR`), `RSI(14)` turn, quality candle confirmation, and PDH/PDL clearance. |

## 2. NASDAQ-Specific Risk & Full Trade Lifecycle

- **Daily Limits & Safety**: Max **2 trades per NY session** (counted accurately from NY midnight), **2-loss daily lockout**, max 1 open NASDAQ position, **cross-chart atomic mutex + bar dedup**, **fresh-bar guard (`<= 45s`)**, **30m post-loss cooldown**, and spread filter (`<= 4.0 index points` & `<= 0.20 × M5 ATR`).
- **Hard SL & TP**: ATR-calibrated structural stop (`1.2–2.8× ATR` for ORB; `1.4–3.2× ATR` for Pullbacks) with **`30.0 index points` minimum SL floor**, overextended stops rejected (never clamped inside swing), **PDH/PDL >= 1.0R clearance guard**, and `2.2R` hard Take Profit.
- **USD High-Impact News Exit**: Maps all NASDAQ broker tickers to `USD`; blocks new entries 30m before / 20m after and **closes open positions 15m before** High-Impact USD releases (CPI, NFP, FOMC, PPI, etc.).
- **Failed-Breakout Time Stop**: Exits early if open `>= 20 minutes`, never reached `+0.5R`, currently negative, and price falls back across Session VWAP or OR midpoint.
- **Scale-Out & Runner Trail**: Takes **50% partial profit + Breakeven+** at `+1.0R`, starts ATR trailing at `+1.3R`, and tightens runners behind **M5 EMA(9)** at `+1.5R+`.
- **Mandatory End-of-Day Flatten (`15:50 ET`)**: Closes all open NASDAQ positions 10 minutes before the `16:00 ET` US equities cash close (zero overnight gap risk).
