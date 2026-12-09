"""Canonical multi-asset instrument registry and currency/factor exposure decomposition.

Primary Phase 1 focus: Forex majors, JPY crosses, and Spot Gold (plus NASDAQ-100 compatibility).
Pre-wired with canonical Crypto and Equities definitions so future phases plug in cleanly.
"""

from __future__ import annotations

from typing import Any

from .models import AssetClass, Direction, ExposureLeg, InstrumentSpec

_KNOWN_FOREX_MAJORS = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "AUDUSD",
    "USDCAD",
    "USDCHF",
    "NZDUSD",
    "EURGBP",
    "EURJPY",
    "GBPJPY",
    "AUDJPY",
    "CADJPY",
)

_INDEX_ALIASES = ("USTEC", "NAS100", "US100", "NDX100", "NDX", "NQ100", "TECH100")


def canonicalize_symbol(broker_symbol: str) -> str:
    """Normalize broker-specific ticker names (e.g. EURUSDz, XAUUSD.raw, USTECm) to canonical ID."""
    cleaned = "".join(ch for ch in broker_symbol.upper() if ch.isalnum())
    if not cleaned:
        return ""
    if any(alias in cleaned for alias in _INDEX_ALIASES):
        return "NAS100"
    if "SPX500" in cleaned or "US500" in cleaned or "SP500" in cleaned:
        return "US500"
    if "XAU" in cleaned or "GOLD" in cleaned:
        return "XAUUSD"
    if "XAG" in cleaned or "SILVER" in cleaned:
        return "XAGUSD"
    if cleaned.startswith("BTC"):
        return "BTCUSDT"
    if cleaned.startswith("ETH"):
        return "ETHUSDT"
    if cleaned.startswith("SOL"):
        return "SOLUSDT"
    for pair in _KNOWN_FOREX_MAJORS:
        if cleaned.startswith(pair):
            return pair
    return cleaned


def _fx_spec(
    symbol: str,
    *,
    clusters: tuple[str, ...],
    max_spread_pips: float = 2.5,
) -> InstrumentSpec:
    base = symbol[:3]
    quote = symbol[3:6]
    is_jpy = quote == "JPY"
    return InstrumentSpec(
        canonical_symbol=symbol,
        asset_class=AssetClass.FOREX,
        base_asset=base,
        quote_asset=quote,
        contract_size=100_000.0,
        pip_size=0.01 if is_jpy else 0.0001,
        digits=3 if is_jpy else 5,
        min_quantity=0.01,
        quantity_step=0.01,
        max_spread_pips=max_spread_pips,
        default_leverage=100.0,
        exposure_legs=(
            ExposureLeg(factor=base, weight=1.0, kind="currency"),
            ExposureLeg(factor=quote, weight=-1.0, kind="currency"),
        ),
        correlation_clusters=clusters,
        trading_session="24x5",
    )


