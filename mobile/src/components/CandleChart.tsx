import React from 'react';

export interface OhlcBar {
  time?: string | number;
  open?: number;
  high?: number;
  low?: number;
  close?: number;
  o?: number;
  h?: number;
  l?: number;
  c?: number;
}

/**
 * Crisp Pocket-Bloomberg SVG Candlestick / Area Chart for Mobile.
 * Optionally overlays live open position Entry, Stop Loss, and Take Profit lines!
 */
export function CandleChart({
  bars,
  mode = 'candles',
  height = 164,
  entryPrice,
  stopLoss,
  takeProfit,
  digits = 4,
}: {
  bars: OhlcBar[];
  mode?: 'candles' | 'line';
  height?: number;
  entryPrice?: number | null;
  stopLoss?: number | null;
  takeProfit?: number | null;
  digits?: number;
}) {
  const clean = (bars || [])
    .map((b) => ({
      o: Number(b.open ?? b.o ?? b.close ?? b.c ?? 0),
      h: Number(b.high ?? b.h ?? b.close ?? b.c ?? 0),
      l: Number(b.low ?? b.l ?? b.close ?? b.c ?? 0),
      c: Number(b.close ?? b.c ?? 0),
    }))
    .filter((b) => b.c > 0 && Number.isFinite(b.c));

  if (clean.length < 2) {
    return (
      <div style={{ height, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 12, color: 'var(--color-foreground-muted)' }}>
        No chart bars available
      </div>
    );
  }

  const W = 340;
  const H = height;
  const padL = 6;
  const padR = 54;
  const padT = 10;
  const padB = 12;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const prices = clean.flatMap((b) => [b.h, b.l]);
  if (entryPrice && entryPrice > 0) prices.push(entryPrice);
  if (stopLoss && stopLoss > 0) prices.push(stopLoss);
  if (takeProfit && takeProfit > 0) prices.push(takeProfit);

  const rawMin = Math.min(...prices);
  const rawMax = Math.max(...prices);
  const padY = (rawMax - rawMin || rawMax * 0.01 || 1) * 0.08;
  const minP = rawMin - padY;
  const maxP = rawMax + padY;
  const span = maxP - minP || 1;

  const toY = (p: number) => padT + ((maxP - p) / span) * plotH;
  const toX = (i: number) => padL + (i / Math.max(1, clean.length - 1)) * plotW;

  const last = clean[clean.length - 1].c;
  const first = clean[0].o;
  const isUp = last >= first;
  const lineColor = isUp ? 'var(--color-connected)' : 'var(--color-danger-foreground)';
  const d = Math.min(5, Math.max(2, digits));

  const gridLevels = [maxP - padY * 0.6, (maxP + minP) / 2, minP + padY * 0.6];
  const candleW = Math.max(2, Math.min(7, (plotW / clean.length) * 0.66));

  const linePts = clean.map((b, i) => `${toX(i).toFixed(1)},${toY(b.c).toFixed(1)}`).join(' ');
  const areaPts = `${padL},${H - padB} ${linePts} ${(padL + plotW).toFixed(1)},${H - padB}`;

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      style={{ width: '100%', height: H, display: 'block' }}
      preserveAspectRatio="none"
    >
      <defs>
        <linearGradient id="t3AreaGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={lineColor} stopOpacity="0.26" />
          <stop offset="100%" stopColor={lineColor} stopOpacity="0.0" />
        </linearGradient>
      </defs>

      {/* Horizontal price grid + right-axis labels */}
      {gridLevels.map((lvl, idx) => {
        const y = toY(lvl);
        return (
          <g key={idx}>
            <line
              x1={padL}
              x2={W - padR}
              y1={y}
              y2={y}
              stroke="var(--color-separator)"
              strokeDasharray="2 3"
              strokeWidth="0.8"
            />
            <text
              x={W - padR + 5}
              y={y + 3}
              fill="var(--color-foreground-muted)"
              fontSize="9"
              fontFamily="var(--font-mono)"
            >
              {lvl.toFixed(d)}
            </text>
          </g>
        );
      })}

      {/* Candles or Smooth Area Line */}
      {mode === 'line' ? (
        <>
          <polygon points={areaPts} fill="url(#t3AreaGrad)" />
          <polyline fill="none" stroke={lineColor} strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" points={linePts} />
        </>
      ) : (
        clean.map((b, i) => {
          const x = toX(i);
          const up = b.c >= b.o;
          const col = up ? 'var(--color-connected)' : 'var(--color-danger-foreground)';
          const yHigh = toY(b.h);
          const yLow = toY(b.l);
          const yTop = toY(Math.max(b.o, b.c));
          const yBot = toY(Math.min(b.o, b.c));
          const bodyH = Math.max(1.5, yBot - yTop);
          return (
            <g key={i}>
              <line x1={x} x2={x} y1={yHigh} y2={yLow} stroke={col} strokeWidth="1" opacity="0.85" />
              <rect x={x - candleW / 2} y={yTop} width={candleW} height={bodyH} fill={col} rx="0.8" />
            </g>
          );
        })
      )}

      {/* Optional Position Overlay Lines (Entry, SL, TP) */}
      {entryPrice && entryPrice > 0 && (
        <line x1={padL} x2={W - padR} y1={toY(entryPrice)} y2={toY(entryPrice)} stroke="var(--color-primary-text)" strokeDasharray="3 2" strokeWidth="1" />
      )}
      {stopLoss && stopLoss > 0 && (
        <line x1={padL} x2={W - padR} y1={toY(stopLoss)} y2={toY(stopLoss)} stroke="var(--color-danger-foreground)" strokeDasharray="2 2" strokeWidth="1" />
      )}
      {takeProfit && takeProfit > 0 && (
        <line x1={padL} x2={W - padR} y1={toY(takeProfit)} y2={toY(takeProfit)} stroke="var(--color-connected)" strokeDasharray="2 2" strokeWidth="1" />
      )}

      {/* Current price marker */}
      <line x1={padL} x2={W - padR} y1={toY(last)} y2={toY(last)} stroke={lineColor} strokeDasharray="2 2" strokeWidth="0.9" opacity="0.7" />
      <rect x={W - padR + 2} y={toY(last) - 7} width={50} height={14} rx="4" fill={lineColor} />
      <text
        x={W - padR + 27}
        y={toY(last) + 3}
        textAnchor="middle"
        fill="#0a0a0a"
        fontSize="8.5"
        fontWeight="700"
        fontFamily="var(--font-mono)"
      >
        {last.toFixed(d)}
      </text>
    </svg>
  );
}
