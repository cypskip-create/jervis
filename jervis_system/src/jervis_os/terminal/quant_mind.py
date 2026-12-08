"""QuantMind Agent-Native Financial Knowledge Base & Wall Street Leaked Prompt Vault (QMIND <GO>).

Inspired by LLMQuant/quant-mind (NeurIPS 2025 GenAI in Finance, MIT) & wall-street-leaked.pages.dev:
  - Stage 1 (Source -> Parser -> Tagger -> Structured Typed Knowledge Graph):
    Ingests live arXiv q-fin quantitative finance papers, Jervis News Wire headlines,
    RMS analyst notes, and seminal quant architecture references into persistent SQLite.
  - Stage 2 (Knowledge + TF-IDF Cosine Retrieval -> DeepResearch RAG & Citation Graph):
    Multi-hop semantic query returning ranked cited knowledge cards, entity-factor graph
    edges, and a synthesized research brief.
  - Wall Street Leaked Desk Playbooks & AGENTS.md Institutional Desk Rules Vault.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import threading
import xml.etree.ElementTree as ET
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from ..domain.models import utc_now_iso
from ..storage.sqlite_safe import connect_sqlite

if TYPE_CHECKING:
    from .news_wire import TerminalNewsWire
    from .rms import ResearchManagementStore


_SEED_KNOWLEDGE: tuple[dict[str, Any], ...] = (
    {
        "doc_key": "seed_quantmind_2025",
        "source_type": "ARXIV_PAPER",
        "title": "QuantMind: Agent-Native Financial Knowledge Engineering (NeurIPS 2025)",
        "citation": "LLMQuant / NeurIPS 2025 GenAI in Finance",
        "url": "https://github.com/LLMQuant/quant-mind",
        "published_at": "2025-11-15",
        "tickers": ["SPY", "BTCUSDT", "XAUUSD", "SCOM"],
        "factors": ["Knowledge Graph", "Point-in-Time RAG", "Citation Provenance"],
        "summary": "Refines raw financial papers, filings, and news into typed timestamped knowledge units with strict citations for leak-free quantitative RAG retrieval.",
    },
    {
        "doc_key": "seed_timesfm_vol",
        "source_type": "ARXIV_PAPER",
        "title": "Realized Volatility Forecasting & Vol-Scaled Position Sizing with TimesFM 2.5",
        "citation": "Google Research / TimesFM 2.5 Benchmark",
        "url": "https://github.com/google-research/timesfm",
        "published_at": "2026-11-20",
        "tickers": ["BTCUSDT", "ETHUSDT", "SPY", "NVDA", "XAUUSD"],
        "factors": ["Realized Volatility", "Vol-Targeted Sizing", "Variance Persistence"],
        "summary": "Forecasting tomorrow's realized volatility (sqrt sum hourly log-ret^2) yields 26-33% lower error than naive baselines; scaling position size by median_1y_rv / forecast_rv reduces tail drawdowns.",
    },
    {
        "doc_key": "seed_kronos_mc",
        "source_type": "ARXIV_PAPER",
        "title": "Kronos: Foundation Model for Financial K-Lines & 1,000-Path Pre-Trade Replay",
        "citation": "shiyu-coder/Kronos + Day Trader Skill",
        "url": "https://github.com/shiyu-coder/Kronos",
        "published_at": "2026-10-02",
        "tickers": ["BTCUSDT", "ETHUSDT", "NAS100", "EURUSD"],
        "factors": ["Monte Carlo Fan", "Block Bootstrap", "Pre-Trade Replay Gate"],
        "summary": "Generates 1,000 distinct non-averaged future price trajectories from 400 closed candles and replays entry/stop/target against both simulated paths and 90-day real history before risking capital.",
    },
    {
        "doc_key": "seed_orderflow_3of3",
        "source_type": "DESK_PLAYBOOK",
        "title": "Closed-Candle 3/3 Institutional Order-Flow Confluence & Wall Spoofing Detection",
        "citation": "Flowsurface + Bookmap / ATAS Desk Spec",
        "url": "https://github.com/flowsurface-rs/flowsurface",
        "published_at": "2026-11-12",
        "tickers": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XAUUSD"],
        "factors": ["Taker Delta 3.25x", "Open Interest Surge", "Naked POC", "Wall Spoof PULLED/EATEN"],
        "summary": "Combines grouped liquidity heatmaps with closed-candle Delta >= 3.25x median and OI/Volume >= 3.25x median, while classifying resting order-book walls as PULLED (<30% size) or EATEN.",
    },
    {
        "doc_key": "seed_janestreet_mm",
        "source_type": "DESK_PLAYBOOK",
        "title": "Inventory-Skewed Market Making & Fee-Breakeven Spread Sweeps",
        "citation": "Jane Street ETC '22 Winner + Hummingbot",
        "url": "https://github.com/EnriqueKhai/JaneStreetETC22",
        "published_at": "2026-11-21",
        "tickers": ["BTCUSDT", "ETHUSDT", "EURUSD"],
        "factors": ["Market Making", "Inventory Skew", "Volatility Spread Widening", "Fee Breakeven"],
        "summary": "Quotes symmetrically around last-trade fair value with hard inventory caps, inventory-mean-reverting quote lean, 2x volatility spread widening, and >3s feed staleness pauses.",
    },
    {
        "doc_key": "seed_kenya_nse_macro",
        "source_type": "REGIONAL_INTEL",
        "title": "Nairobi Securities Exchange (NSE) Sovereign Yield, M-Pesa Velocity & USD/KES Carry",
        "citation": "Jervis East Africa Desk / CBK Macro",
        "url": "https://www.nse.co.ke/",
        "published_at": "2026-12-01",
        "tickers": ["SCOM", "EQTY", "KCB", "EABL", "USDKES", "NASI"],
        "factors": ["CBK CBR Policy", "Kenya 91d T-Bill", "Dividend Yield", "FX Carry Hedge"],
        "summary": "Kenya blue chips trade at 3.5-13.8x P/E with 7-16% dividend yields; pairing USD-denominated systematic FX/Gold bots with NSE dividend equity and MMF yields creates an all-weather dual-currency portfolio.",
    },
)

_WALL_ST_PLAYBOOKS: tuple[dict[str, Any], ...] = (
    {
        "id": "desk_01_hf",
        "desk": "Desk 01 — Hedge Fund Debate",
        "go_command": "XAUUSD DEBATE",
        "repos": ["51bodila/Gemini-TradingAgents", "google-research/timesfm"],
        "summary": "4-agent adversarial committee (Neon, Hydrogen, Argon, Carbon) with vol-scaled sizing & Pine Script v6 export.",
        "prompt": "Run 4-role debate (Thesis, Walk-Forward + TimesFM Vol Forecast, Bull vs Bear vs Risk Officer, Carbon Verdict GO/GO SMALLER/NO-GO). Size = base_size * clamp(median_1y_rv / forecast_rv, max=1.0). Export .pine overlay.",
    },
    {
        "id": "desk_02_bloomberg",
        "desk": "Desk 02 — Bloomberg & ALTD / MYQ",
        "go_command": "ALTD",
        "repos": ["OpenBB-finance/OpenBB", "Textualize/textual"],
        "summary": "ALTD Foot/Web Traffic peer charts, MYQ FX Swaps tenor ladder, Weighted IMAP GICS Treemap, and Regional WEI + 23/5 Extended Hours.",
        "prompt": "Compare peer Foot Traffic vs Web Traffic YoY% with vertical catalyst callouts, monitor MYQ FX swap curves TOD/TOM..1Y, and screen regional indices with RMI, 2Day sparklines, and %AVAT.",
    },
    {
        "id": "desk_03_smc",
        "desk": "Desk 03 — TradingView Premium SMC",
        "go_command": "BTCUSDT SMC",
        "repos": ["joshyattridge/smart-money-concepts", "tradingview/lightweight-charts"],
        "summary": "Zero-repaint closed-candle Waves (2.3x ATR), Liquidity Map (swing_length=5, SWEPT & 2-bar reclaim), and Hologram 8x volume profiles.",
        "prompt": "Compute strictly on closed candles: 2.3x ATR(14) trailing wave band + 3x 2-ATR targets, untouched swing highs/lows + 2-bar sweep reclaim, and 8 overlapping 80-bar volume profiles.",
    },
    {
        "id": "desk_04_lens",
        "desk": "Desk 04 — AI Chart Lens",
        "go_command": "EURUSD LENS",
        "repos": ["roan-maverick/tradingview-indicator-for-ai-agents"],
        "summary": "Structured closed-candle JSON packet (last 5 bars, regime, EMA stack, RSI/MACD/ADX, PDH/PDL, VWAP) with 0-100 score & SQLite paper ledger.",
        "prompt": "Score Long/Short 0-100 across 5 factors with HTF 200-EMA enforcement. Score < 70 outputs WAIT + single missing condition; >= 70 outputs entry, ATR stop, TP1 1.5R, TP2 3R, and logs to decisions.csv.",
    },
    {
        "id": "desk_05_mm",
        "desk": "Desk 05 — Jane Street Market Maker",
        "go_command": "BTCUSDT MM",
        "repos": ["EnriqueKhai/JaneStreetETC22", "hummingbot/hummingbot"],
        "summary": "51-line last-trade market maker upgraded with inventory caps, quote skew, 2x vol spread widening, >3s staleness pause, and fee-breakeven sweep.",
        "prompt": "Quote bid/ask around fair=last_trade with inventory skew to unwind exposure, widen spread 2x during vol spikes, pause if feed >3s stale, and sweep 5 spread distances against maker/taker fees.",
    },
    {
        "id": "desk_06_fan",
        "desk": "Desk 06 — Forecast Fan & Lie Detector",
        "go_command": "BTCUSDT FAN",
        "repos": ["shiyu-coder/Kronos", "Jakeschincariol/day-trader-skill", "Minara-AI/minara-skills"],
        "summary": "1,000-path probabilistic fan + Pre-Trade Replay PASS/BLOCK gate + 10,000-path block-bootstrap Lie Detector & 29-MA x 8-Year Fragility Sweep.",
        "prompt": "Simulate 1,000 non-averaged futures + replay user entry/stop/target vs 90d real bars; validate systematic rules via 10,000-path block bootstrap P(DD>50%) and MA x Start-Year fragility grid.",
    },
    {
        "id": "desk_07_flow",
        "desk": "Desk 07 — Order Flow & Wall Spoof",
        "go_command": "BTCUSDT FLOW",
        "repos": ["ccxt/ccxt", "flowsurface-rs/flowsurface"],
        "summary": "Bookmap liquidity heatmap, Naked Daily POC/High/Low, closed-candle 3/3 Delta/OI/Vol confluence (>=3.25x), and Wall PULLED/EATEN spoof alerts.",
        "prompt": "Render grouped order-book heatmap (asks purple, bids teal), track naked daily POC/H/L, fire 2/3 & 3/3 alerts when |Delta|>=3.25x and (OI or Vol)>=3.25x, and flag walls PULLED (<30%) vs EATEN.",
    },
    {
        "id": "desk_08_lab",
        "desk": "Desk 08 — Factor Lab, QF-Lib & QuantMind",
        "go_command": "TEAR",
        "repos": ["microsoft/RD-Agent", "LLMQuant/quant-mind", "freqtrade/freqtrade"],
        "summary": "5-chart QF-Lib tearsheet, 24-factor 6-category walk-forward lab w/ lookahead audit, Z-Score Fractional Kelly bot, and QuantMind arXiv/SEC RAG.",
        "prompt": "Audit every strategy through rolling walk-forward OOS, post-fee filtering, lookahead checks, QF-Lib monthly heatmap + Q-Q normality test, and 5-stage rollout (DATA->FORECAST->BACKTEST->PAPER->TINY LIVE).",
    },
)

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_+#-]{2,}")
_KNOWN_TICKERS = {
    "SCOM", "EQTY", "KCB", "EABL", "COOP", "SCBK", "ABSA", "NASI", "USDKES",
    "EURUSD", "GBPUSD", "USDJPY", "GBPJPY", "XAUUSD", "NAS100", "SPX500",
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "NVDA", "AAPL", "MSFT", "AMZN", "SPY", "QQQ",
}


def _tokenize(text: str) -> list[str]:
    return [m.group(0).lower() for m in _TOKEN_RE.finditer(text or "")]


class QuantMindKnowledgeEngine:
    """Two-Stage Financial Knowledge Graph & Semantic RAG (arXiv q-fin + News + RMS)."""

    def __init__(
        self,
        *,
        db_path: Path,
        news_wire: TerminalNewsWire | None = None,
        rms: ResearchManagementStore | None = None,
        allow_network: bool = True,
    ) -> None:
        self.db_path = db_path
        self.news_wire = news_wire
        self.rms = rms
        self.allow_network = allow_network
        self._lock = threading.RLock()
        self._init_db()
        self._seed_defaults()

    @contextmanager
    def _connect(self) -> Any:
        conn = connect_sqlite(self.db_path, timeout=15.0)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS quantmind_docs (
                    doc_key TEXT PRIMARY KEY,
                    source_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    citation TEXT NOT NULL,
                    url TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    tickers_json TEXT NOT NULL,
                    factors_json TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    ingested_at TEXT NOT NULL
                )
                """
            )

    def _seed_defaults(self) -> None:
        with self._lock, self._connect() as conn:
            for item in _SEED_KNOWLEDGE:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO quantmind_docs
                    (doc_key, source_type, title, citation, url, published_at, tickers_json, factors_json, summary, ingested_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["doc_key"],
                        item["source_type"],
                        item["title"],
                        item["citation"],
                        item["url"],
                        item["published_at"],
                        json.dumps(item["tickers"]),
                        json.dumps(item["factors"]),
                        item["summary"],
                        utc_now_iso(),
                    ),
                )

    def _extract_tags(self, text: str) -> tuple[list[str], list[str]]:
        u = text.upper()
        tickers = [t for t in sorted(_KNOWN_TICKERS) if t in u]
        if "GOLD" in u and "XAUUSD" not in tickers:
            tickers.append("XAUUSD")
        if "BITCOIN" in u and "BTCUSDT" not in tickers:
            tickers.append("BTCUSDT")
        if "SAFARICOM" in u and "SCOM" not in tickers:
            tickers.append("SCOM")
        factor_kw = {
            "Volatility": ("VOLATIL", "GARCH", "ATR", "VIX"),
            "Momentum": ("MOMENTUM", "TREND", "BREAKOUT"),
            "Mean Reversion": ("REVERSION", "Z-SCORE", "STAT ARB", "COINTEGRAT"),
            "Order Flow": ("ORDER BOOK", "LIQUIDITY", "MICROSTRUCTURE", "MARKET MAKING"),
            "Macro & Rates": ("INFLATION", "CBK", "FED", "YIELD", "RATE", "TARIFF"),
            "ML & LLM Agents": ("LLM", "AGENT", "TRANSFORMER", "REINFORCEMENT", "FORECAST"),
        }
        factors = [fname for fname, kws in factor_kw.items() if any(k in u for k in kws)]
        return tickers[:6], (factors or ["Quantitative Research"])[:5]

    def ingest_sources(self, *, arxiv_query: str = "cat:q-fin.TR OR cat:q-fin.PM", max_arxiv: int = 8) -> dict[str, Any]:
        """Stage 1 Ingestion: pulls live arXiv q-fin papers + Jervis News Wire + RMS notes."""
        added_arxiv = 0
        added_news = 0
        added_rms = 0

        # 1) Live arXiv q-fin API
        if self.allow_network:
            try:
                url = "https://export.arxiv.org/api/query"
                params: dict[str, str | int] = {
                    "search_query": arxiv_query,
                    "start": 0,
                    "max_results": max(1, min(max_arxiv, 15)),
                    "sortBy": "submittedDate",
                    "sortOrder": "descending",
                }
                with httpx.Client(timeout=5.0, headers={"User-Agent": "JervisQuantMind/1.0"}) as cli:
                    resp = cli.get(url, params=params)
                if resp.status_code == 200 and "<entry>" in resp.text:
                    root = ET.fromstring(resp.text)
                    ns = {"a": "http://www.w3.org/2005/Atom"}
                    with self._lock, self._connect() as conn:
                        for entry in root.findall("a:entry", ns):
                            eid = (entry.findtext("a:id", default="", namespaces=ns) or "").strip()
                            title = " ".join((entry.findtext("a:title", default="", namespaces=ns) or "").split())
                            summ = " ".join((entry.findtext("a:summary", default="", namespaces=ns) or "").split())[:520]
                            pub = (entry.findtext("a:published", default="", namespaces=ns) or "")[:10]
                            authors = [a.findtext("a:name", default="", namespaces=ns) or "" for a in entry.findall("a:author", ns)][:3]
                            if not eid or not title:
                                continue
                            tickers, factors = self._extract_tags(f"{title} {summ}")
                            doc_key = f"arxiv_{eid.rsplit('/', 1)[-1]}"
                            conn.execute(
                                """
                                INSERT OR REPLACE INTO quantmind_docs
                                (doc_key, source_type, title, citation, url, published_at, tickers_json, factors_json, summary, ingested_at)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    doc_key,
                                    "ARXIV_PAPER",
                                    title,
                                    f"arXiv ({', '.join(authors) or 'q-fin'})",
                                    eid,
                                    pub or utc_now_iso()[:10],
                                    json.dumps(tickers),
                                    json.dumps(factors),
                                    summ,
                                    utc_now_iso(),
                                ),
                            )
                            added_arxiv += 1
                        conn.commit()
            except Exception:
                pass

        # 2) Jervis News Wire headlines
        if self.news_wire is not None:
            headlines = self.news_wire.query(limit=15)
            with self._lock, self._connect() as conn:
                for h in headlines:
                    title = str(h.get("title", "")).strip()
                    if not title:
                        continue
                    tickers, factors = self._extract_tags(f"{title} {' '.join(h.get('tickers', []) or [])}")
                    doc_key = f"news_{hashlib.sha256(title.encode('utf-8')).hexdigest()[:12]}"
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO quantmind_docs
                        (doc_key, source_type, title, citation, url, published_at, tickers_json, factors_json, summary, ingested_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            doc_key,
                            "NEWS_WIRE",
                            title,
                            str(h.get("source", "Jervis Wire")),
                            str(h.get("url", "")),
                            str(h.get("published_at", utc_now_iso()))[:10],
                            json.dumps(tickers),
                            json.dumps(factors),
                            str(h.get("summary") or title)[:420],
                            utc_now_iso(),
                        ),
                    )
                    added_news += 1
                conn.commit()

        # 3) User RMS Theses
        if self.rms is not None:
            notes = self.rms.list_notes(limit=20)
            with self._lock, self._connect() as conn:
                for n in notes:
                    nid = str(n.get("note_id", ""))
                    title = str(n.get("title", "")).strip()
                    body = str(n.get("thesis") or n.get("body") or "").strip()
                    if not nid or not title:
                        continue
                    tickers, factors = self._extract_tags(f"{n.get('ticker', '')} {title} {body}")
                    sym = str(n.get("ticker", "")).upper().strip()
                    if sym and sym not in tickers:
                        tickers.insert(0, sym)
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO quantmind_docs
                        (doc_key, source_type, title, citation, url, published_at, tickers_json, factors_json, summary, ingested_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"rms_{nid}",
                            "RMS_THESIS",
                            title,
                            f"Jervis RMS ({n.get('stance', 'NEUTRAL')})",
                            "",
                            str(n.get("created_at", utc_now_iso()))[:10],
                            json.dumps(tickers),
                            json.dumps(factors),
                            body[:420] or title,
                            utc_now_iso(),
                        ),
                    )
                    added_rms += 1
                conn.commit()

        return {
            "ingested_arxiv": added_arxiv,
            "ingested_news": added_news,
            "ingested_rms": added_rms,
            "total_docs": len(self._load_all_docs()),
            "updated_at": utc_now_iso(),
        }

    def _load_all_docs(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM quantmind_docs ORDER BY published_at DESC, ingested_at DESC LIMIT 120"
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "doc_key": r["doc_key"],
                    "source_type": r["source_type"],
                    "title": r["title"],
                    "citation": r["citation"],
                    "url": r["url"],
                    "published_at": r["published_at"],
                    "tickers": json.loads(r["tickers_json"] or "[]"),
                    "factors": json.loads(r["factors_json"] or "[]"),
                    "summary": r["summary"],
                }
            )
        return out

    def query_knowledge(self, *, query: str = "", source_filter: str = "ALL", limit: int = 12) -> dict[str, Any]:
        """Stage 2 Semantic TF-IDF Retrieval + Entity-Factor Knowledge Graph."""
        all_docs = self._load_all_docs()
        docs = all_docs
        if source_filter and source_filter.upper() != "ALL":
            sf = source_filter.upper().strip()
            docs = [d for d in docs if d["source_type"].upper() == sf]

        q_tokens = _tokenize(query)
        scored: list[tuple[float, dict[str, Any]]] = []
        if q_tokens and docs:
            doc_tfs = [
                Counter(_tokenize(f"{d['title']} {d['summary']} {' '.join(d['tickers'])} {' '.join(d['factors'])}"))
                for d in docs
            ]
            n_docs = len(docs)
            df: Counter[str] = Counter()
            for tf in doc_tfs:
                for tok in tf:
                    df[tok] += 1
            q_tf = Counter(q_tokens)
            for d, tf in zip(docs, doc_tfs):
                dot = 0.0
                q_norm = 0.0
                d_norm = 0.0
                for tok, cnt in q_tf.items():
                    idf = math.log((n_docs + 1.0) / (df.get(tok, 0) + 1.0)) + 1.0
                    w_q = cnt * idf
                    w_d = tf.get(tok, 0) * idf
                    dot += w_q * w_d
                    q_norm += w_q * w_q
                for tok, cnt in tf.items():
                    idf = math.log((n_docs + 1.0) / (df.get(tok, 0) + 1.0)) + 1.0
                    d_norm += (cnt * idf) ** 2
                sim = dot / max(math.sqrt(q_norm) * math.sqrt(d_norm), 1e-9)
                scored.append((sim, d))
            scored.sort(key=lambda x: x[0], reverse=True)
            top_docs = [{**d, "relevance": round(s, 3)} for s, d in scored[:limit]]
        else:
            top_docs = [{**d, "relevance": 1.0} for d in docs[:limit]]

        # Build compact entity-factor Knowledge Graph nodes & edges for SVG rendering
        nodes: dict[str, dict[str, str]] = {}
        edges: list[dict[str, str]] = []
        for d in top_docs[:8]:
            d_id = d["doc_key"]
            nodes[d_id] = {"id": d_id, "label": d["title"][:34], "kind": d["source_type"]}
            for t in d["tickers"][:3]:
                t_id = f"T:{t}"
                nodes[t_id] = {"id": t_id, "label": t, "kind": "TICKER"}
                edges.append({"source": d_id, "target": t_id, "rel": "COVERS"})
            for f in d["factors"][:2]:
                f_id = f"F:{f}"
                nodes[f_id] = {"id": f_id, "label": f, "kind": "FACTOR"}
                edges.append({"source": d_id, "target": f_id, "rel": "FACTOR"})

        # Synthesized RAG answer
        if top_docs:
            cites = [f"[{i + 1}] {d['title']} ({d['citation']})" for i, d in enumerate(top_docs[:3])]
            rag_answer = (
                f"QuantMind synthesized {len(top_docs)} cited sources"
                + (f" for '{query}'" if query.strip() else "")
                + f": {top_docs[0]['summary']} Key references: "
                + "; ".join(cites)
            )
        else:
            rag_answer = "No matching records yet — click 'Ingest arXiv + Wire + RMS' to populate the Knowledge Graph."

        all_sources = sorted({d["source_type"] for d in all_docs})
        return {
            "query": query,
            "source_filter": source_filter,
            "available_sources": ["ALL", *all_sources],
            "total_indexed": len(all_docs),
            "rag_synthesis": rag_answer,
            "results": top_docs,
            "graph": {"nodes": list(nodes.values())[:24], "edges": edges[:32]},
            "playbooks": list(_WALL_ST_PLAYBOOKS),
            "desk_rules": {
                "rollout_stages": ["01 DATA", "02 FORECAST", "03 BACKTEST", "04 PAPER", "05 TINY LIVE"],
                "rules": [
                    "MARKETS: Multi-Asset (Kenya NSE, G10 FX, Gold, NAS100, Crypto 24/7)",
                    "MONEY: Paper-first & strict 1.0% max risk / 20% max position cap",
                    "FORECAST: Realized volatility forecasting scales sizing — never blindly bet direction",
                    "NUMBERS: Every metric traces to live bars, SQLite ledger, or cited QuantMind doc",
                    "LABELS: Strictly separate SIM/BACKTEST from LIVE MT5 executions",
                ],
            },
            "updated_at": utc_now_iso(),
        }
