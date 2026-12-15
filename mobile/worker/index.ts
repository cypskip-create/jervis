/**
 * Jervis Connect — Cloudflare Worker Edge Static Assets + Direct Zero-DNS WebSocket Tunnel & Proxy
 *
 * Instant <1s Mobile <-> Desktop Reconnect Architecture (Zero random trycloudflare subdomains!):
 *  1. Desktop App opens ONE persistent outbound WebSocket (`wss://<worker>/_connect/tunnel/:hostId`)
 *     authenticated with its SHA-256 hashed `beacon_secret`. Connects in ~250ms, works through any NAT/firewall.
 *  2. Mobile PWA makes SAME-ORIGIN HTTPS requests to `https://<worker>/_connect/proxy/:hostId/api/...`
 *     (ZERO DNS propagation delay, ZERO iOS NXDOMAIN cache, ZERO CORS OPTIONS preflights!).
 *  3. Durable Object (`HostRegistry`) forwards each HTTP request down the persistent Desktop WebSocket
 *     (which executes against `http://127.0.0.1:8790` with full SHA-256 device-token auth) and streams
 *     live `state` / `quotes_tick` events + instant `host_online` / `host_offline` push to watching phones!
 *  4. Uses Cloudflare WebSocket Hibernation API (`acceptWebSocket` with tags `desktop` & `watcher`)
 *     so idle connections cost $0 CPU on the Free Plan while waking in <5ms on demand.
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

interface PendingProxyReq {
  resolve: (resp: Response) => void;
  timer: ReturnType<typeof setTimeout>;
}

const STALE_TIMEOUT_MS = 65_000;

const CORS_HEADERS: Record<string, string> = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, PATCH, PUT, DELETE, OPTIONS',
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
    acceptWebSocket?: (ws: any, tags?: string[]) => void;
    getWebSockets?: (tag?: string) => any[];
    getTags?: (ws: any) => string[];
  };
  private watchersFallback: Set<any> = new Set();
  private desktopFallback: Set<any> = new Set();
  private pendingProxy: Map<string, PendingProxyReq> = new Map();

  constructor(state: any) {
    this.ctx = state;
  }

  private getSocketsByTag(tag: 'desktop' | 'watcher'): any[] {
    if (typeof this.ctx.getWebSockets === 'function') {
      try {
        return this.ctx.getWebSockets(tag) || [];
      } catch {
        // fallback below
      }
    }
    return Array.from(tag === 'desktop' ? this.desktopFallback : this.watchersFallback);
  }

  private getActiveDesktopSocket(excludeWs?: any): any | null {
    const list = this.getSocketsByTag('desktop');
    for (let i = list.length - 1; i >= 0; i--) {
      const ws = list[i];
      if (!ws || ws === excludeWs) continue;
      if (ws.readyState === undefined || ws.readyState === 1) {
        return ws;
      }
    }
    return null;
  }

  private broadcastWatchers(payload: unknown): void {
    const msg = JSON.stringify(payload);
    for (const ws of this.getSocketsByTag('watcher')) {
      try {
        ws.send(msg);
      } catch {
        this.watchersFallback.delete(ws);
      }
    }
  }

  private notifyDesktopWatcherCount(excludeWs?: any): void {
    const ds = this.getActiveDesktopSocket(excludeWs);
    if (!ds) return;
    const count = this.getSocketsByTag('watcher').filter((w) => w && w !== excludeWs).length;
    try {
      ds.send(JSON.stringify({ type: 'watchers', count }));
    } catch {
      // ignore
    }
  }

  private handleSocketText(ws: any, rawMsg: string): void {
    if (rawMsg === 'ping') {
      try {
        ws.send('pong');
      } catch {
        // ignore
      }
      return;
    }
    let data: any;
    try {
      data = JSON.parse(rawMsg);
    } catch {
      return;
    }
    if (!data || typeof data !== 'object') return;

    if (data.type === 'ping') {
      try {
        ws.send(JSON.stringify({ type: 'pong', ts: Date.now() }));
      } catch {
        // ignore
      }
      return;
    }

    // Response from Desktop for an active proxied HTTP request
    if (data.type === 'http_res' && data.id) {
      const pending = this.pendingProxy.get(String(data.id));
      if (!pending) return;
      this.pendingProxy.delete(String(data.id));
      clearTimeout(pending.timer);
      const status = Number(data.status || 200);
      const outHeaders = new Headers(CORS_HEADERS);
      const srcHeaders = data.headers && typeof data.headers === 'object' ? data.headers : {};
      for (const [k, v] of Object.entries(srcHeaders)) {
        const lk = k.toLowerCase();
        if (lk === 'content-encoding' || lk === 'transfer-encoding' || lk === 'content-length' || lk === 'connection') {
          continue;
        }
        outHeaders.set(k, String(v));
      }
      if (!outHeaders.has('Content-Type')) {
        outHeaders.set('Content-Type', 'application/json');
      }
      const bodyStr = typeof data.body === 'string' ? data.body : JSON.stringify(data.body ?? {});
      pending.resolve(new Response(bodyStr, { status, headers: outHeaders }));
      return;
    }

    // Live trading state / quotes tick pushed by Desktop -> fan out to watching phones!
    if (data.type === 'live_event') {
      this.broadcastWatchers({
        type: 'live_event',
        event: String(data.event || 'state'),
        data: data.data,
      });
    }
  }

  private async handleSocketClosed(ws: any): Promise<void> {
    let wasDesktop = this.desktopFallback.has(ws);
    if (!wasDesktop && typeof this.ctx.getTags === 'function') {
      try {
        wasDesktop = (this.ctx.getTags(ws) || []).includes('desktop');
      } catch {
        wasDesktop = !this.watchersFallback.has(ws);
      }
    }
    this.watchersFallback.delete(ws);
    this.desktopFallback.delete(ws);

    // Check if any OTHER desktop tunnel socket remains connected
    const activeDesk = this.getActiveDesktopSocket(ws);
    if (!activeDesk && wasDesktop) {
      // Fail all in-flight proxied requests cleanly so mobile gets fast 503 instead of 25s hang
      for (const [id, pending] of this.pendingProxy.entries()) {
        clearTimeout(pending.timer);
        pending.resolve(jsonResp({ ok: false, error: 'HOST_DISCONNECTED' }, 503));
        this.pendingProxy.delete(id);
      }
      const rec = await this.ctx.storage.get<HostRecord>('host');
      if (rec && rec.online) {
        rec.online = false;
        rec.last_seen_ms = Date.now();
        await this.ctx.storage.put('host', rec);
        this.broadcastWatchers({
          type: 'host_offline',
          online: false,
          host_id: rec.host_id,
          host_name: rec.host_name,
        });
      }
    } else {
      this.notifyDesktopWatcherCount(ws);
    }
  }

  webSocketMessage(ws: any, message: string | ArrayBuffer): void {
    const text = typeof message === 'string' ? message : new TextDecoder().decode(message);
    this.handleSocketText(ws, text);
  }

  async webSocketClose(ws: any): Promise<void> {
    await this.handleSocketClosed(ws);
  }

  async webSocketError(ws: any): Promise<void> {
    await this.handleSocketClosed(ws);
  }

  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);
    const action = url.pathname;
    const publicOrigin = request.headers.get('X-Public-Origin') || '';

    // 1. Desktop Persistent Reverse Tunnel WebSocket (`/_connect/tunnel/:hostId`)
    if (action === '/tunnel' && request.headers.get('Upgrade')?.toLowerCase() === 'websocket') {
      const hostId = String(url.searchParams.get('host_id') || '').trim();
      const secret = String(url.searchParams.get('secret') || '').trim();
      const hostName = String(url.searchParams.get('host_name') || 'Jervis Host').slice(0, 64);
      const lanUrl = String(url.searchParams.get('lan_url') || '').trim().replace(/\/+$/, '');
      const port = Number(url.searchParams.get('port') || 8790);
      if (!hostId || !secret) {
        return jsonResp({ ok: false, error: 'MISSING_HOST_OR_SECRET' }, 400);
      }
      const secretHash = await sha256Hex(secret);
      const existing = await this.ctx.storage.get<HostRecord>('host');
      if (existing && existing.secret_hash && existing.secret_hash !== secretHash) {
        return jsonResp({ ok: false, error: 'SECRET_MISMATCH' }, 403);
      }

      const Pair = (globalThis as any).WebSocketPair;
      if (!Pair) return jsonResp({ ok: false, error: 'WS_UNSUPPORTED' }, 426);

      const pair = new Pair();
      const client = pair[0];
      const server = pair[1];
      const prevDesktopSockets = this.getSocketsByTag('desktop');
      if (typeof this.ctx.acceptWebSocket === 'function') {
        this.ctx.acceptWebSocket(server, ['desktop']);
      } else {
        server.accept();
        this.desktopFallback.add(server);
        server.addEventListener('message', (ev: any) => this.webSocketMessage(server, ev.data));
        server.addEventListener('close', () => {
          void this.handleSocketClosed(server);
        });
      }

      // Cleanly close any stale previous desktop sockets AFTER accepting the replacement
      for (const oldWs of prevDesktopSockets) {
        if (oldWs === server) continue;
        try {
          oldWs.close(1000, 'Replaced by newer desktop session');
        } catch {
          // ignore
        }
        this.desktopFallback.delete(oldWs);
      }

      const proxyUrl = publicOrigin ? `${publicOrigin.replace(/\/+$/, '')}/_connect/proxy/${encodeURIComponent(hostId)}` : '';
      const rec: HostRecord = {
        host_id: hostId,
        host_name: hostName || existing?.host_name || 'Jervis Host',
        secret_hash: existing?.secret_hash || secretHash,
        online: true,
        tunnel_url: proxyUrl || existing?.tunnel_url || '',
        lan_url: lanUrl || existing?.lan_url || '',
        tailscale_url: existing?.tailscale_url || '',
        port,
        updated_at: new Date().toISOString(),
        last_seen_ms: Date.now(),
      };
      await this.ctx.storage.put('host', rec);

      // Tell desktop how many phones are currently watching
      const watcherCount = this.getSocketsByTag('watcher').length;
      try {
        server.send(JSON.stringify({ type: 'tunnel_ready', host_id: hostId, proxy_url: proxyUrl, watchers: watcherCount }));
      } catch {
        // ignore
      }

      // Instantly wake every watching phone in <30ms with the permanent zero-DNS proxy URL!
      this.broadcastWatchers({
        type: 'host_online',
        online: true,
        host_id: rec.host_id,
        host_name: rec.host_name,
        proxy_url: proxyUrl,
        tunnel_url: proxyUrl || rec.tunnel_url,
        lan_url: rec.lan_url,
        tailscale_url: rec.tailscale_url,
        last_seen_at: rec.updated_at,
      });

      return new Response(null, { status: 101, webSocket: client } as any);
    }

    // 2. Same-Origin HTTP Reverse Proxy (`/_connect/proxy/:hostId/<api-path>`)
    if (action.startsWith('/proxy/')) {
      const desktopWs = this.getActiveDesktopSocket();
      if (!desktopWs) {
        return jsonResp({ ok: false, error: 'HOST_OFFLINE', detail: 'Jervis Desktop is currently offline.' }, 503);
      }

      const forwardPath = action.slice('/proxy'.length) + (url.search || '');
      const reqId = crypto.randomUUID();
      const method = request.method.toUpperCase();
      const fwdHeaders: Record<string, string> = {};
      for (const hName of ['authorization', 'content-type', 'accept', 'cookie', 'x-jervis-remote']) {
        const val = request.headers.get(hName);
        if (val) fwdHeaders[hName] = val;
      }
      fwdHeaders['x-jervis-remote'] = '1';
      const cfIp = request.headers.get('cf-connecting-ip');
      if (cfIp) fwdHeaders['cf-connecting-ip'] = cfIp;

      const bodyText = method === 'GET' || method === 'HEAD' ? '' : await request.text();

      return await new Promise<Response>((resolve) => {
        const timer = setTimeout(() => {
          if (this.pendingProxy.has(reqId)) {
            this.pendingProxy.delete(reqId);
            resolve(jsonResp({ ok: false, error: 'GATEWAY_TIMEOUT' }, 504));
          }
        }, 25_000);

        this.pendingProxy.set(reqId, { resolve, timer });
        try {
          desktopWs.send(
            JSON.stringify({
              type: 'http_req',
              id: reqId,
              method,
              path: forwardPath,
              headers: fwdHeaders,
              body: bodyText,
            })
          );
        } catch {
          clearTimeout(timer);
          this.pendingProxy.delete(reqId);
          resolve(jsonResp({ ok: false, error: 'TUNNEL_SEND_FAILED' }, 502));
        }
      });
    }

    // 3. Phone Instant Push + Live Event WebSocket (`/_connect/watch/:hostId`)
    if (action === '/watch' && request.headers.get('Upgrade')?.toLowerCase() === 'websocket') {
      const Pair = (globalThis as any).WebSocketPair;
      if (!Pair) return jsonResp({ ok: false, error: 'WS_UNSUPPORTED' }, 426);
      const pair = new Pair();
      const client = pair[0];
      const server = pair[1];
      if (typeof this.ctx.acceptWebSocket === 'function') {
        this.ctx.acceptWebSocket(server, ['watcher']);
      } else {
        server.accept();
        this.watchersFallback.add(server);
        server.addEventListener('message', (ev: any) => this.webSocketMessage(server, ev.data));
        server.addEventListener('close', () => {
          void this.handleSocketClosed(server);
        });
      }

      const desktopLive = Boolean(this.getActiveDesktopSocket());
      const rec = await this.ctx.storage.get<HostRecord>('host');
      if (rec) {
        const ageMs = Date.now() - Number(rec.last_seen_ms || 0);
        const isOnline = desktopLive || (Boolean(rec.online) && ageMs < STALE_TIMEOUT_MS);
        const proxyUrl =
          desktopLive && publicOrigin
            ? `${publicOrigin.replace(/\/+$/, '')}/_connect/proxy/${encodeURIComponent(rec.host_id)}`
            : '';
        try {
          server.send(
            JSON.stringify({
              type: isOnline ? 'host_online' : 'host_offline',
              online: isOnline,
              direct_tunnel: desktopLive,
              host_id: rec.host_id,
              host_name: rec.host_name,
              proxy_url: proxyUrl,
              tunnel_url: proxyUrl || (isOnline ? rec.tunnel_url : ''),
              lan_url: rec.lan_url,
              tailscale_url: rec.tailscale_url,
              last_seen_at: rec.updated_at,
            })
          );
        } catch {
          // ignore
        }
      }
      this.notifyDesktopWatcherCount();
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

      const desktopLive = Boolean(this.getActiveDesktopSocket());
      const isOnline = action === '/heartbeat' && body.online !== false;
      const proxyUrl =
        desktopLive && publicOrigin
          ? `${publicOrigin.replace(/\/+$/, '')}/_connect/proxy/${encodeURIComponent(hostId)}`
          : '';
      const rec: HostRecord = {
        host_id: hostId,
        host_name: String(body.host_name || existing?.host_name || 'Jervis Host').slice(0, 64),
        secret_hash: existing?.secret_hash || secretHash,
        online: isOnline || desktopLive,
        tunnel_url: isOnline ? String(body.tunnel_url || proxyUrl || '').trim().replace(/\/+$/, '') : '',
        lan_url: String(body.lan_url || existing?.lan_url || '').trim().replace(/\/+$/, ''),
        tailscale_url: String(body.tailscale_url || existing?.tailscale_url || '').trim().replace(/\/+$/, ''),
        port: Number(body.port || existing?.port || 8790),
        updated_at: String(body.updated_at || new Date().toISOString()),
        last_seen_ms: Date.now(),
      };
      await this.ctx.storage.put('host', rec);

      this.broadcastWatchers({
        type: rec.online ? 'host_online' : 'host_offline',
        online: rec.online,
        direct_tunnel: desktopLive,
        host_id: rec.host_id,
        host_name: rec.host_name,
        proxy_url: proxyUrl,
        tunnel_url: proxyUrl || rec.tunnel_url,
        lan_url: rec.lan_url,
        tailscale_url: rec.tailscale_url,
        last_seen_at: rec.updated_at,
      });

      return jsonResp({ ok: true, host_id: rec.host_id, online: rec.online, direct_tunnel: desktopLive });
    }

    if (request.method === 'GET' && action === '/resolve') {
      const desktopLive = Boolean(this.getActiveDesktopSocket());
      const rec = await this.ctx.storage.get<HostRecord>('host');
      if (!rec) {
        return jsonResp({ ok: true, found: false, online: false, direct_tunnel: desktopLive });
      }
      const ageMs = Date.now() - Number(rec.last_seen_ms || 0);
      const isOnline = desktopLive || (Boolean(rec.online) && ageMs < STALE_TIMEOUT_MS);
      const proxyUrl =
        desktopLive && publicOrigin
          ? `${publicOrigin.replace(/\/+$/, '')}/_connect/proxy/${encodeURIComponent(rec.host_id)}`
          : '';
      return jsonResp({
        ok: true,
        found: true,
        online: isOnline,
        direct_tunnel: desktopLive,
        host_id: rec.host_id,
        host_name: rec.host_name,
        proxy_url: proxyUrl,
        tunnel_url: proxyUrl || (isOnline ? rec.tunnel_url : ''),
        lan_url: rec.lan_url,
        tailscale_url: rec.tailscale_url,
        port: rec.port,
        last_seen_at: rec.updated_at,
        age_seconds: desktopLive ? 0 : Math.round(ageMs / 1000),
      });
    }

    return jsonResp({ ok: false, error: 'NOT_FOUND' }, 404);
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    const origin = url.origin;

    if (url.pathname.startsWith('/_connect/')) {
      if (request.method === 'OPTIONS') {
        return new Response(null, { status: 204, headers: CORS_HEADERS });
      }
      if (url.pathname === '/_connect/ping') {
        return jsonResp({ ok: true, service: 'jervis_connect_relay_v2' });
      }

      // Desktop outbound WebSocket reverse tunnel (`/_connect/tunnel/:hostId`)
      const tunnelMatch = url.pathname.match(/^\/_connect\/tunnel\/([A-Za-z0-9._-]+)$/);
      if (tunnelMatch) {
        const hostId = tunnelMatch[1];
        const stub = env.HOST_REGISTRY.get(env.HOST_REGISTRY.idFromName(hostId));
        const innerUrl = new URL(`https://registry.internal/tunnel${url.search}`);
        innerUrl.searchParams.set('host_id', hostId);
        const hdrs = new Headers(request.headers);
        hdrs.set('X-Public-Origin', origin);
        return stub.fetch(new Request(innerUrl.toString(), { headers: hdrs }));
      }

      // Same-Origin HTTP Reverse Proxy (`/_connect/proxy/:hostId/...`)
      const proxyMatch = url.pathname.match(/^\/_connect\/proxy\/([A-Za-z0-9._-]+)(\/.*)$/);
      if (proxyMatch) {
        const hostId = proxyMatch[1];
        const restPath = proxyMatch[2];
        const stub = env.HOST_REGISTRY.get(env.HOST_REGISTRY.idFromName(hostId));
        const hdrs = new Headers(request.headers);
        hdrs.set('X-Public-Origin', origin);
        const method = request.method.toUpperCase();
        return stub.fetch(
          new Request(`https://registry.internal/proxy${restPath}${url.search}`, {
            method,
            headers: hdrs,
            body: method === 'GET' || method === 'HEAD' ? undefined : request.body,
          })
        );
      }

      // Phone instant push + live event WebSocket (`/_connect/watch/:hostId`)
      const watchMatch = url.pathname.match(/^\/_connect\/watch\/([A-Za-z0-9._-]+)$/);
      if (watchMatch) {
        const hostId = watchMatch[1];
        const stub = env.HOST_REGISTRY.get(env.HOST_REGISTRY.idFromName(hostId));
        const hdrs = new Headers(request.headers);
        hdrs.set('X-Public-Origin', origin);
        return stub.fetch(new Request('https://registry.internal/watch', { headers: hdrs }));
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
            headers: { 'Content-Type': 'application/json', 'X-Public-Origin': origin },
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
            headers: { 'Content-Type': 'application/json', 'X-Public-Origin': origin },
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
        return stub.fetch(
          new Request('https://registry.internal/resolve', {
            method: 'GET',
            headers: { 'X-Public-Origin': origin },
          })
        );
      }

      return jsonResp({ ok: false, error: 'UNKNOWN_CONNECT_ENDPOINT' }, 404);
    }

    return env.ASSETS.fetch(request);
  },
};
