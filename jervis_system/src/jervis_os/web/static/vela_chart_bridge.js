/* Jervis Quant OS — Vela Pro (WebGL2) Chart Bridge & Pro Analytics Drawer
 * Integrates Apache-2.0 @luxalgo/vela alongside the existing SVG Pro Charts without
 * breaking any existing chart mode, plus wires Zeiierman Fib-Delta, Renko Bricks,
 * ATM Quick-Optimizer, Teach Mode, COT/VIX/Funding, Polymarket Quant, Skeptic Exam,
 * Institutional Strategies & Morning Sheet into the Jervis Terminal UI.
 */
(function () {
  'use strict';

  let velaInstance = null;
  let velaActive = false;

  function currentSymbol() {
    const sel = document.getElementById('pro-sym-select');
    return (sel && sel.value ? sel.value : 'EURUSD').toUpperCase();
  }

  function currentTimeframe() {
    const btn = document.querySelector('#pro-tf-group .seg-btn.active');
    return (btn && btn.dataset && btn.dataset.tf ? btn.dataset.tf : 'H1').toUpperCase();
  }

  function escHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  async function fetchJson(url, opts) {
    const resp = await fetch(url, opts);
    if (!resp.ok) {
      const txt = await resp.text();
      throw new Error(`HTTP ${resp.status}: ${txt.slice(0, 180)}`);
    }
    return resp.json();
  }

  function normalizeBarsForVela(rawBars) {
    return (rawBars || [])
      .map((b) => {
        const rawT = b.time ?? b.timestamp ?? b.ts;
        let ms = typeof rawT === 'number' ? (rawT > 1e12 ? rawT : rawT * 1000) : Date.parse(String(rawT || ''));
        if (!Number.isFinite(ms)) ms = Date.now();
        return {
          time: Math.floor(ms / 1000),
          open: Number(b.open),
          high: Number(b.high),
          low: Number(b.low),
          close: Number(b.close),
          volume: Number(b.volume || 1),
        };
      })
      .filter((b) => Number.isFinite(b.close) && b.close > 0)
      .sort((a, b) => a.time - b.time);
  }

  function renderCanvasFallback(container, bars, sym, tf) {
    container.innerHTML = '';
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(760, container.clientWidth || 960);
    canvas.height = 460;
    canvas.style.width = '100%';
    canvas.style.height = '460px';
    canvas.style.display = 'block';
    container.appendChild(canvas);

    const ctx = canvas.getContext('2d');
    if (!ctx || !bars.length) return;
    ctx.fillStyle = '#0b0f17';
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    const view = bars.slice(-140);
    const minP = Math.min(...view.map((b) => b.low));
    const maxP = Math.max(...view.map((b) => b.high));
    const pad = (maxP - minP) * 0.08 || 1e-4;
    const lo = minP - pad;
    const hi = maxP + pad;
    const plotW = canvas.width - 72;
    const plotH = canvas.height - 38;
    const step = plotW / Math.max(1, view.length);
    const yOf = (p) => 16 + ((hi - p) / Math.max(hi - lo, 1e-9)) * plotH;

    // Grid
    ctx.strokeStyle = 'rgba(148,163,184,0.12)';
    ctx.lineWidth = 1;
    for (let i = 0; i <= 5; i++) {
      const y = 16 + (plotH * i) / 5;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(plotW, y);
      ctx.stroke();
      const val = hi - ((hi - lo) * i) / 5;
      ctx.fillStyle = '#94a3b8';
      ctx.font = '11px monospace';
      ctx.fillText(val.toFixed(val > 100 ? 2 : 5), plotW + 6, y + 4);
    }

    // Candles
    view.forEach((b, i) => {
      const x = i * step + step * 0.5;
      const bull = b.close >= b.open;
      ctx.strokeStyle = bull ? '#22c55e' : '#ef4444';
      ctx.fillStyle = bull ? '#22c55e' : '#ef4444';
      ctx.beginPath();
      ctx.moveTo(x, yOf(b.high));
      ctx.lineTo(x, yOf(b.low));
      ctx.stroke();
      const top = yOf(Math.max(b.open, b.close));
      const bot = yOf(Math.min(b.open, b.close));
      const bw = Math.max(2, step * 0.65);
      ctx.fillRect(x - bw / 2, top, bw, Math.max(1.5, bot - top));
    });

    ctx.fillStyle = '#e2e8f0';
    ctx.font = '12px monospace';
    ctx.fillText(`${sym} · ${tf} · ${view.length} bars (Canvas2D fallback)`, 12, 20);
  }

  async function mountVelaChart() {
    const host = document.getElementById('pro-vela-host');
    const status = document.getElementById('vela-status-badge');
    if (!host) return;
    const sym = currentSymbol();
    const tf = currentTimeframe();
    if (status) status.textContent = `Loading ${sym} (${tf})...`;

    try {
      const data = await fetchJson(`/api/terminal/chart/${encodeURIComponent(sym)}?timeframe=${encodeURIComponent(tf)}&count=300`);
      const bars = normalizeBarsForVela(data.bars || []);
      if (velaInstance && typeof velaInstance.destroy === 'function') {
        try {
          velaInstance.destroy();
        } catch (_) {}
        velaInstance = null;
      }
      host.innerHTML = '';

      if (window.Vela && (window.Vela.VelaWorkspace || window.Vela.Vela)) {
        const Ctor = window.Vela.Vela || window.Vela.VelaWorkspace;
        try {
          velaInstance = new Ctor(host, {
            symbol: sym,
            timeframe: tf,
            theme: 'dark',
            data: bars,
            live: false,
            persist: false,
          });
          if (status) status.textContent = `Vela™ WebGL2 Live · ${sym} ${tf} (${bars.length} bars)`;
          return;
        } catch (err) {
          console.warn('Vela WebGL2 init fell back to Canvas2D:', err);
        }
      }
      renderCanvasFallback(host, bars, sym, tf);
      if (status) status.textContent = `Canvas2D Ready · ${sym} ${tf} (${bars.length} bars)`;
    } catch (err) {
      host.innerHTML = `<div class="muted mono" style="padding:16px">Failed to load Vela bars: ${escHtml(err.message)}</div>`;
      if (status) status.textContent = 'Load error';
    }
  }

  function toggleVelaMode(enable) {
    velaActive = enable;
    const velaPane = document.getElementById('pro-vela-pane');
    const singlePane = document.getElementById('pro-single-pane');
    const btnVela = document.getElementById('btn-toggle-vela');
    if (!velaPane || !singlePane) return;
    if (enable) {
      velaPane.classList.remove('hidden');
      singlePane.classList.add('hidden');
      if (btnVela) btnVela.classList.add('active');
      mountVelaChart();
    } else {
      velaPane.classList.add('hidden');
      singlePane.classList.remove('hidden');
      if (btnVela) btnVela.classList.remove('active');
    }
  }

  async function runQuantTool(tool) {
    const out = document.getElementById('quant-os-tool-output');
    if (!out) return;
    const sym = currentSymbol();
    const tf = currentTimeframe();
    out.classList.remove('hidden');
    out.innerHTML = `<div class="mono muted">Running ${escHtml(tool)} on ${escHtml(sym)} (${escHtml(tf)})...</div>`;

    try {
      if (tool === 'fib_delta') {
        const d = await fetchJson(`/api/quant-os/charts/zeiierman-fib/${encodeURIComponent(sym)}?timeframe=${encodeURIComponent(tf)}`);
        const bands = (d.fib_delta_bands || [])
          .map((b) => `<tr><td>${escHtml(b.band)}</td><td>${b.price_low}–${b.price_high}</td><td>${b.delta_pct}%</td><td><b>${escHtml(b.bias)}</b></td></tr>`)
          .join('');
        const projs = (d.projections || []).map((p) => `${p.ratio}x → <b>${p.price}</b> (${p.move_pct > 0 ? '+' : ''}${p.move_pct}%)`).join(' · ');
        out.innerHTML = `<div class="mono"><b>Zeiierman Fib Projection &amp; Delta Profile (${escHtml(sym)} ${escHtml(tf)})</b> — Leg: <b>${escHtml(d.direction)}</b> | VPOC: <b>${d.vpoc}</b> | Targets: ${projs}<table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Fib Band</th><th>Range</th><th>Delta %</th><th>Pressure</th></tr></thead><tbody>${bands}</tbody></table></div>`;
      } else if (tool === 'renko') {
        const d = await fetchJson(`/api/quant-os/charts/renko/${encodeURIComponent(sym)}?timeframe=${encodeURIComponent(tf)}`);
        const sigs = (d.signals || []).slice(-6).reverse().map((s) => `<li>${escHtml(s.time)} — <b>${escHtml(s.side)}</b> @ ${s.price} ${s.macd_divergence ? '<span style="color:#22c55e">[MACD DIV]</span>' : ''}</li>`).join('');
        out.innerHTML = `<div class="mono"><b>Pure-Price Renko (${escHtml(sym)})</b> — Brick Size: <b>${d.brick_size}</b> | Total Bricks: <b>${d.brick_count}</b><ul style="margin:6px 0 0 16px">${sigs || '<li>No recent reversal bricks.</li>'}</ul></div>`;
      } else if (tool === 'atm_opt') {
        const d = await fetchJson(`/api/quant-os/charts/atm-optimize/${encodeURIComponent(sym)}?timeframe=${encodeURIComponent(tf)}`);
        const rows = (d.templates || []).slice(0, 6).map((t) => `<tr><td>${t.sl_atr}×ATR</td><td>${t.tp_r}R</td><td>${t.trades}</td><td>${t.win_rate_pct}%</td><td>${t.profit_factor}</td><td><b>${t.expectancy_r}R</b></td><td>${t.max_dd_r}R</td></tr>`).join('');
        out.innerHTML = `<div class="mono"><b>On-Chart ATM TP/SL Optimizer [${escHtml(d.label || 'BACKTEST')}] (${escHtml(sym)} ${escHtml(tf)}, ${d.signals_tested} signals)</b><table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>SL</th><th>TP</th><th>Trades</th><th>Win%</th><th>PF</th><th>Exp</th><th>MaxDD</th></tr></thead><tbody>${rows}</tbody></table></div>`;
      } else if (tool === 'teach') {
        const d = await fetchJson(`/api/quant-os/charts/teach/${encodeURIComponent(sym)}?timeframe=${encodeURIComponent(tf)}`);
        const notes = (d.notes || []).map((n) => `<li>${escHtml(n)}</li>`).join('');
        out.innerHTML = `<div class="mono"><b>Teach Mode Structural Markup (${escHtml(sym)} ${escHtml(tf)})</b> — SuperTrend: <b>${escHtml(d.supertrend_direction)}</b> (${d.supertrend_level}) | VWAP: <b>${d.session_vwap}</b> | FVGs: ${(d.fvgs || []).length} | Sweeps: ${(d.sweeps || []).length}<ul style="margin:6px 0 0 16px">${notes}</ul></div>`;
      } else if (tool === 'inst_feeds') {
        const d = await fetchJson('/api/quant-os/institutional/snapshot');
        const cotRows = (d.cot?.contracts || []).map((c) => `<tr><td>${escHtml(c.asset)}</td><td>${c.net_contracts}</td><td>${c.pct_3y}%</td><td><b>${escHtml(c.signal)}</b></td></tr>`).join('');
        const vix = d.vix_curve || {};
        const fund = (d.crypto_funding?.assets || []).slice(0, 5).map((f) => `${escHtml(f.symbol)}: ${f.mean_ann_pct}% (${escHtml(f.regime)})`).join(' · ');
        out.innerHTML = `<div class="mono"><b>Institutional Positioning &amp; VIX Curve</b> — VIX: <b>${vix.curve?.VIX ?? 'N/A'}</b> | Structure: <b>${escHtml(vix.structure)}</b> | VRP Spread: <b>${vix.vrp?.vol_spread_pts ?? 0} pts</b><div style="margin:4px 0">Crypto Funding: ${fund}</div><table class="tbl-compact" style="width:100%"><thead><tr><th>COT Asset</th><th>Net Contracts</th><th>3Y Pct</th><th>Signal</th></tr></thead><tbody>${cotRows}</tbody></table></div>`;
      } else if (tool === 'poly_quant') {
        const [ledger, sample] = await Promise.all([
          fetchJson('/api/quant-os/polymarket/ledger'),
          fetchJson('/api/quant-os/polymarket/price-btc', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ spot: 88100, strike: 88000, mins_left: 5, ask_up: 0.71, ask_dn: 0.31 }),
          }),
        ]);
        const fv = sample.fair_value || {};
        const sig = sample.signal || {};
        const cal = ledger.calibration || {};
        out.innerHTML = `<div class="mono"><b>Polymarket Digital Option Quant Desk [PAPER]</b> — Fair P(UP): <b>${fv.p_up}</b> (z=${fv.z_score}) | Tick Val: <b>${sample.tick_sensitivity?.cents_per_bp}¢/bp</b> | Signal: <b>${escHtml(sig.side)}</b> (edge=${sig.edge}, tox=${sig.toxic_flow_score}) | Paper Bankroll: <b>$${ledger.paper_bankroll_usd}</b> | Brier: <b>${cal.brier_score ?? 'N/A'}</b> (${escHtml(cal.diagnosis)})</div>`;
      } else if (tool === 'skeptic_exam') {
        const d = await fetchJson('/api/quant-os/research/exam', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ strategy_name: `tsmom_28d_${sym.toLowerCase()}`, symbol: sym, timeframe: 'D1', strategy_kind: 'tsmom', param: 28 }),
        });
        out.innerHTML = `<div class="mono"><b>Skeptic Research Exam [${escHtml(d.verdict)}] (${escHtml(sym)})</b> — IS Sharpe: <b>${d.in_sample?.sharpe}</b> | Locked 30% OOS: <b>${d.locked_oos?.sharpe}</b> | 2× Costs: <b>${d.skeptic_attacks?.costs_2x?.sharpe}</b> | +1-Bar Lag: <b>${d.skeptic_attacks?.lag_plus_1_bar?.sharpe}</b> | DSR: <b>${d.deflated_sharpe?.dsr}</b> (t=${d.deflated_sharpe?.t_stat})<div style="margin-top:4px">${escHtml(d.critic_review)}</div></div>`;
      } else if (tool === 'morning_sheet') {
        const d = await fetchJson('/api/quant-os/morning-sheet');
        const lines = String(d.markdown || '').split(/\r?\n/).map((raw) => {
          const ln = raw.trim();
          if (!ln) return '';
          if (ln.startsWith('# ')) return `<div style="font-size:14px;font-weight:700;margin:6px 0 3px">${escHtml(ln.slice(2))}</div>`;
          if (ln.startsWith('## ')) return `<div style="font-size:12.5px;font-weight:700;color:#60a5fa;margin:8px 0 3px">${escHtml(ln.slice(3))}</div>`;
          if (/^[-*•]\s+/.test(ln)) return `<div style="padding-left:10px;margin:2px 0">• ${escHtml(ln.replace(/^[-*•]\s+/, ''))}</div>`;
          return `<div style="margin:2px 0;opacity:.9">${escHtml(ln)}</div>`;
        }).join('');
        out.innerHTML = `<div style="font-size:12px;line-height:1.45">${lines}</div>`;
      }
    } catch (err) {
      out.innerHTML = `<div class="mono" style="color:#f87171">Error: ${escHtml(err.message)}</div>`;
    }
  }

  function init() {
    const btnVela = document.getElementById('btn-toggle-vela');
    if (btnVela) {
      btnVela.addEventListener('click', () => toggleVelaMode(!velaActive));
    }
    const layoutBtns = document.querySelectorAll('#pro-layout-group .seg-btn:not(#btn-toggle-vela)');
    layoutBtns.forEach((b) => {
      b.addEventListener('click', () => {
        if (velaActive) toggleVelaMode(false);
      });
    });
    const symSel = document.getElementById('pro-sym-select');
    if (symSel) {
      symSel.addEventListener('change', () => {
        if (velaActive) mountVelaChart();
      });
    }
    document.querySelectorAll('#pro-tf-group .seg-btn, #pro-quick-syms .cmd-chip').forEach((el) => {
      el.addEventListener('click', () => {
        if (velaActive) setTimeout(mountVelaChart, 60);
      });
    });
    document.querySelectorAll('[data-quant-tool]').forEach((btn) => {
      btn.addEventListener('click', () => runQuantTool(btn.dataset.quantTool));
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
