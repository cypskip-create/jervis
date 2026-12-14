import React from 'react';

export type StructuredKind =
  | 'wall'
  | 'majors'
  | 'macro'
  | 'deploy'
  | 'markdown'
  | 'poly_wallet'
  | 'meme_audit'
  | 'poly_board'
  | 'meme_scan'
  | 'bots_lab'
  | 'generic';

function humanizeKey(k: string): string {
  return k
    .replace(/_/g, ' ')
    .replace(/\bpct\b/gi, '%')
    .replace(/\busd\b/gi, 'USD')
    .replace(/\bmt5\b/gi, 'MT5')
    .replace(/\bhmm\b/gi, 'HMM')
    .replace(/\bcvar\b/gi, 'CVaR')
    .replace(/\boi\b/gi, 'OI')
    .replace(/\bhl\b/gi, 'HL')
    .replace(/\bvix\b/gi, 'VIX')
    .replace(/\bvrp\b/gi, 'VRP')
    .replace(/\bcot\b/gi, 'COT')
    .replace(/\broi\b/gi, 'ROI')
    .replace(/\bpnl\b/gi, 'P&L')
    .replace(/\b\w/g, (m) => m.toUpperCase());
}

function fmtScalar(v: any): string {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) return '—';
    if (Math.abs(v) >= 1000) return v.toLocaleString('en-US', { maximumFractionDigits: 2 });
    return Number.isInteger(v) ? String(v) : v.toFixed(Math.abs(v) < 1 ? 4 : 2);
  }
  return String(v);
}

