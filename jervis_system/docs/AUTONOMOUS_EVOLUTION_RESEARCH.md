# Jervis Autonomous Trading OS v2 — Master Research & Evolution Blueprint

> **Status:** Research & Architecture Specification Complete (No application code modified)  
> **Scope:** Deep forensic audit of existing Jervis bots, legacy dashboard, and Phase 1–4 `jervis_system/`, combined with institutional quant architecture, Hermes Agent self-improving loops, anti-overfitting statistics, and Management-by-Exception engineering.  
> **Isolation Guarantee:** Zero files outside `jervis_system/` are touched. Existing production bots (`mt5/*`) and legacy dashboard (`src/trading_platform/dashboard/*`) remain 100% untouched until explicit cutover.

---

## Executive Summary

Your critique of the Phase 1–4 Control Center is completely accurate: **we built a strong safety-and-telemetry foundation, but it still operates as a human-driven click-panel rather than an autonomous trading organism.** Today, if you walk away for a week, the Phase 1–4 system can get permanently stuck in `HALTED_RISK` after a single bad day, leave shadow-demoted bots trapped forever, starve its own Drift Monitor and Validation Lab of closed trades, leave naked positions unguarded beyond sending an alert, and wait indefinitely for you to click `Resume`, `Reset Budget`, `Promote Live`, `Graduate`, `Run Lab`, `Fetch ForexFactory`, or `Generate Desk Briefing`.

To achieve what you actually want — a **set-it-and-let-it-run autonomous trading system** modeled on the **Hermes Agent** continuous-learning loop, paired with a **full TradeZella/Jervis-grade monitoring, analytics, and auto-journaling observatory** — the system must shift from **Operator-Driven Control** to **Constitutional Autopilot + Management-by-Exception**:

1. **Zero-Click 4-Cadence Autopilot:** Every routine decision (protective SL attachment, pre-news exit, daily circuit-breaker reset & safe auto-resume, Watchdog recovery + MT5 process self-healing, shadow rehabilitation, capital reallocation, post-trade journaling, and weekly parameter evolution) runs automatically on deterministic Reflex (1–5s), Tactical (1–15m), Daily Rollover (UTC midnight), and Weekend Evolution (Sat 02:00 UTC) loops.
2. **Hermes-Style Closed Learning Loop — Made Quantitatively Safe:** Instead of letting an LLM blindly rewrite live trading code, Jervis OS v2 separates a **Constitutional Immutable Safety Kernel** from a bounded **Evolvable Strategy Genome**. Closed trades feed an **SQLite FTS5 Episodic Market Memory**, a **MAE/MFE + TCA Auto-Optimizer**, a **Non-Stationary Discounted Contextual Bandit** capital allocator, and a **Champion vs. Challenger Shadow Tournament** strictly gated by Marcos López de Prado's **Parameter Plateau Principle, Walk-Forward Efficiency (WFE), Deflated Sharpe Ratio (DSR), Probability of Backtest Overfitting (PBO), and Monte Carlo P95 tail risk**.
3. **Management-by-Exception (`T0`–`T3`):** 95%+ of operational events are handled silently (`T0`) and summarized in one calm daily digest (`T1`). You are interrupted immediately (`T3 / P0`) **only when something genuinely critical needs human intervention** (e.g., broker rejects emergency flatten or protective SL, hard max drawdown reached, MT5 unrecoverable after bounded OS restart attempts, or optional capital-scaling sign-off).
4. **Unified Glass-Box Observatory & Automated Journaling:** Every feature of your existing Jervis Dashboard (`src/trading_platform/dashboard/`) — interactive drag-scrub SVG equity chart, 6-pillar Jervis Score radar, 24-metric MT5 statistical report, Day/Hour/Playbook/Symbol breakdowns, monthly P&L calendar heatmap with weekly rollups, trade/period journal modals, `$`/`%`/`R` switcher, Privacy Mode, and broker-safe partial close — is fused into `jervis_os` and upgraded with **100% automated post-trade journaling**, MAE/MFE scatter analytics, an Autopilot Timeline, Champion–Challenger leaderboard, and an Exception-Only Inbox.

> **Note on Tooling & REA:** During research we inspected the full source code of all three live MT5 Expert Advisors (`mt5/*.mq5`), the legacy dashboard (`src/trading_platform/dashboard/*`), and all 45 modules of `jervis_system/src/jervis_os/`. Because we already possess complete human-readable source code for our own bots and platform, static source forensics gave exact line-level visibility without needing binary disassembly via REA; REA remains ready if we ever need to inspect closed-source third-party broker terminals, proprietary plugins, or binary execution protocols in the future.

---

## 1. Forensic Diagnosis: Why Phases 1–4 Still Felt Manual (All 19 Verified Gaps)

A line-by-line audit of `jervis_system/src/jervis_os/` uncovered **19 concrete structural gaps** that force manual human intervention today. Every single one is mapped below to its exact v2 autonomous fix.

### Category A — Broken Data & Learning Loops (System Starves Without Manual Input)

| # | Bottleneck Found | Exact File & Line | Why It Feels Manual Today | Autonomous OS v2 Fix |
|---|---|---|---|---|
| 1 | **Closed trades never auto-ingested** | `engine/supervisor.py:496-504`, `venues/mt5_adapter.py`, `web/server.py:460-479` | Simulated closes only log strings; live `MT5VenueAdapter` only sums daily cash and never reconstructs closed round-trip trades/R-multiples. Drift, MC, and WFE receive zero new outcomes unless manually POSTed. | Build unified **Round-Trip Deal Reconstructor** (ported from legacy `mt5_reader.py:210-365` + sim close emitter) that auto-ingests every closed trade with realized `R`, `MAE_R`, `MFE_R`, slippage, regime, and entry rationale into `closed_trades`, `trade_outcomes`, and Episodic Memory. |
| 2 | **Prop-Firm daily PnL history never auto-recorded** | `accounts/manager.py:93, 212-216, 269-275`, `web/server.py:569-575` | `daily_realized_history` has 3 hardcoded sample dates and requires manual API POSTing (no UI form even exists). | Auto-record per-account realized daily PnL on every trade close and finalize at UTC day rollover (`00:00 UTC`). |
| 3 | **Simulated fleet never proposes autonomous trades** | `bridge/bot_client.py:179-246`, `engine/supervisor.py:505-506` | `SimulatedBotFleet.tick()` returns `proposals = []`; sandbox only trades when you click one of the 12 Stress Drill buttons. | Add an **Autonomous Paper-Market Signal Simulator** (trend/mean-reversion/scalp price-action generators) so Sandbox mode continuously runs full closed-loop trading, journaling, drift, and evolution without a single drill click. |

### Category B — Passive Safety Alerts That Wait for Human Clicks

| # | Bottleneck Found | Exact File & Line | Why It Feels Manual Today | Autonomous OS v2 Fix |
|---|---|---|---|---|
| 4 | **Naked positions (`MISSING_SL`) only alert** | `execution/reconciler.py:72-91`, `ops/watchdog.py:257-270`, `engine/supervisor.py:538-555` | Raises `CRITICAL` alert and tells you to run `/positions` or click `Close`; never protects the position itself. | **Reflex Auto-Protection:** Within 2 seconds of detecting `SL == 0`, compute policy/ATR emergency SL (`2.0 * ATR` or max risk cap) and `modify_position_sl()` automatically. If broker rejects SL attachment twice, auto-flatten the naked position and fire `T3` P0 alert. |
| 5 | **Pre-news exit (`NEWS_EXIT_CURRENCIES`) never auto-closes** | `ops/news_hub.py:369-378`, `engine/supervisor.py:433, 557-568` | Computes `exit_currencies` (within 15m of HIGH news) and writes a flag EAs don't read; never protects/closes exposed intraday trades. | Reflex loop enforces per-strategy news policy automatically: closes intraday positions (`scalper`, `crabel`, exposed FX) or tightens SL to breakeven+ when inside the `exit_before_min` window; exempts multi-day swing engines (`connors`) per strategy spec. |
| 6 | **Hard risk breach leaves losing trades open by default** | `config.py:51`, `engine/supervisor.py:526-534` | `auto_flatten_on_hard_breach` defaults to `False`. Breaching daily/weekly/max DD halts new entries while open losers keep bleeding until you click `Emergency Flatten` + type `FLATTEN`. | Default `auto_flatten_on_hard_breach = True` in Autopilot profile (with graduated Soft Throttle -> Hard Halt -> Auto-Flatten thresholds) so catastrophic drawdowns are arrested in milliseconds. |
| 7 | **Prop-Firm compliance is cosmetic only** | `accounts/manager.py:281-373`, `engine/supervisor.py:1592-1607` | `evaluate_compliance()` is only called to render dashboard JSON — never enforced in order gating or supervisor loop. | Wire `PropComplianceGuard` directly into `PortfolioRiskGovernor` and Reflex Loop: auto-flatten before trailing floor (`buffer = 0.35%`), auto-pause for the day when daily profit approaches consistency cap (`0.85 * max_best_day_share`), enforce Friday pre-weekend flatten if `weekend_holding_allowed=False`, and block news trading if prohibited. |
| 8 | **Live MT5 bridge mismatch & execution stub** | `bridge/file_bus.py:28, 70-89`, `venues/mt5_adapter.py:44, 297-326`, `kill_switch.py:135-158` | Writes `Common\Files\jervis_os\jervis_os_control.cfg` (`BOT.forex_core.ENABLED`), while live EAs read `Common\Files\jervis_control.cfg` (`forex_enabled`). `MT5VenueAdapter.execute_market_order()` is hardcoded `ok=False`. | Build **Unified Bridge v3** (dual-compatible control writer + EA v3 parameter packet + atomic checksum) and complete `MT5VenueAdapter` execution (`modify_sl_tp`, `partial_close`, `emergency_flatten`, `execute_market_order` with FOK/IOC/RETURN fallback when explicitly armed). |

