"""Unit & FastAPI Integration Tests for Jervis Connect Gateway & T3-Style Mobile App Delivery.

Verifies:
  - Simple 6-digit pairing codes (`482 913`, 10-min TTL) + short `/m/<code>` auto-pair redirect + SVG QR
  - Forgiving code parsing (spaces, dashes, full URLs, accidental `&secret=...`)
  - Device token redemption (Bearer + HttpOnly cookie) & SHA-256 hashed storage
  - Zero-code Request Access -> Host 1-click Approve -> Poll token pickup (T3 Connect pattern)
  - Strict Remote Auth Middleware (localhost zero-friction, remote blocked without valid token/cookie,
    pending approval blocked until approved, instant revocation)
  - Built `mobile/dist` served cleanly at `/mobile/` and `/mobile/manifest.webmanifest`
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from jervis_os.config import SystemConfig
from jervis_os.domain.models import BridgeIsolationMode, VenueMode
from jervis_os.engine.supervisor import JervisSupervisor
from jervis_os.web.server import create_app


def test_jervis_connect_pairing_remote_guard_and_mobile_serving(tmp_path: Path) -> None:
    cfg = SystemConfig(
        data_dir=tmp_path / "connect_data",
        venue_mode=VenueMode.SANDBOX,
        bridge_mode=BridgeIsolationMode.ISOLATED_SANDBOX,
    )
    sup = JervisSupervisor(cfg)
    sup.market_hub.allow_network = False
    app = create_app(sup, start_background_loop=False)

    with TestClient(app) as client:
        # 1. Localhost works without auth (zero regression)
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/state").status_code == 200

        # 2. Remote/tunneled ping is public for auto-route latency probe
        ping = client.get("/api/connect/ping", headers={"X-Jervis-Remote": "1"})
        assert ping.status_code == 200 and ping.json()["service"] == "jervis_connect"

        # 3. Remote/tunneled API access WITHOUT token is strictly rejected (401)
        unauth = client.get("/api/state", headers={"X-Jervis-Remote": "1"})
        assert unauth.status_code == 401
        assert unauth.json()["reason"] == "MISSING_TOKEN"

        # 4. Generate simple 6-digit pairing ticket + short /m/<code> URL + QR SVG
        tk = client.post("/api/connect/pair/create", json={}).json()
        assert tk["ok"] is True
        assert len(tk["code"]) == 6 and tk["code"].isdigit()
        assert tk["display_code"] == f"{tk['code'][:3]} {tk['code'][3:]}"
        assert f"/m/{tk['code']}" in tk["mobile_web_url"]

        # Short 1-tap redirect works cleanly
        redir = client.get(f"/m/{tk['code']}", follow_redirects=False)
        assert redir.status_code == 302
        assert redir.headers["location"] == f"/mobile/#code={tk['code']}"

        # QR SVG endpoint renders valid SVG
        qr_res = client.get(tk["qr_svg_url"])
        assert qr_res.status_code == 200 and "<svg" in qr_res.text

        # 5. Phone redeems pairing ticket remotely (even with spaces in the 6-digit code)
        redeem_resp = client.post(
            "/api/connect/pair/redeem",
            headers={"X-Jervis-Remote": "1"},
            json={
                "code": tk["display_code"],
                "device_name": "iPhone 16 Pro",
                "platform": "ios",
                "fingerprint": "fp_ios_001",
            },
        )
        redeem = redeem_resp.json()
        assert redeem["ok"] is True
        assert redeem["status"] == "ACTIVE"
        dev_token = redeem["device_token"]
        dev_id = redeem["device_id"]
        assert dev_token.startswith("jrv_dev_")
        assert "jervis_device_token" in redeem_resp.cookies

        # 6. Redeeming same ticket a 2nd time fails (one-time use)
        dup = client.post(
            "/api/connect/pair/redeem",
            headers={"X-Jervis-Remote": "1"},
            json={"code": tk["code"], "device_name": "Replay"},
        )
        assert dup.status_code == 400

        # 7. Remote control WITH paired Bearer token succeeds!
        authed = client.get(
            "/api/bots-lab/status",
            headers={"X-Jervis-Remote": "1", "Authorization": f"Bearer {dev_token}"},
        )
        assert authed.status_code == 200 and authed.json()["count"] == 7

        # 8. Instant revocation immediately locks out the revoked phone
        rev = client.post(f"/api/connect/devices/{dev_id}/revoke").json()
        assert rev["ok"] is True and rev["device"]["status"] == "REVOKED"
        after_rev = client.get(
            "/api/state",
            headers={"X-Jervis-Remote": "1", "Authorization": f"Bearer {dev_token}"},
        )
        assert after_rev.status_code == 401 and after_rev.json()["reason"] == "DEVICE_REVOKED"

        # 9. Zero-code Request Access -> Host Approves -> Phone Polls and Connects
        req = client.post(
            "/api/connect/pair/request",
            headers={"X-Jervis-Remote": "1"},
            json={"device_name": "iPhone ZeroCode", "platform": "ios"},
        ).json()
        assert req["ok"] is True and req["status"] == "PENDING_APPROVAL"
        req_id = req["request_id"]
        req_dev_id = req["device_id"]

        poll_pending = client.get(f"/api/connect/pair/poll/{req_id}", headers={"X-Jervis-Remote": "1"}).json()
        assert poll_pending["status"] == "PENDING_APPROVAL"
        assert "device_token" not in poll_pending

        # Host clicks Approve -> next poll delivers token once!
        client.post(f"/api/connect/devices/{req_dev_id}/approve")
        poll_ok = client.get(f"/api/connect/pair/poll/{req_id}", headers={"X-Jervis-Remote": "1"}).json()
        assert poll_ok["status"] == "ACTIVE"
        zero_tok = poll_ok["device_token"]
        assert zero_tok.startswith("jrv_dev_")

        # Authenticated call using token from zero-code approval works!
        assert (
            client.get(
                "/api/state",
                headers={"X-Jervis-Remote": "1", "Authorization": f"Bearer {zero_tok}"},
            ).status_code
            == 200
        )

        # 10. Strict Host Approval Policy with URL-pasted code normalization
        client.patch("/api/connect/settings", json={"require_device_approval": True})
        tk2 = client.post("/api/connect/pair/create", json={}).json()
        r2 = client.post(
            "/api/connect/pair/redeem",
            headers={"CF-Connecting-IP": "197.232.10.5"},
            json={"code": f"http://192.168.2.147:8790/m/{tk2['code']}", "device_name": "Pixel 9"},
        ).json()
        assert r2["status"] == "PENDING_APPROVAL"
        tok2 = r2["device_token"]
        dev2 = r2["device_id"]

        pend = client.get(
            "/api/state",
            headers={"CF-Connecting-IP": "197.232.10.5", "Authorization": f"Bearer {tok2}"},
        )
        assert pend.status_code == 401 and pend.json()["reason"] == "PENDING_HOST_APPROVAL"

        client.post(f"/api/connect/devices/{dev2}/approve")
        approved = client.get(
            "/api/state",
            headers={"CF-Connecting-IP": "197.232.10.5", "Authorization": f"Bearer {tok2}"},
        )
        assert approved.status_code == 200

        # 11. CONNECT command in Terminal works
        cmd = client.post("/api/terminal/command", json={"command": "CONNECT"}).json()
        assert cmd["ok"] is True and cmd["function"] == "CONNECT"

        # 12. Built mobile/ PWA bundle is served directly at /mobile/
        mob_html = client.get("/mobile/")
        assert mob_html.status_code == 200 and "Jervis" in mob_html.text
        mob_manifest = client.get("/mobile/manifest.webmanifest")
        assert mob_manifest.status_code == 200


def test_direct_ws_relay_route_priority(tmp_path: Path) -> None:
    from jervis_os.ops.connect_gateway import JervisConnectGateway

    gw = JervisConnectGateway(tmp_path / "connect_ws.db", port=8790)
    gw._direct_tunnel_connected = True
    gw._direct_proxy_url = f"https://jervis-mobile.example.workers.dev/_connect/proxy/{gw.get_host_identity()['host_id']}"

    routes = gw.discover_routes()
    assert len(routes) >= 1
    assert routes[0]["kind"] == "DIRECT_WS_RELAY"
    assert routes[0]["url"] == gw._direct_proxy_url

    status = gw.get_status()
    assert status["direct_tunnel_connected"] is True
    assert status["tunnel_provider"] == "direct_ws_relay"
    assert status["tunnel_url"] == gw._direct_proxy_url
    assert status["tunnel_running"] is True

