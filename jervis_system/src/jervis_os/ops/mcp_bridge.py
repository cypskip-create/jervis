"""Read-Only Jervis MCP Bridge Manifest & Tool Dispatcher.

Exposes Jervis's market data, quant formulas, institutional positioning feeds (COT/VIX/Funding/13F),
Polymarket pricing/calibration, and Risk Wall status to external AI agents (Claude Code, Codex,
Antigravity) over a strictly READ-ONLY contract. Hardcodes `can_place_live_orders=False` so no
external AI agent can ever touch broker credentials or submit live trades.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..engine.supervisor import JervisSupervisor

MCP_READONLY_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "jervis_quant_report",
        "description": "Run full 8-desk quant report (TSMOM, DSR, Parkinson/EWMA vol, Hurst, Kelly, Almgren-Chriss) on a symbol.",
        "read_only": True,
        "input_schema": {"symbol": "string (default EURUSD)", "timeframe": "string (default D1)"},
    },
    {
        "name": "jervis_institutional_feeds",
        "description": "Fetch keyless CFTC COT, Cboe VIX Term Structure/VRP, Cross-Exchange Crypto Funding & SEC 13F snapshot.",
        "read_only": True,
        "input_schema": {"force": "boolean (default false)"},
    },
    {
        "name": "jervis_polymarket_calibration",
        "description": "Read Polymarket paper ledger, Brier Score, Log-Loss, ECE and decile calibration diagnosis.",
        "read_only": True,
        "input_schema": {},
    },
    {
        "name": "jervis_zeiierman_fib_delta",
        "description": "Compute Fibonacci Projection with Fib-aligned Volume Profile and per-band Buy/Sell Delta Profile.",
        "read_only": True,
        "input_schema": {"symbol": "string", "timeframe": "string (default H1)"},
    },
    {
        "name": "jervis_wall_status",
        "description": "Read deterministic Risk Wall status, KILL sentinel state, and 5-Rung Ladder progress.",
        "read_only": True,
        "input_schema": {},
    },
    {
        "name": "jervis_morning_sheet",
        "description": "Generate and return today's institutional Morning Sheet (reports/morning.md).",
        "read_only": True,
        "input_schema": {},
    },
)


def get_mcp_manifest() -> dict[str, Any]:
    return {
        "protocol": "jervis-mcp-readonly/1.0",
        "can_place_live_orders": False,
        "exposes_credentials": False,
        "tools": list(MCP_READONLY_TOOLS),
    }


def dispatch_readonly_mcp_tool(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    supervisor: JervisSupervisor,
    services: dict[str, Any],
) -> dict[str, Any]:
    """Execute a whitelisted read-only MCP tool call against live Jervis services."""
    name = tool_name.strip()
    args = arguments or {}
    if name == "jervis_quant_report":
        sym = str(args.get("symbol", "EURUSD")).upper()
        tf = str(args.get("timeframe", "D1")).upper()
        bars = supervisor.market_hub.get_historical_bars(sym, count=220, timeframe=tf)
        from ..lab.quant_formulas import build_quant_desk_report

        return {"ok": True, "tool": name, "result": build_quant_desk_report(sym, bars)}
    if name == "jervis_institutional_feeds":
        return {"ok": True, "tool": name, "result": services["institutional"].get_snapshot(force=bool(args.get("force", False)))}
    if name == "jervis_polymarket_calibration":
        return {"ok": True, "tool": name, "result": services["poly_desk"].get_ledger_summary()}
    if name == "jervis_zeiierman_fib_delta":
        sym = str(args.get("symbol", "EURUSD")).upper()
        tf = str(args.get("timeframe", "H1")).upper()
        bars = supervisor.market_hub.get_historical_bars(sym, count=140, timeframe=tf)
        from ..terminal.pro_indicators import compute_zeiierman_fib_delta

        return {"ok": True, "tool": name, "result": compute_zeiierman_fib_delta(bars)}
    if name == "jervis_wall_status":
        return {"ok": True, "tool": name, "result": services["wall"].get_status()}
    if name == "jervis_morning_sheet":
        return {"ok": True, "tool": name, "result": services["build_morning_sheet"]()}
    raise KeyError(f"Unknown or non-whitelisted read-only MCP tool: {name}")
