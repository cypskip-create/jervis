import React, { useState } from 'react';
import { BarChart3, Cpu, FileText, Globe, ShieldAlert } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { Button, ListRow, ListSection, Sheet } from '../components/ui/T3Primitives';

export function QuantScreen({
  api,
  wallStatus,
  onRefresh,
  onToast,
}: {
  api: JervisApiClient;
  wallStatus: any;
  onRefresh: () => void;
  onToast: (msg: string) => void;
}) {
  const [sheetTitle, setSheetTitle] = useState('');
  const [sheetContent, setSheetContent] = useState<string>('');
  const [loading, setLoading] = useState(false);

  const openModule = async (title: string, loader: () => Promise<string>) => {
    setSheetTitle(title);
    setSheetContent('');
    setLoading(true);
    try {
      const txt = await loader();
      setSheetContent(txt);
    } catch (e: any) {
      setSheetContent(`Error: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  const killed = !!wallStatus?.kill_file_present;

  return (
    <>
      <div className="t3-page-head">
        <div>
          <h1 className="t3-page-title">Quant</h1>
          <div className="t3-page-sub">Risk wall, institutional feeds &amp; research</div>
        </div>
      </div>

      {/* Deterministic Risk Wall */}
      <ListSection
        title="Deterministic Risk Wall"
        footer="Non-AI hard safety gate protecting all isolated lab bots. Live MT5 EAs remain insulated."
      >
        <ListRow
          icon={<ShieldAlert size={17} color={killed ? 'var(--color-danger-foreground)' : 'var(--color-connected)'} />}
          title="Wall status"
          description={killed ? 'KILL sentinel file active — all lab bots halted' : 'Armed & healthy'}
          trailing={
            <span className={`t3-pill ${killed ? 't3-pill-neg' : 't3-pill-pos'}`}>
              {killed ? 'KILLED' : 'OK'}
            </span>
          }
        />
        <div style={{ padding: '12px 16px', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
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

      {/* Quant Modules */}
      <ListSection title="Desks & briefings">
        <ListRow
          icon={<Cpu size={16} />}
          title="Crypto Majors Pro scan"
          description="Hyperliquid vs Binance funding arb + 5m OI + TSMOM"
          chevron
          onClick={() =>
            openModule('Crypto Majors Pro', async () => {
              const r = await api.scanCryptoMajors();
              return JSON.stringify(r, null, 2);
            })
          }
        />
        <ListRow
          icon={<BarChart3 size={16} />}
          title="Institutional macro (COT / VIX / Funding)"
          description="CFTC Leveraged Funds, Cboe VIX curve & perp funding"
          chevron
          onClick={() =>
            openModule('Institutional Macro', async () => {
              const r = await api.getInstitutionalSnapshot();
              return JSON.stringify(r, null, 2);
            })
          }
        />
        <ListRow
          icon={<FileText size={16} />}
          title="Morning Sheet"
          description="Regime, exam ledger, fleet health & daily brief"
          chevron
          onClick={() =>
            openModule('Morning Sheet', async () => {
              const r = await api.getMorningSheet();
              return r.markdown || JSON.stringify(r, null, 2);
            })
          }
        />
        <ListRow
          icon={<Globe size={16} />}
          title="Deployment blueprint"
          description="MT5, Hyperliquid, Polygon CLOB & Solana VPS rails"
          chevron
          onClick={() =>
            openModule('Deployment Rails', async () => {
              const r = await api.getDeploymentBlueprint();
              return JSON.stringify(r, null, 2);
            })
          }
        />
      </ListSection>

      <Sheet open={!!sheetTitle} onClose={() => setSheetTitle('')} title={sheetTitle}>
        {loading ? (
          <div style={{ fontSize: 14, color: 'var(--color-foreground-muted)' }}>Loading live data…</div>
        ) : (
          <pre className="t3-pre">{sheetContent}</pre>
        )}
      </Sheet>
    </>
  );
}
