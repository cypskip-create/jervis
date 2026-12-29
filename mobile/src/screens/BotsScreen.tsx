import React, { useEffect, useState } from 'react';
import { Activity, Bot, Coins, Layers, Play, Radar, RotateCcw, Search, ShieldCheck, Square, Target, Waves } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { StructuredOutput } from '../components/StructuredOutput';
import { Button, ConnectionStatusDot, ListRow, ListSection, Sheet, ToggleSwitch } from '../components/ui/T3Primitives';

const MT5_RISK_OPTIONS = [0.25, 0.5, 0.75, 1.0];
const KRONOS_COINS = ['BTC', 'ETH', 'SOL', 'XRP', 'BNB'];

function fmtHeartbeatAge(ts?: string | null, nowMs = Date.now()): { label: string; alive: boolean } {
  if (!ts) return { label: 'No heartbeat', alive: false };
  const parsed = Date.parse(ts);
  if (Number.isNaN(parsed)) return { label: 'Unknown', alive: false };
  const sec = Math.max(0, Math.round((nowMs - parsed) / 1000));
  const alive = sec < 180;
  if (sec < 5) return { label: 'Live now', alive };
  if (sec < 60) return { label: `${sec}s ago`, alive };
  const min = Math.floor(sec / 60);
  if (min < 60) return { label: `${min}m ago`, alive };
  return { label: `${Math.floor(min / 60)}h ago`, alive: false };
}

function fmtSignedUsd(v: number): string {
  const abs = Math.abs(v).toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 });
  return v >= 0 ? `+${abs}` : `-${abs}`;
}

function cleanLabel(raw?: string): string {
  return (raw || '').replace(/Â·/g, '·').replace(/\s+/g, ' ').trim();
}

