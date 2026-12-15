import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'motion/react';
import { RefreshCw } from 'lucide-react';
import { JervisApiClient, JervisAuthError } from './lib/api';
import {
  ConnectSession,
  defaultDeviceName,
  extractPairFromLocation,
  loadConnectSession,
  probeAndSelectBestRoute,
  redeemPairingCode,
  saveConnectSession,
  watchHostOnline,
} from './lib/connectClient';
import { ComposerSheet } from './components/ComposerSheet';
import { EnvironmentsSheet, WelcomeConnectScreen } from './components/EnvironmentsSheet';
import { QuickOrderSheet } from './components/QuickOrderSheet';
import { WorkspaceTab, WorkspaceTabDock } from './components/WorkspaceTabDock';
import { ConnectionStatusDot, DotState, resetBodyScrollLockIfIdle } from './components/ui/T3Primitives';
import { BotsScreen } from './screens/BotsScreen';
import { HomeScreen } from './screens/HomeScreen';
import { MarketsScreen } from './screens/MarketsScreen';
import { QuantScreen } from './screens/QuantScreen';
import { SettingsScreen, TextSizePreset } from './screens/SettingsScreen';

export interface MarketFeedBundle {
  markets: any;
  news: any[];
  predictions: any;
  liveTicks: Record<string, any>;
}

export interface PriceAlertRule {
  id: string;
  symbol: string;
  target: number;
  direction: 'above' | 'below';
  createdAt: number;
}

const PRICE_ALERTS_KEY = 'jervis_price_alerts_v1';