/** Inline bold/code formatter for Markdown text */
function renderInlineMd(text: string): React.ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return (
        <strong key={idx} style={{ color: 'var(--color-foreground)', fontWeight: 600 }}>
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith('`') && part.endsWith('`')) {
      return (
        <code
          key={idx}
          className="t3-mono"
          style={{
            background: 'var(--color-grouped-card)',
            padding: '1px 5px',
            borderRadius: 5,
            fontSize: '0.92em',
          }}
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

/** Clean native Markdown renderer (Morning Sheet, AskB Copilot, text briefings) */
export function MarkdownView({ markdown }: { markdown: string }) {
  const lines = String(markdown || '').split(/\r?\n/);
  const blocks: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const line = raw.trim();
    if (!line) {
      i++;
      continue;
    }

    // Markdown table
    if (line.startsWith('|') && i + 1 < lines.length && lines[i + 1].trim().startsWith('|')) {
      const headers = line
        .split('|')
        .map((c) => c.trim())
        .filter(Boolean);
      i += 2; // skip header + separator
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        const cols = lines[i]
          .trim()
          .split('|')
          .map((c) => c.trim())
          .filter(Boolean);
        if (cols.length) rows.push(cols);
        i++;
      }
      blocks.push(
        <div key={`tbl-${i}`} className="t3-md-table-wrap">
          <table className="t3-md-table t3-mono">
            <thead>
              <tr>
                {headers.map((h, hi) => (
                  <th key={hi}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {r.map((c, ci) => (
                    <td key={ci}>{renderInlineMd(c)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    if (/^---+$/.test(line)) {
      blocks.push(<hr key={`hr-${i}`} className="t3-md-hr" />);
    } else if (line.startsWith('# ')) {
      blocks.push(
        <div key={`h1-${i}`} className="t3-md-h1">
          {renderInlineMd(line.slice(2))}
        </div>
      );
    } else if (line.startsWith('## ')) {
      blocks.push(
        <div key={`h2-${i}`} className="t3-md-h2">
          {renderInlineMd(line.slice(3))}
        </div>
      );
    } else if (line.startsWith('### ')) {
      blocks.push(
        <div key={`h3-${i}`} className="t3-md-h3">
          {renderInlineMd(line.slice(4))}
        </div>
      );
    } else if (/^[-*•]\s+/.test(line)) {
      blocks.push(
        <div key={`li-${i}`} className="t3-md-li">
          <span style={{ color: 'var(--color-primary-text)' }}>•</span>
          <span>{renderInlineMd(line.replace(/^[-*•]\s+/, ''))}</span>
        </div>
      );
    } else {
      blocks.push(
        <p key={`p-${i}`} className="t3-md-p">
          {renderInlineMd(line)}
        </p>
      );
    }
    i++;
  }

  return <div className="t3-md">{blocks}</div>;
}

/** Deterministic Risk Wall (WALL) */
function WallView({ data }: { data: any }) {
  const killed = !!data?.kill_file_present;
  const rules = data?.rules || {};
  const ladder: any[] = Array.isArray(data?.ladder_definitions) ? data.ladder_definitions : [];
  const strategies = data?.strategy_rungs || data?.strategies || {};

  const ruleRows: [string, string][] = [
    ['Max Spread Multiple', `${rules.max_spread_multiple ?? 5}× normal`],
    ['Stale Feed Block', `${Math.round((rules.max_stale_bar_seconds ?? 900) / 60)} min`],
    ['DD Pause vs Backtest', `${rules.max_drawdown_vs_backtest_mult ?? 1.5}×`],
    ['Daily Loss Cap', `${rules.max_daily_loss_pct ?? 2}%`],
    ['Daily Profit Lock', rules.daily_profit_goal_lock_pct ? `${rules.daily_profit_goal_lock_pct}%` : 'Disabled'],
    ['HMM Stress Halt', `${Math.round((rules.max_hmm_stress_prob ?? 0.85) * 100)}%`],
    ['Max Marginal CVaR', `${rules.max_marginal_cvar_pct ?? 3}%`],
    ['Live MT5 EAs Insulated', data?.apply_to_live_mt5_eas ? 'No (Guarded)' : 'Yes (Protected)'],
  ];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div>
            <div className="t3-struct-title">Deterministic Risk Wall</div>
            <div className="t3-struct-sub">
              {killed ? 'KILL sentinel active — isolated desks halted' : 'Non-AI hard safety rules armed'}
            </div>
          </div>
          <span className={`t3-pill ${killed ? 't3-pill-neg' : 't3-pill-pos'}`}>
            {killed ? 'KILLED' : 'ARMED'}
          </span>
        </div>
        <div className="t3-kv-grid">
          {ruleRows.map(([k, v]) => (
            <div key={k} className="t3-kv-cell">
              <span className="t3-kv-k">{k}</span>
              <span className="t3-kv-v t3-mono">{v}</span>
            </div>
          ))}
        </div>
      </div>

      {ladder.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">5-Rung Graduation Ladder</div>
            <span className="t3-pill t3-pill-info">GO LIVE Gate</span>
          </div>
          <div className="t3-struct-list">
            {ladder.map((step: any, i: number) => (
              <div key={i} className="t3-struct-item">
                <div style={{ minWidth: 0 }}>
                  <div className="t3-struct-title">
                    Rung {step.rung ?? i + 1} · {humanizeKey(String(step.code || step.name || ''))}
                  </div>
                  {step.description && <div className="t3-struct-sub">{step.description}</div>}
                </div>
                <span className={`t3-pill ${Number(step.rung ?? i + 1) >= 4 ? 't3-pill-warn' : 't3-pill-neutral'}`}>
                  {Number(step.rung ?? i + 1) >= 4 ? 'LIVE' : 'PAPER'}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {strategies && typeof strategies === 'object' && Object.keys(strategies).length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Strategy Ladder Assignments</div>
          </div>
          <div className="t3-struct-list">
            {Object.entries(strategies).map(([name, rung]: [string, any]) => (
              <div key={name} className="t3-struct-item">
                <span className="t3-struct-title">{name}</span>
                <span className="t3-pill t3-pill-neutral t3-mono">
                  {typeof rung === 'object' ? `Rung ${rung.rung ?? '—'}` : String(rung)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** Crypto Majors Pro 3-Engine Live Scan (MAJORS) */
function CryptoMajorsView({ data }: { data: any }) {
  const arbs: any[] = data?.funding_arb_opportunities || [];
  const sigs: any[] = data?.directional_signals || [];
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div>
            <div className="t3-struct-title">Cross-Venue Funding Arbitrage</div>
            <div className="t3-struct-sub">
              Hyperliquid ({data?.sources?.hyperliquid || 'live'}) vs Binance ({data?.sources?.binance || 'live'})
            </div>
          </div>
          <span className="t3-pill t3-pill-info">{arbs.length} pairs</span>
        </div>
        <div className="t3-struct-list">
          {arbs.length === 0 ? (
            <div className="t3-struct-item">
              <span className="t3-struct-sub">No funding spreads above threshold right now.</span>
            </div>
          ) : (
            arbs.map((o, i) => (
              <div key={i} className="t3-struct-item">
                <div style={{ minWidth: 0 }}>
                  <div className="t3-struct-title t3-mono">
                    {o.coin} · ${Number(o.mark_px || 0).toLocaleString()}
                  </div>
                  <div className="t3-struct-sub t3-mono">
                    HL {o.hl_funding_ann_pct}% · Bin {o.binance_funding_ann_pct ?? '—'}% · Spread {o.spread_ann_pct}%
                  </div>
                </div>
                <span
                  className={`t3-pill ${
                    String(o.action || '').includes('NONE') || String(o.action || '').includes('FLAT')
                      ? 't3-pill-neutral'
                      : 't3-pill-pos'
                  }`}
                >
                  {String(o.action || 'WATCH').replace(/_/g, ' ')}
                </span>
              </div>
            ))
          )}
        </div>
      </div>

      {sigs.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">OI Cascade &amp; Vol-Targeted TSMOM</div>
          </div>
          <div className="t3-struct-list">
            {sigs.map((s, i) => {
              const dir = String(s.direction || 'FLAT').toUpperCase();
              return (
                <div key={i} className="t3-struct-item">
                  <div style={{ minWidth: 0 }}>
                    <div className="t3-struct-title t3-mono">
                      {s.symbol} · ${Number(s.price || 0).toLocaleString()}
                    </div>
                    <div className="t3-struct-sub t3-mono">
                      TSMOM {s.tsmom_blend} · Vol {s.vol_ann_pct}% · HMM {s.hmm_state} · 5m OI {s.oi_delta_5m_pct}%
                    </div>
                  </div>
                  <span className={`t3-pill ${dir === 'LONG' ? 't3-pill-pos' : dir === 'SHORT' ? 't3-pill-neg' : 't3-pill-neutral'}`}>
                    {dir}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

/** Institutional Macro Snapshot (COT / VIXC / FUND / 13F) */
function InstitutionalMacroView({ data }: { data: any }) {
  const vix = data?.vix_curve || {};
  const curve = vix.curve || {};
  const vrp = vix.vrp || {};
  const cot: any[] = data?.cot?.contracts || [];
  const funding: any[] = data?.crypto_funding?.assets || [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div>
            <div className="t3-struct-title">Cboe VIX Term Structure &amp; VRP</div>
            <div className="t3-struct-sub">Structure: {vix.structure || 'NORMAL'}</div>
          </div>
          <span className={`t3-pill ${String(vix.structure || '').includes('BACKWARD') ? 't3-pill-neg' : 't3-pill-pos'}`}>
            VIX {curve.VIX ?? '—'}
          </span>
        </div>
        <div className="t3-kv-grid">
          <div className="t3-kv-cell">
            <span className="t3-kv-k">VIX9D / VIX</span>
            <span className="t3-kv-v t3-mono">
              {curve.VIX9D ?? '—'} / {curve.VIX ?? '—'}
            </span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">VIX3M / VIX6M</span>
            <span className="t3-kv-v t3-mono">
              {curve.VIX3M ?? '—'} / {curve.VIX6M ?? '—'}
            </span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">VRP Spread</span>
            <span className="t3-kv-v t3-mono">{vrp.vol_spread_pts ?? 0} pts</span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">VRP Regime</span>
            <span className="t3-kv-v">{vrp.regime || vix.signal || '—'}</span>
          </div>
        </div>
      </div>

      {funding.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Crypto Perp Funding Rates</div>
          </div>
          <div className="t3-struct-list">
            {funding.map((f, i) => (
              <div key={i} className="t3-struct-item">
                <div className="t3-struct-title t3-mono">{f.symbol}</div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span className="t3-mono" style={{ fontSize: 12, fontWeight: 600 }}>
                    {f.mean_ann_pct}%/yr
                  </span>
                  <span className="t3-pill t3-pill-neutral">{f.regime}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {cot.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">CFTC COT Leveraged Funds</div>
          </div>
          <div className="t3-struct-list">
            {cot.map((c, i) => (
              <div key={i} className="t3-struct-item">
                <div>
                  <div className="t3-struct-title">{c.asset}</div>
                  <div className="t3-struct-sub t3-mono">
                    Net {Number(c.net_contracts || 0).toLocaleString()} · 3Y Pct {c.pct_3y}%
                  </div>
                </div>
                <span
                  className={`t3-pill ${
                    String(c.signal || '').includes('LONG') || String(c.signal || '').includes('BULL')
                      ? 't3-pill-pos'
                      : String(c.signal || '').includes('SHORT') || String(c.signal || '').includes('BEAR')
                        ? 't3-pill-neg'
                        : 't3-pill-neutral'
                  }`}
                >
                  {c.signal}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** Multi-Venue Deployment Blueprint (DEPLOY) */
function DeploymentBlueprintView({ data }: { data: any }) {
  const rails: any[] = Array.isArray(data?.rails) ? data.rails : Array.isArray(data) ? data : [];
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {rails.map((r, i) => {
        const envEntries = Object.entries(r.env_readiness || {});
        return (
          <div key={i} className="t3-struct-card">
            <div className="t3-struct-head">
              <div>
                <div className="t3-struct-title">{r.bot_family || r.name}</div>
                <div className="t3-struct-sub">{r.deployment_venue}</div>
              </div>
              <span className={`t3-pill ${r.ready_for_live ? 't3-pill-pos' : 't3-pill-warn'}`}>
                {r.current_mode || (r.ready_for_live ? 'READY' : 'PAPER')}
              </span>
            </div>
            <div className="t3-kv-grid">
              <div className="t3-kv-cell">
                <span className="t3-kv-k">Recommended VPS</span>
                <span className="t3-kv-v">{r.recommended_vps || '—'}</span>
              </div>
              <div className="t3-kv-cell">
                <span className="t3-kv-k">Credentials</span>
                <span className="t3-kv-v t3-mono">
                  {envEntries.length > 0
                    ? envEntries.map(([k, ok]) => `${k}: ${ok ? 'SET' : 'NO'}`).join(' · ')
                    : 'Active'}
                </span>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Polymarket Wallet Forensics Classification */
function PolyWalletAuditView({ data }: { data: any }) {
  const eligible = !!data?.copy_eligible;
  const metrics = data?.metrics || data?.stats || {};
  const entries = Object.entries(metrics).length
    ? Object.entries(metrics)
    : Object.entries(data || {}).filter(([k, v]) => typeof v !== 'object' && !['ok', 'wallet', 'archetype', 'copy_eligible', 'reason'].includes(k));
  return (
    <div className="t3-struct-card">
      <div className="t3-struct-head">
        <div style={{ minWidth: 0 }}>
          <div className="t3-struct-title">{data?.archetype || 'Wallet Forensics'}</div>
          <div className="t3-struct-sub t3-mono">
            {data?.wallet ? `${String(data.wallet).slice(0, 12)}…${String(data.wallet).slice(-6)}` : ''}
          </div>
        </div>
        <span className={`t3-pill ${eligible ? 't3-pill-pos' : 't3-pill-neg'}`}>
          {eligible ? 'Copy OK' : 'Skip'}
        </span>
      </div>
      {data?.reason && (
        <div style={{ padding: '8px 12px', fontSize: 12, color: 'var(--color-foreground-secondary)', borderBottom: '0.5px solid var(--color-separator)' }}>
          {data.reason}
        </div>
      )}
      {entries.length > 0 && (
        <div className="t3-kv-grid">
          {entries.slice(0, 10).map(([k, v]) => (
            <div key={k} className="t3-kv-cell">
              <span className="t3-kv-k">{humanizeKey(k)}</span>
              <span className="t3-kv-v t3-mono">{fmtScalar(v)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Memecoin 12-Point Anti-Rug & Jupiter Audit */
function MemecoinAuditView({ data }: { data: any }) {
  const sec = data?.security || {};
  const jup = data?.jupiter_quote || {};
  const safe = !!sec.safe;
  const flags: string[] = Array.isArray(sec.flags) ? sec.flags : Array.isArray(sec.risk_flags) ? sec.risk_flags : [];
  const checks = Object.entries(sec).filter(([k, v]) => typeof v !== 'object' && !['safe', 'flags', 'risk_flags'].includes(k));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div>
            <div className="t3-struct-title">12-Point Security &amp; Liquidity Audit</div>
            <div className="t3-struct-sub t3-mono">
              {data?.chain ? `${String(data.chain).toUpperCase()} · ` : ''}
              {data?.address ? `${String(data.address).slice(0, 10)}…` : ''}
            </div>
          </div>
          <span className={`t3-pill ${safe ? 't3-pill-pos' : 't3-pill-neg'}`}>
            {safe ? 'SAFE' : 'BLOCKED'}
          </span>
        </div>
        <div className="t3-kv-grid">
          {checks.slice(0, 8).map(([k, v]) => (
            <div key={k} className="t3-kv-cell">
              <span className="t3-kv-k">{humanizeKey(k)}</span>
              <span className="t3-kv-v t3-mono">{fmtScalar(v)}</span>
            </div>
          ))}
          {jup && Object.keys(jup).length > 0 && (
            <>
              <div className="t3-kv-cell">
                <span className="t3-kv-k">Jupiter Routable</span>
                <span className="t3-kv-v">{jup.routable ? 'Yes' : 'No'}</span>
              </div>
              <div className="t3-kv-cell">
                <span className="t3-kv-k">Jupiter Price Impact</span>
                <span className="t3-kv-v t3-mono">
                  {jup.price_impact_pct != null ? `${jup.price_impact_pct}%` : '—'}
                </span>
              </div>
            </>
          )}
        </div>
      </div>

      {flags.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Detected Risk Flags ({flags.length})</div>
          </div>
          <div className="t3-struct-list">
            {flags.map((f, i) => (
              <div key={i} className="t3-struct-item">
                <span style={{ fontSize: 12, color: 'var(--color-danger-foreground)' }}>{f}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** Generic structured data renderer — NEVER dumps raw JSON syntax! */
function GenericDataView({ data }: { data: any }) {
  if (data === null || data === undefined) {
    return <div className="t3-struct-card"><div className="t3-struct-head"><span className="t3-struct-sub">No data returned.</span></div></div>;
  }
  if (typeof data === 'string') {
    return <MarkdownView markdown={data} />;
  }
  if (Array.isArray(data)) {
    return (
      <div className="t3-struct-card">
        <div className="t3-struct-list">
          {data.slice(0, 20).map((item, i) => {
            if (item && typeof item === 'object') {
              const title = item.display_name || item.name || item.symbol || item.title || item.coin || item.bot_id || item.question || `Item ${i + 1}`;
              const subPairs = Object.entries(item)
                .filter(([k, v]) => typeof v !== 'object' && !['display_name', 'name', 'symbol', 'title', 'coin', 'bot_id', 'question'].includes(k))
                .slice(0, 4)
                .map(([k, v]) => `${humanizeKey(k)}: ${fmtScalar(v)}`)
                .join(' · ');
              return (
                <div key={i} className="t3-struct-item">
                  <div style={{ minWidth: 0 }}>
                    <div className="t3-struct-title">{String(title)}</div>
                    {subPairs && <div className="t3-struct-sub t3-mono">{subPairs}</div>}
                  </div>
                </div>
              );
            }
            return (
              <div key={i} className="t3-struct-item">
                <span className="t3-struct-title">{fmtScalar(item)}</span>
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  // Extract headline fields, scalar KV pairs, and top nested arrays/objects
  const payload = data.payload && typeof data.payload === 'object' ? data.payload : data.data && typeof data.data === 'object' ? data.data : data;
  const title = data.title || payload.title || data.function || '';
  const summary = data.summary || payload.summary || '';
  const markdown = data.markdown || payload.markdown || '';

  const scalars: [string, any][] = [];
  const collections: [string, any][] = [];

  for (const [k, v] of Object.entries(payload)) {
    if (['ok', 'title', 'summary', 'markdown', 'bars', 'sparkline'].includes(k)) continue;
    if (v === null || v === undefined || typeof v !== 'object') {
      scalars.push([k, v]);
    } else if (Array.isArray(v) && v.length > 0) {
      collections.push([k, v]);
    } else if (!Array.isArray(v) && Object.keys(v).length > 0) {
      collections.push([k, v]);
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {(title || summary) && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div>
              {title && <div className="t3-struct-title">{String(title)}</div>}
              {summary && <div className="t3-struct-sub">{String(summary)}</div>}
            </div>
          </div>
          {scalars.length > 0 && (
            <div className="t3-kv-grid">
              {scalars.slice(0, 10).map(([k, v]) => (
                <div key={k} className="t3-kv-cell">
                  <span className="t3-kv-k">{humanizeKey(k)}</span>
                  <span className="t3-kv-v t3-mono">{fmtScalar(v)}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {!title && !summary && scalars.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-kv-grid">
            {scalars.slice(0, 12).map(([k, v]) => (
              <div key={k} className="t3-kv-cell">
                <span className="t3-kv-k">{humanizeKey(k)}</span>
                <span className="t3-kv-v t3-mono">{fmtScalar(v)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {markdown && <MarkdownView markdown={String(markdown)} />}

      {collections.slice(0, 4).map(([k, v]) => (
        <div key={k} className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">{humanizeKey(k)}</div>
            {Array.isArray(v) && <span className="t3-pill t3-pill-neutral">{v.length}</span>}
          </div>
          {Array.isArray(v) ? (
            <div className="t3-struct-list">
              {v.slice(0, 10).map((row: any, idx: number) => {
                if (row && typeof row === 'object') {
                  const rowTitle =
                    row.display_name || row.symbol || row.coin || row.asset || row.bot_id || row.name || row.title || row.question || row.user_name || `Row ${idx + 1}`;
                  const desc = Object.entries(row)
                    .filter(([rk, rv]) => typeof rv !== 'object' && !['display_name', 'symbol', 'coin', 'asset', 'bot_id', 'name', 'title', 'question', 'user_name'].includes(rk))
                    .slice(0, 4)
                    .map(([rk, rv]) => `${humanizeKey(rk)}: ${fmtScalar(rv)}`)
                    .join(' · ');
                  return (
                    <div key={idx} className="t3-struct-item">
                      <div style={{ minWidth: 0 }}>
                        <div className="t3-struct-title">{String(rowTitle)}</div>
                        {desc && <div className="t3-struct-sub t3-mono">{desc}</div>}
                      </div>
                    </div>
                  );
                }
                return (
                  <div key={idx} className="t3-struct-item">
                    <span className="t3-struct-title">{fmtScalar(row)}</span>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="t3-kv-grid">
              {Object.entries(v)
                .filter(([, sv]) => typeof sv !== 'object')
                .slice(0, 8)
                .map(([sk, sv]) => (
                  <div key={sk} className="t3-kv-cell">
                    <span className="t3-kv-k">{humanizeKey(sk)}</span>
                    <span className="t3-kv-v t3-mono">{fmtScalar(sv)}</span>
                  </div>
                ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

export function StructuredOutput({ kind, data }: { kind: StructuredKind; data: any }) {
  if (kind === 'wall') return <WallView data={data} />;
  if (kind === 'majors') return <CryptoMajorsView data={data} />;
  if (kind === 'macro') return <InstitutionalMacroView data={data} />;
  if (kind === 'deploy') return <DeploymentBlueprintView data={data} />;
  if (kind === 'markdown') return <MarkdownView markdown={typeof data === 'string' ? data : data?.markdown || ''} />;
  if (kind === 'poly_wallet') return <PolyWalletAuditView data={data} />;
  if (kind === 'meme_audit') return <MemecoinAuditView data={data} />;
  return <GenericDataView data={data} />;
}
