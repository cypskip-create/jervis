/**
 * Jervis Connect Client — T3-Code-Style Simple Pairing, Zero-Code Approval & Multi-Route Failover
 */

export interface HostRoute {
  id: string;
  kind: string;
  label: string;
  url: string;
  priority: number;
  encrypted: boolean;
  latencyMs?: number | null;
  healthy?: boolean;
}

export interface ConnectSession {
  hostId: string;
  hostName: string;
  activeBaseUrl: string;
  deviceId: string;
  deviceName: string;
  deviceToken: string;
  status: 'LOCAL' | 'ACTIVE' | 'PENDING_APPROVAL' | 'UNPAIRED' | 'OFFLINE';
  routes: HostRoute[];
  activeRouteKind: string;
  latencyMs: number | null;
  discoveryUrl?: string;
}

const STORAGE_KEY = 'jervis_connect_session_v2';
const FP_KEY = 'jervis_device_fingerprint_v1';

export function getOrCreateFingerprint(): string {
  let fp = localStorage.getItem(FP_KEY);
  if (!fp) {
    const bytes = new Uint8Array(12);
    crypto.getRandomValues(bytes);
    fp = Array.from(bytes)
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
    localStorage.setItem(FP_KEY, fp);
  }
  return fp;
}

export function detectPlatform(): string {
  const ua = navigator.userAgent.toLowerCase();
  if (/iphone|ipad|ipod/.test(ua)) return 'ios';
  if (/android/.test(ua)) return 'android';
  return 'mobile_web';
}

export function defaultDeviceName(): string {
  const ua = navigator.userAgent;
  if (/iPhone/.test(ua)) return 'iPhone';
  if (/iPad/.test(ua)) return 'iPad';
  if (/Android/.test(ua)) return 'Android';
  return 'Mobile';
}

export function isIpOrLocalHost(host: string): boolean {
  try {
    const clean = host.includes('://') ? host : `http://${host}`;
    const hostname = new URL(clean).hostname.replace(/^\[|\]$/g, '').toLowerCase();
    if (hostname === 'localhost' || hostname.endsWith('.local') || hostname.includes(':')) {
      return true;
    }
    const octets = hostname.split('.');
    return octets.length === 4 && octets.every((o) => /^\d{1,3}$/.test(o) && Number(o) <= 255);
  } catch {
    return false;
  }
}

/**
 * Exact T3 Code host normalization:
 * IP addresses (`192.168.x.x:8790`) default to `http://` (preventing HTTPS-to-HTTP `Invalid HTTP request`),
 * while domain names (`xxx.trycloudflare.com`) default to `https://`.
 */
export function normalizeHostUrl(raw: string): string {
  const trimmed = (raw || '').trim().replace(/\/+$/, '');
  if (!trimmed) return defaultBaseUrl();
  const buildClean = (u: URL): string => {
    const cleanPath = u.pathname.replace(/\/+$/, '');
    // Preserve `/_connect/proxy/<hostId>` base path for zero-DNS same-origin Durable Object tunnel!
    const keptPath = cleanPath.startsWith('/_connect/proxy/') ? cleanPath : '';
    return `${u.protocol}//${u.host}${keptPath}`;
  };
  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
    try {
      const u = new URL(trimmed);
      // Guard against accidental https:// on a plain LAN IP:8790
      if (u.protocol === 'https:' && isIpOrLocalHost(u.host) && (u.port === '8790' || !u.port)) {
        u.protocol = 'http:';
      }
      return buildClean(u);
    } catch {
      return trimmed;
    }
  }
  const scheme = isIpOrLocalHost(trimmed) ? 'http' : 'https';
  try {
    const u = new URL(`${scheme}://${trimmed}`);
    return buildClean(u);
  } catch {
    return `${scheme}://${trimmed}`;
  }
}

