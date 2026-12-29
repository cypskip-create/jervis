import React, { useMemo, useState } from 'react';
import {
  Activity,
  BarChart3,
  BookOpen,
  Calculator,
  Compass,
  Cpu,
  Database,
  FileText,
  Flame,
  Globe,
  Layers,
  MessageSquare,
  PlusCircle,
  Scale,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Target,
  TrendingUp,
} from 'lucide-react';
import { MarketFeedBundle } from '../App';
import { JervisApiClient } from '../lib/api';
import { StructuredKind, StructuredOutput } from '../components/StructuredOutput';
import { Button, ListRow, ListSection, Sheet, Skeleton, Sparkline } from '../components/ui/T3Primitives';
import { KenyaStocksHub } from './KenyaStocksScreen';

const WORKBENCH_SYMS = ['XAUUSD', 'EURUSD', 'USDJPY', 'BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'NAS100', 'NVDA'];

function fmtPx(price: number, digits?: number): string {
  if (!Number.isFinite(price) || price <= 0) return '—';
  if (typeof digits === 'number' && digits >= 0 && digits <= 6) return price.toFixed(digits);
  if (price >= 1000) return price.toFixed(2);
  if (price >= 10) return price.toFixed(3);
  return price.toFixed(4);
}

export function QuantScreen({
  api,
  state,
  bundle,
  fearGreed,
  wallStatus,
  onRefresh,
  onToast,
  onOpenQuickOrder,
}: {
  api: JervisApiClient;
  state: any;
  bundle?: MarketFeedBundle;
  fearGreed: any;
  wallStatus: any;
  onRefresh: () => void;
  onToast: (msg: string) => void;
  onOpenQuickOrder?: (symbol: string) => void;
}) {
  const [sym, setSym] = useState('XAUUSD');
  const [tf, setTf] = useState<'H1' | 'H4' | 'D1'>('H1');
  const [sheetTitle, setSheetTitle] = useState('');
  const [sheetKind, setSheetKind] = useState<StructuredKind>('generic');
  const [sheetData, setSheetData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  // Interactive Kenya T-Bill / Bond Yield Calculator (YAS)
  const [yasOpen, setYasOpen] = useState(false);
  const [kenyaOpen, setKenyaOpen] = useState(false);
  const [yasFace, setYasFace] = useState('500000');
  const [yasYield, setYasYield] = useState('11.5');
  const [yasTenor, setYasTenor] = useState('91');
  const [yasResult, setYasResult] = useState<any>(null);

  // Live quote preview for whichever symbol the user taps in the workbench!
  const activeQuote = useMemo(() => {
    const mkts = bundle?.markets || {};
    const liveTicks = bundle?.liveTicks || {};
    const combined = [
      ...(Array.isArray(mkts?.forex?.quotes) ? mkts.forex.quotes : []),
      ...(Array.isArray(mkts?.commodities) ? mkts.commodities : []),
      ...(Array.isArray(mkts?.global_indices) ? mkts.global_indices : []),
      ...(Array.isArray(mkts?.crypto?.quotes) ? mkts.crypto.quotes : []),
    ];
    const base = combined.find((q: any) => String(q?.symbol || '').toUpperCase() === sym) || null;
    const tk = liveTicks[sym];
    if (!base && !tk) return null;
    return {
      ...(base || { symbol: sym, name: sym }),
      price: tk?.price ?? tk?.bid ?? base?.price ?? 0,
      change_pct: tk?.change_pct ?? base?.change_pct ?? 0,
      bid: tk?.bid ?? base?.bid,
      ask: tk?.ask ?? base?.ask,
    };
  }, [bundle, sym]);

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
  const qChg = Number(activeQuote?.change_pct ?? 0);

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
          <div style={{ height: 6, borderRadius: 99, background: 'var(--color-secondary)', overflow: 'hidden' }}>
            <div
              style={{
                width: `${Math.max(4, Math.min(100, fgScore))}%`,
                height: '100%',
                borderRadius: 99,
                transition: 'width 300ms ease',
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

      {/* Interactive On-Demand Symbol Quant Workbench with Live Preview */}
      <ListSection
        title="Symbol quant workbench"
        footer="Tap any instrument to inspect live pricing, then run committee debate, structure markup, Fib+Delta, or ATM optimization."
      >
        <div style={{ padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          {/* Symbol Selector Pills */}
          <div className="t3-chips">
            {WORKBENCH_SYMS.map((s) => (
              <button
                key={s}
                type="button"
                className="t3-chip t3-mono"
                style={
                  sym === s
                    ? {
                        background: 'var(--color-prominent-action)',
                        color: 'var(--color-prominent-action-foreground)',
                        borderColor: 'transparent',
                        fontWeight: 700,
                      }
                    : undefined
                }
                onClick={() => setSym(s)}
              >
                {s}
              </button>
            ))}
          </div>

          {/* Live Selected Symbol Snapshot Strip (Immediately responds when tapping any symbol!) */}
          <div
            style={{
              padding: '10px 12px',
              borderRadius: 14,
              background: 'var(--color-secondary)',
              border: '0.5px solid var(--color-border-subtle)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 10,
            }}
          >
            <div style={{ minWidth: 0 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <span className="t3-mono" style={{ fontSize: 14, fontWeight: 700 }}>
                  {sym}
                </span>
                <span className="t3-pill t3-pill-neutral t3-mono">{tf}</span>
                {activeQuote && (
                  <span className={`t3-pill t3-mono ${qChg >= 0 ? 't3-pill-pos' : 't3-pill-neg'}`}>
                    {qChg >= 0 ? '+' : ''}
                    {qChg.toFixed(2)}%
                  </span>
                )}
              </div>
              <div className="t3-mono" style={{ fontSize: 12.5, color: 'var(--color-foreground-secondary)', marginTop: 3 }}>
                {activeQuote ? fmtPx(Number(activeQuote.price), activeQuote.digits) : 'Ready for study'}
                {activeQuote?.bid != null && activeQuote?.ask != null
                  ? ` · ${fmtPx(activeQuote.bid, activeQuote.digits)} / ${fmtPx(activeQuote.ask, activeQuote.digits)}`
                  : ''}
              </div>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              {Array.isArray(activeQuote?.sparkline) && activeQuote.sparkline.length > 2 && (
                <Sparkline values={activeQuote.sparkline} positive={qChg >= 0} width={52} height={24} />
              )}
              {onOpenQuickOrder && (
                <button
                  type="button"
                  className="t3-icon-circle"
                  title={`Quick trade ${sym}`}
                  onClick={() => onOpenQuickOrder(sym)}
                >
                  <PlusCircle size={15} />
                </button>
              )}
            </div>
          </div>

          {/* Timeframe Selector */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <span style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>Study timeframe</span>
            <div style={{ display: 'flex', gap: 6 }}>
              {(['H1', 'H4', 'D1'] as const).map((tOpt) => (
                <button
                  key={tOpt}
                  type="button"
                  className="t3-chip t3-mono"
                  style={
                    tf === tOpt
                      ? {
                          background: 'var(--color-prominent-action)',
                          color: 'var(--color-prominent-action-foreground)',
                          borderColor: 'transparent',
                        }
                      : undefined
                  }
                  onClick={() => setTf(tOpt)}
                >
                  {tOpt}
                </button>
              ))}
            </div>
          </div>

          {/* Dedicated Institutional Study Launchers */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 7, marginTop: 2 }}>
            <Button
              tone="primary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} · 4-Agent Debate`, 'debate', () => api.runDebate(sym))}
            >
              <Sparkles size={13} /> 4-Agent Debate
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} (${tf}) · Pine 5-Factor`, 'pine', () => api.getSuitePine(sym, tf))}
            >
              <Target size={13} /> Pine 5-Factor
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} (${tf}) · Kronos Cone`, 'cone', () => api.getSuiteCone(sym, tf))}
            >
              <Activity size={13} /> Kronos Cone
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} (${tf}) · LRL + iFVG`, 'lrl', () => api.getLrlIfvg(sym, tf))}
            >
              <Target size={13} /> LRL + iFVG 1:1
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} · Options Vol (OVOL)`, 'ovol', () => api.getSuiteOvol(sym))}
            >
              <Flame size={13} /> Options Vol
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} · L2 Book & Tape`, 'book', () => api.getSuiteBook(sym))}
            >
              <BookOpen size={13} /> L2 Book &amp; BIG
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} · 7D VAP Profile`, 'vap', () => api.getSuiteVap(sym))}
            >
              <BarChart3 size={13} /> 7D VAP Profile
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} · OpenTape Analog`, 'analog', () => api.getSuiteAnalog(sym))}
            >
              <Compass size={13} /> OpenTape 6 Rules
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} · Position & Borrow Calc`, 'calc', () => api.getSuiteCalc({ symbol: sym }))}
            >
              <Scale size={13} /> Position Calc
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} (${tf}) · Teach Markup`, 'teach', () => api.getTeachMarkup(sym, tf))}
            >
              <Layers size={13} /> Teach Markup
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} (${tf}) · Fib + Delta`, 'fib', () => api.getZeiiermanFib(sym, tf))}
            >
              <TrendingUp size={13} /> Fib + Delta
            </Button>
            <Button
              tone="secondary"
              size="compact"
              fullWidth
              onClick={() => openModule(`${sym} (${tf}) · ATM TP/SL`, 'atm', () => api.getAtmOptimize(sym, tf))}
            >
              <SlidersHorizontal size={13} /> ATM TP/SL
            </Button>
          </div>
          <Button
            tone="secondary"
            size="compact"
            fullWidth
            onClick={() => openModule(`${sym} · Skeptic OOS Exam`, 'skeptic', () => api.runSkepticExam(sym))}
          >
            Run Skeptic OOS Stress Exam ({sym})
          </Button>
        </div>
      </ListSection>

      {/* Bloomberg Terminal Pro Suite */}
      <ListSection
        title="Bloomberg Terminal Pro Suite"
        footer="6-Pair Closed-Candle Desk, Hyperliquid Monitor, AI Trading Pit, Coach Autopsy, Prop MC, VCP & OpenTape."
      >
        <ListRow
          icon={<Target size={15} />}
          title="6-Pair Closed-Candle Desk (PINE)"
          description="BTC/ETH/SOL/LINK/AVAX/SUI 5-factor JSON score (≥70 gate · T1 BE)"
          chevron
          onClick={() => openModule('6-Pair Closed-Candle Desk (PINE)', 'pine', () => api.getSuitePine(undefined, 'M15'))}
        />
        <ListRow
          icon={<BarChart3 size={15} />}
          title="Bloomberg Monitor (MON)"
          description="Hyperliquid 185+ perps & multi-asset live board"
          chevron
          onClick={() => openModule('Bloomberg Monitor (MON)', 'mon', () => api.getSuiteMon('ALL'))}
        />
        <ListRow
          icon={<MessageSquare size={15} />}
          title="AI Trading Pit (PIT)"
          description="Cited multi-agent analyst feed & quote-verified targets"
          chevron
          onClick={() => openModule('AI Trading Pit (PIT)', 'pit', () => api.getSuitePit())}
        />
        <ListRow
          icon={<Scale size={15} />}
          title="Prop-Firm 2-Bullet Optimizer (PROP)"
          description="Monte Carlo eval pass rate, payout rate & optimal bullet sizing"
          chevron
          onClick={() => openModule('Prop-Firm 2-Bullet Optimizer', 'prop', () => api.getSuiteProp())}
        />
        <ListRow
          icon={<TrendingUp size={15} />}
          title="Weekly VCP Base Scanner (VCP)"
          description="10-week tightening coils, pivot proximity & breakout volume"
          chevron
          onClick={() => openModule('Weekly VCP Base Scanner', 'vcp', () => api.getSuiteVcp('ALL'))}
        />
        <ListRow
          icon={<BookOpen size={15} />}
          title="Futures ORB & IB Playbook (PLAYBOOK)"
          description="7 OOS-validated NQ/ES session breakout & IB templates"
          chevron
          onClick={() => openModule('Futures ORB Playbook', 'playbook', () => api.getSuitePlaybook())}
        />
        <ListRow
          icon={<Database size={15} />}
          title="OpenTape Free Data Hub (OPENTAPE)"
          description="42+ keyless trading endpoints ($0) & Firecrawl Alexandria"
          chevron
          onClick={() => openModule('OpenTape Free Data Hub', 'opentape', () => api.getSuiteOpentape(false))}
        />
        <ListRow
          icon={<FileText size={15} />}
          title="Coach Nightly Trade Autopsy (AUTOPSY)"
          description="Fill slippage drift vs 0.10%, daily lesson & 3-win skill graduation"
          chevron
          onClick={() => openModule('Coach Trade Autopsy (AUTOPSY)', 'autopsy', () => api.getCoachAutopsy())}
        />
        <ListRow
          icon={<Sparkles size={15} />}
          title="Opus Luck Bar & Focus Bandit"
          description="Multiple-testing Sharpe hurdle & Thompson Sampling next arm"
          chevron
          onClick={() =>
            openModule('Research Luck Bar & Focus Bandit', 'generic', async () => {
              const [luck, bandit] = await Promise.all([
                api.getResearchLuckBar(),
                api.getResearchFocusBandit(),
              ]);
              return {
                title: 'Autonomous Research Calibration',
                summary: `Recommended next focus: ${bandit.chosen_focus || bandit.selected_arm || '—'} · Hurdle t-stat: ${luck.required_t_stat ?? '—'}`,
                luck_bar: luck,
                focus_bandit: bandit,
              };
            })
          }
        />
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
        <ListRow
          icon={<ShieldAlert size={15} />}
          title="6-Trigger Kill Switches (KILLSW)"
          description="DD ≥15%, Daily Loss >2%, Drift >0.10%, Stale >5m, Errs ≥3/hr"
          chevron
          onClick={() => openModule('6-Trigger Kill Switches', 'kill_switches', () => api.getWallKillSwitches())}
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
          icon={<TrendingUp size={15} />}
          title="Kenyan Stocks 1000x Research (NSE)"
          description="25 NSE companies · Fair Value, Bank KPIs, Bear/Base/Bull Predictor & Live News"
          chevron
          onClick={() => setKenyaOpen(true)}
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

      {/* Quant Module Output Sheet (Draggable with Full-Screen Detent!) */}
      <Sheet open={!!sheetTitle} onClose={() => setSheetTitle('')} title={sheetTitle}>
        {loading ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <Skeleton height={92} radius={16} />
            <Skeleton height={130} radius={16} />
            <Skeleton height={92} radius={16} />
          </div>
        ) : (
          <StructuredOutput kind={sheetKind} data={sheetData} />
        )}
      </Sheet>

      {/* Kenyan Stocks 1000x Research Hub Sheet */}
      <Sheet open={kenyaOpen} onClose={() => setKenyaOpen(false)} title="Kenyan Stocks Research (NSE 1000x)">
        <KenyaStocksHub api={api} />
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
                  style={
                    yasTenor === d
                      ? { background: 'var(--color-prominent-action)', color: 'var(--color-prominent-action-foreground)', borderColor: 'transparent' }
                      : undefined
                  }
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
