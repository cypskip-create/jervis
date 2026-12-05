"""ASKB Conversational Market & Portfolio Research Copilot (ASKB <GO>).

Grounded 100% in live Jervis Terminal state (quotes, technicals, GARCH(1,1), MAC3 factor risk,
PORT VaR, BI primers, WIRP central bank rates, ECO calendar, TOP news, RMS notes, live MT5
positions & closed trade stats, and Hermes FTS5 episodic memory).

Features:
  - 6 One-Click Agentic Research Workflows
  - Deterministic, zero-hallucination cited answers with executable terminal command chips
  - Query History & Favorites persisted in memory/KV store
"""

from __future__ import annotations

import os
import threading
import uuid
from typing import TYPE_CHECKING, Any

import httpx

from ..domain.models import utc_now_iso

if TYPE_CHECKING:
    from ..engine.supervisor import JervisSupervisor


_WORKFLOWS: tuple[dict[str, str], ...] = (
    {
        "id": "morning_daybreak",
        "title": "Global Daybreak Brief",
        "description": "Synthesize macro regime, overnight FX/Crypto/NSE movers, high-impact ECO events, and top headlines.",
        "prompt": "Run my Morning Daybreak macro, FX, crypto, and NSE Kenya briefing",
    },
    {
        "id": "portfolio_risk_audit",
        "title": "Portfolio Risk & MAC3 Audit",
        "description": "Audit unified USD/KES net worth, 1D 95% VaR/CVaR, open MT5 bot exposure, and PCA correlation concentration.",
        "prompt": "Audit my portfolio risk, VaR, open MT5 exposure, and correlation bets",
    },
    {
        "id": "alpha_setup_scan",
        "title": "Volatility Squeeze & Setup Scan",
        "description": "Identify Garman-Klass vol squeezes, GARCH(1,1) sizing regimes, FX carry-trend setups, and NSE yield gems.",
        "prompt": "Scan for high-conviction setups, volatility squeezes, and GARCH sizing across all markets",
    },
    {
        "id": "nse_kenya_deep_dive",
        "title": "NSE Kenya & CBK Income Brief",
        "description": "Compare top NSE Kenya dividend stocks against CBK 91-day T-Bills and track USD/KES FX exposure.",
        "prompt": "Give me a Kenyan Stock Market NSE and CBK T-Bill income briefing",
    },
    {
        "id": "bot_fleet_health",
        "title": "Autonomous Bot Fleet Audit",
        "description": "Inspect active bots, open positions with Grades & Reasons, win rate, bandit multipliers, and exceptions.",
        "prompt": "Summarize my autonomous trading bots performance, open positions, and health",
    },
    {
        "id": "central_bank_watch",
        "title": "Central Bank WIRP & Yield Curves",
        "description": "Review Fedspeak/ECBspeak/CBKspeak NLP sentiment, WIRP rate odds, and US/Kenya yield curves.",
        "prompt": "What are central bank rate expectations (WIRP), Fedspeak sentiment, and yield curves showing?",
    },
)

_EXAMPLES: tuple[str, ...] = (
    "Analyze EURUSD technicals, GARCH vol, news, and my bot exposure",
    "What is my portfolio VaR and worst stress test scenario in USD and KES?",
    "Which NSE Kenya bank stocks beat the CBK 91-day T-Bill yield?",
    "Compare XAUUSD, DXY, and NAS100 risk regimes right now",
    "Summarize my open MT5 positions and trade grades",
)


