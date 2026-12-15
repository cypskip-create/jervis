import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AreaSeries,
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  IChartApi,
  LineStyle,
  Time,
  UTCTimestamp,
  createChart,
} from 'lightweight-charts';

export interface OhlcBar {
  time?: string | number;
  timestamp?: string | number;
  open?: number;
  high?: number;
  low?: number;
  close?: number;
  o?: number;
  h?: number;
  l?: number;
  c?: number;
}

export interface ChartPriceLevel {
  price: number;
  label: string;
  color?: string;
  style?: 'solid' | 'dashed' | 'dotted';
}

export interface ScrubbedPoint {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
}

function parseBarTime(raw: string | number | undefined, idx: number): UTCTimestamp {
  if (typeof raw === 'number' && Number.isFinite(raw)) {
    // Handle milliseconds vs seconds
    return Math.floor(raw > 1e12 ? raw / 1000 : raw) as UTCTimestamp;
  }
  if (typeof raw === 'string' && raw.trim()) {
    const num = Number(raw);
    if (Number.isFinite(num) && num > 1e8) {
      return Math.floor(num > 1e12 ? num / 1000 : num) as UTCTimestamp;
    }
    const parsed = Date.parse(raw);
    if (!Number.isNaN(parsed)) {
      return Math.floor(parsed / 1000) as UTCTimestamp;
    }
  }
  // Fallback evenly spaced hourly timestamps ending now
  const base = Math.floor(Date.now() / 1000) - 3600 * 100;
  return (base + idx * 3600) as UTCTimestamp;
}