export function BotsScreen({
  api,
  state,
  labStatus,
  onRefresh,
  onToast,
}: {
  api: JervisApiClient;
  state: any;
  labStatus: any;
  onRefresh: () => void;
  onToast: (msg: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [selectedMt5Id, setSelectedMt5Id] = useState<string | null>(null);
  const [selectedBot, setSelectedBot] = useState<any>(null);
  const [botDetail, setBotDetail] = useState<any>(null);
  const [bybitLive, setBybitLive] = useState<any>(null);
  const [bybitTesting, setBybitTesting] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  // Inline lab settings editor (persisted to SQLite)
  const [pmStake, setPmStake] = useState('50');
  const [pmTp, setPmTp] = useState('35');
  const [pmSl, setPmSl] = useState('30');
  const [pmLagMs, setPmLagMs] = useState('100');
  const [mmMinLiq, setMmMinLiq] = useState('15000');
  const [mmStake, setMmStake] = useState('40');
  const [cmRiskPct, setCmRiskPct] = useState('1.0');
  const [cmKronosBrake, setCmKronosBrake] = useState(true);

  // Pro tool sheets
  const [toolSheet, setToolSheet] = useState<'poly' | 'split_trim' | 'tail_no' | 'kronos' | 'pine6' | 'autopsy' | 'meme' | 'pump' | null>(null);
  const [toolData, setToolData] = useState<any>(null);
  const [toolLoading, setToolLoading] = useState(false);
  const [walletInput, setWalletInput] = useState('');
  const [auditChain, setAuditChain] = useState('solana');
  const [auditAddr, setAuditAddr] = useState('');
  const [splitClip, setSplitClip] = useState('25');
  const [kronosCoin, setKronosCoin] = useState('BTC');
  const [pineTf, setPineTf] = useState<'M15' | 'H1' | 'H4' | 'D1'>('M15');

  useEffect(() => {
    const t = window.setInterval(() => setNowMs(Date.now()), 5000);
    return () => window.clearInterval(t);
  }, []);

  useEffect(() => {
    const pm = labStatus?.polymarket_config;
    if (pm) {
      if (pm.max_stake_per_trade_usd != null) setPmStake(String(pm.max_stake_per_trade_usd));
      if (pm.take_profit_pct != null) setPmTp(String(pm.take_profit_pct));
      if (pm.stop_loss_pct != null) setPmSl(String(pm.stop_loss_pct));
      if (pm.max_ws_lag_ms != null) setPmLagMs(String(pm.max_ws_lag_ms));
    }
    const mm = labStatus?.memecoin_config;
    if (mm) {
      if (mm.min_liquidity_usd != null) setMmMinLiq(String(mm.min_liquidity_usd));
      if (mm.stake_per_trade_usd != null) setMmStake(String(mm.stake_per_trade_usd));
    }
    const cm = labStatus?.crypto_majors_config;
    if (cm) {
      if (cm.risk_per_trade_pct != null) setCmRiskPct(String(cm.risk_per_trade_pct));
      if (cm.enable_kronos_vol_brake != null) setCmKronosBrake(Boolean(cm.enable_kronos_vol_brake));
    }
  }, [labStatus]);

  const rawFleet: any[] = Array.isArray(state?.fleet)
    ? state.fleet
    : Object.entries(state?.bots || {}).map(([id, b]: [string, any]) => ({ bot_id: id, ...b }));

  const mt5Bots = rawFleet.filter((b) => b?.venue === 'mt5_primary' || !!b?.heartbeat);
  const selectedMt5 = selectedMt5Id ? mt5Bots.find((b) => b.bot_id === selectedMt5Id) || null : null;
  const mt5LiveCount = mt5Bots.filter((b) => fmtHeartbeatAge(b?.heartbeat?.timestamp, nowMs).alive).length;
  const openPositions: any[] = Array.isArray(state?.positions) ? state.positions : [];
  const scannerFeed: any[] = Array.isArray(state?.scanner_feed) ? state.scanner_feed : [];

  const labBots: any[] = Array.isArray(labStatus?.bots) ? labStatus.bots : [];
  const runningCount = labBots.filter((b) => b.running).length;

  const openBotDetail = async (b: any) => {
    setSelectedBot(b);
    setBotDetail(null);
    setBybitLive(null);
    try {
      const detail = await api.getLabBot(b.bot_id);
      setBotDetail(detail);
      if (b.bot_id === 'crypto_majors_autobot' && labStatus?.bybit_demo?.enabled) {
        setBybitTesting(true);
        api.testBybitDemo()
          .then((res) => setBybitLive(res))
          .catch(() => null)
          .finally(() => setBybitTesting(false));
      }
    } catch {
      // ignore
    }
  };

  const loadKronosTool = async (coin: string) => {
    setKronosCoin(coin);
    setToolLoading(true);
    try {
      const [cone, opentape] = await Promise.all([
        api.getCryptoKronosCone(coin),
        api.getCryptoOpentape(coin),
      ]);
      setToolData({ coin, cone, opentape });
    } catch (e: any) {
      onToast(e.message || 'Kronos scan failed');
    } finally {
      setToolLoading(false);
    }
  };

  const openTool = async (
    tool: 'poly' | 'split_trim' | 'tail_no' | 'kronos' | 'pine6' | 'autopsy' | 'meme' | 'pump',
    coinOverride?: string
  ) => {
    setToolSheet(tool);
    setToolData(null);
    setToolLoading(true);
    try {
      if (tool === 'poly') setToolData(await api.getPolyLeaderboard(12));
      if (tool === 'split_trim') setToolData(await api.getPolySplitTrim(Number(splitClip) || 25));
      if (tool === 'tail_no') setToolData(await api.getPolyTailNo());
      if (tool === 'pine6') setToolData(await api.getCryptoPineScan(pineTf));
      if (tool === 'autopsy') setToolData(await api.getCoachAutopsy());
      if (tool === 'kronos') {
        const c = coinOverride || kronosCoin || 'BTC';
        setKronosCoin(c);
        const [cone, opentape] = await Promise.all([
          api.getCryptoKronosCone(c),
          api.getCryptoOpentape(c),
        ]);
        setToolData({ coin: c, cone, opentape });
      }
      if (tool === 'meme') setToolData(await api.scanMemecoins(10));
      if (tool === 'pump') setToolData(await api.capturePumpStream());
    } catch (e: any) {
      onToast(e.message || 'Scan failed');
    } finally {
      setToolLoading(false);
    }
  };

  const patchMt5 = async (botId: string, patch: Record<string, any>, label: string) => {
    setBusy(true);
    try {
      await api.patchMt5Bot(botId, patch);
      onToast(label);
      onRefresh();
    } catch (e: any) {
      onToast(e.message || 'Update failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="t3-page-head">
        <div>
          <h1 className="t3-page-title">Bots</h1>
          <div className="t3-page-sub">
            {mt5LiveCount}/{mt5Bots.length} MT5 EAs live · {runningCount}/{labBots.length} lab bots active
          </div>
        </div>
        <Button
          tone={runningCount > 0 ? 'secondary' : 'primary'}
          size="compact"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              if (runningCount > 0) {
                await api.stopAllLab();
                onToast('Stopped all isolated paper bots');
              } else {
                await api.startAllLab();
                onToast('Started all isolated paper bots');
              }
              onRefresh();
            } catch (e: any) {
              onToast(e.message);
            } finally {
              setBusy(false);
            }
          }}
        >
          {runningCount > 0 ? (
            <>
              <Square size={12} /> Stop lab
            </>
          ) : (
            <>
              <Play size={12} /> Start lab
            </>
          )}
        </Button>
      </div>

      {/* Live MT5 EAs — Safe Remote Control (Enable/Pause + Risk % + Symbol Toggles) */}
      <ListSection
        title="Live MT5 EAs"
        footer="Tap any EA to adjust risk %, toggle symbols, or inspect live heartbeat & scanner feed. EA code stays untouched."
      >
        {mt5Bots.length === 0 ? (
          <ListRow title="No MT5 bots connected" description="Waiting for MT5 heartbeat" />
        ) : (
          mt5Bots.map((b) => {
            const hb = b.heartbeat || null;
            const age = fmtHeartbeatAge(hb?.timestamp, nowMs);
            const openCnt = Number(b.open_positions_live ?? hb?.open_positions ?? 0);
            const ver = hb?.version ? `v${hb.version}` : '';
            const statusText = hb?.status || (b.enabled ? 'ENABLED' : 'PAUSED');
            const summaryLine = [
              age.alive ? `LIVE (${age.label})` : age.label,
              ver,
              `${openCnt} open`,
              `Risk ${b.effective_risk_pct ?? b.base_risk_pct ?? 0.5}%`,
            ]
              .filter(Boolean)
              .join(' · ');

            return (
              <ListRow
                key={b.bot_id}
                icon={<ConnectionStatusDot state={age.alive ? 'connected' : b.enabled ? 'connecting' : 'offline'} />}
                title={b.display_name || b.bot_id}
                description={hb?.last_message ? `${summaryLine} · ${hb.last_message}` : `${statusText} · ${summaryLine}`}
                onClick={() => setSelectedMt5Id(b.bot_id)}
                trailing={
                  <ToggleSwitch
                    checked={!!b.enabled}
                    disabled={busy}
                    label={`Toggle ${b.bot_id}`}
                    onChange={(next) =>
                      patchMt5(b.bot_id, { enabled: next }, `${b.display_name || b.bot_id} ${next ? 'enabled' : 'paused'}`)
                    }
                  />
                }
              />
            );
          })
        )}
      </ListSection>

      {/* Isolated Paper-First Bots Lab (Scannable Strategy Cards) */}
      <section className="t3-section">
        <div className="t3-section-head">
          <span className="t3-section-title">Isolated Bots Lab ({runningCount}/{labBots.length} active)</span>
        </div>
        <div className="t3-bot-grid">
          {labBots.map((b) => {
            const realized = Number(b.realized_pnl_usd ?? 0);
            const unrealized = Number(b.unrealized_pnl_usd ?? 0);
            const pnl = realized + unrealized;
            const eq = Number(b.equity_usd ?? 1000);
            const startEq = Number(b.starting_equity_usd ?? b.initial_equity_usd ?? 1000) || 1000;
            const retPct = ((eq - startEq) / startEq) * 100;
            const openCount =
              typeof b.open_positions_count === 'number'
                ? b.open_positions_count
                : Array.isArray(b.open_positions)
                  ? b.open_positions.length
                  : 0;
            const closedCount = Number(b.graduation?.trades ?? b.closed_trades_count ?? 0);
            const pf = Number(b.graduation?.profit_factor ?? 0);
            const winRate = Number(b.graduation?.win_rate_pct ?? 0);
            const title = cleanLabel(b.display_name || b.name || b.bot_id).split(' (')[0];
            const bybitOn = b.bot_id === 'crypto_majors_autobot' && Boolean(labStatus?.bybit_demo?.enabled);

            return (
              <button key={b.bot_id} type="button" className="t3-bot-card" onClick={() => openBotDetail(b)}>
                <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10 }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
                      <span
                        style={{
                          width: 7,
                          height: 7,
                          borderRadius: 99,
                          background: b.running ? 'var(--color-connected)' : 'var(--color-foreground-tertiary)',
                          flexShrink: 0,
                        }}
                      />
                      <span style={{ fontSize: 14, fontWeight: 600, color: 'var(--color-foreground)', letterSpacing: '-0.01em' }}>
                        {title}
                      </span>
                      {bybitOn && (
                        <span className="t3-pill t3-pill-pos" style={{ fontSize: 9.5 }}>
                          BYBIT DEMO
                        </span>
                      )}
                    </div>
                    <div style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)', marginTop: 2 }}>
                      {b.running ? `Running · ${b.cycle_count ?? 0} cycles` : 'Idle · Paper isolated'}
                    </div>
                  </div>
                  <div style={{ textAlign: 'right', flexShrink: 0 }}>
                    <div
                      className="t3-mono"
                      style={{
                        fontSize: 14,
                        fontWeight: 700,
                        color: pnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                      }}
                    >
                      {fmtSignedUsd(pnl)}
                    </div>
                    <div
                      className="t3-mono"
                      style={{
                        fontSize: 11,
                        color: retPct >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                      }}
                    >
                      {retPct >= 0 ? '+' : ''}
                      {retPct.toFixed(2)}%
                    </div>
                  </div>
                </div>

                <div className="t3-bot-metrics">
                  <div>
                    <div className="t3-stat-k">Equity</div>
                    <div className="t3-stat-v t3-mono" style={{ fontSize: 12 }}>
                      ${eq.toLocaleString('en-US', { maximumFractionDigits: 0 })}
                    </div>
                  </div>
                  <div>
                    <div className="t3-stat-k">Open / Closed</div>
                    <div className="t3-stat-v t3-mono" style={{ fontSize: 12 }}>
                      {openCount} / {closedCount}
                    </div>
                  </div>
                  <div>
                    <div className="t3-stat-k">Win Rate</div>
                    <div className="t3-stat-v t3-mono" style={{ fontSize: 12 }}>
                      {closedCount > 0 ? `${winRate.toFixed(0)}%` : '—'}
                    </div>
                  </div>
                  <div>
                    <div className="t3-stat-k">PF</div>
                    <div className="t3-stat-v t3-mono" style={{ fontSize: 12 }}>
                      {closedCount > 0 ? pf.toFixed(2) : '—'}
                    </div>
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Pro Scanners & Forensics */}
      <ListSection title="Scanners & forensics">
        <ListRow
          icon={<Radar size={15} />}
          title="Polymarket whale forensics"
          description="Classify top traders & 1-tap follow directional wallets"
          chevron
          onClick={() => openTool('poly')}
        />
        <ListRow
          icon={<Layers size={15} />}
          title="Polymarket 5m Split & Trim Maker"
          description="0%-fee passive maker quotes + 100ms WS lag kill-switch"
          chevron
          onClick={() => openTool('split_trim')}
        />
        <ListRow
          icon={<Target size={15} />}
          title="Polymarket Tail-No Harvester"
          description="94–99¢ weekly barrier NOs gated by Student-t touch math"
          chevron
          onClick={() => openTool('tail_no')}
        />
        <ListRow
          icon={<Activity size={15} />}
          title="Crypto Majors Kronos & OpenTape"
          description="100-path probabilistic cone, 6D k-NN analog & 6 spot rules"
          chevron
          onClick={() => openTool('kronos', 'BTC')}
        />
        <ListRow
          icon={<Target size={15} />}
          title="6-Pair Closed-Candle Desk (PineTS)"
          description="BTC/ETH/SOL/LINK/AVAX/SUI 5-factor JSON score (≥70 · T1 BE)"
          chevron
          onClick={() => openTool('pine6')}
        />
        <ListRow
          icon={<Bot size={15} />}
          title="Coach Nightly Trade Autopsy"
          description="Paper fill slippage vs 0.10% bar, daily lesson & 3-win skills"
          chevron
          onClick={() => openTool('autopsy')}
        />
        <ListRow
          icon={<Coins size={15} />}
          title="Memecoin radar & 12-pt auditor"
          description="Narrative AI, GoPlus anti-rug & Jupiter slippage"
          chevron
          onClick={() => openTool('meme')}
        />
        <ListRow
          icon={<Waves size={15} />}
          title="Pump.fun live stream"
          description="Fresh bonding-curve launches & migrations"
          chevron
          onClick={() => openTool('pump')}
        />
      </ListSection>

      {/* Live MT5 EA Deep Control & Telemetry Sheet */}
      <Sheet
        open={!!selectedMt5}
        onClose={() => setSelectedMt5Id(null)}
        title={selectedMt5?.display_name || selectedMt5?.bot_id || 'MT5 EA'}
      >
        {selectedMt5 && (() => {
          const hb = selectedMt5.heartbeat || {};
          const age = fmtHeartbeatAge(hb.timestamp, nowMs);
          const botPositions = openPositions.filter((p) => p.bot_id === selectedMt5.bot_id);
          const botScanner = scannerFeed.filter((s) => s.bot_id === selectedMt5.bot_id).slice(0, 5);
          const allSyms = Object.entries(selectedMt5.symbols || {});
          return (
            <>
              <ListSection title="Live heartbeat & status">
                <ListRow
                  title="Connection"
                  trailing={
                    <span className={`t3-pill ${age.alive ? 't3-pill-pos' : 't3-pill-warn'}`}>
                      {age.alive ? `LIVE · ${age.label}` : age.label}
                    </span>
                  }
                />
                <ListRow title="EA Status / Version" detail={`${hb.status || '—'} · v${hb.version || '—'}`} />
                <ListRow title="Broker / Algo" detail={`${hb.broker_connected ? 'Connected' : 'Off'} · ${hb.algo_trading_enabled ? 'Algo ON' : 'Algo OFF'}`} />
                <ListRow title="Config Sync" detail={`ACK v${hb.ack_config_version ?? '—'}${selectedMt5.config_synced ? ' ✓' : ''}`} />
                <ListRow title="Session UTC" detail={selectedMt5.session_window_utc || '24/5'} />
              </ListSection>

              {/* Safe Remote Risk % Control */}
              <ListSection title="Base risk per trade (two-way bridge)">
                <div style={{ padding: '10px 12px', display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {MT5_RISK_OPTIONS.map((r) => {
                    const active = Math.abs(Number(selectedMt5.base_risk_pct ?? 0.5) - r) < 0.01;
                    return (
                      <button
                        key={r}
                        type="button"
                        disabled={busy}
                        className="t3-chip t3-mono"
                        style={active ? { background: 'var(--color-primary)', color: '#fff', borderColor: 'transparent' } : undefined}
                        onClick={() => patchMt5(selectedMt5.bot_id, { base_risk_pct: r }, `${selectedMt5.bot_id} risk set to ${r}%`)}
                      >
                        {r}%
                      </button>
                    );
                  })}
                </div>
              </ListSection>

              {/* Safe Remote Symbol Toggles */}
              {allSyms.length > 0 && (
                <ListSection title="Active symbols (tap to enable/disable)">
                  <div style={{ padding: '10px 12px', display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {allSyms.map(([sym, on]) => (
                      <button
                        key={sym}
                        type="button"
                        disabled={busy}
                        className={`t3-pill t3-mono ${on ? 't3-pill-pos' : 't3-pill-neutral'}`}
                        style={{ padding: '4px 9px', cursor: 'pointer', opacity: on ? 1 : 0.6 }}
                        onClick={() =>
                          patchMt5(
                            selectedMt5.bot_id,
                            { symbols: { [sym]: !on } },
                            `${sym} ${!on ? 'enabled' : 'disabled'} on ${selectedMt5.bot_id}`
                          )
                        }
                      >
                        {on ? '● ' : '○ '}
                        {sym}
                      </button>
                    ))}
                  </div>
                </ListSection>
              )}

              {hb.last_message && (
                <ListSection title="EA telemetry message">
                  <div style={{ padding: '10px 13px', fontSize: 12, color: 'var(--color-foreground-secondary)' }} className="t3-mono">
                    {hb.last_message}
                  </div>
                </ListSection>
              )}

              {botPositions.length > 0 && (
                <ListSection title={`Live positions (${botPositions.length})`}>
                  {botPositions.map((p, idx) => {
                    const pnl = Number(p.unrealized_pnl ?? 0);
                    return (
                      <ListRow
                        key={p.position_id || idx}
                        title={`${p.canonical_symbol} · ${p.direction} ${p.quantity}`}
                        description={`Entry ${p.entry_price} · Cur ${p.current_price} · SL ${p.stop_loss}`}
                        trailing={
                          <span
                            className="t3-mono"
                            style={{
                              fontSize: 13,
                              fontWeight: 600,
                              color: pnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                            }}
                          >
                            {fmtSignedUsd(pnl)}
                          </span>
                        }
                      />
                    );
                  })}
                </ListSection>
              )}

              {botScanner.length > 0 && (
                <ListSection title="Recent scanner decisions">
                  {botScanner.map((s, i) => (
                    <ListRow
                      key={s.event_id || i}
                      title={`${s.canonical_symbol} · ${s.action} (${s.reason_code})`}
                      description={s.detail || ''}
                    />
                  ))}
                </ListSection>
              )}
            </>
          );
        })()}
      </Sheet>

      {/* Isolated Bot Detail & Settings Sheet */}
      <Sheet
        open={!!selectedBot}
        onClose={() => setSelectedBot(null)}
        title={cleanLabel(selectedBot?.display_name || selectedBot?.bot_id || 'Bot').split(' (')[0]}
      >
        {selectedBot && (() => {
          const detailBot = botDetail?.bot || selectedBot;
          const openPos: any[] = Array.isArray(detailBot?.open_positions)
            ? detailBot.open_positions
            : Array.isArray(selectedBot.open_positions)
              ? selectedBot.open_positions
              : [];
          const recentClosed: any[] = Array.isArray(detailBot?.recent_trades) ? detailBot.recent_trades : [];
          const grad = detailBot?.graduation || selectedBot?.graduation || {};
          const realized = Number(detailBot?.realized_pnl_usd ?? selectedBot.realized_pnl_usd ?? 0);
          const unrealized = Number(detailBot?.unrealized_pnl_usd ?? selectedBot.unrealized_pnl_usd ?? 0);
          return (
            <>
              <div className="t3-hero-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10 }}>
                  <div>
                    <div className="t3-hero-label">
                      Isolated Paper Wallet {selectedBot.bot_id === 'crypto_majors_autobot' && labStatus?.bybit_demo?.enabled ? '· Bybit Demo Live' : ''}
                    </div>
                    <div className="t3-hero-value t3-mono" style={{ marginTop: 2 }}>
                      ${Number(detailBot?.equity_usd ?? selectedBot.equity_usd ?? 1000).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                    </div>
                  </div>
                  <span className={`t3-pill ${selectedBot.running ? 't3-pill-pos' : 't3-pill-neutral'}`}>
                    {selectedBot.running ? `Running · ${selectedBot.cycle_count ?? 0}c` : 'Idle'}
                  </span>
                </div>
                <div className="t3-hero-stats">
                  <div>
                    <div className="t3-stat-k">Realized</div>
                    <div
                      className="t3-stat-v t3-mono"
                      style={{ color: realized >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}
                    >
                      {fmtSignedUsd(realized)}
                    </div>
                  </div>
                  <div>
                    <div className="t3-stat-k">Unrealized</div>
                    <div
                      className="t3-stat-v t3-mono"
                      style={{ color: unrealized >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}
                    >
                      {fmtSignedUsd(unrealized)}
                    </div>
                  </div>
                  <div>
                    <div className="t3-stat-k">Win% · PF</div>
                    <div className="t3-stat-v t3-mono">
                      {Number(grad.win_rate_pct ?? 0).toFixed(0)}% · {Number(grad.profit_factor ?? 0).toFixed(2)}
                    </div>
                  </div>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <Button
                  tone="primary"
                  size="compact"
                  fullWidth
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      if (selectedBot.running) {
                        await api.stopLabBot(selectedBot.bot_id);
                        onToast(`Stopped ${selectedBot.bot_id}`);
                      } else {
                        await api.startLabBot(selectedBot.bot_id);
                        onToast(`Started ${selectedBot.bot_id}`);
                      }
                      onRefresh();
                      setSelectedBot({ ...selectedBot, running: !selectedBot.running });
                    } catch (e: any) {
                      onToast(e.message);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  {selectedBot.running ? 'Stop overnight' : 'Start overnight'}
                </Button>
                <Button
                  tone="secondary"
                  size="compact"
                  fullWidth
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const res = await api.runLabBot(selectedBot.bot_id);
                      onToast(`Cycle done (${res?.cycle?.opened_count ?? 0} opened, ${res?.cycle?.closed_count ?? 0} closed)`);
                      onRefresh();
                      const detail = await api.getLabBot(selectedBot.bot_id);
                      setBotDetail(detail);
                    } catch (e: any) {
                      onToast(e.message);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  Run 1 cycle
                </Button>
              </div>
              <Button
                tone="secondary"
                size="compact"
                fullWidth
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await api.resetLabBot(selectedBot.bot_id, true);
                    onToast(`Reset ${selectedBot.bot_id} paper ledger`);
                    onRefresh();
                    const detail = await api.getLabBot(selectedBot.bot_id);
                    setBotDetail(detail);
                  } catch (e: any) {
                    onToast(e.message || 'Reset failed');
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <RotateCcw size={13} /> Reset Paper Ledger (Keep Blacklists)
              </Button>

              {/* Live Bybit Demo Exchange Telemetry inside Crypto Majors Bot */}
              {selectedBot.bot_id === 'crypto_majors_autobot' && (
                <>
                  <ListSection title="Crypto Majors parameters (Persisted)">
                    <label className="t3-input-row">
                      <span className="t3-input-label">Risk / Trade %</span>
                      <input
                        className="t3-input-field t3-mono"
                        inputMode="decimal"
                        value={cmRiskPct}
                        onChange={(e) => setCmRiskPct(e.target.value)}
                      />
                    </label>
                    <ListRow
                      title="Kronos VOLATILE 0.5× brake"
                      description="Halve position size when 100-path cone flags volatile regime"
                      trailing={
                        <ToggleSwitch
                          checked={cmKronosBrake}
                          disabled={busy}
                          label="Toggle Kronos volatile brake"
                          onChange={(next) => setCmKronosBrake(next)}
                        />
                      }
                    />
                    <div style={{ padding: '8px 12px', display: 'flex', flexDirection: 'column', gap: 8 }}>
                      <Button
                        tone="secondary"
                        size="compact"
                        fullWidth
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            await api.patchCryptoMajorsConfig({
                              risk_per_trade_pct: Number(cmRiskPct) || 1.0,
                              enable_kronos_vol_brake: cmKronosBrake,
                            });
                            onToast('Saved Crypto Majors settings');
                            onRefresh();
                          } catch (e: any) {
                            onToast(e.message);
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        Save Crypto Majors Settings
                      </Button>
                      <Button
                        tone="primary"
                        size="compact"
                        fullWidth
                        onClick={() => {
                          setSelectedBot(null);
                          void openTool('kronos', 'BTC');
                        }}
                      >
                        <Activity size={13} /> Open Kronos Cone &amp; OpenTape
                      </Button>
                    </div>
                  </ListSection>

                  <ListSection
                    title="Bybit Demo exchange link"
                    trailing={
                      <span className={`t3-pill ${labStatus?.bybit_demo?.enabled ? 't3-pill-pos' : 't3-pill-neutral'}`}>
                        {labStatus?.bybit_demo?.enabled ? `ACTIVE (${labStatus?.bybit_demo?.leverage ?? 2}×)` : 'OFF'}
                      </span>
                    }
                  >
                    <ListRow
                      title="Environment"
                      detail={String(labStatus?.bybit_demo?.environment || 'api-demo.bybit.com')}
                    />
                    {bybitLive?.ok && (
                      <>
                        <ListRow
                          title="Demo Equity"
                          detail={`$${Number(bybitLive.equity_usd ?? bybitLive.total_equity_usd ?? 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`}
                        />
                        <ListRow
                          title="Available Balance"
                          detail={`$${Number(bybitLive.available_usd ?? bybitLive.available_balance_usd ?? 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`}
                        />
                        <ListRow
                          title="Exchange Open Positions"
                          detail={String(bybitLive.open_positions_count ?? (Array.isArray(bybitLive.positions) ? bybitLive.positions.length : 0))}
                        />
                      </>
                    )}
                    <div style={{ padding: '10px 14px' }}>
                      <Button
                        tone="secondary"
                        size="compact"
                        fullWidth
                        disabled={bybitTesting}
                        onClick={async () => {
                          setBybitTesting(true);
                          try {
                            const res = await api.testBybitDemo();
                            setBybitLive(res);
                            onToast(res?.ok ? `Bybit Demo synced ($${Number(res.equity_usd ?? 0).toFixed(0)})` : res?.error || 'Bybit check failed');
                          } catch (e: any) {
                            onToast(e.message || 'Bybit sync failed');
                          } finally {
                            setBybitTesting(false);
                          }
                        }}
                      >
                        {bybitTesting ? 'Syncing Bybit Demo…' : 'Sync Bybit Demo Balance'}
                      </Button>
                    </div>
                  </ListSection>
                </>
              )}

              {/* Live Editable Bot Settings right on phone */}
              {selectedBot.bot_id === 'polymarket_autobot' && (
                <ListSection title="Polymarket bot parameters (Persisted)">
                  <label className="t3-input-row">
                    <span className="t3-input-label">Stake ($)</span>
                    <input className="t3-input-field t3-mono" inputMode="decimal" value={pmStake} onChange={(e) => setPmStake(e.target.value)} />
                  </label>
                  <label className="t3-input-row">
                    <span className="t3-input-label">TP / SL %</span>
                    <div style={{ display: 'flex', gap: 8, flex: 1 }}>
                      <input className="t3-input-field t3-mono" inputMode="decimal" value={pmTp} onChange={(e) => setPmTp(e.target.value)} placeholder="TP %" />
                      <input className="t3-input-field t3-mono" inputMode="decimal" value={pmSl} onChange={(e) => setPmSl(e.target.value)} placeholder="SL %" />
                    </div>
                  </label>
                  <label className="t3-input-row">
                    <span className="t3-input-label">Max WS Lag (ms)</span>
                    <input className="t3-input-field t3-mono" inputMode="decimal" value={pmLagMs} onChange={(e) => setPmLagMs(e.target.value)} />
                  </label>
                  <div style={{ padding: '8px 12px', display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <Button
                      tone="secondary"
                      size="compact"
                      fullWidth
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await api.patchPolymarketConfig({
                            max_stake_per_trade_usd: Number(pmStake) || 50,
                            take_profit_pct: Number(pmTp) || 35,
                            stop_loss_pct: Number(pmSl) || 30,
                            max_ws_lag_ms: Number(pmLagMs) || 100,
                          });
                          onToast('Saved Polymarket settings');
                          onRefresh();
                        } catch (e: any) {
                          onToast(e.message);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      Save Polymarket Settings
                    </Button>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                      <Button
                        tone="secondary"
                        size="compact"
                        fullWidth
                        onClick={() => {
                          setSelectedBot(null);
                          void openTool('split_trim');
                        }}
                      >
                        5m Split-Trim
                      </Button>
                      <Button
                        tone="secondary"
                        size="compact"
                        fullWidth
                        onClick={() => {
                          setSelectedBot(null);
                          void openTool('tail_no');
                        }}
                      >
                        Tail-No Scan
                      </Button>
                    </div>
                  </div>
                </ListSection>
              )}

              {selectedBot.bot_id === 'memecoin_autobot' && (
                <ListSection title="Memecoin bot parameters (1× Spot)">
                  <label className="t3-input-row">
                    <span className="t3-input-label">Min Liq $</span>
                    <input className="t3-input-field t3-mono" inputMode="decimal" value={mmMinLiq} onChange={(e) => setMmMinLiq(e.target.value)} />
                  </label>
                  <label className="t3-input-row">
                    <span className="t3-input-label">Stake ($)</span>
                    <input className="t3-input-field t3-mono" inputMode="decimal" value={mmStake} onChange={(e) => setMmStake(e.target.value)} />
                  </label>
                  <div style={{ padding: '8px 12px' }}>
                    <Button
                      tone="secondary"
                      size="compact"
                      fullWidth
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await api.patchMemecoinConfig({
                            min_liquidity_usd: Number(mmMinLiq) || 15000,
                            stake_per_trade_usd: Number(mmStake) || 40,
                          });
                          onToast('Saved Memecoin settings');
                          onRefresh();
                        } catch (e: any) {
                          onToast(e.message);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      Save Memecoin Settings
                    </Button>
                  </div>
                </ListSection>
              )}

              {openPos.length > 0 && (
                <ListSection title={`Open paper positions (${openPos.length})`}>
                  {openPos.map((p: any, i: number) => {
                    const upnl = Number(p.unrealized_pnl_usd ?? 0);
                    const pct = Number(p.unrealized_pnl_pct ?? 0);
                    return (
                      <ListRow
                        key={p.position_id || i}
                        title={p.symbol || 'Position'}
                        description={`${p.side || 'LONG'} · ${p.entry_price} → ${p.current_price} · $${Number(p.notional_usd || 0).toFixed(0)}`}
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
                      />
                    );
                  })}
                </ListSection>
              )}

              {recentClosed.length > 0 && (
                <ListSection title={`Recent closed paper trades (${recentClosed.length})`}>
                  {recentClosed.slice(0, 8).map((t: any, i: number) => {
                    const rpnl = Number(t.realized_pnl_usd ?? 0);
                    return (
                      <ListRow
                        key={t.trade_id || i}
                        title={t.symbol || 'Trade'}
                        description={`${t.exit_reason || 'CLOSED'} · ${Number(t.return_pct ?? 0).toFixed(1)}%`}
                        trailing={
                          <span
                            className="t3-mono"
                            style={{
                              fontSize: 12.5,
                              fontWeight: 600,
                              color: rpnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                            }}
                          >
                            {fmtSignedUsd(rpnl)}
                          </span>
                        }
                      />
                    );
                  })}
                </ListSection>
              )}

              {Array.isArray(grad.blockers) && grad.blockers.length > 0 && (
                <ListSection title="Mainboard graduation gate">
                  {grad.blockers.map((blk: string, i: number) => (
                    <ListRow key={i} title={blk} />
                  ))}
                </ListSection>
              )}
            </>
          );
        })()}
      </Sheet>

      {/* Pro Tool Sheet (Polymarket / Split-Trim / Tail-No / Kronos / PineTS / Autopsy / Memecoin / Pump.fun) */}
      <Sheet
        open={toolSheet !== null}
        onClose={() => setToolSheet(null)}
        title={
          toolSheet === 'poly'
            ? 'Polymarket Whales'
            : toolSheet === 'split_trim'
              ? '5m Split & Trim Maker'
              : toolSheet === 'tail_no'
                ? 'Tail-No Harvester'
                : toolSheet === 'kronos'
                  ? `Kronos & OpenTape (${kronosCoin})`
                  : toolSheet === 'pine6'
                    ? `6-Pair Closed-Candle Desk (${pineTf})`
                    : toolSheet === 'autopsy'
                      ? 'Coach Trade Autopsy'
                      : toolSheet === 'meme'
                        ? 'Memecoin Radar'
                        : 'Pump.fun Stream'
        }
      >
        {toolSheet === 'pine6' && (
          <div className="t3-chips" aria-label="Select closed-candle timeframe">
            {(['M15', 'H1', 'H4', 'D1'] as const).map((tOpt) => (
              <button
                key={tOpt}
                type="button"
                className="t3-chip t3-mono"
                style={
                  pineTf === tOpt
                    ? {
                        background: 'var(--color-prominent-action)',
                        color: 'var(--color-prominent-action-foreground)',
                        borderColor: 'transparent',
                        fontWeight: 700,
                      }
                    : undefined
                }
                onClick={async () => {
                  setPineTf(tOpt);
                  setToolLoading(true);
                  try {
                    setToolData(await api.getCryptoPineScan(tOpt));
                  } catch (e: any) {
                    onToast(e.message || 'Scan failed');
                  } finally {
                    setToolLoading(false);
                  }
                }}
              >
                {tOpt}
              </button>
            ))}
          </div>
        )}

        {toolSheet === 'split_trim' && (
          <ListSection title="Split-and-trim clip size">
            <div style={{ padding: 12, display: 'flex', gap: 8 }}>
              <input
                className="t3-standalone-input t3-mono"
                inputMode="decimal"
                placeholder="Clip USD (e.g. 25)"
                value={splitClip}
                onChange={(e) => setSplitClip(e.target.value)}
              />
              <Button
                tone="primary"
                size="compact"
                onClick={async () => {
                  setToolLoading(true);
                  try {
                    setToolData(await api.getPolySplitTrim(Number(splitClip) || 25));
                  } catch (e: any) {
                    onToast(e.message || 'Scan failed');
                  } finally {
                    setToolLoading(false);
                  }
                }}
              >
                Rescan
              </Button>
            </div>
          </ListSection>
        )}

        {toolSheet === 'kronos' && (
          <div className="t3-chips" aria-label="Select major coin">
            {KRONOS_COINS.map((c) => (
              <button
                key={c}
                type="button"
                className="t3-chip t3-mono"
                style={
                  kronosCoin === c
                    ? {
                        background: 'var(--color-prominent-action)',
                        color: 'var(--color-prominent-action-foreground)',
                        borderColor: 'transparent',
                        fontWeight: 700,
                      }
                    : undefined
                }
                onClick={() => void loadKronosTool(c)}
              >
                {c}
              </button>
            ))}
          </div>
        )}

        {toolSheet === 'poly' && (
          <ListSection title="Classify or follow wallet">
            <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <input
                className="t3-standalone-input t3-mono"
                placeholder="0x wallet address (or tap a trader below)..."
                value={walletInput}
                onChange={(e) => setWalletInput(e.target.value)}
              />
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                <Button
                  tone="secondary"
                  size="compact"
                  fullWidth
                  onClick={async () => {
                    if (!walletInput.trim()) return;
                    setToolLoading(true);
                    try {
                      const r = await api.classifyPolyWallet(walletInput.trim());
                      onToast(`${r.archetype} (${r.copy_eligible ? 'Copy OK' : 'Skip'})`);
                      setToolData((prev: any) => ({ ...prev, classified: r }));
                    } catch (e: any) {
                      onToast(e.message);
                    } finally {
                      setToolLoading(false);
                    }
                  }}
                >
                  <Search size={13} /> Classify
                </Button>
                <Button
                  tone="primary"
                  size="compact"
                  fullWidth
                  onClick={async () => {
                    if (!walletInput.trim()) return;
                    await api.followPolyWallet(walletInput.trim());
                    onToast('Wallet pinned for overnight copy');
                    setWalletInput('');
                  }}
                >
                  Follow
                </Button>
              </div>
            </div>
          </ListSection>
        )}

        {toolSheet === 'meme' && (
          <ListSection title="12-point contract & Jupiter audit">
            <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', gap: 8 }}>
                <select
                  className="t3-standalone-input"
                  style={{ width: 104 }}
                  value={auditChain}
                  onChange={(e) => setAuditChain(e.target.value)}
                >
                  <option value="solana">Solana</option>
                  <option value="base">Base</option>
                  <option value="ethereum">Ethereum</option>
                  <option value="bsc">BSC</option>
                </select>
                <input
                  className="t3-standalone-input t3-mono"
                  placeholder="Contract / mint address"
                  value={auditAddr}
                  onChange={(e) => setAuditAddr(e.target.value)}
                />
              </div>
              <Button
                tone="primary"
                size="compact"
                fullWidth
                onClick={async () => {
                  if (!auditAddr.trim()) return;
                  setToolLoading(true);
                  try {
                    const r = await api.auditMemecoin(auditChain, auditAddr.trim());
                    onToast(r.security?.safe ? 'Audit passed' : 'Risk detected');
                    setToolData((prev: any) => ({ ...prev, audit: r }));
                  } catch (e: any) {
                    onToast(e.message);
                  } finally {
                    setToolLoading(false);
                  }
                }}
              >
                <ShieldCheck size={14} /> Run 12-pt audit
              </Button>
            </div>
          </ListSection>
        )}

        {toolLoading && <div style={{ fontSize: 12.5, color: 'var(--color-foreground-muted)' }}>Scanning live feeds…</div>}

        {toolSheet === 'split_trim' && toolData && !toolLoading && (
          <StructuredOutput kind="split_trim" data={toolData} />
        )}

        {toolSheet === 'tail_no' && toolData && !toolLoading && (
          <StructuredOutput kind="tail_no" data={toolData} />
        )}

        {toolSheet === 'kronos' && toolData && !toolLoading && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {toolData.cone && <StructuredOutput kind="cone" data={toolData.cone} />}
            {toolData.opentape && <StructuredOutput kind="analog" data={toolData.opentape} />}
          </div>
        )}

        {toolSheet === 'pine6' && toolData && !toolLoading && (
          <StructuredOutput kind="pine" data={toolData} />
        )}

        {toolSheet === 'autopsy' && toolData && !toolLoading && (
          <StructuredOutput kind="autopsy" data={toolData} />
        )}

        {toolData?.classified && (
          <ListSection title="Wallet classification">
            <div style={{ padding: 10 }}>
              <StructuredOutput kind="poly_wallet" data={toolData.classified} />
            </div>
          </ListSection>
        )}

        {toolData?.audit && (
          <ListSection title="Audit verdict">
            <div style={{ padding: 10 }}>
              <StructuredOutput kind="meme_audit" data={toolData.audit} />
            </div>
          </ListSection>
        )}

        {toolSheet === 'poly' && toolData?.traders && (
          <ListSection title="Top traders (tap to classify or pin)">
            {toolData.traders.map((t: any, i: number) => {
              const addr = t.wallet || t.address || '';
              return (
                <ListRow
                  key={addr || i}
                  title={t.user_name || t.username || `${String(addr).slice(0, 10)}…`}
                  description={`${t.archetype || 'TRADER'} · PnL $${Math.round(t.pnl_usd || 0).toLocaleString()} · ROI ${Number(t.roi_pct || 0).toFixed(1)}%`}
                  trailing={
                    <span className={`t3-pill ${t.copy_eligible ? 't3-pill-pos' : 't3-pill-neutral'}`}>
                      {t.copy_eligible ? 'Copy' : 'Skip'}
                    </span>
                  }
                  onClick={() => {
                    if (addr) {
                      setWalletInput(addr);
                      onToast(`Loaded ${t.user_name || addr.slice(0, 8)} — tap Classify or Follow`);
                    }
                  }}
                />
              );
            })}
          </ListSection>
        )}

        {toolSheet === 'meme' && toolData?.candidates && (
          <ListSection title="Live candidates (tap to audit)">
            {toolData.candidates.map((c: any, i: number) => (
              <ListRow
                key={c.address || i}
                title={c.symbol || c.name || 'Token'}
                description={`${c.chain} · ${c.narrative_category || c.narrative?.category || 'MEME'} · Liq $${Math.round(c.liquidity_usd || 0).toLocaleString()}`}
                trailing={
                  <span className={`t3-pill ${c.passed_all_gates || c.security?.safe ? 't3-pill-pos' : 't3-pill-warn'}`}>
                    {c.composite_score ?? c.score ?? '—'}
                  </span>
                }
                onClick={() => {
                  if (c.address) {
                    setAuditChain(String(c.chain || 'solana').toLowerCase());
                    setAuditAddr(c.address);
                    setToolData((prev: any) => ({ ...prev, audit: c }));
                  }
                }}
              />
            ))}
          </ListSection>
        )}

        {toolSheet === 'pump' && toolData && (
          <ListSection title="Fresh Pump.fun events">
            {(toolData.events || []).length === 0 ? (
              <ListRow title="No events captured in window" description="Tap Refresh to listen for fresh Pump.fun launches" />
            ) : (
              (toolData.events || []).map((ev: any, i: number) => (
                <ListRow
                  key={ev.mint || i}
                  title={ev.symbol || ev.name || 'Launch'}
                  description={`${ev.narrative?.narrative_category || ev.tx_type || 'create'} · Curve ${Number(ev.bonding_curve?.bonding_progress_pct ?? ev.curve_progress_pct ?? 0).toFixed(1)}% · ${ev.early_verdict || ''}`}
                  detail={`${Number(ev.bonding_curve?.market_cap_sol ?? ev.sol_amount ?? 0).toFixed(1)} SOL`}
                />
              ))
            )}
          </ListSection>
        )}
      </Sheet>
    </>
  );
}
