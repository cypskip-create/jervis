"""Outbound Host Connector for Jervis Connect Relay.

Runs on the Jervis Host PC alongside `jervis_os` (127.0.0.1:8790) and maintains an outbound
WebSocket reverse tunnel to your deployed `relay_server.py` — zero inbound ports required!

Usage:
    python mobile/relay/host_connector.py --relay wss://your-relay.example.com --host-id my-jervis --secret <secret>
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
from typing import Any

import httpx
import websockets


async def _handle_request(ws: Any, local_base: str, payload: dict[str, Any]) -> None:
    req_id = str(payload.get("req_id") or "")
    method = str(payload.get("method") or "GET")
    path = str(payload.get("path") or "/")
    headers = dict(payload.get("headers") or {})
    headers["X-Jervis-Remote"] = "1"
    body = base64.b64decode(payload.get("body_b64") or "")
    url = f"{local_base.rstrip('/')}{path}"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.request(method, url, headers=headers, content=body)
        reply = {
            "req_id": req_id,
            "status": resp.status_code,
            "headers": dict(resp.headers),
            "body_b64": base64.b64encode(resp.content).decode("ascii"),
        }
    except Exception as exc:
        reply = {
            "req_id": req_id,
            "status": 502,
            "headers": {"content-type": "application/json"},
            "body_b64": base64.b64encode(json.dumps({"ok": False, "error": str(exc)}).encode()).decode("ascii"),
        }
    await ws.send(json.dumps(reply))


async def run_connector(*, relay_ws_base: str, host_id: str, secret: str, local_base: str) -> None:
    ws_url = f"{relay_ws_base.rstrip('/')}/ws/host/{host_id}?secret={secret}"
    while True:
        try:
            print(f"[Jervis Connect] Dialing relay {relay_ws_base} as host '{host_id}'...", flush=True)
            async with websockets.connect(ws_url, ping_interval=20, ping_timeout=20) as ws:
                print(f"[Jervis Connect] Connected! Phone URL: {relay_ws_base.replace('wss://', 'https://').replace('ws://', 'http://').rstrip('/')}/h/{host_id}/mobile/", flush=True)
                async for raw in ws:
                    msg = json.loads(raw)
                    asyncio.create_task(_handle_request(ws, local_base, msg))
        except Exception as exc:
            print(f"[Jervis Connect] Relay disconnected ({exc}). Reconnecting in 3s...", flush=True)
            await asyncio.sleep(3.0)


def main() -> None:
    p = argparse.ArgumentParser(description="Jervis Connect Outbound Host Connector")
    p.add_argument("--relay", required=True, help="Relay WS base URL (e.g. wss://relay.yourdomain.com)")
    p.add_argument("--host-id", default="jervis-primary", help="Unique Host ID slug")
    p.add_argument("--secret", default="", help="JERVIS_RELAY_SECRET shared secret")
    p.add_argument("--local", default="http://127.0.0.1:8790", help="Local Jervis server base URL")
    args = p.parse_args()
    asyncio.run(run_connector(relay_ws_base=args.relay, host_id=args.host_id, secret=args.secret, local_base=args.local))


if __name__ == "__main__":
    main()