export function formatHostDisplay(url: string): string {
  return (url || '').replace(/^https?:\/\//i, '').replace(/\/+$/, '');
}

/**
 * Smartly parse either a bare 6-digit code (`482 913`), a short link (`http://192.168.2.147:8790/m/482913`),
 * or a legacy `?code=...` URL into `{ host, code }`.
 */
export function parsePairingInput(raw: string): { host?: string; code: string } {
  const trimmed = (raw || '').trim();
  if (!trimmed) return { code: '' };

  if (trimmed.includes('://') || trimmed.includes('/m/')) {
    try {
      const u = new URL(trimmed.includes('://') ? trimmed : `http://${trimmed}`);
      const host = `${u.protocol}//${u.host}`;
      const mPath = u.pathname.match(/\/m\/([A-Za-z0-9-]+)/);
      if (mPath) return { host: normalizeHostUrl(host), code: mPath[1] };
      const hashSp = new URLSearchParams(u.hash.replace(/^#/, ''));
      const c = hashSp.get('code') || hashSp.get('token') || u.searchParams.get('code') || u.searchParams.get('token') || '';
      return { host: normalizeHostUrl(host), code: c };
    } catch {
      // fall through
    }
  }

  // Strip accidental `&secret=...` tail or spaces
  const beforeAmp = trimmed.split('&')[0].trim();
  const digits = beforeAmp.replace(/[\s-]+/g, '');
  if (/^\d{6}$/.test(digits)) return { code: digits };
  return { code: beforeAmp.toUpperCase() };
}

export function defaultBaseUrl(): string {
  if (typeof window !== 'undefined' && window.location.origin.startsWith('http')) {
    return window.location.origin;
  }
  return 'http://127.0.0.1:8790';
}

export function detectDiscoveryOrigin(): string {
  if (typeof window === 'undefined') return '';
  const origin = window.location.origin || '';
  if (!origin.startsWith('https://')) return '';
  const lower = origin.toLowerCase();
  if (lower.includes('trycloudflare.com') || lower.includes('localhost') || lower.includes('127.0.0.1')) {
    return '';
  }
  return origin.replace(/\/+$/, '');
}

export function loadConnectSession(): ConnectSession {
  const autoDisc = detectDiscoveryOrigin();
  try {
    const raw = localStorage.getItem(STORAGE_KEY) || localStorage.getItem('jervis_connect_session_v1');
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<ConnectSession>;
      return {
        hostId: parsed.hostId || 'local-host',
        hostName: parsed.hostName || 'Jervis Host',
        activeBaseUrl: normalizeHostUrl(parsed.activeBaseUrl || defaultBaseUrl()),
        deviceId: parsed.deviceId || '',
        deviceName: parsed.deviceName || defaultDeviceName(),
        deviceToken: parsed.deviceToken || '',
        status: parsed.status || 'LOCAL',
        routes: Array.isArray(parsed.routes) ? parsed.routes : [],
        activeRouteKind: parsed.activeRouteKind || 'DIRECT_LAN',
        latencyMs: null,
        discoveryUrl: parsed.discoveryUrl || autoDisc,
      };
    }
  } catch {
    // ignore corrupted localStorage
  }
  const origin = defaultBaseUrl();
  return {
    hostId: 'local-host',
    hostName: 'Jervis Host',
    activeBaseUrl: origin,
    deviceId: '',
    deviceName: defaultDeviceName(),
    deviceToken: '',
    status: 'LOCAL',
    routes: [
      {
        id: 'origin',
        kind: origin.startsWith('https') ? 'CLOUDFLARE_TUNNEL' : 'DIRECT_LAN',
        label: origin.startsWith('https') ? 'Remote Tunnel' : 'Wi-Fi (Local Network)',
        url: origin,
        priority: 1,
        encrypted: origin.startsWith('https'),
      },
    ],
    activeRouteKind: origin.startsWith('https') ? 'CLOUDFLARE_TUNNEL' : 'DIRECT_LAN',
    latencyMs: null,
    discoveryUrl: autoDisc,
  };
}

export function saveConnectSession(session: ConnectSession): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
}

export function clearConnectToken(session: ConnectSession): ConnectSession {
  const next: ConnectSession = { ...session, deviceToken: '', deviceId: '', status: 'UNPAIRED' };
  saveConnectSession(next);
  return next;
}

export async function probeRoute(url: string, timeoutMs = 2200): Promise<{
  ok: boolean;
  latencyMs: number | null;
  hostId?: string;
  hostName?: string;
}> {
  const clean = normalizeHostUrl(url);
  const ctrl = new AbortController();
  const t0 = performance.now();
  const timer = window.setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(`${clean}/api/connect/ping`, {
      signal: ctrl.signal,
      cache: 'no-store',
      credentials: 'same-origin',
    });
    const ms = Math.round(performance.now() - t0);
    if (!res.ok) return { ok: false, latencyMs: null };
    const data = await res.json();
    return {
      ok: !!data.ok,
      latencyMs: ms,
      hostId: data.host_id,
      hostName: data.host_name,
    };
  } catch {
    return { ok: false, latencyMs: null };
  } finally {
    window.clearTimeout(timer);
  }
}

