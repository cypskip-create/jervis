"""Central JervisSupervisor — Unified Phase 1 Safety & Control Orchestrator."""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ..accounts.manager import (
    AccountManager,
    AccountProfile,
    PropComplianceReport,
    default_account_profiles,
)
from ..autonomy.dreamer import DreamReport, NightlyDreamer
from ..bridge.bot_client import SimulatedBotFleet
from ..bridge.file_bus import AtomicFileBus
from ..bridge.protocol import ControlPacket
from ..config import AutopilotConfig, RiskPolicyConfig, SystemConfig, default_bot_fleet
from ..domain.instruments import InstrumentRegistry, default_instrument_registry
from ..domain.models import (
    AccountState,
    AlertSeverity,
    BotControlConfig,
    BotHeartbeat,
    BridgeIsolationMode,
    Direction,
    ExecutionReport,
    FlattenReport,
    HaltReason,
    OrderIntent,
    RiskVerdict,
    ScannerAction,
    ScannerDecision,
    SystemMode,
    VenueMode,
    utc_now_iso,
)
from ..evolution.tournament import EvolutionTournament
from ..execution.kill_switch import KillSwitchController
from ..execution.reconciler import SafetyReconciler
from ..intelligence.analyst import DeskBriefing, SafeDeskAnalyst
from ..intelligence.bandit import ContextualBanditAllocator
from ..intelligence.drift import (
    BotDriftReport,
    DriftConfig,
    DriftStatus,
    StrategyDriftMonitor,
    TradeOutcome,
)
from ..intelligence.excursion import analyze_excursions
from ..intelligence.regime import (
    BotRoutingDirective,
    MarketRegime,
    MarketRegimeDetector,
    RegimeConfig,
)
from ..lab.monte_carlo import MonteCarloConfig, MonteCarloSimulator
from ..lab.promotion import PromotionStage, evaluate_promotion
from ..lab.walk_forward import WalkForwardValidator
from ..memory.episodic_store import EpisodicMemoryStore, MemoryEpisode
from ..ops.exception_router import ExceptionItem, ExceptionRouter
from ..ops.mt5_process_healer import MT5ProcessHealer
from ..ops.news_hub import NewsCalendarHub, NewsConfig, NewsEvent, NewsHubSnapshot
from ..ops.notifications import AlertDispatcher, NotificationConfig, NotificationRecord
from ..ops.telegram_gateway import CommandResponse, TelegramCommandGateway
from ..ops.watchdog import SystemWatchdog, WatchdogConfig, WatchdogSnapshot, WatchdogState
from ..risk.governor import PortfolioHealthReport, PortfolioRiskGovernor
from ..risk.throttle import DrawdownThrottler
from ..storage.audit_store import AuditStore
from ..terminal.analytics_port import PortfolioAnalyticsEngine
from ..terminal.askb import AskBCopilotEngine
from ..terminal.bquant import BQuantLabEngine
from ..terminal.charts_studio import ChartStudioEngine
from ..terminal.deep_engines import BloombergDeepIntelligence
from ..terminal.emsx import EmsxExecutionDesk
from ..terminal.functions import TerminalFunctionsEngine
from ..terminal.gloom_engines import GloomberbAnalyticsEngine
from ..terminal.intelligence_bi import TerminalIntelligenceEngine
from ..terminal.market_hub import MarketDataHub
from ..terminal.news_wire import TerminalNewsWire
from ..terminal.quant_stack import QuantStackEngine
from ..terminal.rms import ResearchManagementStore, ResearchNote
from ..terminal.warehouse import ParquetMarketWarehouse
from ..venues.base import VenueAdapter
from ..venues.crypto_adapter import BinanceCryptoAdapter
from ..venues.equities_adapter import AlpacaEquitiesAdapter
from ..venues.mt5_adapter import MT5VenueAdapter
from ..venues.simulated import SimulatedVenueAdapter
from .autopilot import AutopilotEngine, classify_hard_breach_reason


