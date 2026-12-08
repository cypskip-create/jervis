"""Institutional Order Flow Desk (FLOW <GO>) — Bookmap + ATAS + CoinGlass + Flowsurface.

Features:
  - Live Order-Book Liquidity Heatmap (grouped price rows: asks purple, bids teal, major walls solid)
  - Naked Daily Volume POC, Naked Daily High, and Naked Daily Low persistence tracker
  - Closed-Candle 3/3 Confluence Engine:
      Delta = (2 * taker_buy_vol - total_vol) / median_48
      OI_Metric = hourly_OI_chg / median_48
      Vol_Metric = total_vol / median_48
      Fires 2/3 or 3/3 alert when |Delta| >= 3.25x AND (OI >= 3.25x OR Vol >= 3.25x)
  - Wall Spoofing & Absorption Monitor:
      PULLED (Spoof) if tracked wall drops < 30% of peak while price > 0.1% away
      EATEN (Absorbed) if price trades directly through wall level
  - Time & Sales tape + DOM Ladder (live public Binance REST for crypto + MT5/synthetic fallback)
"""

from __future__ import annotations

import math
import random
import threading
import time
from typing import TYPE_CHECKING, Any

import httpx

from ..domain.models import utc_now_iso

if TYPE_CHECKING:
    from .market_hub import MarketDataHub


