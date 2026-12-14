import React, { useState } from 'react';
import { BarChart3, Calculator, Cpu, FileText, Globe, Layers, ShieldAlert, Sparkles } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { StructuredKind, StructuredOutput } from '../components/StructuredOutput';
import { Button, ListRow, ListSection, Sheet, Sparkline } from '../components/ui/T3Primitives';

const WORKBENCH_SYMS = ['XAUUSD', 'EURUSD', 'USDJPY', 'GBPUSD', 'BTCUSDT', 'NAS100'];

export function QuantScreen({
  api,
  state,
  fearGreed,
  wallStatus,
  onRefresh,
  onToast,
}: {
  api: JervisApiClient;
  state: any;
  fearGreed: any;
  wallStatus: any;
  onRefresh: () => void;
  onToast: (msg: string) => void;
}) {
  const [sym, setSym] = useState('XAUUSD');
  const [tf, setTf] = useState<'H1' | 'H4' | 'D1'>('H1');
  const [sheetTitle, setSheetTitle] = useState('');
  const [sheetKind, setSheetKind] = useState<StructuredKind>('generic');
  const [sheetData, setSheetData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  // Interactive Kenya T-Bill / Bond Yield Calculator (YAS)
  const [yasOpen, setYasOpen] = useState(false);
  const [yasFace, setYasFace] = useState('500000');
  const [yasYield, setYasYield] = useState('11.5');
  const [yasTenor, setYasTenor] = useState('91');
  const [yasResult, setYasResult] = useState<any>(null);

  const openModule = async (title: string, kind: StructuredKind, loader: () => Promise<any>) => {
    setSheetTitle(title);
    setSheetKind(kind);
    setSheetData(null);
    setLoading(true);
    try {
      const payload = await loader();
      setSheetData(payload);
    } catch (e: any) {
      setSheetKind('markdown');
      setSheetData(`**Error:** ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  const killed = !!wallStatus?.kill_file_present;
  const fgScore = Number(fearGreed?.score ?? 50);
  const fgLabel = String(fearGreed?.label || 'NEUTRAL');
  const regime = state?.intelligence?.portfolio_regime?.regime || state?.intelligence?.portfolio_regime?.state || 'NORMAL';

  return (
    <>
      <div className="t3-page-head">
        <div>
          <h1 className="t3-page-title">Quant</h1>
          <div className="t3-page-sub">Pocket quant desk · regime, studies &amp; risk wall</div>
        </div>
      </div>

      {/* Live Market Fear & Greed + Portfolio Regime Hero Card */}
      {fearGreed && (
        <div className="t3-hero-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10 }}>
            <div>
              <div className="t3-hero-label">Market Sentiment · Regime: {regime}</div>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginTop: 2 }}>
                <span className="t3-hero-value t3-mono">{fgScore}</span>
                <span
                  className={`t3-pill ${
                    fgScore >= 60 ? 't3-pill-pos' : fgScore <= 40 ? 't3-pill-neg' : 't3-pill-warn'
                  }`}
                >
                  {fgLabel}
                </span>
              </div>
            </div>
            {Array.isArray(fearGreed.sparkline) && fearGreed.sparkline.length > 2 && (
              <Sparkline values={fearGreed.sparkline} positive={fgScore >= 50} width={86} height={30} />
            )}
          </div>
          <div style={{ height: 6, borderRadius: 99, background: 'var(--color-card)', overflow: 'hidden' }}>
            <div
              style={{
                width: `${Math.max(4, Math.min(100, fgScore))}%`,
                height: '100%',
                borderRadius: 99,
                background: fgScore >= 60 ? 'var(--color-connected)' : fgScore <= 40 ? 'var(--color-danger-foreground)' : 'var(--color-warning-foreground)',
              }}
            />
          </div>
          <div className="t3-hero-stats" style={{ paddingTop: 8 }}>
            <div>
              <div className="t3-stat-k">VIX</div>
              <div className="t3-stat-v t3-mono">{fearGreed.vix ?? '—'}</div>
            </div>
            <div>
              <div className="t3-stat-k">1W Ago</div>
              <div className="t3-stat-v t3-mono">{fearGreed.week_ago ?? '—'}</div>
            </div>
            <div>
              <div className="t3-stat-k">1M Ago</div>
              <div className="t3-stat-v t3-mono">{fearGreed.month_ago ?? '—'}</div>
            </div>
          </div>
        </div>
      )}

      {/* Interactive On-Demand Symbol Quant Workbench */}
      <ListSection
        title="Symbol quant workbench"
        footer="Select any instrument & timeframe, then run institutional desk studies on demand."
      >
        <div style={{ padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div className="t3-chips">
            {WORKBENCH_SYMS.map((s) => (
              <button
                key={s}
                type="button"
                className="t3-chip t3-mono"
                style={sym === s ? { background: 'var(--color-primary)', color: '#fff', borderColor: 'transparent' } : undefined}
                onClick={() => setSym(s)}
              >
                {s}
              </button>
            ))}
          </div>
          <div style={{ display: 'flex', gap: 6 }}>
            {(['H1', 'H4', 'D1'] as const).map((tOpt) => (
              <button
                key={tOpt}
                type="button"
                className="t3-chip t3-mono"
                style={tf === tOpt ? { background: 'var(--color-prominent-action)', color: 'var(--color-prominent-action-foreground)' } : undefined}
                onClick={() => setTf(tOpt)}
              >
                {tOpt}
              </button>
            ))}
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 7, marginTop: 2 }}>
            <Button
              tone="primary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} · 4-Agent Debate`, 'generic', () => api.runDebate(sym))}
            >
              <Sparkles size={13} /> 4-Agent Debate
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} (${tf}) · Teach Mode`, 'generic', () => api.getTeachMarkup(sym, tf))}
            >
              <Layers size={13} /> Teach Markup
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} (${tf}) · Zeiierman Fib`, 'generic', () => api.getZeiiermanFib(sym, tf))}
            >
              Fib + Delta
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} (${tf}) · ATM Optimizer`, 'generic', () => api.getAtmOptimize(sym, tf))}
            >
              ATM TP/SL
            </Button>
          </div>
          <Button
            tone="secondary"
            size="compact"
            fullWidth
            onClick={() => openModule(`${sym} · Skeptic Stress Exam`, 'generic', () => api.runSkepticExam(sym))}
          >
            Run Skeptic OOS Stress Exam ({sym})
          </Button>
        </div>
      </ListSection>

      {/* Deterministic Risk Wall */}
      <ListSection
        title="Deterministic Risk Wall"
        footer="Non-AI hard safety gate protecting all isolated lab bots. Live MT5 EAs remain insulated."
      >
        <ListRow
          icon={<ShieldAlert size={15} color={killed ? 'var(--color-danger-foreground)' : 'var(--color-connected)'} />}
          title="Wall status & 5-rung ladder"
          description={killed ? 'KILL sentinel file active — all lab bots halted' : 'Armed & healthy · Tap for guardrails'}
          trailing={
            <span className={`t3-pill ${killed ? 't3-pill-neg' : 't3-pill-pos'}`}>
              {killed ? 'KILLED' : 'OK'}
            </span>
          }
          chevron
          onClick={() => openModule('Risk Wall Rules & Ladder', 'wall', () => api.getWallStatus())}
        />
        <div style={{ padding: '10px 12px', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
          <Button
            tone="danger"
            size="compact"
            fullWidth
            onClick={async () => {
              await api.triggerWallKill('Mobile operator emergency KILL');
              onToast('KILL sentinel dropped');
              onRefresh();
            }}
          >
            Drop KILL file
          </Button>
          <Button
            tone="secondary"
            size="compact"
            fullWidth
            onClick={async () => {
              await api.clearWallKill();
              onToast('KILL sentinel cleared');
              onRefresh();
            }}
          >
            RESTART
          </Button>
        </div>
      </ListSection>

      {/* Institutional Desks & Pricers */}
      <ListSection title="Desks, macro & pricers">
        <ListRow
          icon={<Cpu size={15} />}
          title="Crypto Majors Pro scan"
          description="Hyperliquid vs Binance funding arb + 5m OI + TSMOM"
          chevron
          onClick={() => openModule('Crypto Majors Pro', 'majors', () => api.scanCryptoMajors())}
        />
        <ListRow
          icon={<BarChart3 size={15} />}
          title="Institutional macro (COT / VIX / Funding)"
          description="CFTC Leveraged Funds, Cboe VIX curve & perp funding"
          chevron
          onClick={() => openModule('Institutional Macro', 'macro', () => api.getInstitutionalSnapshot())}
        />
        <ListRow
          icon={<FileText size={15} />}
          title="Morning Sheet"
          description="Regime, exam ledger, fleet health & daily brief"
          chevron
          onClick={() =>
            openModule('Morning Sheet', 'markdown', async () => {
              const r = await api.getMorningSheet();
              return r.markdown || r;
            })
          }
        />
        <ListRow
          icon={<Calculator size={15} />}
          title="Kenya T-Bill & Bond Yield Pricer (YAS)"
          description="Net yield after 15% WHT, discount price & maturity payout"
          chevron
          onClick={() => {
            setYasResult(null);
            setYasOpen(true);
          }}
        />
        <ListRow
          icon={<Globe size={15} />}
          title="Deployment blueprint"
          description="MT5, Hyperliquid, Polygon CLOB & Solana VPS rails"
          chevron
          onClick={() => openModule('Deployment Rails', 'deploy', () => api.getDeploymentBlueprint())}
        />
      </ListSection>

      {/* Quant Module Output Sheet */}
      <Sheet open={!!sheetTitle} onClose={() => setSheetTitle('')} title={sheetTitle}>
        {loading ? (
          <div style={{ fontSize: 12.5, color: 'var(--color-foreground-muted)' }}>Running live analysis…</div>
        ) : (
          <StructuredOutput kind={sheetKind} data={sheetData} />
        )}
      </Sheet>

      {/* Kenya T-Bill / Bond Yield Pricer Sheet */}
      <Sheet open={yasOpen} onClose={() => setYasOpen(false)} title="Kenya T-Bill Pricer (YAS)">
        <ListSection title="CBK T-Bill parameters">
          <label className="t3-input-row">
            <span className="t3-input-label">Face KES</span>
            <input className="t3-input-field t3-mono" inputMode="decimal" value={yasFace} onChange={(e) => setYasFace(e.target.value)} />
          </label>
          <label className="t3-input-row">
            <span className="t3-input-label">Yield %</span>
            <input className="t3-input-field t3-mono" inputMode="decimal" value={yasYield} onChange={(e) => setYasYield(e.target.value)} />
          </label>
          <div className="t3-input-row">
            <span className="t3-input-label">Tenor</span>
            <div style={{ display: 'flex', gap: 6 }}>
              {['91', '182', '364'].map((d) => (
                <button
                  key={d}
                  type="button"
                  className="t3-chip t3-mono"
                  style={yasTenor === d ? { background: 'var(--color-primary)', color: '#fff', borderColor: 'transparent' } : undefined}
                  onClick={() => setYasTenor(d)}
                >
                  {d}d
                </button>
              ))}
            </div>
          </div>
        </ListSection>
        <Button
          tone="primary"
          fullWidth
          onClick={async () => {
            try {
              const r = await api.priceBondYas({
                mode: 'KENYA_TBILL',
                face_value: Number(yasFace) || 500000,
                yield_pct: Number(yasYield) || 11.5,
                tbill_tenor_days: Number(yasTenor) || 91,
              });
              setYasResult(r.yas || r);
            } catch (e: any) {
              onToast(e.message || 'Pricing failed');
            }
          }}
        >
          Calculate Net Payout
        </Button>
        {yasResult && <StructuredOutput kind="generic" data={yasResult} />}
      </Sheet>
    </>
  );
}
