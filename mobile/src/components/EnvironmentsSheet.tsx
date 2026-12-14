import React, { useEffect, useRef, useState } from 'react';
import { Check, Laptop, Plus, QrCode, RefreshCw, ShieldCheck, Smartphone, Trash2, Wifi } from 'lucide-react';
import QRCode from 'qrcode';
import { JervisApiClient } from '../lib/api';
import {
  clearConnectToken,
  ConnectSession,
  defaultBaseUrl,
  defaultDeviceName,
  detectDiscoveryOrigin,
  formatHostDisplay,
  normalizeHostUrl,
  parsePairingInput,
  pollHostAccess,
  probeAndSelectBestRoute,
  redeemPairingCode,
  requestHostAccess,
  saveConnectSession,
} from '../lib/connectClient';
import { Button, ConnectionStatusDot, ListRow, ListSection, Sheet } from './ui/T3Primitives';

/**
 * Clean T3-style full-screen welcome & pairing view shown when the phone is not yet paired.
 * Supports:
 *  1) 6-digit pairing code (e.g. `482 913`)
 *  2) Zero-code "Request Access" -> 1-click Approve on host PC
 */
export function WelcomeConnectScreen({
  session,
  onPaired,
  initialNotice,
}: {
  session: ConnectSession;
  onPaired: (next: ConnectSession) => void;
  initialNotice?: string;
}) {
  const discOrigin = detectDiscoveryOrigin();
  const initialAddr =
    session.activeBaseUrl && (!discOrigin || normalizeHostUrl(session.activeBaseUrl) !== normalizeHostUrl(discOrigin))
      ? formatHostDisplay(session.activeBaseUrl)
      : '';
  const [hostInput, setHostInput] = useState(initialAddr);
  const [codeInput, setCodeInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(initialNotice || '');
  const [pendingReq, setPendingReq] = useState<{
    requestId: string;
    verifyCode: string;
    hostName: string;
    baseUrl: string;
  } | null>(null);
  const pollTimer = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (pollTimer.current) window.clearInterval(pollTimer.current);
    };
  }, []);

  const handleHostChange = (val: string) => {
    const parsed = parsePairingInput(val);
    if (parsed.host && parsed.code) {
      setHostInput(formatHostDisplay(parsed.host));
      setCodeInput(parsed.code);
    } else {
      setHostInput(val);
    }
    setError('');
  };

  const handleCodeChange = (val: string) => {
    const parsed = parsePairingInput(val);
    if (parsed.host) {
      setHostInput(formatHostDisplay(parsed.host));
      setCodeInput(parsed.code);
    } else {
      setCodeInput(val);
    }
    setError('');
  };

  const handleConnect = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!codeInput.trim()) {
      setError('Enter the 6-digit code shown on your computer, or tap Request Access below.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const next = await redeemPairingCode({
        baseUrl: hostInput || defaultBaseUrl(),
        code: codeInput,
        deviceName: defaultDeviceName(),
      });
      onPaired(next);
    } catch (err: any) {
      setError(err.message || 'Could not pair with host.');
    } finally {
      setBusy(false);
    }
  };

  const handleRequestAccess = async () => {
    setBusy(true);
    setError('');
    try {
      const req = await requestHostAccess({
        baseUrl: hostInput || defaultBaseUrl(),
        deviceName: defaultDeviceName(),
      });
      setPendingReq(req);
      if (pollTimer.current) window.clearInterval(pollTimer.current);
      pollTimer.current = window.setInterval(async () => {
        try {
          const res = await pollHostAccess(req.baseUrl, req.requestId);
          if (res.status === 'ACTIVE' && res.session) {
            if (pollTimer.current) window.clearInterval(pollTimer.current);
            setPendingReq(null);
            onPaired(res.session);
          } else if (res.status === 'REVOKED') {
            if (pollTimer.current) window.clearInterval(pollTimer.current);
            setPendingReq(null);
            setError('Access request was declined on the host computer.');
          }
        } catch (pollErr: any) {
          if (pollTimer.current) window.clearInterval(pollTimer.current);
          setPendingReq(null);
          setError(pollErr.message || 'Request expired.');
        }
      }, 1500);
    } catch (err: any) {
      setError(err.message || 'Could not reach host computer.');
    } finally {
      setBusy(false);
    }
  };

  const cancelRequest = () => {
    if (pollTimer.current) window.clearInterval(pollTimer.current);
    setPendingReq(null);
  };

  return (
    <div className="t3-welcome">
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div className="t3-welcome-mark">
          J<span className="t3-welcome-dot" />
        </div>
        <h1 className="t3-page-title" style={{ fontSize: 28 }}>
          Connect to Jervis
        </h1>
        <p style={{ margin: 0, fontSize: 15, color: 'var(--color-foreground-muted)', lineHeight: 1.45 }}>
          Enter the 6-digit code shown on your computer, or tap Request Access and click Approve on your desktop.
        </p>
      </div>

      {pendingReq ? (
        <div className="t3-section-card" style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <ConnectionStatusDot state="connecting" />
            <span style={{ fontSize: 15, fontWeight: 600 }}>Waiting for approval on {pendingReq.hostName}</span>
          </div>
          <div style={{ fontSize: 13.5, color: 'var(--color-foreground-muted)', lineHeight: 1.45 }}>
            Open Jervis on your computer, click <b>MOBILE CONNECT</b>, and approve{' '}
            <b className="t3-mono">#{pendingReq.verifyCode}</b>. This phone will connect automatically.
          </div>
          <Button tone="secondary" fullWidth onClick={cancelRequest}>
            Cancel
          </Button>
        </div>
      ) : (
        <form onSubmit={handleConnect} style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <ListSection
            footer={
              discOrigin
                ? 'Paste the Remote Tunnel URL from Desktop -> Mobile Connect (or leave blank to auto-find from the 6-digit code).'
                : 'On local Wi-Fi, Jervis automatically connects over http:// — no prefix needed.'
            }
          >
            <label className="t3-input-row">
              <span className="t3-input-label">Address</span>
              <input
                className="t3-input-field"
                type="text"
                inputMode="url"
                autoCapitalize="off"
                autoCorrect="off"
                placeholder={discOrigin ? 'Auto-found from code (or Tunnel URL)' : '192.168.1.100:8790'}
                value={hostInput}
                onChange={(e) => handleHostChange(e.target.value)}
              />
            </label>
            <label className="t3-input-row">
              <span className="t3-input-label">Code</span>
              <input
                className="t3-input-field t3-code-digits"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder="482 913"
                value={codeInput}
                onChange={(e) => handleCodeChange(e.target.value)}
              />
            </label>
          </ListSection>

          {error && <div className="t3-notice t3-notice-danger">{error}</div>}

          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <Button type="submit" tone="primary" fullWidth disabled={busy || (!codeInput.trim() && !hostInput.trim())}>
              {busy ? 'Connecting…' : 'Connect'}
            </Button>
            {hostInput.trim() && (
              <Button tone="secondary" fullWidth disabled={busy} onClick={handleRequestAccess}>
                Request Access (No Code)
              </Button>
            )}
          </div>
        </form>
      )}
    </div>
  );
}

