/* Jervis Terminal Pro Client: Global <GO> Bar, World Clocks, Pro Multi-Chart Workbench (G/COMP/IMAP),
   BI Research & Economics (BI/BECO/WIRP/WB/INDX/RMS), Quant Lab (BQNT/BQL/GARCH/MAC3/Backtest),
   ASKB Copilot, and PORT Personal Holdings Manager. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const A = () => window.JervisApp;

  const pro = {
    symbol: "EURUSD",
    timeframe: "H1",
    layout: "single", // single | quad | mtf6 | comp
    cstyle: "candles", // candles | ohlc | line
    subpanel: "volume", // volume | rsi | macd | lux_osc | ret
    studies: {
      ema20: true,
      ema50: true,
      ema200: false,
      vwap: false,
      donchian: true,
      bb: false,
      sr: true,
      positions: true,
      lux_smc: false,
      smc_waves: false,
      smc_liq: false,
      bid_ask: true,
      closed_trades: false,
    },
    chartData: null,
    quadSymbols: ["EURUSD", "XAUUSD", "NAS100", "BTCUSDT"],
    quadData: {},
    mtf6Timeframes: ["M1", "M5", "M15", "M30", "H1", "H4"],
    mtf6Data: {},
    compData: null,
    imapData: null,
    biCategory: "ALL",
    biData: null,
    rmsNotes: [],
    bqlLast: null,
    quantLoaded: false,
    btLast: null,
    askbMeta: null,
    drawTool: "cursor", // cursor | HLINE | TRENDLINE | FIB | MEASURE
    drawPending: null, // { price, idx }
    annotations: [],
    templates: {},
    gipLive: true,
    gipTimer: null,
    countdownTimer: null,
    barCount: 240,
    historyLoading: false,
    hasMoreHistory: true,
    mapsData: null,
    mapsBasemap: "hybrid", // hybrid | satellite | vector
    mapsLayer: "maritime", // maritime | policy | yield10y | fx | equity | real | gdp
    mapsRegion: "ALL",
    mapsSelectedIso: "KE",
    mapsCustomVb: null, // { x, y, w, h } when user wheel-zooms / drag-pans vector map
    satView: { lon: 20.0, lat: 18.0, zoom: 2.2 }, // WebMercator satellite camera
    mapFilter: { tankers: true, containers: true, terminals: true },
    goHistory: [],
    goHistIdx: -1,
    goAcItems: [],
    goAcIdx: -1,
  };

  // ==================== WORLD CLOCKS & WAREHOUSE STRIP ====================
  async function refreshClocksAndWarehouse() {
    try {
      const [cRes, wRes] = await Promise.all([
        A().api("/api/terminal/clocks"),
        A().api("/api/terminal/warehouse"),
      ]);
      const clocks = cRes.clocks || [];
      const el = $("world-clocks-items");
      if (el) {
        el.innerHTML = clocks
          .map(
            (c) => `<span class="clock-item" title="${A().esc(c.city)} — ${A().esc(c.desc)}">
              <span class="dot ${c.is_open ? "green" : "amber"}"></span>
              <span class="clock-code">${A().esc(c.code)}</span>
              <span>${A().esc(c.local_time)}</span>
              <span class="muted">${c.is_open ? "OPEN" : "CLSD"}</span>
            </span>`
          )
          .join("");
      }
      const st = wRes.status || {};
      const meta = $("warehouse-strip-meta");
      if (meta) {
        meta.textContent = `WAREHOUSE: ${(st.engine || "parquet").toUpperCase()} · ${st.dataset_files ?? 0} files · ${st.total_bars ?? 0} bars (${st.disk_kb ?? 0} KB)`;
      }
    } catch (_) {}
  }

  // ==================== PRO CANDLESTICK / OHLC / STUDY SVG ENGINE v2 ====================
  const TF_SECONDS = { M1: 60, M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400, W1: 604800 };

  function _sliceStudyArr(arr, start, end, fullLen) {
    if (!Array.isArray(arr) || arr.length !== fullLen) return arr;
    return arr.slice(start, end);
  }

  function _formatBarCountdown(tf, lastBarTs) {
    const sec = TF_SECONDS[String(tf || "H1").toUpperCase()] || 3600;
    const nowSec = Math.floor(Date.now() / 1000);
    const barStart = Number(lastBarTs) > 1e8 ? Math.floor(Number(lastBarTs)) : Math.floor(nowSec / sec) * sec;
    let rem = (barStart + sec) - nowSec;
    if (rem < 0) rem = sec - (nowSec % sec);
    rem = Math.max(0, Math.min(sec, rem));
    const h = Math.floor(rem / 3600);
    const m = Math.floor((rem % 3600) / 60);
    const s = rem % 60;
    const p2 = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${p2(h)}:${p2(m)}:${p2(s)}` : `${p2(m)}:${p2(s)}`;
  }

  function _recomputeStudiesClient(bars, digits = 2) {
    const n = bars.length;
    if (n < 2) return {};
    const closes = bars.map((b) => Number(b.close));
    const highs = bars.map((b) => Number(b.high));
    const lows = bars.map((b) => Number(b.low));
    const emaCalc = (vals, p) => {
      const k = 2 / (p + 1);
      const out = [vals[0]];
      for (let i = 1; i < vals.length; i++) out.push(vals[i] * k + out[i - 1] * (1 - k));
      return out;
    };
    const ema20 = emaCalc(closes, 20);
    const ema50 = emaCalc(closes, 50);
    const ema200 = emaCalc(closes, Math.min(200, Math.max(20, n)));
    const ema12 = emaCalc(closes, 12);
    const ema26 = emaCalc(closes, 26);
    const macd_line = closes.map((_, i) => Number((ema12[i] - ema26[i]).toFixed(Math.max(4, digits))));
    const macd_signal = emaCalc(macd_line, 9).map((v) => Number(v.toFixed(Math.max(4, digits))));
    const macd_hist = macd_line.map((v, i) => Number((v - macd_signal[i]).toFixed(Math.max(4, digits))));
    const donchian_high = [];
    const donchian_low = [];
    const bb_upper = [];
    const bb_lower = [];
    const ret_pct_hist = [0];
    const rsi14 = new Array(n).fill(50);
    const vwap = [];
    const vwap_upper = [];
    const vwap_lower = [];
    let cumPv = 0, cumV = 0, cumP2v = 0, lastDay = -1;
    for (let i = 0; i < n; i++) {
      const w0 = Math.max(0, i - 19);
      let hi = -Infinity, lo = Infinity, sum = 0;
      for (let j = w0; j <= i; j++) {
        if (highs[j] > hi) hi = highs[j];
        if (lows[j] < lo) lo = lows[j];
        sum += closes[j];
      }
      const len = i - w0 + 1;
      const mean = sum / len;
      let vSum = 0;
      for (let j = w0; j <= i; j++) vSum += (closes[j] - mean) ** 2;
      const sd = Math.sqrt(vSum / len);
      donchian_high.push(hi);
      donchian_low.push(lo);
      bb_upper.push(mean + 2 * sd);
      bb_lower.push(mean - 2 * sd);
      if (i > 0) ret_pct_hist.push(closes[i - 1] > 0 ? Number((((closes[i] - closes[i - 1]) / closes[i - 1]) * 100).toFixed(3)) : 0);
      const tp = (highs[i] + lows[i] + closes[i]) / 3;
      const vol = Math.max(1, Number(bars[i].volume || 1));
      const dk = Number(bars[i].ts || 0) > 1e8 ? Math.floor(Number(bars[i].ts) / 86400) : Math.floor(i / 24);
      if (dk !== lastDay && n >= 30) { cumPv = 0; cumV = 0; cumP2v = 0; lastDay = dk; }
      cumPv += tp * vol; cumV += vol; cumP2v += tp * tp * vol;
      const vw = cumPv / Math.max(1e-9, cumV);
      const sdVw = Math.sqrt(Math.max(0, cumP2v / Math.max(1e-9, cumV) - vw * vw));
      vwap.push(vw); vwap_upper.push(vw + 1.5 * sdVw); vwap_lower.push(vw - 1.5 * sdVw);
    }
    if (n > 14) {
      let ag = 0, al = 0;
      for (let i = 1; i <= 14; i++) {
        const d = closes[i] - closes[i - 1];
        if (d > 0) ag += d; else al += -d;
      }
      ag /= 14; al /= 14;
      for (let i = 14; i < n; i++) {
        if (i > 14) {
          const d = closes[i] - closes[i - 1];
          ag = (ag * 13 + (d > 0 ? d : 0)) / 14;
          al = (al * 13 + (d < 0 ? -d : 0)) / 14;
        }
        rsi14[i] = al <= 1e-12 ? 100 : Number((100 - 100 / (1 + ag / al)).toFixed(1));
      }
    }
    const luxRaw = [];
    const flowRaw = [];
    for (let i = 0; i < n; i++) {
      const w0 = Math.max(0, i - 13);
      let hi = -Infinity, lo = Infinity;
      for (let j = w0; j <= i; j++) { if (highs[j] > hi) hi = highs[j]; if (lows[j] < lo) lo = lows[j]; }
      const stoch = hi - lo <= 1e-12 ? 50 : ((closes[i] - lo) / (hi - lo)) * 100;
      luxRaw.push(0.55 * rsi14[i] + 0.45 * stoch);
      const rng = Math.max(1e-9, highs[i] - lows[i]);
      const clv = ((closes[i] - lows[i]) - (highs[i] - closes[i])) / rng;
      flowRaw.push(50 + clv * 40);
    }
    const lux_hyperwave = emaCalc(luxRaw, 5).map((v) => Number(v.toFixed(1)));
    const lux_signal = emaCalc(lux_hyperwave, 8).map((v) => Number(v.toFixed(1)));
    const lux_flow = emaCalc(flowRaw, 9).map((v) => Number(v.toFixed(1)));

    // Strictly causal LuxAlgo SMC BOS/CHoCH + Order Blocks + FVGs
    const smc_breaks = [];
    const smc_obs = [];
    const smc_fvgs = [];
    if (n >= 20) {
      const piv = 4;
      let lastSh = null, lastSl = null, trendDir = 0;
      for (let i = piv * 2; i < n; i++) {
        const ci = i - piv;
        let okH = true, okL = true;
        for (let j = ci - piv; j <= ci + piv; j++) {
          if (highs[j] > highs[ci]) okH = false;
          if (lows[j] < lows[ci]) okL = false;
        }
        if (okH) lastSh = { idx: ci, price: highs[ci] };
        if (okL) lastSl = { idx: ci, price: lows[ci] };
        if (lastSh && closes[i] > lastSh.price && closes[i - 1] <= lastSh.price) {
          smc_breaks.push({ kind: trendDir === -1 ? "CHoCH" : "BOS", dir: "BULL", from_idx: lastSh.idx, to_idx: i, price: lastSh.price });
          trendDir = 1;
          for (let k = i - 1; k >= Math.max(lastSh.idx, i - 9); k--) {
            if (Number(bars[k].close) < Number(bars[k].open)) { smc_obs.push({ dir: "BULL", idx: k, high: highs[k], low: lows[k] }); break; }
          }
          lastSh = null;
        } else if (lastSl && closes[i] < lastSl.price && closes[i - 1] >= lastSl.price) {
          smc_breaks.push({ kind: trendDir === 1 ? "CHoCH" : "BOS", dir: "BEAR", from_idx: lastSl.idx, to_idx: i, price: lastSl.price });
          trendDir = -1;
          for (let k = i - 1; k >= Math.max(lastSl.idx, i - 9); k--) {
            if (Number(bars[k].close) > Number(bars[k].open)) { smc_obs.push({ dir: "BEAR", idx: k, high: highs[k], low: lows[k] }); break; }
          }
          lastSl = null;
        }
      }
      for (let i = Math.max(2, n - 120); i < n; i++) {
        if (lows[i] > highs[i - 2]) {
          let mit = false;
          for (let m = i + 1; m < n; m++) if (lows[m] <= highs[i - 2]) { mit = true; break; }
          if (!mit) smc_fvgs.push({ dir: "BULL", idx: i - 1, high: lows[i], low: highs[i - 2] });
        } else if (highs[i] < lows[i - 2]) {
          let mit = false;
          for (let m = i + 1; m < n; m++) if (highs[m] >= lows[i - 2]) { mit = true; break; }
          if (!mit) smc_fvgs.push({ dir: "BEAR", idx: i - 1, high: lows[i - 2], low: highs[i] });
        }
      }
    }
    const split = Math.max(1, Math.floor(n / 2));
    return {
      ema20, ema50, ema200, vwap, vwap_upper, vwap_lower,
      donchian_high, donchian_low, bb_upper, bb_lower,
      rsi14, macd_line, macd_signal, macd_hist, ret_pct_hist,
      lux_hyperwave, lux_signal, lux_flow,
      smc_breaks: smc_breaks.slice(-18),
      smc_obs: smc_obs.slice(-8),
      smc_fvgs: smc_fvgs.slice(-10),
      levels: {
        weekly_open: Number(bars[Math.max(0, n - Math.min(24, n))].open),
        pwh: Math.max(...highs.slice(0, split)),
        pwl: Math.min(...lows.slice(0, split)),
      },
    };
  }

  async function loadOlderProHistory() {
    if (pro.historyLoading || !pro.hasMoreHistory || !pro.chartData?.bars?.length || pro.layout !== "single") return;
    const oldestTs = Number(pro.chartData.bars[0].ts || 0);
    if (!oldestTs || oldestTs <= 1e8) return;
    pro.historyLoading = true;
    const svg = $("pro-chart-svg");
    drawCandlePanel(svg, $("pro-chart-hud"), pro.chartData);
    try {
      const res = await A().api(
        `/api/terminal/chart/${encodeURIComponent(pro.symbol)}?timeframe=${encodeURIComponent(pro.timeframe)}&count=300&before_ts=${encodeURIComponent(oldestTs)}&include_studies=false`
      );
      const older = (res.bars || []).filter((b) => Number(b.ts) < oldestTs);
      if (!older.length) {
        pro.hasMoreHistory = false;
      } else {
        const merged = [...older, ...pro.chartData.bars];
        const digs = Number(pro.chartData.quote?.digits ?? 2);
        pro.chartData.bars = merged;
        pro.chartData.studies = _recomputeStudiesClient(merged, digs);
        pro.hasMoreHistory = Boolean(res.has_more);
        window.JervisChartFX?.shiftViewport?.(svg, older.length, merged.length);
      }
    } catch (_) {
      pro.hasMoreHistory = false;
    } finally {
      pro.historyLoading = false;
      if (pro.chartData) {
        drawCandlePanel(svg, $("pro-chart-hud"), pro.chartData);
        drawSubPanel($("pro-sub-svg"), pro.chartData);
      }
    }
  }

  function renderLivePositionBar(positions, quote) {
    const bar = $("pro-live-pos-bar");
    if (!bar) return;
    if (!positions || !positions.length) {
      bar.classList.add("hidden");
      bar.innerHTML = "";
      return;
    }
    const digs = Number(quote?.digits ?? 2);
    const livePx = Number(quote?.price || 0);
    bar.classList.remove("hidden");
    bar.innerHTML = positions
      .map((p) => {
        const isBuy = String(p.direction || "").toUpperCase() === "BUY";
        const entry = Number(p.entry_price || 0);
        const cur = Number(p.current_price || livePx || entry);
        const sl = Number(p.stop_loss || 0);
        const tp = Number(p.take_profit || 0);
        const pnl = Number(p.unrealized_pnl || 0);
        const initR = sl > 0 && entry > 0 ? Math.abs(entry - sl) : 0;
        const rMult = initR > 0 ? ((isBuy ? cur - entry : entry - cur) / initR) : 0;
        const lockedProfit = sl > 0 && ((isBuy && sl >= entry) || (!isBuy && sl <= entry));
        const pctTp = tp > 0 && Math.abs(tp - entry) > 1e-9
          ? Math.max(0, Math.min(100, (((isBuy ? cur - entry : entry - cur) / Math.abs(tp - entry)) * 100)))
          : null;
        const rawOpen = p.open_time || p.opened_at;
        const openTs = rawOpen ? Date.parse(rawOpen) : 0;
        const holdMin = openTs ? Math.max(0, Math.floor((Date.now() - openTs) / 60000)) : 0;
        const holdStr = holdMin >= 60 ? `${Math.floor(holdMin / 60)}h ${holdMin % 60}m` : `${holdMin}m`;
        return `<div class="live-pos-item">
          <span class="pill ${isBuy ? "green" : "red"}" style="font-weight:800">${A().esc(p.direction)} ${Number(p.quantity || 0).toFixed(2)}</span>
          <strong class="mono">${A().esc(p.canonical_symbol || pro.symbol)}</strong>
          <span class="mono muted">@ ${entry.toFixed(digs)} → <strong>${cur.toFixed(digs)}</strong></span>
          <span class="mono ${pnl >= 0 ? "pos" : "neg"}" style="font-weight:800;font-size:12px">${pnl >= 0 ? "+" : ""}$${pnl.toFixed(2)} (${rMult >= 0 ? "+" : ""}${rMult.toFixed(2)}R)</span>
          ${lockedProfit ? `<span class="pill amber">🔒 BE/RATCHET LOCKED</span>` : sl > 0 ? `<span class="mono muted">SL ${sl.toFixed(digs)}</span>` : `<span class="pill red">NO SL</span>`}
          ${tp > 0 ? `<span class="mono pos">TP ${tp.toFixed(digs)}${pctTp != null ? ` (${pctTp.toFixed(0)}%)` : ""}</span>` : ""}
          <span class="mono muted">⏱ ${holdStr} · ${A().esc(p.bot_id || "mt5")}</span>
          <span class="live-pos-acts">
            <button type="button" class="btn-secondary btn-pos-act" data-pid="${A().esc(p.position_id)}" data-pct="50" style="padding:2px 7px;font-size:10px">Close 50%</button>
            <button type="button" class="btn-danger btn-pos-act" data-pid="${A().esc(p.position_id)}" data-pct="100" style="padding:2px 7px;font-size:10px">Close</button>
          </span>
        </div>`;
      })
      .join("");
    bar.querySelectorAll(".btn-pos-act").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const pid = btn.getAttribute("data-pid");
        const pct = Number(btn.getAttribute("data-pct") || 100);
        try {
          await A().api(`/api/positions/${encodeURIComponent(pid)}/close`, {
            method: "POST",
            body: JSON.stringify({ percent: pct, reason: "Pro Chart Live HUD close" }),
          });
          A().toast(`Closed ${pct}% of #${pid}`);
          loadProChart(pro.symbol, pro.timeframe);
        } catch (err) {
          A().toast(`Close error: ${err.message}`);
        }
      })
    );
  }

  function _zoomProViewport(factor) {
    const svg = $("pro-chart-svg");
    const FX = window.JervisChartFX;
    if (!svg || !FX || !pro.chartData?.bars?.length) return false;
    const fullLen = pro.chartData.bars.length;
    const dataKey = `pro:${pro.chartData.symbol || pro.symbol}:${pro.chartData.timeframe || pro.timeframe}`;
    if (factor === "reset") {
      FX.resetViewport(svg);
      const vp = FX.getViewport(svg, dataKey, fullLen, Math.min(110, fullLen));
      drawCandlePanel(svg, $("pro-chart-hud"), pro.chartData);
      drawSubPanel($("pro-sub-svg"), pro.chartData, vp);
      A().toast("Chart zoom, pan & Y-scale reset");
      return true;
    }
    const vp = FX.getViewport(svg, dataKey, fullLen, Math.min(110, fullLen));
    const curSpan = vp.end - vp.start;
    const nextSpan = Math.max(14, Math.min(fullLen, Math.round(curSpan * factor)));
    const ns = Math.max(0, vp.end - nextSpan);
    vp.start = ns;
    vp.end = Math.min(fullLen, ns + nextSpan);
    if (vp.start <= 18) loadOlderProHistory();
    drawCandlePanel(svg, $("pro-chart-hud"), pro.chartData);
    drawSubPanel($("pro-sub-svg"), pro.chartData, vp);
    return true;
  }

  function drawCandlePanel(svgEl, hudEl, pack, opts = {}) {
    if (!svgEl || !pack) return;
    const fullBars = pack.bars || [];
    const q = pack.quote || {};
    const fullStudies = pack.studies || {};
    const positions = pack.open_positions || [];
    const closedTrades = pack.recent_closed_trades || [];
    const compact = Boolean(opts.compact);
    const style = opts.cstyle || pro.cstyle;
    const activeStudies = opts.studies || pro.studies;

    if (!compact && svgEl.id === "pro-chart-svg") {
      renderLivePositionBar(positions, q);
    }

    const w = Math.max(280, svgEl.parentElement?.clientWidth || (compact ? 420 : 860));
    const h = compact ? 206 : 390;
    const pad = { l: 56, r: 72, t: 16, b: 24 };
    svgEl.setAttribute("viewBox", `0 0 ${w} ${h}`);

    if (fullBars.length < 2) {
      svgEl.innerHTML = `<text x="${w / 2}" y="${h / 2}" text-anchor="middle" fill="var(--muted)" font-size="11">Loading OHLCV bars…</text>`;
      return;
    }

    const FX = window.JervisChartFX;
    const symLbl = pack.symbol || q.symbol || pro.symbol;
    const tfLbl = pack.timeframe || pro.timeframe;
    const dataKey = `pro:${symLbl}:${tfLbl}`;
    const defaultVis = compact ? Math.min(60, fullBars.length) : Math.min(110, fullBars.length);
    const vp = FX && fullBars.length >= 16 ? FX.getViewport(svgEl, dataKey, fullBars.length, defaultVis) : { start: 0, end: fullBars.length, rightPad: 0, yScale: 1.0 };
    const bars = fullBars.slice(vp.start, vp.end);
    const rightPad = compact ? 2 : Math.max(3, Math.round(vp.rightPad || 0) + 3);
    const effLen = bars.length + rightPad;

    const studies = {
      ...fullStudies,
      ema20: _sliceStudyArr(fullStudies.ema20, vp.start, vp.end, fullBars.length),
      ema50: _sliceStudyArr(fullStudies.ema50, vp.start, vp.end, fullBars.length),
      ema200: _sliceStudyArr(fullStudies.ema200, vp.start, vp.end, fullBars.length),
      vwap: _sliceStudyArr(fullStudies.vwap, vp.start, vp.end, fullBars.length),
      vwap_upper: _sliceStudyArr(fullStudies.vwap_upper, vp.start, vp.end, fullBars.length),
      vwap_lower: _sliceStudyArr(fullStudies.vwap_lower, vp.start, vp.end, fullBars.length),
      bb_upper: _sliceStudyArr(fullStudies.bb_upper, vp.start, vp.end, fullBars.length),
      bb_lower: _sliceStudyArr(fullStudies.bb_lower, vp.start, vp.end, fullBars.length),
      donchian_high: _sliceStudyArr(fullStudies.donchian_high, vp.start, vp.end, fullBars.length),
      donchian_low: _sliceStudyArr(fullStudies.donchian_low, vp.start, vp.end, fullBars.length),
      rsi14: _sliceStudyArr(fullStudies.rsi14, vp.start, vp.end, fullBars.length),
    };
    if (!compact && $("pro-chart-meta")) {
      $("pro-chart-meta").textContent = `${symLbl} · ${tfLbl} · ${bars.length}/${fullBars.length}b${pro.hasMoreHistory ? " (scroll ◂ for older)" : " (full history)"}`;
    }

    const digs = Number(q.digits != null ? q.digits : 2);
    const lows = bars.map((b) => Number(b.low));
    const highs = bars.map((b) => Number(b.high));
    let minV = Math.min(...lows);
    let maxV = Math.max(...highs);
    if (activeStudies.bb && studies.bb_lower?.length) {
      minV = Math.min(minV, ...studies.bb_lower);
      maxV = Math.max(maxV, ...studies.bb_upper);
    }
    if (activeStudies.positions && positions.length) {
      positions.forEach((p) => {
        if (p.entry_price > 0) { minV = Math.min(minV, p.entry_price); maxV = Math.max(maxV, p.entry_price); }
        if (p.stop_loss > 0) { minV = Math.min(minV, p.stop_loss); maxV = Math.max(maxV, p.stop_loss); }
        if (p.take_profit > 0) { minV = Math.min(minV, p.take_profit); maxV = Math.max(maxV, p.take_profit); }
      });
    }
    const midV = (minV + maxV) * 0.5;
    const baseSpan = Math.max(1e-8, maxV - minV) * 1.08;
    const scaledSpan = baseSpan * (vp.yScale || 1.0);
    minV = midV - scaledSpan * 0.5;
    maxV = midV + scaledSpan * 0.5;

    const iw = w - pad.l - pad.r;
    const ih = h - pad.t - pad.b;
    const xAt = (i) => pad.l + ((i + 0.5) / effLen) * iw;
    const yAt = (v) => pad.t + ((maxV - v) / (maxV - minV)) * ih;

    let body = "";

    // Quantower / TradingView Symbol Watermark behind candles
    body += `<text x="${(pad.l + iw * 0.5).toFixed(1)}" y="${(pad.t + ih * 0.52).toFixed(1)}" text-anchor="middle" fill="rgba(148,163,184,0.065)" font-size="${compact ? 26 : 54}" font-weight="800" font-family="var(--font-mono)" letter-spacing="3" pointer-events="none">${A().esc(symLbl)} · ${A().esc(tfLbl)}</text>`;

    // Horizontal price grid + right axis rail
    const steps = compact ? 3 : 6;
    for (let g = 0; g <= steps; g++) {
      const gv = minV + ((maxV - minV) * g) / steps;
      const gy = yAt(gv);
      body += `<line x1="${pad.l}" y1="${gy.toFixed(1)}" x2="${w - pad.r}" y2="${gy.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="2,3" />`;
      body += `<text x="${w - pad.r + 5}" y="${(gy + 3).toFixed(1)}" fill="var(--muted)" font-size="9.2" font-family="var(--font-mono)">${gv.toFixed(digs)}</text>`;
    }
    body += `<line x1="${w - pad.r}" y1="${pad.t}" x2="${w - pad.r}" y2="${h - pad.b}" stroke="var(--border)" stroke-width="0.9" />`;

    // Vertical grid & date ticks
    const tickCount = compact ? 3 : 7;
    for (let t = 0; t <= tickCount; t++) {
      const idx = Math.min(bars.length - 1, Math.round((t / tickCount) * (bars.length - 1)));
      const tx = xAt(idx);
      body += `<line x1="${tx.toFixed(1)}" y1="${pad.t}" x2="${tx.toFixed(1)}" y2="${h - pad.b}" stroke="var(--chart-grid)" />`;
      const ts = Number(bars[idx].ts || 0);
      const lbl = ts > 1e8
        ? (compact ? new Date(ts * 1000).toISOString().slice(5, 10) : new Date(ts * 1000).toISOString().slice(5, 16).replace("T", " "))
        : `#${vp.start + idx + 1}`;
      body += `<text x="${tx.toFixed(1)}" y="${h - 6}" text-anchor="middle" fill="var(--muted)" font-size="8.8" font-family="var(--font-mono)">${lbl}</text>`;
    }

    // LuxAlgo Smart Money Concepts: Shaded Order Blocks & Unmitigated Fair Value Gaps (behind candles!)
    if (activeStudies.lux_smc) {
      (fullStudies.smc_obs || []).forEach((ob) => {
        const li = Number(ob.idx) - vp.start;
        if (li >= bars.length) return;
        const x0 = Math.max(pad.l, xAt(Math.max(0, li)));
        const yHi = yAt(Math.min(maxV, Number(ob.high)));
        const yLo = yAt(Math.max(minV, Number(ob.low)));
        const rh = Math.max(3, yLo - yHi);
        const isBull = ob.dir === "BULL";
        body += `<rect x="${x0.toFixed(1)}" y="${yHi.toFixed(1)}" width="${Math.max(4, w - pad.r - x0).toFixed(1)}" height="${rh.toFixed(1)}" fill="${isBull ? "rgba(0,210,106,0.13)" : "rgba(255,59,48,0.13)"}" stroke="${isBull ? "rgba(0,210,106,0.55)" : "rgba(255,59,48,0.55)"}" stroke-width="0.8" />`;
        body += `<text x="${(x0 + 4).toFixed(1)}" y="${(yHi + 9).toFixed(1)}" fill="${isBull ? "#4ade80" : "#f87171"}" font-size="8" font-weight="700" font-family="var(--font-mono)">${isBull ? "BULL OB" : "BEAR OB"}</text>`;
      });
      (fullStudies.smc_fvgs || []).forEach((fg) => {
        const li = Number(fg.idx) - vp.start;
        if (li >= bars.length) return;
        const x0 = Math.max(pad.l, xAt(Math.max(0, li)));
        const yHi = yAt(Math.min(maxV, Number(fg.high)));
        const yLo = yAt(Math.max(minV, Number(fg.low)));
        const rh = Math.max(2.5, yLo - yHi);
        const isBull = fg.dir === "BULL";
        body += `<rect x="${x0.toFixed(1)}" y="${yHi.toFixed(1)}" width="${Math.max(4, w - pad.r - x0).toFixed(1)}" height="${rh.toFixed(1)}" fill="${isBull ? "rgba(56,189,248,0.12)" : "rgba(232,121,249,0.12)"}" stroke="${isBull ? "rgba(56,189,248,0.45)" : "rgba(232,121,249,0.45)"}" stroke-dasharray="2,2" stroke-width="0.7" />`;
        body += `<text x="${(w - pad.r - 36).toFixed(1)}" y="${(yHi + 8.5).toFixed(1)}" fill="${isBull ? "#38bdf8" : "#e879f9"}" font-size="7.5" font-family="var(--font-mono)">FVG</text>`;
      });
    }

    // TradingView-Style Shaded Live MT5 Position Profit (Green) & Risk (Red) Zones (behind candles!)
    if (activeStudies.positions && positions.length) {
      positions.forEach((p) => {
        const ep = Number(p.entry_price || 0);
        const sl = Number(p.stop_loss || 0);
        const tp = Number(p.take_profit || 0);
        if (!ep) return;
        let startX = pad.l;
        const rawOpen = p.open_time || p.opened_at;
        if (rawOpen) {
          const openSec = Date.parse(rawOpen) / 1000;
          const idxMatch = bars.findIndex((b) => Number(b.ts || 0) >= openSec);
          if (idxMatch >= 0) startX = xAt(idxMatch);
        }
        const zW = Math.max(12, w - pad.r - startX);
        const yE = Math.max(pad.t, Math.min(h - pad.b, yAt(ep)));
        if (tp > 0) {
          const yT = Math.max(pad.t, Math.min(h - pad.b, yAt(tp)));
          body += `<rect x="${startX.toFixed(1)}" y="${Math.min(yE, yT).toFixed(1)}" width="${zW.toFixed(1)}" height="${Math.max(2, Math.abs(yT - yE)).toFixed(1)}" fill="rgba(0,210,106,0.085)" />`;
        }
        if (sl > 0) {
          const isBuy = String(p.direction || "").toUpperCase() === "BUY";
          const locked = (isBuy && sl >= ep) || (!isBuy && sl <= ep);
          const yS = Math.max(pad.t, Math.min(h - pad.b, yAt(sl)));
          body += `<rect x="${startX.toFixed(1)}" y="${Math.min(yE, yS).toFixed(1)}" width="${zW.toFixed(1)}" height="${Math.max(2, Math.abs(yS - yE)).toFixed(1)}" fill="${locked ? "rgba(255,153,0,0.08)" : "rgba(255,59,48,0.085)"}" />`;
        }
      });
    }

    // Bollinger / Donchian / VWAP channels
    const poly = (arr, col, width = 1.1, dash = "") => {
      if (!arr || arr.length !== bars.length) return "";
      const pts = arr.map((v, i) => `${xAt(i).toFixed(1)},${yAt(Number(v)).toFixed(1)}`).join(" ");
      return `<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="${width}" ${dash ? `stroke-dasharray="${dash}"` : ""} />`;
    };
    if (activeStudies.donchian) {
      body += poly(studies.donchian_high, "#38bdf8", 1.0, "3,2");
      body += poly(studies.donchian_low, "#38bdf8", 1.0, "3,2");
    }
    if (activeStudies.bb) {
      body += poly(studies.bb_upper, "#a78bfa", 1.0, "2,2");
      body += poly(studies.bb_lower, "#a78bfa", 1.0, "2,2");
    }
    if (activeStudies.vwap) {
      body += poly(studies.vwap, "#facc15", 1.55);
      body += poly(studies.vwap_upper, "rgba(250,204,21,0.45)", 0.9, "3,3");
      body += poly(studies.vwap_lower, "rgba(250,204,21,0.45)", 0.9, "3,3");
    }

    // S/R levels: Weekly Open, PWH, PWL with vertical anti-collision label stacking
    const usedLabelYs = [];
    const safeLabelY = (rawY) => {
      let y = Math.max(pad.t + 10, Math.min(h - pad.b - 6, rawY));
      for (let tries = 0; tries < 7; tries++) {
        if (!usedLabelYs.some((uy) => Math.abs(uy - y) < 14)) break;
        y += 14;
        if (y > h - pad.b - 6) y = Math.max(pad.t + 10, rawY - 14 * (tries + 1));
      }
      usedLabelYs.push(y);
      return y;
    };

    if (activeStudies.sr && studies.levels) {
      const drawLvl = (val, label, col) => {
        if (val == null || val < minV || val > maxV) return;
        const ly = yAt(val);
        const ty = safeLabelY(ly - 2);
        body += `<line x1="${pad.l}" y1="${ly.toFixed(1)}" x2="${w - pad.r}" y2="${ly.toFixed(1)}" stroke="${col}" stroke-width="0.9" stroke-dasharray="4,3" opacity="0.72" />`;
        body += `<text x="${pad.l + 4}" y="${ty.toFixed(1)}" fill="${col}" font-size="8.6" font-family="var(--font-mono)">${label} ${Number(val).toFixed(digs)}</text>`;
      };
      drawLvl(studies.levels.pwh, "PWH", "#f87171");
      drawLvl(studies.levels.pwl, "PWL", "#4ade80");
      drawLvl(studies.levels.weekly_open, "WO", "#ff9900");
    }

    // Price bars: Candles, OHLC, or Line
    const cw = Math.max(2.0, Math.min(12, (iw / effLen) * 0.66));
    if (style === "line") {
      body += poly(bars.map((b) => b.close), "var(--amber)", 1.8);
    } else if (style === "ohlc") {
      bars.forEach((b, i) => {
        const cx = xAt(i);
        const col = Number(b.close) >= Number(b.open) ? "var(--pos)" : "var(--neg)";
        body += `<line x1="${cx.toFixed(1)}" y1="${yAt(b.high).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${yAt(b.low).toFixed(1)}" stroke="${col}" stroke-width="1.2" />`;
        body += `<line x1="${(cx - cw / 2).toFixed(1)}" y1="${yAt(b.open).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${yAt(b.open).toFixed(1)}" stroke="${col}" stroke-width="1.2" />`;
        body += `<line x1="${cx.toFixed(1)}" y1="${yAt(b.close).toFixed(1)}" x2="${(cx + cw / 2).toFixed(1)}" y2="${yAt(b.close).toFixed(1)}" stroke="${col}" stroke-width="1.2" />`;
      });
    } else {
      bars.forEach((b, i) => {
        const cx = xAt(i);
        const o = Number(b.open), c = Number(b.close), hi = Number(b.high), lo = Number(b.low);
        const isUp = c >= o;
        const col = isUp ? "var(--pos)" : "var(--neg)";
        const top = yAt(Math.max(o, c));
        const bot = yAt(Math.min(o, c));
        const bh = Math.max(1.2, bot - top);
        body += `<line x1="${cx.toFixed(1)}" y1="${yAt(hi).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${yAt(lo).toFixed(1)}" stroke="${col}" stroke-width="1.05" />`;
        body += `<rect x="${(cx - cw / 2).toFixed(1)}" y="${top.toFixed(1)}" width="${cw.toFixed(1)}" height="${bh.toFixed(1)}" fill="${col}" rx="0.5" />`;
      });
    }

    // Moving Averages on top of candles
    if (activeStudies.ema20) body += poly(studies.ema20, "#ff9900", 1.35);
    if (activeStudies.ema50) body += poly(studies.ema50, "#38bdf8", 1.25);
    if (activeStudies.ema200) body += poly(studies.ema200, "#e879f9", 1.35);

    // LuxAlgo BOS / CHoCH Structure Break Lines
    if (activeStudies.lux_smc) {
      (fullStudies.smc_breaks || []).forEach((br) => {
        const i1 = Number(br.from_idx) - vp.start;
        const i2 = Number(br.to_idx) - vp.start;
        if (i2 < 0 || i1 >= bars.length) return;
        const px = Number(br.price);
        if (px < minV || px > maxV) return;
        const x1 = xAt(Math.max(0, i1));
        const x2 = xAt(Math.min(bars.length - 1, i2));
        const y = yAt(px);
        const col = br.dir === "BULL" ? "#00d26a" : "#ff3b30";
        body += `<line x1="${x1.toFixed(1)}" y1="${y.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y.toFixed(1)}" stroke="${col}" stroke-width="1.15" stroke-dasharray="${br.kind === "CHoCH" ? "2,2" : "4,2"}" />`;
        body += `<text x="${((x1 + x2) * 0.5).toFixed(1)}" y="${(br.dir === "BULL" ? y - 3 : y + 10).toFixed(1)}" text-anchor="middle" fill="${col}" font-size="8.2" font-weight="800" font-family="var(--font-mono)">${A().esc(br.kind)}</text>`;
      });
    }

    // Terminal v3 Pro Chart Overlays: Zero-Repaint SMC Waves (2.3x ATR) & Swing Liquidity Pools
    if (activeStudies.smc_waves && fullBars.length > 16) {
      const trs = fullBars.map((b, i) => {
        const hi = Number(b.high), lo = Number(b.low);
        if (i === 0) return hi - lo;
        const pc = Number(fullBars[i - 1].close);
        return Math.max(hi - lo, Math.abs(hi - pc), Math.abs(lo - pc));
      });
      let atr = trs.slice(0, 14).reduce((a, v) => a + v, 0) / 14;
      let dir = 1;
      let band = Number(fullBars[0].close) - 2.3 * atr;
      const bands = [band];
      const dirs = [dir];
      for (let i = 1; i < fullBars.length; i++) {
        atr = (atr * 13 + trs[i]) / 14;
        const c = Number(fullBars[i].close);
        if (dir === 1) {
          band = Math.max(band, c - 2.3 * atr);
          if (c < band) { dir = -1; band = c + 2.3 * atr; }
        } else {
          band = Math.min(band, c + 2.3 * atr);
          if (c > band) { dir = 1; band = c - 2.3 * atr; }
        }
        bands.push(band);
        dirs.push(dir);
      }
      const visBands = bands.slice(vp.start, vp.end);
      const visDirs = dirs.slice(vp.start, vp.end);
      for (let i = 1; i < visBands.length; i++) {
        const px = xAt(i - 1), py = yAt(Math.max(minV, Math.min(maxV, visBands[i - 1])));
        const nx = xAt(i), ny = yAt(Math.max(minV, Math.min(maxV, visBands[i])));
        body += `<line x1="${px.toFixed(1)}" y1="${py.toFixed(1)}" x2="${nx.toFixed(1)}" y2="${ny.toFixed(1)}" stroke="${visDirs[i] === 1 ? "#22c55e" : "#ef4444"}" stroke-width="1.9" opacity="0.92" />`;
      }
    }
    if (activeStudies.smc_liq && fullBars.length > 15) {
      const sw = 5;
      for (let i = sw; i < fullBars.length - sw; i++) {
        const hi = Number(fullBars[i].high), lo = Number(fullBars[i].low);
        let isSh = true, isSl = true;
        for (let j = i - sw; j <= i + sw; j++) {
          if (j !== i && Number(fullBars[j].high) > hi) isSh = false;
          if (j !== i && Number(fullBars[j].low) < lo) isSl = false;
        }
        const localIdx = i - vp.start;
        if (localIdx < 0 || localIdx >= bars.length) continue;
        if (isSh && hi >= minV && hi <= maxV) {
          const swept = fullBars.slice(i + sw).some((b) => Number(b.high) > hi);
          if (!swept) {
            const ly = yAt(hi);
            body += `<line x1="${xAt(localIdx).toFixed(1)}" y1="${ly.toFixed(1)}" x2="${w - pad.r}" y2="${ly.toFixed(1)}" stroke="#f59e0b" stroke-width="1.1" stroke-dasharray="4,3" opacity="0.85" />`;
            body += `<text x="${(xAt(localIdx) + 3).toFixed(1)}" y="${(ly - 2).toFixed(1)}" fill="#f59e0b" font-size="8" font-family="var(--font-mono)">BSL ${hi.toFixed(digs)}</text>`;
          }
        }
        if (isSl && lo >= minV && lo <= maxV) {
          const swept = fullBars.slice(i + sw).some((b) => Number(b.low) < lo);
          if (!swept) {
            const ly = yAt(lo);
            body += `<line x1="${xAt(localIdx).toFixed(1)}" y1="${ly.toFixed(1)}" x2="${w - pad.r}" y2="${ly.toFixed(1)}" stroke="#2dd4bf" stroke-width="1.1" stroke-dasharray="4,3" opacity="0.85" />`;
            body += `<text x="${(xAt(localIdx) + 3).toFixed(1)}" y="${(ly + 9).toFixed(1)}" fill="#2dd4bf" font-size="8" font-family="var(--font-mono)">SSL ${lo.toFixed(digs)}</text>`;
          }
        }
      }
    }

    // Recent Closed Trades Execution Arrows & Dotted P&L Connector (Quantower Style!)
    if (activeStudies.closed_trades && closedTrades.length && bars.length > 2) {
      const tMin = Number(bars[0].ts || 0);
      const tMax = Number(bars[bars.length - 1].ts || 0) + (TF_SECONDS[tfLbl] || 3600);
      closedTrades.forEach((ct) => {
        const rawOt = ct.open_time || ct.opened_at;
        const rawXt = ct.close_time || ct.closed_at;
        const ot = rawOt ? Date.parse(rawOt) / 1000 : 0;
        const xt = rawXt ? Date.parse(rawXt) / 1000 : 0;
        if (xt < tMin || ot > tMax) return;
        const rawOpenIdx = bars.findIndex((b) => Number(b.ts || 0) >= ot);
        const rawCloseIdx = bars.findIndex((b) => Number(b.ts || 0) >= xt);
        const iOpen = rawOpenIdx >= 0 ? rawOpenIdx : 0;
        const iClose = rawCloseIdx >= 0 ? rawCloseIdx : bars.length - 1;
        const ep = Number(ct.entry_price || 0);
        const xp = Number(ct.exit_price || 0);
        if (!ep || !xp || ep < minV || ep > maxV) return;
        const x1 = xAt(iOpen), y1 = yAt(ep);
        const x2 = xAt(iClose), y2 = yAt(Math.max(minV, Math.min(maxV, xp)));
        const pnl = Number(ct.net_pnl ?? ct.pnl ?? 0);
        const pCol = pnl >= 0 ? "#00d26a" : "#ff3b30";
        body += `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="${pCol}" stroke-width="1.2" stroke-dasharray="2,2" opacity="0.85" />`;
        body += `<circle cx="${x1.toFixed(1)}" cy="${y1.toFixed(1)}" r="3.2" fill="#38bdf8" stroke="#000" stroke-width="0.8" />`;
        body += `<circle cx="${x2.toFixed(1)}" cy="${y2.toFixed(1)}" r="3.2" fill="${pCol}" stroke="#000" stroke-width="0.8" />`;
        body += `<text x="${(x2 + 4).toFixed(1)}" y="${(y2 - 3).toFixed(1)}" fill="${pCol}" font-size="8.2" font-weight="700" font-family="var(--font-mono)">${pnl >= 0 ? "+" : ""}$${pnl.toFixed(0)}</text>`;
      });
    }

    // Live Bid / Ask Spread Lines (subtle real-time lines from MT5/Binance tick!)
    if (activeStudies.bid_ask && !compact) {
      const bidPx = Number(q.bid || 0);
      const askPx = Number(q.ask || 0);
      if (bidPx > 0 && askPx > bidPx && bidPx >= minV && askPx <= maxV) {
        const yb = yAt(bidPx), ya = yAt(askPx);
        body += `<line x1="${pad.l}" y1="${ya.toFixed(1)}" x2="${w - pad.r}" y2="${ya.toFixed(1)}" stroke="rgba(255,59,48,0.55)" stroke-width="0.8" stroke-dasharray="2,3" />`;
        body += `<line x1="${pad.l}" y1="${yb.toFixed(1)}" x2="${w - pad.r}" y2="${yb.toFixed(1)}" stroke="rgba(0,210,106,0.55)" stroke-width="0.8" stroke-dasharray="2,3" />`;
      }
    }

    // TradingView + Quantower Grade Live MT5 Open Position Overlay (Entry / SL / TP + Zones + Live $P&L + R + Locked Badge!)
    if (activeStudies.positions && positions.length) {
      positions.forEach((p) => {
        const isBuy = String(p.direction || "").toUpperCase() === "BUY";
        const ep = Number(p.entry_price || 0);
        const cur = Number(p.current_price || q.price || ep);
        const sl = Number(p.stop_loss || 0);
        const tp = Number(p.take_profit || 0);
        const pnl = Number(p.unrealized_pnl || 0);
        const lots = Number(p.quantity || 0);
        const initR = sl > 0 && ep > 0 ? Math.abs(ep - sl) : 0;
        const rMult = initR > 0 ? ((isBuy ? cur - ep : ep - cur) / initR) : 0;
        const lockedProfit = sl > 0 && ((isBuy && sl >= ep) || (!isBuy && sl <= ep));
        const pctTp = tp > 0 && Math.abs(tp - ep) > 1e-9
          ? Math.max(0, Math.min(100, (((isBuy ? cur - ep : ep - cur) / Math.abs(tp - ep)) * 100)))
          : null;
        // Estimate dollar per price unit from live PnL or notional for SL/TP dollar tags
        const dPrice = Math.abs(cur - ep);
        const usdPerUnit = dPrice > 1e-7 && Math.abs(pnl) > 0.01 ? Math.abs(pnl) / dPrice : 0;

        // Entry candle marker arrow
        const rawEntryTime = p.open_time || p.opened_at;
        if (rawEntryTime && ep >= minV && ep <= maxV) {
          const openSec = Date.parse(rawEntryTime) / 1000;
          const idxMatch = bars.findIndex((b) => Number(b.ts || 0) >= openSec);
          if (idxMatch >= 0) {
            const ex = xAt(idxMatch);
            const ey = yAt(ep);
            const aCol = isBuy ? "#00d26a" : "#ff3b30";
            const pts = isBuy
              ? `${ex.toFixed(1)},${(ey - 2).toFixed(1)} ${(ex - 5).toFixed(1)},${(ey + 8).toFixed(1)} ${(ex + 5).toFixed(1)},${(ey + 8).toFixed(1)}`
              : `${ex.toFixed(1)},${(ey + 2).toFixed(1)} ${(ex - 5).toFixed(1)},${(ey - 8).toFixed(1)} ${(ex + 5).toFixed(1)},${(ey - 8).toFixed(1)}`;
            body += `<polygon points="${pts}" fill="${aCol}" stroke="#000" stroke-width="0.9" />`;
          }
        }

        const drawRichPosLine = (val, labelTxt, bgCol, textCol, dash = "5,3") => {
          if (!val || val < minV || val > maxV) return;
          const py = yAt(val);
          const by = safeLabelY(py) - 9;
          const pillW = Math.min(iw - 14, Math.max(122, labelTxt.length * 5.6 + 16));
          body += `<line x1="${pad.l}" y1="${py.toFixed(1)}" x2="${w - pad.r}" y2="${py.toFixed(1)}" stroke="${bgCol}" stroke-width="1.35" stroke-dasharray="${dash}" />`;
          body += `<rect x="${pad.l + 4}" y="${by.toFixed(1)}" width="${pillW.toFixed(1)}" height="15" rx="2.5" fill="${bgCol}" stroke="#05080e" stroke-width="0.8" />`;
          body += `<text x="${pad.l + 10}" y="${(by + 10.6).toFixed(1)}" fill="${textCol}" font-size="8.8" font-weight="800" font-family="var(--font-mono)">${A().esc(labelTxt)}</text>`;
          // Right-axis price tag
          body += `<rect x="${w - pad.r + 1}" y="${(py - 7.5).toFixed(1)}" width="${pad.r - 3}" height="15" rx="2" fill="${bgCol}" />`;
          body += `<text x="${w - pad.r + 4}" y="${(py + 3).toFixed(1)}" fill="${textCol}" font-size="8.8" font-weight="800" font-family="var(--font-mono)">${Number(val).toFixed(digs)}</text>`;
        };

        const entryLbl = `${p.direction} ${lots.toFixed(2)} @ ${ep.toFixed(digs)} | ${pnl >= 0 ? "+" : ""}$${pnl.toFixed(2)} (${rMult >= 0 ? "+" : ""}${rMult.toFixed(2)}R)`;
        drawRichPosLine(ep, entryLbl, pnl >= 0 ? "#00d26a" : "#ff9900", "#05070b", "6,3");

        if (sl > 0) {
          const slUsd = usdPerUnit > 0 ? Math.abs(ep - sl) * usdPerUnit : 0;
          const slLbl = lockedProfit
            ? `🔒 LOCKED SL ${sl.toFixed(digs)}${slUsd > 0 ? ` (+$${slUsd.toFixed(0)})` : ""}`
            : `SL ${sl.toFixed(digs)}${slUsd > 0 ? ` (-$${slUsd.toFixed(0)} / -1R)` : ""}`;
          drawRichPosLine(sl, slLbl, lockedProfit ? "#38bdf8" : "#ff3b30", lockedProfit ? "#05070b" : "#fff", "4,3");
        }
        if (tp > 0) {
          const tpUsd = usdPerUnit > 0 ? Math.abs(tp - ep) * usdPerUnit : 0;
          const tpR = initR > 0 ? Math.abs(tp - ep) / initR : 0;
          const tpLbl = `TP ${tp.toFixed(digs)}${tpUsd > 0 ? ` (+$${tpUsd.toFixed(0)}` : ""}${tpR > 0 ? ` / +${tpR.toFixed(1)}R${tpUsd > 0 ? ")" : ""}` : tpUsd > 0 ? ")" : ""}${pctTp != null ? ` · ${pctTp.toFixed(0)}%` : ""}`;
          drawRichPosLine(tp, tpLbl, "#00d26a", "#05070b", "4,3");
        }
      });
    }

    // Last price callout tag + Live Bar-Close Countdown Timer on right axis (TradingView / Quantower style!)
    const lastBar = bars[bars.length - 1];
    const lastC = Number(lastBar.close);
    const ly = Math.max(pad.t + 8, Math.min(h - pad.b - 18, yAt(lastC)));
    const tagCol = lastC >= Number(lastBar.open) ? "var(--pos)" : "var(--neg)";
    const cdStr = _formatBarCountdown(tfLbl, lastBar.ts);
    body += `<line x1="${pad.l}" y1="${ly.toFixed(1)}" x2="${w - pad.r}" y2="${ly.toFixed(1)}" stroke="${tagCol}" stroke-width="0.95" stroke-dasharray="2,2" />`;
    body += `<rect x="${w - pad.r + 1}" y="${(ly - 8).toFixed(1)}" width="${pad.r - 3}" height="${compact ? 16 : 27}" rx="2" fill="${tagCol}" />`;
    body += `<text x="${w - pad.r + 4}" y="${(ly + 3).toFixed(1)}" fill="#000" font-size="9.2" font-weight="800" font-family="var(--font-mono)">${lastC.toFixed(digs)}</text>`;
    if (!compact) {
      body += `<text class="jtv-bar-countdown" x="${w - pad.r + 4}" y="${(ly + 14.5).toFixed(1)}" fill="#05070b" font-size="8.2" font-weight="700" font-family="var(--font-mono)">${cdStr}</text>`;
    }

    // Stage 4: User Chart Annotations (HLINE, TRENDLINE, FIB, MEASURE)
    if (!compact && pro.annotations.length) {
      pro.annotations.forEach((ann) => {
        const col = ann.color || "#ff9900";
        const p1 = Number(ann.p1_price);
        const y1 = yAt(p1);
        if (ann.kind === "HLINE") {
          body += `<line x1="${pad.l}" y1="${y1.toFixed(1)}" x2="${w - pad.r}" y2="${y1.toFixed(1)}" stroke="${col}" stroke-width="1.3" />`;
          body += `<text x="${pad.l + 6}" y="${(y1 - 3).toFixed(1)}" fill="${col}" font-size="9.5" font-family="var(--font-mono)">${A().esc(ann.label || "H-LINE")} ${p1.toFixed(digs)}</text>`;
        } else if (ann.p2_price != null) {
          const i1 = Math.max(0, Math.min(bars.length - 1, Number(ann.p1_idx || 0) - vp.start));
          const i2 = Math.max(0, Math.min(bars.length - 1, Number(ann.p2_idx ?? fullBars.length - 1) - vp.start));
          const x1 = xAt(i1), x2 = xAt(i2);
          const p2 = Number(ann.p2_price), y2 = yAt(p2);
          if (ann.kind === "TRENDLINE") {
            body += `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="${col}" stroke-width="1.5" />`;
            body += `<circle cx="${x1.toFixed(1)}" cy="${y1.toFixed(1)}" r="3" fill="${col}" /><circle cx="${x2.toFixed(1)}" cy="${y2.toFixed(1)}" r="3" fill="${col}" />`;
          } else if (ann.kind === "FIB") {
            [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0].forEach((r) => {
              const lv = p2 + (p1 - p2) * r;
              const fy = yAt(lv);
              body += `<line x1="${Math.min(x1, x2).toFixed(1)}" y1="${fy.toFixed(1)}" x2="${w - pad.r}" y2="${fy.toFixed(1)}" stroke="#38bdf8" stroke-width="0.9" stroke-dasharray="3,2" opacity="0.85" />`;
              body += `<text x="${(Math.min(x1, x2) + 4).toFixed(1)}" y="${(fy - 2).toFixed(1)}" fill="#38bdf8" font-size="8.5" font-family="var(--font-mono)">FIB ${(r * 100).toFixed(1)}% (${lv.toFixed(digs)})</text>`;
            });
          } else if (ann.kind === "MEASURE") {
            const pct = p1 > 0 ? ((p2 - p1) / p1) * 100 : 0;
            const bx = Math.min(x1, x2), by = Math.min(y1, y2);
            const bwR = Math.max(4, Math.abs(x2 - x1)), bhR = Math.max(4, Math.abs(y2 - y1));
            body += `<rect x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${bwR.toFixed(1)}" height="${bhR.toFixed(1)}" fill="${pct >= 0 ? "rgba(0,210,106,0.14)" : "rgba(255,59,48,0.14)"}" stroke="${pct >= 0 ? "var(--pos)" : "var(--neg)"}" stroke-dasharray="3,2" />`;
            body += `<text x="${(bx + 5).toFixed(1)}" y="${(by + 12).toFixed(1)}" fill="var(--text)" font-size="9.5" font-weight="700" font-family="var(--font-mono)">${pct >= 0 ? "+" : ""}${pct.toFixed(2)}% (${Math.abs(i2 - i1)}b)</text>`;
          }
        }
      });
    }

    svgEl.innerHTML = body;

    // Interactive click-to-draw handler when a drawing tool is active
    if (!compact) {
      svgEl.onclick = async (e) => {
        if (pro.drawTool === "cursor" || svgEl.dataset.jtvJustPanned) return;
        const rect = svgEl.getBoundingClientRect();
        const relX = Math.max(0, Math.min(iw, ((e.clientX - rect.left) / Math.max(rect.width, 1)) * w - pad.l));
        const relY = Math.max(0, Math.min(ih, ((e.clientY - rect.top) / Math.max(rect.height, 1)) * h - pad.t));
        const localIdx = Math.max(0, Math.min(bars.length - 1, Math.floor((relX / Math.max(iw, 1)) * effLen)));
        const idx = vp.start + localIdx;
        const price = maxV - (relY / Math.max(ih, 1)) * (maxV - minV);
        if (pro.drawTool === "HLINE") {
          await A().api("/api/terminal/charts/annotations", {
            method: "POST",
            body: JSON.stringify({ symbol: pro.symbol, timeframe: pro.timeframe, kind: "HLINE", p1_price: Number(price.toFixed(digs)), p1_idx: idx, label: "S/R" }),
          });
          A().toast(`Placed H-Line at ${price.toFixed(digs)}`);
          await refreshChartAnnotations();
          drawCandlePanel(svgEl, hudEl, pack);
        } else if (!pro.drawPending) {
          pro.drawPending = { price: Number(price.toFixed(digs)), idx };
          if ($("draw-status-hint")) $("draw-status-hint").textContent = `${pro.drawTool}: click 2nd point…`;
        } else {
          const p1 = pro.drawPending;
          pro.drawPending = null;
          if ($("draw-status-hint")) $("draw-status-hint").textContent = "";
          await A().api("/api/terminal/charts/annotations", {
            method: "POST",
            body: JSON.stringify({
              symbol: pro.symbol,
              timeframe: pro.timeframe,
              kind: pro.drawTool,
              p1_price: p1.price,
              p1_idx: p1.idx,
              p2_price: Number(price.toFixed(digs)),
              p2_idx: idx,
              label: pro.drawTool,
            }),
          });
          A().toast(`Saved ${pro.drawTool} on ${pro.symbol}`);
          await refreshChartAnnotations();
          drawCandlePanel(svgEl, hudEl, pack);
        }
      };
    }

    const updateHud = (idx) => {
      if (!hudEl) return;
      const b = bars[idx];
      if (!b) return;
      const dt = Number(b.ts) > 1e8 ? new Date(b.ts * 1000).toISOString().slice(0, 16).replace("T", " ") : `Bar ${vp.start + idx + 1}`;
      const r14 = studies.rsi14?.[idx];
      const e20 = studies.ema20?.[idx];
      const vw = studies.vwap?.[idx];
      const chg = Number(b.open) > 0 ? ((Number(b.close) - Number(b.open)) / Number(b.open)) * 100 : 0;
      const spreadTxt = q.bid && q.ask && Number(q.ask) > Number(q.bid)
        ? `<span>B/A <strong>${Number(q.bid).toFixed(digs)} / ${Number(q.ask).toFixed(digs)}</strong></span>`
        : "";
      hudEl.innerHTML =
        `<span><strong>${A().esc(symLbl)}</strong> · ${A().esc(tfLbl)}</span>` +
        `<span>${A().esc(dt)}</span>` +
        `<span>O <strong>${Number(b.open).toFixed(digs)}</strong></span>` +
        `<span>H <strong>${Number(b.high).toFixed(digs)}</strong></span>` +
        `<span>L <strong>${Number(b.low).toFixed(digs)}</strong></span>` +
        `<span>C <strong class="${Number(b.close) >= Number(b.open) ? "pos" : "neg"}">${Number(b.close).toFixed(digs)} (${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%)</strong></span>` +
        spreadTxt +
        (e20 != null ? `<span style="color:var(--amber)">EMA20 <strong>${Number(e20).toFixed(digs)}</strong></span>` : "") +
        (activeStudies.vwap && vw != null ? `<span style="color:#facc15">VWAP <strong>${Number(vw).toFixed(digs)}</strong></span>` : "") +
        (r14 != null ? `<span>RSI <strong>${r14}</strong></span>` : "");
    };
    updateHud(bars.length - 1);

    if (!compact) $("pro-chart-tooltip")?.classList.add("hidden");

    if (FX) {
      FX.attachInteractiveViewport(svgEl, {
        dataKey,
        totalLen: fullBars.length,
        sliceStart: vp.start,
        sliceLen: bars.length,
        width: w,
        height: h,
        pad,
        minVal: minV,
        maxVal: maxV,
        formatY: (v) => Number(v).toFixed(digs),
        barCentered: true,
        loadingHistory: !compact && svgEl.id === "pro-chart-svg" && pro.historyLoading,
        getXLabel: (localIdx) => {
          const b = bars[localIdx];
          return b && Number(b.ts) > 1e8 ? FX.fmtTs(b.ts) : `Bar #${vp.start + localIdx + 1}`;
        },
        canZoomPan: () => compact || pro.drawTool === "cursor",
        onHover: (localIdx) => updateHud(localIdx),
        onLeave: () => updateHud(bars.length - 1),
        onReachLeftEdge: !compact && svgEl.id === "pro-chart-svg" ? () => loadOlderProHistory() : null,
        getTooltipHtml: (localIdx) => {
          const b = bars[localIdx];
          if (!b) return "";
          const dt = Number(b.ts) > 1e8 ? FX.fmtTs(b.ts) : `Bar #${vp.start + localIdx + 1}`;
          const chg = Number(b.open) > 0 ? ((Number(b.close) - Number(b.open)) / Number(b.open)) * 100 : 0;
          const r14 = studies.rsi14?.[localIdx];
          const e20 = studies.ema20?.[localIdx];
          const e50 = studies.ema50?.[localIdx];
          const vw = studies.vwap?.[localIdx];
          return `
            <div class="tt-head"><span>${A().esc(symLbl)} (${A().esc(tfLbl)})</span><span class="mono muted">${A().esc(dt)}</span></div>
            <div class="tt-row"><span>Open → Close</span><strong class="${chg >= 0 ? "pos" : "neg"}">${Number(b.open).toFixed(digs)} → ${Number(b.close).toFixed(digs)} (${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%)</strong></div>
            <div class="tt-row"><span>High / Low</span><strong>${Number(b.high).toFixed(digs)} / ${Number(b.low).toFixed(digs)}</strong></div>
            <div class="tt-row"><span>Volume${r14 != null ? " · RSI(14)" : ""}</span><strong>${Math.round(Number(b.volume || 0)).toLocaleString()}${r14 != null ? ` · ${r14}` : ""}</strong></div>
            ${e20 != null || vw != null ? `<div class="tt-row"><span>EMA20 / VWAP</span><strong>${e20 != null ? Number(e20).toFixed(digs) : "—"} / ${vw != null ? Number(vw).toFixed(digs) : "—"}</strong></div>` : ""}`;
        },
        onViewportChange: (nextVp) => {
          drawCandlePanel(svgEl, hudEl, pack, opts);
          if (!compact && svgEl.id === "pro-chart-svg") {
            drawSubPanel($("pro-sub-svg"), pack, nextVp);
          }
        },
      });
      if (!compact && pro.drawTool !== "cursor") svgEl.style.cursor = "cell";
    }
  }

  function drawSubPanel(svgEl, pack, vpOverride = null) {
    if (!svgEl || !pack) return;
    const fullBars = pack.bars || [];
    const fullSt = pack.studies || {};
    const w = Math.max(280, svgEl.parentElement?.clientWidth || 860);
    const h = 94;
    const pad = { l: 58, r: 62, t: 10, b: 16 };
    svgEl.setAttribute("viewBox", `0 0 ${w} ${h}`);
    if (fullBars.length < 2) return;

    const FX = window.JervisChartFX;
    const mainSvg = $("pro-chart-svg");
    const dataKey = `pro:${pack.symbol || pro.symbol}:${pack.timeframe || pro.timeframe}`;
    const vp = vpOverride || (FX && mainSvg && fullBars.length >= 16 ? FX.getViewport(mainSvg, dataKey, fullBars.length, Math.min(110, fullBars.length)) : { start: 0, end: fullBars.length, rightPad: 0 });
    const bars = fullBars.slice(vp.start, vp.end);
    const rightPad = Math.max(3, Math.round(vp.rightPad || 0) + 3);
    const effLen = bars.length + rightPad;
    const st = {
      rsi14: _sliceStudyArr(fullSt.rsi14, vp.start, vp.end, fullBars.length),
      macd_line: _sliceStudyArr(fullSt.macd_line, vp.start, vp.end, fullBars.length),
      macd_signal: _sliceStudyArr(fullSt.macd_signal, vp.start, vp.end, fullBars.length),
      macd_hist: _sliceStudyArr(fullSt.macd_hist, vp.start, vp.end, fullBars.length),
      lux_hyperwave: _sliceStudyArr(fullSt.lux_hyperwave, vp.start, vp.end, fullBars.length),
      lux_signal: _sliceStudyArr(fullSt.lux_signal, vp.start, vp.end, fullBars.length),
      lux_flow: _sliceStudyArr(fullSt.lux_flow, vp.start, vp.end, fullBars.length),
      ret_pct_hist: _sliceStudyArr(fullSt.ret_pct_hist, vp.start, vp.end, fullBars.length),
    };

    const iw = w - pad.l - pad.r;
    const ih = h - pad.t - pad.b;
    const xAt = (i) => pad.l + ((i + 0.5) / effLen) * iw;
    const bw = Math.max(1.8, Math.min(9, (iw / effLen) * 0.62));
    let body = `<text x="${pad.l + 4}" y="12" fill="var(--amber)" font-size="9.5" font-family="var(--font-mono)">${pro.subpanel === "lux_osc" ? "LUX OSCILLATOR MATRIX (HYPERWAVE + FLOW)" : pro.subpanel.toUpperCase()}</text>`;
    let minVal = 0, maxVal = 100;

    if (pro.subpanel === "lux_osc" && st.lux_hyperwave?.length) {
      minVal = 0; maxVal = 100;
      const yAt = (v) => pad.t + ((100 - Math.max(0, Math.min(100, v))) / 100) * ih;
      [20, 50, 80].forEach((lvl) => {
        body += `<line x1="${pad.l}" y1="${yAt(lvl)}" x2="${w - pad.r}" y2="${yAt(lvl)}" stroke="var(--chart-grid)" stroke-dasharray="${lvl === 50 ? "1,2" : "3,2"}" />`;
        body += `<text x="${w - pad.r + 5}" y="${yAt(lvl) + 3}" fill="var(--muted)" font-size="8.5" font-family="var(--font-mono)">${lvl}</text>`;
      });
      // Money flow histogram around 50
      if (st.lux_flow?.length) {
        const y50 = yAt(50);
        st.lux_flow.forEach((fv, i) => {
          const y = yAt(fv);
          body += `<rect x="${(xAt(i) - bw / 2).toFixed(1)}" y="${Math.min(y, y50).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, Math.abs(y - y50)).toFixed(1)}" fill="${fv >= 50 ? "rgba(0,210,106,0.28)" : "rgba(255,59,48,0.28)"}" />`;
        });
      }
      // HyperWave + Signal + Crossover Reversal Dots
      body += `<polyline points="${st.lux_signal.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ")}" fill="none" stroke="#ff9900" stroke-width="1.1" stroke-dasharray="2,2" />`;
      body += `<polyline points="${st.lux_hyperwave.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ")}" fill="none" stroke="#38bdf8" stroke-width="1.6" />`;
      for (let i = 1; i < st.lux_hyperwave.length; i++) {
        const prevDiff = st.lux_hyperwave[i - 1] - st.lux_signal[i - 1];
        const curDiff = st.lux_hyperwave[i] - st.lux_signal[i];
        if (prevDiff <= 0 && curDiff > 0 && st.lux_hyperwave[i] < 42) {
          body += `<circle cx="${xAt(i).toFixed(1)}" cy="${yAt(st.lux_hyperwave[i]).toFixed(1)}" r="${st.lux_hyperwave[i] < 25 ? 3.8 : 2.5}" fill="#00d26a" stroke="#000" stroke-width="0.7" />`;
        } else if (prevDiff >= 0 && curDiff < 0 && st.lux_hyperwave[i] > 58) {
          body += `<circle cx="${xAt(i).toFixed(1)}" cy="${yAt(st.lux_hyperwave[i]).toFixed(1)}" r="${st.lux_hyperwave[i] > 75 ? 3.8 : 2.5}" fill="#ff3b30" stroke="#000" stroke-width="0.7" />`;
        }
      }
    } else if (pro.subpanel === "rsi" && st.rsi14?.length) {
      minVal = 0; maxVal = 100;
      const yAt = (v) => pad.t + ((100 - v) / 100) * ih;
      [30, 50, 70].forEach((lvl) => {
        body += `<line x1="${pad.l}" y1="${yAt(lvl)}" x2="${w - pad.r}" y2="${yAt(lvl)}" stroke="var(--chart-grid)" stroke-dasharray="2,2" />`;
        body += `<text x="${w - pad.r + 5}" y="${yAt(lvl) + 3}" fill="var(--muted)" font-size="9" font-family="var(--font-mono)">${lvl}</text>`;
      });
      const pts = st.rsi14.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
      body += `<polyline points="${pts}" fill="none" stroke="#38bdf8" stroke-width="1.4" />`;
    } else if (pro.subpanel === "macd" && st.macd_hist?.length) {
      const vals = [...st.macd_line, ...st.macd_signal, ...st.macd_hist];
      const maxAbs = Math.max(1e-6, ...vals.map((v) => Math.abs(v)));
      minVal = -maxAbs; maxVal = maxAbs;
      const yAt = (v) => pad.t + ((maxAbs - v) / (2 * maxAbs)) * ih;
      const zY = yAt(0);
      body += `<line x1="${pad.l}" y1="${zY}" x2="${w - pad.r}" y2="${zY}" stroke="var(--border)" />`;
      st.macd_hist.forEach((v, i) => {
        const y = yAt(v);
        body += `<rect x="${(xAt(i) - bw / 2).toFixed(1)}" y="${Math.min(y, zY).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, Math.abs(y - zY)).toFixed(1)}" fill="${v >= 0 ? "var(--pos)" : "var(--neg)"}" opacity="0.7" />`;
      });
      body += `<polyline points="${st.macd_line.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ")}" fill="none" stroke="#38bdf8" stroke-width="1.2" />`;
      body += `<polyline points="${st.macd_signal.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ")}" fill="none" stroke="#ff9900" stroke-width="1.1" />`;
    } else if (pro.subpanel === "ret" && st.ret_pct_hist?.length) {
      const maxAbs = Math.max(0.1, ...st.ret_pct_hist.map((v) => Math.abs(v)));
      minVal = -maxAbs; maxVal = maxAbs;
      const yAt = (v) => pad.t + ((maxAbs - v) / (2 * maxAbs)) * ih;
      const zY = yAt(0);
      body += `<line x1="${pad.l}" y1="${zY}" x2="${w - pad.r}" y2="${zY}" stroke="var(--border)" />`;
      st.ret_pct_hist.forEach((v, i) => {
        const y = yAt(v);
        body += `<rect x="${(xAt(i) - bw / 2).toFixed(1)}" y="${Math.min(y, zY).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, Math.abs(y - zY)).toFixed(1)}" fill="${v >= 0 ? "var(--pos)" : "var(--neg)"}" />`;
      });
    } else {
      const maxVol = Math.max(1, ...bars.map((b) => Number(b.volume || 0)));
      minVal = 0; maxVal = maxVol;
      bars.forEach((b, i) => {
        const vh = (Number(b.volume || 0) / maxVol) * ih;
        const col = Number(b.close) >= Number(b.open) ? "var(--pos)" : "var(--neg)";
        body += `<rect x="${(xAt(i) - bw / 2).toFixed(1)}" y="${(h - pad.b - vh).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, vh).toFixed(1)}" fill="${col}" opacity="0.55" />`;
      });
    }
    svgEl.innerHTML = body;

    if (FX) {
      FX.attachInteractiveViewport(svgEl, {
        dataKey,
        totalLen: fullBars.length,
        sliceStart: vp.start,
        sliceLen: bars.length,
        width: w,
        height: h,
        pad,
        minVal,
        maxVal,
        formatY: (v) =>
          pro.subpanel === "volume" ? Math.round(v).toLocaleString() : pro.subpanel === "ret" ? `${Number(v).toFixed(2)}%` : Number(v).toFixed(2),
        barCentered: true,
        getXLabel: (localIdx) => {
          const b = bars[localIdx];
          return b && Number(b.ts) > 1e8 ? FX.fmtTs(b.ts) : `#${vp.start + localIdx + 1}`;
        },
        getTooltipHtml: (localIdx) => {
          const b = bars[localIdx];
          if (!b) return "";
          const dt = Number(b.ts) > 1e8 ? FX.fmtTs(b.ts) : `Bar #${vp.start + localIdx + 1}`;
          if (pro.subpanel === "lux_osc") {
            return `<div class="tt-head"><span>LuxAlgo Oscillator Matrix</span><span class="mono muted">${A().esc(dt)}</span></div>
              <div class="tt-row"><span>HyperWave / Signal</span><strong>${st.lux_hyperwave?.[localIdx] ?? "—"} / ${st.lux_signal?.[localIdx] ?? "—"}</strong></div>
              <div class="tt-row"><span>Money Flow</span><strong>${st.lux_flow?.[localIdx] ?? "—"}</strong></div>`;
          }
          if (pro.subpanel === "rsi") {
            return `<div class="tt-head"><span>RSI(14)</span><span class="mono muted">${A().esc(dt)}</span></div>
              <div class="tt-row"><span>RSI</span><strong>${st.rsi14?.[localIdx] ?? "—"}</strong></div>`;
          }
          if (pro.subpanel === "macd") {
            return `<div class="tt-head"><span>MACD (12/26/9)</span><span class="mono muted">${A().esc(dt)}</span></div>
              <div class="tt-row"><span>Line / Signal</span><strong>${st.macd_line?.[localIdx] ?? "—"} / ${st.macd_signal?.[localIdx] ?? "—"}</strong></div>
              <div class="tt-row"><span>Histogram</span><strong>${st.macd_hist?.[localIdx] ?? "—"}</strong></div>`;
          }
          if (pro.subpanel === "ret") {
            const r = Number(st.ret_pct_hist?.[localIdx] || 0);
            return `<div class="tt-head"><span>Bar Return %</span><span class="mono muted">${A().esc(dt)}</span></div>
              <div class="tt-row"><span>Return</span><strong class="${r >= 0 ? "pos" : "neg"}">${r >= 0 ? "+" : ""}${r.toFixed(3)}%</strong></div>`;
          }
          return `<div class="tt-head"><span>Volume</span><span class="mono muted">${A().esc(dt)}</span></div>
            <div class="tt-row"><span>Volume</span><strong>${Math.round(Number(b.volume || 0)).toLocaleString()}</strong></div>`;
        },
        onViewportChange: (nextVp) => {
          if (mainSvg) {
            const mvp = FX.getViewport(mainSvg, dataKey, fullBars.length, Math.min(90, fullBars.length));
            mvp.start = nextVp.start;
            mvp.end = nextVp.end;
            drawCandlePanel(mainSvg, $("pro-chart-hud"), pack);
          }
          drawSubPanel(svgEl, pack, nextVp);
        },
      });
    }
  }

  function drawCompChart(svgEl, legendEl, comp) {
    if (!svgEl || !comp) return;
    const series = comp.series || [];
    const colors = ["#ff9900", "#00d26a", "#38bdf8", "#e879f9", "#f87171"];
    const w = Math.max(320, svgEl.parentElement?.clientWidth || 860);
    const h = 352;
    const pad = { l: 54, r: 62, t: 16, b: 24 };
    svgEl.setAttribute("viewBox", `0 0 ${w} ${h}`);
    if (!series.length) {
      svgEl.innerHTML = `<text x="${w / 2}" y="${h / 2}" text-anchor="middle" fill="var(--muted)" font-size="11">No comparable instruments found.</text>`;
      return;
    }
    const totalLen = Math.max(...series.map((s) => (s.points || []).length));
    const FX = window.JervisChartFX;
    const dataKey = `comp:${series.map((s) => s.symbol).join(",")}:${totalLen}`;
    const vp = FX && totalLen >= 16 ? FX.getViewport(svgEl, dataKey, totalLen) : { start: 0, end: totalLen };
    const sliced = series.map((s) => ({
      ...s,
      points: (s.points || []).slice(vp.start, vp.end),
    }));
    const sliceLen = Math.max(1, ...sliced.map((s) => s.points.length));

    const allPct = sliced.flatMap((s) => s.points.map((p) => Number(p.pct)));
    const minP = Math.min(-0.5, ...allPct);
    const maxP = Math.max(0.5, ...allPct);
    const iw = w - pad.l - pad.r;
    const ih = h - pad.t - pad.b;
    const yAt = (v) => pad.t + ((maxP - v) / Math.max(1e-6, maxP - minP)) * ih;

    let body = `<line x1="${pad.l}" y1="${yAt(0).toFixed(1)}" x2="${w - pad.r}" y2="${yAt(0).toFixed(1)}" stroke="var(--border-strong)" stroke-dasharray="3,3" />`;
    for (let g = 0; g <= 4; g++) {
      const gv = minP + ((maxP - minP) * g) / 4;
      const gy = yAt(gv);
      body += `<line x1="${pad.l}" y1="${gy.toFixed(1)}" x2="${w - pad.r}" y2="${gy.toFixed(1)}" stroke="var(--chart-grid)" />`;
      body += `<text x="${w - pad.r + 5}" y="${(gy + 3).toFixed(1)}" fill="var(--muted)" font-size="9.5" font-family="var(--font-mono)">${gv >= 0 ? "+" : ""}${gv.toFixed(2)}%</text>`;
    }
    sliced.forEach((s, si) => {
      const col = colors[si % colors.length];
      const pts = s.points
        .map((p, i) => `${(pad.l + (i / Math.max(1, s.points.length - 1)) * iw).toFixed(1)},${yAt(p.pct).toFixed(1)}`)
        .join(" ");
      body += `<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="1.8" />`;
    });
    svgEl.innerHTML = body;
    if (legendEl) {
      legendEl.innerHTML = series
        .map((s, si) => {
          const col = colors[si % colors.length];
          return `<span style="color:${col}"><strong>${A().esc(s.symbol)}</strong> ${s.period_pct >= 0 ? "+" : ""}${s.period_pct}%</span>`;
        })
        .join("");
    }
    if (FX && sliceLen >= 2) {
      FX.attachInteractiveViewport(svgEl, {
        dataKey,
        totalLen,
        sliceStart: vp.start,
        sliceLen,
        width: w,
        height: h,
        pad,
        minVal: minP,
        maxVal: maxP,
        formatY: (v) => `${v >= 0 ? "+" : ""}${Number(v).toFixed(2)}%`,
        getXLabel: (localIdx) => {
          const pt = sliced[0]?.points?.[localIdx];
          return pt?.ts ? FX.fmtTs(pt.ts) : `Bar #${vp.start + localIdx + 1}`;
        },
        getTooltipHtml: (localIdx) => {
          const pt0 = sliced[0]?.points?.[localIdx];
          const dt = pt0?.ts ? FX.fmtTs(pt0.ts) : `Bar #${vp.start + localIdx + 1}`;
          const rows = sliced
            .map((s, si) => {
              const p = s.points[Math.min(s.points.length - 1, localIdx)];
              if (!p) return "";
              const v = Number(p.pct || 0);
              return `<div class="tt-row"><span style="color:${colors[si % colors.length]}">● ${A().esc(s.symbol)}</span><strong class="${v >= 0 ? "pos" : "neg"}">${v >= 0 ? "+" : ""}${v.toFixed(2)}%</strong></div>`;
            })
            .join("");
          return `<div class="tt-head"><span>Relative Performance</span><span class="mono muted">${A().esc(dt)}</span></div>${rows}`;
        },
        onViewportChange: () => drawCompChart(svgEl, legendEl, comp),
      });
    }
  }

  async function refreshChartAnnotations() {
    try {
      const res = await A().api(
        `/api/terminal/charts/annotations?symbol=${encodeURIComponent(pro.symbol)}&timeframe=${encodeURIComponent(pro.timeframe)}`
      );
      pro.annotations = res.annotations || [];
    } catch (_) {
      pro.annotations = [];
    }
  }

  async function applyStudyTemplate(tplId) {
    try {
      if (!Object.keys(pro.templates).length) {
        const res = await A().api("/api/terminal/charts/templates");
        (res.templates || []).forEach((t) => { pro.templates[t.template_id] = t; });
      }
      const tpl = pro.templates[tplId.toUpperCase()];
      if (!tpl) return;
      pro.cstyle = tpl.cstyle || "candles";
      pro.subpanel = tpl.subpanel || "volume";
      pro.studies = { ...pro.studies, ...(tpl.studies || {}) };
      document.querySelectorAll("#pro-style-group .seg-btn").forEach((x) => x.classList.toggle("active", x.getAttribute("data-cstyle") === pro.cstyle));
      document.querySelectorAll("#pro-subpanel-group .seg-btn").forEach((x) => x.classList.toggle("active", x.getAttribute("data-sub") === pro.subpanel));
      document.querySelectorAll("#pro-tpl-group .seg-btn").forEach((x) => x.classList.toggle("active", x.getAttribute("data-tpl") === tpl.template_id));
      document.querySelectorAll(".cb-study").forEach((cb) => {
        const k = cb.getAttribute("data-study");
        if (k in pro.studies) cb.checked = Boolean(pro.studies[k]);
      });
      if (pro.chartData) {
        drawCandlePanel($("pro-chart-svg"), $("pro-chart-hud"), pro.chartData);
        drawSubPanel($("pro-sub-svg"), pro.chartData);
      }
      A().toast(`Applied template ${tpl.name}`);
    } catch (err) {
      A().toast(`Template error: ${err.message}`);
    }
  }

  function setGipLive(enabled) {
    pro.gipLive = Boolean(enabled);
    const btn = $("btn-toggle-gip");
    if (btn) {
      btn.textContent = pro.gipLive ? "LIVE STREAM: ON" : "LIVE STREAM: OFF";
      btn.setAttribute("aria-pressed", pro.gipLive ? "true" : "false");
      btn.classList.toggle("active", pro.gipLive);
    }
    if (pro.gipTimer) {
      clearInterval(pro.gipTimer);
      pro.gipTimer = null;
    }
    if (pro.countdownTimer) {
      clearInterval(pro.countdownTimer);
      pro.countdownTimer = null;
    }
    if (pro.gipLive) {
      // Smooth 1s bar-close countdown ticker (actual live price/candle updates come from 1s SSE quotes_tick!)
      pro.countdownTimer = setInterval(() => {
        if (!pro.chartData?.bars?.length || pro.layout !== "single") return;
        const cdEl = document.querySelector("#pro-chart-svg .jtv-bar-countdown");
        if (cdEl) {
          const lastBar = pro.chartData.bars[pro.chartData.bars.length - 1];
          cdEl.textContent = _formatBarCountdown(pro.chartData.timeframe || pro.timeframe, lastBar.ts);
        }
      }, 1000);
    }
  }

  function handleLiveTick(quotes, livePositions) {
    if (!pro.gipLive || !pro.chartData || pro.layout !== "single") return;
    const viewEl = $("view-charts");
    if (!viewEl || !viewEl.classList.contains("active")) return;
    const sym = (pro.chartData.symbol || pro.symbol).toUpperCase();
    const tq = quotes?.[sym];
    let dirty = false;
    if (tq && Number(tq.price) > 0 && pro.chartData.bars?.length) {
      const px = Number(tq.price);
      const last = pro.chartData.bars[pro.chartData.bars.length - 1];
      const tfSec = TF_SECONDS[String(pro.chartData.timeframe || pro.timeframe).toUpperCase()] || 3600;
      const nowBarTs = Math.floor(Date.now() / 1000 / tfSec) * tfSec;
      if (Number(last.ts || 0) > 1e8 && nowBarTs >= Number(last.ts) + tfSec) {
        // New live candle opened! Append seamlessly while preserving zoom/pan
        pro.chartData.bars.push({ open: px, high: px, low: px, close: px, volume: 1, ts: nowBarTs });
        pro.chartData.studies = _recomputeStudiesClient(pro.chartData.bars, Number(tq.digits ?? 2));
      } else {
        last.close = px;
        last.high = Math.max(Number(last.high), px);
        last.low = Math.min(Number(last.low), px);
      }
      pro.chartData.quote = { ...(pro.chartData.quote || {}), ...tq };
      dirty = true;
    }
    if (Array.isArray(livePositions)) {
      const symPos = livePositions.filter((p) => String(p.canonical_symbol || "").toUpperCase() === sym);
      pro.chartData.open_positions = symPos;
      dirty = true;
    }
    if (dirty) {
      drawCandlePanel($("pro-chart-svg"), $("pro-chart-hud"), pro.chartData);
    }
  }

  async function loadProChart(sym = pro.symbol, tf = pro.timeframe) {
    pro.symbol = sym.toUpperCase();
    pro.timeframe = tf.toUpperCase();
    pro.drawPending = null;
    pro.hasMoreHistory = true;
    pro.historyLoading = false;
    if ($("pro-sym-select")) $("pro-sym-select").value = pro.symbol;
    document.querySelectorAll("#pro-tf-group .seg-btn").forEach((x) =>
      x.classList.toggle("active", x.getAttribute("data-tf") === pro.timeframe)
    );
    if ($("pro-chart-meta")) $("pro-chart-meta").textContent = `${pro.symbol} · ${pro.timeframe}`;

    $("pro-single-pane")?.classList.toggle("hidden", pro.layout !== "single");
    $("pro-quad-pane")?.classList.toggle("hidden", pro.layout !== "quad");
    $("pro-mtf6-pane")?.classList.toggle("hidden", pro.layout !== "mtf6");
    $("pro-comp-pane")?.classList.toggle("hidden", pro.layout !== "comp");
    if (pro.layout !== "single") $("pro-live-pos-bar")?.classList.add("hidden");

    try {
      if (pro.layout === "single") {
        const [res] = await Promise.all([
          A().api(`/api/terminal/chart/${encodeURIComponent(pro.symbol)}?timeframe=${pro.timeframe}&count=${pro.barCount}&include_studies=true`),
          refreshChartAnnotations(),
        ]);
        pro.chartData = res;
        pro.hasMoreHistory = Boolean(res.has_more !== false);
        drawCandlePanel($("pro-chart-svg"), $("pro-chart-hud"), res);
        drawSubPanel($("pro-sub-svg"), res);
        setGipLive(pro.gipLive);
      } else if (pro.layout === "quad") {
        const packs = await Promise.all(
          pro.quadSymbols.map((s) =>
            A().api(`/api/terminal/chart/${encodeURIComponent(s)}?timeframe=${pro.timeframe}&count=100&include_studies=true`)
          )
        );
        packs.forEach((pk, idx) => {
          pro.quadData[idx] = pk;
          drawCandlePanel($(`quad-svg-${idx}`), $(`quad-head-${idx}`), pk, { compact: true });
        });
      } else if (pro.layout === "mtf6") {
        const packs = await Promise.all(
          pro.mtf6Timeframes.map((t) =>
            A().api(`/api/terminal/chart/${encodeURIComponent(pro.symbol)}?timeframe=${t}&count=100&include_studies=true`)
          )
        );
        packs.forEach((pk, idx) => {
          pro.mtf6Data[idx] = pk;
          drawCandlePanel($(`mtf6-svg-${idx}`), $(`mtf6-head-${idx}`), pk, { compact: true });
        });
      } else {
        const rawSyms = ($("pro-comp-input")?.value || "EURUSD,XAUUSD,NAS100,BTCUSDT").trim();
        const res = await A().api(`/api/terminal/compare?symbols=${encodeURIComponent(rawSyms)}&timeframe=${pro.timeframe}&count=90`);
        pro.compData = res.compare;
        drawCompChart($("pro-comp-svg"), $("pro-comp-legend"), res.compare);
      }
    } catch (err) {
      A().toast(`Chart load error: ${err.message}`);
    }
  }

  async function loadImapHeatgrid() {
    try {
      const res = await A().api("/api/terminal/imap");
      pro.imapData = res.imap;
      const box = $("imap-groups-container");
      if (!box) return;
      box.innerHTML = (res.imap?.groups || [])
        .map((g) => {
          const avgCls = A().clsSign(g.avg_change_pct);
          const tiles = (g.tiles || [])
            .map((t) => {
              const chg = Number(t.change_pct || 0);
              const mag = Math.min(0.45, Math.abs(chg) * 0.09 + 0.08);
              const bg = chg > 0.02 ? `rgba(0, 210, 106, ${mag.toFixed(2)})` : chg < -0.02 ? `rgba(255, 59, 48, ${mag.toFixed(2)})` : "var(--bg)";
              return `<button type="button" class="imap-tile" data-sym="${A().esc(t.symbol)}" style="background:${bg}" title="${A().esc(t.name)}">
                <span class="imap-tile-sym">${A().esc(t.symbol)}</span>
                <span class="imap-tile-px">${t.price}</span>
                <span class="imap-tile-chg ${A().clsSign(chg)}">${chg >= 0 ? "+" : ""}${chg}%</span>
              </button>`;
            })
            .join("");
          return `<div class="imap-group">
            <div class="imap-group-head">
              <span>${A().esc(g.label)}</span>
              <span class="mono ${avgCls}">${g.avg_change_pct >= 0 ? "+" : ""}${g.avg_change_pct}%</span>
            </div>
            <div class="imap-tiles">${tiles}</div>
          </div>`;
        })
        .join("");

      box.querySelectorAll(".imap-tile").forEach((btn) =>
        btn.addEventListener("click", () => {
          const sym = btn.getAttribute("data-sym");
          if (sym) {
            pro.layout = "single";
            document.querySelectorAll("#pro-layout-group .seg-btn").forEach((b) =>
              b.classList.toggle("active", b.getAttribute("data-layout") === "single")
            );
            loadProChart(sym, pro.timeframe);
            $("pro-single-pane")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
          }
        })
      );
    } catch (err) {
      A().toast(`Heatgrid error: ${err.message}`);
    }
  }

  // ==================== RESEARCH & BI + ECONOMICS + RMS NOTES ====================
  async function loadResearchView(cat = pro.biCategory) {
    pro.biCategory = cat;
    try {
      const [biRes, rmsRes] = await Promise.all([
        A().api(`/api/terminal/bi?category=${encodeURIComponent(cat)}`),
        A().api(`/api/terminal/rms/notes?search=${encodeURIComponent($("rms-search-input")?.value || "")}&stance=${encodeURIComponent($("rms-stance-select")?.value || "")}`),
      ]);
      const bi = biRes.bi || {};
      pro.biData = bi;
      pro.rmsNotes = rmsRes.notes || [];

      // Left Category Tree
      const catEl = $("bi-category-list");
      if (catEl) {
        catEl.innerHTML = (bi.categories || [])
          .map(
            (c) => `<button type="button" class="bi-cat-btn ${c.id === bi.active_category ? "active" : ""}" data-cat="${A().esc(c.id)}">
              <span>${A().esc(c.label)}</span>
              <span class="mono">${c.count}</span>
            </button>`
          )
          .join("");
        catEl.querySelectorAll(".bi-cat-btn").forEach((b) =>
          b.addEventListener("click", () => loadResearchView(b.getAttribute("data-cat")))
        );
      }

      // Central Bank NLP Trackers
      const nlpEl = $("bi-cb-nlp-list");
      if (nlpEl) {
        nlpEl.innerHTML = (bi.economics?.central_bank_nlp || [])
          .map(
            (x) => `<div class="item-card">
              <div class="item-head"><strong>${A().esc(x.index)}</strong><span class="pill ${x.stance === "HAWKISH" ? "red" : x.stance === "DOVISH" ? "green" : ""}">${A().esc(x.stance)}</span></div>
              <div class="mono muted">Score ${x.score >= 0 ? "+" : ""}${x.score} · ${x.matched_articles} stories</div>
            </div>`
          )
          .join("");
      }

      // Numbered Featured Research Feed
      const feedEl = $("bi-briefs-list");
      if (feedEl) {
        feedEl.innerHTML = (bi.featured_research || [])
          .map(
            (b) => `<div class="bi-row" data-sym="${A().esc(b.ticker)}">
              <div class="bi-rank">${b.rank})</div>
              <div>
                <div class="bi-headline">${A().esc(b.headline)}</div>
                <div class="bi-summary">${A().esc(b.summary)}</div>
              </div>
              <div class="bi-time">
                <div>${A().esc(b.time)}</div>
                <div class="pill" style="margin-top:3px">${A().esc(b.key_metric)}</div>
              </div>
            </div>`
          )
          .join("");
        feedEl.querySelectorAll(".bi-row").forEach((row) =>
          row.addEventListener("click", () => {
            const sym = row.getAttribute("data-sym");
            if (sym) {
              A().switchView("charts");
              loadProChart(sym, pro.timeframe);
            }
          })
        );
      }

      // Thematic Indices (INDX / BNEF — compact 4 cols for zero scroll at 1280px)
      const idxBody = $("bi-indices-body");
      if (idxBody) {
        idxBody.innerHTML = (bi.thematic_indices || [])
          .map(
            (x) => `<tr>
              <td><strong>${A().esc(x.index_id)}</strong></td>
              <td class="muted">${A().esc(x.theme)}</td>
              <td class="num mono">${x.level}</td>
              <td class="num mono ${A().clsSign(x.change_pct)}">${x.change_pct >= 0 ? "+" : ""}${x.change_pct}%</td>
            </tr>`
          )
          .join("");
      }

      // Right Spotlight Chart
      if (bi.spotlight && $("bi-spot-svg")) {
        if ($("bi-spot-sym")) $("bi-spot-sym").textContent = bi.spotlight.symbol;
        drawCandlePanel($("bi-spot-svg"), $("bi-spot-head"), bi.spotlight, { compact: true, studies: { ema20: true } });
      }

      // World Sovereign Curves (WB) — Kenya FIRST, Pan-Africa SECOND, US reference third
      const curveEl = $("bi-curves-grid");
      if (curveEl && bi.economics?.yield_curves) {
        const yc = bi.economics.yield_curves;
        const fmtCurve = (title, pts, badge) =>
          `<div class="item-card">
            <div class="item-head"><strong>${A().esc(title)}</strong><span class="mono muted">${A().esc(badge)}</span></div>
            <div class="mono" style="display:flex;flex-wrap:wrap;gap:8px;margin-top:4px;font-size:11px">
              ${(pts || []).map((p) => `<span><span class="muted">${A().esc(p.tenor)}</span> <strong>${p.yield_pct}%</strong></span>`).join("")}
            </div>
          </div>`;
        curveEl.innerHTML =
          fmtCurve("Kenya Sovereign & CBK Curve", yc.kenya_sovereign, `${yc.kenya_364d_91d_bps >= 0 ? "+" : ""}${yc.kenya_364d_91d_bps} bps`) +
          fmtCurve("Canada GoC Benchmark Curve (BoC Live)", yc.canada_sovereign || [], `2s10s ${yc.canada_2s10s_bps >= 0 ? "+" : ""}${yc.canada_2s10s_bps ?? 0} bps · vs US10Y ${yc.canada_us_10y_spread_bps >= 0 ? "+" : ""}${yc.canada_us_10y_spread_bps ?? 0} bps · BEI ${yc.canada_breakeven_inflation_pct ?? "—"}%`) +
          fmtCurve("US Treasury Benchmark Curve", yc.us_treasury, `${yc.us_2s10s_bps >= 0 ? "+" : ""}${yc.us_2s10s_bps} bps`) +
          fmtCurve("Africa Sovereign 10Y Benchmarks", yc.africa_sovereign || [], `Avg ${yc.africa_avg_10y_pct ?? "—"}%`);
      }

      // WIRP Central Bank Probabilities (compact labels for zero horizontal clip at 1280px)
      const wirpBody = $("bi-wirp-body");
      if (wirpBody) {
        wirpBody.innerHTML = (bi.economics?.wirp || [])
          .map(
            (r) => `<tr>
              <td><strong>${A().esc(String(r.bank).replace("Federal Reserve", "Fed").replace("European Central Bank", "ECB").replace("Bank of England", "BoE").replace("Bank of Japan", "BoJ").replace("Central Bank of Kenya", "CBK").replace("Bank of Canada", "BoC"))}</strong></td>
              <td class="num mono">${r.current_rate_pct}%</td>
              <td><span class="pill">${A().esc(r.next_meeting_bias)}</span></td>
              <td class="num mono pos">${r.prob_cut_pct}%</td>
              <td class="num mono muted">${r.prob_hold_pct}%</td>
              <td class="num mono neg">${r.prob_hike_pct}%</td>
              <td class="num mono ${A().clsSign(r.implied_6m_bps)}">${r.implied_6m_bps >= 0 ? "+" : ""}${r.implied_6m_bps}</td>
            </tr>`
          )
          .join("");
      }

      renderRmsNotes(pro.rmsNotes);
      loadGlobalMaps();
      loadBiKenyaFeed();
    } catch (err) {
      A().toast(`Research load error: ${err.message}`);
    }
  }

  async function loadBiKenyaFeed() {
    try {
      const res = await A().api("/api/terminal/nse/live");
      const news = res.news || [];
      const acts = res.nse?.corporate_actions || [];
      const nEl = $("bi-kenya-news-list");
      if (nEl) {
        nEl.innerHTML = news.length
          ? news
              .slice(0, 12)
              .map(
                (h) => `<div class="item-card">
                  <div class="item-head">
                    <span><span class="pill ${h.sentiment === "BULLISH" ? "green" : h.sentiment === "BEARISH" ? "red" : "amber"}">${A().esc(h.sentiment)}</span> <strong>${A().esc(h.source)}</strong></span>
                    <span class="mono muted" style="font-size:10px">${A().esc((h.tickers || []).join(", "))}</span>
                  </div>
                  <div style="margin-top:3px">${h.url ? `<a href="${A().esc(h.url)}" target="_blank" rel="noopener" style="color:var(--text);text-decoration:none"><strong>${A().esc(h.title)}</strong></a>` : `<strong>${A().esc(h.title)}</strong>`}</div>
                </div>`
              )
              .join("")
          : `<div class="muted">No Kenyan market headlines cached yet.</div>`;
      }
      const cEl = $("bi-kenya-corp-list");
      if (cEl) {
        cEl.innerHTML = acts.length
          ? acts
              .map(
                (a) => `<div class="item-card">
                  <div class="item-head"><strong style="color:var(--amber)">${A().esc(a.symbol)}</strong><span class="mono muted">${A().esc(a.date)}</span></div>
                  <div class="muted">${A().esc(a.action)}</div>
                </div>`
              )
              .join("")
          : `<div class="muted">No upcoming NSE corporate actions loaded.</div>`;
      }
    } catch (err) {
      A().toast(`Research error: ${err.message}`);
    }
  }

  // Real 177-Country Natural Earth 110m Choropleth World Map Loader (cached in memory)
  let _worldGeoCache = null;
  async function ensureWorldGeo() {
    if (_worldGeoCache) return _worldGeoCache;
    try {
      const resp = await fetch("/static/world-110m-paths.json");
      if (resp.ok) _worldGeoCache = await resp.json();
    } catch (_) {}
    return _worldGeoCache;
  }

  // Eurozone ISO-3 members so ECB policy rate choropleth lights up the entire Eurozone accurately!
  const EUROZONE_ISO3 = new Set(["DEU", "FRA", "ITA", "ESP", "NLD", "BEL", "AUT", "PRT", "FIN", "IRL", "GRC", "SVK", "EST", "LVA", "LTU", "SVN", "HRV", "LUX"]);

  const MAP_LABEL_OFFSETS = {
    UK: [-34, -10], EU: [12, -12], CH: [-36, 12],
    EG: [-38, -6], NG: [-40, 10], GH: [-42, 12], MA: [-42, -6],
    KE: [12, -4], TZ: [12, 12], UG: [-38, -6], ZA: [12, 8],
    US: [-20, 16], CA: [10, -8], BR: [12, 4],
    AE: [10, 12], IN: [-32, 16], CN: [12, -8], JP: [10, 4], AU: [12, 4],
  };

  function _choroplethColor(m, layer) {
    if (!m) return "#181d26";
    if (layer === "maritime") {
      return m.highlight ? "rgba(255, 153, 0, 0.36)" : "#161f2e";
    }
    if (layer === "yield10y") {
      const v = Number(m.bond_10y_pct || 0);
      return v >= 12 ? "rgba(255, 59, 48, 0.48)" : v >= 5 ? "rgba(255, 153, 0, 0.44)" : v >= 3 ? "rgba(56, 189, 248, 0.38)" : "rgba(0, 210, 106, 0.34)";
    }
    if (layer === "fx") {
      const v = Number(m.fx_chg_pct || 0);
      return v >= 0.4 ? "rgba(0, 210, 106, 0.52)" : v >= 0 ? "rgba(0, 210, 106, 0.25)" : v <= -0.4 ? "rgba(255, 59, 48, 0.52)" : "rgba(255, 59, 48, 0.25)";
    }
    if (layer === "real") {
      const v = Number(m.real_rate_pct || 0);
      return v >= 4 ? "rgba(0, 210, 106, 0.52)" : v >= 1.5 ? "rgba(0, 210, 106, 0.34)" : v >= 0 ? "rgba(56, 189, 248, 0.30)" : "rgba(255, 59, 48, 0.40)";
    }
    if (layer === "equity") {
      const v = Number(m.benchmark_chg_pct || 0);
      return v >= 1 ? "rgba(0, 210, 106, 0.55)" : v >= 0 ? "rgba(0, 210, 106, 0.28)" : v <= -1 ? "rgba(255, 59, 48, 0.55)" : "rgba(255, 59, 48, 0.28)";
    }
    if (layer === "gdp") {
      const v = Number(m.gdp_growth_pct || 0);
      return v >= 5 ? "rgba(0, 210, 106, 0.55)" : v >= 3 ? "rgba(0, 210, 106, 0.32)" : v >= 1.5 ? "rgba(56, 189, 248, 0.30)" : "rgba(255, 153, 0, 0.26)";
    }
    // Policy rate heat scale
    const r = Number(m.policy_rate_pct || 0);
    return r >= 15 ? "rgba(255, 59, 48, 0.45)" : r >= 7.5 ? "rgba(255, 153, 0, 0.46)" : r >= 3.5 ? "rgba(56, 189, 248, 0.36)" : "rgba(0, 210, 106, 0.32)";
  }

  function renderMapsInspector(m) {
    const card = $("maps-inspector-card");
    if (!card || !m) return;
    pro.mapsSelectedIso = m.iso;
    const mar = pro.mapsData?.maritime || {};
    const eqs = mar.energy_quotes || {};
    if ($("maps-selected-summary")) {
      const brStr = eqs.BRENT ? ` · BRENT $${eqs.BRENT.price} (${eqs.BRENT.change_pct >= 0 ? "+" : ""}${eqs.BRENT.change_pct}%)` : "";
      const aisStr = mar.ais_vessels?.length ? ` · ${mar.ais_vessels.length} Live AIS Ships (${mar.tanker_count || 0} Tankers)` : "";
      $("maps-selected-summary").textContent = `${m.country} · Policy ${m.policy_rate_pct}% · 10Y ${m.bond_10y_pct ?? "—"}%${brStr}${aisStr}`;
    }
    card.innerHTML = `
      <div class="item-head" style="border-bottom:1px solid var(--border);padding-bottom:6px">
        <strong style="color:var(--amber);font-size:13px">${A().esc(m.country)}</strong>
        <span class="pill ${m.highlight ? "amber" : ""}">${A().esc(m.region)}</span>
      </div>
      <div class="sheet-kpi-strip" style="grid-template-columns:1fr 1fr;gap:6px;margin:0">
        <div class="sheet-kpi"><div class="sheet-kpi-k">Policy (${A().esc(m.central_bank || m.currency)})</div><div class="sheet-kpi-v">${m.policy_rate_pct}%</div></div>
        <div class="sheet-kpi"><div class="sheet-kpi-k">10Y Sovereign Yield</div><div class="sheet-kpi-v" style="color:#38bdf8">${m.bond_10y_pct ?? "—"}%</div></div>
        <div class="sheet-kpi"><div class="sheet-kpi-k">Real Rate / CPI</div><div class="sheet-kpi-v ${A().clsSign(m.real_rate_pct)}">${m.real_rate_pct >= 0 ? "+" : ""}${m.real_rate_pct}% / ${m.inflation_pct}%</div></div>
        <div class="sheet-kpi"><div class="sheet-kpi-k">GDP Growth</div><div class="sheet-kpi-v pos">${m.gdp_growth_pct}%</div></div>
      </div>
      <div class="item-card" style="margin:0">
        <div class="item-head"><span>Benchmark: <strong>${A().esc(m.benchmark_symbol)}</strong></span><span class="mono ${A().clsSign(m.benchmark_chg_pct)}">${m.benchmark_price ?? "—"} (${m.benchmark_chg_pct >= 0 ? "+" : ""}${m.benchmark_chg_pct}%)</span></div>
        <div class="item-head" style="margin-top:4px"><span>FX Pair: <strong>${A().esc(m.fx_symbol)}</strong></span><span class="mono ${A().clsSign(m.fx_chg_pct)}">${m.fx_price ?? "—"} (${m.fx_chg_pct >= 0 ? "+" : ""}${m.fx_chg_pct}%)</span></div>
      </div>
      <div class="muted mono" style="font-size:10px;line-height:1.4">
        Layer: <strong>${A().esc(pro.mapsLayer.toUpperCase())}</strong> · Wheel to zoom, drag to pan, double-click reset · Click ships/chokepoints to inspect
      </div>
      <div style="display:flex;gap:6px;margin-top:auto">
        <button type="button" class="btn-primary" id="btn-map-open-bench" style="flex:1">Chart ${A().esc(m.benchmark_symbol)}</button>
        <button type="button" class="btn-secondary" id="btn-map-open-fx">FX ${A().esc(m.fx_symbol)}</button>
      </div>`;
    $("btn-map-open-bench")?.addEventListener("click", () => {
      A().switchView("charts");
      loadProChart(m.benchmark_symbol, pro.timeframe);
    });
    $("btn-map-open-fx")?.addEventListener("click", () => {
      A().switchView("charts");
      loadProChart(m.fx_symbol, pro.timeframe);
    });
  }

  function flySatelliteTo(lon, lat, zoom = 9) {
    pro.satView = { lon: Number(lon), lat: Math.max(-72, Math.min(76, Number(lat))), zoom: Math.max(1.8, Math.min(13, Number(zoom))) };
    if (pro.mapsBasemap === "vector") {
      pro.mapsBasemap = "hybrid";
      document.querySelectorAll("#maps-basemap-group .seg-btn").forEach((x) =>
        x.classList.toggle("active", x.getAttribute("data-basemap") === "hybrid")
      );
    }
    renderGlobalMapsSvg();
  }

  function renderTerminalInspector(tm) {
    const card = $("maps-inspector-card");
    if (!card || !tm) return;
    card.innerHTML = `
      <div class="item-head" style="border-bottom:1px solid var(--border);padding-bottom:6px">
        <strong style="color:#facc15;font-size:13px">⛽ ${A().esc(tm.name)}</strong>
        <span class="pill amber">${A().esc(tm.kind)}</span>
      </div>
      <div class="sheet-kpi-strip" style="grid-template-columns:1fr 1fr;gap:6px;margin:0">
        <div class="sheet-kpi"><div class="sheet-kpi-k">Country / Hub</div><div class="sheet-kpi-v">${A().esc(tm.country)}</div></div>
        <div class="sheet-kpi"><div class="sheet-kpi-k">Capacity</div><div class="sheet-kpi-v pos">${A().esc(tm.capacity)}</div></div>
      </div>
      <div class="item-card" style="margin:0">
        <div class="muted" style="font-size:10px">INFRASTRUCTURE INTELLIGENCE</div>
        <div style="font-size:11px;margin-top:3px">${A().esc(tm.note)}</div>
        <div class="mono muted" style="font-size:10px;margin-top:4px">GPS: ${tm.lat}°, ${tm.lon}°</div>
      </div>
      <div style="display:flex;gap:6px;margin-top:auto">
        <button type="button" class="btn-primary" id="btn-tm-sat" style="flex:1">🛰 Satellite Zoom</button>
        <button type="button" class="btn-secondary" id="btn-tm-brent">Chart BRENT</button>
      </div>`;
    $("btn-tm-sat")?.addEventListener("click", () => flySatelliteTo(tm.lon, tm.lat, 12));
    $("btn-tm-brent")?.addEventListener("click", () => { A().switchView("charts"); loadProChart("BRENT", pro.timeframe); });
  }

  function renderChokepointInspector(cp) {
    const card = $("maps-inspector-card");
    if (!card || !cp) return;
    const stCls = cp.status === "DISRUPTION ALERT" ? "red" : cp.status === "ELEVATED WATCH" ? "amber" : "green";
    card.innerHTML = `
      <div class="item-head" style="border-bottom:1px solid var(--border);padding-bottom:6px">
        <strong style="color:var(--amber);font-size:13px">${A().esc(cp.name)}</strong>
        <span class="pill ${stCls}">${A().esc(cp.status)}</span>
      </div>
      <div class="sheet-kpi-strip" style="grid-template-columns:1fr 1fr;gap:6px;margin:0">
        <div class="sheet-kpi"><div class="sheet-kpi-k">Oil / Energy Flow</div><div class="sheet-kpi-v">${cp.oil_flow_mbd} Mb/d</div></div>
        <div class="sheet-kpi"><div class="sheet-kpi-k">Global Share</div><div class="sheet-kpi-v">${cp.global_share_pct}%</div></div>
      </div>
      <div class="item-card" style="margin:0">
        <div class="muted" style="font-size:10px">CARGO MIX</div>
        <div style="font-size:11px;margin-top:2px"><strong>${A().esc(cp.commodities)}</strong></div>
        <div class="muted" style="font-size:10.5px;margin-top:4px">${A().esc(cp.note)}</div>
      </div>
      ${cp.latest_headline ? `<div class="item-card" style="margin:0;border-color:var(--amber)"><div class="muted" style="font-size:10px">LIVE NEWS TRIGGER (${cp.live_news_hits} hits)</div><div style="font-size:11px;margin-top:2px">${A().esc(cp.latest_headline)}</div></div>` : ""}
      <div style="display:flex;gap:6px;margin-top:auto">
        <button type="button" class="btn-primary" id="btn-cp-sat" style="flex:1">🛰 Satellite Zoom</button>
        <button type="button" class="btn-secondary" id="btn-cp-brent">BRENT</button>
        <button type="button" class="btn-secondary" id="btn-cp-wti">WTI</button>
      </div>`;
    $("btn-cp-sat")?.addEventListener("click", () => flySatelliteTo(cp.lon, cp.lat, 10));
    $("btn-cp-brent")?.addEventListener("click", () => { A().switchView("charts"); loadProChart("BRENT", pro.timeframe); });
    $("btn-cp-wti")?.addEventListener("click", () => { A().switchView("charts"); loadProChart("WTI", pro.timeframe); });
  }

  function renderVesselInspector(v) {
    const card = $("maps-inspector-card");
    if (!card || !v) return;
    card.innerHTML = `
      <div class="item-head" style="border-bottom:1px solid var(--border);padding-bottom:6px">
        <strong style="color:${A().esc(v.color || "#f59e0b")};font-size:13px">${A().esc(v.name)}</strong>
        <span class="pill ${v.category === "TANKER" ? "amber" : "green"}">${A().esc(v.sub_class || v.category)}</span>
      </div>
      <div class="sheet-kpi-strip" style="grid-template-columns:1fr 1fr;gap:6px;margin:0">
        <div class="sheet-kpi"><div class="sheet-kpi-k">Speed (SOG)</div><div class="sheet-kpi-v pos">${v.sog_kn} kn</div></div>
        <div class="sheet-kpi"><div class="sheet-kpi-k">Heading (COG)</div><div class="sheet-kpi-v">${v.cog_deg}°</div></div>
        <div class="sheet-kpi"><div class="sheet-kpi-k">Est. Cargo / Cap</div><div class="sheet-kpi-v" style="color:#facc15;font-size:11px">${A().esc(v.est_cargo || "—")}</div></div>
        <div class="sheet-kpi"><div class="sheet-kpi-k">Draught / MMSI</div><div class="sheet-kpi-v mono" style="font-size:10.5px">${v.draught_m}m · ${v.mmsi}</div></div>
      </div>
      <div class="item-card" style="margin:0">
        <div class="item-head"><span>Destination</span><strong class="mono">${A().esc(v.destination || "UNDERWAY")}</strong></div>
        <div class="item-head" style="margin-top:4px"><span>Live GPS</span><span class="mono muted">${v.lat}°, ${v.lon}°</span></div>
        ${v.call_sign ? `<div class="item-head" style="margin-top:4px"><span>Call Sign</span><span class="mono">${A().esc(v.call_sign)}</span></div>` : ""}
        <div class="muted mono" style="font-size:10px;margin-top:4px">Source: Digitraffic Marine Live AIS Telemetry</div>
      </div>
      <div style="display:flex;gap:6px;margin-top:auto">
        <button type="button" class="btn-primary" id="btn-ais-sat" style="flex:1">🛰 Track on Satellite</button>
        <button type="button" class="btn-secondary" id="btn-ais-brent">BRENT</button>
      </div>`;
    $("btn-ais-sat")?.addEventListener("click", () => flySatelliteTo(v.lon, v.lat, 11));
    $("btn-ais-brent")?.addEventListener("click", () => { A().switchView("charts"); loadProChart("BRENT", pro.timeframe); });
  }

  function _mercatorWorldPx(lon, lat, zoom) {
    const scale = 256 * Math.pow(2, zoom);
    const x = ((lon + 180) / 360) * scale;
    const clampedLat = Math.max(-82, Math.min(82, lat));
    const sinLat = Math.sin((clampedLat * Math.PI) / 180);
    const y = (0.5 - Math.log((1 + sinLat) / (1 - sinLat)) / (4 * Math.PI)) * scale;
    return { x, y };
  }

  function _renderSatelliteTiles(containerEl, satView, viewW, viewH) {
    if (!containerEl) return;
    const zInt = Math.max(2, Math.min(13, Math.round(satView.zoom)));
    const scaleRatio = Math.pow(2, satView.zoom - zInt);
    const tilePx = 256 * scaleRatio;
    const nTiles = Math.pow(2, zInt);
    const center = _mercatorWorldPx(satView.lon, satView.lat, satView.zoom);
    const leftPx = center.x - viewW / 2;
    const topPx = center.y - viewH / 2;

    const minTx = Math.floor(leftPx / tilePx) - 1;
    const maxTx = Math.floor((leftPx + viewW) / tilePx) + 1;
    const minTy = Math.max(0, Math.floor(topPx / tilePx) - 1);
    const maxTy = Math.min(nTiles - 1, Math.floor((topPx + viewH) / tilePx) + 1);

    let html = "";
    const showLabels = pro.mapsBasemap === "hybrid";
    for (let ty = minTy; ty <= maxTy; ty++) {
      for (let tx = minTx; tx <= maxTx; tx++) {
        const wrapX = ((tx % nTiles) + nTiles) % nTiles;
        const px = Math.round(tx * tilePx - leftPx);
        const py = Math.round(ty * tilePx - topPx);
        const sz = Math.ceil(tilePx) + 1;
        html += `<img src="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${zInt}/${ty}/${wrapX}" alt="" loading="eager" decoding="async" style="position:absolute;left:${px}px;top:${py}px;width:${sz}px;height:${sz}px;pointer-events:none;user-select:none;filter:brightness(0.84) contrast(1.08) saturate(0.92)" />`;
        if (showLabels) {
          html += `<img src="https://a.basemaps.cartocdn.com/dark_only_labels/${zInt}/${wrapX}/${ty}.png" alt="" loading="eager" decoding="async" style="position:absolute;left:${px}px;top:${py}px;width:${sz}px;height:${sz}px;pointer-events:none;user-select:none;opacity:0.9" />`;
        }
      }
    }
    containerEl.innerHTML = html;
  }

  async function renderGlobalMapsSvg(targetSvgId = "global-maps-svg", targetTipId = "maps-hover-tip") {
    const svg = $(targetSvgId);
    if (!svg || !pro.mapsData) return;
    const isMainMap = targetSvgId === "global-maps-svg";
    const satMode = isMainMap && (pro.mapsBasemap === "hybrid" || pro.mapsBasemap === "satellite");
    const satBox = isMainMap ? $("bmap-sat-tiles") : null;
    if (satBox) satBox.classList.toggle("hidden", !satMode);

    const geo = satMode ? null : await ensureWorldGeo();
    const allMarkers = pro.mapsData.markers || [];
    const byIso = Object.fromEntries(allMarkers.map((m) => [m.iso, m]));
    const byIso3 = Object.fromEntries(allMarkers.filter((m) => m.iso3).map((m) => [m.iso3, m]));
    const euMarker = byIso.EU;
    const mar = pro.mapsData.maritime || {};
    const markers =
      pro.mapsRegion === "ALL" || pro.mapsRegion === "MiddleEast"
        ? allMarkers
        : allMarkers.filter((m) => m.region === pro.mapsRegion);

    const vbMap = {
      ALL: { x: 0, y: 0, w: 1000, h: 480 },
      Africa: { x: 415, y: 155, w: 265, h: 265 },
      MiddleEast: { x: 525, y: 120, w: 210, h: 175 },
      Europe: { x: 455, y: 38, w: 175, h: 140 },
      Americas: { x: 55, y: 45, w: 350, h: 385 },
      "Asia-Pacific": { x: 600, y: 65, w: 360, h: 350 },
    };

    const rectW = Math.max(600, svg.parentElement?.clientWidth || 1000);
    const rectH = Math.max(380, svg.parentElement?.clientHeight || 480);
    let vb = pro.mapsCustomVb || vbMap[pro.mapsRegion] || vbMap.ALL;
    let proj = (lon, lat, fallbackX, fallbackY) => ({ x: fallbackX, y: fallbackY });
    let zoomScale = Math.max(0.28, Math.min(1.0, vb.w / 1000));

    if (satMode) {
      vb = { x: 0, y: 0, w: rectW, h: rectH };
      zoomScale = 1.0;
      _renderSatelliteTiles(satBox, pro.satView, rectW, rectH);
      const centerW = _mercatorWorldPx(pro.satView.lon, pro.satView.lat, pro.satView.zoom);
      proj = (lon, lat) => {
        const pt = _mercatorWorldPx(Number(lon), Number(lat), pro.satView.zoom);
        return { x: pt.x - centerW.x + rectW / 2, y: pt.y - centerW.y + rectH / 2 };
      };
    }
    svg.setAttribute("viewBox", `${vb.x.toFixed(1)} ${vb.y.toFixed(1)} ${vb.w.toFixed(1)} ${vb.h.toFixed(1)}`);

    let out = `<defs>
      <radialGradient id="oceanGlow" cx="54%" cy="50%" r="60%">
        <stop offset="0%" stop-color="#0d1626" />
        <stop offset="100%" stop-color="#05080e" />
      </radialGradient>
      <filter id="amberGlow" x="-40%" y="-40%" width="180%" height="180%">
        <feGaussianBlur stdDeviation="2.5" result="blur" />
        <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
      </filter>
    </defs>`;

    if (!satMode) {
      out += `<rect x="0" y="0" width="1000" height="480" fill="url(#oceanGlow)" />`;
      out += `<g stroke="rgba(148,163,184,0.12)" stroke-width="${(0.55 * zoomScale).toFixed(2)}">`;
      for (let x = 100; x < 1000; x += 100) out += `<line x1="${x}" y1="0" x2="${x}" y2="480" />`;
      for (let y = 60; y < 480; y += 60) out += `<line x1="0" y1="${y}" x2="1000" y2="${y}" />`;
      out += `<line x1="0" y1="281.1" x2="1000" y2="281.1" stroke="rgba(255,153,0,0.28)" stroke-dasharray="4,4" />`;
      out += `</g>`;
      if (geo && Array.isArray(geo.countries)) {
        out += `<g class="map-countries">`;
        geo.countries.forEach((c) => {
          const m = byIso3[c.id] || (EUROZONE_ISO3.has(c.id) ? euMarker : null);
          const isKenya = c.id === "KEN";
          const isSel = m && m.iso === pro.mapsSelectedIso;
          const fill = isKenya && pro.mapsLayer !== "maritime" ? "rgba(255, 153, 0, 0.58)" : _choroplethColor(m, pro.mapsLayer);
          const stroke = isKenya ? "#ff9900" : isSel ? "#ffffff" : "rgba(148, 163, 184, 0.28)";
          const sw = ((isKenya || isSel ? 1.1 : 0.45) * zoomScale).toFixed(2);
          out += `<path class="map-country" data-iso3="${A().esc(c.id)}" data-cname="${A().esc(c.n)}" data-miso="${A().esc(m?.iso || "")}" d="${c.d}" fill="${fill}" stroke="${stroke}" stroke-width="${sw}" />`;
        });
        out += `</g>`;
      }
    }

    const showMaritime = pro.mapsLayer === "maritime";
    const tankerLanes = mar.tanker_corridors || [];
    if (tankerLanes.length) {
      out += `<g fill="none" stroke-linecap="round" opacity="${showMaritime ? "0.88" : "0.24"}">`;
      tankerLanes.forEach((lane) => {
        const wps = lane.waypoints || [];
        const pts = satMode && wps.length
          ? wps.map((wp) => { const p = proj(wp.lon, wp.lat); return `${p.x.toFixed(1)},${p.y.toFixed(1)}`; }).join(" ")
          : (lane.points || []).map((p) => `${p.x},${p.y}`).join(" ");
        if (!pts) return;
        out += `<polyline class="bmap-tanker-lane" points="${pts}" stroke="${A().esc(lane.color || "#f59e0b")}" stroke-width="${((showMaritime ? 2.1 : 1.0) * zoomScale).toFixed(2)}" stroke-dasharray="7,4" />`;
      });
      out += `</g>`;
    }

    // Major Oil Export Terminals & Deep-Water Refineries
    const terminals = mar.oil_terminals || [];
    if (showMaritime && pro.mapFilter.terminals && terminals.length) {
      terminals.forEach((tm, idx) => {
        const p = proj(tm.lon, tm.lat, tm.x, tm.y);
        if (satMode && (p.x < -40 || p.x > rectW + 40 || p.y < -40 || p.y > rectH + 40)) return;
        const sz = (4.2 * zoomScale).toFixed(1);
        out += `<g class="map-terminal" data-tidx="${idx}" style="cursor:pointer">
          <rect x="${(p.x - sz).toFixed(1)}" y="${(p.y - sz).toFixed(1)}" width="${(sz * 2).toFixed(1)}" height="${(sz * 2).toFixed(1)}" rx="1.2" fill="#facc15" stroke="#05080e" stroke-width="${(0.9 * zoomScale).toFixed(2)}" />
          <text x="${(p.x + 6.5 * zoomScale).toFixed(1)}" y="${(p.y - 3 * zoomScale).toFixed(1)}" fill="#fef08a" font-size="${(8.2 * zoomScale).toFixed(1)}" font-weight="700" font-family="var(--font-mono)" style="text-shadow:0 1px 3px #000">${A().esc(tm.name.split(" ")[0])}</text>
        </g>`;
      });
    }

    // Live Maritime Chokepoints
    const cps = mar.chokepoints || [];
    if (showMaritime && cps.length) {
      cps.forEach((cp, idx) => {
        const p = proj(cp.lon, cp.lat, cp.x, cp.y);
        if (satMode && (p.x < -60 || p.x > rectW + 60 || p.y < -60 || p.y > rectH + 60)) return;
        const col = cp.status === "DISRUPTION ALERT" ? "#ef4444" : cp.status === "ELEVATED WATCH" ? "#f59e0b" : "#00d26a";
        const rO = (10.5 * zoomScale).toFixed(1);
        const fs = (9.0 * zoomScale).toFixed(1);
        out += `<g class="map-chokepoint" data-cpidx="${idx}" style="cursor:pointer">
          <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${rO}" fill="${col}" opacity="0.28" />
          <polygon points="${p.x.toFixed(1)},${(p.y - 4.8 * zoomScale).toFixed(1)} ${(p.x + 4.8 * zoomScale).toFixed(1)},${p.y.toFixed(1)} ${p.x.toFixed(1)},${(p.y + 4.8 * zoomScale).toFixed(1)} ${(p.x - 4.8 * zoomScale).toFixed(1)},${p.y.toFixed(1)}" fill="${col}" stroke="#05080e" stroke-width="${(1.0 * zoomScale).toFixed(2)}" />
          <text x="${(p.x + 7 * zoomScale).toFixed(1)}" y="${(p.y + 3 * zoomScale).toFixed(1)}" fill="#ffffff" font-size="${fs}" font-weight="800" font-family="var(--font-mono)" style="text-shadow:0 1px 3px #000">${A().esc(cp.name.replace("Strait of ", "").replace("Port of ", ""))} (${cp.oil_flow_mbd}M)</text>
        </g>`;
      });
    }

    // Live AIS Vessels (Oil Tankers + Container Ships + Wake Trails + Heading Arrows!)
    const ships = mar.ais_vessels || [];
    if (showMaritime && ships.length) {
      ships.forEach((v, idx) => {
        if (v.category === "TANKER" && !pro.mapFilter.tankers) return;
        if ((v.category === "CONTAINER" || v.category === "CARGO") && !pro.mapFilter.containers) return;
        const p = proj(v.lon, v.lat, v.x, v.y);
        if (satMode && (p.x < -30 || p.x > rectW + 30 || p.y < -30 || p.y > rectH + 30)) return;
        const p0 = v.prev_lon != null ? proj(v.prev_lon, v.prev_lat, v.px0, v.py0) : p;
        const sz = ((v.category === "TANKER" ? 4.4 : 3.7) * zoomScale).toFixed(1);
        out += `<g class="map-vessel" data-vidx="${idx}" style="cursor:pointer">
          <line x1="${p0.x.toFixed(1)}" y1="${p0.y.toFixed(1)}" x2="${p.x.toFixed(1)}" y2="${p.y.toFixed(1)}" stroke="${A().esc(v.color || "#f59e0b")}" stroke-width="${(1.3 * zoomScale).toFixed(2)}" opacity="0.65" stroke-dasharray="2,2" />
          <g transform="translate(${p.x.toFixed(1)},${p.y.toFixed(1)}) rotate(${Number(v.cog_deg || 0).toFixed(0)})">
            <polygon points="0,-${sz} ${(sz * 0.72).toFixed(1)},${sz} 0,${(sz * 0.45).toFixed(1)} -${(sz * 0.72).toFixed(1)},${sz}" fill="${A().esc(v.color || "#f59e0b")}" stroke="#05080e" stroke-width="${(0.7 * zoomScale).toFixed(2)}" />
          </g>
          ${satMode && pro.satView.zoom >= 7 ? `<text x="${(p.x + 6).toFixed(1)}" y="${(p.y + 3).toFixed(1)}" fill="${A().esc(v.color)}" font-size="8.2" font-weight="700" font-family="var(--font-mono)" style="text-shadow:0 1px 3px #000">${A().esc(v.name.slice(0, 14))}</text>` : ""}
        </g>`;
      });
    }

    // Country Macro / Yields / FX / Equity Pins
    const metricLabel = (m) => {
      if (pro.mapsLayer === "yield10y") return `${m.bond_10y_pct ?? "—"}%`;
      if (pro.mapsLayer === "fx") return `${m.fx_chg_pct >= 0 ? "+" : ""}${m.fx_chg_pct}%`;
      if (pro.mapsLayer === "real") return `${m.real_rate_pct >= 0 ? "+" : ""}${m.real_rate_pct}%`;
      if (pro.mapsLayer === "equity") return `${m.benchmark_chg_pct >= 0 ? "+" : ""}${m.benchmark_chg_pct}%`;
      if (pro.mapsLayer === "gdp") return `${m.gdp_growth_pct}%`;
      return `${m.policy_rate_pct}%`;
    };

    if (!showMaritime) {
      const visibleMarkers = pro.mapsRegion === "ALL" ? markers.filter((m) => !["TZ", "UG", "GH", "MA"].includes(m.iso)) : markers;
      visibleMarkers.forEach((m) => {
        const p = proj(m.lon, m.lat, m.x, m.y);
        const sel = m.iso === pro.mapsSelectedIso;
        const col = m.highlight ? "#ff9900" : Number(m.benchmark_chg_pct || 0) >= 0 ? "#00d26a" : "#ff3b30";
        const [ox, oy] = MAP_LABEL_OFFSETS[m.iso] || [10, -4];
        const lx = p.x + ox * zoomScale;
        const ly = p.y + oy * zoomScale;
        const rOuter = (sel ? 11 : m.highlight ? 9.5 : 6.8) * zoomScale;
        const rInner = (sel ? 4.8 : m.highlight ? 4.2 : 3.2) * zoomScale;
        out += `<g class="map-pin" data-iso="${A().esc(m.iso)}" data-sym="${A().esc(m.benchmark_symbol)}" style="cursor:pointer">
          <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${rOuter.toFixed(1)}" fill="${col}" opacity="0.35" />
          <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${rInner.toFixed(1)}" fill="${col}" stroke="${sel ? "#ffffff" : "#070a10"}" stroke-width="1.1" />
          <text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" fill="${m.highlight || sel ? "#ff9900" : "#ffffff"}" font-size="${(9.2 * zoomScale).toFixed(1)}" font-weight="800" font-family="var(--font-mono)" style="text-shadow:0 1px 3px #000">${A().esc(m.iso)} ${A().esc(metricLabel(m))}</text>
          <text x="${lx.toFixed(1)}" y="${(ly + 9 * zoomScale).toFixed(1)}" fill="#cbd5e1" font-size="${(7.8 * zoomScale).toFixed(1)}" font-family="var(--font-mono)" style="text-shadow:0 1px 3px #000">${A().esc(pro.mapsLayer === "fx" ? m.fx_symbol : m.benchmark_symbol)}</text>
        </g>`;
      });
    }

    // Bottom Live Maritime & Satellite Telemetry HUD Bar
    if (showMaritime) {
      const eq = mar.energy_quotes || {};
      const lx = vb.x + vb.w * 0.012;
      const ly = vb.y + vb.h - vb.h * 0.078;
      const lH = Math.max(20, vb.h * 0.056);
      const lW = Math.min(vb.w * 0.96, satMode ? 760 : vb.w * 0.78);
      const fsz = satMode ? "10.2" : (8.8 * zoomScale).toFixed(1);
      const satTxt = satMode ? `🛰 SAT z=${pro.satView.zoom.toFixed(1)} · ` : "";
      const legendTxt = `${satTxt}LIVE AIS: ${ships.length} ships (${mar.tanker_count || 0} Oil Tankers · ${mar.container_count || 0} Containers) · ${terminals.length} Oil Terminals · BRENT $${eq.BRENT?.price ?? "—"} · WTI $${eq.WTI?.price ?? "—"}`;
      out += `<g pointer-events="none">
        <rect x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" width="${lW.toFixed(1)}" height="${lH.toFixed(1)}" rx="3" fill="rgba(5,8,14,0.88)" stroke="rgba(255,153,0,0.55)" stroke-width="0.9" />
        <text x="${(lx + 9).toFixed(1)}" y="${(ly + lH * 0.67).toFixed(1)}" fill="#fbbf24" font-size="${fsz}" font-weight="700" font-family="var(--font-mono)">${A().esc(legendTxt)}</text>
      </g>`;
    }

    svg.innerHTML = out;

    const tip = $(targetTipId);
    const showMapTip = (e, html) => {
      if (!tip) return;
      const rect = svg.getBoundingClientRect();
      tip.classList.remove("hidden");
      tip.innerHTML = html;
      tip.style.left = `${Math.min(rect.width - 220, Math.max(8, e.clientX - rect.left + 12))}px`;
      tip.style.top = `${Math.max(8, Math.min(rect.height - 95, e.clientY - rect.top - 10))}px`;
    };

    svg.querySelectorAll(".map-country").forEach((el) => {
      el.addEventListener("pointerenter", (e) => {
        const cname = el.getAttribute("data-cname") || "";
        const miso = el.getAttribute("data-miso") || "";
        const m = miso ? byIso[miso] : null;
        showMapTip(
          e,
          m
            ? `<div class="tt-head"><span>${A().esc(m.country)}</span><span class="mono">${A().esc(m.currency)}</span></div>
               <div class="tt-row"><span>Policy / 10Y Bond</span><strong>${m.policy_rate_pct}% / ${m.bond_10y_pct ?? "—"}%</strong></div>
               <div class="tt-row"><span>FX / Equity 1D</span><strong>${m.fx_chg_pct >= 0 ? "+" : ""}${m.fx_chg_pct}% / ${m.benchmark_chg_pct >= 0 ? "+" : ""}${m.benchmark_chg_pct}%</strong></div>`
            : `<div class="tt-head"><span>${A().esc(cname)}</span><span class="mono muted">${A().esc(el.getAttribute("data-iso3"))}</span></div>`
        );
      });
      el.addEventListener("pointerleave", () => tip?.classList.add("hidden"));
      el.addEventListener("click", () => {
        const miso = el.getAttribute("data-miso");
        if (miso && byIso[miso]) { renderMapsInspector(byIso[miso]); renderGlobalMapsSvg(targetSvgId, targetTipId); }
      });
    });

    svg.querySelectorAll(".map-terminal").forEach((el) => {
      const tm = terminals[Number(el.getAttribute("data-tidx"))];
      if (!tm) return;
      el.addEventListener("pointerenter", (e) => {
        showMapTip(
          e,
          `<div class="tt-head"><span>⛽ ${A().esc(tm.name)}</span><span class="mono" style="color:#facc15">${A().esc(tm.capacity)}</span></div>
           <div class="tt-row"><span>Hub</span><strong>${A().esc(tm.country)} (${A().esc(tm.kind)})</strong></div>`
        );
      });
      el.addEventListener("pointerleave", () => tip?.classList.add("hidden"));
      el.addEventListener("click", () => renderTerminalInspector(tm));
    });

    svg.querySelectorAll(".map-chokepoint").forEach((el) => {
      const cp = cps[Number(el.getAttribute("data-cpidx"))];
      if (!cp) return;
      el.addEventListener("pointerenter", (e) => {
        showMapTip(
          e,
          `<div class="tt-head"><span>${A().esc(cp.name)}</span><span class="mono">${A().esc(cp.status)}</span></div>
           <div class="tt-row"><span>Oil Flow / Share</span><strong>${cp.oil_flow_mbd} Mb/d (${cp.global_share_pct}%)</strong></div>
           <div class="tt-row"><span>Cargo</span><strong>${A().esc(cp.commodities.slice(0, 34))}</strong></div>`
        );
      });
      el.addEventListener("pointerleave", () => tip?.classList.add("hidden"));
      el.addEventListener("click", () => renderChokepointInspector(cp));
    });

    svg.querySelectorAll(".map-vessel").forEach((el) => {
      const v = ships[Number(el.getAttribute("data-vidx"))];
      if (!v) return;
      el.addEventListener("pointerenter", (e) => {
        showMapTip(
          e,
          `<div class="tt-head"><span>${A().esc(v.name)}</span><span class="mono" style="color:${A().esc(v.color)}">${A().esc(v.sub_class || v.category)}</span></div>
           <div class="tt-row"><span>Speed / Heading</span><strong>${v.sog_kn} kn · ${v.cog_deg}°</strong></div>
           <div class="tt-row"><span>Est. Cargo / Dest</span><strong>${A().esc(v.est_cargo || "—")} → ${A().esc(v.destination || "UNDERWAY")}</strong></div>`
        );
      });
      el.addEventListener("pointerleave", () => tip?.classList.add("hidden"));
      el.addEventListener("click", () => renderVesselInspector(v));
    });

    svg.querySelectorAll(".map-pin").forEach((pin) => {
      const iso = pin.getAttribute("data-iso");
      const m = byIso[iso];
      if (!m) return;
      pin.addEventListener("click", () => { renderMapsInspector(m); renderGlobalMapsSvg(targetSvgId, targetTipId); });
      pin.addEventListener("dblclick", () => { A().switchView("charts"); loadProChart(m.benchmark_symbol, pro.timeframe); });
    });

    // Interactive Wheel Zoom + Drag Pan + Double-Click Reset (works on BOTH Satellite WebMercator AND Vector!)
    if (isMainMap && !svg.dataset.bmapZoomBound) {
      svg.dataset.bmapZoomBound = "1";
      svg.style.cursor = "grab";
      let mapDrag = null;
      svg.addEventListener(
        "wheel",
        (e) => {
          e.preventDefault();
          if (pro.mapsBasemap === "hybrid" || pro.mapsBasemap === "satellite") {
            const dz = e.deltaY > 0 ? -0.55 : 0.65;
            pro.satView.zoom = Math.max(1.8, Math.min(13.0, pro.satView.zoom + dz));
            renderGlobalMapsSvg();
            return;
          }
          const cur = pro.mapsCustomVb || vbMap[pro.mapsRegion] || vbMap.ALL;
          const rect = svg.getBoundingClientRect();
          const fx = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(rect.width, 1)));
          const fy = Math.max(0, Math.min(1, (e.clientY - rect.top) / Math.max(rect.height, 1)));
          const factor = e.deltaY > 0 ? 1.22 : 0.8;
          const nw = Math.max(120, Math.min(1000, cur.w * factor));
          const nh = Math.max(58, Math.min(480, cur.h * factor));
          let nx = Math.max(0, Math.min(1000 - nw, cur.x + (cur.w - nw) * fx));
          let ny = Math.max(0, Math.min(480 - nh, cur.y + (cur.h - nh) * fy));
          pro.mapsCustomVb = { x: nx, y: ny, w: nw, h: nh };
          renderGlobalMapsSvg();
        },
        { passive: false }
      );
      svg.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return;
        const isSat = pro.mapsBasemap === "hybrid" || pro.mapsBasemap === "satellite";
        const cur = pro.mapsCustomVb || vbMap[pro.mapsRegion] || vbMap.ALL;
        mapDrag = { isSat, x0: e.clientX, y0: e.clientY, vb: { ...cur }, sat0: { ...pro.satView }, didMove: false };
        svg.style.cursor = "grabbing";
      });
      window.addEventListener("pointermove", (e) => {
        if (!mapDrag) return;
        if (Math.abs(e.clientX - mapDrag.x0) + Math.abs(e.clientY - mapDrag.y0) < 4) return;
        mapDrag.didMove = true;
        if (mapDrag.isSat) {
          const degPerPx = 360 / (256 * Math.pow(2, mapDrag.sat0.zoom));
          const dLon = -(e.clientX - mapDrag.x0) * degPerPx;
          const cosLat = Math.max(0.25, Math.cos((mapDrag.sat0.lat * Math.PI) / 180));
          const dLat = (e.clientY - mapDrag.y0) * degPerPx * cosLat;
          pro.satView.lon = ((mapDrag.sat0.lon + dLon + 540) % 360) - 180;
          pro.satView.lat = Math.max(-72, Math.min(76, mapDrag.sat0.lat + dLat));
          renderGlobalMapsSvg();
          return;
        }
        const rect = svg.getBoundingClientRect();
        const dx = ((e.clientX - mapDrag.x0) / Math.max(rect.width, 1)) * mapDrag.vb.w;
        const dy = ((e.clientY - mapDrag.y0) / Math.max(rect.height, 1)) * mapDrag.vb.h;
        const nx = Math.max(0, Math.min(1000 - mapDrag.vb.w, mapDrag.vb.x - dx));
        const ny = Math.max(0, Math.min(480 - mapDrag.vb.h, mapDrag.vb.y - dy));
        pro.mapsCustomVb = { x: nx, y: ny, w: mapDrag.vb.w, h: mapDrag.vb.h };
        svg.setAttribute("viewBox", `${nx.toFixed(1)} ${ny.toFixed(1)} ${mapDrag.vb.w.toFixed(1)} ${mapDrag.vb.h.toFixed(1)}`);
      });
      window.addEventListener("pointerup", () => {
        if (!mapDrag) return;
        const wasDrag = mapDrag.didMove && !mapDrag.isSat;
        mapDrag = null;
        svg.style.cursor = "grab";
        if (wasDrag) renderGlobalMapsSvg();
      });
      svg.addEventListener("dblclick", () => {
        pro.mapsCustomVb = null;
        pro.mapsRegion = "ALL";
        pro.satView = { lon: 20.0, lat: 18.0, zoom: 2.2 };
        document.querySelectorAll("#maps-region-group .seg-btn").forEach((x) => x.classList.toggle("active", x.getAttribute("data-reg") === "ALL"));
        renderGlobalMapsSvg();
        A().toast("BMAP satellite & zoom reset");
      });
    }

    const activeM = byIso[pro.mapsSelectedIso] || allMarkers[0];
    if (activeM && isMainMap && !showMaritime) renderMapsInspector(activeM);
    else if (showMaritime && isMainMap && cps.length && $("maps-inspector-card")?.textContent?.includes("Click any")) {
      renderChokepointInspector(cps[0]);
    }
  }

  async function loadGlobalMaps() {
    const svg = $("global-maps-svg");
    if (!svg) return;
    try {
      const res = await A().api("/api/terminal/maps");
      pro.mapsData = res.maps;
      await renderGlobalMapsSvg();
    } catch (err) {
      A().toast(`Maps error: ${err.message}`);
    }
  }

  function renderRmsNotes(notes) {
    const el = $("rms-notes-list");
    if (!el) return;
    el.innerHTML = notes.length
      ? notes
          .map(
            (n) => `<div class="item-card">
              <div class="item-head">
                <span><span class="pill ${n.stance === "BULLISH" ? "green" : n.stance === "BEARISH" ? "red" : "amber"}">${A().esc(n.stance)}</span> <strong>${A().esc(n.ticker)}</strong> — ${A().esc(n.title)}</span>
                <button type="button" class="btn-secondary btn-del-rms" data-id="${A().esc(n.note_id)}" style="padding:2px 6px;font-size:10px">Delete</button>
              </div>
              <div class="muted" style="margin:4px 0">${A().esc(n.thesis)}</div>
              <div class="mono muted" style="font-size:10.5px">
                Conviction: ${A().esc(n.conviction)} · ${A().esc(n.horizon)}
                ${n.live_price != null ? ` · Live ${n.live_price}` : ""}
                ${n.target_price != null ? ` · Target ${n.target_price}` : ""}
                ${n.upside_to_target_pct != null ? ` (<span class="${A().clsSign(n.upside_to_target_pct)}">${n.upside_to_target_pct >= 0 ? "+" : ""}${n.upside_to_target_pct}%</span>)` : ""}
              </div>
            </div>`
          )
          .join("")
      : `<div class="muted">No matching RMS research notes. Click "+ New Thesis" to author one.</div>`;

    el.querySelectorAll(".btn-del-rms").forEach((b) =>
      b.addEventListener("click", async () => {
        await A().api(`/api/terminal/rms/notes/${encodeURIComponent(b.getAttribute("data-id"))}`, { method: "DELETE" });
        A().toast("Research note deleted");
        loadResearchView(pro.biCategory);
      })
    );
  }

  // ==================== QUANT LAB (BQNT / DUCKDB / GARCH / MAC3 / BACKTEST) ====================
  async function loadQuantLab() {
    try {
      const [whRes, prRes, gRes, mRes] = await Promise.all([
        A().api("/api/terminal/warehouse"),
        A().api("/api/terminal/bquant/presets"),
        A().api("/api/terminal/bquant/garch"),
        A().api("/api/terminal/bquant/mac3"),
      ]);
      pro.quantLoaded = true;
      const st = whRes.status || {};
      const garch = gRes.garch || {};
      const mac3 = mRes.mac3 || {};

      if ($("quant-warehouse-ribbon")) {
        const pcaTop = (mac3.pca_explained_variance_pct || []).slice(0, 3).join("% / ");
        $("quant-warehouse-ribbon").innerHTML = `
          <div class="kpi-cell"><div class="kpi-label">Warehouse Engine</div><div class="kpi-val pos">${A().esc((st.engine || "parquet").toUpperCase())}</div><div class="kpi-sub">DuckDB ${A().esc(st.duckdb_version || "—")} · PyArrow ${A().esc(st.pyarrow_version || "—")}</div></div>
          <div class="kpi-cell"><div class="kpi-label">Parquet Datasets</div><div class="kpi-val">${st.dataset_files ?? 0}</div><div class="kpi-sub">${st.total_bars ?? 0} OHLCV bars · ${st.disk_kb ?? 0} KB</div></div>
          <div class="kpi-cell"><div class="kpi-label">MAC3 PCA Top-3 Factors</div><div class="kpi-val">${pcaTop ? pcaTop + "%" : "—"}</div><div class="kpi-sub">Shrinkage λ = ${mac3.shrinkage_lambda ?? 0.25}</div></div>
          <div class="kpi-cell"><div class="kpi-label">GARCH Tracked Assets</div><div class="kpi-val">${(garch.assets || []).length}</div><div class="kpi-sub">1-Step Variance Forecast</div></div>
          <div class="kpi-cell"><div class="kpi-label">Concentration Alerts</div><div class="kpi-val ${(mac3.unintended_bets || []).length ? "warn" : "pos"}">${(mac3.unintended_bets || []).length}</div><div class="kpi-sub">Pairs with |ρ| ≥ 0.60</div></div>
        `;
      }

      const chipsEl = $("bql-preset-chips");
      if (chipsEl) {
        chipsEl.innerHTML = (prRes.presets || [])
          .map((p) => `<button type="button" class="cmd-chip" data-bql="${A().esc(p.query)}">${A().esc(p.name)}</button>`)
          .join("");
        chipsEl.querySelectorAll(".cmd-chip").forEach((c) =>
          c.addEventListener("click", () => {
            const q = c.getAttribute("data-bql");
            if ($("bql-query-input")) $("bql-query-input").value = q;
            runBqlQuery(q);
          })
        );
      }

      if ($("quant-garch-body")) {
        $("quant-garch-body").innerHTML = (garch.assets || [])
          .map(
            (a) => `<tr class="clickable-row" data-sym="${A().esc(a.symbol)}">
              <td><strong>${A().esc(a.symbol)}</strong>${a.mle_calibrated ? ` <span class="pill" style="font-size:9px;padding:1px 4px">MLE</span>` : ""}</td>
              <td class="num mono">${a.current_ann_vol_pct}%</td>
              <td class="num mono" title="5-step: ${a.forecast_5step_ann_vol_pct ?? "—"}% · 20-step: ${a.forecast_20step_ann_vol_pct ?? "—"}%"><strong>${a.forecast_1step_ann_vol_pct}%</strong></td>
              <td class="num mono muted">${a.long_run_ann_vol_pct}%</td>
              <td class="num mono muted">${a.persistence}</td>
              <td class="num mono pos">${a.recommended_vol_scalar}x</td>
              <td><span class="pill ${a.vol_regime === "ELEVATED_VOL" ? "red" : a.vol_regime === "COMPRESSED_VOL" ? "green" : ""}">${A().esc(a.vol_regime)}</span></td>
            </tr>`
          )
          .join("");
        $("quant-garch-body")
          .querySelectorAll("tr[data-sym]")
          .forEach((tr) =>
            tr.addEventListener("click", () => {
              const sym = tr.getAttribute("data-sym");
              if (sym) window.JervisTerminalPro?.openChartSymbol?.(sym);
            })
          );
      }

      if ($("quant-mac3-term-strip")) {
        $("quant-mac3-term-strip").innerHTML = (mac3.term_structure || [])
          .map(
            (t) => `<div class="sheet-kpi"><div class="sheet-kpi-k">${A().esc(t.horizon)} Risk</div><div class="sheet-kpi-v">VaR ${t.var_95_pct}%</div><div class="muted mono" style="font-size:10px">CVaR ${t.cvar_95_pct}% · Vol ${t.horizon_vol_pct}%</div></div>`
          )
          .join("");
      }

      if ($("quant-mac3-factors-body")) {
        $("quant-mac3-factors-body").innerHTML = (mac3.factor_exposures || [])
          .map(
            (f) => `<tr>
              <td><strong>${A().esc(f.symbol)}</strong></td>
              <td><span class="pill">${A().esc(f.dominant_factor)}</span></td>
              <td class="num mono">${f.systematic_risk_pct}%</td>
              <td class="num mono muted">${f.idiosyncratic_risk_pct}%</td>
              <td class="num mono">${f.betas?.USD_FACTOR ?? 0}</td>
              <td class="num mono">${f.betas?.EQUITY_RISK_ON ?? 0}</td>
            </tr>`
          )
          .join("");
      }

      if (!pro.bqlLast) await runBqlQuery($("bql-query-input")?.value || "");
      if (!pro.btLast) await runQuantBacktest();
      await Promise.all([loadQuantMathSuite(), runMlForecast(), runPortfolioOpt(), runOvmePrice(), runYasPrice(), refreshExperimentLedger(), loadEdgarFundamentals()]);
    } catch (err) {
      A().toast(`Quant Lab error: ${err.message}`);
    }
  }

  async function loadQuantMathSuite() {
    try {
      const res = await A().api("/api/terminal/quant/math-suite?timeframe=H1");
      const pca = res.portfolio_pca_var || {};
      const sf = res.execution_shortfall || {};
      if ($("quant-pca-strip")) {
        $("quant-pca-strip").innerHTML = `
          <div class="sheet-kpi"><div class="sheet-kpi-k">Ledoit-Wolf Shrinkage δ</div><div class="sheet-kpi-v">${pca.available ? pca.shrinkage_delta : "—"}</div><div class="muted mono" style="font-size:10px">Cond # ${pca.condition_number_raw ?? "—"} → ${pca.condition_number_shrunk ?? "—"}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">PC1 Dominance</div><div class="sheet-kpi-v ${Number(pca.pc1_dominance_pct || 0) >= 65 ? "warn" : "pos"}">${pca.available ? pca.pc1_dominance_pct + "%" : "—"}</div><div class="muted mono" style="font-size:10px">Top eigenfactor share</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">95% / 99% ES (CVaR)</div><div class="sheet-kpi-v">${pca.available ? `$${pca.es_95_usd} / $${pca.es_99_usd}` : "—"}</div><div class="muted mono" style="font-size:10px">VaR95 $${pca.var_95_usd ?? "—"} · Vol Drag ${pca.vol_drag_growth_ann_pct ?? "—"}%</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Execution Shortfall</div><div class="sheet-kpi-v">${sf.available ? `${sf.avg_cost_bps} bps` : "0 trades"}</div><div class="muted mono" style="font-size:10px">Comm $${sf.total_commission_usd ?? 0} · Leakage ${sf.edge_leakage_pct_of_gross ?? 0}%</div></div>
        `;
      }
      if ($("quant-hmm-body")) {
        const rows = res.hmm_regimes || [];
        $("quant-hmm-body").innerHTML = rows.length
          ? rows
              .map(
                (r) => `<tr>
                  <td><strong>${A().esc(r.symbol)}</strong></td>
                  <td><span class="pill ${r.hmm_state === "STRESS" ? "red" : r.hmm_state === "CALM" ? "green" : "amber"}">${A().esc(r.hmm_state)}</span></td>
                  <td class="num mono pos">${r.calm_prob_pct}%</td>
                  <td class="num mono ${r.stress_prob_pct >= 55 ? "neg" : "muted"}">${r.stress_prob_pct}%</td>
                  <td class="num mono muted">${r.expected_duration_bars}b</td>
                  <td class="mono muted" style="font-size:10px">${A().esc(r.regime)}</td>
                </tr>`
              )
              .join("")
          : `<tr><td colspan="6" class="muted" style="text-align:center;padding:8px">Warming up HMM bars…</td></tr>`;
      }
      if ($("quant-coint-body")) {
        const pairs = res.cointegration?.pairs || [];
        $("quant-coint-body").innerHTML = pairs.length
          ? pairs
              .map(
                (p) => `<tr>
                  <td class="mono"><strong>${A().esc(p.pair)}</strong></td>
                  <td class="num mono">${p.hedge_beta}</td>
                  <td class="num mono ${p.cointegrated_5pct ? "pos" : "muted"}">${p.adf_stat}</td>
                  <td class="num mono">${p.half_life_bars != null ? p.half_life_bars + "b" : "∞"}</td>
                  <td class="num mono ${Math.abs(Number(p.spread_zscore || 0)) >= 2 ? "warn" : ""}">${p.spread_zscore >= 0 ? "+" : ""}${p.spread_zscore}σ</td>
                  <td><span class="pill ${p.regime === "COINTEGRATED_MR" ? "green" : p.regime === "WEAK_MR" ? "amber" : ""}">${A().esc(p.regime)}</span></td>
                </tr>`
              )
              .join("")
          : `<tr><td colspan="6" class="muted" style="text-align:center;padding:8px">Need ≥30 aligned bars per pair</td></tr>`;
      }
      if ($("quant-edge-body")) {
        const bots = res.bot_edge_significance || [];
        $("quant-edge-body").innerHTML = bots.length
          ? bots
              .map(
                (b) => `<tr>
                  <td class="mono"><strong>${A().esc(b.bot_id)}</strong></td>
                  <td class="num mono">${b.n_trades}</td>
                  <td class="num mono ${Number(b.expectancy_r || 0) >= 0 ? "pos" : "neg"}">${b.available ? `${b.expectancy_r >= 0 ? "+" : ""}${b.expectancy_r}R` : "—"}</td>
                  <td class="num mono ${Number(b.t_stat || 0) >= 2 ? "pos" : ""}">${b.available ? b.t_stat : "—"}</td>
                  <td class="num mono muted">${b.available ? b.p_value : "—"}</td>
                  <td class="num mono muted">${b.available ? b.trades_for_95pct_sig : "—"}</td>
                  <td class="num mono">${b.available ? b.deflated_sharpe_prob + "%" : "—"}</td>
                  <td class="num mono pos">${b.available ? b.quarter_kelly_pct + "%" : "—"}</td>
                  <td class="num mono ${Number(b.ruin_prob_pct || 0) >= 15 ? "neg" : "pos"}">${b.available ? b.ruin_prob_pct + "%" : "—"}</td>
                  <td><span class="pill ${b.verdict === "STATISTICALLY_SIGNIFICANT" ? "green" : b.verdict === "PROMISING_COLLECTING" ? "amber" : ""}">${A().esc(b.verdict)}</span></td>
                </tr>`
              )
              .join("")
          : `<tr><td colspan="10" class="muted" style="text-align:center;padding:8px">Collecting live closed trades…</td></tr>`;
      }
    } catch (err) {
      A().toast(`Quant Math Suite error: ${err.message}`);
    }
  }

  async function runMlForecast() {
    try {
      const res = await A().api("/api/terminal/quant/ml-forecast", {
        method: "POST",
        body: JSON.stringify({ symbol: $("ml-symbol")?.value || "EURUSD", timeframe: $("ml-tf")?.value || "H1" }),
      });
      const f = res.forecast;
      if ($("quant-ml-kpis")) {
        $("quant-ml-kpis").innerHTML = `
          <div class="sheet-kpi"><div class="sheet-kpi-k">Model</div><div class="sheet-kpi-v">${A().esc(f.model)}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Next-Bar Up Prob</div><div class="sheet-kpi-v ${f.next_bar_prob_up_pct >= 52 ? "pos" : f.next_bar_prob_up_pct <= 48 ? "neg" : ""}">${f.next_bar_prob_up_pct}%</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">OOS Accuracy</div><div class="sheet-kpi-v">${f.oos_accuracy_pct}% (${f.oos_samples}b)</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Signal / Sharpe</div><div class="sheet-kpi-v">${A().esc(f.signal)} · ${f.oos_signal_sharpe}</div></div>
        `;
      }
      if ($("quant-ml-feats-body")) {
        $("quant-ml-feats-body").innerHTML = (f.feature_importance || [])
          .slice(0, 6)
          .map((x) => `<tr><td class="mono">${A().esc(x.feature)}</td><td class="num mono ${A().clsSign(x.corr_to_next_ret)}">${x.corr_to_next_ret >= 0 ? "+" : ""}${x.corr_to_next_ret}</td></tr>`)
          .join("");
      }
      refreshExperimentLedger();
    } catch (err) {
      A().toast(`ML error: ${err.message}`);
    }
  }

  async function runPortfolioOpt() {
    try {
      const uni = $("opt-universe")?.value || "KENYA_NSE";
      const syms =
        uni === "KENYA_NSE"
          ? ["SCOM", "EQTY", "KCB", "EABL", "SCBK", "COOP", "KEGN", "XAUUSD", "BTCUSDT"]
          : ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "NAS100", "BTCUSDT", "SCOM", "EQTY"];
      const res = await A().api("/api/terminal/quant/optimize", {
        method: "POST",
        body: JSON.stringify({
          symbols: syms,
          objective: $("opt-objective")?.value || "MIN_CVAR",
          max_weight_pct: Number($("opt-maxw")?.value || 35),
        }),
      });
      const o = res.optimization;
      const om = o.optimized_metrics || {};
      const em = o.equal_weight_metrics || {};
      if ($("quant-opt-kpis")) {
        $("quant-opt-kpis").innerHTML = `
          <div class="sheet-kpi"><div class="sheet-kpi-k">Solver</div><div class="sheet-kpi-v">${A().esc(o.objective)}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Opt Sharpe</div><div class="sheet-kpi-v pos">${om.sharpe} (Eq ${em.sharpe})</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">95% 1D CVaR</div><div class="sheet-kpi-v">${om.cvar_95_1d_pct}% (Eq ${em.cvar_95_1d_pct}%)</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Ann Vol</div><div class="sheet-kpi-v">${om.annualized_vol_pct}%</div></div>
        `;
      }
      if ($("quant-opt-body")) {
        $("quant-opt-body").innerHTML = (o.allocations || [])
          .map((a) => `<tr><td><strong>${A().esc(a.symbol)}</strong></td><td class="num mono pos"><strong>${a.weight_pct}%</strong></td><td class="num mono muted">${a.equal_weight_pct}%</td><td class="num mono muted">${a.ann_vol_pct}%</td></tr>`)
          .join("");
      }
      refreshExperimentLedger();
    } catch (err) {
      A().toast(`OPT error: ${err.message}`);
    }
  }

  async function runOvmePrice() {
    try {
      const res = await A().api("/api/terminal/quant/ovme", {
        method: "POST",
        body: JSON.stringify({
          option_type: $("ovme-type")?.value || "CALL",
          spot: Number($("ovme-spot")?.value || 2645),
          strike: Number($("ovme-strike")?.value || 2650),
          days_to_expiry: Number($("ovme-days")?.value || 30),
          vol_pct: Number($("ovme-vol")?.value || 18),
        }),
      });
      const p = res.pricing;
      const g = p.greeks || {};
      if ($("quant-ovme-out")) {
        $("quant-ovme-out").innerHTML = `
          <div class="sheet-kpi"><div class="sheet-kpi-k">${A().esc(p.option_type)} Price</div><div class="sheet-kpi-v pos">${p.theoretical_price}</div><div class="muted mono" style="font-size:10px">BE ${p.breakeven} · ${A().esc(p.moneyness)}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Delta / Gamma</div><div class="sheet-kpi-v">${g.delta} / ${g.gamma}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Vega (+1% vol)</div><div class="sheet-kpi-v">${g.vega_per_1pct}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Theta / Day</div><div class="sheet-kpi-v neg">${g.theta_per_day}</div></div>
        `;
      }
    } catch (err) {
      A().toast(`OVME error: ${err.message}`);
    }
  }

  async function runYasPrice() {
    try {
      const mode = $("yas-mode")?.value || "KENYA_TBILL";
      const tenorRaw = Number($("yas-tenor")?.value || 91);
      const yrs = tenorRaw === 91 ? 2.0 : tenorRaw === 182 ? 5.0 : 10.0;
      const res = await A().api("/api/terminal/quant/yas", {
        method: "POST",
        body: JSON.stringify({
          mode,
          face_value: Number($("yas-fv")?.value || 500000),
          yield_pct: Number($("yas-yield")?.value || (mode === "CANADA_GOC" ? 3.84 : 8.75)),
          coupon_pct: mode === "CANADA_GOC" ? 3.5 : 12.5,
          years_to_maturity: yrs,
          tbill_tenor_days: tenorRaw,
        }),
      });
      const p = res.pricing;
      if ($("quant-yas-out")) {
        if (p.mode === "KENYA_TBILL") {
          $("quant-yas-out").innerHTML = `
            <div class="sheet-kpi"><div class="sheet-kpi-k">Discounted Price</div><div class="sheet-kpi-v">KES ${Number(p.discounted_purchase_price).toLocaleString()}</div></div>
            <div class="sheet-kpi"><div class="sheet-kpi-k">Net Profit (After 15% WHT)</div><div class="sheet-kpi-v pos">KES ${Number(p.net_profit).toLocaleString()}</div></div>
            <div class="sheet-kpi"><div class="sheet-kpi-k">Net Yield</div><div class="sheet-kpi-v pos">${p.net_annualized_yield_pct}%</div></div>
            <div class="sheet-kpi"><div class="sheet-kpi-k">vs US10Y Spread</div><div class="sheet-kpi-v">${p.spread_vs_benchmark_bps >= 0 ? "+" : ""}${p.spread_vs_benchmark_bps} bps</div></div>
          `;
        } else {
          const cur = p.currency || "USD";
          $("quant-yas-out").innerHTML = `
            <div class="sheet-kpi"><div class="sheet-kpi-k">Clean / Dirty (${A().esc(cur)})</div><div class="sheet-kpi-v">${Number(p.clean_price).toLocaleString()} (${p.price_pct_of_par}%)</div><div class="muted mono" style="font-size:10px">${p.accrued_interest ? `Dirty ${Number(p.dirty_price).toLocaleString()} · ${A().esc(p.day_count || "")}` : A().esc(p.day_count || "")}</div></div>
            <div class="sheet-kpi"><div class="sheet-kpi-k">Mod Duration</div><div class="sheet-kpi-v">${p.modified_duration_yrs} yrs</div></div>
            <div class="sheet-kpi"><div class="sheet-kpi-k">DV01 / Eff Yield</div><div class="sheet-kpi-v">${p.dv01} / ${p.effective_annual_yield_pct ?? p.yield_pct}%</div></div>
            <div class="sheet-kpi"><div class="sheet-kpi-k">Spread vs US10Y</div><div class="sheet-kpi-v">${p.spread_vs_benchmark_bps >= 0 ? "+" : ""}${p.spread_vs_benchmark_bps} bps</div></div>
          `;
        }
      }
    } catch (err) {
      A().toast(`YAS error: ${err.message}`);
    }
  }

  async function refreshExperimentLedger() {
    try {
      const res = await A().api("/api/terminal/quant/experiments?limit=15");
      const tbody = $("quant-ledger-body");
      if (!tbody) return;
      tbody.innerHTML = (res.experiments || []).length
        ? (res.experiments || [])
            .map((e) => {
              const mStr = Object.entries(e.metrics || {})
                .slice(0, 3)
                .map(([k, v]) => `${k.replace("_pct", "%")}: ${v}`)
                .join(" · ");
              return `<tr>
                <td><span class="pill">${A().esc(e.kind)}</span></td>
                <td class="mono"><strong>${A().esc(e.symbol)}</strong></td>
                <td>${A().esc(e.label)}</td>
                <td class="mono muted">${A().esc(mStr)}</td>
                <td class="mono muted">${A().esc(String(e.created_at || "").slice(11, 19))}</td>
              </tr>`;
            })
            .join("")
        : `<tr><td colspan="5" class="muted" style="text-align:center;padding:10px">Run a Backtest, ML Forecast, or Portfolio Optimization to log experiments.</td></tr>`;
    } catch (err) {
      A().toast(`Ledger error: ${err.message}`);
    }
  }

  async function loadEdgarFundamentals() {
    const sym = $("edgar-sym")?.value || "SCOM";
    try {
      const res = await A().api(`/api/terminal/nse/stock/${encodeURIComponent(sym)}`);
      const f = res.fundamentals || {};
      const news = res.news || [];
      if ($("quant-l1-output")) {
        const rets = f.returns || {};
        const retCells = Object.entries(rets)
          .map(([k, v]) => `<div class="nse-ret-cell"><div class="muted" style="font-size:9px">${A().esc(k)}</div><strong class="${String(v).startsWith("-") ? "neg" : "pos"}">${A().esc(v)}</strong></div>`)
          .join("");
        const histRows = (f.history || []).slice(0, 5)
          .map((h) => `<tr><td class="mono">${A().esc(h.date)}</td><td class="num mono">${h.close}</td><td class="num mono ${A().clsSign(h.change_pct)}">${h.change_pct >= 0 ? "+" : ""}${h.change_pct}%</td><td class="num mono muted">${Number(h.volume || 0).toLocaleString()}</td></tr>`)
          .join("");
        $("quant-l1-output").innerHTML = `
          <div class="item-card">
            <div class="item-head">
              <strong>${A().esc(f.symbol)} · ${A().esc(f.name)}</strong>
              <span class="pill amber">${A().esc(f.exchange || "NSE Kenya")} · ${A().esc(f.source || "live")}</span>
            </div>
            <div class="mono" style="margin-top:4px;font-size:11.5px">
              Price <strong>KES ${f.price ?? "—"}</strong> · MCap <strong>${A().esc(f.market_cap_kes || "—")}</strong> · P/E <strong>${f.pe_ratio ?? "—"}x</strong> · EPS <strong>${f.eps ?? "—"}</strong> · Div Yield <strong class="pos">${f.dividend_yield_pct != null ? f.dividend_yield_pct + "%" : "—"}</strong>
            </div>
            <div class="muted" style="margin-top:3px;font-size:10.5px">
              Sector: ${A().esc(f.sector || "—")} ${f.isin ? `· ISIN ${A().esc(f.isin)}` : ""} ${f.shares_outstanding ? `· Shares ${A().esc(f.shares_outstanding)}` : ""} ${f.dps != null ? `· DPS KES ${f.dps}` : ""}
            </div>
            ${retCells ? `<div class="nse-returns-strip">${retCells}</div>` : ""}
            ${f.profile ? `<div class="muted" style="margin-top:6px;font-size:11px;line-height:1.4">${A().esc(f.profile.slice(0, 220))}</div>` : ""}
            ${histRows ? `<div class="table-wrap" style="margin-top:8px"><table class="data-table compact-tbl"><thead><tr><th>Date</th><th class="num">Close</th><th class="num">Chg%</th><th class="num">Vol</th></tr></thead><tbody>${histRows}</tbody></table></div>` : ""}
            ${news.length ? `<div class="muted" style="margin-top:6px;font-size:10.5px"><strong>Latest News:</strong> ${A().esc(news[0].title)}</div>` : ""}
          </div>`;
      }
    } catch (err) {
      A().toast(`Fundamentals error: ${err.message}`);
    }
  }

  async function loadCryptoDepth() {
    const sym = $("depth-sym")?.value || "BTCUSDT";
    try {
      const res = await A().api(`/api/terminal/crypto/microstructure/${encodeURIComponent(sym)}`);
      const m = res.microstructure;
      if ($("quant-l1-output")) {
        $("quant-l1-output").innerHTML = `
          <div class="item-card">
            <div class="item-head"><strong>${A().esc(m.symbol)} Order-Book &amp; Funding</strong><span class="pill ${m.pressure === "BUY_PRESSURE" ? "green" : m.pressure === "SELL_PRESSURE" ? "red" : ""}">${A().esc(m.pressure)}</span></div>
            <div class="mono muted">Mark ${m.mark_price} · 8h Funding ${m.funding_rate_8h_pct}% (${m.annualized_funding_pct}% ann) · Spread ${m.spread_bps} bps · Top-5 Imbalance ${m.orderbook_imbalance_pct >= 0 ? "+" : ""}${m.orderbook_imbalance_pct}%</div>
          </div>`;
      }
    } catch (err) {
      A().toast(`Crypto depth error: ${err.message}`);
    }
  }

  async function runBqlQuery(query) {
    try {
      const res = await A().api("/api/terminal/bquant/bql", {
        method: "POST",
        body: JSON.stringify({ query }),
      });
      pro.bqlLast = res.result;
      const wrap = $("bql-results-wrap");
      if (!wrap) return;
      const cols = res.result.columns || [];
      const rows = res.result.rows || [];
      wrap.innerHTML = rows.length
        ? `<table class="excel-grid"><thead><tr>${cols.map((c) => `<th>${A().esc(c)}</th>`).join("")}</tr></thead><tbody>${rows
            .map((r) => `<tr>${cols.map((c) => `<td class="mono">${A().esc(r[c] ?? "—")}</td>`).join("")}</tr>`)
            .join("")}</tbody></table>`
        : `<div class="muted" style="padding:8px">No securities matched BQL filter.</div>`;
    } catch (err) {
      A().toast(`BQL error: ${err.message}`);
    }
  }

  async function runQuantBacktest() {
    try {
      const body = {
        symbol: $("bt-symbol")?.value || "EURUSD",
        strategy: $("bt-strategy")?.value || "DONCHIAN_BREAKOUT",
        timeframe: $("bt-tf")?.value || "H1",
        lookback: Number($("bt-lookback")?.value || 20),
        tp_r_mult: Number($("bt-tp")?.value || 2.5),
      };
      const res = await A().api("/api/terminal/bquant/backtest", {
        method: "POST",
        body: JSON.stringify(body),
      });
      const bt = res.backtest;
      pro.btLast = bt;
      const m = bt.metrics || {};

      if ($("quant-bt-kpis")) {
        $("quant-bt-kpis").innerHTML = `
          <div class="sheet-kpi"><div class="sheet-kpi-k">Net Return</div><div class="sheet-kpi-v ${A().clsSign(m.net_return_pct)}">${m.net_return_pct >= 0 ? "+" : ""}${m.net_return_pct}%</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Profit Factor</div><div class="sheet-kpi-v">${m.profit_factor}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Sharpe Ratio</div><div class="sheet-kpi-v">${m.sharpe}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Win Rate</div><div class="sheet-kpi-v">${m.win_rate_pct}% (${m.trades}t)</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Max Drawdown</div><div class="sheet-kpi-v neg">${m.max_dd_pct}%</div></div>
        `;
      }

      const svg = $("quant-bt-svg");
      const fullCurve = bt.equity_curve || [];
      const drawBtSvg = () => {
        if (!svg || fullCurve.length < 2) return;
        const FX = window.JervisChartFX;
        const dataKey = `qbt:${bt.symbol || ""}:${bt.strategy || ""}:${fullCurve.length}`;
        const vp = FX && fullCurve.length >= 16 ? FX.getViewport(svg, dataKey, fullCurve.length) : { start: 0, end: fullCurve.length };
        const curve = fullCurve.slice(vp.start, vp.end);
        const vals = curve.map((c) => Number(c.equity));
        const mn = Math.min(...vals, 100000);
        const mx = Math.max(...vals, 100000) + 1e-6;
        const pad = { l: 56, r: 58, t: 12, b: 20 };
        const W = 480, H = 170;
        const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
        const yAt = (v) => pad.t + ((mx - v) / (mx - mn)) * ih;
        let out = "";
        for (let g = 0; g <= 3; g++) {
          const gv = mn + ((mx - mn) * g) / 3;
          const gy = yAt(gv);
          out += `<line x1="${pad.l}" y1="${gy.toFixed(1)}" x2="${W - pad.r}" y2="${gy.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="2,2" />`;
          out += `<text x="${W - pad.r + 4}" y="${(gy + 3).toFixed(1)}" fill="var(--muted)" font-size="9" font-family="var(--font-mono)">$${(gv / 1000).toFixed(1)}k</text>`;
        }
        const pts = curve
          .map((c, i) => `${(pad.l + (i / Math.max(1, curve.length - 1)) * iw).toFixed(1)},${yAt(c.equity).toFixed(1)}`)
          .join(" ");
        const col = vals[vals.length - 1] >= vals[0] ? "var(--pos)" : "var(--neg)";
        out += `<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="2" />`;
        out += `<text x="${pad.l}" y="164" fill="var(--muted)" font-size="9" font-family="var(--font-mono)">Bar ${vp.start + 1}</text>`;
        out += `<text x="${W - pad.r}" y="164" text-anchor="end" fill="var(--muted)" font-size="9" font-family="var(--font-mono)">Bar ${vp.end}</text>`;
        svg.innerHTML = out;
        if (FX) {
          FX.attachInteractiveViewport(svg, {
            dataKey,
            totalLen: fullCurve.length,
            sliceStart: vp.start,
            sliceLen: curve.length,
            width: W,
            height: H,
            pad,
            minVal: mn,
            maxVal: mx,
            formatY: (v) => `$${(Number(v) / 1000).toFixed(1)}k`,
            getXLabel: (localIdx) => `Bar #${vp.start + localIdx + 1}`,
            getTooltipHtml: (localIdx) => {
              const pt = curve[localIdx];
              if (!pt) return "";
              const eq = Number(pt.equity || 100000);
              const chg = ((eq - 100000) / 100000) * 100;
              return `<div class="tt-head"><span>Backtest Equity</span><span class="mono muted">Bar #${vp.start + localIdx + 1}</span></div>
                <div class="tt-row"><span>Equity</span><strong>$${eq.toLocaleString(undefined, { maximumFractionDigits: 2 })}</strong></div>
                <div class="tt-row"><span>Return</span><strong class="${chg >= 0 ? "pos" : "neg"}">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</strong></div>`;
            },
            onViewportChange: drawBtSvg,
          });
        }
      };
      drawBtSvg();
      refreshExperimentLedger();

      if ($("quant-bt-plateau-body")) {
        $("quant-bt-plateau-body").innerHTML = (bt.parameter_plateau || [])
          .map(
            (r) => `<tr>
              <td class="num mono"><strong>${r.lookback}</strong></td>
              <td class="num mono">${r.trades}</td>
              <td class="num mono">${r.win_rate_pct}%</td>
              <td class="num mono">${r.profit_factor}</td>
              <td class="num mono">${r.sharpe}</td>
              <td class="num mono ${A().clsSign(r.net_return_pct)}">${r.net_return_pct >= 0 ? "+" : ""}${r.net_return_pct}%</td>
              <td class="num mono neg">${r.max_dd_pct}%</td>
            </tr>`
          )
          .join("");
      }
    } catch (err) {
      A().toast(`Backtest error: ${err.message}`);
    }
  }

  // ==================== ASKB COPILOT MODAL ====================
  async function openAskbDialog(initialQuestion = "", workflowId = null) {
    const dlg = $("askb-dialog");
    if (!dlg) return;
    if (!dlg.open) dlg.showModal();
    try {
      const meta = await A().api("/api/terminal/askb");
      pro.askbMeta = meta;
      renderAskbSidebar(meta);
      if (initialQuestion || workflowId) {
        await submitAskb(initialQuestion, workflowId);
      } else if ($("askb-response-area") && !$("askb-response-area").innerHTML.trim()) {
        await submitAskb("", "morning_daybreak");
      }
    } catch (err) {
      A().toast(`ASKB error: ${err.message}`);
    }
  }

  function renderAskbSidebar(meta) {
    if ($("askb-workflows-list")) {
      $("askb-workflows-list").innerHTML = (meta.workflows || [])
        .map((w) => `<button type="button" class="askb-side-btn" data-wf="${A().esc(w.id)}" title="${A().esc(w.description)}">${A().esc(w.title)}</button>`)
        .join("");
      $("askb-workflows-list").querySelectorAll(".askb-side-btn").forEach((b) =>
        b.addEventListener("click", () => submitAskb("", b.getAttribute("data-wf")))
      );
    }
    if ($("askb-favorites-list")) {
      $("askb-favorites-list").innerHTML = (meta.favorites || [])
        .map((f) => `<button type="button" class="askb-side-btn" data-fav="${A().esc(f)}" title="${A().esc(f)}">${A().esc(f)}</button>`)
        .join("");
      $("askb-favorites-list").querySelectorAll(".askb-side-btn").forEach((b) =>
        b.addEventListener("click", () => submitAskb(b.getAttribute("data-fav"), null))
      );
    }
    if ($("askb-history-list")) {
      $("askb-history-list").innerHTML = (meta.history || [])
        .slice(0, 8)
        .map((h) => `<button type="button" class="askb-side-btn" data-hq="${A().esc(h.question)}" title="${A().esc(h.question)}">${A().esc(h.question)}</button>`)
        .join("");
      $("askb-history-list").querySelectorAll(".askb-side-btn").forEach((b) =>
        b.addEventListener("click", () => submitAskb(b.getAttribute("data-hq"), null))
      );
    }
    if ($("askb-examples-bar")) {
      $("askb-examples-bar").innerHTML = (meta.examples || [])
        .map((ex) => `<button type="button" class="cmd-chip" data-ex="${A().esc(ex)}" title="${A().esc(ex)}">${A().esc(ex)}</button>`)
        .join("");
      $("askb-examples-bar").querySelectorAll(".cmd-chip").forEach((c) =>
        c.addEventListener("click", () => submitAskb(c.getAttribute("data-ex"), null))
      );
    }
  }

  async function submitAskb(question, workflowId) {
    const area = $("askb-response-area");
    if (area) area.innerHTML = `<div class="muted mono">Analyzing live terminal datasets…</div>`;
    try {
      const res = await A().api("/api/terminal/askb/query", {
        method: "POST",
        body: JSON.stringify({
          question: question || "",
          workflow_id: workflowId,
          use_llm: Boolean($("askb-use-llm")?.checked),
        }),
      });
      const ans = res.answer;
      if (pro.askbMeta) {
        pro.askbMeta.history = res.history || [];
        renderAskbSidebar(pro.askbMeta);
      }
      if (!area) return;
      area.innerHTML = `
        <div class="item-card" style="border-color:var(--amber)">
          <div class="item-head">
            <strong style="color:var(--amber)">${A().esc(ans.question)}</strong>
            <span class="mono muted" style="font-size:10px">${A().esc(ans.provider || "live_grounded")} · ${A().esc(String(ans.generated_at || "").slice(11, 19))} UTC</span>
          </div>
        </div>
        ${(ans.sections || [])
          .map(
            (s) => `<div class="item-card">
              <div class="item-head"><strong>${A().esc(s.heading)}</strong></div>
              <ul style="margin:6px 0 0 16px;padding:0;display:flex;flex-direction:column;gap:4px">
                ${(s.bullets || []).map((b) => `<li>${A().esc(b)}</li>`).join("")}
              </ul>
            </div>`
          )
          .join("")}
        ${ans.bql_suggested ? `<div class="item-card"><div class="item-head"><span class="muted">Underlying BQL</span><button type="button" class="btn-secondary" id="btn-askb-run-bql">Run in Quant Lab →</button></div><code class="mono" style="font-size:11px;color:var(--amber)">${A().esc(ans.bql_suggested)}</code></div>` : ""}
        <div class="cmd-chips" id="askb-citation-chips">
          ${(ans.citations || []).map((c) => `<button type="button" class="cmd-chip" data-cmd="${A().esc(c.command)}">${A().esc(c.label)} (${A().esc(c.command)})</button>`).join("")}
        </div>
        ${(ans.follow_ups || []).length ? `<div class="item-card"><div class="muted" style="font-size:10px;margin-bottom:5px">SUGGESTED FOLLOW-UPS</div><div class="cmd-chips" id="askb-followup-chips">${ans.follow_ups.map((q) => `<button type="button" class="cmd-chip" data-fq="${A().esc(q)}">${A().esc(q)}</button>`).join("")}</div></div>` : ""}
      `;
      $("btn-askb-run-bql")?.addEventListener("click", () => {
        $("askb-dialog")?.close();
        A().switchView("quant");
        if ($("bql-query-input")) $("bql-query-input").value = ans.bql_suggested;
        runBqlQuery(ans.bql_suggested);
      });
      $("askb-citation-chips")?.querySelectorAll(".cmd-chip").forEach((c) =>
        c.addEventListener("click", () => {
          $("askb-dialog")?.close();
          executeGlobalGo(c.getAttribute("data-cmd"));
        })
      );
      $("askb-followup-chips")?.querySelectorAll(".cmd-chip").forEach((c) =>
        c.addEventListener("click", () => submitAskb(c.getAttribute("data-fq"), null))
      );
    } catch (err) {
      if (area) area.innerHTML = `<div class="neg">${A().esc(err.message)}</div>`;
    }
  }

  // ==================== GLOBAL <GO> ROUTER ====================
  function executeGlobalGo(rawCmd) {
    const cleaned = String(rawCmd || "").trim().toUpperCase();
    if (!cleaned) return;
    const parts = cleaned.split(/\s+/);
    const first = parts[0];
    const second = parts[1] || "";

    if (first === "ASKB" || first === "ASK") {
      openAskbDialog(rawCmd.trim().slice(first.length).trim());
      return;
    }
    if (window.JervisDesksPro?.routeGoCommand && window.JervisDesksPro.routeGoCommand(cleaned)) {
      return;
    }
    if (first === "G" || first === "CHARTS" || first === "IMAP" || first === "GIP" || ["G1", "G2", "G3"].includes(first)) {
      A().switchView("charts");
      if (["G1", "G2", "G3"].includes(first)) applyStudyTemplate(first);
      if (first === "GIP") setGipLive(true);
      loadProChart(pro.symbol, pro.timeframe);
      loadImapHeatgrid();
      return;
    }
    if (["G", "GP", "G1", "G2", "G3", "GIP"].includes(second)) {
      pro.symbol = first;
      pro.layout = "single";
      document.querySelectorAll("#pro-layout-group .seg-btn").forEach((x) =>
        x.classList.toggle("active", x.getAttribute("data-layout") === "single")
      );
      const alreadyCharts = $("view-charts") && !$("view-charts").classList.contains("hidden");
      if (["G1", "G2", "G3"].includes(second)) applyStudyTemplate(second);
      if (second === "GIP") setGipLive(true);
      if (!alreadyCharts) {
        A().switchView("charts");
      } else {
        loadProChart(first, pro.timeframe);
      }
      return;
    }
    if (first === "COMP" || second === "COMP") {
      const baseSym = first === "COMP" ? (parts[1] || pro.symbol) : first;
      pro.symbol = baseSym;
      pro.layout = "comp";
      document.querySelectorAll("#pro-layout-group .seg-btn").forEach((x) =>
        x.classList.toggle("active", x.getAttribute("data-layout") === "comp")
      );
      const peerArgs = first === "COMP" ? parts.slice(1) : [first, ...parts.slice(2)];
      const peers = peerArgs.length >= 2 ? peerArgs.join(",") : `${baseSym},XAUUSD,NAS100,BTCUSDT`;
      if ($("pro-comp-input")) $("pro-comp-input").value = peers;
      const alreadyCharts = $("view-charts") && !$("view-charts").classList.contains("hidden");
      if (!alreadyCharts) {
        A().switchView("charts");
      } else {
        loadProChart(baseSym, pro.timeframe);
      }
      return;
    }
    if (["WORKBENCH", "GRID", "LAY", "LAYOUT", "WEI", "SECP", "SECTORS", "THEMES", "ANR", "OMON", "RV", "ERN", "CATL", "FIL", "DISC", "FG", "FNG", "MMF", "AUCT", "RRG", "KELLY", "RDCF", "FI", "SOVR", "CDS", "CDX", "CRD", "CHOKE", "FUT", "HDS", "SPLC", "EXPO", "SEAS", "DOCS", "HELP"].includes(first)) {
      if (typeof window.openWorkbenchCommand === "function") {
        window.openWorkbenchCommand(first, second && !["ANR", "OMON", "RV", "ERN", "FIL", "HDS", "SPLC"].includes(second) ? second : null);
        return;
      }
    }
    if (["ANR", "OMON", "RV", "ERN", "CATL", "FIL", "DISC", "RDCF", "HDS", "SPLC", "EXPO", "SEAS"].includes(second)) {
      if (typeof window.openWorkbenchCommand === "function") {
        window.openWorkbenchCommand(second, first);
        return;
      }
    }
    if (first === "EMSX" || first === "ORDER") {
      openEmsxDialog(pro.symbol);
      return;
    }
    if (["BI", "RESEARCH", "BECO", "WB", "INDX", "BNEF", "RMS", "NOTE", "MAPS", "MAP", "BMAP", "BMAPV", "SHIP", "SHIPS", "TNKS", "TANKERS", "VESSEL", "OILMAP", "SATMAP", "SAT", "TERMINALS", "REFINERY"].includes(first) || second === "WB") {
      const isMaritimeCmd = ["BMAP", "BMAPV", "SHIP", "SHIPS", "TNKS", "TANKERS", "VESSEL", "OILMAP", "SATMAP", "SAT", "TERMINALS", "REFINERY"].includes(first) || (first === "BMAP" && second === "V");
      if (isMaritimeCmd) {
        pro.mapsLayer = "maritime";
        pro.mapsCustomVb = null;
        if (["SATMAP", "SAT", "TERMINALS", "REFINERY"].includes(first)) {
          pro.mapsBasemap = "hybrid";
          document.querySelectorAll("#maps-basemap-group .seg-btn").forEach((x) => x.classList.toggle("active", x.getAttribute("data-basemap") === "hybrid"));
        }
        document.querySelectorAll("#maps-layer-group .seg-btn").forEach((x) => x.classList.toggle("active", x.getAttribute("data-layer") === "maritime"));
      }
      A().switchView("research");
      loadResearchView("ALL").then(() => {
        if (isMaritimeCmd || first === "MAPS" || first === "MAP") {
          $("bmap-section")?.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
      return;
    }
    if (["BQNT", "BQUANT", "GARCH", "BQL", "WAREHOUSE", "DUCKDB", "OPT", "ML", "OVME", "YAS", "LEDGER", "MLFLOW"].includes(first)) {
      A().switchView("quant");
      if (first === "BQL" && parts.length > 1) {
        const q = rawCmd.trim().slice(3).trim();
        if ($("bql-query-input")) $("bql-query-input").value = q;
        loadQuantLab().then(() => runBqlQuery(q));
      } else {
        loadQuantLab();
      }
      return;
    }
    if (first === "AUTO" || first === "AUTOPILOT") {
      A().switchView("autopilot");
      return;
    }
    if (first === "BOTS" || first === "FLEET") {
      A().switchView("fleet");
      return;
    }
    if (first === "DASHBOARD") {
      A().switchView("dashboard");
      return;
    }
    A().switchView("observatory");
    A().runTerminalCommand(rawCmd.trim());
  }

  // ==================== STAGE 6: EMSX ORDER TICKET ====================
  function openEmsxDialog(sym = pro.symbol) {
    if ($("emsx-symbol")) $("emsx-symbol").value = sym.toUpperCase();
    if ($("emsx-preview-box")) $("emsx-preview-box").innerHTML = "Click <strong>Preview Risk</strong> to run Constitutional Risk Governor check.";
    $("emsx-dialog")?.showModal();
  }

  function _readEmsxPayload() {
    const slVal = $("emsx-sl")?.value;
    const tpVal = $("emsx-tp")?.value;
    return {
      symbol: ($("emsx-symbol")?.value || "EURUSD").trim().toUpperCase(),
      direction: $("emsx-dir")?.value || "BUY",
      requested_risk_pct: Number($("emsx-risk")?.value || 0.5),
      stop_loss: slVal ? Number(slVal) : null,
      take_profit: tpVal ? Number(tpVal) : null,
      use_garch_sizing: Boolean($("emsx-garch")?.checked),
      reason: ($("emsx-reason")?.value || "EMSX Desk Ticket").trim(),
    };
  }

  async function previewEmsxOrder() {
    const box = $("emsx-preview-box");
    try {
      const res = await A().api("/api/terminal/emsx/preview", {
        method: "POST",
        body: JSON.stringify(_readEmsxPayload()),
      });
      const p = res.preview;
      const v = res.verdict;
      if (box) {
        box.innerHTML = `
          <div><span class="pill ${v.allowed ? "green" : "red"}">${v.allowed ? "APPROVED BY RISK GOVERNOR" : "BLOCKED"}</span> <strong>${A().esc(p.symbol)} ${A().esc(p.direction)}</strong> @ ${p.entry_price}</div>
          <div class="muted" style="margin-top:4px">SL ${p.stop_loss} · TP ${p.take_profit} (${p.rr_ratio}R) · GARCH Vol ${p.garch_vol_pct}% (${p.garch_scalar}x) -> Eff Risk ${p.effective_risk_pct}% · Lots ${v.approved_quantity}</div>
          <div class="muted" style="margin-top:2px">${A().esc(v.summary || "")}</div>`;
      }
    } catch (err) {
      if (box) box.innerHTML = `<span class="neg">${A().esc(err.message)}</span>`;
    }
  }

  // ==================== BLOOMBERG YELLOW-KEY <GO> AUTOCOMPLETE ====================
  let _goAcTimer = null;
  function closeGoAutocomplete() {
    const menu = $("go-autocomplete-menu");
    if (menu) menu.classList.add("hidden");
    pro.goAcIdx = -1;
  }

  function renderGoAutocomplete(items) {
    const menu = $("go-autocomplete-menu");
    if (!menu) return;
    pro.goAcItems = items || [];
    if (!pro.goAcItems.length) {
      menu.classList.add("hidden");
      return;
    }
    pro.goAcIdx = 0;
    menu.classList.remove("hidden");
    menu.innerHTML = pro.goAcItems
      .map((it, idx) => {
        const bCls = it.kind === "FUNCTION" ? "func" : it.badge === "GOVT" ? "govt" : "";
        const pxHtml =
          it.price != null
            ? `<span class="mono ${A().clsSign(it.change_pct)}">${it.price} (${it.change_pct >= 0 ? "+" : ""}${it.change_pct}%)</span>`
            : `<span class="mono muted">${A().esc(it.command)}</span>`;
        return `<button type="button" class="go-ac-item ${idx === 0 ? "active" : ""}" data-acidx="${idx}">
          <strong class="mono">${A().esc(it.code)}</strong>
          <span class="go-ac-badge ${bCls}">${A().esc(it.badge)}</span>
          <span class="go-ac-label">${A().esc(it.label)}</span>
          ${pxHtml}
        </button>`;
      })
      .join("");
    menu.querySelectorAll(".go-ac-item").forEach((btn) =>
      btn.addEventListener("mousedown", (e) => {
        e.preventDefault();
        const it = pro.goAcItems[Number(btn.getAttribute("data-acidx"))];
        if (!it) return;
        if ($("global-go-input")) $("global-go-input").value = it.command;
        closeGoAutocomplete();
        pro.goHistory.unshift(it.command);
        executeGlobalGo(it.command);
      })
    );
  }

  async function fetchGoAutocomplete(q) {
    try {
      const res = await A().api(`/api/terminal/autocomplete?q=${encodeURIComponent(q || "")}`);
      renderGoAutocomplete(res.items || []);
    } catch (_) {}
  }

  // ==================== WIRE EVENTS ====================
  function bindProEvents() {
    const goInp = $("global-go-input");
    if (goInp) {
      goInp.addEventListener("focus", () => fetchGoAutocomplete(goInp.value.trim()));
      goInp.addEventListener("input", () => {
        clearTimeout(_goAcTimer);
        _goAcTimer = setTimeout(() => fetchGoAutocomplete(goInp.value.trim()), 90);
      });
      goInp.addEventListener("blur", () => setTimeout(closeGoAutocomplete, 160));
      goInp.addEventListener("keydown", (e) => {
        const menu = $("go-autocomplete-menu");
        const menuOpen = menu && !menu.classList.contains("hidden") && pro.goAcItems.length > 0;
        if (e.key === "Escape") {
          closeGoAutocomplete();
          return;
        }
        if (e.key === "ArrowDown") {
          e.preventDefault();
          if (menuOpen) {
            pro.goAcIdx = (pro.goAcIdx + 1) % pro.goAcItems.length;
            menu.querySelectorAll(".go-ac-item").forEach((x, i) => x.classList.toggle("active", i === pro.goAcIdx));
          } else if (pro.goHistory.length) {
            pro.goHistIdx = Math.max(-1, pro.goHistIdx - 1);
            goInp.value = pro.goHistIdx >= 0 ? pro.goHistory[pro.goHistIdx] : "";
          }
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          if (menuOpen) {
            pro.goAcIdx = (pro.goAcIdx - 1 + pro.goAcItems.length) % pro.goAcItems.length;
            menu.querySelectorAll(".go-ac-item").forEach((x, i) => x.classList.toggle("active", i === pro.goAcIdx));
          } else if (pro.goHistory.length) {
            pro.goHistIdx = Math.min(pro.goHistory.length - 1, pro.goHistIdx + 1);
            goInp.value = pro.goHistory[pro.goHistIdx] || "";
          }
        } else if (e.key === "Tab" && menuOpen && pro.goAcIdx >= 0) {
          e.preventDefault();
          const it = pro.goAcItems[pro.goAcIdx];
          if (it) goInp.value = it.command;
        }
      });
    }
    $("global-go-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const menu = $("go-autocomplete-menu");
      const raw = (goInp?.value || "").trim();
      let cmd = raw;
      if (menu && !menu.classList.contains("hidden") && pro.goAcIdx >= 0 && pro.goAcItems[pro.goAcIdx] && !raw.includes(" ")) {
        const picked = pro.goAcItems[pro.goAcIdx];
        if (picked.code === raw.toUpperCase() || raw.length < 3) cmd = picked.command;
      }
      closeGoAutocomplete();
      if (cmd) {
        pro.goHistory.unshift(cmd);
        pro.goHistory = pro.goHistory.slice(0, 25);
        pro.goHistIdx = -1;
        executeGlobalGo(cmd);
      }
    });
    $("yas-mode")?.addEventListener("change", () => {
      const m = $("yas-mode")?.value;
      if (m === "CANADA_GOC" && $("yas-yield")) $("yas-yield").value = "3.84";
      else if (m === "KENYA_TBILL" && $("yas-yield")) $("yas-yield").value = "8.75";
      runYasPrice();
    });

    // Gloomberb-Style Keyboard Shortcuts: Ctrl+P / Ctrl+K / ` -> Command Bar, Alt+1..6 -> Workspaces, +/-/0 -> Chart Zoom, r -> Refresh
    window.addEventListener("keydown", (e) => {
      const tag = (document.activeElement?.tagName || "").toUpperCase();
      const inInput = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
      if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === "k" || e.key.toLowerCase() === "p")) {
        e.preventDefault();
        $("global-go-input")?.focus();
        $("global-go-input")?.select();
        return;
      }
      if (!inInput && e.key === "`") {
        e.preventDefault();
        $("global-go-input")?.focus();
        $("global-go-input")?.select();
        return;
      }
      if (e.altKey && e.key.toLowerCase() === "a") {
        e.preventDefault();
        openAskbDialog();
        return;
      }
      if (e.altKey && ["1", "2", "3", "4", "5", "6", "7", "8"].includes(e.key)) {
        e.preventDefault();
        const wsList = ["dashboard", "observatory", "charts", "research", "quant", "autopilot", "workbench", "desks"];
        A().switchView(wsList[Number(e.key) - 1]);
        return;
      }
      if (!inInput && !e.ctrlKey && !e.metaKey && !e.altKey) {
        if (e.key === "+" || e.key === "=") {
          if ($("view-charts")?.classList.contains("active")) _zoomProViewport(0.78);
        } else if (e.key === "-") {
          if ($("view-charts")?.classList.contains("active")) _zoomProViewport(1.28);
        } else if (e.key === "0") {
          if ($("view-charts")?.classList.contains("active")) _zoomProViewport("reset");
        } else if (e.key.toLowerCase() === "r") {
          A().refreshObservatoryData();
          refreshClocksAndWarehouse();
          A().toast("Refreshed live terminal data");
        }
      }
    });

    // Quick symbol switcher, zoom buttons, COMP presets & MAPS controls
    document.querySelectorAll("#pro-quick-syms [data-psym]").forEach((btn) =>
      btn.addEventListener("click", () => {
        pro.layout = "single";
        document.querySelectorAll("#pro-layout-group .seg-btn").forEach((x) =>
          x.classList.toggle("active", x.getAttribute("data-layout") === "single")
        );
        loadProChart(btn.getAttribute("data-psym"), pro.timeframe);
      })
    );
    $("btn-pro-zoom-in")?.addEventListener("click", () => {
      if (!_zoomProViewport(0.75)) loadProChart(pro.symbol, pro.timeframe);
    });
    $("btn-pro-zoom-out")?.addEventListener("click", () => {
      if (!_zoomProViewport(1.32)) loadProChart(pro.symbol, pro.timeframe);
    });
    $("btn-pro-zoom-reset")?.addEventListener("click", () => {
      if (!_zoomProViewport("reset")) loadProChart(pro.symbol, pro.timeframe);
    });
    document.querySelectorAll(".comp-preset-btn").forEach((btn) =>
      btn.addEventListener("click", () => {
        if ($("pro-comp-input")) $("pro-comp-input").value = btn.getAttribute("data-syms") || "";
        loadProChart(pro.symbol, pro.timeframe);
      })
    );
    document.querySelectorAll("#maps-layer-group .seg-btn").forEach((btn) =>
      btn.addEventListener("click", () => {
        pro.mapsLayer = btn.getAttribute("data-layer") || "policy";
        document.querySelectorAll("#maps-layer-group .seg-btn").forEach((x) => x.classList.toggle("active", x === btn));
        renderGlobalMapsSvg();
      })
    );
    document.querySelectorAll("#maps-region-group .seg-btn").forEach((btn) =>
      btn.addEventListener("click", () => {
        pro.mapsRegion = btn.getAttribute("data-reg") || "ALL";
        pro.mapsCustomVb = null;
        document.querySelectorAll("#maps-region-group .seg-btn").forEach((x) => x.classList.toggle("active", x === btn));
        renderGlobalMapsSvg();
      })
    );
    $("btn-refresh-bi-kenya")?.addEventListener("click", async () => {
      await A().api("/api/terminal/markets/refresh", { method: "POST" });
      await loadBiKenyaFeed();
      A().toast("Refreshed live Kenya NSE news & corporate actions");
    });
    document.querySelectorAll("#gloom-status-bar .gloom-ws-btn").forEach((btn) =>
      btn.addEventListener("click", () => {
        const ws = btn.getAttribute("data-ws");
        if (ws) A().switchView(ws);
      })
    );

    $("btn-open-askb")?.addEventListener("click", () => openAskbDialog());
    document.querySelectorAll(".btn-dlg-close").forEach((btn) =>
      btn.addEventListener("click", () => btn.closest("dialog")?.close())
    );
    $("askb-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const inp = $("askb-input");
      const q = (inp?.value || "").trim();
      if (q) {
        if (inp) inp.value = "";
        submitAskb(q, null);
      }
    });

    // Pro Charts controls
    $("pro-sym-select")?.addEventListener("change", (e) => loadProChart(e.target.value, pro.timeframe));
    document.querySelectorAll("#pro-tf-group .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        document.querySelectorAll("#pro-tf-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        loadProChart(pro.symbol, b.getAttribute("data-tf"));
      })
    );
    document.querySelectorAll("#pro-style-group .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        pro.cstyle = b.getAttribute("data-cstyle");
        document.querySelectorAll("#pro-style-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        if (pro.chartData) drawCandlePanel($("pro-chart-svg"), $("pro-chart-hud"), pro.chartData);
      })
    );
    document.querySelectorAll("#pro-layout-group .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        pro.layout = b.getAttribute("data-layout");
        document.querySelectorAll("#pro-layout-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        loadProChart(pro.symbol, pro.timeframe);
      })
    );
    document.querySelectorAll("#pro-subpanel-group .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        pro.subpanel = b.getAttribute("data-sub");
        document.querySelectorAll("#pro-subpanel-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        if (pro.chartData) drawSubPanel($("pro-sub-svg"), pro.chartData);
      })
    );
    document.querySelectorAll(".cb-study").forEach((cb) =>
      cb.addEventListener("change", () => {
        pro.studies[cb.getAttribute("data-study")] = cb.checked;
        if (pro.chartData) drawCandlePanel($("pro-chart-svg"), $("pro-chart-hud"), pro.chartData);
      })
    );
    $("btn-run-comp")?.addEventListener("click", () =>
      A().withButtonFeedback(
        $("btn-run-comp"),
        "Comparing…",
        () => {
          pro.layout = "comp";
          return loadProChart(pro.symbol, pro.timeframe);
        },
        "Updated multi-instrument comparison (%)"
      )
    );
    $("btn-refresh-imap")?.addEventListener("click", () =>
      A().withButtonFeedback($("btn-refresh-imap"), "Refreshing…", () => loadImapHeatgrid(), "Refreshed Intraday Heat-Grid (IMAP)")
    );

    // Stage 4: Drawing tools, Study Templates (G1/G2/G3), GIP Live Tick
    document.querySelectorAll("#pro-draw-group .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        pro.drawTool = b.getAttribute("data-tool") || "cursor";
        pro.drawPending = null;
        document.querySelectorAll("#pro-draw-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        if ($("draw-status-hint")) {
          $("draw-status-hint").textContent = pro.drawTool === "cursor" ? "" : `Click chart to place ${pro.drawTool}`;
        }
        if (pro.chartData) drawCandlePanel($("pro-chart-svg"), $("pro-chart-hud"), pro.chartData);
      })
    );
    $("btn-clear-drawings")?.addEventListener("click", async () => {
      await A().api(`/api/terminal/charts/annotations/symbol/${encodeURIComponent(pro.symbol)}`, { method: "DELETE" });
      pro.annotations = [];
      A().toast(`Cleared drawings on ${pro.symbol}`);
      if (pro.chartData) drawCandlePanel($("pro-chart-svg"), $("pro-chart-hud"), pro.chartData);
    });
    document.querySelectorAll("#pro-tpl-group .seg-btn").forEach((b) =>
      b.addEventListener("click", () => applyStudyTemplate(b.getAttribute("data-tpl")))
    );
    $("btn-toggle-gip")?.addEventListener("click", () => setGipLive(!pro.gipLive));
    $("btn-pro-load-older")?.addEventListener("click", () => loadOlderProHistory());

    // Satellite Basemap, Presets & Vessel Filter Controls
    document.querySelectorAll("#maps-basemap-group .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        pro.mapsBasemap = b.getAttribute("data-basemap") || "hybrid";
        document.querySelectorAll("#maps-basemap-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        renderGlobalMapsSvg();
      })
    );
    document.querySelectorAll("#maps-sat-presets .cmd-chip").forEach((b) =>
      b.addEventListener("click", () => {
        const pid = b.getAttribute("data-sat");
        const presets = pro.mapsData?.maritime?.satellite_presets || [];
        const hit = presets.find((p) => p.id === pid);
        if (hit) flySatelliteTo(hit.lon, hit.lat, hit.zoom);
      })
    );
    $("btn-map-sat-zoomin")?.addEventListener("click", () => {
      pro.satView.zoom = Math.min(13.0, pro.satView.zoom + 1.0);
      renderGlobalMapsSvg();
    });
    $("btn-map-sat-zoomout")?.addEventListener("click", () => {
      pro.satView.zoom = Math.max(1.8, pro.satView.zoom - 1.0);
      renderGlobalMapsSvg();
    });
    $("cb-map-tankers")?.addEventListener("change", (e) => { pro.mapFilter.tankers = e.target.checked; renderGlobalMapsSvg(); });
    $("cb-map-containers")?.addEventListener("change", (e) => { pro.mapFilter.containers = e.target.checked; renderGlobalMapsSvg(); });
    $("cb-map-terminals")?.addEventListener("change", (e) => { pro.mapFilter.terminals = e.target.checked; renderGlobalMapsSvg(); });

    // Stage 6: EMSX Order Ticket
    $("btn-open-emsx")?.addEventListener("click", () => openEmsxDialog(pro.symbol));
    $("btn-emsx-preview")?.addEventListener("click", previewEmsxOrder);
    $("emsx-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await A().api("/api/terminal/emsx/submit", {
          method: "POST",
          body: JSON.stringify(_readEmsxPayload()),
        });
        if (res.ok) {
          $("emsx-dialog")?.close();
          A().toast(`EMSX order filled: ${res.order.symbol} ${res.order.direction}`);
          A().refreshObservatoryData();
          loadProChart(pro.symbol, pro.timeframe);
        } else {
          A().toast(`Order rejected: ${res.verdict?.summary || "Risk Governor blocked"}`);
          previewEmsxOrder();
        }
      } catch (err) {
        A().toast(`EMSX error: ${err.message}`);
      }
    });

    // Stage 5: Daybreak Push, ML, OPT, OVME, YAS, Ledger, EDGAR/Depth
    $("btn-push-daybreak")?.addEventListener("click", () =>
      A().withButtonFeedback(
        $("btn-push-daybreak"),
        "Sending…",
        () => A().api("/api/terminal/ops/daybreak-push", { method: "POST" }),
        "Morning Daybreak Briefing dispatched"
      )
    );
    $("quant-ml-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(document.querySelector('#quant-ml-form button[type="submit"]'), "Running…", () => runMlForecast(), "Walk-forward ML forecast updated");
    });
    $("quant-opt-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(document.querySelector('#quant-opt-form button[type="submit"]'), "Optimizing…", () => runPortfolioOpt(), "Portfolio optimization updated");
    });
    $("quant-ovme-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(document.querySelector('#quant-ovme-form button[type="submit"]'), "Pricing…", () => runOvmePrice(), "Option price & Greeks computed");
    });
    $("quant-yas-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(document.querySelector('#quant-yas-form button[type="submit"]'), "Pricing…", () => runYasPrice(), "Yield & spread priced");
    });
    $("btn-refresh-qmath")?.addEventListener("click", () =>
      A().withButtonFeedback($("btn-refresh-qmath"), "Computing…", () => loadQuantMathSuite(), "Quant Math Suite refreshed")
    );
    $("btn-refresh-ledger")?.addEventListener("click", () =>
      A().withButtonFeedback($("btn-refresh-ledger"), "Refreshing…", () => refreshExperimentLedger(), "Refreshed Quant Experiment Ledger")
    );
    $("btn-load-edgar")?.addEventListener("click", () =>
      A().withButtonFeedback($("btn-load-edgar"), "Loading…", () => loadEdgarFundamentals(), `Loaded fundamentals for ${$("edgar-sym")?.value || "SCOM"}`)
    );
    $("btn-load-depth")?.addEventListener("click", () =>
      A().withButtonFeedback($("btn-load-depth"), "Loading…", () => loadCryptoDepth(), `Loaded depth & funding for ${$("depth-sym")?.value || "BTCUSDT"}`)
    );

    // Research & RMS controls
    $("btn-refresh-bi")?.addEventListener("click", () =>
      A().withButtonFeedback($("btn-refresh-bi"), "Refreshing…", () => loadResearchView(pro.biCategory), "Refreshed BI Research Hub")
    );
    document.querySelectorAll("#bi-spot-chips .seg-btn").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const sym = btn.getAttribute("data-spot") || "SCOM";
        document.querySelectorAll("#bi-spot-chips .seg-btn").forEach((x) => x.classList.toggle("active", x === btn));
        try {
          const res = await A().api(`/api/terminal/chart/${encodeURIComponent(sym)}?timeframe=D1&count=60`);
          if ($("bi-spot-sym")) $("bi-spot-sym").textContent = sym;
          drawCandlePanel($("bi-spot-svg"), $("bi-spot-head"), res, { compact: true, studies: { ema20: true } });
        } catch (err) {
          A().toast(`Spotlight load error: ${err.message}`);
        }
      })
    );
    let rmsSearchTimer = null;
    $("rms-search-input")?.addEventListener("input", () => {
      clearTimeout(rmsSearchTimer);
      rmsSearchTimer = setTimeout(() => loadResearchView(pro.biCategory), 220);
    });
    $("rms-stance-select")?.addEventListener("change", () => loadResearchView(pro.biCategory));
    $("btn-open-rms-dlg")?.addEventListener("click", () => $("rms-note-dialog")?.showModal());
    $("rms-note-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const targetRaw = String($("rms-target")?.value ?? "").trim();
      const invRaw = String($("rms-invalidation")?.value ?? "").trim();
      const targetNum = targetRaw !== "" ? Number(targetRaw) : null;
      const invNum = invRaw !== "" ? Number(invRaw) : null;
      try {
        await A().api("/api/terminal/rms/notes", {
          method: "POST",
          body: JSON.stringify({
            ticker: $("rms-ticker").value,
            stance: $("rms-stance").value,
            conviction: $("rms-conviction").value,
            horizon: $("rms-horizon").value,
            target_price: targetNum !== null && Number.isFinite(targetNum) && targetNum > 0 ? targetNum : null,
            invalidation_price: invNum !== null && Number.isFinite(invNum) && invNum > 0 ? invNum : null,
            title: $("rms-title").value,
            thesis: $("rms-thesis").value,
            tags: ($("rms-tags").value || "").split(",").map((s) => s.trim()).filter(Boolean),
          }),
        });
        $("rms-note-dialog")?.close();
        $("rms-note-form")?.reset();
        A().toast("Research thesis saved to RMS & FTS5 Memory");
        loadResearchView(pro.biCategory);
      } catch (err) {
        A().toast(`RMS save failed: ${err.message}`);
      }
    });

    // Quant Lab controls
    $("bql-query-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      runBqlQuery($("bql-query-input")?.value || "");
    });
    $("btn-bql-export-csv")?.addEventListener("click", () => {
      if (!pro.bqlLast?.rows?.length) return A().toast("Run a BQL query first");
      const cols = pro.bqlLast.columns;
      A().downloadCsvRows("bql_export.csv", cols, pro.bqlLast.rows.map((r) => cols.map((c) => r[c] ?? "")));
    });
    $("quant-bt-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      runQuantBacktest();
    });

    // PORT Personal Holdings Modal
    $("btn-open-holding-dlg")?.addEventListener("click", () => $("holding-dialog")?.showModal());
    $("holding-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await A().api("/api/terminal/port/holdings", {
          method: "POST",
          body: JSON.stringify({
            symbol: $("hld-symbol").value,
            name: $("hld-name").value,
            market: $("hld-market").value,
            currency: $("hld-currency").value,
            quantity: Number($("hld-qty").value),
            avg_cost: Number($("hld-cost").value),
            annual_yield_pct: Number($("hld-yield").value || 0),
            sector: $("hld-sector").value || "General",
          }),
        });
        $("holding-dialog")?.close();
        $("holding-form")?.reset();
        A().toast("Portfolio holding saved — VaR recalculated");
        A().refreshObservatoryData();
      } catch (err) {
        A().toast(`Holding save failed: ${err.message}`);
      }
    });
  }

  window.JervisTerminalPro = {
    onLiveTick(quotes, livePositions) {
      handleLiveTick(quotes, livePositions);
    },
    openChartSymbol(sym) {
      const targetSym = String(sym || pro.symbol || "EURUSD").toUpperCase().trim();
      pro.symbol = targetSym;
      pro.layout = "single";
      document.querySelectorAll("#pro-layout-group .seg-btn").forEach((x) =>
        x.classList.toggle("active", x.getAttribute("data-layout") === "single")
      );
      const alreadyCharts = $("view-charts") && !$("view-charts").classList.contains("hidden");
      if (!alreadyCharts) {
        A().switchView("charts");
      } else {
        loadProChart(targetSym, pro.timeframe);
      }
    },
    onViewActivated(viewId) {
      document.querySelectorAll("#gloom-status-bar .gloom-ws-btn").forEach((b) =>
        b.classList.toggle("active", b.getAttribute("data-ws") === viewId)
      );
      if (viewId !== "desks") {
        window.JervisDesksPro?.stopFlowAuto?.();
      }
      if (viewId === "charts") {
        loadProChart(pro.symbol, pro.timeframe);
        if (!pro.imapData) loadImapHeatgrid();
        if (!pro.gipLive) setGipLive(true);
      } else {
        if (pro.gipLive) setGipLive(false);
        if (viewId === "research") {
          loadResearchView(pro.biCategory);
        } else if (viewId === "quant") {
          loadQuantLab();
        } else if (viewId === "workbench" && typeof window.loadWorkbenchView === "function") {
          window.loadWorkbenchView();
        } else if (viewId === "desks" && window.JervisDesksPro?.onViewActivated) {
          window.JervisDesksPro.onViewActivated();
        }
      }
    },
    onThemeChange() {
      if (pro.chartData) {
        drawCandlePanel($("pro-chart-svg"), $("pro-chart-hud"), pro.chartData);
        drawSubPanel($("pro-sub-svg"), pro.chartData);
      }
    },
  };

  bindProEvents();
  refreshClocksAndWarehouse();
  setInterval(refreshClocksAndWarehouse, 30000);
})();