class InstrumentRegistry:
    """Lookup, risk-math, and exposure decomposition service across all asset classes."""

    def __init__(self, specs: dict[str, InstrumentSpec]) -> None:
        self._specs = dict(specs)

    def get(self, symbol: str) -> InstrumentSpec:
        canonical = canonicalize_symbol(symbol)
        if canonical in self._specs:
            return self._specs[canonical]
        # Graceful fallback for unknown 6-letter FX pairs or custom equity/crypto symbols
        if len(canonical) == 6 and canonical.isalpha():
            return _fx_spec(canonical, clusters=(), max_spread_pips=3.5)
        return InstrumentSpec(
            canonical_symbol=canonical or symbol.upper(),
            asset_class=AssetClass.EQUITIES,
            base_asset=canonical or symbol.upper(),
            quote_asset="USD",
            contract_size=1.0,
            pip_size=0.01,
            digits=2,
            min_quantity=1.0,
            quantity_step=1.0,
            max_spread_pips=15.0,
            default_leverage=2.0,
            exposure_legs=(
                ExposureLeg(factor=canonical or symbol.upper(), weight=1.0, kind="asset"),
                ExposureLeg(factor="US_EQUITY_BETA", weight=1.0, kind="sector"),
            ),
            correlation_clusters=("US_EQUITIES",),
            trading_session="ny_rth",
        )

    def list_specs(self, asset_class: AssetClass | None = None) -> list[InstrumentSpec]:
        items = list(self._specs.values())
        if asset_class is not None:
            items = [s for s in items if s.asset_class is asset_class]
        return sorted(items, key=lambda s: (s.asset_class.value, s.canonical_symbol))

    def pip_value_usd_per_unit(
        self,
        symbol: str,
        *,
        mark_price: float,
        fx_rates: dict[str, float] | None = None,
    ) -> float:
        """Compute USD value of 1 pip for 1.0 quantity (1 standard lot / 1 share / 1 coin).

        Handles direct USD quotes (EURUSD, XAUUSD, BTCUSDT, AAPL), inverse USD base
        (USDJPY, USDCAD, USDCHF), and cross pairs (EURJPY, GBPJPY, EURGBP) via live fx_rates.
        """
        spec = self.get(symbol)
        rates = fx_rates or {}
        quote_value_per_unit = spec.pip_size * spec.contract_size

        if spec.quote_asset in ("USD", "USDT", "USDC"):
            return quote_value_per_unit

        if spec.base_asset == "USD":
            denom = mark_price if mark_price > 0 else rates.get(spec.canonical_symbol, 1.0)
            return quote_value_per_unit / max(denom, 1e-9)

        # Cross pair: convert quote_asset -> USD
        usd_quote = f"USD{spec.quote_asset}"
        quote_usd = f"{spec.quote_asset}USD"
        if usd_quote in rates and rates[usd_quote] > 0:
            return quote_value_per_unit / rates[usd_quote]
        if quote_usd in rates and rates[quote_usd] > 0:
            return quote_value_per_unit * rates[quote_usd]

        # Sensible institutional defaults if no cross rate supplied
        defaults = {"JPY": 150.0, "CHF": 0.88, "CAD": 1.38}
        if spec.quote_asset in defaults:
            return quote_value_per_unit / defaults[spec.quote_asset]
        if spec.quote_asset == "GBP":
            return quote_value_per_unit * 1.27
        if spec.quote_asset == "EUR":
            return quote_value_per_unit * 1.08
        return quote_value_per_unit

    def compute_risk_usd(
        self,
        symbol: str,
        *,
        entry_price: float,
        stop_loss: float,
        quantity: float,
        fx_rates: dict[str, float] | None = None,
        direction: Any = None,
    ) -> float:
        """Compute exact worst-case downside stop-loss risk in USD (0.0 when trailed to BE/profit)."""
        if stop_loss <= 0 or quantity <= 0:
            return 0.0
        if direction is not None:
            d_str = str(getattr(direction, "value", direction)).upper()
            if d_str == "BUY" and stop_loss >= entry_price:
                return 0.0
            if d_str == "SELL" and stop_loss <= entry_price:
                return 0.0
        spec = self.get(symbol)
        stop_distance_pips = abs(entry_price - stop_loss) / max(spec.pip_size, 1e-12)
        pip_val = self.pip_value_usd_per_unit(symbol, mark_price=entry_price, fx_rates=fx_rates)
        return stop_distance_pips * pip_val * quantity

    def size_for_risk_pct(
        self,
        symbol: str,
        *,
        equity_usd: float,
        risk_pct: float,
        entry_price: float,
        stop_loss: float,
        fx_rates: dict[str, float] | None = None,
    ) -> float:
        """Calculate broker-rounded quantity for an exact % equity risk budget."""
        if equity_usd <= 0 or risk_pct <= 0 or stop_loss <= 0:
            return 0.0
        spec = self.get(symbol)
        stop_distance_pips = abs(entry_price - stop_loss) / max(spec.pip_size, 1e-12)
        if stop_distance_pips <= 1e-9:
            return 0.0
        pip_val = self.pip_value_usd_per_unit(symbol, mark_price=entry_price, fx_rates=fx_rates)
        risk_usd = equity_usd * (risk_pct / 100.0)
        raw_qty = risk_usd / max(stop_distance_pips * pip_val, 1e-9)
        if raw_qty < spec.min_quantity:
            return 0.0
        steps = int(raw_qty / spec.quantity_step)
        return round(max(spec.min_quantity, steps * spec.quantity_step), 6)

    def compute_notional_usd(
        self,
        symbol: str,
        *,
        mark_price: float,
        quantity: float,
        fx_rates: dict[str, float] | None = None,
    ) -> float:
        """Compute USD notional value across Forex, Metals, Indices, Crypto, and Equities."""
        spec = self.get(symbol)
        rates = fx_rates or {}
        if spec.asset_class is AssetClass.FOREX:
            if spec.base_asset == "USD":
                return quantity * spec.contract_size
            if spec.quote_asset == "USD":
                return quantity * spec.contract_size * mark_price
            base_usd = f"{spec.base_asset}USD"
            usd_base = f"USD{spec.base_asset}"
            if base_usd in rates and rates[base_usd] > 0:
                return quantity * spec.contract_size * rates[base_usd]
            if usd_base in rates and rates[usd_base] > 0:
                return (quantity * spec.contract_size) / rates[usd_base]
            return quantity * spec.contract_size * 1.1
        return quantity * spec.contract_size * mark_price

    def decompose_exposure(
        self,
        symbol: str,
        direction: Direction,
        risk_pct: float,
    ) -> list[tuple[str, str, float]]:
        """Project a position's risk into signed factor legs: [(factor, kind, signed_risk_pct)]."""
        spec = self.get(symbol)
        sign = direction.sign
        legs: list[tuple[str, str, float]] = []
        for leg in spec.exposure_legs:
            legs.append((leg.factor, leg.kind, sign * leg.weight * risk_pct))
        return legs