### Category C — Deadlocked States That Require Manual Clicks to Unstick

| # | Bottleneck Found | Exact File & Line | Why It Feels Manual Today | Autonomous OS v2 Fix |
|---|---|---|---|---|
| 9 | **Permanent deadlock on `HALTED_RISK`** | `execution/kill_switch.py:91-104`, `engine/supervisor.py:526-534, 825-839` | After a daily loss halt, system stays halted forever even after UTC midnight resets daily loss to `0%` until you click `Resume Trading` or send `/resume`. | **Autonomous Halt Classification & Auto-Resume:** Distinguish `HALT_DAILY_LOSS` (auto-resumes cleanly at `00:05 UTC` next trading day at `0.50x` cautious ramp if equity > weekly/max floors), `HALT_WEEKLY_LOSS` (auto-resumes Monday `00:05 UTC`), and `HALT_MAX_DD / HALT_OPERATOR_KILL` (strictly requires human sign-off — Constitutional lock). |
| 10 | **Watchdog `FAIL_SAFE` requires 2 manual clicks & cannot restart MT5** | `ops/watchdog.py:150-158, 273-314`, `engine/supervisor.py:571-624` | Exhausting 3/3 retries calls `pause_all()`. Even if connectivity returns, you must manually click `Reset Budget` AND `Resume Trading`. `_recover()` only re-publishes CFG. | Implement **Self-Healing Recovery FSM**: (1) real OS process recovery (`psutil` graceful kill + relaunch `terminal64.exe` with profile + AlgoTrading check), (2) automatic cooldown budget decay, and (3) **auto-resume** once `K = 6` consecutive health probes (60s) pass cleanly with zero naked positions. |
| 11 | **Shadow-demoted bots trapped forever** | `intelligence/drift.py:199-207, 290-307`, `engine/supervisor.py:1363-1398` | Once CUSUM breaches `4.6`, bot drops to `SHADOW_DEMOTED` (`0.0x`) with zero shadow trade tracking or auto-rehabilitation. Requires manual `Promote Live`. | Implement **Live Shadow Paper Simulator**: demoted bots continue emitting virtual signals against live market prices; system tracks virtual SL/TP/MAE/MFE outcomes and **auto-promotes** (`SHADOW -> MICRO_LIVE 0.25x -> FULL_LIVE 1.0x`) once rolling shadow expectancy > `+0.15R` over `>= 15` shadow trades with PF `>= 1.25` and clean CUSUM. |
| 12 | **Promotion stages require manual clicks AND are unenforced** | `lab/promotion.py:30-36, 80-163`, `engine/supervisor.py:248-263, 1525-1557` | Manual `Graduate -> NEXT` button; `stage_capital_cap_multiplier` (`SHADOW=0.0`, `MICRO_LIVE=0.25`, `FULL_LIVE=1.0`) is never read by Risk Governor or bridge. | Wire `stage_capital_cap_multiplier` directly into `PortfolioRiskGovernor` and `_publish_control_packet()`, and make stage graduation automatic when quantitative gate criteria pass (with optional human confirmation gate only for `MICRO_LIVE -> FULL_LIVE` if configured). |

### Category D — On-Demand Intelligence, Fake Bars & Missing Observatory

| # | Bottleneck Found | Exact File & Line | Why It Feels Manual Today | Autonomous OS v2 Fix |
|---|---|---|---|---|
| 13 | **Desk Analyst is click-only, hardcodes `allow_llm_call=False`, and is passive** | `intelligence/analyst.py:116-121, 344-349`, `web/static/app.js:289-299` | Never runs on schedule; UI hardcodes `allow_llm_call: false`; outputs text suggestions asking you to type Telegram commands. | Run deterministic + optional LLM **Nightly "Dreaming" Consolidation** automatically at UTC rollover and on anomaly triggers, writing structured JSON lessons to Episodic Memory and generating bounded parameter Challenger proposals (never direct unvalidated live edits). |
| 14 | **Validation Lab (MC/WFE) is click-only & disconnected** | `lab/monte_carlo.py:220-226`, `engine/supervisor.py:1449-1523` | Only runs when you click `Run Lab`; `recommended_safe_risk_pct` is displayed as text and never applied. | Schedule automatic **Weekend Evolution Lab** (and rolling 25-trade checks) that auto-clamps `effective_risk_pct <= min(policy_cap, mc_safe_risk_pct)` within constitutional bounds (`[0.15%, 1.00%]`). |
| 15 | **Macro News auto-fetch defaults to `False`** | `ops/news_hub.py:43, 309-320` | Requires manual `Fetch ForexFactory` click or manual event entry. | Enable `auto_fetch_remote = True` by default with multi-source resilient feed (ForexFactory JSON + MT5 native calendar mirror + cached fallback) refreshing every 4 hours automatically. |
| 16 | **Regime Detector fabricates fake bars from 1.5s quotes on 6 hardcoded symbols** | `engine/supervisor.py:627-631`, `intelligence/regime.py:144-173, 289-313` | Tick deltas every 1.5s produce noisy fake OHLC bars; `_BOT_ROUTING_TABLE` is static forever. | Fetch real broker `M15`, `H1`, and `D1` OHLCV bars for every active symbol across all asset classes; add **FreqAI Dissimilarity Index (DI)** OOD detector; replace static routing with **Non-Stationary Discounted Contextual Bandit** weights. |
| 17 | **Telegram polling defaults to `False` & ops/intel configs buried** | `ops/notifications.py:38, 78`, `ops/telegram_gateway.py:276-294` | Even with env tokens configured, Telegram polling stays off; most configs lack UI controls. | Auto-enable Telegram Gateway when credentials are present, route strictly through the `T0–T3` Exception Engine, and expose clean Settings & Autopilot Policy controls in UI. |
| 18 | **`crypto_desk` / `equities_desk` venue ID mismatch** | `config.py:256-285` vs `engine/supervisor.py:128-133` | Config says `crypto_stub`/`equities_stub`, supervisor registers `crypto_binance`/`equities_alpaca`. | Align venue registry IDs cleanly (`mt5_primary`, `crypto_binance`, `equities_alpaca`, `sandbox_sim`) and unify under a single multi-asset `VenueAdapter` contract. |
| 19 | **No charts, closed-trade ledger, MT5 report, or journaling in `jervis_os` UI** | `engine/supervisor.py:639-646`, `web/static/*` | `equity_history` is saved every 2s but renders 0 charts, 0 closed trades, 0 statistical report, and 0 journal. | Build the **Unified Glass-Box Observatory** fusing 100% of legacy `src/trading_platform/dashboard/` features with Autonomous Autopilot views and automated journaling. |

---

## 2. The "Hermes-for-Trading" Paradigm

You specifically highlighted **Hermes Agent** (`NousResearch/hermes-agent`) as the mental model for autonomy: *you configure it once, it runs continuously forever, learns from every experience, consolidates memories, upgrades its own playbooks/skills, and only asks you when something truly matters.*

Our research into Hermes Agent, modern multi-agent trading architectures (**FinMem**, **FinAgent**, **QuantAgent**, **TradingAgents**, **AQuA**, **QuantEvolve**), and production quant platforms (**NautilusTrader**, **FreqAI**, **QuantConnect LEAN**) reveals a crucial engineering truth:

> **The Golden Rule of Self-Improving Trading Systems:**  
> General-purpose coding agents (like Hermes) can freely rewrite their own prompt/skill files because a bad edit costs a few tokens. In live financial markets, **unconstrained self-modification causes catastrophic overfitting or account blow-ups.** Therefore, Jervis OS v2 translates every Hermes mechanism into a **statistically gated, mathematically bounded, shadow-verified equivalent**.

### Mapping Hermes Agent & Research Papers to Jervis Autonomous Trading OS v2

