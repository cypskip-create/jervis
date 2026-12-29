import React, { useState } from 'react';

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
  | 'debate'
  | 'teach'
  | 'fib'
  | 'atm'
  | 'skeptic'
  | 'mon'
  | 'book'
  | 'vap'
  | 'ovol'
  | 'pit'
  | 'prop'
  | 'vcp'
  | 'lrl'
  | 'cone'
  | 'analog'
  | 'playbook'
  | 'opentape'
  | 'calc'
  | 'split_trim'
  | 'tail_no'
  | 'pine'
  | 'autopsy'
  | 'kill_switches'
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
    ['Stepped DD Brake', rules.enable_stepped_dd_brake !== false ? '5%→0.5× · 10%→0.25× · 15%→0×' : 'Off'],
    ['Fat-Finger Guard', `${rules.max_order_size_multiple ?? 3}× median · ${rules.promotion_cooldown_hours ?? 24}h cool`],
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

/** 1. 4-Agent Hedge Fund Committee Debate View */
function DebateView({ data }: { data: any }) {
  const [showPine, setShowPine] = useState(false);
  const [copied, setCopied] = useState(false);
  const d = data?.debate || data?.payload || data || {};
  const verdict = String(d.verdict || 'NO-GO').toUpperCase();
  const side = String(d.side || 'NEUTRAL').toUpperCase();
  const conviction = Math.max(0, Math.min(100, Number(d.conviction_score ?? 0)));
  const bullPts = Number(d.bull_score ?? 0);
  const bearPts = Number(d.bear_score ?? 0);
  const totPts = Math.max(1, bullPts + bearPts);
  const bullPct = Math.round((bullPts / totPts) * 100);
  const plan = d.trade_plan || {};
  const sizing = d.vol_sizing || {};
  const agents = d.agents || {};
  const pine = String(d.pine_script_v6 || '');

  const verdictCls =
    verdict === 'GO' ? 't3-pill-pos' : verdict.includes('SMALL') ? 't3-pill-warn' : 't3-pill-neg';
  const sideColor = side === 'LONG' ? 'var(--color-connected)' : 'var(--color-danger-foreground)';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Verdict Hero */}
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10 }}>
          <div>
            <div className="t3-hero-label">
              {d.symbol || 'Instrument'} · {d.timeframe || 'H1'} Committee Verdict
            </div>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginTop: 3 }}>
              <span className="t3-hero-value" style={{ color: sideColor }}>
                {side}
              </span>
              <span className={`t3-pill ${verdictCls}`}>{verdict}</span>
            </div>
          </div>
          <div style={{ textAlign: 'right' }}>
            <div className="t3-stat-k">Conviction</div>
            <div className="t3-mono" style={{ fontSize: 18, fontWeight: 700 }}>
              {conviction}
              <span style={{ fontSize: 11, fontWeight: 500, color: 'var(--color-foreground-muted)' }}>/100</span>
            </div>
          </div>
        </div>

        {/* Bull vs Bear Tug-of-War Meter */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11 }} className="t3-mono">
            <span style={{ color: 'var(--color-connected)', fontWeight: 600 }}>Bull {bullPts} pts ({bullPct}%)</span>
            <span style={{ color: 'var(--color-danger-foreground)', fontWeight: 600 }}>Bear {bearPts} pts ({100 - bullPct}%)</span>
          </div>
          <div className="t3-split-bar">
            <div style={{ width: `${Math.max(4, Math.min(96, bullPct))}%`, background: 'var(--color-connected)' }} />
            <div style={{ flex: 1, background: 'var(--color-danger-foreground)', opacity: 0.75 }} />
          </div>
        </div>
      </div>

      {/* Execution Trade Plan Ladder */}
      {plan.entry != null && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Execution Levels</div>
            {plan.atr != null && <span className="t3-pill t3-pill-neutral t3-mono">ATR {fmtScalar(plan.atr)}</span>}
          </div>
          <div className="t3-rr-grid">
            <div className="t3-rr-cell">
              <span className="t3-kv-k">Stop (1R)</span>
              <span className="t3-kv-v t3-mono" style={{ color: 'var(--color-danger-foreground)' }}>
                {fmtScalar(plan.stop)}
              </span>
            </div>
            <div className="t3-rr-cell">
              <span className="t3-kv-k">Entry</span>
              <span className="t3-kv-v t3-mono">{fmtScalar(plan.entry)}</span>
            </div>
            <div className="t3-rr-cell">
              <span className="t3-kv-k">TP1 (1.5R)</span>
              <span className="t3-kv-v t3-mono" style={{ color: 'var(--color-connected)' }}>
                {fmtScalar(plan.tp1_1_5r)}
              </span>
            </div>
            <div className="t3-rr-cell">
              <span className="t3-kv-k">TP2 (3.0R)</span>
              <span className="t3-kv-v t3-mono" style={{ color: 'var(--color-connected)' }}>
                {fmtScalar(plan.tp2_3_0r)}
              </span>
            </div>
          </div>
          {plan.invalidation && (
            <div style={{ padding: '8px 12px', fontSize: 11.5, color: 'var(--color-foreground-muted)', borderTop: '0.5px solid var(--color-separator)' }}>
              {plan.invalidation}
            </div>
          )}
        </div>
      )}

      {/* Volatility-Scaled Position Sizing */}
      {sizing.recommended_notional_usd != null && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Volatility-Scaled Sizing</div>
            <span className="t3-pill t3-pill-neutral t3-mono">{sizing.vol_scalar ?? 1}× scalar</span>
          </div>
          <div className="t3-kv-grid">
            <div className="t3-kv-cell">
              <span className="t3-kv-k">Effective Risk</span>
              <span className="t3-kv-v t3-mono">
                {sizing.effective_risk_pct}% (${fmtScalar(sizing.risk_budget_usd)})
              </span>
            </div>
            <div className="t3-kv-cell">
              <span className="t3-kv-k">Rec. Notional</span>
              <span className="t3-kv-v t3-mono">${fmtScalar(sizing.recommended_notional_usd)}</span>
            </div>
            <div className="t3-kv-cell">
              <span className="t3-kv-k">Forecast RV / 1Y Med</span>
              <span className="t3-kv-v t3-mono">
                {sizing.forecast_rv_pct ?? '—'}% / {sizing.median_1y_rv_pct ?? '—'}%
              </span>
            </div>
            <div className="t3-kv-cell">
              <span className="t3-kv-k">Vol Regime</span>
              <span className="t3-kv-v">{sizing.regime || 'NORMAL'}</span>
            </div>
          </div>
        </div>
      )}

      {/* 4 Committee Agent Briefs */}
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div className="t3-struct-title">4-Agent Committee Deliberation</div>
        </div>
        <div className="t3-struct-list">
          {agents.neon_thesis && (
            <div className="t3-agent-block">
              <div className="t3-agent-head">
                <span className="t3-agent-num">1</span>
                <span className="t3-struct-title">Neon · Quant Thesis</span>
              </div>
              <p className="t3-agent-text">{agents.neon_thesis.summary}</p>
            </div>
          )}
          {agents.hydrogen_backtest && (
            <div className="t3-agent-block">
              <div className="t3-agent-head">
                <span className="t3-agent-num">2</span>
                <span className="t3-struct-title">Hydrogen · Walk-Forward &amp; Vol</span>
                {agents.hydrogen_backtest.walk_forward_win_rate != null && (
                  <span className="t3-pill t3-pill-neutral t3-mono" style={{ marginLeft: 'auto' }}>
                    {agents.hydrogen_backtest.walk_forward_win_rate}% WR · {Number(agents.hydrogen_backtest.walk_forward_exp_r ?? 0) >= 0 ? '+' : ''}
                    {agents.hydrogen_backtest.walk_forward_exp_r}R
                  </span>
                )}
              </div>
              <p className="t3-agent-text">{agents.hydrogen_backtest.summary}</p>
            </div>
          )}
          {agents.argon_committee && (
            <div className="t3-agent-block">
              <div className="t3-agent-head">
                <span className="t3-agent-num">3</span>
                <span className="t3-struct-title">Argon · Bull vs Bear vs Risk</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 4 }}>
                <div className="t3-debate-case t3-debate-bull">
                  <span className="t3-debate-tag">BULL</span>
                  <span>{agents.argon_committee.bull_case}</span>
                </div>
                <div className="t3-debate-case t3-debate-bear">
                  <span className="t3-debate-tag">BEAR</span>
                  <span>{agents.argon_committee.bear_case}</span>
                </div>
                <div className="t3-debate-case">
                  <span className="t3-debate-tag">RISK</span>
                  <span>{agents.argon_committee.risk_officer}</span>
                </div>
              </div>
            </div>
          )}
          {agents.carbon_judge && (
            <div className="t3-agent-block">
              <div className="t3-agent-head">
                <span className="t3-agent-num">4</span>
                <span className="t3-struct-title">Carbon · Final Judge</span>
                <span className={`t3-pill ${verdictCls}`} style={{ marginLeft: 'auto' }}>
                  {agents.carbon_judge.verdict || verdict}
                </span>
              </div>
              <p className="t3-agent-text">{agents.carbon_judge.rationale}</p>
            </div>
          )}
        </div>
      </div>

      {/* Collapsible Pine Script v6 Export */}
      {pine && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <button
              type="button"
              className="t3-struct-title"
              style={{ textAlign: 'left', flex: 1 }}
              onClick={() => setShowPine((v) => !v)}
            >
              TradingView Pine Script v6 {showPine ? '▾' : '▸'}
            </button>
            <button
              type="button"
              className="t3-chip"
              onClick={() => {
                navigator.clipboard?.writeText(pine).catch(() => {});
                setCopied(true);
                window.setTimeout(() => setCopied(false), 1800);
              }}
            >
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
          {showPine && (
            <pre
              className="t3-mono"
              style={{
                margin: 0,
                padding: '10px 12px',
                fontSize: 10.5,
                lineHeight: 1.45,
                overflowX: 'auto',
                color: 'var(--color-foreground-secondary)',
              }}
            >
              {pine}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}

/** 2. Teach Mode Structure & Liquidity Markup View */
function TeachView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  if (d.available === false) {
    return (
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <span className="t3-struct-sub">{d.reason || 'Insufficient closed bars for Teach Mode.'}</span>
        </div>
      </div>
    );
  }
  const dir = String(d.supertrend_direction || 'NEUTRAL').toUpperCase();
  const isBull = dir === 'BULLISH';
  const notes: string[] = Array.isArray(d.notes) ? d.notes : [];
  const fvgs: any[] = Array.isArray(d.fvgs) ? d.fvgs : [];
  const sweeps: any[] = Array.isArray(d.sweeps) ? d.sweeps : [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div className="t3-hero-label">SuperTrend(14, 3.0) Structure</div>
            <div
              className="t3-hero-value"
              style={{ color: isBull ? 'var(--color-connected)' : 'var(--color-danger-foreground)', marginTop: 2 }}
            >
              {dir}
            </div>
          </div>
          <span className={`t3-pill ${isBull ? 't3-pill-pos' : 't3-pill-neg'}`}>
            Stop @ {fmtScalar(d.supertrend_level)}
          </span>
        </div>
        <div className="t3-hero-stats">
          <div>
            <div className="t3-stat-k">Session VWAP</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(d.session_vwap)}</div>
          </div>
          <div>
            <div className="t3-stat-k">ATR (14)</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(d.atr14)}</div>
          </div>
          <div>
            <div className="t3-stat-k">FVGs / Sweeps</div>
            <div className="t3-stat-v t3-mono">
              {fvgs.length} / {sweeps.length}
            </div>
          </div>
        </div>
      </div>

      {/* Step-by-Step Institutional Desk Breakdown */}
      {notes.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Step-by-Step Market Structure Read</div>
          </div>
          <div className="t3-struct-list">
            {notes.map((note, idx) => {
              const splitIdx = note.indexOf(':');
              const head = splitIdx > 0 ? note.slice(0, splitIdx) : `Insight ${idx + 1}`;
              const body = splitIdx > 0 ? note.slice(splitIdx + 1).trim() : note;
              return (
                <div key={idx} className="t3-agent-block">
                  <div className="t3-agent-head">
                    <span className="t3-agent-num">{idx + 1}</span>
                    <span className="t3-struct-title">{head}</span>
                  </div>
                  <p className="t3-agent-text">{body}</p>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Fair Value Gaps */}
      {fvgs.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Fair Value Gaps (3-Bar Imbalances)</div>
            <span className="t3-pill t3-pill-neutral">{fvgs.length}</span>
          </div>
          <div className="t3-struct-list">
            {fvgs.slice(-5).reverse().map((g, i) => {
              const bull = String(g.type || '').includes('BULL');
              return (
                <div key={i} className="t3-struct-item">
                  <span className={`t3-pill ${bull ? 't3-pill-pos' : 't3-pill-neg'}`}>
                    {bull ? 'BULL FVG' : 'BEAR FVG'}
                  </span>
                  <span className="t3-mono" style={{ fontSize: 12.5, fontWeight: 600 }}>
                    {fmtScalar(g.low)} – {fmtScalar(g.high)}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Liquidity Sweeps */}
      {sweeps.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Recent Liquidity Sweeps</div>
            <span className="t3-pill t3-pill-neutral">{sweeps.length}</span>
          </div>
          <div className="t3-struct-list">
            {sweeps.slice(-5).reverse().map((sw, i) => {
              const buySide = String(sw.type || '').includes('BUY');
              return (
                <div key={i} className="t3-struct-item">
                  <span className="t3-struct-title" style={{ fontSize: 12.5 }}>
                    {buySide ? 'Buy-Side Sweep (Highs)' : 'Sell-Side Sweep (Lows)'}
                  </span>
                  <span className="t3-mono" style={{ fontSize: 12.5, fontWeight: 600 }}>
                    {fmtScalar(sw.level)}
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

/** 3. Zeiierman Fibonacci Projection + Orderflow Delta Profile View */
function FibDeltaView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  if (d.available === false) {
    return (
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <span className="t3-struct-sub">{d.reason || 'Insufficient bars for Fib + Delta profile.'}</span>
        </div>
      </div>
    );
  }
  const dir = String(d.direction || 'BULLISH').toUpperCase();
  const isBull = dir === 'BULLISH';
  const retracements: any[] = Array.isArray(d.retracements) ? d.retracements : [];
  const projections: any[] = Array.isArray(d.projections) ? d.projections : [];
  const bands: any[] = Array.isArray(d.fib_delta_bands) ? d.fib_delta_bands : [];
  const activeBand = d.active_band || null;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Swing & VPOC Summary */}
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div className="t3-hero-label">Primary Impulse Leg</div>
            <div
              className="t3-hero-value"
              style={{ color: isBull ? 'var(--color-connected)' : 'var(--color-danger-foreground)', marginTop: 2 }}
            >
              {dir}
            </div>
          </div>
          {activeBand && (
            <span
              className={`t3-pill ${
                String(activeBand.bias).includes('BULL')
                  ? 't3-pill-pos'
                  : String(activeBand.bias).includes('BEAR')
                    ? 't3-pill-neg'
                    : 't3-pill-neutral'
              }`}
            >
              Active {activeBand.delta_pct >= 0 ? '+' : ''}
              {activeBand.delta_pct}% Δ
            </span>
          )}
        </div>
        <div className="t3-hero-stats">
          <div>
            <div className="t3-stat-k">Swing High</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(d.swing_high)}</div>
          </div>
          <div>
            <div className="t3-stat-k">VPOC (Max Vol)</div>
            <div className="t3-stat-v t3-mono" style={{ color: 'var(--color-primary-text)' }}>
              {fmtScalar(d.vpoc)}
            </div>
          </div>
          <div>
            <div className="t3-stat-k">Swing Low</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(d.swing_low)}</div>
          </div>
        </div>
      </div>

      {/* Extension Targets */}
      {projections.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Fibonacci Projections</div>
          </div>
          <div className="t3-kv-grid">
            {projections.map((p, i) => (
              <div key={i} className="t3-kv-cell">
                <span className="t3-kv-k">{p.ratio}× Extension</span>
                <span className="t3-kv-v t3-mono">
                  {fmtScalar(p.price)}{' '}
                  <span style={{ fontSize: 11, color: Number(p.move_pct) >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                    ({Number(p.move_pct) >= 0 ? '+' : ''}
                    {p.move_pct}%)
                  </span>
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Per-Fib Interval Orderflow Delta Bars */}
      {bands.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Fib Zone Orderflow Delta</div>
            <span className="t3-struct-sub">Buy vs Sell pressure</span>
          </div>
          <div className="t3-struct-list">
            {[...bands].reverse().map((b, i) => {
              const pct = Number(b.delta_pct ?? 0);
              const isActive = activeBand && activeBand.band === b.band;
              const barW = Math.min(100, Math.abs(pct));
              const col = pct >= 15 ? 'var(--color-connected)' : pct <= -15 ? 'var(--color-danger-foreground)' : 'var(--color-foreground-muted)';
              return (
                <div
                  key={i}
                  className="t3-fib-band-row"
                  style={isActive ? { background: 'var(--color-row-hover)' } : undefined}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11.5 }} className="t3-mono">
                    <span style={{ fontWeight: isActive ? 700 : 500, color: 'var(--color-foreground)' }}>
                      {b.band} {isActive ? '• LIVE' : ''}
                    </span>
                    <span style={{ color: 'var(--color-foreground-muted)', fontSize: 10.5 }}>
                      {fmtScalar(b.price_low)} – {fmtScalar(b.price_high)}
                    </span>
                    <span style={{ color: col, fontWeight: 600, minWidth: 46, textAlign: 'right' }}>
                      {pct >= 0 ? '+' : ''}
                      {pct.toFixed(1)}%
                    </span>
                  </div>
                  <div className="t3-delta-track">
                    <div className="t3-delta-center" />
                    <div
                      className="t3-delta-fill"
                      style={{
                        width: `${barW / 2}%`,
                        left: pct >= 0 ? '50%' : `${50 - barW / 2}%`,
                        background: col,
                      }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Retracement Price Ladder */}
      {retracements.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Key Retracement Levels</div>
          </div>
          <div className="t3-struct-list">
            {retracements.map((r, i) => {
              const isGolden = Math.abs(Number(r.ratio) - 0.618) < 0.002 || Math.abs(Number(r.ratio) - 0.5) < 0.002;
              return (
                <div key={i} className="t3-struct-item">
                  <span className="t3-mono" style={{ fontSize: 12, fontWeight: isGolden ? 700 : 500, color: isGolden ? 'var(--color-primary-text)' : 'var(--color-foreground-secondary)' }}>
                    {(Number(r.ratio) * 100).toFixed(1)}%{isGolden ? ' · Key' : ''}
                  </span>
                  <span className="t3-mono" style={{ fontSize: 12.5, fontWeight: 600 }}>
                    {fmtScalar(r.price)}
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

/** 4. ATM TP/SL Bracket Optimizer View */
function AtmOptView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const best = d.best || null;
  const templates: any[] = Array.isArray(d.templates) ? d.templates : [];

  if (!best && templates.length === 0) {
    return (
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <span className="t3-struct-sub">Not enough historical signals to rank ATM brackets on this timeframe.</span>
        </div>
      </div>
    );
  }

  const tpR = Number(best?.tp_r ?? 2);
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {best && (
        <div className="t3-hero-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
            <div>
              <div className="t3-hero-label">Optimal Closed-Bar Bracket ({d.signals_tested ?? best.trades} signals)</div>
              <div className="t3-hero-value t3-mono" style={{ marginTop: 2 }}>
                {best.sl_atr}× ATR SL · {best.tp_r}R TP
              </div>
            </div>
            <span className={`t3-pill t3-mono ${Number(best.expectancy_r) >= 0 ? 't3-pill-pos' : 't3-pill-neg'}`}>
              {Number(best.expectancy_r) >= 0 ? '+' : ''}
              {Number(best.expectancy_r).toFixed(2)}R / trade
            </span>
          </div>

          {/* Visual 1R Risk vs Reward Ratio Bar */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11 }} className="t3-mono">
              <span style={{ color: 'var(--color-danger-foreground)' }}>Risk 1.0R ({best.sl_atr}× ATR)</span>
              <span style={{ color: 'var(--color-connected)' }}>Target +{tpR.toFixed(1)}R</span>
            </div>
            <div className="t3-split-bar">
              <div style={{ flex: 1, background: 'var(--color-danger-foreground)', opacity: 0.8 }} />
              <div style={{ flex: Math.max(1, tpR), background: 'var(--color-connected)' }} />
            </div>
          </div>

          <div className="t3-hero-stats">
            <div>
              <div className="t3-stat-k">Win Rate</div>
              <div className="t3-stat-v t3-mono">{best.win_rate_pct}%</div>
            </div>
            <div>
              <div className="t3-stat-k">Profit Factor</div>
              <div className="t3-stat-v t3-mono" style={{ color: Number(best.profit_factor) >= 1.2 ? 'var(--color-connected)' : undefined }}>
                {best.profit_factor}
              </div>
            </div>
            <div>
              <div className="t3-stat-k">Max DD / Total</div>
              <div className="t3-stat-v t3-mono">
                {best.max_dd_r}R / {Number(best.total_r) >= 0 ? '+' : ''}
                {best.total_r}R
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Ranked Bracket Comparison Matrix */}
      {templates.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Top Ranked ATM Templates</div>
            <span className="t3-struct-sub">Net of slippage</span>
          </div>
          <div className="t3-md-table-wrap" style={{ border: 'none', borderRadius: 0 }}>
            <table className="t3-md-table t3-mono">
              <thead>
                <tr>
                  <th>SL ATR</th>
                  <th>TP R</th>
                  <th style={{ textAlign: 'right' }}>Win%</th>
                  <th style={{ textAlign: 'right' }}>PF</th>
                  <th style={{ textAlign: 'right' }}>Exp R</th>
                  <th style={{ textAlign: 'right' }}>Max DD</th>
                </tr>
              </thead>
              <tbody>
                {templates.slice(0, 8).map((row, idx) => (
                  <tr key={idx} style={idx === 0 ? { background: 'var(--color-connected-bg)' } : undefined}>
                    <td style={{ fontWeight: idx === 0 ? 700 : 500 }}>{row.sl_atr}×</td>
                    <td style={{ fontWeight: idx === 0 ? 700 : 500 }}>{row.tp_r}R</td>
                    <td style={{ textAlign: 'right' }}>{row.win_rate_pct}%</td>
                    <td style={{ textAlign: 'right' }}>{row.profit_factor}</td>
                    <td
                      style={{
                        textAlign: 'right',
                        fontWeight: 600,
                        color: Number(row.expectancy_r) >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                      }}
                    >
                      {Number(row.expectancy_r) >= 0 ? '+' : ''}
                      {Number(row.expectancy_r).toFixed(2)}R
                    </td>
                    <td style={{ textAlign: 'right', color: 'var(--color-foreground-muted)' }}>{row.max_dd_r}R</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

/** 5. Adversarial Skeptic 70/30 OOS Stress Exam View */
function SkepticExamView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const verdict = String(d.verdict || 'KILLED').toUpperCase();
  const isPass = verdict === 'SURVIVES';
  const isPaper = verdict === 'PAPER_ONLY';
  const vCls = isPass ? 't3-pill-pos' : isPaper ? 't3-pill-warn' : 't3-pill-neg';
  const inSample = d.in_sample || {};
  const oos = d.locked_oos || {};
  const dsr = d.deflated_sharpe || {};
  const stress = d.stress_tests || d.skeptic || {};
  const failed: string[] = Array.isArray(d.failed_gates) ? d.failed_gates : [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div className="t3-hero-label">
              {d.symbol || 'Symbol'} · {d.strategy_name || d.strategy_kind || 'TSMOM'} ({d.bars_total ?? '—'} bars)
            </div>
            <div className="t3-hero-value" style={{ marginTop: 2 }}>
              {verdict}
            </div>
          </div>
          <span className={`t3-pill ${vCls}`}>{humanizeKey(String(d.ladder_rung || verdict))}</span>
        </div>
        {d.critic_opinion && (
          <div style={{ fontSize: 12, color: 'var(--color-foreground-secondary)', lineHeight: 1.45 }}>
            {d.critic_opinion}
          </div>
        )}
      </div>

      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div className="t3-struct-title">70% Research vs 30% Locked Hold-Out</div>
        </div>
        <div className="t3-kv-grid">
          <div className="t3-kv-cell">
            <span className="t3-kv-k">In-Sample Sharpe</span>
            <span className="t3-kv-v t3-mono">{fmtScalar(inSample.sharpe)}</span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Locked OOS Sharpe</span>
            <span
              className="t3-kv-v t3-mono"
              style={{ color: Number(oos.sharpe ?? 0) > 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}
            >
              {fmtScalar(oos.sharpe)}
            </span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Deflated Sharpe (DSR)</span>
            <span className="t3-kv-v t3-mono">{fmtScalar(dsr.dsr)}</span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Harvey-Liu-Zhu t-Stat</span>
            <span className="t3-kv-v t3-mono">{fmtScalar(dsr.t_stat)}</span>
          </div>
          {stress.cost_2x_sharpe != null && (
            <div className="t3-kv-cell">
              <span className="t3-kv-k">2× Costs Sharpe</span>
              <span className="t3-kv-v t3-mono">{fmtScalar(stress.cost_2x_sharpe)}</span>
            </div>
          )}
          {stress.lag_1_bar_sharpe != null && (
            <div className="t3-kv-cell">
              <span className="t3-kv-k">+1 Bar Lag Sharpe</span>
              <span className="t3-kv-v t3-mono">{fmtScalar(stress.lag_1_bar_sharpe)}</span>
            </div>
          )}
        </div>
      </div>

      {failed.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Failed Verification Gates ({failed.length})</div>
          </div>
          <div className="t3-struct-list">
            {failed.map((g, i) => (
              <div key={i} className="t3-struct-item">
                <span className="t3-mono" style={{ fontSize: 11.5, color: 'var(--color-danger-foreground)' }}>
                  {humanizeKey(g)}
                </span>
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

/** 6. Bloomberg Monitor (MON) — Hyperliquid Perps & Multi-Asset */
function PerpMonitorView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const rows: any[] = Array.isArray(d.rows) ? d.rows : [];
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div>
            <div className="t3-struct-title">Bloomberg Monitor · {d.sector || 'ALL'}</div>
            <div className="t3-struct-sub">
              {rows.length} of {d.total_universe ?? rows.length} instruments (Hyperliquid + Hub)
            </div>
          </div>
          <span className="t3-pill t3-pill-info t3-mono">MON</span>
        </div>
        <div className="t3-md-table-wrap" style={{ border: 'none', borderRadius: 0 }}>
          <table className="t3-md-table t3-mono">
            <thead>
              <tr>
                <th>Symbol</th>
                <th style={{ textAlign: 'right' }}>Last</th>
                <th style={{ textAlign: 'right' }}>24H%</th>
                <th style={{ textAlign: 'right' }}>Fund Ann</th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, 24).map((r, i) => {
                const chg = Number(r.change_24h_pct ?? 0);
                const fr = Number(r.funding_ann_pct ?? 0);
                return (
                  <tr key={r.symbol || i}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{r.symbol}</div>
                      <div style={{ fontSize: 10, color: 'var(--color-foreground-muted)' }}>{r.venue || r.sector}</div>
                    </td>
                    <td style={{ textAlign: 'right' }}>{fmtScalar(r.last)}</td>
                    <td style={{ textAlign: 'right', color: chg >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)', fontWeight: 600 }}>
                      {chg >= 0 ? '+' : ''}
                      {chg.toFixed(2)}%
                    </td>
                    <td style={{ textAlign: 'right', color: fr > 15 ? 'var(--color-warning-foreground)' : 'var(--color-foreground-secondary)' }}>
                      {fr !== 0 ? `${fr.toFixed(1)}%` : '—'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

/** 7. L2 Order Book & Large Trade Prints (BOOK / BIG) */
function OrderBookView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const bids: any[] = Array.isArray(d.bids) ? d.bids : [];
  const asks: any[] = Array.isArray(d.asks) ? d.asks : [];
  const trades: any[] = Array.isArray(d.large_trades) ? d.large_trades : [];
  const obi = Number(d.obi ?? 0);
  const rowsCount = Math.min(8, Math.max(bids.length, asks.length));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div className="t3-hero-label">{d.symbol || 'Instrument'} · L2 Order Book</div>
            <div className="t3-hero-value t3-mono" style={{ marginTop: 2 }}>
              {fmtScalar(d.microprice ?? d.best_bid)}
            </div>
          </div>
          <span className={`t3-pill t3-mono ${obi > 0.1 ? 't3-pill-pos' : obi < -0.1 ? 't3-pill-neg' : 't3-pill-neutral'}`}>
            OBI {obi >= 0 ? '+' : ''}
            {(obi * 100).toFixed(0)}%
          </span>
        </div>
        <div className="t3-hero-stats">
          <div>
            <div className="t3-stat-k">Best Bid</div>
            <div className="t3-stat-v t3-mono" style={{ color: 'var(--color-connected)' }}>{fmtScalar(d.best_bid)}</div>
          </div>
          <div>
            <div className="t3-stat-k">Best Ask</div>
            <div className="t3-stat-v t3-mono" style={{ color: 'var(--color-danger-foreground)' }}>{fmtScalar(d.best_ask)}</div>
          </div>
          <div>
            <div className="t3-stat-k">Spread</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(d.spread_bps)} bps</div>
          </div>
        </div>
      </div>

      {rowsCount > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Depth Ladder (Top {rowsCount})</div>
            <span className="t3-struct-sub t3-mono">{d.source || 'L2'}</span>
          </div>
          <div className="t3-md-table-wrap" style={{ border: 'none', borderRadius: 0 }}>
            <table className="t3-md-table t3-mono">
              <thead>
                <tr>
                  <th>Bid Sz</th>
                  <th style={{ textAlign: 'right' }}>Bid</th>
                  <th style={{ textAlign: 'right' }}>Ask</th>
                  <th style={{ textAlign: 'right' }}>Ask Sz</th>
                </tr>
              </thead>
              <tbody>
                {Array.from({ length: rowsCount }).map((_, i) => (
                  <tr key={i}>
                    <td style={{ color: 'var(--color-foreground-muted)' }}>{bids[i] ? fmtScalar(bids[i].size) : '—'}</td>
                    <td style={{ textAlign: 'right', color: 'var(--color-connected)', fontWeight: 600 }}>
                      {bids[i] ? fmtScalar(bids[i].price) : '—'}
                    </td>
                    <td style={{ textAlign: 'right', color: 'var(--color-danger-foreground)', fontWeight: 600 }}>
                      {asks[i] ? fmtScalar(asks[i].price) : '—'}
                    </td>
                    <td style={{ textAlign: 'right', color: 'var(--color-foreground-muted)' }}>
                      {asks[i] ? fmtScalar(asks[i].size) : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {trades.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Largest Prints (BIG Tape)</div>
            <span className="t3-pill t3-pill-neutral">{trades.length}</span>
          </div>
          <div className="t3-struct-list">
            {trades.slice(0, 6).map((t, i) => (
              <div key={i} className="t3-struct-item">
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span className={`t3-pill ${t.side === 'BUY' ? 't3-pill-pos' : 't3-pill-neg'}`}>{t.side}</span>
                  <span className="t3-mono" style={{ fontSize: 12.5, fontWeight: 600 }}>{fmtScalar(t.price)}</span>
                </div>
                <span className="t3-mono" style={{ fontSize: 12, color: 'var(--color-foreground-secondary)' }}>
                  ${Math.round(Number(t.notional_usd || 0)).toLocaleString()}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** 8. 7-Day Volume-at-Price Profile (VAP) */
function VapView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const profile: any[] = Array.isArray(d.profile) ? d.profile : [];
  if (d.available === false || profile.length === 0) {
    return (
      <div className="t3-struct-card">
        <div className="t3-struct-head"><span className="t3-struct-sub">Insufficient bars for Volume-at-Price profile.</span></div>
      </div>
    );
  }
  const maxShare = Math.max(1, ...profile.map((p) => Number(p.share_pct ?? 0)));
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div className="t3-hero-label">{d.symbol} · 7-Day Volume-at-Price ({d.bars_used} H1 bars)</div>
        <div className="t3-hero-stats">
          <div>
            <div className="t3-stat-k">VAL (70%)</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(d.val)}</div>
          </div>
          <div>
            <div className="t3-stat-k">VPOC</div>
            <div className="t3-stat-v t3-mono" style={{ color: 'var(--color-primary-text)' }}>{fmtScalar(d.vpoc)}</div>
          </div>
          <div>
            <div className="t3-stat-k">VAH (70%)</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(d.vah)}</div>
          </div>
        </div>
      </div>
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div className="t3-struct-title">Price-Volume Distribution</div>
          <span className="t3-struct-sub">Green = net buy Δ</span>
        </div>
        <div className="t3-struct-list">
          {[...profile].reverse().slice(0, 14).map((p, i) => {
            const w = Math.max(4, Math.round((Number(p.share_pct ?? 0) / maxShare) * 100));
            const posDelta = Number(p.delta ?? 0) >= 0;
            return (
              <div key={i} className="t3-fib-band-row" style={p.is_vpoc ? { background: 'var(--color-row-hover)' } : undefined}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5 }} className="t3-mono">
                  <span style={{ fontWeight: p.is_vpoc ? 700 : 500 }}>
                    {fmtScalar(p.price_mid)}{p.is_vpoc ? ' · VPOC' : p.in_value_area ? ' · VA' : ''}
                  </span>
                  <span style={{ color: posDelta ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                    {Number(p.share_pct ?? 0).toFixed(1)}%
                  </span>
                </div>
                <div className="t3-delta-track">
                  <div
                    className="t3-delta-fill"
                    style={{
                      width: `${w}%`,
                      left: 0,
                      background: p.is_vpoc ? 'var(--color-primary-text)' : posDelta ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                    }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/** 9. Options Volatility Desk & BSM Theo Chain (OVOL) */
function OptionsVolView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const chain: any[] = Array.isArray(d.bsm_theo_chain) ? d.bsm_theo_chain : [];
  const vrpSig = String(d.vrp_signal || 'FAIR_VOL');
  const vrpCls = vrpSig.includes('SELL') ? 't3-pill-pos' : vrpSig.includes('BUY') ? 't3-pill-warn' : 't3-pill-neutral';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
          <div>
            <div className="t3-hero-label">{d.symbol} · Options Vol Desk (OVOL)</div>
            <div className="t3-hero-value t3-mono" style={{ marginTop: 2 }}>
              ±{fmtScalar(d.daily_1sigma_rule_pct)}% / day
            </div>
          </div>
          <span className={`t3-pill ${vrpCls}`}>{vrpSig.replace(/_/g, ' ')}</span>
        </div>
        <div className="t3-hero-stats">
          <div>
            <div className="t3-stat-k">RV21 / IV30</div>
            <div className="t3-stat-v t3-mono">{d.realized_vol_21d_pct}% / {d.iv_back_pct}%</div>
          </div>
          <div>
            <div className="t3-stat-k">VRP Spread</div>
            <div className="t3-stat-v t3-mono">{Number(d.vrp_spread_pts ?? 0) >= 0 ? '+' : ''}{d.vrp_spread_pts} pts</div>
          </div>
          <div>
            <div className="t3-stat-k">Fwd Vol</div>
            <div className="t3-stat-v t3-mono">{d.forward_vol_pct}%</div>
          </div>
        </div>
      </div>

      <div className="t3-struct-card">
        <div className="t3-kv-grid">
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Term Structure</span>
            <span className="t3-kv-v">{String(d.term_structure || 'FLAT').replace(/_/g, ' ')}</span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">1D Event Move</span>
            <span className="t3-kv-v t3-mono">±{d.event_single_day_move_pct}%</span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">30D 1σ Range</span>
            <span className="t3-kv-v t3-mono">
              {Array.isArray(d.expected_range_band) ? `${fmtScalar(d.expected_range_band[0])}–${fmtScalar(d.expected_range_band[1])}` : '—'}
            </span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Strike Odds &gt;ATM</span>
            <span className="t3-kv-v t3-mono">{d.implied_odds_between_strikes_pct}%</span>
          </div>
        </div>
      </div>

      {chain.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">BSM Theo Chain (Touch vs Finish)</div>
          </div>
          <div className="t3-md-table-wrap" style={{ border: 'none', borderRadius: 0 }}>
            <table className="t3-md-table t3-mono">
              <thead>
                <tr>
                  <th>Strike</th>
                  <th style={{ textAlign: 'right' }}>Call</th>
                  <th style={{ textAlign: 'right' }}>Put</th>
                  <th style={{ textAlign: 'right' }}>Fin%</th>
                  <th style={{ textAlign: 'right' }}>Tch%</th>
                </tr>
              </thead>
              <tbody>
                {chain.map((c, i) => (
                  <tr key={i}>
                    <td style={{ fontWeight: 600 }}>{fmtScalar(c.strike)}</td>
                    <td style={{ textAlign: 'right', color: 'var(--color-connected)' }}>{fmtScalar(c.call_bsm_theo)}</td>
                    <td style={{ textAlign: 'right', color: 'var(--color-danger-foreground)' }}>{fmtScalar(c.put_bsm_theo)}</td>
                    <td style={{ textAlign: 'right' }}>{c.finish_prob_pct}%</td>
                    <td style={{ textAlign: 'right', fontWeight: 600 }}>{c.touch_prob_pct}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

/** 10. AI Trading Pit (PIT) — Cited Analyst Feed + Jervis PT Monitor */
function TradingPitView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const monitor: any[] = Array.isArray(d.market_monitor) ? d.market_monitor : [];
  const posts: any[] = Array.isArray(d.posts) ? d.posts : [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {monitor.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Jervis PT Market Monitor</div>
            <span className="t3-pill t3-pill-info t3-mono">PIT</span>
          </div>
          <div className="t3-struct-list">
            {monitor.map((m, i) => {
              const up = Number(m.implied_upside_pct ?? 0);
              return (
                <div key={m.symbol || i} className="t3-struct-item">
                  <div>
                    <div className="t3-struct-title t3-mono">{m.symbol} · {fmtScalar(m.last)}</div>
                    <div className="t3-struct-sub t3-mono">PT {fmtScalar(m.jervis_pt)} · {m.regime}</div>
                  </div>
                  <span className={`t3-pill t3-mono ${up >= 0 ? 't3-pill-pos' : 't3-pill-neg'}`}>
                    {up >= 0 ? '+' : ''}{up.toFixed(1)}%
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {posts.map((p, i) => {
        const verified = !!p.quote_verification?.quote_verified;
        return (
          <div key={p.post_id || i} className="t3-struct-card" style={{ padding: 12, gap: 6 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
              <span className="t3-pill t3-pill-info">{p.agent_role} · {p.symbol}</span>
              <span className={`t3-pill ${verified ? 't3-pill-pos' : 't3-pill-warn'}`}>
                {verified ? 'Quote Verified' : 'Unverified'}
              </span>
            </div>
            <div style={{ fontSize: 13, fontWeight: 700, lineHeight: 1.32 }}>{p.headline}</div>
            <div style={{ fontSize: 12, color: 'var(--color-foreground-secondary)', lineHeight: 1.45 }}>{p.thesis}</div>
            {Array.isArray(p.citations) && p.citations[0] && (
              <div style={{ fontSize: 11, color: 'var(--color-foreground-muted)', borderLeft: '2px solid var(--color-primary-text)', paddingLeft: 8 }}>
                “{p.citations[0].quote}” — {p.citations[0].source}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** 11. Prop-Firm 2-Bullet Monte Carlo Optimizer (PROP) */
function PropFirmView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const tiers: any[] = Array.isArray(d.tiers) ? d.tiers : [];
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
          <div>
            <div className="t3-hero-label">Prop-Firm Eval Optimizer ({d.simulations_per_tier ?? 1500} MC sims)</div>
            <div className="t3-hero-value t3-mono" style={{ marginTop: 2 }}>
              {d.recommended_bullets ?? 2} Bullets · ${fmtScalar(d.recommended_risk_usd)}/trade
            </div>
          </div>
          <span className="t3-pill t3-pill-pos">OPTIMAL</span>
        </div>
        {d.rule_of_thumb && (
          <div style={{ fontSize: 12, color: 'var(--color-foreground-secondary)', lineHeight: 1.45 }}>
            {d.rule_of_thumb}
          </div>
        )}
      </div>

      {tiers.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Bullet Sizing Comparison</div>
            <span className="t3-struct-sub t3-mono">Target ${fmtScalar(d.profit_target_usd)} · DD ${fmtScalar(d.max_drawdown_usd)}</span>
          </div>
          <div className="t3-md-table-wrap" style={{ border: 'none', borderRadius: 0 }}>
            <table className="t3-md-table t3-mono">
              <thead>
                <tr>
                  <th>Bullets</th>
                  <th style={{ textAlign: 'right' }}>Pass%</th>
                  <th style={{ textAlign: 'right' }}>Pay%</th>
                  <th style={{ textAlign: 'right' }}>Cost/Fnd</th>
                  <th style={{ textAlign: 'right' }}>EV/Tkt</th>
                </tr>
              </thead>
              <tbody>
                {tiers.map((t, i) => {
                  const isRec = t.bullets === d.recommended_bullets;
                  return (
                    <tr key={i} style={isRec ? { background: 'var(--color-connected-bg)' } : undefined}>
                      <td style={{ fontWeight: isRec ? 700 : 500 }}>{t.bullets}× (${t.risk_per_trade_usd})</td>
                      <td style={{ textAlign: 'right' }}>{t.pass_rate_pct}%</td>
                      <td style={{ textAlign: 'right' }}>{t.payout_rate_pct}%</td>
                      <td style={{ textAlign: 'right' }}>${fmtScalar(t.cost_per_funded_usd)}</td>
                      <td style={{ textAlign: 'right', fontWeight: 600, color: Number(t.expected_value_per_ticket_usd) >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                        {Number(t.expected_value_per_ticket_usd) >= 0 ? '+' : ''}${fmtScalar(t.expected_value_per_ticket_usd)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

/** 12. Weekly VCP Base-Breakout Scanner (VCP) */
function VcpScannerView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const setups: any[] = Array.isArray(d.setups) ? d.setups : [];
  return (
    <div className="t3-struct-card">
      <div className="t3-struct-head">
        <div>
          <div className="t3-struct-title">Weekly VCP Base Scanner · {d.scope || 'ALL'}</div>
          <div className="t3-struct-sub">10-week tightening coil &amp; breakout proximity</div>
        </div>
        <span className="t3-pill t3-pill-info">{setups.length}</span>
      </div>
      <div className="t3-struct-list">
        {setups.slice(0, 15).map((s, i) => {
          const stg = String(s.stage || '');
          const cls = stg === 'BREAKOUT_TRIGGERED' ? 't3-pill-pos' : stg === 'TIGHTENING_COIL' ? 't3-pill-info' : 't3-pill-neutral';
          return (
            <div key={s.symbol || i} className="t3-struct-item">
              <div style={{ minWidth: 0 }}>
                <div className="t3-struct-title t3-mono">
                  {s.symbol} · Pivot {fmtScalar(s.pivot_price)} ({Number(s.dist_to_pivot_pct) >= 0 ? '+' : ''}{s.dist_to_pivot_pct}%)
                </div>
                <div className="t3-struct-sub t3-mono">
                  Depth {s.base_depth_pct}% · Coil {s.coil_contraction_ratio} · Vol {s.vol_multiple}× · Score {s.vcp_score}
                </div>
              </div>
              <span className={`t3-pill ${cls}`}>{stg.replace(/_/g, ' ')}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** 13. LRL + iFVG 1:1 Condition Dashboard (LRL) */
function LrlIfvgView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  if (d.available === false) {
    return (
      <div className="t3-struct-card">
        <div className="t3-struct-head"><span className="t3-struct-sub">Insufficient bars for LRL + iFVG model.</span></div>
      </div>
    );
  }
  const verdict = String(d.verdict || 'WAIT').toUpperCase();
  const dir = String(d.direction || 'NONE').toUpperCase();
  const conds: any[] = Array.isArray(d.condition_dashboard) ? d.condition_dashboard : [];
  const rules: string[] = Array.isArray(d.management_rules) ? d.management_rules : [];
  const isEntry = verdict.includes('ENTRY') || verdict.includes('READY') || verdict.includes('LONG') || verdict.includes('SHORT');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
          <div>
            <div className="t3-hero-label">{d.symbol} · {d.model || 'LRL + iFVG 1:1'}</div>
            <div className="t3-hero-value" style={{ marginTop: 2, color: dir === 'LONG' ? 'var(--color-connected)' : dir === 'SHORT' ? 'var(--color-danger-foreground)' : undefined }}>
              {verdict.replace(/_/g, ' ')}
            </div>
          </div>
          <span className={`t3-pill ${isEntry ? 't3-pill-pos' : 't3-pill-warn'} t3-mono`}>
            {d.conditions_met ?? 0}/{conds.length || 5} Met
          </span>
        </div>
        <div className="t3-rr-grid">
          <div className="t3-rr-cell">
            <span className="t3-kv-k">Entry</span>
            <span className="t3-kv-v t3-mono">{fmtScalar(d.entry)}</span>
          </div>
          <div className="t3-rr-cell">
            <span className="t3-kv-k">Stop Loss</span>
            <span className="t3-kv-v t3-mono" style={{ color: 'var(--color-danger-foreground)' }}>{fmtScalar(d.stop_loss)}</span>
          </div>
          <div className="t3-rr-cell">
            <span className="t3-kv-k">1:1 Target</span>
            <span className="t3-kv-v t3-mono" style={{ color: 'var(--color-connected)' }}>{fmtScalar(d.target_1to1)}</span>
          </div>
          <div className="t3-rr-cell">
            <span className="t3-kv-k">LRL Magnet</span>
            <span className="t3-kv-v t3-mono">{fmtScalar(d.lrl_destination)}</span>
          </div>
        </div>
      </div>

      {conds.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head"><div className="t3-struct-title">5-Point Setup Checklist</div></div>
          <div className="t3-struct-list">
            {conds.map((c, i) => {
              const ok = Boolean(c.met ?? c.passed);
              return (
                <div key={i} className="t3-struct-item">
                  <div>
                    <div className="t3-struct-title">{c.rule || c.condition || c.name || `Rule ${i + 1}`}</div>
                    {c.detail && <div className="t3-struct-sub">{c.detail}</div>}
                  </div>
                  <span className={`t3-pill ${ok ? 't3-pill-pos' : 't3-pill-neutral'}`}>
                    {ok ? 'PASS' : 'WAIT'}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {rules.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head"><div className="t3-struct-title">Execution Rules</div></div>
          <div className="t3-struct-list">
            {rules.map((r, i) => (
              <div key={i} className="t3-struct-item"><span className="t3-struct-sub">{r}</span></div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** 14. Kronos 100-Path Probabilistic Candle Cone (CONE) */
function KronosConeView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  if (d.available === false) {
    return (
      <div className="t3-struct-card">
        <div className="t3-struct-head"><span className="t3-struct-sub">Insufficient bars for Kronos Cone simulation.</span></div>
      </div>
    );
  }
  const action = String(d.action || 'SKIP').toUpperCase();
  const pUp = Math.round(Number(d.p_up ?? 0.5) * 100);
  const regime = String(d.regime || 'NEUTRAL').toUpperCase();
  const bracket = d.best_bracket || {};
  const rng80 = Array.isArray(d.range_80_pct) ? d.range_80_pct : null;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
          <div>
            <div className="t3-hero-label">
              {d.symbol || 'Asset'} · Kronos {d.n_paths ?? 100}-Path Cone ({d.horizon_bars ?? 24} bars)
            </div>
            <div className="t3-hero-value" style={{ marginTop: 2, color: action === 'LONG' ? 'var(--color-connected)' : action === 'SHORT' ? 'var(--color-danger-foreground)' : undefined }}>
              {action} · {regime}
            </div>
          </div>
          <span className={`t3-pill t3-mono ${action === 'LONG' ? 't3-pill-pos' : action === 'SHORT' ? 't3-pill-neg' : 't3-pill-warn'}`}>
            Size {fmtScalar(d.size_multiplier)}×
          </span>
        </div>

        {/* P(up) vs P(down) bar */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11 }} className="t3-mono">
            <span style={{ color: 'var(--color-connected)', fontWeight: 600 }}>P(up) {pUp}%</span>
            <span style={{ color: 'var(--color-danger-foreground)', fontWeight: 600 }}>P(down) {100 - pUp}%</span>
          </div>
          <div className="t3-split-bar">
            <div style={{ width: `${Math.max(4, Math.min(96, pUp))}%`, background: 'var(--color-connected)' }} />
            <div style={{ flex: 1, background: 'var(--color-danger-foreground)', opacity: 0.75 }} />
          </div>
        </div>

        <div className="t3-hero-stats">
          <div>
            <div className="t3-stat-k">Median Move</div>
            <div className="t3-stat-v t3-mono">{Number(d.median_return_pct ?? 0) >= 0 ? '+' : ''}{fmtScalar(d.median_return_pct)}%</div>
          </div>
          <div>
            <div className="t3-stat-k">SNR · Agree</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(d.signal_to_noise)} · {Math.round(Number(d.agreement ?? 0) * 100)}%</div>
          </div>
          <div>
            <div className="t3-stat-k">Vol Ratio</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(d.vol_ratio)}×</div>
          </div>
        </div>
      </div>

      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div className="t3-struct-title">Bracket-EV Policy Gate</div>
          <span className="t3-pill t3-pill-neutral t3-mono">{d.recommended_side || action}</span>
        </div>
        {d.policy_reason && (
          <div style={{ padding: '8px 12px', fontSize: 12, color: 'var(--color-foreground-secondary)', borderBottom: '0.5px solid var(--color-separator)' }}>
            {d.policy_reason}
          </div>
        )}
        <div className="t3-kv-grid">
          <div className="t3-kv-cell">
            <span className="t3-kv-k">80% Cone Band</span>
            <span className="t3-kv-v t3-mono">{rng80 ? `${fmtScalar(rng80[0])} – ${fmtScalar(rng80[1])}` : '—'}</span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Bracket EV (R)</span>
            <span className="t3-kv-v t3-mono" style={{ color: Number(bracket.ev_r ?? 0) > 0 ? 'var(--color-connected)' : undefined }}>
              {bracket.ev_r != null ? `${Number(bracket.ev_r) >= 0 ? '+' : ''}${fmtScalar(bracket.ev_r)}R` : '—'}
            </span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Stop / Target</span>
            <span className="t3-kv-v t3-mono">
              {bracket.stop != null ? `${fmtScalar(bracket.stop)} / ${fmtScalar(bracket.target)}` : '—'}
            </span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Hit TP / Hit SL</span>
            <span className="t3-kv-v t3-mono">
              {bracket.p_hit_tp != null ? `${Math.round(Number(bracket.p_hit_tp) * 100)}% / ${Math.round(Number(bracket.p_hit_sl) * 100)}%` : '—'}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}

/** 15. OpenTape 6D k-NN Analog & 6 Spot Strategies (ANALOG) */
function AnalogOpenTapeView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const analog = d.analog_outlook || d.analog || {};
  const six = d.opentape_strategies || d.strategies_eval || d;
  const horizons: any[] = Array.isArray(analog.horizons) ? analog.horizons : [];
  const strategies: any[] = Array.isArray(six.strategies) ? six.strategies : [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {horizons.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div>
              <div className="t3-struct-title">{d.symbol || analog.symbol} · 6D k-NN Analog Outlook</div>
              <div className="t3-struct-sub">Daily vol {fmtScalar(analog.current_daily_vol_pct)}% · {analog.bars_analyzed} bars</div>
            </div>
            <span className="t3-pill t3-pill-info t3-mono">ANALOG</span>
          </div>
          <div className="t3-md-table-wrap" style={{ border: 'none', borderRadius: 0 }}>
            <table className="t3-md-table t3-mono">
              <thead>
                <tr>
                  <th>Horizon</th>
                  <th style={{ textAlign: 'right' }}>Win%</th>
                  <th style={{ textAlign: 'right' }}>Med%</th>
                  <th style={{ textAlign: 'right' }}>IQR</th>
                </tr>
              </thead>
              <tbody>
                {horizons.map((h, i) => (
                  <tr key={i}>
                    <td style={{ fontWeight: 600 }}>{h.horizon_days ?? h.horizon}d</td>
                    <td style={{ textAlign: 'right' }}>{h.win_rate_pct ?? h.up_pct}%</td>
                    <td style={{ textAlign: 'right', color: Number(h.median_return_pct ?? 0) >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)', fontWeight: 600 }}>
                      {Number(h.median_return_pct ?? 0) >= 0 ? '+' : ''}{fmtScalar(h.median_return_pct)}%
                    </td>
                    <td style={{ textAlign: 'right', color: 'var(--color-foreground-muted)' }}>
                      {fmtScalar(h.p25_pct)}..{fmtScalar(h.p75_pct)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {strategies.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div>
              <div className="t3-struct-title">OpenTape 6 Spot Rules</div>
              <div className="t3-struct-sub">Consensus: {six.consensus || `${six.long_votes ?? 0}/${six.total_strategies ?? 6} LONG`}</div>
            </div>
            <span className={`t3-pill ${(six.long_votes ?? 0) >= 4 ? 't3-pill-pos' : 't3-pill-neutral'} t3-mono`}>
              {six.long_votes ?? 0}/{six.total_strategies ?? 6}
            </span>
          </div>
          <div className="t3-struct-list">
            {strategies.map((s, i) => {
              const sig = String(s.signal || s.state || 'FLAT').toUpperCase();
              return (
                <div key={s.name || i} className="t3-struct-item">
                  <div>
                    <div className="t3-struct-title">{s.name}</div>
                    <div className="t3-struct-sub">{s.rule || s.reason || ''}</div>
                  </div>
                  <span className={`t3-pill ${sig === 'LONG' ? 't3-pill-pos' : 't3-pill-neutral'}`}>{sig}</span>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

/** 16. Edgeful 7 OOS Futures ORB / IB Playbook (PLAYBOOK) */
function PlaybookView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const templates: any[] = Array.isArray(d.templates) ? d.templates : [];
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div>
            <div className="t3-struct-title">Futures ORB &amp; IB Playbook</div>
            <div className="t3-struct-sub">{d.source || '7 OOS-Validated Algo Templates'}</div>
          </div>
          <span className="t3-pill t3-pill-info">{templates.length}</span>
        </div>
        <div className="t3-struct-list">
          {templates.map((t, i) => (
            <div key={t.name || i} className="t3-agent-block">
              <div className="t3-agent-head">
                <span className="t3-agent-num">{t.rank ?? i + 1}</span>
                <span className="t3-struct-title">{t.name}</span>
                <span className="t3-pill t3-pill-pos t3-mono" style={{ marginLeft: 'auto' }}>
                  OOS {t.holdout_wr_pct}% · PF {t.holdout_pf}
                </span>
              </div>
              <div className="t3-struct-sub t3-mono">{t.instrument} · {t.timeframe}</div>
              <p className="t3-agent-text">{t.entry_rule}. {t.exit_rule}.</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

/** 17. OpenTape Free Keyless Data Hub (OPENTAPE) */
function OpenTapeHubView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const catalog: any[] = Array.isArray(d.catalog) ? d.catalog : [];
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-struct-card">
        <div className="t3-struct-head">
          <div>
            <div className="t3-struct-title">OpenTape Free Data Hub</div>
            <div className="t3-struct-sub">
              {d.keyless_providers_count ?? catalog.length} keyless providers · Firecrawl Alexandria {d.firecrawl_alexandria_configured ? 'Active' : 'Optional'}
            </div>
          </div>
          <span className="t3-pill t3-pill-pos">$0 APIs</span>
        </div>
        <div className="t3-struct-list">
          {catalog.map((p, i) => (
            <div key={p.provider || i} className="t3-struct-item">
              <div style={{ minWidth: 0 }}>
                <div className="t3-struct-title">{p.provider} · {p.category}</div>
                <div className="t3-struct-sub">{Array.isArray(p.datasets) ? p.datasets.slice(0, 3).join(', ') : ''}</div>
              </div>
              <span className={`t3-pill ${p.keyless ? 't3-pill-pos' : 't3-pill-neutral'}`}>
                {p.keyless ? 'Keyless' : 'API Key'}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

/** 18. Position Sizer + Short Borrow + Token Breakeven Calculator (CALC) */
function CalcView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const borrow = d.short_borrow_analysis || {};
  const be = d.breakeven_analysis || {};
  const tolls = d.market_impact_tolls || {};
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div className="t3-hero-label">{d.symbol} · {d.side} Position Sizing</div>
            <div className="t3-hero-value t3-mono">${fmtScalar(d.notional_usd)}</div>
          </div>
          <span className="t3-pill t3-pill-info t3-mono">{fmtScalar(d.rr_ratio)}R</span>
        </div>
        <div className="t3-hero-stats">
          <div>
            <div className="t3-stat-k">Risk $</div>
            <div className="t3-stat-v t3-mono">${fmtScalar(d.risk_usd)}</div>
          </div>
          <div>
            <div className="t3-stat-k">Units</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(d.units)}</div>
          </div>
          <div>
            <div className="t3-stat-k">Margin Req</div>
            <div className="t3-stat-v t3-mono">${fmtScalar(d.margin_required_usd)}</div>
          </div>
        </div>
      </div>
      <div className="t3-struct-card">
        <div className="t3-kv-grid">
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Entry / SL / TP</span>
            <span className="t3-kv-v t3-mono">{fmtScalar(d.entry)} / {fmtScalar(d.stop)} / {fmtScalar(d.target)}</span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Est. Liq Price</span>
            <span className="t3-kv-v t3-mono">{fmtScalar(d.est_liquidation_price)}</span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">4 Tolls (Spr+Fee+Slip+√Imp)</span>
            <span className="t3-kv-v t3-mono">
              {tolls.total_four_tolls_pct != null ? `${tolls.total_four_tolls_pct}% (√imp ${tolls.sqrt_impact_pct}%)` : '—'}
            </span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Short Borrow / Day</span>
            <span className="t3-kv-v t3-mono">{borrow.daily_borrow_pct ?? 0}% (${borrow.daily_borrow_usd ?? 0})</span>
          </div>
          <div className="t3-kv-cell">
            <span className="t3-kv-k">Breakeven Hit Rate</span>
            <span className="t3-kv-v t3-mono">{fmtScalar(be.breakeven_hit_rate_pct ?? be.adjusted_breakeven_pct)}%</span>
          </div>
        </div>
      </div>
    </div>
  );
}

/** 19. Polymarket 5m Split-and-Trim Maker Scanner */
function SplitTrimView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const rounds: any[] = Array.isArray(d.rounds) ? d.rounds : [];
  const lag = d.latency || {};
  const paused = !!d.paused_by_lag_kill_switch;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div className="t3-hero-label">5m Crypto Split &amp; Trim Maker (0% Fee)</div>
            <div className="t3-hero-value t3-mono">Clip ${fmtScalar(d.clip_usd ?? 25)}</div>
          </div>
          <span className={`t3-pill ${paused ? 't3-pill-neg' : 't3-pill-pos'}`}>
            {paused ? 'WS LAG HALT' : 'READY'}
          </span>
        </div>
        <div className="t3-hero-stats">
          <div>
            <div className="t3-stat-k">Worst WS Lag</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(lag.recent_worst_lag_ms ?? 0)} ms</div>
          </div>
          <div>
            <div className="t3-stat-k">Max Guard</div>
            <div className="t3-stat-v t3-mono">{fmtScalar(lag.max_lag_ms ?? 100)} ms</div>
          </div>
          <div>
            <div className="t3-stat-k">Markets</div>
            <div className="t3-stat-v t3-mono">{rounds.length}</div>
          </div>
        </div>
      </div>

      <div className="t3-struct-card">
        <div className="t3-struct-head"><div className="t3-struct-title">Passive Two-Sided Maker Rounds</div></div>
        <div className="t3-struct-list">
          {rounds.map((r, i) => (
            <div key={r.coin || i} className="t3-struct-item">
              <div>
                <div className="t3-struct-title t3-mono">
                  {r.coin} 5m · Sell UP {r.maker_sell_up} + DN {r.maker_sell_down} = ${r.combined_sell_proceeds}
                </div>
                <div className="t3-struct-sub t3-mono">
                  Edge +{r.edge_bps} bps · Est +${r.est_net_usd_per_round}/rd · Max Unhedged ${r.max_unhedged_inventory_usd}
                </div>
              </div>
              <span className={`t3-pill ${r.status === 'READY_MAKER' ? 't3-pill-pos' : 't3-pill-warn'}`}>
                {String(r.status || 'WATCH').replace(/_/g, ' ')}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

/** 20. Polymarket Far-OTM Weekly Tail-No Harvester */
function TailNoView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const opps: any[] = Array.isArray(d.opportunities) ? d.opportunities : Array.isArray(d) ? d : [];
  return (
    <div className="t3-struct-card">
      <div className="t3-struct-head">
        <div>
          <div className="t3-struct-title">Weekly Tail-No Harvester (Student-t Barrier)</div>
          <div className="t3-struct-sub">94–99¢ NO contracts gated by fat-tail touch probability</div>
        </div>
        <span className="t3-pill t3-pill-info">{opps.length}</span>
      </div>
      <div className="t3-struct-list">
        {opps.length === 0 ? (
          <div className="t3-struct-item"><span className="t3-struct-sub">No Tail-No barrier opportunities found.</span></div>
        ) : (
          opps.map((o, i) => {
            const touch = o.touch_analysis || {};
            const ev = o.decimal_ev || {};
            return (
              <div key={o.market_id || i} className="t3-struct-item">
                <div style={{ minWidth: 0 }}>
                  <div className="t3-struct-title">{o.question}</div>
                  <div className="t3-struct-sub t3-mono">
                    NO {(Number(o.no_ask ?? 0) * 100).toFixed(1)}¢ (+{o.yield_if_win_pct}%) · P(touch) {Math.round(Number(touch.p_touch ?? 0) * 1000) / 10}% · z={fmtScalar(touch.z_score)} · EV {fmtScalar(ev.ev_per_share)}
                  </div>
                </div>
                <span className={`t3-pill ${o.approved ? 't3-pill-pos' : 't3-pill-neutral'}`}>
                  {o.approved ? 'APPROVED' : 'PASS'}
                </span>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}

/** 21. Closed-Candle 5-Factor Confluence Desk (PINE / SCAN6 — @framexin + LuxAlgo/PineTS) */
function PineConfluenceView({ data }: { data: any }) {
  const [showJson, setShowJson] = useState(false);
  const [showPine, setShowPine] = useState(false);
  const [copied, setCopied] = useState(false);
  const d = data?.payload || data || {};
  const setups: any[] = Array.isArray(d.setups) ? d.setups : d.confluence_score != null ? [d] : [];
  const top = setups[0] || d.top_setup || null;
  const tp = top?.trade_plan || {};
  const factors: any[] = Array.isArray(top?.factors) ? top.factors : [];
  const rawJson = top?.candle_json_packet ? JSON.stringify(top.candle_json_packet, null, 2) : '';
  const pineCode = String(top?.pinets_script || '');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {top && (
        <div className="t3-hero-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
            <div>
              <div className="t3-hero-label">
                {top.symbol} · {top.timeframe || d.timeframe || 'M15'} Closed-Candle Desk
              </div>
              <div
                className="t3-hero-value"
                style={{
                  marginTop: 2,
                  color:
                    top.signal === 'LONG'
                      ? 'var(--color-connected)'
                      : top.signal === 'SHORT'
                        ? 'var(--color-danger-foreground)'
                        : undefined,
                }}
              >
                {top.signal || 'SKIP'} · {top.confluence_score ?? 0}/100
              </div>
            </div>
            <span
              className={`t3-pill t3-mono ${
                top.signal === 'LONG' ? 't3-pill-pos' : top.signal === 'SHORT' ? 't3-pill-neg' : 't3-pill-warn'
              }`}
            >
              {top.factors_passed || '0/5'} · Gate ≥{top.threshold ?? 70}
            </span>
          </div>

          <div className="t3-rr-grid">
            <div className="t3-rr-cell">
              <span className="t3-kv-k">Entry</span>
              <span className="t3-kv-v t3-mono">{fmtScalar(tp.entry)}</span>
            </div>
            <div className="t3-rr-cell">
              <span className="t3-kv-k">1R Stop</span>
              <span className="t3-kv-v t3-mono" style={{ color: 'var(--color-danger-foreground)' }}>
                {fmtScalar(tp.stop_loss_1r)}
              </span>
            </div>
            <div className="t3-rr-cell">
              <span className="t3-kv-k">T1 (Auto-BE)</span>
              <span className="t3-kv-v t3-mono" style={{ color: 'var(--color-connected)' }}>
                {fmtScalar(tp.t1_be_trail)}
              </span>
            </div>
            <div className="t3-rr-cell">
              <span className="t3-kv-k">T2 Runner</span>
              <span className="t3-kv-v t3-mono" style={{ color: 'var(--color-connected)' }}>
                {fmtScalar(tp.t2_runner)}
              </span>
            </div>
          </div>
          {tp.auto_be_rule && (
            <div style={{ fontSize: 11.5, color: 'var(--color-foreground-secondary)' }}>{tp.auto_be_rule}</div>
          )}
        </div>
      )}

      {setups.length > 1 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div>
              <div className="t3-struct-title">6-Pair Live Scoreboard ({d.timeframe || 'M15'})</div>
              <div className="t3-struct-sub">
                {d.actionable_count ?? 0} actionable · {d.skip_count ?? 0} skipped (&lt;{d.threshold ?? 70})
              </div>
            </div>
            <span className="t3-pill t3-pill-info t3-mono">PINE</span>
          </div>
          <div className="t3-struct-list">
            {setups.map((s, i) => {
              const sig = String(s.signal || 'SKIP');
              const cls = sig === 'LONG' ? 't3-pill-pos' : sig === 'SHORT' ? 't3-pill-neg' : 't3-pill-neutral';
              const stp = s.trade_plan || {};
              return (
                <div key={s.symbol || i} className="t3-struct-item">
                  <div style={{ minWidth: 0 }}>
                    <div className="t3-struct-title t3-mono">
                      {s.symbol} · {s.confluence_score ?? 0}/100 ({s.factors_passed || '0/5'})
                    </div>
                    <div className="t3-struct-sub t3-mono">
                      {s.candle_json_packet?.body_wick?.candle_type || 'CLOSED'} · RVOL {s.candle_json_packet?.relative_volume?.rvol ?? '—'}× · Entry {fmtScalar(stp.entry)} · SL {fmtScalar(stp.stop_loss_1r)}
                    </div>
                  </div>
                  <span className={`t3-pill ${cls}`}>{sig}</span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {factors.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">5-Factor Confluence Breakdown ({top?.symbol})</div>
            <span className="t3-struct-sub t3-mono">{top?.bias}</span>
          </div>
          <div className="t3-struct-list">
            {factors.map((f, i) => (
              <div key={i} className="t3-struct-item">
                <div>
                  <div className="t3-struct-title">{f.factor}</div>
                  <div className="t3-struct-sub t3-mono">{f.detail}</div>
                </div>
                <span className={`t3-pill t3-mono ${f.passed ? 't3-pill-pos' : 't3-pill-neutral'}`}>
                  {f.score}/{f.max}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {rawJson && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <button
              type="button"
              className="t3-struct-title"
              style={{ textAlign: 'left', flex: 1 }}
              onClick={() => setShowJson((v) => !v)}
            >
              Raw Closed-Candle JSON Packet {showJson ? '▾' : '▸'}
            </button>
          </div>
          {showJson && (
            <pre
              className="t3-mono"
              style={{ margin: 0, padding: '10px 12px', fontSize: 10.5, lineHeight: 1.4, overflowX: 'auto', color: 'var(--color-foreground-secondary)' }}
            >
              {rawJson}
            </pre>
          )}
        </div>
      )}

      {pineCode && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <button
              type="button"
              className="t3-struct-title"
              style={{ textAlign: 'left', flex: 1 }}
              onClick={() => setShowPine((v) => !v)}
            >
              LuxAlgo/PineTS Indicator Script {showPine ? '▾' : '▸'}
            </button>
            <button
              type="button"
              className="t3-chip"
              onClick={() => {
                navigator.clipboard?.writeText(pineCode).catch(() => {});
                setCopied(true);
                window.setTimeout(() => setCopied(false), 1800);
              }}
            >
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
          {showPine && (
            <pre
              className="t3-mono"
              style={{ margin: 0, padding: '10px 12px', fontSize: 10.5, lineHeight: 1.4, overflowX: 'auto', color: 'var(--color-foreground-secondary)' }}
            >
              {pineCode}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}

/** 22. Coach Nightly Trade Autopsy & Skill Graduation (AUTOPSY — @0xNevsky Part 4) */
function CoachAutopsyView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const slipTripped = !!d.slippage_kill_switch_tripped;
  const grads: any[] = Array.isArray(d.graduated_skills) ? d.graduated_skills : [];
  const sref = d.sharpe_losing_year_ref || {};

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
          <div>
            <div className="t3-hero-label">Coach Nightly Trade Autopsy ({d.trades_analyzed ?? 0} trades)</div>
            <div className="t3-hero-value t3-mono" style={{ marginTop: 2 }}>
              WR {d.win_rate_pct ?? 0}% · PF {d.profit_factor ?? 0}
            </div>
          </div>
          <span className={`t3-pill ${slipTripped ? 't3-pill-neg' : 't3-pill-pos'}`}>
            {slipTripped ? 'SLIP BREACH' : 'FILLS OK'}
          </span>
        </div>
        <div className="t3-hero-stats">
          <div>
            <div className="t3-stat-k">Net P&amp;L</div>
            <div className="t3-stat-v t3-mono">${fmtScalar(d.net_pnl_usd)}</div>
          </div>
          <div>
            <div className="t3-stat-k">Slip Gap</div>
            <div className="t3-stat-v t3-mono">{d.avg_slippage_gap_pct ?? 0}%</div>
          </div>
          <div>
            <div className="t3-stat-k">Exam Cutoff</div>
            <div className="t3-stat-v t3-mono">{d.exam_cutoff_date || '2026-11-01'}</div>
          </div>
        </div>
      </div>

      <div className="t3-struct-card" style={{ padding: 12, gap: 6 }}>
        <div className="t3-struct-title">Testable Lesson of the Day</div>
        <div style={{ fontSize: 12.5, color: 'var(--color-foreground-secondary)', lineHeight: 1.5 }}>
          {d.lesson_of_the_day || 'No lesson generated yet.'}
        </div>
      </div>

      {grads.length > 0 && (
        <div className="t3-struct-card">
          <div className="t3-struct-head">
            <div className="t3-struct-title">Graduated Playbook Skills (3+ Wins)</div>
            <span className="t3-pill t3-pill-pos">{grads.length}</span>
          </div>
          <div className="t3-struct-list">
            {grads.map((g, i) => (
              <div key={g.id || i} className="t3-struct-item">
                <div>
                  <div className="t3-struct-title">{g.id}</div>
                  <div className="t3-struct-sub">{g.lesson}</div>
                </div>
                <span className="t3-pill t3-pill-pos t3-mono">{g.wins}W</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {sref.sharpe_1_0 != null && (
        <div className="t3-struct-card">
          <div className="t3-struct-head"><div className="t3-struct-title">Sharpe vs. Losing-Year Odds</div></div>
          <div className="t3-kv-grid">
            <div className="t3-kv-cell"><span className="t3-kv-k">Sharpe 0.5</span><span className="t3-kv-v t3-mono">{sref.sharpe_0_5}%</span></div>
            <div className="t3-kv-cell"><span className="t3-kv-k">Sharpe 1.0</span><span className="t3-kv-v t3-mono">{sref.sharpe_1_0}%</span></div>
            <div className="t3-kv-cell"><span className="t3-kv-k">Sharpe 2.0</span><span className="t3-kv-v t3-mono">{sref.sharpe_2_0}%</span></div>
            <div className="t3-kv-cell"><span className="t3-kv-k">Sharpe 3.0</span><span className="t3-kv-v t3-mono">{sref.sharpe_3_0}%</span></div>
          </div>
        </div>
      )}
    </div>
  );
}

/** 23. Deterministic 6-Trigger Kill Switches (KILLSW — @0xNevsky Part 6) */
function KillSwitchesView({ data }: { data: any }) {
  const d = data?.payload || data || {};
  const checks: any[] = Array.isArray(d.checks) ? d.checks : [];
  const flatten = !!d.should_flatten_all;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div className="t3-hero-label">Deterministic 6-Trigger Kill Switches</div>
            <div className="t3-hero-value" style={{ marginTop: 2, color: flatten ? 'var(--color-danger-foreground)' : 'var(--color-connected)' }}>
              {flatten ? 'FLATTEN TRIGGERED' : 'ALL 6 ARMED & CLEAR'}
            </div>
          </div>
          <span className={`t3-pill ${flatten ? 't3-pill-neg' : 't3-pill-pos'} t3-mono`}>
            {d.tripped_count ?? 0}/6 Tripped
          </span>
        </div>
        <div style={{ fontSize: 11.5, color: 'var(--color-foreground-secondary)' }}>
          Code-only safety wall · Live MT5 EAs remain insulated ({d.apply_to_live_mt5_eas ? 'Opted-in' : 'Protected'}).
        </div>
      </div>

      <div className="t3-struct-card">
        <div className="t3-struct-head"><div className="t3-struct-title">Live Threshold Checks</div></div>
        <div className="t3-struct-list">
          {checks.map((c, i) => (
            <div key={c.id || i} className="t3-struct-item">
              <div>
                <div className="t3-struct-title">{c.label}</div>
                <div className="t3-struct-sub t3-mono">
                  Current: {c.value}{c.unit} · Limit: {c.limit}{c.unit}
                </div>
              </div>
              <span className={`t3-pill ${c.tripped ? 't3-pill-neg' : 't3-pill-pos'}`}>
                {c.tripped ? 'TRIPPED' : 'OK'}
              </span>
            </div>
          ))}
        </div>
      </div>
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
  if (kind === 'debate') return <DebateView data={data} />;
  if (kind === 'teach') return <TeachView data={data} />;
  if (kind === 'fib') return <FibDeltaView data={data} />;
  if (kind === 'atm') return <AtmOptView data={data} />;
  if (kind === 'skeptic') return <SkepticExamView data={data} />;
  if (kind === 'mon') return <PerpMonitorView data={data} />;
  if (kind === 'book') return <OrderBookView data={data} />;
  if (kind === 'vap') return <VapView data={data} />;
  if (kind === 'ovol') return <OptionsVolView data={data} />;
  if (kind === 'pit') return <TradingPitView data={data} />;
  if (kind === 'prop') return <PropFirmView data={data} />;
  if (kind === 'vcp') return <VcpScannerView data={data} />;
  if (kind === 'lrl') return <LrlIfvgView data={data} />;
  if (kind === 'cone') return <KronosConeView data={data} />;
  if (kind === 'analog') return <AnalogOpenTapeView data={data} />;
  if (kind === 'playbook') return <PlaybookView data={data} />;
  if (kind === 'opentape') return <OpenTapeHubView data={data} />;
  if (kind === 'calc') return <CalcView data={data} />;
  if (kind === 'split_trim') return <SplitTrimView data={data} />;
  if (kind === 'tail_no') return <TailNoView data={data} />;
  if (kind === 'pine') return <PineConfluenceView data={data} />;
  if (kind === 'autopsy') return <CoachAutopsyView data={data} />;
  if (kind === 'kill_switches') return <KillSwitchesView data={data} />;
  return <GenericDataView data={data} />;
}