def default_instrument_registry() -> InstrumentRegistry:
    """Create the default canonical multi-asset registry (Forex first + Metals, Indices, Crypto, Equities)."""
    specs: dict[str, InstrumentSpec] = {
        # --- Phase 1 Primary: Forex Majors & Crosses ---
        "EURUSD": _fx_spec(
            "EURUSD", clusters=("USD_DOLLAR_INDEX", "EUR_GBP_BLOCK"), max_spread_pips=2.5
        ),
        "GBPUSD": _fx_spec(
            "GBPUSD", clusters=("USD_DOLLAR_INDEX", "EUR_GBP_BLOCK"), max_spread_pips=2.5
        ),
        "USDJPY": _fx_spec(
            "USDJPY", clusters=("USD_DOLLAR_INDEX", "JPY_CARRY_BLOCK"), max_spread_pips=2.5
        ),
        "AUDUSD": _fx_spec(
            "AUDUSD", clusters=("USD_DOLLAR_INDEX", "COMMODITY_FX"), max_spread_pips=2.5
        ),
        "USDCAD": _fx_spec(
            "USDCAD", clusters=("USD_DOLLAR_INDEX", "COMMODITY_FX"), max_spread_pips=2.5
        ),
        "USDCHF": _fx_spec(
            "USDCHF", clusters=("USD_DOLLAR_INDEX", "EUR_GBP_BLOCK"), max_spread_pips=2.5
        ),
        "NZDUSD": _fx_spec(
            "NZDUSD", clusters=("USD_DOLLAR_INDEX", "COMMODITY_FX"), max_spread_pips=2.8
        ),
        "EURGBP": _fx_spec("EURGBP", clusters=("EUR_GBP_BLOCK",), max_spread_pips=2.5),
        "EURJPY": _fx_spec(
            "EURJPY", clusters=("JPY_CARRY_BLOCK", "EUR_GBP_BLOCK"), max_spread_pips=3.5
        ),
        "GBPJPY": _fx_spec(
            "GBPJPY", clusters=("JPY_CARRY_BLOCK", "EUR_GBP_BLOCK"), max_spread_pips=3.5
        ),
        "AUDJPY": _fx_spec(
            "AUDJPY", clusters=("JPY_CARRY_BLOCK", "COMMODITY_FX"), max_spread_pips=2.6
        ),
        # --- Precious Metals ---
        "XAUUSD": InstrumentSpec(
            canonical_symbol="XAUUSD",
            asset_class=AssetClass.METALS,
            base_asset="XAU",
            quote_asset="USD",
            contract_size=100.0,
            pip_size=0.01,
            digits=2,
            min_quantity=0.01,
            quantity_step=0.01,
            max_spread_pips=65.0,  # $0.65 price spread = 65 pips at $0.01
            default_leverage=50.0,
            exposure_legs=(
                ExposureLeg(factor="XAU", weight=1.0, kind="asset"),
                ExposureLeg(factor="USD", weight=-1.0, kind="currency"),
            ),
            correlation_clusters=("USD_DOLLAR_INDEX", "METALS_SAFE_HAVEN"),
            broker_aliases=("GOLD", "XAUUSD.raw", "XAUUSDz"),
            trading_session="24x5",
        ),
        # --- Equity Indices (Existing NASDAQ Bot Compatibility) ---
        "NAS100": InstrumentSpec(
            canonical_symbol="NAS100",
            asset_class=AssetClass.INDICES,
            base_asset="NAS100",
            quote_asset="USD",
            contract_size=1.0,
            pip_size=1.0,
            digits=2,
            min_quantity=0.10,
            quantity_step=0.01,
            max_spread_pips=5.0,
            default_leverage=20.0,
            exposure_legs=(
                ExposureLeg(factor="US_TECH", weight=1.0, kind="sector"),
                ExposureLeg(factor="US_EQUITY_BETA", weight=1.0, kind="sector"),
                ExposureLeg(factor="USD", weight=-0.5, kind="currency"),
            ),
            correlation_clusters=("US_EQUITIES", "RISK_ON_BETA"),
            broker_aliases=("USTEC", "US100", "NDX100", "USTECz"),
            trading_session="ny_cash",
        ),
        # --- Future Expansion Ready: Crypto (24/7) ---
        "BTCUSDT": InstrumentSpec(
            canonical_symbol="BTCUSDT",
            asset_class=AssetClass.CRYPTO_PERP,
            base_asset="BTC",
            quote_asset="USDT",
            contract_size=1.0,
            pip_size=1.0,
            digits=2,
            min_quantity=0.001,
            quantity_step=0.001,
            max_spread_pips=25.0,
            default_leverage=5.0,
            exposure_legs=(
                ExposureLeg(factor="BTC", weight=1.0, kind="asset"),
                ExposureLeg(factor="CRYPTO_BETA", weight=1.0, kind="sector"),
                ExposureLeg(factor="USD", weight=-0.5, kind="currency"),
            ),
            correlation_clusters=("CRYPTO_MAJOR", "RISK_ON_BETA"),
            trading_session="24x7",
        ),
        "ETHUSDT": InstrumentSpec(
            canonical_symbol="ETHUSDT",
            asset_class=AssetClass.CRYPTO_PERP,
            base_asset="ETH",
            quote_asset="USDT",
            contract_size=1.0,
            pip_size=0.1,
            digits=2,
            min_quantity=0.01,
            quantity_step=0.01,
            max_spread_pips=20.0,
            default_leverage=5.0,
            exposure_legs=(
                ExposureLeg(factor="ETH", weight=1.0, kind="asset"),
                ExposureLeg(factor="CRYPTO_BETA", weight=1.0, kind="sector"),
                ExposureLeg(factor="USD", weight=-0.5, kind="currency"),
            ),
            correlation_clusters=("CRYPTO_MAJOR", "RISK_ON_BETA"),
            trading_session="24x7",
        ),
        # --- Future Expansion Ready: US Equities ---
        "AAPL": InstrumentSpec(
            canonical_symbol="AAPL",
            asset_class=AssetClass.EQUITIES,
            base_asset="AAPL",
            quote_asset="USD",
            contract_size=1.0,
            pip_size=0.01,
            digits=2,
            min_quantity=1.0,
            quantity_step=1.0,
            max_spread_pips=10.0,
            default_leverage=2.0,
            exposure_legs=(
                ExposureLeg(factor="AAPL", weight=1.0, kind="asset"),
                ExposureLeg(factor="US_TECH", weight=1.0, kind="sector"),
                ExposureLeg(factor="US_EQUITY_BETA", weight=1.0, kind="sector"),
            ),
            correlation_clusters=("US_EQUITIES", "RISK_ON_BETA"),
            trading_session="ny_rth",
        ),
        "NVDA": InstrumentSpec(
            canonical_symbol="NVDA",
            asset_class=AssetClass.EQUITIES,
            base_asset="NVDA",
            quote_asset="USD",
            contract_size=1.0,
            pip_size=0.01,
            digits=2,
            min_quantity=1.0,
            quantity_step=1.0,
            max_spread_pips=15.0,
            default_leverage=2.0,
            exposure_legs=(
                ExposureLeg(factor="NVDA", weight=1.0, kind="asset"),
                ExposureLeg(factor="US_TECH", weight=1.0, kind="sector"),
                ExposureLeg(factor="US_EQUITY_BETA", weight=1.0, kind="sector"),
            ),
            correlation_clusters=("US_EQUITIES", "RISK_ON_BETA"),
            trading_session="ny_rth",
        ),
    }
    return InstrumentRegistry(specs)
