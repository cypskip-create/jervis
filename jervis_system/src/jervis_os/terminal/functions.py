"""Bloomberg Terminal Functions Engine: Command Router (<TICKER> <FUNC> <GO>),
Security Tearsheet (DES/GP/FA), Multi-Asset Screener (EQS/MOST), and Watchlists/Alerts (ALRT).
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from ..domain.models import utc_now_iso
from .analytics_port import PortfolioAnalyticsEngine
from .deep_engines import BloombergDeepIntelligence
from .market_hub import MarketDataHub
from .models import MarketQuote, MarketSegment, TerminalAlert
from .news_wire import TerminalNewsWire

if TYPE_CHECKING:
    from ..engine.supervisor import JervisSupervisor


def _compute_rsi(closes: Sequence[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(0.0, diff))
        losses.append(abs(min(0.0, diff)))
    avg_g = sum(gains[-period:]) / period
    avg_l = sum(losses[-period:]) / period
    if avg_l <= 1e-12:
        return 100.0 if avg_g > 0 else 50.0
    rs = avg_g / avg_l
    return 100.0 - (100.0 / (1.0 + rs))


def _compute_sma(closes: Sequence[float], period: int) -> float:
    if not closes:
        return 0.0
    window = closes[-period:] if len(closes) >= period else closes
    return sum(window) / len(window)


class TerminalFunctionsEngine:
    """Unified Bloomberg Command Bar, Security Tearsheet, Screener, Watchlists & Alerts."""

    def __init__(
        self,
        *,
        supervisor: JervisSupervisor,
        market_hub: MarketDataHub,
        news_wire: TerminalNewsWire,
        port_engine: PortfolioAnalyticsEngine,
        deep_intel: BloombergDeepIntelligence | None = None,
    ) -> None:
        self.supervisor = supervisor
        self.market_hub = market_hub
        self.news_wire = news_wire
        self.port_engine = port_engine
        self.deep_intel = deep_intel or BloombergDeepIntelligence(
            market_hub=market_hub, news_wire=news_wire
        )
        self._lock = threading.RLock()
        self._watchlists: dict[str, list[str]] = {
            "Core Macro & FX": ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "NAS100", "USDKES"],
            "Kenya NSE Blue Chips": ["NASI", "NSE20", "SCOM", "EQTY", "KCB", "EABL", "COOP", "SCBK"],
            "Crypto Leaders": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"],
        }
        self._alerts: dict[str, TerminalAlert] = {}

    # ------------------------------------------------------------------ Watchlists & ALRT
    def list_watchlists(self) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            out: dict[str, list[dict[str, Any]]] = {}
            for name, syms in self._watchlists.items():
                rows: list[dict[str, Any]] = []
                for s in syms:
                    q = self.market_hub.get_quote(s)
                    if q is not None:
                        rows.append(q.to_dict())
                out[name] = rows
            return out

    def upsert_watchlist(self, name: str, symbols: Sequence[str]) -> list[str]:
        cleaned = [s.upper().strip() for s in symbols if s.strip()]
        with self._lock:
            self._watchlists[name.strip()] = cleaned
            return cleaned

    def add_alert(self, alert: TerminalAlert) -> TerminalAlert:
        with self._lock:
            self._alerts[alert.alert_id] = alert
            return alert

    def delete_alert(self, alert_id: str) -> bool:
        with self._lock:
            return self._alerts.pop(alert_id, None) is not None

    def list_alerts(self) -> list[dict[str, Any]]:
        with self._lock:
            return [a.to_dict() for a in self._alerts.values()]

    def evaluate_alerts(self) -> list[dict[str, Any]]:
        """Evaluate active ALRT rules against live quotes & headlines -> route via T0-T3 Inbox."""
        fired: list[dict[str, Any]] = []
        recent_news = self.news_wire.query(limit=20)
        with self._lock:
            for alrt in self._alerts.values():
                if not alrt.active:
                    continue
                triggered = False
                detail = ""
                if alrt.condition == "NEWS_KEYWORD" and alrt.keyword:
                    kw = alrt.keyword.lower()
                    for h in recent_news:
                        if kw in str(h["title"]).lower():
                            triggered = True
                            detail = f"News keyword '{alrt.keyword}' matched: {h['title']}"
                            break
                else:
                    q = self.market_hub.get_quote(alrt.symbol)
                    if q is not None:
                        if alrt.condition == "PRICE_ABOVE" and q.price >= alrt.threshold:
                            triggered = True
                            detail = f"{q.symbol} reached {q.price} (>= {alrt.threshold})"
                        elif alrt.condition == "PRICE_BELOW" and q.price <= alrt.threshold:
                            triggered = True
                            detail = f"{q.symbol} dropped to {q.price} (<= {alrt.threshold})"
                        elif alrt.condition == "PCT_CHANGE_ABOVE" and q.change_pct >= alrt.threshold:
                            triggered = True
                            detail = f"{q.symbol} surged {q.change_pct:+.2f}% (>= {alrt.threshold}%)"
                        elif alrt.condition == "PCT_CHANGE_BELOW" and q.change_pct <= alrt.threshold:
                            triggered = True
                            detail = f"{q.symbol} fell {q.change_pct:+.2f}% (<= {alrt.threshold}%)"

                if triggered:
                    alrt.triggered_count += 1
                    alrt.last_triggered_at = utc_now_iso()
                    alrt.active = False  # One-shot latch to prevent alert spam
                    self.supervisor.exception_router.route(
                        tier=alrt.tier,
                        code="TERMINAL_ALERT",
                        subject=alrt.symbol,
                        title=f"ALRT Triggered: {alrt.symbol}",
                        detail=f"{detail} {alrt.note}".strip(),
                    )
                    fired.append({"alert": alrt.to_dict(), "detail": detail})
        return fired

    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "watchlists": {k: list(v) for k, v in self._watchlists.items()},
                "alerts": [a.to_dict() for a in self._alerts.values()],
            }

    def load_state(self, raw: Any) -> None:
        if not isinstance(raw, dict):
            return
        with self._lock:
            w = raw.get("watchlists")
            if isinstance(w, dict) and w:
                self._watchlists = {
                    str(k): [str(s).upper() for s in v]
                    for k, v in w.items()
                    if isinstance(v, list)
                }
            a = raw.get("alerts")
            if isinstance(a, list):
                self._alerts = {
                    it.alert_id: it
                    for it in (TerminalAlert.from_dict(x) for x in a if isinstance(x, dict))
                }

    # ------------------------------------------------------------------ Security Tearsheet (DES / GP / FA)
    def security_tearsheet(self, symbol: str) -> dict[str, Any]:
        """Unified Bloomberg DES + GP + FA + Live Bot Context profile for ANY ticker."""
        sym = symbol.upper().strip()
        q = self.market_hub.get_quote(sym)
        if q is None:
            raise KeyError(f"Security '{sym}' not found in Terminal Universe")

        bars = self.market_hub.get_historical_bars(sym, count=60)
        closes = [float(b["close"]) for b in bars]
        rsi_14 = _compute_rsi(closes, 14)
        sma_20 = _compute_sma(closes, 20)
        sma_50 = _compute_sma(closes, 50)
        trend_bias = "BULLISH" if (q.price > sma_20 > sma_50) else ("BEARISH" if (q.price < sma_20 < sma_50) else "NEUTRAL")

        # Interconnect with Jervis Regime + FreqAI DI + Open Positions + Closed Trade History!
        reg_state = self.supervisor.regime_detector.get_symbol_states().get(sym)
        open_pos = [
            p.to_dict()
            for p in self.supervisor._all_open_positions()
            if p.canonical_symbol == sym
        ]
        hist_trades = self.supervisor.store.list_closed_trades(symbol=sym, limit=25)
        hist_net = sum(float(t["net_pnl"]) for t in hist_trades)
        hist_wins = sum(1 for t in hist_trades if float(t["net_pnl"]) > 0)
        ticker_news = self.news_wire.query(ticker=sym, limit=8)
        mem_hits = self.supervisor.search_memory(sym, limit=6)

        usdkes = self.market_hub.usdkes_rate()
        price_kes = q.price if q.currency == "KES" else round(q.price * usdkes, 2)
        price_usd = q.price if q.currency == "USD" else round(q.price / max(usdkes, 1e-6), 4)

        return {
            "quote": q.to_dict(),
            "dual_currency": {"price_usd": price_usd, "price_kes": price_kes, "usdkes": round(usdkes, 2)},
            "fundamentals": {
                "sector": q.sector,
                "market_cap_usd": q.market_cap_usd,
                "pe_ratio": q.pe_ratio,
                "dividend_yield_pct": q.dividend_yield_pct,
                "eps": q.eps,
                "exchange": (
                    "Nairobi Securities Exchange (NSE)"
                    if q.market is MarketSegment.NSE_KENYA
                    else q.market.value
                ),
            },
            "technicals": {
                "rsi_14": round(rsi_14, 1),
                "sma_20": round(sma_20, q.digits),
                "sma_50": round(sma_50, q.digits),
                "trend_bias": trend_bias,
                "regime": reg_state.to_dict() if reg_state is not None else None,
            },
            "bars": bars,
            "jervis_context": {
                "open_positions": open_pos,
                "closed_trades_count": len(hist_trades),
                "closed_win_rate": round((hist_wins / len(hist_trades)) * 100.0, 1) if hist_trades else 0.0,
                "closed_net_pnl_usd": round(hist_net, 2),
                "recent_memory_episodes": mem_hits,
            },
            "news": ticker_news,
            "generated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------ Screener (EQS / MOST)
    def screen_markets(
        self,
        *,
        market: str = "ALL",
        sector: str = "ALL",
        min_change_pct: float | None = None,
        max_change_pct: float | None = None,
        min_dividend_yield: float | None = None,
        max_pe: float | None = None,
        sort_by: str = "change_pct",
        descending: bool = True,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Cross-asset Bloomberg EQS screener across Forex, Crypto, NSE Kenya, Indices & Commodities."""
        seg: MarketSegment | None = None
        if market and market.upper() != "ALL":
            seg = MarketSegment(market.upper())
        quotes: list[MarketQuote] = self.market_hub.list_quotes(market=seg)
        sec_f = sector.strip().lower()
        results: list[dict[str, Any]] = []

        for q in quotes:
            if sec_f and sec_f != "all" and sec_f not in q.sector.lower():
                continue
            if min_change_pct is not None and q.change_pct < min_change_pct:
                continue
            if max_change_pct is not None and q.change_pct > max_change_pct:
                continue
            if min_dividend_yield is not None:
                if q.dividend_yield_pct is None or q.dividend_yield_pct < min_dividend_yield:
                    continue
            if max_pe is not None:
                if q.pe_ratio is None or q.pe_ratio > max_pe:
                    continue
            row = q.to_dict()
            reg = self.supervisor.regime_detector.get_symbol_states().get(q.symbol)
            row["regime"] = reg.regime.value if reg is not None else "—"
            results.append(row)

        key_map = {
            "change_pct": lambda r: float(r.get("change_pct") or 0.0),
            "volume": lambda r: float(r.get("volume") or 0.0),
            "market_cap_usd": lambda r: float(r.get("market_cap_usd") or 0.0),
            "dividend_yield_pct": lambda r: float(r.get("dividend_yield_pct") or 0.0),
            "pe_ratio": lambda r: float(r.get("pe_ratio") or 9999.0),
            "price": lambda r: float(r.get("price") or 0.0),
        }
        results.sort(key=key_map.get(sort_by, key_map["change_pct"]), reverse=descending)
        return {
            "count": len(results[:limit]),
            "total_matched": len(results),
            "results": results[:limit],
        }

    # ------------------------------------------------------------------ Command Router (<TICKER> <FUNC> <GO>)
    def execute_command(self, raw_command: str) -> dict[str, Any]:
        """Parse and execute Bloomberg-style commands (`SCOM DES`, `EURUSD GP`, `FXC`, `NSE`, `PORT`, `CORR`, `TOP`, `ECO`, `EQS`, `MOST`, `BOTS`)."""
        cleaned = " ".join(raw_command.strip().upper().split())
        if not cleaned:
            cleaned = "HOME"
        tokens = cleaned.split(" ")

        # Single-word non-security functions
        func_aliases: dict[str, str] = {
            "HOME": "HOME",
            "OBS": "HOME",
            "OBSERVATORY": "HOME",
            "WEI": "WEI",
            "FXC": "FXC",
            "FX": "FXC",
            "FOREX": "FXC",
            "CRYP": "CRYP",
            "CRYPTO": "CRYP",
            "NSE": "NSE",
            "KENYA": "NSE",
            "TOP": "TOP",
            "NEWS": "TOP",
            "ECO": "ECO",
            "CALENDAR": "ECO",
            "PORT": "PORT",
            "PORTFOLIO": "PORT",
            "CORR": "CORR",
            "EQS": "EQS",
            "SCREENER": "EQS",
            "MOST": "MOST",
            "ALRT": "ALRT",
            "ALERTS": "ALRT",
            "BOTS": "BOTS",
            "DASHBOARD": "BOTS",
            "RISK": "RISK",
            "MEMORY": "MEMORY",
            "MACRO": "MACRO",
            "CARRY": "MACRO",
            "WIRP": "MACRO",
            "CONTAGION": "CONTAGION",
            "MAC3": "CONTAGION",
            "SHOCK": "CONTAGION",
            "VOL": "VOL",
            "BVOL": "VOL",
            "CONES": "VOL",
            "HRP": "HRP",
            "MCTR": "HRP",
            "FACTORS": "HRP",
            "ALPHA": "ALPHA",
            "SIGNALS": "ALPHA",
            "SCAN": "ALPHA",
        }

        if len(tokens) == 1:
            t0 = tokens[0]
            if t0 in func_aliases:
                fn = func_aliases[t0]
                return self._dispatch_macro_function(cleaned, fn)
            # If user typed just a ticker (e.g. "SCOM" or "BTCUSDT"), default to DES tearsheet!
            if self.market_hub.get_quote(t0) is not None:
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": t0,
                    "function": "DES",
                    "title": f"{t0} — Security Tearsheet (DES / GP / FA)",
                    "payload": self.security_tearsheet(t0),
                    "timestamp": utc_now_iso(),
                }
            raise ValueError(f"Unknown Bloomberg command or ticker '{cleaned}'")

        # Two+ tokens: `<TICKER> <FUNC>` (or `<FUNC> <ARG>`)
        first, second = tokens[0], tokens[1]
        if self.market_hub.get_quote(first) is not None:
            fn = second if second in ("DES", "GP", "FA", "CN") else "DES"
            if fn == "CN":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "CN",
                    "title": f"{first} — Company / Asset News (CN)",
                    "payload": {"ticker": first, "news": self.news_wire.query(ticker=first, limit=20)},
                    "timestamp": utc_now_iso(),
                }
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": first,
                "function": fn,
                "title": f"{first} — {fn}",
                "payload": self.security_tearsheet(first),
                "timestamp": utc_now_iso(),
            }

        if first in ("TOP", "NEWS"):
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": None,
                "function": "TOP",
                "title": f"News Wire — {second}",
                "payload": {"headlines": self.news_wire.query(category=second, limit=25)},
                "timestamp": utc_now_iso(),
            }
        if first in ("EQS", "SCREENER"):
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": None,
                "function": "EQS",
                "title": f"Market Screener — {second}",
                "payload": self.screen_markets(market=second),
                "timestamp": utc_now_iso(),
            }
        if first in ("SHOCK", "CONTAGION", "MAC3"):
            shock_id = second
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": None,
                "function": "CONTAGION",
                "title": f"MAC3 / SPLC Contagion Shock — {shock_id}",
                "payload": self.deep_intel.simulate_contagion_shock(
                    shock_id=shock_id,
                    open_positions=self.supervisor._all_open_positions(),
                    holdings=self.port_engine.list_holdings(),
                ),
                "timestamp": utc_now_iso(),
            }
        if first == "MEMORY":
            q = " ".join(tokens[1:])
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": None,
                "function": "MEMORY",
                "title": f"Hermes FTS5 Memory Recall — '{q}'",
                "payload": {"episodes": self.supervisor.search_memory(q, limit=20)},
                "timestamp": utc_now_iso(),
            }
        raise ValueError(f"Unrecognized Bloomberg command '{cleaned}'")

    def _dispatch_macro_function(self, raw: str, fn: str) -> dict[str, Any]:
        ov = self.market_hub.market_overview_snapshot()
        if fn == "HOME":
            payload: Any = self.observatory_home_snapshot()
            title = "Observatory — Bloomberg Multi-Market Home"
        elif fn == "FXC":
            payload = ov["forex"]
            title = "FXC — Global & East Africa Forex Cross Matrix"
        elif fn == "CRYP":
            payload = ov["crypto"]
            title = "CRYP — 24/7 Crypto Market Monitor"
        elif fn == "NSE":
            payload = ov["nse_kenya"]
            title = "NSE — Nairobi Securities Exchange (Kenya) & CBK Macro"
        elif fn == "WEI":
            payload = {
                "global_indices": ov["global_indices"],
                "nse_indices": ov["nse_kenya"]["indices"],
                "commodities": ov["commodities"],
                "rates": ov["rates"],
            }
            title = "WEI — World Equity Indices, Commodities & Sovereign Rates"
        elif fn == "TOP":
            payload = {"headlines": self.news_wire.query(limit=30)}
            title = "TOP — Global & Kenyan Financial News Wire"
        elif fn == "ECO":
            payload = self.supervisor._last_news.to_dict()
            title = "ECO — Macroeconomic Calendar & News Blackout Engine"
        elif fn == "PORT":
            payload = self.port_engine.evaluate_portfolio(
                trading_account=self.supervisor._last_account,
                open_positions=self.supervisor._all_open_positions(),
                closed_trades=self.supervisor.store.list_closed_trades(limit=500),
            )
            title = "PORT — Multi-Asset Portfolio Risk, VaR & Attribution (USD & KES)"
        elif fn == "CORR":
            payload = self.port_engine.compute_correlation_matrix()
            title = "CORR — Cross-Asset Return Correlation Matrix"
        elif fn == "EQS":
            payload = self.screen_markets(market="ALL")
            title = "EQS — Multi-Asset Market Screener"
        elif fn == "MOST":
            payload = self.screen_markets(market="ALL", sort_by="change_pct", limit=20)
            title = "MOST — Top Movers Across Forex, Crypto & NSE Kenya"
        elif fn == "ALRT":
            payload = {"alerts": self.list_alerts(), "watchlists": self.list_watchlists()}
            title = "ALRT — Watchlists & Exception-Routed Market Alerts"
        elif fn == "BOTS":
            st = self.supervisor.get_dashboard_state()
            payload = {
                "fleet": st["fleet"],
                "positions": st["positions"],
                "autopilot": st["autopilot"],
            }
            title = "BOTS — Autonomous Trading Fleet Status"
        elif fn == "RISK":
            st = self.supervisor.get_dashboard_state()
            payload = {"health": st["health"], "policy": st["policy"], "accounts": st["accounts"]}
            title = "RISK — Constitutional Portfolio Risk Governor"
        elif fn == "MACRO":
            payload = self.deep_intel.compute_macro_and_carry()
            title = "MACRO / WIRP — Sovereign Yield Curves, Risk Regime & FX Carry Matrix"
        elif fn == "CONTAGION":
            payload = self.deep_intel.simulate_contagion_shock(
                shock_id="US_CPI_HOT",
                open_positions=self.supervisor._all_open_positions(),
                holdings=self.port_engine.list_holdings(),
            )
            title = "MAC3 / SPLC — Cross-Asset Macro Contagion & Portfolio Impact Graph"
        elif fn == "VOL":
            payload = {"volatility_cones": self.deep_intel.compute_volatility_cones()}
            title = "BVOL / HVG — Garman-Klass Realized Volatility Cones & Squeezes"
        elif fn == "HRP":
            payload = self.deep_intel.compute_hrp_and_mctr()
            title = "HRP / MCTR — Hierarchical Risk Parity & Marginal Risk Contributions"
        elif fn == "ALPHA":
            payload = self.deep_intel.scan_institutional_signals()
            title = "ALPHA — Institutional Cross-Asset Signals, Vol Cones, Carry & NLP Pulse"
        else:
            payload = {"episodes": self.supervisor.search_memory("", limit=25)}
            title = "MEMORY — Hermes FTS5 Episodic Market Memory"

        return {
            "ok": True,
            "raw_command": raw,
            "ticker": None,
            "function": fn,
            "title": title,
            "payload": payload,
            "timestamp": utc_now_iso(),
        }

    # ------------------------------------------------------------------ Observatory Bloomberg Home Snapshot
    def observatory_home_snapshot(self) -> dict[str, Any]:
        """Executive Bloomberg Home Page summary: Bot Performance + FX + Crypto + NSE Kenya + News + PORT."""
        ov = self.market_hub.market_overview_snapshot()
        acct = self.supervisor._last_account
        open_pos = self.supervisor._all_open_positions()
        closed = self.supervisor.store.list_closed_trades(limit=300)
        port = self.port_engine.evaluate_portfolio(
            trading_account=acct,
            open_positions=open_pos,
            closed_trades=closed,
        )

        # Compact bot performance summary + mini sparkline series for the Observatory Home
        ordered = sorted(closed, key=lambda t: str(t.get("close_time", "")))
        cum = 0.0
        sparkline: list[dict[str, Any]] = []
        wins = 0
        for idx, t in enumerate(ordered[-40:], start=1):
            pnl = float(t.get("net_pnl", 0.0))
            if pnl > 1e-2:
                wins += 1
            cum += pnl
            sparkline.append({"i": idx, "cum_pnl": round(cum, 2), "date": str(t.get("close_time", ""))[:10]})

        total_closed = len(closed)
        total_wins = sum(1 for t in closed if float(t.get("net_pnl", 0.0)) > 1e-2)
        total_net = sum(float(t.get("net_pnl", 0.0)) for t in closed)

        def _chart_pack(sym: str) -> dict[str, Any]:
            q = self.market_hub.get_quote(sym)
            bars = self.market_hub.get_historical_bars(sym, count=60)
            return {
                "symbol": sym,
                "quote": q.to_dict() if q is not None else None,
                "bars": bars,
            }

        return {
            "bots_summary": {
                "system_mode": self.supervisor.kill_switch.mode.value,
                "autopilot_enabled": self.supervisor.autopilot.config.enabled,
                "equity_usd": round(acct.equity, 2),
                "floating_pnl_usd": round(acct.floating_pnl, 2),
                "daily_pnl_usd": round(acct.daily_total_pnl, 2),
                "open_positions_count": len(open_pos),
                "closed_trades_count": total_closed,
                "closed_win_rate": round((total_wins / total_closed) * 100.0, 1) if total_closed else 0.0,
                "closed_net_pnl_usd": round(total_net, 2),
                "active_bots": sum(1 for b in self.supervisor.bots.values() if b.enabled),
                "total_bots": len(self.supervisor.bots),
                "portfolio_regime": self.supervisor._last_portfolio_regime.value,
                "open_exceptions": self.supervisor.exception_router.summary()["open_total"],
                "sparkline": sparkline,
            },
            "markets": ov,
            "market_charts": {
                "forex": _chart_pack("EURUSD"),
                "crypto": _chart_pack("BTCUSDT"),
                "stocks": _chart_pack("NAS100"),
                "nse": _chart_pack("SCOM"),
            },
            "deep_intelligence": self.deep_intel.scan_institutional_signals(),
            "portfolio_summary": port["summary"],
            "portfolio_risk": port["risk_metrics"],
            "market_allocation": port["market_allocation"],
            "top_news": self.news_wire.query(limit=10),
            "upcoming_events": self.supervisor._last_news.to_dict().get("upcoming_events", [])[:8],
            "watchlists": self.list_watchlists(),
            "alerts_active": sum(1 for a in self.list_alerts() if a["active"]),
            "updated_at": utc_now_iso(),
        }
