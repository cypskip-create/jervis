import React, { useState } from 'react';
import { Activity, AlertTriangle, ArrowDownRight, ArrowUpRight, ShieldAlert } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { Button, ListRow, ListSection, Sheet, ToggleSwitch } from '../components/ui/T3Primitives';

function fmtUsd(v: number | undefined | null): string {
  if (v == null || Number.isNaN(Number(v))) return '$0.00';
  return Number(v).toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 });
}

function fmtSignedUsd(v: number | undefined | null): string {
  const n = Number(v || 0);
  const abs = Math.abs(n).toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 });
  return n >= 0 ? `+${abs}` : `-${abs}`;
}

export function HomeScreen({
  api,
  state,
  labStatus,
  wallStatus,
  onRefresh,
  onToast,
  onOpenBots,
}: {
  api: JervisApiClient;
  state: any;
  labStatus: any;
  wallStatus: any;
  onRefresh: () => void;
  onToast: (msg: string) => void;
  onOpenBots: () => void;
}) {
  const [selectedPos, setSelectedPos] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  const account = state?.account || {};
  const sysMode = String(state?.system?.mode || 'RUNNING').toUpperCase();
  const isRunning = sysMode === 'RUNNING';
  const positions: any[] = state?.open_positions || [];
  const alerts: any[] = (state?.alerts || []).slice(0, 6);
  const equity = Number(account.equity ?? account.balance ?? 0);
  const dayPnl = Number(account.daily_pnl_usd ?? account.floating_pnl_usd ?? 0);
  const floatPnl = Number(account.floating_pnl_usd ?? 0);
  const labRunning = (labStatus?.bots || []).filter((b: any) => b.running).length;
  const mt5Enabled = Object.values(state?.bots || {}).filter((b: any) => b?.enabled).length;

  const toggleSystem = async (nextRun: boolean) => {
    setBusy(true);
    try {
      if (nextRun) await api.resumeSystem();
      else await api.pauseSystem();
      onToast(nextRun ? 'Execution resumed' : 'Execution paused');
      onRefresh();
    } catch (e: any) {
      onToast(e.message || 'Action failed');
    } finally {
      setBusy(false);
    }
  };

  const handleClosePosition = async (posId: string, pct: number) => {
    setBusy(true);
    try {
      await api.closePosition(posId, pct);
      onToast(`Closed ${pct}% of position`);
      setSelectedPos(null);
      onRefresh();
    } catch (e: any) {
      onToast(e.message || 'Close failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="t3-page-head">
        <div>
          <h1 className="t3-page-title">Home</h1>
          <div className="t3-page-sub">
            {account.broker_server || 'Jervis Trading Desk'}
          </div>
        </div>
        <span className={`t3-pill ${isRunning ? 't3-pill-pos' : 't3-pill-warn'}`}>
          {isRunning ? 'Running' : sysMode}
        </span>
      </div>

      {wallStatus?.kill_file_present && (
        <div className="t3-notice t3-notice-danger">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ShieldAlert size={18} />
            <span>Risk Wall KILL sentinel is active</span>
          </div>
          <Button
            tone="danger"
            size="compact"
            onClick={async () => {
              await api.clearWallKill();
              onToast('KILL sentinel cleared');
              onRefresh();
            }}
          >
            Clear
          </Button>
        </div>
      )}

      {/* Calm T3 Hero Summary Card */}
      <div className="t3-hero-card">
        <div>
          <div className="t3-hero-label">Total Equity</div>
          <div className="t3-hero-value t3-mono">{fmtUsd(equity)}</div>
        </div>
        <div className="t3-hero-stats">
          <div>
            <div className="t3-stat-k">Day P&amp;L</div>
            <div
              className="t3-stat-v t3-mono"
              style={{ color: dayPnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}
            >
              {fmtSignedUsd(dayPnl)}
            </div>
          </div>
          <div>
            <div className="t3-stat-k">Floating</div>
            <div
              className="t3-stat-v t3-mono"
              style={{ color: floatPnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}
            >
              {fmtSignedUsd(floatPnl)}
            </div>
          </div>
          <div>
            <div className="t3-stat-k">Open</div>
            <div className="t3-stat-v t3-mono">{positions.length}</div>
          </div>
        </div>
      </div>

      {/* Quick Execution Controls */}
      <ListSection title="Execution">
        <ListRow
          icon={<Activity size={17} />}
          title="Live execution"
          description={isRunning ? 'MT5 desk active' : 'Paused — no new entries'}
          trailing={
            <ToggleSwitch
              checked={isRunning}
              disabled={busy}
              label="Toggle execution"
              onChange={toggleSystem}
            />
          }
        />
        <ListRow
          title="Bot fleet"
          description={`${mt5Enabled} MT5 EAs active · ${labRunning} isolated lab bots running`}
          onClick={onOpenBots}
          chevron
        />
      </ListSection>

      {/* Open Positions */}
      <ListSection
        title={`Open positions (${positions.length})`}
        footer={positions.length > 0 ? 'Tap any position to close 50% or 100%.' : undefined}
      >
        {positions.length === 0 ? (
          <ListRow title="No open positions" description="All flat across connected venues" />
        ) : (
          positions.map((pos, idx) => {
            const pnl = Number(pos.unrealized_pnl_usd ?? pos.profit ?? 0);
            const isBuy = String(pos.direction || pos.side || '').toUpperCase() === 'BUY';
            return (
              <ListRow
                key={pos.position_id || pos.ticket || idx}
                icon={
                  isBuy ? (
                    <ArrowUpRight size={17} color="var(--color-connected)" />
                  ) : (
                    <ArrowDownRight size={17} color="var(--color-danger-foreground)" />
                  )
                }
                title={pos.canonical_symbol || pos.symbol}
                description={`${isBuy ? 'Long' : 'Short'} · ${pos.volume_lots ?? pos.lots ?? '—'} lots`}
                trailing={
                  <span
                    className="t3-mono"
                    style={{
                      fontSize: 14.5,
                      fontWeight: 600,
                      color: pnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                    }}
                  >
                    {fmtSignedUsd(pnl)}
                  </span>
                }
                chevron
                onClick={() => setSelectedPos(pos)}
              />
            );
          })
        )}
      </ListSection>

      {/* Recent Activity */}
      {alerts.length > 0 && (
        <ListSection title="Recent activity">
          {alerts.map((a, idx) => (
            <ListRow
              key={a.alert_id || idx}
              icon={<AlertTriangle size={15} color="var(--color-foreground-muted)" />}
              title={a.title || a.category || 'Alert'}
              description={a.message || a.detail || ''}
            />
          ))}
        </ListSection>
      )}

      {/* Position Action Sheet */}
      <Sheet
        open={!!selectedPos}
        onClose={() => setSelectedPos(null)}
        title={selectedPos ? `${selectedPos.canonical_symbol || selectedPos.symbol} Position` : ''}
      >
        {selectedPos && (
          <>
            <ListSection title="Details">
              <ListRow title="Direction" detail={String(selectedPos.direction || selectedPos.side || '—').toUpperCase()} />
              <ListRow title="Volume" detail={`${selectedPos.volume_lots ?? selectedPos.lots ?? '—'} lots`} />
              <ListRow title="Entry price" detail={String(selectedPos.entry_price ?? selectedPos.open_price ?? '—')} />
              <ListRow
                title="Unrealized P&L"
                detail={fmtSignedUsd(selectedPos.unrealized_pnl_usd ?? selectedPos.profit)}
              />
            </ListSection>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              <Button
                tone="secondary"
                fullWidth
                disabled={busy}
                onClick={() => handleClosePosition(String(selectedPos.position_id || selectedPos.ticket), 50)}
              >
                Close 50%
              </Button>
              <Button
                tone="danger"
                fullWidth
                disabled={busy}
                onClick={() => handleClosePosition(String(selectedPos.position_id || selectedPos.ticket), 100)}
              >
                Close 100%
              </Button>
            </div>
          </>
        )}
      </Sheet>
    </>
  );
}
