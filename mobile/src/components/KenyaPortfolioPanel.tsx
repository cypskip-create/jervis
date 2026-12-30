import React, { useEffect, useState } from 'react';
import { ExternalLink, PlusCircle, RefreshCw, Sparkles, Trash2 } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { Button, ListRow, ListSection, SegmentedControl, Sheet, Skeleton } from './ui/T3Primitives';

const NSE_SYMBOLS = [
  'SCOM', 'EQTY', 'KCB', 'EABL', 'COOP', 'ABSA', 'SCBK', 'NCBA', 'BAT', 'SBIC',
  'KEGN', 'KPLC', 'DTK', 'IMH', 'BKG', 'JUB', 'BAMB', 'CARB', 'TOTL', 'CTUM',
  'NMG', 'BRIT', 'CIC', 'KNRE', 'NSE',
];

function fmtN(v: any, d = 2): string {
  if (v == null || Number.isNaN(Number(v))) return 'N/A';
  return Number(v).toLocaleString('en-KE', { minimumFractionDigits: d, maximumFractionDigits: d });
}

function fmtInt(v: any): string {
  if (v == null || Number.isNaN(Number(v))) return '0';
  return Math.round(Number(v)).toLocaleString('en-KE');
}

function fmtKes(v: any, d = 0): string {
  return `KES ${fmtN(v ?? 0, d)}`;
}

function fmtSignedKes(v: any, d = 0): string {
  const n = Number(v || 0);
  return `${n >= 0 ? '+' : '-'}KES ${fmtN(Math.abs(n), d)}`;
}

function fmtPct(v: any, sign = false): string {
  if (v == null || Number.isNaN(Number(v))) return 'N/A';
  const n = Number(v);
  return `${sign && n > 0 ? '+' : ''}${n.toFixed(1)}%`;
}

// Simply Wall St 5-Axis Snowflake SVG for Mobile
export function MobileSnowflakeSvg({ snowflake, size = 178 }: { snowflake: any; size?: number }) {
  const axes = snowflake?.axes || { value: 0, future: 0, past: 0, health: 0, dividend: 0 };
  const total = Number(snowflake?.total || 0);
  const cx = size / 2;
  const cy = size / 2 + 2;
  const maxR = size * 0.32;
  const labels = [
    { key: 'value', text: 'VAL' },
    { key: 'future', text: 'FUT' },
    { key: 'past', text: 'PAST' },
    { key: 'health', text: 'HLTH' },
    { key: 'dividend', text: 'DIV' },
  ];
  const color = total >= 20 ? '#22c58b' : total >= 13 ? '#e5a00d' : '#f05252';
  const fill = total >= 20 ? 'rgba(34,197,139,0.28)' : total >= 13 ? 'rgba(229,160,13,0.26)' : 'rgba(240,82,82,0.24)';

  const polar = (idx: number, ratio: number): [number, number] => {
    const ang = -Math.PI / 2 + (idx * 2 * Math.PI) / 5;
    return [cx + Math.cos(ang) * maxR * ratio, cy + Math.sin(ang) * maxR * ratio];
  };

  const dataPts = labels
    .map((l, i) => polar(i, Math.max(0.4, Math.min(6, Number(axes[l.key] || 0))) / 6).map((n) => n.toFixed(1)).join(','))
    .join(' ');

  return (
    <svg viewBox={`0 0 ${size} ${size}`} width={size} height={size} style={{ display: 'block', margin: '0 auto' }}>
      {[0.33, 0.66, 1.0].map((r) => (
        <polygon
          key={r}
          points={labels.map((_, i) => polar(i, r).map((n) => n.toFixed(1)).join(',')).join(' ')}
          fill="none"
          stroke="var(--color-border-subtle)"
          strokeWidth={1}
        />
      ))}
      {labels.map((l, i) => {
        const [x2, y2] = polar(i, 1.0);
        const [lx, ly] = polar(i, 1.28);
        const sc = Number(axes[l.key] || 0);
        return (
          <g key={l.key}>
            <line x1={cx} y1={cy} x2={x2} y2={y2} stroke="var(--color-border-subtle)" strokeWidth={1} />
            <text x={lx} y={ly - 3} textAnchor="middle" fill="var(--color-foreground-muted)" fontSize={8.5} fontWeight={700}>
              {l.text}
            </text>
            <text x={lx} y={ly + 8} textAnchor="middle" fill={color} fontSize={9} fontWeight={700}>
              {sc.toFixed(1)}
            </text>
          </g>
        );
      })}
      <polygon points={dataPts} fill={fill} stroke={color} strokeWidth={2} strokeLinejoin="round" />
      <circle cx={cx} cy={cy} r={13} fill="var(--color-surface)" stroke={color} strokeWidth={1.5} />
      <text x={cx} y={cy + 3.5} textAnchor="middle" fill={color} fontSize={10} fontWeight={700}>
        {Math.round(total)}
      </text>
    </svg>
  );
}

