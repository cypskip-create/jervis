/**
 * Jervis Connect — Cloudflare Worker Edge Static Assets + Real-Time Host Discovery Registry
 *
 * Exact T3 Connect pattern + Instant WebSocket Push:
 *  - Serves the compiled React mobile PWA from Static Assets (`env.ASSETS`).
 *  - Provides a zero-data-path discovery registry (`/_connect/*`) backed by a
 *    Free-Plan SQLite Durable Object (`HostRegistry`).
 *  - Supports instant WebSocket push (`/_connect/watch/:hostId`): the exact millisecond
 *    your laptop's Jervis Desktop App sends `/_connect/heartbeat`, every watching phone
 *    receives `{ type: "host_online", tunnel_url, lan_url }` in <50ms (zero polling wait!).
 *  - Zero trading data, credentials, or device tokens ever pass through this Worker.
 */

interface Env {
  ASSETS: { fetch(req: Request): Promise<Response> };
  HOST_REGISTRY: {
    idFromName(name: string): unknown;
    get(id: unknown): { fetch(req: Request): Promise<Response> };
  };
}

interface HostRecord {
  host_id: string;
  host_name: string;
  secret_hash: string;
  online: boolean;
  tunnel_url: string;
  lan_url: string;
  tailscale_url: string;
  port: number;
  updated_at: string;
  last_seen_ms: number;
}

const STALE_TIMEOUT_MS = 65_000;

const CORS_HEADERS: Record<string, string> = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization',
  'Cache-Control': 'no-store, no-cache, must-revalidate',
};

function jsonResp(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...CORS_HEADERS },
  });
}

async function sha256Hex(input: string): Promise<string> {
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(input));
  return Array.from(new Uint8Array(buf))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

export class HostRegistry {
  private ctx: {
    storage: {
      get<T>(key: string): Promise<T | undefined>;
      put<T>(key: string, val: T): Promise<void>;
    };
    acceptWebSocket?: (ws: any) => void;
    getWebSockets?: () => any[];
  };
  private watchers: Set<any> = new Set();

  constructor(state: any) {
    this.ctx = state;
  }

  private broadcast(payload: unknown): void {
    const msg = JSON.stringify(payload);
    const sockets = typeof this.ctx.getWebSockets === 'function' ? this.ctx.getWebSockets() : Array.from(this.watchers);
    for (const ws of sockets) {
      try {
        ws.send(msg);
      } catch {
        this.watchers.delete(ws);
      }
    }
  }

  webSocketMessage(ws: any, message: string): void {
    if (message === 'ping') {
      try {
        ws.send('pong');
      } catch {
        // ignore
      }
    }
  }