/**
 * Query our Cloudflare Worker discovery beacon (`/_connect/resolve/:hostId`) to learn
 * whether the laptop's Jervis Desktop App just came online with a fresh tunnel URL.
 */
export async function resolveHostFromDiscovery(session: ConnectSession): Promise<ConnectSession> {
  const disc = (session.discoveryUrl || detectDiscoveryOrigin() || '').replace(/\/+$/, '');
  if (!disc || !session.hostId || session.hostId === 'local-host') {
    return session;
  }
  const ctrl = new AbortController();
  const timer = window.setTimeout(() => ctrl.abort(), 3500);
  try {
    const res = await fetch(`${disc}/_connect/resolve/${encodeURIComponent(session.hostId)}`, {
      signal: ctrl.signal,
      cache: 'no-store',
    });
    if (!res.ok) return session;
    const data = await res.json();
    if (!data?.ok || !data?.found) return session;

    const merged: HostRoute[] = [];
    const seen = new Set<string>();
    const pushRoute = (r: HostRoute) => {
      const norm = normalizeHostUrl(r.url);
      if (!norm || seen.has(norm)) return;
      seen.add(norm);
      merged.push({ ...r, url: norm });
    };

    const preferredRemote = data.proxy_url || data.tunnel_url || '';
    if (data.online && preferredRemote) {
      pushRoute({
        id: data.proxy_url ? 'direct_ws_relay' : 'cloudflare_tunnel',
        kind: data.proxy_url ? 'DIRECT_WS_RELAY' : 'CLOUDFLARE_TUNNEL',
        label: data.proxy_url ? 'Jervis Instant Tunnel' : 'Cloudflare Tunnel',
        url: preferredRemote,
        priority: 1,
        encrypted: true,
      });
    }
    if (data.lan_url) {
      pushRoute({
        id: 'lan',
        kind: 'DIRECT_LAN',
        label: 'Wi-Fi (Local Network)',
        url: data.lan_url,
        priority: 2,
        encrypted: false,
      });
    }
    if (data.tailscale_url) {
      pushRoute({
        id: 'tailscale',
        kind: 'TAILSCALE_MESH',
        label: 'Tailscale',
        url: data.tailscale_url,
        priority: 3,
        encrypted: true,
      });
    }
    for (const r of session.routes || []) {
      // Drop old dead trycloudflare URLs when discovery gave us a fresh one
      if (data.tunnel_url && r.url.includes('trycloudflare.com') && normalizeHostUrl(r.url) !== normalizeHostUrl(data.tunnel_url)) {
        continue;
      }
      pushRoute(r);
    }

    const next: ConnectSession = {
      ...session,
      hostName: data.host_name || session.hostName,
      discoveryUrl: disc,
      routes: merged.length ? merged : session.routes,
    };
    saveConnectSession(next);
    return next;
  } catch {
    return session;
  } finally {
    window.clearTimeout(timer);
  }
}

/**
 * Open an instant WebSocket push channel to our Cloudflare Durable Object (`/_connect/watch/:hostId`).
 * The exact millisecond your laptop's Jervis Desktop App comes online and passes its tunnel 200-OK check,
 * the Durable Object pushes `{ type: "host_online", tunnel_url, lan_url }` in <50ms (zero polling delay!).
 */
