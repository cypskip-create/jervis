"""Jervis Connect Self-Hostable Reverse Relay Server (T3 Connect `relay.t3.codes` pattern).

Deploy this single lightweight FastAPI script on any small VPS (Fly.io / Railway / Hetzner / Render).
Your home Jervis PC dials *outbound* via WebSocket (`host_connector.py`) — zero port forwarding needed!
Your phone connects from anywhere on 4G/5G to `https://<your-relay>/h/<host_id>/mobile/` and all
API calls are tunneled end-to-end to your local Jervis host with `X-Jervis-Remote: 1` auth enforcement.

Run:
    JERVIS_RELAY_SECRET=change-me uvicorn relay_server:app --host 0.0.0.0 --port 8080
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Jervis Connect Relay Gateway", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

RELAY_SECRET = os.getenv("JERVIS_RELAY_SECRET", "").strip()
_host_sockets: dict[str, WebSocket] = {}
_pending: dict[str, asyncio.Future[dict[str, Any]]] = {}


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "jervis_connect_relay", "connected_hosts": list(_host_sockets.keys())}


@app.websocket("/ws/host/{host_id}")
async def host_tunnel_ws(ws: WebSocket, host_id: str, secret: str = "") -> None:
    if RELAY_SECRET and secret != RELAY_SECRET:
        await ws.close(code=4401)
        return
    await ws.accept()
    _host_sockets[host_id] = ws
    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            req_id = str(msg.get("req_id") or "")
            fut = _pending.pop(req_id, None)
            if fut is not None and not fut.done():
                fut.set_result(msg)
    except WebSocketDisconnect:
        pass
    finally:
        if _host_sockets.get(host_id) is ws:
            _host_sockets.pop(host_id, None)


@app.api_route("/h/{host_id}/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
async def proxy_to_host(host_id: str, path: str, request: Request) -> Response:
    ws = _host_sockets.get(host_id)
    if ws is None:
        raise HTTPException(status_code=503, detail=f"Jervis Host '{host_id}' is offline or not connected to relay.")

    req_id = uuid.uuid4().hex
    body_bytes = await request.body()
    headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in {"host", "content-length", "connection"}
    }
    headers["x-jervis-remote"] = "1"
    if request.client:
        headers["x-forwarded-for"] = request.client.host

    loop = asyncio.get_running_loop()
    fut: asyncio.Future[dict[str, Any]] = loop.create_future()
    _pending[req_id] = fut

    query = f"?{request.url.query}" if request.url.query else ""
    try:
        await ws.send_text(
            json.dumps(
                {
                    "req_id": req_id,
                    "method": request.method,
                    "path": f"/{path}{query}",
                    "headers": headers,
                    "body_b64": base64.b64encode(body_bytes).decode("ascii"),
                }
            )
        )
        res = await asyncio.wait_for(fut, timeout=25.0)
    except TimeoutError as exc:
        _pending.pop(req_id, None)
        raise HTTPException(status_code=504, detail="Jervis Host timed out responding through relay.") from exc
    except Exception as exc:
        _pending.pop(req_id, None)
        raise HTTPException(status_code=502, detail=f"Relay transport error: {exc}") from exc

    raw_body = base64.b64decode(res.get("body_b64", ""))
    out_headers = {
        k: v
        for k, v in (res.get("headers") or {}).items()
        if k.lower() not in {"content-length", "transfer-encoding", "content-encoding"}
    }
    return Response(content=raw_body, status_code=int(res.get("status", 200)), headers=out_headers)