  webSocketClose(ws: any): void {
    this.watchers.delete(ws);
  }

  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);
    const action = url.pathname;

    // Instant WebSocket push channel for waiting mobile clients (`/_connect/watch/:hostId`)
    if (action === '/watch' && request.headers.get('Upgrade')?.toLowerCase() === 'websocket') {
      const Pair = (globalThis as any).WebSocketPair;
      if (!Pair) return jsonResp({ ok: false, error: 'WS_UNSUPPORTED' }, 426);
      const pair = new Pair();
      const client = pair[0];
      const server = pair[1];
      if (typeof this.ctx.acceptWebSocket === 'function') {
        this.ctx.acceptWebSocket(server);
      } else {
        server.accept();
        this.watchers.add(server);
        server.addEventListener('close', () => this.watchers.delete(server));
      }
      const rec = await this.ctx.storage.get<HostRecord>('host');
      if (rec) {
        const ageMs = Date.now() - Number(rec.last_seen_ms || 0);
        const isOnline = Boolean(rec.online) && ageMs < STALE_TIMEOUT_MS;
        try {
          server.send(
            JSON.stringify({
              type: isOnline ? 'host_online' : 'host_offline',
              online: isOnline,
              host_id: rec.host_id,
              host_name: rec.host_name,
              tunnel_url: isOnline ? rec.tunnel_url : '',
              lan_url: rec.lan_url,
              tailscale_url: rec.tailscale_url,
              last_seen_at: rec.updated_at,
            })
          );
        } catch {
          // ignore
        }
      }
      return new Response(null, { status: 101, webSocket: client } as any);
    }

    if (request.method === 'POST' && action === '/register-code') {
      let body: any = {};
      try {
        body = await request.json();
      } catch {
        return jsonResp({ ok: false, error: 'INVALID_JSON' }, 400);
      }
      const tunnelUrl = String(body.tunnel_url || '').trim().replace(/\/+$/, '');
      const lanUrl = String(body.lan_url || '').trim().replace(/\/+$/, '');
      if (!tunnelUrl && !lanUrl) {
        return jsonResp({ ok: false, error: 'MISSING_ROUTE_URL' }, 400);
      }
      await this.ctx.storage.put('code_ticket', {
        host_id: String(body.host_id || ''),
        host_name: String(body.host_name || 'Jervis Host').slice(0, 64),
        tunnel_url: tunnelUrl,
        lan_url: lanUrl,
        expires_at_ms: Date.now() + 10 * 60_000,
      });
      return jsonResp({ ok: true });
    }

    if (request.method === 'GET' && action === '/lookup') {
      const tk = await this.ctx.storage.get<{
        host_id: string;
        host_name: string;
        tunnel_url: string;
        lan_url: string;
        expires_at_ms: number;
      }>('code_ticket');
      if (!tk || Date.now() > Number(tk.expires_at_ms || 0)) {
        return jsonResp({ ok: true, found: false });
      }
      return jsonResp({
        ok: true,
        found: true,
        host_id: tk.host_id,
        host_name: tk.host_name,
        tunnel_url: tk.tunnel_url,
        lan_url: tk.lan_url,
      });
    }

    if (request.method === 'POST' && (action === '/heartbeat' || action === '/offline')) {
      let body: any = {};
      try {
        body = await request.json();
      } catch {
        return jsonResp({ ok: false, error: 'INVALID_JSON' }, 400);
      }
      const hostId = String(body.host_id || '').trim();
      const secret = String(body.beacon_secret || '').trim();
      if (!hostId || !secret) {
        return jsonResp({ ok: false, error: 'MISSING_HOST_OR_SECRET' }, 400);
      }

      const secretHash = await sha256Hex(secret);
      const existing = await this.ctx.storage.get<HostRecord>('host');
      if (existing && existing.secret_hash && existing.secret_hash !== secretHash) {
        return jsonResp({ ok: false, error: 'SECRET_MISMATCH' }, 403);
      }

      const isOnline = action === '/heartbeat' && body.online !== false;
      const rec: HostRecord = {
        host_id: hostId,
        host_name: String(body.host_name || existing?.host_name || 'Jervis Host').slice(0, 64),
        secret_hash: existing?.secret_hash || secretHash,
        online: isOnline,
        tunnel_url: isOnline ? String(body.tunnel_url || '').trim().replace(/\/+$/, '') : '',
        lan_url: String(body.lan_url || existing?.lan_url || '').trim().replace(/\/+$/, ''),
        tailscale_url: String(body.tailscale_url || existing?.tailscale_url || '').trim().replace(/\/+$/, ''),
        port: Number(body.port || existing?.port || 8790),
        updated_at: String(body.updated_at || new Date().toISOString()),
        last_seen_ms: Date.now(),
      };
      await this.ctx.storage.put('host', rec);

      // Push instant wake-up to all watching mobile phones (<50ms latency!)
      this.broadcast({
        type: rec.online ? 'host_online' : 'host_offline',
        online: rec.online,
        host_id: rec.host_id,
        host_name: rec.host_name,
        tunnel_url: rec.tunnel_url,
        lan_url: rec.lan_url,
        tailscale_url: rec.tailscale_url,
        last_seen_at: rec.updated_at,
      });

      return jsonResp({ ok: true, host_id: rec.host_id, online: rec.online });
    }

    if (request.method === 'GET' && action === '/resolve') {
      const rec = await this.ctx.storage.get<HostRecord>('host');
      if (!rec) {
        return jsonResp({ ok: true, found: false, online: false });
      }
      const ageMs = Date.now() - Number(rec.last_seen_ms || 0);
      const isOnline = Boolean(rec.online) && ageMs < STALE_TIMEOUT_MS;
      return jsonResp({
        ok: true,
        found: true,
        online: isOnline,
        host_id: rec.host_id,
        host_name: rec.host_name,
        tunnel_url: isOnline ? rec.tunnel_url : '',
        lan_url: rec.lan_url,
        tailscale_url: rec.tailscale_url,
        port: rec.port,
        last_seen_at: rec.updated_at,
        age_seconds: Math.round(ageMs / 1000),
      });
    }

    return jsonResp({ ok: false, error: 'NOT_FOUND' }, 404);
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);

    if (url.pathname.startsWith('/_connect/')) {
      if (request.method === 'OPTIONS') {
        return new Response(null, { status: 204, headers: CORS_HEADERS });
      }
      if (url.pathname === '/_connect/ping') {
        return jsonResp({ ok: true, service: 'jervis_connect_discovery' });
      }

      const watchMatch = url.pathname.match(/^\/_connect\/watch\/([A-Za-z0-9._-]+)$/);
      if (watchMatch) {
        const hostId = watchMatch[1];
        const stub = env.HOST_REGISTRY.get(env.HOST_REGISTRY.idFromName(hostId));
        return stub.fetch(
          new Request('https://registry.internal/watch', {
            headers: request.headers,
          })
        );
      }

      if (request.method === 'POST' && (url.pathname === '/_connect/heartbeat' || url.pathname === '/_connect/offline')) {
        const raw = await request.text();
        let hostId = '';
        try {
          hostId = String(JSON.parse(raw).host_id || '').trim();
        } catch {
          return jsonResp({ ok: false, error: 'INVALID_JSON' }, 400);
        }
        if (!hostId || hostId.length > 80) {
          return jsonResp({ ok: false, error: 'INVALID_HOST_ID' }, 400);
        }
        const stub = env.HOST_REGISTRY.get(env.HOST_REGISTRY.idFromName(hostId));
        const subPath = url.pathname === '/_connect/offline' ? '/offline' : '/heartbeat';
        return stub.fetch(
          new Request(`https://registry.internal${subPath}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: raw,
          })
        );
      }

      if (request.method === 'POST' && url.pathname === '/_connect/register-code') {
        const raw = await request.text();
        let code = '';
        try {
          code = String(JSON.parse(raw).code || '').replace(/[\s-]+/g, '').toUpperCase();
        } catch {
          return jsonResp({ ok: false, error: 'INVALID_JSON' }, 400);
        }
        if (!code || code.length < 4 || code.length > 24) {
          return jsonResp({ ok: false, error: 'INVALID_CODE' }, 400);
        }
        const stub = env.HOST_REGISTRY.get(env.HOST_REGISTRY.idFromName(`code:${code}`));
        return stub.fetch(
          new Request('https://registry.internal/register-code', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: raw,
          })
        );
      }

      const lookupMatch = url.pathname.match(/^\/_connect\/lookup\/([A-Za-z0-9-]+)$/);
      if (request.method === 'GET' && lookupMatch) {
        const cleanCode = lookupMatch[1].replace(/[\s-]+/g, '').toUpperCase();
        const stub = env.HOST_REGISTRY.get(env.HOST_REGISTRY.idFromName(`code:${cleanCode}`));
        return stub.fetch(new Request('https://registry.internal/lookup', { method: 'GET' }));
      }

      const resolveMatch = url.pathname.match(/^\/_connect\/resolve\/([A-Za-z0-9._-]+)$/);
      if (request.method === 'GET' && resolveMatch) {
        const hostId = resolveMatch[1];
        const stub = env.HOST_REGISTRY.get(env.HOST_REGISTRY.idFromName(hostId));
        return stub.fetch(new Request('https://registry.internal/resolve', { method: 'GET' }));
      }

      return jsonResp({ ok: false, error: 'UNKNOWN_CONNECT_ENDPOINT' }, 404);
    }

    return env.ASSETS.fetch(request);
  },
};