| Hermes / Research Mechanism | How Hermes / Literature Does It | How Jervis Autonomous Trading OS v2 Implements It Safely |
|---|---|---|
| **Closed Learning Loop** *(Hermes Agent)* | Agent executes tasks -> critiques outcome -> updates skills & memory automatically without user prompting. | **4-Cadence Closed Loop:** Trade closes -> Reconstructor + MAE/MFE/TCA analyzer grades execution -> updates Bandit posteriors & Episodic Memory -> Weekend Evolution proposes bounded Challengers -> Shadow Tournament validates -> auto-promotes winners. |
| **Dynamic Versioned Skills (`SKILL.md`)** *(Hermes Agent)* | Reusable procedural knowledge stored as versioned Markdown skills with staged write approval (`skills.write_approval`). | **Versioned Strategy Playbooks (`playbooks/<bot_id>/vN.json` + `.md`):** Every strategy's active parameter set, regime affinity, session windows, and learned guards are stored as immutable versioned artifacts with full git-like diff history, Challenger staging, and 1-click/automatic rollback. |
| **SQLite FTS5 Cross-Session Memory + Layered Recall** *(Hermes + FinMem)* | Working memory + SQLite FTS5 episodic history + semantic `MEMORY.md` retrieved by recency, relevance, and importance. | **3-Tier Market Memory (`memory/episodic_store.py`):** (1) **Working State** (live positions, intraday regime, active DI score, exposure), (2) **SQLite FTS5 Episodic Trade & Market Memory** (searchable archive of closed trades, regime transitions, news shocks, slippage spikes, and auto-extracted lessons), (3) **Semantic Playbook Rules** (validated statistical priors & active guardrails). |
| **Nightly "Dreaming" / Consolidation** *(Hermes + FinAgent Dual-Level Reflection)* | Background consolidation routine reviews raw daily logs, prunes noise, detects recurring failure patterns, and distills durable lessons. | **UTC Midnight Consolidation Job (`autonomy/dreamer.py`):** Scans the day's closed trades, scanner skips, MAE/MFE excursions, and slippage outliers; clusters recurring mistakes (e.g., *"EURUSD H1 Donchian lost 4/5 trades during low-ER London chop"*); writes distilled lessons into Episodic Memory and queues formal parameter/filter Challenger hypotheses for the Weekend Lab. |
| **Inner/Outer Writer-Judge Loop & Structured State** *(QuantAgent + TradingAgents)* | Separates proposal generation from rigorous verification; uses structured JSON state instead of prose chains to prevent hallucination ("telephone effect"). | **Strict Proposer / Gatekeeper Separation:** The *Optimizer/Analyst* proposes structured JSON `ChallengerSpec` diffs; the deterministic **Quantitative Gatekeeper** (WFE + DSR + PBO + MC + Plateau check — zero LLM involvement) is the sole judge permitted to promote a Challenger. |
| **Out-of-Distribution Circuit Breaker** *(FreqAI Dissimilarity Index)* | Computes Euclidean distance of live market features vs. training distribution (`DI`); refuses to trust model predictions when `DI` spikes. | **Regime & DI Circuit Breaker (`intelligence/regime.py`):** Computes real-time standardized Mahalanobis/Euclidean `DI` on M15/H1/D1 volatility, spread, ER, ADX, and correlation features. Extreme `DI` automatically scales risk down or shifts bots to protective shadow mode before losses compound. |
| **Pre-Check Cron Daemon & Omnichannel Gateway** *(Hermes Agent)* | Always-on scheduler runs lightweight pre-checks before invoking expensive routines or disturbing the user on Telegram/Discord. | **Autopilot Scheduler + Management-by-Exception Router:** Deterministic Python pre-checks run every 1–5s; LLM reasoning is only invoked on daily consolidation or anomaly diagnosis; Telegram stays completely silent except for `T1` daily digests and `T3` P0 critical alerts. |

---

## 3. The 4-Cadence Zero-Click Autopilot Engine

To eliminate every manual bottleneck identified in Section 1, `jervis_system/src/jervis_os/` evolves from a single passive `supervisor.step()` polling loop into a **4-Cadence Autonomous Orchestrator** (`engine/autopilot.py`).

```mermaid
flowchart TD
    subgraph C1["Cadence 1: Reflex Loop (Every 1-5s)"]
        R1["Live Venue Sync & Position Audit"] --> R2["Naked SL Auto-Attach / Auto-Close"]
        R2 --> R3["Pre-News Auto-Protect & Flash-Shock Exit"]
        R3 --> R4["Prop-Firm Floor & Hard DD Auto-Flatten"]
        R4 --> R5["Live Tick MAE/MFE Peak Capture"]
        R5 --> R6["4-Layer MT5 Heartbeat & Process Self-Heal"]
    end

    subgraph C2["Cadence 2: Tactical Loop (Every 1-15m)"]
        T1["Real M15/H1/D1 Bars -> Regime + FreqAI DI"] --> T2["Discounted Contextual Bandit Weights"]
        T2 --> T3["Shadow Paper Fill & Rehab Tracker"]
        T3 --> T4["Enforced Stage Multipliers -> Bridge v3"]
        T4 --> T5["News Auto-Refresh & Watchdog Auto-Resume"]
    end

    subgraph C3["Cadence 3: Daily Rollover (00:05 UTC)"]
        D1["Round-Trip Trade Reconstructor"] --> D2["Auto-Journal + MAE/MFE + TCA Grader"]
        D2 --> D3["Prop-Firm Daily PnL Ledger Update"]
        D3 --> D4["Safe Daily-Halt Auto-Resume Check"]
        D4 --> D5["Nightly 'Dreaming' Consolidation -> FTS5 Memory"]
        D5 --> D6["Emit Single Calm T1 Daily Digest"]
    end

    subgraph C4["Cadence 4: Weekend Evolution (Sat 02:00 UTC)"]
        W1["MAE/MFE SL/TP/Trail Efficiency Audit"] --> W2["Bounded Parameter Plateau Sweep"]
        W2 --> W3["Gatekeeper: WFE + DSR + PBO + MC P95"]
        W3 --> W4["Spawn/Evaluate Shadow Challengers"]
        W4 --> W5["Auto-Promote Winner OR Rollback Drifted Live"]
        W5 --> W6["Emit Weekly Evolution Report"]
    end

    C1 --> C2
    C2 --> C3
    C3 --> C4
```

### 3.1 Critical Autonomous State Machines (Eliminating All 4 Deadlocks)

#### A. Halt Classification & Safe Auto-Resume State Machine
Currently, `KillSwitch` treats every risk halt identically and locks the system permanently. In v2, every halt carries a typed `HaltReason`:

| `HaltReason` | Trigger | Auto-Flatten? | Auto-Resume Rule | Human Required? |
|---|---|---|---|---|
| `HALT_DAILY_LOSS` | Daily loss >= policy cap (e.g. `2.5%`) | **Yes** (default) | Auto-resumes at `00:05 UTC` next trading day with `cautious_ramp = 0.50x` for first 24h (restores `1.0x` after 1 clean day), **only if** weekly DD, max DD, and prop trailing floor are safe. | **No** (`T1` digest note) |
| `HALT_WEEKLY_LOSS` | Weekly loss >= policy cap (e.g. `5.0%`) | **Yes** | Auto-resumes Monday `00:05 UTC` at `0.50x` ramp if max DD is safe. | **No** (`T2` advisory) |
| `HALT_PROP_CONSISTENCY` | Daily profit >= `85%` of prop best-day cap | Close/lock profits | Auto-resumes at `00:05 UTC` next trading day automatically. | **No** (`T0/T1`) |
| `HALT_WATCHDOG_FAULT` | Transient broker/MT5 disconnect or stale heartbeat | No (unless naked SL) | Auto-resumes after self-heal restores connectivity and `K = 6` consecutive 10s health probes pass cleanly. | Only if OS restart budget exhausted (`T3`) |
| `HALT_MAX_DD` | Total equity DD >= Constitutional Max DD (`10%–12%`) | **Yes (Mandatory)** | **NEVER auto-resumes.** Locked until operator reviews root cause and explicitly signs off. | **YES (`T3 / P0`)** |
| `HALT_OPERATOR_KILL` | User pressed Kill Switch or `/halt` | Optional / Flatten | **NEVER auto-resumes.** Human intent always overrides automation. | **YES** |

#### B. Naked Position (`MISSING_SL`) Reflex Protection FSM
1. `t = 0s`: Reconciler detects open position with `sl == 0` (or `sl` on wrong side of entry).
2. `t = 1s`: Reflex engine computes emergency protective SL from instrument policy (`entry ± max(min_sl, 2.0 * H1_ATR)` clamped to max single-trade risk `<= 1.0%` equity) and calls `venue.modify_position_sl(ticket, emergency_sl)`.
3. `t = 3s`: Re-reads broker position state to **verify** broker accepted the SL.
   - If verified: logs `T2` advisory ("Auto-attached emergency SL to naked ticket #X") and continues normally.
   - If rejected twice (e.g. inside freeze level / broker error): immediately calls `venue.close_position(ticket)` and fires `T3` P0 alert if close also fails.

#### C. Automatic Shadow Rehabilitation FSM (`SHADOW_DEMOTED -> MICRO_LIVE -> FULL_LIVE`)
Instead of trapping a CUSUM-demoted bot forever:
1. When CUSUM breaches `h_demote`, bot automatically moves to `SHADOW` (`capital_mult = 0.0`, live orders blocked, **enforced** by Risk Governor & Bridge).
2. While in `SHADOW`, the bot's scanner signals (or virtual strategy engine) continue logging **Shadow Paper Trades** filled at real live Bid/Ask + realistic spread/slippage, tracked bar-by-bar against exact SL/TP/SynthBE/trail rules.
3. **Auto-Rehabilitation Gate:** Once the bot accumulates `>= 15` shadow trades (or `>= 10` trading days) with rolling Expectancy `>= +0.15R`, Profit Factor `>= 1.25`, Max Shadow DD `<= 4.0%`, and clean downward CUSUM (`< 1.5`), it **automatically promotes to `MICRO_LIVE` (`0.25x` risk)** and resets its CUSUM baseline.
4. **Full Live Graduation:** After `>= 15` live `MICRO_LIVE` trades with positive realized expectancy, live slippage within `1.5x` shadow assumption, and no risk breaches, it automatically scales `0.25x -> 0.50x -> 1.00x` (or pauses at a single user-optional confirmation pill if `require_approval_for_full_live = True`).

