import React, { useEffect, useState } from 'react';
import { Bot, Coins, Play, Radar, Search, ShieldCheck, Square, Waves } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { StructuredOutput } from '../components/StructuredOutput';
import { Button, ConnectionStatusDot, ListRow, ListSection, Sheet, ToggleSwitch } from '../components/ui/T3Primitives';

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
  const [selectedMt5, setSelectedMt5] = useState<any>(null);
  const [selectedBot, setSelectedBot] = useState<any>(null);
  const [botDetail, setBotDetail] = useState<any>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  // Pro tool sheets
  const [toolSheet, setToolSheet] = useState<'poly' | 'meme' | 'pump' | null>(null);
  const [toolData, setToolData] = useState<any>(null);
  const [toolLoading, setToolLoading] = useState(false);
  const [walletInput, setWalletInput] = useState('');
  const [auditChain, setAuditChain] = useState('solana');
  const [auditAddr, setAuditAddr] = useState('');

  useEffect(() => {
    const t = window.setInterval(() => setNowMs(Date.now()), 5000);
    return () => window.clearInterval(t);
  }, []);

  // Backend `/api/state` returns `fleet` as an Array of bot dicts with live `heartbeat`!
  const rawFleet: any[] = Array.isArray(state?.fleet)
    ? state.fleet
    : Object.entries(state?.bots || {}).map(([id, b]: [string, any]) => ({ bot_id: id, ...b }));

  const mt5Bots = rawFleet.filter((b) => b?.venue === 'mt5_primary' || !!b?.heartbeat);
  const mt5LiveCount = mt5Bots.filter((b) => fmtHeartbeatAge(b?.heartbeat?.timestamp, nowMs).alive).length;
  const openPositions: any[] = Array.isArray(state?.positions) ? state.positions : [];

  const labBots: any[] = Array.isArray(labStatus?.bots) ? labStatus.bots : [];
  const runningCount = labBots.filter((b) => b.running).length;

  const openBotDetail = async (b: any) => {
    setSelectedBot(b);
    setBotDetail(null);
    try {
      const detail = await api.getLabBot(b.bot_id);
      setBotDetail(detail);
    } catch {
      // ignore
    }
  };

  const openTool = async (tool: 'poly' | 'meme' | 'pump') => {
    setToolSheet(tool);
    setToolData(null);
    setToolLoading(true);
    try {
      if (tool === 'poly') setToolData(await api.getPolyLeaderboard(10));
      if (tool === 'meme') setToolData(await api.scanMemecoins(10));
      if (tool === 'pump') setToolData(await api.capturePumpStream());
    } catch (e: any) {
      onToast(e.message || 'Scan failed');
    } finally {
      setToolLoading(false);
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
              <Square size={13} /> Stop lab
            </>
          ) : (
            <>
              <Play size={13} /> Start lab
            </>
          )}
        </Button>
      </div>

      {/* Live MT5 EAs — Live Heartbeats + Safe Remote Enable/Pause Only */}
      <ListSection
        title="Live MT5 EAs"
        footer="Tap any EA to inspect live heartbeat, risk, spreads & symbols. Toggles pause/resume via the two-way MT5 bridge without editing EA code."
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
                onClick={() => setSelectedMt5(b)}
                trailing={
                  <ToggleSwitch
                    checked={!!b.enabled}
                    disabled={busy}
                    label={`Toggle ${b.bot_id}`}
                    onChange={async (next) => {
                      setBusy(true);
                      try {
                        await api.patchMt5Bot(b.bot_id, next);
                        onToast(`${b.display_name || b.bot_id} ${next ? 'enabled' : 'paused'}`);
                        onRefresh();
                      } catch (e: any) {
                        onToast(e.message);
                      } finally {
                        setBusy(false);
                      }
                    }}
                  />
                }
              />
            );
          })
        )}
      </ListSection>

      {/* Isolated Paper-First Bots Lab */}
      <ListSection title="Isolated Bots Lab (Paper)">
        {labBots.map((b) => {
          const realized = Number(b.realized_pnl_usd ?? 0);
          const unrealized = Number(b.unrealized_pnl_usd ?? 0);
          const pnl = realized + unrealized;
          const openCount =
            typeof b.open_positions_count === 'number'
              ? b.open_positions_count
              : Array.isArray(b.open_positions)
                ? b.open_positions.length
                : 0;
          const closedCount = Number(b.graduation?.trades ?? b.closed_trades_count ?? 0);
          const title = cleanLabel(b.display_name || b.name || b.bot_id).split(' (')[0];
          return (
            <ListRow
              key={b.bot_id}
              icon={<Bot size={16} color={b.running ? 'var(--color-connected)' : 'var(--color-icon-muted)'} />}
              title={title}
              description={`${b.running ? 'Running' : 'Idle'} · ${openCount} open · ${closedCount} closed · Eq $${Number(b.equity_usd ?? 1000).toFixed(0)}`}
              trailing={
                <span
                  className="t3-mono"
                  style={{
                    fontSize: 13.5,
                    fontWeight: 600,
                    color: pnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                  }}
                >
                  {fmtSignedUsd(pnl)}
                </span>
              }
              chevron
              onClick={() => openBotDetail(b)}
            />
          );
        })}
      </ListSection>

      {/* Pro Scanners & Forensics */}
      <ListSection title="Scanners & forensics">
        <ListRow
          icon={<Radar size={16} />}
          title="Polymarket whale forensics"
          description="Classify top traders & follow directional wallets"
          chevron
          onClick={() => openTool('poly')}
        />
        <ListRow
          icon={<Coins size={16} />}
          title="Memecoin radar & 12-pt auditor"
          description="Narrative AI, GoPlus anti-rug & Jupiter slippage"
          chevron
          onClick={() => openTool('meme')}
        />
        <ListRow
          icon={<Waves size={16} />}
          title="Pump.fun live stream"
          description="Fresh bonding-curve launches & migrations"
          chevron
          onClick={() => openTool('pump')}
        />
      </ListSection>

      {/* Live MT5 EA Inspector Sheet */}
      <Sheet
        open={!!selectedMt5}
        onClose={() => setSelectedMt5(null)}
        title={selectedMt5?.display_name || selectedMt5?.bot_id || 'MT5 EA'}
      >
        {selectedMt5 && (() => {
          const hb = selectedMt5.heartbeat || {};
          const age = fmtHeartbeatAge(hb.timestamp, nowMs);
          const botPositions = openPositions.filter((p) => p.bot_id === selectedMt5.bot_id);
          const enabledSymbols = Object.entries(selectedMt5.symbols || {})
            .filter(([, on]) => !!on)
            .map(([sym]) => sym);
          return (
            <>
              <ListSection title="Live heartbeat">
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
                <ListRow title="Risk (Eff / Base)" detail={`${selectedMt5.effective_risk_pct ?? 0}% / ${selectedMt5.base_risk_pct ?? 0}%`} />
                <ListRow title="Session UTC" detail={selectedMt5.session_window_utc || '24/5'} />
                <ListRow title="Magic Number" detail={String(selectedMt5.magic || '—')} />
              </ListSection>

              {hb.last_message && (
                <ListSection title="EA telemetry message">
                  <div style={{ padding: '12px 16px', fontSize: 13.5, color: 'var(--color-foreground-secondary)' }} className="t3-mono">
                    {hb.last_message}
                  </div>
                </ListSection>
              )}

              {enabledSymbols.length > 0 && (
                <ListSection title={`Active symbols (${enabledSymbols.length})`}>
                  <div style={{ padding: '12px 16px', display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {enabledSymbols.map((sym) => (
                      <span key={sym} className="t3-pill t3-pill-neutral t3-mono">
                        {sym}
                      </span>
                    ))}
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
                              fontSize: 14,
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
            </>
          );
        })()}
      </Sheet>

      {/* Isolated Bot Detail Sheet */}
      <Sheet
        open={!!selectedBot}
        onClose={() => setSelectedBot(null)}
        title={cleanLabel(selectedBot?.display_name || selectedBot?.bot_id || 'Bot').split(' (')[0]}
      >
        {selectedBot && (() => {
          const detailBot = botDetail?.bot || selectedBot;
          const openPos: any[] = Array.isArray(botDetail?.open_positions)
            ? botDetail.open_positions
            : Array.isArray(selectedBot.open_positions)
              ? selectedBot.open_positions
              : [];
          const grad = detailBot?.graduation || selectedBot?.graduation || {};
          const realized = Number(detailBot?.realized_pnl_usd ?? selectedBot.realized_pnl_usd ?? 0);
          const unrealized = Number(detailBot?.unrealized_pnl_usd ?? selectedBot.unrealized_pnl_usd ?? 0);
          return (
            <>
              <ListSection title="Isolated paper wallet">
                <ListRow title="Mode" detail="PAPER (Isolated)" />
                <ListRow title="State" detail={selectedBot.running ? `Running (${selectedBot.cycle_count ?? 0} cycles)` : 'Stopped'} />
                <ListRow
                  title="Equity"
                  detail={`$${Number(detailBot?.equity_usd ?? selectedBot.equity_usd ?? 1000).toFixed(2)}`}
                />
                <ListRow title="Realized P&L" detail={fmtSignedUsd(realized)} />
                <ListRow title="Unrealized P&L" detail={fmtSignedUsd(unrealized)} />
                <ListRow
                  title="Closed trades / Win%"
                  detail={`${grad.trades ?? 0} trades · ${Number(grad.win_rate_pct ?? 0).toFixed(1)}%`}
                />
                <ListRow
                  title="Profit Factor"
                  detail={Number(grad.profit_factor ?? 0).toFixed(2)}
                />
              </ListSection>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                <Button
                  tone="primary"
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
                  fullWidth
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const res = await api.runLabBot(selectedBot.bot_id);
                      onToast(`Cycle complete (${res?.cycle?.opened_count ?? 0} opened, ${res?.cycle?.closed_count ?? 0} closed)`);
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

              {openPos.length > 0 && (
                <ListSection title={`Open paper positions (${openPos.length})`}>
                  {openPos.map((p: any, i: number) => {
                    const upnl = Number(p.unrealized_pnl_usd ?? 0);
                    const pct = Number(p.unrealized_pnl_pct ?? 0);
                    return (
                      <ListRow
                        key={p.position_id || i}
                        title={p.symbol || 'Position'}
                        description={`${p.side || 'LONG'} · Entry ${p.entry_price} → ${p.current_price} · $${Number(p.notional_usd || 0).toFixed(0)}`}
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

      {/* Pro Tool Sheet (Polymarket / Memecoin / Pump.fun) */}
      <Sheet
        open={toolSheet !== null}
        onClose={() => setToolSheet(null)}
        title={
          toolSheet === 'poly'
            ? 'Polymarket Whales'
            : toolSheet === 'meme'
              ? 'Memecoin Radar'
              : 'Pump.fun Stream'
        }
      >
        {toolSheet === 'poly' && (
          <ListSection title="Classify or follow wallet">
            <div style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
              <input
                className="t3-standalone-input t3-mono"
                placeholder="0x wallet address..."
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
                  <Search size={14} /> Classify
                </Button>
                <Button
                  tone="primary"
                  size="compact"
                  fullWidth
                  onClick={async () => {
                    if (!walletInput.trim()) return;
                    await api.followPolyWallet(walletInput.trim());
                    onToast('Wallet pinned');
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
            <div style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
              <div style={{ display: 'flex', gap: 8 }}>
                <select
                  className="t3-standalone-input"
                  style={{ width: 112 }}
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
                <ShieldCheck size={15} /> Run 12-pt audit
              </Button>
            </div>
          </ListSection>
        )}

        {toolLoading && <div style={{ fontSize: 12.5, color: 'var(--color-foreground-muted)' }}>Scanning live feeds…</div>}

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
          <ListSection title="Top traders">
            {toolData.traders.map((t: any, i: number) => (
              <ListRow
                key={t.address || i}
                title={t.username || `${String(t.address || '').slice(0, 10)}…`}
                description={`${t.archetype || 'TRADER'} · ROI ${Number(t.roi_pct || 0).toFixed(1)}%`}
                trailing={
                  <span className={`t3-pill ${t.copy_eligible ? 't3-pill-pos' : 't3-pill-neutral'}`}>
                    {t.copy_eligible ? 'Copy' : 'Skip'}
                  </span>
                }
              />
            ))}
          </ListSection>
        )}

        {toolSheet === 'meme' && toolData?.candidates && (
          <ListSection title="Live candidates">
            {toolData.candidates.map((c: any, i: number) => (
              <ListRow
                key={c.address || i}
                title={c.symbol || c.name || 'Token'}
                description={`${c.chain} · ${c.narrative?.category || 'MEME'} · Liq $${Math.round(c.liquidity_usd || 0).toLocaleString()}`}
                trailing={
                  <span className={`t3-pill ${c.security?.safe ? 't3-pill-pos' : 't3-pill-warn'}`}>
                    {c.score ?? '—'}
                  </span>
                }
              />
            ))}
          </ListSection>
        )}

        {toolSheet === 'pump' && toolData && (
          <ListSection title="Fresh events">
            {(toolData.events || []).length === 0 ? (
              <ListRow title="No events captured in window" description="Tap again to listen for fresh Pump.fun launches" />
            ) : (
              (toolData.events || []).map((ev: any, i: number) => (
                <ListRow
                  key={ev.mint || i}
                  title={ev.symbol || ev.name || 'Launch'}
                  description={`${ev.tx_type || 'create'} · Curve ${Number(ev.curve_progress_pct || 0).toFixed(1)}%`}
                  detail={`${Number(ev.sol_amount || 0).toFixed(2)} SOL`}
                />
              ))
            )}
          </ListSection>
        )}
      </Sheet>
    </>
  );
}
