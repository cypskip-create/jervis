"""Non-destructive MetaTrader 5 VenueAdapter.

Strictly READ-ONLY by default (`armed=False`) so observing the live MT5 terminal NEVER
interferes with currently running EAs. Execution/close methods only operate when explicitly
constructed with `armed=True`.
"""

from __future__ import annotations

import importlib
import math
import os
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..domain.instruments import InstrumentRegistry, canonicalize_symbol
from ..domain.models import (
    AccountState,
    AssetClass,
    ClosedTrade,
    Direction,
    ExecutionReport,
    OrderIntent,
    PendingOrder,
    Position,
    utc_now_iso,
)
from .base import VenueAdapter

_MAGIC_TO_BOT: dict[int, str] = {
    26092902: "forex_core",
    26092903: "nasdaq_core",
    26092904: "forex_scalper",
}
_BOT_TO_MAGIC: dict[str, int] = {v: k for k, v in _MAGIC_TO_BOT.items()}

_GRADE_RE = re.compile(r"\b(A\+|A-|A|B\+|B-|B|C)\b")


def _default_mt5_common_files_dir() -> Path | None:
    appdata = os.environ.get("APPDATA", "").strip()
    if not appdata:
        return None
    candidate = Path(appdata) / "MetaQuotes" / "Terminal" / "Common" / "Files"
    return candidate if candidate.exists() else None