#### D. Watchdog Self-Healing & Budget Decay FSM
- Recovery attempts use bounded exponential backoff (`15s -> 45s -> 120s`, max 3 attempts per 30-minute sliding window) with **real OS actions** (Layer 4 MT5 restart, Section 8).
- Instead of permanently stranding the system in `FAIL_SAFE` until a manual `Reset Budget` click, if connectivity/heartbeats return naturally while in `FAIL_SAFE` and stay green for **5 consecutive minutes** with zero naked positions, Watchdog automatically clears `FAIL_SAFE`, decays its fault counter, and resumes `ACTIVE` mode (logging a `T2` advisory). It only pages `T3 / P0` if the fault persists after all bounded recovery attempts fail.

---

## 4. Quantitative Engine for Safe Continuous Self-Upgrading

This is the mathematical heart of Jervis OS v2: **how the system continuously learns and upgrades its own trading performance without curve-fitting noise or blowing up capital.**

### 4.1 Real Multi-Timeframe Regime Detection + FreqAI Dissimilarity Index (DI)

**Replacing Fake 1.5s Tick Bars:**  
Currently `supervisor.py:627-631` feeds 1.5-second quote ticks into `RegimeDetector`, creating meaningless synthetic bars on only 6 hardcoded symbols. In v2:
- `MarketDataHub` pulls real closed broker bars (`M15`, `H1`, `D1`) for every active symbol across MT5, Binance, and Alpaca (updating on bar close, not noisy sub-second ticks).
- Multi-timeframe features per symbol:
  - `H1` & `H4` **Kaufman Efficiency Ratio (ER)** and **Wilder ADX(14)** (trend strength),
  - **Volatility Ratio**: `ATR(14) / EMA_50(ATR(14))` on `H1` and `D1`,
  - **Spread Z-Score**: `(live_spread - median_spread_20d) / IQR_spread_20d`,
  - **Cross-Asset Correlation Stress**: 20-bar rolling average pairwise correlation across active portfolio instruments.
- **FreqAI-Inspired Dissimilarity Index (`DI`):**
  Let $\mathbf{z}_t \in \mathbb{R}^d$ be the standardized feature vector of the current market bar, and $\{\mathbf{z}_i\}_{i=1}^{M}$ be the historical in-distribution reference bank from validated trading periods. Compute the minimum k-NN Euclidean distance normalized by the mean pairwise distance $\bar{d}_{\text{ref}}$ of the reference bank:
  $$DI_t = \frac{\min_{i \in \mathcal{R}} \|\mathbf{z}_t - \mathbf{z}_i\|_2}{\bar{d}_{\text{ref}}}$$
  - $DI_t \le 1.5$: Normal in-distribution regime (`1.0x` normal autonomy).
  - $1.5 < DI_t \le 2.5$: Unfamiliar market structure — automatically halves risk (`0.50x`) and tightens EA confidence score (`4/5 -> 5/5`).
  - $DI_t > 2.5$: **Out-of-Distribution (OOD) Flash/Structural Shock** — automatically blocks new entries for affected symbols (shadow-only observation) until `DI` cools below `1.5` for 3 consecutive bars.

### 4.2 Online Dynamic Capital Allocation: Non-Stationary Discounted Contextual Bandit

Instead of the static hardcoded `_BOT_ROUTING_TABLE` (`intelligence/regime.py:289-313`), Jervis OS v2 continuously learns **which bot + engine + symbol performs best in which regime** using a **Discounted Linear Thompson Sampling Contextual Bandit**.

For each strategy arm $a \in \{1, \dots, K\}$ (e.g., `forex_core:donchian`, `nasdaq_triple:crabel`, `nasdaq_triple:connors`, `nasdaq_triple:donchian`, `forex_scalper:sweep`, `forex_scalper:pullback`), let $\mathbf{x}_t \in \mathbb{R}^p$ be the current market context vector (one-hot regime, normalized volatility ratio, session indicator, DI bucket). Maintain exponentially discounted sufficient statistics with forgetting factor $\gamma \in [0.95, 0.99]$ (so recent market regimes outweigh stale regimes from 6 months ago):

$$\mathbf{A}_{a,t} = \gamma \mathbf{A}_{a,t-1} + \mathbf{x}_t \mathbf{x}_t^\top + \lambda (1 - \gamma) \mathbf{I}_p, \qquad \mathbf{b}_{a,t} = \gamma \mathbf{b}_{a,t-1} + r_{a,t} \mathbf{x}_t$$

where $r_{a,t}$ is the **risk-adjusted net reward** of a closed trade (realized `R`-multiple minus slippage penalty, winsorized to $[-2.5, +4.0]$ so one outlier never hijacks allocation).

At each tactical rebalance (every 15m or on regime transition):
1. Posterior mean and covariance for arm $a$: $\hat{\boldsymbol{\theta}}_{a,t} = \mathbf{A}_{a,t}^{-1} \mathbf{b}_{a,t}$, $\mathbf{\Sigma}_{a,t} = v^2 \mathbf{A}_{a,t}^{-1}$.
2. Draw Thompson sample $\tilde{\boldsymbol{\theta}}_a \sim \mathcal{N}(\hat{\boldsymbol{\theta}}_{a,t}, \mathbf{\Sigma}_{a,t})$ and compute expected contextual edge $\tilde{\mu}_a(\mathbf{x}_t) = \mathbf{x}_t^\top \tilde{\boldsymbol{\theta}}_a$.
3. Map scores into bounded **risk multipliers** $m_a \in [0.25, 1.35]$ via temperature-scaled softmax with a **turnover inertia penalty** $-\lambda_c \| \mathbf{m}_t - \mathbf{m}_{t-1} \|_1$ so allocations smoothly adapt without whipping back and forth.
4. **Safety Clamping:** Any arm with negative posterior upper confidence bound (or active CUSUM drift) is automatically clamped to `0.0` (Shadow Mode), while total portfolio risk remains strictly bounded by the immutable Portfolio Risk Governor.

### 4.3 Post-Trade MAE/MFE & TCA Self-Optimization Engine

Every single trade your bots take leaves behind a rich forensic signature that Phase 1–4 completely throws away:
- **MAE (Maximum Adverse Excursion in R):** Worst floating drawdown reached before the trade closed:
  $$\text{MAE}_R = \frac{\max_{t \in [t_{\text{in}}, t_{\text{out}}]} \big(s \cdot (P_{\text{entry}} - P_t)\big)}{|P_{\text{entry}} - P_{\text{SL,init}}|}, \quad s \in \{+1 \text{ long}, -1 \text{ short}\}$$
- **MFE (Maximum Favorable Excursion in R):** Peak floating profit reached before close:
  $$\text{MFE}_R = \frac{\max_{t \in [t_{\text{in}}, t_{\text{out}}]} \big(s \cdot (P_t - P_{\text{entry}})\big)}{|P_{\text{entry}} - P_{\text{SL,init}}|}$$
- **MFE Capture Efficiency:**
  $$\eta_{\text{MFE}} = \frac{R_{\text{realized}}}{\max(\text{MFE}_R, \epsilon)}$$
- **TCA Execution Slippage (in R and pips):**
  $$\text{Slip}_R = \frac{s \cdot (P_{\text{fill}} - P_{\text{signal}})}{|P_{\text{entry}} - P_{\text{SL,init}}|}$$

#### How the Autonomous Optimizer Turns MAE/MFE + TCA Into Self-Upgrades
1. **Stop-Loss Calibration (Winner MAE Distribution):** Compute the 85th–90th percentile of $\text{MAE}_R$ across **winning trades** over the rolling 40-trade window.
   - If $Q_{90}(\text{MAE}_R^{\text{win}}) < 0.65$, stops are systematically wider than winners ever need -> propose a Challenger tightening `StopAtrMult` by `-10%` (improving reward/risk and capital efficiency).
   - If losing trades frequently hit SL (`MAE_R = 1.0`) and then immediately reverse into the target zone within 3 bars ("stop-hunt pattern"), propose widening `StopAtrMult` by `+10%` while proportionally preserving risk-$ via smaller lot size.
2. **Take-Profit & Trailing Calibration (MFE Capture & Giveback):**
   - If median $\eta_{\text{MFE}} < 0.45$ on trades where $\text{MFE}_R \ge 1.5$, winners are routinely giving back over half their unrealized gains -> propose tightening `ProfitLockTriggerR` / `TrailStartR` or trimming `TargetRR` toward $Q_{70}(\text{MFE}_R^{\text{win}})$.
   - Conversely, if $> 60\%$ of TP hits continue running another $+1.0R$ beyond `TargetRR`, propose raising `TargetRR` or enabling Stage-2 Chandelier trailing.
