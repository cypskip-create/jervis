import React, { useEffect, useState } from 'react';
import { ExternalLink, RefreshCw, Sparkles } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { KenyaDiscoveryView, KenyaPortfolioView } from '../components/KenyaPortfolioPanel';
import { Button, ListRow, ListSection, SegmentedControl, Skeleton } from '../components/ui/T3Primitives';

type KenyaTab = 'portfolio' | 'discovery' | 'screener' | 'deepdive' | 'predict' | 'compare' | 'news' | 'calc';

function fmtN(v: any, d = 2): string {
  if (v == null || Number.isNaN(Number(v))) return 'N/A';
  return Number(v).toLocaleString('en-KE', { minimumFractionDigits: d, maximumFractionDigits: d });
}

function fmtInt(v: any): string {
  if (v == null || Number.isNaN(Number(v))) return '—';
  return Math.round(Number(v)).toLocaleString('en-KE');
}

function fmtPct(v: any, sign = false): string {
  if (v == null || Number.isNaN(Number(v))) return 'N/A';
  const n = Number(v);
  return `${sign && n > 0 ? '+' : ''}${n.toFixed(1)}%`;
}

function fmtX(v: any): string {
  if (v == null || Number.isNaN(Number(v))) return 'N/A';
  return `${Number(v).toFixed(2)}x`;
}

function fmtKes(v: any): string {
  if (v == null || Number.isNaN(Number(v))) return 'N/A';
  return `KES ${fmtN(v, 2)}`;
}

function verdictPillClass(tone?: string): string {
  if (tone === 'pos') return 't3-pill t3-pill-pos';
  if (tone === 'neg') return 't3-pill t3-pill-neg';
  return 't3-pill t3-pill-warn';
}

