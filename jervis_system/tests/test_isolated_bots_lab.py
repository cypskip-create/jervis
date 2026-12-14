"""Unit & FastAPI Integration Tests for Jervis Research-Grade Isolated Bots Lab.

Verifies:
  - Polymarket Pro Bot: behavioral wallet forensics (DIRECTIONAL_ALPHA vs MARKET_MAKER / ARB_HEDGER / WASH_TRADER),
    slippage-vs-whale guard, PASSIVE_MAKER execution, dedup, settlement & KILL block
  - Memecoin Pro Bot: PumpPortal stream + bonding-curve math + dev snipe detection, IPFS/origin narrative AI,
    copycat flood filter, GoPlus + creator burner + Jupiter quote checks, and asymmetric 1x Spot exit ladder
    (TP1 +80% house-money, TP2 +250%, -22% moonbag trail, -25% SL, >=25% liquidity-pull exit)
  - Crypto Majors Pro Bot (Separate from Memecoins): Hyperliquid vs Binance Funding Arb, 5m OI Cascade & Vol-TSMOM
  - Graduation Readiness Scorecard & Multi-Venue Deployment Blueprint (MT5 / Hyperliquid / Polygon / Solana)
  - Full /api/bots-lab/* FastAPI integration, Terminal <FUNC> <GO> commands & zero interference with live MT5 EAs
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from jervis_os.bots.base import BotLabStore, compute_graduation_scorecard
from jervis_os.bots.bybit_demo_client import BybitDemoClient
from jervis_os.bots.crypto_majors_autobot import (
    CryptoMajorsAutoBot,
    CryptoMajorsConfig,
    compute_funding_arb_pnl,
    evaluate_dual_regime_signal,
)
from jervis_os.bots.manager import BotLabManager
from jervis_os.bots.memecoin_autobot import (
    MemecoinAutoBot,
    analyze_token_narrative,
    compute_bonding_curve_metrics,
)
from jervis_os.bots.polymarket_autobot import PolymarketAutoBot, classify_wallet_behavior
from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.risk.wall import DeterministicWall
from jervis_os.terminal.polymarket_desk import PolymarketQuantDesk
from jervis_os.terminal.prediction_markets import PredictionMarketsFeed
from jervis_os.web.server import create_app


def test_polymarket_wallet_forensics_classifier() -> None:
    # 1. Clean directional conviction trader -> COPY
    alpha = classify_wallet_behavior(
        pnl_usd=180_000.0,
        volume_usd=1_200_000.0,
        activities=[{"type": "TRADE"}, {"type": "TRADE"}, {"type": "REDEEM"}, {"type": "REDEEM"}],
        trades=[{"side": "BUY", "condition_id": "c1"}, {"side": "BUY", "condition_id": "c2"}],
    )
    assert alpha["archetype"] == "DIRECTIONAL_ALPHA" and alpha["copy_eligible"] is True

    # 2. High SPLIT/MERGE/REWARD market maker -> REJECT
    mm = classify_wallet_behavior(
        pnl_usd=95_000.0,
        volume_usd=2_000_000.0,
        activities=[{"type": "SPLIT"}, {"type": "MERGE"}, {"type": "REWARD"}, {"type": "TRADE"}],
        trades=[{"side": "BUY", "condition_id": "c1"}, {"side": "SELL", "condition_id": "c1"}],
    )
    assert mm["archetype"] == "MARKET_MAKER" and mm["copy_eligible"] is False

    # 3. Razor-thin <2% ROI hedger/arb -> REJECT
    arb = classify_wallet_behavior(
        pnl_usd=40_000.0,
        volume_usd=8_000_000.0,
        activities=[{"type": "TRADE"}, {"type": "TRADE"}],
        trades=[{"side": "BUY", "condition_id": "c1"}],
    )
    assert arb["archetype"] == "ARB_HEDGER" and arb["copy_eligible"] is False

    # 4. Negative PnL -> WASH_TRADER REJECT
    wash = classify_wallet_behavior(pnl_usd=-500.0, volume_usd=50_000.0, activities=[], trades=[])
    assert wash["archetype"] == "WASH_TRADER" and wash["copy_eligible"] is False


def test_polymarket_autobot_copy_dedup_and_wall_kill(tmp_path: Path) -> None:
    store = BotLabStore(tmp_path / "lab.db")
    wall = DeterministicWall(tmp_path / "wall")
    poly_desk = PolymarketQuantDesk(tmp_path / "poly.db", allow_network=False)
    feed = PredictionMarketsFeed(allow_network=False)
    bot = PolymarketAutoBot(store=store, wall=wall, poly_desk=poly_desk, markets_feed=feed, allow_network=False)

    # Leaderboard baseline includes 1 DIRECTIONAL_ALPHA and 1 MARKET_MAKER -> only alpha copied
    c1 = bot.run_once()
    assert c1["label"] == "PAPER"
    assert c1["opened_count"] == 1
    assert c1["filtered_out_mm_or_arb"] >= 1
    open_pos = store.list_positions(bot.bot_id)
    assert len(open_pos) == 1

    # Running a 2nd cycle must NOT duplicate the already-copied fills
    c2 = bot.run_once()
    assert c2["opened_count"] == 0

    # Simulate settlement win on first open position
    pos = open_pos[0]
    pos.current_price = 0.99
    store.upsert_position(pos)
    closed = bot._manage_open_positions(set())
    assert len(closed) >= 1
    assert closed[0]["exit_reason"] == "SETTLED_WIN"
    assert closed[0]["realized_pnl_usd"] > 0.0

    # On-demand wallet forensics works cleanly
    wa = bot.audit_wallet("0x0259b2054f046fe0ee8f3e075fdb85fc3ba9769e")
    assert wa["archetype"] == "DIRECTIONAL_ALPHA" and wa["copy_eligible"] is True

    # KILL file halts bot cycle immediately
    wall.trigger_kill_file("test halt")
    c3 = bot.run_once()
    assert c3["skipped"] is True and c3["reason"] == "KILL_FILE_ACTIVE"


def test_memecoin_bonding_curve_narrative_and_asymmetric_ladder(tmp_path: Path) -> None:
    # 1. Bonding curve math catches dev heavy initial buy
    clean_curve = compute_bonding_curve_metrics(
        {
            "txType": "create",
            "initialBuy": 20_000_000.0,  # 2%
            "solAmount": 0.6,
            "vSolInBondingCurve": 47.0,
            "vTokensInBondingCurve": 800_000_000.0,
            "marketCapSol": 58.75,
        }
    )
    assert clean_curve["dev_initial_buy_pct"] == 2.0
    assert clean_curve["bonding_progress_pct"] == 20.0
    assert clean_curve["curve_flags"] == []

    snipe_curve = compute_bonding_curve_metrics(
        {
            "txType": "create",
            "initialBuy": 167_000_000.0,  # 16.7% dev snipe
            "solAmount": 5.5,
            "vSolInBondingCurve": 35.5,
            "vTokensInBondingCurve": 833_000_000.0,
        }
    )
    assert snipe_curve["dev_initial_buy_pct"] == 16.7
    assert any("DEV_HEAVY_INITIAL_BUY" in f for f in snipe_curve["curve_flags"])

    # 2. Narrative AI classifies AI Agent vs copycat spam
    narr_ai = analyze_token_narrative(name="Autonomous Grok Agent", symbol="GROKAI", has_x_social=True, boost_amount=20)
    assert narr_ai["narrative_category"] == "AI_AGENT"
    assert narr_ai["is_copycat_flood"] is False

    narr_flood = analyze_token_narrative(name="Random Coin", symbol="PEPE", duplicate_ticker_count=4)
    assert narr_flood["is_copycat_flood"] is True
    assert any("COPYCAT_TICKER_FLOOD" in f for f in narr_flood["narrative_flags"])

    # 3. Full Memecoin Pro Bot cycle (offline baseline): captures pump stream, blocks rug trap, enters clean 1x Spot
    store = BotLabStore(tmp_path / "lab.db")
    wall = DeterministicWall(tmp_path / "wall")
    bot = MemecoinAutoBot(store=store, wall=wall, allow_network=False)

    c1 = bot.run_once()
    assert c1["pump_stream_captured"] == 2
    assert c1["pump_clean_count"] == 1
    assert c1["blocked_rug_count"] == 1
    assert c1["passed_security_count"] == 1
    assert c1["opened_count"] == 1

    positions = store.list_positions(bot.bot_id)
    assert len(positions) == 1
    pos = positions[0]
    assert pos.metadata["leverage"] == "1x_SPOT_NO_LIQUIDATION"
    assert pos.metadata["narrative"] == "AI_AGENT"
    entry_px = pos.entry_price
    orig_qty = pos.quantity

    # 4. Asymmetric Exit Ladder v5: +70% rally -> TP1 (+60%) sells 45% (leaving 55%)
    pos.current_price = entry_px * 1.70
    store.upsert_position(pos)
    exits1 = bot._manage_open_positions()
    assert len(exits1) == 1 and "TP1_DE_RISK" in exits1[0]["exit_reason"]
    pos_after_tp1 = store.list_positions(bot.bot_id)[0]
    assert pos_after_tp1.tp1_hit is True
    assert abs(pos_after_tp1.remaining_qty - orig_qty * 0.55) < orig_qty * 0.02

    # 5. +200% rally -> TP2 (+180%) sells 50% of remaining (leaving ~27.5% moonbag)
    pos_after_tp1.current_price = entry_px * 3.00
    store.upsert_position(pos_after_tp1)
    exits2 = bot._manage_open_positions()
    assert len(exits2) == 1 and "TP2_LOCK_2.8X" in exits2[0]["exit_reason"]

    # 6. -25% pullback from peak -> triggers -20% Moonbag Trailing Stop
    pos_moon = store.list_positions(bot.bot_id)[0]
    pos_moon.peak_price = entry_px * 6.00
    pos_moon.current_price = entry_px * 4.50  # -25% from peak
    store.upsert_position(pos_moon)
    exits3 = bot._manage_open_positions()
    assert len(exits3) == 1 and "MOONBAG_TRAIL_STOP" in exits3[0]["exit_reason"]
    assert len(store.list_positions(bot.bot_id)) == 0

    # 7. Emergency Liquidity-Pull Exit catches >= 20% pool drain & permanently blacklists symbol
    pos_liq = pos
    pos_liq.position_id = "meme_liq_test"
    pos_liq.remaining_qty = orig_qty
    pos_liq.entry_liquidity_usd = 100_000.0
    pos_liq.current_price = entry_px
    store.upsert_position(pos_liq)
    bot._fetch_live_pair_state = lambda c, a: (entry_px * 0.95, 70_000.0)  # 30% liquidity drop!
    exits_liq = bot._manage_open_positions()
    assert len(exits_liq) == 1 and "EMERGENCY_LIQ_PULL" in exits_liq[0]["exit_reason"]
    assert len(store.list_positions(bot.bot_id)) == 0
    assert bot.is_rug_blacklisted("solana", "JERVCAT") is not None


def test_memecoin_v5_anti_rug_guardrails_exits_and_reset(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    from jervis_os.bots.base import BotPaperPosition

    store = BotLabStore(tmp_path / "lab_v5.db")
    wall = DeterministicWall(tmp_path / "wall_v5")
    bot = MemecoinAutoBot(store=store, wall=wall, allow_network=False)

    # 1. Non-memecoin wrapped majors & seeded Base hourly rug tickers are hard-excluded
    assert bot.is_rug_blacklisted("base", "SOL") == "NON_MEMECOIN_EXCLUDED (SOL)"
    assert bot.is_rug_blacklisted("base", "WETH") == "NON_MEMECOIN_EXCLUDED (WETH)"
    assert bot.is_rug_blacklisted("base", "AU79") == "BLACKLISTED_RUG_SYMBOL (BASE:AU79)"
    assert bot.is_rug_blacklisted("base", "USRB") == "BLACKLISTED_RUG_SYMBOL (BASE:USRB)"

    # 2. EVM 14-Point GoPlus parser kills AU79-style Base unlocked-LP hourly rugs cold
    au79_parsed = bot._parse_goplus_evm_info(
        "8453",
        {
            "is_open_source": "1",
            "is_honeypot": "0",
            "is_mintable": "1",
            "transfer_pausable": "1",
            "is_in_dex": "0",
            "buy_tax": "0",
            "sell_tax": "0",
            "creator_percent": "0",
            "holder_count": "107",
            "holders": [
                {"address": "0x1111", "percent": "0.60", "is_locked": 0},
                {"address": "0x2222", "percent": "0.399", "is_locked": 0},
            ],
            "lp_holders": [],
        },
    )
    assert au79_parsed["safe"] is False
    flags_joined = " | ".join(au79_parsed["risk_flags"])
    for expected in (
        "MINTABLE_CONTRACT",
        "TRANSFER_PAUSABLE_TRAP",
        "NOT_VERIFIED_IN_DEX",
        "LOW_HOLDER_COUNT",
        "TOP10_UNLOCKED_CONCENTRATED",
        "UNLOCKED_LP_RUG_RISK",
    ):
        assert expected in flags_joined

    # Clean locked-LP Base memecoin passes EVM 14-point audit
    clean_evm = bot._parse_goplus_evm_info(
        "8453",
        {
            "is_open_source": "1",
            "is_honeypot": "0",
            "is_mintable": "0",
            "transfer_pausable": "0",
            "is_in_dex": "1",
            "buy_tax": "0",
            "sell_tax": "0",
            "creator_percent": "0.01",
            "holder_count": "650",
            "holders": [{"address": "0x3333", "percent": "0.05", "is_locked": 0}],
            "lp_holders": [{"address": "0x000000000000000000000000000000000000dead", "percent": "0.95", "is_locked": 0}],
        },
    )
    assert clean_evm["safe"] is True and clean_evm["lp_locked_pct"] == 95.0

    # 3. Zero-social LOW_EFFORT_SPAM is rejected even with fake wash-trading volume
    spam_scored = bot.score_candidate(
        {
            "chain": "solana",
            "address": "SimZeroSocial1111111111111111111111111111pump",
            "symbol": "XZQ9",
            "name": "XZQ9",
            "dex": "pumpswap",
            "price_usd": 0.01,
            "liquidity_usd": 90_000.0,
            "fdv_usd": 400_000.0,
            "volume_1h_usd": 80_000.0,
            "buys_1h": 200,
            "sells_1h": 80,
            "buys_5m": 12,
            "price_change_5m_pct": 2.0,
            "price_change_1h_pct": 18.0,
            "has_x_social": False,
            "has_website_or_tg": False,
            "boost_amount": 0,
            "sources": ["dexscreener_enriched"],
        }
    )
    assert spam_scored["passed_all_gates"] is False
    assert "NO_SOCIAL_OR_NARRATIVE_PROOF" in spam_scored["reject_reasons"]

    # 4. Atomic try_claim_seen prevents duplicate entries
    assert store.try_claim_seen(bot.bot_id, "entry:solana:abc123") is True
    assert store.try_claim_seen(bot.bot_id, "entry:solana:abc123") is False

    # 5. Early Profit-Lock Trailing Stop (peaks +30%, pulls back -16% -> locks ~+9% green instead of turning red!)
    p_lock = BotPaperPosition(
        position_id="meme_profit_lock_1",
        bot_id=bot.bot_id,
        symbol="PENGUIN (SOLANA)",
        side="LONG",
        entry_price=1.0,
        current_price=1.09,
        peak_price=1.30,  # peaked +30% (>= 22% arm), now -16.1% from peak (>= 14% trail)
        quantity=35.0,
        remaining_qty=35.0,
        notional_usd=35.0,
        stop_loss=0.82,
        take_profit_1=1.60,
        take_profit_2=2.80,
        entry_liquidity_usd=200_000.0,
        metadata={"chain": "solana", "address": "SimPenguin111"},
    )
    store.upsert_position(p_lock)
    ex_lock = bot._manage_open_positions()
    assert len(ex_lock) == 1 and "PROFIT_LOCK_TRAIL" in ex_lock[0]["exit_reason"]
    assert ex_lock[0]["realized_pnl_usd"] > 0.0

    # 6. Stale-Momentum Time Stop (open 7h at -3% -> rotates out of bleeding dead coin)
    old_ts = (datetime.now(UTC) - timedelta(hours=7)).isoformat()
    p_stale = BotPaperPosition(
        position_id="meme_stale_1",
        bot_id=bot.bot_id,
        symbol="DEADCOIN (SOLANA)",
        side="LONG",
        entry_price=1.0,
        current_price=0.97,
        peak_price=1.05,
        quantity=35.0,
        remaining_qty=35.0,
        notional_usd=35.0,
        stop_loss=0.82,
        take_profit_1=1.60,
        take_profit_2=2.80,
        entry_liquidity_usd=100_000.0,
        opened_at=old_ts,
        metadata={"chain": "solana", "address": "SimDead111"},
    )
    store.upsert_position(p_stale)
    ex_stale = bot._manage_open_positions()
    assert len(ex_stale) == 1 and "STALE_TIME_STOP" in ex_stale[0]["exit_reason"]

    # 7. Ledger reset clears trades/positions/entries while preserving rug blacklists
    cleared = store.reset_bot_ledger(bot.bot_id, keep_blacklists=True)
    assert cleared["trades_cleared"] >= 2
    assert store.list_trades(bot.bot_id) == []
    assert store.has_seen(bot.bot_id, "rug_symbol:base:AU79") is True
    assert store.has_seen(bot.bot_id, "entry:solana:abc123") is False


def test_crypto_majors_v5_delta_neutral_funding_symmetric_short_and_fail_closed(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    from jervis_os.bots.base import BotPaperPosition

    cfg = SystemConfig(
        data_dir=tmp_path / "cm_v5_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    sup.market_hub.allow_network = False
    store = BotLabStore(tmp_path / "cm_v5.db")
    wall = DeterministicWall(tmp_path / "cm_wall")
    bot = CryptoMajorsAutoBot(market_hub=sup.market_hub, store=store, wall=wall, allow_network=False)

    # 1. Pure delta-neutral funding math: price crash does NOT cause spot loss; carry + basis - fees only
    arb = compute_funding_arb_pnl(
        notional_usd=1000.0,
        action="SHORT_HL_LONG_BINANCE",
        entry_basis_pct=0.10,
        current_basis_pct=0.02,  # HL premium converged 8 bps in our favor (+$0.80)
        accrued_funding_usd=4.50,
        roundtrip_fee_bps=10.0,  # -$1.00 roundtrip fee
        include_exit_fee=True,
    )
    assert abs(arb["net_pnl_usd"] - 4.30) < 0.05

    # 2. Fail-closed venue guard: when Hyperliquid is unavailable, NEVER mix fake baseline prices or close arb
    bot.fetch_hyperliquid_contexts = lambda: ({}, "unavailable")  # type: ignore[method-assign]
    scan_down = bot.scan_three_engines()
    assert scan_down["venues_healthy"] is False
    assert scan_down["funding_arb_opportunities"] == []

    # 3. Delta-neutral Funding Arb survives a -50% spot crash with positive carry & exits cleanly when funding flips negative
    old_ts = (datetime.now(UTC) - timedelta(hours=12)).isoformat()
    arb_pos = BotPaperPosition(
        position_id="cm_arb_test",
        bot_id=bot.bot_id,
        symbol="SOLUSDT [FUND_ARB]",
        side="LONG",
        entry_price=184.5,
        current_price=184.5,
        peak_price=184.5,
        quantity=1000.0 / 184.5,
        remaining_qty=1000.0 / 184.5,
        notional_usd=1000.0,
        stop_loss=181.0,
        take_profit_1=190.0,
        take_profit_2=200.0,
        opened_at=old_ts,
        metadata={
            "engine": "FUNDING_ARB",
            "hedged": True,
            "coin": "SOL",
            "action": "SHORT_HL_LONG_BINANCE",
            "entry_basis_pct": 0.05,
            "accrued_funding_usd": 3.80,
            "last_accrual_at": utc_now_iso() if "utc_now_iso" in globals() else datetime.now(UTC).isoformat(),
        },
    )
    store.upsert_position(arb_pos)

    # Simulate live SOL spot crashing to $57 while HL funding flips to -5% (below Binance +2% -> -7% earned)
    bot.scan_three_engines = lambda: {  # type: ignore[method-assign]
        "sources": {"hyperliquid": "hyperliquid_live", "binance": "binance_live"},
        "venues_healthy": True,
        "funding_arb_opportunities": [
            {
                "coin": "SOL",
                "mark_px": 57.0,
                "binance_mark_px": 57.0,
                "basis_pct": 0.0,
                "hl_funding_ann_pct": -5.0,
                "binance_funding_ann_pct": 2.0,
                "spread_ann_pct": -7.0,
                "net_after_fee_ann_pct": 4.0,
                "hl_oi_usd": 250_000_000.0,
                "hl_day_vol_usd": 100_000_000.0,
                "action": "NONE",
                "reject_reason": "",
            }
        ],
        "directional_signals": [],
        "updated_at": datetime.now(UTC).isoformat(),
    }
    res_arb = bot.run_once()
    assert res_arb["closed_count"] == 1
    arb_trade = res_arb["closed"][0]
    assert "FUNDING_FLIP_NEGATIVE" in arb_trade["exit_reason"]
    # Even though SOL fell from $184.5 -> $57, hedged PnL is positive carry (~+$3.30), NOT -$688!
    assert arb_trade["realized_pnl_usd"] > 2.5

    # 4. Dual-Regime Strategy Evaluator: BULL RS-Leader Long breakout vs Crowded Funding Veto & BEAR 4H Breakdown
    cfg_m = CryptoMajorsConfig()
    # Construct clean uptrending D1 (60 bars) breaking above prior 15-day high
    d1_bull = [{"open": 100.0 + i * 0.5, "high": 101.0 + i * 0.5, "low": 99.0 + i * 0.5, "close": 100.5 + i * 0.5} for i in range(59)]
    d1_bull.append({"open": 130.0, "high": 136.0, "low": 129.5, "close": 135.0})  # crisp breakout above 15d high!
    h4_flat = [{"open": 134.0, "high": 135.0, "low": 133.0, "close": 134.5} for _ in range(65)]

    sig_bull_ok = evaluate_dual_regime_signal(
        coin="BTC", btc_regime="BULL", rs_rank=0, d1_closed=d1_bull, h4_closed=h4_flat,
        live_mark_px=135.2, funding_ann_pct=12.0, cfg=cfg_m,
    )
    assert sig_bull_ok["direction"] == "LONG" and sig_bull_ok["engine"] == "BULL_RS_LEADER" and sig_bull_ok["init_sl_dist"] > 0

    # Non-leader (rank #4) is skipped in BULL regime
    sig_bull_lag = evaluate_dual_regime_signal(
        coin="ETH", btc_regime="BULL", rs_rank=3, d1_closed=d1_bull, h4_closed=h4_flat,
        live_mark_px=135.2, funding_ann_pct=12.0, cfg=cfg_m,
    )
    assert sig_bull_lag["direction"] == "FLAT" and "NOT_TOP2_RS_LEADER" in sig_bull_lag["reason"]

    # Crowded funding (+60% ann) vetoes LONG breakout
    sig_bull_crowd = evaluate_dual_regime_signal(
        coin="BTC", btc_regime="BULL", rs_rank=0, d1_closed=d1_bull, h4_closed=h4_flat,
        live_mark_px=135.2, funding_ann_pct=60.0, cfg=cfg_m,
    )
    assert sig_bull_crowd["direction"] == "FLAT" and "CROWDED_LONG_FUNDING" in sig_bull_crowd["reason"]

    # Clean downtrending D1 (unanimous bear TSMOM, high ER) + 4H 55-bar breakdown -> SHORT!
    d1_bear = [{"open": 200.0 - i * 1.2, "high": 201.0 - i * 1.2, "low": 198.5 - i * 1.2, "close": 199.0 - i * 1.2} for i in range(60)]
    h4_bear = [{"open": 130.0 - i * 0.1, "high": 131.0 - i * 0.1, "low": 129.0 - i * 0.1, "close": 129.5 - i * 0.1} for i in range(64)]
    h4_bear.append({"open": 123.0, "high": 123.2, "low": 120.5, "close": 121.0})  # breaks below prior 55-bar low!
    sig_bear_ok = evaluate_dual_regime_signal(
        coin="SOL", btc_regime="BEAR", rs_rank=2, d1_closed=d1_bear, h4_closed=h4_bear,
        live_mark_px=120.8, funding_ann_pct=-5.0, cfg=cfg_m,
    )
    assert sig_bear_ok["direction"] == "SHORT" and sig_bear_ok["engine"] == "BEAR_TSMOM_BREAKDOWN"

    # 5. Uncapped SHORT Chandelier Trail & H4_DONCH28_EXIT management
    short_pos = BotPaperPosition(
        position_id="cm_short_btc",
        bot_id=bot.bot_id,
        symbol="BTCUSDT",
        side="SHORT",
        entry_price=50_000.0,
        current_price=50_000.0,
        peak_price=50_000.0,
        quantity=0.02,
        remaining_qty=0.02,
        notional_usd=1000.0,
        stop_loss=52_000.0,
        take_profit_1=46_000.0,
        take_profit_2=42_000.0,
        metadata={"engine": "BEAR_TSMOM_BREAKDOWN", "init_r": 2000.0, "accrued_funding_usd": 0.0},
    )
    store.upsert_position(short_pos)

    # Price drops to $46,000 (+2R) -> BE + Chandelier ratchets stop down below entry!
    bot.scan_three_engines = lambda: {  # type: ignore[method-assign]
        "strategy": "DUAL_REGIME_RS_LEADER_AND_BEAR_TSMOM_V6",
        "btc_regime": "BEAR",
        "sources": {"hyperliquid": "hyperliquid_live", "binance": "binance_live"},
        "venues_healthy": True,
        "funding_arb_opportunities": [],
        "directional_signals": [
            {
                "symbol": "BTCUSDT", "coin": "BTC", "price": 46_000.0, "btc_regime": "BEAR", "rs_rank": 1,
                "direction": "SHORT", "engine": "BEAR_TSMOM_BREAKDOWN", "reason": "OK",
                "tsmom_blend": -1.0, "daily_er10": 0.4, "d1_close": 46_000.0, "d1_ema50": 55_000.0,
                "d1_ema100": 60_000.0, "d1_atr14": 1800.0, "d1_don_hi15": 54_000.0, "d1_don_lo10": 45_000.0,
                "h4_close": 46_000.0, "h4_atr14": 500.0, "h4_don_lo55": 46_500.0, "h4_don_hi28": 49_500.0,
                "init_sl_dist": 1400.0, "vol_ann_pct": 55.0, "funding_ann_pct": 2.0, "hmm_state": "CALM", "hmm_stress_prob": 0.1,
            }
        ],
        "updated_at": datetime.now(UTC).isoformat(),
    }
    bot.run_once()
    updated_pos = store.list_positions(bot.bot_id)[0]
    assert updated_pos.tp1_hit is True and updated_pos.stop_loss < 48_000.0  # Chandelier tightened well below $50k entry!

    # Price bounces above ratcheted Chandelier SL ($48,200) -> locks clean green profit!
    bot.scan_three_engines = lambda: {  # type: ignore[method-assign]
        "strategy": "DUAL_REGIME_RS_LEADER_AND_BEAR_TSMOM_V6",
        "btc_regime": "BEAR",
        "sources": {"hyperliquid": "hyperliquid_live", "binance": "binance_live"},
        "venues_healthy": True,
        "funding_arb_opportunities": [],
        "directional_signals": [
            {
                "symbol": "BTCUSDT", "coin": "BTC", "price": 48_200.0, "btc_regime": "BEAR", "rs_rank": 1,
                "direction": "FLAT", "engine": "NONE", "reason": "BOUNCE",
                "tsmom_blend": -1.0, "daily_er10": 0.4, "d1_close": 48_200.0, "d1_ema50": 55_000.0,
                "d1_ema100": 60_000.0, "d1_atr14": 1800.0, "d1_don_hi15": 54_000.0, "d1_don_lo10": 45_000.0,
                "h4_close": 48_200.0, "h4_atr14": 500.0, "h4_don_lo55": 46_500.0, "h4_don_hi28": 49_500.0,
                "init_sl_dist": 0.0, "vol_ann_pct": 55.0, "funding_ann_pct": 2.0, "hmm_state": "CALM", "hmm_stress_prob": 0.1,
            }
        ],
        "updated_at": datetime.now(UTC).isoformat(),
    }
    res_trail = bot.run_once()
    assert res_trail["closed_count"] == 1
    assert "CHANDELIER_TRAIL_SL" in res_trail["closed"][0]["exit_reason"]
    assert res_trail["closed"][0]["realized_pnl_usd"] > 30.0


def test_bybit_demo_client_safety_formatting_and_bot_execution_lifecycle(tmp_path: Path) -> None:
    import pytest

    cfg_file = tmp_path / "bybit_demo_config.json"
    client = BybitDemoClient(config_path=cfg_file, allow_network=False)

    # 1. Strict Demo-Only lock rejects non-demo environments
    with pytest.raises(ValueError):
        client.save_config(environment="mainnet")

    st = client.save_config(api_key="TESTKEY1234567890", api_secret="SUPERSECRET987654", environment="demo", enabled=True, leverage=2)
    assert st["active"] is True and st["base_url"] == "https://api-demo.bybit.com"
    assert st["api_key_masked"] == "TEST****7890" and "SUPERSECRET" not in str(st)

    # 2. Exact qtyStep & tickSize precision formatting
    q_btc, v_btc = client.format_qty("BTCUSDT", 0.01297)
    assert q_btc == "0.012" and v_btc == 0.012
    q_xrp, v_xrp = client.format_qty("XRPUSDT", 123.89)
    assert q_xrp == "123" and v_xrp == 123.0
    assert client.format_price("BTCUSDT", 46512.37) == "46512.4"

    # 3. Full CryptoMajorsAutoBot lifecycle with Bybit Demo active: Entry -> Chandelier SL Sync -> Structural Exit
    cfg = SystemConfig(
        data_dir=tmp_path / "bb_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    sup.market_hub.allow_network = False
    store = BotLabStore(tmp_path / "bb_lab.db")
    wall = DeterministicWall(tmp_path / "bb_wall")
    bot = CryptoMajorsAutoBot(market_hub=sup.market_hub, store=store, wall=wall, bybit_demo=client, allow_network=False)

    calls: list[tuple[str, dict]] = []
    client.get_wallet_balance = lambda: {"ok": True, "total_equity_usd": 10_000.0, "available_balance_usd": 9_500.0}  # type: ignore[method-assign]
    client.get_open_positions = lambda: {"ok": True, "positions": []}  # type: ignore[method-assign]

    def _fake_order(**kw):
        calls.append(("order", kw))
        return {"ok": True, "order_id": "demo-ord-001", "qty_sent": round(kw["raw_qty"], 3), "stop_loss_sent": str(kw.get("stop_loss"))}

    def _fake_sl(**kw):
        calls.append(("sl", kw))
        return {"ok": True, "stop_loss": str(kw["new_stop_loss"])}

    def _fake_close(**kw):
        calls.append(("close", kw))
        return {"ok": True, "order_id": "demo-close-001"}

    client.place_market_order = _fake_order  # type: ignore[method-assign]
    client.update_stop_loss = _fake_sl  # type: ignore[method-assign]
    client.close_position = _fake_close  # type: ignore[method-assign]

    # Cycle 1: BEAR breakdown entry -> places real Bybit Demo SHORT market order with SL
    bot.scan_three_engines = lambda: {  # type: ignore[method-assign]
        "strategy": "DUAL_REGIME_RS_LEADER_AND_BEAR_TSMOM_V6",
        "btc_regime": "BEAR",
        "sources": {"hyperliquid": "hyperliquid_live", "binance": "binance_live"},
        "venues_healthy": True,
        "funding_arb_opportunities": [],
        "directional_signals": [
            {
                "symbol": "BTCUSDT", "coin": "BTC", "price": 50_000.0, "btc_regime": "BEAR", "rs_rank": 1,
                "direction": "SHORT", "engine": "BEAR_TSMOM_BREAKDOWN", "reason": "H4_55_BEAR_BREAKDOWN",
                "tsmom_blend": -1.0, "daily_er10": 0.35, "d1_close": 50_000.0, "d1_ema50": 56_000.0,
                "d1_ema100": 60_000.0, "d1_atr14": 1800.0, "d1_don_hi15": 54_000.0, "d1_don_lo10": 48_000.0,
                "h4_close": 50_000.0, "h4_atr14": 500.0, "h4_don_lo55": 50_200.0, "h4_don_hi28": 53_000.0,
                "init_sl_dist": 1400.0, "vol_ann_pct": 55.0, "funding_ann_pct": 2.0, "hmm_state": "CALM", "hmm_stress_prob": 0.1,
            }
        ],
        "updated_at": "2026-12-14T19:00:00+00:00",
    }
    c1 = bot.run_once()
    assert c1["execution_venue"] == "bybit_demo" and c1["opened_count"] == 1
    assert calls[0][0] == "order" and calls[0][1]["side"] == "SHORT" and calls[0][1]["stop_loss"] > 50_000.0

    # Cycle 2: Price drops to $47,000 (+2.1R) while position is open on Bybit -> ratchets exchange-side SL!
    client.get_open_positions = lambda: {"ok": True, "positions": [{"symbol": "BTCUSDT", "side": "SHORT", "size": 0.089}]}  # type: ignore[method-assign]
    bot.scan_three_engines = lambda: {  # type: ignore[method-assign]
        "strategy": "DUAL_REGIME_RS_LEADER_AND_BEAR_TSMOM_V6",
        "btc_regime": "BEAR",
        "sources": {"hyperliquid": "hyperliquid_live", "binance": "binance_live"},
        "venues_healthy": True,
        "funding_arb_opportunities": [],
        "directional_signals": [
            {
                "symbol": "BTCUSDT", "coin": "BTC", "price": 47_000.0, "btc_regime": "BEAR", "rs_rank": 1,
                "direction": "FLAT", "engine": "NONE", "reason": "HOLD",
                "tsmom_blend": -1.0, "daily_er10": 0.35, "d1_close": 47_000.0, "d1_ema50": 56_000.0,
                "d1_ema100": 60_000.0, "d1_atr14": 1800.0, "d1_don_hi15": 54_000.0, "d1_don_lo10": 46_000.0,
                "h4_close": 47_000.0, "h4_atr14": 500.0, "h4_don_lo55": 46_500.0, "h4_don_hi28": 51_000.0,
                "init_sl_dist": 0.0, "vol_ann_pct": 55.0, "funding_ann_pct": 2.0, "hmm_state": "CALM", "hmm_stress_prob": 0.1,
            }
        ],
        "updated_at": "2026-12-14T19:02:00+00:00",
    }
    bot.run_once()
    assert any(c[0] == "sl" and c[1]["new_stop_loss"] < 49_000.0 for c in calls)

    # Cycle 3: 4H closes above 28-bar high -> sends reduce-only Bybit Demo close order!
    bot.scan_three_engines = lambda: {  # type: ignore[method-assign]
        "strategy": "DUAL_REGIME_RS_LEADER_AND_BEAR_TSMOM_V6",
        "btc_regime": "BEAR",
        "sources": {"hyperliquid": "hyperliquid_live", "binance": "binance_live"},
        "venues_healthy": True,
        "funding_arb_opportunities": [],
        "directional_signals": [
            {
                "symbol": "BTCUSDT", "coin": "BTC", "price": 48_000.0, "btc_regime": "BEAR", "rs_rank": 1,
                "direction": "FLAT", "engine": "NONE", "reason": "EXIT",
                "tsmom_blend": -1.0, "daily_er10": 0.35, "d1_close": 48_000.0, "d1_ema50": 56_000.0,
                "d1_ema100": 60_000.0, "d1_atr14": 1800.0, "d1_don_hi15": 54_000.0, "d1_don_lo10": 46_000.0,
                "h4_close": 48_200.0, "h4_atr14": 500.0, "h4_don_lo55": 46_500.0, "h4_don_hi28": 48_000.0,
                "init_sl_dist": 0.0, "vol_ann_pct": 55.0, "funding_ann_pct": 2.0, "hmm_state": "CALM", "hmm_stress_prob": 0.1,
            }
        ],
        "updated_at": "2026-12-14T19:04:00+00:00",
    }
    c3 = bot.run_once()
    assert c3["closed_count"] == 1 and any(c[0] == "close" and c[1]["symbol"] == "BTCUSDT" for c in calls)

    # Clear removes credentials cleanly
    cleared = client.clear_credentials()
    assert cleared["configured"] is False and cleared["active"] is False and not cfg_file.exists()


def test_graduation_scorecard_manager_all_7_bots_and_blueprint(tmp_path: Path) -> None:
    small_trades = [{"realized_pnl_usd": 20.0} for _ in range(5)]
    assert compute_graduation_scorecard(small_trades, initial_capital=1000.0)["ready_for_mainboard"] is False
    good_trades = [{"realized_pnl_usd": 18.0 if i % 3 != 0 else -8.0} for i in range(32)]
    grad = compute_graduation_scorecard(good_trades, initial_capital=1000.0)
    assert grad["ready_for_mainboard"] is True and grad["status"] == "READY_FOR_MAINBOARD"

    cfg = SystemConfig(
        data_dir=tmp_path / "mgr_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    sup.market_hub.allow_network = False
    mgr = BotLabManager(supervisor=sup, allow_network=False)
    assert len(mgr.bots) == 7
    assert "crypto_majors_autobot" in mgr.bots
    for bid in mgr.bots:
        res = mgr.run_once(bid)
        assert res["label"] == "PAPER"

    status = mgr.list_status()
    assert status["live_mt5_bots_untouched"] is True
    assert status["count"] == 7

    bp = mgr.get_deployment_blueprint()
    assert bp["paper_default_enforced"] is True
    assert len(bp["rails"]) == 4
    rail_ids = {r["rail_id"] for r in bp["rails"]}
    assert rail_ids == {"mt5_forex_metals", "crypto_majors_hl_binance", "polymarket_polygon_clob", "memecoin_solana_jito"}


def test_fastapi_bots_lab_endpoints_and_terminal_commands(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "api_lab_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    sup.market_hub.allow_network = False
    app = create_app(sup, start_background_loop=False)
    with TestClient(app) as client:
        st = client.get("/api/bots-lab/status").json()
        assert st["ok"] is True and st["count"] == 7 and st["live_mt5_bots_untouched"] is True
        assert "crypto_majors_config" in st
        assert st["polymarket_config"]["execution_mode"] == "PASSIVE_MAKER"

        # Crypto Majors Pro 3-Engine Scan + Config Patch
        cm_scan = client.get("/api/bots-lab/crypto-majors/scan").json()
        assert cm_scan["ok"] is True and len(cm_scan["funding_arb_opportunities"]) >= 4
        cm_cfg = client.patch("/api/bots-lab/crypto-majors/config", json={"min_funding_arb_ann_pct": 18.0}).json()
        assert cm_cfg["ok"] is True and cm_cfg["crypto_majors_config"]["min_funding_arb_ann_pct"] == 18.0
        bb_save = client.post(
            "/api/bots-lab/crypto-majors/bybit-demo/config",
            json={"api_key": "DEMO1234567890", "api_secret": "SECRET1234567890", "environment": "demo", "enabled": False, "leverage": 2},
        ).json()
        assert bb_save["ok"] is True and bb_save["bybit_demo"]["configured"] is True and bb_save["bybit_demo"]["api_key_masked"] == "DEMO****7890"
        assert client.delete("/api/bots-lab/crypto-majors/bybit-demo").json()["bybit_demo"]["configured"] is False

        # Polymarket Pro Leaderboard + On-Demand Wallet Classification + Config Patch
        lb = client.get("/api/bots-lab/polymarket/leaderboard").json()
        assert lb["ok"] is True and lb["copy_eligible_count"] >= 1 and lb["filtered_mm_or_arb_count"] >= 1
        cls_w = client.get("/api/bots-lab/polymarket/classify/0x0259b2054f046fe0ee8f3e075fdb85fc3ba9769e").json()
        assert cls_w["ok"] is True and cls_w["archetype"] == "DIRECTIONAL_ALPHA"
        fw = client.post("/api/bots-lab/polymarket/follow-wallet", json={"wallet": "0xabc123456789"}).json()
        assert fw["ok"] is True and "0xabc123456789" in fw["followed_wallets"]

        # Memecoin Pro Scan + Live/Baseline Pump Stream + Audit
        ms = client.get("/api/bots-lab/memecoin/scan").json()
        assert ms["ok"] is True and ms["blocked_rug_count"] >= 1
        ps = client.get("/api/bots-lab/memecoin/pump-stream").json()
        assert ps["ok"] is True and ps["count"] >= 2 and ps["clean_count"] >= 1
        au = client.get("/api/bots-lab/memecoin/audit/solana/SimSafeMeme1111111111111111111111111111pump").json()
        assert au["ok"] is True and au["security"]["safe"] is True and au["rugcheck"]["safe"] is True and au["jupiter_quote"]["passed"] is True

        # Deployment Blueprint
        bp = client.get("/api/bots-lab/deployment-blueprint").json()
        assert bp["ok"] is True and len(bp["rails"]) == 4

        # Run-once across all 3 flagship bots
        for bid in ("polymarket_autobot", "memecoin_autobot", "crypto_majors_autobot", "crypto_tsmom_28d_bot"):
            r = client.post(f"/api/bots-lab/bot/{bid}/run-once").json()
            assert r["ok"] is True and r["cycle"]["label"] == "PAPER"

        # Clean isolated paper reset for memecoin_autobot
        rst = client.post("/api/bots-lab/bot/memecoin_autobot/reset").json()
        assert rst["ok"] is True and rst["bot"]["equity_usd"] == 1000.0 and rst["bot"]["open_positions_count"] == 0

        # Terminal config & bulk controls
        pm_cfg = client.patch(
            "/api/bots-lab/polymarket/config",
            json={"max_stake_per_trade_usd": 75.0, "execution_mode": "FOK_TAKER_CAPPED", "max_slippage_vs_whale_cents": 2.0},
        ).json()
        assert pm_cfg["ok"] is True and pm_cfg["polymarket_config"]["execution_mode"] == "FOK_TAKER_CAPPED"
        mm_cfg = client.patch("/api/bots-lab/memecoin/config", json={"min_liquidity_usd": 25000.0, "tp1_pct": 85.0}).json()
        assert mm_cfg["ok"] is True and mm_cfg["memecoin_config"]["tp1_pct"] == 85.0
        assert client.post("/api/bots-lab/start-all").json()["ok"] is True
        assert client.post("/api/bots-lab/stop-all").json()["ok"] is True

        # Verify Jervis Terminal Command Bar (<FUNC> <GO>) routes ALL new commands natively
        for cmd in ("BOTSLAB", "MAJORS", "CRYPTOBOT", "PMBOT", "MEME", "PUMP", "DEPLOY", "COT", "VIXC", "FUND", "13F", "WALL", "VELA"):
            r_cmd = client.post("/api/terminal/command", json={"command": cmd}).json()
            assert r_cmd["ok"] is True, f"Command {cmd} failed: {r_cmd}"

        assert client.get("/static/bots_lab_ui.js").status_code == 200