3. **Time-Stop Calibration:** Plot realized `R` vs. hold duration buckets; if trades still negative after bar $H^*$ have `< 15%` recovery probability, tune `FailedBreakHours` / `MaxHoldMinutes` toward $H^*$.
4. **TCA Slippage vs. Alpha Decay Separation:**
   - If a bot's gross signal `R` is healthy (`> +0.20R`) but net realized `R` degrades due to `Slip_R + Spread_R > 0.12R`, the system does **NOT** falsely blame the strategy logic — it automatically tightens `MaxSpread` collars, shifts session start/end away from wide-spread rollover hours, or flags broker execution quality (`T2` advisory).

### 4.4 Anti-Overfitting Gatekeeper (Marcos López de Prado Standards)

No self-upgraded parameter set may **ever** jump straight to live money. Every Challenger proposed by the Weekend Evolution loop must survive a **5-Gate Deterministic Gauntlet**:

1. **Gate 1 — Parameter Plateau Principle (No Knife-Edge Peaks):**
   Evaluate a candidate parameter vector $\boldsymbol{\theta}^*$ alongside its immediate neighborhood perturbations $\boldsymbol{\theta}^* \pm \Delta_j$ across each tuned axis. Reject $\boldsymbol{\theta}^*$ unless at least **75% of neighboring parameter points** also remain profitable with Sharpe $\ge 0.70 \times \text{Sharpe}(\boldsymbol{\theta}^*)$. Always select the **geometric centroid of the plateau**, never the single highest-Sharpe spike.
2. **Gate 2 — Purged & Embargoed Walk-Forward Efficiency (`WFE`):**
   Split history into rolling anchored/sliding IS/OOS folds with an **embargo gap** equal to max trade hold duration (preventing overlapping-trade leakage). Require:
   $$\text{WFE} = \frac{\text{OOS Annualized Return}}{\text{IS Annualized Return}} \ge 0.50$$
   and positive OOS expectancy on $\ge 65\%$ of folds.
3. **Gate 3 — Deflated Sharpe Ratio (`DSR`):**
   Corrects the observed Sharpe Ratio $\widehat{SR}$ for **multiple testing bias** across all $N$ parameter trials tested during the evolution cycle, as well as return skewness $\hat{\gamma}_3$ and excess kurtosis $\hat{\gamma}_4$:
   $$SR_0 = \sqrt{\mathbb{V}[\{SR_n\}]} \left((1 - \gamma_{\text{EM}})\,\Phi^{-1}\!\left(1 - \frac{1}{N}\right) + \gamma_{\text{EM}}\,\Phi^{-1}\!\left(1 - \frac{1}{Ne}\right)\right)$$
   $$\text{DSR} = \Phi\!\left(\frac{(\widehat{SR} - SR_0)\sqrt{T - 1}}{\sqrt{1 - \hat{\gamma}_3 \widehat{SR} + \frac{\hat{\gamma}_4 - 1}{4}\widehat{SR}^2}}\right)$$
   where $\gamma_{\text{EM}} \approx 0.5772$ is the Euler–Mascheroni constant and $T$ is the number of return observations. **Requirement:** $\text{DSR} \ge 0.90$ (or strictly improves over Champion by $\Delta \text{DSR} \ge +0.05$ with `N_trials` faithfully accumulated across all past sweeps!).
4. **Gate 4 — Probability of Backtest Overfitting (`PBO` via CSCV):**
   Using Combinatorially Symmetric Cross-Validation across $S$ chronological sub-blocks, compute the fraction of combinations where the in-sample optimal parameter set ranks below median out-of-sample. **Requirement:** $\text{PBO} < 0.25$.
5. **Gate 5 — Monte Carlo Tail Risk (`P95` DD):**
   Run 2,000 block-bootstrapped Monte Carlo paths (preserving intraday loss streaks) and require `P95 Max Drawdown <= 0.80 * Constitutional_Max_DD` and `Risk of Ruin < 0.5%`.

### 4.5 Champion vs. Challenger Shadow Tournament & Automatic Rollback

Passing the 5 offline gates earns a Challenger the right to enter **Live Shadow Combat** — not instant 100% live capital:

```mermaid
stateDiagram-v2
    [*] --> OfflineGauntlet: Weekend Evolution Proposes Challenger
    OfflineGauntlet --> Rejected: Fails Plateau / WFE / DSR / PBO / MC
    OfflineGauntlet --> ShadowRace: Passes All 5 Gates
    ShadowRace --> MicroCanary: >= 20 Shadow Trades & Outperforms Champion (GLRT p < 0.10)
    ShadowRace --> Retired: Underperforms Champion or Shadow DD > Cap
    MicroCanary --> FullChampion: >= 15 Live 25% Trades & Slippage/Edge Confirmed
    MicroCanary --> InstantRollback: Live Drift or DD Breach -> Restore Prior Champion
    FullChampion --> InstantRollback: Live CUSUM Breach vs Prior Baseline
    InstantRollback --> ShadowRace: Prior Champion Restored Atomically
```

- **Champion** runs live (`vN`); up to **2 Challengers** (`vN+1a`, `vN+1b`) execute simultaneously in the **Live Shadow Paper Engine** on the exact same real-time ticks/bars.
- Promotion from Shadow -> Micro-Canary (`25%` allocation) -> Full Champion (`100%`) is **fully automated** with immutable version snapshots.
- **Instant Rollback Invariant:** Every live Champion keeps a hot pointer to `previous_verified_champion_version`. If a newly promoted Champion triggers CUSUM warning or loses $> 1.5\times$ its expected drawdown within its first 20 trades, Jervis OS v2 atomically rolls back to the previous verified Champion and records the failure pattern in Episodic Memory so the optimizer does not repeat it.

### 4.6 Concrete Tunable Parameter Surface Across Your 3 MT5 EAs

From our forensic audit of `mt5/JervisMultiMarketEA.mq5` (v3.02), `mt5/JervisNasdaqEA.mq5` (v3.10), and `mt5/JarvisScalperEA.mq5` (v2.00), below is the **exact bounded genome** that Jervis OS v2 can safely self-optimize via Unified Bridge v3 — without ever touching immutable safety limits:

| Bot / EA (Magic) | Evolvable Parameter | Current Default | Safe Autonomous Bounds | Step | Optimization Driver |
|---|---|---|---|---|---|
| **Forex & Gold H1 Donchian** (`26092902`) | `effective_risk_pct` | `0.50%` | `[0.15%, 0.85%]` | `0.05%` | Bandit + MC P95 + DD Throttle |
| | `donchian_period` | `20` | `[15, 28]` | `1` | WFE / Plateau Sweep |
| | `min_h4_adx` | `20.0` | `[16.0, 28.0]` | `2.0` | Regime chop filter |
| | `min_confidence_score` | `4` (of 5) | `[4, 5]` | `1` | Tightens to `5/5` in high DI/DD |
| | `stop_atr_mult` / `target_rr` | `2.0` / `2.70` | `[1.6, 2.5]` / `[2.2, 3.2]` | `0.1` | MAE/MFE Optimizer |
| | `synth_be_trigger_r` / `profit_lock_trigger_r` | `1.15` / `1.75` | `[0.95, 1.40]` / `[1.50, 2.10]` | `0.10` | MFE Capture Efficiency |
| | `failed_break_hours` / `max_hold_hours` | `6` / `72` | `[4, 10]` / `[48, 96]` | `2` / `12` | Hold-Time Recovery Curve |
| **NASDAQ-100 Triple-Engine** (`26092903`) | `effective_risk_pct` | `0.50%` | `[0.15%, 0.85%]` | `0.05%` | Bandit + MC P95 |
| | Engine toggles (`crabel`, `connors`, `donchian`) | `all ON` | Per-engine `[0.0x, 1.35x]` | Continuous | Contextual Bandit per regime |
| | `crabel_atr_mult` / `crabel_sl_d1_atr` / `crabel_rr` | `0.60` / `0.45` / `2.50` | `[0.45, 0.80]` / `[0.35, 0.65]` / `[2.0, 3.0]` | `0.05` | Intraday MAE/MFE |
| | `connors_rsi2_max` / `connors_ibs_max` / `connors_max_days` | `15` / `0.20` / `8` | `[8, 22]` / `[0.15, 0.30]` / `[5, 10]` | `2` / `0.05` / `1` | Bull-dip mean-reversion WFE |
| | `donchian_period` / `donchian_sl_atr` / `donchian_rr` | `20` / `2.0` / `2.50` | `[15, 28]` / `[1.6, 2.5]` / `[2.0, 3.0]` | `1` / `0.1` | Swing MAE/MFE |
| **Jarvis Scalper M1** (`26092904`) | `effective_risk_pct` | `0.35%` | `[0.10%, 0.50%]` | `0.05%` | Bandit + TCA Cost Gate |
| | `min_m15_adx` / `min_m5_atr_ratio` | `22.0` / `0.60` | `[18.0, 28.0]` / `[0.50, 0.85]` | `2.0` / `0.05` | Regime & dead-market filter |
| | `max_forex_spread_pips` / `max_gold_spread` | `1.5` / `0.45` | `[0.8, 1.8]` / `[0.25, 0.55]` | `0.1` / `0.05` | TCA Slippage Optimizer |
| | `be_trigger_r` / `trail_start_r` / `trail_atr_mult` | `1.00` / `1.45` / `2.20` | `[0.85, 1.25]` / `[1.25, 1.75]` / `[1.8, 2.8]` | `0.10` | M1 MFE Giveback Audit |
| | `max_hold_minutes` | `45` | `[30, 65]` | `5` | Stagnant-scalp decay curve |

