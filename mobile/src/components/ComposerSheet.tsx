import React, { useEffect, useRef, useState } from 'react';
import { ArrowUp } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { StructuredKind, StructuredOutput } from './StructuredOutput';
import { SegmentedControl, Sheet } from './ui/T3Primitives';

interface Entry {
  id: number;
  role: 'user' | 'assistant';
  kind?: StructuredKind;
  data?: any;
  text?: string;
}

const QUICK_COMMANDS = ['WALL', 'MORN', 'MAJORS', 'BOTSLAB', 'PMBOT', 'MEME', 'COT', 'VIXC', 'DEPLOY'];

export function ComposerSheet({
  open,
  onClose,
  api,
}: {
  open: boolean;
  onClose: () => void;
  api: JervisApiClient;
}) {
  const [mode, setMode] = useState<'command' | 'copilot'>('command');
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [entries, setEntries] = useState<Entry[]>([
    {
      id: 0,
      role: 'assistant',
      kind: 'markdown',
      data: 'Tap a quick command above or type any Jervis function (`WALL`, `MORN`, `MAJORS`, `COT`, `EURUSD GP`), or switch to **Ask Copilot**.',
    },
  ]);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [entries, busy]);

  const submit = async (raw?: string) => {
    const text = (raw ?? input).trim();
    if (!text || busy) return;
    setInput('');
    setBusy(true);
    setEntries((prev) => [...prev, { id: Date.now(), role: 'user', text }]);
    try {
      let kind: StructuredKind = 'generic';
      let data: any = null;

      if (mode === 'copilot') {
        const r = await api.askCopilot(text);
        const ans = r?.answer ?? r?.response ?? r;
        if (typeof ans === 'string') {
          kind = 'markdown';
          data = ans;
        } else if (ans?.markdown || ans?.summary || ans?.text || ans?.body) {
          kind = 'markdown';
          data = ans.markdown || ans.summary || ans.text || ans.body;
        } else {
          kind = 'generic';
          data = ans;
        }
      } else {
        const up = text.toUpperCase();
        if (up === 'MORN' || up === 'MORNING') {
          const r = await api.getMorningSheet();
          kind = 'markdown';
          data = r.markdown || r;
        } else if (up === 'WALL') {
          kind = 'wall';
          data = await api.getWallStatus();
        } else if (up === 'MAJORS' || up === 'CRYPTOBOT' || up === 'FUNDARB') {
          kind = 'majors';
          data = await api.scanCryptoMajors();
        } else if (up === 'COT' || up === 'VIXC' || up === 'FUND' || up === '13F') {
          kind = 'macro';
          data = await api.getInstitutionalSnapshot();
        } else if (up === 'DEPLOY' || up === 'BLUEPRINT') {
          kind = 'deploy';
          data = await api.getDeploymentBlueprint();
        } else if (up === 'BOTSLAB' || up === 'LAB') {
          kind = 'generic';
          const lab = await api.getBotsLabStatus();
          data = {
            title: `Isolated Bots Lab (${lab.running_count ?? 0}/${lab.count ?? 0} Running)`,
            summary: 'All isolated paper bots — live MT5 EAs remain untouched.',
            bots: (lab.bots || []).map((b: any) => ({
              display_name: b.display_name || b.bot_id,
              status: b.running ? 'RUNNING' : 'IDLE',
              open: b.open_positions_count ?? 0,
              equity_usd: b.equity_usd,
              realized_pnl: b.realized_pnl_usd,
              unrealized_pnl: b.unrealized_pnl_usd,
            })),
          };
        } else if (up === 'PMBOT' || up === 'WHALES') {
          const r = await api.getPolyLeaderboard(10);
          kind = 'generic';
          data = {
            title: 'Polymarket Top Whales (Data API v2)',
            summary: `${r.copy_eligible_count ?? 0} copy-eligible directional traders`,
            traders: (r.traders || []).map((t: any) => ({
              name: t.user_name || t.username || String(t.wallet || t.address || '').slice(0, 10),
              archetype: t.archetype || 'TRADER',
              roi_pct: `${Number(t.roi_pct || 0).toFixed(1)}%`,
              copy: t.copy_eligible ? 'YES' : 'SKIP',
            })),
          };
        } else if (up === 'MEME' || up === 'MEMEBOT') {
          const r = await api.scanMemecoins(10);
          kind = 'generic';
          data = {
            title: 'Memecoin Radar (12-Pt Anti-Rug + Jupiter)',
            summary: `${r.passed_count ?? 0} passed · ${r.blocked_rug_count ?? 0} rugs blocked`,
            candidates: (r.candidates || []).map((c: any) => ({
              symbol: `${c.symbol || c.name} (${c.chain})`,
              narrative: c.narrative_category || c.narrative?.category || 'MEME',
              liquidity_usd: c.liquidity_usd,
              score: c.composite_score ?? c.score,
              gate: c.passed_all_gates ? 'PASS' : c.security?.safe ? 'WATCH' : 'BLOCKED',
            })),
          };
        } else {
          const r = await api.runCommand(text);
          if (r?.markdown) {
            kind = 'markdown';
            data = r.markdown;
          } else {
            kind = 'generic';
            data = r;
          }
        }
      }
      setEntries((prev) => [...prev, { id: Date.now() + 1, role: 'assistant', kind, data }]);
    } catch (e: any) {
      setEntries((prev) => [
        ...prev,
        { id: Date.now() + 1, role: 'assistant', kind: 'markdown', data: `**Error:** ${e.message}` },
      ]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={mode === 'command' ? 'Terminal Command' : 'Jervis Copilot'}
      stickyTop={
        <>
          <SegmentedControl
            value={mode}
            onChange={setMode}
            options={[
              { id: 'command', label: 'Command' },
              { id: 'copilot', label: 'Ask Copilot' },
            ]}
          />
          {mode === 'command' && (
            <div className="t3-chips">
              {QUICK_COMMANDS.map((cmd) => (
                <button key={cmd} type="button" className="t3-chip t3-mono" onClick={() => submit(cmd)}>
                  {cmd}
                </button>
              ))}
            </div>
          )}
        </>
      }
      footer={
        <form
          className="t3-composer-bar"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <div className="t3-composer-pill">
            <input
              className="t3-composer-input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={mode === 'command' ? 'MORN, WALL, XAUUSD GP...' : 'Ask about positions, risk, bots...'}
              autoCapitalize="off"
              autoCorrect="off"
            />
            <button type="submit" className="t3-composer-send" disabled={busy || !input.trim()} aria-label="Send">
              <ArrowUp size={15} strokeWidth={2.4} />
            </button>
          </div>
        </form>
      }
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        {entries.map((m) =>
          m.role === 'user' ? (
            <div
              key={m.id}
              style={{
                alignSelf: 'flex-end',
                maxWidth: '85%',
                padding: '7px 12px',
                borderRadius: 15,
                background: 'var(--color-grouped-card)',
                fontSize: 13,
                fontWeight: 500,
              }}
            >
              {m.text}
            </div>
          ) : (
            <StructuredOutput key={m.id} kind={m.kind || 'generic'} data={m.data} />
          )
        )}
        {busy && <div style={{ fontSize: 12, color: 'var(--color-foreground-muted)', paddingLeft: 4 }}>Running…</div>}
        <div ref={endRef} />
      </div>
    </Sheet>
  );
}
