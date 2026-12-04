# Jervis Autonomous Trading System — Phase 3: Intelligence & Adaptivity Specification

**Scope:** Automated Market Regime Detection & Strategy Routing (with Hysteresis), Statistical Strategy Decay / Drift Detection (CUSUM + Shadow Mode Auto-Demotion), and a Safe-Mode AI Desk Analyst.  
**Isolation Guarantee:** Built strictly inside `jervis_system/`. Zero modifications to existing running MT5 bots (`mt5/*`), runners (`src/trading_platform/*`), or port-`8787` dashboard.

---

## 1. Quantitative Research Foundations

### 1.1 Market Regime Detection & Hysteresis Routing
Static-parameter strategies suffer their largest drawdowns when a market shifts out of their native regime (e.g., running an H1 Donchian breakout in tight mean-reverting chop, or running an M1 scalper during an unscheduled volatility shock).

We classify each symbol continuously across three orthogonal quantitative features:
1. **Kaufman Efficiency Ratio ($\text{ER}$):**
   $$\text{ER}_t = \frac{|\text{Close}_t - \text{Close}_{t-N}|}{\sum_{i=0}^{N-1} |\text{Close}_{t-i} - \text{Close}_{t-i-1}|} \in [0, 1]$$
   Measures directional signal-to-noise ($\text{ER} \to 1$: clean trend; $\text{ER} \to 0$: oscillating chop).
2. **Average Directional Index ($\text{ADX}_{14}$):** Measures trend strength independent of direction ($\text{ADX} > 25$: firm trend; $\text{ADX} < 18$: trendless range).
3. **ATR Volatility Expansion Ratio ($\text{VR}$):**
   $$\text{VR}_t = \frac{\text{ATR}_{\text{short}}(5)}{\text{ATR}_{\text{long}}(20)}$$
   - $\text{VR} \ge 2.1$ → `HIGH_VOL_SHOCK` (crisis / macro shock)
   - $\text{VR} \le 0.50$ (or spread exceeding `1.25×` normal cap) → `DEAD_LIQUIDITY`

**Anti-Chatter Hysteresis:**
Switching on a single threshold causes rapid flip-flopping and transaction drag. The detector enforces dual entry/exit bounds:
- Entering `TRENDING_CLEAN` requires $\text{ER} \ge 0.36$ and $\text{ADX} \ge 25$; exiting back to `RANGING_CHOP` requires $\text{ER} < 0.22$ or $\text{ADX} < 18$.
- Entering `HIGH_VOL_SHOCK` triggers immediately at $\text{VR} \ge 2.10$; releasing requires $\text{VR} \le 1.65$.

**Strategy-Aware Routing Matrix:**
| Regime | `forex_core` (H1 Donchian) | `forex_scalper` (M1 Sweep/BOS) | `nasdaq_core` (Crabel/Connors) |
| :--- | :---: | :---: | :---: |
| `TRENDING_CLEAN` | `1.00×` | `1.00×` | `1.00×` |
| `RANGING_CHOP` | `0.40×` | `0.65×` | `0.75×` |
| `HIGH_VOL_SHOCK` | `0.50×` | `0.00×` (Paused) | `0.50×` |
| `DEAD_LIQUIDITY` | `0.25×` | `0.00×` (Paused) | `0.25×` |
| `UNKNOWN` | `1.00×` | `1.00×` | `1.00×` |

### 1.2 Live Alpha Decay & Strategy Drift Monitor (CUSUM + Shadow Mode)
Cumulative P&L lags too much to catch strategy degradation early. Instead, we monitor each bot's stationary sequence of realized **R-multiples** ($r_1, r_2, \dots, r_t$) and **execution slippage** using a one-sided downward **CUSUM (Cumulative Sum Control Chart)**:

$$S_t = \max\left(0,\; S_{t-1} + (\mu_0 - r_t - k)\right)$$

Where:
- $\mu_0$ is the strategy's expected baseline R-expectancy (e.g., `+0.25R`),
- $k$ is the noise allowance (e.g., `0.15R`), absorbing ordinary losing streaks,
- $S_t$ accumulates sustained underperformance relative to baseline.

