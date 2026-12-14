import React from 'react';
import { Laptop, Moon, Shield, Sun, Type } from 'lucide-react';
import { ConnectSession, formatHostDisplay } from '../lib/connectClient';
import { ConnectionStatusDot, ListRow, ListSection, SegmentedControl } from '../components/ui/T3Primitives';

export type TextSizePreset = 'compact' | 'default' | 'large';

export function SettingsScreen({
  session,
  theme,
  onThemeChange,
  textSize,
  onTextSizeChange,
  onOpenEnvironments,
}: {
  session: ConnectSession;
  theme: 'dark' | 'light';
  onThemeChange: (next: 'dark' | 'light') => void;
  textSize: TextSizePreset;
  onTextSizeChange: (next: TextSizePreset) => void;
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
          icon={<Laptop size={15} />}
          title="Environments"
          description={`${session.hostName} · ${formatHostDisplay(session.activeBaseUrl)}`}
          trailing={<ConnectionStatusDot state={dotState} />}
          chevron
          onClick={onOpenEnvironments}
        />
      </ListSection>

      <ListSection title="Appearance">
        <div style={{ padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span className="t3-row-icon">
              {theme === 'dark' ? <Moon size={14} /> : <Sun size={14} />}
            </span>
            <span style={{ fontSize: 13.5, fontWeight: 500 }}>Theme</span>
          </div>
          <SegmentedControl
            value={theme}
            onChange={onThemeChange}
            options={[
              { id: 'dark', label: 'Dark' },
              { id: 'light', label: 'Light' },
            ]}
          />
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4 }}>
            <span className="t3-row-icon">
              <Type size={14} />
            </span>
            <span style={{ fontSize: 13.5, fontWeight: 500 }}>Text size</span>
          </div>
          <SegmentedControl
            value={textSize}
            onChange={onTextSizeChange}
            options={[
              { id: 'compact', label: 'Compact' },
              { id: 'default', label: 'Default' },
              { id: 'large', label: 'Large' },
            ]}
          />
        </div>
      </ListSection>

      <ListSection title="Security & isolation" footer="All 7 Bots Lab strategies run in isolated paper wallets. Your 3 live MT5 EAs are never modified by the mobile app.">
        <ListRow
          icon={<Shield size={14} />}
          title="Device session"
          description={session.deviceToken ? `Paired as ${session.deviceName}` : 'Localhost session'}
          detail={session.status}
        />
      </ListSection>
    </>
  );
}
