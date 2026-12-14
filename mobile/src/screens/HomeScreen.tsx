import React, { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Calendar,
  CheckCircle2,
  FlaskConical,
  Radio,
  ShieldAlert,
  TrendingUp,
} from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { Button, ConnectionStatusDot, ListRow, ListSection, Sheet, ToggleSwitch } from '../components/ui/T3Primitives';

function fmtUsd(v: number | undefined | null): string {
  if (v == null || Number.isNaN(Number(v))) return '$0.00';
  return Number(v).toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 });
}

function fmtSignedUsd(v: number | undefined | null): string {
  const n = Number(v || 0);
  const abs = Math.abs(n).toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 });
  return n >= 0 ? `+${abs}` : `-${abs}`;
}

function fmtPrice(v: number | undefined | null): string {
  const n = Number(v ?? 0);
  if (!n) return '—';
  if (n >= 1000) return n.toFixed(2);
  if (n >= 10) return n.toFixed(3);
  return n.toFixed(5);
}

function fmtAge(tsIsoOrMs?: string | number | null, nowMs = Date.now()): string {
  if (!tsIsoOrMs) return '—';
  const t = typeof tsIsoOrMs === 'number' ? tsIsoOrMs : Date.parse(tsIsoOrMs);
  if (Number.isNaN(t)) return '—';
  const sec = Math.max(0, Math.round((nowMs - t) / 1000));
  if (sec < 5) return 'just now';
  if (sec < 60) return `${sec}s ago`;
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h ago`;
  return `${Math.floor(hr / 24)}d ago`;
}

function isHeartbeatLive(hb: any, nowMs: number): boolean {
  if (!hb || !hb.timestamp) return false;
  const t = Date.parse(hb.timestamp);
  if (Number.isNaN(t)) return false;
  return nowMs - t < 180_000;
}

export function HomeScreen({
  api,
  state,
  labStatus,
  wallStatus,
  closedTrades,
  analytics,
  streamLive,
  lastSyncedAt,
  onRefresh,
  onToast,
  onOpenBots,
}: {
  api: JervisApiClient;
  state: any;
  labStatus: any;
  wallStatus: any;
  closedTrades: any[];
  analytics: any;
  streamLive: boolean;
  lastSyncedAt: number | null;
  onRefresh: () => void;
  onToast: (msg: string) => void;
  onOpenBots: () => void;
}) {
  const [selectedPos, setSelectedPos] = useState<any>(null);
  const [selectedClosed, setSelectedClosed] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const t = window.setInterval(() => setNowMs(Date.now()), 5000);
    return () => window.clearInterval(t);
  }, []);

  const account = state?.account || {};
  const sysMode = String(state?.system?.mode || 'RUNNING').toUpperCase();
  const isRunning = sysMode === 'RUNNING';

  // Backend `/api/state` returns `positions` (and `quotes_tick` emits both `positions` and `open_positions`)
  const positions: any[] = Array.isArray(state?.positions)
    ? state.positions
    : Array.isArray(state?.open_positions)
      ? state.open_positions
      : [];

  // Backend `/api/state` returns `fleet` (array of MT5 bots with live `heartbeat`)
  const fleet: any[] = Array.isArray(state?.fleet) ? state.fleet : [];
  const mt5Bots = fleet.filter((b) => b?.venue === 'mt5_primary' || !!b?.heartbeat);
  const mt5LiveCount = mt5Bots.filter((b) => isHeartbeatLive(b.heartbeat, nowMs)).length;

  // Isolated paper lab bots & their live open paper positions
  const labBots: any[] = Array.isArray(labStatus?.bots) ? labStatus.bots : [];
  const labRunning = labBots.filter((b: any) => b.running).length;
  const labOpenPositions: any[] = labBots.flatMap((b: any) =>
    (Array.isArray(b.open_positions) ? b.open_positions : []).map((p: any) => ({
      ...p,
      _bot_id: b.bot_id,
      _bot_name: b.display_name || b.bot_id,
    }))
  );
  const labTotalPnl = labBots.reduce(
    (acc, b) => acc + Number(b.realized_pnl_usd ?? 0) + Number(b.unrealized_pnl_usd ?? 0),
    0
  );

  // Account metrics (matching exact backend `/api/state` schema)
  const equity = Number(account.equity ?? account.balance ?? 0);
  const balance = Number(account.balance ?? equity);
  const floatPnl = Number(account.floating_pnl ?? account.floating_pnl_usd ?? 0);
  const dayPnl = Number(account.daily_total_pnl ?? account.daily_pnl_usd ?? floatPnl);
  const dailyRealized = Number(account.daily_realized_pnl ?? 0);
  const marginUsed = Number(account.margin_used ?? 0);
  const drawdownPct = Number(account.drawdown_pct ?? 0);
  const openRiskPct = Number(state?.health?.exposure?.total_open_risk_pct ?? 0);
  const openRiskUsd = Number(state?.health?.exposure?.total_open_risk_usd ?? 0);

  const kpis = analytics?.kpis || null;
  const alerts: any[] = (state?.alerts || []).slice(0, 6);
  const upcomingNews: any[] = (state?.ops?.news?.upcoming_events || []).slice(0, 5);
  const scannerFeed: any[] = (state?.scanner_feed || []).slice(0, 5);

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
          <div className="t3-page-sub" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <span>
              {account.broker_server || 'Jervis Trading Desk'}
              {account.account_login ? ` · #${account.account_login}` : ''}
            </span>
          </div>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 4 }}>
          <span className={`t3-pill ${isRunning ? 't3-pill-pos' : 't3-pill-warn'}`}>
            {isRunning ? 'Running' : sysMode}
          </span>
          <span
            className="t3-mono"
            style={{
              fontSize: 11,
              color: streamLive ? 'var(--color-connected)' : 'var(--color-foreground-muted)',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            <Radio size={11} />
            {streamLive ? 'LIVE' : 'SYNC'} · {fmtAge(lastSyncedAt || state?.timestamp, nowMs)}
          </span>
        </div>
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

      {/* Calm T3 Hero Equity & Live Account Card */}
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12 }}>
          <div>
            <div className="t3-hero-label">
              Total Equity · {account.account_mode || (account.is_demo ? 'DEMO' : 'MT5')}
            </div>
            <div className="t3-hero-value t3-mono">{fmtUsd(equity)}</div>
            <div style={{ fontSize: 12.5, color: 'var(--color-foreground-muted)', marginTop: 4 }} className="t3-mono">
              Bal {fmtUsd(balance)} · Realized today {fmtSignedUsd(dailyRealized)}
            </div>
          </div>
          {account.connected !== undefined && (
            <span className={`t3-pill ${account.connected ? 't3-pill-pos' : 't3-pill-neg'}`}>
              {account.connected ? 'MT5 Live' : 'MT5 Off'}
            </span>
          )}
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

        <div className="t3-hero-stats" style={{ paddingTop: 10 }}>
          <div>
            <div className="t3-stat-k">Open Risk</div>
            <div className="t3-stat-v t3-mono" style={{ fontSize: 13.5 }}>
              {openRiskPct.toFixed(2)}%
              {openRiskUsd > 0 ? ` ($${Math.round(openRiskUsd)})` : ''}
            </div>
          </div>
          <div>
            <div className="t3-stat-k">Margin</div>
            <div className="t3-stat-v t3-mono" style={{ fontSize: 13.5 }}>
              {fmtUsd(marginUsed)}
            </div>
          </div>
          <div>
            <div className="t3-stat-k">Drawdown</div>
            <div className="t3-stat-v t3-mono" style={{ fontSize: 13.5 }}>
              {drawdownPct.toFixed(2)}%
            </div>
          </div>
        </div>
      </div>

      {/* Live MT5 Open Positions */}
      <ListSection
        title={`Live MT5 positions (${positions.length})`}
        footer={positions.length > 0 ? 'Live 1s MT5 sync · Tap any position for SL/TP, thesis, or partial/full close.' : undefined}
      >
        {positions.length === 0 ? (
          <ListRow title="No open MT5 positions" description="All flat on MT5 · Monitoring live signals" />
        ) : (
          positions.map((pos, idx) => {
            const pnl = Number(pos.unrealized_pnl ?? pos.unrealized_pnl_usd ?? pos.profit ?? 0);
            const qty = pos.quantity ?? pos.volume_lots ?? pos.lots ?? '—';
            const rMult = pos.r_multiple != null ? Number(pos.r_multiple) : null;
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
                title={`${pos.canonical_symbol || pos.broker_symbol || pos.symbol} · ${isBuy ? 'BUY' : 'SELL'} ${qty}`}
                description={`${pos.bot_id || 'MT5'} · ${fmtPrice(pos.entry_price)} → ${fmtPrice(pos.current_price)}${rMult != null ? ` · ${rMult >= 0 ? '+' : ''}${rMult.toFixed(2)}R` : ''}`}
                trailing={
                  <div style={{ textAlign: 'right' }}>
                    <div
                      className="t3-mono"
                      style={{
                        fontSize: 14.5,
                        fontWeight: 600,
                        color: pnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                      }}
                    >
                      {fmtSignedUsd(pnl)}
                    </div>
                    {pos.confidence_grade && (
                      <div style={{ fontSize: 11, color: 'var(--color-foreground-muted)' }}>
                        Grade {pos.confidence_grade}
                      </div>
                    )}
                  </div>
                }
                chevron
                onClick={() => setSelectedPos(pos)}
              />
            );
          })
        )}
      </ListSection>

      {/* Execution & Fleet Heartbeat Summary */}
      <ListSection title="Execution & fleet">
        <ListRow
          icon={<Activity size={17} />}
          title="Live MT5 execution"
          description={isRunning ? 'MT5 desk active · Algo trading enabled' : 'Paused — no new entries'}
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
          icon={<ConnectionStatusDot state={mt5LiveCount > 0 ? 'connected' : 'offline'} />}
          title="Live MT5 EAs & Bots Lab"
          description={`${mt5LiveCount}/${mt5Bots.length} MT5 EAs live · ${labRunning}/${labBots.length} lab bots (${fmtSignedUsd(labTotalPnl)})`}
          onClick={onOpenBots}
          chevron
        />
      </ListSection>

      {/* Isolated Paper Bots Lab Open Positions */}
      {labOpenPositions.length > 0 && (
        <ListSection
          title={`Paper lab positions (${labOpenPositions.length})`}
          footer="Isolated paper wallets — live MT5 account is completely untouched."
        >
          {labOpenPositions.slice(0, 8).map((p, idx) => {
            const upnl = Number(p.unrealized_pnl_usd ?? 0);
            const pct = Number(p.unrealized_pnl_pct ?? 0);
            return (
              <ListRow
                key={p.position_id || idx}
                icon={<FlaskConical size={15} color="var(--color-primary-text)" />}
                title={p.symbol || 'Paper position'}
                description={`${p._bot_id} · ${p.side || 'LONG'} · $${Number(p.notional_usd || 0).toFixed(0)}`}
                trailing={
                  <div style={{ textAlign: 'right' }}>
                    <div
                      className="t3-mono"
                      style={{
                        fontSize: 13.5,
                        fontWeight: 600,
                        color: upnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                      }}
                    >
                      {fmtSignedUsd(upnl)}
                    </div>
                    <div className="t3-mono" style={{ fontSize: 11, color: 'var(--color-foreground-muted)' }}>
                      {pct >= 0 ? '+' : ''}
                      {pct.toFixed(1)}%
                    </div>
                  </div>
                }
                onClick={onOpenBots}
                chevron
              />
            );
          })}
        </ListSection>
      )}

      {/* Performance Summary (Observatory KPIs) */}
      {kpis && (
        <ListSection title={`Desk performance (${kpis.total_trades ?? 0} closed)`}>
          <ListRow
            icon={<TrendingUp size={16} />}
            title={`Net P&L ${fmtSignedUsd(kpis.net_pnl)} (${Number(kpis.return_pct || 0).toFixed(2)}%)`}
            description={`Win rate ${Number(kpis.win_rate || 0).toFixed(1)}% · PF ${Number(kpis.profit_factor || 0).toFixed(2)} · Sharpe ${Number(kpis.sharpe_ratio || 0).toFixed(2)}`}
            detail={`${kpis.wins ?? 0}W / ${kpis.losses ?? 0}L`}
          />
        </ListSection>
      )}

      {/* Recent Closed Trades */}
      {closedTrades.length > 0 && (
        <ListSection title="Recent closed trades">
          {closedTrades.slice(0, 6).map((tr, idx) => {
            const net = Number(tr.net_pnl ?? tr.gross_pnl ?? 0);
            const isWin = net >= 0;
            return (
              <ListRow
                key={tr.trade_id || tr.position_id || idx}
                icon={
                  <CheckCircle2
                    size={16}
                    color={isWin ? 'var(--color-connected)' : 'var(--color-danger-foreground)'}
                  />
                }
                title={`${tr.canonical_symbol || tr.symbol} · ${tr.direction} ${tr.quantity ?? ''}`}
                description={`${tr.bot_id} · ${fmtAge(tr.close_time, nowMs)} · ${Number(tr.r_multiple ?? 0).toFixed(2)}R`}
                trailing={
                  <span
                    className="t3-mono"
                    style={{
                      fontSize: 14,
                      fontWeight: 600,
                      color: isWin ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                    }}
                  >
                    {fmtSignedUsd(net)}
                  </span>
                }
                chevron
                onClick={() => setSelectedClosed(tr)}
              />
            );
          })}
        </ListSection>
      )}

      {/* Upcoming Macro News Calendar */}
      {upcomingNews.length > 0 && (
        <ListSection title="Upcoming economic calendar">
          {upcomingNews.map((ev, idx) => (
            <ListRow
              key={ev.event_id || idx}
              icon={<Calendar size={15} color="var(--color-foreground-muted)" />}
              title={`${ev.currency} · ${ev.title}`}
              description={`Forecast ${ev.forecast || '—'} · Prev ${ev.previous || '—'}`}
              trailing={
                <span
                  className={`t3-pill t3-mono ${
                    ev.impact === 'HIGH' ? 't3-pill-neg' : ev.impact === 'MEDIUM' ? 't3-pill-warn' : 't3-pill-neutral'
                  }`}
                >
                  {ev.minutes_until != null ? `${Math.round(ev.minutes_until)}m` : ev.impact}
                </span>
              }
            />
          ))}
        </ListSection>
      )}

      {/* Alerts & Scanner Activity */}
      {(alerts.length > 0 || scannerFeed.length > 0) && (
        <ListSection title="Alerts & desk activity">
          {alerts.map((a, idx) => (
            <ListRow
              key={a.alert_id || `alert-${idx}`}
              icon={
                <AlertTriangle
                  size={15}
                  color={a.severity === 'CRITICAL' ? 'var(--color-danger-foreground)' : 'var(--color-warning-foreground)'}
                />
              }
              title={a.code || a.title || 'Alert'}
              description={a.message || a.detail || ''}
            />
          ))}
          {scannerFeed.slice(0, 4).map((s, idx) => (
            <ListRow
              key={s.event_id || `scan-${idx}`}
              title={`${s.canonical_symbol} · ${s.action} (${s.reason_code})`}
              description={`${s.bot_id} · ${s.detail || ''} · ${fmtAge(s.timestamp, nowMs)}`}
            />
          ))}
        </ListSection>
      )}

      {/* Live Position Action & Detail Sheet */}
      <Sheet
        open={!!selectedPos}
        onClose={() => setSelectedPos(null)}
        title={selectedPos ? `${selectedPos.canonical_symbol || selectedPos.symbol} Position` : ''}
      >
        {selectedPos && (
          <>
            <ListSection title="Live trade telemetry">
              <ListRow title="Bot / EA" detail={String(selectedPos.bot_id || 'MT5')} />
              <ListRow title="Direction" detail={String(selectedPos.direction || selectedPos.side || '—').toUpperCase()} />
              <ListRow title="Volume" detail={`${selectedPos.quantity ?? selectedPos.volume_lots ?? '—'} lots`} />
              <ListRow title="Entry price" detail={fmtPrice(selectedPos.entry_price)} />
              <ListRow title="Current price" detail={fmtPrice(selectedPos.current_price)} />
              <ListRow title="Stop loss" detail={fmtPrice(selectedPos.stop_loss)} />
              <ListRow title="Take profit" detail={fmtPrice(selectedPos.take_profit)} />
              <ListRow
                title="Unrealized P&L"
                detail={fmtSignedUsd(selectedPos.unrealized_pnl ?? selectedPos.unrealized_pnl_usd ?? selectedPos.profit)}
              />
              <ListRow
                title="R-Multiple / Progress"
                detail={`${Number(selectedPos.r_multiple ?? 0).toFixed(2)}R (${Number(selectedPos.progress_pct ?? 0).toFixed(1)}%)`}
              />
              <ListRow
                title="Risk"
                detail={`${Number(selectedPos.risk_pct ?? 0).toFixed(2)}% ($${Number(selectedPos.risk_usd ?? 0).toFixed(0)})`}
              />
              <ListRow title="Opened" detail={fmtAge(selectedPos.open_time, nowMs)} />
            </ListSection>

            {selectedPos.entry_reason && (
              <ListSection title="Entry thesis">
                <div style={{ padding: '12px 16px', fontSize: 13.5, color: 'var(--color-foreground-secondary)', lineHeight: 1.5 }}>
                  {selectedPos.entry_reason}
                </div>
              </ListSection>
            )}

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

      {/* Closed Trade Detail Sheet */}
      <Sheet
        open={!!selectedClosed}
        onClose={() => setSelectedClosed(null)}
        title={selectedClosed ? `${selectedClosed.canonical_symbol} (${selectedClosed.outcome || 'CLOSED'})` : ''}
      >
        {selectedClosed && (
          <>
            <ListSection title="Execution summary">
              <ListRow title="Bot" detail={String(selectedClosed.bot_id || '—')} />
              <ListRow title="Side & size" detail={`${selectedClosed.direction} · ${selectedClosed.quantity} lots`} />
              <ListRow title="Entry → Exit" detail={`${fmtPrice(selectedClosed.entry_price)} → ${fmtPrice(selectedClosed.exit_price)}`} />
              <ListRow title="Net P&L" detail={fmtSignedUsd(selectedClosed.net_pnl)} />
              <ListRow title="R-Multiple" detail={`${Number(selectedClosed.r_multiple ?? 0).toFixed(2)}R`} />
              <ListRow title="Fees / Swap" detail={fmtSignedUsd((selectedClosed.commission || 0) + (selectedClosed.swap || 0))} />
              <ListRow title="Closed" detail={fmtAge(selectedClosed.close_time, nowMs)} />
            </ListSection>
            {selectedClosed.entry_reason && (
              <ListSection title="Entry thesis">
                <div style={{ padding: '12px 16px', fontSize: 13.5, color: 'var(--color-foreground-secondary)', lineHeight: 1.5 }}>
                  {selectedClosed.entry_reason}
                </div>
              </ListSection>
            )}
          </>
        )}
      </Sheet>
    </>
  );
}