export function watchHostOnline(
  session: ConnectSession,
  callbacks:
    | ((update: { proxyUrl?: string; tunnelUrl?: string; lanUrl?: string; hostName?: string }) => void)
    | {
        onHostOnline?: (update: { proxyUrl?: string; tunnelUrl?: string; lanUrl?: string; hostName?: string }) => void;
        onHostOffline?: () => void;
        onLiveEvent?: (event: string, data: any) => void;
      }
): () => void {
  const handlers = typeof callbacks === 'function' ? { onHostOnline: callbacks } : callbacks;
  const disc = (session.discoveryUrl || detectDiscoveryOrigin() || '').replace(/\/+$/, '');
  if (!disc || !session.hostId || session.hostId === 'local-host') {
    return () => {};
  }
  const wsUrl = `${disc.replace(/^https:/, 'wss:').replace(/^http:/, 'ws:')}/_connect/watch/${encodeURIComponent(session.hostId)}`;
  let ws: WebSocket | null = null;
  let pingTimer: number | null = null;
  let reconnectTimer: number | null = null;
  let closed = false;

  const connect = () => {
    if (closed) return;
    try {
      ws = new WebSocket(wsUrl);
      ws.onopen = () => {
        if (pingTimer !== null) window.clearInterval(pingTimer);
        pingTimer = window.setInterval(() => {
          try {
            if (ws?.readyState === WebSocket.OPEN) ws.send('ping');
          } catch {
            // ignore
          }
        }, 22000);
      };
      ws.onmessage = (ev) => {
        if (ev.data === 'pong') return;
        try {
          const msg = JSON.parse(String(ev.data));
          if (msg?.type === 'live_event' && handlers.onLiveEvent) {
            handlers.onLiveEvent(String(msg.event || 'state'), msg.data);
            return;
          }
          if (msg?.type === 'host_offline' || msg?.online === false) {
            handlers.onHostOffline?.();
            return;
          }
          if (msg?.online && (msg?.proxy_url || msg?.tunnel_url || msg?.lan_url)) {
            handlers.onHostOnline?.({
              proxyUrl: msg.proxy_url || undefined,
              tunnelUrl: msg.proxy_url || msg.tunnel_url || undefined,
              lanUrl: msg.lan_url || undefined,
              hostName: msg.host_name || undefined,
            });
          }
        } catch {
          // ignore
        }
      };
      ws.onclose = () => {
        if (pingTimer !== null) {
          window.clearInterval(pingTimer);
          pingTimer = null;
        }
        if (!closed) {
          reconnectTimer = window.setTimeout(connect, 1800);
        }
      };
    } catch {
      if (!closed) {
        reconnectTimer = window.setTimeout(connect, 2500);
      }
    }
  };

  connect();
  return () => {
    closed = true;
    if (pingTimer !== null) window.clearInterval(pingTimer);
    if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
    try {
      ws?.close();
    } catch {
      // ignore
    }
  };
}

