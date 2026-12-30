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

const QUICK_COMMANDS = [
  'KPORT',
  'KDISC',
  'KSTOCK',
  'SCOM KVAL',
  'EQTY KPROJ',
  'KCOMP',
  'KNEWS',
  'PINE',
  'MON',
  'PIT',
  'CONE',
  'LRL',
  'OVOL',
  'VCP',
  'PROP',
  'PLAYBOOK',
  'OPENTAPE',
  'AUTOPSY',
  'KILLSW',
  'WALL',
  'MORN',
  'MAJORS',
  'PMBOT',
  'SPLIT',
  'TAILNO',
  'MEME',
];
const COPILOT_PROMPTS = [
  'Portfolio risk summary',
  'Analyze my open positions',
  'MT5 bot fleet health',
  'Today macro outlook',
];

export function ComposerSheet({
  open,
  onClose,
  api,
  initialPrompt,
  onOpenChart,
}: {
  open: boolean;
  onClose: () => void;
  api: JervisApiClient;
  initialPrompt?: { mode: 'command' | 'copilot'; text: string } | null;
  onOpenChart?: (symbol: string) => void;
}) {
  const [mode, setMode] = useState<'command' | 'copilot'>('command');
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [suggestions, setSuggestions] = useState<any[]>([]);
  const [entries, setEntries] = useState<Entry[]>([
    {
      id: 0,
      role: 'assistant',
      kind: 'markdown',
      data: 'Type any ticker (`XAUUSD`, `PINE`, `BTCUSDT PINE`, `NVDA OVOL`, `AUTOPSY`), tap a quick command above, or switch to **Ask Jervis**.',
    },
  ]);
  const endRef = useRef<HTMLDivElement | null>(null);
  const handledPromptRef = useRef<string>('');

  useEffect(() => {
    if (!open) return;
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [open, entries, busy]);

  // Live Bloomberg `<GO>` autocomplete as you type in Command mode
  useEffect(() => {
    if (!open || mode !== 'command' || input.trim().length < 2) {
      setSuggestions([]);
      return;
    }
    let cancelled = false;
    const t = window.setTimeout(async () => {
      try {
        const res = await api.getAutocomplete(input.trim());
        if (!cancelled && Array.isArray(res?.items)) {
          setSuggestions(res.items.slice(0, 5));
        }
      } catch {
        if (!cancelled) setSuggestions([]);
      }
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(t);
    };
  }, [api, input, mode, open]);

  const submit = async (raw?: string, overrideMode?: 'command' | 'copilot') => {
    const activeMode = overrideMode ?? mode;
    const text = (raw ?? input).trim();
    if (!text || busy) return;
    setInput('');
    setSuggestions([]);
    setBusy(true);
    setEntries((prev) => [...prev, { id: Date.now(), role: 'user', text }]);
    try {
      let kind: StructuredKind = 'generic';
      let data: any = null;

      if (activeMode === 'copilot') {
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
        const up = text.toUpperCase().replace(/\s+/g, ' ').trim();
        const toks = up.split(' ');
        const first = toks[0] || '';
        const last = toks[toks.length - 1] || '';
        const hasTwo = toks.length >= 2;
        const symFns = ['MON', 'VCP', 'BOOK', 'BIG', 'VAP', 'HVT', 'BETA', 'SEAG', 'CALC', 'OVOL', 'VOLSURF', 'CONE', 'KRONOS', 'ANALOG', 'LRL', 'IFVG', 'PINE', 'PINETS', 'SCAN6'];
        const symArg = hasTwo
          ? symFns.includes(first)
            ? toks[1]
            : first
          : '';
        const fnKey = hasTwo && symFns.includes(last) ? last : first;

        if (up === 'MORN' || up === 'MORNING') {
          const r = await api.getMorningSheet();
          kind = 'markdown';
          data = r.markdown || r;
        } else if (up === 'WALL') {
          kind = 'wall';
          data = await api.getWallStatus();
        } else if (fnKey === 'PINE' || fnKey === 'PINETS' || fnKey === 'SCAN6') {
          kind = 'pine';
          data = await api.getSuitePine(symArg || undefined, 'M15');
        } else if (up === 'AUTOPSY' || up === 'COACH') {
          kind = 'autopsy';
          data = await api.getCoachAutopsy();
        } else if (up === 'KILLSW' || up === 'KILLSWITCH') {
          kind = 'kill_switches';
          data = await api.getWallKillSwitches();
        } else if (fnKey === 'MON' || fnKey === 'MONITOR') {
          kind = 'mon';
          data = await api.getSuiteMon(symArg || 'ALL');
        } else if (fnKey === 'BOOK' || fnKey === 'BIG') {
          kind = 'book';
          data = await api.getSuiteBook(symArg || 'BTCUSDT');
        } else if (fnKey === 'VAP') {
          kind = 'vap';
          data = await api.getSuiteVap(symArg || 'BTCUSDT');
        } else if (fnKey === 'OVOL' || fnKey === 'VOLSURF') {
          kind = 'ovol';
          data = await api.getSuiteOvol(symArg || 'SPY');
        } else if (fnKey === 'PIT') {
          kind = 'pit';
          data = await api.getSuitePit();
        } else if (fnKey === 'PROP') {
          kind = 'prop';
          data = await api.getSuiteProp();
        } else if (fnKey === 'VCP') {
          kind = 'vcp';
          data = await api.getSuiteVcp(symArg || 'ALL');
        } else if (fnKey === 'PLAYBOOK' || fnKey === 'ORB') {
          kind = 'playbook';
          data = await api.getSuitePlaybook();
        } else if (fnKey === 'OPENTAPE') {
          kind = 'opentape';
          data = await api.getSuiteOpentape(false);
        } else if (fnKey === 'LRL' || fnKey === 'IFVG') {
          kind = 'lrl';
          data = await api.getLrlIfvg(symArg || 'NAS100', 'M15');
        } else if (fnKey === 'CONE' || fnKey === 'KRONOS') {
          kind = 'cone';
          data = await api.getSuiteCone(symArg || 'BTCUSDT');
        } else if (fnKey === 'ANALOG') {
          kind = 'analog';
          data = await api.getSuiteAnalog(symArg || 'BTCUSDT');
        } else if (fnKey === 'CALC') {
          kind = 'calc';
          data = await api.getSuiteCalc({ symbol: symArg || 'BTCUSDT' });
        } else if (fnKey === 'HVT') {
          kind = 'generic';
          data = await api.getSuiteHvt(symArg || 'BTCUSDT');
        } else if (fnKey === 'BETA') {
          kind = 'generic';
          data = await api.getSuiteBeta(symArg || 'ETHUSDT');
        } else if (fnKey === 'SEAG') {
          kind = 'generic';
          data = await api.getSuiteSeag(symArg || 'BTCUSDT');
        } else if (up === 'SPLIT' || up === 'SPLITTRIM') {
          kind = 'split_trim';
          data = await api.getPolySplitTrim();
        } else if (up === 'TAILNO' || up === 'TAIL') {
          kind = 'tail_no';
          data = await api.getPolyTailNo();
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

  // Auto-run cross-screen Copilot prompts (e.g. from Home "AI Brief" or News "Copilot Impact")
  useEffect(() => {
    if (!open || !initialPrompt?.text) return;
    const key = `${initialPrompt.mode}:${initialPrompt.text}`;
    if (handledPromptRef.current === key) return;
    handledPromptRef.current = key;
    setMode(initialPrompt.mode);
    void submit(initialPrompt.text, initialPrompt.mode);
  }, [open, initialPrompt]);

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={mode === 'command' ? 'Terminal Command' : 'Ask Jervis'}
      stickyTop={
        <>
          <SegmentedControl
            value={mode}
            onChange={setMode}
            options={[
              { id: 'command', label: 'Command <GO>' },
              { id: 'copilot', label: 'Ask Jervis' },
            ]}
          />
          {mode === 'command' ? (
            <div className="t3-chips">
              {QUICK_COMMANDS.map((cmd) => (
                <button key={cmd} type="button" className="t3-chip t3-mono" onClick={() => submit(cmd)}>
                  {cmd}
                </button>
              ))}
            </div>
          ) : (
            <div className="t3-chips">
              {COPILOT_PROMPTS.map((prompt) => (
                <button key={prompt} type="button" className="t3-chip" onClick={() => submit(prompt, 'copilot')}>
                  {prompt}
                </button>
              ))}
            </div>
          )}
        </>
      }
      footer={
        <div style={{ display: 'flex', flexDirection: 'column' }}>
          {/* Live Bloomberg Autocomplete Bar */}
          {suggestions.length > 0 && (
            <div
              style={{
                borderTop: '0.5px solid var(--color-separator)',
                background: 'var(--color-card)',
                padding: '4px 10px',
                display: 'flex',
                flexDirection: 'column',
                gap: 2,
              }}
            >
              {suggestions.map((item, idx) => (
                <button
                  key={`${item.code}-${idx}`}
                  type="button"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 8,
                    padding: '6px 6px',
                    borderRadius: 10,
                    textAlign: 'left',
                    fontSize: 12.5,
                  }}
                  onClick={() => {
                    if (item.kind === 'SECURITY' && onOpenChart) {
                      setInput('');
                      setSuggestions([]);
                      onOpenChart(item.code);
                    } else {
                      void submit(item.command || item.code, 'command');
                    }
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
                    <span className="t3-pill t3-pill-info">{item.badge}</span>
                    <span className="t3-mono" style={{ fontWeight: 600 }}>{item.code}</span>
                    <span style={{ color: 'var(--color-foreground-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {item.label}
                    </span>
                  </div>
                  {item.price != null && (
                    <span className="t3-mono" style={{ fontSize: 11.5, color: Number(item.change_pct ?? 0) >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                      {item.price}
                    </span>
                  )}
                </button>
              ))}
            </div>
          )}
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
                placeholder={mode === 'command' ? 'XAUUSD, WALL, MORN, DES…' : 'Ask about positions, risk, news…'}
                autoCapitalize="off"
                autoCorrect="off"
              />
              <button type="submit" className="t3-composer-send" disabled={busy || !input.trim()} aria-label="Send">
                <ArrowUp size={15} strokeWidth={2.4} />
              </button>
            </div>
          </form>
        </div>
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
