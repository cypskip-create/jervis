import React, { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Calendar,
  CalendarDays,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FlaskConical,
  OctagonAlert,
  PlusCircle,
  Radio,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  TrendingUp,
} from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { CandleChart } from '../components/CandleChart';
import { HomeStockPortfolioCard } from '../components/KenyaPortfolioPanel';
import { Button, ConnectionStatusDot, ListRow, ListSection, Sheet, Skeleton, SlideToConfirm, Sparkline, ToggleSwitch } from '../components/ui/T3Primitives';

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
  onOpenQuickOrder,
  onOpenCopilotPrompt,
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
  onOpenQuickOrder: (symbol?: string) => void;
  onOpenCopilotPrompt: (prompt: string) => void;
}) {
  const [selectedPos, setSelectedPos] = useState<any>(null);
  const [posBars, setPosBars] = useState<any[]>([]);
  const [posBarsLoading, setPosBarsLoading] = useState(false);
  const [selectedLabPos, setSelectedLabPos] = useState<any>(null);
  const [selectedClosed, setSelectedClosed] = useState<any>(null);
  const [selectedNewsEv, setSelectedNewsEv] = useState<any>(null);
  const [flattenOpen, setFlattenOpen] = useState(false);
  const [flattenPhrase, setFlattenPhrase] = useState('');
  const [calOpen, setCalOpen] = useState(false);
  const [calYm, setCalYm] = useState(() => {
    const now = new Date();
    return { year: now.getFullYear(), month: now.getMonth() + 1 };
  });
  const [calData, setCalData] = useState<any>(null);
  const [calLoading, setCalLoading] = useState(false);
  const [calDay, setCalDay] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    if (!selectedPos) {
      setPosBars([]);
      return;
    }
    const sym = String(selectedPos.canonical_symbol || selectedPos.broker_symbol || selectedPos.symbol || '').toUpperCase();
    if (!sym) return;
    let cancelled = false;
    setPosBarsLoading(true);
    api
      .getHistoricalBars(sym, 'H1', 60)
      .then((res) => {
        if (!cancelled) setPosBars(Array.isArray(res?.bars) ? res.bars : []);
      })
      .catch(() => {
        if (!cancelled) setPosBars([]);
      })
      .finally(() => {
        if (!cancelled) setPosBarsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [api, selectedPos]);

  useEffect(() => {
    if (!calOpen) return;
    let cancelled = false;
    setCalLoading(true);
    setCalDay(null);
    api
      .getObservatoryCalendar('all', calYm.year, calYm.month)
      .then((res) => {
        if (!cancelled) setCalData(res?.calendar || res || null);
      })
      .catch(() => {
        if (!cancelled) setCalData(null);
      })
      .finally(() => {
        if (!cancelled) setCalLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [api, calOpen, calYm.year, calYm.month]);

  useEffect(() => {
    const t = window.setInterval(() => setNowMs(Date.now()), 5000);
    return () => window.clearInterval(t);
  }, []);

  const account = state?.account || {};
  const sysMode = String(state?.system?.mode || 'RUNNING').toUpperCase();
  const isRunning = sysMode === 'RUNNING';

  const positions: any[] = Array.isArray(state?.positions)
    ? state.positions
    : Array.isArray(state?.open_positions)
      ? state.open_positions
      : [];

  const fleet: any[] = Array.isArray(state?.fleet) ? state.fleet : [];
  const mt5Bots = fleet.filter((b) => b?.venue === 'mt5_primary' || !!b?.heartbeat);
  const mt5LiveCount = mt5Bots.filter((b) => isHeartbeatLive(b.heartbeat, nowMs)).length;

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

  const equity = Number(account.equity ?? account.balance ?? 0);
  const balance = Number(account.balance ?? equity);
  const floatPnl = Number(account.floating_pnl ?? account.floating_pnl_usd ?? 0);
  const dayPnl = Number(account.daily_total_pnl ?? account.daily_pnl_usd ?? floatPnl);
  const dailyRealized = Number(account.daily_realized_pnl ?? 0);
  const marginUsed = Number(account.margin_used ?? 0);
  const drawdownPct = Number(account.drawdown_pct ?? 0);
  const openRiskPct = Number(state?.health?.exposure?.total_open_risk_pct ?? 0);
  const openRiskUsd = Number(state?.health?.exposure?.total_open_risk_usd ?? 0);
  const exposures: any[] = Array.isArray(state?.health?.exposure?.currencies) ? state.health.exposure.currencies : [];

  // Live equity history curve (from `/api/state` equity_history!)
  const eqCurve: number[] = (Array.isArray(state?.equity_history) ? state.equity_history : [])
    .map((pt: any) => Number(pt?.equity ?? pt?.balance ?? 0))
    .filter((v: number) => v > 0);
  if (equity > 0 && eqCurve.length > 0 && eqCurve[eqCurve.length - 1] !== equity) {
    eqCurve.push(equity);
  }

  const kpis = analytics?.kpis || null;
  const alerts: any[] = (state?.alerts || []).slice(0, 6);
  const upcomingNews: any[] = (state?.ops?.news?.upcoming_events || []).slice(0, 5);
  const scannerFeed: any[] = (state?.scanner_feed || []).slice(0, 5);
  const regime = state?.intelligence?.portfolio_regime?.regime || state?.intelligence?.portfolio_regime?.state || '';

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
            {account.account_login ? ` · #${account.account_login}` : ''}
          </div>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 3 }}>
          <span className={`t3-pill ${isRunning ? 't3-pill-pos' : 't3-pill-warn'}`}>
            {isRunning ? 'Running' : sysMode}
          </span>
          <span
            className="t3-mono"
            style={{
              fontSize: 10.5,
              color: streamLive ? 'var(--color-connected)' : 'var(--color-foreground-muted)',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            <Radio size={10} />
            {streamLive ? 'LIVE' : 'SYNC'} · {fmtAge(lastSyncedAt || state?.timestamp, nowMs)}
          </span>
        </div>
      </div>

      {wallStatus?.kill_file_present && (
        <div className="t3-notice t3-notice-danger">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <ShieldAlert size={16} />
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

      {/* Editorial Portfolio Hero Card + Smooth Equity Curve */}
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10 }}>
          <div>
            <div className="t3-hero-label">
              Portfolio Equity · {account.account_mode || (account.is_demo ? 'DEMO' : 'MT5')}
              {regime ? ` · ${regime}` : ''}
            </div>
            <div className="t3-hero-value t3-mono" style={{ fontSize: 'calc(28px * var(--text-scale))', marginTop: 2 }}>
              {fmtUsd(equity)}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 4 }} className="t3-mono">
              <span
                style={{
                  fontSize: 12.5,
                  fontWeight: 600,
                  color: dayPnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                }}
              >
                {fmtSignedUsd(dayPnl)}
                {balance > 0 ? ` (${dayPnl >= 0 ? '+' : ''}${((dayPnl / balance) * 100).toFixed(2)}%)` : ''}
              </span>
              <span style={{ fontSize: 11, color: 'var(--color-foreground-muted)' }}>today</span>
            </div>
          </div>
          {account.connected !== undefined && (
            <span className={`t3-pill ${account.connected ? 't3-pill-pos' : 't3-pill-neg'}`}>
              {account.connected ? 'MT5 Live' : 'MT5 Off'}
            </span>
          )}
        </div>

        {eqCurve.length > 2 && (
          <div style={{ width: '100%', padding: '2px 0' }}>
            <Sparkline values={eqCurve.slice(-48)} positive={dayPnl >= 0} width={320} height={42} />
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 6, paddingTop: 9, borderTop: '0.5px solid var(--color-separator)' }}>
          <div>
            <div className="t3-stat-k">Floating</div>
            <div
              className="t3-stat-v t3-mono"
              style={{ fontSize: 12, color: floatPnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}
            >
              {fmtSignedUsd(floatPnl)}
            </div>
          </div>
          <div>
            <div className="t3-stat-k">Realized</div>
            <div className="t3-stat-v t3-mono" style={{ fontSize: 12 }}>
              {fmtSignedUsd(dailyRealized)}
            </div>
          </div>
          <div>
            <div className="t3-stat-k">Open Risk</div>
            <div className="t3-stat-v t3-mono" style={{ fontSize: 12 }}>
              {openRiskPct.toFixed(2)}%
            </div>
          </div>
          <div>
            <div className="t3-stat-k">Drawdown</div>
            <div className="t3-stat-v t3-mono" style={{ fontSize: 12 }}>
              {drawdownPct.toFixed(2)}%
            </div>
          </div>
        </div>
      </div>

      {/* Compact Kenyan Stocks Portfolio Performance Card (Exact Twin of Forex Equity Card) */}
      <HomeStockPortfolioCard api={api} onToast={onToast} />

      {/* Restrained Quick Desk Actions */}
      <div className="t3-action-grid">
        <button
          type="button"
          className="t3-action-tile t3-action-tile-primary"
          onClick={() => onOpenQuickOrder('EURUSD')}
        >
          <PlusCircle size={16} strokeWidth={2} />
          <span>Trade</span>
        </button>
        <button
          type="button"
          className="t3-action-tile"
          onClick={() => onOpenCopilotPrompt('Give me a concise portfolio risk and open trades briefing')}
        >
          <Sparkles size={15} strokeWidth={1.9} />
          <span>Ask Jervis</span>
        </button>
        <button
          type="button"
          className="t3-action-tile"
          onClick={() => {
            onRefresh();
            onToast('Syncing MT5 & bots…');
          }}
        >
          <RefreshCw size={15} strokeWidth={1.9} />
          <span>Sync</span>
        </button>
        <button
          type="button"
          className="t3-action-tile t3-action-tile-danger"
          onClick={() => setFlattenOpen(true)}
        >
          <OctagonAlert size={15} strokeWidth={1.9} />
          <span>Flatten</span>
        </button>
      </div>

      {/* Live Currency & Factor Exposure Strip */}
      {exposures.length > 0 && (
        <div className="t3-chips">
          {exposures.map((ex: any, i: number) => {
            const isLong = String(ex.bias || '').toUpperCase() === 'LONG';
            return (
              <span
                key={ex.factor || i}
                className={`t3-pill t3-mono ${isLong ? 't3-pill-pos' : 't3-pill-neg'}`}
                style={{ padding: '4px 9px' }}
              >
                {ex.factor} {ex.bias} {Math.abs(Number(ex.net_risk_pct ?? 0)).toFixed(2)}%
              </span>
            );
          })}
        </div>
      )}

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
                    <ArrowUpRight size={15} color="var(--color-connected)" />
                  ) : (
                    <ArrowDownRight size={15} color="var(--color-danger-foreground)" />
                  )
                }
                title={`${pos.canonical_symbol || pos.broker_symbol || pos.symbol} · ${isBuy ? 'BUY' : 'SELL'} ${qty}`}
                description={`${pos.bot_id || 'MT5'} · ${fmtPrice(pos.entry_price)} → ${fmtPrice(pos.current_price)}${rMult != null ? ` · ${rMult >= 0 ? '+' : ''}${rMult.toFixed(2)}R` : ''}`}
                trailing={
                  <div style={{ textAlign: 'right' }}>
                    <div
                      className="t3-mono"
                      style={{
                        fontSize: 13,
                        fontWeight: 600,
                        color: pnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                      }}
                    >
                      {fmtSignedUsd(pnl)}
                    </div>
                    {pos.confidence_grade && (
                      <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>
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
          icon={<Activity size={15} />}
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

      {/* Isolated Paper Bots Lab Open Positions (Now Tappable!) */}
      {labOpenPositions.length > 0 && (
        <ListSection
          title={`Paper lab positions (${labOpenPositions.length})`}
          footer="Tap any position for entry, TP/SL & strategy details. Live MT5 account stays untouched."
        >
          {labOpenPositions.slice(0, 8).map((p, idx) => {
            const upnl = Number(p.unrealized_pnl_usd ?? 0);
            const pct = Number(p.unrealized_pnl_pct ?? 0);
            return (
              <ListRow
                key={p.position_id || idx}
                icon={<FlaskConical size={14} color="var(--color-primary-text)" />}
                title={p.symbol || 'Paper position'}
                description={`${p._bot_id} · ${p.side || 'LONG'} · $${Number(p.notional_usd || 0).toFixed(0)}`}
                trailing={
                  <div style={{ textAlign: 'right' }}>
                    <div
                      className="t3-mono"
                      style={{
                        fontSize: 12.5,
                        fontWeight: 600,
                        color: upnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                      }}
                    >
                      {fmtSignedUsd(upnl)}
                    </div>
                    <div className="t3-mono" style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>
                      {pct >= 0 ? '+' : ''}
                      {pct.toFixed(1)}%
                    </div>
                  </div>
                }
                onClick={() => setSelectedLabPos(p)}
                chevron
              />
            );
          })}
        </ListSection>
      )}

      {/* Performance Summary + P&L Calendar Heatmap */}
      <ListSection title={kpis ? `Desk performance (${kpis.total_trades ?? 0} closed)` : 'Desk journal'}>
        {kpis && (
          <ListRow
            icon={<TrendingUp size={15} />}
            title={`Net P&L ${fmtSignedUsd(kpis.net_pnl)} (${Number(kpis.return_pct || 0).toFixed(2)}%)`}
            description={`Win ${Number(kpis.win_rate || 0).toFixed(1)}% · PF ${Number(kpis.profit_factor || 0).toFixed(2)} · Sharpe ${Number(kpis.sharpe_ratio || 0).toFixed(2)}`}
            detail={`${kpis.wins ?? 0}W / ${kpis.losses ?? 0}L`}
          />
        )}
        <ListRow
          icon={<CalendarDays size={15} />}
          title="Monthly P&L Calendar"
          description="Daily profit heatmap, win rate & R-multiple breakdown"
          chevron
          onClick={() => setCalOpen(true)}
        />
      </ListSection>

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
                    size={15}
                    color={isWin ? 'var(--color-connected)' : 'var(--color-danger-foreground)'}
                  />
                }
                title={`${tr.canonical_symbol || tr.symbol} · ${tr.direction} ${tr.quantity ?? ''}`}
                description={`${tr.bot_id} · ${fmtAge(tr.close_time, nowMs)} · ${Number(tr.r_multiple ?? 0).toFixed(2)}R`}
                trailing={
                  <span
                    className="t3-mono"
                    style={{
                      fontSize: 13,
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

      {/* Upcoming Macro News Calendar (Tappable!) */}
      {upcomingNews.length > 0 && (
        <ListSection title="Upcoming economic calendar">
          {upcomingNews.map((ev, idx) => (
            <ListRow
              key={ev.event_id || idx}
              icon={<Calendar size={14} color="var(--color-foreground-muted)" />}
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
              chevron
              onClick={() => setSelectedNewsEv(ev)}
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
                  size={14}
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

      {/* Live MT5 Position Action Sheet (with Live Interactive Entry / SL / TP Chart!) */}
      <Sheet
        open={!!selectedPos}
        onClose={() => setSelectedPos(null)}
        title={selectedPos ? `${selectedPos.canonical_symbol || selectedPos.symbol} Position` : ''}
      >
        {selectedPos && (
          <>
            <div className="t3-hero-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
                <div>
                  <div className="t3-hero-label">
                    {String(selectedPos.direction || selectedPos.side || '').toUpperCase()} {selectedPos.quantity ?? selectedPos.volume_lots ?? ''} lots · {selectedPos.bot_id || 'MT5'}
                  </div>
                  <div
                    className="t3-hero-value t3-mono"
                    style={{
                      color:
                        Number(selectedPos.unrealized_pnl ?? selectedPos.unrealized_pnl_usd ?? selectedPos.profit ?? 0) >= 0
                          ? 'var(--color-connected)'
                          : 'var(--color-danger-foreground)',
                    }}
                  >
                    {fmtSignedUsd(selectedPos.unrealized_pnl ?? selectedPos.unrealized_pnl_usd ?? selectedPos.profit)}
                  </div>
                </div>
                <span className="t3-pill t3-pill-neutral t3-mono">
                  {Number(selectedPos.r_multiple ?? 0) >= 0 ? '+' : ''}
                  {Number(selectedPos.r_multiple ?? 0).toFixed(2)}R
                </span>
              </div>
              {posBarsLoading ? (
                <Skeleton height={184} radius={10} />
              ) : (
                <CandleChart
                  bars={posBars}
                  mode="candles"
                  height={188}
                  digits={Number(selectedPos.entry_price) >= 100 ? 2 : 4}
                  entryPrice={Number(selectedPos.entry_price) || null}
                  stopLoss={Number(selectedPos.stop_loss) || null}
                  takeProfit={Number(selectedPos.take_profit) || null}
                />
              )}
            </div>

            <ListSection title="Live trade telemetry">
              <ListRow title="Entry → Current" detail={`${fmtPrice(selectedPos.entry_price)} → ${fmtPrice(selectedPos.current_price)}`} />
              <ListRow title="Stop loss" detail={fmtPrice(selectedPos.stop_loss)} />
              <ListRow title="Take profit" detail={fmtPrice(selectedPos.take_profit)} />
              <ListRow
                title="Risk"
                detail={`${Number(selectedPos.risk_pct ?? 0).toFixed(2)}% ($${Number(selectedPos.risk_usd ?? 0).toFixed(0)})`}
              />
              <ListRow title="Opened" detail={fmtAge(selectedPos.open_time, nowMs)} />
            </ListSection>

            {selectedPos.entry_reason && (
              <ListSection title="Entry thesis">
                <div style={{ padding: '10px 14px', fontSize: 12.5, color: 'var(--color-foreground-secondary)', lineHeight: 1.48 }}>
                  {selectedPos.entry_reason}
                </div>
              </ListSection>
            )}

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <Button
                tone="secondary"
                fullWidth
                disabled={busy}
                onClick={() => handleClosePosition(String(selectedPos.position_id || selectedPos.ticket), 50)}
              >
                Close 50% Partial
              </Button>
              <SlideToConfirm
                tone="danger"
                disabled={busy}
                label="Slide to Close 100%"
                confirmLabel="Closing position…"
                onConfirm={() => handleClosePosition(String(selectedPos.position_id || selectedPos.ticket), 100)}
              />
            </div>
          </>
        )}
      </Sheet>

      {/* Isolated Paper Position Detail Sheet */}
      <Sheet
        open={!!selectedLabPos}
        onClose={() => setSelectedLabPos(null)}
        title={selectedLabPos?._bot_id || 'Paper Position'}
      >
        {selectedLabPos && (
          <>
            <ListSection title="Isolated paper contract">
              <div style={{ padding: '10px 13px', fontSize: 13.5, fontWeight: 600, lineHeight: 1.38 }}>
                {selectedLabPos.symbol}
              </div>
              <ListRow title="Side" detail={String(selectedLabPos.side || 'LONG')} />
              <ListRow title="Notional" detail={`$${Number(selectedLabPos.notional_usd || 0).toFixed(2)}`} />
              <ListRow title="Entry → Current" detail={`${selectedLabPos.entry_price} → ${selectedLabPos.current_price}`} />
              <ListRow title="Stop Loss" detail={String(selectedLabPos.stop_loss ?? '—')} />
              <ListRow title="TP1 / TP2" detail={`${selectedLabPos.take_profit_1 ?? '—'} / ${selectedLabPos.take_profit_2 ?? '—'}`} />
              <ListRow
                title="Unrealized P&L"
                detail={`${fmtSignedUsd(selectedLabPos.unrealized_pnl_usd)} (${Number(selectedLabPos.unrealized_pnl_pct ?? 0).toFixed(1)}%)`}
              />
              <ListRow title="Opened" detail={fmtAge(selectedLabPos.opened_at, nowMs)} />
            </ListSection>
            <Button
              tone="secondary"
              fullWidth
              onClick={() => {
                setSelectedLabPos(null);
                onOpenBots();
              }}
            >
              Manage Bot in Bots Lab
            </Button>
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
                <div style={{ padding: '10px 13px', fontSize: 12.5, color: 'var(--color-foreground-secondary)', lineHeight: 1.48 }}>
                  {selectedClosed.entry_reason}
                </div>
              </ListSection>
            )}
          </>
        )}
      </Sheet>

      {/* Economic Event Detail Sheet */}
      <Sheet
        open={!!selectedNewsEv}
        onClose={() => setSelectedNewsEv(null)}
        title={selectedNewsEv ? `${selectedNewsEv.currency} Macro Event` : ''}
      >
        {selectedNewsEv && (
          <>
            <ListSection title="Release details">
              <div style={{ padding: '10px 13px', fontSize: 13.5, fontWeight: 600 }}>{selectedNewsEv.title}</div>
              <ListRow title="Impact" detail={String(selectedNewsEv.impact || '—')} />
              <ListRow title="Time until" detail={selectedNewsEv.minutes_until != null ? `${Math.round(selectedNewsEv.minutes_until)} min` : '—'} />
              <ListRow title="Scheduled UTC" detail={String(selectedNewsEv.scheduled_utc || '—').replace('T', ' ').replace('Z', ' UTC')} />
              <ListRow title="Forecast" detail={String(selectedNewsEv.forecast || '—')} />
              <ListRow title="Previous" detail={String(selectedNewsEv.previous || '—')} />
            </ListSection>
            <Button
              tone="primary"
              fullWidth
              onClick={() => {
                const ev = selectedNewsEv;
                setSelectedNewsEv(null);
                onOpenCopilotPrompt(`How could ${ev.currency} ${ev.title} (forecast ${ev.forecast || 'N/A'}, previous ${ev.previous || 'N/A'}) impact my open positions?`);
              }}
            >
              Ask Jervis Impact Analysis
            </Button>
          </>
        )}
      </Sheet>

      {/* Monthly P&L Calendar Heatmap Sheet */}
      <Sheet open={calOpen} onClose={() => setCalOpen(false)} title="Monthly P&L Calendar">
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '0 2px' }}>
          <button
            type="button"
            className="t3-icon-circle"
            aria-label="Previous month"
            onClick={() =>
              setCalYm((prev) => (prev.month === 1 ? { year: prev.year - 1, month: 12 } : { year: prev.year, month: prev.month - 1 }))
            }
          >
            <ChevronLeft size={15} />
          </button>
          <div style={{ textAlign: 'center' }}>
            <div style={{ fontSize: 14, fontWeight: 700 }}>
              {new Date(calYm.year, calYm.month - 1, 1).toLocaleString('en-US', { month: 'long', year: 'numeric' })}
            </div>
            {calData && (
              <div
                className="t3-mono"
                style={{
                  fontSize: 11.5,
                  color: Number(calData.month_net_pnl ?? 0) >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                }}
              >
                {fmtSignedUsd(calData.month_net_pnl ?? 0)} · {calData.month_trades ?? 0} trades
              </div>
            )}
          </div>
          <button
            type="button"
            className="t3-icon-circle"
            aria-label="Next month"
            onClick={() =>
              setCalYm((prev) => (prev.month === 12 ? { year: prev.year + 1, month: 1 } : { year: prev.year, month: prev.month + 1 }))
            }
          >
            <ChevronRight size={15} />
          </button>
        </div>

        {calLoading ? (
          <Skeleton height={220} radius={14} />
        ) : (
          <div className="t3-section-card">
            <div className="t3-cal-grid">
              {['M', 'T', 'W', 'T', 'F', 'S', 'S'].map((d, i) => (
                <div key={i} className="t3-cal-dow">
                  {d}
                </div>
              ))}
              {(calData?.weeks || []).flatMap((w: any) => w.days || []).map((cell: any, idx: number) => {
                const pnl = Number(cell.net_pnl ?? 0);
                const hasTrades = Number(cell.trades ?? 0) > 0;
                const cls = !cell.in_month
                  ? ''
                  : hasTrades
                    ? pnl >= 0
                      ? 't3-cal-pos'
                      : 't3-cal-neg'
                    : '';
                return (
                  <button
                    key={cell.date || idx}
                    type="button"
                    className={`t3-cal-cell ${cls}`}
                    style={{
                      opacity: cell.in_month ? 1 : 0.25,
                      borderColor: calDay?.date === cell.date ? 'var(--color-foreground)' : undefined,
                    }}
                    onClick={() => cell.in_month && setCalDay(cell)}
                  >
                    <span className="t3-cal-day t3-mono">{cell.day}</span>
                    {hasTrades && cell.in_month && (
                      <span
                        className="t3-cal-pnl t3-mono"
                        style={{ color: pnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}
                      >
                        {pnl >= 0 ? '+' : ''}
                        {Math.abs(pnl) >= 1000 ? `${(pnl / 1000).toFixed(1)}k` : Math.round(pnl)}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {calDay && (
          <ListSection title={`Session · ${calDay.date}`}>
            <ListRow title="Net P&L" detail={fmtSignedUsd(calDay.net_pnl)} />
            <ListRow title="Trades / Win Rate" detail={`${calDay.trades} · ${calDay.win_rate}%`} />
            <ListRow title="Total R" detail={`${Number(calDay.total_r ?? 0) >= 0 ? '+' : ''}${Number(calDay.total_r ?? 0).toFixed(2)}R`} />
          </ListSection>
        )}
      </Sheet>

      {/* Safe Emergency Flatten Confirmation Sheet */}
      <Sheet open={flattenOpen} onClose={() => { setFlattenOpen(false); setFlattenPhrase(''); }} title="Emergency Flatten All">
        <div className="t3-notice t3-notice-danger">
          Closes ALL open MT5 positions immediately and pauses new entries. Type FLATTEN below, then slide to execute.
        </div>
        <input
          className="t3-standalone-input t3-mono"
          placeholder="Type FLATTEN to unlock slider"
          value={flattenPhrase}
          onChange={(e) => setFlattenPhrase(e.target.value)}
        />
        <SlideToConfirm
          tone="danger"
          disabled={busy || flattenPhrase.trim().toUpperCase() !== 'FLATTEN'}
          label="Slide to Flatten All MT5"
          confirmLabel="Flattening…"
          onConfirm={async () => {
            setBusy(true);
            try {
              await api.emergencyFlatten('FLATTEN', 'Mobile Emergency Flatten');
              onToast('Emergency flatten executed');
              setFlattenOpen(false);
              setFlattenPhrase('');
              onRefresh();
            } catch (e: any) {
              onToast(e.message || 'Flatten failed');
            } finally {
              setBusy(false);
            }
          }}
        />
      </Sheet>
    </>
  );
}