function loadPriceAlerts(): PriceAlertRule[] {
  try {
    const raw = localStorage.getItem(PRICE_ALERTS_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function App() {
  const [session, setSession] = useState<ConnectSession>(() => loadConnectSession());
  const sessionRef = useRef(session);
  sessionRef.current = session;

  const [tab, setTab] = useState<WorkspaceTab>('home');
  const [theme, setTheme] = useState<'dark' | 'light'>(() => {
    const saved = localStorage.getItem('jervis_theme_v2');
    return saved === 'light' ? 'light' : 'dark';
  });
  const [textSize, setTextSize] = useState<TextSizePreset>(() => {
    const saved = localStorage.getItem('jervis_text_size_v1');
    return saved === 'compact' || saved === 'large' ? saved : 'default';
  });

  const [authNeeded, setAuthNeeded] = useState(false);
  const [authNotice, setAuthNotice] = useState('');
  const [autoPairing, setAutoPairing] = useState(false);

  const [state, setState] = useState<any>(() => {
    try {
      const cached = localStorage.getItem('jervis_cached_state_v1');
      return cached ? JSON.parse(cached) : null;
    } catch {
      return null;
    }
  });
  const [marketBundle, setMarketBundle] = useState<MarketFeedBundle>({
    markets: null,
    news: [],
    predictions: null,
    liveTicks: {},
  });
  const [closedTrades, setClosedTrades] = useState<any[]>([]);
  const [analytics, setAnalytics] = useState<any>(null);
  const [labStatus, setLabStatus] = useState<any>(() => {
    try {
      const cached = localStorage.getItem('jervis_cached_lab_v1');
      return cached ? JSON.parse(cached) : null;
    } catch {
      return null;
    }
  });
  const [wallStatus, setWallStatus] = useState<any>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [streamLive, setStreamLive] = useState(false);
  const [lastSyncedAt, setLastSyncedAt] = useState<number | null>(null);
  const [streamEpoch, setStreamEpoch] = useState(0);

  const [envOpen, setEnvOpen] = useState(false);
  const [composeOpen, setComposeOpen] = useState(false);
  const [composeInitialPrompt, setComposeInitialPrompt] = useState<{ mode: 'command' | 'copilot'; text: string } | null>(null);
  const [quickOrderSymbol, setQuickOrderSymbol] = useState<string | null>(null);
  const [marketFocusSymbol, setMarketFocusSymbol] = useState<string | null>(null);
  const [fearGreed, setFearGreed] = useState<any>(null);
  const [priceAlerts, setPriceAlerts] = useState<PriceAlertRule[]>(() => loadPriceAlerts());
  const [pullDist, setPullDist] = useState(0);
  const pullStartRef = useRef<number | null>(null);
  const [toast, setToast] = useState('');
  const toastTimer = useRef<number | null>(null);

  const savePriceAlerts = useCallback((next: PriceAlertRule[]) => {
    setPriceAlerts(next);
    try {
      localStorage.setItem(PRICE_ALERTS_KEY, JSON.stringify(next));
    } catch {
      // ignore
    }
  }, []);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(''), 2800);
  }, []);

  const api = useMemo(() => new JervisApiClient(() => sessionRef.current), []);

  // Apply exact T3 dark/light theme, text scale & iOS status bar tint
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('jervis_theme_v2', theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#09090b' : '#f6f7f9');
  }, [theme]);

  // Safety guard: whenever switching tabs, ensure body scroll is unlocked if no sheet is open
  useEffect(() => {
    resetBodyScrollLockIfIdle();
  }, [tab]);

  // Live Price Alert Evaluator (checks every incoming WebSocket tick & market refresh!)
  useEffect(() => {
    if (priceAlerts.length === 0) return;
    const mkts = marketBundle.markets || {};
    const liveTicks = marketBundle.liveTicks || {};
    const priceLookup = new Map<string, number>();
    const lists = [
      mkts?.forex?.quotes,
      mkts?.commodities,
      mkts?.global_indices,
      mkts?.us_equities,
      mkts?.crypto?.quotes,
      mkts?.nse_kenya?.stocks,
    ];
    for (const arr of lists) {
      if (!Array.isArray(arr)) continue;
      for (const q of arr) {
        if (q?.symbol && Number.isFinite(Number(q.price))) {
          priceLookup.set(String(q.symbol).toUpperCase(), Number(q.price));
        }
      }
    }
    for (const [sym, tk] of Object.entries(liveTicks)) {
      const px = Number(tk?.price ?? tk?.bid ?? 0);
      if (px > 0) priceLookup.set(sym.toUpperCase(), px);
    }

    const remaining: PriceAlertRule[] = [];
    const triggered: PriceAlertRule[] = [];
    for (const rule of priceAlerts) {
      const px = priceLookup.get(rule.symbol.toUpperCase());
      if (px != null && px > 0) {
        const hit =
          (rule.direction === 'above' && px >= rule.target) ||
          (rule.direction === 'below' && px <= rule.target);
        if (hit) {
          triggered.push(rule);
          continue;
        }
      }
      remaining.push(rule);
    }
    if (triggered.length > 0) {
      savePriceAlerts(remaining);
      const first = triggered[0];
      showToast(`Price Alert: ${first.symbol} crossed ${first.direction} ${first.target}`);
      try {
        navigator.vibrate?.([35, 60, 35]);
      } catch {
        // ignore
      }
    }
  }, [marketBundle.liveTicks, marketBundle.markets, priceAlerts, savePriceAlerts, showToast]);

  useEffect(() => {
    document.documentElement.setAttribute('data-text-size', textSize);
    localStorage.setItem('jervis_text_size_v1', textSize);
  }, [textSize]);

  const refreshAll = useCallback(
    async (opts?: { forceMt5Sync?: boolean }) => {
      setRefreshing(true);
      try {
        if (opts?.forceMt5Sync) {
          await api.forceSync().catch(() => null);
        }
        // STAGE 1 (Critical Fast Paint <250ms): ONLY await `/api/state` so Home renders instantaneously!
        const st = await api.getState();
        setState(st);
        setLastSyncedAt(Date.now());
        try {
          localStorage.setItem('jervis_cached_state_v1', JSON.stringify(st));
        } catch {
          // ignore storage quota
        }
        setAuthNeeded(false);
        setAuthNotice('');
        if (sessionRef.current.status === 'OFFLINE') {
          const recovered: ConnectSession = {
            ...sessionRef.current,
            status: sessionRef.current.deviceToken ? 'ACTIVE' : 'LOCAL',
          };
          sessionRef.current = recovered;
          setSession(recovered);
          saveConnectSession(recovered);
        }
        setRefreshing(false);

        // STAGE 2 (Non-Blocking Parallel Background Hydration): Never stalls the UI or reconnection!
        void api.getBotsLabStatus().then((lab) => {
          if (lab) {
            setLabStatus(lab);
            try {
              localStorage.setItem('jervis_cached_lab_v1', JSON.stringify(lab));
            } catch {
              // ignore
            }
          }
        }).catch(() => null);
        void api.getWallStatus().then((wall) => { if (wall) setWallStatus(wall); }).catch(() => null);
        void api.getClosedTrades(20).then((tr) => { if (tr?.trades) setClosedTrades(tr.trades); }).catch(() => null);
        void api.getAnalytics().then((an) => { if (an?.analytics) setAnalytics(an.analytics); }).catch(() => null);
        void api.getFearGreed().then((fg) => { if (fg?.fear_greed) setFearGreed(fg.fear_greed); }).catch(() => null);
        void api.getMarkets().then((mkts) => {
          if (mkts?.markets) setMarketBundle((prev) => ({ ...prev, markets: mkts.markets }));
        }).catch(() => null);
        void api.getNews(35).then((newsRes) => {
          if (Array.isArray(newsRes?.headlines)) setMarketBundle((prev) => ({ ...prev, news: newsRes.headlines }));
        }).catch(() => null);
        void api.getPredictions().then((predRes) => {
          if (predRes?.predictions) setMarketBundle((prev) => ({ ...prev, predictions: predRes.predictions }));
        }).catch(() => null);
      } catch (err: any) {
        setRefreshing(false);
        if (err instanceof JervisAuthError) {
          setAuthNeeded(true);
          setStreamLive(false);
          setAuthNotice(
            err.reason === 'DEVICE_REVOKED'
              ? 'This device was revoked on the host. Pair again to reconnect.'
              : ''
          );
        } else if (sessionRef.current.status !== 'OFFLINE') {
          // Network/host unreachable (laptop closed or asleep) -> enter seamless auto-reconnect mode!
          const offline: ConnectSession = { ...sessionRef.current, status: 'OFFLINE', latencyMs: null };
          sessionRef.current = offline;
          setSession(offline);
          setStreamLive(false);
        }
      }
    },
    [api]
  );

  // Boot: 1) Auto-redeem QR / 1-tap `/m/<code>` link if present; 2) Probe best route; 3) Load data
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const pair = extractPairFromLocation();
      if (pair) {
        setAutoPairing(true);
        window.history.replaceState({}, document.title, window.location.pathname);
        try {
          const paired = await redeemPairingCode({
            baseUrl: pair.host,
            code: pair.code,
            deviceName: defaultDeviceName(),
          });
          if (!cancelled) {
            sessionRef.current = paired;
            setSession(paired);
            setAuthNeeded(false);
            showToast(`Connected to ${paired.hostName}`);
          }
        } catch (err: any) {
          if (!cancelled) {
            setAuthNeeded(true);
            setAuthNotice(err.message || 'Pairing link expired. Enter a fresh 6-digit code.');
          }
        } finally {
          if (!cancelled) setAutoPairing(false);
        }
      }

      const probed = await probeAndSelectBestRoute(sessionRef.current);
      if (!cancelled) {
        sessionRef.current = probed;
        setSession(probed);
        if (probed.status === 'OFFLINE' && !probed.deviceToken) {
          setAuthNeeded(true);
          setAuthNotice('Enter your Jervis Connect host/tunnel address and 6-digit code to pair.');
          return;
        }
        await refreshAll();
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [refreshAll, showToast]);

  // iOS Safari / PWA foreground wake-up handler:
  // When returning to the app after sleep/background, immediately re-probe route, reconnect SSE, and sync!
  useEffect(() => {
    const wakeUp = async () => {
      if (document.visibilityState === 'hidden') return;
      const probed = await probeAndSelectBestRoute(sessionRef.current);
      sessionRef.current = probed;
      setSession(probed);
      setStreamEpoch((n) => n + 1);
      await refreshAll();
    };
    const onVis = () => {
      if (document.visibilityState === 'visible') {
        void wakeUp();
      }
    };
    const onOnline = () => {
      void wakeUp();
    };
    const onPageShow = (ev: PageTransitionEvent) => {
      if (ev.persisted) void wakeUp();
    };
    document.addEventListener('visibilitychange', onVis);
    window.addEventListener('focus', onOnline);
    window.addEventListener('online', onOnline);
    window.addEventListener('pageshow', onPageShow);
    return () => {
      document.removeEventListener('visibilitychange', onVis);
      window.removeEventListener('focus', onOnline);
      window.removeEventListener('online', onOnline);
      window.removeEventListener('pageshow', onPageShow);
    };
  }, [refreshAll]);

  // Persistent Same-Origin WebSocket Watch + Live Stream Channel:
  // Stays open across BOTH ONLINE & OFFLINE states when connected through Cloudflare Worker (`/_connect/watch/:hostId`):
  //  - Receives `host_online` in <30ms the instant Desktop starts -> reconnects immediately!
  //  - Receives `host_offline` the instant Desktop closes
  //  - Receives real-time `quotes_tick` / `state` live updates natively over WebSocket (zero iOS SSE drops!)
  useEffect(() => {
    if (authNeeded || !session.hostId || session.hostId === 'local-host') return;
    let cancelled = false;
    let inFlight = false;

    const tryReconnect = async (hintUrl?: string) => {
      if (cancelled || inFlight || document.visibilityState === 'hidden') return;
      inFlight = true;
      try {
        const probed = await probeAndSelectBestRoute(sessionRef.current, hintUrl);
        if (!cancelled && probed.status !== 'OFFLINE') {
          const wasOffline = sessionRef.current.status === 'OFFLINE';
          sessionRef.current = probed;
          setSession(probed);
          setStreamEpoch((n) => n + 1);
          if (wasOffline) showToast(`Connected to ${probed.hostName}`);
          await refreshAll();
        }
      } finally {
        inFlight = false;
      }
    };

    const stopWatch = watchHostOnline(sessionRef.current, {
      onHostOnline: (upd) => {
        const target = upd?.proxyUrl || upd?.tunnelUrl;
        if (sessionRef.current.status === 'OFFLINE' || (target && target !== sessionRef.current.activeBaseUrl)) {
          void tryReconnect(target);
        }
      },
      onHostOffline: () => {
        if (!cancelled && sessionRef.current.status !== 'OFFLINE' && sessionRef.current.activeBaseUrl.includes('/_connect/proxy/')) {
          const offline: ConnectSession = { ...sessionRef.current, status: 'OFFLINE', latencyMs: null };
          sessionRef.current = offline;
          setSession(offline);
          setStreamLive(false);
        }
      },
      onLiveEvent: (_ev, payload) => {
        if (cancelled || !payload || typeof payload !== 'object') return;
        setStreamLive(true);
        setLastSyncedAt(Date.now());
        setState((prev: any) => {
          if (!prev) return payload;
          const next = { ...prev };
          if (payload.account && typeof payload.account === 'object') {
            next.account = { ...(prev.account || {}), ...payload.account };
          }
          if (Array.isArray(payload.positions)) next.positions = payload.positions;
          if (payload.system && typeof payload.system === 'object') {
            next.system = { ...(prev.system || {}), ...payload.system };
          }
          if (payload.timestamp) next.timestamp = payload.timestamp;
          return next;
        });
      },
    });

    // Fast 1.5s fallback poll ONLY while OFFLINE
    const timer = window.setInterval(() => {
      if (sessionRef.current.status === 'OFFLINE') {
        void tryReconnect();
      }
    }, 1500);

    return () => {
      cancelled = true;
      stopWatch();
      window.clearInterval(timer);
    };
  }, [authNeeded, session.hostId, refreshAll, showToast]);

  // Foreground HTTP/2 socket keepalive (every 25s) so iOS Safari's tunnel connection stays warm
  // and NEVER throws `Load failed` when you tap Close Position or Pause!
  useEffect(() => {
    if (authNeeded || session.status === 'OFFLINE' || !session.activeBaseUrl) return;
    const id = window.setInterval(() => {
      if (document.visibilityState !== 'visible') return;
      const base = (sessionRef.current.activeBaseUrl || '').replace(/\/+$/, '');
      if (!base) return;
      fetch(`${base}/api/connect/ping`, { cache: 'no-store', credentials: 'same-origin' }).catch(() => null);
    }, 25000);
    return () => window.clearInterval(id);
  }, [authNeeded, session.status, session.activeBaseUrl]);

  // Real-time SSE stream listening to ALL named events (`state`, `quotes_tick`, `news_tick`) + auto-reconnect
  // (Skipped when on same-origin `/_connect/proxy/` since live ticks stream natively over the WebSocket!)
  useEffect(() => {
    if (authNeeded || session.status === 'OFFLINE' || (session.activeBaseUrl || '').includes('/_connect/proxy/')) {
      if (authNeeded || session.status === 'OFFLINE') setStreamLive(false);
      return;
    }
    let es: EventSource | null = null;
    let reconnectTimer: number | null = null;
    let closed = false;
    let consecutiveErrors = 0;

    const applyFullState = (payload: any) => {
      if (!payload || typeof payload !== 'object') return;
      if (payload.account || payload.system || Array.isArray(payload.fleet) || Array.isArray(payload.positions)) {
        setState((prev: any) => ({ ...(prev || {}), ...payload }));
        setLastSyncedAt(Date.now());
      }
    };

    const connectStream = () => {
      if (closed) return;
      try {
        es = new EventSource(api.streamUrl());

        es.onopen = () => {
          consecutiveErrors = 0;
          setStreamLive(true);
        };

        // Named `state` events from Jervis /api/stream (full dashboard state: account, positions, fleet heartbeats, alerts)
        es.addEventListener('state', (ev: MessageEvent) => {
          try {
            setStreamLive(true);
            applyFullState(JSON.parse(ev.data));
          } catch {
            // ignore malformed frame
          }
        });

        // Named 1-second `quotes_tick` events (live bid/ask + open positions PnL + live account equity)
        es.addEventListener('quotes_tick', (ev: MessageEvent) => {
          try {
            setStreamLive(true);
            const payload = JSON.parse(ev.data);
            setLastSyncedAt(Date.now());
            const livePositions = payload?.positions ?? payload?.open_positions;
            if (Array.isArray(livePositions) || payload?.account) {
              setState((prev: any) => {
                if (!prev) return prev;
                const next = { ...prev };
                if (Array.isArray(livePositions)) {
                  next.positions = livePositions;
                }
                if (payload?.account && typeof payload.account === 'object') {
                  next.account = { ...(prev.account || {}), ...payload.account };
                }
                if (payload?.timestamp) {
                  next.timestamp = payload.timestamp;
                }
                return next;
              });
            }
            if (payload?.quotes && typeof payload.quotes === 'object') {
              setMarketBundle((prev) => ({
                ...prev,
                liveTicks: { ...prev.liveTicks, ...payload.quotes },
              }));
            }
          } catch {
            // ignore
          }
        });

        // Named `news_tick` events
        es.addEventListener('news_tick', (ev: MessageEvent) => {
          try {
            const payload = JSON.parse(ev.data);
            if (Array.isArray(payload?.headlines)) {
              setMarketBundle((prev) => ({ ...prev, news: payload.headlines }));
            }
          } catch {
            // ignore
          }
        });

        // Unnamed message fallback
        es.onmessage = (ev) => {
          try {
            setStreamLive(true);
            applyFullState(JSON.parse(ev.data));
          } catch {
            // ignore keepalive frames
          }
        };

        es.onerror = () => {
          consecutiveErrors += 1;
          setStreamLive(false);
          es?.close();
          es = null;
          if (!closed && consecutiveErrors >= 2) {
            // Host likely went offline or tunnel rotated -> trigger discovery + auto-reconnect!
            const offline: ConnectSession = { ...sessionRef.current, status: 'OFFLINE', latencyMs: null };
            sessionRef.current = offline;
            setSession(offline);
            return;
          }
          if (!closed && reconnectTimer === null) {
            reconnectTimer = window.setTimeout(() => {
              reconnectTimer = null;
              connectStream();
            }, 3000);
          }
        };
      } catch {
        setStreamLive(false);
      }
    };

    connectStream();

    // Backup full sync every 10s (covers Bots Lab, Wall, Closed Trades & Heartbeats even if SSE drops on cellular)
    const poll = window.setInterval(() => {
      if (document.visibilityState !== 'hidden') {
        void refreshAll();
      }
    }, 10000);

    return () => {
      closed = true;
      es?.close();
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      window.clearInterval(poll);
    };
  }, [api, authNeeded, session.activeBaseUrl, session.deviceToken, session.status, streamEpoch, refreshAll]);

  const handleSessionChange = useCallback(
    (next: ConnectSession) => {
      sessionRef.current = next;
      setSession(next);
      saveConnectSession(next);
      if (next.status === 'UNPAIRED') {
        setAuthNeeded(true);
        setStreamLive(false);
      } else {
        setAuthNeeded(false);
        setStreamEpoch((n) => n + 1);
        void refreshAll();
      }
    },
    [refreshAll]
  );

  // Clean full-screen T3 Welcome/Pairing screen when unpaired
  if (autoPairing) {
    return (
      <div className="t3-welcome" style={{ alignItems: 'center', textAlign: 'center' }}>
        <div className="t3-welcome-mark">
          J<span className="t3-welcome-dot" />
        </div>
        <div style={{ fontSize: 17, fontWeight: 600 }}>Connecting to Jervis…</div>
      </div>
    );
  }

  if (authNeeded) {
    return (
      <WelcomeConnectScreen
        session={session}
        initialNotice={authNotice}
        onPaired={(next) => {
          sessionRef.current = next;
          setSession(next);
          setAuthNeeded(false);
          setAuthNotice('');
          setStreamEpoch((n) => n + 1);
          showToast(`Connected to ${next.hostName}`);
          void refreshAll();
        }}
      />
    );
  }

  const dotState: DotState =
    session.status === 'OFFLINE'
      ? 'offline'
      : session.status === 'PENDING_APPROVAL' || !streamLive
        ? 'connecting'
        : 'connected';

  return (
    <div className="t3-app">
      {/* Translucent iOS AppBar (WorkspaceBrandTitle) */}
      <header className="t3-appbar">
        <button type="button" className="t3-brand-btn" onClick={() => setEnvOpen(true)}>
          <span className="t3-wordmark">Jervis</span>
          <span className="t3-env-chip">
            <ConnectionStatusDot state={dotState} />
            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{session.hostName}</span>
          </span>
        </button>

        <div className="t3-appbar-actions">
          <button
            type="button"
            className="t3-icon-circle"
            onClick={() => {
              void refreshAll({ forceMt5Sync: true });
              showToast('Syncing live MT5 & bots…');
            }}
            aria-label="Sync now"
          >
            <RefreshCw
              size={14}
              strokeWidth={2.2}
              style={refreshing ? { animation: 'spin 0.9s linear infinite' } : undefined}
            />
          </button>
        </div>
      </header>

      {/* Main Screen Content (with subtle Pull-to-Refresh at scroll top) */}
      <main
        className="t3-main"
        onTouchStart={(e) => {
          if (window.scrollY <= 0 && e.touches.length === 1) {
            pullStartRef.current = e.touches[0].clientY;
          } else {
            pullStartRef.current = null;
          }
        }}
        onTouchMove={(e) => {
          if (pullStartRef.current == null || window.scrollY > 0) return;
          const dy = e.touches[0].clientY - pullStartRef.current;
          if (dy > 12) {
            setPullDist(Math.min(72, Math.round((dy - 12) * 0.55)));
          } else {
            setPullDist(0);
          }
        }}
        onTouchEnd={() => {
          if (pullDist >= 48 && !refreshing) {
            void refreshAll({ forceMt5Sync: true });
            showToast('Syncing live data…');
          }
          pullStartRef.current = null;
          setPullDist(0);
        }}
      >
        <div
          className="t3-ptr-pill"
          style={{ height: pullDist > 0 ? Math.min(34, pullDist) : 0, opacity: pullDist > 8 ? 1 : 0 }}
        >
          <RefreshCw size={12} style={pullDist >= 48 ? { transform: 'rotate(180deg)', transition: 'transform 160ms ease' } : undefined} />
          <span>{pullDist >= 48 ? 'Release to refresh' : 'Pull to refresh'}</span>
        </div>
        {session.status === 'OFFLINE' && (
          <div className="t3-notice t3-notice-warn">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
              <ConnectionStatusDot state="connecting" />
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
                Waiting for <b>{session.hostName}</b> to come online…
              </span>
            </div>
            <button
              type="button"
              className="t3-btn t3-btn-secondary t3-btn-compact"
              onClick={async () => {
                const probed = await probeAndSelectBestRoute(sessionRef.current);
                sessionRef.current = probed;
                setSession(probed);
                if (probed.status !== 'OFFLINE') {
                  setStreamEpoch((n) => n + 1);
                  showToast(`Reconnected to ${probed.hostName}`);
                  void refreshAll();
                } else {
                  showToast(`${probed.hostName} still offline`);
                }
              }}
            >
              Check now
            </button>
          </div>
        )}
        <motion.div
          key={tab}
          className="t3-page-motion"
          initial={{ opacity: 0.35, y: 5 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
        >
          {tab === 'home' && (
            <HomeScreen
              api={api}
              state={state}
              labStatus={labStatus}
              wallStatus={wallStatus}
              closedTrades={closedTrades}
              analytics={analytics}
              streamLive={streamLive}
              lastSyncedAt={lastSyncedAt}
              onRefresh={() => refreshAll({ forceMt5Sync: true })}
              onToast={showToast}
              onOpenBots={() => setTab('bots')}
              onOpenQuickOrder={(sym) => setQuickOrderSymbol(sym || 'EURUSD')}
              onOpenCopilotPrompt={(text) => {
                setComposeInitialPrompt({ mode: 'copilot', text });
                setComposeOpen(true);
              }}
            />
          )}
          {tab === 'bots' && (
            <BotsScreen
              api={api}
              state={state}
              labStatus={labStatus}
              onRefresh={() => refreshAll({ forceMt5Sync: true })}
              onToast={showToast}
            />
          )}
          {tab === 'markets' && (
            <MarketsScreen
              api={api}
              bundle={marketBundle}
              focusSymbol={marketFocusSymbol}
              onClearFocusSymbol={() => setMarketFocusSymbol(null)}
              onOpenQuickOrder={(sym) => setQuickOrderSymbol(sym)}
              onAskCopilot={(q) => {
                setComposeInitialPrompt({ mode: 'copilot', text: q });
                setComposeOpen(true);
              }}
              priceAlerts={priceAlerts}
              onAddPriceAlert={(symbol, target, direction) => {
                const next: PriceAlertRule[] = [
                  ...priceAlerts,
                  { id: `${symbol}-${Date.now()}`, symbol: symbol.toUpperCase(), target, direction, createdAt: Date.now() },
                ];
                savePriceAlerts(next);
                showToast(`Alert set: ${symbol.toUpperCase()} ${direction} ${target}`);
              }}
              onRemovePriceAlert={(id) => {
                savePriceAlerts(priceAlerts.filter((a) => a.id !== id));
                showToast('Price alert removed');
              }}
            />
          )}
          {tab === 'quant' && (
            <QuantScreen
              api={api}
              state={state}
              bundle={marketBundle}
              fearGreed={fearGreed}
              wallStatus={wallStatus}
              onRefresh={() => refreshAll()}
              onToast={showToast}
              onOpenQuickOrder={(sym) => setQuickOrderSymbol(sym)}
            />
          )}
          {tab === 'settings' && (
            <SettingsScreen
              session={session}
              streamLive={streamLive}
              theme={theme}
              onThemeChange={setTheme}
              textSize={textSize}
              onTextSizeChange={setTextSize}
              onOpenEnvironments={() => setEnvOpen(true)}
              onForceReconnect={async () => {
                const probed = await probeAndSelectBestRoute(sessionRef.current);
                sessionRef.current = probed;
                setSession(probed);
                setStreamEpoch((n) => n + 1);
                showToast(probed.latencyMs != null ? `Connected (${probed.latencyMs}ms)` : 'Checked routes');
                void refreshAll();
              }}
            />
          )}
        </motion.div>
      </main>

      {/* Floating Liquid Glass Tab Dock + Circular Compose Button */}
      <WorkspaceTabDock active={tab} onSelect={setTab} onCompose={() => setComposeOpen(true)} />

      {/* Environments & Pairing Sheet */}
      <EnvironmentsSheet
        open={envOpen}
        onClose={() => setEnvOpen(false)}
        api={api}
        session={session}
        onSessionChange={handleSessionChange}
        onToast={showToast}
      />

      {/* Quick Order Ticket (EMSX) */}
      <QuickOrderSheet
        open={quickOrderSymbol !== null}
        initialSymbol={quickOrderSymbol || 'EURUSD'}
        onClose={() => setQuickOrderSymbol(null)}
        api={api}
        onExecuted={() => refreshAll({ forceMt5Sync: true })}
        onToast={showToast}
      />

      {/* T3-Style Command & Copilot Composer Sheet */}
      <ComposerSheet
        open={composeOpen}
        onClose={() => {
          setComposeOpen(false);
          setComposeInitialPrompt(null);
        }}
        api={api}
        initialPrompt={composeInitialPrompt}
        onOpenChart={(sym) => {
          setComposeOpen(false);
          setMarketFocusSymbol(sym);
          setTab('markets');
        }}
      />

      {/* Floating Pill Toast */}
      {toast && <div className="t3-toast">{toast}</div>}
    </div>
  );
}
export default App;
