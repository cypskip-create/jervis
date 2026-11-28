# Setup Guide: Jervis Forex & Gold Bot (Any MT5 Broker)

Jervis works with **any MetaTrader 5 broker** (Exness, IC Markets, Pepperstone, FTMO, FundedNext, XM, Vantage, Tickmill, OctaFX, etc.). You do **not** need to configure broker suffixes (`EURUSDz`, `EURUSD.raw`, `EURUSDm`, `GOLD`, etc.) — Jervis automatically discovers the tradable symbol names, filling modes (`IOC`/`FOK`/`RETURN`), stop/freeze levels, and currency-converted lot sizes from your connected MT5 terminal.

You can run **either**:
- **Option A (Recommended):** The native MT5 Expert Advisor (`mt5/JervisMultiMarketEA.mq5`) directly inside MetaTrader 5.
- **Option B:** The Python MT5 Bot (`python -m trading_platform.demo_runner`) attached to your open MT5 terminal.

> **Important:** Do **not** run both the native EA and the Python bot at the same time on the same account.

---

## Option A: Native MT5 Expert Advisor (`mt5/JervisMultiMarketEA.mq5`)

1. Open **any MetaTrader 5 terminal** and log in to your **Demo** (or Live) account.
2. Copy `mt5/JervisMultiMarketEA.mq5` into your MT5 data folder under `MQL5\Experts\` (in MT5: **File → Open Data Folder → MQL5 → Experts**).
3. Open **MetaEditor** (**F4**), open `JervisMultiMarketEA.mq5`, and press **F7** to compile (verify **0 errors, 0 warnings**).
4. In MT5 **Navigator → Expert Advisors**, right-click → **Refresh**.
5. Drag **JervisMultiMarketEA** onto **any single chart** (one chart scans and manages all configured Forex pairs + Gold automatically).
6. Enable **Allow Algo Trading** in the EA's **Common** tab and make sure the MT5 toolbar **Algo Trading** button is **green**.
7. Review inputs if desired:
   - `InpSymbols`: `EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD,USDCHF,EURGBP,EURJPY,GBPJPY,XAUUSD` (suffixes auto-discovered).
   - `InpAllowLiveTrading`: `false` by default (Demo safety lock). Set to `true` only after verifying on Demo.
   - `InpRiskPercent`: `0.50` (0.5% of equity per trade).
   - `InpEnableNewsGuard`: `true` (uses MT5's built-in Economic Calendar — blocks new entries 30m before / 20m after high-impact news and exits open trades 15m before release).

---

## Option B: Python MT5 Bot (`trading_platform.demo_runner`)

1. Open your MT5 terminal, log in to your broker account, and turn **Algo Trading** ON (green).
2. Install dependencies:
   ```powershell
   python -m pip install -e ".[mt5]"
   ```
3. First test in safe **dry-run scanner mode** (scans all pairs and logs signals without sending orders):
   ```powershell
   python -m trading_platform.demo_runner --poll-seconds 5
   ```
4. Enable **Demo auto-trading & full trade lifecycle management**:
   ```powershell
   python -m trading_platform.demo_runner --auto-trade --poll-seconds 5
   ```
5. Optional flags:
   - `--allow-live`: allow running on a real/live MT5 account (default is Demo-only).
   - `--symbols EURUSD,GBPUSD,GBPJPY,XAUUSD`: customize traded symbols.
   - `--risk 0.005`: equity risk fraction per trade (default 0.5%).
   - `--max-positions 2`: max simultaneous open positions.
   - `--terminal-path "C:\Path\To\terminal64.exe"`: target a specific MT5 install if multiple are installed.

---

# Setup Guide: Dedicated NASDAQ-100 Bot (`NAS100` / `US100` / `USTEC`)

The NASDAQ-100 bot uses its own **Magic Number (`26092903`)** so it can safely run alongside the Forex & Gold bot (`26092902`) on the same MT5 account, or completely standalone. It automatically discovers your broker's NASDAQ ticker (`NAS100`, `USTEC`, `USTECz`, `US100`, `US100.cash`, `NDX100`, `USTECH`, `NQ100`, etc.).

## Option A: Native MT5 NASDAQ EA (`mt5/JervisNasdaqEA.mq5`)

1. Copy `mt5/JervisNasdaqEA.mq5` into your MT5 data folder under `MQL5\Experts\`.
2. Open **MetaEditor** (**F4**), open `JervisNasdaqEA.mq5`, and press **F7** to compile (**0 errors, 0 warnings**).
3. Attach **JervisNasdaqEA** onto your NASDAQ chart (e.g. `USTEC` / `US100` / `NAS100` M5) and enable **Allow Algo Trading**.
4. Leave `InpBrokerSymbolOverride` blank to auto-discover your broker's NASDAQ symbol automatically.

## Option B: Python NASDAQ Bot (`trading_platform.nasdaq_runner`)

```powershell
# Dry-run scanner (no orders sent)
python -m trading_platform.nasdaq_runner --poll-seconds 3

# Active Demo auto-trading + full NASDAQ trade & USD news management
python -m trading_platform.nasdaq_runner --auto-trade --poll-seconds 3
```

> Do not run both `JervisNasdaqEA.mq5` and `trading_platform.nasdaq_runner` simultaneously on the same account.
