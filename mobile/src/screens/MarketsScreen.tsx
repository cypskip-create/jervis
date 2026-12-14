import React, { useMemo, useState } from 'react';
import { Newspaper } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { ListRow, ListSection, SegmentedControl, Sheet, Sparkline } from '../components/ui/T3Primitives';

type Segment = 'fx' | 'crypto' | 'nse' | 'poly' | 'news';

export function MarketsScreen({
  api,
  observatory,
}: {
  api: JervisApiClient;
  observatory: any;
}) {
  const [seg, setSeg] = useState<Segment>('fx');
  const [selectedQuote, setSelectedQuote] = useState<any>(null);
  const [bars, setBars] = useState<any[]>([]);
  const [loadingBars, setLoadingBars] = useState(false);

  const quotes: any[] = observatory?.quotes || [];
  const news: any[] = observatory?.news || [];
  const polyMarkets: any[] = observatory?.prediction_markets?.markets || [];

  const filteredQuotes = useMemo(() => {
    if (seg === 'nse') return quotes.filter((q) => String(q.market || '').toUpperCase().includes('NSE') || String(q.sector || '').toUpperCase().includes('KENYA'));
    if (seg === 'crypto') return quotes.filter((q) => String(q.market || '').toUpperCase().includes('CRYPTO') || /BTC|ETH|SOL|XRP|BNB/.test(String(q.symbol || '')));
    return quotes.filter((q) => {
      const m = String(q.market || '').toUpperCase();
      return !m.includes('NSE') && !m.includes('CRYPTO');
    });
  }, [quotes, seg]);

  const openQuote = async (q: any) => {
    setSelectedQuote(q);
    setBars([]);
    setLoadingBars(true);
    try {
      const res = await api.getHistoricalBars(q.symbol, 'H1', 60);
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
          <div className="t3-page-sub">Live multi-asset feed</div>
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
            <ListRow title="Loading quotes…" description="Streaming from Jervis host" />
          ) : (
            filteredQuotes.slice(0, 35).map((q) => {
              const chg = Number(q.change_pct ?? 0);
              const price = Number(q.price ?? q.last ?? 0);
              return (
                <ListRow
                  key={q.symbol}
                  title={q.symbol}
                  description={q.name || q.sector || ''}
                  trailing={
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                      {Array.isArray(q.sparkline) && q.sparkline.length > 2 && (
                        <Sparkline values={q.sparkline} positive={chg >= 0} width={54} height={22} />
                      )}
                      <div style={{ textAlign: 'right' }}>
                        <div className="t3-mono" style={{ fontSize: 14.5, fontWeight: 600 }}>
                          {price >= 100 ? price.toFixed(2) : price.toFixed(4)}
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
        <ListSection title="Prediction markets">
          {polyMarkets.length === 0 ? (
            <ListRow title="No active Polymarket markets cached" description="Run POLY or open Bots -> Polymarket Whales" />
          ) : (
            polyMarkets.slice(0, 20).map((m, i) => (
              <ListRow
                key={m.id || i}
                title={m.question || m.title || 'Market'}
                description={`Vol $${Math.round(m.volume_usd || m.volume || 0).toLocaleString()}`}
                trailing={
                  <span className="t3-pill t3-pill-info t3-mono">
                    {Math.round(Number(m.yes_prob ?? m.yes_price ?? 0.5) * 100)}¢
                  </span>
                }
              />
            ))
          )}
        </ListSection>
      )}

      {seg === 'news' && (
        <ListSection title="Breaking wire">
          {news.length === 0 ? (
            <ListRow title="No news items yet" description="Feed refreshes every 60 seconds" />
          ) : (
            news.slice(0, 20).map((n, i) => (
              <ListRow
                key={n.id || i}
                icon={<Newspaper size={15} />}
                title={n.title || n.headline}
                description={`${n.source || 'Wire'} · ${n.published || n.timestamp || ''}`}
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
                {Number(selectedQuote.price ?? 0) >= 100
                  ? Number(selectedQuote.price ?? 0).toFixed(2)
                  : Number(selectedQuote.price ?? 0).toFixed(4)}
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
              <ListRow title="Market" detail={String(selectedQuote.market || '—')} />
              <ListRow title="Sector" detail={String(selectedQuote.sector || '—')} />
            </ListSection>
          </>
        )}
      </Sheet>
    </>
  );
}
