"""Bloomberg Terminal Functions Engine: Command Router (<TICKER> <FUNC> <GO>),
Security Tearsheet (DES/GP/FA), Multi-Asset Screener (EQS/MOST), and Watchlists/Alerts (ALRT).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from ..domain.models import utc_now_iso
from .alt_data import (
    AlternativeDataEngine,
    FxMyQuotesEngine,
    RegionalWeiAndExtendedHoursEngine,
    WeightedImapTreemapEngine,
    WorldEventsFuturetestEngine,
)
from .analytics_port import PortfolioAnalyticsEngine
from .askb import AskBCopilotEngine
from .bloomberg_pro import BloombergProEngine
from .bloomberg_suite import BloombergTerminalSuite
from .bquant import BQuantLabEngine
from .charts_studio import ChartStudioEngine
from .deep_engines import BloombergDeepIntelligence
from .emsx import EmsxExecutionDesk
from .gloom_engines import GloomberbAnalyticsEngine
from .intelligence_bi import TerminalIntelligenceEngine
from .kenya_portfolio import KenyaPortfolioTrackerEngine
from .kenya_stocks import KenyaStocksResearchEngine
from .market_hub import MarketDataHub, compute_chart_studies, world_market_clocks
from .models import MarketQuote, MarketSegment, TerminalAlert
from .news_wire import TerminalNewsWire
from .order_flow import OrderFlowDeskEngine
from .prediction_markets import PredictionMarketsFeed
from .pro_indicators import compute_lrl_ifvg
from .quant_mind import QuantMindKnowledgeEngine
from .quant_stack import QuantStackEngine, price_bond_yas, price_option_ovme
from .rms import ResearchManagementStore
from .tearsheet_lab import (
    MonteCarloForecastAndReplayEngine,
    QfLibTearsheetEngine,
    StrategyFactorLabEngine,
    ZScoreKellyEngine,
)
from .trading_desks import (
    AiAgentLensEngine,
    HedgeFundDebateDesk,
    JaneStreetMarketMakerEngine,
    SmartMoneyConceptsEngine,
)
from .warehouse import ParquetMarketWarehouse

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
        warehouse: ParquetMarketWarehouse | None = None,
        bquant: BQuantLabEngine | None = None,
        bi_engine: TerminalIntelligenceEngine | None = None,
        rms: ResearchManagementStore | None = None,
        askb: AskBCopilotEngine | None = None,
        chart_studio: ChartStudioEngine | None = None,
        quant_stack: QuantStackEngine | None = None,
        emsx: EmsxExecutionDesk | None = None,
        gloom: GloomberbAnalyticsEngine | None = None,
    ) -> None:
        self.supervisor = supervisor
        self.market_hub = market_hub
        self.news_wire = news_wire
        self.port_engine = port_engine
        self.deep_intel = deep_intel or BloombergDeepIntelligence(
            market_hub=market_hub, news_wire=news_wire
        )
        self.warehouse = warehouse or market_hub.warehouse or ParquetMarketWarehouse(
            supervisor.config.data_dir / "warehouse"
        )
        self.bquant = bquant or BQuantLabEngine(market_hub=market_hub)
        self.bi_engine = bi_engine or TerminalIntelligenceEngine(
            market_hub=market_hub, news_wire=news_wire
        )
        self.rms = rms or ResearchManagementStore(
            supervisor.config.db_path, market_hub=market_hub
        )
        self.askb = askb or AskBCopilotEngine(supervisor=supervisor)
        self.chart_studio = chart_studio or ChartStudioEngine(
            supervisor.config.db_path, market_hub=market_hub, news_wire=news_wire
        )
        self.quant_stack = quant_stack or QuantStackEngine(
            market_hub=market_hub, db_path=supervisor.config.db_path
        )
        self.emsx = emsx or EmsxExecutionDesk(supervisor=supervisor)
        self.gloom = gloom or GloomberbAnalyticsEngine(
            market_hub=market_hub,
            news_wire=news_wire,
            rms=self.rms,
        )
        self.predictions = PredictionMarketsFeed(allow_network=market_hub.allow_network)
        self.bloomberg_pro = BloombergProEngine(market_hub=market_hub)
        self.suite = BloombergTerminalSuite(market_hub=market_hub, news_wire=news_wire)
        # Terminal v3 Institutional Desks & Quant Engines
        self.alt_data = AlternativeDataEngine(market_hub=market_hub)
        self.fx_myq = FxMyQuotesEngine(market_hub=market_hub)
        self.imap_tree = WeightedImapTreemapEngine(market_hub=market_hub, news_wire=news_wire)
        self.regional_wei = RegionalWeiAndExtendedHoursEngine(market_hub=market_hub)
        self.world_events = WorldEventsFuturetestEngine(market_hub=market_hub)
        self.hf_debate = HedgeFundDebateDesk(market_hub=market_hub, news_wire=news_wire, rms=self.rms)
        self.smc_engine = SmartMoneyConceptsEngine(market_hub=market_hub)
        self.ai_lens = AiAgentLensEngine(market_hub=market_hub, db_path=supervisor.config.db_path)
        self.market_maker = JaneStreetMarketMakerEngine(market_hub=market_hub)
        self.order_flow = OrderFlowDeskEngine(market_hub=market_hub)
        self.qflib = QfLibTearsheetEngine(market_hub=market_hub)
        self.mc_replay = MonteCarloForecastAndReplayEngine(market_hub=market_hub)
        self.factor_lab = StrategyFactorLabEngine(market_hub=market_hub)
        self.zbot = ZScoreKellyEngine(market_hub=market_hub)
        self.quant_mind = QuantMindKnowledgeEngine(
            db_path=supervisor.config.db_path,
            news_wire=news_wire,
            rms=self.rms,
            allow_network=market_hub.allow_network,
        )
        self.kenya_stocks = KenyaStocksResearchEngine(
            market_hub=market_hub,
            allow_network=market_hub.allow_network,
            db_path=supervisor.config.db_path,
        )
        self.kenya_portfolio = KenyaPortfolioTrackerEngine(
            db_path=supervisor.config.db_path,
            market_hub=market_hub,
            kenya_stocks=self.kenya_stocks,
        )
        self._lock = threading.RLock()
        self._deep_intel_cache: tuple[float, dict[str, Any]] | None = None
        self._watchlists: dict[str, list[str]] = {
            "Kenya NSE Blue Chips": ["NASI", "SCOM", "EQTY", "KCB", "EABL", "COOP", "SCBK", "ABSA", "NCBA", "KEGN"],
            "Core Macro & FX": ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "NAS100", "USDKES"],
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
            "studies": compute_chart_studies(bars, digits=q.digits),
            "rms_notes": self.rms.list_notes(ticker=sym, limit=6),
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
            "AUTO": "AUTO",
            "AUTOPILOT": "AUTO",
            "COMP": "COMP",
            "ALPHA": "ALPHA",
            "SIGNALS": "ALPHA",
            "SCAN": "ALPHA",
            "BI": "BI",
            "RESEARCH": "BI",
            "BECO": "BECO",
            "WB": "BECO",
            "CURVES": "BECO",
            "INDX": "INDX",
            "BNEF": "INDX",
            "INDICES": "INDX",
            "IMAP": "IMAP",
            "HEATMAP": "IMAP",
            "BQNT": "BQNT",
            "BQUANT": "BQNT",
            "GARCH": "BQNT",
            "BQL": "BQL",
            "RMS": "RMS",
            "NOTE": "RMS",
            "NOTES": "RMS",
            "TREN": "TREN",
            "ASKB": "ASKB",
            "ASK": "ASKB",
            "G": "G",
            "G1": "G1",
            "G2": "G2",
            "G3": "G3",
            "GIP": "GIP",
            "CHARTS": "G",
            "MAPS": "MAPS",
            "MAP": "MAPS",
            "BMAP": "MAPS",
            "BMAPV": "MAPS",
            "SHIP": "MAPS",
            "SHIPS": "MAPS",
            "TNKS": "MAPS",
            "TANKERS": "MAPS",
            "VESSEL": "MAPS",
            "VESSELS": "MAPS",
            "OILMAP": "MAPS",
            "OPT": "OPT",
            "OPTIMIZE": "OPT",
            "ML": "ML",
            "FORECAST": "ML",
            "OVME": "OVME",
            "OPTIONS": "OVME",
            "YAS": "YAS",
            "BONDS": "YAS",
            "LEDGER": "LEDGER",
            "MLFLOW": "LEDGER",
            "EMSX": "EMSX",
            "ORDER": "EMSX",
            "POLY": "POLY",
            "PREDICT": "POLY",
            "WAREHOUSE": "WAREHOUSE",
            "DUCKDB": "WAREHOUSE",
            "WORKBENCH": "WORKBENCH",
            "GRID": "WORKBENCH",
            "LAY": "WORKBENCH",
            "LAYOUT": "WORKBENCH",
            "SECP": "SECP",
            "SECTORS": "SECP",
            "THEMES": "SECP",
            "ANR": "ANR",
            "ANALYSTS": "ANR",
            "OMON": "OMON",
            "CHAIN": "OMON",
            "RV": "RV",
            "PEERS": "RV",
            "ERN": "ERN",
            "CATL": "ERN",
            "DIVIDENDS": "ERN",
            "FIL": "FIL",
            "DISC": "FIL",
            "FILINGS": "FIL",
            "FG": "FG",
            "FEAR": "FG",
            "SENTIMENT": "FG",
            "MMF": "MMF",
            "AUCT": "MMF",
            "TBILLS": "MMF",
            "RRG": "RRG",
            "ROTATION": "RRG",
            "KELLY": "KELLY",
            "SIZER": "KELLY",
            "RDCF": "RDCF",
            "DCF": "RDCF",
            "FNG": "FG",
            "FI": "FI",
            "SOVR": "FI",
            "CDS": "FI",
            "CDX": "FI",
            "CRD": "FI",
            "CHOKE": "CHOKE",
            "FUT": "CHOKE",
            "HDS": "HDS",
            "SPLC": "HDS",
            "EXPO": "HDS",
            "SEAS": "HDS",
            "DOCS": "DOCS",
            "HELP": "DOCS",
            "WL": "ALRT",
            "HM": "IMAP",
            "PF": "PORT",
            "BT": "BQNT",
            "CBR": "BECO",
            "GC": "BECO",
            # Terminal v3 Institutional Desks & Wall Street Commands
            "ALTD": "ALTD",
            "MYQ": "MYQ",
            "SWAPS": "MYQ",
            "EXT": "EXT",
            "EVENTS": "EVENTS",
            "FUTURETEST": "EVENTS",
            "DEBATE": "DEBATE",
            "DESK": "DEBATE",
            "DESKS": "DESKS",
            "SMC": "SMC",
            "WAVES": "SMC",
            "HOLOGRAM": "SMC",
            "LENS": "LENS",
            "MM": "MM",
            "JANESTREET": "MM",
            "FAN": "FAN",
            "SIM": "FAN",
            "KRONOS": "FAN",
            "SWEEP": "SWEEP",
            "LIEDETECTOR": "SWEEP",
            "FLOW": "FLOW",
            "BOOKMAP": "FLOW",
            "TEAR": "TEAR",
            "QFLIB": "TEAR",
            "FACTORS": "FACTORS",
            "RDAGENT": "FACTORS",
            "ZBOT": "ZBOT",
            "QMIND": "QMIND",
            "QUANTMIND": "QMIND",
            # Quant OS & Isolated Bots Lab Commands
            "BOTSLAB": "BOTSLAB",
            "LAB": "BOTSLAB",
            "PMBOT": "PMBOT",
            "POLYBOT": "PMBOT",
            "WHALES": "PMBOT",
            "MEME": "MEME",
            "MEMEBOT": "MEME",
            "PUMP": "PUMP",
            "PUMPSTREAM": "PUMP",
            "MAJORS": "MAJORS",
            "CRYPTOBOT": "MAJORS",
            "FUNDARB": "MAJORS",
            "DEPLOY": "DEPLOY",
            "BLUEPRINT": "DEPLOY",
            "CONNECT": "CONNECT",
            "PAIR": "CONNECT",
            "MOBILE": "CONNECT",
            "COT": "COT",
            "VIXC": "VIXC",
            "VRP": "VIXC",
            "FUND": "FUND",
            "FUNDING": "FUND",
            "13F": "13F",
            "WALL": "WALL",
            "MORN": "MORN",
            "MORNING": "MORN",
            "VELA": "VELA",
            # Bloomberg Pro Suite v4 (Hyperliquid Terminal, OpenTape, Options Vol, Trading Pit, VCP, Prop, LRL, Kronos Cone)
            "MON": "MON",
            "MONITOR": "MON",
            "BOOK": "BOOK",
            "BIG": "BIG",
            "VAP": "VAP",
            "HVT": "HVT",
            "BETA": "BETA",
            "SEAG": "SEAG",
            "CALC": "CALC",
            "OVOL": "OVOL",
            "VOLSURF": "OVOL",
            "OPENTAPE": "OPENTAPE",
            "TAPE": "OPENTAPE",
            "PIT": "PIT",
            "STERLING": "PIT",
            "PROP": "PROP",
            "VCP": "VCP",
            "LRL": "LRL",
            "IFVG": "LRL",
            "CONE": "CONE",
            "KRONOS": "CONE",
            "ANALOG": "ANALOG",
            "PLAYBOOK": "PLAYBOOK",
            "ORB": "PLAYBOOK",
            "PINE": "PINE",
            "SCAN6": "PINE",
            "PINETS": "PINE",
            "AUTOPSY": "AUTOPSY",
            "KILLSW": "KILLSW",
            "KSTOCK": "KSTOCK",
            "KENYA": "KSTOCK",
            "KVAL": "KVAL",
            "KPROJ": "KPROJ",
            "KCOMP": "KCOMP",
            "KNEWS": "KNEWS",
            "KPORT": "KPORT",
            "KDISC": "KDISC",
            "KIDEAS": "KDISC",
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
                    "title": f"{t0} — Security Tearsheet",
                    "payload": self.security_tearsheet(t0),
                    "timestamp": utc_now_iso(),
                }
            raise ValueError(f"Unknown Bloomberg command or ticker '{cleaned}'")

        # Two+ tokens: `<TICKER> <FUNC>` (or `<FUNC> <ARG>`)
        first, second = tokens[0], tokens[1]
        if first == "LAYOUT":
            layout_map = {
                "1": "research",
                "2": "kenya_nse",
                "3": "macro",
                "4": "monitor",
                "5": "wallst",
                "6": "hyperliquid",
                "7": "trading_pit",
            }
            preset = layout_map.get(second, second.lower())
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": None,
                "function": "LAYOUT",
                "title": f"Workbench Layout — {preset.upper()}",
                "payload": {"view": "workbench", "preset": preset},
                "timestamp": utc_now_iso(),
            }
        if first == "MON":
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": None,
                "function": "MON",
                "title": f"Bloomberg Market Monitor — {second}",
                "payload": self.suite.build_perp_monitor(sector=second),
                "timestamp": utc_now_iso(),
            }
        if first == "VCP":
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": None,
                "function": "VCP",
                "title": f"Weekly VCP & Base-Breakout Scanner — {second}",
                "payload": self.suite.scan_vcp_weekly_bases(scope=second),
                "timestamp": utc_now_iso(),
            }
        if first == "BQL":
            bql_q = raw_command.strip()[3:].strip()
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": None,
                "function": "BQL",
                "title": "BQuant Declarative Query (BQL)",
                "payload": self.bquant.execute_bql(bql_q),
                "timestamp": utc_now_iso(),
            }
        if first in ("ASKB", "ASK"):
            ask_q = raw_command.strip()[len(first) :].strip()
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": None,
                "function": "ASKB",
                "title": "ASKB Terminal Copilot",
                "payload": self.askb.ask(ask_q),
                "timestamp": utc_now_iso(),
            }
        if first in ("BMAP", "MAPS", "MAP", "SHIP", "TNKS"):
            return self._dispatch_macro_function(cleaned, "MAPS")
        if first in ("MYQ", "SWAPS") and self.market_hub.get_quote(second) is not None:
            return {
                "ok": True,
                "raw_command": cleaned,
                "ticker": second,
                "function": "MYQ",
                "title": f"{second} — Multi-Dealer FX Quotes & Swaps",
                "payload": self.fx_myq.build_myq_board(pair=second),
                "timestamp": utc_now_iso(),
            }
        if self.market_hub.get_quote(first) is not None:
            fn = (
                second
                if second
                in (
                    "DES",
                    "GP",
                    "FA",
                    "CN",
                    "G",
                    "G1",
                    "G2",
                    "G3",
                    "GIP",
                    "COMP",
                    "ML",
                    "DEPTH",
                    "ANR",
                    "OMON",
                    "RV",
                    "ERN",
                    "CATL",
                    "FIL",
                    "DISC",
                    "RDCF",
                    "HDS",
                    "SPLC",
                    "EXPO",
                    "SEAS",
                    "ALTD",
                    "MYQ",
                    "DEBATE",
                    "SMC",
                    "LENS",
                    "MM",
                    "FAN",
                    "SIM",
                    "SWEEP",
                    "FLOW",
                    "TEAR",
                    "FACTORS",
                    "BOOK",
                    "BIG",
                    "VAP",
                    "HVT",
                    "BETA",
                    "SEAG",
                    "CALC",
                    "OVOL",
                    "VOLSURF",
                    "LRL",
                    "IFVG",
                    "CONE",
                    "KRONOS",
                    "ANALOG",
                )
                else "DES"
            )
            if fn in ("BOOK", "BIG"):
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": fn,
                    "title": f"{first} — L2 Order Book & Large Trade Tape ({fn})",
                    "payload": self.suite.build_orderbook_and_tape(first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "VAP":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "VAP",
                    "title": f"{first} — 7-Day Volume-at-Price Profile (VAP)",
                    "payload": self.suite.build_volume_at_price(first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "HVT":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "HVT",
                    "title": f"{first} — Historical Volatility Cones (HVT)",
                    "payload": self.suite.build_historical_vol_cones(first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "BETA":
                bench = tokens[2] if len(tokens) > 2 else "BTCUSDT"
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "BETA",
                    "title": f"{first} vs {bench} — Beta, Sortino & Calmar (BETA)",
                    "payload": self.suite.build_beta_analysis(first, benchmark=bench),
                    "timestamp": utc_now_iso(),
                }
            if fn == "SEAG":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "SEAG",
                    "title": f"{first} — Calendar-Month Seasonality (SEAG)",
                    "payload": self.suite.build_calendar_seasonality(first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "CALC":
                eq = max(1_000.0, float(self.supervisor._last_account.equity))
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "CALC",
                    "title": f"{first} — Position, Borrow & Breakeven Calculator (CALC)",
                    "payload": self.suite.compute_position_calculator(symbol=first, equity_usd=eq),
                    "timestamp": utc_now_iso(),
                }
            if fn in ("OVOL", "VOLSURF"):
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "OVOL",
                    "title": f"{first} — Options Vol, Forward Vol & BSM Theo Desk (OVOL)",
                    "payload": self.suite.build_options_vol_desk(first),
                    "timestamp": utc_now_iso(),
                }
            if fn in ("LRL", "IFVG"):
                bars = self.market_hub.get_historical_bars(first, count=120, timeframe="M15")
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "LRL",
                    "title": f"{first} — Low Resistance Liquidity + iFVG 1:1 Dashboard (LRL)",
                    "payload": compute_lrl_ifvg(bars, symbol=first),
                    "timestamp": utc_now_iso(),
                }
            if fn in ("CONE", "KRONOS"):
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "CONE",
                    "title": f"{first} — Kronos 100-Path Probabilistic Cone & Bracket EV (CONE)",
                    "payload": self.suite.run_kronos_cone(first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "ANALOG":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "ANALOG",
                    "title": f"{first} — OpenTape 6D k-NN Analog Outlook & 6 Spot Rules (ANALOG)",
                    "payload": self.suite.run_analog_outlook(first),
                    "timestamp": utc_now_iso(),
                }
            if fn in ("PINE", "PINETS", "SCAN6"):
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "PINE",
                    "title": f"{first} — Closed-Candle 5-Factor Confluence & PineTS JSON Packet (PINE)",
                    "payload": self.suite.scan_six_pair_confluence(symbol=first, timeframe="M15"),
                    "timestamp": utc_now_iso(),
                }
            if fn == "KVAL":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "KVAL",
                    "title": f"{first} — Kenyan Stocks 1000x Deep Dive & Fair Value (KVAL)",
                    "payload": self.kenya_stocks.get_company_analysis(first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "KPROJ":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "KPROJ",
                    "title": f"{first} — Kenyan Stocks 5Y Bear/Base/Bull Fair Value Predictor (KPROJ)",
                    "payload": self.kenya_stocks.run_projection(symbol=first, horizon_years=5.0),
                    "timestamp": utc_now_iso(),
                }
            if fn == "KNEWS":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "KNEWS",
                    "title": f"{first} — Kenyan Company News, Earnings & Dividend Announcements (KNEWS)",
                    "payload": self.kenya_stocks.get_company_news(first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "ALTD":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "ALTD",
                    "title": f"{first} — Alternative Data (ALTD)",
                    "payload": self.alt_data.get_altd_chart(symbol=first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "MYQ":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "MYQ",
                    "title": f"{first} — FX Swaps & Multi-Dealer Quotes (MYQ)",
                    "payload": self.fx_myq.build_myq_board(pair=first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "DEBATE":
                eq = max(1_000.0, float(self.supervisor._last_account.equity))
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "DEBATE",
                    "title": f"{first} — Multi-Agent Hedge Fund Debate (DEBATE)",
                    "payload": self.hf_debate.run_debate(symbol=first, equity_usd=eq),
                    "timestamp": utc_now_iso(),
                }
            if fn == "SMC":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "SMC",
                    "title": f"{first} — SMC Waves, Liquidity Map & Hologram (SMC)",
                    "payload": self.smc_engine.analyze(symbol=first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "LENS":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "LENS",
                    "title": f"{first} — AI Agent Lens Candle Packet (LENS)",
                    "payload": self.ai_lens.build_packet(symbol=first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "MM":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "MM",
                    "title": f"{first} — Jane Street Market Maker & Vol Surface (MM)",
                    "payload": self.market_maker.simulate(symbol=first),
                    "timestamp": utc_now_iso(),
                }
            if fn in ("FAN", "SIM"):
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "FAN",
                    "title": f"{first} — 1,000-Path Forecast Fan & Pre-Trade Replay (FAN)",
                    "payload": self.mc_replay.forecast_and_replay(symbol=first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "SWEEP":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "SWEEP",
                    "title": f"{first} — 10,000-Path Lie Detector & Fragility Sweep (SWEEP)",
                    "payload": self.mc_replay.run_lie_detector_and_sweep(symbol=first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "FLOW":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "FLOW",
                    "title": f"{first} — Institutional Order Flow & Wall Spoof Monitor (FLOW)",
                    "payload": self.order_flow.get_order_flow(symbol=first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "TEAR":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "TEAR",
                    "title": f"{first} — QF-Lib Institutional Tearsheet (TEAR)",
                    "payload": self.qflib.build_tearsheet(closed_trades=[], strategy_symbol=first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "FACTORS":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "FACTORS",
                    "title": f"{first} — 6-Category Walk-Forward Factor Lab (FACTORS)",
                    "payload": self.factor_lab.run_factor_lab(symbol=first),
                    "timestamp": utc_now_iso(),
                }
            if fn in ("ANR", "OMON", "RV", "ERN", "CATL", "FIL", "DISC", "RDCF", "HDS", "SPLC", "EXPO", "SEAS"):
                norm_fn = "ERN" if fn == "CATL" else ("FIL" if fn == "DISC" else ("HDS" if fn in ("SPLC", "EXPO", "SEAS") else fn))
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": norm_fn,
                    "title": f"{first} — Research Pack ({norm_fn})",
                    "payload": self.gloom.build_security_research(first),
                    "timestamp": utc_now_iso(),
                }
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
            if fn == "ML":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "ML",
                    "title": f"{first} — Walk-Forward ML Forecast",
                    "payload": self.quant_stack.run_ml_forecast(symbol=first, timeframe="H1", log_experiment=False),
                    "timestamp": utc_now_iso(),
                }
            if fn == "DEPTH":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "DEPTH",
                    "title": f"{first} — Crypto Funding & Order-Book Depth",
                    "payload": self.quant_stack.fetch_crypto_microstructure(first),
                    "timestamp": utc_now_iso(),
                }
            if fn == "FA":
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "FA",
                    "title": f"{first} — Equity Fundamentals (FA)",
                    "payload": {
                        **self.security_tearsheet(first),
                        "gloom_research": self.gloom.build_security_research(first),
                        "sec_fundamentals": self.quant_stack.fetch_sec_fundamentals(first),
                    },
                    "timestamp": utc_now_iso(),
                }
            if fn == "COMP":
                peers = [t for t in tokens[2:] if self.market_hub.get_quote(t) is not None]
                return {
                    "ok": True,
                    "raw_command": cleaned,
                    "ticker": first,
                    "function": "COMP",
                    "title": f"{first} — Multi-Instrument Comparison (COMP)",
                    "payload": self.compare_securities([first, *(peers or ["DXY", "XAUUSD", "NAS100"])]),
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
                "title": f"Macro Shock — {shock_id}",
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
                "title": f"Memory Recall — '{q}'",
                "payload": {"episodes": self.supervisor.search_memory(q, limit=20)},
                "timestamp": utc_now_iso(),
            }
        raise ValueError(f"Unrecognized Bloomberg command '{cleaned}'")

    def _dispatch_macro_function(self, raw: str, fn: str) -> dict[str, Any]:
        ov = self.market_hub.market_overview_snapshot()
        if fn == "HOME":
            payload: Any = self.observatory_home_snapshot()
            title = "Observatory — Multi-Market Overview"
        elif fn == "AUTO":
            st = self.supervisor.get_dashboard_state()
            payload = {"autopilot": st.get("autopilot", {}), "system": st.get("system", {}), "ops": st.get("ops", {})}
            title = "Autopilot, Risk Governor & Watchdog"
        elif fn == "COMP":
            payload = self.compare_securities(["EURUSD", "XAUUSD", "NAS100"])
            title = "Multi-Asset Normalized Comparison (COMP)"
        elif fn == "FXC":
            payload = ov["forex"]
            title = "Forex — Global & East Africa Cross Matrix"
        elif fn == "CRYP":
            payload = ov["crypto"]
            title = "Crypto Market Monitor"
        elif fn == "NSE":
            payload = ov["nse_kenya"]
            title = "Kenyan Stock Market (NSE) & CBK Macro"
        elif fn == "WEI":
            wei_board = self.gloom.build_world_indices_board()
            payload = {
                "groups": wei_board["groups"],
                "global_indices": ov["global_indices"],
                "nse_indices": ov["nse_kenya"]["indices"],
                "commodities": ov["commodities"],
                "rates": ov["rates"],
            }
            title = "World & African Indices (WEI)"
        elif fn == "WORKBENCH":
            payload = {
                "default_symbol": "SCOM",
                "security": self.gloom.build_security_research("SCOM"),
                "indices": self.gloom.build_world_indices_board(),
                "sectors": self.gloom.build_sector_theme_board(),
                "macro_desk": self.gloom.build_macro_desk_extras(),
            }
            title = "Multi-Pane Tiling Workbench (Kenya-First)"
        elif fn == "SECP":
            payload = self.gloom.build_sector_theme_board()
            title = "NSE Kenya Sector & Theme Performance (SECP)"
        elif fn in ("ANR", "OMON", "RV", "ERN", "FIL", "RDCF", "HDS"):
            payload = self.gloom.build_security_research("SCOM")
            title = f"SCOM:NSE — Security Research ({fn})"
        elif fn in ("FG", "MMF", "RRG", "KELLY"):
            payload = self.gloom.build_macro_desk_extras()
            title = f"Macro Desk Analytics ({fn})"
        elif fn in ("FI", "CHOKE"):
            payload = self.gloom.build_fixed_income_and_commodities()
            title = "Kenya & Africa Sovereign CDS, Credit & Chokepoints (FI / CHOKE)"
        elif fn == "DOCS":
            payload = {"functions": self.gloom.list_function_directory()}
            title = "Terminal Function Directory & Shortcuts (DOCS)"
        elif fn == "TOP":
            payload = {"headlines": self.news_wire.query(limit=30)}
            title = "Global & Kenyan Financial News"
        elif fn == "ECO":
            payload = self.supervisor._last_news.to_dict()
            title = "Economic Calendar"
        elif fn == "PORT":
            payload = self.port_engine.evaluate_portfolio(
                trading_account=self.supervisor._last_account,
                open_positions=self.supervisor._all_open_positions(),
                closed_trades=self.supervisor.store.list_closed_trades(limit=500),
            )
            title = "Portfolio Risk, VaR & Attribution (USD & KES)"
        elif fn == "CORR":
            payload = self.port_engine.compute_correlation_matrix()
            title = "Cross-Asset Return Correlation Matrix"
        elif fn == "EQS":
            payload = self.screen_markets(market="ALL")
            title = "Multi-Asset Screener"
        elif fn == "MOST":
            payload = self.build_market_movers(scope="NSE", tab="active")
            title = "Top Movers — NSE Kenya & Global Markets"
        elif fn == "POLY":
            payload = self.predictions.fetch_markets(force=False)
            title = "Prediction Markets — Live Macro & Crypto Odds (POLY)"
        elif fn == "ALRT":
            payload = {"alerts": self.list_alerts(), "watchlists": self.list_watchlists()}
            title = "Watchlists & Market Alerts"
        elif fn == "BOTS":
            st = self.supervisor.get_dashboard_state()
            payload = {
                "fleet": st["fleet"],
                "positions": st["positions"],
                "autopilot": st["autopilot"],
            }
            title = "Trading Fleet Status"
        elif fn == "RISK":
            st = self.supervisor.get_dashboard_state()
            payload = {"health": st["health"], "policy": st["policy"], "accounts": st["accounts"]}
            title = "Portfolio Risk Governor"
        elif fn == "MACRO":
            payload = self.deep_intel.compute_macro_and_carry()
            title = "Macro Regime, Yield Curves & FX Carry"
        elif fn == "CONTAGION":
            payload = self.deep_intel.simulate_contagion_shock(
                shock_id="US_CPI_HOT",
                open_positions=self.supervisor._all_open_positions(),
                holdings=self.port_engine.list_holdings(),
            )
            title = "Cross-Asset Macro Shock & Portfolio Impact"
        elif fn == "VOL":
            payload = {"volatility_cones": self.deep_intel.compute_volatility_cones()}
            title = "Realized Volatility & Squeeze Analysis"
        elif fn == "HRP":
            payload = self.deep_intel.compute_hrp_and_mctr()
            title = "Risk Parity Allocation (HRP / MCTR)"
        elif fn == "ALPHA":
            payload = self.deep_intel.scan_institutional_signals()
            title = "Cross-Asset Signals & Sentiment Pulse"
        elif fn == "BI":
            payload = self.bi_engine.bi_dashboard()
            title = "Intelligence Research Hub (BI)"
        elif fn == "BECO":
            payload = self.bi_engine.compute_economics_and_curves()
            title = "Economics, Central Bank NLP (WIRP) & Sovereign Yield Curves (WB)"
        elif fn == "INDX":
            payload = self.bi_engine.compute_thematic_indices()
            title = "Rules-Based Multi-Asset & Transition Indices (INDX)"
        elif fn == "IMAP":
            payload = self.market_hub.build_imap_heatgrid()
            title = "Intraday Multi-Asset Heat-Grid (IMAP)"
        elif fn == "BQNT":
            payload = {
                "garch": self.bquant.compute_garch_board(),
                "mac3": self.bquant.compute_mac3_factor_risk(),
                "warehouse": self.warehouse.status(),
            }
            title = "BQuant Quantitative Lab (GARCH / MAC3 / Parquet)"
        elif fn == "BQL":
            payload = self.bquant.execute_bql("")
            title = "BQuant Declarative Query (BQL)"
        elif fn == "RMS":
            payload = {"notes": self.rms.list_notes(limit=30)}
            title = "Research Management & Investment Theses (RMS / NOTE)"
        elif fn == "TREN":
            payload = self.news_wire.trending_analytics()
            title = "News Attention Velocity & NLP Trends (TREN)"
        elif fn == "ASKB":
            payload = self.askb.ask("", workflow_id="morning_daybreak")
            title = "ASKB Terminal Research Copilot"
        elif fn in ("G", "G1", "G2", "G3", "GIP"):
            payload = self.security_tearsheet("EURUSD")
            title = f"Pro Multi-Chart Workbench ({fn})"
        elif fn == "MAPS":
            payload = self.chart_studio.build_global_maps()
            title = "Global Macro & Policy Map (MAPS)"
        elif fn == "OPT":
            payload = self.quant_stack.optimize_portfolio(
                objective="MIN_CVAR", rms_notes=self.rms.list_notes(limit=20), log_experiment=False
            )
            title = "Constrained Portfolio Optimization (OPT · MIN_CVAR)"
        elif fn == "ML":
            payload = self.quant_stack.run_ml_forecast(symbol="EURUSD", timeframe="H1", log_experiment=False)
            title = "Walk-Forward ML Return Forecaster (EURUSD)"
        elif fn == "OVME":
            q_xau = self.market_hub.get_quote("XAUUSD")
            spot = q_xau.price if q_xau else 2645.0
            payload = price_option_ovme(spot=spot, strike=round(spot, 0), days_to_expiry=30, vol_pct=16.5)
            title = "Option Pricer & Greeks (OVME · XAUUSD 30D ATM)"
        elif fn == "YAS":
            payload = price_bond_yas(mode="KENYA_TBILL", face_value=500_000.0, yield_pct=8.75, tbill_tenor_days=91)
            title = "Yield & Spread Pricer (YAS · Kenya 91d T-Bill)"
        elif fn == "LEDGER":
            payload = {"experiments": self.quant_stack.ledger.list_runs(limit=25)}
            title = "Quant Experiment Ledger (MLflow Local)"
        elif fn == "EMSX":
            payload = self.emsx.preview_order(symbol="EURUSD", direction="BUY", requested_risk_pct=0.50)
            title = "EMSX Desk Execution Preview (EURUSD)"
        elif fn == "WAREHOUSE":
            payload = {
                "status": self.warehouse.status(),
                "universe_h1": self.warehouse.query_universe_stats("H1"),
            }
            title = "DuckDB + Parquet Market Warehouse"
        elif fn == "ALTD":
            payload = self.alt_data.get_altd_chart(preset_id="US_RETAIL")
            title = "Alternative Data — Foot Traffic & Web Traffic (ALTD)"
        elif fn == "MYQ":
            payload = self.fx_myq.build_myq_board(pair="EURUSD")
            title = "FX Multi-Dealer Quotes & Standard Swaps Ladder (MYQ)"
        elif fn == "EXT":
            payload = self.regional_wei.build_regional_wei()
            title = "Regional WEI & 23/5 Extended-Hours Liquidity Analytics (EXT)"
        elif fn == "EVENTS":
            eq = max(1_000.0, float(self.supervisor._last_account.equity))
            payload = self.world_events.run_futuretest(
                event_id="OIL_SHOCK_40",
                equity_usd=eq,
                open_positions=[p.to_dict() for p in self.supervisor._all_open_positions()],
                holdings=[h.to_dict() for h in self.port_engine.list_holdings()],
            )
            title = "World Events & Historical Futuretests Stress Lab (EVENTS)"
        elif fn in ("DEBATE", "DESKS"):
            eq = max(1_000.0, float(self.supervisor._last_account.equity))
            payload = self.hf_debate.run_debate(symbol="XAUUSD", equity_usd=eq)
            title = "Wall Street Hedge Fund Debate Desk (DEBATE)"
        elif fn == "SMC":
            payload = self.smc_engine.analyze(symbol="BTCUSDT")
            title = "TradingView Premium SMC — Waves, Liquidity Map & Hologram (SMC)"
        elif fn == "LENS":
            payload = {
                "packet": self.ai_lens.build_packet(symbol="EURUSD"),
                "scanner": self.ai_lens.scan_universe(),
                "decisions": self.ai_lens.list_decisions(limit=15),
            }
            title = "AI Agent Lens — Closed-Candle Scorer & Paper Ledger (LENS)"
        elif fn == "MM":
            payload = self.market_maker.simulate(symbol="BTCUSDT")
            title = "Jane Street ETC '22 Market Maker & Implied Vol Surface (MM)"
        elif fn == "FAN":
            payload = self.mc_replay.forecast_and_replay(symbol="BTCUSDT")
            title = "1,000-Path Probabilistic Forecast Fan & Pre-Trade Replay (FAN)"
        elif fn == "SWEEP":
            payload = self.mc_replay.run_lie_detector_and_sweep(symbol="BTCUSDT")
            title = "10,000-Path Block-Bootstrap Lie Detector & Fragility Sweep (SWEEP)"
        elif fn == "FLOW":
            payload = self.order_flow.get_order_flow(symbol="BTCUSDT")
            title = "Institutional Order Flow — Heatmap, 3/3 Confluence & Wall Spoofing (FLOW)"
        elif fn == "TEAR":
            eq = max(1_000.0, float(self.supervisor._last_account.equity))
            payload = self.qflib.build_tearsheet(
                closed_trades=self.supervisor.store.list_closed_trades(limit=500),
                initial_equity=eq,
            )
            title = "QF-Lib Institutional Tearsheet (Monthly Heatmap, Yearly Bars, Q-Q)"
        elif fn == "FACTORS":
            payload = self.factor_lab.run_factor_lab(symbol="XAUUSD")
            title = "Autonomous 6-Category Factor Lab & 5-Factor Market-Neutral (FACTORS)"
        elif fn == "ZBOT":
            eq = max(1_000.0, float(self.supervisor._last_account.equity))
            payload = self.zbot.run_zbot_dashboard(equity_usd=eq)
            title = "Z-Score Mean-Reversion, Fractional Kelly & Decision Trace (ZBOT)"
        elif fn == "QMIND":
            payload = self.quant_mind.query_knowledge()
            title = "QuantMind Financial Knowledge Graph & Wall St Playbook Vault (QMIND)"
        elif fn == "MON":
            payload = self.suite.build_perp_monitor(sector="ALL")
            title = "Bloomberg Market & Hyperliquid Perp Monitor (MON)"
        elif fn in ("BOOK", "BIG"):
            payload = self.suite.build_orderbook_and_tape("BTCUSDT")
            title = f"BTCUSDT — L2 Order Book, Microprice & Large Prints ({fn})"
        elif fn == "VAP":
            payload = self.suite.build_volume_at_price("BTCUSDT")
            title = "BTCUSDT — 7-Day Volume-at-Price Profile & Value Area (VAP)"
        elif fn == "HVT":
            payload = self.suite.build_historical_vol_cones("BTCUSDT")
            title = "BTCUSDT — Historical Realized Volatility Cones (HVT)"
        elif fn == "BETA":
            payload = self.suite.build_beta_analysis("ETHUSDT", benchmark="BTCUSDT")
            title = "ETHUSDT vs BTCUSDT — Beta, Correlation, Sortino & Calmar (BETA)"
        elif fn == "SEAG":
            payload = self.suite.build_calendar_seasonality("BTCUSDT")
            title = "BTCUSDT — Calendar-Month Seasonality (SEAG)"
        elif fn == "CALC":
            eq = max(1_000.0, float(self.supervisor._last_account.equity))
            payload = self.suite.compute_position_calculator(symbol="BTCUSDT", equity_usd=eq)
            title = "BTCUSDT — Position, Borrow Drag & Breakeven Calculator (CALC)"
        elif fn == "OVOL":
            payload = self.suite.build_options_vol_desk("SPY")
            title = "SPY — Options Volatility, VRP, Forward Vol & BSM Theo Desk (OVOL)"
        elif fn == "OPENTAPE":
            payload = self.suite.build_opentape_hub(probe_live=False)
            title = "OpenTape Free Keyless Data Hub & Firecrawl Alexandria (OPENTAPE)"
        elif fn == "PIT":
            payload = self.suite.build_trading_pit()
            title = "Jervis AI Trading Pit — Cited Multi-Agent Research Feed (PIT)"
        elif fn == "PROP":
            payload = self.suite.simulate_prop_firm_optimizer()
            title = "Prop-Firm Evaluation Monte Carlo & 2-Bullet Optimizer (PROP)"
        elif fn == "VCP":
            payload = self.suite.scan_vcp_weekly_bases(scope="ALL")
            title = "Weekly Base-Breakout & VCP Swing Scanner (VCP)"
        elif fn == "LRL":
            bars = self.market_hub.get_historical_bars("NAS100", count=120, timeframe="M15")
            payload = compute_lrl_ifvg(bars, symbol="NAS100")
            title = "NAS100 — Low Resistance Liquidity + iFVG 1:1 Dashboard (LRL)"
        elif fn == "CONE":
            payload = self.suite.run_kronos_cone("BTCUSDT")
            title = "BTCUSDT — Kronos 100-Path Probabilistic Cone & Bracket EV (CONE)"
        elif fn == "ANALOG":
            payload = self.suite.run_analog_outlook("BTCUSDT")
            title = "BTCUSDT — OpenTape 6D k-NN Analog Outlook & 6 Spot Rules (ANALOG)"
        elif fn == "PLAYBOOK":
            payload = self.suite.get_futures_orb_playbook()
            title = "Out-of-Sample Verified Futures ORB & IB Playbook (PLAYBOOK)"
        elif fn == "PINE":
            payload = self.suite.scan_six_pair_confluence(timeframe="M15")
            title = "6-Pair Closed-Candle 5-Factor Confluence Desk (PINE / LuxAlgo PineTS)"
        elif fn == "AUTOPSY":
            from ..bots.manager import BotLabManager
            from ..lab.research_exam import run_coach_trade_autopsy

            mgr = getattr(self.supervisor, "_bots_lab_manager", None)
            if mgr is None:
                mgr = BotLabManager(supervisor=self.supervisor)
                self.supervisor._bots_lab_manager = mgr
            closed: list[dict[str, Any]] = []
            for bot in mgr.bots.values():
                closed.extend(list(bot.get_status().get("recent_trades") or []))
            if not closed:
                closed = list(self.supervisor.store.list_closed_trades(limit=50))
            payload = run_coach_trade_autopsy(closed[:50])
            title = "Coach Nightly Trade Autopsy & Skill Graduation (AUTOPSY)"
        elif fn == "KILLSW":
            from ..risk.wall import DeterministicWall

            wall = DeterministicWall(sentinel_dir=self.supervisor.config.data_dir / "wall")
            acct = self.supervisor._last_account
            dd_pct = abs(float(getattr(acct, "drawdown_pct", 0.0) or 0.0))
            daily_pnl = float(getattr(acct, "daily_total_pnl", 0.0) or 0.0)
            eq = max(1.0, float(getattr(acct, "equity", 10_000.0) or 10_000.0))
            loss_today_pct = max(0.0, (-daily_pnl / eq) * 100.0)
            payload = wall.evaluate_six_kill_switches(drawdown_pct=dd_pct, loss_today_pct=loss_today_pct)
            title = "Deterministic 6-Trigger Kill Switches (KILLSW)"
        elif fn == "KSTOCK":
            payload = self.kenya_stocks.get_screener()
            title = "Kenyan Stocks 1000x Research Screener & Fair Value Leaderboard (KSTOCK)"
        elif fn == "KVAL":
            payload = self.kenya_stocks.get_company_analysis("SCOM")
            title = "SCOM — Kenyan Stocks 1000x Deep Dive & Fair Value (KVAL)"
        elif fn == "KPROJ":
            payload = self.kenya_stocks.run_projection(symbol="SCOM", horizon_years=5.0)
            title = "SCOM — Kenyan Stocks 5Y Bear/Base/Bull Fair Value Predictor (KPROJ)"
        elif fn == "KCOMP":
            payload = self.kenya_stocks.compare_stocks(["SCOM", "EQTY", "KCB"])
            title = "Kenyan Stocks 3-Way Comparison Matrix: SCOM vs EQTY vs KCB (KCOMP)"
        elif fn == "KNEWS":
            payload = self.kenya_stocks.get_market_news(limit=24)
            title = "Kenya NSE Market News, Earnings & Dividend Announcements (KNEWS)"
        elif fn == "KPORT":
            payload = self.kenya_portfolio.get_portfolio_dashboard()
            title = "Kenyan Stocks Portfolio Tracker, Snowflake, Dividends & Benchmark Alpha (KPORT)"
        elif fn == "KDISC":
            payload = self.kenya_portfolio.get_discovery_picks(limit=10)
            title = "Kenyan Stocks Discovery & Opportunity Radar — What to Buy Next (KDISC)"
        elif fn in {"BOTSLAB", "PMBOT", "MEME", "PUMP", "MAJORS", "DEPLOY", "CONNECT", "COT", "VIXC", "FUND", "13F", "WALL", "MORN", "VELA"}:
            from ..bots.manager import BotLabManager
            from ..ops.connect_gateway import JervisConnectGateway
            from ..risk.wall import DeterministicWall
            from .institutional_feeds import InstitutionalDataHub

            def _shared_bots_lab() -> BotLabManager:
                mgr = getattr(self.supervisor, "_bots_lab_manager", None)
                if mgr is None:
                    mgr = BotLabManager(supervisor=self.supervisor)
                    self.supervisor._bots_lab_manager = mgr
                return mgr

            inst = InstitutionalDataHub(allow_network=self.market_hub.allow_network)
            if fn == "COT":
                payload = inst.get_cftc_cot(force=False)
                title = "CFTC Commitments of Traders — Leveraged Funds (COT)"
            elif fn == "VIXC":
                payload = inst.get_vix_term_structure(force=False)
                title = "Cboe VIX Term Structure & Variance Risk Premium (VIXC)"
            elif fn == "FUND":
                payload = inst.get_crypto_funding_oi(force=False)
                title = "Cross-Exchange Crypto Perp Funding & Open Interest (FUND)"
            elif fn == "13F":
                payload = inst.get_sec_13f_and_insiders(force=False)
                title = "SEC EDGAR 13F Hedge Fund & Insider Tracker (13F)"
            elif fn == "WALL":
                payload = DeterministicWall(self.supervisor.config.data_dir / "wall").get_status()
                title = "Deterministic Risk Wall & 5-Rung Ladder (WALL)"
            elif fn == "CONNECT":
                payload = JervisConnectGateway(self.supervisor.config.data_dir / "connect_gateway.db").get_status()
                title = "Jervis Connect — Mobile Remote Gateway & Device Pairing (CONNECT)"
            elif fn == "DEPLOY":
                payload = _shared_bots_lab().get_deployment_blueprint()
                title = "Multi-Venue Bot Deployment Blueprint (MT5 · Hyperliquid · Polygon · Solana)"
            elif fn == "MAJORS":
                payload = _shared_bots_lab().crypto_majors_bot.scan_three_engines()
                title = "Crypto Majors Pro Bot — 3-Engine Scan (Funding Arb · Dual-Regime · Kronos)"
            elif fn == "PUMP":
                events = _shared_bots_lab().memecoin_bot.capture_pumpportal_events(
                    max_seconds=2.5, max_events=6
                )
                payload = {"count": len(events), "events": events}
                title = "Pump.fun Real-Time Launch & Migration Stream (PUMP)"
            elif fn == "VELA":
                payload = {"view": "charts", "vela_pro": True}
                title = "Vela™ Pro WebGL2 Chart Studio (VELA)"
            else:
                payload = {"view": "fleet" if fn in {"BOTSLAB", "PMBOT", "MEME"} else "observatory", "action": fn}
                title = f"Jervis Terminal — {fn}"
        else:
            payload = {"episodes": self.supervisor.search_memory("", limit=25)}
            title = "Episodic Market Memory"

        return {
            "ok": True,
            "raw_command": raw,
            "ticker": None,
            "function": fn,
            "title": title,
            "payload": payload,
            "timestamp": utc_now_iso(),
        }

    def compare_securities(
        self,
        symbols: Sequence[str],
        *,
        timeframe: str = "H1",
        count: int = 60,
    ) -> dict[str, Any]:
        """COMP <GO>: Normalized percentage return comparison across 2-5 instruments."""
        series: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw_s in symbols:
            sym = raw_s.upper().strip()
            if not sym or sym in seen:
                continue
            q = self.market_hub.get_quote(sym)
            if q is None:
                continue
            seen.add(sym)
            bars = self.market_hub.get_historical_bars(sym, count=count, timeframe=timeframe)
            if len(bars) < 2:
                continue
            base = float(bars[0]["close"]) or 1.0
            pts = [
                {
                    "ts": float(b["ts"]),
                    "close": float(b["close"]),
                    "pct": round(((float(b["close"]) - base) / base) * 100.0, 3),
                }
                for b in bars
            ]
            series.append(
                {
                    "symbol": sym,
                    "name": q.name,
                    "market": q.market.value,
                    "last_price": round(q.price, q.digits),
                    "period_pct": pts[-1]["pct"] if pts else 0.0,
                    "points": pts,
                }
            )
            if len(series) >= 5:
                break
        return {
            "timeframe": timeframe.upper(),
            "series": series,
            "updated_at": utc_now_iso(),
        }

    def build_market_movers(
        self,
        *,
        scope: str = "NSE",
        tab: str = "gainers",
        limit: int = 18,
    ) -> dict[str, Any]:
        """Gloomberb-style Market Movers board (Gainers | Losers | Most Active | High Yield)."""
        sc = scope.upper().strip()
        tb = tab.lower().strip()
        us_single = {"AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META"}
        if sc == "NSE":
            qs = [q for q in self.market_hub.list_quotes(market=MarketSegment.NSE_KENYA) if q.sector != "Index"]
        elif sc == "FOREX":
            qs = self.market_hub.list_quotes(market=MarketSegment.FOREX) + self.market_hub.list_quotes(market=MarketSegment.COMMODITIES)
        elif sc == "CRYPTO":
            qs = self.market_hub.list_quotes(market=MarketSegment.CRYPTO)
        else:
            qs = [
                q for q in self.market_hub.list_quotes()
                if q.sector != "Index" and q.symbol not in us_single
            ]

        if tb == "losers":
            qs.sort(key=lambda x: x.change_pct)
        elif tb in ("active", "most_active", "volume"):
            qs.sort(key=lambda x: x.volume, reverse=True)
        elif tb in ("yield", "dividend", "trending"):
            qs.sort(key=lambda x: (x.dividend_yield_pct or 0.0, abs(x.change_pct)), reverse=True)
        else:
            qs.sort(key=lambda x: x.change_pct, reverse=True)

        avg_vol = (sum(q.volume for q in qs) / max(1, len(qs))) if qs else 1.0
        rows: list[dict[str, Any]] = []
        for idx, q in enumerate(qs[: max(1, min(limit, 40))], start=1):
            v_ratio = (q.volume / avg_vol) if avg_vol > 0 and q.volume > 0 else 1.0
            rows.append(
                {
                    "rank": idx,
                    "symbol": q.symbol,
                    "name": q.name,
                    "market": q.market.value,
                    "sector": q.sector,
                    "currency": q.currency,
                    "price": round(q.price, q.digits),
                    "digits": q.digits,
                    "change": round(q.change, q.digits),
                    "change_pct": round(q.change_pct, 2),
                    "volume": round(q.volume, 0),
                    "vol_ratio": round(v_ratio, 1),
                    "pe_ratio": q.pe_ratio,
                    "dividend_yield_pct": q.dividend_yield_pct,
                    "market_cap_usd": q.market_cap_usd,
                    "source": q.source,
                }
            )
        return {
            "scope": sc,
            "tab": tb,
            "count": len(rows),
            "rows": rows,
            "updated_at": utc_now_iso(),
        }

    def _cached_deep_intel(self) -> dict[str, Any]:
        now_m = time.monotonic()
        with self._lock:
            if self._deep_intel_cache is not None and (now_m - self._deep_intel_cache[0]) < 12.0:
                return self._deep_intel_cache[1]
        data = self.deep_intel.scan_institutional_signals()
        with self._lock:
            self._deep_intel_cache = (now_m, data)
        return data

    # ------------------------------------------------------------------ Observatory Bloomberg Home Snapshot
    def observatory_home_snapshot(self) -> dict[str, Any]:
        """Executive Home Page summary: Bot Performance + FX + Crypto + NSE Kenya + Movers + POLY + News + PORT."""
        ov = self.market_hub.market_overview_snapshot()
        acct = self.supervisor._last_account
        open_pos = self.supervisor._all_open_positions()
        closed = self.supervisor.store.list_closed_trades(limit=300)
        port = self.port_engine.evaluate_portfolio(
            trading_account=acct,
            open_positions=open_pos,
            closed_trades=closed,
        )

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
                "stocks": _chart_pack("SCOM"),
                "nse": _chart_pack("SCOM"),
            },
            "nse_movers": self.build_market_movers(scope="NSE", tab="gainers", limit=14),
            "prediction_markets": self.predictions.fetch_markets(force=False),
            "kenya_news": self.news_wire.query(category="NSE_KENYA", limit=14),
            "deep_intelligence": self._cached_deep_intel(),
            "portfolio_summary": port["summary"],
            "portfolio_risk": port["risk_metrics"],
            "market_allocation": port["market_allocation"],
            "top_news": self.news_wire.query(limit=12),
            "upcoming_events": self.supervisor._last_news.to_dict().get("upcoming_events", [])[:8],
            "watchlists": self.list_watchlists(),
            "alerts_active": sum(1 for a in self.list_alerts() if a["active"]),
            "clocks": world_market_clocks(),
            "imap": self.market_hub.build_imap_heatgrid(),
            "warehouse": self.warehouse.status(),
            "updated_at": utc_now_iso(),
        }