class JervisSupervisor:
    """Single source of truth coordinating Risk Governor, Kill Switch, Venues, Reconciler, and Two-Way Bus."""

    def __init__(
        self,
        config: SystemConfig | None = None,
        *,
        registry: InstrumentRegistry | None = None,
        primary_venue: VenueAdapter | None = None,
    ) -> None:
        self.config = config or SystemConfig()
        self.registry = registry or default_instrument_registry()
        self.store = AuditStore(self.config.db_path)
        self._lock = threading.RLock()

        # Restore persisted policy, bot configs, config version, and drawdown watermark
        saved_policy = self.store.get_kv("risk_policy")
        self.policy: RiskPolicyConfig = (
            RiskPolicyConfig.from_dict(saved_policy)
            if isinstance(saved_policy, dict)
            else self.config.risk_policy
        )

        saved_bots = self.store.get_kv("bots")
        if isinstance(saved_bots, dict) and saved_bots:
            self.bots: dict[str, BotControlConfig] = {
                k: BotControlConfig.from_dict(v) for k, v in saved_bots.items()
            }
            # Migrate persisted Jarvis Scalper schema -> v4.30 Tri-Session VolExp (Asia Gold + London USDJPY + NY)
            sc_saved = self.bots.get("forex_scalper")
            bots_migrated = False
            if sc_saved is not None and (
                "sweep_engulf" in sc_saved.engines
                or "pullback_bos" in sc_saved.engines
                or "sweep" in sc_saved.engines
                or "pullback" in sc_saved.engines
                or "london_jpy_volexp" not in sc_saved.engines
            ):
                sc_default = self.config.bots.get("forex_scalper")
                if sc_default is not None:
                    sc_saved.display_name = sc_default.display_name
                    sc_saved.symbols = {
                        sym: sc_saved.symbols.get(sym, on)
                        for sym, on in sc_default.symbols.items()
                    }
                    sc_saved.engines = {
                        eng: sc_saved.engines.get(eng, on)
                        for eng, on in sc_default.engines.items()
                    }
                    sc_saved.session_window_utc = sc_default.session_window_utc
                    sc_saved.notes = sc_default.notes
                    bots_migrated = True
            fx_saved = self.bots.get("forex_core")
            if fx_saved is not None and fx_saved.session_window_utc in ("07:00-17:00", "06:00-19:00"):
                fx_default = self.config.bots.get("forex_core")
                if fx_default is not None:
                    fx_saved.session_window_utc = fx_default.session_window_utc
                    fx_saved.symbols["USDCAD"] = False
                    fx_saved.notes = fx_default.notes
                    bots_migrated = True
            if bots_migrated:
                self.store.set_kv("bots", {k: v.to_dict() for k, v in self.bots.items()})
        else:
            self.bots = {k: v for k, v in self.config.bots.items()}

        self._config_version: int = int(self.store.get_kv("config_version", 1))

        # Initialize primary venue + multi-asset future stubs
        self.venues: dict[str, VenueAdapter] = {}
        self.sim_venue: SimulatedVenueAdapter | None = None
        if primary_venue is not None:
            self.primary_venue = primary_venue
            if isinstance(primary_venue, SimulatedVenueAdapter):
                self.sim_venue = primary_venue
        elif self.config.venue_mode is VenueMode.SANDBOX:
            self.sim_venue = SimulatedVenueAdapter(
                registry=self.registry,
                venue_id="mt5_primary",
                initial_balance=self.config.initial_sandbox_balance,
            )
            self.primary_venue = self.sim_venue
        else:
            self.primary_venue = MT5VenueAdapter(
                registry=self.registry,
                venue_id="mt5_primary",
                terminal_path=self.config.mt5_terminal_path,
                armed=(self.config.venue_mode is VenueMode.MT5_ARMED),
            )

        self.venues[self.primary_venue.venue_id] = self.primary_venue
        self.venues["crypto_binance"] = BinanceCryptoAdapter(
            registry=self.registry, venue_id="crypto_binance", armed=False
        )
        self.venues["equities_alpaca"] = AlpacaEquitiesAdapter(
            registry=self.registry, venue_id="equities_alpaca", armed=False
        )

        # Drawdown Throttler + Portfolio Risk Governor
        # On live MT5, NEVER inherit the $100,000 sandbox default as peak_equity (would instantly trip MAX_DRAWDOWN on <$92k accounts!)
        raw_saved_peak = self.store.get_kv("peak_equity", None)
        if self.sim_venue is not None:
            saved_peak = float(raw_saved_peak if raw_saved_peak is not None else self.config.initial_sandbox_balance)
        else:
            saved_peak = float(raw_saved_peak) if raw_saved_peak is not None else 0.0
        saved_tier = int(self.store.get_kv("throttle_tier", 0))
        self.throttler = DrawdownThrottler(
            initial_peak_equity=saved_peak,
            current_tier_index=saved_tier,
        )
        self.governor = PortfolioRiskGovernor(
            registry=self.registry,
            policy=self.policy,
            throttler=self.throttler,
        )

        # Two-Way Atomic File Bus (strictly isolated in sandbox; mirrors live jervis_control.cfg in live_mt5_common)
        self.bus = AtomicFileBus(
            self.config.bridge_dir,
            isolation_mode=self.config.bridge_mode,
            mt5_common_subdir=self.config.mt5_common_dir,
            mirror_legacy_cfg=(self.config.bridge_mode is BridgeIsolationMode.LIVE_MT5_COMMON),
        )
        if not (isinstance(saved_bots, dict) and saved_bots) and (
            self.config.bridge_mode is BridgeIsolationMode.LIVE_MT5_COMMON
        ):
            self._import_legacy_control_flags(self.bus.read_legacy_control_cfg())

        # Kill Switch & Reconciler
        self.kill_switch = KillSwitchController(
            store=self.store,
            on_mode_change=self._on_mode_change,
        )
        self.reconciler = SafetyReconciler()

        # Phase 2 Autonomous Operations: News Hub, 24/7 Watchdog, Alert Dispatcher, Telegram Gateway
        saved_news_cfg = self.store.get_kv("news_config")
        news_cfg = (
            NewsConfig.from_dict(saved_news_cfg)
            if isinstance(saved_news_cfg, dict)
            else NewsConfig(auto_fetch_remote=(self.config.venue_mode is not VenueMode.SANDBOX))
        )
        saved_custom_events = self.store.get_kv("custom_news_events")
        custom_events = (
            [NewsEvent.from_dict(e) for e in saved_custom_events if isinstance(e, dict)]
            if isinstance(saved_custom_events, list)
            else []
        )
        self.news_hub = NewsCalendarHub(
            cache_path=self.config.data_dir / "news_cache.json",
            config=news_cfg,
            custom_events=custom_events,
        )
        if self.sim_venue is not None and not custom_events:
            self.news_hub.seed_sample_calendar()

        saved_wd_cfg = self.store.get_kv("watchdog_config")
        wd_cfg = (
            WatchdogConfig.from_dict(saved_wd_cfg)
            if isinstance(saved_wd_cfg, dict)
            else WatchdogConfig()
        )
        self.watchdog = SystemWatchdog(config=wd_cfg)
        default_mt5_exe = Path(r"C:\Program Files\MetaTrader 5\terminal64.exe")
        resolved_mt5_path = self.config.mt5_terminal_path or (
            str(default_mt5_exe) if default_mt5_exe.exists() else None
        )
        self.mt5_healer = MT5ProcessHealer(
            terminal_path=resolved_mt5_path,
            dry_run=(self.sim_venue is not None),
        )

        saved_notif_cfg = self.store.get_kv("notification_config")
        notif_cfg = NotificationConfig.from_env_and_dict(
            saved_notif_cfg if isinstance(saved_notif_cfg, dict) else None
        )
        self.notifier = AlertDispatcher(
            config=notif_cfg,
            on_record=self._on_notification_record,
        )
        self.telegram_gateway = TelegramCommandGateway(
            supervisor=self,
            config=self.notifier.config,
        )

        # Phase 3 Intelligence & Adaptivity: Regime Detector, CUSUM Drift Monitor, Safe Desk Analyst
        # On LIVE MT5 desks, default Regime Routing to advisory-only (auto_apply_routing=False)
        # so DEAD_LIQUIDITY / RANGING_CHOP never blocks or slashes the EAs' own battle-tested
        # entry filters — News Calendar blackout and account Risk Governor remain the active gates.
        saved_regime_cfg = self.store.get_kv("regime_config")
        regime_cfg = (
            RegimeConfig.from_dict(saved_regime_cfg)
            if isinstance(saved_regime_cfg, dict)
            else RegimeConfig(auto_apply_routing=(self.sim_venue is not None))
        )
        self.regime_detector = MarketRegimeDetector(registry=self.registry, config=regime_cfg)

        saved_drift_cfg = self.store.get_kv("drift_config")
        drift_cfg = (
            DriftConfig.from_dict(saved_drift_cfg)
            if isinstance(saved_drift_cfg, dict)
            else DriftConfig(auto_demote_on_decay=(self.sim_venue is not None))
        )
        saved_drift_state = self.store.get_kv("drift_state") or {}
        self.drift_monitor = StrategyDriftMonitor(
            config=drift_cfg,
            manual_shadow_bots=list(saved_drift_state.get("manual_shadow", {}).keys())
            if isinstance(saved_drift_state, dict)
            else (),
            promoted_cutoffs=dict(saved_drift_state.get("promoted_cutoffs", {}))
            if isinstance(saved_drift_state, dict)
            else None,
        )
        self.desk_analyst = SafeDeskAnalyst()
        self._last_routing: dict[str, BotRoutingDirective] = {}
        self._last_drifts: dict[str, BotDriftReport] = {}
        self._last_portfolio_regime: MarketRegime = MarketRegime.UNKNOWN
        self._last_drift_statuses: dict[str, DriftStatus] = {}

        if self.sim_venue is not None:
            self._seed_sandbox_intelligence()

        # Phase 4 Validation Lab, Promotion Pipeline & Multi-Account / Prop-Firm Manager
        self.mc_simulator = MonteCarloSimulator()
        self.wf_validator = WalkForwardValidator()
        saved_accounts = self.store.get_kv("account_profiles")
        if isinstance(saved_accounts, dict) and saved_accounts:
            loaded_profiles = {k: AccountProfile.from_dict(v) for k, v in saved_accounts.items()}
            self.account_manager = AccountManager(loaded_profiles)
        else:
            self.account_manager = AccountManager(default_account_profiles())

        saved_stages = self.store.get_kv("promotion_stages")
        live_default = PromotionStage.FULL_LIVE if self.sim_venue is None else PromotionStage.SHADOW
        default_stages: dict[str, PromotionStage] = {
            "forex_core": live_default,
            "forex_scalper": live_default,
            "nasdaq_core": live_default,
            "crypto_desk": PromotionStage.RESEARCH,
            "equities_desk": PromotionStage.RESEARCH,
        }
        if isinstance(saved_stages, dict):
            for k, v in saved_stages.items():
                try:
                    default_stages[str(k)] = PromotionStage(str(v))
                except ValueError:
                    pass
        # On live MT5 boot, never let sandbox-inherited SHADOW lock out enabled primary MT5 bots
        if self.sim_venue is None:
            for primary_bot in ("forex_core", "forex_scalper", "nasdaq_core"):
                if (
                    primary_bot in self.bots
                    and self.bots[primary_bot].enabled
                    and default_stages.get(primary_bot) is PromotionStage.SHADOW
                ):
                    default_stages[primary_bot] = PromotionStage.FULL_LIVE
        self.promotion_stages: dict[str, PromotionStage] = default_stages
        self._last_lab_reports: dict[str, dict[str, Any]] = {}
        self._last_prop_compliance: PropComplianceReport | None = None

        # Autonomous Trading OS v2: 4-Cadence Autopilot Engine
        saved_ap_cfg = self.store.get_kv("autopilot_config")
        ap_cfg = (
            AutopilotConfig.from_dict(saved_ap_cfg)
            if isinstance(saved_ap_cfg, dict)
            else self.config.autopilot
        )
        self.autopilot = AutopilotEngine(supervisor=self, config=ap_cfg)

        # Epic B: Online Contextual Bandit, MAE/MFE Analyzer & Champion-Challenger Evolution
        self.bandit = ContextualBanditAllocator()
        self.bandit.load_state(self.store.get_kv("bandit_state"))
        self._last_bandit_multipliers: dict[str, float] = {b: 1.0 for b in self.bots}

        self.evolution = EvolutionTournament(
            playbooks_dir=self.config.data_dir / "playbooks",
            bot_ids=list(self.bots.keys()),
            auto_promote_full_live=self.autopilot.config.auto_promote_full_live,
            max_dd_limit_pct=self.policy.max_drawdown_pct,
        )
        self.evolution.load_state(self.store.get_kv("evolution_state"))
        self.autopilot.on_trade_closed_hooks.append(self._on_closed_trade_learn)
        self.autopilot.on_weekend_evolution_hooks.append(self._run_weekend_evolution_hook)

        # Epic C: Hermes FTS5 Episodic Memory, Nightly Dreamer & T0-T3 Exception Router
        self.memory = EpisodicMemoryStore(
            self.config.data_dir / "episodic_memory.db",
            memory_md_path=self.config.data_dir / "MEMORY.md",
        )
        self.dreamer = NightlyDreamer(memory=self.memory)
        self.exception_router = ExceptionRouter(notifier=self.notifier)
        self.exception_router.load_state(self.store.get_kv("exception_inbox"))
        self.autopilot.on_exception_hook = self._on_autopilot_exception
        self.autopilot.on_trade_closed_hooks.append(self._on_closed_trade_memory)
        self.autopilot.on_daily_rollover_hooks.append(self._on_daily_rollover_dream)

        # Personal Autonomous Bloomberg Terminal Subsystem (FX, Crypto, NSE Kenya, PORT, CORR, TOP, EQS, ALRT, BI, BQNT, RMS, ASKB)
        allow_live_net = self.config.venue_mode is not VenueMode.SANDBOX
        self.warehouse = ParquetMarketWarehouse(self.config.data_dir / "warehouse")
        self.market_hub = MarketDataHub(
            primary_venue=self.primary_venue,
            warehouse=self.warehouse,
            allow_network=allow_live_net,
        )
        self.news_wire = TerminalNewsWire(allow_network=allow_live_net)
        self.port_engine = PortfolioAnalyticsEngine(market_hub=self.market_hub)
        self.port_engine.load_holdings(self.store.get_kv("personal_holdings"))
        self.deep_intel = BloombergDeepIntelligence(
            market_hub=self.market_hub,
            news_wire=self.news_wire,
        )
        self.bquant = BQuantLabEngine(market_hub=self.market_hub)
        self.bi_engine = TerminalIntelligenceEngine(
            market_hub=self.market_hub,
            news_wire=self.news_wire,
        )

        def _index_rms_note(note: ResearchNote) -> None:
            self.memory.record(
                MemoryEpisode(
                    episode_id=f"ep_{note.note_id}",
                    kind="RESEARCH_NOTE",
                    bot_id="terminal_rms",
                    canonical_symbol=note.ticker,
                    regime=note.stance,
                    title=f"RMS [{note.stance}] {note.ticker}: {note.title}",
                    content=note.thesis,
                    lesson=note.thesis[:240],
                    tags=list(note.tags),
                    importance=0.85 if note.conviction == "HIGH" else 0.65,
                )
            )

        self.rms = ResearchManagementStore(
            self.config.db_path,
            market_hub=self.market_hub,
            on_note_saved=_index_rms_note,
        )
        self.askb = AskBCopilotEngine(supervisor=self)
        self.chart_studio = ChartStudioEngine(
            self.config.db_path,
            market_hub=self.market_hub,
        )
        self.quant_stack = QuantStackEngine(
            market_hub=self.market_hub,
            db_path=self.config.db_path,
        )
        self.emsx = EmsxExecutionDesk(supervisor=self)
        self.gloom = GloomberbAnalyticsEngine(
            market_hub=self.market_hub,
            news_wire=self.news_wire,
            rms=self.rms,
        )
        self.terminal = TerminalFunctionsEngine(
            supervisor=self,
            market_hub=self.market_hub,
            news_wire=self.news_wire,
            port_engine=self.port_engine,
            deep_intel=self.deep_intel,
            warehouse=self.warehouse,
            bquant=self.bquant,
            bi_engine=self.bi_engine,
            rms=self.rms,
            askb=self.askb,
            chart_studio=self.chart_studio,
            quant_stack=self.quant_stack,
            emsx=self.emsx,
            gloom=self.gloom,
        )
        self.terminal.load_state(self.store.get_kv("terminal_state"))

        # Optional Simulated Bot Fleet (Sandbox mode only)
        self.sim_fleet: SimulatedBotFleet | None = (
            SimulatedBotFleet(
                bus=self.bus,
                venue=self.sim_venue,
                registry=self.registry,
            )
            if self.sim_venue is not None
            else None
        )

        # Runtime loop & SSE subscribers
        self._stop_event = threading.Event()
        self._bg_thread: threading.Thread | None = None
        self._last_published_sig: tuple[Any, ...] = ()
        self._last_snapshot_ts: float = 0.0
        self._last_auto_sync_at: str = ""
        self._last_feed_refresh_at: str = ""
        self._feed_refresh_inflight: bool = False
        self._tick_counter: int = 0
        self._subscribers: set[
            tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any] | None]]
        ] = set()

        self._last_health: PortfolioHealthReport | None = None
        self._last_news: NewsHubSnapshot = self.news_hub.evaluate()
        self._last_watchdog: WatchdogSnapshot | None = None
        self._last_account: AccountState = self.primary_venue.get_account_state()

        # Connect directly to MT5: clear any stale synthetic rows, verify account login, and sync full 180d history
        if self.sim_venue is None:
            self.store.purge_sandbox_records()
            if isinstance(self.primary_venue, MT5VenueAdapter):
                # Seed already-persisted closed trade IDs so reconnects never replay historical trades
                existing_closed = self.store.list_closed_trades(limit=5000)
                self.primary_venue.seed_seen_closed_positions(
                    [t.get("position_id") for t in existing_closed if t.get("position_id")]
                )
                # Ensure live peak_equity matches current MT5 login (prevents false MAX_DRAWDOWN on fresh/small/switched accounts)
                if self._last_account.connected and self._last_account.equity > 0.0:
                    live_login = str(self._last_account.account_login or self._last_account.account_id or "")
                    saved_login = str(self.store.get_kv("mt5_account_login", "") or "")
                    if (not saved_login) or (live_login and saved_login != live_login) or self.throttler.peak_equity <= 0.0:
                        self.throttler.reset(peak_equity=self._last_account.equity)
                        self.store.set_kv("peak_equity", self._last_account.equity)
                self._reconcile_mt5_history_unlocked(full=True)

        # Persist initial baseline and publish initial ControlPacket immediately
        self._persist_control_state()
        self.step(advance_sim=False)
        if self.sim_venue is None:
            threading.Thread(
                target=self._refresh_market_feeds_bg,
                name="jervis-initial-feed-refresh",
                daemon=True,
            ).start()
        self.store.append_audit(
            category="SYSTEM",
            severity=AlertSeverity.INFO,
            actor="supervisor",
            summary=(
                f"Jervis Supervisor started (venue={self.config.venue_mode.value}, "
                f"bridge={self.config.bridge_mode.value}, mode={self.kill_switch.mode.value})"
            ),
            payload=self.bus.status_summary(),
        )

    # ------------------------------------------------------------------ Lifecycle
    def start_background_loop(self) -> None:
        if self._bg_thread is not None and self._bg_thread.is_alive():
            return
        self._stop_event.clear()
        self._bg_thread = threading.Thread(
            target=self._run_loop,
            name="jervis-supervisor-loop",
            daemon=True,
        )
        self._bg_thread.start()
        self.telegram_gateway.start_polling()

    @property
    def is_stopping(self) -> bool:
        return self._stop_event.is_set()

    def request_shutdown(self) -> None:
        """Signal immediate non-blocking shutdown and terminate all open SSE client streams."""
        self._stop_event.set()
        for loop, q in list(self._subscribers):
            if loop.is_closed():
                continue

            def _wake(queue: asyncio.Queue[dict[str, Any] | None] = q) -> None:
                while queue.full():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                try:
                    queue.put_nowait(None)
                except asyncio.QueueFull:
                    pass

            try:
                loop.call_soon_threadsafe(_wake)
            except RuntimeError:
                pass

    def stop(self) -> None:
        self.request_shutdown()
        self.telegram_gateway.stop()
        if self._bg_thread is not None and self._bg_thread.is_alive():
            self._bg_thread.join(timeout=2.0)
        for v in self.venues.values():
            v.shutdown()

    def _reconcile_mt5_history_unlocked(self, *, full: bool = False) -> int:
        """Reconcile MT5 closed trades accurately against the connected MT5 login."""
        if not isinstance(self.primary_venue, MT5VenueAdapter):
            return 0
        live_login = self.primary_venue.get_account_login()
        if live_login:
            saved_login = str(self.store.get_kv("mt5_account_login", "") or "")
            if saved_login and saved_login != live_login:
                self.store.clear_venue_closed_trades(self.primary_venue.venue_id)
                self.store.clear_trade_outcomes()
                acct_now = self.primary_venue.get_account_state()
                new_peak = acct_now.equity if (acct_now.connected and acct_now.equity > 0.0) else 0.0
                self.primary_venue.reset_account_watermarks(peak_equity=new_peak)
                self.throttler.reset(peak_equity=new_peak)
                self.store.set_kv("peak_equity", new_peak)
                full = True
            self.store.set_kv("mt5_account_login", live_login)

        if not full:
            # Incremental sync is handled by autopilot.ingest_closed_trades() so journals,
            # drift, bandit, and prop ledgers stay 100% in sync without stealing trades.
            self._last_auto_sync_at = utc_now_iso()
            return 0

        trades = self.primary_venue.force_resync_history()
        for tr in trades:
            self.store.save_closed_trade(tr)
        self.store.purge_empty_auto_period_journals()
        self._last_auto_sync_at = utc_now_iso()
        return len(trades)

    def _refresh_market_feeds_bg(self) -> None:
        if self._feed_refresh_inflight:
            return
        self._feed_refresh_inflight = True
        try:
            self.market_hub.refresh_live_feeds(force=False)
            self.news_wire.refresh(force=False)
            self._last_feed_refresh_at = utc_now_iso()
        except Exception:
            pass
        finally:
            self._feed_refresh_inflight = False

    def _run_loop(self) -> None:
        interval = max(0.3, self.config.supervisor_tick_seconds)
        last_mkt_refresh = 0.0
        last_mt5_reconcile = time.monotonic()
        while not self._stop_event.is_set():
            try:
                self.step(advance_sim=True)
                now_m = time.monotonic()
                # Automatic live market & Kenyan NSE / news refresh every 35s (non-blocking)
                if self.sim_venue is None and (now_m - last_mkt_refresh) >= 35.0:
                    last_mkt_refresh = now_m
                    threading.Thread(
                        target=self._refresh_market_feeds_bg,
                        name="jervis-auto-feed-refresh",
                        daemon=True,
                    ).start()
                # Automatic periodic MT5 closed-history + EA trade-reasons reconciliation every 90s
                if (
                    self.sim_venue is None
                    and isinstance(self.primary_venue, MT5VenueAdapter)
                    and (now_m - last_mt5_reconcile) >= 90.0
                ):
                    last_mt5_reconcile = now_m
                    with self._lock:
                        synced = self._reconcile_mt5_history_unlocked(full=False)
                    if synced > 0:
                        self._broadcast_state()
            except Exception as exc:
                try:
                    self.store.append_audit(
                        category="SYSTEM",
                        severity=AlertSeverity.CRITICAL,
                        actor="supervisor",
                        summary=f"Supervisor loop error: {exc}",
                    )
                except Exception:
                    # Never let a transient storage/OneDrive I/O hiccup kill the supervisor thread
                    print(f"[Jervis Supervisor] transient loop error: {exc}", flush=True)
            self._stop_event.wait(interval)

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue[dict[str, Any] | None]:
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=32)
        with self._lock:
            self._subscribers.add((loop, q))
        return q

    def unsubscribe(
        self, loop: asyncio.AbstractEventLoop, q: asyncio.Queue[dict[str, Any] | None]
    ) -> None:
        with self._lock:
            self._subscribers.discard((loop, q))

    def _broadcast_state(self) -> None:
        if not self._subscribers or self._stop_event.is_set():
            return
        snapshot = self.get_dashboard_state()
        dead: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any] | None]]] = []
        for loop, q in list(self._subscribers):
            if loop.is_closed():
                dead.append((loop, q))
                continue

            def _enqueue(
                queue: asyncio.Queue[dict[str, Any] | None] = q, data: dict[str, Any] = snapshot
            ) -> None:
                if queue.full():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    queue.put_nowait(data)
                except asyncio.QueueFull:
                    pass

            try:
                loop.call_soon_threadsafe(_enqueue)
            except RuntimeError:
                dead.append((loop, q))
        for item in dead:
            self._subscribers.discard(item)

    # ------------------------------------------------------------------ Internal helpers
    def _on_notification_record(self, rec: NotificationRecord) -> None:
        self.store.save_notification(rec.to_dict())

    def log_security_event(self, summary: str, payload: dict[str, Any]) -> None:
        self.store.append_audit(
            category="SECURITY",
            severity=AlertSeverity.CRITICAL,
            actor="telegram_gateway",
            summary=summary,
            payload=payload,
        )
        self.notifier.dispatch(
            alert_key=f"security:{payload.get('chat_id', 'unknown')}",
            title="Unauthorized Remote Access Blocked",
            message=summary,
            severity=AlertSeverity.CRITICAL,
        )

    def _on_mode_change(self, new_mode: SystemMode, reason: str) -> None:
        self._config_version += 1
        self.store.set_kv("config_version", self._config_version)
        self._publish_control_packet(force=True)
        if hasattr(self, "notifier"):
            sev = (
                AlertSeverity.CRITICAL
                if new_mode in (SystemMode.HALTED_RISK, SystemMode.EMERGENCY_FLATTEN)
                else (
                    AlertSeverity.WARNING if new_mode is SystemMode.PAUSED else AlertSeverity.INFO
                )
            )
            self.notifier.dispatch(
                alert_key=f"mode_change:{new_mode.value}",
                title=f"System Mode -> {new_mode.value}",
                message=reason,
                severity=sev,
                bypass_cooldown=True,
            )

    def _import_legacy_control_flags(self, flags: dict[str, bool]) -> None:
        """Seed initial bot/pair/engine switches from live MT5 Common\\Files\\jervis_control.cfg."""
        if not flags:
            return
        fx = self.bots.get("forex_core")
        nq = self.bots.get("nasdaq_core")
        sc = self.bots.get("forex_scalper")
        if fx is not None:
            if "forex_enabled" in flags:
                fx.enabled = flags["forex_enabled"]
            for k, v in flags.items():
                if k.startswith("pair_"):
                    sym = k[5:].upper()
                    if sym in fx.symbols:
                        fx.symbols[sym] = v
        if nq is not None:
            if "nasdaq_enabled" in flags:
                nq.enabled = flags["nasdaq_enabled"]
            for k, v in flags.items():
                if k in ("pair_USTEC", "pair_NAS100"):
                    if "NAS100" in nq.symbols:
                        nq.symbols["NAS100"] = v
                elif k.startswith("nasdaq_engine_"):
                    eng = k[len("nasdaq_engine_") :].lower()
                    if eng:
                        nq.engines[eng] = v
        if sc is not None:
            if "scalper_enabled" in flags:
                sc.enabled = flags["scalper_enabled"]
            for k, v in flags.items():
                if k.startswith("scalper_pair_"):
                    sym = k[len("scalper_pair_") :].upper()
                    if sym in sc.symbols:
                        sc.symbols[sym] = v
                elif k.startswith("scalper_engine_"):
                    eng = k[len("scalper_engine_") :].lower()
                    if eng in ("asia_gold_volexp", "asia_gold"):
                        sc.engines["asia_gold_volexp"] = v
                    elif eng in ("london_jpy_volexp", "london_jpy"):
                        sc.engines["london_jpy_volexp"] = v
                    elif eng in ("ny_volexp", "ny"):
                        sc.engines["ny_volexp"] = v
                    elif eng in sc.engines:
                        sc.engines[eng] = v

    def sync_now(self) -> dict[str, Any]:
        """Force immediate full MT5 history, positions, account, market feeds & news resync."""
        with self._lock:
            synced_trades = 0
            if isinstance(self.primary_venue, MT5VenueAdapter):
                synced_trades = self._reconcile_mt5_history_unlocked(full=True)
            else:
                for v in self.venues.values():
                    for t in v.drain_closed_trades():
                        self.store.save_closed_trade(t)
                        synced_trades += 1
            self.market_hub.refresh_live_feeds(force=True)
            self.news_wire.refresh(force=True)
            self._last_feed_refresh_at = utc_now_iso()
            self.step(advance_sim=False)
            self._broadcast_state()
            return {
                "synced_trades": synced_trades,
                "account_connected": self._last_account.connected,
                "total_stored_trades": self.store.count_closed_trades(),
                "synced_at": utc_now_iso(),
            }

    def _persist_control_state(self) -> None:
        self.store.set_kv("risk_policy", self.policy.to_dict())
        self.store.set_kv("bots", {k: v.to_dict() for k, v in self.bots.items()})
        self.store.set_kv("config_version", self._config_version)

    def _publish_control_packet(self, *, force: bool = False) -> ControlPacket:
        health = self._last_health
        mult = health.throttle.multiplier if health is not None else 1.0
        label = health.throttle.tier_label if health is not None else "NORMAL"
        blocked_cur = health.exposure.blocked_currencies if health is not None else []
        blocked_cl = health.exposure.blocked_clusters if health is not None else []
        news_bl = self._last_news.blackout_currencies if hasattr(self, "_last_news") else []
        news_ex = self._last_news.exit_currencies if hasattr(self, "_last_news") else []
        wd_state = (
            self._last_watchdog.state.value
            if (hasattr(self, "_last_watchdog") and self._last_watchdog is not None)
            else "HEALTHY"
        )
        port_regime = (
            self._last_portfolio_regime.value
            if hasattr(self, "_last_portfolio_regime")
            else "UNKNOWN"
        )
        bot_intel = self._compute_bot_intelligence_map()
        bot_genomes: dict[str, tuple[int, dict[str, float]]] = {}
        if hasattr(self, "evolution"):
            for bid in self.bots:
                ch = self.evolution.get_active_champion(bid)
                bot_genomes[bid] = (ch.version, dict(ch.params))

        prop_paused = bool(hasattr(self, "autopilot") and self.autopilot.prop_consistency_paused)
        sig = (
            self._config_version,
            self.kill_switch.mode.value,
            prop_paused,
            round(mult, 3),
            tuple(blocked_cur),
            tuple(blocked_cl),
            tuple(news_bl),
            tuple(news_ex),
            wd_state,
            port_regime,
            tuple(sorted((k, round(v[0], 3), v[1], v[2]) for k, v in bot_intel.items())),
            tuple(sorted((k, v[0]) for k, v in bot_genomes.items())),
        )
        packet = ControlPacket.build(
            config_version=self._config_version,
            global_mode=self.kill_switch.mode,
            throttle_multiplier=mult,
            throttle_label=label,
            blocked_currencies=blocked_cur,
            blocked_clusters=blocked_cl,
            bot_configs=self.bots,
            news_blackout_currencies=news_bl,
            news_exit_currencies=news_ex,
            watchdog_state=wd_state,
            portfolio_regime=port_regime,
            bot_intelligence=bot_intel,
            bot_genomes=bot_genomes,
            prop_consistency_paused=prop_paused,
            max_single_trade_risk_pct=float(self.policy.max_single_trade_risk_pct),
        )
        if force or sig != self._last_published_sig:
            self.bus.publish_control(packet)
            self._last_published_sig = sig
        return packet

    def _all_open_positions(self) -> list[Any]:
        positions: list[Any] = []
        for venue in self.venues.values():
            positions.extend(venue.list_positions())
        return positions

    def _all_pending_orders(self) -> list[Any]:
        orders: list[Any] = []
        for venue in self.venues.values():
            orders.extend(venue.list_pending_orders())
        return orders

    # ------------------------------------------------------------------ Core supervisor tick
    def step(self, *, advance_sim: bool = True) -> PortfolioHealthReport:
        """Run one deterministic supervision cycle (telemetry ingest, risk eval, reconcile, publish)."""
        with self._lock:
            self._tick_counter += 1

            # 1. Advance sandbox market & simulated bots when in sandbox mode
            auto_proposals: list[OrderIntent] = []
            if advance_sim and self.sim_venue is not None:
                closed = self.sim_venue.step_market(volatility_scale=0.65)
                for ev in closed:
                    self.store.append_audit(
                        category="EXECUTION",
                        severity=AlertSeverity.INFO,
                        actor="sim_venue",
                        summary=f"Simulated position auto-closed ({ev})",
                    )
            if self.sim_fleet is not None:
                auto_proposals = self.sim_fleet.tick(
                    emit_scan_event=(self._tick_counter % 2 == 1),
                    allow_autonomous_proposals=(
                        advance_sim
                        and self.autopilot.config.enabled
                        and self.autopilot.config.autonomous_sandbox_trading
                    ),
                )

            # 2. Ingest inbound heartbeats & scanner decisions from two-way bus
            for hb in self.bus.poll_heartbeats():
                self.store.upsert_heartbeat(hb)
            self.store.save_scanner_decisions(self.bus.poll_scanner_decisions())

            # 3. Pull live account & positions across venues
            account = self.primary_venue.get_account_state()
            positions = self._all_open_positions()
            self._last_account = account

            # 4. Evaluate continuous portfolio risk health & drawdown throttle
            health = self.governor.evaluate_portfolio_health(account=account, positions=positions)
            self._last_health = health
            self.store.set_kv("peak_equity", health.throttle.peak_equity)
            self.store.set_kv("throttle_tier", self.throttler.current_tier_index)

            # Auto-trip HALTED_RISK on genuine connected daily/weekly/drawdown breach with typed HaltReason
            if (
                account.connected
                and account.equity > 0.0
                and health.hard_breach
                and self.kill_switch.mode is SystemMode.RUNNING
            ):
                reason = "; ".join(health.breach_reasons)
                halt_reason = classify_hard_breach_reason(health.breach_reasons)
                self.kill_switch.halt_risk(
                    reason=reason,
                    actor="risk_governor",
                    halt_reason=halt_reason,
                )
                if self.policy.auto_flatten_on_hard_breach and positions:
                    self.kill_switch.emergency_flatten(
                        self.venues,
                        reason=f"Auto-flatten on hard risk breach: {reason}",
                        triggered_by="risk_governor",
                        post_mode=SystemMode.HALTED_RISK,
                        halt_reason=halt_reason,
                    )
            elif (
                account.connected
                and account.equity > 0.0
                and not health.hard_breach
                and self.kill_switch.mode is SystemMode.HALTED_RISK
                and self.kill_switch.halt_reason is HaltReason.MAX_DRAWDOWN
                and "100.00%" in (self.kill_switch.mode_reason or "")
                and health.drawdown_pct < max(0.0, self.policy.max_drawdown_pct - 1.0)
            ):
                # Self-heal legacy false 100% drawdown halts caused by a transient MT5 disconnect
                self.watchdog.reset_budget()
                self.kill_switch.resume(
                    reason=(
                        f"Auto-resumed RUNNING: MT5 reconnected with healthy equity "
                        f"(${account.equity:,.2f}, DD {health.drawdown_pct:.2f}%)"
                    ),
                    actor="risk_governor",
                )

            # 5B. Centralized Macro News Hub evaluation (needed before Reflex protections)
            self.news_hub.maybe_auto_refresh()
            news_snap = self.news_hub.evaluate()
            self._last_news = news_snap
            if news_snap.blackout_currencies:
                titles = ", ".join(ev["title"] for ev in news_snap.active_events[:2])
                self.notifier.dispatch(
                    alert_key=f"news_blackout:{','.join(news_snap.blackout_currencies)}",
                    title=f"News Blackout Active: {', '.join(news_snap.blackout_currencies)}",
                    message=f"Entries blocked for {', '.join(news_snap.blackout_currencies)} ({titles})",
                    severity=AlertSeverity.WARNING,
                )

            # 5A. Autopilot Cadence 1 (Reflex): Closed-trade auto-ingest, naked SL auto-attach,
            #     pre-news exit, and Prop-Firm compliance enforcement
            run_live_autonomy = advance_sim or (self.sim_venue is None)
            self._last_prop_compliance = self.autopilot.run_reflex(
                account=account,
                positions=positions,
                health=health,
                news_snap=news_snap,
                execute_protections=run_live_autonomy,
            )
            # Refresh positions & account after any reflex actions
            account = self.primary_venue.get_account_state()
            positions = self._all_open_positions()
            self._last_account = account

            # 5. Reconcile positions, heartbeats, and config ACKs
            heartbeats = self.store.list_heartbeats()
            active_alerts = self.reconciler.reconcile(
                system_mode=self.kill_switch.mode,
                account=account,
                positions=positions,
                bots=self.bots,
                heartbeats=heartbeats,
                current_config_version=self._config_version,
                policy=self.policy,
            )
            self.store.sync_reconciliation_alerts(active_alerts)
            for alert in active_alerts:
                if alert.severity is AlertSeverity.CRITICAL:
                    self.notifier.dispatch(
                        alert_key=f"recon:{alert.alert_id}",
                        title=f"Safety Alert: {alert.code}",
                        message=alert.message,
                        severity=AlertSeverity.CRITICAL,
                    )

            # 5C. 24/7 Watchdog health probes & bounded self-healing
            def _recover(issues: list[str]) -> str:
                actions: list[str] = []
                if "bridge_missing" in issues:
                    self._publish_control_packet(force=True)
                    actions.append("republished atomic control packet")
                if "venue_disconnected" in issues:
                    recheck = self.primary_venue.get_account_state()
                    if recheck.connected:
                        actions.append("venue reconnected on probe (MT5 restart skipped)")
                    else:
                        if isinstance(self.primary_venue, MT5VenueAdapter):
                            self.primary_venue.shutdown()
                        heal_res = self.mt5_healer.heal(reason="venue_disconnected")
                        actions.append(f"probed venue reconnect ({heal_res.action})")
                if "naked_positions" in issues:
                    self.autopilot.run_reflex(
                        account=account,
                        positions=self._all_open_positions(),
                        health=health,
                        news_snap=news_snap,
                        execute_protections=True,
                    )
                    actions.append("triggered reflex naked-SL auto-protection")
                if any(i.startswith("stale_bots:") for i in issues):
                    self._publish_control_packet(force=True)
                    actions.append("forced control sync ping to bots")
                return "; ".join(actions) if actions else "diagnostic check"

            wd_snap = self.watchdog.check(
                system_mode=self.kill_switch.mode,
                account=account,
                active_alerts=active_alerts,
                control_file_path=self.bus.control_cfg_path,
                recovery_callback=_recover,
            )
            self._last_watchdog = wd_snap
            if wd_snap.state_changed:
                sev = (
                    AlertSeverity.CRITICAL
                    if wd_snap.state is WatchdogState.FAIL_SAFE
                    else (
                        AlertSeverity.WARNING
                        if wd_snap.state is WatchdogState.DEGRADED
                        else AlertSeverity.INFO
                    )
                )
                self.store.append_audit(
                    category="SYSTEM",
                    severity=sev,
                    actor="watchdog",
                    summary=f"Watchdog {wd_snap.previous_state.value} -> {wd_snap.state.value}: {wd_snap.fail_safe_reason or 'all probes healthy'}",
                    payload=wd_snap.to_dict(),
                )
                self.notifier.dispatch(
                    alert_key=f"watchdog_state:{wd_snap.state.value}",
                    title=f"Watchdog -> {wd_snap.state.value}",
                    message=wd_snap.fail_safe_reason or "All system health probes restored.",
                    severity=sev,
                    bypass_cooldown=True,
                )

            # Evaluate FAIL_SAFE hard-failure auto-pause even if Watchdog was already in FAIL_SAFE from stale_bots
            if (
                wd_snap.state is WatchdogState.FAIL_SAFE
                and self.watchdog.config.auto_pause_on_fail_safe
                and self.kill_switch.mode is SystemMode.RUNNING
            ):
                # On live connected MT5, do not kill trading solely for missing EA heartbeats
                # (e.g., weekend/closed market or EA not yet reloaded); hard failures still auto-pause.
                hard_failed = [
                    p
                    for p in wd_snap.probes
                    if (not p.ok) and p.name != "bot_heartbeats"
                ]
                if hard_failed or self.sim_venue is not None:
                    self.kill_switch.pause_all(
                        reason=f"Watchdog FAIL_SAFE auto-pause: {wd_snap.fail_safe_reason}",
                        actor="watchdog",
                    )

            # Auto-resume from transient WATCHDOG_FAIL_SAFE pause once probes stay clean & MT5 is healthy
            if (
                wd_snap.ready_for_auto_resume
                and account.connected
                and account.equity > 0.0
                and not health.hard_breach
                and self.kill_switch.can_auto_resume(watchdog_clean=True)
            ):
                self.kill_switch.resume(
                    reason=(
                        f"Watchdog auto-resumed RUNNING after {wd_snap.clean_probes_streak} "
                        f"consecutive clean probes (MT5 equity ${account.equity:,.2f})"
                    ),
                    actor="watchdog",
                )

            # 5D. Phase 3/Epic B Multi-Timeframe Regime + FreqAI DI & Bandit + Drift Evaluation
            if advance_sim or self.sim_venue is None:
                active_syms: set[str] = {"EURUSD", "GBPUSD", "USDJPY", "USDCAD", "XAUUSD", "NAS100"}
                for b_cfg in self.bots.values():
                    if b_cfg.enabled:
                        for s, on in b_cfg.symbols.items():
                            if on:
                                active_syms.add(s)
                use_ohlcv = (self._tick_counter == 1) or (self._tick_counter % 20 == 0)
                for sym in sorted(active_syms):
                    bid, ask = self.primary_venue.get_quote(sym)
                    spec = self.registry.get(sym)
                    spread_pips = (
                        max(0.0, (ask - bid) / max(spec.pip_size, 1e-12))
                        if (bid > 0 and ask > 0)
                        else 1.0
                    )
                    if use_ohlcv:
                        bars = self.primary_venue.get_ohlcv_bars(sym, timeframe="H1", count=60)
                        if bars:
                            self.regime_detector.ingest_ohlcv_bars(
                                sym, bars, spread_pips=spread_pips
                            )
                            continue
                    # Only append synthetic per-tick quote bars in Sandbox (never corrupt live H1 OHLCV bars!)
                    if self.sim_venue is not None and bid > 0 and ask > 0:
                        self.regime_detector.ingest_quote(sym, bid=bid, ask=ask)
            self._evaluate_intelligence_unlocked()

            # 5E. Autopilot Cadences 2-4 (Tactical, Daily Rollover, Weekend Evolution) & Autonomous Sandbox Proposals
            now_mono = time.monotonic()
            if run_live_autonomy:
                self.autopilot.run_tactical(wd_snap=wd_snap, now_mono=now_mono)
                self.autopilot.maybe_run_daily_rollover()
                self.autopilot.maybe_run_weekend_evolution()
                if hasattr(self, "terminal"):
                    self.market_hub.sync_from_primary_venue()
                    fired = self.terminal.evaluate_alerts()
                    if fired:
                        self.store.set_kv("terminal_state", self.terminal.export_state())
                        self.store.set_kv("exception_inbox", self.exception_router.export_state())
                for prop in auto_proposals:
                    self.submit_order_intent(prop, execute_on_approve=True)

            # 6. Publish updated outbound ControlPacket if anything changed
            self._publish_control_packet(force=False)

            # 7. Record periodic equity snapshot (throttled to >= 2s in live loop, always on first tick)
            if self._tick_counter == 1 or (now_mono - self._last_snapshot_ts) >= 2.0:
                self.store.record_equity_snapshot(
                    account,
                    throttle_multiplier=health.throttle.multiplier,
                    open_positions=len(positions),
                    total_open_risk_pct=health.exposure.total_open_risk_pct,
                )
                self._last_snapshot_ts = now_mono

            self._broadcast_state()
            return health

    # ------------------------------------------------------------------ Order Risk Gate & Execution
    def submit_order_intent(
        self,
        intent: OrderIntent,
        *,
        execute_on_approve: bool = True,
    ) -> tuple[RiskVerdict, ExecutionReport | None]:
        """Synchronously evaluate an OrderIntent through the Risk Governor and optionally execute."""
        with self._lock:
            account = self.primary_venue.get_account_state()
            positions = self._all_open_positions()
            fx_rates = self.primary_venue.get_fx_rates()
            bot_cfg = self.bots.get(intent.bot_id)

            news_snap = self.news_hub.evaluate()
            self._last_news = news_snap
            self._evaluate_intelligence_unlocked()
            routing = self._last_routing.get(intent.bot_id)
            drift = self._last_drifts.get(intent.bot_id)
            reg_mult = routing.regime_multiplier if routing is not None else 1.0
            drift_mult = drift.allocation_multiplier if drift is not None else 1.0
            is_shadow = drift.shadow_mode if drift is not None else False
            intel_mult = 0.0 if is_shadow else min(reg_mult, drift_mult)
            venue_target = self.venues.get(intent.venue, self.primary_venue)
            stage_mult = self.autopilot.effective_stage_multiplier(intent.bot_id, venue_target)
            verdict = self.governor.evaluate_order(
                intent,
                system_mode=self.kill_switch.mode,
                account=account,
                positions=positions,
                bot_config=bot_cfg,
                fx_rates=fx_rates,
                news_blackout_currencies=news_snap.blackout_currencies,
                shadow_demoted=is_shadow,
                intelligence_multiplier=intel_mult,
                stage_multiplier=stage_mult,
                cautious_ramp=self.autopilot.cautious_ramp,
                prop_compliance=self._last_prop_compliance,
                prop_consistency_paused=self.autopilot.prop_consistency_paused,
            )
            self.store.save_risk_verdict(verdict)

            if verdict.trip_system_halt and self.kill_switch.mode is SystemMode.RUNNING:
                h_reason = (
                    HaltReason.MAX_DRAWDOWN
                    if "DRAWDOWN" in verdict.summary.upper()
                    else (
                        HaltReason.WEEKLY_LOSS
                        if "WEEKLY" in verdict.summary.upper()
                        else HaltReason.DAILY_LOSS
                    )
                )
                self.kill_switch.halt_risk(
                    reason=verdict.summary, actor="risk_governor", halt_reason=h_reason
                )

            if not verdict.allowed:
                failed_code = (
                    verdict.failed_rules[0].rule_id if verdict.failed_rules else "RISK_REJECTED"
                )
                self.store.save_scanner_decision(
                    ScannerDecision(
                        event_id=f"gov_{verdict.verdict_id}",
                        bot_id=intent.bot_id,
                        canonical_symbol=verdict.canonical_symbol,
                        engine=intent.engine_name or "governor",
                        action=ScannerAction.BLOCKED_BY_GOVERNOR,
                        reason_code=failed_code,
                        detail=verdict.summary,
                        direction=intent.direction.value,
                        confidence_grade=intent.confidence_grade,
                    )
                )
                self.store.append_audit(
                    category="RISK",
                    severity=AlertSeverity.WARNING,
                    actor="risk_governor",
                    summary=f"REJECTED {intent.bot_id} {intent.direction.value} {verdict.canonical_symbol}: {verdict.summary}",
                    payload=verdict.to_dict(),
                )
                self._broadcast_state()
                return verdict, None

            # Record submission timestamp for rate limiter
            self.governor.record_order_submission()
            exec_report: ExecutionReport | None = None
            if execute_on_approve:
                venue = self.venues.get(intent.venue, self.primary_venue)
                exec_report = venue.execute_market_order(intent, verdict.approved_quantity)
                # Annotate newly filled position with active regime for auto-journaling & MAE/MFE
                if exec_report.ok and exec_report.position_id:
                    sym_state = self.regime_detector.get_symbol_states().get(
                        verdict.canonical_symbol
                    )
                    reg_label = (
                        sym_state.regime.value
                        if sym_state is not None
                        else self._last_portfolio_regime.value
                    )
                    di_val = sym_state.dissimilarity_index if sym_state is not None else 0.0
                    for pos in venue.list_positions():
                        if pos.position_id == exec_report.position_id:
                            pos.regime_at_entry = reg_label
                            pos.di_at_entry = di_val
                            break
                self.store.save_scanner_decision(
                    ScannerDecision(
                        event_id=f"exe_{verdict.verdict_id}",
                        bot_id=intent.bot_id,
                        canonical_symbol=verdict.canonical_symbol,
                        engine=intent.engine_name or "execution",
                        action=ScannerAction.EXECUTED if exec_report.ok else ScannerAction.ERROR,
                        reason_code="FILLED" if exec_report.ok else "EXEC_FAILED",
                        detail=f"{verdict.summary} | {exec_report.message}",
                        direction=intent.direction.value,
                        confidence_grade=intent.confidence_grade,
                    )
                )
                self.store.append_audit(
                    category="EXECUTION",
                    severity=AlertSeverity.INFO if exec_report.ok else AlertSeverity.CRITICAL,
                    actor=intent.bot_id,
                    summary=f"{exec_report.message} ({verdict.summary})",
                    payload={"verdict": verdict.to_dict(), "execution": exec_report.to_dict()},
                )
                self.notifier.dispatch(
                    alert_key=f"exec:{verdict.verdict_id}",
                    title=f"{'Trade Filled' if exec_report.ok else 'Execution Failed'}: {verdict.canonical_symbol}",
                    message=f"{intent.bot_id} {intent.direction.value} {verdict.approved_quantity} {verdict.canonical_symbol} — {exec_report.message}",
                    severity=AlertSeverity.INFO if exec_report.ok else AlertSeverity.CRITICAL,
                    bypass_cooldown=True,
                )
            self.step(advance_sim=False)
            return verdict, exec_report

    # ------------------------------------------------------------------ Operator Controls
    def update_bot_config(
        self,
        bot_id: str,
        patch: dict[str, Any],
        *,
        actor: str = "operator",
    ) -> BotControlConfig:
        with self._lock:
            if bot_id not in self.bots:
                raise KeyError(f"Unknown bot_id '{bot_id}'")
            cfg = self.bots[bot_id]
            if "enabled" in patch and patch["enabled"] is not None:
                cfg.enabled = bool(patch["enabled"])
                # On live MT5, explicitly enabling a bot ensures it isn't silently zeroed by SHADOW stage
                if cfg.enabled and self.sim_venue is None:
                    cur_stage = self.promotion_stages.get(bot_id, PromotionStage.FULL_LIVE)
                    if cur_stage in (PromotionStage.RESEARCH, PromotionStage.BACKTEST, PromotionStage.SHADOW):
                        self.promotion_stages[bot_id] = PromotionStage.FULL_LIVE
                        self.store.set_kv(
                            "promotion_stages",
                            {k: v.value for k, v in self.promotion_stages.items()},
                        )
                    # Also clear any drift shadow lock when operator explicitly re-enables a bot
                    outcomes_cnt = len(self.store.list_trade_outcomes(bot_id=bot_id, limit=2000))
                    self.drift_monitor.promote_to_live(bot_id, current_total_trades=outcomes_cnt)
                    self.store.set_kv("drift_state", self.drift_monitor.export_state())
            if "base_risk_pct" in patch and patch["base_risk_pct"] is not None:
                val = float(patch["base_risk_pct"])
                if not (0.05 <= val <= 5.0):
                    raise ValueError("base_risk_pct must be between 0.05 and 5.0")
                cfg.base_risk_pct = val
            if "max_open_positions" in patch and patch["max_open_positions"] is not None:
                val_int = int(patch["max_open_positions"])
                if not (1 <= val_int <= 20):
                    raise ValueError("max_open_positions must be between 1 and 20")
                cfg.max_open_positions = val_int
            if "max_daily_trades" in patch and patch["max_daily_trades"] is not None:
                cfg.max_daily_trades = max(1, min(100, int(patch["max_daily_trades"])))
            if "symbols" in patch and isinstance(patch["symbols"], dict):
                for sym, on in patch["symbols"].items():
                    cfg.symbols[str(sym).upper()] = bool(on)
            if "engines" in patch and isinstance(patch["engines"], dict):
                for eng, on in patch["engines"].items():
                    cfg.engines[str(eng)] = bool(on)
            if "session_window_utc" in patch and patch["session_window_utc"] is not None:
                cfg.session_window_utc = str(patch["session_window_utc"]).strip()
            if "notes" in patch and patch["notes"] is not None:
                cfg.notes = str(patch["notes"]).strip()

            self._config_version += 1
            self._persist_control_state()
            self._publish_control_packet(force=True)
            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.INFO,
                actor=actor,
                summary=f"Updated bot '{bot_id}' config -> v{self._config_version}",
                payload={"bot_id": bot_id, "patch": patch, "config_version": self._config_version},
            )
            self.step(advance_sim=False)
            return cfg

    def update_risk_policy(
        self,
        patch: dict[str, Any],
        *,
        actor: str = "operator",
    ) -> RiskPolicyConfig:
        with self._lock:
            merged = self.policy.to_dict()
            for key, value in patch.items():
                if value is not None and key in merged:
                    merged[key] = value
            self.policy = RiskPolicyConfig.from_dict(merged)
            self.governor.policy = self.policy
            self._config_version += 1
            self._persist_control_state()
            self._publish_control_packet(force=True)
            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.WARNING,
                actor=actor,
                summary=f"Updated Portfolio Risk Policy -> v{self._config_version}",
                payload={"patch": patch, "config_version": self._config_version},
            )
            self.step(advance_sim=False)
            return self.policy

    def pause_all(
        self, *, reason: str = "Paused from Control Center", actor: str = "operator"
    ) -> SystemMode:
        with self._lock:
            mode = self.kill_switch.pause_all(reason=reason, actor=actor)
            self.step(advance_sim=False)
            return mode

    def resume_all(
        self, *, reason: str = "Resumed from Control Center", actor: str = "operator"
    ) -> SystemMode:
        with self._lock:
            self.watchdog.reset_budget()
            if self.autopilot.cautious_ramp < 1.0:
                self.autopilot.cautious_ramp = 1.0
                self.store.set_kv("autopilot_cautious_ramp", 1.0)
            mode = self.kill_switch.resume(reason=reason, actor=actor)
            self.step(advance_sim=False)
            return mode

    def emergency_flatten(
        self,
        *,
        reason: str = "Manual Emergency Flatten triggered",
        triggered_by: str = "operator",
    ) -> FlattenReport:
        with self._lock:
            report = self.kill_switch.emergency_flatten(
                self.venues,
                reason=reason,
                triggered_by=triggered_by,
            )
            self.step(advance_sim=False)
            return report

    def close_position(
        self,
        position_id: str,
        *,
        percent: float = 100.0,
        actor: str = "operator",
    ) -> ExecutionReport:
        with self._lock:
            for venue in self.venues.values():
                if any(p.position_id == position_id for p in venue.list_positions()):
                    rep = venue.close_position(
                        position_id, percent=percent, reason=f"operator:{actor}"
                    )
                    self.store.append_audit(
                        category="EXECUTION",
                        severity=AlertSeverity.INFO if rep.ok else AlertSeverity.WARNING,
                        actor=actor,
                        summary=f"Close position {position_id} ({percent:.0f}%): {rep.message}",
                        payload=rep.to_dict(),
                    )
                    self.step(advance_sim=False)
                    return rep
            return ExecutionReport(
                ok=False,
                client_order_id=f"close_{position_id}",
                venue=self.primary_venue.venue_id,
                position_id=position_id,
                message=f"Position {position_id} not found on any venue",
            )

    # ------------------------------------------------------------------ Sandbox Stress Scenarios
    def run_stress_scenario(self, scenario: str) -> dict[str, Any]:
        """Run realistic Phase 1 safety drills (strictly restricted to SANDBOX mode)."""
        with self._lock:
            if self.sim_venue is None or self.sim_fleet is None:
                return {"ok": False, "error": "Stress scenarios are only available in SANDBOX mode"}

            name = scenario.strip().lower()
            if name == "open_forex_trade":
                intent = self.sim_fleet.build_sample_proposal(
                    bot_id="forex_core",
                    canonical_symbol="EURUSD",
                    direction=Direction.BUY,
                    risk_pct=self.bots["forex_core"].base_risk_pct,
                )
                verdict, rep = self.submit_order_intent(intent)
                return {
                    "ok": verdict.allowed,
                    "scenario": name,
                    "verdict": verdict.to_dict(),
                    "execution": rep.to_dict() if rep else None,
                }

            if name == "correlated_usd_stack":
                # Attempt 3 simultaneous Short-USD trades across 2 separate bots (EURUSD, GBPUSD, XAUUSD)
                results: list[dict[str, Any]] = []
                plan = [
                    ("forex_core", "EURUSD", Direction.BUY, 0.50),
                    ("forex_scalper", "GBPUSD", Direction.BUY, 0.50),
                    ("forex_core", "XAUUSD", Direction.BUY, 0.50),
                ]
                for bot_id, sym, direction, risk_pct in plan:
                    intent = self.sim_fleet.build_sample_proposal(
                        bot_id=bot_id,
                        canonical_symbol=sym,
                        direction=direction,
                        risk_pct=risk_pct,
                        stop_pips=35.0 if sym != "XAUUSD" else 800.0,
                    )
                    verdict, rep = self.submit_order_intent(intent)
                    results.append(
                        {
                            "bot_id": bot_id,
                            "symbol": sym,
                            "action": verdict.action.value,
                            "summary": verdict.summary,
                            "filled": bool(rep and rep.ok),
                        }
                    )
                return {"ok": True, "scenario": name, "results": results}

            if name == "drawdown_throttle_test":
                # Inject a 3.2% drawdown loss -> throttler steps down to 0.75x CAUTION
                acct = self.sim_venue.get_account_state()
                loss = -(acct.peak_equity * 0.032)
                self.sim_venue.inject_realized_pnl(loss)
                # Ensure daily loss stays below daily cap if testing throttle cleanly by only injecting once
                health = self.step(advance_sim=False)
                return {
                    "ok": True,
                    "scenario": name,
                    "injected_usd": round(loss, 2),
                    "throttle": health.throttle.to_dict(),
                    "mode": self.kill_switch.mode.value,
                }

            if name == "daily_loss_circuit_breaker":
                acct = self.sim_venue.get_account_state()
                loss = -(acct.day_start_balance * (self.policy.max_daily_loss_pct + 0.3) / 100.0)
                self.sim_venue.inject_realized_pnl(loss)
                health = self.step(advance_sim=False)
                return {
                    "ok": True,
                    "scenario": name,
                    "injected_usd": round(loss, 2),
                    "mode": self.kill_switch.mode.value,
                    "breach_reasons": health.breach_reasons,
                }

            if name == "naked_position_test":
                pos = self.sim_venue.inject_naked_position(
                    canonical_symbol="USDJPY",
                    direction=Direction.BUY,
                    quantity=0.40,
                    bot_id="manual_unregistered",
                )
                self.step(advance_sim=False)
                return {"ok": True, "scenario": name, "position": pos.to_dict()}

            if name == "missing_sl_proposal":
                intent = self.sim_fleet.build_sample_proposal(
                    bot_id="forex_core",
                    canonical_symbol="USDCAD",
                    direction=Direction.SELL,
                    risk_pct=0.50,
                    missing_sl=True,
                )
                verdict, _ = self.submit_order_intent(intent)
                return {"ok": True, "scenario": name, "verdict": verdict.to_dict()}

            if name == "inject_red_news_now":
                now_utc = datetime.now(UTC)
                ev = NewsEvent(
                    event_id=f"drill_cpi_{uuid.uuid4().hex[:6]}",
                    title="US CPI m/m (Drill Imminent)",
                    currency="USD",
                    impact="HIGH",
                    scheduled_utc=(now_utc + timedelta(minutes=8))
                    .isoformat()
                    .replace("+00:00", "Z"),
                    source="sandbox",
                    forecast="0.4%",
                    previous="0.3%",
                    notes="Injected 8m out -> triggers BOTH Entry Blackout (30m) and Pre-News Exit (15m)",
                )
                self.add_news_event(ev)
                intent = self.sim_fleet.build_sample_proposal(
                    bot_id="forex_core",
                    canonical_symbol="EURUSD",
                    direction=Direction.BUY,
                    risk_pct=0.50,
                )
                verdict, _ = self.submit_order_intent(intent)
                return {
                    "ok": True,
                    "scenario": name,
                    "event": ev.to_dict(now_utc=now_utc),
                    "verdict": verdict.to_dict(),
                }

            if name == "freeze_bot_heartbeat":
                self.sim_fleet.set_bot_frozen("forex_core", True)
                stale_ts = (
                    (datetime.now(UTC) - timedelta(seconds=95)).isoformat().replace("+00:00", "Z")
                )
                self.bus.write_heartbeat(
                    BotHeartbeat(
                        bot_id="forex_core",
                        version="v3.02-sim",
                        asset_class=self.bots["forex_core"].asset_class,
                        status="ACTIVE",
                        broker_connected=True,
                        algo_trading_enabled=True,
                        ack_config_version=self._config_version,
                        last_message="Simulated freeze (heartbeat stalled 95s ago)",
                        timestamp=stale_ts,
                    )
                )
                self.step(advance_sim=False)
                return {
                    "ok": True,
                    "scenario": name,
                    "watchdog": self._last_watchdog.to_dict() if self._last_watchdog else {},
                }

            if name == "unfreeze_bots":
                self.sim_fleet.set_bot_frozen("forex_core", False)
                self.watchdog.reset_budget()
                self.step(advance_sim=False)
                return {
                    "ok": True,
                    "scenario": name,
                    "watchdog": self._last_watchdog.to_dict() if self._last_watchdog else {},
                }

            if name == "test_alert_dispatch":
                recs = self.send_test_alert("Manual Phase 2 alert pipeline verification.")
                return {"ok": True, "scenario": name, "records": [r.to_dict() for r in recs]}

            if name == "trigger_market_shock":
                # Push EURUSD and XAUUSD into HIGH_VOL_SHOCK -> scalper paused (0.00x), forex_core throttled
                for sym in ("EURUSD", "XAUUSD", "GBPUSD"):
                    bid, ask = self.sim_venue.get_quote(sym)
                    mid = (bid + ask) * 0.5 if bid > 0 else 1.085
                    self.regime_detector.seed_synthetic_history(
                        sym, anchor_price=mid, profile="shock"
                    )
                self.step(advance_sim=False)
                intent = self.sim_fleet.build_sample_proposal(
                    bot_id="forex_scalper",
                    canonical_symbol="EURUSD",
                    direction=Direction.BUY,
                    risk_pct=0.35,
                )
                verdict, _ = self.submit_order_intent(intent)
                return {
                    "ok": True,
                    "scenario": name,
                    "portfolio_regime": self._last_portfolio_regime.value,
                    "scalper_routing": self._last_routing["forex_scalper"].to_dict(),
                    "verdict": verdict.to_dict(),
                }

            if name == "simulate_alpha_decay":
                # Record a losing streak on forex_scalper -> CUSUM crosses demote threshold -> SHADOW_DEMOTED
                for _ in range(7):
                    self.record_trade_outcome(
                        TradeOutcome.create(
                            bot_id="forex_scalper",
                            canonical_symbol="EURUSD",
                            engine="sweep_engulf",
                            r_multiple=-1.0,
                            net_pnl_usd=-350.0,
                            slippage_pips=2.4,
                        ),
                        step_after=False,
                    )
                self.step(advance_sim=False)
                intent = self.sim_fleet.build_sample_proposal(
                    bot_id="forex_scalper",
                    canonical_symbol="GBPUSD",
                    direction=Direction.BUY,
                    risk_pct=0.35,
                )
                verdict, _ = self.submit_order_intent(intent)
                return {
                    "ok": True,
                    "scenario": name,
                    "drift": self._last_drifts["forex_scalper"].to_dict(),
                    "verdict": verdict.to_dict(),
                }

            if name == "generate_desk_briefing":
                brf = self.generate_desk_briefing(allow_llm_call=False)
                return {"ok": True, "scenario": name, "briefing": brf.to_dict()}

            if name == "reset_sandbox":
                self.sim_venue.reset_account(self.config.initial_sandbox_balance)
                self.throttler.reset(peak_equity=self.config.initial_sandbox_balance)
                self.bots = default_bot_fleet()
                self.policy = RiskPolicyConfig()
                self.governor.policy = self.policy
                if self.sim_fleet is not None:
                    self.sim_fleet.set_bot_frozen("forex_core", False)
                for ev in list(self.news_hub.list_custom_events()):
                    if ev.event_id.startswith("drill_"):
                        self.news_hub.remove_event(ev.event_id)
                self.store.set_kv(
                    "custom_news_events", [e.to_dict() for e in self.news_hub.list_custom_events()]
                )
                self.store.clear_trade_outcomes()
                self.drift_monitor.reset_all()
                self.store.set_kv("drift_state", self.drift_monitor.export_state())
                self._seed_sandbox_intelligence(force_outcomes=True)
                self.watchdog.reset_budget()
                self.notifier.clear_dedup_cache()
                self.kill_switch.resume(reason="Sandbox reset to clean baseline", actor="operator")
                self._config_version += 1
                self._persist_control_state()
                self._publish_control_packet(force=True)
                self.step(advance_sim=False)
                return {
                    "ok": True,
                    "scenario": name,
                    "balance": self.config.initial_sandbox_balance,
                }

            return {"ok": False, "error": f"Unknown stress scenario '{scenario}'"}

    # ------------------------------------------------------------------ Phase 2 Operations API
    def update_ops_config(
        self, patch: dict[str, Any], *, actor: str = "operator"
    ) -> dict[str, Any]:
        with self._lock:
            if isinstance(patch.get("news"), dict):
                merged_n = self.news_hub.config.to_dict()
                for k, v in patch["news"].items():
                    if v is not None and k in merged_n:
                        merged_n[k] = v
                self.news_hub.config = NewsConfig.from_dict(merged_n)
                self.store.set_kv("news_config", self.news_hub.config.to_dict())

            if isinstance(patch.get("watchdog"), dict):
                merged_w = self.watchdog.config.to_dict()
                for k, v in patch["watchdog"].items():
                    if v is not None and k in merged_w:
                        merged_w[k] = v
                self.watchdog.config = WatchdogConfig.from_dict(merged_w)
                self.store.set_kv("watchdog_config", self.watchdog.config.to_dict())

            if isinstance(patch.get("notifications"), dict):
                merged_c = self.notifier.config.to_storage_dict()
                for k, v in patch["notifications"].items():
                    if v is not None and k in merged_c:
                        merged_c[k] = v
                self.notifier.config = NotificationConfig.from_env_and_dict(merged_c)
                self.telegram_gateway.config = self.notifier.config
                self.store.set_kv("notification_config", self.notifier.config.to_storage_dict())
                if self.notifier.config.telegram_polling_enabled:
                    self.telegram_gateway.start_polling()
                else:
                    self.telegram_gateway.stop()

            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.INFO,
                actor=actor,
                summary="Updated Phase 2 Autonomous Operations configuration",
                payload={"sections": sorted(patch.keys())},
            )
            self.step(advance_sim=False)
            return {
                "news_config": self.news_hub.config.to_dict(),
                "watchdog_config": self.watchdog.config.to_dict(),
                "notifications_config": self.notifier.config.to_masked_dict(),
            }

    def add_news_event(self, event: NewsEvent) -> NewsEvent:
        with self._lock:
            saved = self.news_hub.add_event(event)
            self.store.set_kv(
                "custom_news_events", [e.to_dict() for e in self.news_hub.list_custom_events()]
            )
            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.INFO,
                actor="operator",
                summary=f"Added macro event [{saved.impact}] {saved.currency} {saved.title} @ {saved.scheduled_utc}",
                payload=saved.to_dict(),
            )
            self.step(advance_sim=False)
            return saved

    def remove_news_event(self, event_id: str) -> bool:
        with self._lock:
            removed = self.news_hub.remove_event(event_id)
            if removed:
                self.store.set_kv(
                    "custom_news_events", [e.to_dict() for e in self.news_hub.list_custom_events()]
                )
                self.step(advance_sim=False)
            return removed

    def refresh_news_calendar(self) -> tuple[bool, str]:
        ok, msg = self.news_hub.refresh_remote()
        self.step(advance_sim=False)
        return ok, msg

    def reset_watchdog(self, *, actor: str = "operator") -> WatchdogSnapshot:
        with self._lock:
            self.watchdog.reset_budget()
            self.store.append_audit(
                category="SYSTEM",
                severity=AlertSeverity.INFO,
                actor=actor,
                summary="Watchdog recovery budget reset by operator",
            )
            self.step(advance_sim=False)
            assert self._last_watchdog is not None
            return self._last_watchdog

    def send_test_alert(
        self, message: str = "Test alert from Jervis OS"
    ) -> list[NotificationRecord]:
        return self.notifier.dispatch(
            alert_key=f"manual_test:{uuid.uuid4().hex[:8]}",
            title="Operations Channel Test",
            message=message,
            severity=AlertSeverity.INFO,
            bypass_cooldown=True,
        )

    def handle_remote_command(
        self,
        text: str,
        *,
        chat_id: str = TelegramCommandGateway.LOCAL_SIMULATOR_CHAT_ID,
        allow_local_ui: bool = True,
    ) -> CommandResponse:
        res = self.telegram_gateway.handle_command(
            text, chat_id=chat_id, allow_local_ui=allow_local_ui
        )
        self._broadcast_state()
        return res

    # ------------------------------------------------------------------ Phase 3 Intelligence API
    def _seed_sandbox_intelligence(self, *, force_outcomes: bool = False) -> None:
        if self.sim_venue is None:
            return
        for idx, sym in enumerate(("EURUSD", "GBPUSD", "USDJPY", "USDCAD", "XAUUSD", "NAS100")):
            bid, ask = self.sim_venue.get_quote(sym)
            mid = (bid + ask) * 0.5 if bid > 0 else 1.0
            self.regime_detector.seed_synthetic_history(
                sym, anchor_price=mid, profile="trending", seed=10 + idx
            )
        if force_outcomes or not self.store.list_trade_outcomes(limit=5):
            # Seed clean positive-expectancy baseline history for the 3 active sandbox bots
            sample_rs = [1.8, -0.8, 2.2, 1.1, -1.0, 2.0, 0.9, 1.5]
            for bot_id, sym, eng in (
                ("forex_core", "EURUSD", "h1_donchian"),
                ("forex_scalper", "GBPUSD", "sweep_engulf"),
                ("nasdaq_core", "NAS100", "crabel"),
            ):
                for r in sample_rs:
                    self.store.save_trade_outcome(
                        TradeOutcome.create(
                            bot_id=bot_id,
                            canonical_symbol=sym,
                            engine=eng,
                            r_multiple=r,
                            net_pnl_usd=round(r * 500.0, 2),
                            slippage_pips=0.4,
                        ).to_dict()
                    )

    def _evaluate_intelligence_unlocked(self) -> None:
        self._last_routing = self.regime_detector.route_bots(self.bots)
        self._last_portfolio_regime = self.regime_detector.portfolio_dominant_regime()

        drifts: dict[str, BotDriftReport] = {}
        for bot_id in self.bots:
            raw_rows = self.store.list_trade_outcomes(bot_id=bot_id, limit=250)
            outcomes = [
                TradeOutcome(
                    outcome_id=str(r["outcome_id"]),
                    bot_id=str(r["bot_id"]),
                    canonical_symbol=str(r["canonical_symbol"]),
                    engine=str(r["engine"]),
                    r_multiple=float(r["r_multiple"]),
                    net_pnl_usd=float(r["net_pnl_usd"]),
                    slippage_pips=float(r["slippage_pips"]),
                    is_shadow=bool(r["is_shadow"]),
                    closed_at=str(r["closed_at"]),
                )
                for r in raw_rows
            ]
            rep = self.drift_monitor.evaluate_bot(bot_id, outcomes)
            drifts[bot_id] = rep

            prev_status = self._last_drift_statuses.get(bot_id)
            if prev_status is not None and rep.status is not prev_status:
                if rep.status in (DriftStatus.DECAYING, DriftStatus.SHADOW_DEMOTED):
                    sev = (
                        AlertSeverity.CRITICAL
                        if rep.status is DriftStatus.SHADOW_DEMOTED
                        else AlertSeverity.WARNING
                    )
                    self.store.append_audit(
                        category="RISK",
                        severity=sev,
                        actor="drift_monitor",
                        summary=f"Strategy Drift {bot_id}: {prev_status.value} -> {rep.status.value} ({rep.reason})",
                        payload=rep.to_dict(),
                    )
                    self.notifier.dispatch(
                        alert_key=f"drift:{bot_id}:{rep.status.value}",
                        title=f"Strategy Drift: {bot_id} -> {rep.status.value}",
                        message=rep.reason,
                        severity=sev,
                        bypass_cooldown=True,
                    )
            self._last_drift_statuses[bot_id] = rep.status
        self._last_drifts = drifts

        # Epic B: Non-stationary Discounted Contextual Bandit multipliers
        contexts = {
            bid: (
                self._last_routing[bid].dominant_regime.value
                if bid in self._last_routing
                else "UNKNOWN",
                self._last_routing[bid].dissimilarity_index if bid in self._last_routing else 0.0,
            )
            for bid in self.bots
        }
        # Always use deterministic posterior mean in the 1.5s polling loop so live MT5 never jitters
        # risk or rewrites jervis_os_control.cfg 57,600x/day!
        self._last_bandit_multipliers = self.bandit.compute_multipliers(
            contexts, deterministic=True
        )

    def _on_closed_trade_learn(self, trade: Any) -> None:
        """Online closed-loop learning callback executed on every closed trade."""
        bot_id = str(trade.bot_id)
        if bot_id not in self.bots:
            return
        if trade.is_shadow:
            evs = self.evolution.record_shadow_trade(bot_id, r_multiple=float(trade.r_multiple))
            for ev in evs:
                self.autopilot._record_action(
                    cadence="TACTICAL",
                    action_type=ev.event_type,
                    subject=bot_id,
                    detail=ev.detail,
                    tier="T2",
                )
            # Auto-rehabilitate CUSUM-demoted bot once shadow edge recovers
            drift = self._last_drifts.get(bot_id)
            if (
                self.autopilot.config.auto_rehabilitate_shadow
                and drift is not None
                and drift.shadow_mode
                and drift.manual_override != "SHADOW"
            ):
                ready, msg = self.evolution.is_shadow_rehab_ready(bot_id)
                if ready:
                    total_now = len(self.store.list_trade_outcomes(bot_id=bot_id, limit=2000))
                    self.drift_monitor.promote_to_live(bot_id, current_total_trades=total_now)
                    self.store.set_kv("drift_state", self.drift_monitor.export_state())
                    self.promotion_stages[bot_id] = PromotionStage.MICRO_LIVE
                    self.store.set_kv(
                        "promotion_stages",
                        {k: v.value for k, v in self.promotion_stages.items()},
                    )
                    self.evolution.clear_rehab_window(bot_id)
                    self.autopilot._record_action(
                        cadence="TACTICAL",
                        action_type="AUTO_REHAB_SHADOW",
                        subject=bot_id,
                        detail=f"Auto-rehabilitated {bot_id} from SHADOW -> MICRO_LIVE: {msg}",
                        tier="T2",
                    )
        else:
            # Update Contextual Bandit posterior from live closed trade
            self.bandit.record_outcome(
                bot_id=bot_id,
                regime=str(trade.regime_at_entry),
                dissimilarity_index=float(trade.di_at_entry),
                r_multiple=float(trade.r_multiple),
                slippage_pips=float(trade.slippage_pips),
            )
            self.store.set_kv("bandit_state", self.bandit.export_state())

            # Track Champion/Canary live trades for promotion OR instant atomic rollback
            live_ev = self.evolution.record_live_trade(bot_id, r_multiple=float(trade.r_multiple))
            if live_ev is not None:
                self.autopilot._record_action(
                    cadence="TACTICAL",
                    action_type=live_ev.event_type,
                    subject=bot_id,
                    detail=live_ev.detail,
                    tier="T2",
                )
                if live_ev.event_type == "ROLLBACK" and hasattr(self, "memory"):
                    self.memory.record(
                        MemoryEpisode(
                            episode_id=f"rb_{live_ev.event_id}",
                            kind="ROLLBACK_POSTMORTEM",
                            bot_id=bot_id,
                            canonical_symbol="PORTFOLIO",
                            regime=self._last_portfolio_regime.value,
                            title=f"Live Rollback on {bot_id}",
                            content=live_ev.detail,
                            lesson=f"Blacklisted failed challenger genome on {bot_id}: {live_ev.detail}",
                            tags=["ROLLBACK", "POSTMORTEM", bot_id],
                            importance=0.95,
                        )
                    )
                    self.memory.export_memory_md()
        self.store.set_kv("evolution_state", self.evolution.export_state())

    def _on_autopilot_exception(self, tier: str, code: str, subject: str, detail: str) -> None:
        self.exception_router.route(
            tier=tier,
            code=code,
            subject=subject,
            title=code.replace("_", " ").title(),
            detail=detail,
        )
        self.store.set_kv("exception_inbox", self.exception_router.export_state())

    def _on_closed_trade_memory(self, trade: Any) -> None:
        lesson = self.autopilot._build_auto_lesson(trade)
        self.memory.record_trade_episode(trade, lesson=lesson)

    def _on_daily_rollover_dream(self, prev_date: str) -> None:
        report = self.run_dream_consolidation(
            date_str=prev_date,
            allow_llm=self.autopilot.config.llm_dreaming_enrichment,
        )
        acct = self._last_account
        self.exception_router.dispatch_calm_daily_digest(
            date_str=prev_date,
            equity=acct.equity,
            daily_pnl=acct.daily_total_pnl,
            open_positions=len(self._all_open_positions()),
            dream_narrative=report.narrative,
        )

    def run_dream_consolidation(
        self,
        *,
        date_str: str | None = None,
        allow_llm: bool = False,
    ) -> DreamReport:
        with self._lock:
            target_date = date_str or datetime.now(UTC).strftime("%Y-%m-%d")
            trades = self.store.list_closed_trades(limit=500)
            actions = self.store.list_autopilot_actions(limit=150)
            rep = self.dreamer.consolidate_day(
                date_str=target_date,
                closed_trades=trades,
                autopilot_actions=actions,
                allow_llm_enrichment=allow_llm,
            )
            self.store.set_kv("last_dream_report", rep.to_dict())
            self._broadcast_state()
            return rep

    def search_memory(
        self,
        query: str = "",
        *,
        bot_id: str | None = None,
        kind: str | None = None,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        if query.strip():
            return self.memory.search(query, bot_id=bot_id, kind=kind, limit=limit)
        return self.memory.list_recent(bot_id=bot_id, kind=kind, limit=limit)

    def acknowledge_exception(self, exception_id: str) -> ExceptionItem | None:
        with self._lock:
            item = self.exception_router.acknowledge(exception_id)
            self.store.set_kv("exception_inbox", self.exception_router.export_state())
            self._broadcast_state()
            return item

    def resolve_exception(self, exception_id: str) -> ExceptionItem | None:
        with self._lock:
            item = self.exception_router.resolve(exception_id)
            self.store.set_kv("exception_inbox", self.exception_router.export_state())
            self._broadcast_state()
            return item

    def _run_weekend_evolution_hook(self) -> dict[str, Any]:
        """Run MAE/MFE + 5-Gate Gauntlet evolution across all registered bots."""
        outcomes: dict[str, Any] = {}
        for bot_id in self.bots:
            trades = self.store.list_closed_trades(bot_id=bot_id, limit=400)
            outcomes[bot_id] = self.evolution.run_weekend_evolution(bot_id, trades)
        self.store.set_kv("evolution_state", self.evolution.export_state())
        return outcomes

    def _compute_bot_intelligence_map(self) -> dict[str, tuple[float, str, bool]]:
        out: dict[str, tuple[float, str, bool]] = {}
        for bot_id, cfg in self.bots.items():
            routing = self._last_routing.get(bot_id)
            drift = self._last_drifts.get(bot_id)
            reg_mult = routing.regime_multiplier if routing is not None else 1.0
            drift_mult = drift.allocation_multiplier if drift is not None else 1.0
            drift_state = drift.status.value if drift is not None else "HEALTHY"
            shadow = drift.shadow_mode if drift is not None else False
            venue = self.venues.get(cfg.venue, self.primary_venue)
            stage_mult = (
                self.autopilot.effective_stage_multiplier(bot_id, venue)
                if hasattr(self, "autopilot")
                else 1.0
            )
            ramp = self.autopilot.cautious_ramp if hasattr(self, "autopilot") else 1.0
            bandit_mult = (
                self._last_bandit_multipliers.get(bot_id, 1.0)
                if hasattr(self, "_last_bandit_multipliers")
                else 1.0
            )
            canary_mult = (
                self.evolution.canary_multiplier(bot_id) if hasattr(self, "evolution") else 1.0
            )
            base_mult = min(reg_mult, drift_mult) * bandit_mult * canary_mult
            combined = (
                0.0
                if (shadow or stage_mult <= 0.0)
                else min(1.35, base_mult) * stage_mult * ramp
            )
            out[bot_id] = (combined, drift_state, shadow)
        return out

    def update_autopilot_config(
        self, patch: dict[str, Any], *, actor: str = "operator"
    ) -> AutopilotConfig:
        with self._lock:
            merged = {**self.autopilot.config.to_dict(), **patch}
            self.autopilot.config = AutopilotConfig.from_dict(merged)
            self.store.set_kv("autopilot_config", self.autopilot.config.to_dict())
            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.INFO,
                actor=actor,
                summary=f"Updated Autopilot configuration (enabled={self.autopilot.config.enabled})",
                payload=self.autopilot.config.to_dict(),
            )
            self._broadcast_state()
            return self.autopilot.config

    def record_trade_outcome(
        self, outcome: TradeOutcome, *, step_after: bool = True
    ) -> BotDriftReport:
        with self._lock:
            self.store.save_trade_outcome(outcome.to_dict())
            self._evaluate_intelligence_unlocked()
            if step_after:
                self.step(advance_sim=False)
            return self._last_drifts[outcome.bot_id]

    def demote_bot_to_shadow(
        self, bot_id: str, *, reason: str = "Operator shadow demotion", actor: str = "operator"
    ) -> BotDriftReport:
        with self._lock:
            if bot_id not in self.bots:
                raise KeyError(f"Unknown bot_id '{bot_id}'")
            self.drift_monitor.demote_to_shadow(bot_id, reason=reason)
            self.store.set_kv("drift_state", self.drift_monitor.export_state())
            self._config_version += 1
            self.store.set_kv("config_version", self._config_version)
            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.WARNING,
                actor=actor,
                summary=f"Bot '{bot_id}' demoted to SHADOW MODE: {reason}",
            )
            self.step(advance_sim=False)
            return self._last_drifts[bot_id]

    def promote_bot_from_shadow(self, bot_id: str, *, actor: str = "operator") -> BotDriftReport:
        with self._lock:
            if bot_id not in self.bots:
                raise KeyError(f"Unknown bot_id '{bot_id}'")
            total = len(self.store.list_trade_outcomes(bot_id=bot_id, limit=2000))
            self.drift_monitor.promote_to_live(bot_id, current_total_trades=total)
            self.store.set_kv("drift_state", self.drift_monitor.export_state())
            self._config_version += 1
            self.store.set_kv("config_version", self._config_version)
            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.INFO,
                actor=actor,
                summary=f"Bot '{bot_id}' promoted from SHADOW MODE back to LIVE (fresh CUSUM window)",
            )
            self.step(advance_sim=False)
            return self._last_drifts[bot_id]

    def generate_desk_briefing(self, *, allow_llm_call: bool = False) -> DeskBriefing:
        with self._lock:
            snapshot = self.get_dashboard_state()
            briefing = self.desk_analyst.generate_briefing(snapshot, allow_llm_call=allow_llm_call)
            self.store.save_desk_briefing(briefing.to_dict())
            self.store.append_audit(
                category="SYSTEM",
                severity=AlertSeverity.INFO,
                actor="desk_analyst",
                summary=f"Desk Briefing [{briefing.posture.value}]: {briefing.headline}",
                payload={"briefing_id": briefing.briefing_id, "provider": briefing.provider},
            )
            self._broadcast_state()
            return briefing

    def update_intelligence_config(
        self, patch: dict[str, Any], *, actor: str = "operator"
    ) -> dict[str, Any]:
        with self._lock:
            if isinstance(patch.get("regime"), dict):
                merged_r = self.regime_detector.config.to_dict()
                for k, v in patch["regime"].items():
                    if v is not None and k in merged_r:
                        merged_r[k] = v
                self.regime_detector.config = RegimeConfig.from_dict(merged_r)
                self.store.set_kv("regime_config", self.regime_detector.config.to_dict())
            if isinstance(patch.get("drift"), dict):
                merged_d = self.drift_monitor.config.to_dict()
                for k, v in patch["drift"].items():
                    if v is not None and k in merged_d:
                        merged_d[k] = v
                self.drift_monitor.config = DriftConfig.from_dict(merged_d)
                self.store.set_kv("drift_config", self.drift_monitor.config.to_dict())
            self._config_version += 1
            self.store.set_kv("config_version", self._config_version)
            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.INFO,
                actor=actor,
                summary="Updated Phase 3 Intelligence configuration",
                payload={"sections": sorted(patch.keys())},
            )
            self.step(advance_sim=False)
            return {
                "regime_config": self.regime_detector.config.to_dict(),
                "drift_config": self.drift_monitor.config.to_dict(),
            }

    # ------------------------------------------------------------------ Phase 4 Lab & Multi-Account API
    def run_validation_lab(
        self,
        bot_id: str,
        *,
        risk_per_trade_pct: float | None = None,
        num_simulations: int = 1000,
        horizon_trades: int = 100,
        method: str = "bootstrap",
        custom_r_series: list[float] | None = None,
    ) -> dict[str, Any]:
        """Run Monte Carlo resampling, Walk-Forward Efficiency, and Promotion Gate checks."""
        with self._lock:
            if custom_r_series is not None:
                r_series = [float(x) for x in custom_r_series]
            else:
                rows = self.store.list_trade_outcomes(bot_id=bot_id, limit=500)
                r_series = [float(r["r_multiple"]) for r in rows]

            bot_cfg = self.bots.get(bot_id)
            risk_pct = (
                risk_per_trade_pct
                if risk_per_trade_pct is not None
                else (bot_cfg.base_risk_pct if bot_cfg else 0.50)
            )
            mc_cfg = MonteCarloConfig(
                initial_balance=max(self._last_account.balance, 10_000.0),
                risk_per_trade_pct=risk_pct,
                num_simulations=num_simulations,
                horizon_trades=horizon_trades,
                method=method,
                max_dd_limit_pct=self.policy.max_drawdown_pct,
            )
            mc_res = self.mc_simulator.simulate(r_series, bot_id=bot_id, config=mc_cfg)
            wf_res = self.wf_validator.evaluate(r_series, bot_id=bot_id)

            drift = self._last_drifts.get(bot_id)
            exp_r = (
                (sum(r_series) / len(r_series))
                if r_series
                else (drift.rolling_expectancy_r if drift else 0.0)
            )
            gross_w = sum(x for x in r_series if x > 0)
            gross_l = abs(sum(x for x in r_series if x < 0))
            pf = (gross_w / gross_l) if gross_l > 1e-9 else (9.99 if gross_w > 0 else 0.0)
            stage = self.promotion_stages.get(bot_id, PromotionStage.RESEARCH)
            promo = evaluate_promotion(
                bot_id=bot_id,
                current_stage=stage,
                monte_carlo=mc_res,
                walk_forward=wf_res,
                rolling_expectancy_r=exp_r,
                rolling_profit_factor=pf,
                shadow_demoted=bool(drift and drift.shadow_mode),
                max_dd_limit_pct=self.policy.max_drawdown_pct,
            )

            report = {
                "bot_id": bot_id,
                "monte_carlo": mc_res.to_dict(),
                "walk_forward": wf_res.to_dict(),
                "promotion": promo.to_dict(),
            }
            self._last_lab_reports[bot_id] = report
            self.store.append_audit(
                category="SYSTEM",
                severity=AlertSeverity.INFO,
                actor="validation_lab",
                summary=(
                    f"Lab run '{bot_id}': MC P95 DD={mc_res.max_dd_pct_p95:.2f}%, "
                    f"WFE={wf_res.wfe_pct:.1f}% ({wf_res.verdict}), {promo.summary}"
                ),
                payload={"bot_id": bot_id, "eligible": promo.eligible_for_promotion},
            )
            self._broadcast_state()
            return report

    def graduate_bot_stage(
        self, bot_id: str, *, force: bool = False, actor: str = "operator"
    ) -> dict[str, Any]:
        with self._lock:
            if bot_id not in self.bots:
                raise KeyError(f"Unknown bot_id '{bot_id}'")
            lab = self.run_validation_lab(bot_id)
            promo = lab["promotion"]
            nxt_raw = promo.get("next_stage")
            if not nxt_raw:
                return {"ok": False, "error": f"{bot_id} is already at FULL_LIVE", "lab": lab}
            if not promo["eligible_for_promotion"] and not force:
                return {"ok": False, "error": promo["summary"], "lab": lab}
            prev = self.promotion_stages.get(bot_id, PromotionStage.RESEARCH)
            nxt = PromotionStage(str(nxt_raw))
            self.promotion_stages[bot_id] = nxt
            self.store.set_kv(
                "promotion_stages", {k: v.value for k, v in self.promotion_stages.items()}
            )
            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.WARNING if force else AlertSeverity.INFO,
                actor=actor,
                summary=f"Graduated '{bot_id}' promotion stage {prev.value} -> {nxt.value}"
                + (" (operator override)" if force else ""),
            )
            refreshed = self.run_validation_lab(bot_id)
            return {
                "ok": True,
                "previous_stage": prev.value,
                "new_stage": nxt.value,
                "lab": refreshed,
            }

    def upsert_account_profile(
        self, profile: AccountProfile, *, actor: str = "operator"
    ) -> dict[str, Any]:
        with self._lock:
            saved = self.account_manager.upsert(profile)
            self.store.set_kv("account_profiles", self.account_manager.export_dict())
            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.INFO,
                actor=actor,
                summary=f"Saved account profile '{saved.account_id}' ({saved.account_type.value})",
                payload=saved.to_dict(),
            )
            self._broadcast_state()
            return saved.to_dict()

    def record_account_daily_pnl(
        self, account_id: str, date_str: str, pnl_usd: float, *, actor: str = "operator"
    ) -> dict[str, Any]:
        with self._lock:
            prof = self.account_manager.record_daily_pnl(account_id, date_str, pnl_usd)
            self.store.set_kv("account_profiles", self.account_manager.export_dict())
            venue = self.venues.get(prof.venue_id, self.primary_venue)
            comp = self.account_manager.evaluate_compliance(prof, venue.get_account_state())
            self.store.append_audit(
                category="CONTROL",
                severity=AlertSeverity.INFO if comp.consistency_ok else AlertSeverity.WARNING,
                actor=actor,
                summary=f"Recorded {date_str} daily PnL {pnl_usd:+.2f} on '{account_id}' (consistency={comp.best_day_share_pct:.1f}%)",
            )
            self._broadcast_state()
            return {"profile": prof.to_dict(), "compliance": comp.to_dict()}

    def _build_accounts_snapshot_unlocked(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for prof in self.account_manager.list_profiles():
            venue = self.venues.get(prof.venue_id, self.primary_venue)
            live_st = (
                self._last_account if venue is self.primary_venue else venue.get_account_state()
            )
            comp: PropComplianceReport = self.account_manager.evaluate_compliance(prof, live_st)
            rows.append(
                {
                    "profile": prof.to_dict(),
                    "compliance": comp.to_dict(),
                    "venue_connected": live_st.connected,
                }
            )
        return rows

    # ------------------------------------------------------------------ Unified State Snapshot
    def get_dashboard_state(self) -> dict[str, Any]:
        with self._lock:
            account = self._last_account
            positions = self._all_open_positions()
            pending = self._all_pending_orders()
            health = self._last_health or self.governor.evaluate_portfolio_health(
                account=account, positions=positions
            )
            heartbeats = self.store.list_heartbeats()
            alerts = self.store.list_reconciliation_alerts(include_resolved=False, limit=50)
            verdicts = self.store.list_risk_verdicts(limit=30)
            scanner = self.store.list_scanner_decisions(limit=60)
            audits = self.store.list_audit_events(limit=60)
            equity_history = self.store.list_equity_snapshots(limit=120)
            flatten_history = self.store.list_flatten_reports(limit=10)

            fleet_rows: list[dict[str, Any]] = []
            for bot_id, cfg in self.bots.items():
                hb = heartbeats.get(bot_id)
                eff_risk = (
                    round(cfg.base_risk_pct * health.throttle.multiplier, 3)
                    if (self.kill_switch.mode is SystemMode.RUNNING and cfg.enabled)
                    else 0.0
                )
                fleet_rows.append(
                    {
                        **cfg.to_dict(),
                        "effective_risk_pct": eff_risk,
                        "open_positions_live": sum(1 for p in positions if p.bot_id == bot_id),
                        "heartbeat": hb,
                        "config_synced": bool(
                            hb and int(hb.get("ack_config_version", 0)) >= self._config_version
                        ),
                    }
                )

            venues_info = [
                {
                    "venue_id": v.venue_id,
                    "is_live": v.is_live,
                    "is_armed": v.is_armed,
                    "supported_assets": [a.value for a in v.supported_assets],
                    "connected": v.get_account_state().connected,
                }
                for v in self.venues.values()
            ]

            return {
                "timestamp": utc_now_iso(),
                "system": {
                    "mode": self.kill_switch.mode.value,
                    "halt_reason": self.kill_switch.halt_reason.value,
                    "mode_reason": self.kill_switch.mode_reason,
                    "mode_updated_at": self.kill_switch.mode_updated_at,
                    "venue_mode": self.config.venue_mode.value,
                    "config_version": self._config_version,
                    "is_sandbox": self.sim_venue is not None,
                    "closed_trades_count": self.store.count_closed_trades(),
                    "last_auto_sync_at": self._last_auto_sync_at or utc_now_iso(),
                    "last_feed_refresh_at": self._last_feed_refresh_at,
                    "bridge": self.bus.status_summary(),
                    "venues": venues_info,
                },
                "autopilot": {
                    "config": self.autopilot.config.to_dict(),
                    "status": self.autopilot.status_snapshot().to_dict(),
                },
                "exceptions": self.exception_router.summary(),
                "memory": {
                    "total_episodes": self.memory.count(),
                    "memory_md_path": str(self.memory.memory_md_path),
                    "recent_episodes": self.memory.list_recent(limit=25),
                    "last_dream": (
                        self.dreamer.last_report.to_dict()
                        if self.dreamer.last_report is not None
                        else self.store.get_kv("last_dream_report")
                    ),
                },
                "account": account.to_dict(),
                "policy": self.policy.to_dict(),
                "health": health.to_dict(),
                "fleet": fleet_rows,
                "positions": [p.to_dict() for p in positions],
                "pending_orders": [o.to_dict() for o in pending],
                "alerts": alerts,
                "scanner_feed": scanner,
                "risk_verdicts": verdicts,
                "audit_log": audits,
                "equity_history": equity_history,
                "flatten_reports": flatten_history,
                "ops": {
                    "news": self._last_news.to_dict(),
                    "news_config": self.news_hub.config.to_dict(),
                    "watchdog": self._last_watchdog.to_dict() if self._last_watchdog else {},
                    "watchdog_config": self.watchdog.config.to_dict(),
                    "notifications_config": self.notifier.config.to_masked_dict(),
                    "notifications_stats": self.notifier.stats,
                    "recent_notifications": self.store.list_notifications(limit=40),
                    "telegram_gateway": self.telegram_gateway.status_summary(),
                },
                "intelligence": {
                    "portfolio_regime": self._last_portfolio_regime.value,
                    "regime_config": self.regime_detector.config.to_dict(),
                    "symbol_regimes": {
                        k: v.to_dict()
                        for k, v in sorted(self.regime_detector.get_symbol_states().items())
                    },
                    "bot_routing": {k: v.to_dict() for k, v in self._last_routing.items()},
                    "drift_config": self.drift_monitor.config.to_dict(),
                    "bot_drifts": {k: v.to_dict() for k, v in self._last_drifts.items()},
                    "analyst_status": self.desk_analyst.status_summary(),
                    "recent_briefings": self.store.list_desk_briefings(limit=5),
                    "bandit": self.bandit.snapshot(),
                    "evolution": self.evolution.snapshot(),
                    "excursions": {
                        bid: analyze_excursions(
                            bid, self.store.list_closed_trades(bot_id=bid, limit=150)
                        ).to_dict()
                        for bid in self.bots
                    },
                },
                "lab": {
                    "promotion_stages": {k: v.value for k, v in self.promotion_stages.items()},
                    "reports": dict(self._last_lab_reports),
                },
                "accounts": self._build_accounts_snapshot_unlocked(),
            }
