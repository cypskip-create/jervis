import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Bell, CandlestickChart, ExternalLink, LineChart, PlusCircle, Search, Sparkles, Star, Trash2, X } from 'lucide-react';
import { MarketFeedBundle, PriceAlertRule } from '../App';
import { JervisApiClient } from '../lib/api';
import { CandleChart, ScrubbedPoint } from '../components/CandleChart';
import { StructuredKind, StructuredOutput } from '../components/StructuredOutput';
import { Button, ListRow, ListSection, SegmentedControl, Sheet, Skeleton, Sparkline } from '../components/ui/T3Primitives';
import { KenyaStocksHub } from './KenyaStocksScreen';

type Segment = 'fx' | 'crypto' | 'nse' | 'poly' | 'news';
type AssetTab = 'chart' | 'teach' | 'fib' | 'debate' | 'pine' | 'cone' | 'lrl' | 'book' | 'vap' | 'ovol' | 'analog';
type Timeframe = 'M15' | 'H1' | 'H4' | 'D1';

const WATCHLIST_KEY = 'jervis_mobile_watchlist_v1';

function loadWatchlist(): string[] {
  try {
    const raw = localStorage.getItem(WATCHLIST_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : ['EURUSD', 'USDJPY', 'XAUUSD', 'BTCUSDT'];
  } catch {
    return ['EURUSD', 'USDJPY', 'XAUUSD', 'BTCUSDT'];
  }
}

function fmtQuotePrice(price: number, digits?: number): string {
  if (!Number.isFinite(price)) return '—';
  if (typeof digits === 'number' && digits >= 0 && digits <= 6) {
    return price.toFixed(digits);
  }
  if (price >= 1000) return price.toFixed(2);
  if (price >= 10) return price.toFixed(3);
  return price.toFixed(4);
}

function fmtRelTime(iso?: string): string {
  if (!iso) return '';
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return iso;
  const min = Math.max(0, Math.round((Date.now() - t) / 60000));
  if (min < 1) return 'just now';
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h ago`;
  return `${Math.floor(hr / 24)}d ago`;
}

export function MarketsScreen({
  api,
  bundle,
  focusSymbol,
  onClearFocusSymbol,
  onOpenQuickOrder,
  onAskCopilot,
  priceAlerts = [],
  onAddPriceAlert,
  onRemovePriceAlert,
}: {
  api: JervisApiClient;
  bundle: MarketFeedBundle;
  focusSymbol?: string | null;
  onClearFocusSymbol?: () => void;
  onOpenQuickOrder: (symbol: string) => void;
  onAskCopilot: (question: string) => void;
  priceAlerts?: PriceAlertRule[];
  onAddPriceAlert?: (symbol: string, target: number, direction: 'above' | 'below') => void;
  onRemovePriceAlert?: (id: string) => void;
}) {
  const [seg, setSeg] = useState<Segment>('fx');
  const [nseMode, setNseMode] = useState<'research' | 'quotes'>('research');
  const [search, setSearch] = useState('');
  const [watchlist, setWatchlist] = useState<string[]>(() => loadWatchlist());
  const [alertPriceInput, setAlertPriceInput] = useState('');
  const prevPricesRef = useRef<Record<string, number>>({});
  const [flashMap, setFlashMap] = useState<Record<string, 'up' | 'dn'>>({});

  // Asset Tearsheet + Chart Sheet
  const [selectedQuote, setSelectedQuote] = useState<any>(null);
  const [assetTab, setAssetTab] = useState<AssetTab>('chart');
  const [tf, setTf] = useState<Timeframe>('H1');
  const [chartStyle, setChartStyle] = useState<'candles' | 'line'>('candles');
  const [chartDetail, setChartDetail] = useState<any>(null);
  const [scrubPoint, setScrubPoint] = useState<ScrubbedPoint | null>(null);
  const [tearsheet, setTearsheet] = useState<any>(null);
  const [studyData, setStudyData] = useState<any>(null);
  const [loadingAsset, setLoadingAsset] = useState(false);

  // Quick Bloomberg Suite Sheet (MON / PIT / VCP)
  const [suiteTitle, setSuiteTitle] = useState('');
  const [suiteKind, setSuiteKind] = useState<StructuredKind>('generic');
  const [suiteData, setSuiteData] = useState<any>(null);
  const [suiteLoading, setSuiteLoading] = useState(false);

  // News Reader Sheet
  const [selectedNews, setSelectedNews] = useState<any>(null);
  const [articleBody, setArticleBody] = useState<any>(null);
  const [loadingArticle, setLoadingArticle] = useState(false);

  // Polymarket Contract Sheet
  const [selectedPoly, setSelectedPoly] = useState<any>(null);

  const openSuite = async (title: string, kind: StructuredKind, loader: () => Promise<any>) => {
    setSuiteTitle(title);
    setSuiteKind(kind);
    setSuiteData(null);
    setSuiteLoading(true);
    try {
      setSuiteData(await loader());
    } catch (e: any) {
      setSuiteKind('markdown');
      setSuiteData(`**Error:** ${e.message}`);
    } finally {
      setSuiteLoading(false);
    }
  };

  const mkts = bundle.markets || {};
  const liveTicks = bundle.liveTicks || {};
  const news: any[] = Array.isArray(bundle.news) ? bundle.news : [];
  const polyMarkets: any[] = Array.isArray(bundle.predictions?.markets) ? bundle.predictions.markets : [];

  const allQuotes = useMemo(() => {
    const mergeTick = (q: any) => {
      const tk = liveTicks[q.symbol];
      if (!tk) return q;
      return {
        ...q,
        price: tk.price ?? tk.bid ?? q.price,
        change_pct: tk.change_pct ?? q.change_pct,
        bid: tk.bid,
        ask: tk.ask,
      };
    };
    const combined = [
      ...(Array.isArray(mkts?.forex?.quotes) ? mkts.forex.quotes : []),
      ...(Array.isArray(mkts?.commodities) ? mkts.commodities : []),
      ...(Array.isArray(mkts?.global_indices) ? mkts.global_indices : []),
      ...(Array.isArray(mkts?.us_equities) ? mkts.us_equities : []),
      ...(Array.isArray(mkts?.rates) ? mkts.rates : []),
      ...(Array.isArray(mkts?.crypto?.quotes) ? mkts.crypto.quotes : []),
      ...(Array.isArray(mkts?.nse_kenya?.stocks) ? mkts.nse_kenya.stocks : []),
    ];
    const seen = new Set<string>();
    const dedup: any[] = [];
    for (const raw of combined) {
      if (!raw?.symbol || seen.has(raw.symbol)) continue;
      seen.add(raw.symbol);
      dedup.push(mergeTick(raw));
    }
    return dedup;
  }, [mkts, liveTicks]);

  // Subtle green/red micro-flash whenever live ticks move a symbol's price
  useEffect(() => {
    const nextFlash: Record<string, 'up' | 'dn'> = {};
    let changed = false;
    for (const q of allQuotes) {
      const sym = String(q.symbol || '');
      const px = Number(q.price ?? q.last ?? 0);
      if (!sym || !Number.isFinite(px) || px <= 0) continue;
      const prev = prevPricesRef.current[sym];
      if (prev != null && prev !== px) {
        nextFlash[sym] = px > prev ? 'up' : 'dn';
        changed = true;
      }
      prevPricesRef.current[sym] = px;
    }
    if (!changed) return;
    setFlashMap(nextFlash);
    const t = window.setTimeout(() => setFlashMap({}), 460);
    return () => window.clearTimeout(t);
  }, [allQuotes]);

  const toggleStar = (sym: string) => {
    setWatchlist((prev) => {
      const next = prev.includes(sym) ? prev.filter((s) => s !== sym) : [sym, ...prev];
      localStorage.setItem(WATCHLIST_KEY, JSON.stringify(next));
      return next;
    });
  };

  const loadChart = async (sym: string, timeframe: Timeframe) => {
    setLoadingAsset(true);
    try {
      const [chartRes, tsRes] = await Promise.all([
        api.getHistoricalBars(sym, timeframe, 60),
        api.getSecurityTearsheet(sym).catch(() => null),
      ]);
      setChartDetail(chartRes);
      if (tsRes?.security) setTearsheet(tsRes.security);
    } catch {
      // ignore
    } finally {
      setLoadingAsset(false);
    }
  };

  const openQuote = (q: any) => {
    setSelectedQuote(q);
    setAssetTab('chart');
    setChartDetail(null);
    setScrubPoint(null);
    setTearsheet(null);
    setStudyData(null);
    setAlertPriceInput('');
    void loadChart(q.symbol, tf);
  };

  // Handle cross-screen symbol focus (e.g. from News ticker chip or Command autocomplete!)
  useEffect(() => {
    if (!focusSymbol) return;
    const up = focusSymbol.toUpperCase();
    const match = allQuotes.find((q) => q.symbol === up) || { symbol: up, name: up, price: 0, change_pct: 0 };
    openQuote(match);
    onClearFocusSymbol?.();
  }, [focusSymbol]);

  const switchAssetTab = async (nextTab: AssetTab) => {
    setAssetTab(nextTab);
    if (!selectedQuote || nextTab === 'chart') return;
    setStudyData(null);
    setLoadingAsset(true);
    try {
      if (nextTab === 'teach') setStudyData(await api.getTeachMarkup(selectedQuote.symbol, tf));
      if (nextTab === 'fib') setStudyData(await api.getZeiiermanFib(selectedQuote.symbol, tf));
      if (nextTab === 'debate') setStudyData(await api.runDebate(selectedQuote.symbol));
      if (nextTab === 'pine') setStudyData(await api.getSuitePine(selectedQuote.symbol, tf));
      if (nextTab === 'cone') setStudyData(await api.getSuiteCone(selectedQuote.symbol, tf === 'M15' ? 'H1' : tf));
      if (nextTab === 'lrl') setStudyData(await api.getLrlIfvg(selectedQuote.symbol, tf));
      if (nextTab === 'book') setStudyData(await api.getSuiteBook(selectedQuote.symbol));
      if (nextTab === 'vap') setStudyData(await api.getSuiteVap(selectedQuote.symbol));
      if (nextTab === 'ovol') setStudyData(await api.getSuiteOvol(selectedQuote.symbol));
      if (nextTab === 'analog') setStudyData(await api.getSuiteAnalog(selectedQuote.symbol));
    } catch (e: any) {
      setStudyData({ error: e.message });
    } finally {
      setLoadingAsset(false);
    }
  };

  const openNewsArticle = async (n: any) => {
    setSelectedNews(n);
    setArticleBody(null);
    if (!n?.url) return;
    setLoadingArticle(true);
    try {
      const res = await api.readNewsArticle(n.url);
      setArticleBody(res);
    } catch {
      // fallback to summary + external link
    } finally {
      setLoadingArticle(false);
    }
  };

  const filteredQuotes = useMemo(() => {
    const q = search.trim().toUpperCase();
    let list: any[];
    if (q) {
      list = allQuotes.filter(
        (x) =>
          String(x.symbol || '').toUpperCase().includes(q) ||
          String(x.name || '').toUpperCase().includes(q) ||
          String(x.sector || '').toUpperCase().includes(q)
      );
    } else if (seg === 'crypto') {
      list = (Array.isArray(mkts?.crypto?.quotes) ? mkts.crypto.quotes : []).map((c: any) =>
        allQuotes.find((a) => a.symbol === c.symbol) || c
      );
    } else if (seg === 'nse') {
      list = (Array.isArray(mkts?.nse_kenya?.stocks) ? mkts.nse_kenya.stocks : []).map((s: any) =>
        allQuotes.find((a) => a.symbol === s.symbol) || s
      );
    } else {
      const fxMacro = [
        ...(Array.isArray(mkts?.forex?.quotes) ? mkts.forex.quotes : []),
        ...(Array.isArray(mkts?.commodities) ? mkts.commodities : []),
        ...(Array.isArray(mkts?.global_indices) ? mkts.global_indices : []),
        ...(Array.isArray(mkts?.us_equities) ? mkts.us_equities : []),
        ...(Array.isArray(mkts?.rates) ? mkts.rates : []),
      ];
      list = fxMacro.map((item: any) => allQuotes.find((a) => a.symbol === item.symbol) || item);
    }
    // Pin starred watchlist symbols to top
    return [...list].sort((a, b) => {
      const sa = watchlist.includes(a.symbol) ? 0 : 1;
      const sb = watchlist.includes(b.symbol) ? 0 : 1;
      return sa - sb;
    });
  }, [allQuotes, mkts, seg, search, watchlist]);

  const filteredNews = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return news;
    return news.filter(
      (n) =>
        String(n.title || '').toLowerCase().includes(q) ||
        String(n.source || '').toLowerCase().includes(q) ||
        (Array.isArray(n.tickers) && n.tickers.some((t: string) => t.toLowerCase().includes(q)))
    );
  }, [news, search]);

  const filteredPoly = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return polyMarkets;
    return polyMarkets.filter(
      (m) =>
        String(m.question || m.title || '').toLowerCase().includes(q) ||
        String(m.category || '').toLowerCase().includes(q)
    );
  }, [polyMarkets, search]);

  const openPosOnSelected = Array.isArray(chartDetail?.open_positions) ? chartDetail.open_positions[0] : null;
  const starredQuotes = useMemo(
    () => watchlist.map((s) => allQuotes.find((q) => q.symbol === s)).filter(Boolean),
    [watchlist, allQuotes]
  );

  return (
    <>
      <div className="t3-page-head">
        <div>
          <h1 className="t3-page-title">Markets</h1>
          <div className="t3-page-sub">{allQuotes.length} live instruments · pinch &amp; scrub charts</div>
        </div>
      </div>

      {/* Instant Search Bar across Symbols, News & Polymarket */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          padding: '0 12px',
          minHeight: 38,
          borderRadius: 9999,
          background: 'var(--color-secondary)',
          border: '0.5px solid var(--color-border-subtle)',
          flexShrink: 0,
        }}
      >
        <Search size={14} color="var(--color-foreground-muted)" />
        <input
          className="t3-input-field"
          style={{ fontSize: 13 }}
          placeholder="Search ticker, news, or market (XAUUSD, SCOM, Fed)…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          autoCapitalize="off"
          autoCorrect="off"
        />
        {search && (
          <button type="button" onClick={() => setSearch('')} aria-label="Clear search">
            <X size={14} color="var(--color-foreground-muted)" />
          </button>
        )}
      </div>

      {/* Pinned Watchlist Horizontal Strip (1-tap chart access) */}
      {!search && starredQuotes.length > 0 && seg !== 'news' && seg !== 'poly' && (
        <div className="t3-watch-strip" aria-label="Pinned watchlist">
          {starredQuotes.map((q: any) => {
            const chg = Number(q.change_pct ?? 0);
            const price = Number(q.price ?? q.last ?? 0);
            return (
              <button key={q.symbol} type="button" className="t3-watch-card" onClick={() => openQuote(q)}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                  <span className="t3-mono" style={{ fontSize: 12.5, fontWeight: 700, color: 'var(--color-foreground)' }}>
                    {q.symbol}
                  </span>
                  <span
                    className="t3-mono"
                    style={{
                      fontSize: 10.5,
                      fontWeight: 600,
                      color: chg >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                    }}
                  >
                    {chg >= 0 ? '+' : ''}
                    {chg.toFixed(2)}%
                  </span>
                </div>
                <div style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 6 }}>
                  <span className="t3-mono" style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-foreground)' }}>
                    {fmtQuotePrice(price, q.digits)}
                  </span>
                  {Array.isArray(q.sparkline) && q.sparkline.length > 2 && (
                    <Sparkline values={q.sparkline} positive={chg >= 0} width={40} height={16} />
                  )}
                </div>
              </button>
            );
          })}
        </div>
      )}

      {/* Quick Bloomberg Pro Suite Strip */}
      <div className="t3-chips" aria-label="Bloomberg Pro Suite">
        <button
          type="button"
          className="t3-chip t3-mono"
          onClick={() => openSuite('6-Pair Closed-Candle Desk (PINE)', 'pine', () => api.getSuitePine(undefined, 'M15'))}
        >
          PINE 6-Pair
        </button>
        <button
          type="button"
          className="t3-chip t3-mono"
          onClick={() => openSuite('Bloomberg Monitor (MON)', 'mon', () => api.getSuiteMon('ALL'))}
        >
          MON Perps
        </button>
        <button
          type="button"
          className="t3-chip t3-mono"
          onClick={() => openSuite('AI Trading Pit (PIT)', 'pit', () => api.getSuitePit())}
        >
          AI Pit
        </button>
        <button
          type="button"
          className="t3-chip t3-mono"
          onClick={() => openSuite('Weekly VCP Bases (VCP)', 'vcp', () => api.getSuiteVcp('ALL'))}
        >
          VCP Bases
        </button>
        <button
          type="button"
          className="t3-chip t3-mono"
          style={{ borderColor: 'var(--color-connected)', color: 'var(--color-connected)', fontWeight: 700 }}
          onClick={() => {
            setSeg('nse');
            setNseMode('research');
          }}
        >
          KE Stocks 1000x
        </button>
        <button
          type="button"
          className="t3-chip t3-mono"
          onClick={() => openSuite('Futures ORB Playbook', 'playbook', () => api.getSuitePlaybook())}
        >
          ORB Playbook
        </button>
      </div>

      <SegmentedControl
        value={seg}
        onChange={setSeg}
        options={[
          { id: 'fx', label: 'FX & Macro' },
          { id: 'crypto', label: 'Crypto' },
          { id: 'nse', label: 'NSE' },
          { id: 'poly', label: 'Poly' },
          { id: 'news', label: 'News' },
        ]}
      />

      {seg === 'nse' && (
        <SegmentedControl
          value={nseMode}
          onChange={setNseMode}
          options={[
            { id: 'research', label: '1000x Research & Fair Value' },
            { id: 'quotes', label: 'Live Board Quotes' },
          ]}
        />
      )}

      {seg === 'nse' && nseMode === 'research' && (
        <KenyaStocksHub
          api={api}
          onOpenChart={(sym) => {
            const found = allQuotes.find((q: any) => String(q.symbol).toUpperCase() === sym.toUpperCase());
            if (found) openQuote(found);
            else openQuote({ symbol: sym, name: sym, market: 'NSE_KENYA', price: 0, change_pct: 0, digits: 2 });
          }}
        />
      )}

      {(seg === 'fx' || seg === 'crypto' || (seg === 'nse' && nseMode === 'quotes')) && (
        <ListSection title={`${filteredQuotes.length} instruments · tap for candlesticks, Teach, Fib & trade`}>
          {filteredQuotes.length === 0 ? (
            <ListRow title={search ? 'No matching instruments' : 'Loading quotes…'} description="Streaming live quotes from Jervis host" />
          ) : (
            filteredQuotes.slice(0, 50).map((q: any) => {
              const chg = Number(q.change_pct ?? 0);
              const price = Number(q.price ?? q.last ?? 0);
              const starred = watchlist.includes(q.symbol);
              return (
                <ListRow
                  key={q.symbol}
                  icon={
                    <button
                      type="button"
                      aria-label="Star"
                      onClick={(e) => {
                        e.stopPropagation();
                        toggleStar(q.symbol);
                      }}
                      style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}
                    >
                      <Star
                        size={13}
                        color={starred ? 'var(--color-warning-foreground)' : 'var(--color-icon-muted)'}
                        fill={starred ? 'var(--color-warning-foreground)' : 'none'}
                      />
                    </button>
                  }
                  title={q.symbol}
                  description={`${q.name || q.sector || ''}${q.source ? ` · ${String(q.source).replace('venue:', '')}` : ''}`}
                  trailing={
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      {Array.isArray(q.sparkline) && q.sparkline.length > 2 && (
                        <Sparkline values={q.sparkline} positive={chg >= 0} width={48} height={20} />
                      )}
                      <div style={{ textAlign: 'right' }}>
                        <div
                          className={`t3-mono ${flashMap[q.symbol] === 'up' ? 't3-tick-up' : flashMap[q.symbol] === 'dn' ? 't3-tick-dn' : ''}`}
                          style={{ fontSize: 13, fontWeight: 600, padding: '0 3px' }}
                        >
                          {fmtQuotePrice(price, q.digits)}
                        </div>
                        <div
                          className="t3-mono"
                          style={{
                            fontSize: 11,
                            color: chg >= 0 ? 'var(--color-connected)' : 'var(--color-danger-foreground)',
                          }}
                        >
                          {chg >= 0 ? '+' : ''}
                          {chg.toFixed(2)}%
                        </div>
                      </div>
                    </div>
                  }
                  chevron
                  onClick={() => openQuote(q)}
                />
              );
            })
          )}
        </ListSection>
      )}

      {seg === 'poly' && (
        <ListSection title={`Prediction markets (${filteredPoly.length}) · tap for rules & depth`}>
          {filteredPoly.length === 0 ? (
            <ListRow title="No matching Polymarket contracts" description="Open Bots -> Polymarket Whales to scan live" />
          ) : (
            filteredPoly.slice(0, 25).map((m, i) => {
              const yesCents =
                m.yes_pct != null
                  ? Math.round(Number(m.yes_pct))
                  : Math.round(Number(m.yes_prob ?? m.yes_price ?? 0.5) * 100);
              const vol = Number(m.volume_24h_usd ?? m.total_volume_usd ?? m.volume_usd ?? 0);
              return (
                <ListRow
                  key={m.id || i}
                  title={m.question || m.title || 'Market'}
                  description={`${m.category || 'Polymarket'} · 24h Vol $${Math.round(vol).toLocaleString()} · Spread ${m.spread_cents ?? '—'}¢`}
                  trailing={<span className="t3-pill t3-pill-info t3-mono">{yesCents}¢</span>}
                  chevron
                  onClick={() => setSelectedPoly(m)}
                />
              );
            })
          )}
        </ListSection>
      )}

      {seg === 'news' && (
        <section className="t3-section">
          <div className="t3-section-head">
            <span className="t3-section-title">Market wire ({filteredNews.length})</span>
            <span style={{ fontSize: 11, color: 'var(--color-foreground-muted)' }}>Tap headline to read</span>
          </div>
          {filteredNews.length === 0 ? (
            <div className="t3-section-card">
              <ListRow title="No news headlines yet" description="Feed refreshes every 60 seconds" />
            </div>
          ) : (
            <div className="t3-news-list">
              {filteredNews.slice(0, 35).map((n, i) => {
                const sent = String(n.sentiment || 'NEUTRAL').toUpperCase();
                const dotColor =
                  sent === 'BULLISH'
                    ? 'var(--color-connected)'
                    : sent === 'BEARISH'
                      ? 'var(--color-danger-foreground)'
                      : 'var(--color-foreground-tertiary)';
                return (
                  <button
                    key={n.headline_id || n.id || i}
                    type="button"
                    className="t3-news-card"
                    onClick={() => openNewsArticle(n)}
                  >
                    <div className="t3-news-meta">
                      <span
                        style={{
                          width: 6,
                          height: 6,
                          borderRadius: 99,
                          background: dotColor,
                          flexShrink: 0,
                        }}
                      />
                      <span className="t3-news-source">{n.source || 'Market Wire'}</span>
                      <span>·</span>
                      <span>{fmtRelTime(n.published_at || n.timestamp)}</span>
                      {n.impact === 'HIGH' && (
                        <span
                          style={{
                            marginLeft: 'auto',
                            fontSize: 10,
                            fontWeight: 600,
                            color: 'var(--color-warning-foreground)',
                            letterSpacing: '0.03em',
                          }}
                        >
                          HIGH IMPACT
                        </span>
                      )}
                    </div>
                    <div className="t3-news-headline">{n.title || n.headline}</div>
                    {n.summary && <div className="t3-news-summary">{n.summary}</div>}
                    {Array.isArray(n.tickers) && n.tickers.length > 0 && (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5, marginTop: 2 }}>
                        {n.tickers.slice(0, 4).map((tk: string) => (
                          <span
                            key={tk}
                            className="t3-mono"
                            style={{
                              fontSize: 10.5,
                              fontWeight: 600,
                              padding: '2px 7px',
                              borderRadius: 6,
                              background: 'var(--color-secondary)',
                              color: 'var(--color-foreground-secondary)',
                            }}
                          >
                            {tk}
                          </span>
                        ))}
                      </div>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* Interactive Pocket Bloomberg Instrument Sheet (Candles + Teach + Fib + Debate + Quick Trade) */}
      <Sheet
        open={!!selectedQuote}
        onClose={() => setSelectedQuote(null)}
        title={selectedQuote?.symbol || 'Instrument'}
        rightAction={
          selectedQuote && (
            <button
              type="button"
              className="t3-icon-circle"
              aria-label="Toggle Watchlist"
              onClick={() => toggleStar(selectedQuote.symbol)}
            >
              <Star
                size={15}
                color={watchlist.includes(selectedQuote.symbol) ? 'var(--color-warning-foreground)' : 'var(--color-icon)'}
                fill={watchlist.includes(selectedQuote.symbol) ? 'var(--color-warning-foreground)' : 'none'}
              />
            </button>
          )
        }
        stickyTop={
          selectedQuote && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              <SegmentedControl
                value={(['chart', 'teach', 'fib', 'debate'].includes(assetTab) ? assetTab : 'chart') as 'chart' | 'teach' | 'fib' | 'debate'}
                onChange={(v) => void switchAssetTab(v)}
                options={[
                  { id: 'chart', label: 'Chart & DES' },
                  { id: 'teach', label: 'Teach' },
                  { id: 'fib', label: 'Fib + Delta' },
                  { id: 'debate', label: '4-Agent' },
                ]}
              />
              <div className="t3-chips">
                {(
                  [
                    ['pine', 'Pine 5-Factor'],
                    ['cone', 'Kronos Cone'],
                    ['lrl', 'LRL + iFVG'],
                    ['book', 'L2 Book'],
                    ['vap', '7D VAP'],
                    ['ovol', 'Options Vol'],
                    ['analog', 'OpenTape'],
                  ] as [AssetTab, string][]
                ).map(([tabId, label]) => (
                  <button
                    key={tabId}
                    type="button"
                    className="t3-chip t3-mono"
                    style={
                      assetTab === tabId
                        ? {
                            background: 'var(--color-prominent-action)',
                            color: 'var(--color-prominent-action-foreground)',
                            borderColor: 'transparent',
                            fontWeight: 700,
                          }
                        : undefined
                    }
                    onClick={() => void switchAssetTab(tabId)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          )
        }
      >
        {selectedQuote && (
          <>
            {assetTab === 'chart' && (
              <>
                <div className="t3-hero-card">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                    <div>
                      <div className="t3-hero-label">{selectedQuote.name || selectedQuote.symbol}</div>
                      <div className="t3-hero-value t3-mono">
                        {fmtQuotePrice(
                          scrubPoint
                            ? scrubPoint.close
                            : Number(chartDetail?.quote?.price ?? selectedQuote.price ?? 0),
                          selectedQuote.digits
                        )}
                      </div>
                    </div>
                    <span
                      className={`t3-pill t3-mono ${
                        Number(selectedQuote.change_pct ?? 0) >= 0 ? 't3-pill-pos' : 't3-pill-neg'
                      }`}
                    >
                      {Number(selectedQuote.change_pct ?? 0) >= 0 ? '+' : ''}
                      {Number(selectedQuote.change_pct ?? 0).toFixed(2)}%
                    </span>
                  </div>

                  {/* Timeframe + Candle/Line switcher */}
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                    <div style={{ display: 'flex', gap: 5 }}>
                      {(['M15', 'H1', 'H4', 'D1'] as Timeframe[]).map((tOpt) => (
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
                          onClick={() => {
                            setTf(tOpt);
                            setScrubPoint(null);
                            void loadChart(selectedQuote.symbol, tOpt);
                          }}
                        >
                          {tOpt}
                        </button>
                      ))}
                    </div>
                    <button
                      type="button"
                      className="t3-chip"
                      style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}
                      onClick={() => setChartStyle((s) => (s === 'candles' ? 'line' : 'candles'))}
                    >
                      {chartStyle === 'candles' ? <LineChart size={13} /> : <CandlestickChart size={13} />}
                      {chartStyle === 'candles' ? 'Area' : 'Candles'}
                    </button>
                  </div>

                  {loadingAsset ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 8, padding: '8px 0' }}>
                      <Skeleton height={212} radius={12} />
                    </div>
                  ) : (
                    <CandleChart
                      bars={chartDetail?.bars || []}
                      mode={chartStyle}
                      height={224}
                      digits={selectedQuote.digits ?? 4}
                      entryPrice={openPosOnSelected?.entry_price}
                      stopLoss={openPosOnSelected?.stop_loss}
                      takeProfit={openPosOnSelected?.take_profit}
                      onScrub={setScrubPoint}
                    />
                  )}
                </div>

                {/* Action buttons: Quick Trade + Ask Jervis */}
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                  <Button
                    tone="primary"
                    size="compact"
                    fullWidth
                    onClick={() => {
                      const sym = selectedQuote.symbol;
                      setSelectedQuote(null);
                      onOpenQuickOrder(sym);
                    }}
                  >
                    <PlusCircle size={14} /> Quick Trade
                  </Button>
                  <Button
                    tone="secondary"
                    size="compact"
                    fullWidth
                    onClick={() => {
                      const sym = selectedQuote.symbol;
                      setSelectedQuote(null);
                      onAskCopilot(`Analyze ${sym} setup, key levels, and macro bias right now`);
                    }}
                  >
                    <Sparkles size={14} /> Ask Jervis
                  </Button>
                </div>

                {/* Price Alert Quick Setter */}
                {onAddPriceAlert && (() => {
                  const symAlerts = priceAlerts.filter((a) => a.symbol === selectedQuote.symbol);
                  const livePx = Number(chartDetail?.quote?.price ?? selectedQuote.price ?? 0);
                  return (
                    <ListSection title={`Price alerts${symAlerts.length ? ` (${symAlerts.length} active)` : ''}`}>
                      <div className="t3-input-row" style={{ gap: 8 }}>
                        <Bell size={14} color="var(--color-foreground-muted)" style={{ flexShrink: 0 }} />
                        <input
                          className="t3-input-field t3-mono"
                          inputMode="decimal"
                          placeholder={livePx > 0 ? `Target (now ${fmtQuotePrice(livePx, selectedQuote.digits)})` : 'Target price'}
                          value={alertPriceInput}
                          onChange={(e) => setAlertPriceInput(e.target.value)}
                        />
                        <Button
                          tone="secondary"
                          size="compact"
                          disabled={!alertPriceInput.trim() || !Number.isFinite(Number(alertPriceInput))}
                          onClick={() => {
                            const tgt = Number(alertPriceInput);
                            if (!Number.isFinite(tgt) || tgt <= 0) return;
                            const dir: 'above' | 'below' = livePx > 0 && tgt < livePx ? 'below' : 'above';
                            onAddPriceAlert(selectedQuote.symbol, tgt, dir);
                            setAlertPriceInput('');
                          }}
                        >
                          Set Alert
                        </Button>
                      </div>
                      {symAlerts.map((a) => (
                        <ListRow
                          key={a.id}
                          title={`${a.direction === 'above' ? 'Crosses above' : 'Drops below'} ${a.target}`}
                          trailing={
                            onRemovePriceAlert && (
                              <button
                                type="button"
                                aria-label="Delete alert"
                                onClick={() => onRemovePriceAlert(a.id)}
                                style={{ color: 'var(--color-foreground-muted)', padding: 4 }}
                              >
                                <Trash2 size={14} />
                              </button>
                            )
                          }
                        />
                      ))}
                    </ListSection>
                  );
                })()}

                {/* Clean 2x2 Key Stats Grid */}
                <div className="t3-stat-grid-2">
                  {chartDetail?.quote?.bid != null && (
                    <div className="t3-stat-tile">
                      <span className="t3-stat-k">Bid / Ask</span>
                      <span className="t3-stat-v t3-mono">
                        {fmtQuotePrice(chartDetail.quote.bid, selectedQuote.digits)} / {fmtQuotePrice(chartDetail.quote.ask, selectedQuote.digits)}
                      </span>
                    </div>
                  )}
                  {selectedQuote.high_24h != null && selectedQuote.low_24h != null && (
                    <div className="t3-stat-tile">
                      <span className="t3-stat-k">24h Range</span>
                      <span className="t3-stat-v t3-mono">
                        {fmtQuotePrice(selectedQuote.low_24h, selectedQuote.digits)} – {fmtQuotePrice(selectedQuote.high_24h, selectedQuote.digits)}
                      </span>
                    </div>
                  )}
                  {tearsheet?.metrics?.rsi_14 != null && (
                    <div className="t3-stat-tile">
                      <span className="t3-stat-k">RSI (14) · Volatility</span>
                      <span className="t3-stat-v t3-mono">
                        {Number(tearsheet.metrics.rsi_14).toFixed(1)} · {Number(tearsheet.metrics.ann_vol_pct ?? 0).toFixed(1)}%
                      </span>
                    </div>
                  )}
                  <div className="t3-stat-tile">
                    <span className="t3-stat-k">Sector · Feed</span>
                    <span className="t3-stat-v" style={{ fontSize: 12 }}>
                      {selectedQuote.sector || selectedQuote.market || 'Live'} · {String(selectedQuote.source || 'live').replace('venue:', '')}
                    </span>
                  </div>
                </div>

                {Array.isArray(chartDetail?.open_positions) && chartDetail.open_positions.length > 0 && (
                  <ListSection title={`Your active positions on ${selectedQuote.symbol}`}>
                    {chartDetail.open_positions.map((p: any, idx: number) => (
                      <ListRow
                        key={p.position_id || idx}
                        title={`${p.direction} ${p.quantity} lots (${p.bot_id})`}
                        description={`Entry ${p.entry_price} · SL ${p.stop_loss} · TP ${p.take_profit}`}
                        detail={`$${Number(p.unrealized_pnl ?? 0).toFixed(2)}`}
                      />
                    ))}
                  </ListSection>
                )}
              </>
            )}

            {assetTab !== 'chart' && (
              loadingAsset ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 10, padding: '6px 0' }}>
                  <Skeleton height={86} radius={16} />
                  <Skeleton height={120} radius={16} />
                  <Skeleton height={86} radius={16} />
                </div>
              ) : (
                <StructuredOutput
                  kind={
                    assetTab === 'debate' ||
                    assetTab === 'teach' ||
                    assetTab === 'fib' ||
                    assetTab === 'pine' ||
                    assetTab === 'cone' ||
                    assetTab === 'lrl' ||
                    assetTab === 'book' ||
                    assetTab === 'vap' ||
                    assetTab === 'ovol' ||
                    assetTab === 'analog'
                      ? assetTab
                      : 'generic'
                  }
                  data={studyData}
                />
              )
            )}
          </>
        )}
      </Sheet>

      {/* Full Breaking News Reader Sheet */}
      <Sheet
        open={!!selectedNews}
        onClose={() => setSelectedNews(null)}
        title={selectedNews?.source || 'Breaking Wire'}
      >
        {selectedNews && (
          <>
            <div className="t3-struct-card" style={{ padding: 13, gap: 8 }}>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
                <span className="t3-pill t3-pill-info">{selectedNews.category || 'MARKET'}</span>
                <span
                  className={`t3-pill ${
                    selectedNews.sentiment === 'BULLISH'
                      ? 't3-pill-pos'
                      : selectedNews.sentiment === 'BEARISH'
                        ? 't3-pill-neg'
                        : 't3-pill-neutral'
                  }`}
                >
                  {selectedNews.sentiment || 'NEUTRAL'}
                </span>
                {selectedNews.impact && (
                  <span className={`t3-pill ${selectedNews.impact === 'HIGH' ? 't3-pill-warn' : 't3-pill-neutral'}`}>
                    {selectedNews.impact} IMPACT
                  </span>
                )}
                <span style={{ fontSize: 11, color: 'var(--color-foreground-muted)', marginLeft: 'auto' }}>
                  {fmtRelTime(selectedNews.published_at || selectedNews.timestamp)}
                </span>
              </div>
              <div style={{ fontSize: 15.5, fontWeight: 700, lineHeight: 1.32, color: 'var(--color-foreground)' }}>
                {selectedNews.title || selectedNews.headline}
              </div>
              {(selectedNews.summary || articleBody?.description) && (
                <div style={{ fontSize: 13, color: 'var(--color-foreground-secondary)', lineHeight: 1.5 }}>
                  {selectedNews.summary || articleBody?.description}
                </div>
              )}
            </div>

            {/* Tappable Affected Tickers -> Jump to Live Chart */}
            {Array.isArray(selectedNews.tickers) && selectedNews.tickers.length > 0 && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div className="t3-section-title" style={{ paddingLeft: 6 }}>Related instruments (tap to open chart)</div>
                <div className="t3-chips">
                  {selectedNews.tickers.map((tk: string) => (
                    <button
                      key={tk}
                      type="button"
                      className="t3-chip t3-mono"
                      style={{ color: 'var(--color-primary-text)' }}
                      onClick={() => {
                        setSelectedNews(null);
                        const found = allQuotes.find((q) => q.symbol === tk.toUpperCase());
                        openQuote(found || { symbol: tk.toUpperCase(), name: tk.toUpperCase(), price: 0, change_pct: 0 });
                      }}
                    >
                      {tk} →
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Extracted Readable Full Article Paragraphs */}
            <div className="t3-struct-card" style={{ padding: 13, gap: 10 }}>
              <div style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--color-foreground-muted)' }}>
                ARTICLE READER
              </div>
              {loadingArticle ? (
                <div style={{ fontSize: 12.5, color: 'var(--color-foreground-muted)' }}>Loading full article text…</div>
              ) : Array.isArray(articleBody?.paragraphs) && articleBody.paragraphs.length > 0 ? (
                articleBody.paragraphs.map((p: string, idx: number) => (
                  <p key={idx} style={{ margin: 0, fontSize: 13, lineHeight: 1.55, color: 'var(--color-foreground-secondary)' }}>
                    {p}
                  </p>
                ))
              ) : (
                <div style={{ fontSize: 12.5, color: 'var(--color-foreground-muted)', lineHeight: 1.48 }}>
                  Publisher requires opening in Safari for full story text. Tap <b>Open Original Article</b> below.
                </div>
              )}
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: selectedNews.url ? '1fr 1fr' : '1fr', gap: 8 }}>
              <Button
                tone="secondary"
                size="compact"
                fullWidth
                onClick={() => {
                  const title = selectedNews.title || selectedNews.headline;
                  setSelectedNews(null);
                  onAskCopilot(`Analyze the trading impact of this headline on my portfolio: "${title}"`);
                }}
              >
                <Sparkles size={14} /> Ask Jervis Impact
              </Button>
              {selectedNews.url && (
                <a
                  href={selectedNews.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="t3-btn t3-btn-primary t3-btn-compact t3-btn-full"
                  style={{ textDecoration: 'none' }}
                >
                  <ExternalLink size={14} /> Open Original
                </a>
              )}
            </div>
          </>
        )}
      </Sheet>

      {/* Interactive Polymarket Contract Sheet */}
      <Sheet
        open={!!selectedPoly}
        onClose={() => setSelectedPoly(null)}
        title="Polymarket Contract"
      >
        {selectedPoly && (() => {
          const rawYes = Number(selectedPoly.yes_pct ?? Number(selectedPoly.yes_prob ?? selectedPoly.yes_price ?? 0.5) * 100);
          const yesPct = Number.isFinite(rawYes) ? Math.max(0, Math.min(100, rawYes)) : 50;
          const rawNo = selectedPoly.no_pct != null ? Number(selectedPoly.no_pct) : 100 - yesPct;
          const noPct = Number.isFinite(rawNo) ? Math.max(0, Math.min(100, rawNo)) : 100 - yesPct;
          return (
            <>
              <div className="t3-hero-card">
                <div className="t3-hero-label">{selectedPoly.category || 'Prediction Market'}</div>
                <div style={{ fontSize: 15, fontWeight: 700, lineHeight: 1.32 }}>{selectedPoly.question || selectedPoly.title}</div>
                <div style={{ display: 'flex', gap: 6, marginTop: 4 }}>
                  <div style={{ flex: Math.max(10, yesPct), height: 8, borderRadius: 99, background: 'var(--color-connected)' }} />
                  <div style={{ flex: Math.max(10, noPct), height: 8, borderRadius: 99, background: 'var(--color-danger-foreground)' }} />
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5, fontWeight: 600 }} className="t3-mono">
                  <span style={{ color: 'var(--color-connected)' }}>YES {yesPct.toFixed(1)}¢</span>
                  <span style={{ color: 'var(--color-danger-foreground)' }}>NO {noPct.toFixed(1)}¢</span>
                </div>
              </div>

              <ListSection title="Market liquidity & specs">
                <ListRow title="24h Volume" detail={`$${Math.round(selectedPoly.volume_24h_usd || 0).toLocaleString()}`} />
                <ListRow title="Total Volume" detail={`$${Math.round(selectedPoly.total_volume_usd || 0).toLocaleString()}`} />
                <ListRow title="Liquidity" detail={`$${Math.round(selectedPoly.liquidity_usd || 0).toLocaleString()}`} />
                <ListRow title="Spread" detail={`${selectedPoly.spread_cents ?? '—'}¢`} />
                <ListRow title="Resolution Date" detail={String(selectedPoly.end_date || '—')} />
              </ListSection>

              {selectedPoly.description && (
                <ListSection title="Resolution rules">
                  <div style={{ padding: '10px 13px', fontSize: 12, color: 'var(--color-foreground-secondary)', lineHeight: 1.5 }}>
                    {selectedPoly.description}
                  </div>
                </ListSection>
              )}

              {selectedPoly.url && (
                <a
                  href={selectedPoly.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="t3-btn t3-btn-primary t3-btn-full"
                  style={{ textDecoration: 'none' }}
                >
                  <ExternalLink size={14} /> Open on Polymarket
                </a>
              )}
            </>
          );
        })()}
      </Sheet>

      {/* Quick Bloomberg Pro Suite Sheet (MON / PIT / VCP / Playbook) */}
      <Sheet open={!!suiteTitle} onClose={() => setSuiteTitle('')} title={suiteTitle}>
        {suiteLoading ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <Skeleton height={86} radius={16} />
            <Skeleton height={130} radius={16} />
          </div>
        ) : (
          <StructuredOutput kind={suiteKind} data={suiteData} />
        )}
      </Sheet>
    </>
  );
}