---

## 5. Constitutional Safety Boundaries (Immutable Kernel vs. Evolvable Genome)

To guarantee the autonomous system **can never optimize itself into ruin**, Jervis OS v2 enforces a hard architectural wall — enforced in Python types, config validation, and SHA-256 signed constitution checks — separating what the system **CAN** self-upgrade from what is **PERMANENTLY LOCKED**.

| Domain | Autonomous Engine MAY Self-Upgrade (Evolvable Genome) | CONSTITUTIONALLY IMMUTABLE (Hard-Locked Kernel) |
|---|---|---|
| **Risk & Drawdown** | Adjust `effective_risk_pct` **downward or within** `[0.10%, policy_base_cap]` via Bandit, Regime DI, DD Throttle, and MC P95. | Hard Daily Loss Cap (`2.5%`), Weekly Loss Cap (`5.0%`), Constitutional Max DD (`10%–12%`), Max Single-Trade Risk (`1.0%`), Max Currency/Factor Exposure, Max Total Portfolio Risk. Optimizer can NEVER raise these ceilings. |
| **Trade Safety** | Optimize SL/TP ATR multipliers and SynthBE/Chandelier trail parameters inside bounded plateaus. | **Mandatory Stop-Loss Rule** (zero naked positions allowed), **No Martingale / No Grid Averaging Down**, **Fat-Finger Price Collar**, **Idempotent Emergency Flatten** logic. |
| **Strategy Selection** | Toggle symbols/engines on/off by regime, demote drifted bots to Shadow, auto-rehabilitate passing Shadow bots, promote winning Challengers via 5-Gate Gauntlet. | Cannot disable `PortfolioRiskGovernor`, cannot bypass 5-Gate Gauntlet (`WFE/DSR/PBO/MC/Plateau`), cannot arm a `READ_ONLY` or `SANDBOX` venue for live execution without explicit human config/CLI flag. |
| **Execution & Code** | Push versioned JSON parameter packets via Bridge v3; write lessons & hypotheses into SQLite FTS5 Episodic Memory and `playbooks/*.md`. | **Zero self-editing of Python core safety code or `.mq5` binaries.** All self-improvement happens strictly inside declarative, schema-validated, bounded parameter & playbook genomes with instant rollback. |
| **Human Overrides** | Auto-resume from `HALT_DAILY_LOSS` / `HALT_WEEKLY_LOSS` / transient Watchdog pauses after clean verification. | **NEVER overrides `HALT_OPERATOR_KILL` or `HALT_MAX_DD`.** Human kill-switch always holds absolute supremacy. |

---

## 6. Management-by-Exception Escalation Model (`T0`–`T3`)

Research into high-reliability industrial control centers and autonomous trading desks confirms that **alert fatigue kills autonomy**: if a system sends 40 Telegram pings a day, the user either babysits it constantly or ignores the one critical failure that actually matters.

Jervis OS v2 routes every event through a strict **4-Tier Exception Classifier** (`ops/exception_router.py`):

| Tier | Name | User Interruption? | Delivery Channel | Concrete Examples |
|---|---|---|---|---|
| **`T0`** | **Silent Autonomous** | **None (0 pings)** | Logged to Audit Store + Autopilot Timeline UI | Normal entries/exits, routine auto-journaling, regime multiplier shifts, Bandit weight rebalances, pre-news blackouts & protective exits, transient 1-retry MT5 reconnects, ForexFactory calendar refreshes, Shadow paper trades, Prop consistency pacing. |
| **`T1`** | **Calm Digest** | **1 scheduled message/day** (e.g. `21:00 UTC` + Weekly Sat) | Single concise Telegram summary + Dashboard Digest Card | Daily Net P&L (`$`/`%`/`R`), Win Rate, Open Positions, Active Regimes, Autopilot Actions Taken Today (e.g., *"Auto-skipped 3 GBP trades ahead of CPI; reduced Scalper risk to 0.25% during chop; auto-journaled 6 trades"*), Daily Halt auto-resume confirmation. |
| **`T2`** | **Advisory Inbox** | **No push buzz** (silent badge in Observatory Inbox) | Observatory Exception Inbox + optional silent Telegram | Challenger v1.4 promoted to `MICRO_LIVE`, bot auto-demoted to `SHADOW` or rehabilitated back to `MICRO_LIVE`, emergency SL auto-attached successfully to a naked ticket, broker spread anomaly detected by TCA, Watchdog recovered after MT5 process restart. |
| **`T3`** | **P0 Critical Human Escalation** | **IMMEDIATE HIGH-PRIORITY ALERT** (with 1-tap action buttons) | Urgent Telegram + Dashboard Red Banner + optional webhook | (1) Emergency Flatten **failed broker verification**, (2) Naked position SL auto-attach **AND** fallback close both rejected by broker, (3) **Constitutional Max DD (`HALT_MAX_DD`)** or Prop Hard Trailing Floor breached, (4) MT5 terminal unrecoverable after exhausting OS restart budget (e.g., broker login expired / AlgoTrading toggled off by OS update / VPS network outage > 10m), (5) Broker margin call / invalid API credentials, (6) Optional user-enabled approval gate for scaling a bot from `MICRO_LIVE` to `FULL_LIVE`. |

**Result:** On 29 out of 30 days, your phone buzzes **at most once** (your calm evening digest). You never click buttons to keep the machine running. If your phone buzzes mid-day with a `T3` alert, you know with 100% certainty that it genuinely requires your attention.

---

## 7. Unified Glass-Box Observatory & Automated Journaling Dashboard

You made two things equally clear: (1) you want the system to run autonomously without babysitting, AND (2) you want **one unified dashboard** that preserves everything you love about your existing Jervis Dashboard (`src/trading_platform/dashboard/`) — full trade tracking, charts, MT5 statistical reports, and journaling — while also giving you glass-box visibility into what the autonomous engine is doing and learning.

### 7.1 Navigation & Global Shell (5 Clean Workspaces — Replacing Cluttered Drill Panels)

Ported directly from `src/trading_platform/dashboard/static/` and enhanced for Autopilot:

- **Top Command Bar (Always Persistent):**
  - **Autopilot Status Pill:** `AUTOPILOT ACTIVE · 0 EXCEPTIONS` (green) | `AUTOPILOT DEGRADED` (amber) | `P0 ACTION REQUIRED` (red) — replaces the cluttered manual stress-drill bar (sandbox stress drills move into a hidden collapsible Developer/Simulator drawer!).
  - **Global Bot Scope Filter:** `All Bots` | `Forex & Gold` | `NASDAQ-100` | `Jarvis Scalper` | `Crypto Desk` | `US Equities` | `Manual` (filters every KPI, chart, table, calendar, and CSV export).
  - **TradeZella Unit Switcher (`$` / `%` / `R`)** persisted in `localStorage`.
  - **Privacy Mode (`•••••`)** + **Light / Dark Theme Toggle**.
  - **Single Red Emergency Kill / Flatten Safety Switch** (always reachable behind 2-step confirmation).
- **Left Sidebar (6 Clean Views):**
  1. **`Observatory` (Home):** Full trading performance + live autopilot pulse.
  2. **`Daily Journal`:** Automated + editable Calendar Heatmap, Daily/Weekly/Monthly reflection ledgers, and Trade Journal modals.
  3. **`Trade Log`:** 20-column searchable ledger of all closed trades (live + shadow toggle) with 1-click drill-down.
  4. **`Reports & MAE/MFE`:** 24-metric MT5 Statistical Report + Day/Hour SVG charts + Playbook/Symbol tables + **new MAE/MFE Scatter & TCA Slippage Analytics**.
  5. **`Autopilot & Evolution`:** Exception-Only Inbox (`T2/T3`), Autopilot Action Timeline, Regime + FreqAI DI Heatmap, Contextual Bandit Allocation Weights, **Champion vs. Challenger Tournament Board**, and **Hermes Episodic Memory Explorer**.
  6. **`Fleet, Accounts & Safety`:** Multi-account / Prop-Firm compliance telemetry, Bot Fleet status & genome diffs, Macro News calendar, Watchdog/Bridge health, and Autopilot Policy Settings (where you configure rules once).

### 7.2 100% Legacy Dashboard Parity Checklist (Nothing Lost + 2 Bugs Fixed)

