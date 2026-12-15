import { ConnectSession } from './connectClient';

export class JervisAuthError extends Error {
  reason: string;
  constructor(reason: string, message: string) {
    super(message);
    this.reason = reason;
  }
}

export class JervisApiClient {
  private getSession: () => ConnectSession;

  constructor(getSession: () => ConnectSession) {
    this.getSession = getSession;
  }

  private baseUrl(): string {
    const s = this.getSession();
    return (s.activeBaseUrl || '').replace(/\/+$/, '');
  }

  async request<T = any>(
    path: string,
    init?: RequestInit,
    opts?: { timeoutMs?: number; retryOnNetworkDrop?: boolean }
  ): Promise<T> {
    const method = (init?.method || 'GET').toUpperCase();
    const timeoutMs = opts?.timeoutMs ?? (method === 'GET' ? 10000 : 18000);
    const allowRetry = opts?.retryOnNetworkDrop ?? method === 'GET';

    const execOnce = async (): Promise<T> => {
      const s = this.getSession();
      const headers = new Headers(init?.headers || {});
      if (s.deviceToken) {
        headers.set('Authorization', `Bearer ${s.deviceToken}`);
      }
      if (init?.body && !headers.has('Content-Type')) {
        headers.set('Content-Type', 'application/json');
      }
      const ctrl = new AbortController();
      const timer = window.setTimeout(() => ctrl.abort(), timeoutMs);
      try {
        const resp = await fetch(`${this.baseUrl()}${path}`, {
          ...init,
          headers,
          signal: ctrl.signal,
          cache: 'no-store',
          credentials: 'same-origin',
        });
        if (resp.status === 401) {
          let body: any = {};
          try {
            body = await resp.json();
          } catch {
            // ignore
          }
          throw new JervisAuthError(body.reason || 'AUTH_REQUIRED', body.detail || 'Pair this device to connect.');
        }
        if (!resp.ok) {
          const txt = await resp.text();
          throw new Error(`HTTP ${resp.status}: ${txt.slice(0, 180)}`);
        }
        return resp.json() as Promise<T>;
      } finally {
        window.clearTimeout(timer);
      }
    };

    try {
      return await execOnce();
    } catch (err: any) {
      if (err instanceof JervisAuthError) throw err;
      const msg = String(err?.message || '').toLowerCase();
      const isNetworkDrop =
        err?.name === 'TypeError' ||
        err?.name === 'AbortError' ||
        msg.includes('load failed') ||
        msg.includes('failed to fetch') ||
        msg.includes('network');
      if (allowRetry && isNetworkDrop) {
        // Recover transparently from iOS Safari stale HTTP/2 tunnel socket (`TypeError: Load failed`)
        await new Promise((r) => window.setTimeout(r, 260));
        return await execOnce();
      }
      throw err;
    }
  }

  streamUrl(): string {
    const s = this.getSession();
    const base = this.baseUrl();
    const q = s.deviceToken ? `?device_token=${encodeURIComponent(s.deviceToken)}` : '';
    return `${base}/api/stream${q}`;
  }

  // --- Core Live State, Trades & Analytics ---
  getState = () => this.request('/api/state');
  forceSync = () => this.request('/api/sync', { method: 'POST' });
  getClosedTrades = (limit = 25) => this.request(`/api/observatory/trades?limit=${limit}`);
  getAnalytics = (bot = 'all') => this.request(`/api/observatory/analytics?bot=${encodeURIComponent(bot)}`);
  getObservatoryCalendar = (bot = 'all', year?: number, month?: number) =>
    this.request(
      `/api/observatory/calendar?bot=${encodeURIComponent(bot)}${year ? `&year=${year}` : ''}${month ? `&month=${month}` : ''}`
    );
  getBybitDemoStatus = () => this.request('/api/bots-lab/crypto-majors/bybit-demo');
  testBybitDemo = () => this.request('/api/bots-lab/crypto-majors/bybit-demo/test', { method: 'POST' });
  getBriefing = () =>
    this.request('/api/intelligence/briefing', { method: 'POST', body: JSON.stringify({ allow_llm_call: false }) });

  // --- Terminal Markets, Charts, News Reader, Predictions, Search & Copilot ---
  getMarkets = () => this.request('/api/terminal/markets');
  getNews = (limit = 35) => this.request(`/api/terminal/news?limit=${limit}`);
  readNewsArticle = (url: string) => this.request(`/api/terminal/news/read?url=${encodeURIComponent(url)}`);
  getPredictions = () => this.request('/api/terminal/predictions');
  getFearGreed = () => this.request('/api/terminal/pro/fear-greed');
  getSecurityTearsheet = (symbol: string) => this.request(`/api/terminal/security/${encodeURIComponent(symbol)}`);
  getAutocomplete = (q: string) => this.request(`/api/terminal/autocomplete?q=${encodeURIComponent(q)}`);
  getHistoricalBars = (symbol: string, timeframe = 'H1', count = 60) =>
    this.request(`/api/terminal/chart/${encodeURIComponent(symbol)}?timeframe=${timeframe}&count=${count}`);
  runCommand = (command: string) =>
    this.request('/api/terminal/command', { method: 'POST', body: JSON.stringify({ command }) });
  askCopilot = (question: string) =>
    this.request('/api/terminal/askb/query', { method: 'POST', body: JSON.stringify({ question, use_llm: false }) });

