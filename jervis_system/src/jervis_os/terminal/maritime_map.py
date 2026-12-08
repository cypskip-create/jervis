"""Bloomberg BMAP V / SHIP / TNKS Live Maritime, Oil Tanker AIS & Chokepoint Engine.

Integrates:
  - REAL Live AIS Vessel Telemetry via Digitraffic Marine Open API (no API key required):
      * https://meri.digitraffic.fi/api/ais/v1/locations (live MMSI, GPS lon/lat, SOG knots, COG heading)
      * https://meri.digitraffic.fi/api/ais/v1/vessels (vessel name, shipType Tanker/Cargo, destination, draught)
  - 10 Strategic Global Oil / LNG / Maritime Chokepoints & Energy Ports (Hormuz, Suez, Bab el-Mandeb,
    Malacca, Panama, Cape of Good Hope, Bosporus, Mombasa Port Kenya, Houston Gulf, Rotterdam)
  - Live Geopolitical / Supply Disruption Risk Radar dynamically scored from live NewsWire headlines
  - Global Crude Oil & LNG Tanker Trade Corridors linked to live WTI, Brent & NatGas quotes
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

import httpx

from ..domain.models import utc_now_iso

if TYPE_CHECKING:
    from .market_hub import MarketDataHub
    from .news_wire import TerminalNewsWire


def project_lon_lat(lon: float, lat: float) -> tuple[float, float]:
    """Project WGS84 (lon, lat) onto the 1000x480 Natural Earth equirectangular map viewport."""
    x = round(((lon + 180.0) / 360.0) * 1000.0, 1)
    y = round(((82.0 - max(-58.0, min(82.0, lat))) / 140.0) * 480.0, 1)
    return x, y


_CHOKEPOINTS: tuple[dict[str, Any], ...] = (
    {
        "id": "hormuz",
        "name": "Strait of Hormuz",
        "kind": "OIL_CHOKEPOINT",
        "region": "Middle East",
        "lon": 56.3,
        "lat": 26.6,
        "oil_flow_mbd": 20.5,
        "global_share_pct": 21.0,
        "commodities": "Crude Oil (VLCC), LNG (Qatar)",
        "keywords": ("HORMUZ", "IRAN", "PERSIAN GULF", "GULF TANKER", "OPEC"),
        "note": "World's most critical oil transit chokepoint (~21% global petroleum liquids & 20% LNG).",
    },
    {
        "id": "bab_el_mandeb",
        "name": "Bab el-Mandeb / Red Sea",
        "kind": "OIL_CHOKEPOINT",
        "region": "Middle East & Africa",
        "lon": 43.3,
        "lat": 12.6,
        "oil_flow_mbd": 8.8,
        "global_share_pct": 12.0,
        "commodities": "Crude, Refined Products, Container Trade",
        "keywords": ("RED SEA", "BAB EL-MANDEB", "HOUTHI", "YEMEN", "ADEN"),
        "note": "Southern gateway linking Indian Ocean & East Africa to Suez Canal and Mediterranean.",
    },
    {
        "id": "suez",
        "name": "Suez Canal",
        "kind": "MARITIME_CANAL",
        "region": "Africa & Middle East",
        "lon": 32.3,
        "lat": 30.6,
        "oil_flow_mbd": 5.5,
        "global_share_pct": 12.0,
        "commodities": "Crude, LNG, Grain, Containers",
        "keywords": ("SUEZ", "EGYPT CANAL", "MEDITERRANEAN SHIPPING"),
        "note": "Primary Europe–Asia maritime artery; disruptions reroute tankers via Cape of Good Hope (+14d).",
    },
    {
        "id": "malacca",
        "name": "Strait of Malacca",
        "kind": "OIL_CHOKEPOINT",
        "region": "Asia-Pacific",
        "lon": 101.4,
        "lat": 2.5,
        "oil_flow_mbd": 23.7,
        "global_share_pct": 30.0,
        "commodities": "Middle East & West Africa Crude to China/Japan/Korea",
        "keywords": ("MALACCA", "SINGAPORE STRAIT", "SOUTH CHINA SEA"),
        "note": "Highest volume crude transit chokepoint feeding Northeast Asian refineries.",
    },
    {
        "id": "panama",
        "name": "Panama Canal",
        "kind": "MARITIME_CANAL",
        "region": "Americas",
        "lon": -79.9,
        "lat": 9.1,
        "oil_flow_mbd": 2.1,
        "global_share_pct": 5.0,
        "commodities": "US Gulf LNG, LPG, Grain, Containers",
        "keywords": ("PANAMA CANAL", "GATUN", "DROUGHT CANAL"),
        "note": "Key US Gulf Coast LNG & dry-bulk shortcut to Pacific Basin markets.",
    },
    {
        "id": "cape_good_hope",
        "name": "Cape of Good Hope",
        "kind": "REROUTE_CORRIDOR",
        "region": "Africa",
        "lon": 18.5,
        "lat": -34.4,
        "oil_flow_mbd": 6.2,
        "global_share_pct": 9.0,
        "commodities": "Rerouted VLCC Tankers, Cape-size Dry Bulk",
        "keywords": ("CAPE OF GOOD HOPE", "SOUTH AFRICA PORT", "REROUTE"),
        "note": "Primary alternative tanker route when Red Sea/Suez transit risk rises.",
    },
    {
        "id": "bosporus",
        "name": "Turkish / Bosporus Straits",
        "kind": "OIL_CHOKEPOINT",
        "region": "Europe",
        "lon": 29.1,
        "lat": 41.2,
        "oil_flow_mbd": 3.0,
        "global_share_pct": 3.5,
        "commodities": "Black Sea Crude (CPC/Urals), Grain",
        "keywords": ("BOSPORUS", "BLACK SEA", "TURKISH STRAIT", "UKRAINE GRAIN"),
        "note": "Sole maritime outlet for Black Sea & Caspian CPC crude and grain cargoes.",
    },
    {
        "id": "mombasa",
        "name": "Port of Mombasa (Kenya)",
        "kind": "ENERGY_PORT",
        "region": "Africa",
        "lon": 39.66,
        "lat": -4.05,
        "oil_flow_mbd": 0.4,
        "global_share_pct": 1.2,
        "commodities": "East Africa Refined Fuel (Kipevu Oil Terminal), Tea, Coffee, Containers",
        "keywords": ("MOMBASA", "KPA", "KIPEVU", "KENYA FUEL", "EPRA"),
        "note": "East & Central Africa's premier deep-water gateway & Kipevu Oil Terminal (KOT II).",
    },
    {
        "id": "houston",
        "name": "Houston / US Gulf Terminal",
        "kind": "ENERGY_PORT",
        "region": "Americas",
        "lon": -95.0,
        "lat": 29.7,
        "oil_flow_mbd": 4.2,
        "global_share_pct": 6.0,
        "commodities": "WTI Midland Crude Exports, US LNG",
        "keywords": ("GULF COAST", "HOUSTON", "HURRICANE GULF", "WTI EXPORT", "SPR"),
        "note": "North America's largest crude oil & LNG export complex.",
    },
    {
        "id": "rotterdam",
        "name": "Port of Rotterdam / North Sea",
        "kind": "ENERGY_PORT",
        "region": "Europe",
        "lon": 4.4,
        "lat": 51.9,
        "oil_flow_mbd": 3.1,
        "global_share_pct": 5.0,
        "commodities": "Brent Crude, ARA Gasoil/Diesel, LNG",
        "keywords": ("ROTTERDAM", "NORTH SEA", "BRENT", "EUROPEAN GAS"),
        "note": "Europe's largest refining, ARA storage & energy import hub.",
    },
)

# Real physical global tanker & LNG shipping corridors (waypoints in lon, lat)
_TANKER_CORRIDORS: tuple[dict[str, Any], ...] = (
    {
        "id": "pg_asia_vlcc",
        "label": "Persian Gulf → Malacca → East Asia (VLCC Crude)",
        "commodity": "CRUDE",
        "color": "#f59e0b",
        "waypoints": [(50.1, 26.7), (56.3, 26.6), (65.0, 18.0), (80.0, 6.0), (101.4, 2.5), (114.2, 22.3), (139.7, 35.6)],
    },
    {
        "id": "pg_europe_suez",
        "label": "Persian Gulf → Red Sea → Suez → Rotterdam",
        "commodity": "CRUDE",
        "color": "#ff9900",
        "waypoints": [(56.3, 26.6), (52.0, 14.0), (43.3, 12.6), (32.3, 30.6), (14.0, 36.0), (-5.5, 36.0), (-9.5, 42.0), (4.4, 51.9)],
    },
    {
        "id": "pg_mombasa_fuel",
        "label": "Arabian Gulf → Mombasa KOT II (Kenya Fuel Supply)",
        "commodity": "REFINED",
        "color": "#00d26a",
        "waypoints": [(56.3, 26.6), (53.0, 12.0), (46.0, 2.0), (39.66, -4.05)],
    },
    {
        "id": "cape_reroute",
        "label": "Arabian Sea → Cape of Good Hope → Europe (Tanker Reroute)",
        "commodity": "CRUDE",
        "color": "#ef4444",
        "waypoints": [(52.0, 12.0), (44.0, -14.0), (33.0, -30.0), (18.5, -34.4), (3.0, 2.0), (-16.0, 22.0), (-9.5, 42.0), (4.4, 51.9)],
    },
    {
        "id": "us_gulf_eu_lng",
        "label": "Houston US Gulf → Rotterdam (WTI & LNG Atlantic)",
        "commodity": "LNG",
        "color": "#38bdf8",
        "waypoints": [(-95.0, 29.7), (-80.0, 25.0), (-45.0, 38.0), (-6.0, 49.0), (4.4, 51.9)],
    },
    {
        "id": "us_gulf_asia_panama",
        "label": "US Gulf → Panama Canal → Asia-Pacific (LNG)",
        "commodity": "LNG",
        "color": "#a855f7",
        "waypoints": [(-95.0, 29.7), (-79.9, 9.1), (-115.0, 18.0), (-155.0, 24.0)],
    },
    {
        "id": "baltic_north_sea",
        "label": "Baltic Sea Live AIS Corridor → Rotterdam",
        "commodity": "LIVE_AIS",
        "color": "#2dd4bf",
        "waypoints": [(24.9, 60.1), (19.5, 57.5), (12.6, 55.7), (4.4, 51.9)],
    },
)

_NEWS_GEO_MATCH: tuple[tuple[str, float, float, tuple[str, ...]], ...] = (
    ("Nairobi / Kenya", 36.82, -1.29, ("KENYA", "NAIROBI", "CBK", "NSE", "SAFARICOM", "SHILLING", "MOMBASA")),
    ("Washington / US", -77.04, 38.90, ("FED", "FOMC", "POWELL", "US TREASURY", "CPI", "NFP", "WALL STREET", "NASDAQ", "NVIDIA", "APPLE")),
    ("Ottawa / Canada", -75.70, 45.42, ("CANADA", "BANK OF CANADA", "BOC", "LOONIE", "OTTAWA", "TORONTO")),
    ("Frankfurt / Eurozone", 8.68, 50.11, ("ECB", "LAGARDE", "EUROZONE", "GERMANY", "EURO")),
    ("London / UK", -0.12, 51.51, ("BOE", "BRITAIN", "UK ", "LONDON", "FTSE", "POUND")),
    ("Tokyo / Japan", 139.69, 35.69, ("BOJ", "JAPAN", "TOKYO", "YEN", "NIKKEI")),
    ("Middle East / Gulf", 55.27, 25.20, ("OIL", "CRUDE", "OPEC", "BRENT", "HORMUZ", "DUBAI", "SAUDI", "RED SEA")),
    ("Beijing / China", 116.40, 39.90, ("CHINA", "PBOC", "BEIJING", "YUAN", "SHANGHAI")),
)


def _ship_category(ship_type: int) -> tuple[str, str]:
    if 80 <= ship_type <= 89:
        return "TANKER", "#f59e0b"
    if 70 <= ship_type <= 79:
        return "CARGO", "#38bdf8"
    if 60 <= ship_type <= 69:
        return "PASSENGER", "#a855f7"
    if 30 <= ship_type <= 39:
        return "FISHING/TUG", "#94a3b8"
    return "VESSEL", "#2dd4bf"


class LiveMaritimeMapEngine:
    """Fetches real live AIS ships (Digitraffic Marine Open API) + scores global oil chokepoints."""

    def __init__(self, *, allow_network: bool = True) -> None:
        self.allow_network = allow_network
        self._lock = threading.RLock()
        self._http = httpx.Client(
            headers={"Digitraffic-User": "JervisTerminal/3.2", "Accept-Encoding": "gzip"},
            timeout=5.0,
        )
        self._vessels_meta: dict[int, dict[str, Any]] = {}
        self._last_meta_mono: float = 0.0
        self._last_meta_attempt_mono: float = 0.0
        self._cached_ships: list[dict[str, Any]] = []
        self._last_ais_mono: float = 0.0
        self._last_ais_attempt_mono: float = 0.0
        self._ais_source: str = "offline_standby"

    def _refresh_vessel_metadata(self, now_mono: float) -> None:
        with self._lock:
            if self._vessels_meta and (now_mono - self._last_meta_mono) < 1800.0:
                return
            if self._last_meta_attempt_mono > 0 and (now_mono - self._last_meta_attempt_mono) < 60.0:
                return
            self._last_meta_attempt_mono = now_mono
        try:
            resp = self._http.get("https://meri.digitraffic.fi/api/ais/v1/vessels", timeout=5.0)
            if resp.status_code == 200:
                rows = resp.json()
                meta: dict[int, dict[str, Any]] = {}
                for row in rows:
                    mmsi = int(row.get("mmsi") or 0)
                    if mmsi <= 0:
                        continue
                    meta[mmsi] = {
                        "name": str(row.get("name") or "").strip(),
                        "ship_type": int(row.get("shipType") or 0),
                        "destination": str(row.get("destination") or "").strip(),
                        "draught": float(row.get("draught") or 0.0) / 10.0,
                        "call_sign": str(row.get("callSign") or "").strip(),
                    }
                if meta:
                    with self._lock:
                        self._vessels_meta = meta
                        self._last_meta_mono = now_mono
        except Exception:
            pass

    def fetch_live_ais_vessels(self, *, max_vessels: int = 42, force: bool = False) -> tuple[list[dict[str, Any]], str]:
        """Fetch live real-time AIS commercial vessels (Tankers prioritized!) from Digitraffic Marine."""
        if not self.allow_network:
            return [], "network_disabled"
        now_mono = time.monotonic()
        with self._lock:
            if not force and self._cached_ships and (now_mono - self._last_ais_mono) < 30.0:
                return list(self._cached_ships), self._ais_source
            if not force and self._last_ais_attempt_mono > 0 and (now_mono - self._last_ais_attempt_mono) < 60.0:
                return list(self._cached_ships), self._ais_source
            self._last_ais_attempt_mono = now_mono

        self._refresh_vessel_metadata(now_mono)
        try:
            from_ms = int((time.time() - 300) * 1000)
            resp = self._http.get(
                f"https://meri.digitraffic.fi/api/ais/v1/locations?from={from_ms}",
                timeout=5.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                feats = data.get("features") or []
                tankers: list[dict[str, Any]] = []
                cargos: list[dict[str, Any]] = []
                others: list[dict[str, Any]] = []
                with self._lock:
                    meta_map = self._vessels_meta
                for ft in feats:
                    coords = (ft.get("geometry") or {}).get("coordinates") or []
                    if len(coords) < 2:
                        continue
                    lon, lat = float(coords[0]), float(coords[1])
                    props = ft.get("properties") or {}
                    sog = float(props.get("sog") or 0.0)
                    if sog < 1.0:
                        continue  # Focus on actively underway commercial vessels
                    mmsi = int(ft.get("mmsi") or props.get("mmsi") or 0)
                    vm = meta_map.get(mmsi, {})
                    stype = int(vm.get("ship_type", 0))
                    cat, col = _ship_category(stype)
                    x, y = project_lon_lat(lon, lat)
                    ship = {
                        "mmsi": mmsi,
                        "name": vm.get("name") or f"MMSI-{mmsi}",
                        "category": cat,
                        "color": col,
                        "ship_type_code": stype,
                        "destination": vm.get("destination") or "UNDERWAY",
                        "draught_m": round(float(vm.get("draught", 0.0)), 1),
                        "sog_kn": round(sog, 1),
                        "cog_deg": round(float(props.get("cog") or 0.0), 1),
                        "lon": round(lon, 4),
                        "lat": round(lat, 4),
                        "x": x,
                        "y": y,
                        "source": "digitraffic_ais_live",
                    }
                    if cat == "TANKER":
                        tankers.append(ship)
                    elif cat == "CARGO":
                        cargos.append(ship)
                    else:
                        others.append(ship)
                # Prioritize oil/chemical tankers first, then cargo vessels
                tankers.sort(key=lambda s: s["sog_kn"], reverse=True)
                cargos.sort(key=lambda s: s["sog_kn"], reverse=True)
                selected = (tankers[:22] + cargos[:16] + others[:8])[:max_vessels]
                with self._lock:
                    self._cached_ships = selected
                    self._last_ais_mono = now_mono
                    self._ais_source = f"digitraffic_ais_live ({len(feats)} active)"
                return selected, self._ais_source
        except Exception as exc:
            with self._lock:
                if self._cached_ships:
                    return list(self._cached_ships), self._ais_source
                return [], f"ais_unavailable:{type(exc).__name__}"
        return [], "ais_empty"

    def build_maritime_overlay(
        self,
        *,
        market_hub: MarketDataHub,
        news_wire: TerminalNewsWire | None = None,
    ) -> dict[str, Any]:
        """Build complete Bloomberg BMAP V maritime, oil chokepoints, corridors & geolocated news pins."""
        headlines = news_wire.query(limit=60) if news_wire is not None else []
        ais_vessels, ais_source = self.fetch_live_ais_vessels()

        chokepoints: list[dict[str, Any]] = []
        for cp in _CHOKEPOINTS:
            x, y = project_lon_lat(float(cp["lon"]), float(cp["lat"]))
            kws = tuple(cp["keywords"])
            matched = [
                h
                for h in headlines
                if any(k in str(h.get("title", "")).upper() for k in kws)
            ]
            bearish_hits = sum(1 for h in matched if str(h.get("sentiment", "")) == "BEARISH")
            status = (
                "DISRUPTION ALERT"
                if bearish_hits >= 1
                else ("ELEVATED WATCH" if len(matched) >= 1 else "NORMAL TRANSIT")
            )
            chokepoints.append(
                {
                    "id": cp["id"],
                    "name": cp["name"],
                    "kind": cp["kind"],
                    "region": cp["region"],
                    "lon": cp["lon"],
                    "lat": cp["lat"],
                    "x": x,
                    "y": y,
                    "oil_flow_mbd": cp["oil_flow_mbd"],
                    "global_share_pct": cp["global_share_pct"],
                    "commodities": cp["commodities"],
                    "status": status,
                    "live_news_hits": len(matched),
                    "latest_headline": matched[0]["title"] if matched else "",
                    "note": cp["note"],
                }
            )

        corridors: list[dict[str, Any]] = []
        for cor in _TANKER_CORRIDORS:
            pts = [project_lon_lat(lon, lat) for lon, lat in cor["waypoints"]]
            corridors.append(
                {
                    "id": cor["id"],
                    "label": cor["label"],
                    "commodity": cor["commodity"],
                    "color": cor["color"],
                    "points": [{"x": px, "y": py} for px, py in pts],
                }
            )

        # Geolocate live news headlines onto map hubs
        news_pins: list[dict[str, Any]] = []
        for hub_name, lon, lat, kws in _NEWS_GEO_MATCH:
            hits = [
                h for h in headlines if any(k in str(h.get("title", "")).upper() for k in kws)
            ]
            if not hits:
                continue
            x, y = project_lon_lat(lon, lat)
            top = hits[0]
            news_pins.append(
                {
                    "hub": hub_name,
                    "x": x,
                    "y": y,
                    "count": len(hits),
                    "sentiment": top.get("sentiment", "NEUTRAL"),
                    "headline": top.get("title", ""),
                    "source": top.get("source", ""),
                    "url": top.get("url", ""),
                }
            )

        energy_quotes: dict[str, Any] = {}
        for sym in ("WTI", "BRENT", "NATGAS", "XAUUSD"):
            q = market_hub.get_quote(sym)
            if q is not None:
                energy_quotes[sym] = {
                    "price": round(q.price, q.digits),
                    "change_pct": round(q.change_pct, 2),
                    "source": q.source,
                }

        return {
            "ais_source": ais_source,
            "ais_vessels": ais_vessels,
            "tanker_count": sum(1 for v in ais_vessels if v["category"] == "TANKER"),
            "cargo_count": sum(1 for v in ais_vessels if v["category"] == "CARGO"),
            "chokepoints": chokepoints,
            "tanker_corridors": corridors,
            "news_pins": news_pins,
            "energy_quotes": energy_quotes,
            "updated_at": utc_now_iso(),
        }