Every beloved feature cataloged from `src/trading_platform/dashboard/` will be ported cleanly into `jervis_system/src/jervis_os/web/`:
- [x] **6-Cell Flat Hairline KPI Ribbon** (Net P&L, Trade Win % with ratio bar, Profit Factor + Expectancy, Day Win % with ratio bar, Avg Win/Loss Payoff with ratio bar, Balance / Open Floating + Max DD).
- [x] **Interactive SVG Account Performance Chart** with all 4 modes (`Cumulative P&L`, `Balance`, `Daily Net P&L`, `Drawdown`), auto-flipping hover crosshair tooltip, AND **click-and-drag range scrubber** computing live range `Δ P&L`, `Trades (W/L & WR%)`, and `Range Max DD %` (preserving `isChartDragging` refresh lock).
- [x] **6-Pillar "Jervis Score" Hexagonal Radar** (`Win% 18%`, `PF 22%`, `Avg W/L 16%`, `Recovery 14%`, `DD Ctrl 15%`, `Consistency 15%`) + **Bot Split Strip**.
- [x] **Live Open Positions Table** (15 columns including Confidence Grade pill, Entry Rationale, Target Progress Bar, live MAE/MFE) + **Broker-Safe Close Modal** (`25% / 50% / 75% / 100%` presets + `volume_min`/`volume_step` normalization + FOK/IOC/RETURN fallback).
- [x] **24-Metric 3-Column MT5 Statistical Report** including Linear Regression Correlation `r`, Sharpe Ratio, and **MT5 Runs-Test Z-Score + Two-Tailed Confidence %**.
- [x] **Day-of-Week & Hourly (UTC) Diverging SVG Bar Charts**, **Playbook/Setup Performance Table**, **Symbol Performance Table**, and **28-Column CSV Export**.
- [x] **Daily Journal with Monthly P&L Calendar Heatmap** (Mon–Sun cells, green/red tinting, trade count & WR%, note dot, **rightmost Weekly Rollup column**) + Daily/Weekly/Monthly ledgers + **Trade Journal Modal** + **Period Reflection Modal with clickable trade drill-through**.
- [x] **Legacy Bug Fixes Included:** Properly serialize `account_mode` (`DEMO` / `LIVE` / `SANDBOX`) on `AccountSnapshot` and compute `progress_pct` on `OpenPositionRecord` so both header badge and target progress bar render accurately.

### 7.3 Automated Post-Trade Journaling (Zero Manual Typing Required)

In the legacy dashboard, you still have to manually tag sessions, setups, mistakes, and lessons for trades. In Jervis OS v2, **every closed trade is auto-journaled within 5 seconds of closing**:
- **Auto-Inferred Metadata:** Bot, Engine, Setup Tag, Confidence Grade (`A+`/`A`/`B`), Entry Rationale (from `jervis_trade_reasons.log` / Bridge v3 / comment parser), Trading Session (`London Open`, `London/NY Overlap`, `NY Cash`, `Off-Session` from exact UTC timestamp).
- **Auto-Computed Quantitative Telemetry:** Realized `R`, `MAE_R`, `MFE_R`, `MFE Capture %`, Entry/Exit Slippage (`pips` & `R`), Market Regime at Entry (`TRENDING / RANGING / HIGH_VOL_SHOCK`), FreqAI `DI` score at entry, News Proximity (`min` to nearest High-Impact event).
- **Deterministic AST Mistake & Execution Auto-Tags** *(TradeZella/Edgewonk pattern)*:
  - `HIGH_SLIPPAGE` (`slip_r > 0.12`), `WIDE_SPREAD_ENTRY`, `EARLY_EXIT_GIVEBACK` (`MFE_R >= 1.5` & `realized_r <= 0.25`), `STOP_HUNT_REVERSAL`, `COUNTER_REGIME_ENTRY`, `LATE_FRIDAY_HOLD`, `CLEAN_PLAN_EXECUTION`.
- **Auto-Synthesized Lesson & Daily Period Journal:** At UTC midnight, the Nightly "Dreaming" Consolidator automatically writes the **Daily Period Reflection** (what worked, what dragged, regime shifts, autopilot actions taken, and rules reinforced) into `period_journal` AND indexes the day's key episodes into **SQLite FTS5 Episodic Memory** — while still allowing you to edit or add personal notes whenever you wish.

---

## 8. 24/7 Windows MT5 Self-Healing & Multi-Asset Scaling Architecture

### 8.1 4-Layer Windows MT5 Unattended Persistence Stack

Because MetaTrader 5 is a Windows desktop GUI process (`terminal64.exe`), true set-and-forget 24/7 operation requires 4 coordinated resilience layers (all configurable via generated PowerShell scripts inside `jervis_system/ops_scripts/`):

1. **Layer 1 — OS Unattended Session:** Dedicated local Windows service account (or VPS user) configured with **Sysinternals Autologon** + power plan locked to `Never Sleep` / `High Performance` so Windows updates or reboots automatically restore the desktop session MT5 requires.
2. **Layer 2 — Boot Orchestration (Windows Task Scheduler):** Scheduled task triggered `At Logon` (with 30s network-ready delay) launches `jervis_os` Supervisor daemon first, which in turn verifies and launches `terminal64.exe /portable` using a saved broker profile with pre-attached EAs and `AlgoTrading` enabled.
3. **Layer 3 — Unified Two-Way Bridge v3 (`FILE_COMMON`):**
   - Solves the exact path/format mismatch uncovered in Gap #8:
     - Writes **backward-compatible** `Common\Files\jervis_control.cfg` (so untouched legacy EAs keep working immediately if needed), AND
     - Writes versioned **v3 atomic JSON/KV packet** `Common\Files\jervis_os\jervis_os_control.cfg` containing: `GLOBAL_MODE`, `BOT.<id>.ENABLED`, `BOT.<id>.EFFECTIVE_RISK_PCT`, `BOT.<id>.STAGE_CAP`, `BOT.<id>.PARAMS.<name>`, `BLOCKED_CURRENCIES`, `NEWS_EXIT_CURRENCIES`, `EMERGENCY_FLATTEN_TICKETS`, and a monotonic `CONFIG_VERSION` + CRC32 checksum.
   - EAs write lightweight atomic heartbeats (`Common\Files\jervis_os\heartbeats\<bot_id>.json`) every 10s + entry rationale + scanner decisions.
   - *(Optional future EA v3 upgrade templates are prepared cleanly inside `jervis_system/connectors/` — never overwriting `mt5/*.mq5` until you explicitly authorize cutover.)*
4. **Layer 4 — External Python `psutil` Self-Healing Watchdog:**
   - Checks 3 independent liveness signals every 10s: (a) `terminal64.exe` process alive & non-hung, (b) Python `MetaTrader5` IPC `terminal_info().connected == True` & `trade_allowed == True`, (c) EA heartbeat file timestamp `< 60s` old during market hours.
   - **Self-Heal Ladder:**
     - *Strike 1 (30s stale):* Re-initialize Python MT5 IPC connection + republish Bridge v3 packet.
     - *Strike 2 (90s stale / IPC hung):* Gracefully terminate `terminal64.exe` via `psutil` (`terminate()`, wait 10s, `kill()`), pause 5s, relaunch `terminal64.exe` with saved profile, wait up to 45s for broker login & EA heartbeat.
     - *Strike 3 (Still dead after 3 attempts in 30m):* Enter `FAIL_SAFE`, send **single `T3 / P0` Telegram escalation** with exact diagnostic code (`MT5_AUTH_FAILED` vs `ALGOTRADING_DISABLED` vs `NETWORK_DOWN`). Auto-recovers automatically if probes return green for 5 consecutive minutes.

### 8.2 Multi-Asset Unified Architecture (Forex/Gold/NASDAQ -> Crypto -> US Equities)

Adopting **NautilusTrader's** event-driven parity and **QuantConnect LEAN's** 5-stage pipeline (`Universe -> Alpha -> Portfolio Construction (Bandit) -> Constitutional Risk -> Execution`), every asset class plugs into the exact same Autopilot, Risk Governor, Episodic Memory, Champion–Challenger Lab, and Observatory Dashboard:

| Asset Class | Venue ID & Adapter | Trading Hours | Specific Autonomous Adaptations |
|---|---|---|---|
| **Forex, Gold & Indices** *(Active First)* | `mt5_primary` (`MT5VenueAdapter`) | Sun 22:00 – Fri 21:00 UTC | Broker-to-UTC clock auto-calibration, MT5 round-trip deal reconstruction, FX currency factor netting (`USD`, `EUR`, `GBP`, `JPY`, `CAD`, `XAU`, `NAS100`), Prop-Firm compliance rules, ForexFactory/MT5 calendar news exits. |
| **Crypto Spot & Perps** *(Next)* | `crypto_binance` (`BinanceCryptoAdapter`) | **24/7/365** | Zero weekend close (Weekend Evolution runs on live rolling window without stopping execution), funding-rate & basis regime feature added to `DI`, 24/7 volatility shock guard, USDT/BTC/ETH factor netting. |
| **US Equities & ETFs** *(Next)* | `equities_alpaca` (`AlpacaEquitiesAdapter`) | Mon–Fri 09:30–16:00 ET (+ pre/post) | Earnings-date & FOMC blackout feed in News Hub, Pattern Day Trader (PDT) & Reg-T buying-power rules in `AccountManager`, sector/beta factor exposure netting (`TECH`, `SPY_BETA`). |

*(Bug fix note: Align `config.py:256-285` venue IDs from `crypto_stub`/`equities_stub` to `crypto_binance`/`equities_alpaca` so all three asset adapters bind cleanly with zero stub mismatch.)*

---

## 9. Phased Implementation Roadmap (Autonomous Trading OS v2)