export async function probeAndSelectBestRoute(
  session: ConnectSession,
  hintTunnelUrl?: string
): Promise<ConnectSession> {
  const pageIsHttps = typeof window !== 'undefined' && window.location.protocol === 'https:';
  const disc = (session.discoveryUrl || detectDiscoveryOrigin() || '').replace(/\/+$/, '');
  const curUrl = session.activeBaseUrl ? normalizeHostUrl(session.activeBaseUrl) : '';
  const hintClean = hintTunnelUrl ? normalizeHostUrl(hintTunnelUrl) : '';
  const sameOriginProxy =
    disc && session.hostId && session.hostId !== 'local-host'
      ? normalizeHostUrl(`${disc}/_connect/proxy/${encodeURIComponent(session.hostId)}`)
      : '';

  // FAST PATH 0: Permanent Same-Origin Zero-DNS Durable Object Proxy (`/_connect/proxy/:hostId`)!
  // Zero DNS lookup, zero CORS preflight, zero random trycloudflare domain -> <250ms instant connect!
  const instantTarget = hintClean || sameOriginProxy;
  if (instantTarget && (!pageIsHttps || instantTarget.startsWith('https://'))) {
    const pInstant = await probeRoute(instantTarget, 2400);
    if (pInstant.ok) {
      const isProxy = instantTarget.includes('/_connect/proxy/');
      const nextRoutes: HostRoute[] = [
        {
          id: isProxy ? 'direct_ws_relay' : 'cloudflare_tunnel',
          kind: isProxy ? 'DIRECT_WS_RELAY' : 'CLOUDFLARE_TUNNEL',
          label: isProxy ? 'Jervis Instant Tunnel' : 'Cloudflare Tunnel',
          url: instantTarget,
          priority: 1,
          encrypted: instantTarget.startsWith('https://'),
          healthy: true,
          latencyMs: pInstant.latencyMs,
        },
        ...(session.routes || []).filter(
          (r) => !r.url.includes('trycloudflare.com') && normalizeHostUrl(r.url) !== instantTarget
        ),
      ];
      const next: ConnectSession = {
        ...session,
        discoveryUrl: disc || session.discoveryUrl,
        activeBaseUrl: instantTarget,
        activeRouteKind: isProxy ? 'DIRECT_WS_RELAY' : instantTarget.startsWith('https://') ? 'CLOUDFLARE_TUNNEL' : 'DIRECT_LAN',
        latencyMs: pInstant.latencyMs,
        hostId: pInstant.hostId || session.hostId,
        hostName: pInstant.hostName || session.hostName,
        routes: nextRoutes,
        status: session.deviceToken ? 'ACTIVE' : 'LOCAL',
      };
      saveConnectSession(next);
      return next;
    }
  }

  // FAST PATH 1: Race current activeBaseUrl IN PARALLEL with Cloudflare Worker discovery (if different from instantTarget)
  const canProbeCurrent = Boolean(curUrl) && curUrl !== instantTarget && (!pageIsHttps || curUrl.startsWith('https://'));
  const curProbePromise: Promise<{ ok: boolean; latencyMs: number | null; hostId?: string; hostName?: string }> =
    canProbeCurrent ? probeRoute(curUrl, 2000) : Promise.resolve({ ok: false, latencyMs: null });
  const discPromise = resolveHostFromDiscovery(session);

  const curRes = await curProbePromise;
  if (curRes.ok) {
    const next: ConnectSession = {
      ...session,
      activeBaseUrl: curUrl,
      activeRouteKind: curUrl.includes('/_connect/proxy/')
        ? 'DIRECT_WS_RELAY'
        : curUrl.startsWith('https://')
          ? 'CLOUDFLARE_TUNNEL'
          : 'DIRECT_LAN',
      latencyMs: curRes.latencyMs,
      hostId: curRes.hostId || session.hostId,
      hostName: curRes.hostName || session.hostName,
      status: session.status === 'OFFLINE' ? (session.deviceToken ? 'ACTIVE' : 'LOCAL') : session.status,
    };
    saveConnectSession(next);
    return next;
  }

  // Fallback: probe remaining discovered routes (skipping ones just proved dead)
  const hydrated = await discPromise;
  const rawCandidates = hydrated.routes.length
    ? hydrated.routes
    : [
        {
          id: 'origin',
          kind: 'DIRECT_LAN',
          label: 'Wi-Fi (Local Network)',
          url: hydrated.activeBaseUrl || defaultBaseUrl(),
          priority: 1,
          encrypted: (hydrated.activeBaseUrl || defaultBaseUrl()).startsWith('https'),
        },
      ];

  const candidates = pageIsHttps
    ? rawCandidates.filter((r) => r.url.startsWith('https://'))
    : rawCandidates;
  const alreadyTried = new Set([instantTarget, canProbeCurrent ? curUrl : ''].filter(Boolean));
  const toProbe = (candidates.length ? candidates : rawCandidates).filter(
    (r) => !alreadyTried.has(normalizeHostUrl(r.url))
  );

  const probed = await Promise.all(
    toProbe.map(async (r) => {
      const p = await probeRoute(r.url, 2200);
      return {
        ...r,
        healthy: p.ok,
        latencyMs: p.latencyMs,
        _hostId: p.hostId,
        _hostName: p.hostName,
      };
    })
  );

  const healthy = probed
    .filter((r) => r.healthy)
    .sort((a, b) => a.priority - b.priority || (a.latencyMs ?? 9999) - (b.latencyMs ?? 9999));

  const best = healthy[0];
  const next: ConnectSession = {
    ...hydrated,
    routes: hydrated.routes.map((orig) => {
      const match = probed.find((p) => normalizeHostUrl(p.url) === normalizeHostUrl(orig.url));
      if (!match) return orig;
      const { _hostId: _a, _hostName: _b, ...rest } = match;
      return rest;
    }),
    activeBaseUrl: best ? best.url : hydrated.activeBaseUrl,
    activeRouteKind: best ? best.kind : 'OFFLINE',
    latencyMs: best ? best.latencyMs ?? null : null,
    hostId: best?._hostId || hydrated.hostId,
    hostName: best?._hostName || hydrated.hostName,
    status: best
      ? hydrated.status === 'OFFLINE'
        ? hydrated.deviceToken
          ? 'ACTIVE'
          : 'LOCAL'
        : hydrated.status
      : 'OFFLINE',
  };
  saveConnectSession(next);
  return next;
}