class AskBCopilotEngine:
    """Grounded conversational research assistant & workflow runner (ASKB <GO>)."""

    def __init__(self, *, supervisor: JervisSupervisor) -> None:
        self.supervisor = supervisor
        self._lock = threading.RLock()
        self._history: list[dict[str, Any]] = []
        self._favorites: list[str] = list(_EXAMPLES[:3])

    def metadata(self) -> dict[str, Any]:
        with self._lock:
            return {
                "workflows": [dict(w) for w in _WORKFLOWS],
                "examples": list(_EXAMPLES),
                "history": list(self._history[:25]),
                "favorites": list(self._favorites),
            }

    def toggle_favorite(self, prompt: str) -> list[str]:
        p = prompt.strip()
        if not p:
            return list(self._favorites)
        with self._lock:
            if p in self._favorites:
                self._favorites.remove(p)
            else:
                self._favorites.insert(0, p)
                self._favorites = self._favorites[:20]
            return list(self._favorites)

    def _optional_llm_synthesis(self, question: str, sections: list[dict[str, Any]]) -> tuple[str | None, str]:
        """Optionally enrich grounded deterministic sections via Gemini or OpenAI-compatible API."""
        gemini_key = os.getenv("JERVIS_GEMINI_API_KEY", "").strip()
        openai_key = os.getenv("JERVIS_LLM_API_KEY", "").strip()
        if not gemini_key and not openai_key:
            return None, "deterministic_grounded"

        facts = "\n".join(
            f"- {s['heading']}: " + " | ".join(str(b) for b in s.get("bullets", [])[:4])
            for s in sections
        )
        prompt = (
            "You are an institutional trading desk analyst. Using ONLY the verified live facts below, "
            "write a crisp 3-sentence executive desk takeaway answering the user's question. "
            "Do not invent any numbers.\n\n"
            f"Question: {question}\n\nVerified Live Facts:\n{facts}"
        )
        try:
            if gemini_key:
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"gemini-2.0-flash:generateContent?key={gemini_key}"
                )
                resp = httpx.post(
                    url,
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                    timeout=8.0,
                )
                if resp.status_code == 200:
                    cands = resp.json().get("candidates") or []
                    if cands:
                        parts = cands[0].get("content", {}).get("parts") or []
                        txt = "".join(str(p.get("text", "")) for p in parts).strip()
                        if txt:
                            return txt, "gemini_grounded"
            if openai_key:
                base = os.getenv("JERVIS_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
                model = os.getenv("JERVIS_LLM_MODEL", "gpt-4o-mini")
                resp = httpx.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {openai_key}"},
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 220,
                    },
                    timeout=8.0,
                )
                if resp.status_code == 200:
                    choices = resp.json().get("choices") or []
                    if choices:
                        txt = str(choices[0].get("message", {}).get("content", "")).strip()
                        if txt:
                            return txt, f"llm:{model}"
        except Exception:
            pass
        return None, "deterministic_grounded"

    def ask(
        self,
        question: str,
        *,
        workflow_id: str | None = None,
        use_llm: bool = False,
    ) -> dict[str, Any]:
        """Answer a natural-language financial question or run a structured workflow with live citations."""
        q_text = question.strip()
        wf = (workflow_id or "").strip().lower()
        if not q_text and wf:
            match_wf = next((w for w in _WORKFLOWS if w["id"] == wf), None)
            q_text = match_wf["prompt"] if match_wf else f"Run workflow {wf}"
        if not q_text:
            q_text = _WORKFLOWS[0]["prompt"]

        up = q_text.upper()
        term = self.supervisor.terminal
        hub = self.supervisor.market_hub

        # Detect any mentioned symbols in the universe
        mentioned_syms: list[str] = []
        for q in hub.list_quotes():
            if q.symbol in up and q.symbol not in mentioned_syms:
                mentioned_syms.append(q.symbol)
        # Friendly aliases
        alias_map = {
            "GOLD": "XAUUSD",
            "BITCOIN": "BTCUSDT",
            "ETHEREUM": "ETHUSDT",
            "SAFARICOM": "SCOM",
            "EQUITY": "EQTY",
            "NASDAQ": "NAS100",
            "SHILLING": "USDKES",
        }
        for kw, sym in alias_map.items():
            if kw in up and sym not in mentioned_syms:
                mentioned_syms.append(sym)

        sections: list[dict[str, Any]] = []
        citations: list[dict[str, str]] = []
        bql_suggested = ""

        # Route 1: Specific ticker deep-dive if user named 1-3 tickers and didn't invoke a global workflow
        if mentioned_syms and not wf and not any(k in up for k in ("PORTFOLIO", "VAR", "STRESS", "DAYBREAK", "BOTS", "FLEET")):
            sym = mentioned_syms[0]
            sheet = term.security_tearsheet(sym)
            garch_board = term.bquant.compute_garch_board([sym])
            g_row = garch_board["assets"][0] if garch_board["assets"] else {}
            notes = term.rms.list_notes(ticker=sym, limit=3)
            q = sheet["quote"]
            tech = sheet["technicals"]
            ctx = sheet["jervis_context"]
            sections.append(
                {
                    "heading": f"{sym} — Live Quote, Technicals & GARCH(1,1) Regime",
                    "bullets": [
                        f"Spot: {q['price']} {q['currency']} ({q['change_pct']:+.2f}% 24h) | Range: {q['low_24h']} – {q['high_24h']}",
                        f"Trend Bias: {tech['trend_bias']} | RSI(14): {tech['rsi_14']} | SMA20: {tech['sma_20']} | SMA50: {tech['sma_50']}",
                        (
                            f"GARCH(1,1) Next-Bar Ann Vol: {g_row.get('forecast_1step_ann_vol_pct', '—')}% "
                            f"({g_row.get('vol_regime', 'NORMAL')}) · Suggested Vol Scalar: {g_row.get('recommended_vol_scalar', 1.0)}x"
                        ),
                        f"Jervis Desk Context: {len(ctx['open_positions'])} open position(s), {ctx['closed_trades_count']} closed trade(s) ({ctx['closed_win_rate']}% WR, ${ctx['closed_net_pnl_usd']:+.2f} net).",
                    ],
                }
            )
            if notes:
                sections.append(
                    {
                        "heading": f"RMS Research Notes on {sym}",
                        "bullets": [
                            f"[{n['stance']} · {n['conviction']}] {n['title']} — {n['thesis'][:150]}"
                            for n in notes
                        ],
                    }
                )
            if sheet["news"]:
                sections.append(
                    {
                        "heading": f"Latest {sym} News Catalysts",
                        "bullets": [f"[{n['sentiment']}] {n['title']} ({n['source']})" for n in sheet["news"][:4]],
                    }
                )
            citations.extend(
                [
                    {"label": f"{sym} Tearsheet", "command": f"{sym} DES"},
                    {"label": f"{sym} Chart", "command": f"{sym} GP"},
                    {"label": "GARCH Vol Lab", "command": "BQNT"},
                    {"label": "RMS Notes", "command": "RMS"},
                ]
            )
            bql_suggested = f"GET(PRICE, CHG_PCT, RSI14, GARCH_VOL, VOL_SCALAR, EMA20, EMA50, TREND) FOR({','.join(mentioned_syms[:5])})"

        # Route 2: Portfolio / VaR / MAC3 Risk Audit
        elif wf == "portfolio_risk_audit" or any(k in up for k in ("PORTFOLIO", "VAR", "CVAR", "STRESS", "EXPOSURE", "NET WORTH", "MAC3")):
            port = term.port_engine.evaluate_portfolio(
                trading_account=self.supervisor._last_account,
                open_positions=self.supervisor._all_open_positions(),
                closed_trades=self.supervisor.store.list_closed_trades(limit=500),
            )
            mac3 = term.bquant.compute_mac3_factor_risk()
            s = port["summary"]
            rm = port["risk_metrics"]
            worst = min(port["stress_tests"], key=lambda x: float(x["impact_usd"])) if port["stress_tests"] else None
            sections.append(
                {
                    "heading": "Unified Net Worth & Income (USD & KES)",
                    "bullets": [
                        f"Total NAV: ${s['total_nav_usd']:,.2f} (KES {s['total_nav_kes']:,.0f} @ {s['usdkes_rate']})",
                        f"Autonomous Bot Equity: ${s['bot_equity_usd']:,.2f} | Personal Holdings: ${s['personal_holdings_usd']:,.2f}",
                        f"Projected Annual Dividend & CBK T-Bill Income: ${s['projected_annual_income_usd']:,.2f}/yr (KES {s['projected_annual_income_kes']:,.0f}/yr)",
                    ],
                }
            )
            sections.append(
                {
                    "heading": "Value-at-Risk, Stress Tests & MAC3 PCA Concentration",
                    "bullets": [
                        f"1-Day 95% VaR: ${rm['var_95_1d_usd']:,.2f} ({rm['var_95_1d_pct']}% of NAV) | 99% VaR: ${rm['var_99_1d_usd']:,.2f} | CVaR(95%): ${rm['cvar_95_1d_usd']:,.2f}",
                        f"Active Open Bot Risk: ${rm['active_open_risk_usd']:,.2f}",
                        (
                            f"Worst Stress Scenario: {worst['scenario']} -> ${worst['impact_usd']:,.2f} ({worst['impact_pct']}%)"
                            if worst
                            else "No stress shock breaches detected."
                        ),
                        (
                            f"Top PCA Correlation Pair: {mac3['unintended_bets'][0]['pair']} ({mac3['unintended_bets'][0]['shrunk_corr']})"
                            if mac3["unintended_bets"]
                            else "Cross-asset correlations currently diversified."
                        ),
                    ],
                }
            )
            citations.extend(
                [
                    {"label": "Open PORT", "command": "PORT"},
                    {"label": "CORR Matrix", "command": "CORR"},
                    {"label": "MAC3 Contagion", "command": "CONTAGION"},
                    {"label": "HRP Risk Parity", "command": "HRP"},
                ]
            )
            bql_suggested = "GET(PRICE, CHG_PCT, GARCH_VOL, VOL_SCALAR) FOR(EURUSD,GBPUSD,XAUUSD,NAS100,BTCUSDT,SCOM,EQTY)"

        # Route 3: NSE Kenya & CBK Brief
        elif wf == "nse_kenya_deep_dive" or any(k in up for k in ("NSE", "KENYA", "CBK", "T-BILL", "DIVIDEND", "SHILLING")):
            ov = hub.market_overview_snapshot()["nse_kenya"]
            scr = term.screen_markets(market="NSE_KENYA", min_dividend_yield=7.5, sort_by="dividend_yield_pct", limit=6)
            cbk = ov["cbk_macro"]
            sections.append(
                {
                    "heading": "NSE Kenya Session & CBK Monetary Backdrop",
                    "bullets": [
                        f"NSE Session: {ov['session']['phase']} ({ov['session']['hours']}, {ov['session']['settlement']})",
                        f"CBK CBR: {cbk['cbr_pct']}% | 91d T-Bill: {cbk['tbill_91d_pct']}% | 182d: {cbk['tbill_182d_pct']}% | 364d: {cbk['tbill_364d_pct']}%",
                        f"USD/KES Indicative: {cbk['usdkes_indicative']} | Inflation YoY: {cbk['inflation_yoy_pct']}%",
                    ],
                }
            )
            sections.append(
                {
                    "heading": "Top NSE High-Yield Equity Opportunities",
                    "bullets": [
                        f"{r['symbol']} ({r['name']}): KES {r['price']} ({r['change_pct']:+.2f}%) · Yield {r['dividend_yield_pct']}% · P/E {r['pe_ratio']}x"
                        for r in scr["results"][:5]
                    ],
                }
            )
            citations.extend(
                [
                    {"label": "NSE Kenya Desk", "command": "NSE"},
                    {"label": "Kenya Banking Index", "command": "INDX"},
                    {"label": "CBK Hike Shock", "command": "SHOCK CBK_RATE_HIKE"},
                ]
            )
            bql_suggested = "GET(PRICE, CHG_PCT, PE, DIV_YIELD, RSI14) FOR(NSE_KENYA) WHERE(DIV_YIELD > 7) ORDER BY(DIV_YIELD DESC)"

        # Route 4: Autonomous Bot Fleet Health & Open Positions
        elif wf == "bot_fleet_health" or any(k in up for k in ("BOT", "FLEET", "POSITION", "GRADE", "MT5", "AUTOPILOT")):
            st = self.supervisor.get_dashboard_state()
            acct = st["account"]
            positions = st["positions"]
            fleet = st["fleet"]
            sections.append(
                {
                    "heading": "Autonomous Trading Desk Status",
                    "bullets": [
                        f"System Mode: {st['system']['mode']} | Portfolio Regime: {st['intelligence']['portfolio_regime']} | Equity: ${acct['equity']:,.2f}",
                        f"Daily P&L: ${acct['daily_total_pnl']:+,.2f} | Floating P&L: ${acct['floating_pnl']:+,.2f} | Open Positions: {len(positions)}",
                        f"Active Bots: {sum(1 for b in fleet if b['enabled'])}/{len(fleet)} | Open Risk: {st['health']['exposure']['total_open_risk_pct']:.2f}% | Throttle: {st['health']['throttle']['multiplier']:.2f}x",
                    ],
                }
            )
            if positions:
                sections.append(
                    {
                        "heading": "Live Open Positions & Trade Grades",
                        "bullets": [
                            f"{p['canonical_symbol']} {p['direction']} ({p['bot_id']}) · Grade {p.get('confidence_grade') or '—'} · P&L ${p['unrealized_pnl']:+,.2f} · {p.get('entry_reason') or p.get('comment') or 'Systematic'}"
                            for p in positions[:6]
                        ],
                    }
                )
            citations.extend(
                [
                    {"label": "Bot Fleet", "command": "BOTS"},
                    {"label": "Risk Governor", "command": "RISK"},
                    {"label": "Episodic Memory", "command": "MEMORY"},
                ]
            )
            bql_suggested = "GET(PRICE, CHG_PCT, GARCH_VOL, RSI14, TREND) FOR(EURUSD,GBPUSD,USDJPY,USDCAD,XAUUSD,NAS100)"

        # Route 5: Central Bank WIRP & Yield Curves
        elif wf == "central_bank_watch" or any(k in up for k in ("WIRP", "FED", "ECB", "CURVE", "YIELD", "RATE", "BECO")):
            econ = term.bi_engine.compute_economics_and_curves()
            sections.append(
                {
                    "heading": "Central Bank NLP Sentiment (Fedspeak / ECBspeak / CBKspeak)",
                    "bullets": [
                        f"{x['index']}: {x['stance']} (score {x['score']:+.2f}, {x['matched_articles']} matched articles)"
                        for x in econ["central_bank_nlp"]
                    ],
                }
            )
            sections.append(
                {
                    "heading": "WIRP Market-Implied Policy Paths & Yield Curve Slopes",
                    "bullets": [
                        f"US 2s10s Spread: {econ['yield_curves']['us_2s10s_bps']:+.1f} bps | Kenya 364d–91d Slope: {econ['yield_curves']['kenya_364d_91d_bps']:+.1f} bps",
                        *[
                            f"{r['bank']}: Current {r['current_rate_pct']}% · Bias {r['next_meeting_bias']} · 6M Implied {r['implied_6m_bps']:+.0f} bps"
                            for r in econ["wirp"]
                        ],
                    ],
                }
            )
            citations.extend(
                [
                    {"label": "Economics & WIRP", "command": "BECO"},
                    {"label": "Macro & Carry", "command": "MACRO"},
                    {"label": "Economic Calendar", "command": "ECO"},
                ]
            )
            bql_suggested = "GET(PRICE, CHG_PCT) FOR(RATES)"

        # Route 6: Volatility Squeeze & Setup Scan
        elif wf == "alpha_setup_scan" or any(k in up for k in ("SQUEEZE", "SETUP", "SIGNAL", "ALPHA", "GARCH", "VOL")):
            intel = term.deep_intel.scan_institutional_signals()
            garch = term.bquant.compute_garch_board()
            sigs = intel["signals"][:6]
            sections.append(
                {
                    "heading": "Active Institutional Signals & Anomalies",
                    "bullets": [f"[{s['conviction']} · {s['type']}] {s['symbol']} — {s['detail']}" for s in sigs]
                    or ["No extreme anomalies active — markets currently trading within normal volatility bounds."],
                }
            )
            sections.append(
                {
                    "heading": "GARCH(1,1) Volatility & Sizing Regimes",
                    "bullets": [
                        f"{a['symbol']}: 1-Step Forecast {a['forecast_1step_ann_vol_pct']}% ({a['vol_regime']}) · Size Scalar {a['recommended_vol_scalar']}x"
                        for a in garch["assets"][:5]
                    ],
                }
            )
            citations.extend(
                [
                    {"label": "Alpha Signals", "command": "ALPHA"},
                    {"label": "Vol Cones", "command": "VOL"},
                    {"label": "BQuant GARCH", "command": "BQNT"},
                ]
            )
            bql_suggested = "GET(PRICE, CHG_PCT, GARCH_VOL, VOL_SCALAR, RSI14, DONCHIAN_POS) FOR(FOREX) ORDER BY(GARCH_VOL DESC)"

        # Default Route: Morning Daybreak Multi-Market Brief
        else:
            home = term.observatory_home_snapshot()
            mac = home["deep_intelligence"]["macro_and_carry"]
            b = home["bots_summary"]
            ps = home["portfolio_summary"]
            top_news = home["top_news"][:4]
            sections.append(
                {
                    "heading": "Daybreak Macro & Desk Snapshot",
                    "bullets": [
                        f"Macro Risk Regime: {mac['risk_regime']} (score {mac['risk_score']:+.1f}/100) · US 2s10s {mac['us_2s10s_spread_bps']:+.1f} bps · CBK Real Rate {mac['cbk_real_rate_pct']:+.2f}%",
                        f"Trading Desk: {b['active_bots']}/{b['total_bots']} bots active ({b['system_mode']}) · Equity ${b['equity_usd']:,.2f} · Day P&L ${b['daily_pnl_usd']:+,.2f} · Open {b['open_positions_count']}",
                        f"Unified Portfolio NAV: ${ps['total_nav_usd']:,.2f} (KES {ps['total_nav_kes']:,.0f} @ USD/KES {ps['usdkes_rate']})",
                    ],
                }
            )
            sections.append(
                {
                    "heading": "Top Market Headlines (TOP)",
                    "bullets": [f"[{n['category']} · {n['sentiment']}] {n['title']}" for n in top_news],
                }
            )
            citations.extend(
                [
                    {"label": "BI Research", "command": "BI"},
                    {"label": "IMAP Heat-Grid", "command": "IMAP"},
                    {"label": "Top News", "command": "TOP"},
                    {"label": "PORT Analytics", "command": "PORT"},
                ]
            )
            bql_suggested = "GET(PRICE, CHG_PCT, RSI14, GARCH_VOL, TREND) FOR(ALL) ORDER BY(CHG_PCT DESC)"

        llm_provider = "deterministic_grounded"
        if use_llm:
            synth, llm_provider = self._optional_llm_synthesis(q_text, sections)
            if synth:
                sections.insert(0, {"heading": f"AI Desk Synthesis ({llm_provider})", "bullets": [synth]})

        record = {
            "answer_id": f"askb_{uuid.uuid4().hex[:8]}",
            "question": q_text,
            "workflow_id": wf or None,
            "provider": llm_provider,
            "sections": sections,
            "citations": citations,
            "bql_suggested": bql_suggested,
            "generated_at": utc_now_iso(),
        }
        with self._lock:
            self._history.insert(0, record)
            self._history = self._history[:30]
        return record