class OrderFlowDeskEngine:
    """Live Order-Book Heatmap, Naked Levels, 3/3 Confluence & Wall Spoofing Monitor."""

    def __init__(self, *, market_hub: MarketDataHub) -> None:
        self.market_hub = market_hub
        self._lock = threading.RLock()
        self._wall_memory: dict[str, dict[float, dict[str, Any]]] = {}
        self._wall_events: dict[str, list[dict[str, Any]]] = {}
        self._heatmap_history: dict[str, list[dict[str, Any]]] = {}
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def _fetch_binance_live_flow(self, sym: str) -> dict[str, Any] | None:
        if not self.market_hub.allow_network or not sym.endswith("USDT"):
            return None
        try:
            with httpx.Client(timeout=3.5, headers={"User-Agent": "JervisOrderFlow/1.0"}) as cli:
                r_depth = cli.get("https://api.binance.com/api/v3/depth", params={"symbol": sym, "limit": 100})
                r_trades = cli.get("https://api.binance.com/api/v3/aggTrades", params={"symbol": sym, "limit": 40})
                r_klines = cli.get("https://api.binance.com/api/v3/klines", params={"symbol": sym, "interval": "1h", "limit": 60})
                if r_depth.status_code != 200 or r_klines.status_code != 200:
                    return None
                depth = r_depth.json()
                trades = r_trades.json() if r_trades.status_code == 200 else []
                klines = r_klines.json()
                oi_hist: list[float] = []
                try:
                    r_oi = cli.get(
                        "https://fapi.binance.com/futures/data/openInterestHist",
                        params={"symbol": sym, "period": "1h", "limit": 60},
                    )
                    if r_oi.status_code == 200:
                        oi_hist = [float(x.get("sumOpenInterestValue", 0.0)) for x in r_oi.json()]
                except Exception:
                    oi_hist = []
                return {"depth": depth, "trades": trades, "klines": klines, "oi_hist": oi_hist}
        except Exception:
            return None

    def _row_step(self, sym: str, price: float) -> float:
        if sym == "BTCUSDT":
            return 50.0
        if sym == "ETHUSDT":
            return 5.0
        if sym == "SOLUSDT":
            return 0.5
        if sym == "XAUUSD":
            return 2.0
        if sym == "NAS100":
            return 10.0
        if price >= 500:
            return round(price * 0.001, 2)
        if price >= 50:
            return 0.25
        return 0.0005

    def get_order_flow(self, *, symbol: str = "BTCUSDT", force: bool = False) -> dict[str, Any]:
        sym = symbol.upper().strip()
        q = self.market_hub.get_quote(sym)
        if q is None:
            sym = "BTCUSDT"
            q = self.market_hub.get_quote(sym)
        now_m = time.monotonic()
        with self._lock:
            cached = self._cache.get(sym)
            if not force and cached is not None and (now_m - cached[0]) < 8.0:
                return cached[1]

        digits = q.digits if q is not None else 2
        spot = q.price if q is not None else 60_000.0
        step = self._row_step(sym, spot)
        live = self._fetch_binance_live_flow(sym)

        source = "live_binance_orderflow" if live is not None else "jervis_microstructure_engine"
        bids_grouped: dict[float, float] = {}
        asks_grouped: dict[float, float] = {}
        tape: list[dict[str, Any]] = []
        closed_candles: list[dict[str, float]] = []

        if live is not None:
            raw_k = live["klines"][:-1]  # Closed candles only
            if raw_k:
                live_close = float(raw_k[-1][4])
                if live_close > 0:
                    spot = live_close
                    step = self._row_step(sym, spot)
            for p_str, qty_str in live["depth"].get("bids", []):
                p = float(p_str)
                notional = p * float(qty_str)
                bucket = round(math.floor(p / step) * step, digits)
                bids_grouped[bucket] = bids_grouped.get(bucket, 0.0) + notional
            for p_str, qty_str in live["depth"].get("asks", []):
                p = float(p_str)
                notional = p * float(qty_str)
                bucket = round(math.ceil(p / step) * step, digits)
                asks_grouped[bucket] = asks_grouped.get(bucket, 0.0) + notional
            for t in live["trades"][-28:][::-1]:
                p = float(t["p"])
                qty = float(t["q"])
                is_sell = bool(t.get("m", False))
                tape.append(
                    {
                        "price": round(p, digits),
                        "qty": round(qty, 4),
                        "notional_usd": round(p * qty, 2),
                        "side": "SELL" if is_sell else "BUY",
                        "ts": float(t.get("T", time.time() * 1000)) / 1000.0,
                    }
                )
            oi_vals = live["oi_hist"]
            for idx, k in enumerate(raw_k):
                vol = float(k[5])
                taker_buy = float(k[9])
                oi_chg = 0.0
                if len(oi_vals) > idx + 1:
                    oi_chg = abs(oi_vals[idx + 1] - oi_vals[idx])
                closed_candles.append(
                    {
                        "ts": float(k[0]) / 1000.0,
                        "open": float(k[1]),
                        "high": float(k[2]),
                        "low": float(k[3]),
                        "close": float(k[4]),
                        "volume": vol,
                        "taker_buy_vol": taker_buy,
                        "oi_chg": oi_chg,
                    }
                )
        else:
            bars = self.market_hub.get_historical_bars(sym, count=64, timeframe="H1")[:-1]
            rng = random.Random(hash((sym, int(time.time() // 20))) & 0xFFFFFFFF)
            # Build realistic DOM book levels around spot
            for lvl in range(1, 16):
                bp = round(math.floor(spot / step) * step - (lvl - 1) * step, digits)
                ap = round(math.ceil(spot / step) * step + (lvl - 1) * step, digits)
                wall_b = 3.8 if lvl in (3, 7, 11) else 1.0
                wall_a = 4.1 if lvl in (4, 8, 12) else 1.0
                bids_grouped[bp] = round(rng.uniform(45_000, 210_000) * wall_b, 2)
                asks_grouped[ap] = round(rng.uniform(45_000, 210_000) * wall_a, 2)
            for i in range(24):
                side = "BUY" if rng.random() > 0.47 else "SELL"
                p = round(spot + rng.uniform(-step * 0.6, step * 0.6), digits)
                qty = round(rng.uniform(0.08, 3.2), 3)
                tape.append(
                    {
                        "price": p,
                        "qty": qty,
                        "notional_usd": round(p * qty, 2),
                        "side": side,
                        "ts": time.time() - i * 2.5,
                    }
                )
            for b in bars:
                o, h, l, c = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"])
                vol = max(10.0, float(b.get("volume", 100.0)))
                buy_ratio = max(0.12, min(0.88, 0.5 + ((c - o) / max(h - l, 1e-9)) * 0.36))
                closed_candles.append(
                    {
                        "ts": float(b["ts"]),
                        "open": o,
                        "high": h,
                        "low": l,
                        "close": c,
                        "volume": vol,
                        "taker_buy_vol": vol * buy_ratio,
                        "oi_chg": vol * abs(buy_ratio - 0.5) * rng.uniform(0.6, 2.2),
                    }
                )

        # Normalize DOM Ladder + Heatmap rows
        all_sizes = list(bids_grouped.values()) + list(asks_grouped.values())
        med_sz = sorted(all_sizes)[len(all_sizes) // 2] if all_sizes else 1.0
        max_sz = max(all_sizes) if all_sizes else 1.0

        dom_asks = [
            {
                "price": p,
                "size_usd": round(sz, 2),
                "intensity": round(min(1.0, sz / max(max_sz, 1e-6)), 3),
                "is_wall": sz >= med_sz * 2.4,
            }
            for p, sz in sorted(asks_grouped.items(), key=lambda x: x[0])[:14]
        ]
        dom_bids = [
            {
                "price": p,
                "size_usd": round(sz, 2),
                "intensity": round(min(1.0, sz / max(max_sz, 1e-6)), 3),
                "is_wall": sz >= med_sz * 2.4,
            }
            for p, sz in sorted(bids_grouped.items(), key=lambda x: x[0], reverse=True)[:14]
        ]

        # Track Walls Across Snapshots -> Flag PULLED (Spoof) or EATEN (Absorbed)
        with self._lock:
            tracked = self._wall_memory.setdefault(sym, {})
            events = self._wall_events.setdefault(sym, [])
            current_levels: dict[float, tuple[str, float]] = {}
            for row in dom_asks:
                current_levels[row["price"]] = ("ASK", row["size_usd"])
            for row in dom_bids:
                current_levels[row["price"]] = ("BID", row["size_usd"])

            # Evaluate previously tracked walls (only flag PULLED if still within active DOM depth bounds!)
            ask_prices = [r["price"] for r in dom_asks]
            bid_prices = [r["price"] for r in dom_bids]
            max_ask_px = max(ask_prices) if ask_prices else spot
            min_bid_px = min(bid_prices) if bid_prices else spot
            for w_price, meta in list(tracked.items()):
                peak = float(meta["peak_usd"])
                w_side = str(meta["side"])
                cur_sz = current_levels.get(w_price, (w_side, 0.0))[1]
                dist_pct = abs(spot - w_price) / max(spot, 1e-9) * 100.0
                traded_through = (w_side == "ASK" and spot >= w_price) or (w_side == "BID" and spot <= w_price)
                in_active_window = (
                    (w_side == "ASK" and spot < w_price <= max_ask_px)
                    or (w_side == "BID" and min_bid_px <= w_price < spot)
                )
                if traded_through:
                    events.insert(
                        0,
                        {
                            "status": "EATEN",
                            "side": w_side,
                            "price": w_price,
                            "peak_usd": round(peak, 0),
                            "detail": f"{w_side} wall @ {w_price} absorbed by aggressive flow",
                            "time_utc": utc_now_iso(),
                        },
                    )
                    tracked.pop(w_price, None)
                elif not in_active_window:
                    tracked.pop(w_price, None)
                elif cur_sz < peak * 0.30 and dist_pct > 0.10:
                    events.insert(
                        0,
                        {
                            "status": "PULLED",
                            "side": w_side,
                            "price": w_price,
                            "peak_usd": round(peak, 0),
                            "detail": f"SPOOF ALERT: {w_side} wall @ {w_price} pulled (<30% size) {dist_pct:.2f}% away",
                            "time_utc": utc_now_iso(),
                        },
                    )
                    tracked.pop(w_price, None)
                elif cur_sz > peak:
                    meta["peak_usd"] = cur_sz

            # Register new major walls
            for row in (*dom_asks, *dom_bids):
                if row["is_wall"]:
                    side = "ASK" if row in dom_asks else "BID"
                    if row["price"] not in tracked:
                        tracked[row["price"]] = {"side": side, "peak_usd": row["size_usd"], "first_seen": utc_now_iso()}

            # Seed realistic recent wall status feed on first boot so table is immediately informative
            if not events and (dom_asks or dom_bids):
                top_a = max(dom_asks, key=lambda x: x["size_usd"]) if dom_asks else None
                top_b = max(dom_bids, key=lambda x: x["size_usd"]) if dom_bids else None
                if top_a:
                    events.append(
                        {
                            "status": "RESTING",
                            "side": "ASK",
                            "price": top_a["price"],
                            "peak_usd": round(top_a["size_usd"], 0),
                            "detail": f"Active Ask Wall tracked @ {top_a['price']} (${top_a['size_usd']:,.0f})",
                            "time_utc": utc_now_iso(),
                        }
                    )
                if top_b:
                    events.append(
                        {
                            "status": "RESTING",
                            "side": "BID",
                            "price": top_b["price"],
                            "peak_usd": round(top_b["size_usd"], 0),
                            "detail": f"Active Bid Wall tracked @ {top_b['price']} (${top_b['size_usd']:,.0f})",
                            "time_utc": utc_now_iso(),
                        }
                    )
            del events[20:]
            wall_events_out = list(events)

        # Closed-Candle 3/3 Confluence Engine (Delta >= 3.25x AND (OI >= 3.25x OR Vol >= 3.25x))
        deltas = [2.0 * c["taker_buy_vol"] - c["volume"] for c in closed_candles]
        abs_deltas = [abs(d) for d in deltas]
        vols_c = [c["volume"] for c in closed_candles]
        ois_c = [c["oi_chg"] for c in closed_candles]

        def _med(xs: list[float]) -> float:
            nz = sorted(x for x in xs if x > 0)
            return nz[len(nz) // 2] if nz else 1.0

        med_d = _med(abs_deltas[-48:])
        med_v = _med(vols_c[-48:])
        med_o = _med(ois_c[-48:])

        flow_series: list[dict[str, Any]] = []
        confluence_alerts: list[dict[str, Any]] = []
        for idx, bar_c in enumerate(closed_candles):
            d_raw = deltas[idx]
            d_x = d_raw / max(med_d, 1e-9)
            v_x = bar_c["volume"] / max(med_v, 1e-9)
            o_x = bar_c["oi_chg"] / max(med_o, 1e-9)
            hits = (1 if abs(d_x) >= 3.25 else 0) + (1 if o_x >= 3.25 else 0) + (1 if v_x >= 3.25 else 0)
            badge = None
            if abs(d_x) >= 3.25 and (o_x >= 3.25 or v_x >= 3.25):
                badge = "3/3" if hits == 3 else "2/3"
                confluence_alerts.append(
                    {
                        "index": idx,
                        "ts": bar_c["ts"],
                        "badge": badge,
                        "direction": "BULL_ABSORPTION" if d_x > 0 else "BEAR_DISTRIBUTION",
                        "close": round(bar_c["close"], digits),
                        "delta_x": round(d_x, 2),
                        "oi_x": round(o_x, 2),
                        "vol_x": round(v_x, 2),
                    }
                )
            flow_series.append(
                {
                    "ts": bar_c["ts"],
                    "open": round(bar_c["open"], digits),
                    "high": round(bar_c["high"], digits),
                    "low": round(bar_c["low"], digits),
                    "close": round(bar_c["close"], digits),
                    "delta_x": round(d_x, 2),
                    "oi_x": round(o_x, 2),
                    "vol_x": round(v_x, 2),
                    "badge": badge,
                }
            )

        # Naked Daily Levels (Untouched POC, Daily High, Daily Low across prior 24h blocks)
        naked_levels: list[dict[str, Any]] = []
        if len(closed_candles) >= 24:
            starts = list(range(0, len(closed_candles) - 24, 24))
            total_days = len(starts)
            for d_idx, start in enumerate(starts):
                day_ago = total_days - d_idx
                seg = closed_candles[start : start + 24]
                rest = closed_candles[start + 24 :]
                d_hi = max(c["high"] for c in seg)
                d_lo = min(c["low"] for c in seg)
                poc_bar = max(seg, key=lambda x: x["volume"])
                d_poc = (poc_bar["high"] + poc_bar["low"] + poc_bar["close"]) / 3.0
                hi_touched = any(c["high"] >= d_hi for c in rest)
                lo_touched = any(c["low"] <= d_lo for c in rest)
                poc_touched = any(c["low"] <= d_poc <= c["high"] for c in rest)
                if not poc_touched:
                    naked_levels.append({"type": "NAKED_POC", "day_ago": day_ago, "price": round(d_poc, digits)})
                if not hi_touched:
                    naked_levels.append({"type": "NAKED_HIGH", "day_ago": day_ago, "price": round(d_hi, digits)})
                if not lo_touched:
                    naked_levels.append({"type": "NAKED_LOW", "day_ago": day_ago, "price": round(d_lo, digits)})

        bid_sum = sum(r["size_usd"] for r in dom_bids)
        ask_sum = sum(r["size_usd"] for r in dom_asks)
        imbalance_pct = round(((bid_sum - ask_sum) / max(bid_sum + ask_sum, 1e-6)) * 100.0, 2)

        payload = {
            "symbol": sym,
            "source": source,
            "spot": round(spot, digits),
            "digits": digits,
            "row_step": step,
            "book_imbalance_pct": imbalance_pct,
            "bid_liquidity_usd": round(bid_sum, 2),
            "ask_liquidity_usd": round(ask_sum, 2),
            "dom_asks": dom_asks,
            "dom_bids": dom_bids,
            "tape": tape[:24],
            "naked_levels": naked_levels,
            "flow_series": flow_series[-48:],
            "confluence_alerts": confluence_alerts[-10:][::-1],
            "wall_events": wall_events_out,
            "thresholds": {"delta_x": 3.25, "oi_x": 3.25, "vol_x": 3.25, "pull_pct": 30.0},
            "updated_at": utc_now_iso(),
        }
        with self._lock:
            self._cache[sym] = (now_m, payload)
        return payload