export async function lookupHostByCode(code: string): Promise<{ tunnelUrl: string; lanUrl: string; hostName: string } | null> {
  const disc = detectDiscoveryOrigin();
  const cleanCode = (code || '').replace(/[\s-]+/g, '').toUpperCase();
  if (!disc || !cleanCode) return null;
  try {
    const res = await fetch(`${disc}/_connect/lookup/${encodeURIComponent(cleanCode)}`, { cache: 'no-store' });
    if (!res.ok) return null;
    const data = await res.json();
    if (!data?.ok || !data?.found) return null;
    return {
      tunnelUrl: String(data.tunnel_url || ''),
      lanUrl: String(data.lan_url || ''),
      hostName: String(data.host_name || 'Jervis Host'),
    };
  } catch {
    return null;
  }
}

export async function redeemPairingCode(params: {
  baseUrl: string;
  code: string;
  deviceName?: string;
}): Promise<ConnectSession> {
  const parsed = parsePairingInput(params.code);
  const discOrigin = detectDiscoveryOrigin();
  let targetUrl = (parsed.host || params.baseUrl || '').trim();

  // If user is on Cloudflare Workers (`*.workers.dev`) and left Address empty or pointing at the frontend itself,
  // automatically look up the laptop's live Remote Tunnel URL from the 6-digit code!
  const normTarget = targetUrl ? normalizeHostUrl(targetUrl) : '';
  const isPointingAtFrontend = !normTarget || (discOrigin && normTarget === normalizeHostUrl(discOrigin));
  if (isPointingAtFrontend && discOrigin) {
    const looked = await lookupHostByCode(parsed.code);
    if (looked?.tunnelUrl) {
      targetUrl = looked.tunnelUrl;
    } else {
      throw new Error(
        'Enter the Remote Tunnel URL shown in Desktop -> Mobile Connect (https://....trycloudflare.com), or save this Cloudflare URL in Desktop -> Mobile Connect once to pair with 6 digits only.'
      );
    }
  }

  const clean = normalizeHostUrl(targetUrl);
  const platform = detectPlatform();
  const res = await fetch(`${clean}/api/connect/pair/redeem`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      code: parsed.code,
      device_name: params.deviceName || defaultDeviceName(),
      platform,
      fingerprint: getOrCreateFingerprint(),
      discovery_url: discOrigin,
    }),
  });
  let data: any = {};
  try {
    data = await res.json();
  } catch {
    throw new Error(`Host at ${formatHostDisplay(clean)} returned an invalid response (HTTP ${res.status}).`);
  }
  if (!res.ok || !data.ok) {
    throw new Error(data.detail || data.error || `Pairing failed (HTTP ${res.status})`);
  }
  return buildPairedSession(clean, data);
}

