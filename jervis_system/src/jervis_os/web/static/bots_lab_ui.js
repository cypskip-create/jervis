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
          showOut(`<pre class="mono" style="white-space:pre-wrap;margin:0;font-size:11px">${esc(JSON.stringify(res.cycle || res, null, 2).slice(0, 3500))}</pre>`);
          refreshLab();
        } catch (err) {
          showOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
        }
      });
    });
  }

  async function refreshLab() {
    refreshWall();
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
      showTerminalOut('<div class="mono muted">Generating Jervis Connect mobile pairing ticket…</div>');
      try {
        const [st, tk] = await Promise.all([
          api('/api/connect/status'),
          api('/api/connect/pair/create', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }),
        ]);
        const routes = (st.routes || []).map((r) => `<li><b>${esc(r.label)}</b>: <code>${esc(r.url)}/mobile/</code></li>`).join('');
        const devs = (st.devices || []).map((d) => {
          const act = d.status === 'PENDING_APPROVAL'
            ? `<button class="btn-chip" data-connect-approve="${esc(d.device_id)}" style="background:#346bf1;color:#fff;padding:2px 8px;border-radius:999px;border:none;cursor:pointer">Approve</button>`
            : d.status === 'ACTIVE'
              ? `<button class="btn-chip" data-connect-revoke="${esc(d.device_id)}" style="background:#301214;color:#ff6467;padding:2px 8px;border-radius:999px;border:1px solid rgba(251,65,74,0.32);cursor:pointer">Revoke</button>`
              : '—';
          return `<tr><td>${esc(d.device_name)}</td><td>${esc(d.platform)}</td><td><b>${esc(d.status)}</b></td><td>${esc(d.last_ip || '—')}</td><td>${act}</td></tr>`;
        }).join('');
        showTerminalOut(
          `<div class="mono"><b>Jervis Connect — Mobile Remote Gateway</b> · Host: <b>${esc(st.host_name)}</b>
            <div style="display:flex;gap:14px;align-items:center;margin:8px 0;padding:10px;border:1px solid var(--border);border-radius:10px">
              <img src="${esc(tk.qr_svg_url)}" alt="Scan QR" style="width:120px;height:120px;background:#fff;border-radius:8px;padding:4px" onerror="this.style.display='none'" />
              <div>
                <div style="font-size:11px;opacity:.7">6-DIGIT PAIR CODE (10 MIN)</div>
                <div style="font-size:24px;font-weight:700;letter-spacing:3px;color:#4b7cf3;margin:2px 0 6px">${esc(tk.display_code || tk.code)}</div>
                <div style="font-size:12px">1-Tap Link: <a href="${esc(tk.mobile_web_url)}" target="_blank">${esc(tk.mobile_web_url)}</a></div>
                <div style="font-size:11px;opacity:.7;margin-top:4px">Scan QR with iPhone Camera to connect instantly, or type the 6 digits.</div>
              </div>
            </div>
            <ul style="margin:4px 0 8px 18px">${routes}</ul>
            <table class="tbl-compact" style="width:100%"><thead><tr><th>Device</th><th>Platform</th><th>Status</th><th>Last IP</th><th>Action</th></tr></thead><tbody>${devs || '<tr><td colspan="5">No paired phones yet — scan QR or tap Request Access on your phone.</td></tr>'}</tbody></table>
          </div>`
        );
        document.querySelectorAll('[data-connect-approve]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            await api(`/api/connect/devices/${encodeURIComponent(btn.dataset.connectApprove)}/approve`, { method: 'POST' });
            handleTerminalCommand('CONNECT');
          });
        });
        document.querySelectorAll('[data-connect-revoke]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            await api(`/api/connect/devices/${encodeURIComponent(btn.dataset.connectRevoke)}/revoke`, { method: 'POST' });
            handleTerminalCommand('CONNECT');
          });
        });
      } catch (err) {
        showTerminalOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
      }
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
      showTerminalOut(`<pre class="mono" style="white-space:pre-wrap;margin:0;font-size:11.5px">${esc(JSON.stringify(w, null, 2))}</pre>`);
      return true;
    }
    if (fn === 'MORN' || fn === 'MORNING') {
      const m = await api('/api/quant-os/morning-sheet');
      showTerminalOut(`<pre class="mono" style="white-space:pre-wrap;margin:0;font-size:11.5px">${esc(m.markdown)}</pre>`);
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

  function init() {
    document.getElementById('btn-refresh-bots-lab')?.addEventListener('click', refreshLab);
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
      showOut(`<pre class="mono" style="white-space:pre-wrap;margin:0;font-size:11.5px">${esc(m.markdown)}</pre>`);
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
        showOut(`<div class="mono"><b>Wallet Forensics: ${esc(w)}</b> — Archetype: <b style="color:${color}">${esc(res.archetype)}</b> (Copy Eligible: ${res.copy_eligible})<pre style="margin:6px 0 0;font-size:11px">${esc(JSON.stringify(res, null, 2))}</pre></div>`);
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
        showOut(
          `<div class="mono"><b>12-Point Anti-Rug &amp; Jupiter Quote Audit (${esc(ch.toUpperCase())})</b> — Verdict: <b style="color:${s.safe ? '#22c55e' : '#ef4444'}">${s.safe ? 'SAFE' : 'DANGEROUS / BLOCKED'}</b><pre style="margin:6px 0 0;font-size:11px">${esc(JSON.stringify(res, null, 2))}</pre></div>`
        );
      } catch (err) {
        showOut(`<div class="mono" style="color:#f87171">${esc(err.message)}</div>`);
      }
    });
    document.getElementById('btn-toggle-lab-cfg')?.addEventListener('click', () => {
      document.getElementById('bots-lab-settings-panel')?.classList.toggle('hidden');
    });
    document.getElementById('btn-save-pm-cfg')?.addEventListener('click', async () => {
      const body = {
        max_stake_per_trade_usd: Number(document.getElementById('cfg-pm-stake').value),
        auto_discover_top_n: Number(document.getElementById('cfg-pm-topn').value),
        take_profit_pct: Number(document.getElementById('cfg-pm-tp').value),
        stop_loss_pct: Number(document.getElementById('cfg-pm-sl').value),
        max_slippage_vs_whale_cents: Number(document.getElementById('cfg-pm-slip')?.value || 2.5),
        execution_mode: document.getElementById('cfg-pm-exec')?.value || 'PASSIVE_MAKER',
      };
      const res = await api('/api/bots-lab/polymarket/config', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      showOut(`<div class="mono" style="color:#22c55e">Saved Polymarket Pro Bot settings: ${esc(JSON.stringify(res.polymarket_config))}</div>`);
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
      showOut(`<div class="mono" style="color:#22c55e">Saved Memecoin Pro Bot settings: ${esc(JSON.stringify(res.memecoin_config))}</div>`);
    });

    const cmdForm = document.getElementById('terminal-cmd-form');
    if (cmdForm) {
      cmdForm.addEventListener(
        'submit',
        (ev) => {
          const val = document.getElementById('terminal-cmd-input')?.value || '';
          const first = val.trim().toUpperCase().split(/\s+/)[0];
          const second = val.trim().toUpperCase().split(/\s+/)[1] || '';
          const known = ['BOTSLAB', 'LAB', 'MAJORS', 'CRYPTOBOT', 'FUNDARB', 'PMBOT', 'POLYBOT', 'WHALES', 'MEME', 'MEMEBOT', 'PUMP', 'PUMPSTREAM', 'DEPLOY', 'BLUEPRINT', 'CONNECT', 'PAIR', 'MOBILE', 'COT', 'VIXC', 'VRP', 'FUND', 'FUNDING', '13F', 'WALL', 'MORN', 'MORNING', 'VELA'];
          if (known.includes(first) || ['FIB', 'RENKO', 'ATM', 'TEACH', 'EXAM'].includes(second)) {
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
