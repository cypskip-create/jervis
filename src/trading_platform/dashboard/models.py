"""Typed data models for the Jervis local dashboard, MT5 report, and journal."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

FOREX_MAGIC = 26092902
NASDAQ_MAGIC = 26092903
SCALPER_MAGIC = 26092904

DEFAULT_FOREX_PAIRS: tuple[str, ...] = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "AUDUSD",
    "USDCAD",
    "USDCHF",
    "EURGBP",
    "EURJPY",
    "GBPJPY",
    "XAUUSD",
)

DEFAULT_NASDAQ_PAIRS: tuple[str, ...] = ("NAS100",)


def classify_bot(magic: int, symbol: str = "", comment: str = "") -> str:
    """Classify an MT5 position/deal into 'forex', 'nasdaq', 'scalper', or 'manual'."""
    if magic == SCALPER_MAGIC:
        return "scalper"
    if magic == FOREX_MAGIC:
        return "forex"
    if magic == NASDAQ_MAGIC:
        return "nasdaq"
    upper_comment = comment.upper()
    upper_sym = symbol.upper()
    if "SCALP" in upper_comment or "JARVIS SCALPER" in upper_comment:
        return "scalper"
    if "JERVIS NQ" in upper_comment:
        return "nasdaq"
    if "JERVIS" in upper_comment:
        if any(k in upper_sym for k in ("USTEC", "NAS100", "US100", "NDX")):
            return "nasdaq"
        return "forex"
    return "manual"


def canonical_symbol_name(broker_symbol: str) -> str:
    """Normalize broker-suffixed symbol (e.g. EURUSDz, USTECz) to canonical key."""
    cleaned = "".join(ch for ch in broker_symbol.upper() if ch.isalnum())
    if any(k in cleaned for k in ("USTEC", "NAS100", "US100", "NDX", "NQ100", "TECH100")):
        return "NAS100"
    if "XAU" in cleaned or "GOLD" in cleaned:
        return "XAUUSD"
    for pair in DEFAULT_FOREX_PAIRS:
        if cleaned.startswith(pair):
            return pair
    return cleaned[:6] if len(cleaned) >= 6 else cleaned


@dataclass(slots=True)
class AccountSnapshot:
    connected: bool
    source: str  # "live_mt5" or "cached"
    login: int = 0
    server: str = ""
    currency: str = "USD"
    is_demo: bool = True
    balance: float = 0.0
    equity: float = 0.0
    margin: float = 0.0
    margin_free: float = 0.0
    margin_level: float = 0.0
    floating_profit: float = 0.0
    initial_deposit: float = 0.0
    trade_allowed: bool = True
    tradeapi_disabled: bool = False
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "source": self.source,
            "login": self.login,
            "server": self.server,
            "currency": self.currency,
            "is_demo": self.is_demo,
            "balance": round(self.balance, 2),
            "equity": round(self.equity, 2),
            "margin": round(self.margin, 2),
            "margin_free": round(self.margin_free, 2),
            "margin_level": round(self.margin_level, 2),
            "floating_profit": round(self.floating_profit, 2),
            "initial_deposit": round(self.initial_deposit, 2),
            "trade_allowed": self.trade_allowed,
            "tradeapi_disabled": self.tradeapi_disabled,
            "updated_at": self.updated_at,
        }


def infer_trade_grade_and_reason(
    bot: str,
    comment: str,
    *,
    ticket: int = 0,
    reason_map: dict[int, tuple[str, str]] | None = None,
) -> tuple[str, str]:
    """Infer trade confidence grade (A+/A/B) and entry reason from EA telemetry or MT5 comment."""
    if reason_map and ticket in reason_map:
        return reason_map[ticket]

    raw = (comment or "").strip()
    up = raw.upper()

    # Forex & Gold v3.02 structured comment: "Jervis A+ 5/5 H1_DON" or "Jervis A 4/5 -ADR"
    if "A+ 5/5" in up or "A+" in up.split():
        return (
            "A+",
            "H1 Donchian(20) Breakout · D1/H4 Trend + Weekly Open | "
            "5/5: Weekly S/R clear, ADR fresh, Active Vol, Strong Close, D1 EMA200",
        )
    if " 4/5" in up or ("JERVIS A " in up and "4/5" in up):
        miss_labels = {
            "-PWH": "near Weekly S/R",
            "-ADR": "ADR stretched",
            "-VOL": "low volatility",
            "-CLS": "wicky close",
            "-D200": "counter D1 EMA200",
        }
        note = next((desc for tok, desc in miss_labels.items() if tok in up), "")
        suffix = f" (Note: {note})" if note else ""
        return (
            "A",
            "H1 Donchian(20) Breakout · D1/H4 Trend + Weekly Open | "
            f"4/5 confidence checks passed{suffix}",
        )
    if " 3/5" in up:
        return ("B", "H1 Donchian(20) Breakout · 3/5 confidence checks passed")

    # NASDAQ-100 v3.00 engines
    if "CONNORS" in up:
        return ("A+", "Connors D1 Bull Dip-Buy · D1 > EMA200 with RSI(2)<15 or IBS<0.20")
    if "CRABEL" in up:
        return ("A", "Crabel NY Open Volatility Breakout (±0.52× D1 ATR, Mon–Thu EOD)")
    if "DONCHIAN" in up and bot == "nasdaq":
        return ("A", "NASDAQ H1 Donchian(20) Breakout · D1 EMA20/50 + Weekly Open")

    # Legacy Forex & Gold v3.00/v3.01 comments
    if "H1_DON" in up:
        return ("A", "H1 Donchian(20) Breakout · D1/H4 Trend + Weekly Open")

    # Scalper engines
    if "SWEEP" in up:
        return ("A", "M1 Liquidity Sweep Reversal")
    if "PULLBACK" in up:
        return ("A", "M1 Trend Pullback Entry")

    return ("", raw)


@dataclass(slots=True)
class OpenPositionRecord:
    ticket: int
    bot: str
    magic: int
    symbol: str
    canonical_symbol: str
    direction: str  # "BUY" | "SELL"
    volume: float
    open_price: float
    current_price: float
    sl: float
    tp: float
    profit: float
    swap: float
    open_time: str
    duration_minutes: float
    comment: str = ""
    digits: int = 5
    volume_min: float = 0.01
    volume_step: float = 0.01
    grade: str = ""
    entry_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket": self.ticket,
            "bot": self.bot,
            "magic": self.magic,
            "symbol": self.symbol,
            "canonical_symbol": self.canonical_symbol,
            "direction": self.direction,
            "volume": round(self.volume, 2),
            "open_price": round(self.open_price, self.digits),
            "current_price": round(self.current_price, self.digits),
            "sl": round(self.sl, self.digits) if self.sl > 0 else 0.0,
            "tp": round(self.tp, self.digits) if self.tp > 0 else 0.0,
            "profit": round(self.profit, 2),
            "swap": round(self.swap, 2),
            "net_profit": round(self.profit + self.swap, 2),
            "open_time": self.open_time,
            "duration_minutes": round(self.duration_minutes, 1),
            "comment": self.comment,
            "digits": self.digits,
            "volume_min": self.volume_min,
            "volume_step": self.volume_step,
            "grade": self.grade,
            "entry_reason": self.entry_reason,
        }


@dataclass(slots=True)
class ClosedTradeRecord:
    position_id: int
    bot: str
    magic: int
    symbol: str
    canonical_symbol: str
    direction: str  # "BUY" | "SELL"
    volume: float
    open_time: str
    close_time: str
    duration_minutes: float
    entry_price: float
    exit_price: float
    sl: float
    tp: float
    gross_profit: float
    commission: float
    swap: float
    fee: float
    net_profit: float
    outcome: str  # "WIN" | "LOSS" | "BREAKEVEN"
    partial_closes: int = 0
    r_multiple: float | None = None
    comment: str = ""
    digits: int = 5
    # Journal enrichment fields (merged from SQLite)
    grade: str = ""
    entry_reason: str = ""
    setup_tag: str = ""
    emotion_tag: str = ""
    session_tag: str = ""
    notes: str = ""
    lessons: str = ""
    reviewed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "position_id": self.position_id,
            "bot": self.bot,
            "magic": self.magic,
            "symbol": self.symbol,
            "canonical_symbol": self.canonical_symbol,
            "direction": self.direction,
            "volume": round(self.volume, 2),
            "open_time": self.open_time,
            "close_time": self.close_time,
            "duration_minutes": round(self.duration_minutes, 1),
            "entry_price": round(self.entry_price, self.digits),
            "exit_price": round(self.exit_price, self.digits),
            "sl": round(self.sl, self.digits) if self.sl > 0 else 0.0,
            "tp": round(self.tp, self.digits) if self.tp > 0 else 0.0,
            "gross_profit": round(self.gross_profit, 2),
            "commission": round(self.commission, 2),
            "swap": round(self.swap, 2),
            "fee": round(self.fee, 2),
            "net_profit": round(self.net_profit, 2),
            "outcome": self.outcome,
            "partial_closes": self.partial_closes,
            "r_multiple": round(self.r_multiple, 2) if self.r_multiple is not None else None,
            "comment": self.comment,
            "digits": self.digits,
            "grade": self.grade,
            "entry_reason": self.entry_reason,
            "setup_tag": self.setup_tag,
            "emotion_tag": self.emotion_tag,
            "session_tag": self.session_tag,
            "notes": self.notes,
            "lessons": self.lessons,
            "reviewed": self.reviewed,
        }


@dataclass(slots=True)
class ControlState:
    forex_enabled: bool = True
    nasdaq_enabled: bool = True
    scalper_enabled: bool = True
    forex_pairs: dict[str, bool] = field(
        default_factory=lambda: {p: True for p in DEFAULT_FOREX_PAIRS}
    )
    nasdaq_pairs: dict[str, bool] = field(
        default_factory=lambda: {p: True for p in DEFAULT_NASDAQ_PAIRS}
    )
    nasdaq_engines: dict[str, bool] = field(
        default_factory=lambda: {
            "premarket": True,
            "orb": True,
            "vwap_pullback": True,
        }
    )
    scalper_pairs: dict[str, bool] = field(
        default_factory=lambda: {p: True for p in DEFAULT_FOREX_PAIRS}
    )
    scalper_engines: dict[str, bool] = field(
        default_factory=lambda: {
            "sweep": True,
            "pullback": True,
        }
    )
    pair_notes: dict[str, str] = field(default_factory=dict)
    ea_bridge_connected: bool = False
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "forex_enabled": self.forex_enabled,
            "nasdaq_enabled": self.nasdaq_enabled,
            "scalper_enabled": self.scalper_enabled,
            "forex_pairs": dict(self.forex_pairs),
            "nasdaq_pairs": dict(self.nasdaq_pairs),
            "nasdaq_engines": dict(self.nasdaq_engines),
            "scalper_pairs": dict(self.scalper_pairs),
            "scalper_engines": dict(self.scalper_engines),
            "pair_notes": dict(self.pair_notes),
            "ea_bridge_connected": self.ea_bridge_connected,
            "updated_at": self.updated_at,
        }