class MT5VenueAdapter(VenueAdapter):
    """Thread-safe MetaTrader 5 adapter with strict read-only safety lock by default."""

    def __init__(
        self,
        *,
        registry: InstrumentRegistry,
        venue_id: str = "mt5_primary",
        terminal_path: str | None = None,
        armed: bool = False,
        history_days: int = 180,
        common_files_dir: Path | None = None,
    ) -> None:
        self.registry = registry
        self.venue_id = venue_id
        self.supported_assets = (AssetClass.FOREX, AssetClass.METALS, AssetClass.INDICES)
        self.is_live = True
        self.is_armed = armed

        self._terminal_path = terminal_path
        self._history_days = max(7, int(history_days))
        self._common_files_dir = common_files_dir or _default_mt5_common_files_dir()
        self._lock = threading.RLock()
        self._mt5: Any | None = None
        self._connected = False
        self._last_error = ""
        self._peak_equity = 0.0
        self._initial_deposit = 0.0
        self._last_deposit_sync_mono = 0.0
        self._initial_history_synced = False
        self._symbol_cache: dict[str, str] = {}
        self._unresolved_cache: dict[str, float] = {}  # canonical -> mono_ts (300s negative cache!)
        self._seen_closed_positions: set[str] = set()
        self._excursion_cache: dict[str, tuple[float, float]] = {}  # pos_id -> (peak_fav_r, peak_adv_r)
        self._cached_server_offset: float | None = None

    def seed_seen_closed_positions(self, position_ids: Any) -> None:
        """Seed already-persisted closed position IDs from SQLite so reconnects never replay old trades."""
        with self._lock:
            for pid in position_ids:
                if pid:
                    self._seen_closed_positions.add(str(pid))

    def reset_account_watermarks(self, peak_equity: float = 0.0) -> None:
        """Reset per-account caches on MT5 login switch."""
        with self._lock:
            self._peak_equity = max(0.0, float(peak_equity))
            self._initial_deposit = 0.0
            self._last_deposit_sync_mono = 0.0
            self._symbol_cache.clear()
            self._unresolved_cache.clear()
            self._excursion_cache.clear()

    @staticmethod
    def _step_precision(step: float) -> int:
        if step <= 0:
            return 2
        d = Decimal(str(step)).normalize()
        exp = int(d.as_tuple().exponent)
        return max(0, -exp)

    @staticmethod
    def _round_price_to_tick(price: float, sym_info: Any) -> float:
        if price <= 0.0:
            return 0.0
        digits = int(getattr(sym_info, "digits", 5) or 5) if sym_info is not None else 5
        ts = float(getattr(sym_info, "trade_tick_size", 0.0) or 0.0) if sym_info is not None else 0.0
        if ts > 0.0:
            return round(round(price / ts) * ts, digits)
        return round(price, digits)

    def _ensure_connected(self) -> Any | None:
        if self._mt5 is None:
            try:
                self._mt5 = importlib.import_module("MetaTrader5")
            except ImportError as exc:
                self._last_error = f"MetaTrader5 package unavailable: {exc}"
                return None

        mt5 = self._mt5
        if self._connected:
            info = mt5.terminal_info()
            if info is not None and getattr(info, "connected", False):
                return mt5
            self._connected = False

        ok = mt5.initialize(path=self._terminal_path) if self._terminal_path else mt5.initialize()
        if not ok:
            self._last_error = f"MT5 initialize failed: {mt5.last_error()}"
            return None
        self._connected = True
        self._symbol_cache.clear()
        self._unresolved_cache.clear()
        self._last_error = ""
        return mt5

    def shutdown(self) -> None:
        with self._lock:
            if self._mt5 is not None and self._connected:
                try:
                    self._mt5.shutdown()
                except Exception:
                    pass
                self._connected = False

    def _resolve_broker_symbol(self, mt5: Any, canonical_symbol: str) -> str:
        """Resolve canonical symbol to broker-specific MT5 symbol name with safe caching."""
        canonical = canonicalize_symbol(canonical_symbol)
        cached = self._symbol_cache.get(canonical, "")
        if cached:
            return cached
        neg_ts = self._unresolved_cache.get(canonical, 0.0)
        if neg_ts > 0.0 and (time.monotonic() - neg_ts) < 300.0:
            return ""
        spec = self.registry.get(canonical)
        roots: list[str] = [canonical, *spec.broker_aliases]
        candidates: list[str] = []
        for root in roots:
            if root not in candidates:
                candidates.append(root)
            for suffix in ("z", "m", ".raw", ".pro", "c"):
                cand = f"{root}{suffix}"
                if cand not in candidates:
                    candidates.append(cand)
        for cand in candidates:
            info = mt5.symbol_info(cand)
            if info is not None:
                if not getattr(info, "visible", True):
                    mt5.symbol_select(cand, True)
                resolved = str(getattr(info, "name", cand))
                self._symbol_cache[canonical] = resolved
                return resolved
        try:
            all_syms = mt5.symbols_get() or ()
            for info in all_syms:
                sname = str(getattr(info, "name", ""))
                if sname and canonicalize_symbol(sname) == canonical:
                    if not getattr(info, "visible", True):
                        mt5.symbol_select(sname, True)
                    self._symbol_cache[canonical] = sname
                    return sname
        except Exception:
            pass
        self._unresolved_cache[canonical] = time.monotonic()
        return ""

    def _classify_bot(self, magic: int, comment: str, canonical: str) -> str:
        if magic in _MAGIC_TO_BOT:
            return _MAGIC_TO_BOT[magic]
        up = (comment or "").upper()
        is_bot_comment = "JERVIS" in up or "JARVIS" in up
        if is_bot_comment and "SCALP" in up:
            return "forex_scalper"
        if "JERVIS NQ" in up or (canonical == "NAS100" and is_bot_comment):
            return "nasdaq_core"
        if is_bot_comment:
            return "forex_core"
        return "manual"

    def get_account_login(self) -> str:
        """Return currently connected MT5 account login ID as string (empty if disconnected)."""
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return ""
            acc = mt5.account_info()
            login = getattr(acc, "login", 0) if acc is not None else 0
            return str(login) if login else ""

    @staticmethod
    def _is_fx_market_open_utc(now_dt: datetime) -> bool:
        """True during standard Mon-Fri active FX hours (excludes Fri 20:55 UTC -> Sun 22:05 UTC)."""
        wd = now_dt.weekday()
        hm = now_dt.hour * 60 + now_dt.minute
        if wd == 5:
            return False
        if wd == 4 and hm >= 20 * 60 + 55:
            return False
        if wd == 6 and hm < 22 * 60 + 5:
            return False
        return True

    def _server_offset_seconds(
        self,
        mt5: Any,
        symbols: list[str],
        *,
        now_dt: datetime | None = None,
    ) -> float:
        """Calibrate broker server time minus UTC without being fooled by stale/weekend ticks.

        CRITICAL SAFETY: On weekends or closed market sessions, `symbol_info_tick(EURUSDz).time`
        returns Friday's closing tick (13-48h stale). Subtracting that negative delta would shift
        Thursday trades forward onto Friday. We therefore:
          1. Prefer 24/7 crypto symbols on the broker (e.g. BTCUSDz/BTCUSD) which tick live 24/7.
          2. Only trust FX/metals ticks during active Mon-Fri FX market hours.
          3. Require a strict freshness residual (<= 120s from a 30-min timezone boundary) and
             realistic broker timezone bounds ([-12h, +14h]).
          4. Fall back to the last verified live offset or 0.0 (UTC, exact for Exness).
        """
        dt_now = now_dt or datetime.now(UTC)
        now_utc = dt_now.timestamp()

        def _try_tick(sym_name: str) -> float | None:
            if not sym_name:
                return None
            tick = mt5.symbol_info_tick(sym_name)
            if tick is None or float(getattr(tick, "time", 0) or 0) <= 0:
                return None
            raw = float(tick.time) - now_utc
            # Real broker UTC offsets are always within [-12h, +14h]
            if raw < -12.0 * 3600.0 - 180.0 or raw > 14.0 * 3600.0 + 180.0:
                return None
            snapped = round(raw / 1800.0) * 1800.0
            # Freshness check: a live tick is within 120s of a valid 30-minute timezone multiple
            if abs(raw - snapped) > 120.0:
                return None
            return snapped

        # 1. Check 24/7 crypto ticks first (valid even on Saturday/Sunday)
        for crypto_cand in ("BTCUSDz", "BTCUSD", "BTCUSDm", "ETHUSDz", "ETHUSD"):
            off = _try_tick(crypto_cand)
            if off is not None:
                self._cached_server_offset = off
                return off

        # 2. Only calibrate from FX/metals/indices during active weekday FX hours
        if self._is_fx_market_open_utc(dt_now):
            for sym in symbols:
                off = _try_tick(sym)
                if off is not None:
                    self._cached_server_offset = off
                    return off

        # 3. Use last verified live offset if available, otherwise UTC (0.0, exact for Exness)
        if self._cached_server_offset is not None:
            return self._cached_server_offset
        return 0.0

    def _load_trade_reasons(self) -> dict[int, tuple[str, str]]:
        """Read structured EA grades & entry rationales from MT5 Common\\Files\\jervis_trade_reasons.log."""
        out: dict[int, tuple[str, str]] = {}
        if self._common_files_dir is None:
            return out
        log_path = self._common_files_dir / "jervis_trade_reasons.log"
        if not log_path.exists():
            return out
        try:
            for raw_line in log_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = raw_line.strip()
                if not stripped:
                    continue
                if "\t" in stripped:
                    parts = stripped.split("\t")
                    if len(parts) < 4:
                        continue
                    try:
                        ticket = int(parts[0])
                    except ValueError:
                        continue
                    grade = parts[1].strip()
                    reason = parts[3].strip()
                elif "|" in stripped:
                    # Backward-compatible parser for legacy v3 pipe-delimited scalper logs:
                    # ticket|bot_id|symbol|engine|grade|rationale
                    parts = stripped.split("|")
                    if len(parts) < 6:
                        continue
                    try:
                        ticket = int(parts[0])
                    except ValueError:
                        continue
                    grade = parts[4].strip()
                    reason = parts[5].strip()
                else:
                    continue
                if ticket > 0 and (grade or reason):
                    out[ticket] = (grade, reason)
        except OSError:
            return out
        return out

    @staticmethod
    def _parse_comment_details(comment: str) -> tuple[str, str, str]:
        """Extract (confidence_grade, engine, entry_reason) from EA comment when log is absent."""
        txt = (comment or "").strip()
        if not txt:
            return "", "", ""
        up = txt.upper()
        engine = ""
        for eng_kw, eng_name in (
            ("ASIA_GOLD", "asia_gold_volexp"),
            ("LONDON_JPY", "london_jpy_volexp"),
            ("NY_VOLEXP", "ny_volexp"),
            ("VOLEXP", "ny_volexp"),
            ("CRABEL", "crabel"),
            ("CONNORS", "connors"),
            ("DONCHIAN", "h1_donchian"),
            ("SWEEP", "sweep"),
            ("PULLBACK", "pullback"),
            ("VWAP", "vwap_pullback"),
            ("ORB", "orb"),
            ("PREMARKET", "premarket"),
            ("ENGULF", "engulfing"),
            ("BOS", "bos_structure"),
        ):
            if eng_kw in up:
                engine = eng_name
                break
        m = _GRADE_RE.search(up)
        grade = m.group(1) if m else ""
        return grade, engine, txt

    def get_account_state(self) -> AccountState:
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return AccountState(
                    account_id="MT5-DISCONNECTED",
                    venue=self.venue_id,
                    connected=False,
                    algo_trading_enabled=False,
                    balance=0.0,
                    equity=0.0,
                    updated_at=utc_now_iso(),
                )
            acct = mt5.account_info()
            term = mt5.terminal_info()
            if acct is None:
                return AccountState(
                    account_id="MT5-UNAVAILABLE",
                    venue=self.venue_id,
                    connected=False,
                    algo_trading_enabled=False,
                    balance=0.0,
                    equity=0.0,
                    updated_at=utc_now_iso(),
                )

            balance = float(getattr(acct, "balance", 0.0))
            equity = float(getattr(acct, "equity", balance))
            margin_used = float(getattr(acct, "margin", 0.0))
            margin_free = float(getattr(acct, "margin_free", equity))
            floating = float(getattr(acct, "profit", equity - balance))
            self._peak_equity = max(self._peak_equity, equity, balance)

            # Compute realized PnL today & this week from recent deals (avoid 180-day IPC every 1.5s)
            now_utc = datetime.now(UTC)
            day_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            week_start = day_start - timedelta(days=day_start.weekday())
            now_mono = time.monotonic()
            need_deposit_sync = (self._last_deposit_sync_mono <= 0.0) or ((now_mono - self._last_deposit_sync_mono) >= 300.0)
            query_start = (
                now_utc - timedelta(days=self._history_days)
                if need_deposit_sync
                else (week_start - timedelta(days=1))
            )
            deals = mt5.history_deals_get(query_start, now_utc + timedelta(days=2)) or ()
            deal_balance = int(getattr(mt5, "DEAL_TYPE_BALANCE", 2))
            sample_syms: list[str] = []
            for d in reversed(deals):
                sym = str(getattr(d, "symbol", ""))
                if sym:
                    sample_syms.append(sym)
                    break
            srv_offset = self._server_offset_seconds(mt5, sample_syms)

            daily_realized = 0.0
            weekly_realized = 0.0
            deposit_sum = 0.0
            for d in deals:
                dtype = int(getattr(d, "type", -1))
                if dtype == deal_balance:
                    if need_deposit_sync:
                        p_val = float(getattr(d, "profit", 0.0))
                        if p_val > 0:
                            deposit_sum += p_val
                    continue
                entry_flag = int(getattr(d, "entry", -1))
                if entry_flag == 0:
                    net = float(getattr(d, "commission", 0.0)) + float(getattr(d, "fee", 0.0))
                elif entry_flag in (1, 2, 3):  # DEAL_ENTRY_OUT / INOUT / OUT_BY
                    net = (
                        float(getattr(d, "profit", 0.0))
                        + float(getattr(d, "commission", 0.0))
                        + float(getattr(d, "swap", 0.0))
                        + float(getattr(d, "fee", 0.0))
                    )
                else:
                    continue
                deal_ts = datetime.fromtimestamp(max(0.0, float(getattr(d, "time", 0)) - srv_offset), tz=UTC)
                if deal_ts >= week_start:
                    weekly_realized += net
                if deal_ts >= day_start:
                    daily_realized += net

            if need_deposit_sync:
                self._last_deposit_sync_mono = now_mono
                if deposit_sum > 0:
                    self._initial_deposit = deposit_sum
            day_start_bal = max(1.0, balance - daily_realized)
            week_start_bal = max(1.0, balance - weekly_realized)
            tradeapi_disabled = bool(getattr(term, "tradeapi_disabled", False))
            algo_ok = bool(getattr(term, "trade_allowed", False)) and not tradeapi_disabled
            login_num = int(getattr(acct, "login", 0) or 0)
            return AccountState(
                account_id=str(login_num or "MT5"),
                venue=self.venue_id,
                currency=str(getattr(acct, "currency", "USD")),
                is_demo=int(getattr(acct, "trade_mode", 0)) == 0,
                connected=True,
                balance=balance,
                equity=equity,
                margin_used=margin_used,
                margin_free=margin_free,
                floating_pnl=floating,
                daily_realized_pnl=daily_realized,
                weekly_realized_pnl=weekly_realized,
                day_start_balance=day_start_bal,
                week_start_balance=week_start_bal,
                peak_equity=self._peak_equity,
                algo_trading_enabled=algo_ok,
                broker_server=str(getattr(acct, "server", "") or ""),
                account_login=login_num,
                initial_deposit=self._initial_deposit,
                tradeapi_disabled=tradeapi_disabled,
                updated_at=utc_now_iso(),
            )

    def get_fx_rates(self) -> dict[str, float]:
        rates: dict[str, float] = {}
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return rates
            for base_pair in ("EURUSD", "GBPUSD", "USDJPY", "USDCAD", "USDCHF", "AUDUSD"):
                sym = self._resolve_broker_symbol(mt5, base_pair) or base_pair
                tick = mt5.symbol_info_tick(sym)
                if tick is not None and getattr(tick, "bid", 0.0) > 0:
                    rates[base_pair] = (float(tick.bid) + float(tick.ask)) * 0.5
        return rates

    def get_quote(self, canonical_symbol: str) -> tuple[float, float]:
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return 0.0, 0.0
            sym = self._resolve_broker_symbol(mt5, canonical_symbol) or canonical_symbol
            tick = mt5.symbol_info_tick(sym)
            if tick is None:
                return 0.0, 0.0
            return float(getattr(tick, "bid", 0.0)), float(getattr(tick, "ask", 0.0))

    def list_positions(self) -> list[Position]:
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return []
            acct = mt5.account_info()
            equity = float(getattr(acct, "equity", 100_000.0)) if acct is not None else 100_000.0
            rates = self.get_fx_rates()
            raw_positions = mt5.positions_get() or ()
            sample_syms = [str(getattr(p, "symbol", "")) for p in raw_positions if getattr(p, "symbol", "")]
            srv_offset = self._server_offset_seconds(mt5, sample_syms)
            reasons_map = self._load_trade_reasons()
            out: list[Position] = []
            for p in raw_positions:
                broker_sym = str(getattr(p, "symbol", ""))
                canonical = canonicalize_symbol(broker_sym)
                spec = self.registry.get(canonical)
                direction = Direction.BUY if int(getattr(p, "type", 0)) == 0 else Direction.SELL
                volume = float(getattr(p, "volume", 0.0))
                entry = float(getattr(p, "price_open", 0.0))
                current = float(getattr(p, "price_current", entry))
                sl = float(getattr(p, "sl", 0.0))
                tp = float(getattr(p, "tp", 0.0))
                profit = float(getattr(p, "profit", 0.0))
                swap = float(getattr(p, "swap", 0.0))
                magic = int(getattr(p, "magic", 0))
                comment = str(getattr(p, "comment", ""))
                risk_usd = 0.0
                if sl > 0.0:
                    is_risk_side = (direction is Direction.BUY and sl < entry) or (
                        direction is Direction.SELL and sl > entry
                    )
                    if is_risk_side:
                        try:
                            otype = (
                                getattr(mt5, "ORDER_TYPE_BUY", 0)
                                if direction is Direction.BUY
                                else getattr(mt5, "ORDER_TYPE_SELL", 1)
                            )
                            calc_fn = getattr(mt5, "order_calc_profit", None)
                            calc_val = calc_fn(otype, broker_sym, volume, entry, sl) if callable(calc_fn) else None
                            if calc_val is not None:
                                risk_usd = abs(float(calc_val))
                        except Exception:
                            risk_usd = 0.0
                        if risk_usd <= 0.0:
                            risk_usd = self.registry.compute_risk_usd(
                                canonical,
                                entry_price=entry,
                                stop_loss=sl,
                                quantity=volume,
                                fx_rates=rates,
                                direction=direction,
                            )
                notional = self.registry.compute_notional_usd(
                    canonical, mark_price=current, quantity=volume, fx_rates=rates
                )
                open_ts = (
                    datetime.fromtimestamp(max(0.0, float(getattr(p, "time", 0)) - srv_offset), tz=UTC)
                    .isoformat()
                    .replace("+00:00", "Z")
                )
                ticket_int = int(getattr(p, "ticket", 0) or 0)
                pos_id = str(ticket_int)
                unrealized = profit + swap
                r_now = (unrealized / risk_usd) if risk_usd > 1e-6 else 0.0
                prev_fav, prev_adv = self._excursion_cache.get(pos_id, (0.0, 0.0))
                peak_fav = max(prev_fav, max(0.0, r_now))
                peak_adv = max(prev_adv, abs(min(0.0, r_now)))
                self._excursion_cache[pos_id] = (peak_fav, peak_adv)
                c_grade, c_eng, c_reason = self._parse_comment_details(comment)
                log_grade, log_reason = reasons_map.get(ticket_int, ("", ""))
                out.append(
                    Position(
                        position_id=pos_id,
                        venue=self.venue_id,
                        bot_id=self._classify_bot(magic, comment, canonical),
                        canonical_symbol=canonical,
                        broker_symbol=broker_sym,
                        asset_class=spec.asset_class,
                        direction=direction,
                        quantity=volume,
                        entry_price=entry,
                        current_price=current,
                        stop_loss=sl,
                        take_profit=tp,
                        unrealized_pnl=unrealized,
                        risk_usd=risk_usd,
                        risk_pct=(risk_usd / max(equity, 1.0)) * 100.0,
                        notional_usd=notional,
                        open_time=open_ts,
                        magic=magic,
                        comment=comment,
                        swap=swap,
                        digits=spec.digits,
                        initial_stop_loss=sl,
                        peak_favorable_r=peak_fav,
                        peak_adverse_r=peak_adv,
                        engine=c_eng,
                        confidence_grade=log_grade or c_grade,
                        entry_reason=log_reason or c_reason,
                    )
                )
            return out

    def list_pending_orders(self) -> list[PendingOrder]:
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return []
            raw_orders = mt5.orders_get() or ()
            out: list[PendingOrder] = []
            for o in raw_orders:
                broker_sym = str(getattr(o, "symbol", ""))
                canonical = canonicalize_symbol(broker_sym)
                otype = int(getattr(o, "type", 0))
                direction = Direction.BUY if otype in (0, 2, 4, 6) else Direction.SELL
                magic = int(getattr(o, "magic", 0))
                comment = str(getattr(o, "comment", ""))
                out.append(
                    PendingOrder(
                        order_id=str(getattr(o, "ticket", "")),
                        venue=self.venue_id,
                        bot_id=self._classify_bot(magic, comment, canonical),
                        canonical_symbol=canonical,
                        broker_symbol=broker_sym,
                        direction=direction,
                        order_type=str(otype),
                        quantity=float(getattr(o, "volume_current", 0.0)),
                        price=float(getattr(o, "price_open", 0.0)),
                        stop_loss=float(getattr(o, "sl", 0.0)),
                        take_profit=float(getattr(o, "tp", 0.0)),
                    )
                )
            return out

    def execute_market_order(self, intent: OrderIntent, quantity: float) -> ExecutionReport:
        if not self.is_armed:
            return ExecutionReport(
                ok=False,
                client_order_id=intent.client_order_id,
                venue=self.venue_id,
                message="MT5VenueAdapter is in READ-ONLY safety mode (not armed for live orders)",
            )
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return ExecutionReport(
                    ok=False,
                    client_order_id=intent.client_order_id,
                    venue=self.venue_id,
                    message="MT5 disconnected",
                )
            sym = self._resolve_broker_symbol(mt5, intent.canonical_symbol)
            if not sym:
                return ExecutionReport(
                    ok=False,
                    client_order_id=intent.client_order_id,
                    venue=self.venue_id,
                    message=f"MT5 symbol '{intent.canonical_symbol}' not found",
                )
            term_info = mt5.terminal_info()
            if term_info is not None:
                if getattr(term_info, "tradeapi_disabled", False):
                    return ExecutionReport(
                        ok=False,
                        client_order_id=intent.client_order_id,
                        venue=self.venue_id,
                        message="MT5 blocks external Python trades (tradeapi_disabled=True)",
                    )
                if not getattr(term_info, "trade_allowed", True):
                    return ExecutionReport(
                        ok=False,
                        client_order_id=intent.client_order_id,
                        venue=self.venue_id,
                        message="MT5 Algo Trading is OFF (trade_allowed=False)",
                    )
            sym_info = mt5.symbol_info(sym)
            v_min = float(getattr(sym_info, "volume_min", 0.01) or 0.01) if sym_info else 0.01
            v_max = float(getattr(sym_info, "volume_max", 1000.0) or 1000.0) if sym_info else 1000.0
            v_step = float(getattr(sym_info, "volume_step", 0.01) or 0.01) if sym_info else 0.01
            v_prec = self._step_precision(v_step)
            norm_vol = round(math.floor((float(quantity) + 1e-12) / v_step) * v_step, v_prec)
            if norm_vol < v_min:
                return ExecutionReport(
                    ok=False,
                    client_order_id=intent.client_order_id,
                    venue=self.venue_id,
                    message=f"Normalized volume {norm_vol} below broker min lot {v_min} for {sym}",
                )
            if norm_vol > v_max:
                norm_vol = round(math.floor(v_max / v_step) * v_step, v_prec)

            otype = mt5.ORDER_TYPE_BUY if intent.direction is Direction.BUY else mt5.ORDER_TYPE_SELL
            point = float(getattr(sym_info, "point", 0.00001) or 0.00001) if sym_info else 0.00001
            stops_lvl = int(getattr(sym_info, "trade_stops_level", 0) or 0) if sym_info else 0
            min_clear = (stops_lvl + 2) * point
            magic = _BOT_TO_MAGIC.get(intent.bot_id, 26092900)

            last_res: Any = None
            for fm in self._filling_candidates(mt5, sym_info):
                tick = mt5.symbol_info_tick(sym)
                if tick is None:
                    return ExecutionReport(
                        ok=False,
                        client_order_id=intent.client_order_id,
                        venue=self.venue_id,
                        message=f"No live tick for {sym}",
                    )
                price = float(tick.ask if intent.direction is Direction.BUY else tick.bid)
                opp = float(tick.bid if intent.direction is Direction.BUY else tick.ask)
                sl_val = self._round_price_to_tick(float(intent.stop_loss), sym_info) if intent.stop_loss > 0 else 0.0
                if sl_val > 0.0:
                    if intent.direction is Direction.BUY and sl_val >= opp - min_clear:
                        sl_val = self._round_price_to_tick(opp - min_clear, sym_info)
                    elif intent.direction is Direction.SELL and sl_val <= opp + min_clear:
                        sl_val = self._round_price_to_tick(opp + min_clear, sym_info)
                tp_val = self._round_price_to_tick(float(intent.take_profit), sym_info) if intent.take_profit > 0 else 0.0
                req = {
                    "action": mt5.TRADE_ACTION_DEAL,
                    "symbol": sym,
                    "volume": norm_vol,
                    "type": otype,
                    "price": price,
                    "sl": sl_val,
                    "tp": tp_val,
                    "deviation": 25,
                    "magic": magic,
                    "comment": f"JervisOS:{intent.engine_name[:12]}",
                    "type_time": getattr(mt5, "ORDER_TIME_GTC", 0),
                    "type_filling": fm,
                }
                res = mt5.order_send(req)
                last_res = res
                if res is None:
                    break
                rc = int(getattr(res, "retcode", -1))
                if rc in (10008, 10009, 10010):
                    pos_id_str = str(getattr(res, "order", 0) or getattr(res, "deal", 0) or "")
                    return ExecutionReport(
                        ok=True,
                        client_order_id=intent.client_order_id,
                        venue=self.venue_id,
                        position_id=pos_id_str,
                        filled_quantity=float(getattr(res, "volume", norm_vol) or norm_vol),
                        fill_price=float(getattr(res, "price", price) or price),
                        message=f"MT5 filled retcode={rc}",
                    )
                if rc not in (10030, 10004):
                    break
            return ExecutionReport(
                ok=False,
                client_order_id=intent.client_order_id,
                venue=self.venue_id,
                message=f"MT5 order_send failed retcode={getattr(last_res, 'retcode', 'NONE')}",
            )

    def modify_position_sl_tp(
        self,
        position_id: str,
        *,
        stop_loss: float,
        take_profit: float | None = None,
        reason: str = "",
    ) -> ExecutionReport:
        if not self.is_armed:
            return ExecutionReport(
                ok=False,
                client_order_id=f"mod_{position_id}",
                venue=self.venue_id,
                position_id=position_id,
                message="MT5VenueAdapter is READ-ONLY (unarmed); SL modify skipped",
            )
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"mod_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message="MT5 disconnected",
                )
            term_info = mt5.terminal_info()
            if term_info is not None:
                if getattr(term_info, "tradeapi_disabled", False):
                    return ExecutionReport(
                        ok=False,
                        client_order_id=f"mod_{position_id}",
                        venue=self.venue_id,
                        position_id=position_id,
                        message="MT5 blocks external Python trades (tradeapi_disabled=True)",
                    )
                if not getattr(term_info, "trade_allowed", True):
                    return ExecutionReport(
                        ok=False,
                        client_order_id=f"mod_{position_id}",
                        venue=self.venue_id,
                        position_id=position_id,
                        message="MT5 Algo Trading is OFF (trade_allowed=False)",
                    )
            try:
                ticket = int(position_id)
            except (TypeError, ValueError):
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"mod_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message=f"Invalid numeric MT5 ticket '{position_id}'",
                )
            raw = mt5.positions_get(ticket=ticket) or ()
            if not raw:
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"mod_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message=f"MT5 ticket {ticket} not found",
                )
            p = raw[0]
            sym = str(p.symbol)
            sym_info = mt5.symbol_info(sym)
            tick = mt5.symbol_info_tick(sym)
            point = float(getattr(sym_info, "point", 0.00001) or 0.00001) if sym_info else 0.00001
            stops_lvl = int(getattr(sym_info, "trade_stops_level", 0) or 0) if sym_info else 0
            freeze_lvl = int(getattr(sym_info, "trade_freeze_level", 0) or 0) if sym_info else 0
            min_clear = (max(stops_lvl, freeze_lvl) + 2) * point
            is_buy = int(getattr(p, "type", 0)) == 0
            sl_val = self._round_price_to_tick(float(stop_loss), sym_info) if stop_loss > 0 else 0.0
            if sl_val > 0.0 and tick is not None:
                if is_buy and sl_val >= float(tick.bid) - min_clear:
                    sl_val = self._round_price_to_tick(float(tick.bid) - min_clear, sym_info)
                elif (not is_buy) and sl_val <= float(tick.ask) + min_clear:
                    sl_val = self._round_price_to_tick(float(tick.ask) + min_clear, sym_info)
            tp_raw = float(p.tp) if take_profit is None else float(take_profit)
            tp_val = self._round_price_to_tick(tp_raw, sym_info) if tp_raw > 0 else 0.0
            req = {
                "action": getattr(mt5, "TRADE_ACTION_SLTP", 6),
                "symbol": sym,
                "position": ticket,
                "sl": sl_val,
                "tp": tp_val,
                "magic": int(p.magic),
                "comment": f"JervisOS:{reason[:16]}",
            }
            res = mt5.order_send(req)
            rc = int(getattr(res, "retcode", -1)) if res is not None else -1
            ok = res is not None and rc in (10008, 10009, 10025)
            return ExecutionReport(
                ok=ok,
                client_order_id=f"mod_{position_id}",
                venue=self.venue_id,
                position_id=position_id,
                filled_quantity=float(p.volume) if ok else 0.0,
                fill_price=sl_val if ok else 0.0,
                message=f"MT5 SL/TP modify retcode={rc if res is not None else 'NONE'}",
            )

    def force_resync_history(self) -> list[ClosedTrade]:
        """Force a complete 180-day MT5 trade history resync (used by Sync button & startup)."""
        with self._lock:
            self._seen_closed_positions.clear()
            self._initial_history_synced = False
            return self.drain_closed_trades(lookback_days=self._history_days)

    def drain_closed_trades(self, *, lookback_days: int | None = None) -> list[ClosedTrade]:
        """Reconstruct closed round-trip MT5 positions (full 180-day history on first sync, then 7-day incremental)."""
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return []
            now = datetime.now(UTC)
            days = (
                lookback_days
                if lookback_days is not None
                else (self._history_days if not self._initial_history_synced else 7)
            )
            since = now - timedelta(days=max(1, int(days)))
            deals = mt5.history_deals_get(since, now + timedelta(days=2)) or ()
            self._initial_history_synced = True
            if not deals:
                return []

            deal_buy = int(getattr(mt5, "DEAL_TYPE_BUY", 0))
            deal_sell = int(getattr(mt5, "DEAL_TYPE_SELL", 1))
            by_pos: dict[int, list[Any]] = {}
            sample_syms: list[str] = []
            for d in deals:
                dtype = int(getattr(d, "type", -1))
                pid = int(getattr(d, "position_id", 0) or 0)
                if pid > 0 and dtype in (deal_buy, deal_sell):
                    by_pos.setdefault(pid, []).append(d)
                    sym = str(getattr(d, "symbol", ""))
                    if sym and len(sample_syms) < 3 and sym not in sample_syms:
                        sample_syms.append(sym)

            srv_offset = self._server_offset_seconds(mt5, sample_syms)
            reasons_map = self._load_trade_reasons()
            open_tickets = {int(getattr(p, "ticket", 0)) for p in (mt5.positions_get() or ())}
            rates = self.get_fx_rates()
            reconstructed: list[ClosedTrade] = []

            for pid, pdeals in sorted(by_pos.items()):
                pid_str = str(pid)
                if pid in open_tickets or pid_str in self._seen_closed_positions:
                    continue
                pdeals.sort(
                    key=lambda x: (int(getattr(x, "time_msc", 0)), int(getattr(x, "ticket", 0)))
                )
                ins = [d for d in pdeals if int(getattr(d, "entry", -1)) == 0]
                outs = [d for d in pdeals if int(getattr(d, "entry", -1)) in (1, 2, 3)]
                if outs and not ins:
                    try:
                        full_pos_deals = mt5.history_deals_get(position=pid) or ()
                        if full_pos_deals:
                            pdeals = sorted(
                                [
                                    d
                                    for d in full_pos_deals
                                    if int(getattr(d, "type", -1)) in (deal_buy, deal_sell)
                                ],
                                key=lambda x: (int(getattr(x, "time_msc", 0)), int(getattr(x, "ticket", 0))),
                            )
                            ins = [d for d in pdeals if int(getattr(d, "entry", -1)) == 0]
                            outs = [d for d in pdeals if int(getattr(d, "entry", -1)) in (1, 2, 3)]
                    except Exception:
                        pass
                if not ins or not outs:
                    continue

                in_vol = sum(float(getattr(d, "volume", 0.0)) for d in ins)
                out_vol = sum(float(getattr(d, "volume", 0.0)) for d in outs)
                if in_vol <= 1e-9 or out_vol <= 1e-9:
                    continue

                entry_px = sum(
                    float(getattr(d, "price", 0.0)) * float(getattr(d, "volume", 0.0)) for d in ins
                ) / in_vol
                exit_px = sum(
                    float(getattr(d, "price", 0.0)) * float(getattr(d, "volume", 0.0)) for d in outs
                ) / out_vol

                first_in = ins[0]
                last_out = outs[-1]
                broker_sym = str(getattr(first_in, "symbol", ""))
                canonical = canonicalize_symbol(broker_sym)
                spec = self.registry.get(canonical)
                direction = Direction.BUY if int(getattr(first_in, "type", 0)) == deal_buy else Direction.SELL
                magic = int(getattr(first_in, "magic", 0))
                if magic == 0:
                    for d in pdeals:
                        m = int(getattr(d, "magic", 0))
                        if m != 0:
                            magic = m
                            break
                comment = str(getattr(first_in, "comment", "") or "").strip()
                if not comment:
                    for d in pdeals:
                        c = str(getattr(d, "comment", "") or "").strip()
                        if c:
                            comment = c
                            break

                gross = sum(float(getattr(d, "profit", 0.0)) for d in pdeals)
                comm = sum(float(getattr(d, "commission", 0.0)) for d in pdeals)
                swap = sum(float(getattr(d, "swap", 0.0)) for d in pdeals)
                fee = sum(float(getattr(d, "fee", 0.0)) for d in pdeals)
                net = gross + comm + swap + fee

                # Recover initial SL/TP from earliest history order
                init_sl = 0.0
                init_tp = 0.0
                try:
                    h_orders = mt5.history_orders_get(position=pid) or ()
                    if h_orders:
                        ordered_h = sorted(h_orders, key=lambda o: int(getattr(o, "time_setup", 0)))
                        for ord_item in ordered_h:
                            sl_v = float(getattr(ord_item, "sl", 0.0) or 0.0)
                            tp_v = float(getattr(ord_item, "tp", 0.0) or 0.0)
                            if init_sl == 0.0 and sl_v > 0.0:
                                init_sl = sl_v
                            if init_tp == 0.0 and tp_v > 0.0:
                                init_tp = tp_v
                            if init_sl > 0.0 and init_tp > 0.0:
                                break
                except Exception:
                    pass

                risk_usd = self.registry.compute_risk_usd(
                    canonical,
                    entry_price=entry_px,
                    stop_loss=init_sl,
                    quantity=in_vol,
                    fx_rates=rates,
                    direction=direction,
                )
                # Prefer pure price-distance R when initial SL is on the risk side (exact MT5 dashboard parity)
                r_mult: float
                if init_sl > 0.0:
                    risk_dist = (
                        (entry_px - init_sl) if direction is Direction.BUY else (init_sl - entry_px)
                    )
                    if risk_dist > 1e-9:
                        move = (
                            (exit_px - entry_px) if direction is Direction.BUY else (entry_px - exit_px)
                        )
                        r_mult = move / risk_dist
                    else:
                        r_mult = net / (risk_usd if risk_usd > 1e-6 else max(abs(net), 100.0))
                else:
                    r_mult = net / (risk_usd if risk_usd > 1e-6 else max(abs(net), 100.0))

                risk_denom = risk_usd if risk_usd > 1e-6 else max(abs(net), 100.0)
                peak_fav, peak_adv = self._excursion_cache.pop(pid_str, (0.0, 0.0))
                mfe_r = max(peak_fav, max(0.0, r_mult))
                mae_r = max(peak_adv, abs(min(0.0, r_mult)))
                mfe_cap = (r_mult / mfe_r) if mfe_r > 1e-6 else 0.0

                t_in = max(0.0, float(getattr(first_in, "time", 0)) - srv_offset)
                t_out = max(0.0, float(getattr(last_out, "time", t_in)) - srv_offset)
                open_iso = datetime.fromtimestamp(t_in, tz=UTC).isoformat().replace("+00:00", "Z")
                close_iso = datetime.fromtimestamp(t_out, tz=UTC).isoformat().replace("+00:00", "Z")

                c_grade, c_eng, c_reason = self._parse_comment_details(comment)
                log_grade, log_reason = reasons_map.get(pid, ("", ""))
                if not log_grade and not log_reason:
                    in_ord = int(getattr(first_in, "order", 0) or 0)
                    log_grade, log_reason = reasons_map.get(in_ord, ("", ""))

                self._seen_closed_positions.add(pid_str)
                reconstructed.append(
                    ClosedTrade(
                        trade_id=f"mt5_{pid_str}",
                        position_id=pid_str,
                        venue=self.venue_id,
                        bot_id=self._classify_bot(magic, comment, canonical),
                        canonical_symbol=canonical,
                        broker_symbol=broker_sym,
                        asset_class=spec.asset_class,
                        direction=direction,
                        quantity=round(in_vol, 4),
                        entry_price=entry_px,
                        exit_price=exit_px,
                        stop_loss=init_sl,
                        take_profit=init_tp,
                        gross_pnl=gross,
                        commission=comm + fee,
                        swap=swap,
                        net_pnl=net,
                        risk_usd=risk_denom,
                        r_multiple=r_mult,
                        mae_r=mae_r,
                        mfe_r=mfe_r,
                        mfe_capture=mfe_cap,
                        open_time=open_iso,
                        close_time=close_iso,
                        hold_seconds=float(max(0.0, t_out - t_in)),
                        close_reason=str(getattr(last_out, "comment", "MT5_CLOSED") or "MT5_CLOSED"),
                        engine=c_eng,
                        confidence_grade=log_grade or c_grade,
                        entry_reason=log_reason or c_reason,
                        magic=magic,
                        comment=comment,
                        digits=spec.digits,
                    )
                )
            return reconstructed

    def get_ohlcv_bars(
        self,
        canonical_symbol: str,
        timeframe: str = "H1",
        count: int = 120,
        *,
        before_ts: float | None = None,
        include_forming: bool = True,
    ) -> list[dict[str, float]]:
        """Read real M1..MN1 OHLCV bars directly from MetaTrader 5, with optional before_ts pagination."""
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return []
            sym = self._resolve_broker_symbol(mt5, canonical_symbol)
            if not sym:
                return []
            tf_key = timeframe.upper().strip()
            tf_map = {
                "M1": getattr(mt5, "TIMEFRAME_M1", 1),
                "M5": getattr(mt5, "TIMEFRAME_M5", 5),
                "M15": getattr(mt5, "TIMEFRAME_M15", 15),
                "M30": getattr(mt5, "TIMEFRAME_M30", 30),
                "H1": getattr(mt5, "TIMEFRAME_H1", 16385),
                "H4": getattr(mt5, "TIMEFRAME_H4", 16388),
                "D1": getattr(mt5, "TIMEFRAME_D1", 16408),
                "W1": getattr(mt5, "TIMEFRAME_W1", 32769),
                "MN1": getattr(mt5, "TIMEFRAME_MN1", 49153),
            }
            tf_sec_map = {
                "M1": 60,
                "M5": 300,
                "M15": 900,
                "M30": 1800,
                "H1": 3600,
                "H4": 14400,
                "D1": 86400,
                "W1": 604800,
                "MN1": 2592000,
            }
            tf = tf_map.get(tf_key, getattr(mt5, "TIMEFRAME_H1", 16385))
            n_req = max(10, min(int(count), 2000))
            srv_offset = self._server_offset_seconds(mt5, [sym])
            if before_ts is not None and before_ts > 0:
                step_sec = tf_sec_map.get(tf_key, 3600)
                dt_end = datetime.fromtimestamp(max(1.0, float(before_ts) + srv_offset - step_sec), tz=UTC)
                rates = mt5.copy_rates_from(sym, tf, dt_end, n_req)
            else:
                start_pos = 0 if include_forming else 1
                rates = mt5.copy_rates_from_pos(sym, tf, start_pos, n_req)
            if rates is None or len(rates) == 0:
                return []
            bars: list[dict[str, float]] = []
            for row in rates:
                bar_ts = max(0.0, float(row["time"]) - srv_offset)
                if before_ts is not None and bar_ts >= float(before_ts):
                    continue
                bars.append(
                    {
                        "open": float(row["open"]),
                        "high": float(row["high"]),
                        "low": float(row["low"]),
                        "close": float(row["close"]),
                        "volume": float(row["tick_volume"]) if "tick_volume" in row.dtype.names else 0.0,
                        "ts": bar_ts,
                    }
                )
            return bars

    @staticmethod
    def _compute_close_volume(
        *,
        pos_volume: float,
        percent: float,
        sym_info: Any,
    ) -> tuple[float, float, str]:
        """Normalize partial or full close lot size against broker volume_min/volume_step."""
        v_min = float(getattr(sym_info, "volume_min", 0.01) or 0.01) if sym_info else 0.01
        v_max = float(getattr(sym_info, "volume_max", 1000.0) or 1000.0) if sym_info else 1000.0
        v_step = float(getattr(sym_info, "volume_step", 0.01) or 0.01) if sym_info else 0.01
        precision = MT5VenueAdapter._step_precision(v_step)

        if percent >= 99.99:
            return round(pos_volume, precision), 0.0, ""
        target = pos_volume * (max(0.0, min(100.0, float(percent))) / 100.0)
        if target >= pos_volume - (v_step * 0.5):
            return round(pos_volume, precision), 0.0, ""
        norm = round(round(target / v_step) * v_step, precision)
        if norm < v_min:
            return 0.0, pos_volume, f"Partial volume ({norm:.{precision}f}) is below minimum lot ({v_min})."
        if norm > v_max:
            norm = round(math.floor(v_max / v_step) * v_step, precision)
        remainder = round(pos_volume - norm, precision)
        if 0.0 < remainder < v_min:
            adjusted = round(norm - v_step, precision)
            adj_rem = round(pos_volume - adjusted, precision)
            if adjusted >= v_min and adj_rem >= v_min:
                norm, remainder = adjusted, adj_rem
            else:
                return (
                    0.0,
                    pos_volume,
                    f"Remaining volume ({remainder:.{precision}f}) below minimum lot ({v_min}). Close 100% instead.",
                )
        return norm, max(0.0, remainder), ""

    @staticmethod
    def _filling_candidates(mt5: Any, sym_info: Any) -> list[int]:
        fok = int(getattr(mt5, "ORDER_FILLING_FOK", 0))
        ioc = int(getattr(mt5, "ORDER_FILLING_IOC", 1))
        ret = int(getattr(mt5, "ORDER_FILLING_RETURN", 2))
        mask = int(getattr(sym_info, "filling_mode", 0) or 0) if sym_info is not None else 0
        candidates: list[int] = []
        if mask & 1:
            candidates.append(fok)
        if mask & 2:
            candidates.append(ioc)
        for fb in (ioc, fok, ret):
            if fb not in candidates:
                candidates.append(fb)
        return candidates

    def close_position(
        self,
        position_id: str,
        *,
        percent: float = 100.0,
        reason: str = "",
    ) -> ExecutionReport:
        if not self.is_armed:
            return ExecutionReport(
                ok=False,
                client_order_id=f"close_{position_id}",
                venue=self.venue_id,
                position_id=position_id,
                message="MT5VenueAdapter is READ-ONLY (unarmed). Arm explicitly before live close/flatten.",
            )
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"close_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message="MT5 disconnected",
                )
            term_info = mt5.terminal_info()
            if term_info is not None:
                if getattr(term_info, "tradeapi_disabled", False):
                    return ExecutionReport(
                        ok=False,
                        client_order_id=f"close_{position_id}",
                        venue=self.venue_id,
                        position_id=position_id,
                        message='MT5 blocks external Python trades (Ctrl+O -> Expert Advisors -> uncheck "Disable algorithmic trading via external Python API").',
                    )
                if not getattr(term_info, "trade_allowed", True):
                    return ExecutionReport(
                        ok=False,
                        client_order_id=f"close_{position_id}",
                        venue=self.venue_id,
                        position_id=position_id,
                        message="MT5 Algo Trading is OFF. Press Ctrl+E in MT5 and retry.",
                    )
            try:
                ticket = int(position_id)
            except (TypeError, ValueError):
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"close_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message=f"Invalid numeric MT5 ticket '{position_id}'",
                )
            raw = mt5.positions_get(ticket=ticket) or ()
            if not raw:
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"close_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message=f"MT5 ticket {ticket} not found",
                )
            p = raw[0]
            sym = str(p.symbol)
            tick = mt5.symbol_info_tick(sym)
            if tick is None:
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"close_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message=f"No live tick for {sym}",
                )
            sym_info = mt5.symbol_info(sym)
            vol, rem_vol, vol_err = self._compute_close_volume(
                pos_volume=float(p.volume), percent=percent, sym_info=sym_info
            )
            if vol_err:
                return ExecutionReport(
                    ok=False,
                    client_order_id=f"close_{position_id}",
                    venue=self.venue_id,
                    position_id=position_id,
                    message=vol_err,
                )
            is_buy = int(p.type) == 0
            close_type = mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY
            last_res: Any = None
            for fm in self._filling_candidates(mt5, sym_info):
                live_tk = mt5.symbol_info_tick(sym) or tick
                price = float(live_tk.bid if is_buy else live_tk.ask)
                req = {
                    "action": mt5.TRADE_ACTION_DEAL,
                    "symbol": sym,
                    "volume": vol,
                    "type": close_type,
                    "position": ticket,
                    "price": price,
                    "deviation": 30,
                    "magic": int(p.magic),
                    "comment": f"JervisOS:{reason[:16]}" if reason else ("Jervis partial" if rem_vol > 0 else "Jervis close"),
                    "type_time": mt5.ORDER_TIME_GTC,
                    "type_filling": fm,
                }
                res = mt5.order_send(req)
                last_res = res
                if res is None:
                    break
                rc = int(getattr(res, "retcode", -1))
                if rc in (10008, 10009, 10010):
                    return ExecutionReport(
                        ok=True,
                        client_order_id=f"close_{position_id}",
                        venue=self.venue_id,
                        position_id=position_id,
                        filled_quantity=vol,
                        fill_price=float(getattr(res, "price", price) or price),
                        message=f"MT5 close retcode={rc}",
                    )
                if rc not in (10030, 10004):
                    break
            return ExecutionReport(
                ok=False,
                client_order_id=f"close_{position_id}",
                venue=self.venue_id,
                position_id=position_id,
                message=f"MT5 close rejected retcode={getattr(last_res, 'retcode', 'NONE')}",
            )

    def cancel_order(self, order_id: str, *, reason: str = "") -> bool:
        if not self.is_armed:
            return False
        with self._lock:
            mt5 = self._ensure_connected()
            if mt5 is None:
                return False
            try:
                ord_ticket = int(order_id)
            except (TypeError, ValueError):
                return False
            req = {"action": mt5.TRADE_ACTION_REMOVE, "order": ord_ticket}
            res = mt5.order_send(req)
            return res is not None and int(getattr(res, "retcode", -1)) in (10008, 10009)
