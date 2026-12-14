import React, { useMemo, useState } from 'react';
import { Newspaper } from 'lucide-react';
import { MarketFeedBundle } from '../App';
import { JervisApiClient } from '../lib/api';
import { ListRow, ListSection, SegmentedControl, Sheet, Sparkline } from '../components/ui/T3Primitives';

type Segment = 'fx' | 'crypto' | 'nse' | 'poly' | 'news';

function fmtQuotePrice(price: number, digits?: number): string {
  if (!Number.isFinite(price)) return '—';
  if (typeof digits === 'number' && digits >= 0 && digits <= 6) {
    return price.toFixed(digits);
  }
  if (price >= 1000) return price.toFixed(2);
  if (price >= 10) return price.toFixed(3);
  return price.toFixed(4);
}

export function MarketsScreen({
  api,
  bundle,
}: {
  api: JervisApiClient;
  bundle: MarketFeedBundle;
}) {
  const [seg, setSeg] = useState<Segment>('fx');
  const [selectedQuote, setSelectedQuote] = useState<any>(null);
  const [chartDetail, setChartDetail] = useState<any>(null);
  const [bars, setBars] = useState<any[]>([]);
  const [loadingBars, setLoadingBars] = useState(false);

  const mkts = bundle.markets || {};
  const liveTicks = bundle.liveTicks || {};
  const news: any[] = Array.isArray(bundle.news) ? bundle.news : [];
  const polyMarkets: any[] = Array.isArray(bundle.predictions?.markets) ? bundle.predictions.markets : [];

  const filteredQuotes = useMemo(() => {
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

    if (seg === 'crypto') {
      const list = Array.isArray(mkts?.crypto?.quotes) ? mkts.crypto.quotes : [];
      return list.map(mergeTick);
    }
    if (seg === 'nse') {
      const list = Array.isArray(mkts?.nse_kenya?.stocks) ? mkts.nse_kenya.stocks : [];
      return list.map(mergeTick);
    }
    // FX & Macro: Forex + Commodities + Global Indices + US Equities + Rates
    const combined = [
      ...(Array.isArray(mkts?.forex?.quotes) ? mkts.forex.quotes : []),
      ...(Array.isArray(mkts?.commodities) ? mkts.commodities : []),
      ...(Array.isArray(mkts?.global_indices) ? mkts.global_indices : []),
      ...(Array.isArray(mkts?.us_equities) ? mkts.us_equities : []),
      ...(Array.isArray(mkts?.rates) ? mkts.rates : []),
    ];
    return combined.map(mergeTick);
  }, [mkts, liveTicks, seg]);

  const openQuote = async (q: any) => {
    setSelectedQuote(q);
    setChartDetail(null);
    setBars([]);
    setLoadingBars(true);
    try {
      const res = await api.getHistoricalBars(q.symbol, 'H1', 60);
      setChartDetail(res);
      setBars(res.bars || []);
    } catch {
      // ignore
    } finally {
      setLoadingBars(false);
    }
  };

  return (
    <>
      <div className="t3-page-head">
        <div>
          <h1 className="t3-page-title">Markets</h1>
          <div className="t3-page-sub">Live multi-asset feed · 1s SSE ticks</div>
        </div>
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

      {(seg === 'fx' || seg === 'crypto' || seg === 'nse') && (
        <ListSection title={`${filteredQuotes.length} instruments`}>
          {filteredQuotes.length === 0 ? (
            <ListRow title="Loading quotes…" description="Streaming live quotes from Jervis host" />
          ) : (
            filteredQuotes.slice(0, 45).map((q: any) => {
              const chg = Number(q.change_pct ?? 0);
              const price = Number(q.price ?? q.last ?? 0);
              return (
                <ListRow
                  key={q.symbol}
                  title={q.symbol}
                  description={`${q.name || q.sector || ''}${q.source ? ` · ${String(q.source).replace('venue:', '')}` : ''}`}
                  trailing={
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                      {Array.isArray(q.sparkline) && q.sparkline.length > 2 && (
                        <Sparkline values={q.sparkline} positive={chg >= 0} width={54} height={22} />
                      )}
                      <div style={{ textAlign: 'right' }}>
                        <div className="t3-mono" style={{ fontSize: 14.5, fontWeight: 600 }}>
                          {fmtQuotePrice(price, q.digits)}
                        </div>
                        <div
                          className="t3-mono"
                          style={{
                            fontSize: 12,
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
        <ListSection title={`Prediction markets (${polyMarkets.length})`}>
          {polyMarkets.length === 0 ? (
            <ListRow title="No active Polymarket markets cached" description="Open Bots -> Polymarket Whales to scan live" />
          ) : (
            polyMarkets.slice(0, 20).map((m, i) => {
              const yesCents =
                m.yes_pct != null
                  ? Math.round(Number(m.yes_pct))
                  : Math.round(Number(m.yes_prob ?? m.yes_price ?? 0.5) * 100);
              const vol = Number(m.volume_24h_usd ?? m.total_volume_usd ?? m.volume_usd ?? 0);
              return (
                <ListRow
                  key={m.id || i}
                  title={m.question || m.title || 'Market'}
                  description={`${m.category || 'Polymarket'} · 24h Vol $${Math.round(vol).toLocaleString()}`}
                  trailing={<span className="t3-pill t3-pill-info t3-mono">{yesCents}¢</span>}
                />
              );
            })
          )}
        </ListSection>
      )}

      {seg === 'news' && (
        <ListSection title={`Breaking wire (${news.length})`}>
          {news.length === 0 ? (
            <ListRow title="No news items yet" description="Feed refreshes every 60 seconds" />
          ) : (
            news.slice(0, 25).map((n, i) => (
              <ListRow
                key={n.headline_id || n.id || i}
                icon={<Newspaper size={15} />}
                title={n.title || n.headline}
                description={`${n.source || 'Wire'} · ${n.category || ''} · ${n.sentiment || ''}`}
              />
            ))
          )}
        </ListSection>
      )}

      {/* Symbol Chart Sheet */}
      <Sheet
        open={!!selectedQuote}
        onClose={() => setSelectedQuote(null)}
        title={selectedQuote?.symbol || 'Chart'}
      >
        {selectedQuote && (
          <>
            <div className="t3-hero-card">
              <div className="t3-hero-label">{selectedQuote.name || selectedQuote.symbol}</div>
              <div className="t3-hero-value t3-mono">
                {fmtQuotePrice(Number(chartDetail?.quote?.price ?? selectedQuote.price ?? 0), selectedQuote.digits)}
              </div>
              <div style={{ paddingTop: 6 }}>
                {loadingBars ? (
                  <div style={{ fontSize: 13, color: 'var(--color-foreground-muted)' }}>Loading H1 candles…</div>
                ) : bars.length > 2 ? (
                  <Sparkline
                    values={bars.map((b) => Number(b.close ?? b.c ?? 0))}
                    positive={Number(selectedQuote.change_pct ?? 0) >= 0}
                    width={320}
                    height={96}
                  />
                ) : (
                  <div style={{ fontSize: 13, color: 'var(--color-foreground-muted)' }}>No intraday history available</div>
                )}
              </div>
            </div>

            <ListSection title="Quote details">
              <ListRow title="24h Change" detail={`${Number(selectedQuote.change_pct ?? 0).toFixed(2)}%`} />
              {chartDetail?.quote?.bid != null && (
                <ListRow
                  title="Bid / Ask"
                  detail={`${fmtQuotePrice(chartDetail.quote.bid, selectedQuote.digits)} / ${fmtQuotePrice(chartDetail.quote.ask, selectedQuote.digits)}`}
                />
              )}
              <ListRow title="Market" detail={String(selectedQuote.market || '—')} />
              <ListRow title="Sector" detail={String(selectedQuote.sector || '—')} />
              <ListRow title="Source" detail={String(selectedQuote.source || '—')} />
            </ListSection>

            {Array.isArray(chartDetail?.open_positions) && chartDetail.open_positions.length > 0 && (
              <ListSection title={`Active positions on ${selectedQuote.symbol}`}>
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
      </Sheet>
    </>
  );
}
