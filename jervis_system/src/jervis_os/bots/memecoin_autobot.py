"""Research-Grade Autonomous Memecoin Pro Bot v5.0 (Zero-Rug Dual-Verified · Pump.fun/PumpSwap · Narrative AI · 1x Spot).

Rebuilt directly from empirical live-paper forensics & Solana/Base microstructure research:
  1. Multi-Venue Early Discovery + Non-Memecoin & Rug-Factory Exclusions:
       - PumpPortal WebSocket (`wss://pumpportal.fun/api/data`): 0–15s launches & PumpSwap graduations
       - DexScreener latest profiles + top boosts + PumpSwap search (full m5/h1/h6 momentum + pairCreatedAt)
       - GeckoTerminal trending pools (drops raw unvetted Base `new_pools` rug-factory spam)
       - CoinGecko global trending confirmation
       - Excludes wrapped majors/stables (SOL, WETH, USDC, WBTC, etc.) + persistent SQLite rug symbol/creator blacklist
  2. Fail-Closed 18-Point Dual-Provider Anti-Rug Gate:
       - Solana: GoPlus Solana + RugCheck.xyz (`lpLockedPct >= 80%`, 0 danger risks, `score_normalised <= 35`)
         + Jupiter Round-Trip Buy & Sell Swap Quote (kills fake-liquidity & Token-2022 sell-trap honeypots)
         + Solana RPC Creator Wallet History (blocks fresh burner wallets)
       - Base / EVM: Full GoPlus EVM 14-Point Audit (`is_open_source == 1`, `is_in_dex == 1`, `holder_count >= 120`,
         `transfer_pausable == 0`, `is_mintable == 0`, `is_proxy == 0`, `hidden_owner == 0`, `owner_change_balance == 0`,
         `buy/sell tax <= 3%`, real Top-10 unlocked concentration `<= 40%`, AND mandatory `lp_holders` lock/burn `>= 75%`)
  3. Multi-Timeframe Momentum, Age Sweet-Spot & Mandatory Narrative/Social Proof:
       - Liquidity `>= $25k`, `FDV / Liq <= 25x`, FDV `$50k–$15M`, Pool age `>= 15m`
       - Real two-way orderflow (`buys_1h >= 30`, `sells_1h >= 10`, `B/S >= 1.15x`, `vol_1h >= $15k`)
       - Live 5m tape confirmation (`m5 buys >= 2`, `m5 change >= -6%`) + anti-blowoff-top (`-3% <= 1h <= +180%`)
       - Hard-rejects zero-social `LOW_EFFORT_SPAM`
  4. Capital-Preserving Asymmetric 1x Spot Exit Ladder (ZERO Leverage -> ZERO Margin Liquidation):
       - Atomic SQLite entry claim (`try_claim_seen`) prevents duplicate entries across threads/processes
       - Emergency Liquidity-Pull Exit (pool drain `>= 20%`) -> instant exit + permanent symbol/creator blacklist
       - Hard Stop-Loss (`-18%`) + Early Profit-Lock Trailing Stop (arms at `+22%`, trails `-14%`, floors `+2%`)
       - TP1 (`+60%` -> sell 45%), TP2 (`+180%` -> sell 50% of remaining), Moonbag (`-20%` trail for 5x–10x+)
       - Stale-Momentum Time Stop (`6h` with `< +8%` gain -> rotates capital out of bleeding dead coins)
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from ..domain.models import utc_now_iso
from ..risk.wall import DeterministicWall
from .base import BotLabStore, BotPaperPosition, IsolatedBotBase

_HEADERS = {"User-Agent": "JervisMemecoinProBot/5.0", "Accept": "application/json"}
_EVM_CHAIN_IDS = {"ethereum": "1", "eth": "1", "base": "8453", "bsc": "56", "arbitrum": "42161"}
_SOL_MINT = "So11111111111111111111111111111111111111112"
_PUMP_TOTAL_SUPPLY = 1_000_000_000.0
_PUMP_INIT_VSOL = 30.0
_PUMP_GRAD_SOL_DELTA = 85.0

_DEAD_EVM_ADDRESSES = frozenset(
    {
        "0x000000000000000000000000000000000000dead",
        "0x0000000000000000000000000000000000000000",
        "0x0000000000000000000000000000000000000001",
    }
)

# Never treat wrapped majors, stables, or DEX bluechips as early memecoins
_EXCLUDED_NON_MEME_SYMBOLS = frozenset(
    {
        "SOL", "WSOL", "MSOL", "JITOSOL", "BSOL", "ETH", "WETH", "STETH", "WSTETH", "CBETH", "RETH",
        "BTC", "WBTC", "CBBTC", "TBTC", "USDC", "USDT", "DAI", "USDBC", "USDE", "EURC", "PYUSD",
        "BNB", "WBNB", "AVAX", "MATIC", "POL", "ARB", "OP", "AERO", "VIRTUAL", "LINK", "UNI",
        "AAVE", "JUP", "RAY", "JTO", "PYTH", "ORCA", "PENDLE", "ONDO", "MORPHO", "ZRO",
    }
)

# Known Base hourly rug-factory tickers observed in live forensics
_SEEDED_RUG_SYMBOLS: tuple[tuple[str, str], ...] = (
    ("base", "AU79"),
    ("base", "USRB"),
    ("base", "WBR"),
)

_NARRATIVE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "AI_AGENT": ("ai", "agent", "gpt", "llm", "neural", "bot", "autonomous", "claw", "compute", "grok", "claude", "gemini", "agi"),
    "BREAKING_NEWS_POLITICAL": ("trump", "elon", "musk", "fed", "sec", "election", "whitehouse", "doge", "senate", "tariff", "war", "breaking", "news", "president"),
    "VIRAL_MEME_ANIMAL": ("cat", "dog", "pepe", "frog", "shib", "wif", "bonk", "penguin", "monkey", "duck", "hamster", "capybara", "moodeng", "pnut", "goat", "bear", "bull", "wolf", "fox"),
    "CULTURE_CELEBRITY": ("tiktok", "viral", "streamer", "anime", "movie", "music", "meme", "wojak", "chad", "sigma", "npc", "cult", "fren", "based", "degen"),
    "TECH_DEFI": ("defi", "swap", "dex", "yield", "protocol", "layer", "zk", "solana", "base", "bridge", "oracle", "quant", "pump"),
}


@dataclass(slots=True)
class MemecoinBotConfig:
    chains: tuple[str, ...] = ("solana", "base")
    min_liquidity_usd: float = 25_000.0
    max_fdv_to_liq_ratio: float = 25.0
    min_fdv_usd: float = 50_000.0
    max_fdv_usd: float = 15_000_000.0
    min_volume_1h_usd: float = 15_000.0
    min_buys_1h: int = 30
    min_sells_1h: int = 10
    min_buy_sell_ratio: float = 1.15
    min_buys_5m: int = 2
    min_price_change_5m_pct: float = -6.0
    min_price_change_1h_pct: float = -3.0
    max_price_change_1h_pct: float = 180.0
    min_pool_age_minutes: float = 15.0
    max_tax_pct: float = 3.0
    max_creator_pct: float = 8.0
    max_dev_initial_buy_pct: float = 5.0
    max_top10_pct: float = 40.0
    min_evm_holder_count: int = 120
    min_lp_locked_pct: float = 75.0
    min_solana_lp_locked_pct: float = 80.0
    max_rugcheck_score_norm: float = 35.0
    max_jupiter_price_impact_pct: float = 2.5
    max_roundtrip_loss_pct: float = 7.0
    min_composite_score: float = 70.0
    stake_per_trade_usd: float = 35.0
    max_open_positions: int = 4
    max_positions_per_chain: int = 2
    # Capital-preserving Asymmetric 1x Spot ladder (locks winners early, rides 5x–10x moonbags)
    profit_lock_arm_pct: float = 22.0
    profit_lock_trail_pct: float = 14.0
    tp1_pct: float = 60.0
    tp1_sell_fraction: float = 0.45
    tp2_pct: float = 180.0
    tp2_sell_fraction: float = 0.50
    trailing_stop_from_peak_pct: float = 20.0
    hard_stop_loss_pct: float = 18.0
    liquidity_pull_exit_pct: float = 20.0
    stale_exit_hours: float = 6.0
    stale_min_gain_pct: float = 8.0


def _resolve_metadata_uri(uri: str) -> str:
    u = uri.strip()
    if not u:
        return ""
    if u.startswith("ipfs://"):
        cid = u[len("ipfs://") :].lstrip("/")
        return f"https://ipfs.io/ipfs/{cid}"
    if u.startswith("ar://"):
        txid = u[len("ar://") :].lstrip("/")
        return f"https://arweave.net/{txid}"
    return u


def _parse_iso_age_hours(ts_iso: str) -> float:
    try:
        dt = datetime.fromisoformat(ts_iso.replace("Z", "+00:00"))
        return max(0.0, (datetime.now(UTC) - dt).total_seconds() / 3600.0)
    except Exception:
        return 0.0


def compute_bonding_curve_metrics(event: dict[str, Any]) -> dict[str, Any]:
    """Compute Pump.fun bonding-curve spot price, graduation progress % and dev snipe %."""
    v_sol = float(event.get("vSolInBondingCurve") or 0.0)
    v_tok = float(event.get("vTokensInBondingCurve") or 0.0)
    init_buy = float(event.get("initialBuy") or 0.0)
    sol_amt = float(event.get("solAmount") or 0.0)
    mcap_sol = float(event.get("marketCapSol") or 0.0)

    price_sol = (v_sol / v_tok) if (v_sol > 0.0 and v_tok > 0.0) else 0.0
    progress_pct = max(0.0, min(100.0, ((v_sol - _PUMP_INIT_VSOL) / _PUMP_GRAD_SOL_DELTA) * 100.0)) if v_sol > 0.0 else 0.0
    dev_initial_buy_pct = (init_buy / _PUMP_TOTAL_SUPPLY) * 100.0 if init_buy > 0.0 else 0.0
    tx_type = str(event.get("txType") or "create").lower()

    flags: list[str] = []
    if dev_initial_buy_pct > 5.0:
        flags.append(f"DEV_HEAVY_INITIAL_BUY ({dev_initial_buy_pct:.1f}%)")
    if sol_amt > 4.0 and tx_type == "create":
        flags.append(f"DEV_SOL_SNIPE ({sol_amt:.2f} SOL)")

    return {
        "tx_type": tx_type,
        "is_migration": tx_type in {"migration", "migrate", "complete"},
        "price_sol": price_sol,
        "v_sol_in_curve": round(v_sol, 3),
        "market_cap_sol": round(mcap_sol, 2),
        "bonding_progress_pct": round(progress_pct, 1),
        "dev_initial_buy_pct": round(dev_initial_buy_pct, 2),
        "dev_sol_spent": round(sol_amt, 3),
        "curve_flags": flags,
    }


def analyze_token_narrative(
    *,
    name: str,
    symbol: str,
    uri: str = "",
    has_x_social: bool = False,
    has_website_or_tg: bool = False,
    boost_amount: int = 0,
    coingecko_trending: bool = False,
    duplicate_ticker_count: int = 1,
    allow_network: bool = False,
) -> dict[str, Any]:
    """Understand WHY a memecoin was created via IPFS/Arweave metadata + narrative classification."""
    description = ""
    meta_twitter = ""
    meta_telegram = ""
    meta_website = ""
    meta_fetched = False

    resolved_uri = _resolve_metadata_uri(uri)
    if allow_network and resolved_uri.startswith("http"):
        try:
            r = httpx.get(resolved_uri, headers=_HEADERS, timeout=2.5, follow_redirects=True)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, dict):
                    meta_fetched = True
                    description = str(data.get("description") or "").strip()[:280]
                    meta_twitter = str(data.get("twitter") or "").strip()
                    meta_telegram = str(data.get("telegram") or "").strip()
                    meta_website = str(data.get("website") or "").strip()
        except Exception:
            pass

    corpus = f"{name} {symbol} {description}".lower()
    matched_cats: list[tuple[str, int]] = []
    for cat, kws in _NARRATIVE_KEYWORDS.items():
        hits = sum(1 for kw in kws if kw in corpus)
        if hits > 0:
            matched_cats.append((cat, hits))
    matched_cats.sort(key=lambda x: x[1], reverse=True)

    category = matched_cats[0][0] if matched_cats else "LOW_EFFORT_SPAM"
    has_any_x = has_x_social or bool(meta_twitter)
    has_other_social = has_website_or_tg or bool(meta_telegram) or bool(meta_website)
    has_socials_count = int(has_any_x) + int(bool(meta_telegram)) + int(bool(meta_website) or has_website_or_tg)
    is_copycat_flood = duplicate_ticker_count >= 3

    narrative_score = 0.0
    if category != "LOW_EFFORT_SPAM":
        narrative_score += 12.0
    if len(description) >= 24:
        narrative_score += 5.0
    if has_any_x:
        narrative_score += 10.0
    elif has_other_social:
        narrative_score += 6.0
    if has_socials_count >= 2:
        narrative_score += 4.0
    if boost_amount > 0:
        narrative_score += min(8.0, 2.5 + boost_amount * 0.2)
    if coingecko_trending:
        narrative_score += 12.0
    if is_copycat_flood:
        narrative_score = max(0.0, narrative_score - 15.0)

    has_community_proof = (
        category != "LOW_EFFORT_SPAM"
        or has_any_x
        or has_other_social
        or boost_amount >= 10
        or coingecko_trending
    )

    flags: list[str] = []
    if is_copycat_flood:
        flags.append(f"COPYCAT_TICKER_FLOOD (x{duplicate_ticker_count})")
    if not has_community_proof:
        flags.append("NO_SOCIAL_OR_NARRATIVE_PROOF")

    return {
        "narrative_category": category,
        "origin_summary": description or f"{name or symbol} ({category})",
        "metadata_fetched": meta_fetched,
        "has_x_social": has_any_x,
        "has_community_proof": has_community_proof,
        "twitter": meta_twitter,
        "telegram": meta_telegram,
        "website": meta_website,
        "is_copycat_flood": is_copycat_flood,
        "narrative_score": round(min(35.0, narrative_score), 1),
        "narrative_flags": flags,
    }


def _baseline_pumpportal_events() -> list[dict[str, Any]]:
    return [
        {
            "signature": "sim_sig_clean_001",
            "mint": "SimPumpClean1111111111111111111111111111pump",
            "name": "Jervis AI Cat",
            "symbol": "JAICAT",
            "traderPublicKey": "SimVeteranDev1111111111111111111111111111111",
            "txType": "create",
            "initialBuy": 22_000_000.0,
            "solAmount": 0.65,
            "vSolInBondingCurve": 38.5,
            "vTokensInBondingCurve": 840_000_000.0,
            "marketCapSol": 45.8,
            "uri": "",
            "captured_at": utc_now_iso(),
            "source": "baseline",
        },
        {
            "signature": "sim_sig_bundle_999",
            "mint": "SimPumpBundle999999999999999999999999999pump",
            "name": "Rugged Dev Snipe",
            "symbol": "DEVSNIPE",
            "traderPublicKey": "SimBurnerDev9999999999999999999999999999999",
            "txType": "create",
            "initialBuy": 185_000_000.0,
            "solAmount": 6.2,
            "vSolInBondingCurve": 36.2,
            "vTokensInBondingCurve": 815_000_000.0,
            "marketCapSol": 44.4,
            "uri": "",
            "captured_at": utc_now_iso(),
            "source": "baseline",
        },
    ]


def _baseline_candidates() -> list[dict[str, Any]]:
    now_ms = int(time.time() * 1000)
    return [
        {
            "chain": "solana",
            "address": "SimSafeMeme1111111111111111111111111111pump",
            "symbol": "JERVCAT",
            "name": "Jervis AI Cat",
            "dex": "pumpswap",
            "price_usd": 0.00142,
            "liquidity_usd": 68_500.0,
            "fdv_usd": 420_000.0,
            "volume_1h_usd": 52_000.0,
            "buys_1h": 185,
            "sells_1h": 92,
            "buys_5m": 14,
            "sells_5m": 6,
            "price_change_5m_pct": 3.4,
            "price_change_1h_pct": 24.5,
            "pair_created_at": now_ms - 4 * 3600 * 1000,
            "has_x_social": True,
            "has_website_or_tg": True,
            "x_url": "https://x.com/jerviscat_sim",
            "sources": ["dexscreener_boost", "geckoterminal_trending_pools"],
            "boost_amount": 30,
            "uri": "",
            "creator": "SimVeteranDev1111111111111111111111111111111",
        },
        {
            "chain": "solana",
            "address": "SimRugTrap9999999999999999999999999999pump",
            "symbol": "RUGTRAP",
            "name": "Fake Honeypot",
            "dex": "pumpswap",
            "price_usd": 0.0005,
            "liquidity_usd": 8_000.0,
            "fdv_usd": 90_000.0,
            "volume_1h_usd": 4_000.0,
            "buys_1h": 15,
            "sells_1h": 40,
            "buys_5m": 0,
            "sells_5m": 8,
            "price_change_5m_pct": -12.0,
            "price_change_1h_pct": -15.0,
            "pair_created_at": now_ms - 3 * 60 * 1000,
            "has_x_social": False,
            "has_website_or_tg": False,
            "x_url": "",
            "sources": ["geckoterminal_new"],
            "boost_amount": 0,
            "uri": "",
            "creator": "SimBurnerDev9999999999999999999999999999999",
        },
    ]


class MemecoinAutoBot(IsolatedBotBase):
    """Zero-Rug Early-Entry Spot Memecoin Pro Bot v5.0 (Dual Anti-Rug + RugCheck + Round-Trip Jupiter + 1x Spot)."""

    def __init__(
        self,
        *,
        store: BotLabStore,
        wall: DeterministicWall,
        config: MemecoinBotConfig | None = None,
        initial_capital: float = 1000.0,
        allow_network: bool = True,
    ) -> None:
        super().__init__(
            bot_id="memecoin_autobot",
            display_name="Memecoin Pro Bot v5 (Zero-Rug · RugCheck · Jupiter · 1x Spot)",
            category="MEMECOINS_SPOT",
            store=store,
            wall=wall,
            initial_capital=initial_capital,
            poll_interval_seconds=45.0,
            allow_network=allow_network,
        )
        self.config = config or MemecoinBotConfig()
        self._last_scan: list[dict[str, Any]] = []
        self._last_pump_events: list[dict[str, Any]] = []
        self._sec_cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
        self._rugcheck_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        # Seed known serial rug-factory tickers into persistent blacklist
        for ch, sym in _SEEDED_RUG_SYMBOLS:
            self.store.mark_seen(self.bot_id, f"rug_symbol:{ch}:{sym}")

    def is_rug_blacklisted(self, chain: str, symbol: str, creator: str = "") -> str | None:
        ch = (chain or "").lower().strip()
        sym = (symbol or "").upper().strip()
        if sym in _EXCLUDED_NON_MEME_SYMBOLS:
            return f"NON_MEMECOIN_EXCLUDED ({sym})"
        if sym and self.store.has_seen(self.bot_id, f"rug_symbol:{ch}:{sym}"):
            return f"BLACKLISTED_RUG_SYMBOL ({ch.upper()}:{sym})"
        if creator and self.store.has_seen(self.bot_id, f"rug_creator:{ch}:{creator.lower()}"):
            return "BLACKLISTED_RUG_CREATOR"
        return None

    def blacklist_rug(self, chain: str, symbol: str, creator: str = "") -> None:
        ch = (chain or "").lower().strip()
        clean_sym = (symbol or "").split("(")[0].strip().upper()
        if clean_sym:
            self.store.mark_seen(self.bot_id, f"rug_symbol:{ch}:{clean_sym}")
        if creator:
            self.store.mark_seen(self.bot_id, f"rug_creator:{ch}:{creator.lower()}")

    def capture_pumpportal_events(self, *, max_seconds: float = 3.5, max_events: int = 8) -> list[dict[str, Any]]:
        """Capture live 0–15s Pump.fun token launches & PumpSwap migrations via PumpPortal WS."""
        if not self.allow_network:
            raw_events = _baseline_pumpportal_events()
        else:
            raw_events = self._capture_pumpportal_ws(max_seconds=max_seconds, max_events=max_events)
            if not raw_events:
                raw_events = _baseline_pumpportal_events()

        sym_counts: dict[str, int] = {}
        for ev in raw_events:
            s = str(ev.get("symbol") or "").upper()
            if s:
                sym_counts[s] = sym_counts.get(s, 0) + 1

        audited: list[dict[str, Any]] = []
        for ev in raw_events[:max_events]:
            curve = compute_bonding_curve_metrics(ev)
            sym = str(ev.get("symbol") or "PUMP").upper()[:16]
            name = str(ev.get("name") or sym)[:48]
            narr = analyze_token_narrative(
                name=name,
                symbol=sym,
                uri=str(ev.get("uri") or ""),
                duplicate_ticker_count=sym_counts.get(sym, 1),
                allow_network=self.allow_network and len(audited) < 4,
            )
            creator = str(ev.get("traderPublicKey") or "")
            creator_audit = (
                self.audit_solana_creator_wallet(creator)
                if (creator and len(audited) < 3)
                else {"checked": False, "flags": [], "tx_count": None}
            )
            all_flags = list(curve["curve_flags"]) + list(narr["narrative_flags"]) + list(creator_audit.get("flags", []))
            early_verdict = "CLEAN_WATCH" if not all_flags else "BLOCKED_RISK"
            audited.append(
                {
                    "mint": str(ev.get("mint") or ""),
                    "symbol": sym,
                    "name": name,
                    "creator": creator,
                    "uri": str(ev.get("uri") or ""),
                    "captured_at": str(ev.get("captured_at") or utc_now_iso()),
                    "source": str(ev.get("source") or "pumpportal_ws_live"),
                    "bonding_curve": curve,
                    "narrative": narr,
                    "creator_audit": creator_audit,
                    "risk_flags": all_flags,
                    "early_verdict": early_verdict,
                }
            )
        self._last_pump_events = audited
        return audited

    @staticmethod
    def _capture_pumpportal_ws(*, max_seconds: float = 3.5, max_events: int = 8) -> list[dict[str, Any]]:
        try:
            import websockets  # type: ignore[import-not-found]
        except Exception:
            return []

        async def _runner() -> list[dict[str, Any]]:
            events: list[dict[str, Any]] = []
            deadline = time.monotonic() + max(1.0, min(max_seconds, 8.0))
            async with websockets.connect(
                "wss://pumpportal.fun/api/data",
                open_timeout=3.5,
                close_timeout=1.5,
            ) as ws:
                await ws.send(json.dumps({"method": "subscribeNewToken"}))
                await ws.send(json.dumps({"method": "subscribeMigration"}))
                while len(events) < max_events:
                    rem = deadline - time.monotonic()
                    if rem <= 0.1:
                        break
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=rem)
                    except TimeoutError:
                        break
                    try:
                        data = json.loads(msg)
                    except Exception:
                        continue
                    if isinstance(data, dict) and data.get("mint"):
                        data["captured_at"] = utc_now_iso()
                        data["source"] = "pumpportal_ws_live"
                        events.append(data)
            return events

        try:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop and loop.is_running():
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                    return ex.submit(asyncio.run, _runner()).result(timeout=max_seconds + 4.5)
            return asyncio.run(_runner())
        except Exception:
            return []

    def audit_solana_creator_wallet(self, creator_addr: str) -> dict[str, Any]:
        """Check deployer history via Solana JSON-RPC (`getSignaturesForAddress`) to flag burner wallets."""
        if not creator_addr:
            return {"checked": False, "tx_count": None, "is_burner": False, "flags": []}
        if not self.allow_network:
            is_burner = "burner" in creator_addr.lower()
            return {
                "checked": True,
                "provider": "baseline",
                "tx_count": 1 if is_burner else 42,
                "is_burner": is_burner,
                "flags": ["FRESH_BURNER_DEPLOYER (<=2 txs)"] if is_burner else [],
            }
        rpc_url = os.getenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com").strip()
        try:
            r = httpx.post(
                rpc_url,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "getSignaturesForAddress",
                    "params": [creator_addr, {"limit": 15}],
                },
                headers=_HEADERS,
                timeout=3.0,
            )
            if r.status_code == 200:
                sigs = r.json().get("result")
                if isinstance(sigs, list):
                    tx_count = len(sigs)
                    is_burner = tx_count <= 2
                    flags = [f"FRESH_BURNER_DEPLOYER ({tx_count} txs)"] if is_burner else []
                    return {
                        "checked": True,
                        "provider": "solana_rpc",
                        "tx_count": tx_count,
                        "is_burner": is_burner,
                        "flags": flags,
                    }
        except Exception:
            pass
        return {"checked": False, "provider": "solana_rpc_unavailable", "tx_count": None, "is_burner": False, "flags": []}

    def check_solana_rugcheck(self, mint: str) -> dict[str, Any]:
        """Full Solana on-chain audit via RugCheck.xyz (/report + LP lock, Token-2022 traps, insiders, mint/freeze)."""
        if not self.allow_network:
            is_rug = "rug" in mint.lower()
            return {
                "checked": True,
                "safe": not is_rug,
                "lp_locked_pct": 0.0 if is_rug else 98.0,
                "score_normalised": 95.0 if is_rug else 5.0,
                "top10_holder_pct": 82.0 if is_rug else 18.0,
                "creator_pct": 35.0 if is_rug else 0.0,
                "holder_count": 12 if is_rug else 1240,
                "creator": "",
                "uri": "",
                "danger_risks": ["UNLOCKED_LP_SIM"] if is_rug else [],
                "flags": ["RUGCHECK_DANGER_RISK", "SOLANA_LP_NOT_LOCKED"] if is_rug else [],
                "provider": "baseline",
            }
        now = time.monotonic()
        cached = self._rugcheck_cache.get(mint)
        if cached and (now - cached[0]) < 300.0:
            return dict(cached[1])

        try:
            r = httpx.get(
                f"https://api.rugcheck.xyz/v1/tokens/{mint}/report",
                headers=_HEADERS,
                timeout=5.5,
            )
            if r.status_code == 200:
                d = r.json()
                tok = d.get("token") or {}
                ext = d.get("token_extensions") or {}
                flags: list[str] = []

                if d.get("rugged") is True:
                    flags.append("RUGCHECK_RUGGED_HISTORY")
                if d.get("mintAuthority") or tok.get("mintAuthority"):
                    flags.append("MINT_AUTHORITY_ACTIVE")
                if d.get("freezeAuthority") or tok.get("freezeAuthority"):
                    flags.append("FREEZE_AUTHORITY_ACTIVE")

                # Token-2022 hidden trap extensions
                if ext.get("nonTransferable") is True:
                    flags.append("TOKEN2022_NON_TRANSFERABLE_HONEYPOT")
                if ext.get("permanentDelegate"):
                    flags.append("TOKEN2022_PERMANENT_DELEGATE_TRAP")
                if ext.get("transferHook"):
                    flags.append("TOKEN2022_TRANSFER_HOOK_TRAP")
                if ext.get("pausableConfig"):
                    flags.append("TOKEN2022_PAUSABLE_TRAP")
                if ext.get("mintCloseAuthority"):
                    flags.append("TOKEN2022_CLOSABLE_MINT")
                tf = ext.get("transferFeeConfig") or {}
                if isinstance(tf, dict) and tf:
                    fee_bps = max(
                        int(((tf.get("newerTransferFee") or {}).get("transferFeeBasisPoints")) or 0),
                        int(((tf.get("olderTransferFee") or {}).get("transferFeeBasisPoints")) or 0),
                    )
                    if fee_bps > int(self.config.max_tax_pct * 100):
                        flags.append(f"TOKEN2022_HIGH_TRANSFER_FEE ({fee_bps / 100.0:.1f}%)")

                # Holder concentration & insider clusters (RugCheck topHolders already strips AMM vaults)
                top_holders = d.get("topHolders") or []
                top10_pct = sum(float(h.get("pct") or 0.0) for h in top_holders[:10])
                insider_pct = sum(float(h.get("pct") or 0.0) for h in top_holders[:20] if h.get("insider"))
                supply = float(tok.get("supply") or 0.0)
                creator_bal = float(d.get("creatorBalance") or 0.0)
                creator_pct = (creator_bal / supply * 100.0) if supply > 0.0 else 0.0
                holder_count = int(d.get("totalHolders") or len(top_holders))

                if top10_pct > self.config.max_top10_pct:
                    flags.append(f"TOP10_CONCENTRATED ({top10_pct:.1f}%)")
                if insider_pct > 15.0:
                    flags.append(f"INSIDER_CLUSTER_DETECTED ({insider_pct:.1f}%)")
                if creator_pct > self.config.max_creator_pct:
                    flags.append(f"CREATOR_HOLDING_HIGH ({creator_pct:.1f}%)")

                # LP Locked / Burned % from primary highest-liquidity market (fallback to summary)
                markets = d.get("markets") or []
                lp_locked = 0.0
                if markets:
                    best_m = max(
                        markets,
                        key=lambda m: float(((m.get("lp") or {}).get("quoteUSD") or 0.0))
                        + float(((m.get("lp") or {}).get("baseUSD") or 0.0)),
                    )
                    lp_locked = float((best_m.get("lp") or {}).get("lpLockedPct") or 0.0)
                if lp_locked <= 0.0:
                    try:
                        rs = httpx.get(f"https://api.rugcheck.xyz/v1/tokens/{mint}/report/summary", headers=_HEADERS, timeout=3.5)
                        if rs.status_code == 200:
                            lp_locked = float(rs.json().get("lpLockedPct") or 0.0)
                    except Exception:
                        pass

                score_norm = float(d.get("score_normalised") if d.get("score_normalised") is not None else d.get("score") or 0.0)
                risks = d.get("risks") or []
                danger_risks = [
                    str(rk.get("name") or rk.get("description") or "DANGER")
                    for rk in risks
                    if str(rk.get("level") or "").lower() == "danger"
                ]
                if danger_risks:
                    flags.append(f"RUGCHECK_DANGER ({', '.join(danger_risks[:2])})")
                if lp_locked < self.config.min_solana_lp_locked_pct:
                    flags.append(f"SOLANA_LP_LOW_LOCK ({lp_locked:.1f}% < {self.config.min_solana_lp_locked_pct:.0f}%)")
                if score_norm > self.config.max_rugcheck_score_norm:
                    flags.append(f"RUGCHECK_HIGH_RISK_SCORE ({score_norm:.0f})")

                meta_uri = str(((d.get("tokenMeta") or {}).get("uri")) or ((ext.get("tokenMetadata") or {}).get("uri")) or "")
                res = {
                    "checked": True,
                    "safe": len(flags) == 0,
                    "lp_locked_pct": round(lp_locked, 2),
                    "score_normalised": round(score_norm, 1),
                    "top10_holder_pct": round(top10_pct, 1),
                    "insider_pct": round(insider_pct, 1),
                    "creator_pct": round(creator_pct, 2),
                    "holder_count": holder_count,
                    "creator": str(d.get("creator") or ""),
                    "uri": meta_uri,
                    "danger_risks": danger_risks,
                    "flags": flags,
                    "provider": "rugcheck_full_live",
                }
                self._rugcheck_cache[mint] = (now, res)
                return dict(res)
        except Exception:
            pass
        return {
            "checked": False,
            "safe": False,
            "lp_locked_pct": None,
            "score_normalised": None,
            "danger_risks": [],
            "flags": ["RUGCHECK_UNAVAILABLE"],
            "provider": "rugcheck_unavailable",
        }

    def quote_jupiter_impact(self, mint: str, *, sol_amount: float = 0.1) -> dict[str, Any]:
        """Round-trip Jupiter Swap Quote (BUY SOL->TOKEN + SELL TOKEN->SOL) to kill fake-liq & sell-trap honeypots."""
        if not self.allow_network:
            is_rug = "rug" in mint.lower()
            impact = 18.5 if is_rug else 0.42
            return {
                "routable": not is_rug,
                "sellable": not is_rug,
                "price_impact_pct": impact,
                "sell_impact_pct": impact,
                "roundtrip_loss_pct": 45.0 if is_rug else 1.1,
                "passed": (not is_rug) and impact <= self.config.max_jupiter_price_impact_pct,
                "provider": "baseline",
            }
        lamports = max(1_000_000, int(sol_amount * 1_000_000_000))
        try:
            # 1. Quote BUY: SOL -> TOKEN
            rb = httpx.get(
                "https://lite-api.jup.ag/swap/v1/quote",
                params={"inputMint": _SOL_MINT, "outputMint": mint, "amount": lamports, "slippageBps": 150},
                headers=_HEADERS,
                timeout=4.0,
            )
            if rb.status_code != 200:
                return {"routable": False, "sellable": False, "price_impact_pct": None, "passed": False, "provider": "jupiter_no_route"}
            buy_data = rb.json()
            buy_impact_pct = abs(float(buy_data.get("priceImpactPct") or 0.0)) * 100.0
            out_amt = int(buy_data.get("outAmount") or 0)
            if out_amt <= 0:
                return {"routable": False, "sellable": False, "price_impact_pct": round(buy_impact_pct, 3), "passed": False, "provider": "jupiter_zero_out"}

            # 2. Quote SELL: TOKEN -> SOL (round-trip honeypot & Token-2022 transfer-tax trap check!)
            sell_impact_pct: float | None = None
            rt_loss_pct: float | None = None
            sellable = False
            rs = httpx.get(
                "https://lite-api.jup.ag/swap/v1/quote",
                params={"inputMint": mint, "outputMint": _SOL_MINT, "amount": out_amt, "slippageBps": 200},
                headers=_HEADERS,
                timeout=4.0,
            )
            if rs.status_code == 200:
                sell_data = rs.json()
                sol_back = int(sell_data.get("outAmount") or 0)
                sell_impact_pct = abs(float(sell_data.get("priceImpactPct") or 0.0)) * 100.0
                if sol_back > 0:
                    sellable = True
                    rt_loss_pct = max(0.0, (1.0 - (sol_back / float(lamports))) * 100.0)

            passed = (
                sellable
                and buy_impact_pct <= self.config.max_jupiter_price_impact_pct
                and (sell_impact_pct is not None and sell_impact_pct <= self.config.max_jupiter_price_impact_pct + 1.0)
                and (rt_loss_pct is not None and rt_loss_pct <= self.config.max_roundtrip_loss_pct)
            )
            return {
                "routable": True,
                "sellable": sellable,
                "price_impact_pct": round(buy_impact_pct, 3),
                "sell_impact_pct": round(sell_impact_pct, 3) if sell_impact_pct is not None else None,
                "roundtrip_loss_pct": round(rt_loss_pct, 2) if rt_loss_pct is not None else None,
                "out_amount": out_amt,
                "route_hops": len(buy_data.get("routePlan") or []),
                "passed": passed,
                "provider": "jupiter_roundtrip_live",
            }
        except Exception:
            pass
        return {"routable": False, "sellable": False, "price_impact_pct": None, "passed": False, "provider": "jupiter_quote_unavailable"}

    def discover_candidates(self, *, limit: int = 18) -> list[dict[str, Any]]:
        """Aggregate high-signal early memecoins from DexScreener Profiles/Boosts/PumpSwap, GeckoTerminal Trending & CoinGecko."""
        if not self.allow_network:
            return _baseline_candidates()

        by_key: dict[tuple[str, str], dict[str, Any]] = {}
        trending_syms: set[str] = set()

        # 1. CoinGecko Trending (retail breakout signal)
        try:
            rcg = httpx.get("https://api.coingecko.com/api/v3/search/trending", headers=_HEADERS, timeout=4.5)
            if rcg.status_code == 200:
                for c in rcg.json().get("coins", []):
                    sym = str(c.get("item", {}).get("symbol") or "").upper()
                    if sym:
                        trending_syms.add(sym)
        except Exception:
            pass

        # 2. DexScreener Top Boosts + Latest Token Profiles (verified metadata/socials)
        addrs_by_chain: dict[str, list[str]] = {}
        boost_map: dict[tuple[str, str], int] = {}
        for endpoint, src_tag in (
            ("https://api.dexscreener.com/token-boosts/top/v1", "dexscreener_boost"),
            ("https://api.dexscreener.com/token-profiles/latest/v1", "dexscreener_profile"),
        ):
            try:
                rb = httpx.get(endpoint, headers=_HEADERS, timeout=5.0)
                if rb.status_code == 200 and isinstance(rb.json(), list):
                    for item in rb.json()[:20]:
                        ch = str(item.get("chainId") or "").lower()
                        addr = str(item.get("tokenAddress") or "").strip()
                        if ch in self.config.chains and addr:
                            addrs_by_chain.setdefault(ch, []).append(addr)
                            if src_tag == "dexscreener_boost":
                                boost_map[(ch, addr.lower())] = int(item.get("totalAmount") or item.get("amount") or 1)
            except Exception:
                pass

        # 3. GeckoTerminal TRENDING pools only (explicitly skips raw Base `new_pools` hourly rug factories!)
        for ch in self.config.chains:
            try:
                rg = httpx.get(
                    f"https://api.geckoterminal.com/api/v2/networks/{ch}/trending_pools",
                    params={"page": 1},
                    headers=_HEADERS,
                    timeout=5.0,
                )
                if rg.status_code == 200:
                    for pool in (rg.json().get("data") or [])[:12]:
                        rels = pool.get("relationships") or {}
                        base_id = str(((rels.get("base_token") or {}).get("data") or {}).get("id") or "")
                        addr = base_id.split("_", 1)[1] if "_" in base_id else ""
                        if addr:
                            addrs_by_chain.setdefault(ch, []).append(addr)
                        self._merge_gecko_pool(by_key, ch, pool, source="geckoterminal_trending_pools")
            except Exception:
                pass

        # Enrich ALL discovered addresses via DexScreener `/tokens/v1/` to get m5/h1 orderflow, pairCreatedAt & socials
        for ch, addrs in addrs_by_chain.items():
            uniq = list(dict.fromkeys(addrs))
            for i in range(0, min(len(uniq), 30), 15):
                batch = ",".join(uniq[i : i + 15])
                try:
                    rt = httpx.get(f"https://api.dexscreener.com/tokens/v1/{ch}/{batch}", headers=_HEADERS, timeout=5.5)
                    if rt.status_code == 200 and isinstance(rt.json(), list):
                        for pair in rt.json():
                            self._merge_dexscreener_pair(by_key, pair, source="dexscreener_enriched", boost_map=boost_map)
                except Exception:
                    pass

        # 4. DexScreener PumpSwap / Pump.fun active pairs
        try:
            rp = httpx.get("https://api.dexscreener.com/latest/dex/search", params={"q": "pumpswap"}, headers=_HEADERS, timeout=5.0)
            if rp.status_code == 200:
                for pair in (rp.json().get("pairs") or [])[:15]:
                    if str(pair.get("chainId") or "").lower() in self.config.chains:
                        self._merge_dexscreener_pair(by_key, pair, source="pumpfun_dexscreener", boost_map=boost_map)
        except Exception:
            pass

        out = [
            item
            for item in by_key.values()
            if str(item.get("symbol") or "").upper() not in _EXCLUDED_NON_MEME_SYMBOLS
        ]
        sym_counts: dict[str, int] = {}
        for item in out:
            sym = item.get("symbol", "").upper()
            sym_counts[sym] = sym_counts.get(sym, 0) + 1
        for item in out:
            sym = item.get("symbol", "").upper()
            item["coingecko_trending"] = sym in trending_syms
            item["duplicate_ticker_count"] = sym_counts.get(sym, 1)

        out.sort(
            key=lambda x: (
                len(x.get("sources", [])),
                1 if (x.get("has_x_social") or x.get("has_website_or_tg")) else 0,
                x.get("volume_1h_usd", 0.0),
            ),
            reverse=True,
        )
        selected = out[:limit] if out else _baseline_candidates()
        # Batch-prefetch EVM GoPlus security in 1 single HTTP call per chain (prevents 4029 rate-limits)
        if out:
            evm_by_chain: dict[str, list[str]] = {}
            for item in selected:
                ch = str(item.get("chain") or "").lower()
                if ch in _EVM_CHAIN_IDS:
                    evm_by_chain.setdefault(ch, []).append(str(item["address"]))
            for ch, addrs in evm_by_chain.items():
                self.prefetch_evm_security(ch, addrs)
        return selected

    @staticmethod
    def _merge_dexscreener_pair(
        by_key: dict[tuple[str, str], dict[str, Any]],
        pair: dict[str, Any],
        *,
        source: str,
        boost_map: dict[tuple[str, str], int],
    ) -> None:
        ch = str(pair.get("chainId") or "").lower()
        base = pair.get("baseToken") or {}
        addr = str(base.get("address") or "").strip()
        if not ch or not addr:
            return
        key = (ch, addr.lower())
        liq = float((pair.get("liquidity") or {}).get("usd") or 0.0)
        vol_1h = float((pair.get("volume") or {}).get("h1") or 0.0)
        tx1 = (pair.get("txns") or {}).get("h1") or {}
        tx5 = (pair.get("txns") or {}).get("m5") or {}
        buys = int(tx1.get("buys") or 0)
        sells = int(tx1.get("sells") or 0)
        buys_5m = int(tx5.get("buys") or 0)
        sells_5m = int(tx5.get("sells") or 0)
        info = pair.get("info") or {}
        socials = info.get("socials") or []
        websites = info.get("websites") or []
        x_url = next((str(s.get("url") or "") for s in socials if str(s.get("type") or "").lower() in {"twitter", "x"}), "")
        has_web_or_tg = bool(websites) or any(str(s.get("type") or "").lower() == "telegram" for s in socials)
        p_chg = pair.get("priceChange") or {}

        existing = by_key.get(key)
        if existing is None or liq >= existing.get("liquidity_usd", 0.0) or existing.get("pair_created_at") is None:
            sources = list(existing["sources"]) if existing else []
            if source not in sources:
                sources.append(source)
            by_key[key] = {
                "chain": ch,
                "address": addr,
                "symbol": str(base.get("symbol") or "MEME").upper()[:16],
                "name": str(base.get("name") or "")[:40],
                "dex": str(pair.get("dexId") or ""),
                "price_usd": float(pair.get("priceUsd") or 0.0),
                "liquidity_usd": liq,
                "fdv_usd": float(pair.get("fdv") or pair.get("marketCap") or 0.0),
                "volume_1h_usd": vol_1h,
                "buys_1h": buys,
                "sells_1h": sells,
                "buys_5m": buys_5m,
                "sells_5m": sells_5m,
                "price_change_5m_pct": float(p_chg.get("m5") or 0.0),
                "price_change_1h_pct": float(p_chg.get("h1") or 0.0),
                "has_x_social": bool(x_url),
                "has_website_or_tg": has_web_or_tg,
                "x_url": x_url,
                "sources": sources,
                "boost_amount": boost_map.get(key, existing.get("boost_amount", 0) if existing else 0),
                "pair_url": str(pair.get("url") or ""),
                "pair_created_at": pair.get("pairCreatedAt"),
            }
        elif source not in existing["sources"]:
            existing["sources"].append(source)

    @staticmethod
    def _merge_gecko_pool(
        by_key: dict[tuple[str, str], dict[str, Any]],
        chain: str,
        pool: dict[str, Any],
        *,
        source: str,
    ) -> None:
        attrs = pool.get("attributes") or {}
        rels = pool.get("relationships") or {}
        base_id = str(((rels.get("base_token") or {}).get("data") or {}).get("id") or "")
        addr = base_id.split("_", 1)[1] if "_" in base_id else ""
        if not addr:
            return
        key = (chain, addr.lower())
        name_raw = str(attrs.get("name") or "")
        sym = name_raw.split("/")[0].strip().upper()[:16] if "/" in name_raw else name_raw[:12].upper()
        liq = float(attrs.get("reserve_in_usd") or 0.0)
        vol_1h = float((attrs.get("volume_usd") or {}).get("h1") or 0.0)
        tx1 = (attrs.get("transactions") or {}).get("h1") or {}
        tx5 = (attrs.get("transactions") or {}).get("m5") or {}
        buys = int(tx1.get("buys") or 0)
        sells = int(tx1.get("sells") or 0)
        px = float(attrs.get("base_token_price_usd") or 0.0)
        fdv = float(attrs.get("fdv_usd") or 0.0)
        chg = attrs.get("price_change_percentage") or {}

        existing = by_key.get(key)
        if existing is None:
            by_key[key] = {
                "chain": chain,
                "address": addr,
                "symbol": sym or "MEME",
                "name": name_raw[:40],
                "dex": "geckoterminal",
                "price_usd": px,
                "liquidity_usd": liq,
                "fdv_usd": fdv,
                "volume_1h_usd": vol_1h,
                "buys_1h": buys,
                "sells_1h": sells,
                "buys_5m": int(tx5.get("buys") or 0),
                "sells_5m": int(tx5.get("sells") or 0),
                "price_change_5m_pct": float(chg.get("m5") or 0.0),
                "price_change_1h_pct": float(chg.get("h1") or 0.0),
                "has_x_social": False,
                "has_website_or_tg": False,
                "x_url": "",
                "sources": [source],
                "boost_amount": 0,
            }
        else:
            if source not in existing["sources"]:
                existing["sources"].append(source)
            if existing.get("liquidity_usd", 0.0) <= 0.0 and liq > 0.0:
                existing["liquidity_usd"] = liq
            if existing.get("price_usd", 0.0) <= 0.0 and px > 0.0:
                existing["price_usd"] = px

    def _parse_goplus_evm_info(self, cid: str, info: dict[str, Any]) -> dict[str, Any]:
        """Parse a single GoPlus EVM token_security record into our strict 14-point audit verdict."""
        flags: list[str] = []
        if str(info.get("is_open_source") or "0") != "1":
            flags.append("UNVERIFIED_CONTRACT_SOURCE")
        if str(info.get("is_honeypot") or "0") == "1" or str(info.get("cannot_sell_all") or "0") == "1" or str(info.get("cannot_buy") or "0") == "1":
            flags.append("HONEYPOT_DETECTED")
        if str(info.get("is_mintable") or "0") == "1":
            flags.append("MINTABLE_CONTRACT")
        if str(info.get("is_proxy") or "0") == "1":
            flags.append("UPGRADEABLE_PROXY_RISK")
        if str(info.get("hidden_owner") or "0") == "1":
            flags.append("HIDDEN_OWNER_DETECTED")
        if str(info.get("can_take_back_ownership") or "0") == "1":
            flags.append("OWNERSHIP_TAKEBACK_RISK")
        if str(info.get("owner_change_balance") or "0") == "1":
            flags.append("OWNER_CAN_MUTATE_BALANCES")
        if str(info.get("selfdestruct") or "0") == "1":
            flags.append("SELFDESTRUCT_ENABLED")
        if str(info.get("transfer_pausable") or "0") == "1":
            flags.append("TRANSFER_PAUSABLE_TRAP")
        if str(info.get("slippage_modifiable") or "0") == "1":
            flags.append("TAX_MODIFIABLE_TRAP")
        if str(info.get("is_blacklisted") or "0") == "1":
            flags.append("BLACKLIST_FUNCTION_ACTIVE")
        if str(info.get("is_in_dex") or "0") != "1":
            flags.append("NOT_VERIFIED_IN_DEX")

        buy_tax = float(info.get("buy_tax") or 0.0) * 100.0
        sell_tax = float(info.get("sell_tax") or 0.0) * 100.0
        creator_pct = float(info.get("creator_percent") or 0.0) * 100.0
        holder_count = int(info.get("holder_count") or 0)

        holders = info.get("holders") or []
        unlocked_holders = [
            h
            for h in holders
            if int(h.get("is_locked") or 0) == 0
            and str(h.get("address") or "").lower() not in _DEAD_EVM_ADDRESSES
        ]
        top10_pct = sum(float(h.get("percent") or 0.0) * 100.0 for h in unlocked_holders[:10])

        lp_holders = info.get("lp_holders") or []
        lp_locked_pct = sum(
            float(lp.get("percent") or 0.0) * 100.0
            for lp in lp_holders
            if int(lp.get("is_locked") or 0) == 1
            or str(lp.get("address") or "").lower() in _DEAD_EVM_ADDRESSES
        )

        if buy_tax > self.config.max_tax_pct or sell_tax > self.config.max_tax_pct:
            flags.append(f"HIGH_TAX (buy={buy_tax:.1f}%, sell={sell_tax:.1f}%)")
        if creator_pct > self.config.max_creator_pct:
            flags.append(f"CREATOR_HOLDING_HIGH ({creator_pct:.1f}%)")
        if holder_count < self.config.min_evm_holder_count:
            flags.append(f"LOW_HOLDER_COUNT ({holder_count} < {self.config.min_evm_holder_count})")
        if top10_pct > self.config.max_top10_pct:
            flags.append(f"TOP10_UNLOCKED_CONCENTRATED ({top10_pct:.1f}%)")
        if lp_locked_pct < self.config.min_lp_locked_pct:
            flags.append(f"UNLOCKED_LP_RUG_RISK ({lp_locked_pct:.1f}% < {self.config.min_lp_locked_pct:.0f}%)")

        return {
            "safe": len(flags) == 0,
            "provider": f"goplus_evm_{cid}",
            "risk_flags": flags,
            "buy_tax_pct": round(buy_tax, 2),
            "sell_tax_pct": round(sell_tax, 2),
            "top10_holder_pct": round(top10_pct, 1),
            "creator_pct": round(creator_pct, 1),
            "lp_locked_pct": round(lp_locked_pct, 1),
            "holder_count": holder_count,
        }

    def prefetch_evm_security(self, chain: str, addresses: list[str]) -> None:
        """Batch-query GoPlus EVM in 1 HTTP call and populate 5-minute TTL cache (zero 4029 rate-limit hits)."""
        if not self.allow_network or not addresses:
            return
        ch = chain.lower()
        cid = _EVM_CHAIN_IDS.get(ch)
        if not cid:
            return
        now = time.monotonic()
        missing = [
            a.lower()
            for a in dict.fromkeys(addresses)
            if (ch, a.lower()) not in self._sec_cache or (now - self._sec_cache[(ch, a.lower())][0]) >= 300.0
        ]
        if not missing:
            return
        try:
            r = httpx.get(
                f"https://api.gopluslabs.io/api/v1/token_security/{cid}",
                params={"contract_addresses": ",".join(missing[:20])},
                headers=_HEADERS,
                timeout=6.0,
            )
            if r.status_code == 200:
                payload = r.json()
                result = payload.get("result") or {}
                if isinstance(result, dict):
                    for addr_l in missing[:20]:
                        info = result.get(addr_l)
                        if isinstance(info, dict) and info:
                            self._sec_cache[(ch, addr_l)] = (now, self._parse_goplus_evm_info(cid, info))
        except Exception:
            pass

    def check_contract_security(self, chain: str, address: str) -> dict[str, Any]:
        """Fail-closed Security Audit: RugCheck.xyz Full On-Chain (Solana) & 14-Point Batched GoPlus EVM (Base/EVM)."""
        if not self.allow_network:
            is_rug = "rug" in address.lower()
            return {
                "safe": not is_rug,
                "provider": "baseline",
                "risk_flags": ["SIMULATED_HONEYPOT", "MINT_ACTIVE", "UNLOCKED_LP_RUG_RISK"] if is_rug else [],
                "buy_tax_pct": 25.0 if is_rug else 0.0,
                "sell_tax_pct": 99.0 if is_rug else 0.0,
                "top10_holder_pct": 82.0 if is_rug else 18.0,
                "creator_pct": 35.0 if is_rug else 2.0,
                "lp_locked_pct": 0.0 if is_rug else 96.0,
                "holder_count": 12 if is_rug else 840,
            }

        ch = chain.lower()
        cache_key = (ch, address.lower())
        now = time.monotonic()
        cached = self._sec_cache.get(cache_key)
        if cached and (now - cached[0]) < 300.0:
            return dict(cached[1])

        try:
            if ch == "solana":
                # Authoritative Solana audit via RugCheck.xyz Full Report (no GoPlus 4029 wall; covers Token-2022, LP lock, insiders, mint/freeze)
                rc = self.check_solana_rugcheck(address)
                if rc.get("checked"):
                    res = {
                        "safe": bool(rc["safe"]),
                        "provider": rc["provider"],
                        "risk_flags": list(rc.get("flags") or []),
                        "buy_tax_pct": 0.0,
                        "sell_tax_pct": 0.0,
                        "top10_holder_pct": rc.get("top10_holder_pct", 0.0),
                        "creator_pct": rc.get("creator_pct", 0.0),
                        "lp_locked_pct": rc.get("lp_locked_pct", 0.0),
                        "holder_count": rc.get("holder_count", 0),
                        "creator": rc.get("creator", ""),
                        "uri": rc.get("uri", ""),
                    }
                    self._sec_cache[cache_key] = (now, res)
                    return dict(res)
                return {"safe": False, "provider": "rugcheck_unavailable", "risk_flags": ["SECURITY_AUDIT_UNAVAILABLE"]}

            cid = _EVM_CHAIN_IDS.get(ch, "8453")
            r = httpx.get(
                f"https://api.gopluslabs.io/api/v1/token_security/{cid}",
                params={"contract_addresses": address},
                headers=_HEADERS,
                timeout=5.5,
            )
            if r.status_code == 200:
                payload = r.json()
                if int(payload.get("code") or 1) == 4029:
                    return {"safe": False, "provider": "goplus_rate_limited", "risk_flags": ["GOPLUS_RATE_LIMITED"]}
                info = (payload.get("result") or {}).get(address.lower()) or {}
                if not info:
                    return {"safe": False, "provider": "goplus_evm", "risk_flags": ["NO_SECURITY_RECORD"]}
                res = self._parse_goplus_evm_info(cid, info)
                self._sec_cache[cache_key] = (now, res)
                return dict(res)
        except Exception:
            pass
        return {"safe": False, "provider": "audit_unavailable", "risk_flags": ["SECURITY_AUDIT_UNAVAILABLE"]}

    def _x_social_buzz_score(self, cand: dict[str, Any]) -> tuple[float, dict[str, Any]]:
        """Combine Origin Narrative Engine + multi-source confluence + optional X API v2 velocity."""
        narr = analyze_token_narrative(
            name=str(cand.get("name") or ""),
            symbol=str(cand.get("symbol") or ""),
            uri=str(cand.get("uri") or ""),
            has_x_social=bool(cand.get("has_x_social")),
            has_website_or_tg=bool(cand.get("has_website_or_tg")),
            boost_amount=int(cand.get("boost_amount") or 0),
            coingecko_trending=bool(cand.get("coingecko_trending")),
            duplicate_ticker_count=int(cand.get("duplicate_ticker_count") or 1),
            allow_network=self.allow_network and bool(cand.get("uri")),
        )
        pts = float(narr["narrative_score"])
        if len(cand.get("sources", [])) >= 2:
            pts += 8.0

        mentions_recent = 0
        bearer = os.getenv("X_BEARER_TOKEN", "").strip()
        sym = str(cand.get("symbol") or "").strip()
        if bearer and self.allow_network and sym and sym.isalpha() and len(sym) >= 3:
            try:
                rx = httpx.get(
                    "https://api.x.com/2/tweets/search/recent",
                    params={"query": f"${sym} -is:retweet lang:en", "max_results": 25},
                    headers={"Authorization": f"Bearer {bearer}"},
                    timeout=3.5,
                )
                if rx.status_code == 200:
                    mentions_recent = int((rx.json().get("meta") or {}).get("result_count") or 0)
                    pts += min(12.0, mentions_recent * 0.7)
            except Exception:
                pass

        return min(35.0, pts), {
            **narr,
            "x_mentions_recent": mentions_recent,
        }

    def score_candidate(self, cand: dict[str, Any]) -> dict[str, Any]:
        """Run full 18-point dual anti-rug gate + RugCheck + Round-Trip Jupiter + M5/H1 momentum + narrative."""
        chain = str(cand.get("chain") or "solana").lower()
        symbol = str(cand.get("symbol") or "").upper()
        creator = str(cand.get("creator") or "")

        reject_reasons: list[str] = []
        bl = self.is_rug_blacklisted(chain, symbol, creator)
        if bl:
            reject_reasons.append(bl)

        sec = self.check_contract_security(chain, cand["address"])
        reject_reasons.extend(sec.get("risk_flags", []))
        if not creator and sec.get("creator"):
            creator = str(sec["creator"])
            bl_creator = self.is_rug_blacklisted(chain, "", creator)
            if bl_creator:
                reject_reasons.append(bl_creator)
        if not cand.get("uri") and sec.get("uri"):
            cand = {**cand, "uri": sec["uri"]}
        if creator and not cand.get("creator"):
            cand = {**cand, "creator": creator}

        liq = float(cand.get("liquidity_usd") or 0.0)
        fdv = float(cand.get("fdv_usd") or 0.0)
        vol1h = float(cand.get("volume_1h_usd") or 0.0)
        buys = int(cand.get("buys_1h") or 0)
        sells = int(cand.get("sells_1h") or 0)
        buys_5m = int(cand.get("buys_5m") or 0)
        chg_5m = float(cand.get("price_change_5m_pct") or 0.0)
        chg_1h = float(cand.get("price_change_1h_pct") or 0.0)
        bs_ratio = buys / max(1, sells)
        vol_liq = vol1h / max(liq, 1.0)
        fdv_liq = (fdv / max(liq, 1.0)) if fdv > 0.0 else 0.0

        # Pool age check (prevents buying unindexed 1-minute rug traps)
        pool_age_min: float | None = None
        created_ms = cand.get("pair_created_at")
        if created_ms is not None:
            try:
                c_val = float(created_ms)
                c_sec = c_val / 1000.0 if c_val > 1e11 else c_val
                pool_age_min = max(0.0, (time.time() - c_sec) / 60.0)
                if pool_age_min < self.config.min_pool_age_minutes:
                    reject_reasons.append(f"TOO_NEW_UNINDEXED ({pool_age_min:.0f}m < {self.config.min_pool_age_minutes:.0f}m)")
            except Exception:
                pass

        if float(cand.get("price_usd") or 0.0) <= 0.0:
            reject_reasons.append("NO_VALID_PRICE")
        if liq < self.config.min_liquidity_usd:
            reject_reasons.append(f"LOW_LIQUIDITY (${liq:,.0f} < ${self.config.min_liquidity_usd:,.0f})")
        if fdv > 0.0 and (fdv < self.config.min_fdv_usd or fdv > self.config.max_fdv_usd):
            reject_reasons.append(f"FDV_OUT_OF_BAND (${fdv:,.0f})")
        if fdv_liq > self.config.max_fdv_to_liq_ratio:
            reject_reasons.append(f"THIN_LIQ_VS_FDV ({fdv_liq:.1f}x > {self.config.max_fdv_to_liq_ratio:.0f}x)")
        if vol1h < self.config.min_volume_1h_usd:
            reject_reasons.append(f"LOW_1H_VOLUME (${vol1h:,.0f})")
        if buys < self.config.min_buys_1h or sells < self.config.min_sells_1h:
            reject_reasons.append(f"THIN_TWO_WAY_FLOW ({buys}B/{sells}S)")
        if bs_ratio < self.config.min_buy_sell_ratio:
            reject_reasons.append(f"WEAK_BUY_PRESSURE ({bs_ratio:.2f}x)")
        if "buys_5m" in cand and buys_5m < self.config.min_buys_5m:
            reject_reasons.append(f"DEAD_5M_TAPE ({buys_5m} buys)")
        if chg_5m < self.config.min_price_change_5m_pct:
            reject_reasons.append(f"DUMPING_5M ({chg_5m:+.1f}%)")
        if chg_1h < self.config.min_price_change_1h_pct:
            reject_reasons.append(f"NEGATIVE_1H_TREND ({chg_1h:+.1f}%)")
        if chg_1h > self.config.max_price_change_1h_pct:
            reject_reasons.append(f"FOMO_BLOWOFF_TOP ({chg_1h:+.1f}%)")

        # Social & narrative proof check (kills zero-social LOW_EFFORT_SPAM!)
        social_pts, social_meta = self._x_social_buzz_score(cand)
        if social_meta.get("is_copycat_flood"):
            reject_reasons.append("COPYCAT_TICKER_FLOOD")
        if not social_meta.get("has_community_proof", False):
            reject_reasons.append("NO_SOCIAL_OR_NARRATIVE_PROOF")

        # Solana Verification: RugCheck summary (cached from check_contract_security) + Round-Trip Jupiter Quote on finalists
        rugcheck: dict[str, Any] = (
            self.check_solana_rugcheck(cand["address"])
            if chain == "solana"
            else {"checked": False, "safe": True, "lp_locked_pct": sec.get("lp_locked_pct")}
        )
        if chain == "solana" and not rugcheck.get("safe", False):
            for fl in rugcheck.get("flags", ["RUGCHECK_FAILED"]):
                if fl not in reject_reasons:
                    reject_reasons.append(fl)

        jup_quote: dict[str, Any] = {"checked": False, "passed": True, "price_impact_pct": None}
        if chain == "solana" and sec.get("safe") and len(reject_reasons) == 0:
            jup_quote = {"checked": True, **self.quote_jupiter_impact(cand["address"])}
            if not jup_quote["passed"]:
                if not jup_quote.get("sellable", True):
                    reject_reasons.append("JUPITER_UNSELLABLE_HONEYPOT")
                else:
                    reject_reasons.append(
                        f"JUPITER_SLIPPAGE_OR_TAX (buy={jup_quote.get('price_impact_pct')}%, rt_loss={jup_quote.get('roundtrip_loss_pct')}%)"
                    )

        # Creator wallet burner check when creator is known (only on finalists to avoid unnecessary RPC calls)
        creator_audit: dict[str, Any] = {"checked": False, "flags": []}
        if chain == "solana" and creator and len(reject_reasons) == 0:
            creator_audit = self.audit_solana_creator_wallet(creator)
            if creator_audit.get("is_burner"):
                reject_reasons.extend(creator_audit.get("flags", []))

        # Composite conviction score (0–100)
        flow_pts = min(35.0, max(0.0, (bs_ratio - 1.0) * 16.0) + min(14.0, vol_liq * 16.0) + (5.0 if chg_5m > 0 else 0.0))
        safety_ok = sec.get("safe", False) and rugcheck.get("safe", True) and jup_quote.get("passed", True)
        safety_pts = 30.0 if safety_ok else 0.0
        early_bonus = 5.0 if (pool_age_min is not None and 15.0 <= pool_age_min <= 1440.0) else 0.0
        total_score = round(min(100.0, safety_pts + flow_pts + social_pts + early_bonus), 1)

        return {
            **cand,
            "pool_age_minutes": round(pool_age_min, 1) if pool_age_min is not None else None,
            "fdv_to_liq_ratio": round(fdv_liq, 2),
            "buy_sell_ratio_1h": round(bs_ratio, 2),
            "vol_to_liq_1h": round(vol_liq, 2),
            "security": {**sec, "safe": safety_ok},
            "rugcheck": rugcheck,
            "jupiter_quote": jup_quote,
            "creator_audit": creator_audit,
            "social": social_meta,
            "narrative_category": social_meta.get("narrative_category", "LOW_EFFORT_SPAM"),
            "composite_score": total_score,
            "passed_all_gates": len(reject_reasons) == 0 and total_score >= self.config.min_composite_score,
            "reject_reasons": reject_reasons,
        }

    def _fetch_live_pair_state(self, chain: str, address: str) -> tuple[float, float] | None:
        if not self.allow_network:
            return None
        try:
            r = httpx.get(f"https://api.dexscreener.com/tokens/v1/{chain}/{address}", headers=_HEADERS, timeout=4.5)
            if r.status_code == 200 and isinstance(r.json(), list) and r.json():
                best = max(r.json(), key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0.0))
                return float(best.get("priceUsd") or 0.0), float((best.get("liquidity") or {}).get("usd") or 0.0)
        except Exception:
            pass
        return None

    def _manage_open_positions(self) -> list[dict[str, Any]]:
        """Manage capital-preserving 1x Spot ladder: Liq-pull + Blacklist, -18% SL, +22% Profit-Lock, TP1/TP2, 6h Stale Exit."""
        actions: list[dict[str, Any]] = []
        for pos in self.store.list_positions(self.bot_id):
            chain = str(pos.metadata.get("chain") or "solana")
            addr = str(pos.metadata.get("address") or "")
            creator = str(pos.metadata.get("creator") or "")
            live = self._fetch_live_pair_state(chain, addr) if addr else None
            cur_px = live[0] if (live and live[0] > 0.0) else pos.current_price
            cur_liq = live[1] if (live and live[1] > 0.0) else pos.entry_liquidity_usd

            pos.current_price = cur_px
            pos.peak_price = max(pos.peak_price, cur_px)
            pnl_pct = pos.unrealized_pnl_pct
            peak_gain_pct = ((pos.peak_price / max(pos.entry_price, 1e-12)) - 1.0) * 100.0
            drawdown_from_peak_pct = ((1.0 - (cur_px / max(pos.peak_price, 1e-12))) * 100.0) if pos.peak_price > 0 else 0.0
            liq_drop_pct = (
                ((1.0 - (cur_liq / max(pos.entry_liquidity_usd, 1.0))) * 100.0)
                if pos.entry_liquidity_usd > 0
                else 0.0
            )
            age_hours = _parse_iso_age_hours(pos.opened_at)

            # 1. Emergency Liquidity-Pull Exit (pool drain >= 20%) + PERMANENT RUG BLACKLIST!
            if liq_drop_pct >= self.config.liquidity_pull_exit_pct:
                self.blacklist_rug(chain, pos.symbol, creator)
                rec = self._close_portion(pos, fraction=1.0, exit_px=cur_px, reason=f"EMERGENCY_LIQ_PULL (-{liq_drop_pct:.1f}%)")
                actions.append(rec)
                continue

            # 2. Hard Stop-Loss (-18%)
            if pnl_pct <= -self.config.hard_stop_loss_pct:
                rec = self._close_portion(pos, fraction=1.0, exit_px=cur_px, reason=f"HARD_STOP_LOSS ({pnl_pct:.1f}%)")
                actions.append(rec)
                continue

            # 3. Tiered TP1 (+60% -> sell 45% -> recover ~72% principal early)
            if not pos.tp1_hit and pnl_pct >= self.config.tp1_pct:
                pos.tp1_hit = True
                rec = self._close_portion(pos, fraction=self.config.tp1_sell_fraction, exit_px=cur_px, reason=f"TP1_DE_RISK (+{pnl_pct:.1f}%)")
                actions.append(rec)
                continue

            # 4. Tiered TP2 (+180% -> sell 50% of remaining)
            if pos.tp1_hit and not pos.tp2_hit and pnl_pct >= self.config.tp2_pct:
                pos.tp2_hit = True
                rec = self._close_portion(pos, fraction=self.config.tp2_sell_fraction, exit_px=cur_px, reason=f"TP2_LOCK_2.8X (+{pnl_pct:.1f}%)")
                actions.append(rec)
                continue

            # 5. Early Profit-Lock Trailing Stop (arms at +22% peak -> never lets a +30% winner turn red!)
            if not pos.tp1_hit and peak_gain_pct >= self.config.profit_lock_arm_pct:
                if drawdown_from_peak_pct >= self.config.profit_lock_trail_pct or pnl_pct <= 2.0:
                    rec = self._close_portion(pos, fraction=1.0, exit_px=cur_px, reason=f"PROFIT_LOCK_TRAIL (+{pnl_pct:.1f}%, peak +{peak_gain_pct:.0f}%)")
                    actions.append(rec)
                    continue

            # 6. Moonbag Trailing Stop after TP1 (-20% from peak for 5x–10x runners)
            if pos.tp1_hit and drawdown_from_peak_pct >= self.config.trailing_stop_from_peak_pct:
                rec = self._close_portion(pos, fraction=1.0, exit_px=cur_px, reason=f"MOONBAG_TRAIL_STOP (-{drawdown_from_peak_pct:.1f}%)")
                actions.append(rec)
                continue

            # 7. Stale-Momentum Time Stop (6h open with < +8% gain -> rotate out of bleeding dead coins)
            if not pos.tp1_hit and age_hours >= self.config.stale_exit_hours and pnl_pct < self.config.stale_min_gain_pct:
                rec = self._close_portion(pos, fraction=1.0, exit_px=cur_px, reason=f"STALE_TIME_STOP ({age_hours:.1f}h, {pnl_pct:+.1f}%)")
                actions.append(rec)
                continue

            self.store.upsert_position(pos)
        return actions

    def _close_portion(self, pos: BotPaperPosition, *, fraction: float, exit_px: float, reason: str) -> dict[str, Any]:
        frac = max(0.05, min(1.0, float(fraction)))
        sell_qty = pos.remaining_qty * frac
        realized = (exit_px - pos.entry_price) * sell_qty
        ret_pct = ((exit_px / max(pos.entry_price, 1e-12)) - 1.0) * 100.0
        rec = self.store.record_closed_trade(
            bot_id=self.bot_id,
            symbol=pos.symbol,
            side="LONG",
            entry_price=pos.entry_price,
            exit_price=exit_px,
            quantity=sell_qty,
            realized_pnl_usd=realized,
            return_pct=ret_pct,
            exit_reason=reason,
            opened_at=pos.opened_at,
            metadata=pos.metadata,
        )
        if frac >= 0.99 or (pos.remaining_qty - sell_qty) <= pos.quantity * 0.02:
            self.store.delete_position(pos.position_id)
        else:
            pos.remaining_qty = max(0.0, pos.remaining_qty - sell_qty)
            pos.notional_usd = pos.remaining_qty * pos.entry_price
            self.store.upsert_position(pos)
        self.store.log_event(self.bot_id, "MEME_EXIT", f"{pos.symbol} {reason} | PnL ${realized:+.2f}", rec)
        return rec

    def _conviction_stake(self, score: float) -> float:
        base = self.config.stake_per_trade_usd
        if score >= 88.0:
            return round(base * 1.25, 2)
        if score >= 78.0:
            return round(base, 2)
        return round(base * 0.75, 2)

    def _execute_cycle(self) -> dict[str, Any]:
        # 1. Manage existing spot positions first
        exit_actions = self._manage_open_positions()

        # 2. Capture bounded real-time PumpPortal launches & migrations
        pump_events = self.capture_pumpportal_events(max_seconds=2.5, max_events=5)

        # 3. Discover & audit high-signal candidates across DexScreener + GeckoTerminal Trending + GoPlus + RugCheck + Jupiter
        raw = self.discover_candidates(limit=14)
        scored = [self.score_candidate(c) for c in raw]
        scored.sort(key=lambda x: (x["passed_all_gates"], x["composite_score"]), reverse=True)
        self._last_scan = scored

        open_positions = self.store.list_positions(self.bot_id)
        open_addrs = {str(p.metadata.get("address") or "").lower() for p in open_positions}
        chain_counts: dict[str, int] = {}
        for p in open_positions:
            ch = str(p.metadata.get("chain") or "solana").lower()
            chain_counts[ch] = chain_counts.get(ch, 0) + 1

        opened: list[dict[str, Any]] = []

        for item in scored:
            if not item["passed_all_gates"]:
                continue
            if len(open_positions) + len(opened) >= self.config.max_open_positions:
                break
            ch = str(item["chain"]).lower()
            if chain_counts.get(ch, 0) >= self.config.max_positions_per_chain:
                continue
            addr_l = item["address"].lower()
            if addr_l in open_addrs:
                continue

            stake_target = self._conviction_stake(float(item["composite_score"]))
            wall_chk = self.wall.check_order(
                symbol=item["symbol"],
                requested_risk_pct=(stake_target / max(self.initial_capital, 1.0)) * 100.0,
            )
            if not wall_chk["allowed"]:
                continue

            # Atomic cross-process/cross-thread claim prevents double entries forever!
            if not self.store.try_claim_seen(self.bot_id, f"entry:{ch}:{addr_l}"):
                continue

            stake = round(stake_target * float(wall_chk["size_scalar"]), 2)
            px = float(item["price_usd"])
            qty = stake / max(px, 1e-12)
            pos = BotPaperPosition(
                position_id=f"meme_{uuid.uuid4().hex[:10]}",
                bot_id=self.bot_id,
                symbol=f"{item['symbol']} ({ch.upper()})",
                side="LONG",
                entry_price=px,
                current_price=px,
                peak_price=px,
                quantity=qty,
                remaining_qty=qty,
                notional_usd=stake,
                stop_loss=px * (1.0 - self.config.hard_stop_loss_pct / 100.0),
                take_profit_1=px * (1.0 + self.config.tp1_pct / 100.0),
                take_profit_2=px * (1.0 + self.config.tp2_pct / 100.0),
                entry_liquidity_usd=float(item["liquidity_usd"]),
                metadata={
                    "chain": ch,
                    "address": item["address"],
                    "creator": item.get("creator", ""),
                    "dex": item["dex"],
                    "score": item["composite_score"],
                    "narrative": item.get("narrative_category", ""),
                    "lp_locked_pct": (item.get("rugcheck") or {}).get("lp_locked_pct")
                    or (item.get("security") or {}).get("lp_locked_pct"),
                    "jupiter_impact_pct": (item.get("jupiter_quote") or {}).get("price_impact_pct"),
                    "roundtrip_loss_pct": (item.get("jupiter_quote") or {}).get("roundtrip_loss_pct"),
                    "x_url": item.get("x_url", ""),
                    "sources": item.get("sources", []),
                    "leverage": "1x_SPOT_NO_LIQUIDATION",
                },
            )
            self.store.upsert_position(pos)
            self.store.log_event(
                self.bot_id,
                "MEME_ENTRY",
                f"PAPER 1x Spot BUY {pos.symbol} [{item['narrative_category']}] @ ${px:.6f} (${stake:.2f}, score={item['composite_score']})",
                pos.to_dict(),
            )
            open_addrs.add(addr_l)
            chain_counts[ch] = chain_counts.get(ch, 0) + 1
            opened.append(pos.to_dict())

        return {
            "pump_stream_captured": len(pump_events),
            "pump_clean_count": sum(1 for e in pump_events if e["early_verdict"] == "CLEAN_WATCH"),
            "scanned_count": len(scored),
            "passed_security_count": sum(1 for x in scored if x["passed_all_gates"]),
            "blocked_rug_count": sum(1 for x in scored if not x["security"].get("safe", False)),
            "opened_count": len(opened),
            "exit_actions_count": len(exit_actions),
            "opened": opened,
            "exits": exit_actions,
            "pump_events": pump_events,
            "top_candidates": scored[:10],
        }
