"""Portfolio currency, factor, and correlation cluster exposure decomposition."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from ..config import RiskPolicyConfig
from ..domain.instruments import InstrumentRegistry
from ..domain.models import Direction, Position


@dataclass(slots=True)
class FactorExposure:
    """Aggregated directional & gross risk for a single currency, sector, or asset factor."""

    factor: str
    kind: str  # "currency" | "sector" | "asset"
    net_risk_pct: float  # signed (+ long bias, - short bias)
    gross_risk_pct: float
    position_count: int
    symbols: list[str] = field(default_factory=list)
    bots: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "factor": self.factor,
            "kind": self.kind,
            "net_risk_pct": round(self.net_risk_pct, 3),
            "gross_risk_pct": round(self.gross_risk_pct, 3),
            "abs_net_risk_pct": round(abs(self.net_risk_pct), 3),
            "bias": "LONG"
            if self.net_risk_pct > 1e-6
            else ("SHORT" if self.net_risk_pct < -1e-6 else "FLAT"),
            "position_count": self.position_count,
            "symbols": sorted(set(self.symbols)),
            "bots": sorted(set(self.bots)),
        }


@dataclass(slots=True)
class PortfolioExposureSnapshot:
    """Complete cross-bot, multi-asset portfolio risk decomposition."""

    total_open_positions: int
    total_open_risk_pct: float
    total_open_risk_usd: float
    total_notional_usd: float
    by_currency: dict[str, FactorExposure]
    by_factor: dict[str, FactorExposure]
    by_cluster: dict[str, float]
    by_asset_class: dict[str, int]
    by_bot: dict[str, int]
    by_symbol: dict[str, int]
    blocked_currencies: list[str]
    blocked_clusters: list[str]

    def to_dict(self) -> dict[str, Any]:
        sorted_currencies = sorted(
            self.by_currency.values(),
            key=lambda x: abs(x.net_risk_pct),
            reverse=True,
        )
        sorted_factors = sorted(
            self.by_factor.values(),
            key=lambda x: abs(x.net_risk_pct),
            reverse=True,
        )
        return {
            "total_open_positions": self.total_open_positions,
            "total_open_risk_pct": round(self.total_open_risk_pct, 3),
            "total_open_risk_usd": round(self.total_open_risk_usd, 2),
            "total_notional_usd": round(self.total_notional_usd, 2),
            "currencies": [c.to_dict() for c in sorted_currencies],
            "factors": [f.to_dict() for f in sorted_factors],
            "clusters": {k: round(v, 3) for k, v in sorted(self.by_cluster.items())},
            "by_asset_class": dict(self.by_asset_class),
            "by_bot": dict(self.by_bot),
            "by_symbol": dict(self.by_symbol),
            "blocked_currencies": list(self.blocked_currencies),
            "blocked_clusters": list(self.blocked_clusters),
        }


class ExposureAnalyzer:
    """Decomposes live positions across bots into currency, sector, and correlation clusters."""

    def __init__(self, registry: InstrumentRegistry) -> None:
        self.registry = registry

    def analyze(
        self,
        positions: Sequence[Position],
        *,
        policy: RiskPolicyConfig,
    ) -> PortfolioExposureSnapshot:
        currencies: dict[str, FactorExposure] = {}
        factors: dict[str, FactorExposure] = {}
        clusters: dict[str, float] = defaultdict(float)
        by_asset_class: dict[str, int] = defaultdict(int)
        by_bot: dict[str, int] = defaultdict(int)
        by_symbol: dict[str, int] = defaultdict(int)

        total_risk_pct = 0.0
        total_risk_usd = 0.0
        total_notional = 0.0

        for pos in positions:
            spec = self.registry.get(pos.canonical_symbol)
            pos_risk_pct = max(0.0, pos.risk_pct)
            total_risk_pct += pos_risk_pct
            total_risk_usd += max(0.0, pos.risk_usd)
            total_notional += max(0.0, pos.notional_usd)

            by_asset_class[pos.asset_class.value] += 1
            by_bot[pos.bot_id] += 1
            by_symbol[spec.canonical_symbol] += 1

            for cluster in spec.correlation_clusters:
                clusters[cluster] += pos_risk_pct

            for factor, kind, signed_risk in self.registry.decompose_exposure(
                spec.canonical_symbol, pos.direction, pos_risk_pct
            ):
                target_map = currencies if kind == "currency" else factors
                if factor not in target_map:
                    target_map[factor] = FactorExposure(
                        factor=factor,
                        kind=kind,
                        net_risk_pct=0.0,
                        gross_risk_pct=0.0,
                        position_count=0,
                    )
                entry = target_map[factor]
                entry.net_risk_pct += signed_risk
                entry.gross_risk_pct += abs(signed_risk)
                entry.position_count += 1
                entry.symbols.append(spec.canonical_symbol)
                entry.bots.append(pos.bot_id)

        blocked_currencies = sorted(
            cur
            for cur, exp in currencies.items()
            if abs(exp.net_risk_pct) >= policy.max_currency_net_risk_pct - 1e-6
            or exp.position_count >= policy.max_currency_positions
        )
        blocked_clusters = sorted(
            cl
            for cl, risk_val in clusters.items()
            if risk_val >= policy.max_cluster_risk_pct - 1e-6
        )

        return PortfolioExposureSnapshot(
            total_open_positions=len(positions),
            total_open_risk_pct=total_risk_pct,
            total_open_risk_usd=total_risk_usd,
            total_notional_usd=total_notional,
            by_currency=currencies,
            by_factor=factors,
            by_cluster=dict(clusters),
            by_asset_class=dict(by_asset_class),
            by_bot=dict(by_bot),
            by_symbol=dict(by_symbol),
            blocked_currencies=blocked_currencies,
            blocked_clusters=blocked_clusters,
        )

    def project_candidate(
        self,
        current: PortfolioExposureSnapshot,
        *,
        symbol: str,
        direction: Direction,
        candidate_risk_pct: float,
    ) -> tuple[dict[str, tuple[float, int]], dict[str, float]]:
        """Return projected (net_risk_pct, position_count) per currency and projected cluster risk."""
        spec = self.registry.get(symbol)
        proj_currencies: dict[str, tuple[float, int]] = {}
        for factor, kind, signed_risk in self.registry.decompose_exposure(
            spec.canonical_symbol, direction, candidate_risk_pct
        ):
            if kind != "currency":
                continue
            existing = current.by_currency.get(factor)
            prev_net = existing.net_risk_pct if existing else 0.0
            prev_cnt = existing.position_count if existing else 0
            proj_currencies[factor] = (prev_net + signed_risk, prev_cnt + 1)

        proj_clusters: dict[str, float] = {}
        for cluster in spec.correlation_clusters:
            proj_clusters[cluster] = current.by_cluster.get(cluster, 0.0) + candidate_risk_pct

        return proj_currencies, proj_clusters
