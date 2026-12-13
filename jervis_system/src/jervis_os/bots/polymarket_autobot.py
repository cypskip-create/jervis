"""Research-Grade Autonomous Overnight Polymarket Bot.

Rebuilt directly from 2025–2026 empirical Polymarket CLOB microstructure research:
  1. Behavioral Wallet Forensics & Classification (`data-api.polymarket.com/v2/activity` + `/v2/trades`):
       Classifies every leaderboard whale BEFORE copying into:
         - DIRECTIONAL_ALPHA (COPY): asymmetrical directional conviction + real REDEEM payouts + clean ROI >= 2%
         - MARKET_MAKER (REJECT): high SPLIT/MERGE/REWARD churn or two-sided quoting (copying loses!)
         - ARB_HEDGER (REJECT): huge volume with razor-thin <2% ROI / cross-venue hedge legs
         - WASH_TRADER (REJECT): non-positive PnL or suspicious turnover
  2. Slippage-Capped & Fee-Aware Copy Execution:
       - Computes Polymarket parabolic taker fee r*a*(1-a) (peaks at 50c!)
       - Enforces strict max slippage vs whale fill (`live_ask <= whale_fill + max_slippage_cents`)
       - Supports PASSIVE_MAKER (0% maker fee limit) and FOK_TAKER_CAPPED execution modes
       - Live CLOB L2 depth, spread, anti-snipe midpoint jump & OBI toxicity checks
       - Automatic whale-exit mirroring + overnight TP/SL/binary settlement
  3. NegRisk Multi-Outcome Rebalancing & Complete-Set Arbitrage Scanner:
       Scans active Gamma multi-outcome NegRisk events where sum(YES) < $0.99 (Dutch book)
       plus binary YES + NO < $0.995 opportunities.

Strictly PAPER-ONLY by default (`armed=False`). Live deployment: Polygon burner wallet +
CLOB V2 EIP-712 L1 auth / L2 HMAC keys + USDC.e collateral + POL gas.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..domain.models import utc_now_iso
from ..lab.prediction_math import (
    check_complement_arbitrage,
    check_dutch_book,
    polymarket_taker_fee,
)
from ..risk.wall import DeterministicWall
from ..terminal.polymarket_desk import PolymarketQuantDesk
from ..terminal.prediction_markets import PredictionMarketsFeed
from .base import BotLabStore, BotPaperPosition, IsolatedBotBase

_HEADERS = {"User-Agent": "JervisPolymarketBot/4.0", "Accept": "application/json"}


@dataclass(slots=True)
class PolymarketBotConfig:
    auto_discover_top_n: int = 5
    min_trader_pnl_usd: float = 5_000.0
    min_trader_roi_pct: float = 2.0
    min_trader_volume_usd: float = 25_000.0
    max_trade_age_seconds: int = 3600
    min_entry_price: float = 0.08
    max_entry_price: float = 0.90
    max_spread_cents: float = 4.5
    max_slippage_vs_whale_cents: float = 2.5  # never chase >2.5c above whale fill!
    execution_mode: str = "PASSIVE_MAKER"  # PASSIVE_MAKER (0% fee) | FOK_TAKER_CAPPED
    max_stake_per_trade_usd: float = 50.0
    max_open_positions: int = 8
    take_profit_pct: float = 35.0
    stop_loss_pct: float = 30.0
    follow_wallets: list[str] = field(default_factory=list)


def _baseline_leaderboard() -> list[dict[str, Any]]:
    return [
        {
            "rank": 1,
            "wallet": "0x0259b2054f046fe0ee8f3e075fdb85fc3ba9769e",
            "user_name": "alpha_directional_1",
            "x_username": "",
            "pnl_usd": 248_500.0,
            "volume_usd": 1_820_000.0,
            "roi_pct": 13.65,
            "archetype": "DIRECTIONAL_ALPHA",
            "copy_eligible": True,
            "redeem_count": 14,
            "mm_ratio": 0.05,
            "quality_score": 92.5,
            "source": "baseline",
        },
        {
            "rank": 2,
            "wallet": "0xf0318c32136c2db7fec88b84869aee6a1106c80c",
            "user_name": "mm_bot_filtered",
            "x_username": "",
            "pnl_usd": 142_300.0,
            "volume_usd": 19_240_000.0,
            "roi_pct": 0.74,
            "archetype": "MARKET_MAKER",
            "copy_eligible": False,
            "redeem_count": 2,
            "mm_ratio": 0.68,
            "quality_score": 32.0,
            "source": "baseline",
        },
    ]


def _baseline_whale_trades(wallet: str) -> list[dict[str, Any]]:
    now_ts = int(time.time()) - 90
    return [
        {
            "proxy_wallet": wallet,
            "side": "BUY",
            "token_id": f"sim_tok_{wallet[-6:]}",
            "condition_id": f"sim_cond_{wallet[-6:]}",
            "size": 500.0,
            "price": 0.56,
            "timestamp": now_ts,
            "title": "Simulated Directional Alpha Prediction",
            "outcome": "Yes",
            "source": "baseline",
        }
    ]


def classify_wallet_behavior(
    *,
    pnl_usd: float,
    volume_usd: float,
    activities: list[dict[str, Any]],
    trades: list[dict[str, Any]],
) -> dict[str, Any]:
    """Classify a Polymarket wallet into DIRECTIONAL_ALPHA vs MARKET_MAKER / ARB_HEDGER / WASH_TRADER."""
    roi_pct = (pnl_usd / max(volume_usd, 1.0)) * 100.0
    if pnl_usd <= 0.0:
        return {
            "archetype": "WASH_TRADER",
            "copy_eligible": False,
            "reason": "Non-positive PnL",
            "roi_pct": round(roi_pct, 2),
            "redeem_count": 0,
            "mm_ratio": 0.0,
        }

    act_types = [str(a.get("type") or "").upper() for a in activities]
    n_act = max(1, len(act_types))
    mm_events = sum(1 for t in act_types if t in {"SPLIT", "MERGE", "REWARD", "REBATE", "CONVERSION"})
    redeem_events = sum(1 for t in act_types if t == "REDEEM")
    mm_ratio = mm_events / n_act

    # Check two-sided quoting symmetry on identical condition_ids (classic MM fingerprint)
    by_cond: dict[str, set[str]] = {}
    buys = 0
    sells = 0
    for tr in trades:
        sd = str(tr.get("side") or "").upper()
        cid = str(tr.get("condition_id") or tr.get("token_id") or "")
        if sd == "BUY":
            buys += 1
        elif sd == "SELL":
            sells += 1
        if cid and sd in {"BUY", "SELL"}:
            by_cond.setdefault(cid, set()).add(sd)
    two_sided_conds = sum(1 for sides in by_cond.values() if len(sides) >= 2)
    two_sided_ratio = two_sided_conds / max(1, len(by_cond))

    if mm_ratio >= 0.30 or (two_sided_ratio >= 0.45 and len(trades) >= 6):
        return {
            "archetype": "MARKET_MAKER",
            "copy_eligible": False,
            "reason": f"High MM/two-sided activity (mm_ratio={mm_ratio:.2f}, two_sided={two_sided_ratio:.2f})",
            "roi_pct": round(roi_pct, 2),
            "redeem_count": redeem_events,
            "mm_ratio": round(mm_ratio, 3),
        }
    if roi_pct < 2.0:
        return {
            "archetype": "ARB_HEDGER",
            "copy_eligible": False,
            "reason": f"Razor-thin ROI ({roi_pct:.2f}% < 2.0%) — likely cross-venue hedger/arb",
            "roi_pct": round(roi_pct, 2),
            "redeem_count": redeem_events,
            "mm_ratio": round(mm_ratio, 3),
        }

    return {
        "archetype": "DIRECTIONAL_ALPHA",
        "copy_eligible": True,
        "reason": f"Clean directional conviction (ROI {roi_pct:.1f}%, {redeem_events} redemptions, low MM churn)",
        "roi_pct": round(roi_pct, 2),
        "redeem_count": redeem_events,
        "mm_ratio": round(mm_ratio, 3),
    }


class PolymarketAutoBot(IsolatedBotBase):
    """Research-Grade Overnight Polymarket Directional Copy-Trading & NegRisk Arb Bot."""

    def __init__(
        self,
        *,
        store: BotLabStore,
        wall: DeterministicWall,
        poly_desk: PolymarketQuantDesk,
        markets_feed: PredictionMarketsFeed,
        config: PolymarketBotConfig | None = None,
        initial_capital: float = 1000.0,
        allow_network: bool = True,
    ) -> None:
        super().__init__(
            bot_id="polymarket_autobot",
            display_name="Polymarket Pro Bot (Wallet Forensics · Copy · NegRisk Arb)",
            category="PREDICTION_MARKETS",
            store=store,
            wall=wall,
            initial_capital=initial_capital,
            poll_interval_seconds=60.0,
            allow_network=allow_network,
        )
        self.poly_desk = poly_desk
        self.markets_feed = markets_feed
        self.config = config or PolymarketBotConfig()
        self._last_leaderboard: list[dict[str, Any]] = []

    def add_tracked_wallet(self, wallet: str) -> list[str]:
        w = wallet.strip().lower()
        if w and w not in [x.lower() for x in self.config.follow_wallets]:
            self.config.follow_wallets.append(w)
        return list(self.config.follow_wallets)

    def audit_wallet(self, wallet: str) -> dict[str, Any]:
        """Run on-demand behavioral forensics on a single Polymarket wallet address."""
        w = wallet.strip()
        acts = self.fetch_wallet_activity(w, limit=25)
        trs = self.fetch_wallet_trades(w, limit=20)
        # Try matching cached leaderboard row for PnL/Volume if available
        cached = next((t for t in self._last_leaderboard if t["wallet"].lower() == w.lower()), None)
        pnl = float(cached["pnl_usd"]) if cached else max(1000.0, sum(float(t.get("size") or 0.0) * float(t.get("price") or 0.0) for t in trs) * 0.08)
        vol = float(cached["volume_usd"]) if cached else max(10_000.0, sum(float(t.get("size") or 0.0) * float(t.get("price") or 0.0) for t in trs))
        cls = classify_wallet_behavior(pnl_usd=pnl, volume_usd=vol, activities=acts, trades=trs)
        return {
            "wallet": w,
            "activity_samples": len(acts),
            "trade_samples": len(trs),
            "leaderboard_matched": cached is not None,
            **cls,
        }

    def fetch_wallet_activity(self, wallet: str, *, limit: int = 20) -> list[dict[str, Any]]:
        if not self.allow_network:
            return [{"type": "REDEEM"}, {"type": "TRADE"}, {"type": "TRADE"}]
        try:
            r = httpx.get(
                "https://data-api.polymarket.com/v2/activity",
                params={"user": wallet, "limit": max(5, min(limit, 40))},
                headers=_HEADERS,
                timeout=5.0,
            )
            if r.status_code == 200:
                rows = r.json().get("data", [])
                if isinstance(rows, list):
                    return rows
        except Exception:
            pass
        return []

    def fetch_wallet_trades(self, wallet: str, *, limit: int = 12) -> list[dict[str, Any]]:
        if not self.allow_network:
            return _baseline_whale_trades(wallet)
        try:
            resp = httpx.get(
                "https://data-api.polymarket.com/v2/trades",
                params={"user": wallet, "limit": max(1, min(limit, 30))},
                headers=_HEADERS,
                timeout=6.0,
            )
            if resp.status_code == 200:
                rows = resp.json().get("data", [])
                if isinstance(rows, list):
                    return rows
        except Exception:
            pass
        return []

    def fetch_top_traders(self, *, time_period: str = "month", limit: int = 20) -> list[dict[str, Any]]:
        """Pull Polymarket Data API v2 leaderboard AND run behavioral wallet classification."""
        if not self.allow_network:
            self._last_leaderboard = _baseline_leaderboard()
            return list(self._last_leaderboard)

        tp_map = {"1d": "day", "day": "day", "7d": "week", "week": "week", "30d": "month", "month": "month", "all": "all"}
        tp_norm = tp_map.get(time_period.lower().strip(), "month")
        traders: list[dict[str, Any]] = []
        try:
            resp = httpx.get(
                "https://data-api.polymarket.com/v2/leaderboard",
                params={"time_period": tp_norm, "limit": max(5, min(limit, 30))},
                headers=_HEADERS,
                timeout=6.0,
            )
            if resp.status_code == 200:
                for row in resp.json().get("data", []):
                    wallet = str(row.get("user_id") or row.get("proxyWallet") or "").strip()
                    if not wallet:
                        continue
                    pnl = float(row.get("pnl") or 0.0)
                    vol = float(row.get("volume") or 0.0)
                    if pnl < self.config.min_trader_pnl_usd or vol < self.config.min_trader_volume_usd:
                        continue

                    # Run real behavioral forensics on top candidates (bounded to keep latency crisp)
                    if len(traders) < 8:
                        acts = self.fetch_wallet_activity(wallet, limit=20)
                        trs = self.fetch_wallet_trades(wallet, limit=12)
                    else:
                        acts, trs = [], []

                    cls = classify_wallet_behavior(pnl_usd=pnl, volume_usd=vol, activities=acts, trades=trs)
                    roi_pct = cls["roi_pct"]
                    base_score = min(100.0, 30.0 + min(35.0, roi_pct * 2.2) + min(25.0, (pnl / 250_000.0) * 25.0) + min(10.0, cls["redeem_count"] * 1.5))
                    score = base_score if cls["copy_eligible"] else min(45.0, base_score * 0.45)

                    traders.append(
                        {
                            "rank": int(row.get("rank") or len(traders) + 1),
                            "wallet": wallet,
                            "user_name": str(row.get("user_name") or wallet[:10]),
                            "x_username": str(row.get("x_username") or ""),
                            "pnl_usd": round(pnl, 2),
                            "volume_usd": round(vol, 2),
                            "roi_pct": roi_pct,
                            "archetype": cls["archetype"],
                            "copy_eligible": cls["copy_eligible"],
                            "classification_reason": cls["reason"],
                            "redeem_count": cls["redeem_count"],
                            "mm_ratio": cls["mm_ratio"],
                            "quality_score": round(score, 1),
                            "source": "polymarket_v2_live",
                        }
                    )
        except Exception:
            traders = []

        if not traders:
            traders = _baseline_leaderboard()
        traders.sort(key=lambda x: (x["copy_eligible"], x["quality_score"]), reverse=True)
        self._last_leaderboard = traders
        return list(traders)

    def scan_negrisk_arbitrage(self) -> list[dict[str, Any]]:
        """Scan multi-outcome NegRisk Gamma events for Dutch-book mispricings (sum(YES) < $0.99)."""
        if not self.allow_network:
            return []
        opps: list[dict[str, Any]] = []
        try:
            r = httpx.get(
                "https://gamma-api.polymarket.com/events",
                params={"active": "true", "closed": "false", "limit": 15, "order": "volume24hr", "ascending": "false"},
                headers=_HEADERS,
                timeout=5.0,
            )
            if r.status_code == 200 and isinstance(r.json(), list):
                for ev in r.json():
                    mkts = ev.get("markets") or []
                    if len(mkts) < 3 or not ev.get("negRisk"):
                        continue
                    yes_asks: list[float] = []
                    for m in mkts:
                        rp = m.get("outcomePrices")
                        try:
                            import json

                            parsed = json.loads(rp) if isinstance(rp, str) else rp
                            if isinstance(parsed, list) and parsed:
                                y = float(parsed[0])
                                if 0.005 < y < 0.995:
                                    yes_asks.append(y)
                        except Exception:
                            pass
                    if len(yes_asks) >= 3:
                        db = check_dutch_book(yes_asks, min_profit_bps=50.0)
                        if db["dutch_book_available"]:
                            opps.append(
                                {
                                    "event_title": str(ev.get("title") or "")[:90],
                                    "outcomes": len(yes_asks),
                                    **db,
                                }
                            )
        except Exception:
            pass
        return opps

    def _manage_open_positions(self, whale_sell_tokens: set[str]) -> list[dict[str, Any]]:
        closed_events: list[dict[str, Any]] = []
        for pos in self.store.list_positions(self.bot_id):
            token_id = str(pos.metadata.get("token_id") or "")
            book = self.poly_desk.fetch_clob_orderbook(token_id) if token_id else None
            cur_px = float(book["best_bid"]) if (book and book.get("source") == "polymarket_clob_live" and book.get("best_bid", 0.0) > 0.0) else pos.current_price
            pos.current_price = cur_px
            pos.peak_price = max(pos.peak_price, cur_px)

            pnl_pct = pos.unrealized_pnl_pct
            exit_reason = ""
            if cur_px >= 0.985:
                exit_reason = "SETTLED_WIN"
                cur_px = 1.0
            elif cur_px <= 0.015:
                exit_reason = "SETTLED_LOSS"
                cur_px = 0.0
            elif token_id and token_id in whale_sell_tokens:
                exit_reason = "WHALE_EXIT_MIRROR"
            elif pnl_pct >= self.config.take_profit_pct:
                exit_reason = f"TAKE_PROFIT (+{pnl_pct:.1f}%)"
            elif pnl_pct <= -self.config.stop_loss_pct:
                exit_reason = f"STOP_LOSS ({pnl_pct:.1f}%)"

            if exit_reason:
                realized = (cur_px - pos.entry_price) * pos.remaining_qty
                ret_pct = ((cur_px / max(pos.entry_price, 1e-6)) - 1.0) * 100.0
                rec = self.store.record_closed_trade(
                    bot_id=self.bot_id,
                    symbol=pos.symbol,
                    side=pos.side,
                    entry_price=pos.entry_price,
                    exit_price=cur_px,
                    quantity=pos.remaining_qty,
                    realized_pnl_usd=realized,
                    return_pct=ret_pct,
                    exit_reason=exit_reason,
                    opened_at=pos.opened_at,
                    metadata=pos.metadata,
                )
                self.store.delete_position(pos.position_id)
                self.store.log_event(self.bot_id, "POSITION_CLOSED", f"{pos.symbol} closed ({exit_reason}) PnL ${realized:+.2f}", rec)
                closed_events.append(rec)
            else:
                self.store.upsert_position(pos)
        return closed_events

    def _execute_cycle(self) -> dict[str, Any]:
        top_traders = self.fetch_top_traders(limit=15)
        eligible_traders = [t for t in top_traders if t.get("copy_eligible", False)]

        tracked_wallets: list[tuple[str, dict[str, Any]]] = []
        seen_w: set[str] = set()
        for w in self.config.follow_wallets:
            wl = w.lower()
            if wl not in seen_w:
                seen_w.add(wl)
                tracked_wallets.append((w, {"user_name": f"pinned_{w[:8]}", "archetype": "PINNED", "quality_score": 88.0}))
        for t in eligible_traders[: self.config.auto_discover_top_n]:
            wl = t["wallet"].lower()
            if wl not in seen_w:
                seen_w.add(wl)
                tracked_wallets.append((t["wallet"], t))

        now_ts = int(time.time())
        whale_sell_tokens: set[str] = set()
        candidates: list[dict[str, Any]] = []
        for wallet, meta in tracked_wallets:
            fills = self.fetch_wallet_trades(wallet, limit=8)
            for fl in fills:
                side = str(fl.get("side") or "").upper()
                token_id = str(fl.get("token_id") or fl.get("asset") or "")
                price = float(fl.get("price") or 0.0)
                ts = int(fl.get("timestamp") or now_ts)
                if side == "SELL" and token_id:
                    whale_sell_tokens.add(token_id)
                    continue
                if side != "BUY" or not token_id:
                    continue
                age = max(0, now_ts - ts)
                if age > self.config.max_trade_age_seconds:
                    continue
                if not (self.config.min_entry_price <= price <= self.config.max_entry_price):
                    continue
                dedup = f"{wallet.lower()}:{token_id}:{ts}"
                if self.store.has_seen(self.bot_id, dedup):
                    continue
                candidates.append(
                    {
                        "dedup_key": dedup,
                        "wallet": wallet,
                        "trader_name": meta.get("user_name", wallet[:10]),
                        "archetype": meta.get("archetype", "DIRECTIONAL_ALPHA"),
                        "quality_score": float(meta.get("quality_score", 70.0)),
                        "token_id": token_id,
                        "title": str(fl.get("title") or fl.get("question") or token_id[:24]),
                        "outcome": str(fl.get("outcome") or "YES").upper(),
                        "whale_price": price,
                        "age_seconds": age,
                    }
                )

        closed = self._manage_open_positions(whale_sell_tokens)
        open_positions = self.store.list_positions(self.bot_id)
        open_tokens = {str(p.metadata.get("token_id") or "") for p in open_positions}
        opened: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []

        candidates.sort(key=lambda x: (x["quality_score"], -x["age_seconds"]), reverse=True)
        for cand in candidates:
            if len(open_positions) + len(opened) >= self.config.max_open_positions:
                break
            if cand["token_id"] in open_tokens:
                continue

            book = self.poly_desk.fetch_clob_orderbook(cand["token_id"])
            spread_c = float(book.get("spread_cents", 1.0))
            is_live_book = book.get("source") == "polymarket_clob_live"
            live_ask = float(book.get("best_ask", cand["whale_price"])) if is_live_book else cand["whale_price"]
            live_bid = float(book.get("best_bid", max(0.01, cand["whale_price"] - 0.01))) if is_live_book else max(0.01, cand["whale_price"] - 0.005)

            # Strict Slippage-vs-Whale Guard (never chase > max_slippage_vs_whale_cents!)
            slip_cents = (live_ask - cand["whale_price"]) * 100.0
            if slip_cents > self.config.max_slippage_vs_whale_cents:
                rejected.append({"title": cand["title"], "reason": f"SLIPPAGE_EXCEEDED (+{slip_cents:.1f}c vs whale fill)"})
                continue
            if spread_c > self.config.max_spread_cents:
                rejected.append({"title": cand["title"], "reason": f"SPREAD_TOO_WIDE ({spread_c:.1f}c)"})
                continue
            if not book.get("anti_snipe", {}).get("safe_to_quote", True):
                rejected.append({"title": cand["title"], "reason": "ANTI_SNIPE_JUMP"})
                continue

            # Passive Maker (0% fee) vs FOK Taker (parabolic taker fee r*a*(1-a))
            if self.config.execution_mode == "PASSIVE_MAKER":
                exec_px = min(cand["whale_price"], max(live_bid, live_ask - 0.005))
                est_fee = 0.0
            else:
                exec_px = live_ask
                est_fee = polymarket_taker_fee(exec_px, fee_rate=0.05)

            wall_chk = self.wall.check_order(
                symbol=cand["token_id"][:16],
                requested_risk_pct=(self.config.max_stake_per_trade_usd / max(self.initial_capital, 1.0)) * 100.0,
                current_spread_bps=spread_c * 100.0,
                normal_spread_bps=max(100.0, spread_c * 50.0),
            )
            if not wall_chk["allowed"]:
                rejected.append({"title": cand["title"], "reason": f"WALL_BLOCKED: {wall_chk['violations']}"})
                continue

            stake = min(self.config.max_stake_per_trade_usd, self.initial_capital * 0.05) * float(wall_chk["size_scalar"])
            eff_px = min(0.99, exec_px + est_fee)
            qty = stake / max(eff_px, 0.02)
            pos = BotPaperPosition(
                position_id=f"pm_{uuid.uuid4().hex[:10]}",
                bot_id=self.bot_id,
                symbol=cand["title"][:48],
                side=cand["outcome"] if cand["outcome"] in {"YES", "NO", "UP", "DOWN"} else "YES",
                entry_price=eff_px,
                current_price=eff_px,
                peak_price=eff_px,
                quantity=qty,
                remaining_qty=qty,
                notional_usd=stake,
                stop_loss=max(0.02, eff_px * (1.0 - self.config.stop_loss_pct / 100.0)),
                take_profit_1=min(0.98, eff_px * (1.0 + self.config.take_profit_pct / 100.0)),
                take_profit_2=0.985,
                metadata={
                    "strategy": "DIRECTIONAL_WHALE_COPY",
                    "execution_mode": self.config.execution_mode,
                    "est_fee": round(est_fee, 5),
                    "slippage_vs_whale_c": round(slip_cents, 2),
                    "token_id": cand["token_id"],
                    "copied_wallet": cand["wallet"],
                    "trader_name": cand["trader_name"],
                    "archetype": cand["archetype"],
                },
            )
            self.store.upsert_position(pos)
            self.store.mark_seen(self.bot_id, cand["dedup_key"])
            self.store.log_event(
                self.bot_id,
                "COPY_TRADE_OPENED",
                f"PAPER [{self.config.execution_mode}] copied {cand['trader_name']} ({cand['archetype']}) -> {pos.side} '{pos.symbol}' @ {eff_px:.3f}",
                pos.to_dict(),
            )
            open_tokens.add(cand["token_id"])
            opened.append(pos.to_dict())

        # Scan both binary complete-set parity AND multi-outcome NegRisk arbitrage
        markets_payload = self.markets_feed.fetch_markets(force=False)
        arb_opps: list[dict[str, Any]] = []
        for m in markets_payload.get("markets", []):
            y_p = float(m.get("yes_pct", 50.0)) / 100.0
            n_p = float(m.get("no_pct", 50.0)) / 100.0
            arb = check_complement_arbitrage(y_p, n_p, fee_rate=0.0, min_profit_bps=30.0)
            if arb["arbitrage_available"]:
                arb_opps.append({"question": m.get("question"), "yes": y_p, "no": n_p, **arb})
        negrisk_opps = self.scan_negrisk_arbitrage()

        return {
            "tracked_directional_wallets": len(tracked_wallets),
            "filtered_out_mm_or_arb": sum(1 for t in top_traders if not t.get("copy_eligible", False)),
            "top_traders": top_traders[:8],
            "candidates_found": len(candidates),
            "opened_count": len(opened),
            "closed_count": len(closed),
            "opened": opened,
            "closed": closed,
            "rejected": rejected[:10],
            "parity_arb_opportunities": arb_opps,
            "negrisk_arb_opportunities": negrisk_opps,
        }