function formatScrubTime(sec: number): string {
  try {
    const dt = new Date(sec * 1000);
    return dt.toLocaleString('en-US', {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
  } catch {
    return '';
  }
}

function readThemePalette() {
  const cs = getComputedStyle(document.documentElement);
  const get = (v: string, fb: string) => cs.getPropertyValue(v).trim() || fb;
  const isLight = document.documentElement.getAttribute('data-theme') === 'light';
  return {
    isLight,
    text: get('--color-foreground-muted', isLight ? '#64748b' : '#768091'),
    fg: get('--color-foreground', isLight ? '#0f172a' : '#f2f4f7'),
    grid: isLight ? 'rgba(15, 23, 42, 0.055)' : 'rgba(255, 255, 255, 0.045)',
    border: isLight ? 'rgba(15, 23, 42, 0.09)' : 'rgba(255, 255, 255, 0.08)',
    crosshair: isLight ? 'rgba(15, 23, 42, 0.35)' : 'rgba(242, 244, 247, 0.32)',
    labelBg: isLight ? '#0f172a' : '#252c3a',
    up: get('--color-connected', isLight ? '#0d9468' : '#22c58b'),
    down: get('--color-danger-foreground', isLight ? '#dc2626' : '#f05252'),
    primary: get('--color-primary-text', isLight ? '#2563eb' : '#60a5fa'),
  };
}

/**
 * TradingView Lightweight Charts v5 interactive canvas chart for Mobile:
 * - Touch crosshair scrubbing with live OHLC HUD
 * - Pinch-to-zoom & smooth kinetic panning
 * - Auto-adapts to Calm Slate Dark & Crisp Editorial Light themes
 * - Supports live Entry / SL / TP lines & custom study overlays (Fib, S/R, zones)
 */
export function CandleChart({
  bars,
  mode = 'candles',
  height = 224,
  entryPrice,
  stopLoss,
  takeProfit,
  levels,
  digits = 4,
  onScrub,
}: {
  bars: OhlcBar[];
  mode?: 'candles' | 'line';
  height?: number;
  entryPrice?: number | null;
  stopLoss?: number | null;
  takeProfit?: number | null;
  levels?: ChartPriceLevel[];
  digits?: number;
  onScrub?: (point: ScrubbedPoint | null) => void;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const [scrub, setScrub] = useState<ScrubbedPoint | null>(null);
  const [themeRev, setThemeRev] = useState(0);

  const d = Math.min(5, Math.max(2, digits));

  const clean = useMemo(() => {
    const byTime = new Map<number, { time: UTCTimestamp; open: number; high: number; low: number; close: number }>();
    (bars || []).forEach((b, idx) => {
      const c = Number(b.close ?? b.c ?? 0);
      if (!Number.isFinite(c) || c <= 0) return;
      const o = Number(b.open ?? b.o ?? c);
      const h = Math.max(o, c, Number(b.high ?? b.h ?? c));
      const l = Math.min(o, c, Number(b.low ?? b.l ?? c));
      const t = parseBarTime(b.time ?? b.timestamp, idx);
      byTime.set(t, { time: t, open: o, high: h, low: l, close: c });
    });
    return Array.from(byTime.values()).sort((a, b) => a.time - b.time);
  }, [bars]);

  // Watch light/dark theme flips on <html data-theme>
  useEffect(() => {
    const obs = new MutationObserver(() => setThemeRev((r) => r + 1));
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => obs.disconnect();
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || clean.length < 2) return;

    const pal = readThemePalette();
    const chart = createChart(el, {
      width: el.clientWidth || 320,
      height,
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: pal.text,
        fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
        fontSize: 10.5,
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: pal.grid },
        horzLines: { color: pal.grid },
      },
      rightPriceScale: {
        borderColor: pal.border,
        scaleMargins: { top: 0.1, bottom: 0.12 },
      },
      timeScale: {
        borderColor: pal.border,
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 3,
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: {
          color: pal.crosshair,
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: pal.labelBg,
        },
        horzLine: {
          color: pal.crosshair,
          width: 1,
          style: LineStyle.Dashed,
          labelBackgroundColor: pal.labelBg,
        },
      },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: false,
      },
      handleScale: {
        axisPressedMouseMove: true,
        mouseWheel: true,
        pinch: true,
      },
    });
    chartRef.current = chart;

    const isUp = clean[clean.length - 1].close >= clean[0].open;
    const accentLine = isUp ? pal.up : pal.down;
    const priceFormat = {
      type: 'price' as const,
      precision: d,
      minMove: Number((1 / Math.pow(10, d)).toFixed(d)),
    };

    let mainSeries: any;
    if (mode === 'line') {
      mainSeries = chart.addSeries(AreaSeries, {
        lineColor: accentLine,
        topColor: isUp ? 'rgba(34, 197, 139, 0.22)' : 'rgba(240, 82, 82, 0.20)',
        bottomColor: 'rgba(0, 0, 0, 0)',
        lineWidth: 2,
        priceLineVisible: true,
        lastValueVisible: true,
        priceFormat,
      });
      mainSeries.setData(clean.map((b) => ({ time: b.time as Time, value: b.close })));
    } else {
      mainSeries = chart.addSeries(CandlestickSeries, {
        upColor: pal.up,
        downColor: pal.down,
        borderUpColor: pal.up,
        borderDownColor: pal.down,
        wickUpColor: pal.up,
        wickDownColor: pal.down,
        priceFormat,
      });
      mainSeries.setData(clean);
    }

    // Position overlays (Entry, SL, TP)
    if (entryPrice && entryPrice > 0) {
      mainSeries.createPriceLine({
        price: entryPrice,
        color: pal.primary,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: 'ENTRY',
      });
    }
    if (stopLoss && stopLoss > 0) {
      mainSeries.createPriceLine({
        price: stopLoss,
        color: pal.down,
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        axisLabelVisible: true,
        title: 'SL',
      });
    }
    if (takeProfit && takeProfit > 0) {
      mainSeries.createPriceLine({
        price: takeProfit,
        color: pal.up,
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        axisLabelVisible: true,
        title: 'TP',
      });
    }
    if (Array.isArray(levels)) {
      for (const lv of levels) {
        if (!Number.isFinite(lv.price) || lv.price <= 0) continue;
        mainSeries.createPriceLine({
          price: lv.price,
          color: lv.color || pal.primary,
          lineWidth: 1,
          lineStyle:
            lv.style === 'solid'
              ? LineStyle.Solid
              : lv.style === 'dotted'
                ? LineStyle.Dotted
                : LineStyle.Dashed,
          axisLabelVisible: true,
          title: lv.label,
        });
      }
    }

    chart.timeScale().fitContent();

    // Crosshair scrub HUD
    const barByTime = new Map(clean.map((b) => [b.time as number, b]));
    chart.subscribeCrosshairMove((param) => {
      if (!param || !param.time || !param.point || param.point.x < 0 || param.point.y < 0) {
        setScrub(null);
        onScrub?.(null);
        return;
      }
      const tNum = typeof param.time === 'number' ? param.time : 0;
      const bar = barByTime.get(tNum);
      if (bar) {
        const pt: ScrubbedPoint = {
          time: bar.time,
          open: bar.open,
          high: bar.high,
          low: bar.low,
          close: bar.close,
        };
        setScrub(pt);
        onScrub?.(pt);
      }
    });

    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.floor(entry.contentRect.width);
        if (w > 40) chart.applyOptions({ width: w });
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
    };
  }, [clean, mode, height, entryPrice, stopLoss, takeProfit, levels, d, themeRev, onScrub]);

  if (clean.length < 2) {
    return (
      <div
        style={{
          height,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontSize: 12,
          color: 'var(--color-foreground-muted)',
        }}
      >
        No chart bars available
      </div>
    );
  }

  return (
    <div style={{ position: 'relative', width: '100%' }}>
      {scrub && (
        <div className="t3-chart-hud t3-mono">
          <span>{formatScrubTime(scrub.time)}</span>
          <span>O {scrub.open.toFixed(d)}</span>
          <span>H {scrub.high.toFixed(d)}</span>
          <span>L {scrub.low.toFixed(d)}</span>
          <span style={{ color: scrub.close >= scrub.open ? 'var(--color-connected)' : 'var(--color-danger-foreground)', fontWeight: 600 }}>
            C {scrub.close.toFixed(d)}
          </span>
        </div>
      )}
      <div
        ref={containerRef}
        style={{
          width: '100%',
          height,
          touchAction: 'pan-y',
        }}
      />
    </div>
  );
}
