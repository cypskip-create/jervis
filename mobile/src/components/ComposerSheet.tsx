import React, { useState } from 'react';
import { ArrowUp } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { SegmentedControl, Sheet } from './ui/T3Primitives';

interface Entry {
  id: number;
  role: 'user' | 'assistant';
  text: string;
}

const QUICK_COMMANDS = ['MORN', 'WALL', 'BOTSLAB', 'MAJORS', 'PMBOT', 'MEME', 'COT', 'VIXC', 'DEPLOY'];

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
      text: 'Run any Jervis Terminal function (MORN, WALL, MAJORS, PMBOT, MEME, EURUSD GP) or switch to Copilot to ask about your portfolio.',
    },
  ]);

  const submit = async (raw?: string) => {
    const text = (raw ?? input).trim();
    if (!text || busy) return;
    setInput('');
    setBusy(true);
    setEntries((prev) => [...prev, { id: Date.now(), role: 'user', text }]);
    try {
      let out = '';
      if (mode === 'copilot') {
        const r = await api.askCopilot(text);
        const ans = r?.answer ?? r?.response ?? r;
        out =
          typeof ans === 'string'
            ? ans
            : ans?.markdown || ans?.summary || ans?.text || ans?.body || JSON.stringify(ans, null, 2);
      } else {
        const up = text.toUpperCase();
        if (up === 'MORN' || up === 'MORNING') {
          const r = await api.getMorningSheet();
          out = r.markdown || JSON.stringify(r, null, 2);
        } else if (up === 'WALL') {
          const r = await api.getWallStatus();
          out = JSON.stringify(r, null, 2);
        } else if (up === 'DEPLOY') {
          const r = await api.getDeploymentBlueprint();
          out = JSON.stringify(r.venues || r, null, 2);
        } else {
          const r = await api.runCommand(text);
          out = r.summary || r.markdown || JSON.stringify(r.data || r, null, 2);
        }
      }
      setEntries((prev) => [...prev, { id: Date.now() + 1, role: 'assistant', text: out.slice(0, 4500) }]);
    } catch (e: any) {
      setEntries((prev) => [...prev, { id: Date.now() + 1, role: 'assistant', text: `Error: ${e.message}` }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={mode === 'command' ? 'Terminal Command' : 'Jervis Copilot'}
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
              <ArrowUp size={18} strokeWidth={2.4} />
            </button>
          </div>
        </form>
      }
    >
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

      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        {entries.map((m) =>
          m.role === 'user' ? (
            <div
              key={m.id}
              style={{
                alignSelf: 'flex-end',
                maxWidth: '85%',
                padding: '10px 14px',
                borderRadius: 18,
                background: 'var(--color-grouped-card)',
                fontSize: 14.5,
                fontWeight: 500,
              }}
            >
              {m.text}
            </div>
          ) : (
            <pre key={m.id} className="t3-pre">
              {m.text}
            </pre>
          )
        )}
        {busy && <div style={{ fontSize: 13, color: 'var(--color-foreground-muted)', paddingLeft: 4 }}>Running…</div>}
      </div>
    </Sheet>
  );
}
