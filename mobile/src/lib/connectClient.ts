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
  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
    try {
      const u = new URL(trimmed);
      // Guard against accidental https:// on a plain LAN IP:8790
      if (u.protocol === 'https:' && isIpOrLocalHost(u.host) && (u.port === '8790' || !u.port)) {
        u.protocol = 'http:';
      }
      return `${u.protocol}//${u.host}`;
    } catch {
      return trimmed;
    }
  }
  const scheme = isIpOrLocalHost(trimmed) ? 'http' : 'https';
  try {
    const u = new URL(`${scheme}://${trimmed}`);
    return `${u.protocol}//${u.host}`;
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

export function loadConnectSession(): ConnectSession {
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

export async function probeRoute(url: string, timeoutMs = 3500): Promise<{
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

export async function probeAndSelectBestRoute(session: ConnectSession): Promise<ConnectSession> {
  const candidates = session.routes.length
    ? session.routes
    : [
        {
          id: 'origin',
          kind: 'DIRECT_LAN',
          label: 'Wi-Fi (Local Network)',
          url: session.activeBaseUrl || defaultBaseUrl(),
          priority: 1,
          encrypted: (session.activeBaseUrl || defaultBaseUrl()).startsWith('https'),
        },
      ];

  const probed = await Promise.all(
    candidates.map(async (r) => {
      const p = await probeRoute(r.url);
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
    ...session,
    routes: probed.map(({ _hostId: _a, _hostName: _b, ...rest }) => rest),
    activeBaseUrl: best ? best.url : session.activeBaseUrl,
    activeRouteKind: best ? best.kind : 'OFFLINE',
    latencyMs: best ? best.latencyMs ?? null : null,
    hostId: best?._hostId || session.hostId,
    hostName: best?._hostName || session.hostName,
    status: best ? (session.status === 'OFFLINE' ? (session.deviceToken ? 'ACTIVE' : 'LOCAL') : session.status) : 'OFFLINE',
  };
  saveConnectSession(next);
  return next;
}

export async function redeemPairingCode(params: {
  baseUrl: string;
  code: string;
  deviceName?: string;
}): Promise<ConnectSession> {
  const parsed = parsePairingInput(params.code);
  const clean = normalizeHostUrl(parsed.host || params.baseUrl);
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
