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
  resetLabBot = (botId: string, keepBlacklists = true) =>
    this.request(`/api/bots-lab/bot/${encodeURIComponent(botId)}/reset?keep_blacklists=${keepBlacklists}`, { method: 'POST' });
  patchPolymarketConfig = (patch: Record<string, any>) =>
    this.request('/api/bots-lab/polymarket/config', { method: 'PATCH', body: JSON.stringify(patch) });
  patchMemecoinConfig = (patch: Record<string, any>) =>
    this.request('/api/bots-lab/memecoin/config', { method: 'PATCH', body: JSON.stringify(patch) });
  patchCryptoMajorsConfig = (patch: Record<string, any>) =>
    this.request('/api/bots-lab/crypto-majors/config', { method: 'PATCH', body: JSON.stringify(patch) });

  // --- Pro Bot Scanners & Forensics ---
  scanCryptoMajors = () => this.request('/api/bots-lab/crypto-majors/scan');
  getCryptoKronosCone = (coin: string, horizon = 24, nPaths = 100) =>
    this.request(`/api/bots-lab/crypto-majors/cone/${encodeURIComponent(coin)}?horizon=${horizon}&n_paths=${nPaths}`);
  getCryptoOpentape = (coin: string) =>
    this.request(`/api/bots-lab/crypto-majors/opentape/${encodeURIComponent(coin)}`);
  getCryptoPineScan = (timeframe = 'M15', minScore = 70) =>
    this.request(`/api/bots-lab/crypto-majors/pine-scan?timeframe=${encodeURIComponent(timeframe)}&min_score=${minScore}`);
  getPolyLeaderboard = (limit = 12) => this.request(`/api/bots-lab/polymarket/leaderboard?limit=${limit}`);
  classifyPolyWallet = (wallet: string) => this.request(`/api/bots-lab/polymarket/classify/${encodeURIComponent(wallet)}`);
  followPolyWallet = (wallet: string) =>
    this.request('/api/bots-lab/polymarket/follow-wallet', { method: 'POST', body: JSON.stringify({ wallet }) });
  getPolySplitTrim = (clipUsd?: number) =>
    this.request(`/api/bots-lab/polymarket/split-trim${clipUsd != null ? `?clip_usd=${clipUsd}` : ''}`);
  getPolyTailNo = () => this.request('/api/bots-lab/polymarket/tail-no');
  getPolyLatency = () => this.request('/api/bots-lab/polymarket/latency');
  validatePolyOrder = (payload: {
    token_id: string;
    side: 'BUY' | 'SELL';
    price: number;
    shares: number;
    order_type?: 'GTC' | 'GTD' | 'FOK' | 'FAK';
    post_only?: boolean;
    best_bid?: number;
    best_ask?: number;
    expiration_ts?: number;
  }) => this.request('/api/bots-lab/polymarket/validate-order', { method: 'POST', body: JSON.stringify(payload) });
  scanMemecoins = (limit = 10) => this.request(`/api/bots-lab/memecoin/scan?limit=${limit}`);
  capturePumpStream = () => this.request('/api/bots-lab/memecoin/pump-stream?max_seconds=3&max_events=6');
  auditMemecoin = (chain: string, address: string) =>
    this.request(`/api/bots-lab/memecoin/audit/${encodeURIComponent(chain)}/${encodeURIComponent(address)}`);
  getDeploymentBlueprint = () => this.request('/api/bots-lab/deployment-blueprint');

  // --- Quant OS, Chart Studies, Debate, Pricers & Risk Wall ---
  getInstitutionalSnapshot = () => this.request('/api/quant-os/institutional/snapshot');
  getMorningSheet = () => this.request('/api/quant-os/morning-sheet');
  getWallStatus = () => this.request('/api/quant-os/wall/status');
  getWallKillSwitches = () => this.request('/api/quant-os/wall/kill-switches');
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
  getLrlIfvg = (symbol: string, timeframe = 'M15') =>
    this.request(`/api/quant-os/indicators/lrl-ifvg?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}`);
  getResearchLuckBar = (trials?: number) =>
    this.request(`/api/quant-os/research/luck-bar${trials != null ? `?trials=${trials}` : ''}`);
  getResearchFocusBandit = (recordArm?: string, won?: boolean) => {
    const qs = recordArm != null && won != null ? `?record_arm=${encodeURIComponent(recordArm)}&won=${won}` : '';
    return this.request(`/api/quant-os/research/focus-bandit${qs}`);
  };
  getCoachAutopsy = (limit = 50) => this.request(`/api/quant-os/research/autopsy?limit=${limit}`);
  runDebate = (symbol: string) =>
    this.request('/api/terminal/v3/debate', { method: 'POST', body: JSON.stringify({ symbol }) });
  runSkepticExam = (symbol: string) =>
    this.request('/api/quant-os/research/exam', {
      method: 'POST',
      body: JSON.stringify({ strategy_name: `tsmom_28d_${symbol.toLowerCase()}`, symbol, timeframe: 'D1', strategy_kind: 'tsmom', param: 28 }),
    });
  priceBondYas = (payload: { mode: string; face_value: number; yield_pct: number; tbill_tenor_days?: number; years_to_maturity?: number; coupon_pct?: number }) =>
    this.request('/api/terminal/quant/yas', { method: 'POST', body: JSON.stringify(payload) });

  // --- Bloomberg Terminal Pro Suite (/api/terminal/suite/*) ---
  getSuiteMon = (sector = 'ALL', limit = 40) =>
    this.request(`/api/terminal/suite/mon?sector=${encodeURIComponent(sector)}&limit=${limit}`);
  getSuiteBook = (symbol: string) =>
    this.request(`/api/terminal/suite/book/${encodeURIComponent(symbol)}`);
  getSuiteVap = (symbol: string, bins = 20) =>
    this.request(`/api/terminal/suite/vap/${encodeURIComponent(symbol)}?bins=${bins}`);
  getSuiteHvt = (symbol: string) =>
    this.request(`/api/terminal/suite/hvt/${encodeURIComponent(symbol)}`);
  getSuiteBeta = (symbol: string, benchmark = 'BTCUSDT') =>
    this.request(`/api/terminal/suite/beta/${encodeURIComponent(symbol)}?benchmark=${encodeURIComponent(benchmark)}`);
  getSuiteSeag = (symbol: string) =>
    this.request(`/api/terminal/suite/seag/${encodeURIComponent(symbol)}`);
  getSuiteCalc = (params: {
    symbol: string;
    equity_usd?: number;
    risk_pct?: number;
    entry?: number;
    stop?: number;
    target?: number;
    leverage?: number;
    annual_borrow_pct?: number;
    fee_roundtrip_pct?: number;
    token_cost_usd?: number;
  }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && !Number.isNaN(Number(v) || 0)) {
        q.set(k, String(v));
      }
    });
    return this.request(`/api/terminal/suite/calc?${q.toString()}`);
  };
  getSuiteOvol = (symbol: string, dteFront = 7, dteBack = 30) =>
    this.request(`/api/terminal/suite/ovol/${encodeURIComponent(symbol)}?dte_front=${dteFront}&dte_back=${dteBack}`);
  getSuiteOpentape = (probeLive = false) =>
    this.request(`/api/terminal/suite/opentape?probe_live=${probeLive}`);
  getSuitePit = () => this.request('/api/terminal/suite/pit');
  getSuiteProp = (params?: {
    account_size?: number;
    ticket_cost_usd?: number;
    profit_target_usd?: number;
    max_drawdown_usd?: number;
    consistency_cap_pct?: number;
    n_sims?: number;
  }) => {
    const q = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null) q.set(k, String(v));
      });
    }
    const qs = q.toString();
    return this.request(`/api/terminal/suite/prop${qs ? `?${qs}` : ''}`);
  };
  getSuiteVcp = (scope = 'ALL', limit = 15) =>
    this.request(`/api/terminal/suite/vcp?scope=${encodeURIComponent(scope)}&limit=${limit}`);
  getSuitePlaybook = () => this.request('/api/terminal/suite/playbook');
  getSuiteCone = (symbol: string, timeframe = 'H4', horizon = 24, nPaths = 100) =>
    this.request(`/api/terminal/suite/cone/${encodeURIComponent(symbol)}?timeframe=${encodeURIComponent(timeframe)}&horizon=${horizon}&n_paths=${nPaths}`);
  getSuiteAnalog = (symbol: string) =>
    this.request(`/api/terminal/suite/analog/${encodeURIComponent(symbol)}`);
  getSuitePine = (symbol?: string, timeframe = 'M15', minScore = 70) => {
    const q = new URLSearchParams({ timeframe, min_score: String(minScore) });
    if (symbol && symbol.trim()) q.set('symbol', symbol.trim().toUpperCase());
    return this.request(`/api/terminal/suite/pine?${q.toString()}`);
  };

  // --- Kenyan Stocks Research (NSE 1000x Suite) ---
  getKenyaMacro = () => this.request('/api/kenya-stocks/macro');
  getKenyaSymbols = () => this.request('/api/kenya-stocks/symbols');
  getKenyaIpos = () => this.request('/api/kenya-stocks/ipos');
  syncKenyaUniverse = (force = true) =>
    this.request(`/api/kenya-stocks/sync-universe?force=${force}`, { method: 'POST' }, { timeoutMs: 25000 });
  getKenyaScreener = (params?: {
    sector?: string;
    sort_by?: string;
    undervalued_only?: boolean;
    beat_tbill_only?: boolean;
    ipos_only?: boolean;
    search?: string;
  }) => {
    const q = new URLSearchParams();
    if (params?.sector) q.set('sector', params.sector);
    if (params?.sort_by) q.set('sort_by', params.sort_by);
    if (params?.undervalued_only) q.set('undervalued_only', 'true');
    if (params?.beat_tbill_only) q.set('beat_tbill_only', 'true');
    if (params?.ipos_only) q.set('ipos_only', 'true');
    if (params?.search) q.set('search', params.search);
    const qs = q.toString();
    return this.request(`/api/kenya-stocks/screener${qs ? `?${qs}` : ''}`);
  };
  getKenyaCompany = (symbol: string, refreshNews = false) =>
    this.request(`/api/kenya-stocks/company/${encodeURIComponent(symbol)}?include_news=true&refresh_news=${refreshNews}`);
  getKenyaNews = (symbol?: string, refresh = false, limit = 25) => {
    const q = new URLSearchParams({ refresh: String(refresh), limit: String(limit) });
    if (symbol && symbol !== 'ALL') q.set('symbol', symbol);
    return this.request(`/api/kenya-stocks/news?${q.toString()}`);
  };
  runKenyaProjection = (body: {
    symbol: string;
    horizon_years: number;
    rev_growth_pct?: number;
    net_margin_pct?: number;
    exit_multiple?: number;
    multiple_type?: 'PE' | 'PB';
    share_change_pct?: number;
    payout_ratio_pct?: number;
    reinvest_dividends?: boolean;
    resident_wht?: boolean;
  }) => this.request('/api/kenya-stocks/project', { method: 'POST', body: JSON.stringify(body) });
  compareKenyaStocks = (symbols: string[]) =>
    this.request(`/api/kenya-stocks/compare?symbols=${encodeURIComponent(symbols.join(','))}`);
  runKenyaCompound = (body: {
    initial_kes: number;
    monthly_kes: number;
    years: number;
    annual_return_pct: number;
    variance_pct: number;
  }) => this.request('/api/kenya-stocks/compound', { method: 'POST', body: JSON.stringify(body) });
  getKenyaFees = (amountKes: number, sharePriceKes: number, includeProposedCdsc = false) =>
    this.request(
      `/api/kenya-stocks/fees?amount_kes=${amountKes}&share_price_kes=${sharePriceKes}&include_proposed_cdsc_hike=${includeProposedCdsc}`
    );
  getKenyaPortfolio = (benchmark = 'NASI', range = '6M', includeNews = true, refreshNews = false) =>
    this.request(
      `/api/kenya-stocks/portfolio?benchmark=${encodeURIComponent(benchmark)}&range=${encodeURIComponent(range)}&include_news=${includeNews}&refresh_news=${refreshNews}`
    );
  addKenyaHolding = (body: {
    symbol: string;
    shares: number;
    avg_buy_price_kes: number;
    purchase_date?: string;
    include_nse_fees?: boolean;
    mode?: 'buy' | 'replace';
  }) => this.request('/api/kenya-stocks/portfolio/holdings', { method: 'POST', body: JSON.stringify(body) });
  editKenyaHolding = (holdingId: string, body: { shares?: number; avg_buy_price_kes?: number; target_weight_pct?: number }) =>
    this.request(`/api/kenya-stocks/portfolio/holdings/${encodeURIComponent(holdingId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    });
  deleteKenyaHolding = (holdingId: string) =>
    this.request(`/api/kenya-stocks/portfolio/holdings/${encodeURIComponent(holdingId)}`, { method: 'DELETE' });
  sellKenyaHolding = (body: { symbol: string; shares: number; sell_price_kes: number; include_nse_fees?: boolean }) =>
    this.request('/api/kenya-stocks/portfolio/sell', { method: 'POST', body: JSON.stringify(body) });
  logKenyaDividend = (body: { symbol: string; gross_amount_kes: number }) =>
    this.request('/api/kenya-stocks/portfolio/dividend', { method: 'POST', body: JSON.stringify(body) });
  updateKenyaPortfolioSettings = (body: { monthly_dividend_goal_kes?: number; resident_wht?: boolean; default_benchmark?: string }) =>
    this.request('/api/kenya-stocks/portfolio/settings', { method: 'PATCH', body: JSON.stringify(body) });
  getKenyaDiscovery = (limit = 10) => this.request(`/api/kenya-stocks/discovery?limit=${limit}`);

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
