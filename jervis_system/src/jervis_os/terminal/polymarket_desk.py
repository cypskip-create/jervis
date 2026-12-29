"""Polymarket Quantitative Desk (CLOB L2 Reader, Digital Option Pricer & Paper Calibration Ledger).

Strictly PAPER-ONLY (armed=False). Never touches private keys or live wallets.
Persists every paper trade & calibration observation to SQLite so Brier Score, Log-Loss,
and Expected Calibration Error (ECE) are continuously tracked against resolved outcomes.
"""

from __future__ import annotations

import sqlite3
import threading
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx

from ..domain.models import utc_now_iso
from ..lab.prediction_math import (
    PolymarketLatencyMonitor,
    anti_snipe_quote_guard,
    binary_kelly_size,
    calibration_report,
    check_complement_arbitrage,
    compute_book_vwap_entry,
    evaluate_btc_window,
    filter_ws_price_change_frame,
    polymarket_tick_size,
    validate_polymarket_order_params,
)
from ..lab.quant_formulas import microprice, order_book_imbalance
from ..storage.sqlite_safe import connect_sqlite

_HEADERS = {"User-Agent": "JervisTerminal/3.5 (PolymarketQuant)"}


class PolymarketQuantDesk:
    """Live CLOB L2 analytics + BTC Up/Down digital pricer + SQLite paper/calibration ledger."""

    def __init__(
        self,
        db_path: Path,
        *,
        allow_network: bool = True,
        initial_bankroll: float = 1000.0,
        max_ws_lag_ms: float = 100.0,
    ) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.allow_network = allow_network
        self.initial_bankroll = max(10.0, float(initial_bankroll))
        self.latency_monitor = PolymarketLatencyMonitor(max_lag_ms=max_ws_lag_ms)
        self._lock = threading.RLock()
        self._init_schema()

    def record_ws_frame(
        self,
        *,
        exchange_ts_ms: float,
        local_rx_ms: float | None = None,
        frame: dict[str, Any] | None = None,
        tracked_asset_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """Record a WS frame timestamp for worst-case burst-lag monitoring and filter mirrored assets."""
        status = self.latency_monitor.record_frame(exchange_ts_ms=exchange_ts_ms, local_rx_ms=local_rx_ms)
        filtered_changes = (
            filter_ws_price_change_frame(frame, tracked_asset_ids=tracked_asset_ids)
            if (frame is not None and tracked_asset_ids is not None)
            else []
        )
        return {**status, "filtered_changes": filtered_changes}

    def get_latency_status(self) -> dict[str, Any]:
        return self.latency_monitor.get_status()

    def validate_order(
        self,
        *,
        token_id: str,
        side: str,
        price: float,
        shares: float,
        order_type: str = "GTC",
        post_only: bool = True,
        best_bid: float | None = None,
        best_ask: float | None = None,
        expiration_ts: int = 0,
    ) -> dict[str, Any]:
        return validate_polymarket_order_params(
            token_id=token_id,
            side=side,
            price=price,
            shares=shares,
            order_type=order_type,
            post_only=post_only,
            best_bid=best_bid,
            best_ask=best_ask,
            expiration_ts=expiration_ts,
        )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = connect_sqlite(self.db_path, timeout=15.0)
            try:
                with conn:
                    yield conn
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS poly_paper_trades (
                    trade_id TEXT PRIMARY KEY,
                    market_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    side TEXT NOT NULL,
                    model_prob REAL NOT NULL,
                    entry_ask REAL NOT NULL,
                    fee REAL NOT NULL,
                    stake_usd REAL NOT NULL,
                    shares REAL NOT NULL,
                    edge REAL NOT NULL,
                    toxic_flow_score REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    outcome_won INTEGER,
                    pnl_usd REAL NOT NULL DEFAULT 0.0,
                    label TEXT NOT NULL DEFAULT 'PAPER',
                    created_at TEXT NOT NULL,
                    settled_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_poly_status ON poly_paper_trades(status, created_at DESC);
                """
            )

    def fetch_clob_orderbook(self, token_id: str, *, probe_stake_usd: float = 50.0) -> dict[str, Any]:
        """Fetch live L2 orderbook from Polymarket public CLOB API (keyless) with VWAP & lag telemetry."""
        import time as _time

        tid = token_id.strip()
        if not tid or not self.allow_network:
            return self._synthetic_orderbook(tid, probe_stake_usd=probe_stake_usd)
        t0 = _time.perf_counter()
        try:
            resp = httpx.get(
                "https://clob.polymarket.com/book",
                params={"token_id": tid},
                headers=_HEADERS,
                timeout=4.0,
            )
            rtt_ms = (_time.perf_counter() - t0) * 1000.0
            if resp.status_code == 200:
                raw = resp.json()
                raw_ts = raw.get("timestamp")
                if raw_ts is not None:
                    try:
                        ex_ts = float(raw_ts)
                        if ex_ts < 1e12:
                            ex_ts *= 1000.0
                        self.latency_monitor.record_frame(exchange_ts_ms=ex_ts)
                    except Exception:
                        pass
                bids = sorted(
                    [(float(b["price"]), float(b["size"])) for b in raw.get("bids", []) if float(b.get("size", 0)) > 0],
                    key=lambda x: x[0],
                    reverse=True,
                )
                asks = sorted(
                    [(float(a["price"]), float(a["size"])) for a in raw.get("asks", []) if float(a.get("size", 0)) > 0],
                    key=lambda x: x[0],
                )
                if bids and asks:
                    return self._format_orderbook(
                        tid,
                        bids,
                        asks,
                        source="polymarket_clob_live",
                        probe_stake_usd=probe_stake_usd,
                        rest_rtt_ms=rtt_ms,
                    )
        except Exception:
            pass
        return self._synthetic_orderbook(tid, probe_stake_usd=probe_stake_usd)

    def _synthetic_orderbook(self, token_id: str, *, probe_stake_usd: float = 50.0) -> dict[str, Any]:
        bids = [(0.51, 420.0), (0.50, 680.0), (0.49, 950.0), (0.48, 1200.0)]
        asks = [(0.52, 390.0), (0.53, 710.0), (0.54, 880.0), (0.55, 1150.0)]
        return self._format_orderbook(
            token_id or "baseline_token",
            bids,
            asks,
            source="baseline",
            probe_stake_usd=probe_stake_usd,
        )

    @staticmethod
    def _format_orderbook(
        token_id: str,
        bids: list[tuple[float, float]],
        asks: list[tuple[float, float]],
        *,
        source: str,
        probe_stake_usd: float = 50.0,
        rest_rtt_ms: float = 0.0,
    ) -> dict[str, Any]:
        best_bid, bid_sz = bids[0]
        best_ask, ask_sz = asks[0]
        mid = 0.5 * (best_bid + best_ask)
        mpx = microprice(best_bid, best_ask, bid_sz, ask_sz)
        obi = order_book_imbalance([s for _, s in bids], [s for _, s in asks], depth=20)
        arb = check_complement_arbitrage(best_ask, max(0.01, 1.0 - best_bid))
        snipe = anti_snipe_quote_guard([mid * 0.998, mid])
        vwap_info = compute_book_vwap_entry(asks, stake_usd=probe_stake_usd)
        return {
            "token_id": token_id,
            "source": source,
            "best_bid": round(best_bid, 4),
            "best_ask": round(best_ask, 4),
            "mid": round(mid, 4),
            "microprice": round(mpx, 5),
            "tick_size": polymarket_tick_size(mid),
            "spread_cents": round((best_ask - best_bid) * 100.0, 2),
            "vwap_entry": vwap_info,
            "rest_rtt_ms": round(rest_rtt_ms, 2),
            "data_age_seconds": 0.0,
            "obi": obi,
            "complement_check": arb,
            "anti_snipe": snipe,
            "bids": [{"price": round(p, 4), "size": round(s, 2)} for p, s in bids[:10]],
            "asks": [{"price": round(p, 4), "size": round(s, 2)} for p, s in asks[:10]],
            "updated_at": utc_now_iso(),
        }

    def price_btc_window(
        self,
        *,
        spot: float,
        strike: float,
        prices_1m: Sequence[float],
        mins_left: float,
        ask_up: float,
        ask_dn: float,
        chainlink_spot: float | None = None,
        options_iv: float | None = None,
        fee_rate: float = 0.05,
        buffer: float = 0.01,
        student_t_df: float | None = None,
    ) -> dict[str, Any]:
        return evaluate_btc_window(
            spot=spot,
            strike=strike,
            prices_1m=prices_1m,
            mins_left=mins_left,
            ask_up=ask_up,
            ask_dn=ask_dn,
            chainlink_spot=chainlink_spot,
            options_iv=options_iv,
            fee_rate=fee_rate,
            buffer=buffer,
            student_t_df=student_t_df,
        )

    def place_paper_trade(
        self,
        *,
        market_id: str,
        question: str,
        side: str,
        model_prob: float,
        entry_ask: float,
        stake_usd: float | None = None,
        fee_rate: float = 0.05,
        toxic_flow_score: float = 0.0,
    ) -> dict[str, Any]:
        """Record a strictly PAPER prediction-market position sized by fractional binary Kelly."""
        side_u = side.upper().strip()
        if side_u not in {"UP", "DOWN", "YES", "NO"}:
            raise ValueError("side must be UP, DOWN, YES, or NO")
        p = max(0.01, min(0.99, float(model_prob)))
        ask = max(0.01, min(0.99, float(entry_ask)))
        kelly = binary_kelly_size(p, ask, fee_rate=fee_rate, fraction=0.25, max_fraction=0.10)
        summary = self.get_ledger_summary()
        bankroll = max(10.0, float(summary["paper_bankroll_usd"]))
        chosen_stake = (
            max(1.0, min(bankroll * 0.15, float(stake_usd)))
            if stake_usd is not None and stake_usd > 0
            else max(5.0, round(bankroll * max(0.01, kelly["recommended_fraction"]), 2))
        )
        eff_cost = kelly["effective_cost"]
        shares = chosen_stake / max(eff_cost, 1e-4)
        tid = f"poly_paper_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO poly_paper_trades (
                    trade_id, market_id, question, side, model_prob, entry_ask, fee,
                    stake_usd, shares, edge, toxic_flow_score, status, label, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', 'PAPER', ?)
                """,
                (
                    tid,
                    market_id[:64],
                    question[:240],
                    side_u,
                    p,
                    ask,
                    kelly["fee"],
                    round(chosen_stake, 2),
                    round(shares, 4),
                    kelly["net_edge"],
                    round(float(toxic_flow_score), 3),
                    now,
                ),
            )
        return {
            "trade_id": tid,
            "label": "PAPER",
            "side": side_u,
            "stake_usd": round(chosen_stake, 2),
            "shares": round(shares, 4),
            "effective_cost": eff_cost,
            "net_edge": kelly["net_edge"],
            "created_at": now,
        }

    def settle_paper_trade(self, trade_id: str, *, won: bool) -> dict[str, Any]:
        """Settle a PAPER trade against the real market outcome to feed Brier/ECE calibration."""
        now = utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM poly_paper_trades WHERE trade_id = ?", (trade_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown paper trade_id: {trade_id}")
            shares = float(row["shares"])
            stake = float(row["stake_usd"])
            pnl = (shares - stake) if won else (-stake)
            conn.execute(
                """
                UPDATE poly_paper_trades
                SET status = 'SETTLED', outcome_won = ?, pnl_usd = ?, settled_at = ?
                WHERE trade_id = ?
                """,
                (1 if won else 0, round(pnl, 2), now, trade_id),
            )
        return {"trade_id": trade_id, "label": "PAPER", "won": bool(won), "pnl_usd": round(pnl, 2), "settled_at": now}

    def get_ledger_summary(self, *, limit: int = 40) -> dict[str, Any]:
        """Return paper bankroll, open/settled trades, and live Brier/Log-Loss/ECE calibration."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM poly_paper_trades ORDER BY created_at DESC LIMIT ?", (max(1, min(limit, 200)),)
            ).fetchall()
            settled = conn.execute(
                "SELECT model_prob, outcome_won, pnl_usd FROM poly_paper_trades WHERE status = 'SETTLED'"
            ).fetchall()
            open_stake_row = conn.execute(
                "SELECT COALESCE(SUM(stake_usd), 0.0) AS s FROM poly_paper_trades WHERE status = 'OPEN'"
            ).fetchone()

        realized_pnl = sum(float(r["pnl_usd"]) for r in settled)
        open_stake = float(open_stake_row["s"]) if open_stake_row is not None else 0.0
        obs = [(float(r["model_prob"]), bool(r["outcome_won"])) for r in settled]
        cal = calibration_report(obs)
        trades = [
            {
                "trade_id": str(r["trade_id"]),
                "market_id": str(r["market_id"]),
                "question": str(r["question"]),
                "side": str(r["side"]),
                "model_prob": round(float(r["model_prob"]), 4),
                "entry_ask": round(float(r["entry_ask"]), 4),
                "stake_usd": round(float(r["stake_usd"]), 2),
                "edge": round(float(r["edge"]), 4),
                "status": str(r["status"]),
                "outcome_won": None if r["outcome_won"] is None else bool(r["outcome_won"]),
                "pnl_usd": round(float(r["pnl_usd"]), 2),
                "label": str(r["label"]),
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ]
        return {
            "label": "PAPER",
            "armed": False,
            "initial_bankroll_usd": round(self.initial_bankroll, 2),
            "paper_bankroll_usd": round(self.initial_bankroll + realized_pnl, 2),
            "open_stake_usd": round(open_stake, 2),
            "realized_pnl_usd": round(realized_pnl, 2),
            "settled_count": len(settled),
            "calibration": cal,
            "trades": trades,
            "updated_at": utc_now_iso(),
        }
