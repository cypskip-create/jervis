import React, { useState } from 'react';
import { CheckCircle2, ShieldAlert } from 'lucide-react';
import { JervisApiClient } from '../lib/api';
import { Button, ListRow, ListSection, SegmentedControl, Sheet, SlideToConfirm } from './ui/T3Primitives';

const QUICK_SYMBOLS = ['EURUSD', 'GBPUSD', 'USDJPY', 'XAUUSD', 'NAS100', 'AUDJPY', 'USDCHF'];
const RISK_PRESETS = [0.25, 0.5, 0.75, 1.0];

/**
 * EMSX Quick Order Ticket — Preview GARCH Position Sizing + Risk Governor Verdict -> 1-Tap MT5 Execution
 */
export function QuickOrderSheet({
  open,
  initialSymbol,
  onClose,
  api,
  onExecuted,
  onToast,
}: {
  open: boolean;
  initialSymbol?: string;
  onClose: () => void;
  api: JervisApiClient;
  onExecuted: () => void;
  onToast: (msg: string) => void;
}) {
  const [symbol, setSymbol] = useState(initialSymbol || 'EURUSD');
  const [direction, setDirection] = useState<'BUY' | 'SELL'>('BUY');
  const [riskPct, setRiskPct] = useState<number>(0.5);
  const [stopLoss, setStopLoss] = useState('');
  const [takeProfit, setTakeProfit] = useState('');
  const [preview, setPreview] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  React.useEffect(() => {
    if (initialSymbol) {
      setSymbol(initialSymbol);
      setPreview(null);
    }
  }, [initialSymbol, open]);

  const buildPayload = () => ({
    symbol: symbol.trim().toUpperCase(),
    direction,
    requested_risk_pct: riskPct,
    stop_loss: stopLoss.trim() ? Number(stopLoss) : null,
    take_profit: takeProfit.trim() ? Number(takeProfit) : null,
    use_garch_sizing: true,
    bot_id: 'forex_core',
    reason: 'Mobile EMSX Quick Ticket',
  });

  const runPreview = async () => {
    setBusy(true);
    setPreview(null);
    try {
      const res = await api.previewEmsxOrder(buildPayload());
      setPreview(res);
    } catch (e: any) {
      onToast(e.message || 'Preview failed');
    } finally {
      setBusy(false);
    }
  };

  const runSubmit = async () => {
    setBusy(true);
    try {
      const res = await api.submitEmsxOrder(buildPayload());
      if (res?.ok === false) {
        onToast(res.reason || res.detail || 'Order rejected by Risk Governor');
      } else {
        onToast(`Executed ${direction} ${symbol.toUpperCase()}`);
        setPreview(null);
        onExecuted();
        onClose();
      }
    } catch (e: any) {
      onToast(e.message || 'Execution failed');
    } finally {
      setBusy(false);
    }
  };

  const verdict = preview?.verdict || preview?.risk_verdict || null;
  const approved = preview ? Boolean(preview.approved ?? verdict?.approved ?? preview.ok) : false;

  return (
    <Sheet open={open} onClose={onClose} title="Quick Order (EMSX)">
      <div className="t3-chips">
        {QUICK_SYMBOLS.map((s) => (
          <button
            key={s}
            type="button"
            className="t3-chip t3-mono"
            style={symbol === s ? { background: 'var(--color-primary)', color: '#fff', borderColor: 'transparent' } : undefined}
            onClick={() => {
              setSymbol(s);
              setPreview(null);
            }}
          >
            {s}
          </button>
        ))}
      </div>

      <SegmentedControl
        value={direction}
        onChange={(v) => {
          setDirection(v);
          setPreview(null);
        }}
        options={[
          { id: 'BUY', label: 'BUY / Long' },
          { id: 'SELL', label: 'SELL / Short' },
        ]}
      />

      <ListSection title="Order parameters" footer="Uses Jervis GARCH vol sizing + live Risk Governor before touching MT5.">
        <label className="t3-input-row">
          <span className="t3-input-label">Symbol</span>
          <input
            className="t3-input-field t3-mono"
            value={symbol}
            onChange={(e) => {
              setSymbol(e.target.value.toUpperCase());
              setPreview(null);
            }}
            placeholder="EURUSD"
          />
        </label>
        <div className="t3-input-row">
          <span className="t3-input-label">Risk %</span>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            {RISK_PRESETS.map((r) => (
              <button
                key={r}
                type="button"
                className="t3-chip t3-mono"
                style={riskPct === r ? { background: 'var(--color-primary)', color: '#fff' } : undefined}
                onClick={() => {
                  setRiskPct(r);
                  setPreview(null);
                }}
              >
                {r}%
              </button>
            ))}
          </div>
        </div>
        <label className="t3-input-row">
          <span className="t3-input-label">Stop Loss</span>
          <input
            className="t3-input-field t3-mono"
            inputMode="decimal"
            value={stopLoss}
            onChange={(e) => {
              setStopLoss(e.target.value);
              setPreview(null);
            }}
            placeholder="Auto ATR SL"
          />
        </label>
        <label className="t3-input-row">
          <span className="t3-input-label">Take Profit</span>
          <input
            className="t3-input-field t3-mono"
            inputMode="decimal"
            value={takeProfit}
            onChange={(e) => {
              setTakeProfit(e.target.value);
              setPreview(null);
            }}
            placeholder="Auto 2.5R TP"
          />
        </label>
      </ListSection>

      <Button tone="secondary" fullWidth disabled={busy || !symbol.trim()} onClick={runPreview}>
        {busy ? 'Calculating GARCH size…' : 'Preview Sizing & Risk Check'}
      </Button>

      {preview && (
        <ListSection title="Risk Governor pre-trade check">
          <ListRow
            icon={
              approved ? (
                <CheckCircle2 size={15} color="var(--color-connected)" />
              ) : (
                <ShieldAlert size={15} color="var(--color-danger-foreground)" />
              )
            }
            title={approved ? 'Approved by Risk Governor' : 'Blocked by Risk Governor'}
            description={verdict?.reason || preview.reason || (approved ? 'Within portfolio risk limits' : 'Check exposure limits')}
          />
          {preview.entry_price != null && <ListRow title="Est. Entry" detail={String(preview.entry_price)} />}
          {(preview.stop_loss ?? verdict?.stop_loss) != null && (
            <ListRow title="Stop Loss" detail={String(preview.stop_loss ?? verdict?.stop_loss)} />
          )}
          {(preview.take_profit ?? verdict?.take_profit) != null && (
            <ListRow title="Take Profit" detail={String(preview.take_profit ?? verdict?.take_profit)} />
          )}
          {(preview.quantity ?? verdict?.approved_quantity) != null && (
            <ListRow title="Position Size" detail={`${preview.quantity ?? verdict?.approved_quantity} lots`} />
          )}
          {(preview.risk_usd ?? verdict?.risk_usd) != null && (
            <ListRow title="Risk USD" detail={`$${Number(preview.risk_usd ?? verdict?.risk_usd).toFixed(2)}`} />
          )}
        </ListSection>
      )}

      {preview && approved && (
        <SlideToConfirm
          tone={direction === 'BUY' ? 'primary' : 'danger'}
          disabled={busy}
          label={`Slide to ${direction} ${symbol.toUpperCase()}`}
          confirmLabel="Sending to MT5…"
          onConfirm={runSubmit}
        />
      )}
    </Sheet>
  );
}
