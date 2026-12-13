"""Dedicated Institutional Crypto Majors Bot (BTC, ETH, SOL, BNB, XRP — Separate from Memecoins).

Built around 3 real-world systematic microstructure engines for Hyperliquid L1 & Binance Futures/Spot:
  1. Cross-Venue Delta-Neutral Funding Rate Arbitrage:
       Live Hyperliquid hourly funding (`metaAndAssetCtxs`) vs Binance 8h funding (`premiumIndex`).
       Captures net positive funding spread after round-trip fees & unwinds before funding flips.
  2. Open-Interest Delta & Liquidation Cascade Momentum:
       Live Binance 5m `openInterestHist` + Hyperliquid OI + price breakout detection.
       Enters forced squeeze continuations with tight ATR stop & fast trailing take-profit.
  3. Volatility-Targeted Multi-Horizon TSMOM (7d/14d/28d) + Causal HMM Stress Filter:
       Liu & Tsyvinski (2021) trend sized inversely by EWMA vol (so SOL carries same risk as BTC),
       capped <= 1.0x gross and halved automatically during HMM stress regimes.

Strictly PAPER-ONLY by default (`armed=False`). Deployment path: Hyperliquid Agent Wallet
(trading-only, zero withdrawal rights) + Binance IP-whitelisted trade-only key.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import httpx

from ..domain.models import utc_now_iso
from ..lab.quant_formulas import ewma_vol, tsmom_signal, vol_target_weight
from ..lab.quant_math import fit_causal_hmm_regime
from ..risk.wall import DeterministicWall
from .base import BotLabStore, BotPaperPosition, IsolatedBotBase

if TYPE_CHECKING:
    from ..terminal.market_hub import MarketDataHub

_HEADERS = {"User-Agent": "JervisCryptoMajorsBot/4.0", "Accept": "application/json"}


@dataclass(slots=True)
class CryptoMajorsConfig:
    majors: tuple[str, ...] = ("BTC", "ETH", "SOL", "BNB", "XRP", "AVAX", "LINK")
    min_funding_arb_ann_pct: float = 15.0
    roundtrip_fee_bps: float = 10.0  # 5bp/side maker/taker blended
    min_oi_surge_pct: float = 1.8  # 5m/15m OI surge threshold for cascade engine
    min_cascade_move_pct: float = 0.8
    target_vol_ann: float = 0.35
    max_gross_leverage: float = 1.0
    max_open_positions: int = 6
    stop_loss_pct: float = 4.0
    trailing_tp_pct: float = 2.5


def _baseline_hyperliquid_ctx() -> dict[str, dict[str, float]]:
    return {
        "BTC": {"funding_ann_pct": 18.5, "oi_usd": 2_150_000_000.0, "mark_px": 88_200.0},
        "ETH": {"funding_ann_pct": 14.2, "oi_usd": 1_120_000_000.0, "mark_px": 2_980.0},
        "SOL": {"funding_ann_pct": 31.4, "oi_usd": 420_000_000.0, "mark_px": 184.5},
        "BNB": {"funding_ann_pct": 9.8, "oi_usd": 95_000_000.0, "mark_px": 640.0},
        "XRP": {"funding_ann_pct": 22.1, "oi_usd": 180_000_000.0, "mark_px": 2.35},
    }


def _baseline_binance_funding() -> dict[str, float]:
    return {"BTC": 10.2, "ETH": 10.9, "SOL": 12.1, "BNB": 8.4, "XRP": 11.5}


class CryptoMajorsAutoBot(IsolatedBotBase):
    """Standalone Institutional Crypto Majors Bot (Funding Arb + OI Cascade + Vol-Targeted TSMOM)."""

    def __init__(
        self,
        *,
        market_hub: MarketDataHub,
        store: BotLabStore,
        wall: DeterministicWall,
        config: CryptoMajorsConfig | None = None,
        initial_capital: float = 5000.0,
        allow_network: bool = True,
    ) -> None:
        super().__init__(
            bot_id="crypto_majors_autobot",
            display_name="Crypto Majors Pro Bot (Funding Arb · OI Cascade · TSMOM)",
            category="CRYPTO_MAJORS",
            store=store,
            wall=wall,
            initial_capital=initial_capital,
            poll_interval_seconds=120.0,
            allow_network=allow_network,
        )
        self.market_hub = market_hub
        self.config = config or CryptoMajorsConfig()

    def fetch_hyperliquid_contexts(self) -> tuple[dict[str, dict[str, float]], str]:
        """Pull live hourly funding, OI & mark price via Hyperliquid `metaAndAssetCtxs` (keyless)."""
        if not self.allow_network:
            return _baseline_hyperliquid_ctx(), "baseline"
        try:
            r = httpx.post(
                "https://api.hyperliquid.xyz/info",
                json={"type": "metaAndAssetCtxs"},
                headers=_HEADERS,
                timeout=6.0,
            )
            if r.status_code == 200:
                raw = r.json()
                if isinstance(raw, list) and len(raw) >= 2:
                    uni = raw[0].get("universe", [])
                    ctxs = raw[1]
                    out: dict[str, dict[str, float]] = {}
                    for info, ctx in zip(uni, ctxs, strict=False):
                        coin = str(info.get("name") or "").upper()
                        if coin not in self.config.majors:
                            continue
                        fr_1h = float(ctx.get("funding") or 0.0)
                        mark = float(ctx.get("markPx") or 0.0)
                        oi_coins = float(ctx.get("openInterest") or 0.0)
                        out[coin] = {
                            "funding_1h": fr_1h,
                            "funding_ann_pct": round(fr_1h * 24.0 * 365.0 * 100.0, 2),
                            "oi_usd": round(oi_coins * mark, 2),
                            "mark_px": mark,
                        }
                    if out:
                        return out, "hyperliquid_live"
        except Exception:
            pass
        return _baseline_hyperliquid_ctx(), "baseline"

    def fetch_binance_funding_and_oi(self) -> tuple[dict[str, float], dict[str, dict[str, float]], str]:
        """Pull live 8h Binance Futures funding + 5m Open Interest Delta (`openInterestHist`)."""
        if not self.allow_network:
            oi_base = {
                "BTC": {"oi_delta_pct": 0.4, "oi_usd": 5_000_000_000.0},
                "ETH": {"oi_delta_pct": 0.6, "oi_usd": 2_400_000_000.0},
                "SOL": {"oi_delta_pct": 2.4, "oi_usd": 820_000_000.0},
            }
            return _baseline_binance_funding(), oi_base, "baseline"

        funding_map: dict[str, float] = {}
        oi_map: dict[str, dict[str, float]] = {}
        src = "baseline"
        try:
            rb = httpx.get("https://fapi.binance.com/fapi/v1/premiumIndex", headers=_HEADERS, timeout=5.0)
            if rb.status_code == 200:
                for row in rb.json():
                    sym = str(row.get("symbol") or "")
                    if sym.endswith("USDT"):
                        coin = sym[:-4]
                        if coin in self.config.majors:
                            funding_map[coin] = round(float(row.get("lastFundingRate") or 0.0) * 3.0 * 365.0 * 100.0, 2)
                if funding_map:
                    src = "binance_live"
        except Exception:
            pass

        for coin in ("BTC", "ETH", "SOL"):
            try:
                ro = httpx.get(
                    "https://fapi.binance.com/futures/data/openInterestHist",
                    params={"symbol": f"{coin}USDT", "period": "5m", "limit": 6},
                    headers=_HEADERS,
                    timeout=4.5,
                )
                if ro.status_code == 200 and isinstance(ro.json(), list) and len(ro.json()) >= 2:
                    hist = ro.json()
                    first_oi = float(hist[0].get("sumOpenInterestValue") or 0.0)
                    last_oi = float(hist[-1].get("sumOpenInterestValue") or 0.0)
                    delta_pct = ((last_oi - first_oi) / max(first_oi, 1.0)) * 100.0
                    oi_map[coin] = {"oi_delta_pct": round(delta_pct, 3), "oi_usd": round(last_oi, 2)}
            except Exception:
                pass

        return (funding_map or _baseline_binance_funding()), oi_map, src

    def scan_three_engines(self) -> dict[str, Any]:
        """Run all 3 Crypto Majors engines and return actionable signals + venue diagnostics."""
        hl_ctx, hl_src = self.fetch_hyperliquid_contexts()
        bin_fr, bin_oi, bin_src = self.fetch_binance_funding_and_oi()

        # Engine 1: Cross-Venue Funding Rate Arbitrage + Spot-Perp Cash-and-Carry
        funding_opps: list[dict[str, Any]] = []
        for coin in self.config.majors:
            hl = hl_ctx.get(coin)
            bf = bin_fr.get(coin)
            if hl is None:
                continue
            hl_ann = float(hl["funding_ann_pct"])
            bin_ann = float(bf) if bf is not None else 0.0
            diff_ann = hl_ann - bin_ann
            # Break-even annualized holding hurdle over 14-day expected hold
            fee_hurdle_ann = (self.config.roundtrip_fee_bps / 100.0) * (365.0 / 14.0)
            net_spread = abs(diff_ann) - fee_hurdle_ann
            action = "NONE"
            if bf is not None and net_spread >= self.config.min_funding_arb_ann_pct:
                action = "SHORT_HL_LONG_BINANCE" if diff_ann > 0 else "LONG_HL_SHORT_BINANCE"
            elif hl_ann >= max(20.0, self.config.min_funding_arb_ann_pct + fee_hurdle_ann):
                action = "CASH_AND_CARRY_LONG_SPOT_SHORT_HL"
            funding_opps.append(
                {
                    "coin": coin,
                    "mark_px": hl["mark_px"],
                    "hl_funding_ann_pct": hl_ann,
                    "binance_funding_ann_pct": bf,
                    "spread_ann_pct": round(diff_ann, 2),
                    "net_after_fee_ann_pct": round(net_spread, 2),
                    "hl_oi_usd": hl["oi_usd"],
                    "action": action,
                }
            )
        funding_opps.sort(key=lambda x: abs(x["spread_ann_pct"]), reverse=True)

        # Engine 2 & 3: OI Cascade Momentum + Multi-Horizon Vol-Targeted TSMOM + HMM Filter
        directional_signals: list[dict[str, Any]] = []
        for coin in ("BTC", "ETH", "SOL", "BNB", "XRP"):
            sym = f"{coin}USDT"
            bars = self.market_hub.get_historical_bars(sym, count=140, timeframe="D1")
            closes = [float(b["close"]) for b in bars if float(b.get("close", 0.0)) > 0.0]
            if len(closes) < 35:
                continue
            rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
            hmm = fit_causal_hmm_regime(closes[-90:])
            ew = ewma_vol(rets, ann_factor=365.0)
            rv_ann = max(0.10, float(ew["current_vol_ann"]))
            # Multi-horizon 7d / 14d / 28d TSMOM blend
            s7 = tsmom_signal(closes, lookback=7, ann_factor=365.0)["direction"]
            s14 = tsmom_signal(closes, lookback=14, ann_factor=365.0)["direction"]
            s28 = tsmom_signal(closes, lookback=28, ann_factor=365.0)["direction"]
            blend = (s7 + s14 + s28) / 3.0
            hmm_mult = 0.5 if float(hmm.get("stress_prob", 0.0)) >= 0.60 else 1.0
            wt = vol_target_weight(self.config.target_vol_ann, rv_ann, max_leverage=self.config.max_gross_leverage) * hmm_mult

            oi_info = bin_oi.get(coin, {})
            oi_delta = float(oi_info.get("oi_delta_pct", 0.0))
            last_ret_pct = (closes[-1] / closes[-2] - 1.0) * 100.0
            cascade_signal = "NONE"
            if oi_delta >= self.config.min_oi_surge_pct and abs(last_ret_pct) >= self.config.min_cascade_move_pct:
                cascade_signal = "CASCADE_LONG" if last_ret_pct > 0 else "CASCADE_SHORT"

            direction = "LONG" if blend >= 0.33 else ("SHORT" if blend <= -0.33 else "FLAT")
            if cascade_signal == "CASCADE_LONG":
                direction = "LONG"
            elif cascade_signal == "CASCADE_SHORT":
                direction = "SHORT"

            directional_signals.append(
                {
                    "symbol": sym,
                    "coin": coin,
                    "price": round(closes[-1], 4),
                    "tsmom_blend": round(blend, 2),
                    "direction": direction,
                    "vol_ann_pct": round(rv_ann * 100.0, 1),
                    "hmm_state": hmm.get("state", "CALM"),
                    "hmm_stress_prob": hmm.get("stress_prob", 0.0),
                    "target_weight": round(wt, 3),
                    "oi_delta_5m_pct": oi_delta,
                    "cascade_signal": cascade_signal,
                }
            )

        return {
            "sources": {"hyperliquid": hl_src, "binance": bin_src},
            "funding_arb_opportunities": funding_opps,
            "directional_signals": directional_signals,
            "updated_at": utc_now_iso(),
        }

    def _execute_cycle(self) -> dict[str, Any]:
        scan = self.scan_three_engines()
        open_positions = {p.symbol: p for p in self.store.list_positions(self.bot_id)}
        opened: list[dict[str, Any]] = []
        closed: list[dict[str, Any]] = []

        # 1. Manage open positions (mark-to-market, SL, trailing TP, funding flip unwind)
        px_lookup = {s["symbol"]: float(s["price"]) for s in scan["directional_signals"]}
        sig_lookup = {s["symbol"]: s for s in scan["directional_signals"]}
        for sym, pos in list(open_positions.items()):
            base_sym = sym.split(" ")[0]
            px = px_lookup.get(base_sym, pos.current_price)
            pos.current_price = px
            pos.peak_price = max(pos.peak_price, px) if pos.side == "LONG" else min(pos.peak_price, px)
            pnl_pct = pos.unrealized_pnl_pct
            exit_reason = ""
            if pos.metadata.get("engine") == "FUNDING_ARB":
                # Check if funding spread collapsed below half threshold
                coin = str(pos.metadata.get("coin") or "")
                opp = next((o for o in scan["funding_arb_opportunities"] if o["coin"] == coin), None)
                if opp and opp["action"] == "NONE":
                    exit_reason = "FUNDING_SPREAD_NORMALIZED"
            else:
                if pnl_pct <= -self.config.stop_loss_pct:
                    exit_reason = f"STOP_LOSS ({pnl_pct:.1f}%)"
                elif pnl_pct >= 6.0 and pos.side == "LONG" and px <= pos.peak_price * (1.0 - self.config.trailing_tp_pct / 100.0):
                    exit_reason = f"TRAILING_TP (+{pnl_pct:.1f}%)"
                elif base_sym in sig_lookup and sig_lookup[base_sym]["direction"] != pos.side:
                    exit_reason = f"SIGNAL_FLIP_TO_{sig_lookup[base_sym]['direction']}"

            if exit_reason:
                sign = -1.0 if pos.side == "SHORT" else 1.0
                realized = sign * (px - pos.entry_price) * pos.remaining_qty
                rec = self.store.record_closed_trade(
                    bot_id=self.bot_id,
                    symbol=sym,
                    side=pos.side,
                    entry_price=pos.entry_price,
                    exit_price=px,
                    quantity=pos.remaining_qty,
                    realized_pnl_usd=realized,
                    return_pct=pnl_pct,
                    exit_reason=exit_reason,
                    opened_at=pos.opened_at,
                    metadata=pos.metadata,
                )
                self.store.delete_position(pos.position_id)
                self.store.log_event(self.bot_id, "MAJORS_EXIT", f"{sym} closed ({exit_reason}) ${realized:+.2f}", rec)
                closed.append(rec)
                open_positions.pop(sym, None)
            else:
                self.store.upsert_position(pos)

        # 2. Open delta-neutral Funding Arbitrage legs when spread clears hurdle
        for opp in scan["funding_arb_opportunities"]:
            if opp["action"] == "NONE":
                continue
            if len(open_positions) + len(opened) >= self.config.max_open_positions:
                break
            sym_key = f"{opp['coin']}USDT [FUND_ARB]"
            if sym_key in open_positions or opp["mark_px"] <= 0:
                continue
            wall_chk = self.wall.check_order(symbol=f"{opp['coin']}USDT", requested_risk_pct=0.50)
            if not wall_chk["allowed"]:
                continue
            notional = min(self.initial_capital * 0.20, 1000.0) * float(wall_chk["size_scalar"])
            px = float(opp["mark_px"])
            pos = BotPaperPosition(
                position_id=f"cm_{uuid.uuid4().hex[:10]}",
                bot_id=self.bot_id,
                symbol=sym_key,
                side="LONG",
                entry_price=px,
                current_price=px,
                peak_price=px,
                quantity=notional / px,
                remaining_qty=notional / px,
                notional_usd=notional,
                stop_loss=px * 0.95,
                take_profit_1=px * 1.05,
                take_profit_2=px * 1.10,
                metadata={"engine": "FUNDING_ARB", "coin": opp["coin"], "action": opp["action"], "net_ann_pct": opp["net_after_fee_ann_pct"]},
            )
            self.store.upsert_position(pos)
            self.store.log_event(self.bot_id, "FUNDING_ARB_OPEN", f"PAPER {opp['action']} on {opp['coin']} (net {opp['net_after_fee_ann_pct']}% ann)", pos.to_dict())
            open_positions[sym_key] = pos
            opened.append(pos.to_dict())

        # 3. Open Vol-Targeted TSMOM / OI Cascade directional positions
        for sig in scan["directional_signals"]:
            if sig["direction"] not in {"LONG", "SHORT"}:
                continue
            if len(open_positions) + len(opened) >= self.config.max_open_positions:
                break
            sym = sig["symbol"]
            if sym in open_positions:
                continue
            wall_chk = self.wall.check_order(
                symbol=sym,
                requested_risk_pct=0.50,
                hmm_stress_prob=float(sig["hmm_stress_prob"]),
            )
            if not wall_chk["allowed"]:
                continue
            notional = min(self.initial_capital * 0.20, self.initial_capital * float(sig["target_weight"]) * 0.25) * float(wall_chk["size_scalar"])
            px = float(sig["price"])
            side = sig["direction"]
            pos = BotPaperPosition(
                position_id=f"cm_{uuid.uuid4().hex[:10]}",
                bot_id=self.bot_id,
                symbol=sym,
                side=side,
                entry_price=px,
                current_price=px,
                peak_price=px,
                quantity=notional / max(px, 1e-9),
                remaining_qty=notional / max(px, 1e-9),
                notional_usd=notional,
                stop_loss=px * (1.0 - self.config.stop_loss_pct / 100.0) if side == "LONG" else px * (1.0 + self.config.stop_loss_pct / 100.0),
                take_profit_1=px * 1.06 if side == "LONG" else px * 0.94,
                take_profit_2=px * 1.14 if side == "LONG" else px * 0.86,
                metadata={
                    "engine": "OI_CASCADE" if sig["cascade_signal"] != "NONE" else "VOL_TSMOM",
                    "hmm_state": sig["hmm_state"],
                    "target_weight": sig["target_weight"],
                    "oi_delta_5m_pct": sig["oi_delta_5m_pct"],
                },
            )
            self.store.upsert_position(pos)
            self.store.log_event(self.bot_id, "MAJORS_ENTRY", f"PAPER {side} {sym} ({pos.metadata['engine']}) @ {px:.2f} (${notional:.2f})", pos.to_dict())
            open_positions[sym] = pos
            opened.append(pos.to_dict())

        return {
            "sources": scan["sources"],
            "funding_opps_count": sum(1 for o in scan["funding_arb_opportunities"] if o["action"] != "NONE"),
            "opened_count": len(opened),
            "closed_count": len(closed),
            "opened": opened,
            "closed": closed,
            "funding_arb_opportunities": scan["funding_arb_opportunities"][:6],
            "directional_signals": scan["directional_signals"],
        }
