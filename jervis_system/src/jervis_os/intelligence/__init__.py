"""Phase 3 Intelligence & Adaptivity: Market Regime Router, CUSUM Drift Monitor, Safe AI Desk Analyst."""

from __future__ import annotations

from .analyst import DeskBriefing, DeskPosture, DeskRecommendation, SafeDeskAnalyst
from .drift import (
    BotDriftReport,
    DriftConfig,
    DriftStatus,
    StrategyDriftMonitor,
    TradeOutcome,
    compute_downward_cusum,
)
from .regime import (
    BotRoutingDirective,
    MarketRegime,
    MarketRegimeDetector,
    PriceBar,
    RegimeConfig,
    SymbolRegimeState,
    compute_adx,
    compute_atr_volatility_ratio,
    compute_efficiency_ratio,
)

__all__ = [
    "BotDriftReport",
    "BotRoutingDirective",
    "DeskBriefing",
    "DeskPosture",
    "DeskRecommendation",
    "DriftConfig",
    "DriftStatus",
    "MarketRegime",
    "MarketRegimeDetector",
    "PriceBar",
    "RegimeConfig",
    "SafeDeskAnalyst",
    "StrategyDriftMonitor",
    "SymbolRegimeState",
    "TradeOutcome",
    "compute_adx",
    "compute_atr_volatility_ratio",
    "compute_downward_cusum",
    "compute_efficiency_ratio",
]