// Smooth Dual-Line Benchmark / Value SVG Chart for Mobile
function DualPerfSvg({
  series,
  mode,
  height = 110,
}: {
  series: any[];
  mode: 'value' | 'return';
  height?: number;
}) {
  const width = 320;
  const padX = 8;
  const padY = 10;
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;

  if (!Array.isArray(series) || series.length < 2) {
    return (
      <div style={{ height, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
        Add an NSE stock to track live performance &amp; market alpha
      </div>
    );
  }

  const pVals = series.map((pt) => (mode === 'value' ? Number(pt.portfolio_value_kes || 0) : Number(pt.portfolio_return_pct || 0)));
  const bVals = series.map((pt) => (mode === 'value' ? Number(pt.cost_basis_kes || 0) : Number(pt.benchmark_return_pct || 0)));
  const all = [...pVals, ...bVals];
  let minV = Math.min(...all);
  let maxV = Math.max(...all);
  if (Math.abs(maxV - minV) < 1e-6) {
    minV -= 1;
    maxV += 1;
  }

  const xOf = (i: number) => padX + (i / Math.max(1, series.length - 1)) * innerW;
  const yOf = (v: number) => padY + innerH - ((v - minV) / (maxV - minV)) * innerH;

  const pPath = pVals.map((v, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(' ');
  const bPath = bVals.map((v, i) => `${i === 0 ? 'M' : 'L'}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(' ');
  const area = `${pPath} L${xOf(series.length - 1).toFixed(1)},${(padY + innerH).toFixed(1)} L${xOf(0).toFixed(1)},${(padY + innerH).toFixed(1)} Z`;
  const lastP = pVals[pVals.length - 1];
  const lastB = bVals[bVals.length - 1];
  const color = (mode === 'value' ? lastP >= lastB : lastP >= 0) ? '#22c58b' : '#f05252';

  return (
    <svg viewBox={`0 0 ${width} ${height}`} style={{ width: '100%', height, display: 'block' }}>
      <path d={area} fill={color} fillOpacity={0.14} />
      <path d={bPath} fill="none" stroke="#e5a00d" strokeWidth={1.4} strokeDasharray="4,3" />
      <path d={pPath} fill="none" stroke={color} strokeWidth={2.1} strokeLinejoin="round" />
      <circle cx={xOf(series.length - 1)} cy={yOf(lastP)} r={3} fill={color} />
    </svg>
  );
}

// ---------------------------------------------------------------------------
// 1. Compact Mobile Homepage Kenyan Stocks Performance Card (mirrors Forex Card!)
// ---------------------------------------------------------------------------
export function HomeStockPortfolioCard({
  api,
  onToast,
}: {
  api: JervisApiClient;
  onToast?: (msg: string) => void;
}) {
  const [mode, setMode] = useState<'value' | 'NASI' | 'SPX500' | 'TBILL364'>('value');
  const [data, setData] = useState<any>(null);
  const [sheetOpen, setSheetOpen] = useState(false);

  const load = async (m = mode) => {
    try {
      const bm = m === 'value' ? 'NASI' : m;
      const res = await api.getKenyaPortfolio(bm, '6M', false, false);
      setData(res);
    } catch {
      // silent on home card
    }
  };

  useEffect(() => {
    load(mode);
  }, [mode]);

  const sum = data?.summary || {};
  const div = data?.dividends || {};
  const perf = data?.performance || {};
  const hasHoldings = !!data?.has_holdings;
  const totalRet = Number(sum.total_return_kes || 0);
  const dayPnl = Number(sum.day_pnl_kes || 0);

  return (
    <>
      <div className="t3-hero-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10 }}>
          <div>
            <div className="t3-hero-label">
              Kenyan Stocks Portfolio · NSE ({data?.holdings_count || 0})
            </div>
            <div className="t3-hero-value t3-mono" style={{ fontSize: 'calc(24px * var(--text-scale))', marginTop: 2 }}>
              {fmtKes(sum.total_value_kes || 0, 0)}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 3, flexWrap: 'wrap' }} className="t3-mono">
              {hasHoldings ? (
                <>
                  <span style={{ fontSize: 12, fontWeight: 600, color: totalRet >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                    {fmtSignedKes(totalRet, 0)} ({fmtPct(sum.total_return_pct, true)})
                  </span>
                  <span style={{ fontSize: 11, color: 'var(--color-foreground-muted)' }}>
                    {mode === 'value'
                      ? `· Divs ${fmtKes(div.annual_net_kes, 0)}/yr`
                      : `· ${fmtPct(perf.alpha_pct, true)} vs ${perf.benchmark}`}
                  </span>
                </>
              ) : (
                <span style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                  Tap below to add NSE holdings &amp; track live returns
                </span>
              )}
            </div>
          </div>
          <Button size="compact" tone="primary" onClick={() => setSheetOpen(true)}>
            <PlusCircle size={13} /> {hasHoldings ? 'Manage' : 'Add Stock'}
          </Button>
        </div>

        {/* Benchmark Mode Pills */}
        <div className="t3-chips" style={{ marginTop: 6 }}>
          {(
            [
              ['value', 'KES Value'],
              ['NASI', 'vs Kenya'],
              ['SPX500', 'vs S&P 500'],
              ['TBILL364', 'vs T-Bill'],
            ] as const
          ).map(([id, lbl]) => (
            <button
              key={id}
              type="button"
              className="t3-chip t3-mono"
              style={
                mode === id
                  ? {
                      background: 'var(--color-prominent-action)',
                      color: 'var(--color-prominent-action-foreground)',
                      borderColor: 'transparent',
                      fontWeight: 700,
                    }
                  : undefined
              }
              onClick={() => setMode(id)}
            >
              {lbl}
            </button>
          ))}
        </div>

        <DualPerfSvg series={hasHoldings ? perf.series : []} mode={mode === 'value' ? 'value' : 'return'} height={68} />

        {hasHoldings && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 6, paddingTop: 8, borderTop: '0.5px solid var(--color-separator)' }}>
            <div>
              <div className="t3-stat-k">Today</div>
              <div className="t3-stat-v t3-mono" style={{ fontSize: 11.5, color: dayPnl >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                {fmtSignedKes(dayPnl, 0)}
              </div>
            </div>
            <div>
              <div className="t3-stat-k">Fair Value</div>
              <div className="t3-stat-v t3-mono" style={{ fontSize: 11.5, color: 'var(--color-connected)' }}>
                {fmtPct(data?.valuation?.margin_of_safety_pct, true)} MoS
              </div>
            </div>
            <div>
              <div className="t3-stat-k">Snowflake</div>
              <div className="t3-stat-v t3-mono" style={{ fontSize: 11.5 }}>
                {data?.snowflake?.total || 0}/30
              </div>
            </div>
            <div>
              <div className="t3-stat-k">Net Yield</div>
              <div className="t3-stat-v t3-mono" style={{ fontSize: 11.5, color: 'var(--color-connected)' }}>
                {fmtPct(div.yield_net_pct)}
              </div>
            </div>
          </div>
        )}
      </div>

      <Sheet
        open={sheetOpen}
        onClose={() => {
          setSheetOpen(false);
          load(mode);
        }}
        title="Kenyan Stocks Portfolio & Discovery"
      >
        <KenyaPortfolioView api={api} onToast={onToast} />
      </Sheet>
    </>
  );
}

// ---------------------------------------------------------------------------
// 2. Full Mobile Kenyan Stocks Portfolio View (Simply Wall St + IBKR + Snowball)
// ---------------------------------------------------------------------------
export function KenyaPortfolioView({
  api,
  prefillSymbol,
  onAnalyzeSymbol,
  onToast,
}: {
  api: JervisApiClient;
  prefillSymbol?: string | null;
  onAnalyzeSymbol?: (sym: string) => void;
  onToast?: (msg: string) => void;
}) {
  const [benchmark, setBenchmark] = useState('NASI');
  const [range, setRange] = useState('6M');
  const [chartMode, setChartMode] = useState<'return' | 'value'>('return');
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  // Add/Buy form
  const [symbolItems, setSymbolItems] = useState<{ symbol: string; name?: string; is_ipo?: boolean }[]>(
    NSE_SYMBOLS.map((s) => ({ symbol: s }))
  );
  const [addSym, setAddSym] = useState(prefillSymbol || 'SCOM');
  const [addShares, setAddShares] = useState('');
  const [addPrice, setAddPrice] = useState('');
  const [addFees, setAddFees] = useState(true);
  const [goalInput, setGoalInput] = useState('25000');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .getKenyaSymbols()
      .then((res: any) => {
        const list = Array.isArray(res?.symbols) ? res.symbols : [];
        if (list.length > 0) {
          list.sort((a: any, b: any) => String(a.symbol).localeCompare(String(b.symbol)));
          setSymbolItems(list);
        }
      })
      .catch(() => {});
  }, [api]);

  useEffect(() => {
    if (prefillSymbol) setAddSym(prefillSymbol);
  }, [prefillSymbol]);

  const load = async (refreshNews = false) => {
    setLoading(true);
    try {
      const res = await api.getKenyaPortfolio(benchmark, range, true, refreshNews);
      setData(res);
      if (res?.settings?.monthly_dividend_goal_kes != null) {
        setGoalInput(String(res.settings.monthly_dividend_goal_kes));
      }
    } catch (e: any) {
      onToast?.(e?.message || 'Failed to load portfolio');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load(false);
  }, [benchmark, range]);

  const handleAdd = async () => {
    const sh = parseFloat(addShares);
    const px = parseFloat(addPrice);
    if (!(sh > 0) || !(px > 0)) {
      onToast?.('Enter valid shares & average buy price (KES)');
      return;
    }
    setBusy(true);
    try {
      await api.addKenyaHolding({
        symbol: addSym,
        shares: sh,
        avg_buy_price_kes: px,
        include_nse_fees: addFees,
        mode: 'buy',
      });
      setAddShares('');
      setAddPrice('');
      onToast?.(`Saved ${sh} ${addSym} @ KES ${px}`);
      await load(false);
    } catch (e: any) {
      onToast?.(e?.message || 'Add failed');
    } finally {
      setBusy(false);
    }
  };

  const sum = data?.summary || {};
  const val = data?.valuation || {};
  const perf = data?.performance || {};
  const risk = perf.risk || {};
  const div = data?.dividends || {};
  const disc = data?.diversification || {};
  const holdings: any[] = Array.isArray(data?.holdings) ? data.holdings : [];
  const cal: any[] = Array.isArray(div.monthly_calendar) ? div.monthly_calendar : [];
  const maxMo = Math.max(1, ...cal.map((m) => Number(m.net_kes || 0)));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%', maxWidth: '100%', minWidth: 0 }}>
      {/* Add / Buy Holding Card */}
      <div className="t3-section-card" style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
        <div style={{ fontSize: 13, fontWeight: 700 }}>+ Add / Buy NSE Stock Holding ({symbolItems.length} Listed)</div>
        <select
          value={addSym}
          onChange={(e) => setAddSym(e.target.value)}
          style={{
            width: '100%',
            minWidth: 0,
            maxWidth: '100%',
            padding: '8px 10px',
            borderRadius: 10,
            background: 'var(--color-secondary)',
            color: 'var(--color-foreground)',
            border: '0.5px solid var(--color-border-subtle)',
            fontSize: 12.5,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
          }}
        >
          {symbolItems.map((item) => (
            <option key={item.symbol} value={item.symbol}>
              {item.symbol}
              {item.name ? ` — ${item.name}` : ''}
              {item.is_ipo ? ' [IPO]' : ''}
            </option>
          ))}
        </select>
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 6 }}>
          <input
            type="number"
            inputMode="decimal"
            placeholder="Shares"
            value={addShares}
            onChange={(e) => setAddShares(e.target.value)}
            className="t3-input"
          />
          <input
            type="number"
            inputMode="decimal"
            placeholder="Avg Price (KES)"
            value={addPrice}
            onChange={(e) => setAddPrice(e.target.value)}
            className="t3-input"
          />
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
          <button type="button" className="t3-chip" onClick={() => setAddFees((v) => !v)}>
            CMA/NSE Fees: {addFees ? 'ON' : 'OFF'}
          </button>
          <Button size="compact" tone="primary" onClick={handleAdd} disabled={busy}>
            {busy ? 'Saving…' : 'Save Holding'}
          </Button>
        </div>
      </div>

      {loading && !data ? (
        <Skeleton height={160} />
      ) : (
        <>
          {/* Summary KPI Grid */}
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
            <div className="t3-section-card" style={{ padding: 10 }}>
              <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>PORTFOLIO VALUE</div>
              <div className="t3-mono" style={{ fontSize: 16, fontWeight: 700 }}>{fmtKes(sum.total_value_kes, 0)}</div>
              <div className="t3-mono" style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>${fmtN(sum.total_value_usd, 0)} · Cost {fmtKes(sum.total_cost_kes, 0)}</div>
            </div>
            <div className="t3-section-card" style={{ padding: 10 }}>
              <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>TOTAL RETURN</div>
              <div className="t3-mono" style={{ fontSize: 16, fontWeight: 700, color: Number(sum.total_return_kes) >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                {fmtSignedKes(sum.total_return_kes, 0)}
              </div>
              <div className="t3-mono" style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>{fmtPct(sum.total_return_pct, true)} · XIRR {sum.xirr_pct != null ? fmtPct(sum.xirr_pct, true) : '—'}</div>
            </div>
            <div className="t3-section-card" style={{ padding: 10 }}>
              <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>ONE FAIR VALUE</div>
              <div className="t3-mono" style={{ fontSize: 15, fontWeight: 700, color: 'var(--color-connected)' }}>{fmtKes(val.portfolio_fair_value_kes, 0)}</div>
              <div className="t3-mono" style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>{val.verdict || '—'} ({fmtPct(val.margin_of_safety_pct, true)} MoS)</div>
            </div>
            <div className="t3-section-card" style={{ padding: 10 }}>
              <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>NET ANNUAL DIVS</div>
              <div className="t3-mono" style={{ fontSize: 15, fontWeight: 700, color: 'var(--color-connected)' }}>{fmtKes(div.annual_net_kes, 0)}</div>
              <div className="t3-mono" style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>{fmtKes(div.monthly_avg_net_kes, 0)}/mo · YoC {fmtPct(div.yield_on_cost_net_pct)}</div>
            </div>
          </div>

          {/* Benchmark Comparison Chart */}
          <div className="t3-section-card" style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
              <span style={{ fontSize: 12.5, fontWeight: 700 }}>vs Market Benchmark</span>
              <span className="t3-mono" style={{ fontSize: 11.5, fontWeight: 700, color: Number(perf.alpha_pct) >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                {fmtPct(perf.alpha_pct, true)} Alpha
              </span>
            </div>
            <div className="t3-chips">
              {[
                ['NASI', 'Kenya NASI'],
                ['SPX500', 'S&P 500'],
                ['NAS100', 'NASDAQ'],
                ['NSE20', 'NSE 20'],
                ['TBILL364', 'CBK T-Bill'],
              ].map(([id, lbl]) => (
                <button
                  key={id}
                  type="button"
                  className="t3-chip"
                  style={benchmark === id ? { borderColor: 'var(--color-accent)', color: 'var(--color-accent)', fontWeight: 700 } : undefined}
                  onClick={() => setBenchmark(id)}
                >
                  {lbl}
                </button>
              ))}
            </div>
            <SegmentedControl
              value={range}
              onChange={setRange}
              options={[
                { id: '1M', label: '1M' },
                { id: '3M', label: '3M' },
                { id: '6M', label: '6M' },
                { id: 'YTD', label: 'YTD' },
                { id: '1Y', label: '1Y' },
              ]}
            />
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--color-foreground-muted)' }} className="t3-mono">
              <span>Port {fmtPct(perf.twr_pct, true)} · {perf.benchmark} {fmtPct(perf.benchmark_return_pct, true)}</span>
              <button type="button" onClick={() => setChartMode((m) => (m === 'return' ? 'value' : 'return'))} style={{ color: 'var(--color-accent)', fontWeight: 600 }}>
                {chartMode === 'return' ? 'Show KES' : 'Show %'}
              </button>
            </div>
            <DualPerfSvg series={data?.has_holdings ? perf.series : []} mode={chartMode} height={116} />
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 6, fontSize: 11 }} className="t3-mono">
              <div>Beta: <strong>{fmtN(risk.beta, 2)}</strong></div>
              <div>Sharpe: <strong>{fmtN(risk.sharpe_ratio, 2)}</strong></div>
              <div>Max DD: <strong>-{fmtPct(risk.max_drawdown_pct)}</strong></div>
              <div>Vol: <strong>{fmtPct(risk.annual_volatility_pct)}</strong></div>
              <div>Sortino: <strong>{fmtN(risk.sortino_ratio, 2)}</strong></div>
              <div>Divers: <strong>{disc.score}/100</strong></div>
            </div>
          </div>

          {/* Simply Wall St Portfolio Snowflake + Alerts */}
          <div className="t3-section-card" style={{ padding: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
              <span style={{ fontSize: 13, fontWeight: 700 }}>Portfolio Snowflake (Simply Wall St)</span>
              <span className="t3-pill t3-pill-info t3-mono">{data?.snowflake?.total || 0}/30</span>
            </div>
            <MobileSnowflakeSvg snowflake={data?.snowflake} size={172} />
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 8 }}>
              {(data?.alerts || []).map((a: any, i: number) => (
                <div key={i} style={{ padding: '7px 9px', borderRadius: 10, background: 'var(--color-secondary)', fontSize: 11.5 }}>
                  <strong>{a.title}</strong>
                  <div style={{ color: 'var(--color-foreground-muted)', marginTop: 2 }}>{a.detail}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Holdings List */}
          <ListSection title={`My Holdings (${holdings.length}) · Auto-Tracked Live`}>
            {holdings.length === 0 ? (
              <ListRow title="No holdings yet" description="Add your first Kenyan stock above to begin live tracking" />
            ) : (
              holdings.map((h) => (
                <ListRow
                  key={h.holding_id}
                  title={`${h.symbol} · ${fmtN(h.shares, 0)} sh @ ${fmtN(h.avg_buy_price_kes, 2)}`}
                  description={`Now KES ${fmtN(h.current_price_kes, 2)} · FV ${fmtN(h.fair_value_per_share_kes, 2)} (${fmtPct(h.margin_of_safety_pct, true)} MoS) · ❄ ${h.snowflake?.total}/30 · Net Div ${fmtKes(h.annual_div_net_kes, 0)}/yr`}
                  trailing={
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <div style={{ textAlign: 'right' }}>
                        <div className="t3-mono" style={{ fontSize: 12.5, fontWeight: 700 }}>{fmtKes(h.market_value_kes, 0)}</div>
                        <div className="t3-mono" style={{ fontSize: 11, color: h.unrealized_pnl_kes >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                          {fmtPct(h.unrealized_pnl_pct, true)}
                        </div>
                      </div>
                      <button
                        type="button"
                        aria-label="Remove holding"
                        onClick={async (e) => {
                          e.stopPropagation();
                          await api.deleteKenyaHolding(h.holding_id);
                          onToast?.(`Removed ${h.symbol}`);
                          await load(false);
                        }}
                        style={{ color: 'var(--color-foreground-muted)', padding: 4 }}
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  }
                  onClick={() => onAnalyzeSymbol?.(h.symbol)}
                />
              ))
            )}
          </ListSection>

          {/* 12-Month NSE Dividend Calendar & Passive Income Goal */}
          <div className="t3-section-card" style={{ padding: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <span style={{ fontSize: 13, fontWeight: 700 }}>12-Month NSE Dividend Calendar</span>
              <span className="t3-mono" style={{ fontSize: 11, color: 'var(--color-connected)' }}>{fmtPct(div.goal_progress_pct)} of goal</span>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(12, 1fr)', gap: 4, alignItems: 'end', height: 92, paddingTop: 6 }}>
              {cal.map((m) => {
                const hPct = Math.round((Number(m.net_kes || 0) / maxMo) * 100);
                return (
                  <div key={m.month} style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3, height: '100%' }}>
                    <div style={{ flex: 1, width: '100%', background: 'var(--color-secondary)', borderRadius: 4, display: 'flex', alignItems: 'flex-end', overflow: 'hidden' }}>
                      <div style={{ width: '100%', height: `${hPct}%`, background: 'var(--color-connected)', borderRadius: '3px 3px 0 0' }} />
                    </div>
                    <span className="t3-mono" style={{ fontSize: 9, color: 'var(--color-foreground-muted)' }}>{String(m.label).slice(0, 1)}</span>
                  </div>
                );
              })}
            </div>
            <div style={{ display: 'flex', gap: 6, marginTop: 10, alignItems: 'center' }}>
              <input
                type="number"
                value={goalInput}
                onChange={(e) => setGoalInput(e.target.value)}
                className="t3-input"
                style={{ flex: 1 }}
                placeholder="Monthly KES Goal"
              />
              <Button
                size="compact"
                tone="secondary"
                onClick={async () => {
                  await api.updateKenyaPortfolioSettings({ monthly_dividend_goal_kes: parseFloat(goalInput) || 25000 });
                  onToast?.('Updated passive income goal');
                  await load(false);
                }}
              >
                Save Goal
              </Button>
            </div>
          </div>

          {/* Dividend Contributors */}
          {(div.contributors || []).length > 0 && (
            <ListSection title="Dividend Contributors & Safety">
              {div.contributors.map((c: any) => (
                <ListRow
                  key={c.symbol}
                  title={`${c.symbol} · ${c.safety}`}
                  description={`Share ${fmtPct(c.share_of_income_pct)} · Yield ${fmtPct(c.div_yield_net_pct)} · YoC ${fmtPct(c.yield_on_cost_net_pct)} · Payout ${fmtPct(c.payout_ratio_pct)}`}
                  trailing={<span className="t3-mono" style={{ color: 'var(--color-connected)', fontWeight: 700 }}>{fmtKes(c.annual_net_kes, 0)}</span>}
                />
              ))}
            </ListSection>
          )}

          {/* Sector Allocation & Rebalancer */}
          {(disc.rebalance || []).length > 0 && (
            <ListSection title={`Rebalancing Plan (Diversification ${disc.score}/100)`}>
              {disc.rebalance.map((r: any) => (
                <ListRow
                  key={r.symbol}
                  title={`${r.symbol} · ${r.action}`}
                  description={`Now ${fmtPct(r.current_weight_pct)} vs Target ${fmtPct(r.target_weight_pct)} (${fmtPct(r.drift_pct, true)})`}
                  trailing={
                    <span className="t3-mono" style={{ fontSize: 11.5, fontWeight: 700 }}>
                      {r.action === 'ON TARGET' ? 'Balanced' : `${fmtKes(r.amount_kes, 0)}`}
                    </span>
                  }
                />
              ))}
            </ListSection>
          )}

          {/* Holdings-Specific News & Announcements */}
          {(data?.holdings_news || []).length > 0 && (
            <ListSection
              title="Updates for Your Holdings"
              trailing={
                <button type="button" onClick={() => load(true)} style={{ color: 'var(--color-accent)', display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11.5 }}>
                  <RefreshCw size={12} /> Refresh
                </button>
              }
            >
              {data.holdings_news.slice(0, 8).map((n: any, i: number) => (
                <ListRow
                  key={n.headline_id || i}
                  title={n.title}
                  description={`${(n.tickers || []).slice(0, 2).join(', ')} · ${n.event_type || 'MARKET'} · ${n.source}`}
                  trailing={
                    n.url ? (
                      <a href={n.url} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--color-accent)' }}>
                        <ExternalLink size={14} />
                      </a>
                    ) : undefined
                  }
                />
              ))}
            </ListSection>
          )}
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 3. Mobile Stock Discovery & Opportunity Radar ("What to Buy Next")
// ---------------------------------------------------------------------------
export function KenyaDiscoveryView({
  api,
  onAnalyzeSymbol,
  onAddSymbol,
}: {
  api: JervisApiClient;
  onAnalyzeSymbol: (sym: string) => void;
  onAddSymbol: (sym: string) => void;
}) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLoading(true);
    api
      .getKenyaDiscovery(10)
      .then((res) => setData(res))
      .finally(() => setLoading(false));
  }, [api]);

  if (loading || !data) {
    return <Skeleton height={180} />;
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div className="t3-section-card" style={{ padding: 12 }}>
        <div style={{ fontSize: 13.5, fontWeight: 700, display: 'flex', alignItems: 'center', gap: 6 }}>
          <Sparkles size={14} /> Stock Discovery &amp; Opportunity Radar
        </div>
        <div style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)', marginTop: 4, lineHeight: 1.4 }}>
          Ranked NSE stocks trading below Fair Value with strong multi-year compounding, T-Bill-beating dividends, and portfolio-diversifying sector gaps.
        </div>
      </div>

      {(data.picks || []).map((p: any) => (
        <div key={p.symbol} className="t3-section-card" style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 7 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 6 }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                <span className="t3-mono" style={{ fontSize: 15, fontWeight: 700 }}>{p.symbol}</span>
                <span className={`t3-pill ${p.signal === 'STRONG BUY IDEA' ? 't3-pill-pos' : 't3-pill-warn'}`}>{p.signal}</span>
                <span className="t3-pill t3-pill-info t3-mono">❄ {p.snowflake_total}/30</span>
              </div>
              <div style={{ fontSize: 12.5, fontWeight: 600, marginTop: 2 }}>{p.name} · {p.sector}</div>
            </div>
            <span className="t3-mono" style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-connected)' }}>
              {p.conviction_score}/100
            </span>
          </div>

          <div className="t3-chips">
            {(p.tags || []).map((t: string) => (
              <span key={t} className="t3-chip">{t}</span>
            ))}
          </div>

          <div style={{ fontSize: 11.5, color: 'var(--color-foreground-secondary)', lineHeight: 1.4 }}>
            {p.why_look_into}
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 6, fontSize: 11 }} className="t3-mono">
            <div>Spot/FV: <strong>{fmtN(p.price_kes, 1)}→{fmtN(p.fair_value_kes, 1)}</strong></div>
            <div>5Y CAGR: <strong style={{ color: 'var(--color-connected)' }}>{fmtPct(p.cagr_5y_total_pct, true)}</strong></div>
            <div>Net Div: <strong>{fmtPct(p.div_yield_net_pct)}</strong></div>
          </div>

          <div style={{ display: 'flex', gap: 8 }}>
            <Button size="compact" tone="primary" onClick={() => onAnalyzeSymbol(p.symbol)}>
              Deep Dive
            </Button>
            <Button size="compact" tone="secondary" onClick={() => onAddSymbol(p.symbol)}>
              + Add to Portfolio
            </Button>
          </div>
        </div>
      ))}
    </div>
  );
}