  // --- EMSX Quick Order Execution (GARCH Sizing + Risk Governor) ---
  previewEmsxOrder = (payload: {
    symbol: string;
    direction: 'BUY' | 'SELL';
    requested_risk_pct: number;
    stop_loss?: number | null;
    take_profit?: number | null;
    use_garch_sizing?: boolean;
    bot_id?: string;
    reason?: string;
  }) => this.request('/api/terminal/emsx/preview', { method: 'POST', body: JSON.stringify(payload) });
  submitEmsxOrder = (payload: {
    symbol: string;
    direction: 'BUY' | 'SELL';
    requested_risk_pct: number;
    stop_loss?: number | null;
    take_profit?: number | null;
    use_garch_sizing?: boolean;
    bot_id?: string;
    reason?: string;
  }) => this.request('/api/terminal/emsx/submit', { method: 'POST', body: JSON.stringify(payload) });

  // --- System & MT5 Controls ---
  pauseSystem = () =>
    this.request(
      '/api/system/pause',
      { method: 'POST', body: JSON.stringify({ reason: 'Mobile operator pause', actor: 'mobile' }) },
      { retryOnNetworkDrop: true }
    );
  resumeSystem = () =>
    this.request(
      '/api/system/resume',
      { method: 'POST', body: JSON.stringify({ reason: 'Mobile operator resume', actor: 'mobile' }) },
      { retryOnNetworkDrop: true }
    );
  emergencyFlatten = (confirmPhrase: string, reason = 'Mobile emergency flatten') =>
    this.request('/api/system/emergency-flatten', {
      method: 'POST',
      body: JSON.stringify({ confirm_phrase: confirmPhrase, reason, actor: 'mobile' }),
    });
  patchMt5Bot = (botId: string, patch: Record<string, any> | boolean) =>
    this.request(
      `/api/bots/${encodeURIComponent(botId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify(typeof patch === 'boolean' ? { enabled: patch } : patch),
      },
      { retryOnNetworkDrop: true }
    );
  closePosition = async (positionId: string, percent = 100) => {
    try {
      return await this.request(
        `/api/positions/${encodeURIComponent(positionId)}/close`,
        {
          method: 'POST',
          body: JSON.stringify({ percent }),
        },
        { timeoutMs: 20000, retryOnNetworkDrop: false }
      );
    } catch (err: any) {
      if (err instanceof JervisAuthError) throw err;
      const msg = String(err?.message || '').toLowerCase();
      const isNetworkDrop =
        err?.name === 'TypeError' ||
        err?.name === 'AbortError' ||
        msg.includes('load failed') ||
        msg.includes('failed to fetch') ||
        msg.includes('network');
      if (!isNetworkDrop) throw err;

      // iOS Safari stale HTTP/2 tunnel drop recovery:
      // 1) Check live `/api/state` on a fresh socket — if the server ALREADY closed it, report success cleanly!
      await new Promise((r) => window.setTimeout(r, 320));
      try {
        const freshState = await this.request('/api/state', undefined, { timeoutMs: 8000, retryOnNetworkDrop: true });
        const openList: any[] = freshState?.positions || freshState?.open_positions || [];
        const stillOpen = openList.some((p: any) => String(p.position_id || p.ticket) === String(positionId));
        if (!stillOpen && percent >= 100) {
          return { ok: true, recovered: true, state: freshState };
        }
      } catch {
        // proceed to single retry on fresh socket
      }
      // 2) Position is still open -> cleanly retry ONCE on the fresh HTTP/2 socket!
      return await this.request(
        `/api/positions/${encodeURIComponent(positionId)}/close`,
        {
          method: 'POST',
          body: JSON.stringify({ percent }),
        },
        { timeoutMs: 20000, retryOnNetworkDrop: false }
      );
    }
  };

  // --- Isolated Bots Lab ---
  getBotsLabStatus = () => this.request('/api/bots-lab/status');
  startAllLab = () => this.request('/api/bots-lab/start-all', { method: 'POST' }, { retryOnNetworkDrop: true });
  stopAllLab = () => this.request('/api/bots-lab/stop-all', { method: 'POST' }, { retryOnNetworkDrop: true });
  runLabBot = (botId: string) =>
    this.request(`/api/bots-lab/bot/${encodeURIComponent(botId)}/run-once`, { method: 'POST' }, { timeoutMs: 25000 });
  startLabBot = (botId: string) =>
    this.request(`/api/bots-lab/bot/${encodeURIComponent(botId)}/start`, { method: 'POST' }, { retryOnNetworkDrop: true });
  stopLabBot = (botId: string) =>
    this.request(`/api/bots-lab/bot/${encodeURIComponent(botId)}/stop`, { method: 'POST' }, { retryOnNetworkDrop: true });
  getLabBot = (botId: string) => this.request(`/api/bots-lab/bot/${encodeURIComponent(botId)}`);
  patchPolymarketConfig = (patch: Record<string, any>) =>
    this.request('/api/bots-lab/polymarket/config', { method: 'PATCH', body: JSON.stringify(patch) });
  patchMemecoinConfig = (patch: Record<string, any>) =>
    this.request('/api/bots-lab/memecoin/config', { method: 'PATCH', body: JSON.stringify(patch) });

  // --- Pro Bot Scanners & Forensics ---
  scanCryptoMajors = () => this.request('/api/bots-lab/crypto-majors/scan');
  getPolyLeaderboard = (limit = 12) => this.request(`/api/bots-lab/polymarket/leaderboard?limit=${limit}`);
  classifyPolyWallet = (wallet: string) => this.request(`/api/bots-lab/polymarket/classify/${encodeURIComponent(wallet)}`);
  followPolyWallet = (wallet: string) =>
    this.request('/api/bots-lab/polymarket/follow-wallet', { method: 'POST', body: JSON.stringify({ wallet }) });
  scanMemecoins = (limit = 10) => this.request(`/api/bots-lab/memecoin/scan?limit=${limit}`);
  capturePumpStream = () => this.request('/api/bots-lab/memecoin/pump-stream?max_seconds=3&max_events=6');
  auditMemecoin = (chain: string, address: string) =>
    this.request(`/api/bots-lab/memecoin/audit/${encodeURIComponent(chain)}/${encodeURIComponent(address)}`);
  getDeploymentBlueprint = () => this.request('/api/bots-lab/deployment-blueprint');

  // --- Quant OS, Chart Studies, Debate, Pricers & Risk Wall ---
  getInstitutionalSnapshot = () => this.request('/api/quant-os/institutional/snapshot');
  getMorningSheet = () => this.request('/api/quant-os/morning-sheet');
  getWallStatus = () => this.request('/api/quant-os/wall/status');
  triggerWallKill = (reason = 'Mobile Risk Wall KILL') =>
    this.request('/api/quant-os/wall/kill', { method: 'POST', body: JSON.stringify({ reason }) });
  clearWallKill = () =>
    this.request('/api/quant-os/wall/clear', { method: 'POST', body: JSON.stringify({ confirm_phrase: 'RESTART' }) });
  getZeiiermanFib = (symbol: string, timeframe = 'H1') =>
    this.request(`/api/quant-os/charts/zeiierman-fib/${encodeURIComponent(symbol)}?timeframe=${timeframe}`);
  getTeachMarkup = (symbol: string, timeframe = 'H1') =>
    this.request(`/api/quant-os/charts/teach/${encodeURIComponent(symbol)}?timeframe=${timeframe}`);
  getAtmOptimize = (symbol: string, timeframe = 'H1') =>
    this.request(`/api/quant-os/charts/atm-optimize/${encodeURIComponent(symbol)}?timeframe=${timeframe}`);
  runDebate = (symbol: string) =>
    this.request('/api/terminal/v3/debate', { method: 'POST', body: JSON.stringify({ symbol }) });
  runSkepticExam = (symbol: string) =>
    this.request('/api/quant-os/research/exam', {
      method: 'POST',
      body: JSON.stringify({ strategy_name: `tsmom_28d_${symbol.toLowerCase()}`, symbol, timeframe: 'D1', strategy_kind: 'tsmom', param: 28 }),
    });
  priceBondYas = (payload: { mode: string; face_value: number; yield_pct: number; tbill_tenor_days?: number; years_to_maturity?: number; coupon_pct?: number }) =>
    this.request('/api/terminal/quant/yas', { method: 'POST', body: JSON.stringify(payload) });

  // --- Jervis Connect Gateway ---
  getConnectStatus = () => this.request('/api/connect/status');
  createPairingTicket = () => this.request('/api/connect/pair/create', { method: 'POST', body: '{}' });
  approveDevice = (deviceId: string) => this.request(`/api/connect/devices/${encodeURIComponent(deviceId)}/approve`, { method: 'POST' });
  revokeDevice = (deviceId: string) => this.request(`/api/connect/devices/${encodeURIComponent(deviceId)}/revoke`, { method: 'POST' });
  updateConnectSettings = (patch: Record<string, any>) =>
    this.request('/api/connect/settings', { method: 'PATCH', body: JSON.stringify(patch) });
  startTunnel = () => this.request('/api/connect/tunnel/start', { method: 'POST' });
  stopTunnel = () => this.request('/api/connect/tunnel/stop', { method: 'POST' });
}