All implementation stays **100% isolated inside `c:\Users\cypri\OneDrive\Desktop\Jervis\jervis_system\`** with full `pytest`, `mypy --strict`, and `ruff` verification at every epic. Nothing in `mt5/*` or `src/trading_platform/*` is touched until you explicitly approve live cutover.

### Epic A — Zero-Click Autopilot Core & Closed Data Loops *(Foundation)*
- Fix all broken data loops: **Round-Trip Deal Reconstructor** (MT5 + Simulated), automatic `closed_trades` & `trade_outcomes` ingestion, automatic `AccountProfile.daily_realized_history` recording, and **Autonomous Sandbox Paper-Market Signal Simulator** (so sandbox trades continuously without clicking drills).
- Build the **4-Cadence Autopilot Scheduler** (`engine/autopilot.py`) and wire every safety enforcement gap:
  - Reflex **Naked SL auto-attachment** (with broker verification + fallback close),
  - Reflex **Pre-News auto-protect/close** per strategy policy,
  - Default `auto_flatten_on_hard_breach = True`,
  - Live **Prop-Firm Compliance Enforcement** inside `PortfolioRiskGovernor` + Reflex Loop,
  - Enforce `stage_capital_cap_multiplier` across Risk Governor and Bridge,
  - Typed `HaltReason` + **Safe Daily/Weekly Halt Auto-Resume** FSM,
  - **Watchdog Auto-Recovery** with budget decay and auto-resume after clean probes,
  - Enable `NewsConfig.auto_fetch_remote = True` & auto-start Telegram when configured,
  - Align `crypto_binance` / `equities_alpaca` venue IDs.

### Epic B — Safe Continuous Learning & Self-Upgrading Engine *(The Quantitative Brain)*
- Build `MarketDataHub` ingesting real `M15/H1/D1` broker bars (eliminating 1.5s fake tick bars) + **FreqAI Dissimilarity Index (`DI`)** OOD circuit breaker.
- Replace static `_BOT_ROUTING_TABLE` with **Non-Stationary Discounted Contextual Bandit** (`intelligence/bandit.py`) with turnover penalty and constitutional clamping.
- Build **Live Tick MAE/MFE Capture & Post-Trade TCA Optimizer** (`intelligence/excursion.py`).
- Upgrade Validation Lab (`lab/`) with **Parameter Plateau Stability**, **Purged/Embargoed WFE**, **Deflated Sharpe Ratio (`DSR`)**, **CSCV `PBO`**, and **Block-Bootstrap Monte Carlo**.
- Build **Live Shadow Paper Engine & Champion–Challenger Tournament Manager** (`evolution/tournament.py`) with automatic shadow rehabilitation (`SHADOW -> MICRO_LIVE -> FULL_LIVE`), versioned `playbooks/` artifacts, and **instant atomic rollback** on live drift.
- Lock the **Constitutional Safety Guard** (`risk/constitution.py`) enforcing hard immutability boundaries.

### Epic C — Hermes Episodic Memory, Automated Journaling & Management-by-Exception
- Build **SQLite FTS5 Episodic Market Memory** (`memory/episodic_store.py`) + **Auto-Journaler** (deterministic AST mistake tags, MAE/MFE, slippage, regime/DI at entry, session, entry rationale).
- Build **Nightly "Dreaming" Consolidator** (`autonomy/dreamer.py`) generating automatic Daily Period Journals, FTS5 distilled lessons, and structured JSON Challenger hypotheses (with deterministic baseline + optional Gemini/OpenAI enrichment).
- Build **4-Tier Exception Router (`T0`–`T3`)** (`ops/exception_router.py`) + Calm Daily/Weekly Digest formatter + P0-only Telegram escalation.

### Epic D — Unified Glass-Box Observatory & Legacy Dashboard Fusion
- Port **100% of legacy Jervis Dashboard UX** into `jervis_system/src/jervis_os/web/` (6-cell KPI ribbon, interactive 4-mode SVG chart with crosshair + click-and-drag range scrubber, 6-pillar Jervis Score radar, 24-metric MT5 report with Runs-Test Z-Score, Day/Hour SVG charts, Playbook/Symbol tables, 20-col Trade Log, Monthly P&L Calendar Heatmap + Weekly Rollup + Trade/Period drill-through modals, `$`/`%`/`R` switcher, Privacy Mode, Light/Dark theme, broker-safe 25/50/75/100% partial close modal, 28-col CSV export — with both legacy minor bugs fixed).
- Add the **Autonomous Observatory Modules**: Autopilot Status Pill, Autopilot Action Timeline, Exception-Only Inbox, MAE/MFE Excursion Scatter & Capture Chart, Contextual Bandit & Regime/DI Heatmap, Champion–Challenger Tournament Board, and Episodic Memory Explorer. Move sandbox stress drills into a collapsible Simulator Drawer.

### Epic E — Unified MQL5 Bridge v3, EA Parameter Packet & 4-Layer Windows MT5 Self-Healing
- Implement **Unified Bridge v3** writing both backward-compatible `jervis_control.cfg` and checksummed `jervis_os_control.cfg` parameter packets + `MT5VenueAdapter` full execution (`modify_sl_tp`, `partial_close`, `emergency_flatten`, armed order execution with FOK/IOC/RETURN fallback).
- Create **isolated v3-ready MQL5 connector & EA parameter receiver** (`jervis_system/connectors/JervisAutopilotBridgeV3.mqh`) mapping the bounded genome table from Section 4.6 cleanly.
- Implement **Layer 4 Python `psutil` MT5 Watchdog** + generate ready-to-run Windows unattended setup scripts (`jervis_system/ops_scripts/`) for Autologon & Task Scheduler.

### Epic F — Multi-Asset Activation & End-to-End Autonomous Chaos Certification
- Run a comprehensive **Autonomous Chaos & Endurance Test Suite** verifying zero-click self-healing across simulated scenarios: naked position auto-protection, pre-news auto-exit, daily loss halt -> UTC midnight auto-resume, MT5 freeze -> Watchdog restart -> clean auto-resume, strategy drift -> Shadow demotion -> Shadow rehabilitation -> `MICRO_LIVE` promotion, Weekend Evolution -> Challenger wins 5-Gate Gauntlet -> Shadow Race -> Live Promotion -> induced live drift -> Atomic Rollback, and `T0–T3` alert discipline.
- Finalize `BinanceCryptoAdapter` (24/7) & `AlpacaEquitiesAdapter` (US session) paper-trading autonomy loops ready for multi-asset activation.

---

## Key Research References & Architectural Lineage

1. **Hermes Agent (`NousResearch/hermes-agent`):** Closed learning loop, dynamic versioned `SKILL.md` playbooks with write approval, SQLite FTS5 cross-session episodic recall, periodic "Dreaming" consolidation, pre-check cron daemon, omnichannel gateway.
2. **FinMem / FinAgent / QuantAgent / TradingAgents / AQuA / QuantEvolve:** Multi-layered working/episodic/semantic trading memory, dual-level trade reflection, structured JSON inter-module contracts eliminating prose-chain drift, writer-judge validation loops.
3. **Marcos López de Prado (*Advances in Financial Machine Learning* & *The Deflated Sharpe Ratio*):** Purged & Embargoed K-Fold/Walk-Forward CV, Deflated Sharpe Ratio (`DSR`) correcting for selection bias across $N$ trials and non-normal moments, Probability of Backtest Overfitting (`PBO` via CSCV), Parameter Plateau selection.
4. **FreqAI (Freqtrade):** Asynchronous background retraining daemon & Dissimilarity Index (`DI`) out-of-distribution circuit breaker.
5. **NautilusTrader & QuantConnect LEAN:** Event-driven backtest/live parity, unified multi-venue adapter contract, 5-stage Universe -> Alpha -> Portfolio -> Risk -> Execution separation.
6. **TradeZella & Edgewonk:** MAE/MFE R-multiple excursion analytics, MFE capture efficiency, deterministic AST rule-based mistake auto-tagging, playbook adherence grading, calendar heatmap journaling.
7. **Non-Stationary Multi-Armed / Contextual Bandits:** Discounted Linear Thompson Sampling with exponential forgetting factor $\gamma$ and L1 turnover regularization for online strategy capital allocation under regime shifts.

---

## Decision Points Before Building Epic A

When you are ready for us to start building **Autonomous Trading OS v2** inside `jervis_system/`, confirm your preference on these 3 policy defaults (we have safe recommended defaults ready):

1. **Full-Live Challenger Promotion Gate:** Should a Challenger that passes all 5 quantitative gates + Shadow Race + `MICRO_LIVE` (`25%`) auto-scale to `FULL_LIVE` (`100%`) completely hands-free *(recommended for max autonomy)*, OR send a 1-tap `T2/T3` approval prompt specifically before crossing from `25%` to `100%`?
2. **Nightly "Dreaming" Consolidation Engine:** Run 100% deterministic local statistical consolidation + optional LLM narrative enrichment when `GEMINI_API_KEY` / `OPENAI_API_KEY` is present *(recommended)*, or strictly deterministic local-only?
3. **Build Order:** Execute sequentially **Epic A -> B -> C -> D -> E -> F** with full test/type/lint certification after each epic (keeping existing `mt5/*` and `src/trading_platform/*` completely untouched)?
