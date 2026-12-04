# Jervis Autonomous Trading System — Phase 4: Validation Lab, Prop-Firm Scaling & Multi-Asset Adapters

**Scope:** Monte Carlo Resampling & Risk-of-Ruin Simulator, Walk-Forward Optimization Efficiency (`WFE`) Evaluator, Strategy Promotion Pipeline, Multi-Account & Prop-Firm Rule Enforcer, and Live-Ready Crypto (Binance) & US Equities (Alpaca) VenueAdapters.  
**Isolation Guarantee:** Built strictly inside `jervis_system/`. Zero modifications to existing running MT5 bots (`mt5/*`), runners (`src/trading_platform/*`), or port-`8787` dashboard.

---

## 1. Validation Lab Foundations (`jervis_os.lab`)

### 1.1 Monte Carlo Trade Resampling & Drawdown Percentiles
A single historical equity curve represents only one chronological ordering of trades. To quantify **sequence-of-returns risk** and size capital safely before going live, `MonteCarloSimulator` executes $N$ synthetic paths (default `1,000` paths, seeded deterministically for reproducibility) via:
- **Bootstrap Resampling (with replacement)** or **Permutation Reshuffling** of realized R-multiples (`r_1, r_2, ..., r_k`) scaled by candidate `risk_per_trade_pct` (fixed-fractional compounding).
- **Outputs:**
  - Terminal Equity percentiles: `P5` (adverse), `P50` (median), `P95` (favorable)
  - Max Drawdown percentiles: `P50` (typical), `P95` (institutional sizing benchmark), `P99` (tail stress)
  - `prob_breach_max_dd`: % of paths hitting the account's hard Max Drawdown cap (e.g., `8%` or `10%`)
  - `prob_ruin`: % of paths breaching ruin floor (e.g., `25%` depletion)
  - `prob_profit_target`: % of paths reaching a Prop-Firm profit target (e.g., `+8%`) **before** breaching max drawdown!
  - **Recommended Safe Risk %:** Automatically finds the highest per-trade risk % whose `P95` Max Drawdown stays comfortably inside `80%` of the account's hard Max DD cap.

### 1.2 Walk-Forward Efficiency (`WFE`)
To detect curve-fitting before capital is deployed, `WalkForwardValidator` partitions a chronological R-multiple or return series into rolling In-Sample (IS) and Out-of-Sample (OOS) folds (default `4` folds, `70%` IS / `30%` OOS):

$$\text{WFE} = \left(\frac{\text{OOS Mean Expectancy}}{\text{IS Mean Expectancy}}\right) \times 100\%$$

- `WFE >= 70%` → `ROBUST` (strong generalization)
- `50% <= WFE < 70%` → `ACCEPTABLE` (passable, monitor live drift)
- `WFE < 50%` or negative OOS expectancy → `OVERFIT_RISK` (blocks promotion to live!)

### 1.3 Deterministic Strategy Promotion Pipeline
Every bot moves through an explicit, audited maturity lifecycle:
`RESEARCH → BACKTEST → SHADOW → MICRO_LIVE (0.25x cap) → FULL_LIVE (1.00x cap)`

Automated readiness gates verify:
1. Minimum trade sample count (e.g., `>= 10` for Shadow, `>= 20` for Micro-Live, `>= 40` for Full-Live)
2. Positive rolling R-expectancy & Profit Factor `>= 1.20`
3. Monte Carlo `P95` Max DD `< max_drawdown_pct` & `prob_breach_max_dd <= 5%`
4. Walk-Forward `WFE >= 50%`
5. Bot is not currently `SHADOW_DEMOTED` by the Phase 3 CUSUM Drift Monitor.

---

## 2. Multi-Account & Prop-Firm Rule Governance (`jervis_os.accounts`)

Traders frequently run a **Personal Live Account**, a **Demo R&D Account**, and **Prop-Firm Challenge / Funded Accounts** simultaneously. `AccountManager` tracks multiple `AccountProfile` records with distinct risk envelopes:

| Rule | Personal Account | Prop-Firm Challenge / Funded |
| :--- | :--- | :--- |
| **Drawdown Type** | Static Peak Equity HWM | `STATIC` or `INTRADAY_TRAILING` or `EOD_TRAILING` |
| **Daily Loss Cap** | Soft/Hard (`2.5%`) | Hard (`4.0%–5.0%` including floating loss) |
| **Max Drawdown** | `8%–12%` | Hard (`6%–10%`) |
| **Profit Target** | None | `8%–10%` (Phase 1) / `5%` (Phase 2) |
| **Min Trading Days** | `0` | `3–5` distinct trading days |
| **Consistency Rule** | Off | Best single day profit `<= 30%` (or `40%`) of total realized profit |

`PropFirmComplianceReport` computes real-time **Daily Loss Buffer**, **Max DD Buffer**, **Profit Target Progress %**, **Trading Days Completed**, and **Consistency Ratio (`best_day_pnl / total_realized_pnl`)** — warning immediately if a single big winning day requires additional pacing days or reduced risk to stay compliant!

---

## 3. Live-Ready Multi-Asset Venue Adapters (`jervis_os.venues`)

Implemented with pure `httpx` + Python stdlib (`hmac`, `hashlib`, `urllib.parse`) — zero extra package dependencies:
1. **`BinanceCryptoAdapter` (`venues/crypto_adapter.py`):**
   - Public market quotes (`GET /api/v3/ticker/bookTicker`) work out of the box with no key (or fallback seamlessly if offline).
   - Authenticated account/positions/orders via `JERVIS_BINANCE_API_KEY` + `JERVIS_BINANCE_API_SECRET` (supports Binance Testnet `https://testnet.binance.vision` by default!).
   - Strictly `armed=False` (READ-ONLY) unless explicitly armed.
2. **`AlpacaEquitiesAdapter` (`venues/equities_adapter.py`):**
   - Connects to Alpaca Paper (`https://paper-api.alpaca.markets`) or Live (`https://api.alpaca.markets`) REST v2 using `JERVIS_ALPACA_API_KEY` + `JERVIS_ALPACA_API_SECRET`.
   - Implements full `VenueAdapter` contract (`get_account_state`, `list_positions`, `list_pending_orders`, `get_quote`, `close_position`, `cancel_order`) with strict `armed=False` read-only protection by default.
