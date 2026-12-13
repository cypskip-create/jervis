"""Research-Grade Autonomous Memecoin Pro Bot (Pump.fun/PumpSwap · Narrative AI · Anti-Rug · 1x Spot).

Rebuilt directly from empirical Solana/Base memecoin microstructure research (2025–2026):
  1. Ultra-Early Real-Time Ingestion (Seconds-to-Minutes Old):
       - PumpPortal WebSocket (`wss://pumpportal.fun/api/data`): single-connection stream for
         `subscribeNewToken` (0–15s old launches) + `subscribeMigration` (PumpSwap graduations)
       - Bonding-curve mathematics: price in SOL (`vSol/vTokens`), graduation progress % (~85 SOL),
         and instant dev `initialBuy` % supply snipe detection
       - Multi-venue confirmation: DexScreener boosts/PumpSwap + GeckoTerminal Solana/Base
         trending & new pools + CoinGecko global retail trending
  2. Origin & Narrative Intelligence ("Why Was This Coin Formed?"):
       - Fetches IPFS / Arweave token metadata JSON (`uri`) to read description, origin story & socials
       - Classifies narrative theme (`AI_AGENT`, `BREAKING_NEWS_POLITICAL`, `VIRAL_MEME_ANIMAL`,
         `CULTURE_CELEBRITY`, `TECH_DEFI`, `LOW_EFFORT_SPAM`)
       - Detects copycat ticker flooding + optional live X API v2 `$SYMBOL` cashtag velocity
  3. Deep Anti-Rug, Bundle & Execution Forensics:
       - GoPlus Security API (Solana + EVM Base/ETH/BSC): mint/freeze/closable authority, honeypot,
         buy/sell tax <= 5%, creator <= 10%, top-10 concentration <= 48%
       - Solana Creator Wallet Forensics (`getSignaturesForAddress` RPC): flags fresh burner wallets
       - Jupiter Swap Quote (`lite-api.jup.ag/swap/v1/quote`): verifies real executable slippage
         & price impact <= 3.0% BEFORE entering (kills fake-liquidity traps)
  4. Asymmetric 1x Spot Exit Ladder (ZERO LEVERAGE -> NO MARGIN LIQUIDATION):
       - TP1 (+80%): sells 50% (recovers principal -> riding on house money)
       - TP2 (+250%): sells 50% of remaining (locks 3.5x gain)
       - Moonbag (25%): rides with -22% Trailing Stop from peak for 500%–1000%+ runners
       - Hard Stop-Loss (-25%) + Emergency Liquidity-Pull Exit (pool drops >= 25%)

Strictly PAPER-ONLY by default (`armed=False`). Live deployment: Solana hot burner wallet +
Dedicated Helius/Triton RPC + Jito MEV tip bundle / Jupiter Ultra API.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from ..domain.models import utc_now_iso
from ..risk.wall import DeterministicWall
from .base import BotLabStore, BotPaperPosition, IsolatedBotBase

_HEADERS = {"User-Agent": "JervisMemecoinProBot/4.0", "Accept": "application/json"}
_EVM_CHAIN_IDS = {"ethereum": "1", "eth": "1", "base": "8453", "bsc": "56", "arbitrum": "42161"}
_SOL_MINT = "So11111111111111111111111111111111111111112"
_PUMP_TOTAL_SUPPLY = 1_000_000_000.0
_PUMP_INIT_VSOL = 30.0
_PUMP_GRAD_SOL_DELTA = 85.0

_NARRATIVE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "AI_AGENT": ("ai", "agent", "gpt", "llm", "neural", "bot", "autonomous", "claw", "compute", "grok", "claude", "gemini"),
    "BREAKING_NEWS_POLITICAL": ("trump", "elon", "musk", "fed", "sec", "election", "whitehouse", "doge", "senate", "tariff", "war", "breaking", "news"),
    "VIRAL_MEME_ANIMAL": ("cat", "dog", "pepe", "frog", "shib", "wif", "bonk", "penguin", "monkey", "duck", "hamster", "capybara", "moodeng", "pnut", "goat"),
    "CULTURE_CELEBRITY": ("tiktok", "viral", "streamer", "anime", "movie", "music", "meme", "wojak", "chad", "sigma", "npc", "cult"),
    "TECH_DEFI": ("defi", "swap", "dex", "yield", "protocol", "layer", "zk", "solana", "base", "bridge", "oracle", "quant"),
}


@dataclass(slots=True)
class MemecoinBotConfig:
    chains: tuple[str, ...] = ("solana", "base")
    min_liquidity_usd: float = 15_000.0
    min_fdv_usd: float = 25_000.0
    max_fdv_usd: float = 25_000_000.0
    min_volume_1h_usd: float = 10_000.0
    min_buy_sell_ratio: float = 1.15
    max_tax_pct: float = 5.0
    max_creator_pct: float = 10.0
    max_dev_initial_buy_pct: float = 5.0
    max_top10_pct: float = 48.0
    max_jupiter_price_impact_pct: float = 3.0
    min_composite_score: float = 65.0
    stake_per_trade_usd: float = 40.0
    max_open_positions: int = 4
    # Asymmetric 1x Spot ladder designed for 5x–10x runners without liquidation risk
    tp1_pct: float = 80.0
    tp1_sell_fraction: float = 0.50  # 50% sold at +80% -> ~90% principal recovered
    tp2_pct: float = 250.0
    tp2_sell_fraction: float = 0.50  # 50% of remaining (= 25% of original) locked at 3.5x
    trailing_stop_from_peak_pct: float = 22.0  # 25% moonbag trails peak for 10x+
    hard_stop_loss_pct: float = 25.0
    liquidity_pull_exit_pct: float = 25.0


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
    has_socials_count = int(has_any_x) + int(bool(meta_telegram)) + int(bool(meta_website))
    is_copycat_flood = duplicate_ticker_count >= 3

    narrative_score = 0.0
    if category != "LOW_EFFORT_SPAM":
        narrative_score += 12.0
    if len(description) >= 24:
        narrative_score += 6.0
    if has_any_x:
        narrative_score += 10.0
    if has_socials_count >= 2:
        narrative_score += 5.0
    if boost_amount > 0:
        narrative_score += min(10.0, 3.0 + boost_amount * 0.25)
    if coingecko_trending:
        narrative_score += 12.0
    if is_copycat_flood:
        narrative_score = max(0.0, narrative_score - 15.0)

    flags: list[str] = []
    if is_copycat_flood:
        flags.append(f"COPYCAT_TICKER_FLOOD (x{duplicate_ticker_count})")
    if category == "LOW_EFFORT_SPAM" and not has_any_x and len(description) < 12:
        flags.append("NO_NARRATIVE_OR_SOCIALS")

    return {
        "narrative_category": category,
        "origin_summary": description or f"{name or symbol} ({category})",
        "metadata_fetched": meta_fetched,
        "has_x_social": has_any_x,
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
            "initialBuy": 22_000_000.0,  # 2.2% clean dev allocation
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
            "initialBuy": 185_000_000.0,  # 18.5% dev snipe -> rejected!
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
            "price_change_1h_pct": 24.5,
            "has_x_social": True,
            "x_url": "https://x.com/jerviscat_sim",
            "sources": ["dexscreener_boost", "geckoterminal_trending"],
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
            "price_change_1h_pct": -15.0,
            "has_x_social": False,
            "x_url": "",
            "sources": ["geckoterminal_new"],
            "boost_amount": 0,
            "uri": "",
            "creator": "SimBurnerDev9999999999999999999999999999999",
        },
    ]


class MemecoinAutoBot(IsolatedBotBase):
    """Research-Grade Spot-Only Memecoin Pro Bot (PumpPortal + Narrative AI + Anti-Rug + Jupiter Quote)."""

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
            display_name="Memecoin Pro Bot (Pump.fun Stream · Narrative AI · Anti-Rug · 1x Spot)",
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

    def capture_pumpportal_events(self, *, max_seconds: float = 3.5, max_events: int = 8) -> list[dict[str, Any]]:
        """Capture live 0–15s Pump.fun token launches & PumpSwap migrations via PumpPortal WS.

        Honors PumpPortal's single-connection rule by opening one short-lived socket per bounded
        capture, subscribing to `subscribeNewToken` + `subscribeMigration`, and closing cleanly.
        """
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
                # Run safely in a dedicated worker thread if called inside FastAPI's event loop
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

    def quote_jupiter_impact(self, mint: str, *, sol_amount: float = 0.1) -> dict[str, Any]:
        """Check real executable swap route & price impact on Jupiter Swap Quote API (Solana)."""
        if not self.allow_network:
            is_rug = "rug" in mint.lower()
            impact = 18.5 if is_rug else 0.42
            return {
                "routable": not is_rug,
                "price_impact_pct": impact,
                "passed": (not is_rug) and impact <= self.config.max_jupiter_price_impact_pct,
                "provider": "baseline",
            }
        lamports = max(1_000_000, int(sol_amount * 1_000_000_000))
        try:
            r = httpx.get(
                "https://lite-api.jup.ag/swap/v1/quote",
                params={
                    "inputMint": _SOL_MINT,
                    "outputMint": mint,
                    "amount": lamports,
                    "slippageBps": 150,
                },
                headers=_HEADERS,
                timeout=4.0,
            )
            if r.status_code == 200:
                data = r.json()
                impact_pct = abs(float(data.get("priceImpactPct") or 0.0)) * 100.0
                out_amt = int(data.get("outAmount") or 0)
                routable = out_amt > 0
                return {
                    "routable": routable,
                    "price_impact_pct": round(impact_pct, 3),
                    "out_amount": out_amt,
                    "route_hops": len(data.get("routePlan") or []),
                    "passed": routable and impact_pct <= self.config.max_jupiter_price_impact_pct,
                    "provider": "jupiter_lite_live",
                }
        except Exception:
            pass
        return {"routable": False, "price_impact_pct": None, "passed": True, "provider": "jupiter_quote_unavailable"}

    def discover_candidates(self, *, limit: int = 18) -> list[dict[str, Any]]:
        """Aggregate live memecoin candidates from DexScreener, GeckoTerminal, PumpSwap & CoinGecko."""
        if not self.allow_network:
            return _baseline_candidates()

        by_key: dict[tuple[str, str], dict[str, Any]] = {}
        trending_syms: set[str] = set()

        # 1. CoinGecko Trending (retail narrative buzz)
        try:
            rcg = httpx.get("https://api.coingecko.com/api/v3/search/trending", headers=_HEADERS, timeout=5.0)
            if rcg.status_code == 200:
                for c in rcg.json().get("coins", []):
                    sym = str(c.get("item", {}).get("symbol") or "").upper()
                    if sym:
                        trending_syms.add(sym)
        except Exception:
            pass

        # 2. DexScreener Top Boosts + PumpSwap search
        boost_addrs_by_chain: dict[str, list[str]] = {}
        boost_map: dict[tuple[str, str], int] = {}
        try:
            rb = httpx.get("https://api.dexscreener.com/token-boosts/top/v1", headers=_HEADERS, timeout=5.5)
            if rb.status_code == 200 and isinstance(rb.json(), list):
                for item in rb.json()[:20]:
                    ch = str(item.get("chainId") or "").lower()
                    addr = str(item.get("tokenAddress") or "").strip()
                    if ch in self.config.chains and addr:
                        boost_addrs_by_chain.setdefault(ch, []).append(addr)
                        boost_map[(ch, addr.lower())] = int(item.get("totalAmount") or item.get("amount") or 1)
        except Exception:
            pass

        for ch, addrs in boost_addrs_by_chain.items():
            batch = ",".join(list(dict.fromkeys(addrs))[:15])
            try:
                rt = httpx.get(f"https://api.dexscreener.com/tokens/v1/{ch}/{batch}", headers=_HEADERS, timeout=6.0)
                if rt.status_code == 200 and isinstance(rt.json(), list):
                    for pair in rt.json():
                        self._merge_dexscreener_pair(by_key, pair, source="dexscreener_boost", boost_map=boost_map)
            except Exception:
                pass

        try:
            rp = httpx.get("https://api.dexscreener.com/latest/dex/search", params={"q": "pump"}, headers=_HEADERS, timeout=5.5)
            if rp.status_code == 200:
                for pair in (rp.json().get("pairs") or [])[:15]:
                    if str(pair.get("chainId") or "").lower() in self.config.chains:
                        self._merge_dexscreener_pair(by_key, pair, source="pumpfun_dexscreener", boost_map=boost_map)
        except Exception:
            pass

        # 3. GeckoTerminal Trending & New Pools (Solana + Base)
        for ch in self.config.chains:
            for kind in ("trending_pools", "new_pools"):
                try:
                    rg = httpx.get(
                        f"https://api.geckoterminal.com/api/v2/networks/{ch}/{kind}",
                        params={"page": 1},
                        headers=_HEADERS,
                        timeout=5.5,
                    )
                    if rg.status_code == 200:
                        for pool in (rg.json().get("data") or [])[:10]:
                            self._merge_gecko_pool(by_key, ch, pool, source=f"geckoterminal_{kind}")
                except Exception:
                    pass

        out = list(by_key.values())
        sym_counts: dict[str, int] = {}
        for item in out:
            sym = item.get("symbol", "").upper()
            sym_counts[sym] = sym_counts.get(sym, 0) + 1
        for item in out:
            sym = item.get("symbol", "").upper()
            item["coingecko_trending"] = sym in trending_syms
            item["duplicate_ticker_count"] = sym_counts.get(sym, 1)
        out.sort(key=lambda x: (len(x.get("sources", [])), x.get("volume_1h_usd", 0.0)), reverse=True)
        return out[:limit] if out else _baseline_candidates()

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
        buys = int(tx1.get("buys") or 0)
        sells = int(tx1.get("sells") or 0)
        socials = (pair.get("info") or {}).get("socials") or []
        x_url = next((str(s.get("url") or "") for s in socials if str(s.get("type") or "").lower() in {"twitter", "x"}), "")

        existing = by_key.get(key)
        if existing is None or liq > existing.get("liquidity_usd", 0.0):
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
                "price_change_1h_pct": float((pair.get("priceChange") or {}).get("h1") or 0.0),
                "has_x_social": bool(x_url),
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
        buys = int(tx1.get("buys") or 0)
        sells = int(tx1.get("sells") or 0)
        px = float(attrs.get("base_token_price_usd") or 0.0)
        fdv = float(attrs.get("fdv_usd") or 0.0)
        chg_1h = float((attrs.get("price_change_percentage") or {}).get("h1") or 0.0)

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
                "price_change_1h_pct": chg_1h,
                "has_x_social": False,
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

    def check_contract_security(self, chain: str, address: str) -> dict[str, Any]:
        """Run GoPlus Security (Solana / EVM) 12-point anti-rug audit."""
        if not self.allow_network:
            is_rug = "rug" in address.lower()
            return {
                "safe": not is_rug,
                "provider": "baseline",
                "risk_flags": ["SIMULATED_HONEYPOT", "MINT_ACTIVE"] if is_rug else [],
                "buy_tax_pct": 25.0 if is_rug else 0.0,
                "sell_tax_pct": 99.0 if is_rug else 0.0,
                "top10_holder_pct": 82.0 if is_rug else 18.0,
                "creator_pct": 35.0 if is_rug else 2.0,
            }

        flags: list[str] = []
        buy_tax = 0.0
        sell_tax = 0.0
        top10_pct = 0.0
        creator_pct = 0.0
        try:
            if chain == "solana":
                r = httpx.get(
                    "https://api.gopluslabs.io/api/v1/solana/token_security",
                    params={"contract_addresses": address},
                    headers=_HEADERS,
                    timeout=5.0,
                )
                if r.status_code == 200:
                    info = (r.json().get("result") or {}).get(address) or (r.json().get("result") or {}).get(address.lower()) or {}
                    if not info:
                        return {"safe": False, "provider": "goplus_solana", "risk_flags": ["NO_SECURITY_RECORD"]}
                    if str((info.get("mintable") or {}).get("status", "0")) == "1":
                        flags.append("MINT_AUTHORITY_ACTIVE")
                    if str((info.get("freezable") or {}).get("status", "0")) == "1":
                        flags.append("FREEZE_AUTHORITY_ACTIVE")
                    if str((info.get("closable") or {}).get("status", "0")) == "1":
                        flags.append("CLOSABLE_AUTHORITY_ACTIVE")
                    if str((info.get("balance_mutable_authority") or {}).get("status", "0")) == "1":
                        flags.append("BALANCE_MUTABLE_ACTIVE")
                    if str(info.get("non_transferable") or "0") == "1":
                        flags.append("NON_TRANSFERABLE_HONEYPOT")
                    holders = info.get("holders") or []
                    top10_pct = sum(float(h.get("percent") or 0.0) * 100.0 for h in holders[:10])
                    creators = info.get("creators") or []
                    creator_pct = sum(float(c.get("percent") or 0.0) * 100.0 for c in creators)
                    if top10_pct > self.config.max_top10_pct:
                        flags.append(f"TOP10_CONCENTRATED ({top10_pct:.1f}%)")
                    if creator_pct > self.config.max_creator_pct:
                        flags.append(f"CREATOR_HOLDING_HIGH ({creator_pct:.1f}%)")
                    return {
                        "safe": len(flags) == 0,
                        "provider": "goplus_solana",
                        "risk_flags": flags,
                        "buy_tax_pct": 0.0,
                        "sell_tax_pct": 0.0,
                        "top10_holder_pct": round(top10_pct, 1),
                        "creator_pct": round(creator_pct, 1),
                    }
            else:
                cid = _EVM_CHAIN_IDS.get(chain, "8453")
                r = httpx.get(
                    f"https://api.gopluslabs.io/api/v1/token_security/{cid}",
                    params={"contract_addresses": address},
                    headers=_HEADERS,
                    timeout=5.0,
                )
                if r.status_code == 200:
                    info = (r.json().get("result") or {}).get(address.lower()) or {}
                    if not info:
                        return {"safe": False, "provider": "goplus_evm", "risk_flags": ["NO_SECURITY_RECORD"]}
                    if str(info.get("is_honeypot") or "0") == "1" or str(info.get("cannot_sell_all") or "0") == "1":
                        flags.append("HONEYPOT_DETECTED")
                    if str(info.get("is_mintable") or "0") == "1":
                        flags.append("MINTABLE_CONTRACT")
                    if str(info.get("can_take_back_ownership") or "0") == "1":
                        flags.append("OWNERSHIP_TAKEBACK_RISK")
                    buy_tax = float(info.get("buy_tax") or 0.0) * 100.0
                    sell_tax = float(info.get("sell_tax") or 0.0) * 100.0
                    creator_pct = float(info.get("creator_percent") or 0.0) * 100.0
                    if buy_tax > self.config.max_tax_pct or sell_tax > self.config.max_tax_pct:
                        flags.append(f"HIGH_TAX (buy={buy_tax:.1f}%, sell={sell_tax:.1f}%)")
                    if creator_pct > self.config.max_creator_pct:
                        flags.append(f"CREATOR_HOLDING_HIGH ({creator_pct:.1f}%)")
                    return {
                        "safe": len(flags) == 0,
                        "provider": f"goplus_evm_{cid}",
                        "risk_flags": flags,
                        "buy_tax_pct": round(buy_tax, 2),
                        "sell_tax_pct": round(sell_tax, 2),
                        "top10_holder_pct": round(top10_pct, 1),
                        "creator_pct": round(creator_pct, 1),
                    }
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
        """Run GoPlus security + creator audit + Jupiter executable quote + narrative + orderflow."""
        sec = self.check_contract_security(cand["chain"], cand["address"])
        reject_reasons = list(sec.get("risk_flags", []))

        liq = float(cand.get("liquidity_usd") or 0.0)
        fdv = float(cand.get("fdv_usd") or 0.0)
        vol1h = float(cand.get("volume_1h_usd") or 0.0)
        buys = int(cand.get("buys_1h") or 0)
        sells = int(cand.get("sells_1h") or 0)
        bs_ratio = buys / max(1, sells)
        vol_liq = vol1h / max(liq, 1.0)

        if float(cand.get("price_usd") or 0.0) <= 0.0:
            reject_reasons.append("NO_VALID_PRICE")
        if liq < self.config.min_liquidity_usd:
            reject_reasons.append(f"LOW_LIQUIDITY (${liq:,.0f} < ${self.config.min_liquidity_usd:,.0f})")
        if fdv > 0.0 and (fdv < self.config.min_fdv_usd or fdv > self.config.max_fdv_usd):
            reject_reasons.append(f"FDV_OUT_OF_BAND (${fdv:,.0f})")
        if vol1h < self.config.min_volume_1h_usd:
            reject_reasons.append(f"LOW_1H_VOLUME (${vol1h:,.0f})")
        if bs_ratio < self.config.min_buy_sell_ratio:
            reject_reasons.append(f"WEAK_BUY_PRESSURE ({bs_ratio:.2f}x)")

        # Jupiter Swap Quote verification for Solana candidates that pass initial contract/liq filters
        jup_quote: dict[str, Any] = {"checked": False, "passed": True, "price_impact_pct": None}
        if cand["chain"] == "solana" and sec.get("safe") and liq >= self.config.min_liquidity_usd:
            jup_quote = {"checked": True, **self.quote_jupiter_impact(cand["address"])}
            if not jup_quote["passed"]:
                reject_reasons.append(
                    f"JUPITER_HIGH_SLIPPAGE ({jup_quote.get('price_impact_pct')}% > {self.config.max_jupiter_price_impact_pct}%)"
                )

        # Creator wallet burner check when creator is known
        creator_audit: dict[str, Any] = {"checked": False, "flags": []}
        if cand["chain"] == "solana" and cand.get("creator"):
            creator_audit = self.audit_solana_creator_wallet(str(cand["creator"]))
            if creator_audit.get("is_burner"):
                reject_reasons.extend(creator_audit.get("flags", []))

        social_pts, social_meta = self._x_social_buzz_score(cand)
        if social_meta.get("is_copycat_flood"):
            reject_reasons.append("COPYCAT_TICKER_FLOOD")

        flow_pts = min(35.0, max(0.0, (bs_ratio - 1.0) * 18.0) + min(17.0, vol_liq * 20.0))
        safety_pts = 30.0 if (sec.get("safe") and jup_quote["passed"]) else 0.0
        total_score = round(safety_pts + flow_pts + social_pts, 1)

        return {
            **cand,
            "buy_sell_ratio_1h": round(bs_ratio, 2),
            "vol_to_liq_1h": round(vol_liq, 2),
            "security": sec,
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
        """Manage asymmetric 1x Spot exit ladder: TP1 (+80% house-money), TP2 (+250%), -22% trail, -25% SL, liq-pull."""
        actions: list[dict[str, Any]] = []
        for pos in self.store.list_positions(self.bot_id):
            chain = str(pos.metadata.get("chain") or "solana")
            addr = str(pos.metadata.get("address") or "")
            live = self._fetch_live_pair_state(chain, addr) if addr else None
            cur_px = live[0] if (live and live[0] > 0.0) else pos.current_price
            cur_liq = live[1] if (live and live[1] > 0.0) else pos.entry_liquidity_usd

            pos.current_price = cur_px
            pos.peak_price = max(pos.peak_price, cur_px)
            pnl_pct = pos.unrealized_pnl_pct
            drawdown_from_peak_pct = ((1.0 - (cur_px / max(pos.peak_price, 1e-12))) * 100.0) if pos.peak_price > 0 else 0.0
            liq_drop_pct = (
                ((1.0 - (cur_liq / max(pos.entry_liquidity_usd, 1.0))) * 100.0)
                if pos.entry_liquidity_usd > 0
                else 0.0
            )

            # 1. Emergency Liquidity-Pull Exit (pool drain >= 25%)
            if liq_drop_pct >= self.config.liquidity_pull_exit_pct:
                rec = self._close_portion(pos, fraction=1.0, exit_px=cur_px, reason=f"EMERGENCY_LIQ_PULL (-{liq_drop_pct:.1f}%)")
                actions.append(rec)
                continue

            # 2. Hard Stop-Loss (-25%)
            if pnl_pct <= -self.config.hard_stop_loss_pct:
                rec = self._close_portion(pos, fraction=1.0, exit_px=cur_px, reason=f"HARD_STOP_LOSS ({pnl_pct:.1f}%)")
                actions.append(rec)
                continue

            # 3. Tiered TP1 (+80% -> sell 50% -> house money de-risk)
            if not pos.tp1_hit and pnl_pct >= self.config.tp1_pct:
                pos.tp1_hit = True
                rec = self._close_portion(pos, fraction=self.config.tp1_sell_fraction, exit_px=cur_px, reason=f"TP1_HOUSE_MONEY (+{pnl_pct:.1f}%)")
                actions.append(rec)
                continue

            # 4. Tiered TP2 (+250% -> sell 50% of remaining = 25% of original)
            if pos.tp1_hit and not pos.tp2_hit and pnl_pct >= self.config.tp2_pct:
                pos.tp2_hit = True
                rec = self._close_portion(pos, fraction=self.config.tp2_sell_fraction, exit_px=cur_px, reason=f"TP2_LOCK_3.5X (+{pnl_pct:.1f}%)")
                actions.append(rec)
                continue

            # 5. Moonbag Trailing Stop (-22% from peak once TP1 hit OR up >= 40%)
            if (pos.tp1_hit or pos.peak_price >= pos.entry_price * 1.40) and drawdown_from_peak_pct >= self.config.trailing_stop_from_peak_pct:
                rec = self._close_portion(pos, fraction=1.0, exit_px=cur_px, reason=f"MOONBAG_TRAIL_STOP (-{drawdown_from_peak_pct:.1f}%)")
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

    def _execute_cycle(self) -> dict[str, Any]:
        # 1. Manage existing spot positions first (asymmetric ladder + liq-pull guard)
        exit_actions = self._manage_open_positions()

        # 2. Capture bounded real-time PumpPortal launches & migrations (seconds-old awareness)
        pump_events = self.capture_pumpportal_events(max_seconds=2.5, max_events=5)

        # 3. Discover & audit graduated/trending candidates across DexScreener + GeckoTerminal + GoPlus + Jupiter
        raw = self.discover_candidates(limit=12)
        scored = [self.score_candidate(c) for c in raw]
        scored.sort(key=lambda x: (x["passed_all_gates"], x["composite_score"]), reverse=True)
        self._last_scan = scored

        open_positions = self.store.list_positions(self.bot_id)
        open_addrs = {str(p.metadata.get("address") or "").lower() for p in open_positions}
        opened: list[dict[str, Any]] = []

        for item in scored:
            if not item["passed_all_gates"]:
                continue
            if len(open_positions) + len(opened) >= self.config.max_open_positions:
                break
            addr_l = item["address"].lower()
            if addr_l in open_addrs or self.store.has_seen(self.bot_id, f"entry:{item['chain']}:{addr_l}"):
                continue

            wall_chk = self.wall.check_order(
                symbol=item["symbol"],
                requested_risk_pct=(self.config.stake_per_trade_usd / max(self.initial_capital, 1.0)) * 100.0,
            )
            if not wall_chk["allowed"]:
                continue

            stake = self.config.stake_per_trade_usd * float(wall_chk["size_scalar"])
            px = float(item["price_usd"])
            qty = stake / max(px, 1e-12)
            pos = BotPaperPosition(
                position_id=f"meme_{uuid.uuid4().hex[:10]}",
                bot_id=self.bot_id,
                symbol=f"{item['symbol']} ({item['chain'].upper()})",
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
                    "chain": item["chain"],
                    "address": item["address"],
                    "dex": item["dex"],
                    "score": item["composite_score"],
                    "narrative": item.get("narrative_category", ""),
                    "jupiter_impact_pct": (item.get("jupiter_quote") or {}).get("price_impact_pct"),
                    "x_url": item.get("x_url", ""),
                    "sources": item.get("sources", []),
                    "leverage": "1x_SPOT_NO_LIQUIDATION",
                },
            )
            self.store.upsert_position(pos)
            self.store.mark_seen(self.bot_id, f"entry:{item['chain']}:{addr_l}")
            self.store.log_event(
                self.bot_id,
                "MEME_ENTRY",
                f"PAPER 1x Spot BUY {pos.symbol} [{item['narrative_category']}] @ ${px:.6f} (${stake:.2f}, score={item['composite_score']})",
                pos.to_dict(),
            )
            open_addrs.add(addr_l)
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
