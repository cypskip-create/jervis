# Strategy Specification: Multi-Timeframe Trend Pullback (`mtf_trend_pullback_v2.0.0`)

Designed specifically for liquid **Forex pairs** (`EURUSD`, `GBPUSD`, `USDJPY`, `AUDUSD`, `USDCAD`, `USDCHF`, `EURGBP`, `EURJPY`, `GBPJPY`) and **Spot Gold** (`XAUUSD`). *(NASDAQ / US100 is intentionally excluded and will be built as a separate dedicated bot with index-specific logic.)*

## 1. Multi-Timeframe Architecture

| Timeframe | Role | Rules |
| :--- | :--- | :--- |
| **H1** | Macro Trend & Strength | **Bullish:** `Close > EMA(50) > EMA(200)`, `EMA(50)` sloping up over 3 bars, `ADX(14) >= 20`, `+DI > -DI`. **Bearish:** inverse. Otherwise **Neutral** (no trades). |
| **M15** | Intermediate Alignment & Volatility Regime | `EMA(20)` aligned with H1 trend vs `EMA(50)` and `M15 Close` holding beyond `EMA(50)`. M15 `ATR(14) / SMA(ATR, 20) >= 0.55` (blocks dead/choppy ranges). |
| **M5** | Precision Execution | Pullback into `EMA(20)` value zone (`±0.35 × ATR`) within the last 4 closed bars without breaking `EMA(50)` (`±0.50 × ATR`), short-term `RSI(14)` pullback (`<= 46` long / `>= 54` short) turning back in trend direction, plus closed-bar candle confirmation (**Engulfing**, **Pin-Bar Rejection**, or **Displacement Close**). |

## 2. Asset-Calibrated Volatility & Spread Parameters

| Profile | Symbols | SL Bounds (M5 ATR) | Target R:R | Max Spread | Trail Multiplier |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `forex_major` | EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, EURGBP | `1.3 – 2.5 × ATR` | `2.0R` | `2.5 pips` & `<= 0.25 × ATR` | `1.20 × ATR` |
| `forex_jpy_cross` | GBPJPY, EURJPY | `1.6 – 3.0 × ATR` | `2.0R` | `3.5 pips` & `<= 0.25 × ATR` | `1.40 × ATR` |
| `gold` | XAUUSD / GOLD | `1.8 – 3.2 × ATR` | `2.2R` | `0.65 price` & `<= 0.25 × ATR` | `1.50 × ATR` |

## 3. Session Liquidity Filter

- Active trading window: **07:00 – 17:00 UTC** (London Open through London/NY overlap and NY morning).
- Friday entry cutoff: **18:00 UTC** (no new trades before the weekend).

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
4. **Dynamic ATR Trailing Stop after `+1.3R`:**
   - Smoothly trails SL behind price using asset-calibrated M5 ATR, strictly respecting broker `stops_level` and `freeze_level`.
5. **M15 Trend Reversal Early Exit:**
   - Closes open positions early if the M15 `EMA(20)/EMA(50)` trend flips decisively against the trade.
6. **Pre-Weekend & Stagnant Trade Protection:**
   - Flattens open trades Friday at **20:30 UTC** and closes stagnant trades (`< +0.5R`) held longer than 8 hours.