/**
 * Exact replica of T3 Code's `ConnectionsRouteScreen` + `ConnectionsNewRouteScreen` sheet.
 */
export function EnvironmentsSheet({
  open,
  onClose,
  api,
  session,
  onSessionChange,
  onToast,
}: {
  open: boolean;
  onClose: () => void;
  api: JervisApiClient;
  session: ConnectSession;
  onSessionChange: (next: ConnectSession) => void;
  onToast: (msg: string) => void;
}) {
  const [subView, setSubView] = useState<'list' | 'add' | 'qr'>('list');
  const [status, setStatus] = useState<any>(null);
  const [probing, setProbing] = useState(false);

  // Add-environment form
  const [hostInput, setHostInput] = useState(formatHostDisplay(session.activeBaseUrl));
  const [codeInput, setCodeInput] = useState('');
  const [pairing, setPairing] = useState(false);
  const [pairErr, setPairErr] = useState('');

  // QR ticket
  const [ticket, setTicket] = useState<any>(null);
  const [qrDataUrl, setQrDataUrl] = useState('');

  const refreshStatus = async () => {
    try {
      const st = await api.getConnectStatus();
      setStatus(st);
    } catch {
      // ignore if unpaired/offline
    }
  };

  useEffect(() => {
    if (open) {
      setSubView('list');
      setPairErr('');
      refreshStatus();
    }
  }, [open]);

  const handleProbe = async () => {
    setProbing(true);
    try {
      const next = await probeAndSelectBestRoute(session);
      onSessionChange(next);
      onToast(next.latencyMs != null ? `Connected (${next.latencyMs}ms)` : 'Host unreachable');
    } finally {
      setProbing(false);
    }
  };

  const handlePairNew = async () => {
    setPairing(true);
    setPairErr('');
    try {
      const next = await redeemPairingCode({
        baseUrl: hostInput || defaultBaseUrl(),
        code: codeInput,
        deviceName: defaultDeviceName(),
      });
      onSessionChange(next);
      setCodeInput('');
      setSubView('list');
      onToast(`Connected to ${next.hostName}`);
    } catch (err: any) {
      setPairErr(err.message || 'Pairing failed');
    } finally {
      setPairing(false);
    }
  };

  const handleCreateQr = async () => {
    setSubView('qr');
    try {
      const tk = await api.createPairingTicket();
      setTicket(tk);
      const url = await QRCode.toDataURL(tk.mobile_web_url, {
        width: 240,
        margin: 2,
        color: { dark: '#0a0a0a', light: '#ffffff' },
      });
      setQrDataUrl(url);
    } catch (err: any) {
      onToast(err.message || 'Could not generate pairing code');
      setSubView('list');
    }
  };

  const handleUnpair = () => {
    const cleared = clearConnectToken(session);
    onSessionChange(cleared);
    onToast('Disconnected device');
    onClose();
  };

  const dotState = session.status === 'OFFLINE' ? 'offline' : session.status === 'PENDING_APPROVAL' ? 'connecting' : 'connected';

  if (subView === 'add') {
    return (
      <Sheet
        open={open}
        onClose={() => setSubView('list')}
        title="Add environment"
        rightAction={
          <button
            type="button"
            className="t3-icon-circle"
            disabled={pairing || !hostInput.trim() || !codeInput.trim()}
            onClick={handlePairNew}
            aria-label="Connect"
            style={{ background: 'var(--color-primary)', color: '#fff' }}
          >
            <Check size={18} strokeWidth={2.4} />
          </button>
        }
      >
        <ListSection
          title="Enter address and code"
          footer="Generate a 6-digit code in Jervis Desktop under MOBILE CONNECT, or scan the QR code with your iPhone Camera."
        >
          <label className="t3-input-row">
            <span className="t3-input-label">Address</span>
            <input
              className="t3-input-field"
              value={hostInput}
              onChange={(e) => {
                const p = parsePairingInput(e.target.value);
                if (p.host && p.code) {
                  setHostInput(formatHostDisplay(p.host));
                  setCodeInput(p.code);
                } else {
                  setHostInput(e.target.value);
                }
              }}
              placeholder="192.168.1.100:8790"
              autoCapitalize="off"
              autoCorrect="off"
            />
          </label>
          <label className="t3-input-row">
            <span className="t3-input-label">Code</span>
            <input
              className="t3-input-field t3-code-digits"
              inputMode="numeric"
              value={codeInput}
              onChange={(e) => setCodeInput(e.target.value)}
              placeholder="482 913"
            />
          </label>
        </ListSection>
        {pairErr && <div className="t3-notice t3-notice-danger">{pairErr}</div>}
        <Button tone="primary" fullWidth disabled={pairing || !codeInput.trim()} onClick={handlePairNew}>
          {pairing ? 'Connecting…' : 'Connect'}
        </Button>
      </Sheet>
    );
  }

  if (subView === 'qr') {
    return (
      <Sheet open={open} onClose={() => setSubView('list')} title="Pair another device">
        <div
          className="t3-section-card"
          style={{ padding: 24, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 16 }}
        >
          {qrDataUrl && (
            <img
              src={qrDataUrl}
              alt="Jervis Connect QR"
              style={{ width: 210, height: 210, borderRadius: 18, background: '#fff', padding: 8 }}
            />
          )}
          <div style={{ textAlign: 'center' }}>
            <div style={{ fontSize: 13, color: 'var(--color-foreground-muted)' }}>6-digit pairing code</div>
            <div className="t3-code-digits" style={{ fontSize: 30, marginTop: 4 }}>
              {ticket?.display_code || ticket?.code || '···'}
            </div>
            <div style={{ fontSize: 12.5, color: 'var(--color-foreground-muted)', marginTop: 6 }}>
              Valid for 10 minutes · Scan with Camera to connect in one tap
            </div>
          </div>
          <Button tone="secondary" onClick={handleCreateQr}>
            New code
          </Button>
        </div>
      </Sheet>
    );
  }

  const devices: any[] = status?.devices || [];

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Environments"
      rightAction={
        <button
          type="button"
          className="t3-icon-circle"
          onClick={() => setSubView('add')}
          aria-label="Add environment"
        >
          <Plus size={19} strokeWidth={2.2} />
        </button>
      }
    >
      <ListSection title="Current host">
        <ListRow
          icon={<Laptop size={17} />}
          title={session.hostName}
          description={formatHostDisplay(session.activeBaseUrl)}
          trailing={
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <ConnectionStatusDot state={dotState} />
              <span className="t3-mono" style={{ fontSize: 13, color: 'var(--color-foreground-muted)' }}>
                {session.latencyMs != null ? `${session.latencyMs}ms` : session.status}
              </span>
            </div>
          }
        />
        <ListRow
          icon={<RefreshCw size={16} />}
          title={probing ? 'Checking connection…' : 'Reconnect & test latency'}
          onClick={handleProbe}
          chevron
        />
        <ListRow
          icon={<QrCode size={16} />}
          title="Pair another phone"
          description="Show 6-digit code & QR"
          onClick={handleCreateQr}
          chevron
        />
      </ListSection>

      {session.routes.length > 0 && (
        <ListSection title="Available routes">
          {session.routes.map((r) => {
            const active = normalizeHostUrl(r.url) === normalizeHostUrl(session.activeBaseUrl);
            return (
              <ListRow
                key={r.id + r.url}
                icon={<Wifi size={16} />}
                title={r.label}
                description={formatHostDisplay(r.url)}
                trailing={
                  active ? (
                    <span className="t3-pill t3-pill-pos">Active</span>
                  ) : (
                    <span className="t3-mono" style={{ fontSize: 12.5, color: 'var(--color-foreground-muted)' }}>
                      {r.latencyMs != null ? `${r.latencyMs}ms` : 'Switch'}
                    </span>
                  )
                }
                onClick={() => {
                  const next = { ...session, activeBaseUrl: normalizeHostUrl(r.url), activeRouteKind: r.kind };
                  saveConnectSession(next);
                  onSessionChange(next);
                  onToast(`Switched to ${r.label}`);
                }}
              />
            );
          })}
        </ListSection>
      )}

      {devices.length > 0 && (
        <ListSection title="Paired devices">
          {devices.map((d) => (
            <ListRow
              key={d.device_id}
              icon={<Smartphone size={16} />}
              title={d.device_name}
              description={`${d.platform} · ${d.last_ip || 'local'}`}
              trailing={
                d.status === 'PENDING_APPROVAL' ? (
                  <Button
                    tone="primary"
                    size="compact"
                    onClick={async () => {
                      await api.approveDevice(d.device_id);
                      onToast(`Approved ${d.device_name}`);
                      refreshStatus();
                    }}
                  >
                    <ShieldCheck size={14} /> Approve
                  </Button>
                ) : d.status === 'ACTIVE' ? (
                  <button
                    type="button"
                    className="t3-icon-circle"
                    aria-label="Revoke"
                    onClick={async () => {
                      await api.revokeDevice(d.device_id);
                      onToast(`Revoked ${d.device_name}`);
                      refreshStatus();
                    }}
                  >
                    <Trash2 size={15} color="var(--color-danger-foreground)" />
                  </button>
                ) : (
                  <span className="t3-pill t3-pill-neg">Revoked</span>
                )
              }
            />
          ))}
        </ListSection>
      )}

      {session.deviceToken && (
        <ListSection>
          <ListRow title="Disconnect this phone" danger onClick={handleUnpair} />
        </ListSection>
      )}
    </Sheet>
  );
}
