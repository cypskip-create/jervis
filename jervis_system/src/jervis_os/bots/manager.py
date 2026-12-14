"""Central Manager for Jervis Isolated Bots Lab (Standalone Paper-First Bot Fleet).

Owns all 7 isolated experimental bots completely separate from the 3 live MT5 EAs:
  1. polymarket_autobot       — Polymarket Pro Bot (Wallet Forensics · Copy · NegRisk Arb)
  2. memecoin_autobot         — Memecoin Pro Bot (Pump.fun Stream · Narrative AI · Anti-Rug · 1x Spot)
  3. crypto_majors_autobot    — Crypto Majors Pro Bot (Funding Arb · OI Cascade · Vol-TSMOM)
  4. crypto_tsmom_28d_bot     — Liu & Tsyvinski 28d Crypto Vol-Targeted Trend
  5. aqr_century_trend_bot    — AQR 1m/3m/12m Multi-Asset Trend
  6. avellaneda_lee_stat_arb  — PCA Residual OU s-Score Statistical Arbitrage
  7. worldquant_101_alpha_bot — Kakushadze Cross-Sectional Formulaic Alpha Rotation
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..domain.models import utc_now_iso
from ..risk.wall import DeterministicWall
from ..terminal.polymarket_desk import PolymarketQuantDesk
from ..terminal.prediction_markets import PredictionMarketsFeed
from .base import BotLabStore, IsolatedBotBase
from .bybit_demo_client import BybitDemoClient
from .crypto_majors_autobot import CryptoMajorsAutoBot
from .memecoin_autobot import MemecoinAutoBot
from .polymarket_autobot import PolymarketAutoBot
from .quant_strategy_bots import QuantStrategyPaperBot

if TYPE_CHECKING:
    from ..engine.supervisor import JervisSupervisor


class BotLabManager:
    """Lifecycle, telemetry & deployment-readiness manager for Jervis Isolated Bots Lab."""

    def __init__(
        self,
        *,
        supervisor: JervisSupervisor,
        wall: DeterministicWall | None = None,
        allow_network: bool | None = None,
    ) -> None:
        self.supervisor = supervisor
        data_dir: Path = supervisor.config.data_dir
        net = getattr(supervisor.market_hub, "allow_network", True) if allow_network is None else allow_network
        self.store = BotLabStore(data_dir / "bots_lab.db")
        self.wall = wall or DeterministicWall(data_dir / "wall")
        self.poly_desk = PolymarketQuantDesk(data_dir / "polymarket_paper.db", allow_network=net)
        self.markets_feed = PredictionMarketsFeed(allow_network=net)

        self.polymarket_bot = PolymarketAutoBot(
            store=self.store,
            wall=self.wall,
            poly_desk=self.poly_desk,
            markets_feed=self.markets_feed,
            allow_network=net,
        )
        self.memecoin_bot = MemecoinAutoBot(
            store=self.store,
            wall=self.wall,
            allow_network=net,
        )
        self.bybit_demo = BybitDemoClient(
            config_path=data_dir / "bybit_demo_config.json",
            allow_network=net,
        )
        self.crypto_majors_bot = CryptoMajorsAutoBot(
            market_hub=supervisor.market_hub,
            store=self.store,
            wall=self.wall,
            bybit_demo=self.bybit_demo,
            allow_network=net,
        )
        self.crypto_tsmom_bot = QuantStrategyPaperBot(
            bot_id="crypto_tsmom_28d_bot",
            display_name="Crypto 28d TSMOM Bot (Liu-Tsyvinski)",
            strategy_family="crypto_tsmom_28d",
            universe=("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"),
            market_hub=supervisor.market_hub,
            store=self.store,
            wall=self.wall,
            allow_network=net,
        )
        self.aqr_trend_bot = QuantStrategyPaperBot(
            bot_id="aqr_century_trend_bot",
            display_name="AQR Century Trend Bot (1m/3m/12m)",
            strategy_family="aqr_century_trend",
            universe=("EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "NAS100", "BTCUSDT"),
            market_hub=supervisor.market_hub,
            store=self.store,
            wall=self.wall,
            allow_network=net,
        )
        self.stat_arb_bot = QuantStrategyPaperBot(
            bot_id="avellaneda_lee_stat_arb",
            display_name="Avellaneda-Lee PCA Stat-Arb Bot",
            strategy_family="avellaneda_lee_stat_arb",
            universe=("BTCUSDT", "ETHUSDT", "SOLUSDT", "XAUUSD", "NAS100", "SPY"),
            market_hub=supervisor.market_hub,
            store=self.store,
            wall=self.wall,
            allow_network=net,
        )
        self.wq101_bot = QuantStrategyPaperBot(
            bot_id="worldquant_101_alpha_bot",
            display_name="WorldQuant 101 Alpha Rotation Bot",
            strategy_family="worldquant_101",
            universe=("NVDA", "AAPL", "MSFT", "TSLA", "SPY", "BTCUSDT"),
            market_hub=supervisor.market_hub,
            store=self.store,
            wall=self.wall,
            allow_network=net,
        )

        self.bots: dict[str, IsolatedBotBase] = {
            b.bot_id: b
            for b in (
                self.polymarket_bot,
                self.memecoin_bot,
                self.crypto_majors_bot,
                self.crypto_tsmom_bot,
                self.aqr_trend_bot,
                self.stat_arb_bot,
                self.wq101_bot,
            )
        }

    def get_bot(self, bot_id: str) -> IsolatedBotBase:
        bot = self.bots.get(bot_id)
        if bot is None:
            raise KeyError(f"Unknown isolated lab bot: {bot_id}")
        return bot

    def list_status(self) -> dict[str, Any]:
        items = [b.get_status() for b in self.bots.values()]
        return {
            "label": "PAPER",
            "live_mt5_bots_untouched": True,
            "count": len(items),
            "running_count": sum(1 for b in items if b["running"]),
            "ready_for_mainboard_count": sum(1 for b in items if b["graduation"]["ready_for_mainboard"]),
            "bots": items,
            "updated_at": utc_now_iso(),
        }

    @staticmethod
    def _env_present(name: str) -> bool:
        return bool(os.getenv(name, "").strip())

    def get_deployment_blueprint(self) -> dict[str, Any]:
        """Return live deployment architecture & boolean env-var readiness (never exposes secrets)."""
        rails = [
            {
                "rail_id": "mt5_forex_metals",
                "bot_family": "Forex / Gold / Nasdaq (3 Existing EAs)",
                "bot_ids": ["JervisMultiMarketEA", "JervisNasdaqEA", "JarvisScalperEA"],
                "current_mode": "LIVE_ACTIVE_UNTOUCHED",
                "deployment_venue": "MetaTrader 5 Desktop / Windows VPS",
                "execution_protocol": "MQL5 Native EA + Two-Way jervis_os_control.cfg & heartbeats/*.json",
                "recommended_vps": "Windows VPS near broker trade server (<10ms)",
                "env_readiness": {"MT5_BRIDGE_ACTIVE": True},
                "ready_for_live": True,
                "security_rule": "Strictly untouched by Bots Lab. Controlled only via existing Terminal MT5 controls.",
            },
            {
                "rail_id": "crypto_majors_hl_binance",
                "bot_family": "Crypto Majors Pro Bot (BTC, ETH, SOL, BNB, XRP)",
                "bot_ids": ["crypto_majors_autobot", "crypto_tsmom_28d_bot"],
                "current_mode": "PAPER_FIRST",
                "deployment_venue": "Hyperliquid L1 (Primary) + Binance Futures/Spot (Funding Arb Pair)",
                "execution_protocol": "Python Daemon (systemd/Docker) -> Hyperliquid Agent Wallet (trade-only) + Binance REST/WS",
                "recommended_vps": "Linux VPS (Tokyo / Singapore or Frankfurt, <20ms, 24/7 systemd)",
                "env_readiness": {
                    "HYPERLIQUID_AGENT_KEY": self._env_present("HYPERLIQUID_AGENT_KEY"),
                    "HYPERLIQUID_ACCOUNT_ADDRESS": self._env_present("HYPERLIQUID_ACCOUNT_ADDRESS"),
                    "BINANCE_API_KEY": self._env_present("BINANCE_API_KEY"),
                    "BINANCE_API_SECRET": self._env_present("BINANCE_API_SECRET"),
                },
                "ready_for_live": (
                    self._env_present("HYPERLIQUID_AGENT_KEY")
                    and self._env_present("HYPERLIQUID_ACCOUNT_ADDRESS")
                ),
                "security_rule": "Use Hyperliquid Agent Wallet (zero withdrawal rights) & Binance IP-whitelisted trade-only key.",
            },
            {
                "rail_id": "polymarket_polygon_clob",
                "bot_family": "Polymarket Pro Overnight Copy & NegRisk Bot",
                "bot_ids": ["polymarket_autobot"],
                "current_mode": "PAPER_FIRST",
                "deployment_venue": "Polymarket CLOB V2 on Polygon PoS (USDC.e collateral + POL gas)",
                "execution_protocol": "Python Daemon -> py-clob-client EIP-712 L1 Auth / L2 HMAC Keys + Data API v2",
                "recommended_vps": "Non-US Linux VPS (Amsterdam / London / Frankfurt — geoblock-compliant)",
                "env_readiness": {
                    "POLY_PRIVATE_KEY": self._env_present("POLY_PRIVATE_KEY"),
                    "POLY_API_KEY": self._env_present("POLY_API_KEY"),
                    "POLY_API_SECRET": self._env_present("POLY_API_SECRET"),
                    "POLY_API_PASSPHRASE": self._env_present("POLY_API_PASSPHRASE"),
                },
                "ready_for_live": (
                    self._env_present("POLY_PRIVATE_KEY")
                    and self._env_present("POLY_API_KEY")
                    and self._env_present("POLY_API_SECRET")
                    and self._env_present("POLY_API_PASSPHRASE")
                ),
                "security_rule": "Dedicated burner Polygon wallet capped to test bankroll; start in PASSIVE_MAKER (0% fee) mode.",
            },
            {
                "rail_id": "memecoin_solana_jito",
                "bot_family": "Memecoin Pro Bot (Pump.fun / PumpSwap / Base 1x Spot)",
                "bot_ids": ["memecoin_autobot"],
                "current_mode": "PAPER_FIRST",
                "deployment_venue": "Solana Mainnet (Jupiter Swap + Jito MEV Tip Bundles + PumpPortal WS)",
                "execution_protocol": "Python Daemon -> Dedicated Helius/Triton RPC + Jupiter Ultra/Quote API + Jito Block Engine",
                "recommended_vps": "Linux VPS in Frankfurt or New York (co-located with Jito Block Engine)",
                "env_readiness": {
                    "SOLANA_BURNER_PRIVATE_KEY": self._env_present("SOLANA_BURNER_PRIVATE_KEY"),
                    "SOLANA_RPC_URL": self._env_present("SOLANA_RPC_URL"),
                    "JUPITER_API_KEY": self._env_present("JUPITER_API_KEY"),
                    "X_BEARER_TOKEN": self._env_present("X_BEARER_TOKEN"),
                },
                "ready_for_live": (
                    self._env_present("SOLANA_BURNER_PRIVATE_KEY")
                    and self._env_present("SOLANA_RPC_URL")
                ),
                "security_rule": "STRICT 1x Spot Only (zero margin liquidation). Dedicated hot burner wallet funded with max 1-2% of bankroll.",
            },
        ]
        return {
            "label": "DEPLOYMENT_BLUEPRINT",
            "paper_default_enforced": True,
            "graduation_ladder": [
                "Rung 1: Backtest & Microstructure Audit (t-stat / DSR / Wallet Forensics / Anti-Rug)",
                "Rung 2: Isolated Paper Trading in Jervis Bots Lab (>=15 trades, PF >= 1.25, DD <= 12%)",
                "Rung 3: Micro-Live Burner Wallet (10% size) on Target VPS Rail",
                "Rung 4: Full Size Promotion (Manual Human Sign-Off Only)",
            ],
            "rails": rails,
            "updated_at": utc_now_iso(),
        }

    def start_bot(self, bot_id: str) -> dict[str, Any]:
        return self.get_bot(bot_id).start()

    def stop_bot(self, bot_id: str) -> dict[str, Any]:
        return self.get_bot(bot_id).stop()

    def run_once(self, bot_id: str) -> dict[str, Any]:
        return self.get_bot(bot_id).run_once()

    def stop_all(self) -> None:
        for b in self.bots.values():
            b.stop()
