/* Jervis Isolated Bots Lab & Terminal Command Controller
 * Gives 100% Terminal control over:
 *  - Isolated Bots Lab (Polymarket Pro Bot, Memecoin Pro Bot, Crypto Majors Pro Bot, 4 Institutional Bots)
 *  - Live Scanners (Crypto Majors 3-Engine Funding Arb/OI/TSMOM, Polymarket Wallet Forensics,
 *    Memecoin Narrative/Anti-Rug/Jupiter Quote, Live Pump.fun WebSocket Stream, Deployment Blueprint)
 *  - Deterministic Wall (KILL sentinel, RESTART clear, 5-Rung Ladder)
 *  - Bloomberg Command Bar (<FUNC> <GO>): BOTSLAB, MAJORS, PMBOT, MEME, PUMP, DEPLOY, COT, VIXC, FUND, 13F, WALL, MORN, VELA, FIB, RENKO, ATM, TEACH, EXAM
 */
(function () {
  'use strict';

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  async function api(url, opts) {
    const r = await fetch(url, opts);
    if (!r.ok) {
      const t = await r.text();
      throw new Error(`HTTP ${r.status}: ${t.slice(0, 180)}`);
    }
    return r.json();
  }

  function humanKey(k) {
    return String(k || '')
      .replace(/_/g, ' ')
      .replace(/\bpct\b/gi, '%')
      .replace(/\busd\b/gi, 'USD')
      .replace(/\bmt5\b/gi, 'MT5')
      .replace(/\bhmm\b/gi, 'HMM')
      .replace(/\bcvar\b/gi, 'CVaR')
      .replace(/\b\w/g, (m) => m.toUpperCase());
  }

  function renderInlineMd(text) {
    return esc(text)
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/`([^`]+)`/g, '<code style="background:rgba(255,255,255,0.06);padding:1px 4px;border-radius:4px">$1</code>');
  }

  function renderMarkdownHtml(md) {
    const lines = String(md || '').split(/\r?\n/);
    let out = [];
    let i = 0;
    while (i < lines.length) {
      const line = lines[i].trim();
      if (!line) { i++; continue; }
      if (line.startsWith('|') && i + 1 < lines.length && lines[i + 1].trim().startsWith('|')) {
        const headers = line.split('|').map((c) => c.trim()).filter(Boolean);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim().startsWith('|')) {
          const cols = lines[i].trim().split('|').map((c) => c.trim()).filter(Boolean);
          if (cols.length) rows.push(cols);
          i++;
        }
        out.push(
          `<table class="tbl-compact" style="margin:6px 0;width:100%"><thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${renderInlineMd(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>`
        );
        continue;
      }
      if (/^---+$/.test(line)) out.push('<hr style="border:none;border-top:1px solid var(--border);margin:6px 0" />');
      else if (line.startsWith('# ')) out.push(`<div style="font-size:14px;font-weight:700;margin:6px 0 3px">${renderInlineMd(line.slice(2))}</div>`);
      else if (line.startsWith('## ')) out.push(`<div style="font-size:12.5px;font-weight:700;color:#60a5fa;margin:8px 0 3px">${renderInlineMd(line.slice(3))}</div>`);
      else if (line.startsWith('### ')) out.push(`<div style="font-size:12px;font-weight:600;margin:6px 0 2px">${renderInlineMd(line.slice(4))}</div>`);
      else if (/^[-*•]\s+/.test(line)) out.push(`<div style="padding-left:10px;margin:2px 0">• ${renderInlineMd(line.replace(/^[-*•]\s+/, ''))}</div>`);
      else out.push(`<div style="margin:2px 0;opacity:.9">${renderInlineMd(line)}</div>`);
      i++;
    }
    return `<div style="font-size:12px;line-height:1.45">${out.join('')}</div>`;
  }

  function renderWallHtml(w) {
    const killed = !!w.kill_file_present;
    const rules = w.rules || {};
    const ruleRows = [
      ['Max Spread Multiple', `${rules.max_spread_multiple ?? 5}× normal`],
      ['Stale Feed Block', `${Math.round((rules.max_stale_bar_seconds ?? 900) / 60)} min`],
      ['DD Pause vs Backtest', `${rules.max_drawdown_vs_backtest_mult ?? 1.5}×`],
      ['Daily Loss Cap', `${rules.max_daily_loss_pct ?? 2}%`],
      ['Daily Profit Lock', rules.daily_profit_goal_lock_pct ? `${rules.daily_profit_goal_lock_pct}%` : 'Disabled'],
      ['HMM Stress Halt', `${Math.round((rules.max_hmm_stress_prob ?? 0.85) * 100)}%`],
      ['Max Marginal CVaR', `${rules.max_marginal_cvar_pct ?? 3}%`],
      ['Live MT5 EAs Insulated', w.apply_to_live_mt5_eas ? 'No (Guarded)' : 'Yes (Protected)'],
    ].map(([k, v]) => `<tr><td>${esc(k)}</td><td><b>${esc(v)}</b></td></tr>`).join('');
    const ladderRows = (w.ladder_definitions || [])
      .map((s, idx) => `<tr><td><b>Rung ${esc(s.rung ?? idx + 1)}</b></td><td>${esc(humanKey(s.code || s.name || ''))}</td><td>${esc(s.description || '—')}</td></tr>`)
      .join('');
    return `<div class="mono">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <b>Deterministic Risk Wall (Non-AI Hard Gate)</b>
        <span style="color:${killed ? '#ef4444' : '#22c55e'};font-weight:700">${killed ? 'KILLED (HALTED)' : 'ARMED · SAFE'}</span>
      </div>
      <table class="tbl-compact" style="margin-bottom:8px;width:100%"><thead><tr><th>Guardrail</th><th>Threshold</th></tr></thead><tbody>${ruleRows}</tbody></table>
      ${ladderRows ? `<b>5-Rung Graduation Ladder</b><table class="tbl-compact" style="margin-top:4px;width:100%"><thead><tr><th>Rung</th><th>Stage</th><th>Rule</th></tr></thead><tbody>${ladderRows}</tbody></table>` : ''}
    </div>`;
  }

  function renderKvTableHtml(obj, skipKeys) {
    const skip = new Set(skipKeys || []);
    const rows = Object.entries(obj || {})
      .filter(([k, v]) => !skip.has(k) && v !== null && v !== undefined && typeof v !== 'object')
      .map(([k, v]) => `<tr><td>${esc(humanKey(k))}</td><td><b>${esc(typeof v === 'boolean' ? (v ? 'Yes' : 'No') : String(v))}</b></td></tr>`)
      .join('');
    return rows ? `<table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Metric</th><th>Value</th></tr></thead><tbody>${rows}</tbody></table>` : '';
  }

  function showOut(html) {
    const out = document.getElementById('bots-lab-output');
    if (out) {
      out.classList.remove('hidden');
      out.innerHTML = html;
    }
  }

  function showTerminalOut(html) {
    const out = document.getElementById('terminal-cmd-output');
    if (out) {
      out.classList.remove('hidden');
      out.innerHTML = html;
    }
  }

  async function refreshWall() {
    const pill = document.getElementById('wall-status-pill');
    if (!pill) return;
    try {
      const w = await api('/api/quant-os/wall/status');
      const killed = !!w.kill_file_present;
      pill.textContent = killed ? 'WALL: HALTED (KILL FILE ACTIVE)' : 'WALL: ARMED · SAFE (MT5 EAs INSULATED)';
      pill.style.color = killed ? '#f87171' : '#22c55e';
    } catch (_) {
      pill.textContent = 'WALL: OFFLINE';
    }
  }

  function syncSettingsInputs(payload) {
    const pm = payload.polymarket_config || {};
    const mm = payload.memecoin_config || {};
    if (document.getElementById('cfg-pm-stake') && pm.max_stake_per_trade_usd != null) {
      document.getElementById('cfg-pm-stake').value = pm.max_stake_per_trade_usd;
      document.getElementById('cfg-pm-topn').value = pm.auto_discover_top_n;
      document.getElementById('cfg-pm-tp').value = pm.take_profit_pct;
      document.getElementById('cfg-pm-sl').value = pm.stop_loss_pct;
      if (document.getElementById('cfg-pm-slip') && pm.max_slippage_vs_whale_cents != null) {
        document.getElementById('cfg-pm-slip').value = pm.max_slippage_vs_whale_cents;
      }
      if (document.getElementById('cfg-pm-exec') && pm.execution_mode) {
        document.getElementById('cfg-pm-exec').value = pm.execution_mode;
      }
    }
    if (document.getElementById('cfg-mm-liq') && mm.min_liquidity_usd != null) {
      document.getElementById('cfg-mm-liq').value = mm.min_liquidity_usd;
      document.getElementById('cfg-mm-stake').value = mm.stake_per_trade_usd;
      document.getElementById('cfg-mm-tps').value = `${mm.tp1_pct},${mm.tp2_pct}`;
      document.getElementById('cfg-mm-stops').value = `${mm.trailing_stop_from_peak_pct},${mm.hard_stop_loss_pct},${mm.liquidity_pull_exit_pct}`;
    }
    const bb = payload.bybit_demo || {};
    const bbPill = document.getElementById('bybit-demo-status-pill');
    if (bbPill) {
      if (bb.active) {
        bbPill.textContent = `BYBIT ${String(bb.environment || 'demo').toUpperCase()}: ACTIVE (${bb.leverage || 2}×)`;
        bbPill.style.color = '#22c55e';
      } else if (bb.configured) {
        bbPill.textContent = `BYBIT ${String(bb.environment || 'demo').toUpperCase()}: SAVED (PAUSED)`;
        bbPill.style.color = '#f59e0b';
      } else {
        bbPill.textContent = 'BYBIT DEMO: NOT CONFIGURED (LOCAL PAPER)';
        bbPill.style.color = '';
      }
    }
    if (document.getElementById('cfg-bybit-env') && bb.environment) {
      document.getElementById('cfg-bybit-env').value = bb.environment;
    }
    if (document.getElementById('cfg-bybit-lev') && bb.leverage != null) {
      document.getElementById('cfg-bybit-lev').value = bb.leverage;
    }
    if (document.getElementById('cfg-bybit-enabled') && bb.enabled != null) {
      document.getElementById('cfg-bybit-enabled').checked = !!bb.enabled;
    }
    const bbKey = document.getElementById('cfg-bybit-key');
    if (bbKey && !bbKey.value && bb.api_key_masked) {
      bbKey.placeholder = `Saved: ${bb.api_key_masked} (leave blank to keep)`;
    }
    const bbSec = document.getElementById('cfg-bybit-secret');
    if (bbSec && !bbSec.value && bb.has_secret) {
      bbSec.placeholder = 'Secret saved securely locally (leave blank to keep)';
    }
  }

  function renderBots(payload) {
    const grid = document.getElementById('bots-lab-grid');
    const meta = document.getElementById('bots-lab-meta');
    if (!grid) return;
    syncSettingsInputs(payload);
    const bots = payload.bots || [];
    if (meta) {
      meta.textContent = `${bots.length} Isolated PAPER Bots · ${payload.running_count || 0} Running · ${payload.ready_for_mainboard_count || 0} Mainboard Ready`;
    }
    grid.innerHTML = bots
      .map((b) => {
        const g = b.graduation || {};
        const statusColor = b.running ? '#22c55e' : '#94a3b8';
        const gradColor = g.ready_for_mainboard ? '#22c55e' : '#f59e0b';
        return `<div class="card" style="padding:12px;border:1px solid var(--border);margin:0">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
            <strong style="font-size:13px">${esc(b.display_name)}</strong>
            <span class="subtle-pill mono" style="color:${statusColor}">${b.running ? 'RUNNING' : 'IDLE'} · PAPER</span>
          </div>
          <div class="mono muted" style="font-size:11px;margin:4px 0 8px">${esc(b.category)} · Cycles: ${b.cycle_count} · Open: ${b.open_positions_count}</div>
          <div class="mono" style="font-size:12px;display:flex;justify-content:space-between;margin-bottom:6px">
            <span>Eq: <b>$${Number(b.equity_usd || 0).toFixed(2)}</b></span>
            <span>Real: <b>${Number(b.realized_pnl_usd || 0) >= 0 ? '+' : ''}$${Number(b.realized_pnl_usd || 0).toFixed(2)}</b></span>
            <span>Unrl: <b>${Number(b.unrealized_pnl_usd || 0) >= 0 ? '+' : ''}$${Number(b.unrealized_pnl_usd || 0).toFixed(2)}</b></span>
          </div>
          <div class="mono" style="font-size:11px;margin-bottom:8px;color:${gradColor}">
            Graduation: <b>${esc(g.status || 'AWAITING')}</b> (${g.trades || 0}/${g.min_trades_required || 30} trades · PF ${g.profit_factor || 0})
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <button type="button" class="btn-secondary" data-lab-action="run" data-bot-id="${esc(b.bot_id)}" style="padding:3px 8px;font-size:11px">Run Cycle</button>
            <button type="button" class="btn-primary" data-lab-action="start" data-bot-id="${esc(b.bot_id)}" style="padding:3px 8px;font-size:11px">Start Overnight</button>
            <button type="button" class="btn-secondary" data-lab-action="stop" data-bot-id="${esc(b.bot_id)}" style="padding:3px 8px;font-size:11px">Stop</button>
            <button type="button" class="btn-secondary" data-lab-action="inspect" data-bot-id="${esc(b.bot_id)}" style="padding:3px 8px;font-size:11px">Positions</button>
          </div>
        </div>`;
      })
      .join('');

    grid.querySelectorAll('[data-lab-action]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const act = btn.dataset.labAction;
        const bid = btn.dataset.botId;
        showOut(`<div class="mono muted">Running ${esc(act)} on ${esc(bid)}…</div>`);
        try {
          if (act === 'inspect') {
            const d = await api(`/api/bots-lab/bot/${encodeURIComponent(bid)}`);
            const b = d.bot || {};
            const pRows = (b.open_positions || [])
              .map((p) => `<tr><td>${esc(p.symbol)}</td><td>${esc(p.side)}</td><td>${p.entry_price}</td><td>${p.current_price}</td><td>${p.unrealized_pnl_pct}%</td><td>$${p.notional_usd}</td></tr>`)
              .join('');
            const tRows = (b.recent_trades || [])
              .slice(0, 8)
              .map((t) => `<tr><td>${esc(t.symbol)}</td><td>${esc(t.exit_reason)}</td><td>${t.return_pct}%</td><td>$${t.realized_pnl_usd}</td></tr>`)
              .join('');
            showOut(
              `<div class="mono"><b>${esc(b.display_name)} — Open Positions (${(b.open_positions || []).length})</b>` +
                `<table class="tbl-compact" style="margin:6px 0;width:100%"><thead><tr><th>Symbol</th><th>Side</th><th>Entry</th><th>Current</th><th>PnL%</th><th>Notional</th></tr></thead><tbody>${pRows || '<tr><td colspan="6">No open paper positions.</td></tr>'}</tbody></table>` +
                `<b>Recent Closed Trades (${(b.recent_trades || []).length})</b>` +
                `<table class="tbl-compact" style="margin-top:4px;width:100%"><thead><tr><th>Symbol</th><th>Reason</th><th>Ret%</th><th>PnL $</th></tr></thead><tbody>${tRows || '<tr><td colspan="4">No closed paper trades yet.</td></tr>'}</tbody></table></div>`
            );
            return;
          }
          const ep = act === 'run' ? 'run-once' : act;
          const res = await api(`/api/bots-lab/bot/${encodeURIComponent(bid)}/${ep}`, { method: 'POST' });
          const cyc = res.cycle || res;
          const sigRows = cyc.signals && typeof cyc.signals === 'object'
            ? Object.entries(cyc.signals)
                .map(([sym, s]) => `<tr><td><b>${esc(sym)}</b></td><td>${esc(s.side || s.direction || '—')}</td><td>${esc(s.weight ?? s.score ?? '—')}</td></tr>`)
                .join('')
            : '';
          showOut(
            `<div class="mono"><b>${esc(bid)} — ${esc(act.toUpperCase())} Complete</b>` +
              renderKvTableHtml(cyc, ['ok', 'signals', 'opened', 'closed']) +
              (sigRows ? `<table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Symbol</th><th>Signal</th><th>Weight</th></tr></thead><tbody>${sigRows}</tbody></table>` : '') +
              `</div>`
          );
          refreshLab();
        } catch (err) {
          showOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
        }
      });
    });
  }

  async function refreshMobileConnectCard(generateCode = false) {
    const panel = document.getElementById('mobile-connect-panel');
    const meta = document.getElementById('connect-card-meta');
    const pill = document.getElementById('connect-tunnel-pill');
    const discInp = document.getElementById('cfg-connect-discovery-url');
    if (!panel) return;
    try {
      const [st, tk] = await Promise.all([
        api('/api/connect/status'),
        api('/api/connect/pair/create', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }),
      ]);
      if (discInp && st.discovery_worker_url && !discInp.matches(':focus')) {
        discInp.value = st.discovery_worker_url;
      }
      if (pill) {
        if (st.tunnel_url) {
          pill.textContent = 'TUNNEL: LIVE';
          pill.style.color = '#22c55e';
        } else if (st.cloudflared_installed) {
          pill.textContent = 'TUNNEL: STARTING…';
          pill.style.color = '#f59e0b';
        } else {
          pill.textContent = 'TUNNEL: LOCAL LAN';
          pill.style.color = '#94a3b8';
        }
      }
      if (meta) {
        meta.textContent = `Host: ${st.host_name} · ${st.devices_active || 0} active phone(s) · ${st.devices_pending || 0} pending`;
      }

      const tunnelHtml = st.tunnel_url
        ? `<code id="connect-live-tunnel-url" style="color:#22c55e">${esc(st.tunnel_url)}</code> <button type="button" class="btn-secondary" id="btn-copy-tunnel-url" style="padding:2px 8px;font-size:11px;margin-left:6px">Copy</button>`
        : `<span class="muted">${st.cloudflared_installed ? 'Starting automatic Cloudflare tunnel… click Refresh in 3s' : 'Click Restart Tunnel to start remote access'}</span>`;
      const discHtml = st.discovery_worker_url
        ? `<span style="color:#22c55e"><b>ACTIVE</b></span> · <code>${esc(st.discovery_worker_url)}</code>${st.beacon_last_ok_at ? ` <span class="muted">(synced)</span>` : ''}`
        : '<span class="muted">Will auto-register on first pair from your Cloudflare mobile app, or paste URL below</span>';

      const routesHtml = (st.routes || [])
        .map((r) => `<li><b>${esc(r.label)}</b>: <code>${esc(r.url)}/mobile/</code></li>`)
        .join('');
      const devsHtml = (st.devices || [])
        .map((d) => {
          const act =
            d.status === 'PENDING_APPROVAL'
              ? `<button type="button" class="btn-primary" data-card-approve="${esc(d.device_id)}" style="padding:2px 8px;font-size:11px">Approve</button>`
              : d.status === 'ACTIVE'
                ? `<button type="button" class="btn-secondary" data-card-revoke="${esc(d.device_id)}" style="padding:2px 8px;font-size:11px;color:#f87171;border-color:rgba(248,113,113,0.35)">Revoke</button>`
                : '<span class="muted">Revoked</span>';
          return `<tr><td><b>${esc(d.device_name)}</b></td><td>${esc(d.platform)}</td><td>${esc(d.status)}</td><td>${esc(d.last_ip || '—')}</td><td>${act}</td></tr>`;
        })
        .join('');

      panel.innerHTML = `<div class="mono" style="display:flex;flex-direction:column;gap:10px">
        <div style="display:flex;gap:16px;align-items:center;flex-wrap:wrap">
          <img src="${esc(tk.qr_svg_url)}&t=${Date.now()}" alt="Scan QR" style="width:124px;height:124px;background:#fff;border-radius:10px;padding:5px;flex-shrink:0" onerror="this.style.display='none'" />
          <div style="flex:1;min-width:240px;display:flex;flex-direction:column;gap:5px">
            <div style="font-size:11px;opacity:.7">6-DIGIT PAIRING CODE (VALID 10 MIN)</div>
            <div style="font-size:26px;font-weight:700;letter-spacing:3px;color:#4b7cf3;line-height:1.1">${esc(tk.display_code || tk.code)}</div>
            <div style="font-size:11.5px"><b>Remote Tunnel:</b> ${tunnelHtml}</div>
            <div style="font-size:11.5px"><b>Auto-Reconnect:</b> ${discHtml}</div>
            <div style="font-size:11px;opacity:.75">Scan QR with iPhone Camera, or enter the Remote Tunnel address + 6-digit code in your mobile app.</div>
          </div>
        </div>
        ${routesHtml ? `<ul style="margin:0 0 2px 18px;font-size:11.5px;opacity:.88">${routesHtml}</ul>` : ''}
        <table class="tbl-compact" style="width:100%">
          <thead><tr><th>Paired Phone / Device</th><th>Platform</th><th>Status</th><th>Last IP</th><th>Action</th></tr></thead>
          <tbody>${devsHtml || '<tr><td colspan="5">No paired phones yet — scan the QR code or enter the 6-digit code on your phone.</td></tr>'}</tbody>
        </table>
      </div>`;

      document.getElementById('btn-copy-tunnel-url')?.addEventListener('click', () => {
        if (st.tunnel_url && navigator.clipboard) {
          navigator.clipboard.writeText(st.tunnel_url).catch(() => {});
          const btn = document.getElementById('btn-copy-tunnel-url');
          if (btn) btn.textContent = 'Copied!';
        }
      });
      panel.querySelectorAll('[data-card-approve]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          await api(`/api/connect/devices/${encodeURIComponent(btn.dataset.cardApprove)}/approve`, { method: 'POST' });
          refreshMobileConnectCard();
        });
      });
      panel.querySelectorAll('[data-card-revoke]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          await api(`/api/connect/devices/${encodeURIComponent(btn.dataset.cardRevoke)}/revoke`, { method: 'POST' });
          refreshMobileConnectCard();
        });
      });
      if (generateCode) {
        panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
    } catch (err) {
      panel.innerHTML = `<div class="mono" style="color:#f87171">${esc(err.message)}</div>`;
    }
  }

  async function refreshLab() {
    refreshWall();
    refreshMobileConnectCard();
    try {
      const data = await api('/api/bots-lab/status');
      renderBots(data);
    } catch (err) {
      const meta = document.getElementById('bots-lab-meta');
      if (meta) meta.textContent = `Lab offline: ${err.message}`;
    }
  }

  async function scanCryptoMajors(targetTerminal) {
    const htmlLoading = '<div class="mono muted">Scanning Hyperliquid + Binance Futures Funding Arb, 5m OI Cascades &amp; Vol-Targeted TSMOM…</div>';
    if (targetTerminal) showTerminalOut(htmlLoading);
    else showOut(htmlLoading);
    try {
      const d = await api('/api/bots-lab/crypto-majors/scan');
      const fRows = (d.funding_arb_opportunities || [])
        .map((o) => `<tr><td><b>${esc(o.coin)}</b></td><td>$${Number(o.mark_px || 0).toLocaleString()}</td><td>${o.hl_funding_ann_pct}%</td><td>${o.binance_funding_ann_pct ?? '—'}%</td><td><b>${o.spread_ann_pct}%</b></td><td>${esc(o.action)}</td></tr>`)
        .join('');
      const dRows = (d.directional_signals || [])
        .map((s) => `<tr><td><b>${esc(s.symbol)}</b></td><td>$${Number(s.price || 0).toLocaleString()}</td><td>${esc(s.direction)}</td><td>${s.tsmom_blend}</td><td>${s.vol_ann_pct}%</td><td>${esc(s.hmm_state)}</td><td>${s.oi_delta_5m_pct}% (${esc(s.cascade_signal)})</td></tr>`)
        .join('');
      const html = `<div class="mono"><b>Crypto Majors Pro Bot — 3-Engine Live Scan</b> (HL: ${esc(d.sources?.hyperliquid)} · Binance: ${esc(d.sources?.binance)})` +
        `<table class="tbl-compact" style="margin:6px 0;width:100%"><thead><tr><th>Coin</th><th>Mark</th><th>HL Ann%</th><th>Bin Ann%</th><th>Spread</th><th>Funding Arb Action</th></tr></thead><tbody>${fRows}</tbody></table>` +
        `<table class="tbl-compact" style="width:100%"><thead><tr><th>Pair</th><th>Price</th><th>Dir</th><th>TSMOM</th><th>Vol</th><th>HMM</th><th>5m OI Δ / Cascade</th></tr></thead><tbody>${dRows}</tbody></table></div>`;
      if (targetTerminal) showTerminalOut(html);
      showOut(html);
    } catch (err) {
      const eHtml = `<div class="mono" style="color:#f87171">${esc(err.message)}</div>`;
      if (targetTerminal) showTerminalOut(eHtml);
      else showOut(eHtml);
    }
  }

  async function scanPolymarketWhales(targetTerminal) {
    const htmlLoading = '<div class="mono muted">Fetching live Polymarket v2 leaderboard + Behavioral Wallet Forensics (DIRECTIONAL_ALPHA vs MM/ARB)…</div>';
    if (targetTerminal) showTerminalOut(htmlLoading);
    else showOut(htmlLoading);
    try {
      const d = await api('/api/bots-lab/polymarket/leaderboard?limit=12');
      const rows = (d.traders || [])
        .map((t) => {
          const badge = t.copy_eligible
            ? `<b style="color:#22c55e">${esc(t.archetype || 'DIRECTIONAL_ALPHA')}</b>`
            : `<span style="color:#ef4444">${esc(t.archetype || 'FILTERED')}</span>`;
          return `<tr><td>#${t.rank}</td><td>${esc(t.user_name)}</td><td>${esc(t.wallet.slice(0, 10))}…</td><td>$${Number(t.pnl_usd).toLocaleString()}</td><td>${t.roi_pct}%</td><td>${badge}</td><td><b>${t.quality_score}</b></td></tr>`;
        })
        .join('');
      const html = `<div class="mono"><b>Polymarket Pro Wallet Forensics (Data API v2 Live)</b> — ${d.copy_eligible_count ?? 0} Copy-Eligible · ${d.filtered_mm_or_arb_count ?? 0} MM/Arb Filtered<table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Rank</th><th>Trader</th><th>Wallet</th><th>Month PnL</th><th>ROI</th><th>Archetype</th><th>Score</th></tr></thead><tbody>${rows}</tbody></table></div>`;
      if (targetTerminal) showTerminalOut(html);
      showOut(html);
    } catch (err) {
      const eHtml = `<div class="mono" style="color:#f87171">${esc(err.message)}</div>`;
      if (targetTerminal) showTerminalOut(eHtml);
      else showOut(eHtml);
    }
  }

  async function scanMemecoins(targetTerminal) {
    const htmlLoading = '<div class="mono muted">Scanning DexScreener, GeckoTerminal, PumpSwap, Narrative AI, GoPlus Anti-Rug &amp; Jupiter Quotes…</div>';
    if (targetTerminal) showTerminalOut(htmlLoading);
    else showOut(htmlLoading);
    try {
      const d = await api('/api/bots-lab/memecoin/scan?limit=10');
      const rows = (d.candidates || [])
        .map((c) => {
          const safe = c.security && c.security.safe;
          const badge = c.passed_all_gates ? '<b style="color:#22c55e">PASS</b>' : (safe ? '<span style="color:#f59e0b">WATCH</span>' : '<span style="color:#ef4444">BLOCKED</span>');
          const jupImp = c.jupiter_quote && c.jupiter_quote.price_impact_pct != null ? `${c.jupiter_quote.price_impact_pct}%` : '—';
          return `<tr><td><b>${esc(c.symbol)}</b> (${esc(c.chain)})</td><td>${esc(c.narrative_category || '—')}</td><td>$${Number(c.liquidity_usd || 0).toLocaleString()}</td><td>${c.buy_sell_ratio_1h}x</td><td>${jupImp}</td><td>${c.composite_score}</td><td>${badge}</td><td style="font-size:10px">${esc((c.reject_reasons || []).slice(0, 2).join(', ') || 'Clean')}</td></tr>`;
        })
        .join('');
      const html = `<div class="mono"><b>Memecoin Pro Scanner (Narrative AI · GoPlus · Jupiter Quote)</b> (${d.passed_count} passed · ${d.blocked_rug_count} rugs blocked)<table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Token</th><th>Narrative</th><th>Liq</th><th>B/S</th><th>Jup Slip</th><th>Score</th><th>Gate</th><th>Flags</th></tr></thead><tbody>${rows}</tbody></table></div>`;
      if (targetTerminal) showTerminalOut(html);
      showOut(html);
    } catch (err) {
      const eHtml = `<div class="mono" style="color:#f87171">${esc(err.message)}</div>`;
      if (targetTerminal) showTerminalOut(eHtml);
      else showOut(eHtml);
    }
  }

  async function scanPumpStream(targetTerminal) {
    const htmlLoading = '<div class="mono muted">Listening on live PumpPortal WebSocket (new 0–15s Pump.fun tokens &amp; PumpSwap migrations)…</div>';
    if (targetTerminal) showTerminalOut(htmlLoading);
    else showOut(htmlLoading);
    try {
      const d = await api('/api/bots-lab/memecoin/pump-stream?max_seconds=3&max_events=6');
      const rows = (d.events || [])
        .map((e) => {
          const c = e.bonding_curve || {};
          const n = e.narrative || {};
          const vColor = e.early_verdict === 'CLEAN_WATCH' ? '#22c55e' : '#ef4444';
          return `<tr><td><b>${esc(e.symbol)}</b></td><td>${esc(n.narrative_category || '—')}</td><td>${c.bonding_progress_pct ?? 0}%</td><td>${c.dev_initial_buy_pct ?? 0}%</td><td>${c.market_cap_sol ?? 0} SOL</td><td style="color:${vColor}"><b>${esc(e.early_verdict)}</b></td><td style="font-size:10px">${esc((e.risk_flags || []).join(', ') || 'Clean')}</td></tr>`;
        })
        .join('');
      const html = `<div class="mono"><b>Pump.fun Real-Time Launch &amp; Migration Stream</b> (${d.clean_count} clean · ${d.blocked_count} dev-snipe/burner blocked)<table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Symbol</th><th>Origin Narrative</th><th>Curve %</th><th>Dev Buy %</th><th>MCap SOL</th><th>Verdict</th><th>Forensic Flags</th></tr></thead><tbody>${rows}</tbody></table></div>`;
      if (targetTerminal) showTerminalOut(html);
      showOut(html);
    } catch (err) {
      const eHtml = `<div class="mono" style="color:#f87171">${esc(err.message)}</div>`;
      if (targetTerminal) showTerminalOut(eHtml);
      else showOut(eHtml);
    }
  }

  async function showDeploymentBlueprint(targetTerminal) {
    const htmlLoading = '<div class="mono muted">Loading Multi-Venue Deployment Blueprint (MT5 · Hyperliquid/Binance · Polygon CLOB · Solana Jito)…</div>';
    if (targetTerminal) showTerminalOut(htmlLoading);
    else showOut(htmlLoading);
    try {
      const d = await api('/api/bots-lab/deployment-blueprint');
      const rows = (d.rails || [])
        .map((r) => {
          const envBadges = Object.entries(r.env_readiness || {})
            .map(([k, ok]) => `<span style="color:${ok ? '#22c55e' : '#94a3b8'}">${esc(k)}:${ok ? 'SET' : 'NO'}</span>`)
            .join(' · ');
          const readyColor = r.ready_for_live ? '#22c55e' : '#f59e0b';
          return `<tr><td><b>${esc(r.bot_family)}</b></td><td>${esc(r.deployment_venue)}</td><td>${esc(r.recommended_vps)}</td><td style="color:${readyColor}"><b>${esc(r.current_mode)}</b></td><td style="font-size:10px">${envBadges}</td></tr>`;
        })
        .join('');
      const html = `<div class="mono"><b>Jervis Multi-Venue Deployment Blueprint</b> (Paper-First Enforced)<table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Bot Family</th><th>Venue Rail</th><th>Recommended VPS</th><th>Mode</th><th>Credential Readiness</th></tr></thead><tbody>${rows}</tbody></table></div>`;
      if (targetTerminal) showTerminalOut(html);
      showOut(html);
    } catch (err) {
      const eHtml = `<div class="mono" style="color:#f87171">${esc(err.message)}</div>`;
      if (targetTerminal) showTerminalOut(eHtml);
      else showOut(eHtml);
    }
  }

  async function handleCustomTerminalCommand(rawCmd) {
    const cleaned = String(rawCmd || '').trim().toUpperCase().replace(/\s+/g, ' ');
    if (!cleaned) return false;
    const parts = cleaned.split(' ');
    const fn = parts[0];

    if (fn === 'BOTSLAB' || fn === 'LAB') {
      if (window.switchView) window.switchView('fleet');
      refreshLab();
      const card = document.getElementById('isolated-bots-lab-card');
      if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
      return true;
    }
    if (fn === 'MAJORS' || fn === 'CRYPTOBOT' || fn === 'FUNDARB') {
      if (window.switchView) window.switchView('fleet');
      refreshLab();
      scanCryptoMajors(false);
      return true;
    }
    if (fn === 'PMBOT' || fn === 'POLYBOT' || fn === 'WHALES') {
      if (window.switchView) window.switchView('fleet');
      refreshLab();
      scanPolymarketWhales(false);
      return true;
    }
    if (fn === 'MEME' || fn === 'MEMEBOT') {
      if (window.switchView) window.switchView('fleet');
      refreshLab();
      scanMemecoins(false);
      return true;
    }
    if (fn === 'PUMP' || fn === 'PUMPSTREAM') {
      if (window.switchView) window.switchView('fleet');
      refreshLab();
      scanPumpStream(false);
      return true;
    }
    if (fn === 'DEPLOY' || fn === 'BLUEPRINT') {
      if (window.switchView) window.switchView('fleet');
      refreshLab();
      showDeploymentBlueprint(false);
      return true;
    }
    if (fn === 'CONNECT' || fn === 'PAIR' || fn === 'MOBILE') {
      if (window.switchView) window.switchView('fleet');
      await refreshMobileConnectCard(true);
      const card = document.getElementById('mobile-connect-card');
      if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
      return true;
    }
    if (fn === 'VELA') {
      if (window.switchView) window.switchView('charts');
      setTimeout(() => {
        const b = document.getElementById('btn-toggle-vela');
        if (b && !b.classList.contains('active')) b.click();
      }, 100);
      return true;
    }
    if (fn === 'COT' || fn === 'VIXC' || fn === 'VRP' || fn === 'FUND' || fn === 'FUNDING' || fn === '13F') {
      showTerminalOut(`<div class="mono muted">Loading ${esc(fn)}…</div>`);
      try {
        const d = await api('/api/quant-os/institutional/snapshot');
        const cotRows = (d.cot?.contracts || []).map((c) => `<tr><td>${esc(c.asset)}</td><td>${c.net_contracts}</td><td>${c.pct_3y}%</td><td><b>${esc(c.signal)}</b></td></tr>`).join('');
        const vix = d.vix_curve || {};
        const fund = (d.crypto_funding?.assets || []).map((f) => `${esc(f.symbol)}: ${f.mean_ann_pct}% (${esc(f.regime)})`).join(' · ');
        showTerminalOut(
          `<div class="mono"><b>Institutional Macro &amp; Positioning (${esc(fn)})</b> — VIX: <b>${vix.curve?.VIX ?? 'N/A'}</b> | Structure: <b>${esc(vix.structure)}</b> | VRP: <b>${vix.vrp?.vol_spread_pts ?? 0} pts</b><div style="margin:6px 0">Funding: ${fund}</div><table class="tbl-compact" style="width:100%"><thead><tr><th>Asset</th><th>Net</th><th>3Y Pct</th><th>Signal</th></tr></thead><tbody>${cotRows}</tbody></table></div>`
        );
      } catch (err) {
        showTerminalOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
      }
      return true;
    }
    if (fn === 'WALL') {
      const w = await api('/api/quant-os/wall/status');
      showTerminalOut(renderWallHtml(w));
      return true;
    }
    if (fn === 'MORN' || fn === 'MORNING') {
      const m = await api('/api/quant-os/morning-sheet');
      showTerminalOut(renderMarkdownHtml(m.markdown || ''));
      return true;
    }
    if (fn === 'LAYOUT' && parts.length >= 2) {
      const map = { '1': 'research', '2': 'kenya_nse', '3': 'macro', '4': 'monitor', '5': 'wallst', '6': 'hyperliquid', '7': 'trading_pit' };
      const preset = map[parts[1]] || parts[1].toLowerCase();
      if (window.openWorkbenchPreset) {
        window.openWorkbenchPreset(preset);
      } else if (window.switchView) {
        window.switchView('workbench');
      }
      showTerminalOut(`<div class="mono" style="color:#22c55e">Switched Workbench to Layout: <b>${esc(preset.toUpperCase())}</b></div>`);
      return true;
    }
    const suiteSingle = ['MON', 'MONITOR', 'BOOK', 'BIG', 'VAP', 'HVT', 'BETA', 'SEAG', 'CALC', 'OVOL', 'VOLSURF', 'OPENTAPE', 'TAPE', 'PIT', 'STERLING', 'PROP', 'VCP', 'LRL', 'IFVG', 'CONE', 'KRONOS', 'ANALOG', 'PLAYBOOK', 'ORB'];
    const suiteTicker = ['BOOK', 'BIG', 'VAP', 'HVT', 'BETA', 'SEAG', 'CALC', 'OVOL', 'VOLSURF', 'LRL', 'IFVG', 'CONE', 'KRONOS', 'ANALOG'];
    if (suiteSingle.includes(fn) || (parts.length >= 2 && suiteTicker.includes(parts[1]))) {
      showTerminalOut(`<div class="mono muted">Executing ${esc(raw)}…</div>`);
      try {
        const res = await api('/api/terminal/command', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ command: raw }),
        });
        showTerminalOut(renderSuiteCommandHtml(res));
      } catch (err) {
        showTerminalOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
      }
      return true;
    }
    if (parts.length >= 2 && ['FIB', 'RENKO', 'ATM', 'TEACH', 'EXAM'].includes(parts[1])) {
      const sym = parts[0];
      const sub = parts[1];
      if (window.switchView) window.switchView('charts');
      const sel = document.getElementById('pro-sym-select');
      if (sel && Array.from(sel.options).some((o) => o.value === sym)) {
        sel.value = sym;
        sel.dispatchEvent(new Event('change'));
      }
      const toolMap = { FIB: 'fib_delta', RENKO: 'renko', ATM: 'atm_opt', TEACH: 'teach', EXAM: 'skeptic_exam' };
      setTimeout(() => {
        const btn = document.querySelector(`[data-quant-tool="${toolMap[sub]}"]`);
        if (btn) btn.click();
      }, 120);
      return true;
    }
    return false;
  }

  function renderSuiteCommandHtml(res) {
    const fn = String(res.function || '').toUpperCase();
    const p = res.payload || {};
    const head = `<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px"><b>${esc(res.title || fn)}</b><span class="muted">${esc(fn)}</span></div>`;
    if (fn === 'MON' && Array.isArray(p.rows)) {
      const rows = p.rows.slice(0, 18).map((r) => `<tr><td><b>${esc(r.symbol)}</b></td><td>${esc(r.venue || r.sector)}</td><td>${r.last}</td><td style="color:${r.change_24h_pct >= 0 ? '#22c55e' : '#ef4444'}">${r.change_24h_pct >= 0 ? '+' : ''}${r.change_24h_pct}%</td><td>$${Math.round(r.volume_usd || 0).toLocaleString()}</td><td>${r.funding_ann_pct ? r.funding_ann_pct + '%' : '—'}</td></tr>`).join('');
      return `<div class="mono">${head}<table class="tbl-compact" style="width:100%"><thead><tr><th>Symbol</th><th>Venue</th><th>Last</th><th>24H %</th><th>Vol $</th><th>Fund Ann</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    }
    if (fn === 'OVOL' && Array.isArray(p.bsm_theo_chain)) {
      const rows = p.bsm_theo_chain.map((c) => `<tr><td><b>${c.strike}</b></td><td>${c.iv_pct}%</td><td>${c.call_bsm_theo}</td><td>${c.put_bsm_theo}</td><td>${c.call_delta}</td><td>${c.finish_prob_pct}% / ${c.touch_prob_pct}%</td></tr>`).join('');
      return `<div class="mono">${head}<div>Spot <b>${p.spot}</b> · RV21 <b>${p.realized_vol_21d_pct}%</b> · IV <b>${p.iv_back_pct}%</b> · VRP <b>${p.vrp_spread_pts}pts (${esc(p.vrp_signal)})</b> · FwdVol <b>${p.forward_vol_pct}%</b> · 1σ/day <b>±${p.daily_1sigma_rule_pct}%</b> · Term: <b>${esc(p.term_structure)}</b></div><table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Strike</th><th>IV</th><th>Call Theo</th><th>Put Theo</th><th>Delta</th><th>Finish / Touch</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    }
    if (fn === 'PIT' && Array.isArray(p.posts)) {
      const items = p.posts.map((x) => `<div style="padding:6px 0;border-bottom:1px solid var(--border)"><b>${esc(x.headline)}</b> <span style="color:#22c55e">[Quote Verified: ${x.quote_verification?.quote_verified ? 'YES' : 'NO'} · Sig ${x.quote_verification?.signal ?? 0}]</span><div class="muted">${esc(x.thesis)}</div></div>`).join('');
      return `<div class="mono">${head}${items}</div>`;
    }
    if (fn === 'PROP' && Array.isArray(p.tiers)) {
      const rows = p.tiers.map((t) => `<tr><td><b>${t.bullets} bullets</b></td><td>$${t.risk_per_trade_usd}</td><td>${t.pass_rate_pct}%</td><td>${t.payout_rate_pct}%</td><td>${t.avg_trades_to_finish}</td><td>$${t.cost_per_funded_usd}</td><td>${t.funded_per_100_trades}</td><td style="color:${t.expected_value_per_ticket_usd >= 0 ? '#22c55e' : '#ef4444'}">$${t.expected_value_per_ticket_usd}</td></tr>`).join('');
      return `<div class="mono">${head}<div>Recommended: <b>${p.recommended_bullets} bullets ($${p.recommended_risk_usd}/trade)</b> — ${esc(p.rule_of_thumb)}</div><table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Sizing</th><th>Risk</th><th>Pass %</th><th>Paid %</th><th>Trades</th><th>$/Funded</th><th>Funded/100T</th><th>EV/Ticket</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    }
    if (fn === 'VCP' && Array.isArray(p.setups)) {
      const rows = p.setups.slice(0, 12).map((s) => `<tr><td><b>${esc(s.symbol)}</b></td><td>${s.last_price}</td><td>${s.pivot_price} (${s.dist_to_pivot_pct >= 0 ? '+' : ''}${s.dist_to_pivot_pct}%)</td><td>${s.base_depth_pct}%</td><td>${s.coil_contraction_ratio}</td><td>${s.vol_multiple}×</td><td><b>${esc(s.stage)}</b></td><td>${s.vcp_score}</td></tr>`).join('');
      return `<div class="mono">${head}<table class="tbl-compact" style="width:100%"><thead><tr><th>Symbol</th><th>Last</th><th>Pivot (Dist)</th><th>Depth</th><th>Coil</th><th>Vol×</th><th>Stage</th><th>Score</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    }
    if (fn === 'LRL' && Array.isArray(p.condition_dashboard)) {
      const checks = p.condition_dashboard.map((c) => `<tr><td>${esc(c.rule)}</td><td style="color:${c.met ? '#22c55e' : '#f87171'}"><b>${c.met ? 'PASS' : 'NO'}</b></td></tr>`).join('');
      return `<div class="mono">${head}<div>Verdict: <b>${esc(p.verdict)}</b> (${esc(p.conditions_met)}) · Dir: <b>${esc(p.direction)}</b> · Entry <b>${p.entry}</b> · SL <b>${p.stop_loss}</b> · 1:1 TP <b>${p.target_1to1}</b></div><table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Condition</th><th>Status</th></tr></thead><tbody>${checks}</tbody></table></div>`;
    }
    if (fn === 'CONE' && p.best_bracket) {
      const b = p.best_bracket;
      return `<div class="mono">${head}<div>Regime: <b>${esc(p.regime)}</b> · P(up): <b>${(p.p_up * 100).toFixed(1)}%</b> · SNR: <b>${p.signal_to_noise}</b> · VolRatio: <b>${p.vol_ratio}</b> · Action: <b>${esc(p.action)} ${esc(p.recommended_side)}</b> (${esc(p.policy_reason)})</div>${renderKvTableHtml(b)}</div>`;
    }
    if (fn === 'PLAYBOOK' && Array.isArray(p.templates)) {
      const rows = p.templates.map((t) => `<tr><td><b>#${t.rank} ${esc(t.name)}</b></td><td>${esc(t.timeframe)}</td><td>${t.six_month_wr_pct}%</td><td>${t.six_month_pf}</td><td>${t.holdout_pf}</td><td>$${Number(t.six_month_net_usd).toLocaleString()}</td></tr>`).join('');
      return `<div class="mono">${head}<table class="tbl-compact" style="width:100%"><thead><tr><th>Template</th><th>Setup</th><th>6m WR</th><th>6m PF</th><th>OOS PF</th><th>6m Net</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    }
    if (fn === 'OPENTAPE' && Array.isArray(p.catalog)) {
      const rows = p.catalog.map((c) => `<tr><td><b>${esc(c.provider)}</b></td><td>${esc(c.category)}</td><td>${c.keyless ? '<span style="color:#22c55e">FREE $0</span>' : 'API KEY'}</td><td>${esc((c.datasets || []).join(', '))}</td></tr>`).join('');
      return `<div class="mono">${head}<table class="tbl-compact" style="width:100%"><thead><tr><th>Provider</th><th>Category</th><th>Auth</th><th>Datasets</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    }
    return `<div class="mono">${head}${renderKvTableHtml(p)}<pre style="font-size:11px;white-space:pre-wrap;margin-top:6px;max-height:200px;overflow:auto">${esc(JSON.stringify(p, null, 2).slice(0, 2200))}</pre></div>`;
  }

  async function scanPolySplitTrim() {
    showOut('<div class="mono muted">Running 5m Crypto Split-and-Trim Two-Sided Maker Scan + Lag Monitor…</div>');
    try {
      const d = await api('/api/bots-lab/polymarket/split-trim');
      const rows = (d.rounds || []).map((r) => `<tr><td><b>${esc(r.coin)} 5m</b></td><td>${r.mid_up}/${r.mid_down}</td><td>${r.maker_sell_up} + ${r.maker_sell_down} = <b>${r.combined_sell_proceeds}</b></td><td>+${r.edge_bps} bps</td><td>$${r.est_net_usd_per_round}</td><td>$${r.max_unhedged_inventory_usd}</td><td><b>${esc(r.status)}</b></td></tr>`).join('');
      showOut(`<div class="mono"><b>Polymarket 5m Split-and-Trim Maker Scanner</b> · Clip: <b>$${d.clip_usd}</b> · WS Lag Kill-Switch: <b style="color:${d.paused_by_lag_kill_switch ? '#ef4444' : '#22c55e'}">${d.paused_by_lag_kill_switch ? 'PAUSED (>100ms)' : 'CLEAR'}</b><table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Market</th><th>Mid Up/Dn</th><th>Maker Quotes</th><th>Edge</th><th>Est/Rd</th><th>Max Unhedged</th><th>Status</th></tr></thead><tbody>${rows}</tbody></table></div>`);
    } catch (err) {
      showOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
    }
  }

  async function scanPolyTailNo() {
    showOut('<div class="mono muted">Running Far-OTM Weekly Barrier Tail-No Harvester (Student-t Touch Prob)…</div>');
    try {
      const d = await api('/api/bots-lab/polymarket/tail-no');
      const rows = (d.opportunities || []).map((o) => `<tr><td><b>${esc(o.question)}</b></td><td>${(o.no_ask * 100).toFixed(1)}¢</td><td>+${o.yield_if_win_pct}%</td><td>${(o.touch_analysis.p_touch_fat_tail * 100).toFixed(2)}% (z=${o.touch_analysis.z_score})</td><td>${o.decimal_ev.ev_bps} bps</td><td style="color:${o.approved ? '#22c55e' : '#f59e0b'}"><b>${o.approved ? 'APPROVED' : 'SKIP'}</b></td></tr>`).join('');
      showOut(`<div class="mono"><b>Polymarket Weekly Tail-No Harvester (@yaokan + Fat-Tail Touch Gate)</b><table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Market</th><th>NO Ask</th><th>Win Yield</th><th>Fat-Tail P(Touch)</th><th>Decimal EV</th><th>Verdict</th></tr></thead><tbody>${rows}</tbody></table></div>`);
    } catch (err) {
      showOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
    }
  }

  async function scanKronosCone() {
    showOut('<div class="mono muted">Running Kronos 100-Path Probabilistic Cone + OpenTape 6-Strategy Scan (BTC)…</div>');
    try {
      const [cone, ot] = await Promise.all([
        api('/api/bots-lab/crypto-majors/cone/BTC'),
        api('/api/bots-lab/crypto-majors/opentape/BTC'),
      ]);
      const stratRows = (ot.opentape_strategies?.strategies || []).map((s) => `<tr><td><b>${esc(s.name)}</b></td><td>${esc(s.family)}</td><td style="color:${s.signal === 'LONG' ? '#22c55e' : '#94a3b8'}"><b>${esc(s.signal)}</b></td><td>${s.score}</td><td>${esc(s.rule)}</td></tr>`).join('');
      showOut(`<div class="mono"><b>BTCUSDT Kronos 100-Path Cone</b> — Regime: <b>${esc(cone.regime)}</b> · P(up): <b>${(cone.p_up * 100).toFixed(1)}%</b> · SNR: <b>${cone.signal_to_noise}</b> · Action: <b>${esc(cone.action)} ${esc(cone.recommended_side)}</b> · Net EV: <b>${cone.best_bracket?.ev_r_net ?? 0}R</b><br/><b>OpenTape 6 Spot Rules (${ot.opentape_strategies?.long_votes ?? 0}/6 LONG · ${esc(ot.opentape_strategies?.consensus)})</b><table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Strategy</th><th>Family</th><th>Signal</th><th>Score</th><th>Rule</th></tr></thead><tbody>${stratRows}</tbody></table></div>`);
    } catch (err) {
      showOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
    }
  }

  function init() {
    document.getElementById('btn-refresh-bots-lab')?.addEventListener('click', refreshLab);
    document.getElementById('btn-nav-mobile-connect')?.addEventListener('click', () => {
      if (window.switchView) window.switchView('fleet');
      refreshMobileConnectCard(false);
      setTimeout(() => {
        document.getElementById('mobile-connect-card')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 60);
    });
    document.getElementById('btn-connect-new-code')?.addEventListener('click', () => refreshMobileConnectCard(true));
    document.getElementById('btn-connect-refresh')?.addEventListener('click', () => refreshMobileConnectCard(false));
    document.getElementById('btn-connect-start-tunnel')?.addEventListener('click', async () => {
      const pill = document.getElementById('connect-tunnel-pill');
      if (pill) pill.textContent = 'TUNNEL: STARTING…';
      await api('/api/connect/tunnel/start', { method: 'POST' });
      refreshMobileConnectCard(false);
    });
    document.getElementById('btn-save-connect-discovery')?.addEventListener('click', async () => {
      const inp = document.getElementById('cfg-connect-discovery-url');
      const val = (inp && inp.value || '').trim();
      await api('/api/connect/settings', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ discovery_worker_url: val }),
      });
      refreshMobileConnectCard(false);
    });
    document.getElementById('btn-scan-crypto-majors')?.addEventListener('click', () => scanCryptoMajors(false));
    document.getElementById('btn-scan-poly-whales')?.addEventListener('click', () => scanPolymarketWhales(false));
    document.getElementById('btn-scan-memecoins')?.addEventListener('click', () => scanMemecoins(false));
    document.getElementById('btn-scan-pump-stream')?.addEventListener('click', () => scanPumpStream(false));
    document.getElementById('btn-deploy-blueprint')?.addEventListener('click', () => showDeploymentBlueprint(false));
    document.getElementById('btn-start-all-lab')?.addEventListener('click', async () => {
      await api('/api/bots-lab/start-all', { method: 'POST' });
      showOut('<div class="mono" style="color:#22c55e">Started all 7 isolated PAPER bots for overnight operation. Live MT5 EAs untouched.</div>');
      refreshLab();
    });
    document.getElementById('btn-stop-all-lab')?.addEventListener('click', async () => {
      await api('/api/bots-lab/stop-all', { method: 'POST' });
      showOut('<div class="mono">Stopped all isolated PAPER bots.</div>');
      refreshLab();
    });
    document.getElementById('btn-lab-morning')?.addEventListener('click', async () => {
      const m = await api('/api/quant-os/morning-sheet');
      showOut(renderMarkdownHtml(m.markdown || ''));
    });
    document.getElementById('btn-wall-kill')?.addEventListener('click', async () => {
      const res = await api('/api/quant-os/wall/kill', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reason: 'Operator clicked Drop KILL File in Jervis Terminal' }),
      });
      showOut(`<div class="mono" style="color:#f87171"><b>KILL SENTINEL ACTIVE</b>: ${esc(res.kill_file)} — All isolated bots & guarded desks halted.</div>`);
      refreshWall();
    });
    document.getElementById('btn-wall-restart')?.addEventListener('click', async () => {
      await api('/api/quant-os/wall/clear', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirm_phrase: 'RESTART' }),
      });
      showOut('<div class="mono" style="color:#22c55e">KILL sentinel cleared via explicit RESTART confirmation.</div>');
      refreshWall();
    });
    document.getElementById('btn-poly-classify-wallet')?.addEventListener('click', async () => {
      const inp = document.getElementById('poly-follow-wallet-input');
      const w = (inp && inp.value || '').trim();
      if (!w) return;
      showOut(`<div class="mono muted">Running Polymarket behavioral forensics on ${esc(w)}…</div>`);
      try {
        const res = await api(`/api/bots-lab/polymarket/classify/${encodeURIComponent(w)}`);
        const color = res.copy_eligible ? '#22c55e' : '#ef4444';
        showOut(
          `<div class="mono"><b>Wallet Forensics: ${esc(w)}</b> — Archetype: <b style="color:${color}">${esc(res.archetype)}</b> · Copy Eligible: <b>${res.copy_eligible ? 'YES' : 'SKIP'}</b>` +
            (res.reason ? `<div style="margin:4px 0;opacity:.85">${esc(res.reason)}</div>` : '') +
            renderKvTableHtml(res.metrics || res, ['ok', 'wallet', 'archetype', 'copy_eligible', 'reason']) +
            `</div>`
        );
      } catch (err) {
        showOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
      }
    });
    document.getElementById('btn-poly-follow-wallet')?.addEventListener('click', async () => {
      const inp = document.getElementById('poly-follow-wallet-input');
      const w = (inp && inp.value || '').trim();
      if (!w) return;
      const res = await api('/api/bots-lab/polymarket/follow-wallet', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ wallet: w }),
      });
      showOut(`<div class="mono" style="color:#22c55e">Pinned Polymarket wallet <b>${esc(w)}</b>. Followed wallets: ${esc((res.followed_wallets || []).join(', '))}</div>`);
      if (inp) inp.value = '';
    });
    document.getElementById('btn-meme-audit')?.addEventListener('click', async () => {
      const ch = document.getElementById('meme-audit-chain')?.value || 'solana';
      const addr = (document.getElementById('meme-audit-addr')?.value || '').trim();
      if (!addr) return;
      showOut(`<div class="mono muted">Running GoPlus 12-Point Security + Jupiter Slippage Audit on ${esc(ch)}:${esc(addr)}…</div>`);
      try {
        const res = await api(`/api/bots-lab/memecoin/audit/${encodeURIComponent(ch)}/${encodeURIComponent(addr)}`);
        const s = res.security || {};
        const jup = res.jupiter_quote || {};
        const flags = s.flags || s.risk_flags || [];
        showOut(
          `<div class="mono"><b>12-Point Anti-Rug &amp; Jupiter Quote Audit (${esc(ch.toUpperCase())})</b> — Verdict: <b style="color:${s.safe ? '#22c55e' : '#ef4444'}">${s.safe ? 'SAFE' : 'DANGEROUS / BLOCKED'}</b>` +
            renderKvTableHtml({ ...s, jupiter_routable: jup.routable, jupiter_price_impact_pct: jup.price_impact_pct }, ['safe', 'flags', 'risk_flags']) +
            (flags.length ? `<div style="margin-top:6px;color:#f87171">Flags: ${esc(flags.join(' · '))}</div>` : '') +
            `</div>`
        );
      } catch (err) {
        showOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
      }
    });
    document.getElementById('btn-toggle-lab-cfg')?.addEventListener('click', () => {
      document.getElementById('bots-lab-settings-panel')?.classList.toggle('hidden');
    });
    document.getElementById('btn-scan-poly-split')?.addEventListener('click', scanPolySplitTrim);
    document.getElementById('btn-scan-poly-tailno')?.addEventListener('click', scanPolyTailNo);
    document.getElementById('btn-scan-kronos-cone')?.addEventListener('click', scanKronosCone);
    document.getElementById('btn-save-pm-cfg')?.addEventListener('click', async () => {
      const body = {
        max_stake_per_trade_usd: Number(document.getElementById('cfg-pm-stake').value),
        auto_discover_top_n: Number(document.getElementById('cfg-pm-topn').value),
        take_profit_pct: Number(document.getElementById('cfg-pm-tp').value),
        stop_loss_pct: Number(document.getElementById('cfg-pm-sl').value),
        max_slippage_vs_whale_cents: Number(document.getElementById('cfg-pm-slip')?.value || 2.5),
        max_ws_lag_ms: Number(document.getElementById('cfg-pm-lag')?.value || 100),
        execution_mode: document.getElementById('cfg-pm-exec')?.value || 'PASSIVE_MAKER',
      };
      const res = await api('/api/bots-lab/polymarket/config', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const pm = res.polymarket_config || body;
      showOut(`<div class="mono" style="color:#22c55e">Saved Polymarket Pro Bot settings (persisted to SQLite) — Stake: <b>$${pm.max_stake_per_trade_usd}</b> · Top-N: <b>${pm.auto_discover_top_n}</b> · TP/SL: <b>+${pm.take_profit_pct}% / -${pm.stop_loss_pct}%</b> · Max Lag: <b>${pm.max_ws_lag_ms}ms</b> · Mode: <b>${esc(pm.execution_mode)}</b></div>`);
    });
    document.getElementById('btn-save-mm-cfg')?.addEventListener('click', async () => {
      const tps = String(document.getElementById('cfg-mm-tps').value || '80,250').split(',').map(Number);
      const stp = String(document.getElementById('cfg-mm-stops').value || '22,25,25').split(',').map(Number);
      const body = {
        min_liquidity_usd: Number(document.getElementById('cfg-mm-liq').value),
        stake_per_trade_usd: Number(document.getElementById('cfg-mm-stake').value),
        tp1_pct: tps[0] || 80,
        tp2_pct: tps[1] || 250,
        trailing_stop_from_peak_pct: stp[0] || 22,
        hard_stop_loss_pct: stp[1] || 25,
        liquidity_pull_exit_pct: stp[2] || 25,
      };
      const res = await api('/api/bots-lab/memecoin/config', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const mm = res.memecoin_config || body;
      showOut(`<div class="mono" style="color:#22c55e">Saved Memecoin Pro Bot settings — Min Liq: <b>$${Number(mm.min_liquidity_usd || 0).toLocaleString()}</b> · Stake: <b>$${mm.stake_per_trade_usd}</b> · TP1/TP2: <b>+${mm.tp1_pct}% / +${mm.tp2_pct}%</b> · Trail/SL/LiqPull: <b>${mm.trailing_stop_from_peak_pct}% / ${mm.hard_stop_loss_pct}% / ${mm.liquidity_pull_exit_pct}%</b></div>`);
    });
    document.getElementById('btn-save-bybit-demo')?.addEventListener('click', async () => {
      try {
        const body = {
          environment: document.getElementById('cfg-bybit-env')?.value || 'demo',
          leverage: Number(document.getElementById('cfg-bybit-lev')?.value || 2),
          enabled: !!document.getElementById('cfg-bybit-enabled')?.checked,
        };
        const k = (document.getElementById('cfg-bybit-key')?.value || '').trim();
        const s = (document.getElementById('cfg-bybit-secret')?.value || '').trim();
        if (k) body.api_key = k;
        if (s) body.api_secret = s;
        const res = await api('/api/bots-lab/crypto-majors/bybit-demo/config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const bb = res.bybit_demo || {};
        if (document.getElementById('cfg-bybit-key')) document.getElementById('cfg-bybit-key').value = '';
        if (document.getElementById('cfg-bybit-secret')) document.getElementById('cfg-bybit-secret').value = '';
        syncSettingsInputs({ bybit_demo: bb });
        showOut(`<div class="mono" style="color:#22c55e">Saved Bybit ${esc(String(bb.environment || 'demo').toUpperCase())} config (${esc(bb.base_url || '')}) · Key: <b>${esc(bb.api_key_masked || 'none')}</b> · Auto-Execution: <b>${bb.active ? 'ENABLED' : 'PAUSED'}</b> · Leverage: <b>${bb.leverage || 2}×</b></div>`);
      } catch (err) {
        showOut(`<div class="mono" style="color:#f87171">Bybit Demo save failed: ${esc(err.message)}</div>`);
      }
    });
    document.getElementById('btn-test-bybit-demo')?.addEventListener('click', async () => {
      showOut('<div class="mono muted">Testing Bybit Demo V5 authentication &amp; fetching Unified USDT Demo balance…</div>');
      try {
        const res = await api('/api/bots-lab/crypto-majors/bybit-demo/test', { method: 'POST' });
        if (!res.ok) {
          showOut(`<div class="mono" style="color:#f87171"><b>Bybit Demo Connection Failed:</b> ${esc(res.error || 'Unknown error')}</div>`);
          return;
        }
        const b = res.balance || {};
        const posRows = (res.open_positions || [])
          .map((p) => `<tr><td><b>${esc(p.symbol)}</b></td><td>${esc(p.side)}</td><td>${p.size}</td><td>$${Number(p.entry_price || 0).toLocaleString()}</td><td>$${Number(p.stop_loss || 0).toLocaleString()}</td><td style="color:${p.unrealized_pnl_usd >= 0 ? '#22c55e' : '#ef4444'}">$${Number(p.unrealized_pnl_usd || 0).toFixed(2)}</td></tr>`)
          .join('');
        showOut(
          `<div class="mono"><b style="color:#22c55e">Bybit ${esc(String(res.environment || 'demo').toUpperCase())} Connected!</b> (${esc(res.base_url || '')})<br/>` +
            `Demo Equity: <b>$${Number(b.total_equity_usd || 0).toLocaleString()}</b> · Available: <b>$${Number(b.available_balance_usd || 0).toLocaleString()}</b> · Open Positions: <b>${res.open_positions_count || 0}</b>` +
            (posRows ? `<table class="tbl-compact" style="margin-top:6px;width:100%"><thead><tr><th>Symbol</th><th>Side</th><th>Size</th><th>Entry</th><th>Stop Loss</th><th>Unrl PnL</th></tr></thead><tbody>${posRows}</tbody></table>` : '') +
            `</div>`
        );
      } catch (err) {
        showOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
      }
    });
    document.getElementById('btn-clear-bybit-demo')?.addEventListener('click', async () => {
      const res = await api('/api/bots-lab/crypto-majors/bybit-demo', { method: 'DELETE' });
      syncSettingsInputs({ bybit_demo: res.bybit_demo || {} });
      showOut('<div class="mono">Cleared Bybit Demo credentials. Crypto Majors Pro Bot reverted to local PAPER mode.</div>');
    });

    const cmdForm = document.getElementById('terminal-cmd-form');
    if (cmdForm) {
      cmdForm.addEventListener(
        'submit',
        (ev) => {
          const val = document.getElementById('terminal-cmd-input')?.value || '';
          const first = val.trim().toUpperCase().split(/\s+/)[0];
          const second = val.trim().toUpperCase().split(/\s+/)[1] || '';
          const known = ['BOTSLAB', 'LAB', 'MAJORS', 'CRYPTOBOT', 'FUNDARB', 'PMBOT', 'POLYBOT', 'WHALES', 'MEME', 'MEMEBOT', 'PUMP', 'PUMPSTREAM', 'DEPLOY', 'BLUEPRINT', 'CONNECT', 'PAIR', 'MOBILE', 'COT', 'VIXC', 'VRP', 'FUND', 'FUNDING', '13F', 'WALL', 'MORN', 'MORNING', 'VELA', 'MON', 'MONITOR', 'BOOK', 'BIG', 'VAP', 'HVT', 'BETA', 'SEAG', 'CALC', 'OVOL', 'VOLSURF', 'OPENTAPE', 'TAPE', 'PIT', 'STERLING', 'PROP', 'VCP', 'LRL', 'IFVG', 'CONE', 'KRONOS', 'ANALOG', 'PLAYBOOK', 'ORB', 'LAYOUT'];
          const knownSecond = ['FIB', 'RENKO', 'ATM', 'TEACH', 'EXAM', 'BOOK', 'BIG', 'VAP', 'HVT', 'BETA', 'SEAG', 'CALC', 'OVOL', 'VOLSURF', 'LRL', 'IFVG', 'CONE', 'KRONOS', 'ANALOG'];
          if (known.includes(first) || knownSecond.includes(second)) {
            ev.preventDefault();
            ev.stopImmediatePropagation();
            handleCustomTerminalCommand(val);
          }
        },
        true
      );
    }
    document.querySelectorAll('#terminal-cmd-chips .cmd-chip').forEach((chip) => {
      const cmd = (chip.dataset.cmd || '').toUpperCase();
      if (['BOTSLAB', 'MAJORS', 'PMBOT', 'MEME', 'PUMP', 'DEPLOY', 'CONNECT', 'COT', 'VIXC', 'FUND', 'WALL', 'MORN', 'VELA'].includes(cmd)) {
        chip.addEventListener(
          'click',
          (ev) => {
            ev.preventDefault();
            ev.stopImmediatePropagation();
            handleCustomTerminalCommand(cmd);
          },
          true
        );
      }
    });

    if (document.getElementById('bots-lab-grid')) {
      refreshLab();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
