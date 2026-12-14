import React from 'react';
import { Laptop, Moon, Shield, Sun } from 'lucide-react';
import { ConnectSession, formatHostDisplay } from '../lib/connectClient';
import { ConnectionStatusDot, ListRow, ListSection, SegmentedControl } from '../components/ui/T3Primitives';

export function SettingsScreen({
  session,
  theme,
  onThemeChange,
  onOpenEnvironments,
}: {
  session: ConnectSession;
  theme: 'dark' | 'light';
  onThemeChange: (next: 'dark' | 'light') => void;
  onOpenEnvironments: () => void;
}) {
  const dotState = session.status === 'OFFLINE' ? 'offline' : session.status === 'PENDING_APPROVAL' ? 'connecting' : 'connected';

  return (
    <>
      <div className="t3-page-head">
        <div>
          <h1 className="t3-page-title">Settings</h1>
          <div className="t3-page-sub">Environments, appearance &amp; access</div>
        </div>
      </div>

      <ListSection title="Connection">
        <ListRow
          icon={<Laptop size={17} />}
          title="Environments"
          description={`${session.hostName} · ${formatHostDisplay(session.activeBaseUrl)}`}
          trailing={<ConnectionStatusDot state={dotState} />}
          chevron
          onClick={onOpenEnvironments}
        />
      </ListSection>

      <ListSection title="Appearance">
        <div style={{ padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <span className="t3-row-icon">
              {theme === 'dark' ? <Moon size={16} /> : <Sun size={16} />}
            </span>
            <span style={{ fontSize: 15, fontWeight: 500 }}>Theme</span>
          </div>
          <SegmentedControl
            value={theme}
            onChange={onThemeChange}
            options={[
              { id: 'dark', label: 'Dark' },
              { id: 'light', label: 'Light' },
            ]}
          />
        </div>
      </ListSection>

      <ListSection title="Security & isolation" footer="All 7 Bots Lab strategies run in isolated paper wallets. Your 3 live MT5 EAs are never modified by the mobile app.">
        <ListRow
          icon={<Shield size={16} />}
          title="Device session"
          description={session.deviceToken ? `Paired as ${session.deviceName}` : 'Localhost session'}
          detail={session.status}
        />
      </ListSection>
    </>
  );
}
