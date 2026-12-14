import React, { useState } from 'react';
import { Bot, Coins, Play, Radar, Search, ShieldCheck, Square, Waves } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { Button, ListRow, ListSection, Sheet, ToggleSwitch } from '../components/ui/T3Primitives';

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
  const [selectedBot, setSelectedBot] = useState<any>(null);
  const [botDetail, setBotDetail] = useState<any>(null);

  // Pro tool sheets
  const [toolSheet, setToolSheet] = useState<'poly' | 'meme' | 'pump' | null>(null);
  const [toolData, setToolData] = useState<any>(null);
  const [toolLoading, setToolLoading] = useState(false);
  const [walletInput, setWalletInput] = useState('');
  const [auditChain, setAuditChain] = useState('solana');
  const [auditAddr, setAuditAddr] = useState('');

  const mt5Bots: any[] = Object.entries(state?.bots || {}).map(([id, b]: [string, any]) => ({
    bot_id: id,
    ...b,
  }));
  const labBots: any[] = labStatus?.bots || [];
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
            {mt5Bots.length} live MT5 EAs · {runningCount}/{labBots.length} lab bots active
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

      {/* Live MT5 EAs — Safe Remote Enable/Pause Only */}
      <ListSection
        title="Live MT5 EAs"
        footer="Toggles pause or resume entries via the two-way MT5 control bridge without modifying EA code."
      >
        {mt5Bots.length === 0 ? (
          <ListRow title="No MT5 bots connected" description="Waiting for MT5 heartbeat" />
        ) : (
          mt5Bots.map((b) => (
            <ListRow
              key={b.bot_id}
              icon={<Bot size={16} />}
              title={b.display_name || b.bot_id}
              description={`${b.status || (b.enabled ? 'Enabled' : 'Paused')} · Risk ${b.base_risk_pct ?? 0.5}%`}
              trailing={
                <ToggleSwitch
                  checked={!!b.enabled}
                  disabled={busy}
                  label={`Toggle ${b.bot_id}`}
                  onChange={async (next) => {
                    setBusy(true);
                    try {
                      await api.patchMt5Bot(b.bot_id, next);
                      onToast(`${b.bot_id} ${next ? 'enabled' : 'paused'}`);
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
          ))
        )}
      </ListSection>

      {/* Isolated Paper-First Bots Lab */}
      <ListSection title="Isolated Bots Lab (Paper)">
        {labBots.map((b) => {
          const pnl = Number(b.total_pnl_usd ?? b.net_pnl_usd ?? 0);
          return (
            <ListRow
              key={b.bot_id}
              icon={<Bot size={16} color={b.running ? 'var(--color-connected)' : 'var(--color-icon-muted)'} />}
              title={b.name || b.bot_id}
              description={`${b.running ? 'Running overnight' : 'Idle'} · ${b.open_positions ?? 0} open · ${b.closed_trades ?? 0} trades`}
              trailing={
                <span
                  className="t3-mono"
                  style={{
                    fontSize: 13.5,
                    fontWeight: 600,
                    color: pnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                  }}
                >
                  {pnl >= 0 ? '+' : '-'}${Math.abs(pnl).toFixed(2)}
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

      {/* Isolated Bot Detail Sheet */}
      <Sheet
        open={!!selectedBot}
        onClose={() => setSelectedBot(null)}
        title={selectedBot?.name || selectedBot?.bot_id || 'Bot'}
      >
        {selectedBot && (
          <>
            <ListSection title="Status">
              <ListRow title="Mode" detail="PAPER (Isolated)" />
              <ListRow title="State" detail={selectedBot.running ? 'Running overnight' : 'Stopped'} />
              <ListRow
                title="Wallet equity"
                detail={`$${Number(botDetail?.wallet_equity_usd ?? selectedBot.equity_usd ?? 1000).toFixed(2)}`}
              />
              <ListRow title="Closed trades" detail={String(selectedBot.closed_trades ?? 0)} />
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
                    onToast(`Cycle complete (${res?.cycle?.actions?.length ?? 0} actions)`);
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

            {botDetail?.open_positions?.length > 0 && (
              <ListSection title={`Paper positions (${botDetail.open_positions.length})`}>
                {botDetail.open_positions.map((p: any, i: number) => (
                  <ListRow
                    key={p.id || i}
                    title={p.symbol || p.market || 'Position'}
                    description={`${p.side || 'LONG'} @ ${p.entry_price}`}
                    detail={`$${Number(p.size_usd || 0).toFixed(1)}`}
                  />
                ))}
              </ListSection>
            )}
          </>
        )}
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

        {toolLoading && <div style={{ fontSize: 14, color: 'var(--color-foreground-muted)' }}>Scanning live feeds…</div>}

        {toolData?.classified && (
          <ListSection title="Wallet classification">
            <pre className="t3-pre">{JSON.stringify(toolData.classified, null, 2)}</pre>
          </ListSection>
        )}

        {toolData?.audit && (
          <ListSection title="Audit verdict">
            <pre className="t3-pre">{JSON.stringify(toolData.audit, null, 2)}</pre>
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