export async function requestHostAccess(params: {
  baseUrl: string;
  deviceName?: string;
}): Promise<{
  requestId: string;
  deviceId: string;
  verifyCode: string;
  hostName: string;
  baseUrl: string;
}> {
  const clean = normalizeHostUrl(params.baseUrl);
  const res = await fetch(`${clean}/api/connect/pair/request`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      device_name: params.deviceName || defaultDeviceName(),
      platform: detectPlatform(),
      fingerprint: getOrCreateFingerprint(),
      discovery_url: detectDiscoveryOrigin(),
    }),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) {
    throw new Error(data.detail || `Could not reach host (HTTP ${res.status})`);
  }
  return {
    requestId: data.request_id,
    deviceId: data.device_id,
    verifyCode: data.verify_code,
    hostName: data.host_name || 'Jervis Host',
    baseUrl: clean,
  };
}

export async function pollHostAccess(baseUrl: string, requestId: string): Promise<{
  status: 'PENDING_APPROVAL' | 'ACTIVE' | 'REVOKED';
  session?: ConnectSession;
}> {
  const clean = normalizeHostUrl(baseUrl);
  const res = await fetch(`${clean}/api/connect/pair/poll/${encodeURIComponent(requestId)}`, {
    cache: 'no-store',
    credentials: 'same-origin',
  });
  const data = await res.json();
  if (!res.ok || !data.ok) {
    throw new Error(data.detail || `Request expired`);
  }
  if (data.status === 'ACTIVE' && data.device_token) {
    return { status: 'ACTIVE', session: buildPairedSession(clean, data) };
  }
  return { status: data.status };
}

function buildPairedSession(cleanBaseUrl: string, data: any): ConnectSession {
  const routes: HostRoute[] = Array.isArray(data.routes) ? data.routes : [];
  if (!routes.some((r) => normalizeHostUrl(r.url) === cleanBaseUrl)) {
    routes.unshift({
      id: 'paired_origin',
      kind: cleanBaseUrl.startsWith('https') ? 'CLOUDFLARE_TUNNEL' : 'DIRECT_LAN',
      label: cleanBaseUrl.startsWith('https') ? 'Remote Tunnel' : 'Wi-Fi (Local Network)',
      url: cleanBaseUrl,
      priority: 0,
      encrypted: cleanBaseUrl.startsWith('https'),
    });
  }
  const session: ConnectSession = {
    hostId: data.host_id || 'jervis-host',
    hostName: data.host_name || 'Jervis Host',
    activeBaseUrl: cleanBaseUrl,
    deviceId: data.device_id || '',
    deviceName: data.device_name || defaultDeviceName(),
    deviceToken: data.device_token || '',
    status: data.requires_host_approval ? 'PENDING_APPROVAL' : 'ACTIVE',
    routes,
    activeRouteKind: cleanBaseUrl.startsWith('https') ? 'CLOUDFLARE_TUNNEL' : 'DIRECT_LAN',
    latencyMs: null,
    discoveryUrl: detectDiscoveryOrigin(),
  };
  saveConnectSession(session);
  return session;
}

/**
 * Extract auto-pair code from `/mobile/#code=482913` (from `/m/482913` QR scan) or `?code=482913`.
 */
export function extractPairFromLocation(): { host: string; code: string } | null {
  if (typeof window === 'undefined') return null;
  const hashSp = new URLSearchParams(window.location.hash.replace(/^#/, ''));
  const querySp = new URLSearchParams(window.location.search);
  const code =
    hashSp.get('code') ||
    hashSp.get('token') ||
    querySp.get('code') ||
    querySp.get('pair') ||
    querySp.get('token');
  if (!code) return null;
  const host = hashSp.get('host') || querySp.get('host') || window.location.origin;
  return { host: normalizeHostUrl(host), code };
}
