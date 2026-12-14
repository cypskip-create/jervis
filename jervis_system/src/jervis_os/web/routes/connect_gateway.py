"""FastAPI Router for Jervis Connect Gateway (/api/connect/*)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from ...ops.connect_gateway import JervisConnectGateway, normalize_pairing_code, render_qr_svg

if TYPE_CHECKING:
    from ...engine.supervisor import JervisSupervisor


class PairCreatePayload(BaseModel):
    preferred_base_url: str | None = Field(default=None, max_length=256)
    auto_approve: bool | None = None


class PairRedeemPayload(BaseModel):
    code: str = Field(..., min_length=4, max_length=512)
    device_name: str = Field(default="iPhone", min_length=1, max_length=64)
    platform: str = Field(default="mobile", max_length=24)
    fingerprint: str = Field(default="", max_length=128)
    secret: str = Field(default="", max_length=128)
    discovery_url: str = Field(default="", max_length=256)


class AccessRequestPayload(BaseModel):
    device_name: str = Field(default="iPhone", min_length=1, max_length=64)
    platform: str = Field(default="mobile", max_length=24)
    fingerprint: str = Field(default="", max_length=128)
    discovery_url: str = Field(default="", max_length=256)


class ConnectSettingsPatch(BaseModel):
    host_name: str | None = Field(default=None, max_length=64)
    require_device_approval: bool | None = None
    custom_tunnel_url: str | None = Field(default=None, max_length=256)
    custom_relay_url: str | None = Field(default=None, max_length=256)
    discovery_worker_url: str | None = Field(default=None, max_length=256)


def _client_ip(request: Request) -> str:
    return (
        request.headers.get("cf-connecting-ip")
        or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "")
    )


def _attach_session_cookie(response: Response, token: str, *, secure: bool = False) -> None:
    response.set_cookie(
        key="jervis_device_token",
        value=token,
        max_age=30 * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


def build_connect_gateway_router(
    supervisor: JervisSupervisor,
    gateway: JervisConnectGateway,
) -> APIRouter:
    """Mount all Jervis Connect pairing, zero-code approval, QR, route discovery & tunnel endpoints."""
    router = APIRouter(prefix="/api/connect", tags=["jervis-connect"])

    @router.get("/ping")
    def api_connect_ping(request: Request) -> dict[str, Any]:
        """Lightweight unauthenticated latency & reachability probe for mobile auto-route failover."""
        ident = gateway.get_host_identity()
        state = supervisor.get_dashboard_state()
        positions = state.get("positions") or state.get("open_positions") or []
        fleet = state.get("fleet") or []
        mt5_live = sum(
            1
            for b in fleet
            if isinstance(b, dict) and b.get("venue") == "mt5_primary" and b.get("heartbeat")
        )
        acct = state.get("account") or {}
        return {
            "ok": True,
            "service": "jervis_connect",
            "host_id": ident["host_id"],
            "host_name": ident["host_name"],
            "mode": state["system"]["mode"],
            "open_positions": len(positions),
            "mt5_live_bots": mt5_live,
            "equity": acct.get("equity"),
            "floating_pnl": acct.get("floating_pnl"),
            "timestamp": state.get("timestamp"),
            "client_host": request.client.host if request.client else "",
        }

    @router.get("/status")
    def api_connect_status(request: Request) -> dict[str, Any]:
        base = str(request.base_url).rstrip("/")
        return {"ok": True, **gateway.get_status(request_base_url=base)}

    @router.patch("/settings")
    def api_connect_settings(body: ConnectSettingsPatch) -> dict[str, Any]:
        updated = gateway.update_settings(
            host_name=body.host_name,
            require_device_approval=body.require_device_approval,
            custom_tunnel_url=body.custom_tunnel_url,
            custom_relay_url=body.custom_relay_url,
            discovery_worker_url=body.discovery_worker_url,
        )
        return {"ok": True, **updated}

    @router.post("/pair/create")
    def api_connect_pair_create(request: Request, body: PairCreatePayload | None = None) -> dict[str, Any]:
        payload = body or PairCreatePayload()
        base = payload.preferred_base_url or str(request.base_url).rstrip("/")
        ticket = gateway.create_pairing_ticket(
            preferred_base_url=base if not base.startswith("http://127.0.0.1") and not base.startswith("http://testserver") else None,
            auto_approve=payload.auto_approve,
        )
        return {"ok": True, **ticket}

    @router.get("/pair/qr.svg")
    def api_connect_pair_qr_svg(
        request: Request,
        code: str = Query(default="", max_length=32),
        url: str = Query(default="", max_length=512),
    ) -> Response:
        target = url.strip()
        if not target:
            routes = gateway.discover_routes(request_base_url=str(request.base_url).rstrip("/"))
            remote_first = next(
                (r["url"] for r in routes if r["kind"] in {"CLOUDFLARE_TUNNEL", "JERVIS_RELAY", "TAILSCALE_MESH"}),
                None,
            )
            base = remote_first or (routes[0]["url"] if routes else str(request.base_url).rstrip("/"))
            clean_code = normalize_pairing_code(code)
            target = f"{base}/m/{clean_code}" if clean_code else f"{base}/mobile/"
        svg = render_qr_svg(target)
        if not svg:
            raise HTTPException(status_code=503, detail="QR renderer unavailable")
        return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    @router.post("/pair/redeem")
    def api_connect_pair_redeem(request: Request, response: Response, body: PairRedeemPayload) -> dict[str, Any]:
        try:
            disc = body.discovery_url or request.headers.get("origin", "")
            if disc:
                gateway.register_discovery_worker(disc)
            res = gateway.redeem_pairing_ticket(
                code=body.code,
                device_name=body.device_name,
                platform=body.platform,
                fingerprint=body.fingerprint,
                secret=body.secret,
                client_ip=_client_ip(request),
            )
            if res.get("device_token"):
                _attach_session_cookie(response, res["device_token"], secure=request.url.scheme == "https")
            return {"ok": True, **res}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/pair/request")
    def api_connect_pair_request(request: Request, body: AccessRequestPayload) -> dict[str, Any]:
        """Zero-code tap-to-approve flow: phone requests access, host approves in 1 click."""
        disc = body.discovery_url or request.headers.get("origin", "")
        if disc:
            gateway.register_discovery_worker(disc)
        res = gateway.request_device_access(
            device_name=body.device_name,
            platform=body.platform,
            fingerprint=body.fingerprint,
            client_ip=_client_ip(request),
        )
        return {"ok": True, **res}

    @router.get("/pair/poll/{request_id}")
    def api_connect_pair_poll(request: Request, response: Response, request_id: str) -> dict[str, Any]:
        try:
            res = gateway.poll_device_access(request_id)
            if res.get("status") == "ACTIVE" and res.get("device_token"):
                _attach_session_cookie(response, res["device_token"], secure=request.url.scheme == "https")
            return {"ok": True, **res}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/devices")
    def api_connect_devices() -> dict[str, Any]:
        devs = gateway.list_devices()
        return {"ok": True, "count": len(devs), "devices": devs}

    @router.post("/devices/{device_id}/approve")
    def api_connect_approve(device_id: str) -> dict[str, Any]:
        try:
            dev = gateway.set_device_status(device_id, "ACTIVE")
            return {"ok": True, "device": dev}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/devices/{device_id}/revoke")
    def api_connect_revoke(device_id: str) -> dict[str, Any]:
        try:
            dev = gateway.set_device_status(device_id, "REVOKED")
            return {"ok": True, "device": dev}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/tunnel/start")
    def api_connect_tunnel_start() -> dict[str, Any]:
        res = gateway.start_cloudflare_quick_tunnel()
        return {"ok": True, **res}

    @router.post("/tunnel/stop")
    def api_connect_tunnel_stop() -> dict[str, Any]:
        res = gateway.stop_cloudflare_quick_tunnel()
        return {"ok": True, **res}

    return router