**Four-Stage Governance Ladder:**
1. **`HEALTHY` (`1.00×`):** $S_t < h_{\text{warn}}$ and rolling expectancy / profit factor within normal range.
2. **`WATCH` (`0.75×`):** $S_t \ge h_{\text{warn}}$ (e.g., `2.2`) or rolling Profit Factor dips below `1.15`. Advisory warning logged.
3. **`DECAYING` (`0.50×`):** $S_t \ge h_{\text{decay}}$ (e.g., `3.5`) or rolling expectancy turns negative across $\ge N_{\min}$ trades. Alert dispatched; live risk cut in half.
4. **`SHADOW_DEMOTED` (`0.00×` live capital):** $S_t \ge h_{\text{demote}}$ (e.g., `5.0`). When `auto_demote_on_decay=True`, live entries are blocked (`STRATEGY_SHADOW_DEMOTED` in Portfolio Risk Governor + `SHADOW_MODE=1` on the two-way bus), while shadow/simulated trade outcomes continue recording until rolling edge recovers or the operator promotes the bot back to live!

### 1.3 Safe-Mode AI Desk Analyst (Dual-Layer Advisory Boundary)
To capture the intelligence benefits of AI trading agents without hallucination or prompt-injection hazards:
- **Hard Separation of Concerns:** The Desk Analyst operates strictly in **Read-Only Advisory Mode**. It has *zero* execution methods, *cannot* modify stop-losses or risk limits directly, and outputs structured recommendations (`posture`, `findings`, `suggested_commands`) that a human operator (or deterministic rule) must explicitly approve.
- **Deterministic Core + Optional LLM Narrative:**
  - Always works offline with **zero API keys** via a quantitative rule-based desk synthesis engine analyzing drawdown tier, currency concentration, macro news horizon, regime shifts, strategy drift, and `"Why No Trade?"` scanner bottlenecks.
  - When `JERVIS_GEMINI_API_KEY` or `JERVIS_LLM_API_KEY` is configured in the environment, optionally enriches the narrative via REST (`httpx`) with strict timeout and automatic fallback to deterministic mode on any network or schema error.

---

## 2. Phase 3 Module Layout (`jervis_system/src/jervis_os/intelligence/`)

```text
jervis_os/intelligence/
├── __init__.py
├── regime.py    # Rolling OHLC bar collector + ER/ADX/ATR-Ratio hysteresis RegimeDetector + StrategyRouter
├── drift.py     # TradeOutcome model + CUSUM/Rolling-Expectancy/PF DriftMonitor + Shadow Mode governance
└── analyst.py   # Safe-Mode DeskAnalyst (Deterministic Quantitative Briefing + optional LLM enrichment)
```

### Integration Into Phases 1 & 2
1. **AuditStore:** New `trade_outcomes` table (records live & shadow closed R-multiples, slippage, net PnL per bot) + `desk_briefings` table.
2. **PortfolioRiskGovernor:** Accepts optional `intelligence_multiplier` and `shadow_demoted` flag — deterministically rejects live orders for `SHADOW_DEMOTED` bots (`STRATEGY_SHADOW_DEMOTED`) and multiplies effective trade risk by `min(drawdown_throttle, regime_multiplier, drift_multiplier)`.
3. **Two-Way Bridge & MQL5 Connector:** Publishes `BOT.<id>.REGIME_MULT`, `BOT.<id>.DRIFT_STATE`, `BOT.<id>.SHADOW_MODE`, and `PORTFOLIO_REGIME` on `jervis_os_control.cfg` + helper `IsShadowDemoted()` in `connectors/JervisSystemBridge.mqh`.
4. **Control Center UI:** New **Intelligence** tab displaying live per-symbol Market Regime Matrix, Bot Drift / CUSUM Health & Shadow Promote/Demote controls, and the **AI Desk Briefing & Recommendations** panel — plus 3 new Sandbox drills (`Trigger Market Chop/Shock`, `Simulate Strategy Alpha Decay`, `Generate Desk Briefing`).