export function KenyaStocksHub({
  api,
  initialSymbol = 'SCOM',
  onOpenChart,
}: {
  api: JervisApiClient;
  initialSymbol?: string;
  onOpenChart?: (symbol: string) => void;
}) {
  const [tab, setTab] = useState<KenyaTab>('screener');
  const [symbol, setSymbol] = useState<string>(initialSymbol);

  // Screener state
  const [screener, setScreener] = useState<any>(null);
  const [universeSymbols, setUniverseSymbols] = useState<any[]>([]);
  const [sector, setSector] = useState('ALL');
  const [sortBy, setSortBy] = useState('score');
  const [undervaluedOnly, setUndervaluedOnly] = useState(false);
  const [beatTbillOnly, setBeatTbillOnly] = useState(false);
  const [iposOnly, setIposOnly] = useState(false);
  const [search, setSearch] = useState('');
  const [loadingScreener, setLoadingScreener] = useState(false);
  const [syncingIpos, setSyncingIpos] = useState(false);
  const [syncMsg, setSyncMsg] = useState<string | null>(null);

  // Deep dive state
  const [company, setCompany] = useState<any>(null);
  const [loadingCompany, setLoadingCompany] = useState(false);
  const [showGlossary, setShowGlossary] = useState(false);

  // Predictor state
  const [horizon, setHorizon] = useState<number>(5);
  const [revG, setRevG] = useState('10');
  const [netM, setNetM] = useState('23');
  const [multType, setMultType] = useState<'PE' | 'PB'>('PE');
  const [exitMult, setExitMult] = useState('15');
  const [payout, setPayout] = useState('80');
  const [reinvest, setReinvest] = useState(true);
  const [residentWht, setResidentWht] = useState(true);
  const [projection, setProjection] = useState<any>(null);
  const [loadingProj, setLoadingProj] = useState(false);

  // Compare state
  const [cmpSyms, setCmpSyms] = useState<[string, string, string]>(['SCOM', 'EQTY', 'KCB']);
  const [compareData, setCompareData] = useState<any>(null);
  const [loadingCmp, setLoadingCmp] = useState(false);

  // News state
  const [newsSym, setNewsSym] = useState('ALL');
  const [newsData, setNewsData] = useState<any>(null);
  const [loadingNews, setLoadingNews] = useState(false);

  // Calculators state
  const [cmpdInit, setCmpdInit] = useState('100000');
  const [cmpdMo, setCmpdMo] = useState('20000');
  const [cmpdYrs, setCmpdYrs] = useState('10');
  const [cmpdRet, setCmpdRet] = useState('16');
  const [cmpdVar, setCmpdVar] = useState('4');
  const [cmpdRes, setCmpdRes] = useState<any>(null);

  const [feeAmt, setFeeAmt] = useState('50000');
  const [feePrice, setFeePrice] = useState('32.85');
  const [feeCdsc, setFeeCdsc] = useState(false);
  const [feeRes, setFeeRes] = useState<any>(null);

  const [err, setErr] = useState<string | null>(null);

  const loadUniverseSymbols = async () => {
    try {
      const res: any = await api.getKenyaSymbols();
      if (Array.isArray(res?.symbols) && res.symbols.length > 0) {
        const sorted = [...res.symbols].sort((a, b) => String(a.symbol).localeCompare(String(b.symbol)));
        setUniverseSymbols(sorted);
      }
    } catch {
      // fallback to screener rows
    }
  };

  const loadScreener = async () => {
    setLoadingScreener(true);
    setErr(null);
    try {
      const res = await api.getKenyaScreener({
        sector,
        sort_by: sortBy,
        undervalued_only: undervaluedOnly,
        beat_tbill_only: beatTbillOnly,
        ipos_only: iposOnly,
        search,
      });
      setScreener(res);
    } catch (e: any) {
      setErr(e?.message || 'Failed to load NSE screener');
    } finally {
      setLoadingScreener(false);
    }
  };

  const syncNseUniverse = async () => {
    setSyncingIpos(true);
    setErr(null);
    setSyncMsg(null);
    try {
      const res: any = await api.syncKenyaUniverse(true);
      const found: any[] = Array.isArray(res?.newly_discovered_ipos) ? res.newly_discovered_ipos : [];
      if (found.length > 0) {
        setSyncMsg(`Auto-added ${found.length} new NSE IPO(s): ${found.map((x) => x.symbol).join(', ')} (${res.total_companies} total)`);
      } else {
        setSyncMsg(`Synced ${res?.total_companies || 74} NSE listings · ${res?.updated_prices || 0} live prices refreshed · ${(res?.all_ipos || []).length} IPOs tracked`);
      }
      await Promise.all([loadUniverseSymbols(), loadScreener()]);
    } catch (e: any) {
      setErr(e?.message || 'Failed to sync NSE universe');
    } finally {
      setSyncingIpos(false);
    }
  };

  const loadCompany = async (sym: string, refreshNews = false) => {
    setSymbol(sym);
    setLoadingCompany(true);
    setErr(null);
    try {
      const res = await api.getKenyaCompany(sym, refreshNews);
      setCompany(res);
      if (res?.default_projection_inputs) {
        const d = res.default_projection_inputs;
        setRevG(String(d.rev_growth_pct));
        setNetM(String(d.net_margin_pct));
        setExitMult(String(d.exit_multiple));
        setMultType(d.multiple_type === 'PB' ? 'PB' : 'PE');
        setPayout(String(d.payout_ratio_pct));
      }
      if (res?.price_kes) setFeePrice(String(res.price_kes));
    } catch (e: any) {
      setErr(e?.message || `Failed to load ${sym}`);
    } finally {
      setLoadingCompany(false);
    }
  };

  const runPredict = async (overrideSym?: string, overrideHorizon?: number) => {
    const s = overrideSym || symbol;
    const h = overrideHorizon ?? horizon;
    setLoadingProj(true);
    setErr(null);
    try {
      const res = await api.runKenyaProjection({
        symbol: s,
        horizon_years: h,
        rev_growth_pct: parseFloat(revG) || 10,
        net_margin_pct: parseFloat(netM) || 20,
        exit_multiple: parseFloat(exitMult) || 8,
        multiple_type: multType,
        payout_ratio_pct: parseFloat(payout) || 40,
        reinvest_dividends: reinvest,
        resident_wht: residentWht,
      });
      setProjection(res);
    } catch (e: any) {
      setErr(e?.message || 'Projection failed');
    } finally {
      setLoadingProj(false);
    }
  };

  const loadCompare = async (syms = cmpSyms) => {
    setLoadingCmp(true);
    setErr(null);
    try {
      setCompareData(await api.compareKenyaStocks(syms));
    } catch (e: any) {
      setErr(e?.message || 'Compare failed');
    } finally {
      setLoadingCmp(false);
    }
  };

  const loadNews = async (sym = newsSym, refresh = false) => {
    setLoadingNews(true);
    setErr(null);
    try {
      setNewsData(await api.getKenyaNews(sym, refresh, 25));
    } catch (e: any) {
      setErr(e?.message || 'News fetch failed');
    } finally {
      setLoadingNews(false);
    }
  };

  const runCalc = async () => {
    try {
      const [cRes, fRes] = await Promise.all([
        api.runKenyaCompound({
          initial_kes: parseFloat(cmpdInit) || 100000,
          monthly_kes: parseFloat(cmpdMo) || 20000,
          years: parseInt(cmpdYrs, 10) || 10,
          annual_return_pct: parseFloat(cmpdRet) || 16,
          variance_pct: parseFloat(cmpdVar) || 4,
        }),
        api.getKenyaFees(parseFloat(feeAmt) || 50000, parseFloat(feePrice) || 32.85, feeCdsc),
      ]);
      setCmpdRes(cRes);
      setFeeRes(fRes);
    } catch (e: any) {
      setErr(e?.message || 'Calculator error');
    }
  };

  useEffect(() => {
    loadUniverseSymbols();
  }, []);

  useEffect(() => {
    loadScreener();
  }, [sector, sortBy, undervaluedOnly, beatTbillOnly, iposOnly]);

  useEffect(() => {
    if (tab === 'deepdive' && (!company || company.symbol !== symbol)) {
      loadCompany(symbol, false);
    } else if (tab === 'predict') {
      if (!company || company.symbol !== symbol) {
        loadCompany(symbol, false).then(() => runPredict(symbol, horizon));
      } else if (!projection || projection.symbol !== symbol) {
        runPredict(symbol, horizon);
      }
    } else if (tab === 'compare' && !compareData) {
      loadCompare();
    } else if (tab === 'news' && !newsData) {
      loadNews(newsSym, false);
    } else if (tab === 'calc' && (!cmpdRes || !feeRes)) {
      runCalc();
    }
  }, [tab]);

  const macro = screener?.macro || company?.macro;
  const allRows: any[] = Array.isArray(screener?.rows) ? screener.rows : [];
  const totalUniverseCount = Number(screener?.summary?.total_companies || universeSymbols.length || allRows.length || 74);
  const symbolCatalog = universeSymbols.length > 0 ? universeSymbols : allRows;
  const allSymbols: string[] = symbolCatalog.length
    ? symbolCatalog.map((r: any) => r.symbol)
    : ['SCOM', 'EQTY', 'KCB', 'EABL', 'COOP', 'ABSA', 'SCBK', 'NCBA', 'KPC', 'QMRT', 'FMLY', 'DNTE'];
  const availableSectors: string[] =
    Array.isArray(screener?.sectors) && screener.sectors.length > 1
      ? screener.sectors
      : ['ALL', 'Banking', 'Telecommunication', 'Manufacturing & Allied', 'Energy & Petroleum', 'Insurance', 'Agricultural', 'Commercial & Services', 'Construction & Allied', 'Investment', 'REITs', 'ETFs'];

  const openDeepDive = (sym: string) => {
    setSymbol(sym);
    setTab('deepdive');
    loadCompany(sym, false);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%', maxWidth: '100%', minWidth: 0 }}>
      {/* Macro & Tax Edge Strip */}
      {macro && (
        <div className="t3-chips" style={{ paddingTop: 2 }}>
          <span className="t3-chip t3-mono">NSE {totalUniverseCount} ({macro.ipo_count ?? 0} IPOs)</span>
          <span className="t3-chip t3-mono">364d TB {fmtN(macro.tbill_364d_pct, 2)}% ({fmtN(macro.tbill_364d_net_pct, 2)}% net)</span>
          <span className="t3-chip t3-mono" style={{ color: 'var(--color-connected)' }}>5% Div WHT · 0% CGT</span>
          <span className="t3-chip t3-mono">USD/KES {fmtN(macro.usdkes, 2)}</span>
        </div>
      )}

      {/* 1-Click Quick Stock Picker + Sync NSE & IPOs */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, width: '100%', minWidth: 0 }}>
        <select
          value={symbol}
          onChange={(e) => {
            const s = e.target.value;
            setSymbol(s);
            if (tab === 'deepdive') loadCompany(s, false);
            if (tab === 'predict') loadCompany(s, false).then(() => runPredict(s, horizon));
          }}
          style={{
            width: '100%',
            minWidth: 0,
            maxWidth: '100%',
            padding: '9px 10px',
            borderRadius: 12,
            background: 'var(--color-secondary)',
            color: 'var(--color-foreground)',
            border: '0.5px solid var(--color-border-subtle)',
            fontSize: 13,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
          }}
        >
          {allSymbols.map((s) => {
            const meta = symbolCatalog.find((r: any) => r.symbol === s);
            return (
              <option key={s} value={s}>
                {s} {meta?.name ? `— ${meta.name}` : ''}{meta?.is_ipo ? ' [IPO]' : ''}
              </option>
            );
          })}
        </select>
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 8 }}>
          <Button size="compact" tone="primary" onClick={() => openDeepDive(symbol)}>
            <Sparkles size={13} /> Analyze
          </Button>
          <Button size="compact" tone="secondary" onClick={syncNseUniverse} disabled={syncingIpos}>
            <RefreshCw size={13} /> {syncingIpos ? 'Syncing…' : 'Sync IPOs'}
          </Button>
        </div>
      </div>

      {syncMsg && (
        <div className="t3-section-card" style={{ padding: '8px 12px', color: 'var(--color-connected)', fontSize: 12 }}>
          {syncMsg}
        </div>
      )}

      {/* Sub-Tabs */}
      <div className="t3-chips">
        {(
          [
            ['screener', `Screener (${totalUniverseCount})`],
            ['portfolio', 'My Portfolio'],
            ['discovery', 'Discovery'],
            ['deepdive', 'Deep Dive'],
            ['predict', 'Predictor'],
            ['compare', 'Compare 3'],
            ['news', 'News & Filings'],
            ['calc', 'KES Calc'],
          ] as [KenyaTab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            className="t3-chip"
            style={
              tab === id
                ? {
                    background: 'var(--color-prominent-action)',
                    color: 'var(--color-prominent-action-foreground)',
                    borderColor: 'transparent',
                    fontWeight: 700,
                  }
                : undefined
            }
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      {err && (
        <div className="t3-section-card" style={{ padding: 12, color: 'var(--color-danger-foreground)', fontSize: 12.5 }}>
          {err}
        </div>
      )}

      {/* TAB 0A: MY PORTFOLIO */}
      {tab === 'portfolio' && (
        <KenyaPortfolioView
          api={api}
          prefillSymbol={symbol}
          onAnalyzeSymbol={(sym) => openDeepDive(sym)}
        />
      )}

      {/* TAB 0B: STOCK DISCOVERY & OPPORTUNITY RADAR */}
      {tab === 'discovery' && (
        <KenyaDiscoveryView
          api={api}
          onAnalyzeSymbol={(sym) => openDeepDive(sym)}
          onAddSymbol={(sym) => {
            setSymbol(sym);
            setTab('portfolio');
          }}
        />
      )}

      {/* TAB 1: SCREENER */}
      {tab === 'screener' && (
        <>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && loadScreener()}
              placeholder="Search ticker, company or IPO (e.g. KPC, Quick Mart)…"
              style={{
                flex: 1,
                minWidth: 140,
                padding: '7px 10px',
                borderRadius: 10,
                background: 'var(--color-secondary)',
                color: 'var(--color-foreground)',
                border: '0.5px solid var(--color-border-subtle)',
                fontSize: 12.5,
              }}
            />
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              style={{
                padding: '7px 8px',
                borderRadius: 10,
                background: 'var(--color-secondary)',
                color: 'var(--color-foreground)',
                border: '0.5px solid var(--color-border-subtle)',
                fontSize: 12,
              }}
            >
              <option value="score">Score</option>
              <option value="mos">MoS %</option>
              <option value="div_yield">Net Div</option>
              <option value="roe">ROE</option>
              <option value="pe">Low P/E</option>
              <option value="pb">Low P/B</option>
              <option value="cagr5y">5Y CAGR</option>
            </select>
          </div>

          <div className="t3-chips">
            <button
              type="button"
              className="t3-chip"
              style={iposOnly ? { background: 'var(--color-warning-soft, rgba(229,160,13,0.18))', color: '#e5a00d', fontWeight: 700 } : undefined}
              onClick={() => setIposOnly((v) => !v)}
            >
              New IPOs
            </button>
            <button
              type="button"
              className="t3-chip"
              style={undervaluedOnly ? { background: 'var(--color-connected-soft)', color: 'var(--color-connected)' } : undefined}
              onClick={() => setUndervaluedOnly((v) => !v)}
            >
              Undervalued
            </button>
            <button
              type="button"
              className="t3-chip"
              style={beatTbillOnly ? { background: 'var(--color-connected-soft)', color: 'var(--color-connected)' } : undefined}
              onClick={() => setBeatTbillOnly((v) => !v)}
            >
              Beats T-Bill
            </button>
            {availableSectors.map((sec) => (
              <button
                key={sec}
                type="button"
                className="t3-chip"
                style={sector === sec ? { borderColor: 'var(--color-accent)', color: 'var(--color-accent)', fontWeight: 600 } : undefined}
                onClick={() => setSector(sec)}
              >
                {sec === 'ALL' ? 'All Sectors' : sec.replace(' & Allied', '').replace(' & Petroleum', '').replace(' & Accessories', '')}
              </button>
            ))}
          </div>

          <ListSection title={`NSE 1000x Leaderboard (${allRows.length} of ${totalUniverseCount}) · tap stock for 1-click deep dive`}>
            {loadingScreener ? (
              <div style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
                <Skeleton height={44} />
                <Skeleton height={44} />
                <Skeleton height={44} />
              </div>
            ) : allRows.length === 0 ? (
              <ListRow title="No matching NSE companies" description={`Clear filters to see all ${totalUniverseCount} NSE listings`} />
            ) : (
              allRows.map((r) => (
                <ListRow
                  key={r.symbol}
                  title={`${r.symbol}${r.is_ipo ? ' [NEW IPO]' : ''} · ${r.name}`}
                  description={`${r.sector} · Score ${r.score} (${r.grade}) · P/E ${fmtX(r.ttm_pe)} · Net Div ${fmtPct(r.div_yield_net_pct)} · 5Y ${fmtKes(r.target_5y_base_kes)}`}
                  trailing={
                    <div style={{ textAlign: 'right' }}>
                      <div className="t3-mono" style={{ fontSize: 13, fontWeight: 700 }}>
                        {fmtKes(r.price_kes)}
                      </div>
                      <div style={{ display: 'flex', gap: 4, justifyContent: 'flex-end', marginTop: 2 }}>
                        <span className={verdictPillClass(r.verdict_tone)} style={{ fontSize: 10 }}>
                          FV {fmtN(r.fair_value_kes, 1)} ({fmtPct(r.margin_of_safety_pct, true)})
                        </span>
                      </div>
                    </div>
                  }
                  chevron
                  onClick={() => openDeepDive(r.symbol)}
                />
              ))
            )}
          </ListSection>
        </>
      )}

      {/* TAB 2: 1-CLICK COMPANY DEEP DIVE */}
      {tab === 'deepdive' && (
        <>
          {loadingCompany || !company ? (
            <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 10 }}>
              <Skeleton height={110} />
              <Skeleton height={90} />
              <Skeleton height={90} />
            </div>
          ) : (
            <>
              <div className="t3-section-card" style={{ padding: 14 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                      <span className="t3-mono" style={{ fontSize: 18, fontWeight: 700 }}>
                        {company.symbol}
                      </span>
                      {company.is_ipo && (
                        <span className="t3-pill t3-pill-warn" style={{ fontSize: 10 }}>
                          {company.is_auto_discovered_ipo ? 'AUTO IPO' : `IPO ${company.ipo_year || 2026}`}
                        </span>
                      )}
                      <span className={verdictPillClass(company.fair_value?.verdict_tone)}>
                        {company.fair_value?.verdict}
                      </span>
                      <span className="t3-pill t3-pill-info t3-mono">
                        Score {company.scorecard?.total}/100 ({company.scorecard?.grade})
                      </span>
                    </div>
                    <div style={{ fontSize: 14, fontWeight: 600, marginTop: 3 }}>{company.name}</div>
                    <div style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                      {company.sector} · {company.reporting_cadence} · MCap KES {fmtN(company.market_cap_bn, 1)}B
                    </div>
                  </div>
                  <button
                    type="button"
                    className="t3-icon-circle"
                    title="Refresh live news"
                    onClick={() => loadCompany(company.symbol, true)}
                  >
                    <RefreshCw size={14} />
                  </button>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginTop: 12 }}>
                  <div style={{ padding: 10, borderRadius: 12, background: 'var(--color-secondary)' }}>
                    <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>MARKET PRICE</div>
                    <div className="t3-mono" style={{ fontSize: 16, fontWeight: 700 }}>{fmtKes(company.price_kes)}</div>
                  </div>
                  <div style={{ padding: 10, borderRadius: 12, background: 'var(--color-secondary)' }}>
                    <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>FAIR VALUE</div>
                    <div className="t3-mono" style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-connected)' }}>
                      {fmtKes(company.fair_value?.composite_kes)}
                    </div>
                  </div>
                  <div style={{ padding: 10, borderRadius: 12, background: 'var(--color-secondary)' }}>
                    <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>MARGIN OF SAFETY</div>
                    <div className="t3-mono" style={{ fontSize: 15, fontWeight: 700 }}>
                      {fmtPct(company.fair_value?.margin_of_safety_pct, true)}
                    </div>
                    <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>
                      Buy ≤ {fmtKes(company.fair_value?.buy_zone_kes)}
                    </div>
                  </div>
                  <div style={{ padding: 10, borderRadius: 12, background: 'var(--color-secondary)' }}>
                    <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>NET DIV (5% WHT)</div>
                    <div className="t3-mono" style={{ fontSize: 15, fontWeight: 700, color: company.ratios?.beats_tbill_on_div_alone ? 'var(--color-connected)' : undefined }}>
                      {fmtPct(company.ratios?.dividend_yield_net_resident_pct)}
                    </div>
                    <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>
                      {fmtPct(company.ratios?.spread_vs_tbill_net_pct, true)} vs T-Bill
                    </div>
                  </div>
                </div>

                <p style={{ fontSize: 12.5, color: 'var(--color-foreground-secondary)', marginTop: 10, lineHeight: 1.45 }}>
                  {company.thesis?.summary}
                </p>

                <div style={{ display: 'flex', gap: 8, marginTop: 10, flexWrap: 'wrap' }}>
                  <Button size="compact" tone="primary" onClick={() => { setTab('predict'); runPredict(company.symbol, horizon); }}>
                    Open Bear/Base/Bull Predictor
                  </Button>
                  {onOpenChart && (
                    <Button size="compact" tone="secondary" onClick={() => onOpenChart(company.symbol)}>
                      Live Chart
                    </Button>
                  )}
                </div>
              </div>

              {/* Multi-Horizon Forecast */}
              <ListSection title="Auto-Forecast: Next Qtr, 1Y, 3Y, 5Y & 10Y (Bear / Base / Bull)">
                {(company.multi_horizon || []).map((h: any) => (
                  <ListRow
                    key={h.horizon}
                    title={h.horizon}
                    description={`Bear ${fmtKes(h.bear.price_kes)} · Bull ${fmtKes(h.bull.price_kes)} · Base Divs +${fmtKes(h.base.cum_net_divs_kes)}`}
                    trailing={
                      <div style={{ textAlign: 'right' }}>
                        <div className="t3-mono" style={{ fontSize: 13.5, fontWeight: 700 }}>
                          {fmtKes(h.base.price_kes)}
                        </div>
                        <div className="t3-mono" style={{ fontSize: 11, color: 'var(--color-connected)' }}>
                          {fmtPct(h.base.total_cagr_pct, true)} tot CAGR
                        </div>
                      </div>
                    }
                  />
                ))}
              </ListSection>

              {/* Triangulated Models */}
              <ListSection title={`Triangulated Fair Value Models (KES Ke ${fmtPct(company.cost_of_equity_pct)})`}>
                {(company.fair_value?.models || []).map((m: any) => (
                  <ListRow
                    key={m.model}
                    title={`${m.model} (${fmtPct(m.weight_pct)})`}
                    description={m.detail}
                    trailing={
                      <div style={{ textAlign: 'right' }}>
                        <div className="t3-mono" style={{ fontSize: 13, fontWeight: 700 }}>{fmtKes(m.fair_value_kes)}</div>
                        <div className="t3-mono" style={{ fontSize: 11, color: m.upside_pct >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                          {fmtPct(m.upside_pct, true)}
                        </div>
                      </div>
                    }
                  />
                ))}
              </ListSection>

              {/* Kenya Bank KPIs (when bank) */}
              {company.bank_kpis && (
                <ListSection title="Kenya Bank KPIs (CBK Min CAR 10.5% · Industry NPL 15.4%)">
                  <div style={{ padding: 12, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                    {[
                      ['NIM', fmtPct(company.bank_kpis.nim_pct)],
                      ['Cost-to-Income', fmtPct(company.bank_kpis.cost_to_income_pct)],
                      ['NPL Ratio', fmtPct(company.bank_kpis.npl_ratio_pct)],
                      ['Core Capital/RWA', fmtPct(company.bank_kpis.core_capital_rwa_pct)],
                      ['Loan/Deposit', fmtPct(company.bank_kpis.ldr_pct)],
                      ['Non-Funded Inc %', fmtPct(company.bank_kpis.nfi_share_pct)],
                      ['Digital Tx %', fmtPct(company.bank_kpis.digital_tx_pct)],
                      ['Subs PBT %', fmtPct(company.bank_kpis.subsidiary_pbt_pct)],
                    ].map(([k, v]) => (
                      <div key={k} style={{ padding: '8px 10px', borderRadius: 10, background: 'var(--color-secondary)' }}>
                        <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>{k}</div>
                        <div className="t3-mono" style={{ fontSize: 13.5, fontWeight: 700 }}>{v}</div>
                      </div>
                    ))}
                  </div>
                </ListSection>
              )}

              {/* All Key 1000x Ratios & Balance Sheet */}
              <ListSection title="1000x Valuation, Growth, Profitability & Balance Sheet">
                <div style={{ padding: 12, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                  {[
                    ['TTM P/E', fmtX(company.ratios?.ttm_pe)],
                    ['Forward P/E', fmtX(company.ratios?.forward_pe)],
                    ['2Y Forward P/E', fmtX(company.ratios?.two_year_forward_pe)],
                    ['PEG / Fwd PEG', `${fmtN(company.ratios?.peg_ratio, 2)} / ${fmtN(company.ratios?.forward_peg, 2)}`],
                    ['Price / Book', fmtX(company.ratios?.pb_ratio)],
                    ['Price / Sales', fmtX(company.ratios?.ttm_ps)],
                    ['EV / EBITDA', company.ratios?.ev_ebitda != null ? fmtX(company.ratios.ev_ebitda) : 'Excl. (Bank/Ins)'],
                    ['FCF Yield', company.ratios?.fcf_yield_pct != null ? fmtPct(company.ratios.fcf_yield_pct) : 'Excl. (Bank/Ins)'],
                    ['ROE / ROA', `${fmtPct(company.ratios?.roe_pct)} / ${fmtPct(company.ratios?.roa_pct)}`],
                    ['Gross / Net Margin', `${fmtPct(company.ratios?.gross_margin_pct)} / ${fmtPct(company.ratios?.net_margin_pct)}`],
                    ['TTM / NTM Rev Gr', `${fmtPct(company.ratios?.ttm_rev_growth_pct, true)} / ${fmtPct(company.ratios?.next_year_rev_growth_pct, true)}`],
                    ['TTM / NTM EPS Gr', `${fmtPct(company.ratios?.ttm_eps_growth_pct, true)} / ${fmtPct(company.ratios?.next_year_eps_growth_pct, true)}`],
                    ['2Y Stack EPS Gr', fmtPct(company.ratios?.two_year_stack_eps_growth_pct, true)],
                    ['EPS / DPS (KES)', `${fmtN(company.ratios?.eps_kes)} / ${fmtN(company.ratios?.dps_kes)}`],
                    ['Assets / Liab', `${fmtN(company.balance_sheet?.total_assets_bn, 1)}B / ${fmtN(company.balance_sheet?.total_liabilities_bn, 1)}B`],
                    ['Equity / Debt', `${fmtN(company.balance_sheet?.equity_bn, 1)}B / ${fmtN(company.balance_sheet?.total_debt_bn, 1)}B`],
                    ['Debt / Equity', fmtX(company.ratios?.debt_to_equity)],
                    ['Current / Int Cov', company.ratios?.current_ratio != null ? `${fmtX(company.ratios.current_ratio)} / ${fmtX(company.ratios.interest_coverage)}` : 'Excl. (Bank/Ins)'],
                  ].map(([k, v]) => (
                    <div key={k} style={{ padding: '8px 10px', borderRadius: 10, background: 'var(--color-secondary)' }}>
                      <div style={{ fontSize: 10.5, color: 'var(--color-foreground-muted)' }}>{k}</div>
                      <div className="t3-mono" style={{ fontSize: 12.5, fontWeight: 700 }}>{v}</div>
                    </div>
                  ))}
                </div>
              </ListSection>

              {/* Company-Specific News & Announcements */}
              <ListSection
                title={`${company.symbol} News, Earnings & Dividend Filings (${company.news?.count || 0})`}
                footer={`Sentiment: ${company.news?.sentiment_summary?.overall || 'NEUTRAL'} · ${company.news?.sentiment_summary?.bullish || 0} Bullish / ${company.news?.sentiment_summary?.bearish || 0} Bearish`}
              >
                {(company.news?.items || []).slice(0, 8).map((n: any, idx: number) => (
                  <ListRow
                    key={n.headline_id || idx}
                    title={n.title}
                    description={`${n.event_type || 'MARKET'} · ${n.source} · ${String(n.published_at || '').slice(0, 16)}${n.summary ? ` — ${n.summary}` : ''}`}
                    trailing={
                      n.url ? (
                        <a href={n.url} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--color-accent)' }}>
                          <ExternalLink size={14} />
                        </a>
                      ) : (
                        <span className="t3-pill t3-pill-neutral">{n.sentiment}</span>
                      )
                    }
                  />
                ))}
              </ListSection>

              {/* 5-Year Financial History */}
              <ListSection title="5-Year Financial History (KES Bn · EPS/DPS in KES)">
                {(company.history || []).map((h: any) => (
                  <ListRow
                    key={h.period}
                    title={`${h.period} · Rev ${fmtN(h.revenue_bn, 1)}B · PAT ${fmtN(h.net_income_bn, 2)}B`}
                    description={`Assets ${fmtN(h.total_assets_bn, 1)}B · Liab ${fmtN(h.total_liabilities_bn, 1)}B · Eq ${fmtN(h.equity_bn, 1)}B`}
                    trailing={
                      <div style={{ textAlign: 'right' }}>
                        <div className="t3-mono" style={{ fontSize: 12.5, fontWeight: 700 }}>EPS {fmtN(h.eps)}</div>
                        <div className="t3-mono" style={{ fontSize: 11, color: 'var(--color-connected)' }}>DPS {fmtN(h.dps)}</div>
                      </div>
                    }
                  />
                ))}
              </ListSection>

              {/* Thesis & Tool Fit */}
              <ListSection title="Thesis, Kenya Risks & 1000x Tool Fit">
                <ListRow title="Economic Moat" description={company.thesis?.moat} />
                <ListRow title="Bull Case" description={company.thesis?.bull_case} />
                <ListRow title="Bear Case" description={company.thesis?.bear_case} />
                <ListRow title="Kenya-Specific Risks" description={company.thesis?.kenya_risks} />
                <ListRow
                  title="Excluded US-Only Tools"
                  description={(company.kenya_tool_fit?.excluded_us_tools || []).join(' · ')}
                />
              </ListSection>

              {/* Metric Guide Toggle */}
              <Button size="compact" tone="secondary" onClick={() => setShowGlossary((v) => !v)}>
                {showGlossary ? 'Hide Plain-English Metric Guide' : 'Show Plain-English 1000x Kenya Metric Guide'}
              </Button>
              {showGlossary && (
                <ListSection title="Plain-English 1000x Kenya Metric Guide">
                  {(company.glossary || []).map((g: any) => (
                    <ListRow key={g.key} title={`${g.name} (${g.formula})`} description={g.kenya_guide} />
                  ))}
                </ListSection>
              )}
            </>
          )}
        </>
      )}

      {/* TAB 3: INTERACTIVE BEAR / BASE / BULL PREDICTOR */}
      {tab === 'predict' && (
        <>
          <div className="t3-section-card" style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ fontSize: 13.5, fontWeight: 700 }}>{symbol} · 1000x Bear / Base / Bull Predictor</div>
            <SegmentedControl
              value={String(horizon)}
              onChange={(v) => {
                const h = parseFloat(v);
                setHorizon(h);
                runPredict(symbol, h);
              }}
              options={[
                { id: '0.25', label: 'Q+1' },
                { id: '1', label: '1Y' },
                { id: '3', label: '3Y' },
                { id: '5', label: '5Y' },
                { id: '10', label: '10Y' },
              ]}
            />

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <label style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                Rev Growth %
                <input type="number" step="0.5" value={revG} onChange={(e) => setRevG(e.target.value)} className="t3-input" style={{ width: '100%', marginTop: 3 }} />
              </label>
              <label style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                Net Margin %
                <input type="number" step="0.5" value={netM} onChange={(e) => setNetM(e.target.value)} className="t3-input" style={{ width: '100%', marginTop: 3 }} />
              </label>
              <label style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                Exit Multiple ({multType})
                <input type="number" step="0.2" value={exitMult} onChange={(e) => setExitMult(e.target.value)} className="t3-input" style={{ width: '100%', marginTop: 3 }} />
              </label>
              <label style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                Payout Ratio %
                <input type="number" step="1" value={payout} onChange={(e) => setPayout(e.target.value)} className="t3-input" style={{ width: '100%', marginTop: 3 }} />
              </label>
            </div>

            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
              <button
                type="button"
                className="t3-chip"
                onClick={() => {
                  const next = multType === 'PE' ? 'PB' : 'PE';
                  setMultType(next);
                  if (company?.estimates) {
                    setExitMult(String(next === 'PB' ? company.estimates.target_exit_pb : company.estimates.target_exit_pe));
                  }
                }}
              >
                Basis: {multType}
              </button>
              <button type="button" className="t3-chip" onClick={() => setReinvest((v) => !v)}>
                DRIP: {reinvest ? 'ON' : 'OFF'}
              </button>
              <button type="button" className="t3-chip" onClick={() => setResidentWht((v) => !v)}>
                WHT: {residentWht ? '5% Res' : '15% Non-Res'}
              </button>
            </div>

            <Button size="compact" tone="primary" onClick={() => runPredict(symbol, horizon)} disabled={loadingProj}>
              {loadingProj ? 'Calculating…' : 'Calculate Fair Value Forecast'}
            </Button>
          </div>

          {projection?.scenarios && (
            <ListSection title={`${projection.symbol} ${horizon < 1 ? 'Next Quarter' : `${horizon}Y`} Targets (Spot ${fmtKes(projection.current_price_kes)})`}>
              {(['bear', 'base', 'bull'] as const).map((k) => {
                const s = projection.scenarios[k];
                return (
                  <ListRow
                    key={k}
                    title={s.label}
                    description={`End EPS ${fmtKes(s.end_eps_kes)} · Cum Net Divs ${fmtKes(s.cum_net_divs_kes)} · Alpha vs T-Bill ${fmtPct(s.alpha_vs_tbill_pct, true)}`}
                    trailing={
                      <div style={{ textAlign: 'right' }}>
                        <div className="t3-mono" style={{ fontSize: 14, fontWeight: 700 }}>{fmtKes(s.target_price_kes)}</div>
                        <div className="t3-mono" style={{ fontSize: 11, color: s.total_cagr_pct >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)' }}>
                          {fmtPct(s.total_cagr_pct, true)} CAGR
                        </div>
                      </div>
                    }
                  />
                );
              })}
            </ListSection>
          )}
        </>
      )}

      {/* TAB 4: 3-STOCK COMPARE */}
      {tab === 'compare' && (
        <>
          <div className="t3-chips">
            {[
              ['Tier-1 Banks', ['EQTY', 'KCB', 'COOP']],
              ['Div Banks', ['SCBK', 'ABSA', 'SBIC']],
              ['Blue Chips', ['SCOM', 'EABL', 'BAT']],
              ['Energy', ['KEGN', 'KPLC', 'TOTL']],
            ].map(([label, trio]) => (
              <button
                key={String(label)}
                type="button"
                className="t3-chip"
                onClick={() => {
                  const arr = trio as [string, string, string];
                  setCmpSyms(arr);
                  loadCompare(arr);
                }}
              >
                {String(label)}
              </button>
            ))}
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 6 }}>
            {[0, 1, 2].map((idx) => (
              <select
                key={idx}
                value={cmpSyms[idx]}
                onChange={(e) => {
                  const next: [string, string, string] = [...cmpSyms] as [string, string, string];
                  next[idx] = e.target.value;
                  setCmpSyms(next);
                  loadCompare(next);
                }}
                style={{
                  width: '100%',
                  minWidth: 0,
                  maxWidth: '100%',
                  padding: '7px 6px',
                  borderRadius: 10,
                  background: 'var(--color-secondary)',
                  color: 'var(--color-foreground)',
                  border: '0.5px solid var(--color-border-subtle)',
                  fontSize: 12,
                }}
              >
                {allSymbols.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
            ))}
          </div>

          {loadingCmp ? (
            <Skeleton height={160} />
          ) : (
            compareData && (
              <ListSection title={`Comparison · Winner: ${compareData.overall_winner || '—'}`}>
                {(compareData.rows || []).map((r: any) => (
                  <ListRow
                    key={r.metric}
                    title={r.metric}
                    description={compareData.symbols
                      .map((s: string) => {
                        const v = r.values[s];
                        const txt = v == null ? 'N/A' : r.format === 'pct' ? fmtPct(v) : r.format === 'x' ? fmtX(v) : r.format === 'kes' ? fmtKes(v) : String(v);
                        return `${r.winner === s ? '★ ' : ''}${s}: ${txt}`;
                      })
                      .join(' · ')}
                  />
                ))}
              </ListSection>
            )
          )}
        </>
      )}

      {/* TAB 5: LIVE COMPANY NEWS & CORPORATE ANNOUNCEMENTS */}
      {tab === 'news' && (
        <>
          <div style={{ display: 'flex', gap: 8, width: '100%', minWidth: 0 }}>
            <select
              value={newsSym}
              onChange={(e) => {
                setNewsSym(e.target.value);
                loadNews(e.target.value, false);
              }}
              style={{
                flex: '1 1 0',
                minWidth: 0,
                maxWidth: '100%',
                padding: '7px 10px',
                borderRadius: 10,
                background: 'var(--color-secondary)',
                color: 'var(--color-foreground)',
                border: '0.5px solid var(--color-border-subtle)',
                fontSize: 12.5,
              }}
            >
              <option value="ALL">All {totalUniverseCount} NSE Companies</option>
              {allSymbols.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
            <Button size="compact" tone="secondary" onClick={() => loadNews(newsSym, true)} disabled={loadingNews}>
              <RefreshCw size={13} /> Refresh
            </Button>
          </div>

          {newsData?.corporate_actions?.length > 0 && (
            <ListSection title="NSE Dividend & Book Closure Calendar">
              {newsData.corporate_actions.slice(0, 6).map((a: any, i: number) => (
                <ListRow
                  key={`${a.symbol}_${i}`}
                  title={`${a.symbol} · ${a.date}`}
                  description={a.action}
                  onClick={() => openDeepDive(a.symbol)}
                  chevron
                />
              ))}
            </ListSection>
          )}

          <ListSection title={`Company News & Filings (${newsData?.count || 0})`}>
            {loadingNews ? (
              <div style={{ padding: 12 }}><Skeleton height={80} /></div>
            ) : (
              (newsData?.items || []).map((n: any, i: number) => (
                <ListRow
                  key={n.headline_id || i}
                  title={n.title}
                  description={`${(n.tickers || []).slice(0, 2).join(', ')} · ${n.event_type || 'MARKET'} · ${n.source} · ${String(n.published_at || '').slice(0, 16)}${n.summary ? ` — ${n.summary}` : ''}`}
                  trailing={
                    n.url ? (
                      <a href={n.url} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--color-accent)' }}>
                        <ExternalLink size={14} />
                      </a>
                    ) : (
                      <span className="t3-pill t3-pill-neutral">{n.sentiment}</span>
                    )
                  }
                />
              ))
            )}
          </ListSection>
        </>
      )}

      {/* TAB 6: KES COMPOUND & EXACT 2026 NSE FEE CALCULATORS */}
      {tab === 'calc' && (
        <>
          <div className="t3-section-card" style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ fontSize: 13.5, fontWeight: 700 }}>1000x KES Compound Wealth vs CBK T-Bill</div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <label style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                Initial (KES)
                <input type="number" value={cmpdInit} onChange={(e) => setCmpdInit(e.target.value)} className="t3-input" style={{ width: '100%', marginTop: 3 }} />
              </label>
              <label style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                Monthly (KES)
                <input type="number" value={cmpdMo} onChange={(e) => setCmpdMo(e.target.value)} className="t3-input" style={{ width: '100%', marginTop: 3 }} />
              </label>
              <label style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                Years
                <input type="number" value={cmpdYrs} onChange={(e) => setCmpdYrs(e.target.value)} className="t3-input" style={{ width: '100%', marginTop: 3 }} />
              </label>
              <label style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                Return % (±{cmpdVar}%)
                <input type="number" value={cmpdRet} onChange={(e) => setCmpdRet(e.target.value)} className="t3-input" style={{ width: '100%', marginTop: 3 }} />
              </label>
            </div>

            <div style={{ fontSize: 13.5, fontWeight: 700, marginTop: 6 }}>2026 NSE Trade Fee &amp; Breakeven</div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <label style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                Trade Amount (KES)
                <input type="number" value={feeAmt} onChange={(e) => setFeeAmt(e.target.value)} className="t3-input" style={{ width: '100%', marginTop: 3 }} />
              </label>
              <label style={{ fontSize: 11.5, color: 'var(--color-foreground-muted)' }}>
                Share Price (KES)
                <input type="number" step="0.05" value={feePrice} onChange={(e) => setFeePrice(e.target.value)} className="t3-input" style={{ width: '100%', marginTop: 3 }} />
              </label>
            </div>
            <button type="button" className="t3-chip" style={{ alignSelf: 'flex-start' }} onClick={() => setFeeCdsc((v) => !v)}>
              CDSC Fee: {feeCdsc ? '0.12% (Proposed)' : '0.08% (Current)'}
            </button>

            <Button size="compact" tone="primary" onClick={runCalc}>
              Calculate KES Wealth &amp; NSE Fees
            </Button>
          </div>

          {cmpdRes?.summary && (
            <ListSection title="KES Compound Wealth Result">
              <ListRow title="Total Contributed" trailing={<span className="t3-mono">KES {fmtInt(cmpdRes.summary.total_contributed_kes)}</span>} />
              <ListRow title="Base Final Wealth" trailing={<span className="t3-mono" style={{ color: 'var(--color-connected)', fontWeight: 700 }}>KES {fmtInt(cmpdRes.summary.base_final_kes)}</span>} />
              <ListRow title="Low / High Band" description={`Low KES ${fmtInt(cmpdRes.summary.low_final_kes)} · High KES ${fmtInt(cmpdRes.summary.high_final_kes)}`} />
              <ListRow title="Edge vs 364d T-Bill (7.65% net)" trailing={<span className="t3-mono" style={{ color: 'var(--color-connected)' }}>+KES {fmtInt(cmpdRes.summary.edge_over_tbill_kes)}</span>} />
            </ListSection>
          )}

          {feeRes && (
            <ListSection title={`NSE Fees (${feeRes.tier})`}>
              <ListRow title="Estimated Shares" trailing={<span className="t3-mono">{fmtInt(feeRes.shares_estimated)}</span>} />
              <ListRow
                title="Total Buy Outlay"
                description={`1-side fees KES ${fmtN(feeRes.breakdown_one_side?.total_one_side_kes)} (${fmtN(feeRes.breakdown_one_side?.total_one_side_pct)}%)`}
                trailing={<span className="t3-mono" style={{ fontWeight: 700 }}>KES {fmtN(feeRes.total_buy_outlay_kes)}</span>}
              />
              <ListRow
                title="Breakeven Sell Price"
                description={feeRes.note}
                trailing={<span className="t3-mono" style={{ color: 'var(--color-warning-foreground)', fontWeight: 700 }}>{fmtKes(feeRes.breakeven_sell_price_kes)}</span>}
              />
            </ListSection>
          )}
        </>
      )}
    </div>
  );
}
