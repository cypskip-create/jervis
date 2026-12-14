import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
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
} from './lib/connectClient';
import { ComposerSheet } from './components/ComposerSheet';
import { EnvironmentsSheet, WelcomeConnectScreen } from './components/EnvironmentsSheet';
import { WorkspaceTab, WorkspaceTabDock } from './components/WorkspaceTabDock';
import { ConnectionStatusDot, DotState } from './components/ui/T3Primitives';
import { BotsScreen } from './screens/BotsScreen';
import { HomeScreen } from './screens/HomeScreen';
import { MarketsScreen } from './screens/MarketsScreen';
import { QuantScreen } from './screens/QuantScreen';
import { SettingsScreen } from './screens/SettingsScreen';

export function App() {
  const [session, setSession] = useState<ConnectSession>(() => loadConnectSession());
  const sessionRef = useRef(session);
  sessionRef.current = session;

  const [tab, setTab] = useState<WorkspaceTab>('home');
  const [theme, setTheme] = useState<'dark' | 'light'>(() => {
    const saved = localStorage.getItem('jervis_theme_v2');
    return saved === 'light' ? 'light' : 'dark';
  });

  const [authNeeded, setAuthNeeded] = useState(false);
  const [authNotice, setAuthNotice] = useState('');
  const [autoPairing, setAutoPairing] = useState(false);

  const [state, setState] = useState<any>(null);
  const [observatory, setObservatory] = useState<any>(null);
  const [labStatus, setLabStatus] = useState<any>(null);
  const [wallStatus, setWallStatus] = useState<any>(null);
  const [refreshing, setRefreshing] = useState(false);

  const [envOpen, setEnvOpen] = useState(false);
  const [composeOpen, setComposeOpen] = useState(false);
  const [toast, setToast] = useState('');
  const toastTimer = useRef<number | null>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(''), 2800);
  }, []);

  const api = useMemo(() => new JervisApiClient(() => sessionRef.current), []);

  // Apply exact T3 dark/light theme & iOS status bar tint
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('jervis_theme_v2', theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#0a0a0a' : '#fcfcfc');
  }, [theme]);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    try {
      const [st, obs, lab, wall] = await Promise.all([
        api.getState(),
        api.getObservatory().catch(() => null),
        api.getBotsLabStatus().catch(() => null),
        api.getWallStatus().catch(() => null),
      ]);
      setState(st);
      if (obs) setObservatory(obs);
      if (lab) setLabStatus(lab);
      if (wall) setWallStatus(wall);
      setAuthNeeded(false);
      setAuthNotice('');
    } catch (err: any) {
      if (err instanceof JervisAuthError) {
        setAuthNeeded(true);
        setAuthNotice(err.reason === 'DEVICE_REVOKED' ? 'This device was revoked on the host. Pair again to reconnect.' : '');
      }
    } finally {
      setRefreshing(false);
    }
  }, [api]);

  // Boot: 1) Auto-redeem QR / 1-tap `/m/<code>` link if present; 2) Probe best route; 3) Load data
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const pair = extractPairFromLocation();
      if (pair) {
        setAutoPairing(true);
        // Immediately clean URL bar so code never lingers in history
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
        await refreshAll();
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [refreshAll, showToast]);

  // Live SSE updates when paired & online
  useEffect(() => {
    if (authNeeded || session.status === 'OFFLINE') return;
    let es: EventSource | null = null;
    try {
      es = new EventSource(api.streamUrl());
      es.onmessage = (ev) => {
        try {
          const payload = JSON.parse(ev.data);
          if (payload?.account || payload?.system) {
            setState((prev: any) => ({ ...(prev || {}), ...payload }));
          }
        } catch {
          // ignore keepalive frames
        }
      };
    } catch {
      // ignore SSE fallback
    }
    const poll = window.setInterval(() => {
      refreshAll();
    }, 15000);
    return () => {
      es?.close();
      window.clearInterval(poll);
    };
  }, [api, authNeeded, session.activeBaseUrl, session.deviceToken, session.status, refreshAll]);

  const handleSessionChange = useCallback(
    (next: ConnectSession) => {
      sessionRef.current = next;
      setSession(next);
      saveConnectSession(next);
      if (next.status === 'UNPAIRED') {
        setAuthNeeded(true);
      } else {
        setAuthNeeded(false);
        refreshAll();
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
          showToast(`Connected to ${next.hostName}`);
          refreshAll();
        }}
      />
    );
  }

  const dotState: DotState =
    session.status === 'OFFLINE' ? 'offline' : session.status === 'PENDING_APPROVAL' ? 'connecting' : 'connected';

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
            onClick={() => refreshAll()}
            aria-label="Refresh"
          >
            <RefreshCw
              size={16}
              strokeWidth={2.2}
              style={refreshing ? { animation: 'spin 0.9s linear infinite' } : undefined}
            />
          </button>
        </div>
      </header>

      {/* Main Screen Content */}
      <main className="t3-main">
        {tab === 'home' && (
          <HomeScreen
            api={api}
            state={state}
            labStatus={labStatus}
            wallStatus={wallStatus}
            onRefresh={refreshAll}
            onToast={showToast}
            onOpenBots={() => setTab('bots')}
          />
        )}
        {tab === 'bots' && (
          <BotsScreen
            api={api}
            state={state}
            labStatus={labStatus}
            onRefresh={refreshAll}
            onToast={showToast}
          />
        )}
        {tab === 'markets' && <MarketsScreen api={api} observatory={observatory} />}
        {tab === 'quant' && (
          <QuantScreen api={api} wallStatus={wallStatus} onRefresh={refreshAll} onToast={showToast} />
        )}
        {tab === 'settings' && (
          <SettingsScreen
            session={session}
            theme={theme}
            onThemeChange={setTheme}
            onOpenEnvironments={() => setEnvOpen(true)}
          />
        )}
      </main>

      {/* iOS 26 Floating Liquid Glass Tab Dock + Circular Compose Button */}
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

      {/* T3-Style Command & Copilot Composer Sheet */}
      <ComposerSheet open={composeOpen} onClose={() => setComposeOpen(false)} api={api} />

      {/* T3 Floating Pill Toast */}
      {toast && <div className="t3-toast">{toast}</div>}
    </div>
  );
}
export default App;
