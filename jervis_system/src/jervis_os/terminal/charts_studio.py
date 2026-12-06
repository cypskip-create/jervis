"""Stage 4 Charting Studio: Interactive Chart Annotations, Study Templates (G1/G2/G3),
and Global Macro World Map (MAPS <GO>).

Persists user chart drawings (HLINE, TRENDLINE, FIB, NOTE, MEASURE) per symbol in SQLite
and manages reusable Bloomberg-style study templates (G1, G2, G3, ...).
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..domain.models import utc_now_iso
from ..storage.sqlite_safe import connect_sqlite
from .deep_engines import POLICY_RATES_PCT
from .maritime_map import LiveMaritimeMapEngine
from .market_hub import MarketDataHub
from .news_wire import TerminalNewsWire

DEFAULT_STUDY_TEMPLATES: dict[str, dict[str, Any]] = {
    "G1": {
        "template_id": "G1",
        "name": "G1 · Core Breakout (Jervis)",
        "cstyle": "candles",
        "subpanel": "volume",
        "studies": {
            "ema20": True,
            "ema50": True,
            "ema200": True,
            "donchian": True,
            "bb": False,
            "sr": True,
            "positions": True,
        },
    },
    "G2": {
        "template_id": "G2",
        "name": "G2 · Mean Reversion & Vol",
        "cstyle": "candles",
        "subpanel": "rsi",
        "studies": {
            "ema20": True,
            "ema50": False,
            "ema200": True,
            "donchian": False,
            "bb": True,
            "sr": True,
            "positions": True,
        },
    },
    "G3": {
        "template_id": "G3",
        "name": "G3 · Clean Momentum & MACD",
        "cstyle": "ohlc",
        "subpanel": "macd",
        "studies": {
            "ema20": True,
            "ema50": True,
            "ema200": False,
            "donchian": False,
            "bb": False,
            "sr": False,
            "positions": True,
        },
    },
}

# Natural Earth 1000x480 Equirectangular coordinates (lon [-180,180], lat [-58,82]) with ISO-3 country codes
_WORLD_MACRO_PINS: tuple[dict[str, Any], ...] = (
    {"country": "Kenya (NSE / CBK)", "iso": "KE", "iso3": "KEN", "region": "Africa", "lon": 36.8, "lat": -1.3, "ccy": "KES", "central_bank": "CBK", "index_sym": "NASI", "fx_sym": "USDKES", "inflation_pct": 7.6, "gdp_growth_pct": 5.2, "highlight": True},
    {"country": "Tanzania (BoT)", "iso": "TZ", "iso3": "TZA", "region": "Africa", "lon": 34.9, "lat": -6.4, "ccy": "TZS", "central_bank": "BoT", "policy_override": 6.00, "index_sym": "NASI", "fx_sym": "USDKES", "inflation_pct": 3.1, "gdp_growth_pct": 5.6},
    {"country": "Uganda (BoU)", "iso": "UG", "iso3": "UGA", "region": "Africa", "lon": 32.3, "lat": 1.4, "ccy": "UGX", "central_bank": "BoU", "policy_override": 9.75, "index_sym": "NASI", "fx_sym": "USDKES", "inflation_pct": 3.5, "gdp_growth_pct": 6.0},
    {"country": "South Africa (SARB)", "iso": "ZA", "iso3": "ZAF", "region": "Africa", "lon": 24.5, "lat": -29.0, "ccy": "ZAR", "central_bank": "SARB", "policy_override": 7.50, "index_sym": "XAUUSD", "fx_sym": "DXY", "inflation_pct": 4.4, "gdp_growth_pct": 1.8},
    {"country": "Nigeria (CBN)", "iso": "NG", "iso3": "NGA", "region": "Africa", "lon": 7.5, "lat": 9.1, "ccy": "NGN", "central_bank": "CBN", "policy_override": 26.75, "index_sym": "BRENT", "fx_sym": "DXY", "inflation_pct": 24.2, "gdp_growth_pct": 3.4},
    {"country": "Egypt (CBE)", "iso": "EG", "iso3": "EGY", "region": "Africa", "lon": 31.2, "lat": 27.0, "ccy": "EGP", "central_bank": "CBE", "policy_override": 24.00, "index_sym": "BRENT", "fx_sym": "DXY", "inflation_pct": 18.5, "gdp_growth_pct": 3.8},
    {"country": "Morocco (BAM)", "iso": "MA", "iso3": "MAR", "region": "Africa", "lon": -7.1, "lat": 31.8, "ccy": "MAD", "central_bank": "BAM", "policy_override": 2.75, "index_sym": "EURUSD", "fx_sym": "EURUSD", "inflation_pct": 1.9, "gdp_growth_pct": 3.5},
    {"country": "Ghana (BoG)", "iso": "GH", "iso3": "GHA", "region": "Africa", "lon": -1.0, "lat": 7.9, "ccy": "GHS", "central_bank": "BoG", "policy_override": 27.00, "index_sym": "XAUUSD", "fx_sym": "DXY", "inflation_pct": 21.4, "gdp_growth_pct": 4.2},
    {"country": "United States (Fed)", "iso": "US", "iso3": "USA", "region": "Americas", "lon": -98.5, "lat": 39.5, "ccy": "USD", "central_bank": "FOMC", "index_sym": "SPX500", "fx_sym": "DXY", "inflation_pct": 2.7, "gdp_growth_pct": 2.4},
    {"country": "Canada (BoC)", "iso": "CA", "iso3": "CAN", "region": "Americas", "lon": -106.0, "lat": 58.0, "ccy": "CAD", "central_bank": "BoC", "index_sym": "WTI", "fx_sym": "USDCAD", "inflation_pct": 2.1, "gdp_growth_pct": 1.6},
    {"country": "Brazil (BCB)", "iso": "BR", "iso3": "BRA", "region": "Americas", "lon": -51.9, "lat": -14.2, "ccy": "BRL", "central_bank": "BCB", "policy_override": 12.25, "index_sym": "XAUUSD", "fx_sym": "DXY", "inflation_pct": 4.5, "gdp_growth_pct": 2.6},
    {"country": "United Kingdom (BoE)", "iso": "UK", "iso3": "GBR", "region": "Europe", "lon": -2.4, "lat": 54.4, "ccy": "GBP", "central_bank": "BoE", "index_sym": "UK100", "fx_sym": "GBPUSD", "inflation_pct": 2.5, "gdp_growth_pct": 1.3},
    {"country": "Eurozone (ECB)", "iso": "EU", "iso3": "DEU", "region": "Europe", "lon": 10.5, "lat": 51.1, "ccy": "EUR", "central_bank": "ECB", "index_sym": "DAX40", "fx_sym": "EURUSD", "inflation_pct": 2.3, "gdp_growth_pct": 1.1},
    {"country": "Switzerland (SNB)", "iso": "CH", "iso3": "CHE", "region": "Europe", "lon": 8.2, "lat": 46.8, "ccy": "CHF", "central_bank": "SNB", "index_sym": "XAUUSD", "fx_sym": "USDCHF", "inflation_pct": 1.1, "gdp_growth_pct": 1.5},
    {"country": "UAE / Dubai (CBUAE)", "iso": "AE", "iso3": "ARE", "region": "Asia-Pacific", "lon": 54.4, "lat": 24.4, "ccy": "AED", "central_bank": "CBUAE", "policy_override": 4.40, "index_sym": "BRENT", "fx_sym": "DXY", "inflation_pct": 2.2, "gdp_growth_pct": 4.1},
    {"country": "India (RBI)", "iso": "IN", "iso3": "IND", "region": "Asia-Pacific", "lon": 78.9, "lat": 21.1, "ccy": "INR", "central_bank": "RBI", "policy_override": 6.25, "index_sym": "XAUUSD", "fx_sym": "DXY", "inflation_pct": 4.9, "gdp_growth_pct": 6.6},
    {"country": "China (PBoC)", "iso": "CN", "iso3": "CHN", "region": "Asia-Pacific", "lon": 104.2, "lat": 35.9, "ccy": "CNY", "central_bank": "PBoC", "policy_override": 3.10, "index_sym": "WTI", "fx_sym": "DXY", "inflation_pct": 0.6, "gdp_growth_pct": 4.7},
    {"country": "Japan (BoJ)", "iso": "JP", "iso3": "JPN", "region": "Asia-Pacific", "lon": 138.3, "lat": 36.2, "ccy": "JPY", "central_bank": "BoJ", "index_sym": "NAS100", "fx_sym": "USDJPY", "inflation_pct": 2.4, "gdp_growth_pct": 1.0},
    {"country": "Australia (RBA)", "iso": "AU", "iso3": "AUS", "region": "Asia-Pacific", "lon": 133.8, "lat": -25.3, "ccy": "AUD", "central_bank": "RBA", "index_sym": "XAUUSD", "fx_sym": "AUDUSD", "inflation_pct": 2.8, "gdp_growth_pct": 2.1},
)


_SOVEREIGN_10Y_BASELINE: dict[str, float] = {
    "KE": 12.15,
    "TZ": 12.80,
    "UG": 15.20,
    "ZA": 10.45,
    "NG": 18.90,
    "EG": 21.50,
    "MA": 3.85,
    "GH": 23.40,
    "US": 4.24,
    "CA": 3.84,
    "BR": 13.65,
    "UK": 4.48,
    "EU": 2.42,
    "CH": 0.48,
    "AE": 4.65,
    "IN": 6.82,
    "CN": 1.95,
    "JP": 1.12,
    "AU": 4.38,
}


@dataclass(slots=True)
class ChartAnnotation:
    annotation_id: str
    symbol: str
    timeframe: str
    kind: str  # HLINE | TRENDLINE | FIB | NOTE | MEASURE
    p1_price: float
    p1_idx: int = 0
    p2_price: float | None = None
    p2_idx: int | None = None
    label: str = ""
    color: str = "#ff9900"
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "annotation_id": self.annotation_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "kind": self.kind,
            "p1_price": self.p1_price,
            "p1_idx": self.p1_idx,
            "p2_price": self.p2_price,
            "p2_idx": self.p2_idx,
            "label": self.label,
            "color": self.color,
            "created_at": self.created_at,
        }


class ChartStudioEngine:
    """Manages SQLite-backed chart drawings, G1/G2/G3 templates, and MAPS <GO> global macro view."""

    def __init__(
        self,
        db_path: Path,
        *,
        market_hub: MarketDataHub,
        news_wire: TerminalNewsWire | None = None,
    ) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.market_hub = market_hub
        self.news_wire = news_wire
        self.maritime = LiveMaritimeMapEngine(allow_network=market_hub.allow_network)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return connect_sqlite(self.db_path, timeout=15.0)

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS chart_annotations (
                            annotation_id TEXT PRIMARY KEY,
                            symbol TEXT NOT NULL,
                            timeframe TEXT NOT NULL,
                            kind TEXT NOT NULL,
                            p1_price REAL NOT NULL,
                            p1_idx INTEGER NOT NULL,
                            p2_price REAL,
                            p2_idx INTEGER,
                            label TEXT NOT NULL,
                            color TEXT NOT NULL,
                            created_at TEXT NOT NULL
                        );
                        """
                    )
                    conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_chart_ann_sym ON chart_annotations(symbol, created_at DESC);"
                    )
                    conn.execute(
                        """
                        CREATE TABLE IF NOT EXISTS chart_templates (
                            template_id TEXT PRIMARY KEY,
                            payload_json TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        );
                        """
                    )
            finally:
                conn.close()

    # ------------------------------------------------------------------ Annotations CRUD
    def list_annotations(self, symbol: str, *, timeframe: str = "") -> list[dict[str, Any]]:
        sym = symbol.upper().strip()
        tf = timeframe.upper().strip()
        with self._lock:
            conn = self._connect()
            try:
                if tf:
                    rows = conn.execute(
                        "SELECT * FROM chart_annotations WHERE symbol = ? AND timeframe = ? ORDER BY created_at ASC",
                        (sym, tf),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM chart_annotations WHERE symbol = ? ORDER BY created_at ASC",
                        (sym,),
                    ).fetchall()
            finally:
                conn.close()
        return [dict(r) for r in rows]

    def add_annotation(
        self,
        *,
        symbol: str,
        timeframe: str = "H1",
        kind: str = "HLINE",
        p1_price: float,
        p1_idx: int = 0,
        p2_price: float | None = None,
        p2_idx: int | None = None,
        label: str = "",
        color: str = "#ff9900",
    ) -> dict[str, Any]:
        k = kind.upper().strip()
        if k not in ("HLINE", "TRENDLINE", "FIB", "NOTE", "MEASURE"):
            raise ValueError(f"Unsupported annotation kind '{kind}'")
        ann = ChartAnnotation(
            annotation_id=f"ann_{uuid.uuid4().hex[:10]}",
            symbol=symbol.upper().strip(),
            timeframe=timeframe.upper().strip() or "H1",
            kind=k,
            p1_price=float(p1_price),
            p1_idx=int(p1_idx),
            p2_price=float(p2_price) if p2_price is not None else None,
            p2_idx=int(p2_idx) if p2_idx is not None else None,
            label=label.strip()[:120],
            color=color.strip() or "#ff9900",
        )
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO chart_annotations
                        (annotation_id, symbol, timeframe, kind, p1_price, p1_idx, p2_price, p2_idx, label, color, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ann.annotation_id,
                            ann.symbol,
                            ann.timeframe,
                            ann.kind,
                            ann.p1_price,
                            ann.p1_idx,
                            ann.p2_price,
                            ann.p2_idx,
                            ann.label,
                            ann.color,
                            ann.created_at,
                        ),
                    )
            finally:
                conn.close()
        return ann.to_dict()

    def delete_annotation(self, annotation_id: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    cur = conn.execute("DELETE FROM chart_annotations WHERE annotation_id = ?", (annotation_id,))
                    return cur.rowcount > 0
            finally:
                conn.close()

    def clear_annotations(self, symbol: str) -> int:
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    cur = conn.execute("DELETE FROM chart_annotations WHERE symbol = ?", (symbol.upper().strip(),))
                    return int(cur.rowcount)
            finally:
                conn.close()

    # ------------------------------------------------------------------ Study Templates (G1 / G2 / G3)
    def list_templates(self) -> list[dict[str, Any]]:
        merged = {k: dict(v) for k, v in DEFAULT_STUDY_TEMPLATES.items()}
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT template_id, payload_json FROM chart_templates").fetchall()
            finally:
                conn.close()
        for r in rows:
            try:
                merged[str(r["template_id"]).upper()] = json.loads(str(r["payload_json"]))
            except Exception:
                continue
        return [merged[k] for k in sorted(merged.keys())]

    def upsert_template(
        self,
        *,
        template_id: str,
        name: str,
        cstyle: str,
        subpanel: str,
        studies: dict[str, bool],
    ) -> dict[str, Any]:
        tid = template_id.upper().strip()
        payload = {
            "template_id": tid,
            "name": name.strip() or tid,
            "cstyle": cstyle.lower().strip() if cstyle.lower().strip() in ("candles", "ohlc", "line") else "candles",
            "subpanel": subpanel.lower().strip() if subpanel.lower().strip() in ("volume", "rsi", "macd", "ret") else "volume",
            "studies": {str(k): bool(v) for k, v in studies.items()},
        }
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO chart_templates (template_id, payload_json, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT(template_id) DO UPDATE SET payload_json=excluded.payload_json, updated_at=excluded.updated_at
                        """,
                        (tid, json.dumps(payload), now),
                    )
            finally:
                conn.close()
        return payload

    # ------------------------------------------------------------------ BMAP / MAPS <GO> Global Macro & Maritime Map
    def build_global_maps(self) -> dict[str, Any]:
        """Return geolocated global macro, sovereign yields, FX, equity & live maritime AIS/tanker data for BMAP <GO>."""
        markers: list[dict[str, Any]] = []
        us10_q = self.market_hub.get_quote("US10Y")
        ca10_q = self.market_hub.get_quote("CA10Y")
        ca_pol_q = self.market_hub.get_quote("CA_POL")
        ke364_q = self.market_hub.get_quote("KE_TB364")

        for pin in _WORLD_MACRO_PINS:
            ccy = str(pin["ccy"])
            iso = str(pin["iso"])
            rate = float(pin.get("policy_override", POLICY_RATES_PCT.get(ccy, 4.50)))
            if iso == "KE":
                q_cbr = self.market_hub.get_quote("KE_CBR")
                if q_cbr is not None:
                    rate = q_cbr.price
            elif iso == "CA" and ca_pol_q is not None:
                rate = ca_pol_q.price

            bond_10y = _SOVEREIGN_10Y_BASELINE.get(iso, round(rate + 0.65, 2))
            if iso == "US" and us10_q is not None:
                bond_10y = round(us10_q.price, 3)
            elif iso == "CA" and ca10_q is not None:
                bond_10y = round(ca10_q.price, 3)
            elif iso == "KE" and ke364_q is not None:
                bond_10y = round(ke364_q.price + 2.30, 2)

            idx_q = self.market_hub.get_quote(str(pin["index_sym"]))
            fx_q = self.market_hub.get_quote(str(pin["fx_sym"]))
            infl = float(pin["inflation_pct"])
            real_rate = round(rate - infl, 2) if infl > 0 else 0.0
            lon = float(pin["lon"])
            lat = float(pin["lat"])
            x_proj = round(((lon + 180.0) / 360.0) * 1000.0, 1)
            y_proj = round(((82.0 - max(-58.0, min(82.0, lat))) / 140.0) * 480.0, 1)
            markers.append(
                {
                    "country": pin["country"],
                    "iso": iso,
                    "iso3": pin.get("iso3", ""),
                    "region": pin["region"],
                    "central_bank": pin.get("central_bank", ccy),
                    "highlight": bool(pin.get("highlight", False)),
                    "lon": lon,
                    "lat": lat,
                    "x": x_proj,
                    "y": y_proj,
                    "currency": ccy,
                    "policy_rate_pct": round(rate, 2),
                    "bond_10y_pct": round(bond_10y, 2),
                    "inflation_pct": infl,
                    "real_rate_pct": real_rate,
                    "gdp_growth_pct": pin["gdp_growth_pct"],
                    "benchmark_symbol": pin["index_sym"],
                    "benchmark_price": round(idx_q.price, idx_q.digits) if idx_q else None,
                    "benchmark_chg_pct": round(idx_q.change_pct, 2) if idx_q else 0.0,
                    "fx_symbol": pin["fx_sym"],
                    "fx_price": round(fx_q.price, fx_q.digits) if fx_q else None,
                    "fx_chg_pct": round(fx_q.change_pct, 2) if fx_q else 0.0,
                }
            )

        maritime = self.maritime.build_maritime_overlay(
            market_hub=self.market_hub,
            news_wire=self.news_wire,
        )
        return {
            "projection": "natural_earth_1000x480",
            "markers": markers,
            "flow_corridors": [
                {"from": "KE", "to": "UK", "label": "Nairobi ↔ London (NSE/FX Liquidity)"},
                {"from": "KE", "to": "AE", "label": "Nairobi ↔ Dubai (East Africa Trade)"},
                {"from": "KE", "to": "ZA", "label": "Nairobi ↔ Joburg (Pan-African Capital)"},
                {"from": "UK", "to": "US", "label": "London ↔ New York (G10 Core FX)"},
                {"from": "CA", "to": "US", "label": "Toronto ↔ New York (NA Energy & Bonds)"},
                {"from": "US", "to": "JP", "label": "New York ↔ Tokyo (Yield Carry)"},
                {"from": "AE", "to": "IN", "label": "Dubai ↔ Mumbai (EM Corridor)"},
            ],
            "maritime": maritime,
            "updated_at": utc_now_iso(),
        }
