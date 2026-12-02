// Jervis Local Trading Control Center, MT5 Report & Trading Journal

const state = {
  bot: 'all',
  tab: 'overview',
  journalView: 'calendar',
  calYear: null,
  calMonth: null,
  overview: null,
  trades: [],
  journalData: null,
  control: null,
  currency: 'USD',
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
  const n = Number(val || 0);
  const abs = Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const sym = state.currency === 'USD' ? '$' : `${state.currency} `;
  if (n < 0) return `-${sym}${abs}`;
  if (showSign && n > 0) return `+${sym}${abs}`;
  return `${sym}${abs}`;
}

function fmtTime(iso) {
  if (!iso) return '—';
  return iso.slice(0, 19).replace('T', ' ');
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

function botBadge(bot) {
  if (bot === 'forex') return '<span class="badge badge-fx">Forex/Gold</span>';
  if (bot === 'nasdaq') return '<span class="badge badge-nq">NASDAQ</span>';
  return '<span class="badge badge-man">Manual</span>';
}

function outcomeBadge(outcome) {
  if (outcome === 'WIN') return '<span class="badge badge-win">WIN</span>';
  if (outcome === 'LOSS') return '<span class="badge badge-loss">LOSS</span>';
  return '<span class="badge badge-be">BREAKEVEN</span>';
}

let toastTimer = null;
function showToast(msg) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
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

// =========================================================================
// Data Fetching & Refresh
// =========================================================================

async function refreshAll() {
  try {
    const ov = await apiGet(`/api/overview?bot=${encodeURIComponent(state.bot)}`);
    state.overview = ov;
    state.control = ov.control;
    state.currency = ov.account.currency || 'USD';
    renderHeader(ov);
    renderOverview(ov);
    renderMT5Report(ov);
    renderControlCenter(ov);

    // Update export links with active bot filter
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

  // Populate symbol filter options preserving selection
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

  $('#history-count-label').textContent = `${data.count} closed trade${data.count === 1 ? '' : 's'} shown`;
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
// Header & Overview Rendering
// =========================================================================

function renderHeader(ov) {
  const a = ov.account;
  const badge = $('#conn-badge');
  const text = $('#conn-text');
  if (a.connected) {
    badge.className = 'conn-badge live';
    text.textContent = 'MT5 Live';
    $('#account-meta').textContent = `${a.server} • #${a.login} • ${a.is_demo ? 'DEMO' : 'LIVE'} • ${a.currency}`;
  } else {
    badge.className = 'conn-badge offline';
    text.textContent = 'MT5 Cached';
    $('#account-meta').textContent = a.login
      ? `${a.server} • #${a.login} (Cached — open MT5 for live updates)`
      : 'Waiting for MT5 terminal (open MetaTrader 5)';
  }
}

function renderOverview(ov) {
  const a = ov.account;
  const s = ov.report.summary;
  const openPos = ov.open_positions || [];
  const openFloat = openPos.reduce((acc, p) => acc + Number(p.net_profit || 0), 0);

  const kpis = [
    {
      label: 'Account Balance',
      val: fmtMoney(a.balance),
      cls: '',
      sub: `Equity: ${fmtMoney(a.equity)}`,
    },
    {
      label: 'Floating P&L',
      val: fmtMoney(openFloat, true),
      cls: pnlClass(openFloat),
      sub: `${openPos.length} open position${openPos.length === 1 ? '' : 's'}`,
    },
    {
      label: 'Realized Net P&L',
      val: fmtMoney(s.total_net_profit, true),
      cls: pnlClass(s.total_net_profit),
      sub: `${s.return_pct >= 0 ? '+' : ''}${s.return_pct}% • Fees: ${fmtMoney(s.total_costs)}`,
    },
    {
      label: 'Win Rate',
      val: `${s.win_rate.toFixed(1)}%`,
      cls: s.win_rate >= 50 ? 'pos' : s.total_trades ? 'neg' : '',
      sub: `${s.wins}W / ${s.losses}L / ${s.breakevens}BE (${s.total_trades})`,
    },
    {
      label: 'Profit Factor',
      val: s.profit_factor >= 99 ? '∞' : s.profit_factor.toFixed(2),
      cls: s.profit_factor >= 1.5 ? 'pos' : s.profit_factor > 0 && s.profit_factor < 1 ? 'neg' : '',
      sub: `Payoff: ${fmtMoney(s.expected_payoff, true)} / trade`,
    },
    {
      label: 'Max Drawdown',
      val: `${s.max_drawdown_pct.toFixed(2)}%`,
      cls: s.max_drawdown_pct > 5 ? 'neg' : '',
      sub: `${fmtMoney(-s.max_drawdown_cash)} • RF ${s.recovery_factor >= 99 ? '∞' : s.recovery_factor.toFixed(2)}`,
    },
  ];

  $('#overview-kpis').innerHTML = kpis
    .map(
      (k) => `
      <div class="kpi-card">
        <div class="kpi-label">${esc(k.label)}</div>
        <div class="kpi-value ${k.cls}">${esc(k.val)}</div>
        <div class="kpi-sub">${esc(k.sub)}</div>
      </div>`
    )
    .join('');

  // Open Positions Table
  $('#open-pos-badge').textContent = `${openPos.length} Open`;
  const openBody = $('#open-positions-body');
  if (!openPos.length) {
    openBody.innerHTML = `<tr><td colspan="13" class="empty-cell">No open positions for this filter.</td></tr>`;
  } else {
    openBody.innerHTML = openPos
      .map((p) => {
        const d = p.digits || 5;
        let pct = 50;
        let fillColor = 'var(--accent)';
        if (p.sl > 0 && p.tp > 0 && p.tp !== p.sl) {
          pct = ((p.current_price - p.sl) / (p.tp - p.sl)) * 100;
          pct = Math.max(2, Math.min(98, pct));
          fillColor = p.net_profit >= 0 ? 'var(--green)' : 'var(--red)';
        }
        return `
        <tr>
          <td class="num">#${p.ticket}</td>
          <td>${botBadge(p.bot)}</td>
          <td><strong>${esc(p.symbol)}</strong></td>
          <td><span class="badge ${p.direction === 'BUY' ? 'badge-buy' : 'badge-sell'}">${p.direction}</span></td>
          <td class="num">${p.volume.toFixed(2)}</td>
          <td class="num">${p.open_price.toFixed(d)}</td>
          <td class="num">${p.current_price.toFixed(d)}</td>
          <td class="num">${p.sl > 0 ? p.sl.toFixed(d) : '—'}</td>
          <td class="num">${p.tp > 0 ? p.tp.toFixed(d) : '—'}</td>
          <td>
            <div class="sltp-bar" title="Position between SL (0%) and TP (100%)">
              <div class="sltp-fill" style="width:${pct.toFixed(0)}%;background:${fillColor}"></div>
            </div>
          </td>
          <td class="num">${fmtDuration(p.duration_minutes)}</td>
          <td class="num ${pnlClass(p.net_profit)}"><strong>${fmtMoney(p.net_profit, true)}</strong></td>
          <td class="muted">${esc(p.comment || '—')}</td>
        </tr>`;
      })
      .join('');
  }

  // Equity & Drawdown SVG chart
  renderEquityChart(ov.report.equity_curve || []);

  // Bot Breakdown Cards
  const bb = ov.report.bot_breakdown || {};
  const botMeta = [
    { key: 'forex', name: 'Forex & Gold Bot', magic: '26092902', cls: 'badge-fx' },
    { key: 'nasdaq', name: 'NASDAQ-100 Bot', magic: '26092903', cls: 'badge-nq' },
    { key: 'manual', name: 'Manual / Other', magic: '0', cls: 'badge-man' },
  ];
  $('#bot-breakdown-box').innerHTML = botMeta
    .map((m) => {
      const b = bb[m.key] || { trades: 0, wins: 0, losses: 0, breakevens: 0, win_rate: 0, net_profit: 0 };
      return `
      <div class="bot-mini-card">
        <div class="bot-mini-top">
          <strong>${m.name}</strong>
          <span class="badge ${m.cls}">Magic ${m.magic}</span>
        </div>
        <div class="bot-mini-row"><span>Net P&amp;L</span><strong class="${pnlClass(b.net_profit)}">${fmtMoney(b.net_profit, true)}</strong></div>
        <div class="bot-mini-row"><span>Win Rate</span><strong>${b.win_rate}% (${b.wins}W / ${b.losses}L / ${b.breakevens}BE)</strong></div>
        <div class="bot-mini-row"><span>Total Trades</span><strong>${b.trades}</strong></div>
      </div>`;
    })
    .join('');

  // Recent Closed Trades
  const recent = ov.recent_trades || [];
  const recBody = $('#recent-trades-body');
  if (!recent.length) {
    recBody.innerHTML = `<tr><td colspan="11" class="empty-cell">No closed trades recorded yet.</td></tr>`;
  } else {
    recBody.innerHTML = recent
      .map(
        (t) => `
      <tr class="clickable" data-open-trade="${t.position_id}">
        <td class="num">#${t.position_id}</td>
        <td>${botBadge(t.bot)}</td>
        <td><strong>${esc(t.symbol)}</strong></td>
        <td><span class="badge ${t.direction === 'BUY' ? 'badge-buy' : 'badge-sell'}">${t.direction}</span></td>
        <td class="num">${t.volume.toFixed(2)}</td>
        <td class="num">${fmtTime(t.close_time)}</td>
        <td class="num">${fmtDuration(t.duration_minutes)}</td>
        <td class="num ${pnlClass(t.net_profit)}"><strong>${fmtMoney(t.net_profit, true)}</strong></td>
        <td class="num">${t.r_multiple != null ? `${t.r_multiple >= 0 ? '+' : ''}${t.r_multiple.toFixed(2)}R` : '—'}</td>
        <td>${outcomeBadge(t.outcome)}</td>
        <td>${t.grade ? `<span class="badge badge-fx">${esc(t.grade)}</span>` : t.reviewed ? '<span class="badge badge-win">✓</span>' : '<span class="muted">Add note</span>'}</td>
      </tr>`
      )
      .join('');
    bindTradeRowClicks(recBody, recent);
  }
}

// =========================================================================
// SVG Charts (Zero CDN Dependencies)
// =========================================================================

function renderEquityChart(points) {
  const box = $('#equity-chart-box');
  if (!points || points.length < 2) {
    box.innerHTML = `<div class="empty-cell">Not enough closed trades yet to plot an equity curve.</div>`;
    return;
  }
  const W = 760;
  const H = 250;
  const padL = 68;
  const padR = 16;
  const padT = 16;
  const padB = 28;
  const eqH = 155;
  const ddTop = padT + eqH + 14;
  const ddH = 40;

  const bals = points.map((p) => p.balance);
  const minB = Math.min(...bals);
  const maxB = Math.max(...bals);
  const spanB = Math.max(maxB - minB, 100);
  const dds = points.map((p) => p.drawdown_pct);
  const minDD = Math.min(...dds, -0.5);

  const xAt = (i) => padL + (i / (points.length - 1)) * (W - padL - padR);
  const yEq = (v) => padT + eqH - ((v - minB) / spanB) * eqH;
  const yDd = (v) => ddTop + (v / minDD) * ddH;

  const eqLine = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${xAt(i).toFixed(1)},${yEq(p.balance).toFixed(1)}`).join(' ');
  const eqArea = `${eqLine} L${xAt(points.length - 1).toFixed(1)},${(padT + eqH).toFixed(1)} L${xAt(0).toFixed(1)},${(padT + eqH).toFixed(1)} Z`;
  const ddArea =
    `M${xAt(0).toFixed(1)},${ddTop} ` +
    points.map((p, i) => `L${xAt(i).toFixed(1)},${yDd(p.drawdown_pct).toFixed(1)}`).join(' ') +
    ` L${xAt(points.length - 1).toFixed(1)},${ddTop} Z`;

  const gridYs = [0, 0.5, 1].map((f) => {
    const val = minB + f * spanB;
    const y = yEq(val);
    return `
      <line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#233049" stroke-dasharray="3 3" />
      <text x="${padL - 8}" y="${y + 4}" fill="#8ea1bd" font-size="10.5" text-anchor="end" font-family="monospace">${fmtMoney(val)}</text>`;
  });

  const dots = points
    .map((p, i) => {
      const col = p.trade_pnl > 0 ? '#10b981' : p.trade_pnl < 0 ? '#ef4444' : '#94a3b8';
      return `<circle cx="${xAt(i).toFixed(1)}" cy="${yEq(p.balance).toFixed(1)}" r="3.5" fill="${col}">
        <title>${esc(p.label)} ${esc(p.symbol)} | Trade: ${fmtMoney(p.trade_pnl, true)} | Balance: ${fmtMoney(p.balance)} | DD: ${p.drawdown_pct}%</title>
      </circle>`;
    })
    .join('');

  box.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="Equity and drawdown curve">
      <defs>
        <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#10b981" stop-opacity="0.32" />
          <stop offset="100%" stop-color="#10b981" stop-opacity="0.01" />
        </linearGradient>
      </defs>
      ${gridYs.join('')}
      <path d="${eqArea}" fill="url(#eqGrad)" />
      <path d="${eqLine}" fill="none" stroke="#10b981" stroke-width="2.2" />
      ${dots}
      <line x1="${padL}" y1="${ddTop}" x2="${W - padR}" y2="${ddTop}" stroke="#324464" />
      <path d="${ddArea}" fill="rgba(239,68,68,0.35)" stroke="#ef4444" stroke-width="1.2" />
      <text x="${padL - 8}" y="${ddTop + 12}" fill="#fca5a5" font-size="10" text-anchor="end" font-family="monospace">DD</text>
      <text x="${padL - 8}" y="${ddTop + ddH}" fill="#fca5a5" font-size="10" text-anchor="end" font-family="monospace">${minDD.toFixed(1)}%</text>
    </svg>`;
}

function renderBarChart(container, items, labelKey, valueKey, emptyText) {
  if (!items || !items.length) {
    container.innerHTML = `<div class="empty-cell">${esc(emptyText)}</div>`;
    return;
  }
  const W = 680;
  const H = 200;
  const padL = 56;
  const padR = 12;
  const padT = 16;
  const padB = 28;
  const vals = items.map((x) => Number(x[valueKey] || 0));
  const maxAbs = Math.max(...vals.map((v) => Math.abs(v)), 10);
  const zeroY = padT + (H - padT - padB) / 2;
  const halfH = (H - padT - padB) / 2;
  const step = (W - padL - padR) / items.length;
  const barW = Math.max(8, Math.min(34, step * 0.62));

  const bars = items
    .map((item, idx) => {
      const v = Number(item[valueKey] || 0);
      const bh = (Math.abs(v) / maxAbs) * (halfH - 4);
      const x = padL + idx * step + (step - barW) / 2;
      const y = v >= 0 ? zeroY - bh : zeroY;
      const col = v >= 0 ? '#10b981' : '#ef4444';
      return `
        <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(2, bh).toFixed(1)}" rx="3" fill="${col}">
          <title>${esc(item[labelKey])}: ${fmtMoney(v, true)} (${item.trades} trades, ${item.wins} wins)</title>
        </rect>
        <text x="${(x + barW / 2).toFixed(1)}" y="${H - 8}" fill="#8ea1bd" font-size="10" text-anchor="middle" font-family="monospace">${esc(item[labelKey])}</text>`;
    })
    .join('');

  container.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img">
      <line x1="${padL}" y1="${zeroY}" x2="${W - padR}" y2="${zeroY}" stroke="#324464" />
      <text x="${padL - 6}" y="${padT + 8}" fill="#8ea1bd" font-size="10" text-anchor="end" font-family="monospace">+${Math.round(maxAbs)}</text>
      <text x="${padL - 6}" y="${zeroY + 4}" fill="#8ea1bd" font-size="10" text-anchor="end" font-family="monospace">0</text>
      <text x="${padL - 6}" y="${H - padB}" fill="#8ea1bd" font-size="10" text-anchor="end" font-family="monospace">-${Math.round(maxAbs)}</text>
      ${bars}
    </svg>`;
}

// =========================================================================
// MT5 Report Tab
// =========================================================================

function renderMT5Report(ov) {
  const s = ov.report.summary;
  const rows = [
    ['Total Net Profit', fmtMoney(s.total_net_profit, true), pnlClass(s.total_net_profit)],
    ['Gross Profit (Winning Trades)', fmtMoney(s.gross_profit, true), 'pos'],
    ['Gross Loss (Losing Trades)', fmtMoney(s.gross_loss), 'neg'],
    ['Commissions & Swaps', fmtMoney(s.total_costs), s.total_costs < 0 ? 'neg' : ''],
    ['Profit Factor', s.profit_factor >= 99 ? '∞' : s.profit_factor.toFixed(2), s.profit_factor >= 1.5 ? 'pos' : ''],
    ['Expected Payoff', fmtMoney(s.expected_payoff, true), pnlClass(s.expected_payoff)],
    ['Recovery Factor', s.recovery_factor >= 99 ? '∞' : s.recovery_factor.toFixed(2), s.recovery_factor >= 2 ? 'pos' : ''],
    ['Sharpe Ratio', s.sharpe_ratio.toFixed(2), s.sharpe_ratio >= 1 ? 'pos' : ''],
    ['LR Correlation', s.lr_correlation.toFixed(3), s.lr_correlation >= 0.7 ? 'pos' : ''],
    ['Z-Score (Confidence)', `${s.z_score.toFixed(2)} (${s.z_confidence.toFixed(1)}%)`, ''],
    ['Balance Drawdown Max', `${fmtMoney(-s.max_drawdown_cash)} (${s.max_drawdown_pct.toFixed(2)}%)`, s.max_drawdown_pct > 4 ? 'neg' : ''],
    ['Total Trades (W / L / BE)', `${s.total_trades} (${s.wins} / ${s.losses} / ${s.breakevens})`, ''],
    ['Win / Breakeven Rate', `${s.win_rate.toFixed(1)}% / ${s.breakeven_rate.toFixed(1)}%`, s.win_rate >= 50 ? 'pos' : ''],
    ['Average Win / Loss', `${fmtMoney(s.avg_win, true)} / ${fmtMoney(s.avg_loss)}`, ''],
    ['Payoff Ratio (Avg W / Avg L)', s.payoff_ratio.toFixed(2), s.payoff_ratio >= 1 ? 'pos' : ''],
    ['Largest Win / Loss', `${fmtMoney(s.largest_win, true)} / ${fmtMoney(s.largest_loss)}`, ''],
    ['Max Consecutive Wins', `${s.max_consec_wins} (${fmtMoney(s.max_consec_wins_cash, true)})`, 'pos'],
    ['Max Consecutive Losses', `${s.max_consec_losses} (${fmtMoney(s.max_consec_losses_cash)})`, s.max_consec_losses ? 'neg' : ''],
    ['Long Trades (Win % / Net)', `${s.long_trades} (${s.long_win_rate}% / ${fmtMoney(s.long_net_profit, true)})`, pnlClass(s.long_net_profit)],
    ['Short Trades (Win % / Net)', `${s.short_trades} (${s.short_win_rate}% / ${fmtMoney(s.short_net_profit, true)})`, pnlClass(s.short_net_profit)],
    ['Average Hold Time', fmtDuration(s.avg_duration_minutes), ''],
    ['Realized R (Avg / Total)', `${s.avg_r >= 0 ? '+' : ''}${s.avg_r.toFixed(2)}R / ${s.total_r >= 0 ? '+' : ''}${s.total_r.toFixed(2)}R`, pnlClass(s.total_r)],
  ];

  $('#mt5-report-grid').innerHTML = rows
    .map(
      ([label, val, cls]) => `
      <div class="report-cell">
        <span>${esc(label)}</span>
        <strong class="${cls}">${esc(val)}</strong>
      </div>`
    )
    .join('');

  // Outcome Donut
  const total = Math.max(s.total_trades, 1);
  const C = 2 * Math.PI * 52;
  const wLen = (s.wins / total) * C;
  const lLen = (s.losses / total) * C;
  const bLen = (s.breakevens / total) * C;
  $('#outcome-donut-box').innerHTML = `
    <svg viewBox="0 0 140 140" width="150" height="150" role="img" aria-label="Outcome distribution">
      <circle cx="70" cy="70" r="52" fill="none" stroke="#1b263b" stroke-width="18" />
      <circle cx="70" cy="70" r="52" fill="none" stroke="#10b981" stroke-width="18"
        stroke-dasharray="${wLen} ${C}" transform="rotate(-90 70 70)" />
      <circle cx="70" cy="70" r="52" fill="none" stroke="#ef4444" stroke-width="18"
        stroke-dasharray="${lLen} ${C}" stroke-dashoffset="${-wLen}" transform="rotate(-90 70 70)" />
      <circle cx="70" cy="70" r="52" fill="none" stroke="#f59e0b" stroke-width="18"
        stroke-dasharray="${bLen} ${C}" stroke-dashoffset="${-(wLen + lLen)}" transform="rotate(-90 70 70)" />
      <text x="70" y="67" fill="#e8eef8" font-size="18" font-weight="700" text-anchor="middle" font-family="monospace">${s.win_rate.toFixed(0)}%</text>
      <text x="70" y="83" fill="#8ea1bd" font-size="10.5" text-anchor="middle">WIN RATE</text>
    </svg>
    <div class="donut-legend">
      <div class="donut-stat"><span class="pos">● Wins</span><strong>${s.wins} (${s.win_rate.toFixed(1)}%)</strong></div>
      <div class="donut-stat"><span class="neg">● Losses</span><strong>${s.losses} (${s.loss_rate.toFixed(1)}%)</strong></div>
      <div class="donut-stat"><span class="be">● Breakeven</span><strong>${s.breakevens} (${s.breakeven_rate.toFixed(1)}%)</strong></div>
      <div class="donut-stat"><span class="muted">Total Closed</span><strong>${s.total_trades}</strong></div>
    </div>`;

  renderBarChart($('#weekday-chart-box'), ov.report.weekday_stats, 'label', 'net_profit', 'No weekday data yet.');
  renderBarChart($('#hourly-chart-box'), ov.report.hourly_stats, 'label', 'net_profit', 'No hourly data yet.');

  const symBody = $('#symbol-stats-body');
  const syms = ov.report.symbol_stats || [];
  if (!syms.length) {
    symBody.innerHTML = `<tr><td colspan="10" class="empty-cell">No closed symbol history yet.</td></tr>`;
  } else {
    symBody.innerHTML = syms
      .map(
        (r) => `
      <tr>
        <td><strong>${esc(r.symbol)}</strong></td>
        <td class="num">${r.trades}</td>
        <td class="num pos">${r.wins}</td>
        <td class="num neg">${r.losses}</td>
        <td class="num be">${r.breakevens}</td>
        <td class="num">${r.win_rate.toFixed(1)}%</td>
        <td class="num">${r.profit_factor >= 99 ? '∞' : r.profit_factor.toFixed(2)}</td>
        <td class="num ${pnlClass(r.avg_profit)}">${fmtMoney(r.avg_profit, true)}</td>
        <td class="num neg">${fmtMoney(r.costs)}</td>
        <td class="num ${pnlClass(r.net_profit)}"><strong>${fmtMoney(r.net_profit, true)}</strong></td>
      </tr>`
      )
      .join('');
  }
}

// =========================================================================
// Trade History Tab
// =========================================================================

function renderHistoryTable(trades) {
  const body = $('#history-body');
  if (!trades.length) {
    body.innerHTML = `<tr><td colspan="19" class="empty-cell">No trades match the current filters.</td></tr>`;
    return;
  }
  body.innerHTML = trades
    .map((t) => {
      const d = t.digits || 5;
      const fees = t.commission + t.swap + t.fee;
      return `
      <tr class="clickable" data-open-trade="${t.position_id}">
        <td class="num">#${t.position_id}</td>
        <td>${botBadge(t.bot)}</td>
        <td><strong>${esc(t.symbol)}</strong></td>
        <td><span class="badge ${t.direction === 'BUY' ? 'badge-buy' : 'badge-sell'}">${t.direction}</span></td>
        <td class="num">${t.volume.toFixed(2)}</td>
        <td class="num">${fmtTime(t.open_time)}</td>
        <td class="num">${fmtTime(t.close_time)}</td>
        <td class="num">${fmtDuration(t.duration_minutes)}</td>
        <td class="num">${t.entry_price.toFixed(d)}</td>
        <td class="num">${t.exit_price.toFixed(d)}</td>
        <td class="num">${t.sl > 0 ? t.sl.toFixed(d) : '—'}</td>
        <td class="num">${t.tp > 0 ? t.tp.toFixed(d) : '—'}</td>
        <td class="num ${pnlClass(t.gross_profit)}">${fmtMoney(t.gross_profit, true)}</td>
        <td class="num neg">${fmtMoney(fees)}</td>
        <td class="num ${pnlClass(t.net_profit)}"><strong>${fmtMoney(t.net_profit, true)}</strong></td>
        <td class="num">${t.r_multiple != null ? `${t.r_multiple >= 0 ? '+' : ''}${t.r_multiple.toFixed(2)}R` : '—'}</td>
        <td>${outcomeBadge(t.outcome)}</td>
        <td class="muted">${esc(t.setup_tag || t.comment || '—')}</td>
        <td>${t.grade ? `<span class="badge badge-fx">${esc(t.grade)}</span>` : t.notes ? '📝' : '<span class="muted">+ Journal</span>'}</td>
      </tr>`;
    })
    .join('');
  bindTradeRowClicks(body, trades);
}

function bindTradeRowClicks(container, list) {
  const byId = new Map(list.map((t) => [t.position_id, t]));
  container.querySelectorAll('[data-open-trade]').forEach((row) => {
    row.addEventListener('click', () => {
      const id = Number(row.getAttribute('data-open-trade'));
      const trade = byId.get(id);
      if (trade) openTradeDialog(trade);
    });
  });
}

// =========================================================================
// Trading Journal Tab (Calendar + Daily / Weekly / Monthly Ledgers)
// =========================================================================

function renderJournal(data) {
  const j = data.journal;
  const cal = j.calendar;
  $('#cal-month-title').textContent = cal.month_label;

  const isCal = state.journalView === 'calendar';
  $('#journal-calendar-card').classList.toggle('hidden', !isCal);
  $('#cal-nav').classList.toggle('hidden', !isCal);
  $('#journal-ledger-card').classList.toggle('hidden', isCal);

  if (isCal) {
    const ms = cal.summary;
    $('#cal-month-stats').innerHTML = `
      <span class="${pnlClass(ms.net_profit)}"><strong>${fmtMoney(ms.net_profit, true)}</strong></span>
      <span class="muted">${ms.trades} trades (${ms.wins}W / ${ms.losses}L / ${ms.breakevens}BE)</span>`;

    $('#calendar-body').innerHTML = cal.weeks
      .map((wk) => {
        const dayCells = wk.days
          .map((d) => {
            const cls = [
              'cal-day',
              d.in_month ? '' : 'out-month',
              d.trades > 0 ? (d.net_profit > 5 ? 'day-win' : d.net_profit < -5 ? 'day-loss' : 'day-be') : '',
            ].join(' ');
            return `
            <button type="button" class="${cls}" data-period-type="daily" data-period-key="${d.date}">
              <div class="cal-day-top">
                <span>${d.day}</span>
                <span>${d.has_note ? '📝' : ''}</span>
              </div>
              <div class="cal-day-pnl ${d.trades ? pnlClass(d.net_profit) : 'muted'}">
                ${d.trades ? fmtMoney(d.net_profit, true) : ''}
              </div>
              <div class="cal-day-meta">
                ${d.trades ? `${d.trades}t • ${d.wins}W/${d.losses}L${d.breakevens ? `/${d.breakevens}BE` : ''}` : ''}
              </div>
            </button>`;
          })
          .join('');

        const ws = wk.summary;
        return `
        <div class="cal-week-row">
          ${dayCells}
          <button type="button" class="cal-week-summary" data-period-type="weekly" data-period-key="${wk.week_key}">
            <div class="muted">${wk.week_key}</div>
            <div class="cal-day-pnl ${ws.trades ? pnlClass(ws.net_profit) : 'muted'}">${ws.trades ? fmtMoney(ws.net_profit, true) : '—'}</div>
            <div class="cal-day-meta">${ws.trades ? `${ws.trades}t (${ws.win_rate}%)` : '0 trades'}</div>
          </button>
        </div>`;
      })
      .join('');

    $('#calendar-body')
      .querySelectorAll('[data-period-key]')
      .forEach((btn) => {
        btn.addEventListener('click', () => {
          openPeriodDialog(btn.getAttribute('data-period-type'), btn.getAttribute('data-period-key'));
        });
      });
  } else {
    const viewMap = {
      daily: { title: 'Daily Journal Log', rows: j.daily },
      weekly: { title: 'Weekly Journal Log', rows: j.weekly },
      monthly: { title: 'Monthly Journal Log', rows: j.monthly },
    };
    const cfg = viewMap[state.journalView];
    $('#ledger-title').textContent = cfg.title;
    const body = $('#ledger-body');
    if (!cfg.rows.length) {
      body.innerHTML = `<tr><td colspan="12" class="empty-cell">No closed trades recorded for this period view yet.</td></tr>`;
    } else {
      body.innerHTML = cfg.rows
        .map(
          (r) => `
        <tr>
          <td><strong>${esc(r.label)}</strong></td>
          <td class="num">${r.trades}</td>
          <td class="num pos">${r.wins}</td>
          <td class="num neg">${r.losses}</td>
          <td class="num be">${r.breakevens}</td>
          <td class="num">${r.win_rate.toFixed(1)}%</td>
          <td class="num ${pnlClass(r.gross_profit)}">${fmtMoney(r.gross_profit, true)}</td>
          <td class="num neg">${fmtMoney(r.costs)}</td>
          <td class="num ${pnlClass(r.net_profit)}"><strong>${fmtMoney(r.net_profit, true)}</strong></td>
          <td>${esc(r.mood || '—')} ${r.plan_followed ? '<span class="badge badge-win">Plan ✓</span>' : '<span class="badge badge-loss">Deviated</span>'}</td>
          <td class="muted">${esc(r.note ? (r.note.length > 42 ? `${r.note.slice(0, 42)}…` : r.note) : '—')}</td>
          <td><button type="button" class="btn btn-secondary btn-sm" data-open-period="${esc(r.period_key)}">Journal</button></td>
        </tr>`
        )
        .join('');

      body.querySelectorAll('[data-open-period]').forEach((btn) => {
        btn.addEventListener('click', () => {
          openPeriodDialog(state.journalView, btn.getAttribute('data-open-period'));
        });
      });
    }
  }
}

// =========================================================================
// Bot Control Center Tab
// =========================================================================

function renderControlCenter(ov) {
  const c = ov.control;
  const symMap = new Map((ov.report.symbol_stats || []).map((s) => [s.symbol, s]));

  const fxMaster = $('#switch-forex-master');
  fxMaster.checked = Boolean(c.forex_enabled);
  $('#fx-master-label').textContent = c.forex_enabled ? 'ENABLED' : 'PAUSED';
  $('#fx-master-label').classList.toggle('off', !c.forex_enabled);

  const nqMaster = $('#switch-nasdaq-master');
  nqMaster.checked = Boolean(c.nasdaq_enabled);
  $('#nq-master-label').textContent = c.nasdaq_enabled ? 'ENABLED' : 'PAUSED';
  $('#nq-master-label').classList.toggle('off', !c.nasdaq_enabled);

  const fxEntries = Object.entries(c.forex_pairs || {});
  const fxActive = fxEntries.filter(([, on]) => on).length;
  $('#fx-active-count').textContent = `${fxActive} / ${fxEntries.length} pairs active`;

  $('#forex-pair-switches').innerHTML = fxEntries
    .map(([pair, enabled]) => {
      const st = symMap.get(pair);
      const statStr = st
        ? `${st.trades}t • ${st.win_rate}% • <span class="${pnlClass(st.net_profit)}">${fmtMoney(st.net_profit, true)}</span>`
        : 'No trades yet';
      return `
      <div class="pair-tile ${enabled && c.forex_enabled ? '' : 'disabled'}">
        <div>
          <div class="pair-name">${esc(pair)}</div>
          <div class="pair-meta">${statStr}</div>
        </div>
        <input type="checkbox" class="toggle-input" role="switch" aria-label="Toggle ${esc(pair)}"
          data-fx-pair="${esc(pair)}" ${enabled ? 'checked' : ''} />
      </div>`;
    })
    .join('');

  $('#forex-pair-switches')
    .querySelectorAll('[data-fx-pair]')
    .forEach((el) => {
      el.addEventListener('change', async () => {
        const pair = el.getAttribute('data-fx-pair');
        await saveControl({ forex_pairs: { [pair]: el.checked } }, `${pair} ${el.checked ? 'ENABLED' : 'PAUSED'}`);
      });
    });

  const nqPairs = Object.entries(c.nasdaq_pairs || {});
  $('#nasdaq-pair-switches').innerHTML = nqPairs
    .map(([pair, enabled]) => {
      const st = symMap.get(pair);
      const statStr = st
        ? `${st.trades}t • ${st.win_rate}% • <span class="${pnlClass(st.net_profit)}">${fmtMoney(st.net_profit, true)}</span>`
        : 'No trades yet';
      return `
      <div class="pair-tile ${enabled && c.nasdaq_enabled ? '' : 'disabled'}">
        <div>
          <div class="pair-name">${esc(pair)} <span class="muted">(USTEC/US100)</span></div>
          <div class="pair-meta">${statStr}</div>
        </div>
        <input type="checkbox" class="toggle-input" role="switch" aria-label="Toggle ${esc(pair)}"
          data-nq-pair="${esc(pair)}" ${enabled ? 'checked' : ''} />
      </div>`;
    })
    .join('');

  $('#nasdaq-pair-switches')
    .querySelectorAll('[data-nq-pair]')
    .forEach((el) => {
      el.addEventListener('change', async () => {
        const pair = el.getAttribute('data-nq-pair');
        await saveControl({ nasdaq_pairs: { [pair]: el.checked } }, `${pair} ${el.checked ? 'ENABLED' : 'PAUSED'}`);
      });
    });

  const engineLabels = {
    premarket: ['Engine 0 — Pre-Market', '08:30–09:20 ET Futures Pullback'],
    orb: ['Engine A — 10m ORB + VWAP', '09:40–12:00 ET Cash Breakout'],
    vwap_pullback: ['Engine B — VWAP Pullback', '09:45–15:00 ET Trend Continuation'],
  };
  $('#nasdaq-engine-switches').innerHTML = Object.entries(c.nasdaq_engines || {})
    .map(([key, enabled]) => {
      const [title, desc] = engineLabels[key] || [key, ''];
      return `
      <div class="pair-tile ${enabled && c.nasdaq_enabled ? '' : 'disabled'}">
        <div>
          <div class="pair-name">${esc(title)}</div>
          <div class="pair-meta">${esc(desc)}</div>
        </div>
        <input type="checkbox" class="toggle-input" role="switch" aria-label="Toggle ${esc(title)}"
          data-nq-engine="${esc(key)}" ${enabled ? 'checked' : ''} />
      </div>`;
    })
    .join('');

  $('#nasdaq-engine-switches')
    .querySelectorAll('[data-nq-engine]')
    .forEach((el) => {
      el.addEventListener('change', async () => {
        const eng = el.getAttribute('data-nq-engine');
        await saveControl({ nasdaq_engines: { [eng]: el.checked } }, `NASDAQ ${eng} ${el.checked ? 'ON' : 'OFF'}`);
      });
    });
}

async function saveControl(payload, toastMsg) {
  try {
    const res = await apiPut('/api/control', payload);
    state.control = res.control;
    if (state.overview) {
      state.overview.control = res.control;
      renderControlCenter(state.overview);
    }
    showToast(`${toastMsg} (saved)`);
  } catch (err) {
    showToast(`Save failed: ${err.message}`);
  }
}

// =========================================================================
// Native Modal Dialogs (Trade Journal & Period Reflection)
// =========================================================================

function openTradeDialog(t) {
  const dlg = $('#trade-dialog');
  const d = t.digits || 5;
  $('#trade-dialog-title').textContent = `${t.symbol} ${t.direction} — #${t.position_id}`;
  $('#trade-dialog-sub').textContent = `${fmtTime(t.open_time)} → ${fmtTime(t.close_time)} (${fmtDuration(t.duration_minutes)})`;

  const fees = t.commission + t.swap + t.fee;
  $('#trade-dialog-metrics').innerHTML = [
    ['Outcome', t.outcome, pnlClass(t.net_profit)],
    ['Net P&L', fmtMoney(t.net_profit, true), pnlClass(t.net_profit)],
    ['Gross / Fees', `${fmtMoney(t.gross_profit, true)} / ${fmtMoney(fees)}`, ''],
    ['Lots / R', `${t.volume.toFixed(2)} / ${t.r_multiple != null ? `${t.r_multiple.toFixed(2)}R` : '—'}`, ''],
    ['Entry → Exit', `${t.entry_price.toFixed(d)} → ${t.exit_price.toFixed(d)}`, ''],
    ['S/L / T/P', `${t.sl ? t.sl.toFixed(d) : '—'} / ${t.tp ? t.tp.toFixed(d) : '—'}`, ''],
  ]
    .map(([k, v, cls]) => `<div class="meta-chip"><span>${esc(k)}</span><strong class="${cls}">${esc(v)}</strong></div>`)
    .join('');

  $('#tj-position-id').value = String(t.position_id);
  $('#tj-grade').value = t.grade || '';
  $('#tj-setup').value = t.setup_tag || t.comment || '';
  $('#tj-emotion').value = t.emotion_tag || '';
  $('#tj-session').value = t.session_tag || '';
  $('#tj-notes').value = t.notes || '';
  $('#tj-lessons').value = t.lessons || '';
  $('#tj-reviewed').checked = Boolean(t.reviewed);

  dlg.showModal();
}

function openPeriodDialog(periodType, periodKey) {
  const dlg = $('#period-dialog');
  const j = state.journalData?.journal;
  const rows = j ? j[periodType] || [] : [];
  const row = rows.find((r) => r.period_key === periodKey) || {
    period_key: periodKey,
    trades: 0,
    wins: 0,
    losses: 0,
    breakevens: 0,
    win_rate: 0,
    net_profit: 0,
    costs: 0,
    mood: '',
    plan_followed: true,
    note: '',
  };

  $('#period-dialog-title').textContent = `${periodType.toUpperCase()} Journal — ${periodKey}`;
  $('#period-dialog-sub').textContent = `${row.trades} trade${row.trades === 1 ? '' : 's'} closed in this ${periodType} period`;

  $('#period-dialog-stats').innerHTML = [
    ['Net P&L', fmtMoney(row.net_profit, true), pnlClass(row.net_profit)],
    ['W / L / BE', `${row.wins}W / ${row.losses}L / ${row.breakevens}BE`, ''],
    ['Win Rate', `${Number(row.win_rate || 0).toFixed(1)}%`, row.win_rate >= 50 ? 'pos' : ''],
    ['Comm / Swap', fmtMoney(row.costs), 'neg'],
  ]
    .map(([k, v, cls]) => `<div class="meta-chip"><span>${esc(k)}</span><strong class="${cls}">${esc(v)}</strong></div>`)
    .join('');

  // List matching trades for quick drill-down
  const allTrades = state.journalData?.trades || [];
  const matching = allTrades.filter((t) => {
    const dt = new Date(t.close_time);
    if (Number.isNaN(dt.getTime())) return false;
    if (periodType === 'daily') return t.close_time.startsWith(periodKey);
    if (periodType === 'monthly') return t.close_time.startsWith(periodKey);
    return true;
  }).slice(0, 20);

  const listEl = $('#period-dialog-trades');
  if (periodType === 'daily' || periodType === 'monthly') {
    listEl.innerHTML = matching.length
      ? matching
          .map(
            (t) => `
          <div class="period-trade-item" data-jump-trade="${t.position_id}">
            <span><strong>${esc(t.symbol)}</strong> ${t.direction} ${t.volume.toFixed(2)} lots <span class="muted">(${esc(t.comment || t.bot)})</span></span>
            <strong class="${pnlClass(t.net_profit)}">${fmtMoney(t.net_profit, true)}</strong>
          </div>`
          )
          .join('')
      : `<div class="muted">No closed trades on ${esc(periodKey)}. You can still log a session reflection below.</div>`;

    const byId = new Map(matching.map((t) => [t.position_id, t]));
    listEl.querySelectorAll('[data-jump-trade]').forEach((item) => {
      item.addEventListener('click', () => {
        const trade = byId.get(Number(item.getAttribute('data-jump-trade')));
        if (trade) {
          dlg.close();
          openTradeDialog(trade);
        }
      });
    });
  } else {
    listEl.innerHTML = '';
  }

  $('#pj-type').value = periodType;
  $('#pj-key').value = periodKey;
  $('#pj-mood').value = row.mood || '';
  $('#pj-plan').checked = row.plan_followed !== false;
  $('#pj-notes').value = row.note || '';

  dlg.showModal();
}

// Fallback click-outside dismissal for browsers without native dialog closedby
if (!('closedBy' in HTMLDialogElement.prototype)) {
  const outside = (e, dialog) => {
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  for (const dialog of $$('dialog[closedby="any"]')) {
    let pressedOutside = false;
    dialog.addEventListener('pointerdown', (e) => {
      pressedOutside = outside(e, dialog);
    });
    dialog.addEventListener('pointerup', (e) => {
      if (pressedOutside && outside(e, dialog)) dialog.close();
    });
  }
}

// =========================================================================
// Event Wiring
// =========================================================================

function initEvents() {
  // Bot Switcher
  $$('.bot-pill').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.bot = btn.getAttribute('data-bot');
      $$('.bot-pill').forEach((b) => b.classList.toggle('active', b === btn));
      refreshAll();
    });
  });

  // Main Tabs
  $$('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      state.tab = btn.getAttribute('data-tab');
      $$('.tab-btn').forEach((b) => b.classList.toggle('active', b === btn));
      $$('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === `panel-${state.tab}`));
      if (state.tab === 'history') await refreshHistory();
      if (state.tab === 'journal') await refreshJournal();
    });
  });

  $('#btn-view-all-history').addEventListener('click', () => {
    document.querySelector('[data-tab="history"]').click();
  });

  $('#btn-sync').addEventListener('click', async () => {
    try {
      const res = await fetch('/api/sync', { method: 'POST' }).then((r) => r.json());
      await refreshAll();
      showToast(res.ok ? `Synced MT5 (${res.open_count} open, ${res.closed_count} closed)` : 'MT5 offline — showing cached data');
    } catch (err) {
      showToast(`Sync failed: ${err.message}`);
    }
  });

  // History Filters
  ['#filter-symbol', '#filter-outcome', '#filter-direction'].forEach((sel) => {
    $(sel).addEventListener('change', refreshHistory);
  });
  let searchTimer = null;
  $('#filter-search').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(refreshHistory, 200);
  });

  // Journal View Switcher & Calendar Month Navigation
  $$('.seg-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.journalView = btn.getAttribute('data-jview');
      $$('.seg-btn').forEach((b) => b.classList.toggle('active', b === btn));
      if (state.journalData) renderJournal(state.journalData);
    });
  });

  $('#cal-prev').addEventListener('click', () => {
    if (!state.calYear || !state.calMonth) return;
    state.calMonth -= 1;
    if (state.calMonth < 1) {
      state.calMonth = 12;
      state.calYear -= 1;
    }
    refreshJournal();
  });
  $('#cal-next').addEventListener('click', () => {
    if (!state.calYear || !state.calMonth) return;
    state.calMonth += 1;
    if (state.calMonth > 12) {
      state.calMonth = 1;
      state.calYear += 1;
    }
    refreshJournal();
  });

  // Control Center Master & Bulk Switches
  $('#switch-forex-master').addEventListener('change', (e) => {
    saveControl({ forex_enabled: e.target.checked }, `Forex & Gold Bot ${e.target.checked ? 'ENABLED' : 'PAUSED'}`);
  });
  $('#switch-nasdaq-master').addEventListener('change', (e) => {
    saveControl({ nasdaq_enabled: e.target.checked }, `NASDAQ-100 Bot ${e.target.checked ? 'ENABLED' : 'PAUSED'}`);
  });
  $('#btn-fx-enable-all').addEventListener('click', () => {
    const allOn = Object.fromEntries(Object.keys(state.control?.forex_pairs || {}).map((k) => [k, true]));
    saveControl({ forex_pairs: allOn }, 'All Forex/Gold pairs ENABLED');
  });
  $('#btn-fx-disable-all').addEventListener('click', () => {
    const allOff = Object.fromEntries(Object.keys(state.control?.forex_pairs || {}).map((k) => [k, false]));
    saveControl({ forex_pairs: allOff }, 'All Forex/Gold pairs PAUSED');
  });

  // Trade Journal Modal Submit
  $('#tj-cancel').addEventListener('click', () => $('#trade-dialog').close());
  $('#trade-journal-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const id = Number($('#tj-position-id').value);
    await apiPut(`/api/journal/trade/${id}`, {
      grade: $('#tj-grade').value,
      setup_tag: $('#tj-setup').value,
      emotion_tag: $('#tj-emotion').value,
      session_tag: $('#tj-session').value,
      notes: $('#tj-notes').value,
      lessons: $('#tj-lessons').value,
      reviewed: $('#tj-reviewed').checked,
    });
    $('#trade-dialog').close();
    showToast(`Journal saved for #${id}`);
    await refreshAll();
  });

  // Period Journal Modal Submit
  $('#pj-cancel').addEventListener('click', () => $('#period-dialog').close());
  $('#period-journal-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const ptype = $('#pj-type').value;
    const pkey = $('#pj-key').value;
    await apiPut(`/api/journal/period/${encodeURIComponent(ptype)}/${encodeURIComponent(pkey)}`, {
      mood: $('#pj-mood').value,
      plan_followed: $('#pj-plan').checked,
      notes: $('#pj-notes').value,
    });
    $('#period-dialog').close();
    showToast(`Saved ${ptype} reflection (${pkey})`);
    await refreshJournal();
  });
}

// Start
initEvents();
refreshAll();
// Auto-refresh live open positions & account strip every 5 seconds
setInterval(() => {
  if (document.visibilityState === 'visible' && !$('#trade-dialog').open && !$('#period-dialog').open) {
    refreshAll();
  }
}, 5000);
