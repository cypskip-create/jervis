// Jervis Minimalist Trading Journal & Control Center
// Features: TradeZella-style flat hairline UI, interactive crosshair & click-drag range chart,
// 6-pillar Jervis Score radar, $ / % / R & Privacy modes, Light/Dark theme, direct MT5 trade close.

const state = {
  bot: 'all',
  tab: 'overview',
  chartMode: 'cum_pnl', // cum_pnl | balance | daily | drawdown
  unit: localStorage.getItem('jervis_unit') || 'usd', // usd | pct | r
  privacy: localStorage.getItem('jervis_privacy') === '1',
  theme: localStorage.getItem('jervis_theme') || 'dark',
  journalView: 'calendar',
  calYear: null,
  calMonth: null,
  overview: null,
  trades: [],
  journalData: null,
  control: null,
  currency: 'USD',
  baseBalance: 100000,
  pendingClosePos: null,
  closePercent: 100,
  closeCustomLots: null,
  isChartDragging: false,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(val) {
  return String(val ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

function fmtMoney(val, showSign = false) {
  if (state.privacy) return '•••••';
  const n = Number(val || 0);
  const abs = Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const sym = state.currency === 'USD' ? '$' : `${state.currency} `;
  if (n < 0) return `-${sym}${abs}`;
  if (showSign && n > 0) return `+${sym}${abs}`;
  return `${sym}${abs}`;
}

function fmtCompactMoney(val, showSign = false) {
  if (state.privacy) return '••••';
  const n = Number(val || 0);
  const abs = Math.abs(n);
  const sym = state.currency === 'USD' ? '$' : `${state.currency} `;
  let body;
  if (abs >= 100000) body = `${(abs / 1000).toFixed(1)}k`;
  else if (abs >= 10000) body = `${(abs / 1000).toFixed(2)}k`;
  else body = abs.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (n < 0) return `-${sym}${body}`;
  if (showSign && n > 0) return `+${sym}${body}`;
  return `${sym}${body}`;
}

function fmtPct(val, showSign = true) {
  const n = Number(val || 0);
  const sign = showSign && n > 0 ? '+' : '';
  return `${sign}${n.toFixed(2)}%`;
}

function fmtR(val, showSign = true) {
  if (val === null || val === undefined) return '—';
  const n = Number(val);
  const sign = showSign && n > 0 ? '+' : '';
  return `${sign}${n.toFixed(2)}R`;
}

// Formats a P&L figure according to global unit ($ / % / R)
function fmtPnlByUnit(cashVal, rVal = null, showSign = true, compact = false) {
  if (state.unit === 'pct') {
    const pct = state.baseBalance > 0 ? (Number(cashVal || 0) / state.baseBalance) * 100 : 0;
    return fmtPct(pct, showSign);
  }
  if (state.unit === 'r') {
    if (rVal !== null && rVal !== undefined) return fmtR(rVal, showSign);
    return compact ? fmtCompactMoney(cashVal, showSign) : fmtMoney(cashVal, showSign);
  }
  return compact ? fmtCompactMoney(cashVal, showSign) : fmtMoney(cashVal, showSign);
}

function fmtTime(iso) {
  if (!iso) return '—';
  return iso.slice(0, 19).replace('T', ' ');
}

function fmtShortTime(iso) {
  if (!iso) return '—';
  return iso.slice(5, 16).replace('T', ' ');
}

function fmtDuration(mins) {
  const m = Math.round(Number(mins || 0));
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  const rem = m % 60;
  return `${h}h ${rem}m`;
}

function pnlClass(val) {
  const n = Number(val || 0);
  if (n > 0.005) return 'pos';
  if (n < -0.005) return 'neg';
  return 'be';
}

function botLabel(bot) {
  if (bot === 'forex') return 'Forex/Gold';
  if (bot === 'nasdaq') return 'NASDAQ';
  if (bot === 'scalper') return 'Jarvis Scalper';
  return 'Manual';
}

let toastTimer = null;
function showToast(msg) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2800);
}

async function apiGet(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function apiPut(url, body) {
  const res = await fetch(url, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function apiPost(url, body = {}) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

// =========================================================================
// Theme, Unit, Privacy Sync
// =========================================================================

function applyTheme() {
  document.documentElement.setAttribute('data-theme', state.theme);
  localStorage.setItem('jervis_theme', state.theme);
}

function applyUnitUI() {
  $$('.unit-btn').forEach((b) => b.classList.toggle('active', b.dataset.unit === state.unit));
  localStorage.setItem('jervis_unit', state.unit);
}

function applyPrivacyUI() {
  $('#btn-privacy').setAttribute('aria-pressed', state.privacy ? 'true' : 'false');
  localStorage.setItem('jervis_privacy', state.privacy ? '1' : '0');
}

function rerenderAllViews() {
  if (!state.overview) return;
  renderHeader(state.overview);
  renderOverview(state.overview);
  renderMT5Report(state.overview);
  renderControlCenter(state.overview);
  if (state.tab === 'history') renderHistoryTable(state.trades);
  if (state.tab === 'journal' && state.journalData) renderJournal(state.journalData);
}

// =========================================================================
// Data Fetching & Refresh
// =========================================================================

async function refreshAll() {
  try {
    const ov = await apiGet(`/api/overview?bot=${encodeURIComponent(state.bot)}`);
    state.overview = ov;
    state.control = ov.control;
    state.currency = ov.account.currency || 'USD';
    state.baseBalance = ov.report?.summary?.base_balance || ov.account.balance || 100000;

    renderHeader(ov);
    renderOverview(ov);
    renderMT5Report(ov);
    renderControlCenter(ov);

    $('#btn-export-csv').href = `/api/export/csv?bot=${encodeURIComponent(state.bot)}`;
    $('#btn-export-report-csv').href = `/api/export/csv?bot=${encodeURIComponent(state.bot)}`;

    if (state.tab === 'history') await refreshHistory();
    if (state.tab === 'journal') await refreshJournal();
  } catch (err) {
    console.error('Overview refresh failed:', err);
  }
}

async function refreshHistory() {
  const params = new URLSearchParams({
    bot: state.bot,
    symbol: $('#filter-symbol').value || 'all',
    outcome: $('#filter-outcome').value || 'all',
    direction: $('#filter-direction').value || 'all',
    search: $('#filter-search').value || '',
  });
  const data = await apiGet(`/api/trades?${params.toString()}`);
  state.trades = data.trades || [];

  const symSelect = $('#filter-symbol');
  const currentVal = symSelect.value;
  const opts = ['<option value="all">All Symbols</option>'];
  for (const s of data.symbols || []) {
    opts.push(`<option value="${esc(s)}">${esc(s)}</option>`);
  }
  symSelect.innerHTML = opts.join('');
  if (Array.from(symSelect.options).some((o) => o.value === currentVal)) {
    symSelect.value = currentVal;
  }

  $('#history-count-label').textContent = `${data.count} closed trade${data.count === 1 ? '' : 's'}`;
  renderHistoryTable(state.trades);
}

async function refreshJournal() {
  const params = new URLSearchParams({ bot: state.bot });
  if (state.calYear && state.calMonth) {
    params.set('year', String(state.calYear));
    params.set('month', String(state.calMonth));
  }
  const data = await apiGet(`/api/journal?${params.toString()}`);
  state.journalData = data;
  const cal = data.journal.calendar;
  state.calYear = cal.year;
  state.calMonth = cal.month;
  renderJournal(data);
}

// =========================================================================
// Header & Sidebar Telemetry
// =========================================================================

function renderHeader(ov) {
  const a = ov.account;
  const dot = $('#conn-dot');
  const text = $('#conn-text');
  if (a.connected) {
    dot.className = 'conn-dot online';
    text.textContent = 'MT5 Connected';
    $('#account-meta').textContent = `${a.server || 'MT5'} · #${a.login}`;
    $('#sidebar-acct-summary').textContent = `${a.account_mode} · ${fmtMoney(a.equity)} Eq`;
  } else {
    dot.className = 'conn-dot offline';
    text.textContent = 'MT5 Offline';
    $('#account-meta').textContent = ov.connection_error || 'Open MT5 to stream live data';
    $('#sidebar-acct-summary').textContent = 'Cached local journal';
  }
}

// =========================================================================
// TAB 1: DASHBOARD (KPI Ribbon, Interactive Chart, Zella Score, Open Trades)
// =========================================================================

function renderGradePill(grade) {
  const g = String(grade || '').trim().toUpperCase();
  if (!g) return '<span class="hint">—</span>';
  const cls = g === 'A+' ? 'grade-aplus' : g === 'A' ? 'grade-a' : 'grade-b';
  return `<span class="grade-pill ${cls}">${esc(g)}</span>`;
}

function tradeReasonText(item) {
  return String(item?.entry_reason || item?.setup_tag || item?.comment || '').trim();
}

function renderOverview(ov) {
  const a = ov.account;
  const s = ov.report.summary;
  const openPos = ov.open_positions || [];
  const openFloat = openPos.reduce((acc, p) => acc + Number(p.profit || 0) + Number(p.swap || 0), 0);

  // Proportional bar widths for TradeZella visual cues
  const totalTrades = Math.max(1, s.total_trades);
  const winBarPct = (s.wins / totalTrades) * 100;
  const lossBarPct = (s.losses / totalTrades) * 100;

  const avgWinAbs = Math.abs(Number(s.avg_win || 0));
  const avgLossAbs = Math.abs(Number(s.avg_loss || 0));
  const avgSum = Math.max(0.01, avgWinAbs + avgLossAbs);
  const avgWinBar = (avgWinAbs / avgSum) * 100;
  const avgLossBar = (avgLossAbs / avgSum) * 100;

  const dayTotal = Math.max(1, s.trading_days || 0);
  const dayWinBar = ((s.winning_days || 0) / dayTotal) * 100;
  const dayLossBar = ((s.losing_days || 0) / dayTotal) * 100;

  const kpis = [
    {
      label: 'Net P&L',
      val: fmtPnlByUnit(s.total_net_profit, s.total_r, true),
      cls: pnlClass(s.total_net_profit),
      sub: `${fmtPct(s.return_pct)} · ${fmtR(s.total_r)} · Fees ${fmtMoney(s.total_costs)}`,
      bar: null,
    },
    {
      label: 'Trade Win %',
      val: `${Number(s.win_rate || 0).toFixed(1)}%`,
      cls: s.win_rate >= 50 ? 'pos' : s.total_trades ? 'neg' : '',
      sub: `${s.wins}W · ${s.losses}L · ${s.breakevens}BE (${s.total_trades})`,
      bar: { pos: winBarPct, neg: lossBarPct },
    },
    {
      label: 'Profit Factor',
      val: s.profit_factor >= 99 ? '∞' : Number(s.profit_factor || 0).toFixed(2),
      cls: s.profit_factor >= 1.5 ? 'pos' : s.profit_factor > 0 && s.profit_factor < 1 ? 'neg' : '',
      sub: `Expectancy ${fmtPnlByUnit(s.expected_payoff, s.avg_r, true)} / trade`,
      bar: null,
    },
    {
      label: 'Day Win %',
      val: `${Number(s.day_win_rate || 0).toFixed(1)}%`,
      cls: s.day_win_rate >= 50 ? 'pos' : s.trading_days ? 'neg' : '',
      sub: `${s.winning_days || 0} green / ${s.losing_days || 0} red (${s.trading_days || 0}d)`,
      bar: s.trading_days ? { pos: dayWinBar, neg: dayLossBar } : null,
    },
    {
      label: 'Avg Win / Loss',
      val: s.payoff_ratio > 0 ? `${Number(s.payoff_ratio).toFixed(2)}` : '—',
      cls: s.payoff_ratio >= 1 ? 'pos' : s.payoff_ratio > 0 ? 'neg' : '',
      sub: `${fmtCompactMoney(s.avg_win, true)} / ${fmtCompactMoney(s.avg_loss)}`,
      bar: avgWinAbs + avgLossAbs > 0 ? { pos: avgWinBar, neg: avgLossBar } : null,
    },
    {
      label: 'Balance / Open',
      val: fmtMoney(a.balance),
      cls: '',
      sub: `Open: <span class="${pnlClass(openFloat)}">${fmtMoney(openFloat, true)}</span> (${openPos.length}) · DD ${Number(s.max_drawdown_pct || 0).toFixed(2)}%`,
      rawSub: true,
      bar: null,
    },
  ];

  $('#overview-kpis').innerHTML = kpis
    .map(
      (k) => `
      <div class="kpi-cell">
        <div class="kpi-head">
          <span class="kpi-label">${k.label}</span>
        </div>
        <div class="kpi-value ${k.cls}">${k.val}</div>
        ${
          k.bar
            ? `<div class="ratio-bar"><div class="ratio-pos" style="width:${k.bar.pos.toFixed(1)}%"></div><div class="ratio-neg" style="width:${k.bar.neg.toFixed(1)}%"></div></div>`
            : ''
        }
        <div class="kpi-sub">${k.rawSub ? k.sub : esc(k.sub)}</div>
      </div>`
    )
    .join('');

  // Open Positions Table with direct Close action
  $('#open-pos-badge').textContent = String(openPos.length);
  $('#open-floating-summary').innerHTML = openPos.length
    ? `Floating: <span class="${pnlClass(openFloat)}">${fmtMoney(openFloat, true)}</span> · Equity ${fmtMoney(a.equity)}`
    : `Equity ${fmtMoney(a.equity)}`;

  const openBody = $('#open-positions-body');
  if (!openPos.length) {
    openBody.innerHTML = '<tr><td colspan="15" class="empty-cell">No open positions for this filter.</td></tr>';
  } else {
    openBody.innerHTML = openPos
      .map((p) => {
        const d = p.digits || 5;
        const netFloat = Number(p.profit || 0) + Number(p.swap || 0);
        const sideCls = p.direction === 'BUY' ? 'tag-buy' : 'tag-sell';
        const progColor = netFloat >= 0 ? 'var(--pos)' : 'var(--neg)';
        const reason = tradeReasonText(p);
        return `
          <tr>
            <td class="mono">#${p.ticket}</td>
            <td><span class="tag-subtle">${botLabel(p.bot)}</span></td>
            <td>${esc(p.symbol)}</td>
            <td><span class="tag ${sideCls}">${p.direction}</span></td>
            <td class="num">${Number(p.volume).toFixed(2)}</td>
            <td class="num">${Number(p.open_price).toFixed(d)}</td>
            <td class="num">${Number(p.current_price).toFixed(d)}</td>
            <td class="num">${p.sl > 0 ? Number(p.sl).toFixed(d) : '—'}</td>
            <td class="num">${p.tp > 0 ? Number(p.tp).toFixed(d) : '—'}</td>
            <td>
              <span class="prog-track" title="${p.progress_pct}% toward TP">
                <span class="prog-fill" style="width:${Math.max(4, Math.min(100, p.progress_pct))}%;background:${progColor}"></span>
              </span>
            </td>
            <td class="num">${fmtDuration(p.duration_minutes)}</td>
            <td class="num ${pnlClass(netFloat)}">${fmtMoney(netFloat, true)}</td>
            <td>${renderGradePill(p.grade)}</td>
            <td class="reason-cell" title="${esc(reason || '—')}">${esc(reason || '—')}</td>
            <td class="num">
              <button type="button" class="btn-close-trade" data-close-ticket="${p.ticket}">Close</button>
            </td>
          </tr>`;
      })
      .join('');

    openBody.querySelectorAll('[data-close-ticket]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const ticket = Number(btn.dataset.closeTicket);
        const pos = openPos.find((x) => x.ticket === ticket);
        if (pos) openCloseDialog(pos);
      });
    });
  }

  // Interactive Performance Chart (skip overwriting DOM mid-drag)
  if (!state.isChartDragging) {
    renderPerformanceChart(ov.report);
  }

  // Jervis 6-Pillar Radar Score + Bot Split
  renderZellaRadar(ov.report.zella_score || {});
  renderBotSplit(ov.report.bot_breakdown || {});

  // Recent Closed Trades
  const recent = ov.recent_trades || [];
  const recBody = $('#recent-trades-body');
  if (!recent.length) {
    recBody.innerHTML = '<tr><td colspan="11" class="empty-cell">No closed trades recorded yet.</td></tr>';
  } else {
    recBody.innerHTML = recent
      .map((t) => {
        const sideCls = t.direction === 'BUY' ? 'tag-buy' : 'tag-sell';
        const outCls = t.outcome === 'WIN' ? 'tag-win' : t.outcome === 'LOSS' ? 'tag-loss' : '';
        const reason = tradeReasonText(t);
        return `
          <tr class="clickable" data-open-trade="${t.position_id}">
            <td class="mono">${fmtShortTime(t.close_time)}</td>
            <td>${esc(t.symbol)}</td>
            <td><span class="tag-subtle">${botLabel(t.bot)}</span></td>
            <td><span class="tag ${sideCls}">${t.direction}</span></td>
            <td class="num">${Number(t.volume).toFixed(2)}</td>
            <td class="num">${fmtDuration(t.duration_minutes)}</td>
            <td class="num ${pnlClass(t.net_profit)}">${fmtPnlByUnit(t.net_profit, t.r_multiple, true)}</td>
            <td class="num">${fmtR(t.r_multiple, true)}</td>
            <td><span class="tag ${outCls}">${t.outcome}</span></td>
            <td>${renderGradePill(t.grade)}</td>
            <td class="reason-cell" title="${esc(reason || '—')}">${esc(reason || '—')}${t.notes ? ' · ●' : ''}</td>
          </tr>`;
      })
      .join('');

    recBody.querySelectorAll('[data-open-trade]').forEach((row) => {
      row.addEventListener('click', () => {
        const id = Number(row.dataset.openTrade);
        const found = recent.find((x) => x.position_id === id);
        if (found) openTradeDialog(found);
      });
    });
  }
}

// =========================================================================
// INTERACTIVE CROSSHAIR & CLICK-DRAG PERFORMANCE CHART
// =========================================================================

function renderPerformanceChart(report) {
  const container = $('#equity-chart-box');
  const hud = $('#chart-scrub-hud');
  const mode = state.chartMode;

  const isDailyBars = mode === 'daily';
  const rawPoints = isDailyBars ? report.daily_pnl_series || [] : report.equity_curve || [];

  if (!rawPoints.length) {
    container.innerHTML = '<div class="empty-cell">No closed trade history yet to plot.</div>';
    hud.innerHTML = '<span class="scrub-muted">Close a trade to see interactive account performance.</span>';
    return;
  }

  // Build normalized series based on chart mode and display unit
  const series = rawPoints.map((pt, idx) => {
    if (isDailyBars) {
      let val = Number(pt.net_profit || 0);
      if (state.unit === 'pct') val = Number(pt.return_pct || 0);
      else if (state.unit === 'r') val = Number(pt.r_total || 0);
      return {
        idx,
        xLabel: pt.date,
        value: val,
        cash: Number(pt.net_profit || 0),
        cumPnl: Number(pt.cum_pnl || 0),
        balance: Number(pt.balance || state.baseBalance),
        drawdownPct: 0,
        returnPct: Number(pt.return_pct || 0),
        rVal: Number(pt.r_total || 0),
        trades: Number(pt.trades || 0),
        wins: Number(pt.wins || 0),
        losses: Number(pt.losses || 0),
        winRate: Number(pt.win_rate || 0),
        raw: pt,
      };
    }

    let val = Number(pt.cum_pnl || 0);
    if (mode === 'balance') {
      val = Number(pt.balance || state.baseBalance);
    } else if (mode === 'drawdown') {
      val = Number(pt.drawdown_pct || 0);
    } else if (mode === 'cum_pnl') {
      if (state.unit === 'pct') val = Number(pt.return_pct || 0);
      else if (state.unit === 'r') val = Number(pt.cum_r || 0);
      else val = Number(pt.cum_pnl || 0);
    }

    return {
      idx,
      xLabel: pt.label || pt.time?.slice(0, 16).replace('T', ' ') || `#${idx}`,
      value: val,
      cash: Number(pt.trade_pnl || 0),
      cumPnl: Number(pt.cum_pnl || 0),
      cumR: Number(pt.cum_r || 0),
      balance: Number(pt.balance || state.baseBalance),
      drawdownPct: Number(pt.drawdown_pct || 0),
      returnPct: Number(pt.return_pct || 0),
      rVal: pt.r_multiple,
      symbol: pt.symbol || '',
      direction: pt.direction || '',
      outcome: pt.outcome || '',
      bot: pt.bot || '',
      raw: pt,
    };
  });

  const rect = container.getBoundingClientRect();
  const W = Math.max(540, Math.round(rect.width || 780));
  const H = 270;
  const pad = { top: 18, right: 16, bottom: 28, left: 66 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const vals = series.map((s) => s.value);
  let minV = Math.min(...vals);
  let maxV = Math.max(...vals);
  if (mode === 'cum_pnl' || mode === 'daily' || mode === 'drawdown') {
    minV = Math.min(minV, 0);
    maxV = Math.max(maxV, 0);
  }
  const span = Math.max(1e-6, maxV - minV);
  const yMin = minV - span * 0.08;
  const yMax = maxV + span * 0.1;

  const yAt = (v) => pad.top + ((yMax - v) / (yMax - yMin)) * plotH;
  const xAt = (i) => {
    if (series.length === 1) return pad.left + plotW / 2;
    if (isDailyBars) {
      const step = plotW / series.length;
      return pad.left + step * i + step / 2;
    }
    return pad.left + (i / (series.length - 1)) * plotW;
  };
  const zeroY = yAt(0);

  const fmtAxisVal = (v) => {
    if (mode === 'drawdown') return `${v.toFixed(1)}%`;
    if (mode === 'balance') return fmtCompactMoney(v, false);
    if (state.unit === 'pct') return `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`;
    if (state.unit === 'r') return `${v >= 0 ? '+' : ''}${v.toFixed(1)}R`;
    return fmtCompactMoney(v, true);
  };

  // Gridlines & Y labels
  const gridTicks = 4;
  let gridSvg = '';
  for (let i = 0; i <= gridTicks; i++) {
    const frac = i / gridTicks;
    const val = yMax - frac * (yMax - yMin);
    const y = pad.top + frac * plotH;
    gridSvg += `<line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-width="1"/>`;
    gridSvg += `<text x="${pad.left - 8}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" fill="var(--text-dim)" font-size="10">${esc(fmtAxisVal(val))}</text>`;
  }

  // Zero reference line when visible
  if (yMin < 0 && yMax > 0) {
    gridSvg += `<line x1="${pad.left}" y1="${zeroY.toFixed(1)}" x2="${W - pad.right}" y2="${zeroY.toFixed(1)}" stroke="var(--border-strong)" stroke-width="1" stroke-dasharray="3 3"/>`;
  }

  // X-axis sparse labels (up to 6 evenly spaced)
  const xLabelCount = Math.min(6, series.length);
  let xLabelsSvg = '';
  for (let k = 0; k < xLabelCount; k++) {
    const idx = xLabelCount === 1 ? 0 : Math.round((k / (xLabelCount - 1)) * (series.length - 1));
    const x = xAt(idx);
    const shortLbl = series[idx].xLabel.slice(5, 16);
    xLabelsSvg += `<text x="${x.toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="var(--text-dim)" font-size="10">${esc(shortLbl)}</text>`;
  }

  // Main series geometry
  let dataSvg = '';
  const coords = series.map((pt, i) => ({ x: xAt(i), y: yAt(pt.value), pt }));

  if (isDailyBars) {
    const barW = Math.max(8, Math.min(34, (plotW / Math.max(1, series.length)) * 0.56));
    dataSvg = coords
      .map((c) => {
        const top = Math.min(c.y, zeroY);
        const h = Math.max(2, Math.abs(zeroY - c.y));
        const fill = c.pt.value >= 0 ? 'var(--pos)' : 'var(--neg)';
        return `<rect x="${(c.x - barW / 2).toFixed(1)}" y="${top.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="2" fill="${fill}" opacity="0.82"/>`;
      })
      .join('');
  } else {
    const lastVal = series[series.length - 1].value;
    const isNegSeries = mode === 'drawdown' || (mode === 'cum_pnl' && lastVal < 0);
    const strokeColor = isNegSeries ? 'var(--neg)' : 'var(--pos)';
    const gradId = `jervisAreaGrad_${mode}`;
    const baselineY = mode === 'drawdown' ? yAt(0) : mode === 'cum_pnl' && yMin < 0 && yMax > 0 ? zeroY : pad.top + plotH;

    const linePath = coords
      .map((c, i) => `${i === 0 ? 'M' : 'L'}${c.x.toFixed(1)},${c.y.toFixed(1)}`)
      .join(' ');
    const areaPath = `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${baselineY.toFixed(1)} L${coords[0].x.toFixed(1)},${baselineY.toFixed(1)} Z`;

    dataSvg = `
      <defs>
        <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${strokeColor}" stop-opacity="${isNegSeries ? '0.06' : '0.18'}"/>
          <stop offset="100%" stop-color="${strokeColor}" stop-opacity="${isNegSeries ? '0.20' : '0.0'}"/>
        </linearGradient>
      </defs>
      <path d="${areaPath}" fill="url(#${gradId})"/>
      <path d="${linePath}" fill="none" stroke="${strokeColor}" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"/>
    `;
  }

  container.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
      ${gridSvg}
      ${xLabelsSvg}
      <rect class="js-drag-band" x="0" y="${pad.top}" width="0" height="${plotH}" fill="var(--pos-soft)" opacity="0" />
      ${dataSvg}
      <line class="js-xhair-v" x1="0" y1="${pad.top}" x2="0" y2="${pad.top + plotH}" stroke="var(--chart-crosshair)" stroke-width="1" stroke-dasharray="3 3" opacity="0"/>
      <line class="js-xhair-h" x1="${pad.left}" y1="0" x2="${W - pad.right}" y2="0" stroke="var(--chart-crosshair)" stroke-width="1" stroke-dasharray="3 3" opacity="0"/>
      <line class="js-drag-anchor" x1="0" y1="${pad.top}" x2="0" y2="${pad.top + plotH}" stroke="var(--text-muted)" stroke-width="1" opacity="0"/>
      <circle class="js-active-ring" cx="0" cy="0" r="6" fill="none" stroke="var(--text)" stroke-width="1.2" opacity="0"/>
      <circle class="js-active-dot" cx="0" cy="0" r="3" fill="var(--pos)" opacity="0"/>
      <rect class="js-hit-area" x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="transparent"/>
    </svg>
    <div class="chart-tooltip" id="chart-tooltip"></div>
  `;

  // Wire Interactive Crosshair & Click-Drag Range Scrubber
  const svg = container.querySelector('svg');
  const xhairV = svg.querySelector('.js-xhair-v');
  const xhairH = svg.querySelector('.js-xhair-h');
  const dragBand = svg.querySelector('.js-drag-band');
  const dragAnchorLine = svg.querySelector('.js-drag-anchor');
  const activeRing = svg.querySelector('.js-active-ring');
  const activeDot = svg.querySelector('.js-active-dot');
  const tooltip = container.querySelector('#chart-tooltip');

  let dragStartIdx = null;
  let currentIdx = null;

  const setDefaultHud = () => {
    const last = series[series.length - 1];
    if (isDailyBars) {
      hud.innerHTML = `
        <span class="scrub-item"><span class="scrub-k">Days</span><span class="scrub-v">${series.length}</span></span>
        <span class="scrub-item"><span class="scrub-k">Latest (${esc(last.xLabel)})</span><span class="scrub-v ${pnlClass(last.cash)}">${fmtPnlByUnit(last.cash, last.rVal, true)}</span></span>
        <span class="scrub-item"><span class="scrub-k">Cum P&amp;L</span><span class="scrub-v ${pnlClass(last.cumPnl)}">${fmtMoney(last.cumPnl, true)}</span></span>
        <span class="scrub-muted">· Drag across bars to inspect a date span</span>
      `;
    } else {
      hud.innerHTML = `
        <span class="scrub-item"><span class="scrub-k">Latest</span><span class="scrub-v">${esc(last.xLabel)}</span></span>
        <span class="scrub-item"><span class="scrub-k">Cum P&amp;L</span><span class="scrub-v ${pnlClass(last.cumPnl)}">${fmtPnlByUnit(last.cumPnl, last.cumR, true)}</span></span>
        <span class="scrub-item"><span class="scrub-k">Balance</span><span class="scrub-v">${fmtMoney(last.balance)}</span></span>
        <span class="scrub-item"><span class="scrub-k">DD</span><span class="scrub-v ${last.drawdownPct < 0 ? 'neg' : ''}">${last.drawdownPct.toFixed(2)}%</span></span>
        <span class="scrub-muted">· Hover or click-drag across chart</span>
      `;
    }
  };
  setDefaultHud();

  const nearestIndexFromEvent = (ev) => {
    const box = container.getBoundingClientRect();
    const relX = ((ev.clientX - box.left) / box.width) * W;
    let best = 0;
    let bestDist = Infinity;
    for (let i = 0; i < coords.length; i++) {
      const dist = Math.abs(coords[i].x - relX);
      if (dist < bestDist) {
        bestDist = dist;
        best = i;
      }
    }
    return best;
  };

  const positionTooltip = (svgX, svgY) => {
    const box = container.getBoundingClientRect();
    const px = (svgX / W) * box.width;
    const py = (svgY / H) * box.height;
    const ttW = tooltip.offsetWidth || 185;
    const flipLeft = px + ttW + 22 > box.width;
    const left = flipLeft ? Math.max(8, px - ttW - 14) : Math.min(box.width - ttW - 8, px + 14);
    const top = Math.max(6, Math.min(box.height - (tooltip.offsetHeight || 95) - 6, py - 20));
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${top}px`;
    tooltip.classList.add('visible');
  };

  const showPointState = (idx) => {
    currentIdx = idx;
    const c = coords[idx];
    const pt = c.pt;
    const dotColor = pt.value < 0 && mode !== 'balance' ? 'var(--neg)' : 'var(--pos)';

    xhairV.setAttribute('x1', c.x.toFixed(1));
    xhairV.setAttribute('x2', c.x.toFixed(1));
    xhairV.setAttribute('opacity', '1');

    xhairH.setAttribute('y1', c.y.toFixed(1));
    xhairH.setAttribute('y2', c.y.toFixed(1));
    xhairH.setAttribute('opacity', '1');

    activeRing.setAttribute('cx', c.x.toFixed(1));
    activeRing.setAttribute('cy', c.y.toFixed(1));
    activeRing.setAttribute('stroke', dotColor);
    activeRing.setAttribute('opacity', '0.55');

    activeDot.setAttribute('cx', c.x.toFixed(1));
    activeDot.setAttribute('cy', c.y.toFixed(1));
    activeDot.setAttribute('fill', dotColor);
    activeDot.setAttribute('opacity', '1');

    if (isDailyBars) {
      hud.innerHTML = `
        <span class="scrub-item"><span class="scrub-k">Date</span><span class="scrub-v">${esc(pt.xLabel)}</span></span>
        <span class="scrub-item"><span class="scrub-k">Day P&amp;L</span><span class="scrub-v ${pnlClass(pt.cash)}">${fmtPnlByUnit(pt.cash, pt.rVal, true)}</span></span>
        <span class="scrub-item"><span class="scrub-k">Trades</span><span class="scrub-v">${pt.trades} (${pt.wins}W/${pt.losses}L · ${pt.winRate}%)</span></span>
        <span class="scrub-item"><span class="scrub-k">Cum P&amp;L</span><span class="scrub-v ${pnlClass(pt.cumPnl)}">${fmtMoney(pt.cumPnl, true)}</span></span>
      `;
      tooltip.innerHTML = `
        <div class="tt-head"><span>${esc(pt.xLabel)}</span><span>${pt.trades} trades</span></div>
        <div class="tt-row"><span>Daily P&amp;L</span><strong class="${pnlClass(pt.cash)}">${fmtMoney(pt.cash, true)}</strong></div>
        <div class="tt-row"><span>Win / Loss</span><strong>${pt.wins}W / ${pt.losses}L (${pt.winRate}%)</strong></div>
        <div class="tt-row"><span>Day R</span><strong>${fmtR(pt.rVal, true)}</strong></div>
        <div class="tt-row"><span>Cumulative</span><strong class="${pnlClass(pt.cumPnl)}">${fmtMoney(pt.cumPnl, true)}</strong></div>
      `;
    } else {
      const title = pt.idx === 0 ? 'Starting Balance' : `#${pt.idx} · ${pt.symbol} ${pt.direction}`;
      hud.innerHTML = `
        <span class="scrub-item"><span class="scrub-k">${esc(pt.xLabel)}</span><span class="scrub-v">${esc(title)}</span></span>
        ${
          pt.idx > 0
            ? `<span class="scrub-item"><span class="scrub-k">Trade</span><span class="scrub-v ${pnlClass(pt.cash)}">${fmtMoney(pt.cash, true)} (${fmtR(pt.rVal, true)})</span></span>`
            : ''
        }
        <span class="scrub-item"><span class="scrub-k">Cum P&amp;L</span><span class="scrub-v ${pnlClass(pt.cumPnl)}">${fmtPnlByUnit(pt.cumPnl, pt.cumR, true)}</span></span>
        <span class="scrub-item"><span class="scrub-k">Balance</span><span class="scrub-v">${fmtMoney(pt.balance)}</span></span>
        <span class="scrub-item"><span class="scrub-k">DD</span><span class="scrub-v ${pt.drawdownPct < 0 ? 'neg' : ''}">${pt.drawdownPct.toFixed(2)}%</span></span>
      `;
      tooltip.innerHTML = `
        <div class="tt-head"><span>${esc(title)}</span><span>${esc(pt.xLabel.slice(5))}</span></div>
        ${
          pt.idx > 0
            ? `<div class="tt-row"><span>Trade P&amp;L</span><strong class="${pnlClass(pt.cash)}">${fmtMoney(pt.cash, true)}</strong></div>
               <div class="tt-row"><span>R-Multiple</span><strong>${fmtR(pt.rVal, true)}</strong></div>`
            : ''
        }
        <div class="tt-row"><span>Cumulative</span><strong class="${pnlClass(pt.cumPnl)}">${fmtMoney(pt.cumPnl, true)} (${fmtPct(pt.returnPct)})</strong></div>
        <div class="tt-row"><span>Balance</span><strong>${fmtMoney(pt.balance)}</strong></div>
        <div class="tt-row"><span>Drawdown</span><strong class="${pt.drawdownPct < 0 ? 'neg' : ''}">${pt.drawdownPct.toFixed(2)}%</strong></div>
      `;
    }

    positionTooltip(c.x, c.y);
  };

  const showRangeState = (aIdx, bIdx) => {
    const lo = Math.min(aIdx, bIdx);
    const hi = Math.max(aIdx, bIdx);
    if (lo === hi) {
      dragBand.setAttribute('opacity', '0');
      dragAnchorLine.setAttribute('opacity', '0');
      showPointState(hi);
      return;
    }

    const cLo = coords[lo];
    const cHi = coords[hi];
    const pLo = cLo.pt;
    const pHi = cHi.pt;

    let deltaCash = 0;
    let deltaPct = 0;
    let tradesInRange = 0;
    let winsInRange = 0;
    let lossesInRange = 0;
    let rangePeak = -Infinity;
    let rangeMaxDD = 0;

    if (isDailyBars) {
      for (let i = lo; i <= hi; i++) {
        const sItem = series[i];
        deltaCash += sItem.cash;
        tradesInRange += sItem.trades;
        winsInRange += sItem.wins;
        lossesInRange += sItem.losses;
        if (sItem.balance > rangePeak) rangePeak = sItem.balance;
        const dd = rangePeak > 0 ? ((rangePeak - sItem.balance) / rangePeak) * 100 : 0;
        if (dd > rangeMaxDD) rangeMaxDD = dd;
      }
      deltaPct = state.baseBalance > 0 ? (deltaCash / state.baseBalance) * 100 : 0;
    } else {
      deltaCash = pHi.balance - pLo.balance;
      deltaPct = pLo.balance > 0 ? (deltaCash / pLo.balance) * 100 : 0;
      rangePeak = pLo.balance;
      for (let i = lo + 1; i <= hi; i++) {
        const sItem = series[i];
        tradesInRange += 1;
        if (sItem.outcome === 'WIN') winsInRange += 1;
        else if (sItem.outcome === 'LOSS') lossesInRange += 1;
        if (sItem.balance > rangePeak) rangePeak = sItem.balance;
        const dd = rangePeak > 0 ? ((rangePeak - sItem.balance) / rangePeak) * 100 : 0;
        if (dd > rangeMaxDD) rangeMaxDD = dd;
      }
    }

    const rangeWR = tradesInRange > 0 ? ((winsInRange / tradesInRange) * 100).toFixed(1) : '0.0';
    const isPos = deltaCash >= 0;

    dragBand.setAttribute('x', cLo.x.toFixed(1));
    dragBand.setAttribute('width', Math.max(2, cHi.x - cLo.x).toFixed(1));
    dragBand.setAttribute('fill', isPos ? 'var(--pos-soft)' : 'var(--neg-soft)');
    dragBand.setAttribute('opacity', '1');

    dragAnchorLine.setAttribute('x1', cLo.x.toFixed(1));
    dragAnchorLine.setAttribute('x2', cLo.x.toFixed(1));
    dragAnchorLine.setAttribute('opacity', '1');

    xhairV.setAttribute('x1', cHi.x.toFixed(1));
    xhairV.setAttribute('x2', cHi.x.toFixed(1));
    xhairV.setAttribute('opacity', '1');
    xhairH.setAttribute('y1', cHi.y.toFixed(1));
    xhairH.setAttribute('y2', cHi.y.toFixed(1));
    xhairH.setAttribute('opacity', '1');

    activeRing.setAttribute('cx', cHi.x.toFixed(1));
    activeRing.setAttribute('cy', cHi.y.toFixed(1));
    activeRing.setAttribute('stroke', isPos ? 'var(--pos)' : 'var(--neg)');
    activeRing.setAttribute('opacity', '0.6');
    activeDot.setAttribute('cx', cHi.x.toFixed(1));
    activeDot.setAttribute('cy', cHi.y.toFixed(1));
    activeDot.setAttribute('fill', isPos ? 'var(--pos)' : 'var(--neg)');
    activeDot.setAttribute('opacity', '1');

    hud.innerHTML = `
      <span class="scrub-range-tag">RANGE</span>
      <span class="scrub-item"><span class="scrub-v">${esc(pLo.xLabel.slice(5))} → ${esc(pHi.xLabel.slice(5))}</span></span>
      <span class="scrub-item"><span class="scrub-k">Δ P&amp;L</span><span class="scrub-v ${pnlClass(deltaCash)}">${fmtMoney(deltaCash, true)} (${fmtPct(deltaPct)})</span></span>
      <span class="scrub-item"><span class="scrub-k">Trades</span><span class="scrub-v">${tradesInRange} (${winsInRange}W/${lossesInRange}L · ${rangeWR}%)</span></span>
      <span class="scrub-item"><span class="scrub-k">Range DD</span><span class="scrub-v ${rangeMaxDD > 0 ? 'neg' : ''}">-${rangeMaxDD.toFixed(2)}%</span></span>
    `;

    tooltip.innerHTML = `
      <div class="tt-head"><span>Selected Range</span><span>${tradesInRange} trades</span></div>
      <div class="tt-row"><span>Period</span><strong>${esc(pLo.xLabel.slice(5, 10))} → ${esc(pHi.xLabel.slice(5, 10))}</strong></div>
      <div class="tt-row"><span>Net Change</span><strong class="${pnlClass(deltaCash)}">${fmtMoney(deltaCash, true)} (${fmtPct(deltaPct)})</strong></div>
      <div class="tt-row"><span>Win Rate</span><strong>${rangeWR}% (${winsInRange}W / ${lossesInRange}L)</strong></div>
      <div class="tt-row"><span>Range Max DD</span><strong class="${rangeMaxDD > 0 ? 'neg' : ''}">-${rangeMaxDD.toFixed(2)}%</strong></div>
    `;
    positionTooltip(cHi.x, cHi.y);
  };

  container.onpointerdown = (ev) => {
    if (ev.button !== 0) return;
    state.isChartDragging = true;
    container.setPointerCapture(ev.pointerId);
    dragStartIdx = nearestIndexFromEvent(ev);
    showPointState(dragStartIdx);
  };

  container.onpointermove = (ev) => {
    const idx = nearestIndexFromEvent(ev);
    if (state.isChartDragging && dragStartIdx !== null) {
      showRangeState(dragStartIdx, idx);
    } else if (idx !== currentIdx || !tooltip.classList.contains('visible')) {
      dragBand.setAttribute('opacity', '0');
      dragAnchorLine.setAttribute('opacity', '0');
      showPointState(idx);
    }
  };

  container.onpointerup = (ev) => {
    if (!state.isChartDragging) return;
    state.isChartDragging = false;
    try {
      container.releasePointerCapture(ev.pointerId);
    } catch {
      // ignore if capture was already released
    }
    const endIdx = nearestIndexFromEvent(ev);
    if (dragStartIdx !== null && dragStartIdx !== endIdx) {
      // Keep the range summary visible until mouse moves out or clicks again
      showRangeState(dragStartIdx, endIdx);
    }
    dragStartIdx = null;
  };

  container.onpointerleave = () => {
    if (state.isChartDragging) return;
    xhairV.setAttribute('opacity', '0');
    xhairH.setAttribute('opacity', '0');
    dragBand.setAttribute('opacity', '0');
    dragAnchorLine.setAttribute('opacity', '0');
    activeRing.setAttribute('opacity', '0');
    activeDot.setAttribute('opacity', '0');
    tooltip.classList.remove('visible');
    currentIdx = null;
    setDefaultHud();
  };
}

// =========================================================================
// 6-PILLAR JERVIS / ZELLA SCORE RADAR CHART
// =========================================================================

function renderZellaRadar(zs) {
  const score = Number(zs.score || 0);
  const valEl = $('#zella-score-val');
  valEl.textContent = `${score.toFixed(1)} / 100`;
  valEl.className = `score-readout ${score >= 65 ? 'pos' : score > 0 && score < 40 ? 'neg' : ''}`;

  const axes = [
    { label: 'Win %', val: Number(zs.win_pct || 0) },
    { label: 'Profit Factor', val: Number(zs.profit_factor || 0) },
    { label: 'Avg W/L', val: Number(zs.avg_win_loss || 0) },
    { label: 'Recovery', val: Number(zs.recovery_factor || 0) },
    { label: 'DD Ctrl', val: Number(zs.max_drawdown || 0) },
    { label: 'Consistency', val: Number(zs.consistency || 0) },
  ];

  const cx = 130;
  const cy = 98;
  const R = 64;
  const levels = [0.33, 0.66, 1.0];

  const ptAt = (i, frac) => {
    const angle = -Math.PI / 2 + (i * 2 * Math.PI) / axes.length;
    return [cx + Math.cos(angle) * R * frac, cy + Math.sin(angle) * R * frac];
  };

  const webSvg = levels
    .map((lvl) => {
      const pts = axes.map((_, i) => ptAt(i, lvl).map((n) => n.toFixed(1)).join(',')).join(' ');
      return `<polygon points="${pts}" fill="none" stroke="var(--border)" stroke-width="1"/>`;
    })
    .join('');

  const spokesSvg = axes
    .map((ax, i) => {
      const [x, y] = ptAt(i, 1.0);
      const [lx, ly] = ptAt(i, 1.24);
      const anchor = Math.abs(lx - cx) < 10 ? 'middle' : lx > cx ? 'start' : 'end';
      return `
        <line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="var(--border)" stroke-width="1"/>
        <text x="${lx.toFixed(1)}" y="${(ly + 3).toFixed(1)}" text-anchor="${anchor}" fill="var(--text-muted)" font-size="9.5">${ax.label}</text>
      `;
    })
    .join('');

  const polyPts = axes
    .map((ax, i) => ptAt(i, Math.max(0.08, ax.val / 100)).map((n) => n.toFixed(1)).join(','))
    .join(' ');

  const stroke = score >= 50 ? 'var(--pos)' : 'var(--neg)';
  const fill = score >= 50 ? 'var(--pos-soft)' : 'var(--neg-soft)';

  const dotsSvg = axes
    .map((ax, i) => {
      const [x, y] = ptAt(i, Math.max(0.08, ax.val / 100));
      return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="2.5" fill="${stroke}"><title>${ax.label}: ${ax.val.toFixed(0)}/100</title></circle>`;
    })
    .join('');

  $('#zella-radar-box').innerHTML = `
    <svg viewBox="0 0 260 196">
      ${webSvg}
      ${spokesSvg}
      <polygon points="${polyPts}" fill="${fill}" stroke="${stroke}" stroke-width="1.5"/>
      ${dotsSvg}
    </svg>
  `;
}

function renderBotSplit(bd) {
  const entries = [
    { key: 'forex', name: 'Forex & Gold' },
    { key: 'nasdaq', name: 'NASDAQ-100' },
    { key: 'scalper', name: 'Jarvis Scalper' },
    { key: 'manual', name: 'Manual' },
  ].filter((e) => bd[e.key] || e.key !== 'manual');

  $('#bot-breakdown-box').innerHTML = entries
    .map((e) => {
      const d = bd[e.key] || { trades: 0, wins: 0, losses: 0, win_rate: 0, net_profit: 0 };
      return `
        <div class="bot-row">
          <span class="bot-row-name">${e.name}</span>
          <span class="bot-row-meta">${d.trades}t · ${d.win_rate}% WR</span>
          <span class="${pnlClass(d.net_profit)} mono">${fmtMoney(d.net_profit, true)}</span>
        </div>`;
    })
    .join('');
}

// =========================================================================
// TAB 2: MT5 REPORT & PLAYBOOK
// =========================================================================

function renderMT5Report(ov) {
  const s = ov.report.summary;
  const cols = [
    [
      ['Total Net Profit', fmtMoney(s.total_net_profit, true), pnlClass(s.total_net_profit)],
      ['Return %', fmtPct(s.return_pct), pnlClass(s.return_pct)],
      ['Gross Profit', fmtMoney(s.gross_profit, true), 'pos'],
      ['Gross Loss', fmtMoney(s.gross_loss), 'neg'],
      ['Commissions & Swaps', fmtMoney(s.total_costs), s.total_costs < 0 ? 'neg' : ''],
      ['Profit Factor', s.profit_factor >= 99 ? '∞' : Number(s.profit_factor).toFixed(2), ''],
      ['Expected Payoff', fmtMoney(s.expected_payoff, true), pnlClass(s.expected_payoff)],
      ['Recovery Factor', s.recovery_factor >= 99 ? '∞' : Number(s.recovery_factor).toFixed(2), ''],
    ],
    [
      ['Total Trades', String(s.total_trades), ''],
      ['Win / Loss / BE', `${s.wins} / ${s.losses} / ${s.breakevens}`, ''],
      ['Trade Win Rate', `${Number(s.win_rate).toFixed(2)}%`, s.win_rate >= 50 ? 'pos' : 'neg'],
      ['Day Win Rate', `${Number(s.day_win_rate || 0).toFixed(1)}% (${s.winning_days || 0}/${s.trading_days || 0}d)`, ''],
      ['Average Win', fmtMoney(s.avg_win, true), 'pos'],
      ['Average Loss', fmtMoney(s.avg_loss), 'neg'],
      ['Avg Win / Avg Loss', Number(s.payoff_ratio).toFixed(2), ''],
      ['Average / Total R', `${fmtR(s.avg_r)} / ${fmtR(s.total_r)}`, pnlClass(s.total_r)],
    ],
    [
      ['Max Drawdown', `${fmtMoney(-s.max_drawdown_cash)} (${Number(s.max_drawdown_pct).toFixed(2)}%)`, s.max_drawdown_cash > 0 ? 'neg' : ''],
      ['Sharpe Ratio', Number(s.sharpe_ratio).toFixed(2), ''],
      ['LR Correlation', Number(s.lr_correlation).toFixed(3), ''],
      ['Z-Score (Conf.)', `${Number(s.z_score).toFixed(2)} (${Number(s.z_confidence).toFixed(1)}%)`, ''],
      ['Largest Win / Loss', `${fmtCompactMoney(s.largest_win, true)} / ${fmtCompactMoney(s.largest_loss)}`, ''],
      ['Best / Worst Day', `${fmtCompactMoney(s.best_day, true)} / ${fmtCompactMoney(s.worst_day)}`, ''],
      ['Longs / Shorts WR', `${s.long_win_rate}% (${s.long_trades}) / ${s.short_win_rate}% (${s.short_trades})`, ''],
      ['Avg Hold Time', fmtDuration(s.avg_duration_minutes), ''],
    ],
  ];

  $('#mt5-report-grid').innerHTML = cols
    .map(
      (col) => `
      <div class="report-col">
        ${col
          .map(
            ([k, v, cls]) => `
          <div class="report-row">
            <span class="report-k">${k}</span>
            <span class="report-v ${cls}">${v}</span>
          </div>`
          )
          .join('')}
      </div>`
    )
    .join('');

  renderMiniBarChart('#weekday-chart-box', ov.report.weekday_stats || []);
  renderMiniBarChart('#hourly-chart-box', ov.report.hourly_stats || []);

  // Playbook / Setup Breakdown
  const setups = ov.report.setup_stats || [];
  $('#setup-stats-body').innerHTML = setups.length
    ? setups
        .map(
          (r) => `
        <tr>
          <td>${esc(r.setup)}</td>
          <td class="num">${r.trades}</td>
          <td class="num pos">${r.wins}</td>
          <td class="num neg">${r.losses}</td>
          <td class="num">${r.win_rate}%</td>
          <td class="num ${pnlClass(r.avg_r)}">${fmtR(r.avg_r, true)}</td>
          <td class="num">${r.profit_factor >= 99 ? '∞' : Number(r.profit_factor).toFixed(2)}</td>
          <td class="num ${pnlClass(r.net_profit)}">${fmtMoney(r.net_profit, true)}</td>
        </tr>`
        )
        .join('')
    : '<tr><td colspan="8" class="empty-cell">No setup data yet.</td></tr>';

  // Symbol Breakdown
  const syms = ov.report.symbol_stats || [];
  $('#symbol-stats-body').innerHTML = syms.length
    ? syms
        .map(
          (r) => `
        <tr>
          <td>${esc(r.symbol)}</td>
          <td class="num">${r.trades}</td>
          <td class="num pos">${r.wins}</td>
          <td class="num neg">${r.losses}</td>
          <td class="num">${r.breakevens}</td>
          <td class="num">${r.win_rate}%</td>
          <td class="num">${r.profit_factor >= 99 ? '∞' : Number(r.profit_factor).toFixed(2)}</td>
          <td class="num ${pnlClass(r.avg_profit)}">${fmtMoney(r.avg_profit, true)}</td>
          <td class="num ${pnlClass(r.costs)}">${fmtMoney(r.costs)}</td>
          <td class="num ${pnlClass(r.net_profit)}">${fmtMoney(r.net_profit, true)}</td>
        </tr>`
        )
        .join('')
    : '<tr><td colspan="10" class="empty-cell">No symbol statistics yet.</td></tr>';
}

function renderMiniBarChart(selector, items) {
  const el = $(selector);
  if (!items.length) {
    el.innerHTML = '<div class="empty-cell">No data for this period.</div>';
    return;
  }
  const W = 520;
  const H = 180;
  const pad = { top: 14, right: 12, bottom: 26, left: 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const vals = items.map((x) => Number(x.net_profit || 0));
  const minV = Math.min(0, ...vals);
  const maxV = Math.max(0, ...vals);
  const span = Math.max(1, maxV - minV);
  const yAt = (v) => pad.top + ((maxV - v) / span) * plotH;
  const zeroY = yAt(0);

  const step = plotW / items.length;
  const barW = Math.max(10, Math.min(34, step * 0.54));

  const bars = items
    .map((item, i) => {
      const v = Number(item.net_profit || 0);
      const x = pad.left + i * step + (step - barW) / 2;
      const y = Math.min(yAt(v), zeroY);
      const h = Math.max(2, Math.abs(zeroY - yAt(v)));
      const fill = v >= 0 ? 'var(--pos)' : 'var(--neg)';
      return `
        <g>
          <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="2" fill="${fill}" opacity="0.82">
            <title>${esc(item.label)}: ${fmtMoney(v, true)} (${item.trades} trades, ${item.wins}W)</title>
          </rect>
          <text x="${(x + barW / 2).toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="var(--text-dim)" font-size="9.5">${esc(item.label)}</text>
        </g>`;
    })
    .join('');

  el.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}">
      <line x1="${pad.left}" y1="${zeroY.toFixed(1)}" x2="${W - pad.right}" y2="${zeroY.toFixed(1)}" stroke="var(--border-strong)" stroke-width="1"/>
      <text x="${pad.left - 6}" y="${pad.top + 4}" text-anchor="end" fill="var(--text-dim)" font-size="9.5">${esc(fmtCompactMoney(maxV, true))}</text>
      <text x="${pad.left - 6}" y="${pad.top + plotH}" text-anchor="end" fill="var(--text-dim)" font-size="9.5">${esc(fmtCompactMoney(minV, true))}</text>
      ${bars}
    </svg>
  `;
}

// =========================================================================
// TAB 3: TRADE LOG
// =========================================================================

function renderHistoryTable(trades) {
  const body = $('#history-body');
  if (!trades.length) {
    body.innerHTML = '<tr><td colspan="20" class="empty-cell">No trades match the current filter.</td></tr>';
    return;
  }

  body.innerHTML = trades
    .map((t) => {
      const d = t.digits || 5;
      const fees = Number(t.commission || 0) + Number(t.swap || 0) + Number(t.fee || 0);
      const sideCls = t.direction === 'BUY' ? 'tag-buy' : 'tag-sell';
      const outCls = t.outcome === 'WIN' ? 'tag-win' : t.outcome === 'LOSS' ? 'tag-loss' : '';
      const reason = tradeReasonText(t);
      return `
        <tr class="clickable" data-hist-trade="${t.position_id}">
          <td class="mono">#${t.position_id}</td>
          <td><span class="tag-subtle">${botLabel(t.bot)}</span></td>
          <td>${esc(t.symbol)}</td>
          <td><span class="tag ${sideCls}">${t.direction}</span></td>
          <td class="num">${Number(t.volume).toFixed(2)}</td>
          <td class="mono">${fmtShortTime(t.open_time)}</td>
          <td class="mono">${fmtShortTime(t.close_time)}</td>
          <td class="num">${fmtDuration(t.duration_minutes)}</td>
          <td class="num">${Number(t.entry_price).toFixed(d)}</td>
          <td class="num">${Number(t.exit_price).toFixed(d)}</td>
          <td class="num">${t.sl > 0 ? Number(t.sl).toFixed(d) : '—'}</td>
          <td class="num">${t.tp > 0 ? Number(t.tp).toFixed(d) : '—'}</td>
          <td class="num ${pnlClass(t.gross_profit)}">${fmtMoney(t.gross_profit, true)}</td>
          <td class="num ${pnlClass(fees)}">${fmtMoney(fees)}</td>
          <td class="num ${pnlClass(t.net_profit)}">${fmtPnlByUnit(t.net_profit, t.r_multiple, true)}</td>
          <td class="num">${fmtR(t.r_multiple, true)}</td>
          <td><span class="tag ${outCls}">${t.outcome}</span></td>
          <td>${renderGradePill(t.grade)}</td>
          <td class="reason-cell" title="${esc(reason || '—')}">${esc(reason || '—')}</td>
          <td><span class="hint">${t.notes ? '●' : '+'}</span></td>
        </tr>`;
    })
    .join('');

  body.querySelectorAll('[data-hist-trade]').forEach((row) => {
    row.addEventListener('click', () => {
      const id = Number(row.dataset.histTrade);
      const found = trades.find((x) => x.position_id === id);
      if (found) openTradeDialog(found);
    });
  });
}

// =========================================================================
// TAB 4: TRADING JOURNAL (CALENDAR + DAILY / WEEKLY / MONTHLY)
// =========================================================================

function renderJournal(data) {
  const j = data.journal;
  const cal = j.calendar;
  $('#cal-month-title').textContent = cal.month_label;
  const ms = cal.summary;
  $('#cal-month-stats').innerHTML = `
    <span class="${pnlClass(ms.net_profit)}">${fmtPnlByUnit(ms.net_profit, ms.r_total, true)}</span>
    <span class="hint">${ms.trades} trades · ${ms.wins}W / ${ms.losses}L (${ms.win_rate}%)</span>
  `;

  const showCal = state.journalView === 'calendar';
  $('#journal-calendar-card').classList.toggle('hidden', !showCal);
  $('#cal-nav').classList.toggle('hidden', !showCal);
  $('#journal-ledger-card').classList.toggle('hidden', showCal);

  if (showCal) {
    $('#calendar-body').innerHTML = cal.weeks
      .map((wk) => {
        const dayCells = wk.days
          .map((d) => {
            const cls = [
              'cal-cell',
              d.in_month ? '' : 'out-month',
              d.trades > 0 && d.net_profit > 5 ? 'day-pos' : '',
              d.trades > 0 && d.net_profit < -5 ? 'day-neg' : '',
            ]
              .filter(Boolean)
              .join(' ');
            const pnlHtml =
              d.trades > 0
                ? `<div class="cal-cell-pnl ${pnlClass(d.net_profit)}">${fmtPnlByUnit(d.net_profit, d.r_total, true, true)}</div>
                   <div class="cal-cell-meta">${d.trades}t · ${d.win_rate}%</div>`
                : `<div class="cal-cell-meta">—</div>`;
            return `
              <button type="button" class="${cls}" data-cal-day="${d.date}">
                <div class="cal-cell-top">
                  <span>${d.day}</span>
                  ${d.has_note ? '<span class="note-dot" title="Journal reflection saved"></span>' : ''}
                </div>
                ${pnlHtml}
              </button>`;
          })
          .join('');

        const ws = wk.summary;
        return `
          <div class="cal-week-row">
            ${dayCells}
            <button type="button" class="cal-week-sum" data-cal-week="${wk.week_key}">
              <span class="wk-lbl">${wk.week_key.slice(5)}</span>
              <span class="wk-val ${ws.trades ? pnlClass(ws.net_profit) : 'be'}">${ws.trades ? fmtPnlByUnit(ws.net_profit, ws.r_total, true, true) : '—'}</span>
              <span class="wk-sub">${ws.trades ? `${ws.trades}t · ${ws.win_rate}%` : ''}</span>
            </button>
          </div>`;
      })
      .join('');

    $('#calendar-body').querySelectorAll('[data-cal-day]').forEach((btn) => {
      btn.addEventListener('click', () => openPeriodDialog('daily', btn.dataset.calDay));
    });
    $('#calendar-body').querySelectorAll('[data-cal-week]').forEach((btn) => {
      btn.addEventListener('click', () => openPeriodDialog('weekly', btn.dataset.calWeek));
    });
  } else {
    const viewType = state.journalView;
    const rows = j[viewType] || [];
    const titles = { daily: 'Daily Journal', weekly: 'Weekly Journal', monthly: 'Monthly Journal' };
    $('#ledger-title').textContent = titles[viewType] || 'Journal';
    const body = $('#ledger-body');
    if (!rows.length) {
      body.innerHTML = '<tr><td colspan="11" class="empty-cell">No trading periods recorded yet.</td></tr>';
    } else {
      body.innerHTML = rows
        .map(
          (r) => `
          <tr class="clickable" data-period-type="${viewType}" data-period-key="${r.period_key}">
            <td class="mono">${esc(r.label)}</td>
            <td class="num">${r.trades}</td>
            <td class="num"><span class="pos">${r.wins}</span> / <span class="neg">${r.losses}</span> / ${r.breakevens}</td>
            <td class="num">${r.win_rate}%</td>
            <td class="num ${pnlClass(r.gross_profit)}">${fmtMoney(r.gross_profit, true)}</td>
            <td class="num ${pnlClass(r.costs)}">${fmtMoney(r.costs)}</td>
            <td class="num ${pnlClass(r.net_profit)}">${fmtMoney(r.net_profit, true)}</td>
            <td class="num ${pnlClass(r.r_total)}">${fmtR(r.r_total, true)}</td>
            <td class="hint">${esc(r.mood || '—')} ${r.plan_followed ? '· Plan ✓' : '· Deviated'}</td>
            <td class="hint">${esc((r.note || '').slice(0, 56))}${(r.note || '').length > 56 ? '…' : ''}</td>
            <td class="num"><span class="link-btn">${r.note ? 'Edit' : '+ Note'}</span></td>
          </tr>`
        )
        .join('');

      body.querySelectorAll('[data-period-key]').forEach((row) => {
        row.addEventListener('click', () => openPeriodDialog(row.dataset.periodType, row.dataset.periodKey));
      });
    }
  }
}

// =========================================================================
// TAB 5: BOT CONTROLS (MASTER & PER-PAIR SWITCHBOARD)
// =========================================================================

function renderControlCenter(ov) {
  const c = ov.control;
  if (!c) return;

  const symPerf = {};
  for (const r of ov.report.symbol_stats || []) {
    symPerf[r.symbol] = r;
  }

  const scMaster = $('#switch-scalper-master');
  if (scMaster) {
    scMaster.checked = !!c.scalper_enabled;
    $('#sc-master-label').textContent = c.scalper_enabled ? 'ON' : 'PAUSED';
  }

  const scEntries = Object.entries(c.scalper_pairs || {});
  const scActive = scEntries.filter(([, on]) => on).length;
  const scCountEl = $('#sc-active-count');
  if (scCountEl) scCountEl.textContent = `${scActive} / ${scEntries.length} active`;

  const scPairsBox = $('#scalper-pair-switches');
  if (scPairsBox) {
    scPairsBox.innerHTML = scEntries
      .map(([sym, enabled]) => {
        const p = symPerf[sym];
        const meta = p
          ? `${p.trades}t · ${p.win_rate}% WR · <span class="${pnlClass(p.net_profit)}">${fmtMoney(p.net_profit, true)}</span>`
          : 'M1 scalping pair';
        return `
          <div class="pair-row ${enabled ? '' : 'is-off'}">
            <div class="pair-info">
              <span class="pair-sym">${esc(sym)}</span>
              <span class="pair-sub">${meta}</span>
            </div>
            <label class="switch-inline">
              <span class="switch-state">${enabled ? 'ON' : 'OFF'}</span>
              <input type="checkbox" class="toggle-input" role="switch" data-sc-pair="${esc(sym)}" ${enabled ? 'checked' : ''} />
            </label>
          </div>`;
      })
      .join('');

    scPairsBox.querySelectorAll('[data-sc-pair]').forEach((inp) => {
      inp.addEventListener('change', async () => {
        const pair = inp.dataset.scPair;
        const enabled = inp.checked;
        await saveControl(
          { scalper_pairs: { [pair]: enabled } },
          `Jarvis Scalper ${pair} ${enabled ? 'enabled LIVE' : 'paused LIVE'}`
        );
      });
    });
  }

  const scEngineLabels = {
    sweep: ['Liquidity Sweep + Full-Body Engulf', 'M1 stop-hunt sweep + directional engulf'],
    pullback: ['3-Bar BOS Displacement Pullback', 'H1/M15/M5 anti-reversal + M1 BOS thrust'],
  };
  const scEngBox = $('#scalper-engine-switches');
  if (scEngBox) {
    scEngBox.innerHTML = Object.entries(c.scalper_engines || {})
      .map(([key, enabled]) => {
        const [title, desc] = scEngineLabels[key] || [key, ''];
        return `
          <div class="pair-row ${enabled ? '' : 'is-off'}">
            <div class="pair-info">
              <span class="pair-sym">${esc(title)}</span>
              <span class="pair-sub">${esc(desc)}</span>
            </div>
            <label class="switch-inline">
              <span class="switch-state">${enabled ? 'ON' : 'OFF'}</span>
              <input type="checkbox" class="toggle-input" role="switch" data-sc-engine="${esc(key)}" ${enabled ? 'checked' : ''} />
            </label>
          </div>`;
      })
      .join('');

    scEngBox.querySelectorAll('[data-sc-engine]').forEach((inp) => {
      inp.addEventListener('change', async () => {
        const eng = inp.dataset.scEngine;
        const enabled = inp.checked;
        await saveControl(
          { scalper_engines: { [eng]: enabled } },
          `Jarvis Scalper engine "${eng}" ${enabled ? 'ON' : 'OFF'}`
        );
      });
    });
  }

  const fxMaster = $('#switch-forex-master');
  fxMaster.checked = !!c.forex_enabled;
  $('#fx-master-label').textContent = c.forex_enabled ? 'ON' : 'PAUSED';

  const nqMaster = $('#switch-nasdaq-master');
  nqMaster.checked = !!c.nasdaq_enabled;
  $('#nq-master-label').textContent = c.nasdaq_enabled ? 'ON' : 'PAUSED';

  const fxEntries = Object.entries(c.forex_pairs || {});
  const fxActive = fxEntries.filter(([, on]) => on).length;
  $('#fx-active-count').textContent = `${fxActive} / ${fxEntries.length} active`;

  $('#forex-pair-switches').innerHTML = fxEntries
    .map(([sym, enabled]) => {
      const p = symPerf[sym];
      const meta = p
        ? `${p.trades}t · ${p.win_rate}% WR · <span class="${pnlClass(p.net_profit)}">${fmtMoney(p.net_profit, true)}</span>`
        : 'No closed trades yet';
      return `
        <div class="pair-row ${enabled ? '' : 'is-off'}">
          <div class="pair-info">
            <span class="pair-sym">${esc(sym)}</span>
            <span class="pair-sub">${meta}</span>
          </div>
          <label class="switch-inline">
            <span class="switch-state">${enabled ? 'ON' : 'OFF'}</span>
            <input type="checkbox" class="toggle-input" role="switch" data-fx-pair="${esc(sym)}" ${enabled ? 'checked' : ''} />
          </label>
        </div>`;
    })
    .join('');

  $('#forex-pair-switches').querySelectorAll('[data-fx-pair]').forEach((inp) => {
    inp.addEventListener('change', async () => {
      const pair = inp.dataset.fxPair;
      const enabled = inp.checked;
      await saveControl({ forex_pairs: { [pair]: enabled } }, `${pair} ${enabled ? 'enabled' : 'paused'}`);
    });
  });

  const nqEntries = Object.entries(c.nasdaq_pairs || {});
  $('#nasdaq-pair-switches').innerHTML = nqEntries
    .map(([sym, enabled]) => {
      const p = symPerf[sym];
      const meta = p
        ? `${p.trades}t · ${p.win_rate}% WR · <span class="${pnlClass(p.net_profit)}">${fmtMoney(p.net_profit, true)}</span>`
        : 'US Tech 100 Index';
      return `
        <div class="pair-row ${enabled ? '' : 'is-off'}">
          <div class="pair-info">
            <span class="pair-sym">${esc(sym)}</span>
            <span class="pair-sub">${meta}</span>
          </div>
          <label class="switch-inline">
            <span class="switch-state">${enabled ? 'ON' : 'OFF'}</span>
            <input type="checkbox" class="toggle-input" role="switch" data-nq-pair="${esc(sym)}" ${enabled ? 'checked' : ''} />
          </label>
        </div>`;
    })
    .join('');

  $('#nasdaq-pair-switches').querySelectorAll('[data-nq-pair]').forEach((inp) => {
    inp.addEventListener('change', async () => {
      const pair = inp.dataset.nqPair;
      const enabled = inp.checked;
      await saveControl({ nasdaq_pairs: { [pair]: enabled } }, `${pair} ${enabled ? 'enabled' : 'paused'}`);
    });
  });

  const engineLabels = {
    orb: ['Engine A · Crabel NY Vol Breakout', 'NY Open ±0.52×D1 ATR · Mon–Thu → 15:50 ET EOD'],
    crabel: ['Engine A · Crabel NY Vol Breakout', 'NY Open ±0.52×D1 ATR · Mon–Thu → 15:50 ET EOD'],
    vwap_pullback: ['Engine B · Connors D1 Dip-Buy Bounce', 'D1 > EMA200 (RSI2<15 | IBS<0.20) → Exit > EMA5'],
    connors: ['Engine B · Connors D1 Dip-Buy Bounce', 'D1 > EMA200 (RSI2<15 | IBS<0.20) → Exit > EMA5'],
    premarket: ['Engine C · H1 Donchian(20) Breakout', 'D1 EMA20/50 + Weekly Open · Mon–Thu → 2.5R TP'],
    donchian: ['Engine C · H1 Donchian(20) Breakout', 'D1 EMA20/50 + Weekly Open · Mon–Thu → 2.5R TP'],
  };
  $('#nasdaq-engine-switches').innerHTML = Object.entries(c.nasdaq_engines || {})
    .map(([key, enabled]) => {
      const [title, desc] = engineLabels[key] || [key, ''];
      return `
        <div class="pair-row ${enabled ? '' : 'is-off'}">
          <div class="pair-info">
            <span class="pair-sym">${esc(title)}</span>
            <span class="pair-sub">${esc(desc)}</span>
          </div>
          <label class="switch-inline">
            <span class="switch-state">${enabled ? 'ON' : 'OFF'}</span>
            <input type="checkbox" class="toggle-input" role="switch" data-nq-engine="${esc(key)}" ${enabled ? 'checked' : ''} />
          </label>
        </div>`;
    })
    .join('');

  $('#nasdaq-engine-switches').querySelectorAll('[data-nq-engine]').forEach((inp) => {
    inp.addEventListener('change', async () => {
      const eng = inp.dataset.nqEngine;
      const enabled = inp.checked;
      await saveControl({ nasdaq_engines: { [eng]: enabled } }, `Engine "${eng}" ${enabled ? 'ON' : 'OFF'}`);
    });
  });
}

async function saveControl(patch, toastMsg) {
  try {
    const res = await apiPut('/api/control', patch);
    if (res.control) {
      state.control = res.control;
      if (state.overview) {
        state.overview.control = res.control;
        renderControlCenter(state.overview);
      }
      showToast(toastMsg);
    }
  } catch (err) {
    showToast(`Failed to save control: ${err.message}`);
  }
}

// =========================================================================
// DIRECT MT5 CLOSE / PARTIAL CLOSE POSITION MODAL
// =========================================================================

function stepPrecision(step) {
  const s = Number(step || 0.01);
  if (s <= 0 || s >= 1) return 0;
  return Math.max(0, Math.round(-Math.log10(s)));
}

function normalizePartialLots(pos, rawLots) {
  const vStep = Number(pos.volume_step || 0.01);
  const vMin = Number(pos.volume_min || 0.01);
  const total = Number(pos.volume || 0);
  const prec = stepPrecision(vStep);
  if (rawLots >= total - vStep * 0.5) {
    return { lots: Number(total.toFixed(prec)), remaining: 0, pct: 100, valid: true, err: '' };
  }
  let lots = Number((Math.round(rawLots / vStep) * vStep).toFixed(prec));
  if (lots < vMin) {
    return { lots, remaining: total, pct: 0, valid: false, err: `Minimum lot size is ${vMin}.` };
  }
  let rem = Number((total - lots).toFixed(prec));
  if (rem > 0 && rem < vMin) {
    const adj = Number((lots - vStep).toFixed(prec));
    const adjRem = Number((total - adj).toFixed(prec));
    if (adj >= vMin && adjRem >= vMin) {
      lots = adj;
      rem = adjRem;
    } else {
      return {
        lots,
        remaining: rem,
        pct: Math.round((lots / total) * 100),
        valid: false,
        err: `Remaining ${rem} lots is below min lot (${vMin}). Use 100%.`,
      };
    }
  }
  return { lots, remaining: Math.max(0, rem), pct: Math.round((lots / total) * 100), valid: true, err: '' };
}

function updateClosePreview(fromInput = false) {
  const pos = state.pendingClosePos;
  if (!pos) return;
  const total = Number(pos.volume || 0);
  const vStep = Number(pos.volume_step || 0.01);
  const prec = stepPrecision(vStep);
  const lotsInput = $('#close-pos-lots');

  let targetLots;
  if (fromInput) {
    targetLots = Number(lotsInput.value || 0);
  } else {
    targetLots = state.closePercent >= 100 ? total : total * (state.closePercent / 100);
  }

  const calc = normalizePartialLots(pos, targetLots);
  state.closeCustomLots = calc.lots;
  if (!fromInput) {
    lotsInput.value = calc.lots.toFixed(prec);
  }

  const netFloat = Number(pos.profit || 0) + Number(pos.swap || 0);
  const estPnl = total > 0 ? netFloat * (calc.lots / total) : 0;

  $('#close-pos-summary').innerHTML = `
    <span>Closing <strong>${calc.lots.toFixed(prec)}</strong> lots (<strong class="${pnlClass(estPnl)}">${fmtMoney(estPnl, true)}</strong>)</span>
    <span>Remaining <strong>${calc.remaining.toFixed(prec)}</strong> lots</span>
  `;

  const errEl = $('#close-pos-error');
  const btn = $('#close-pos-confirm');
  if (!calc.valid) {
    errEl.textContent = calc.err;
    errEl.classList.remove('hidden');
    btn.disabled = true;
    btn.textContent = 'Invalid Volume';
  } else {
    errEl.classList.add('hidden');
    btn.disabled = false;
    btn.textContent =
      calc.remaining <= 0
        ? `Close 100% (${calc.lots.toFixed(prec)} lots)`
        : `Close ${calc.pct}% (${calc.lots.toFixed(prec)} lots)`;
  }
}

function openCloseDialog(pos) {
  state.pendingClosePos = pos;
  state.closePercent = 100;
  const d = pos.digits || 5;
  const vStep = Number(pos.volume_step || 0.01);
  const vMin = Number(pos.volume_min || 0.01);
  const netFloat = Number(pos.profit || 0) + Number(pos.swap || 0);

  $('#close-pos-title').textContent = `Close #${pos.ticket} · ${pos.symbol} ${pos.direction}`;
  $('#close-pos-sub').textContent = `${botLabel(pos.bot)} · Opened ${fmtTime(pos.open_time)} UTC`;
  const closeReason = tradeReasonText(pos);
  const closeReasonEl = $('#close-pos-reason');
  if (pos.grade || closeReason) {
    closeReasonEl.innerHTML = `${renderGradePill(pos.grade)}<div class="reason-text"><strong>Why the bot entered:</strong> ${esc(closeReason || 'Automated bot entry')}</div>`;
    closeReasonEl.classList.remove('hidden');
  } else {
    closeReasonEl.innerHTML = '';
    closeReasonEl.classList.add('hidden');
  }
  $('#close-pos-details').innerHTML = `
    <div class="kv-item"><div class="kv-k">Open Volume</div><div class="kv-v">${Number(pos.volume).toFixed(2)} lots</div></div>
    <div class="kv-item"><div class="kv-k">Entry</div><div class="kv-v">${Number(pos.open_price).toFixed(d)}</div></div>
    <div class="kv-item"><div class="kv-k">Live Price</div><div class="kv-v">${Number(pos.current_price).toFixed(d)}</div></div>
    <div class="kv-item"><div class="kv-k">Floating P&amp;L</div><div class="kv-v ${pnlClass(netFloat)}">${fmtMoney(netFloat, true)}</div></div>
  `;

  const lotsInput = $('#close-pos-lots');
  lotsInput.step = String(vStep);
  lotsInput.min = String(vMin);
  lotsInput.max = String(pos.volume);

  $$('[data-close-pct]').forEach((b) => b.classList.toggle('active', Number(b.dataset.closePct) === 100));

  // Only show the MT5 API notice when MT5 explicitly reports it is disabled
  const acct = state.overview?.account;
  const warnEl = $('#close-pos-api-warn');
  if (acct && acct.connected && acct.tradeapi_disabled === true) {
    warnEl.innerHTML =
      '<strong>MT5 Python API trading is currently blocked:</strong> In MT5 press <code>Ctrl + O</code> → <strong>Expert Advisors</strong> → uncheck <strong>"Disable algorithmic trading via external Python API"</strong> → click <strong>OK</strong>.';
    warnEl.classList.remove('hidden');
  } else if (acct && acct.connected && acct.trade_allowed === false) {
    warnEl.innerHTML =
      '<strong>MT5 Algo Trading is OFF:</strong> Press <code>Ctrl + E</code> (or click the Algo Trading button green) in MetaTrader 5 to enable closing.';
    warnEl.classList.remove('hidden');
  } else {
    warnEl.innerHTML = '';
    warnEl.classList.add('hidden');
  }

  $('#close-pos-error').classList.add('hidden');
  updateClosePreview(false);
  $('#close-pos-dialog').showModal();
}

async function confirmClosePosition() {
  const pos = state.pendingClosePos;
  if (!pos) return;
  const btn = $('#close-pos-confirm');
  const errEl = $('#close-pos-error');

  const targetLots = Number(state.closeCustomLots || pos.volume);
  const vStep = Number(pos.volume_step || 0.01);
  const isFull = targetLots >= Number(pos.volume) - vStep * 0.5;

  // Guard against talking to an outdated server process that only knows 100% close
  if (!isFull && !state.overview?.capabilities?.partial_close) {
    errEl.textContent =
      'Restart your local server (close the terminal and run start_dashboard.bat) once so partial closing is active.';
    errEl.classList.remove('hidden');
    return;
  }

  btn.disabled = true;
  btn.textContent = 'Executing…';
  errEl.classList.add('hidden');

  const payload = isFull
    ? { percent: 100 }
    : state.closePercent > 0 && state.closePercent < 100
      ? { percent: state.closePercent, volume: targetLots }
      : { volume: targetLots };

  try {
    const res = await apiPost(`/api/positions/${pos.ticket}/close`, payload);
    if (res.ok) {
      $('#close-pos-dialog').close();
      state.pendingClosePos = null;
      const msg = res.is_partial
        ? `Partially closed ${res.closed_volume} lots of ${pos.symbol} (${res.remaining_volume} lots left) @ ${res.close_price}`
        : `Closed #${pos.ticket} (${pos.symbol} ${res.closed_volume} lots) @ ${res.close_price}`;
      showToast(msg);
      await refreshAll();
    } else {
      errEl.textContent = res.error || 'Failed to close position';
      errEl.classList.remove('hidden');
      showToast(res.error || 'Failed to close position');
      updateClosePreview(true);
    }
  } catch (err) {
    errEl.textContent = `Close request failed: ${err.message}`;
    errEl.classList.remove('hidden');
    updateClosePreview(true);
  }
}

// =========================================================================
// TRADE & PERIOD JOURNAL DIALOGS
// =========================================================================

function openTradeDialog(t) {
  const d = t.digits || 5;
  $('#trade-dialog-title').textContent = `${t.symbol} ${t.direction} · #${t.position_id}`;
  $('#trade-dialog-sub').textContent = `${botLabel(t.bot)} · ${fmtTime(t.open_time)} → ${fmtTime(t.close_time)} UTC`;

  const trReason = tradeReasonText(t);
  const trReasonEl = $('#trade-dialog-reason');
  if (t.grade || trReason) {
    trReasonEl.innerHTML = `${renderGradePill(t.grade)}<div class="reason-text"><strong>Bot Entry Rationale:</strong> ${esc(trReason || '—')}</div>`;
    trReasonEl.classList.remove('hidden');
  } else {
    trReasonEl.innerHTML = '';
    trReasonEl.classList.add('hidden');
  }

  const fees = Number(t.commission || 0) + Number(t.swap || 0) + Number(t.fee || 0);
  $('#trade-dialog-metrics').innerHTML = `
    <div class="kv-item"><div class="kv-k">Net P&amp;L</div><div class="kv-v ${pnlClass(t.net_profit)}">${fmtMoney(t.net_profit, true)}</div></div>
    <div class="kv-item"><div class="kv-k">Gross / Fees</div><div class="kv-v">${fmtCompactMoney(t.gross_profit, true)} / ${fmtCompactMoney(fees)}</div></div>
    <div class="kv-item"><div class="kv-k">Entry → Exit</div><div class="kv-v">${Number(t.entry_price).toFixed(d)} → ${Number(t.exit_price).toFixed(d)}</div></div>
    <div class="kv-item"><div class="kv-k">R / Hold</div><div class="kv-v">${fmtR(t.r_multiple, true)} · ${fmtDuration(t.duration_minutes)}</div></div>
  `;

  $('#tj-position-id').value = String(t.position_id);
  $('#tj-grade').value = t.grade || '';
  $('#tj-setup').value = t.setup_tag || t.comment || '';
  $('#tj-emotion').value = t.emotion_tag || '';
  $('#tj-session').value = t.session_tag || '';
  $('#tj-notes').value = t.notes || '';
  $('#tj-lessons').value = t.lessons || '';
  $('#tj-reviewed').checked = !!t.reviewed;
  $('#trade-dialog').showModal();
}

function openPeriodDialog(periodType, periodKey) {
  const data = state.journalData;
  if (!data) return;
  const rows = data.journal[periodType] || [];
  const row = rows.find((r) => r.period_key === periodKey) || {
    period_key: periodKey,
    label: periodKey,
    trades: 0,
    wins: 0,
    losses: 0,
    breakevens: 0,
    win_rate: 0,
    net_profit: 0,
    r_total: 0,
    mood: '',
    plan_followed: true,
    note: '',
  };

  const labelMap = { daily: 'Daily Reflection', weekly: 'Weekly Review', monthly: 'Monthly Review' };
  $('#period-dialog-title').textContent = `${labelMap[periodType] || 'Review'} · ${periodKey}`;
  $('#period-dialog-sub').textContent = `${row.trades} trades · ${row.wins}W / ${row.losses}L / ${row.breakevens}BE`;

  $('#period-dialog-stats').innerHTML = `
    <div class="kv-item"><div class="kv-k">Net P&amp;L</div><div class="kv-v ${pnlClass(row.net_profit)}">${fmtMoney(row.net_profit, true)}</div></div>
    <div class="kv-item"><div class="kv-k">Win Rate</div><div class="kv-v">${row.win_rate}%</div></div>
    <div class="kv-item"><div class="kv-k">Trades</div><div class="kv-v">${row.trades} (${row.wins}W/${row.losses}L)</div></div>
    <div class="kv-item"><div class="kv-k">Total R</div><div class="kv-v ${pnlClass(row.r_total)}">${fmtR(row.r_total, true)}</div></div>
  `;

  const dayTrades = (data.trades || []).filter((t) => {
    if (periodType === 'daily') return t.close_time.startsWith(periodKey);
    if (periodType === 'monthly') return t.close_time.startsWith(periodKey);
    return false;
  });

  const listEl = $('#period-dialog-trades');
  if (dayTrades.length) {
    listEl.classList.remove('hidden');
    listEl.innerHTML = dayTrades
      .map(
        (t) => `
        <div class="pt-row" data-pt-trade="${t.position_id}">
          <span>${esc(t.symbol)} ${t.direction} <span class="hint">· ${fmtShortTime(t.close_time)}</span></span>
          <span class="${pnlClass(t.net_profit)} mono">${fmtMoney(t.net_profit, true)} (${fmtR(t.r_multiple, true)})</span>
        </div>`
      )
      .join('');
    listEl.querySelectorAll('[data-pt-trade]').forEach((el) => {
      el.addEventListener('click', () => {
        const id = Number(el.dataset.ptTrade);
        const tr = dayTrades.find((x) => x.position_id === id);
        if (tr) {
          $('#period-dialog').close();
          openTradeDialog(tr);
        }
      });
    });
  } else {
    listEl.classList.add('hidden');
    listEl.innerHTML = '';
  }

  $('#pj-type').value = periodType;
  $('#pj-key').value = periodKey;
  $('#pj-mood').value = row.mood || '';
  $('#pj-plan').checked = row.plan_followed !== false;
  $('#pj-notes').value = row.note || '';
  $('#period-dialog').showModal();
}

// =========================================================================
// EVENT WIRING & BOOTSTRAP
// =========================================================================

function initEvents() {
  // Left Sidebar Tabs
  $$('.side-link').forEach((btn) => {
    btn.addEventListener('click', async () => {
      state.tab = btn.dataset.tab;
      $$('.side-link').forEach((b) => b.classList.toggle('active', b === btn));
      $$('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === `panel-${state.tab}`));
      if (state.tab === 'history') await refreshHistory();
      if (state.tab === 'journal') await refreshJournal();
    });
  });

  // Bot Scope Switcher
  $$('.scope-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      state.bot = btn.dataset.bot;
      $$('.scope-btn').forEach((b) => b.classList.toggle('active', b === btn));
      await refreshAll();
    });
  });

  // Global Display Unit ($ / % / R)
  $$('.unit-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.unit = btn.dataset.unit;
      applyUnitUI();
      rerenderAllViews();
    });
  });

  // Privacy Mode Toggle
  $('#btn-privacy').addEventListener('click', () => {
    state.privacy = !state.privacy;
    applyPrivacyUI();
    rerenderAllViews();
    showToast(state.privacy ? 'Privacy mode ON (cash amounts hidden)' : 'Privacy mode OFF');
  });

  // Light / Dark Theme Toggle
  $('#btn-theme').addEventListener('click', () => {
    state.theme = state.theme === 'dark' ? 'light' : 'dark';
    applyTheme();
    rerenderAllViews();
  });

  // Chart Mode Switcher (Cumulative P&L / Balance / Daily Bars / Drawdown)
  $$('[data-chart-mode]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.chartMode = btn.dataset.chartMode;
      $$('[data-chart-mode]').forEach((b) => b.classList.toggle('active', b === btn));
      if (state.overview) renderPerformanceChart(state.overview.report);
    });
  });

  // Sync Button
  $('#btn-sync').addEventListener('click', async () => {
    showToast('Syncing with local MT5…');
    await apiPost('/api/sync');
    await refreshAll();
    showToast('MT5 synced');
  });

  // Jump to Full History
  $('#btn-view-all-history').addEventListener('click', () => {
    const histBtn = $('.side-link[data-tab="history"]');
    if (histBtn) histBtn.click();
  });

  // Trade Log Filters
  let searchTimer = null;
  $('#filter-search').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(refreshHistory, 180);
  });
  $('#filter-symbol').addEventListener('change', refreshHistory);
  $('#filter-outcome').addEventListener('change', refreshHistory);
  $('#filter-direction').addEventListener('change', refreshHistory);

  // Journal View Switcher
  $$('[data-jview]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.journalView = btn.dataset.jview;
      $$('[data-jview]').forEach((b) => b.classList.toggle('active', b === btn));
      if (state.journalData) renderJournal(state.journalData);
    });
  });

  // Calendar Month Nav
  $('#cal-prev').addEventListener('click', async () => {
    if (!state.calYear || !state.calMonth) return;
    state.calMonth -= 1;
    if (state.calMonth < 1) {
      state.calMonth = 12;
      state.calYear -= 1;
    }
    await refreshJournal();
  });
  $('#cal-next').addEventListener('click', async () => {
    if (!state.calYear || !state.calMonth) return;
    state.calMonth += 1;
    if (state.calMonth > 12) {
      state.calMonth = 1;
      state.calYear += 1;
    }
    await refreshJournal();
  });

  // Bot Control Master Switches
  $('#switch-scalper-master').addEventListener('change', async (e) => {
    const on = e.target.checked;
    await saveControl(
      { scalper_enabled: on },
      `Jarvis Scalper ${on ? 'ENABLED LIVE' : 'PAUSED LIVE'}`
    );
  });
  $('#btn-sc-enable-all').addEventListener('click', async () => {
    const allOn = Object.fromEntries(
      Object.keys(state.control?.scalper_pairs || {}).map((k) => [k, true])
    );
    await saveControl({ scalper_pairs: allOn }, 'All Jarvis Scalper pairs enabled LIVE');
  });
  $('#btn-sc-disable-all').addEventListener('click', async () => {
    const allOff = Object.fromEntries(
      Object.keys(state.control?.scalper_pairs || {}).map((k) => [k, false])
    );
    await saveControl({ scalper_pairs: allOff }, 'All Jarvis Scalper pairs paused LIVE');
  });
  $('#switch-forex-master').addEventListener('change', async (e) => {
    const on = e.target.checked;
    await saveControl({ forex_enabled: on }, `Forex & Gold Bot ${on ? 'ENABLED' : 'PAUSED'}`);
  });
  $('#switch-nasdaq-master').addEventListener('change', async (e) => {
    const on = e.target.checked;
    await saveControl({ nasdaq_enabled: on }, `NASDAQ-100 Bot ${on ? 'ENABLED' : 'PAUSED'}`);
  });
  $('#btn-fx-enable-all').addEventListener('click', async () => {
    const allOn = Object.fromEntries(Object.keys(state.control?.forex_pairs || {}).map((k) => [k, true]));
    await saveControl({ forex_pairs: allOn }, 'All Forex & Gold pairs enabled');
  });
  $('#btn-fx-disable-all').addEventListener('click', async () => {
    const allOff = Object.fromEntries(Object.keys(state.control?.forex_pairs || {}).map((k) => [k, false]));
    await saveControl({ forex_pairs: allOff }, 'All Forex & Gold pairs paused');
  });

  // Close / Partial Close Position Dialog
  $('#close-pos-cancel').addEventListener('click', () => $('#close-pos-dialog').close());
  $('#close-pos-confirm').addEventListener('click', confirmClosePosition);
  $$('[data-close-pct]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.closePercent = Number(btn.dataset.closePct);
      $$('[data-close-pct]').forEach((b) => b.classList.toggle('active', b === btn));
      updateClosePreview(false);
    });
  });
  $('#close-pos-lots').addEventListener('input', () => {
    $$('[data-close-pct]').forEach((b) => b.classList.remove('active'));
    state.closePercent = 0;
    updateClosePreview(true);
  });

  // Trade Journal Form
  $('#tj-cancel').addEventListener('click', () => $('#trade-dialog').close());
  $('#trade-journal-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const pid = $('#tj-position-id').value;
    await apiPut(`/api/journal/trade/${pid}`, {
      grade: $('#tj-grade').value,
      setup_tag: $('#tj-setup').value.trim(),
      emotion_tag: $('#tj-emotion').value,
      session_tag: $('#tj-session').value,
      notes: $('#tj-notes').value.trim(),
      lessons: $('#tj-lessons').value.trim(),
      reviewed: $('#tj-reviewed').checked,
    });
    $('#trade-dialog').close();
    showToast(`Saved journal for #${pid}`);
    await refreshAll();
  });

  // Period Journal Form
  $('#pj-cancel').addEventListener('click', () => $('#period-dialog').close());
  $('#period-journal-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const ptype = $('#pj-type').value;
    const pkey = $('#pj-key').value;
    await apiPut(`/api/journal/period/${ptype}/${pkey}`, {
      mood: $('#pj-mood').value,
      plan_followed: $('#pj-plan').checked,
      notes: $('#pj-notes').value.trim(),
    });
    $('#period-dialog').close();
    showToast(`Saved reflection for ${pkey}`);
    await refreshJournal();
  });

  // Re-render responsive SVG width cleanly on window resize
  let resizeTimer = null;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (state.overview && !state.isChartDragging) {
        renderPerformanceChart(state.overview.report);
      }
    }, 150);
  });
}

applyTheme();
applyUnitUI();
applyPrivacyUI();
initEvents();
refreshAll();
setInterval(refreshAll, 5000);
