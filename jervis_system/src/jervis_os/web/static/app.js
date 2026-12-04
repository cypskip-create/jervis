/* Jervis Autonomous Trading OS v2 — Unified Glass-Box Observatory & Auto-Journaling Client */
(() => {
  "use strict";

  const state = {
    live: null,
    terminalHome: null,
    analytics: null,
    trades: [],
    calendar: null,
    view: "dashboard",
    botScope: localStorage.getItem("jervis_bot_scope") || "all",
    unit: localStorage.getItem("jervis_unit") || "$",
    privacy: localStorage.getItem("jervis_privacy") === "1",
    chartMode: "cum_pnl",
    journalMode: "calendar",
    calYear: new Date().getUTCFullYear(),
    calMonth: new Date().getUTCMonth() + 1,
    isChartDragging: false,
    dragStartIdx: null,
    dragEndIdx: null,
    activeClosePos: null,
    lastContagion: null,
    marketCharts: {
      fx: { sym: "EURUSD", data: null },
      crypto: { sym: "BTCUSDT", data: null },
      stock: { sym: "NAS100", data: null },
    },
  };

  const BOT_LABELS = {
    forex_core: "Forex & Gold",
    nasdaq_core: "NASDAQ-100",
    forex_scalper: "Jarvis Scalper",
    manual: "Manual",
    crypto_desk: "Crypto Desk",
    equities_desk: "US Equities",
  };
  const fmtBot = (id) => BOT_LABELS[id] || id;
  function fmtHold(sec) {
    const s = Math.max(0, Number(sec || 0));
    if (s < 60) return `${Math.round(s)}s`;
    const m = Math.floor(s / 60);
    if (m < 60) return `${m}m`;
    const h = Math.floor(m / 60);
    const rem = m % 60;
    return h < 24 ? `${h}h ${rem}m` : `${Math.floor(h / 24)}d ${h % 24}h`;
  }

  const $ = (id) => document.getElementById(id);
  const esc = (s) =>
    String(s ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");

  function toast(msg) {
    const c = $("toast-container");
    if (!c) return;
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    c.appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const j = await res.json();
        detail = j.detail || detail;
      } catch (_) {}
      throw new Error(detail);
    }
    return res.json();
  }

  function fmtMoney(v, signed = false) {
    if (state.privacy) return "•••••";
    const num = Number(v || 0);
    const sign = signed ? (num > 0 ? "+" : num < 0 ? "-" : "") : num < 0 ? "-" : "";
    return `${sign}$${Math.abs(num).toLocaleString(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  }

  function fmtUnit(usdVal, rVal, initBal = 100000, signed = true) {
    if (state.unit === "R") {
      const n = Number(rVal || 0);
      return `${signed && n > 0 ? "+" : ""}${n.toFixed(2)}R`;
    }
    if (state.unit === "%") {
      const pct = (Number(usdVal || 0) / Math.max(1, initBal)) * 100;
      return `${signed && pct > 0 ? "+" : ""}${pct.toFixed(2)}%`;
    }
    return fmtMoney(usdVal, signed);
  }

  function clsSign(v) {
    const n = Number(v || 0);
    return n > 0.001 ? "pos" : n < -0.001 ? "neg" : "muted";
  }

  // ---- Two-State Theme Toggle synced with [data-theme] & <meta name="color-scheme"> ----
  function getRenderedScheme() {
    const attr = document.documentElement.getAttribute("data-theme");
    if (attr === "light" || attr === "dark") return attr;
    return "dark";
  }

  function toggleTheme() {
    const target = getRenderedScheme() === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", target);
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.content = target;
    try {
      localStorage.setItem("color-scheme", target);
    } catch (_) {}
    renderPerfChart();
  }

  // ---- Modern Web Guidance: Progressive fallback for <dialog closedby="any"> ----
  function installDialogLightDismissFallback() {
    if ("closedBy" in HTMLDialogElement.prototype) return;
    const outside = (e, dlg) => {
      const r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    document.querySelectorAll('dialog[closedby="any"]').forEach((dlg) => {
      let pressedOutside = false;
      dlg.addEventListener("pointerdown", (e) => {
        pressedOutside = outside(e, dlg);
      });
      dlg.addEventListener("pointerup", (e) => {
        if (pressedOutside && outside(e, dlg)) dlg.close();
      });
    });
  }

  // ---- Data Sync ----
  async function refreshObservatoryData() {
    try {
      const scope = encodeURIComponent(state.botScope);
      const incShadow = $("tl-shadow") && $("tl-shadow").checked ? "true" : "false";
      const q = encodeURIComponent(($("tl-search")?.value || "").trim());
      const sym = encodeURIComponent($("tl-symbol")?.value || "all");
      const out = encodeURIComponent($("tl-outcome")?.value || "");
      const dir = encodeURIComponent($("tl-direction")?.value || "");

      const [anRes, trRes, calRes, homeRes] = await Promise.all([
        api(`/api/observatory/analytics?bot=${scope}&include_shadow=${incShadow}`),
        api(
          `/api/observatory/trades?bot=${scope}&symbol=${sym}&outcome=${out}&direction=${dir}&search=${q}&include_shadow=${incShadow}&limit=500`
        ),
        api(`/api/observatory/calendar?bot=${scope}&year=${state.calYear}&month=${state.calMonth}`),
        api("/api/terminal/home"),
      ]);
      state.analytics = anRes.analytics;
      state.trades = trRes.trades || [];
      state.calendar = calRes.calendar;
      state.terminalHome = homeRes.home;
      renderTerminalHome();
      renderAllAnalyticsViews();
    } catch (err) {
      console.error("Observatory fetch error:", err);
    }
  }

  async function refreshAll() {
    try {
      const live = await api("/api/state");
      state.live = live;
      renderLiveState();
      await refreshObservatoryData();
    } catch (err) {
      toast(`Sync failed: ${err.message}`);
    }
  }

  // ---- Live SSE Stream ----
  function connectSSE() {
    const es = new EventSource("/api/stream");
    const onStateEvent = (ev) => {
      try {
        const snap = JSON.parse(ev.data);
        state.live = snap;
        if (!state.isChartDragging) {
          renderLiveState();
        }
      } catch (_) {}
    };
    es.addEventListener("state", onStateEvent);
    es.onmessage = onStateEvent;
    es.onerror = () => {
      if ($("conn-dot")) $("conn-dot").className = "dot amber";
      if ($("conn-label")) $("conn-label").textContent = "Reconnecting…";
    };
  }

  // ---- Render Live State (Topbar, Open Positions, Autopilot, Fleet) ----
  function renderLiveState() {
    const s = state.live;
    if (!s) return;
    const acct = s.account || {};
    const sys = s.system || {};
    const ap = s.autopilot?.status || {};
    const exc = s.exceptions || {};
    const health = s.health || {};

    // Sidebar brand subtitle & footer (clean, zero sandbox/demo clutter)
    const brokerTxt = acct.broker_server
      ? `${acct.broker_server} · #${acct.account_login || acct.account_id}`
      : `${acct.account_id || "MT5"}`;
    if ($("sidebar-broker-meta")) $("sidebar-broker-meta").textContent = brokerTxt;
    if ($("conn-dot")) {
      $("conn-dot").className = "dot " + (acct.connected ? "green" : "red");
    }
    if ($("conn-label")) {
      $("conn-label").textContent = acct.connected ? "MT5 Connected" : "MT5 Offline";
    }
    if ($("sidebar-acct-summary")) {
      $("sidebar-acct-summary").textContent = `${fmtMoney(acct.equity, false)} Eq`;
    }
    if ($("open-equity-summary")) {
      $("open-equity-summary").textContent = `Equity ${fmtMoney(acct.equity, false)}`;
    }

    // Topbar Autopilot Pill
    const p0 = Number(exc.open_p0_count || 0);
    const openExc = Number(exc.open_total || 0);
    const pill = $("autopilot-pill");
    const pillDot = $("ap-pill-dot");
    const pillTxt = $("ap-pill-text");
    if (p0 > 0) {
      pill.className = "ap-pill crit";
      pillDot.className = "dot red";
      pillTxt.textContent = `P0 · ${p0}`;
      $("p0-banner").classList.remove("hidden");
      $("p0-banner-text").textContent = `${p0} P0 Critical Escalation(s) require immediate human review.`;
    } else if (!ap.enabled || sys.mode !== "RUNNING") {
      pill.className = "ap-pill warn";
      pillDot.className = "dot amber";
      pillTxt.textContent = `${sys.mode || "PAUSED"}`;
      $("p0-banner").classList.add("hidden");
    } else {
      pill.className = "ap-pill ok";
      pillDot.className = "dot green";
      pillTxt.textContent = openExc > 0 ? `Autopilot · ${openExc}` : "Autopilot";
      $("p0-banner").classList.add("hidden");
    }

    const badge = $("nav-exc-badge");
    if (badge) {
      if (openExc > 0) {
        badge.textContent = String(openExc);
        badge.classList.remove("hidden");
      } else {
        badge.classList.add("hidden");
      }
    }

    const modePill = $("system-mode-pill");
    if (modePill) {
      modePill.textContent =
        sys.halt_reason && sys.halt_reason !== "NONE"
          ? `${sys.mode} (${sys.halt_reason})`
          : sys.mode || "RUNNING";
    }
    if ($("regime-pill")) $("regime-pill").textContent = `REGIME: ${s.intelligence?.portfolio_regime || "UNKNOWN"}`;
    if ($("open-risk-pill")) $("open-risk-pill").textContent = `Risk ${(health.exposure?.total_open_risk_pct ?? 0).toFixed(2)}%`;
    if ($("throttle-pill")) $("throttle-pill").textContent = `${(health.throttle?.multiplier ?? 1).toFixed(2)}x`;

    renderOpenPositions(s.positions || []);
    renderAutopilotView(s);
    renderFleetView(s);
  }

  function renderOpenPositions(positions) {
    const tbody = $("open-positions-body");
    if (!tbody) return;
    const filtered =
      state.botScope === "all"
        ? positions
        : positions.filter((p) => p.bot_id === state.botScope);
    if ($("open-pos-badge")) $("open-pos-badge").textContent = String(filtered.length);
    if (!filtered.length) {
      tbody.innerHTML = `<tr><td colspan="15" class="muted" style="text-align:center;padding:22px">No open positions.</td></tr>`;
      return;
    }
    const nowMs = Date.now();
    tbody.innerHTML = filtered
      .map((p) => {
        const prog = p.progress_pct != null ? Number(p.progress_pct) : 0;
        const barW = Math.min(100, Math.abs(prog));
        const barCol = prog >= 0 ? "var(--pos)" : "var(--neg)";
        const slCell = p.has_stop_loss
          ? `<span class="mono">${p.stop_loss}</span>`
          : `<span class="pill red">NO SL</span>`;
        const openMs = Date.parse(p.open_time || "");
        const holdStr = Number.isFinite(openMs) ? fmtHold((nowMs - openMs) / 1000) : "—";
        return `<tr>
          <td class="mono">${esc(p.position_id)}</td>
          <td>${esc(fmtBot(p.bot_id))}</td>
          <td><strong>${esc(p.canonical_symbol)}</strong></td>
          <td><span class="tag-plain ${p.direction === "BUY" ? "green" : "red"}">${esc(p.direction)}</span></td>
          <td class="num mono">${p.quantity}</td>
          <td class="num mono">${p.entry_price}</td>
          <td class="num mono">${p.current_price}</td>
          <td class="num">${slCell}</td>
          <td class="num mono">${p.take_profit || "—"}</td>
          <td><div class="prog-track" title="${prog.toFixed(1)}%"><div class="prog-fill" style="width:${barW}%;background:${barCol}"></div></div></td>
          <td class="num mono muted">${holdStr}</td>
          <td class="num mono ${clsSign(p.unrealized_pnl)}">${fmtMoney(p.unrealized_pnl, true)}</td>
          <td><span class="pill">${esc(p.confidence_grade || "—")}</span></td>
          <td class="muted">${esc((p.entry_reason || p.comment || "").slice(0, 34))}</td>
          <td class="num"><button type="button" class="btn-danger btn-close-pos" data-pid="${esc(p.position_id)}">Close</button></td>
        </tr>`;
      })
      .join("");

    tbody.querySelectorAll(".btn-close-pos").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.getAttribute("data-pid");
        const pos = filtered.find((x) => x.position_id === pid);
        if (pos) openClosePositionModal(pos);
      });
    });
  }

  function renderMarketChart(svgId, headId, pack) {
    const svg = $(svgId);
    const head = $(headId);
    if (!svg || !pack) return;
    const q = pack.quote || {};
    const bars = pack.bars || [];
    const sym = pack.symbol || q.symbol || "—";
    const chgPct = Number(q.change_pct || 0);
    const px = Number(q.price || (bars.length ? bars[bars.length - 1].close : 0));
    const digs = Number(q.digits != null ? q.digits : px >= 100 ? 2 : 4);
    const curPrefix = q.currency === "KES" ? "KES " : q.market === "CRYPTO" ? "$" : "";

    const renderHead = (val, pct, label) => {
      if (!head) return;
      head.innerHTML = `
        <span><strong>${esc(sym)}</strong> <span class="muted">${esc(label || "")}</span></span>
        <span class="mono"><strong>${curPrefix}${Number(val).toLocaleString(undefined, { minimumFractionDigits: digs, maximumFractionDigits: digs })}</strong> <span class="${clsSign(pct)}">${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%</span></span>
      `;
    };
    renderHead(px, chgPct, q.name || "");

    const wrap = svg.parentElement;
    const w = Math.max(240, (wrap && wrap.clientWidth) || 320);
    const h = 142;
    const pad = { l: 48, r: 8, t: 10, b: 18 };
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);

    if (bars.length < 2) {
      svg.innerHTML = `<text x="${w / 2}" y="${h / 2}" text-anchor="middle" fill="var(--muted)" font-size="11">Loading chart…</text>`;
      return;
    }

    const closes = bars.map((b) => Number(b.close));
    let minV = Math.min(...closes);
    let maxV = Math.max(...closes);
    if (Math.abs(maxV - minV) < 1e-9) {
      minV *= 0.999;
      maxV *= 1.001;
    }
    const iw = w - pad.l - pad.r;
    const ih = h - pad.t - pad.b;
    const xAt = (i) => pad.l + (i / (closes.length - 1)) * iw;
    const yAt = (v) => pad.t + ((maxV - v) / (maxV - minV)) * ih;

    const isUp = closes[closes.length - 1] >= closes[0];
    const stroke = isUp ? "var(--pos)" : "var(--neg)";
    const gid = `grad_${svgId}`;

    let body = `<defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${stroke}" stop-opacity="0.22"/><stop offset="100%" stop-color="${stroke}" stop-opacity="0.01"/></linearGradient></defs>`;
    for (let g = 0; g <= 2; g++) {
      const gv = minV + ((maxV - minV) * g) / 2;
      const gy = yAt(gv);
      body += `<line x1="${pad.l}" y1="${gy}" x2="${w - pad.r}" y2="${gy}" stroke="var(--border)" stroke-dasharray="2,2" />`;
      body += `<text x="${pad.l - 5}" y="${gy + 3}" text-anchor="end" fill="var(--muted)" font-size="9.5">${gv.toFixed(digs > 2 ? 3 : 1)}</text>`;
    }
    const pts = closes.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
    const baseY = h - pad.b;
    body += `<polygon points="${pad.l},${baseY} ${pts} ${xAt(closes.length - 1).toFixed(1)},${baseY}" fill="url(#${gid})" />`;
    body += `<polyline points="${pts}" fill="none" stroke="${stroke}" stroke-width="1.6" stroke-linejoin="round" />`;
    body += `<line class="mc-vl" x1="0" y1="${pad.t}" x2="0" y2="${baseY}" stroke="var(--text-dim)" stroke-dasharray="2,2" visibility="hidden" />`;
    body += `<circle class="mc-dot" cx="0" cy="0" r="3" fill="${stroke}" visibility="hidden" />`;
    svg.innerHTML = body;

    svg.onpointermove = (e) => {
      const rect = svg.getBoundingClientRect();
      const rel = Math.max(0, Math.min(iw, e.clientX - rect.left - pad.l));
      const idx = Math.max(0, Math.min(bars.length - 1, Math.round((rel / Math.max(iw, 1)) * (bars.length - 1))));
      const cx = xAt(idx);
      const cy = yAt(closes[idx]);
      const vl = svg.querySelector(".mc-vl");
      const dt = svg.querySelector(".mc-dot");
      if (vl) { vl.setAttribute("x1", cx); vl.setAttribute("x2", cx); vl.setAttribute("visibility", "visible"); }
      if (dt) { dt.setAttribute("cx", cx); dt.setAttribute("cy", cy); dt.setAttribute("visibility", "visible"); }
      const b = bars[idx];
      const tsStr = b.ts > 1e8 ? new Date(b.ts * 1000).toISOString().slice(5, 16).replace("T", " ") : `Bar ${idx + 1}`;
      const barPct = closes[0] ? ((closes[idx] - closes[0]) / closes[0]) * 100 : chgPct;
      renderHead(closes[idx], barPct, tsStr);
    };
    svg.onpointerleave = () => {
      const vl = svg.querySelector(".mc-vl");
      const dt = svg.querySelector(".mc-dot");
      if (vl) vl.setAttribute("visibility", "hidden");
      if (dt) dt.setAttribute("visibility", "hidden");
      renderHead(px, chgPct, q.name || "");
    };
  }

  async function loadMarketChart(bucket, sym) {
    state.marketCharts[bucket].sym = sym;
    const map = {
      fx: ["fx-chart-svg", "fx-chart-head", "fx-chart-tabs"],
      crypto: ["crypto-chart-svg", "crypto-chart-head", "crypto-chart-tabs"],
      stock: ["stock-chart-svg", "stock-chart-head", "stock-chart-tabs"],
    };
    const [svgId, headId, tabsId] = map[bucket];
    document.querySelectorAll(`#${tabsId} .mkt-tab`).forEach((b) =>
      b.classList.toggle("active", b.getAttribute("data-sym") === sym)
    );
    try {
      const res = await api(`/api/terminal/chart/${encodeURIComponent(sym)}?count=60`);
      state.marketCharts[bucket].data = res;
      renderMarketChart(svgId, headId, res);
    } catch (err) {
      toast(err.message);
    }
  }

  function renderAllMarketCharts() {
    if (state.marketCharts.fx.data) renderMarketChart("fx-chart-svg", "fx-chart-head", state.marketCharts.fx.data);
    if (state.marketCharts.crypto.data) renderMarketChart("crypto-chart-svg", "crypto-chart-head", state.marketCharts.crypto.data);
    if (state.marketCharts.stock.data) renderMarketChart("stock-chart-svg", "stock-chart-head", state.marketCharts.stock.data);
  }

  function renderTerminalHome() {
    const h = state.terminalHome;
    if (!h) return;
    const b = h.bots_summary || {};
    const m = h.markets || {};
    const ps = h.portfolio_summary || {};
    const pr = h.portfolio_risk || {};
    const mc = h.market_charts || {};

    if (!state.marketCharts.fx.data && mc.forex) state.marketCharts.fx.data = mc.forex;
    if (!state.marketCharts.crypto.data && mc.crypto) state.marketCharts.crypto.data = mc.crypto;
    if (!state.marketCharts.stock.data && mc.stocks) state.marketCharts.stock.data = mc.stocks;
    renderAllMarketCharts();

    // 1. Deep Institutional Intelligence behind Bloomberg (Macro, Carry, Vol Cones, HRP/MCTR, Alpha, NLP Pulse)
    const di = h.deep_intelligence || {};
    const mac = di.macro_and_carry || {};
    const hrp = di.hrp_and_mctr || {};
    const nlp = di.news_sentiment_pulse || {};
    if ($("obs-macro-ribbon")) {
      const riskScore = Number(mac.risk_score ?? 0);
      const riskCls = riskScore >= 15 ? "pos" : riskScore <= -15 ? "neg" : "";
      const usCurve = Number(mac.us_2s10s_spread_bps ?? 0);
      const cbkReal = Number(mac.cbk_real_rate_pct ?? 0);
      const avgCorr = Number(hrp.avg_pairwise_correlation ?? 0);
      const nlpChips = ["FOREX", "CRYPTO", "NSE_KENYA", "MACRO"]
        .map((k) => {
          const v = nlp[k] || { bias: "NEUTRAL" };
          const c = v.bias === "BULLISH" ? "pos" : v.bias === "BEARISH" ? "neg" : "muted";
          return `<span class="${c}">${k.replace("_KENYA", "")}: ${v.bias.slice(0, 4)}</span>`;
        })
        .join(" · ");
      $("obs-macro-ribbon").innerHTML = `
        <div class="kpi-cell">
          <div class="kpi-label">Macro Risk Regime</div>
          <div class="kpi-val ${riskCls}">${esc(mac.risk_regime || "NEUTRAL")}</div>
          <div class="kpi-sub">Composite Score ${riskScore >= 0 ? "+" : ""}${riskScore} / 100</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-label">US 2s10s Yield Curve</div>
          <div class="kpi-val ${usCurve < 0 ? "neg" : "pos"}">${usCurve >= 0 ? "+" : ""}${usCurve.toFixed(0)} bps</div>
          <div class="kpi-sub">${esc(mac.us_curve_regime || "NORMAL")} · US10Y ${mac.us10y_pct ?? "—"}%</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-label">CBK Real Rate (Kenya)</div>
          <div class="kpi-val pos">${cbkReal >= 0 ? "+" : ""}${cbkReal.toFixed(2)}%</div>
          <div class="kpi-sub">CBR ${mac.cbk_cbr_pct ?? "—"}% · 364d-91d ${(mac.kenya_tbill_slope_bps ?? 0)} bps</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-label">Contagion Barometer</div>
          <div class="kpi-val ${hrp.contagion_warning ? "neg" : "pos"}">${avgCorr.toFixed(3)}</div>
          <div class="kpi-sub">${hrp.contagion_warning ? "HIGH CORRELATION ALERT" : "Diversified"} · Port Vol ${hrp.portfolio_annualized_vol_pct ?? "—"}%</div>
        </div>
        <div class="kpi-cell">
          <div class="kpi-label">News NLP Sentiment Pulse</div>
          <div class="kpi-val" style="font-size:12px;line-height:1.45">${nlpChips}</div>
          <div class="kpi-sub">Live headline polarity across 4 desks</div>
        </div>
      `;
    }

    if ($("obs-alpha-signals")) {
      const sigs = di.signals || [];
      $("obs-alpha-signals").innerHTML = sigs.length
        ? sigs
            .slice(0, 5)
            .map(
              (sg) => `<div class="item-card">
                <div class="item-head">
                  <span><span class="pill ${sg.conviction === "HIGH" ? "green" : "amber"}">${esc(sg.type)}</span> <strong>${esc(sg.symbol)}</strong></span>
                  <span class="muted">${esc(sg.market)}</span>
                </div>
                <div class="muted">${esc(sg.detail)}</div>
              </div>`
            )
            .join("")
        : `<div class="muted">No active cross-asset anomalies detected.</div>`;
    }

    if ($("obs-vol-cones-body")) {
      const cones = (di.volatility_cones || []).slice(0, 8);
      $("obs-vol-cones-body").innerHTML = cones
        .map(
          (c) => `<tr class="clickable-row" data-tk="${esc(c.symbol)}">
            <td><strong>${esc(c.symbol)}</strong></td>
            <td class="num mono">${c.vol_10_pct}%</td>
            <td class="num mono">${c.vol_60_pct}%</td>
            <td class="num mono">${c.percentile_rank}%</td>
            <td class="num mono ${Math.abs(c.price_z_score) >= 2 ? "warn" : ""}">${c.price_z_score >= 0 ? "+" : ""}${c.price_z_score}σ</td>
            <td>${c.squeeze_active ? '<span class="pill green">SQUEEZE</span>' : `<span class="muted">${esc(c.vol_regime)}</span>`}</td>
          </tr>`
        )
        .join("");
    }

    if ($("obs-hrp-body")) {
      const allocs = (hrp.allocations || []).slice(0, 8);
      $("obs-hrp-body").innerHTML = allocs
        .map(
          (a) => `<tr class="clickable-row" data-tk="${esc(a.symbol)}">
            <td><strong>${esc(a.symbol)}</strong></td>
            <td class="num mono">${a.hrp_weight_pct}%</td>
            <td class="num mono">${a.risk_contribution_pct}%</td>
            <td class="num mono">${a.mctr_bps}</td>
            <td class="num mono muted">${a.annualized_vol_pct}%</td>
          </tr>`
        )
        .join("");
    }

    if ($("obs-carry-body")) {
      const carries = (mac.fx_carry_rankings || []).slice(0, 6);
      $("obs-carry-body").innerHTML = carries
        .map(
          (r) => `<tr class="clickable-row" data-tk="${esc(r.pair)}">
            <td><strong>${esc(r.pair)}</strong></td>
            <td class="num mono ${clsSign(r.carry_spread_pct)}">${r.carry_spread_pct >= 0 ? "+" : ""}${r.carry_spread_pct}%</td>
            <td><span class="tag-plain ${r.favored_direction === "LONG" || r.favored_direction === "BUY" ? "green" : r.favored_direction === "SHORT" || r.favored_direction === "SELL" ? "red" : ""}">${esc(r.favored_direction)}</span></td>
            <td class="num mono ${clsSign(r.change_pct)}">${r.change_pct >= 0 ? "+" : ""}${r.change_pct}%</td>
          </tr>`
        )
        .join("");
    }

    if (state.lastContagion) {
      renderContagionResult(state.lastContagion);
    } else if ($("obs-contagion-result") && !$("obs-contagion-result").innerHTML.trim()) {
      $("obs-contagion-result").innerHTML = `<div class="item-card muted">Select a macro scenario above and click <strong>Run</strong> to measure portfolio impact in USD and KES.</div>`;
    }

    // 2. Bots Performance Summary + Mini Sparkline
    if ($("obs-bots-sub")) {
      $("obs-bots-sub").textContent = `${b.active_bots}/${b.total_bots} Bots Active · Mode: ${b.system_mode} · Regime: ${b.portfolio_regime}`;
    }
    if ($("obs-bots-kpis")) {
      $("obs-bots-kpis").innerHTML = `
        <div class="kpi-cell"><div class="kpi-label">Bot Equity</div><div class="kpi-val" style="font-size:15px">${fmtMoney(b.equity_usd, false)}</div></div>
        <div class="kpi-cell"><div class="kpi-label">Day P&amp;L</div><div class="kpi-val ${clsSign(b.daily_pnl_usd)}" style="font-size:15px">${fmtMoney(b.daily_pnl_usd, true)}</div></div>
        <div class="kpi-cell"><div class="kpi-label">Closed / WR%</div><div class="kpi-val" style="font-size:15px">${b.closed_trades_count}t · ${b.closed_win_rate}%</div></div>
      `;
    }
    const spark = b.sparkline || [];
    const sSvg = $("obs-bots-spark-svg");
    if (sSvg) {
      if (spark.length >= 2) {
        const vals = spark.map((x) => Number(x.cum_pnl));
        const mn = Math.min(...vals, 0);
        const mx = Math.max(...vals, 0) + 1e-6;
        const pts = spark
          .map((x, i) => {
            const px = 8 + (i / (spark.length - 1)) * 404;
            const py = 82 - ((Number(x.cum_pnl) - mn) / (mx - mn)) * 72;
            return `${px.toFixed(1)},${py.toFixed(1)}`;
          })
          .join(" ");
        const col = vals[vals.length - 1] >= 0 ? "var(--green)" : "var(--red)";
        sSvg.innerHTML = `<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="2" />`;
      } else {
        sSvg.innerHTML = `<text x="210" y="48" text-anchor="middle" fill="var(--muted)" font-size="11">Awaiting closed bot trades for sparkline…</text>`;
      }
    }

    // 2. Unified Portfolio Summary (USD & KES)
    if ($("obs-port-summary")) {
      $("obs-port-summary").innerHTML = `
        <div class="item-card">
          <div class="item-head"><strong>Total Net Worth (Bots + Personal)</strong><span class="mono"><strong>${fmtMoney(ps.total_nav_usd, false)}</strong></span></div>
          <div class="mono muted">KES ${Number(ps.total_nav_kes || 0).toLocaleString()} @ USD/KES ${ps.usdkes_rate}</div>
        </div>
        <div class="item-card">
          <div class="item-head"><span>1-Day 95% VaR / CVaR</span><span class="mono">${fmtMoney(pr.var_95_1d_usd, false)} (${pr.var_95_1d_pct}%)</span></div>
          <div class="muted">Est. Passive Dividend &amp; T-Bill Income: ${fmtMoney(ps.projected_annual_income_usd, false)}/yr</div>
        </div>
      `;
    }

    // 3. Forex, Crypto & Kenyan Stock Market (NSE) Tables
    const fxRows = (m.forex?.quotes || []).slice(0, 8);
    if ($("obs-fx-body")) {
      $("obs-fx-body").innerHTML = fxRows
        .map(
          (q) => `<tr class="clickable-row" data-tk="${esc(q.symbol)}"><td><strong>${esc(q.symbol)}</strong></td><td class="mono">${q.price}</td><td class="mono ${clsSign(q.change_pct)}">${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%</td></tr>`
        )
        .join("");
    }
    const cg = m.crypto?.global || {};
    if ($("obs-crypto-sub")) {
      $("obs-crypto-sub").textContent = `MCap $${((cg.total_market_cap_usd || 0) / 1e12).toFixed(2)}T · BTC Dom ${cg.btc_dominance_pct || 0}%`;
    }
    const crypRows = (m.crypto?.quotes || []).slice(0, 8);
    if ($("obs-crypto-body")) {
      $("obs-crypto-body").innerHTML = crypRows
        .map(
          (q) => `<tr class="clickable-row" data-tk="${esc(q.symbol)}"><td><strong>${esc(q.symbol)}</strong></td><td class="mono">$${q.price.toLocaleString()}</td><td class="mono ${clsSign(q.change_pct)}">${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%</td></tr>`
        )
        .join("");
    }
    const nse = m.nse_kenya || {};
    if ($("obs-nse-sub")) {
      $("obs-nse-sub").textContent = `${nse.session?.phase || "NSE"} · ${nse.session?.hours || ""}`;
    }
    if ($("obs-nse-macro")) {
      const cbk = nse.cbk_macro || {};
      const nasi = (nse.indices || []).find((x) => x.symbol === "NASI");
      $("obs-nse-macro").textContent = `NASI ${nasi ? nasi.price : "—"} · CBK CBR ${cbk.cbr_pct}% · 91d T-Bill ${cbk.tbill_91d_pct}% · USD/KES ${cbk.usdkes_indicative}`;
    }
    const nseRows = (nse.stocks || []).slice(0, 8);
    if ($("obs-nse-body")) {
      $("obs-nse-body").innerHTML = nseRows
        .map(
          (q) => `<tr class="clickable-row" data-tk="${esc(q.symbol)}"><td><strong>${esc(q.symbol)}</strong> <span class="muted">${esc(q.sector.slice(0, 8))}</span></td><td class="mono">${q.price}</td><td class="mono ${clsSign(q.change_pct)}">${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%</td><td class="mono">${q.dividend_yield_pct != null ? q.dividend_yield_pct + "%" : "—"}</td></tr>`
        )
        .join("");
    }

    // Wire clicking any Forex, Crypto, or NSE row to plot immediately in its market chart
    document.querySelectorAll("#obs-fx-body tr[data-tk]").forEach((tr) =>
      tr.addEventListener("click", () => {
        const tk = tr.getAttribute("data-tk");
        if (tk) loadMarketChart("fx", tk);
      })
    );
    document.querySelectorAll("#obs-crypto-body tr[data-tk]").forEach((tr) =>
      tr.addEventListener("click", () => {
        const tk = tr.getAttribute("data-tk");
        if (tk) loadMarketChart("crypto", tk);
      })
    );
    document.querySelectorAll("#obs-nse-body tr[data-tk]").forEach((tr) =>
      tr.addEventListener("click", () => {
        const tk = tr.getAttribute("data-tk");
        if (tk) loadMarketChart("stock", tk);
      })
    );
    document.querySelectorAll("#obs-vol-cones-body tr[data-tk], #obs-hrp-body tr[data-tk], #obs-carry-body tr[data-tk]").forEach((tr) =>
      tr.addEventListener("click", () => {
        const tk = tr.getAttribute("data-tk");
        if (tk) runTerminalCommand(`${tk} DES`);
      })
    );

    // 4. Top News Wire & Indices
    if ($("obs-news-wire")) {
      $("obs-news-wire").innerHTML = (h.top_news || [])
        .map(
          (n) => `<div class="item-card"><div class="item-head"><span class="pill">${esc(n.category)}</span><span class="pill ${n.sentiment === "BULLISH" ? "green" : n.sentiment === "BEARISH" ? "red" : ""}">${esc(n.sentiment)}</span></div><div><strong>${esc(n.title)}</strong></div><div class="muted">${esc(n.source)} · ${(n.tickers || []).join(", ")}</div></div>`
        )
        .join("");
    }
    if ($("obs-indices-strip")) {
      const gIdx = [...(m.global_indices || []), ...(m.commodities || []).slice(0, 2)];
      $("obs-indices-strip").innerHTML = gIdx
        .map(
          (q) => `<div class="item-card"><div class="item-head"><strong>${esc(q.symbol)} · ${esc(q.name)}</strong><span class="mono ${clsSign(q.change_pct)}">${q.price} (${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%)</span></div></div>`
        )
        .join("");
    }
  }

  function renderContagionResult(res) {
    const el = $("obs-contagion-result");
    if (!el || !res) return;
    const imp = res.portfolio_impact || {};
    const rows = (res.asset_impacts || []).slice(0, 6);
    el.innerHTML = `
      <div class="item-card">
        <div class="item-head">
          <strong>${esc(res.label)} (${res.magnitude}x)</strong>
          <span class="mono ${clsSign(imp.total_impact_usd)}"><strong>${fmtMoney(imp.total_impact_usd, true)}</strong></span>
        </div>
        <div class="muted" style="margin-bottom:4px">${esc(res.description)}</div>
        <div class="mono muted">Bots: <span class="${clsSign(imp.open_bots_impact_usd)}">${fmtMoney(imp.open_bots_impact_usd, true)}</span> · Personal Holdings: <span class="${clsSign(imp.personal_holdings_impact_usd)}">${fmtMoney(imp.personal_holdings_impact_usd, true)}</span> · KES ${Number(imp.total_impact_kes || 0).toLocaleString()}</div>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Asset</th><th class="num">Shock %</th><th class="num">Projected</th><th>Transmission Channel</th></tr></thead>
          <tbody>
            ${rows
              .map(
                (r) => `<tr>
                  <td><strong>${esc(r.symbol)}</strong></td>
                  <td class="num mono ${clsSign(r.shock_pct)}">${r.shock_pct >= 0 ? "+" : ""}${r.shock_pct}%</td>
                  <td class="num mono">${r.projected_price}</td>
                  <td class="muted">${esc(r.transmission_channel)}</td>
                </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  async function runTerminalCommand(cmd) {
    const out = $("terminal-cmd-output");
    if (!out) return;
    $("terminal-cmd-input").value = cmd;
    try {
      const res = await api("/api/terminal/command", {
        method: "POST",
        body: JSON.stringify({ command: cmd }),
      });
      out.classList.remove("hidden");
      out.innerHTML = `<div class="item-card"><div class="item-head"><strong>${esc(res.title)}</strong><button type="button" class="btn-secondary" id="btn-close-cmd-out">Close</button></div><pre class="mono" style="max-height:220px;overflow:auto;font-size:11px;margin:6px 0 0">${esc(JSON.stringify(res.payload, null, 2).slice(0, 2800))}</pre></div>`;
      $("btn-close-cmd-out")?.addEventListener("click", () => out.classList.add("hidden"));
    } catch (err) {
      toast(err.message);
    }
  }

  function renderAllAnalyticsViews() {
    if (!state.analytics) return;
    renderKpiRibbon();
    renderPerfChart();
    renderJervisRadar();
    renderRecentTrades();
    renderJournalView();
    renderTradeLog();
    renderReportsView();
  }

  function renderKpiRibbon() {
    const k = state.analytics?.kpis;
    const acct = state.live?.account || {};
    const initBal = acct.day_start_balance || 100000;
    if (!k) return;
    const wrW = Math.min(100, Math.max(0, k.win_rate));
    const dwrW = Math.min(100, Math.max(0, k.day_win_rate));
    const wlTotal = k.avg_win + k.avg_loss;
    const wlW = wlTotal > 0 ? (k.avg_win / wlTotal) * 100 : 50;
    const pfStr = k.profit_factor >= 90 ? "∞" : k.profit_factor.toFixed(2);

    const openCount = (state.live?.positions || []).filter(
      (p) => state.botScope === "all" || p.bot_id === state.botScope
    ).length;
    const wrCls = k.win_rate >= 50 ? "pos" : k.total_trades > 0 ? "neg" : "";
    const dwrCls = k.day_win_rate >= 50 ? "pos" : k.trading_days > 0 ? "neg" : "";
    const wlCls = k.payoff_ratio >= 1.0 ? "pos" : k.total_trades > 0 ? "neg" : "";

    $("kpi-ribbon").innerHTML = `
      <div class="kpi-cell">
        <div class="kpi-label">Net P&amp;L</div>
        <div class="kpi-val ${clsSign(k.net_pnl)}">${fmtUnit(k.net_pnl, k.total_r, initBal, true)}</div>
        <div class="kpi-sub">${k.return_pct >= 0 ? "+" : ""}${k.return_pct}% · ${k.total_r >= 0 ? "+" : ""}${k.total_r}R · Fees ${fmtMoney(k.total_fees, false)}</div>
      </div>
      <div class="kpi-cell">
        <div class="kpi-label">Trade Win %</div>
        <div class="kpi-val ${wrCls}">${k.win_rate.toFixed(1)}%</div>
        <div class="ratio-bar"><div class="ratio-win" style="width:${wrW}%"></div><div class="ratio-loss" style="width:${100 - wrW}%"></div></div>
        <div class="kpi-sub">${k.wins}W · ${k.losses}L · ${k.breakeven}BE (${k.total_trades})</div>
      </div>
      <div class="kpi-cell">
        <div class="kpi-label">Profit Factor</div>
        <div class="kpi-val">${pfStr}</div>
        <div class="kpi-sub">Expectancy ${fmtMoney(k.expected_payoff, true)} / trade</div>
      </div>
      <div class="kpi-cell">
        <div class="kpi-label">Day Win %</div>
        <div class="kpi-val ${dwrCls}">${k.day_win_rate.toFixed(1)}%</div>
        <div class="ratio-bar"><div class="ratio-win" style="width:${dwrW}%"></div><div class="ratio-loss" style="width:${100 - dwrW}%"></div></div>
        <div class="kpi-sub">${k.green_days} green / ${k.red_days} red (${k.trading_days}d)</div>
      </div>
      <div class="kpi-cell">
        <div class="kpi-label">Avg Win / Loss</div>
        <div class="kpi-val ${wlCls}">${k.payoff_ratio.toFixed(2)}</div>
        <div class="ratio-bar"><div class="ratio-win" style="width:${wlW}%"></div><div class="ratio-loss" style="width:${100 - wlW}%"></div></div>
        <div class="kpi-sub">${fmtMoney(k.avg_win, true)} / ${fmtMoney(-Math.abs(k.avg_loss), true)}</div>
      </div>
      <div class="kpi-cell">
        <div class="kpi-label">Balance / Open</div>
        <div class="kpi-val">${fmtMoney(acct.balance ?? initBal, false)}</div>
        <div class="kpi-sub">Open: ${fmtMoney(acct.floating_pnl ?? 0, false)} (${openCount}) · DD ${k.max_dd_pct.toFixed(2)}%</div>
      </div>
    `;
  }

  // ---- Interactive 4-Mode SVG Chart with Crosshair & Click-and-Drag Range Scrubber ----
  function renderPerfChart() {
    const svg = $("perf-chart-svg");
    const wrap = $("perf-chart-wrap");
    if (!svg || !wrap || !state.analytics) return;

    const w = Math.max(320, wrap.clientWidth || 680);
    const h = 250;
    const pad = { l: 56, r: 16, t: 16, b: 28 };
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);

    const curve =
      state.chartMode === "daily"
        ? (state.analytics.daily_series || []).map((d, i) => ({
            idx: i,
            label: d.date,
            val: state.unit === "R" ? d.total_r : d.net_pnl,
            raw: d,
          }))
        : (state.analytics.equity_curve || []).map((pt, i) => {
            let val = pt.cum_pnl;
            if (state.chartMode === "cum_pnl") {
              val =
                state.unit === "R"
                  ? pt.cum_r
                  : state.unit === "%"
                  ? pt.cum_return_pct
                  : pt.cum_pnl;
            } else if (state.chartMode === "balance") {
              val = pt.balance;
            } else if (state.chartMode === "drawdown") {
              val = -Math.abs(pt.drawdown_pct);
            }
            return { idx: i, label: pt.date, val: Number(val), raw: pt };
          });

    if (!curve.length) {
      svg.innerHTML = `<text x="${w / 2}" y="${h / 2}" text-anchor="middle" fill="var(--muted)" font-size="12">No closed trades yet for this filter.</text>`;
      return;
    }

    const vals = curve.map((c) => c.val);
    let minV = Math.min(...vals, state.chartMode === "balance" ? vals[0] : 0);
    let maxV = Math.max(...vals, state.chartMode === "balance" ? vals[0] : 0);
    if (Math.abs(maxV - minV) < 1e-6) {
      minV -= 1;
      maxV += 1;
    }
    const iw = w - pad.l - pad.r;
    const ih = h - pad.t - pad.b;
    const xAt = (i) =>
      curve.length === 1 ? pad.l + iw / 2 : pad.l + (i / (curve.length - 1)) * iw;
    const yAt = (v) => pad.t + ((maxV - v) / (maxV - minV)) * ih;

    let body = "";
    // Horizontal gridlines
    for (let g = 0; g <= 4; g++) {
      const gv = minV + ((maxV - minV) * g) / 4;
      const gy = yAt(gv);
      const lbl =
        state.chartMode === "drawdown" || state.unit === "%"
          ? `${gv.toFixed(1)}%`
          : state.unit === "R"
          ? `${gv.toFixed(1)}R`
          : state.privacy
          ? "•••"
          : `$${gv.toFixed(0)}`;
      body += `<line x1="${pad.l}" y1="${gy}" x2="${w - pad.r}" y2="${gy}" stroke="var(--border)" stroke-dasharray="3,3" />`;
      body += `<text x="${pad.l - 6}" y="${gy + 4}" text-anchor="end" fill="var(--muted)" font-size="10">${lbl}</text>`;
    }

    if (state.chartMode === "daily") {
      const zeroY = yAt(0);
      const bw = Math.max(4, Math.min(26, iw / Math.max(curve.length, 1) - 3));
      curve.forEach((pt, i) => {
        const cx = xAt(i) - bw / 2;
        const y = yAt(pt.val);
        const bh = Math.max(2, Math.abs(y - zeroY));
        const top = pt.val >= 0 ? y : zeroY;
        const fill = pt.val >= 0 ? "var(--green)" : "var(--red)";
        body += `<rect x="${cx}" y="${top}" width="${bw}" height="${bh}" rx="2" fill="${fill}" opacity="0.85" />`;
      });
    } else {
      const pts = curve.map((c, i) => `${xAt(i).toFixed(1)},${yAt(c.val).toFixed(1)}`).join(" ");
      const isPos = state.chartMode !== "drawdown" && curve[curve.length - 1].val >= (state.chartMode === "balance" ? curve[0].val : 0);
      const stroke = isPos ? "var(--pos)" : "var(--neg)";
      const baseY = yAt(state.chartMode === "balance" ? minV : 0);
      const area = `${pad.l},${baseY} ${pts} ${xAt(curve.length - 1)},${baseY}`;
      body += `<defs><linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${stroke}" stop-opacity="0.24"/><stop offset="100%" stop-color="${stroke}" stop-opacity="0.01"/></linearGradient></defs>`;
      body += `<polygon points="${area}" fill="url(#eqGrad)" />`;
      body += `<polyline points="${pts}" fill="none" stroke="${stroke}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" />`;
    }

    // Active drag selection shading
    if (state.dragStartIdx !== null && state.dragEndIdx !== null && state.chartMode !== "daily") {
      const a = Math.min(state.dragStartIdx, state.dragEndIdx);
      const b = Math.max(state.dragStartIdx, state.dragEndIdx);
      if (b > a) {
        const x1 = xAt(a);
        const x2 = xAt(b);
        const deltaPnl = curve[b].raw.cum_pnl - curve[a].raw.cum_pnl;
        const col = deltaPnl >= 0 ? "var(--pos)" : "var(--neg)";
        body += `<rect x="${x1}" y="${pad.t}" width="${x2 - x1}" height="${ih}" fill="${col}" opacity="0.14" />`;
        body += `<line x1="${x1}" y1="${pad.t}" x2="${x1}" y2="${h - pad.b}" stroke="${col}" stroke-dasharray="4,2" />`;
        body += `<line x1="${x2}" y1="${pad.t}" x2="${x2}" y2="${h - pad.b}" stroke="${col}" stroke-dasharray="4,2" />`;
      }
    }

    body += `<line id="ch-vline" x1="0" y1="${pad.t}" x2="0" y2="${h - pad.b}" stroke="var(--text-dim)" stroke-dasharray="3,3" visibility="hidden" />`;
    body += `<line id="ch-hline" x1="${pad.l}" y1="0" x2="${w - pad.r}" y2="0" stroke="var(--text-dim)" stroke-dasharray="3,3" visibility="hidden" />`;
    body += `<circle id="ch-dot" cx="0" cy="0" r="4" fill="var(--pos)" stroke="var(--bg)" stroke-width="1.5" visibility="hidden" />`;
    svg.innerHTML = body;

    const nearestIdx = (clientX) => {
      const rect = svg.getBoundingClientRect();
      const rel = Math.max(0, Math.min(iw, clientX - rect.left - pad.l));
      const frac = iw > 0 ? rel / iw : 0;
      return Math.max(0, Math.min(curve.length - 1, Math.round(frac * (curve.length - 1))));
    };

    const tooltip = $("chart-tooltip");
    svg.onpointerdown = (e) => {
      if (state.chartMode === "daily") return;
      state.isChartDragging = true;
      state.dragStartIdx = nearestIdx(e.clientX);
      state.dragEndIdx = state.dragStartIdx;
    };
    svg.onpointermove = (e) => {
      const idx = nearestIdx(e.clientX);
      const pt = curve[idx];
      const cx = xAt(idx);
      const cy = yAt(pt.val);
      const vl = svg.querySelector("#ch-vline");
      const hl = svg.querySelector("#ch-hline");
      const dt = svg.querySelector("#ch-dot");
      if (vl) {
        vl.setAttribute("x1", cx);
        vl.setAttribute("x2", cx);
        vl.setAttribute("visibility", "visible");
      }
      if (hl) {
        hl.setAttribute("y1", cy);
        hl.setAttribute("y2", cy);
        hl.setAttribute("visibility", "visible");
      }
      if (dt) {
        dt.setAttribute("cx", cx);
        dt.setAttribute("cy", cy);
        dt.setAttribute("visibility", "visible");
      }

      if (state.isChartDragging && state.dragStartIdx !== null) {
        state.dragEndIdx = idx;
        const a = Math.min(state.dragStartIdx, state.dragEndIdx);
        const b = Math.max(state.dragStartIdx, state.dragEndIdx);
        if (b > a) {
          const slice = curve.slice(a + 1, b + 1).map((c) => c.raw);
          const dPnl = curve[b].raw.cum_pnl - curve[a].raw.cum_pnl;
          const wins = slice.filter((x) => x.trade_pnl > 0).length;
          const wr = slice.length ? (wins / slice.length) * 100 : 0;
          const maxDd = Math.max(...slice.map((x) => x.drawdown_pct), 0);
          $("chart-scrub-hud").innerHTML =
            `<span>Range <strong>${esc(curve[a].label)} → ${esc(curve[b].label)}</strong></span>` +
            `<span>Δ <strong class="${clsSign(dPnl)}">${fmtMoney(dPnl, true)}</strong></span>` +
            `<span><strong>${slice.length}</strong> trades (${wr.toFixed(0)}% WR)</span>` +
            `<span>Max DD <strong>-${maxDd.toFixed(2)}%</strong></span>`;
        }
        renderPerfChart();
        return;
      }

      if (state.chartMode !== "daily") {
        const r = pt.raw;
        $("chart-scrub-hud").innerHTML =
          `<span>${esc(String(r.date || "").slice(0, 16))}</span>` +
          `<strong>#${r.index} · ${esc(r.symbol)} ${esc(r.direction || "")}</strong>` +
          `<span>Trade <strong class="${clsSign(r.trade_pnl)}">${fmtMoney(r.trade_pnl, true)} (${r.trade_r >= 0 ? "+" : ""}${Number(r.trade_r || 0).toFixed(2)}R)</strong></span>` +
          `<span>Cum P&amp;L <strong class="${clsSign(r.cum_pnl)}">${fmtMoney(r.cum_pnl, true)}</strong></span>` +
          `<span>Balance <strong>${fmtMoney(r.balance, false)}</strong></span>` +
          `<span>DD <strong>-${Math.abs(Number(r.drawdown_pct || 0)).toFixed(2)}%</strong></span>`;
      }

      if (tooltip) {
        tooltip.classList.remove("hidden");
        const rect = wrap.getBoundingClientRect();
        const flipLeft = cx > w * 0.62;
        tooltip.style.left = `${Math.max(8, flipLeft ? cx - 210 : cx + 14)}px`;
        tooltip.style.top = `${Math.max(8, Math.min(rect.height - 125, cy - 28))}px`;
        tooltip.innerHTML =
          state.chartMode === "daily"
            ? `<div class="tt-head"><span>${esc(pt.label)}</span><span>${pt.raw.trades}t</span></div>
               <div class="tt-row"><span>Daily Net</span><strong class="${clsSign(pt.raw.net_pnl)}">${fmtMoney(pt.raw.net_pnl, true)}</strong></div>
               <div class="tt-row"><span>Win Rate</span><strong>${pt.raw.wins}W · ${pt.raw.total_r}R</strong></div>`
            : `<div class="tt-head"><span>#${pt.raw.index} · ${esc(pt.raw.symbol)} ${esc(pt.raw.direction || "")}</span><span class="muted">${esc(String(pt.label).slice(5, 16))}</span></div>
               <div class="tt-row"><span>Trade P&amp;L</span><strong class="${clsSign(pt.raw.trade_pnl)}">${fmtMoney(pt.raw.trade_pnl, true)}</strong></div>
               <div class="tt-row"><span>R-Multiple</span><strong>${Number(pt.raw.trade_r || 0) >= 0 ? "+" : ""}${Number(pt.raw.trade_r || 0).toFixed(2)}R</strong></div>
               <div class="tt-row"><span>Cumulative</span><strong class="${clsSign(pt.raw.cum_pnl)}">${fmtMoney(pt.raw.cum_pnl, true)} (${Number(pt.raw.cum_return_pct || 0) >= 0 ? "+" : ""}${Number(pt.raw.cum_return_pct || 0).toFixed(2)}%)</strong></div>
               <div class="tt-row"><span>Balance</span><strong>${fmtMoney(pt.raw.balance, false)}</strong></div>
               <div class="tt-row"><span>Drawdown</span><strong>-${Math.abs(Number(pt.raw.drawdown_pct || 0)).toFixed(2)}%</strong></div>`;
      }
    };
    svg.onpointerup = () => {
      state.isChartDragging = false;
    };
    svg.onpointerleave = () => {
      if (tooltip) tooltip.classList.add("hidden");
      const vl = svg.querySelector("#ch-vline");
      const hl = svg.querySelector("#ch-hline");
      const dt = svg.querySelector("#ch-dot");
      if (vl) vl.setAttribute("visibility", "hidden");
      if (hl) hl.setAttribute("visibility", "hidden");
      if (dt) dt.setAttribute("visibility", "hidden");
      if (state.isChartDragging) state.isChartDragging = false;
    };
  }

  // ---- 6-Pillar Jervis Score Hexagonal Radar ----
  function renderJervisRadar() {
    const js = state.analytics?.jervis_score;
    const svg = $("radar-svg");
    if (!js || !svg) return;
    $("jervis-score-val").textContent = `${js.total.toFixed(1)} / 100`;

    const cx = 130, cy = 112, rMax = 74;
    const pillars = js.pillars || [];
    const angle = (i) => -Math.PI / 2 + (i * 2 * Math.PI) / 6;
    const pt = (i, frac) => [
      cx + rMax * frac * Math.cos(angle(i)),
      cy + rMax * frac * Math.sin(angle(i)),
    ];

    let out = "";
    [0.25, 0.5, 0.75, 1.0].forEach((lvl) => {
      const poly = pillars.map((_, i) => pt(i, lvl).map((v) => v.toFixed(1)).join(",")).join(" ");
      out += `<polygon points="${poly}" fill="none" stroke="var(--border)" stroke-width="1" />`;
    });
    pillars.forEach((p, i) => {
      const [x, y] = pt(i, 1.0);
      const [lx, ly] = pt(i, 1.24);
      out += `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="var(--border)" />`;
      out += `<text x="${lx.toFixed(1)}" y="${(ly + 3).toFixed(1)}" text-anchor="middle" fill="var(--muted)" font-size="10">${esc(p.label)}</text>`;
    });
    const dataPoly = pillars
      .map((p, i) => pt(i, Math.max(0.05, p.score / 100)).map((v) => v.toFixed(1)).join(","))
      .join(" ");
    out += `<polygon points="${dataPoly}" fill="var(--accent)" fill-opacity="0.22" stroke="var(--accent)" stroke-width="2" />`;
    pillars.forEach((p, i) => {
      const [x, y] = pt(i, Math.max(0.05, p.score / 100));
      out += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.5" fill="var(--accent)"><title>${esc(p.label)}: ${p.score}/100 (${p.weight}% wt)</title></circle>`;
    });
    svg.innerHTML = out;

    // Bot Split Strip (matches exact 4-row layout in screenshot)
    const strip = $("bot-split-strip");
    const bots = state.analytics.by_bot || [];
    strip.innerHTML = bots.length
      ? bots
          .map(
            (b) => `<div class="bot-split-row">
              <span style="font-weight:500">${esc(fmtBot(b.name))}</span>
              <span class="muted mono" style="font-size:11px">${b.trades}t · ${b.win_rate}% WR</span>
              <span class="mono ${clsSign(b.net_pnl)}" style="font-weight:500">${fmtMoney(b.net_pnl, true)}</span>
            </div>`
          )
          .join("")
      : `<div class="muted">No closed trades across bots yet.</div>`;
  }

  function renderRecentTrades() {
    const tbody = $("recent-trades-body");
    if (!tbody) return;
    const rows = state.trades.slice(0, 12);
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="11" class="muted" style="text-align:center;padding:22px">No closed trades recorded yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = rows
      .map((t) => {
        const status = Number(t.net_pnl) > 0.01 ? "WIN" : Number(t.net_pnl) < -0.01 ? "LOSS" : "BE";
        const stCls = status === "WIN" ? "green" : status === "LOSS" ? "red" : "";
        return `<tr class="clickable-row" data-pos="${esc(t.position_id)}">
          <td class="mono muted">${esc(String(t.close_time || "").slice(5, 16).replace("T", " "))}</td>
          <td><strong>${esc(t.broker_symbol || t.canonical_symbol)}</strong></td>
          <td class="muted">${esc(fmtBot(t.bot_id))}</td>
          <td><span class="tag-plain ${t.direction === "BUY" ? "green" : "red"}">${esc(t.direction)}</span></td>
          <td class="num mono">${t.quantity}</td>
          <td class="num mono muted">${fmtHold(t.hold_seconds)}</td>
          <td class="num mono ${clsSign(t.net_pnl)}">${fmtMoney(t.net_pnl, true)}</td>
          <td class="num mono ${clsSign(t.r_multiple)}">${Number(t.r_multiple) >= 0 ? "+" : ""}${Number(t.r_multiple).toFixed(2)}R</td>
          <td><span class="tag-plain ${stCls}">${status}</span></td>
          <td>${esc(t.confidence_grade || "—")}</td>
          <td class="muted">${esc((t.entry_reason || t.notes || t.comment || "").slice(0, 42))}</td>
        </tr>`;
      })
      .join("");
    tbody.querySelectorAll("tr.clickable-row").forEach((tr) => {
      tr.addEventListener("click", () => {
        const trd = state.trades.find((x) => x.position_id === tr.getAttribute("data-pos"));
        if (trd) openTradeJournalModal(trd);
      });
    });
  }

  // ---- View 2: Daily Journal & Calendar Heatmap ----
  function renderJournalView() {
    const cal = state.calendar;
    const calPane = $("journal-calendar-pane");
    const ledPane = $("journal-ledger-pane");
    if (state.journalMode === "calendar") {
      calPane.classList.remove("hidden");
      ledPane.classList.add("hidden");
      if (!cal) return;
      $("cal-month-label").textContent = cal.month_label;
      $("cal-month-summary").textContent = `${cal.month_trades} trades · ${cal.month_win_rate}% WR · ${fmtMoney(cal.month_net_pnl, true)}`;
      const grid = $("cal-grid");
      grid.innerHTML = (cal.weeks || [])
        .map((wk) => {
          const dayCells = wk.days
            .map((d) => {
              const cls =
                "cal-cell" +
                (!d.in_month ? " out" : "") +
                (d.trades > 0 && d.net_pnl > 5 ? " win" : d.trades > 0 && d.net_pnl < -5 ? " loss" : "");
              return `<div class="${cls}" data-date="${esc(d.date)}">
                <div class="cal-day-num"><span>${d.day}</span><span>${d.has_note ? "●" : ""}</span></div>
                <div class="cal-pnl ${clsSign(d.net_pnl)}">${d.trades ? fmtUnit(d.net_pnl, d.total_r, 100000, true) : "—"}</div>
                <div class="cal-sub">${d.trades ? `${d.trades}t · ${d.win_rate}%` : ""}</div>
              </div>`;
            })
            .join("");
          const r = wk.rollup;
          const wkCell = `<div class="cal-cell wk">
            <div class="cal-day-num"><span>W${wk.week_num}</span></div>
            <div class="cal-pnl ${clsSign(r.net_pnl)}">${r.trades ? fmtUnit(r.net_pnl, r.total_r, 100000, true) : "—"}</div>
            <div class="cal-sub">${r.trades ? `${r.trades}t · ${r.win_rate}%` : ""}</div>
          </div>`;
          return dayCells + wkCell;
        })
        .join("");

      grid.querySelectorAll(".cal-cell[data-date]").forEach((cell) => {
        cell.addEventListener("click", () => openPeriodModal("daily", cell.getAttribute("data-date")));
      });
    } else {
      calPane.classList.add("hidden");
      ledPane.classList.remove("hidden");
      const rows = state.analytics?.ledgers?.[state.journalMode] || [];
      $("period-ledger-body").innerHTML = rows.length
        ? rows
            .map(
              (r) => `<tr class="clickable-row" data-pk="${esc(r.period_key)}">
                <td class="mono"><strong>${esc(r.period_key)}</strong></td>
                <td>${r.trades}</td>
                <td>${r.wins}/${r.losses}/${r.be}</td>
                <td>${r.win_rate}%</td>
                <td class="mono">${fmtMoney(r.gross_pnl, true)}</td>
                <td class="mono">${fmtMoney(r.fees, false)}</td>
                <td class="mono ${clsSign(r.net_pnl)}">${fmtMoney(r.net_pnl, true)}</td>
                <td class="mono ${clsSign(r.total_r)}">${r.total_r >= 0 ? "+" : ""}${r.total_r}R</td>
                <td>${esc(r.mood)}</td>
                <td>${r.plan_followed ? '<span class="pill green">Plan ✓</span>' : '<span class="pill amber">Deviated</span>'}</td>
                <td class="muted">${esc((r.notes || "").slice(0, 48))}</td>
              </tr>`
            )
            .join("")
        : `<tr><td colspan="11" class="muted">No ${state.journalMode} entries yet.</td></tr>`;
      $("period-ledger-body")
        .querySelectorAll("tr.clickable-row")
        .forEach((tr) =>
          tr.addEventListener("click", () =>
            openPeriodModal(state.journalMode, tr.getAttribute("data-pk"))
          )
        );
    }
  }

  // ---- View 3: Full Trade Log ----
  function renderTradeLog() {
    const tbody = $("tradelog-body");
    if (!tbody) return;
    const symSel = $("tl-symbol");
    if (symSel) {
      const current = symSel.value;
      const syms = [...new Set(state.trades.map((t) => t.canonical_symbol))].sort();
      symSel.innerHTML =
        `<option value="all">All Symbols</option>` +
        syms.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("");
      symSel.value = syms.includes(current) ? current : "all";
    }
    if (!state.trades.length) {
      tbody.innerHTML = `<tr><td colspan="18" class="muted">No trades match current filter.</td></tr>`;
      return;
    }
    tbody.innerHTML = state.trades
      .map(
        (t) => `<tr class="clickable-row" data-pos="${esc(t.position_id)}">
          <td class="mono">${esc(t.position_id)}</td>
          <td>${esc(t.bot_id)}</td>
          <td><strong>${esc(t.canonical_symbol)}</strong></td>
          <td><span class="pill ${t.direction === "BUY" ? "green" : "red"}">${esc(t.direction)}</span></td>
          <td class="mono">${t.quantity}</td>
          <td class="mono">${esc(t.open_time.slice(0, 16).replace("T", " "))}</td>
          <td class="mono">${esc(t.close_time.slice(0, 16).replace("T", " "))}</td>
          <td class="mono">${t.entry_price}</td>
          <td class="mono">${t.exit_price}</td>
          <td class="mono ${clsSign(t.net_pnl)}">${fmtMoney(t.net_pnl, true)}</td>
          <td class="mono ${clsSign(t.r_multiple)}">${t.r_multiple >= 0 ? "+" : ""}${t.r_multiple}R</td>
          <td class="mono">${t.mae_r}R</td>
          <td class="mono">${t.mfe_r}R</td>
          <td class="mono">${t.slippage_pips}p</td>
          <td><span class="pill">${esc(t.regime_at_entry)}</span></td>
          <td><span class="pill">${esc(t.confidence_grade || "B")}</span></td>
          <td>${esc(t.setup_tag || t.engine)}</td>
          <td class="muted">${esc((t.mistake_tags || []).join(", "))}</td>
        </tr>`
      )
      .join("");
    tbody.querySelectorAll("tr.clickable-row").forEach((tr) => {
      tr.addEventListener("click", () => {
        const trd = state.trades.find((x) => x.position_id === tr.getAttribute("data-pos"));
        if (trd) openTradeJournalModal(trd);
      });
    });
  }

  // ---- View 4: 24-Metric MT5 Report + Temporal SVG + MAE/MFE Scatter ----
  function renderReportsView() {
    const k = state.analytics?.kpis;
    if (!k) return;
    const col1 = [
      ["Total Net Profit", fmtMoney(k.net_pnl, true)],
      ["Return %", `${k.return_pct >= 0 ? "+" : ""}${k.return_pct}%`],
      ["Gross Profit", fmtMoney(k.gross_profit, false)],
      ["Gross Loss", fmtMoney(-k.gross_loss, false)],
      ["Commissions & Swaps", fmtMoney(k.total_fees, false)],
      ["Profit Factor", k.profit_factor >= 90 ? "∞" : k.profit_factor.toFixed(2)],
      ["Expected Payoff", fmtMoney(k.expected_payoff, true)],
      ["Recovery Factor", k.recovery_factor.toFixed(2)],
    ];
    const col2 = [
      ["Total Trades", String(k.total_trades)],
      ["Wins / Losses / BE", `${k.wins} / ${k.losses} / ${k.breakeven}`],
      ["Trade Win Rate", `${k.win_rate}%`],
      ["Day Win Rate", `${k.day_win_rate}% (${k.green_days}/${k.trading_days}d)`],
      ["Average Win", fmtMoney(k.avg_win, false)],
      ["Average Loss", fmtMoney(-k.avg_loss, false)],
      ["Payoff Ratio (W/L)", `${k.payoff_ratio.toFixed(2)}x`],
      ["Avg R / Total R", `${k.avg_r}R / ${k.total_r}R`],
    ];
    const col3 = [
      ["Max Drawdown", `${fmtMoney(k.max_dd_usd, false)} (${k.max_dd_pct}%)`],
      ["Sharpe Ratio", k.sharpe_ratio.toFixed(2)],
      ["Linear Regression (r)", k.lr_correlation.toFixed(3)],
      ["MT5 Runs Z-Score", `${k.runs_z_score} (${k.runs_confidence_pct}% conf)`],
      ["Largest Win / Loss", `${fmtMoney(k.largest_win, true)} / ${fmtMoney(k.largest_loss, true)}`],
      ["Best / Worst Day", `${fmtMoney(k.best_day, true)} / ${fmtMoney(k.worst_day, true)}`],
      ["Longs / Shorts WR", `${k.long_win_rate}% (${k.long_trades}) / ${k.short_win_rate}% (${k.short_trades})`],
      ["Avg Hold Time", `${k.avg_hold_minutes.toFixed(1)} min`],
    ];
    $("mt5-report-matrix").innerHTML = [col1, col2, col3]
      .map(
        (col) =>
          `<div class="mt5-col">${col
            .map(([l, v]) => `<div class="mt5-row"><span>${esc(l)}</span><span>${esc(v)}</span></div>`)
            .join("")}</div>`
      )
      .join("");

    renderDivergingBars($("dow-svg"), state.analytics.by_day_of_week || [], "day");
    renderDivergingBars($("hour-svg"), state.analytics.by_hour_utc || [], "hour");
    renderMaeMfeScatter();

    const fillTbl = (el, rows, mode) => {
      if (!el) return;
      el.innerHTML = rows.length
        ? rows
            .map((r) =>
              mode === "setup"
                ? `<tr><td><strong>${esc(r.name)}</strong></td><td>${r.trades}</td><td>${r.wins}/${r.losses}</td><td>${r.win_rate}%</td><td class="mono">${r.avg_r}R</td><td class="mono">${r.profit_factor}</td><td class="mono ${clsSign(r.net_pnl)}">${fmtMoney(r.net_pnl, true)}</td></tr>`
                : `<tr><td><strong>${esc(r.name)}</strong></td><td>${r.trades}</td><td>${r.wins}/${r.losses}</td><td>${r.win_rate}%</td><td class="mono">${r.profit_factor}</td><td class="mono">${fmtMoney(r.avg_trade, true)}</td><td class="mono ${clsSign(r.net_pnl)}">${fmtMoney(r.net_pnl, true)}</td></tr>`
            )
            .join("")
        : `<tr><td colspan="7" class="muted">No data yet.</td></tr>`;
    };
    fillTbl($("setup-table-body"), state.analytics.by_setup || [], "setup");
    fillTbl($("symbol-table-body"), state.analytics.by_symbol || [], "symbol");
  }

  function renderDivergingBars(svg, rows, labelKey) {
    if (!svg) return;
    const w = 460, h = 180, padL = 16, padR = 16, padT = 14, padB = 26;
    const maxAbs = Math.max(...rows.map((r) => Math.abs(r.net_pnl || 0)), 1);
    const midY = padT + (h - padT - padB) / 2;
    const halfH = (h - padT - padB) / 2 - 4;
    const step = (w - padL - padR) / Math.max(rows.length, 1);
    const bw = Math.max(5, step * 0.68);
    let out = `<line x1="${padL}" y1="${midY}" x2="${w - padR}" y2="${midY}" stroke="var(--border)" />`;
    rows.forEach((r, i) => {
      const val = Number(r.net_pnl || 0);
      const bh = (Math.abs(val) / maxAbs) * halfH;
      const x = padL + i * step + (step - bw) / 2;
      const y = val >= 0 ? midY - bh : midY;
      const col = val >= 0 ? "var(--green)" : "var(--red)";
      out += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, bh).toFixed(1)}" rx="2" fill="${col}" opacity="0.85"><title>${esc(r[labelKey])}: ${fmtMoney(val, true)} (${r.trades}t, ${r.win_rate}% WR)</title></rect>`;
      if (rows.length <= 8 || i % 3 === 0) {
        out += `<text x="${(x + bw / 2).toFixed(1)}" y="${h - 8}" text-anchor="middle" fill="var(--muted)" font-size="9">${esc(String(r[labelKey]).slice(0, 5))}</text>`;
      }
    });
    svg.innerHTML = out;
  }

  function renderMaeMfeScatter() {
    const svg = $("mae-mfe-svg");
    const box = $("excursion-insights");
    if (!svg || !box) return;
    const pts = state.trades.slice(0, 100);
    const w = 460, h = 210, pad = { l: 42, r: 16, t: 16, b: 30 };
    const maxX = Math.max(...pts.map((p) => Number(p.mae_r || 0)), 1.5);
    const maxY = Math.max(...pts.map((p) => Number(p.mfe_r || 0)), 2.5);
    const iw = w - pad.l - pad.r;
    const ih = h - pad.t - pad.b;
    let out = `
      <line x1="${pad.l}" y1="${h - pad.b}" x2="${w - pad.r}" y2="${h - pad.b}" stroke="var(--border)" />
      <line x1="${pad.l}" y1="${pad.t}" x2="${pad.l}" y2="${h - pad.b}" stroke="var(--border)" />
      <text x="${w / 2}" y="${h - 6}" text-anchor="middle" fill="var(--muted)" font-size="10">MAE (Adverse R)</text>
      <text x="12" y="${h / 2}" text-anchor="middle" fill="var(--muted)" font-size="10" transform="rotate(-90 12 ${h / 2})">MFE (Favorable R)</text>
    `;
    pts.forEach((p) => {
      const cx = pad.l + (Number(p.mae_r || 0) / maxX) * iw;
      const cy = h - pad.b - (Number(p.mfe_r || 0) / maxY) * ih;
      const col = p.outcome === "WIN" ? "var(--green)" : "var(--red)";
      out += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4" fill="${col}" opacity="0.78"><title>${esc(p.canonical_symbol)} ${p.r_multiple}R | MAE=${p.mae_r}R, MFE=${p.mfe_r}R</title></circle>`;
    });
    svg.innerHTML = out;

    const excs = state.live?.intelligence?.excursions || {};
    const items = Object.values(excs).filter((e) => e.sample_trades > 0);
    box.innerHTML = items.length
      ? items
          .map(
            (e) => `<div class="item-card">
              <div class="item-head">
                <strong>${esc(e.bot_id)}</strong>
                <span class="mono muted">${e.sample_trades}t · Q90 Win MAE ${e.winner_mae_p90}R · Capture ${(e.median_mfe_capture * 100).toFixed(0)}%</span>
              </div>
              <div class="muted">Avg Slippage: ${e.avg_slippage_pips}p ${e.tca_drag_alert ? '<span class="pill red">TCA DRAG</span>' : ""}</div>
              ${(e.suggestions || [])
                .map((s) => `<div style="margin-top:4px"><span class="pill amber">${esc(s.direction)} ${esc(s.param_name)}</span> ${esc(s.rationale)}</div>`)
                .join("")}
            </div>`
          )
          .join("")
      : `<div class="muted">Excursion &amp; TCA optimization proposals appear automatically as closed trades accumulate.</div>`;
  }

  // ---- View 5: Autopilot, Exception Inbox, Regime/DI, Bandit, Tournament, Memory ----
  function renderAutopilotView(s) {
    const exc = s.exceptions || {};
    const inbox = exc.inbox || [];
    $("exc-summary-pill").textContent = `${exc.open_p0_count || 0} P0 · ${exc.open_advisory_count || 0} Adv`;

    const inboxEl = $("exception-inbox-list");
    inboxEl.innerHTML = inbox.length
      ? inbox
          .map(
            (it) => `<div class="item-card">
              <div class="item-head">
                <span><span class="pill ${it.tier === "T3" ? "red" : "amber"}">${esc(it.tier)}</span> <strong>${esc(it.title)}</strong></span>
                <span class="muted">${esc(it.subject)}</span>
              </div>
              <div class="muted">${esc(it.detail)}</div>
              <div class="head-actions" style="margin-top:6px">
                <button type="button" class="btn-secondary btn-exc-ack" data-id="${esc(it.exception_id)}">Ack</button>
                <button type="button" class="btn-primary btn-exc-res" data-id="${esc(it.exception_id)}">Resolve</button>
              </div>
            </div>`
          )
          .join("")
      : `<div class="item-card"><span class="pill green">ALL CLEAR</span> No exceptions requiring your attention. System is running autonomously.</div>`;

    inboxEl.querySelectorAll(".btn-exc-ack").forEach((b) =>
      b.addEventListener("click", async () => {
        await api(`/api/exceptions/${b.getAttribute("data-id")}/ack`, { method: "POST" });
        toast("Exception acknowledged");
        refreshAll();
      })
    );
    inboxEl.querySelectorAll(".btn-exc-res").forEach((b) =>
      b.addEventListener("click", async () => {
        await api(`/api/exceptions/${b.getAttribute("data-id")}/resolve`, { method: "POST" });
        toast("Exception resolved");
        refreshAll();
      })
    );

    // Autopilot Timeline
    const acts = s.autopilot?.status?.recent_actions || [];
    $("autopilot-timeline").innerHTML = acts.length
      ? acts
          .map(
            (a) => `<div class="item-card">
              <div class="item-head">
                <span><span class="pill">${esc(a.cadence)}</span> <strong>${esc(a.action_type)}</strong></span>
                <span class="mono muted">${esc(a.timestamp.slice(11, 19))} UTC</span>
              </div>
              <div class="muted">${esc(a.detail)}</div>
            </div>`
          )
          .join("")
      : `<div class="muted">Autopilot actions will stream here automatically.</div>`;

    // Regime & FreqAI DI table
    const symReg = s.intelligence?.symbol_regimes || {};
    $("regime-di-body").innerHTML = Object.values(symReg)
      .map(
        (r) => `<tr>
          <td><strong>${esc(r.canonical_symbol)}</strong></td>
          <td><span class="pill">${esc(r.regime)}</span></td>
          <td class="mono">${r.efficiency_ratio}</td>
          <td class="mono">${r.adx}</td>
          <td class="mono">${r.atr_ratio}x</td>
          <td class="mono">${r.dissimilarity_index ?? 0}</td>
          <td><span class="pill ${r.di_status === "EXTREME_OOD" ? "red" : r.di_status === "CAUTION_OOD" ? "amber" : "green"}">${esc(r.di_status || "IN_DISTRIBUTION")}</span></td>
        </tr>`
      )
      .join("");

    // Contextual Bandit table
    const bandit = s.intelligence?.bandit || {};
    const drifts = s.intelligence?.bot_drifts || {};
    $("bandit-table-body").innerHTML = Object.keys(s.intelligence?.bot_routing || {})
      .map((bid) => {
        const b = bandit[bid] || { observations: 0, expected_edge_r: 0, ucb_r: 0, multiplier: 1.0 };
        const d = drifts[bid] || { status: "HEALTHY" };
        return `<tr>
          <td><strong>${esc(bid)}</strong></td>
          <td class="mono">${b.observations}</td>
          <td class="mono ${clsSign(b.expected_edge_r)}">${b.expected_edge_r >= 0 ? "+" : ""}${b.expected_edge_r}R</td>
          <td class="mono">${b.ucb_r}R</td>
          <td class="mono"><strong>${b.multiplier}x</strong></td>
          <td><span class="pill ${d.status === "SHADOW_DEMOTED" ? "red" : d.status === "DECAYING" ? "amber" : "green"}">${esc(d.status)}</span></td>
        </tr>`;
      })
      .join("");

    // Champion vs Challenger Tournament
    const evo = s.intelligence?.evolution || {};
    const champs = evo.champions || {};
    const challs = evo.challengers || {};
    $("tournament-grid").innerHTML = Object.values(champs)
      .map((c) => {
        const cList = challs[c.bot_id] || [];
        return `<div class="item-card">
          <div class="item-head">
            <strong>${esc(c.bot_id)}</strong>
            <span class="pill ${c.status === "MICRO_CANARY" ? "amber" : "green"}">v${c.version} · ${esc(c.status)}</span>
          </div>
          <div class="mono muted">Hash: ${esc(c.genome_hash)} · Live: ${c.live_trades}t (${c.live_expectancy_r}R)</div>
          <div class="muted" style="margin-top:4px">Active Shadow Challengers: ${cList.length}</div>
        </div>`;
      })
      .join("");
    const evs = evo.recent_events || [];
    $("tournament-events").innerHTML = evs.length
      ? evs
          .map(
            (e) => `<div class="item-card"><span class="pill">${esc(e.event_type)}</span> <strong>${esc(e.bot_id)}</strong> — ${esc(e.detail)}</div>`
          )
          .join("")
      : `<div class="muted">No evolution transitions recorded yet.</div>`;

    // Hermes Memory & Dreamer
    const mem = s.memory || {};
    $("memory-meta").textContent = `${mem.total_episodes || 0} indexed FTS5 episodes · Durable file: ${mem.memory_md_path || "MEMORY.md"}`;
    const dream = mem.last_dream;
    $("dream-summary-card").innerHTML = dream
      ? `<strong>Latest Nightly Dream (${esc(dream.date_str)} · ${esc(dream.provider)}):</strong> ${esc(dream.narrative)}`
      : `<strong>Nightly Dreamer Ready:</strong> Consolidates closed trades, MAE/MFE patterns, and distilled lessons automatically at UTC midnight (or click "Run Dream Consolidation").`;
    if (!$("memory-search-input")?.value.trim()) {
      renderMemoryEpisodes(mem.recent_episodes || []);
    }
  }

  function renderMemoryEpisodes(eps) {
    const el = $("memory-results-list");
    if (!el) return;
    el.innerHTML = eps.length
      ? eps
          .map(
            (e) => `<div class="item-card">
              <div class="item-head">
                <span><span class="pill">${esc(e.kind)}</span> <strong>${esc(e.title)}</strong></span>
                <span class="mono muted">${esc(e.regime)} · imp ${e.importance}</span>
              </div>
              <div class="muted">${esc(e.lesson)}</div>
            </div>`
          )
          .join("")
      : `<div class="muted">No matching memory episodes.</div>`;
  }

  // ---- View 7: Bot Controls, Accounts, Autopilot Settings, Health ----
  function renderFleetView(s) {
    const stages = s.lab?.promotion_stages || {};
    $("fleet-cards-grid").innerHTML = (s.fleet || [])
      .map((b) => {
        const syms = Object.entries(b.symbols || {});
        const engs = Object.entries(b.engines || {});
        const symHtml = syms.length
          ? `<div class="sub-head" style="margin:8px 0 4px">Pairs</div><div style="display:flex;flex-wrap:wrap;gap:6px">${syms
              .map(
                ([sym, on]) =>
                  `<label class="inline-check"><input type="checkbox" class="cb-bot-sym" data-bot="${esc(b.bot_id)}" data-sym="${esc(sym)}" ${on ? "checked" : ""} /> ${esc(sym)}</label>`
              )
              .join("")}</div>`
          : "";
        const engHtml = engs.length
          ? `<div class="sub-head" style="margin:8px 0 4px">Engines</div><div style="display:flex;flex-wrap:wrap;gap:6px">${engs
              .map(
                ([eng, on]) =>
                  `<label class="inline-check"><input type="checkbox" class="cb-bot-eng" data-bot="${esc(b.bot_id)}" data-eng="${esc(eng)}" ${on ? "checked" : ""} /> ${esc(eng)}</label>`
              )
              .join("")}</div>`
          : "";
        return `<div class="card" style="padding:14px 16px">
          <div class="item-head">
            <strong>${esc(b.display_name)}</strong>
            <span class="pill ${b.enabled ? "green" : "amber"}">${b.enabled ? "ON" : "PAUSED"}</span>
          </div>
          <div class="mono muted" style="font-size:11px">${esc(b.bot_id)} · Stage: ${esc(stages[b.bot_id] || "SHADOW")} · Eff Risk: ${b.effective_risk_pct}%</div>
          <div class="muted" style="font-size:11px;margin-top:3px">${esc(b.heartbeat?.last_message || "Standby")}</div>
          ${symHtml}
          ${engHtml}
          <div class="head-actions" style="margin-top:10px">
            <button type="button" class="btn-secondary btn-toggle-bot" data-bot="${esc(b.bot_id)}" data-on="${b.enabled ? "0" : "1"}">${b.enabled ? "Pause Bot" : "Enable Bot"}</button>
          </div>
        </div>`;
      })
      .join("");
    $("fleet-cards-grid").querySelectorAll(".btn-toggle-bot").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const bid = btn.getAttribute("data-bot");
        const on = btn.getAttribute("data-on") === "1";
        await api(`/api/bots/${bid}`, { method: "PATCH", body: JSON.stringify({ enabled: on }) });
        toast(`${fmtBot(bid)} ${on ? "enabled" : "paused"} (synced to MT5)`);
        refreshAll();
      })
    );
    $("fleet-cards-grid").querySelectorAll(".cb-bot-sym").forEach((cb) =>
      cb.addEventListener("change", async () => {
        const bid = cb.getAttribute("data-bot");
        const sym = cb.getAttribute("data-sym");
        await api(`/api/bots/${bid}`, { method: "PATCH", body: JSON.stringify({ symbols: { [sym]: cb.checked } }) });
        toast(`${fmtBot(bid)} ${sym} ${cb.checked ? "ON" : "OFF"}`);
        refreshAll();
      })
    );
    $("fleet-cards-grid").querySelectorAll(".cb-bot-eng").forEach((cb) =>
      cb.addEventListener("change", async () => {
        const bid = cb.getAttribute("data-bot");
        const eng = cb.getAttribute("data-eng");
        await api(`/api/bots/${bid}`, { method: "PATCH", body: JSON.stringify({ engines: { [eng]: cb.checked } }) });
        toast(`${fmtBot(bid)} engine ${eng} ${cb.checked ? "ON" : "OFF"}`);
        refreshAll();
      })
    );

    // Accounts & Prop-Firm
    $("accounts-list").innerHTML = (s.accounts || [])
      .map((a) => {
        const c = a.compliance || {};
        return `<div class="item-card">
          <div class="item-head">
            <strong>${esc(a.profile.display_name)}</strong>
            <span class="pill ${c.compliant ? "green" : "red"}">${c.compliant ? "COMPLIANT" : "BREACHED"}</span>
          </div>
          <div class="mono muted">${esc(a.profile.account_type)} · Floor ${fmtMoney(c.hard_floor_equity, false)} · Daily Used ${c.daily_loss_used_pct}% · Days ${c.trading_days_completed}/${c.min_trading_days}</div>
        </div>`;
      })
      .join("");

    // Autopilot Settings Form (only render once so user toggles aren't reset mid-click)
    const form = $("autopilot-settings-form");
    const cfg = s.autopilot?.config || {};
    if (form && !form.dataset.bound) {
      form.dataset.bound = "1";
      const toggles = [
        ["enabled", "Autopilot Enabled"],
        ["auto_protect_naked_sl", "Auto-Attach Missing Stop Loss"],
        ["auto_exit_pre_news", "Pre-News Auto-Exit"],
        ["auto_enforce_prop_rules", "Enforce Account Risk Limits"],
        ["auto_resume_daily_halt", "Auto-Resume Daily Halt at UTC 00:05"],
        ["auto_resume_weekly_halt", "Auto-Resume Weekly Halt Monday"],
        ["auto_rehabilitate_shadow", "Auto-Rehabilitate Shadow Bots"],
        ["auto_promote_full_live", "Automatic Strategy Promotion"],
        ["llm_dreaming_enrichment", "Nightly Memory Consolidation"],
      ];
      form.innerHTML = toggles
        .map(
          ([k, lbl]) =>
            `<label class="inline-check"><input type="checkbox" name="${k}" ${cfg[k] ? "checked" : ""} /> ${esc(lbl)}</label>`
        )
        .join("");
      form.querySelectorAll("input[type=checkbox]").forEach((cb) =>
        cb.addEventListener("change", async () => {
          await api("/api/autopilot/config", {
            method: "PUT",
            body: JSON.stringify({ patch: { [cb.name]: cb.checked } }),
          });
          toast(`Saved Autopilot setting: ${cb.name}`);
        })
      );
    }

    // Watchdog Probes
    const wd = s.ops?.watchdog || {};
    $("watchdog-sub").textContent = `State: ${wd.state || "HEALTHY"} · Clean Streak: ${wd.clean_probes_streak || 0} · Recoveries: ${wd.recoveries_in_window || 0}/${wd.max_recoveries_per_window || 3}`;
    $("watchdog-probes").innerHTML = (wd.probes || [])
      .map(
        (p) => `<div class="item-card">
          <div class="item-head"><strong>${esc(p.name)}</strong><span class="pill ${p.ok ? "green" : "red"}">${p.ok ? "OK" : "FAULT"}</span></div>
          <div class="muted">${esc(p.detail)}</div>
        </div>`
      )
      .join("");

    // Macro News
    const news = s.ops?.news?.upcoming_events || [];
    $("news-events-list").innerHTML = news.length
      ? news
          .slice(0, 12)
          .map(
            (ev) => `<div class="item-card">
              <div class="item-head"><strong>${esc(ev.currency)} · ${esc(ev.title)}</strong><span class="pill ${ev.impact === "HIGH" ? "red" : "amber"}">${esc(ev.impact)}</span></div>
              <div class="mono muted">${esc(ev.scheduled_utc)}</div>
            </div>`
          )
          .join("")
      : `<div class="muted">No upcoming high-impact events loaded.</div>`;
  }

  // ---- Modals (<dialog>) ----
  function openClosePositionModal(pos) {
    state.activeClosePos = pos;
    $("close-pos-meta").textContent = `${pos.direction} ${pos.quantity} ${pos.canonical_symbol} @ ${pos.entry_price} · Floating ${fmtMoney(pos.unrealized_pnl, true)}`;
    $("close-pct-input").value = "100";
    $("close-pos-dialog").showModal();
  }

  function openTradeJournalModal(t) {
    $("tj-pos-id").value = t.position_id;
    $("tj-title").textContent = `Trade Journal · ${t.canonical_symbol} (${t.direction})`;
    $("tj-summary").textContent = `Net ${fmtMoney(t.net_pnl, true)} (${t.r_multiple}R) · MAE ${t.mae_r}R · MFE ${t.mfe_r}R · Regime ${t.regime_at_entry} · Tags: ${(t.mistake_tags || []).join(", ")}`;
    $("tj-grade").value = ["A+", "A", "B", "C", "F"].includes(t.confidence_grade) ? t.confidence_grade : "B";
    $("tj-setup").value = t.setup_tag || t.engine || "";
    $("tj-emotion").value = t.emotion_tag || "Disciplined / Automated";
    $("tj-session").value = t.session_tag || "London Open";
    $("tj-notes").value = t.notes || "";
    $("tj-lessons").value = t.lessons || "";
    $("tj-reviewed").checked = Boolean(t.reviewed);
    $("trade-journal-dialog").showModal();
  }

  function openPeriodModal(periodType, periodKey) {
    $("pj-type").value = periodType;
    $("pj-key").value = periodKey;
    $("pj-title").textContent = `${periodType.toUpperCase()} Reflection · ${periodKey}`;
    const periodTrades = state.trades.filter((t) =>
      periodType === "daily"
        ? String(t.close_time).startsWith(periodKey)
        : periodType === "monthly"
        ? String(t.close_time).startsWith(periodKey)
        : true
    );
    const net = periodTrades.reduce((acc, x) => acc + Number(x.net_pnl || 0), 0);
    $("pj-stats").textContent = `${periodTrades.length} trade(s) · Net ${fmtMoney(net, true)}`;
    const list = $("pj-trades-list");
    list.innerHTML = periodTrades.length
      ? periodTrades
          .map(
            (t) => `<div class="item-card clickable-row" data-pos="${esc(t.position_id)}">
              <strong>${esc(t.canonical_symbol)}</strong> ${esc(t.direction)} · <span class="mono ${clsSign(t.net_pnl)}">${fmtMoney(t.net_pnl, true)}</span> (${t.r_multiple}R)
            </div>`
          )
          .join("")
      : `<div class="muted">No trades closed in this period.</div>`;
    list.querySelectorAll("[data-pos]").forEach((el) =>
      el.addEventListener("click", () => {
        $("period-journal-dialog").close();
        const trd = state.trades.find((x) => x.position_id === el.getAttribute("data-pos"));
        if (trd) openTradeJournalModal(trd);
      })
    );

    const led = (state.analytics?.ledgers?.[periodType] || []).find((r) => r.period_key === periodKey);
    $("pj-mood").value = led?.mood || "Disciplined";
    $("pj-plan").checked = led ? Boolean(led.plan_followed) : true;
    $("pj-notes").value = led?.notes || "";
    $("period-journal-dialog").showModal();
  }

  // ---- Wire Controls ----
  function bindEvents() {
    // Sidebar navigation
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.view = btn.getAttribute("data-view");
        document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${state.view}`));
        if (state.view === "dashboard") renderPerfChart();
        if (state.view === "observatory") renderAllMarketCharts();
      });
    });

    // Observatory market chart switcher tabs
    document.querySelectorAll("#fx-chart-tabs .mkt-tab").forEach((b) =>
      b.addEventListener("click", () => loadMarketChart("fx", b.getAttribute("data-sym")))
    );
    document.querySelectorAll("#crypto-chart-tabs .mkt-tab").forEach((b) =>
      b.addEventListener("click", () => loadMarketChart("crypto", b.getAttribute("data-sym")))
    );
    document.querySelectorAll("#stock-chart-tabs .mkt-tab").forEach((b) =>
      b.addEventListener("click", () => loadMarketChart("stock", b.getAttribute("data-sym")))
    );

    $("btn-open-bot-dashboard")?.addEventListener("click", () =>
      document.querySelector('.nav-btn[data-view="dashboard"]')?.click()
    );
    $("btn-refresh-markets")?.addEventListener("click", async () => {
      await api("/api/terminal/markets/refresh", { method: "POST" });
      toast("Refreshed market data & news feeds");
      refreshObservatoryData();
    });
    $("terminal-cmd-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const cmd = ($("terminal-cmd-input")?.value || "").trim();
      if (cmd) runTerminalCommand(cmd);
    });
    document.querySelectorAll("#terminal-cmd-chips .cmd-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const cmd = chip.getAttribute("data-cmd");
        if (cmd) runTerminalCommand(cmd);
      });
    });
    $("contagion-sim-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const shock_id = $("contagion-shock-select")?.value || "US_CPI_HOT";
      const magnitude = Number($("contagion-mag-select")?.value || 1.0);
      try {
        const res = await api("/api/terminal/contagion", {
          method: "POST",
          body: JSON.stringify({ shock_id, magnitude }),
        });
        state.lastContagion = res.contagion;
        renderContagionResult(res.contagion);
        toast(`Simulated ${res.contagion.label} (${magnitude}x)`);
      } catch (err) {
        toast(err.message);
      }
    });
    $("autopilot-pill")?.addEventListener("click", () => {
      document.querySelector('.nav-btn[data-view="autopilot"]')?.click();
    });

    // Global Bot Scope (Horizontal Underline Tabs matching screenshot)
    document.querySelectorAll("#bot-scope-tabs .scope-btn").forEach((btn) => {
      const botVal = btn.getAttribute("data-bot");
      btn.classList.toggle("active", botVal === state.botScope);
      btn.addEventListener("click", () => {
        state.botScope = botVal || "all";
        localStorage.setItem("jervis_bot_scope", state.botScope);
        document.querySelectorAll("#bot-scope-tabs .scope-btn").forEach((x) => x.classList.toggle("active", x === btn));
        refreshObservatoryData();
        if (state.live) renderOpenPositions(state.live.positions || []);
      });
    });

    // Unit Switcher ($ / % / R)
    document.querySelectorAll(".unit-btn").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-unit") === state.unit);
      b.addEventListener("click", () => {
        state.unit = b.getAttribute("data-unit");
        localStorage.setItem("jervis_unit", state.unit);
        document.querySelectorAll(".unit-btn").forEach((x) => x.classList.toggle("active", x === b));
        renderAllAnalyticsViews();
      });
    });

    // Privacy & Theme
    const privBtn = $("btn-privacy");
    privBtn.classList.toggle("active", state.privacy);
    privBtn.setAttribute("aria-pressed", state.privacy ? "true" : "false");
    privBtn.addEventListener("click", () => {
      state.privacy = !state.privacy;
      localStorage.setItem("jervis_privacy", state.privacy ? "1" : "0");
      privBtn.classList.toggle("active", state.privacy);
      privBtn.setAttribute("aria-pressed", state.privacy ? "true" : "false");
      renderLiveState();
      renderAllAnalyticsViews();
    });
    $("btn-theme").addEventListener("click", toggleTheme);
    $("btn-sync").addEventListener("click", async () => {
      const btn = $("btn-sync");
      btn.textContent = "Syncing…";
      btn.disabled = true;
      try {
        const res = await api("/api/sync", { method: "POST" });
        if (res.state) {
          state.live = res.state;
          renderLiveState();
        }
        await refreshObservatoryData();
        toast(`Synced MT5 & live feeds (${res.total_stored_trades || 0} trades)`);
      } catch (err) {
        toast(`Sync failed: ${err.message}`);
      } finally {
        btn.textContent = "Sync";
        btn.disabled = false;
      }
    });

    // Chart mode buttons
    document.querySelectorAll("#chart-mode-group .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.chartMode = b.getAttribute("data-mode");
        state.dragStartIdx = null;
        state.dragEndIdx = null;
        document.querySelectorAll("#chart-mode-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        renderPerfChart();
      });
    });

    // Journal mode & calendar nav
    document.querySelectorAll("#journal-mode-group .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.journalMode = b.getAttribute("data-jmode");
        document.querySelectorAll("#journal-mode-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        renderJournalView();
      });
    });
    $("cal-prev").addEventListener("click", () => {
      state.calMonth -= 1;
      if (state.calMonth < 1) {
        state.calMonth = 12;
        state.calYear -= 1;
      }
      refreshObservatoryData();
    });
    $("cal-next").addEventListener("click", () => {
      state.calMonth += 1;
      if (state.calMonth > 12) {
        state.calMonth = 1;
        state.calYear += 1;
      }
      refreshObservatoryData();
    });

    // Trade Log Filters & CSV Export
    let searchTimer = null;
    $("tl-search").addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(refreshObservatoryData, 220);
    });
    ["tl-symbol", "tl-outcome", "tl-direction", "tl-shadow"].forEach((id) =>
      $(id).addEventListener("change", refreshObservatoryData)
    );
    $("btn-export-csv").addEventListener("click", () => {
      window.location.href = `/api/observatory/export/csv?bot=${encodeURIComponent(state.botScope)}`;
    });
    $("btn-view-all-trades").addEventListener("click", () =>
      document.querySelector('.nav-btn[data-view="tradelog"]').click()
    );
    $("btn-jump-inbox").addEventListener("click", () =>
      document.querySelector('.nav-btn[data-view="autopilot"]').click()
    );

    // Autopilot & Evolution Actions
    $("btn-run-rollover").addEventListener("click", async () => {
      await api("/api/autopilot/rollover", { method: "POST" });
      toast("Daily Rollover + Nightly Dreamer completed");
      refreshAll();
    });
    $("btn-run-evolution").addEventListener("click", async () => {
      await api("/api/autopilot/evolution", { method: "POST" });
      toast("Weekend Evolution 5-Gate Gauntlet completed");
      refreshAll();
    });
    $("btn-run-dream").addEventListener("click", async () => {
      await api("/api/memory/dream", { method: "POST", body: JSON.stringify({ allow_llm: false }) });
      toast("Dream consolidation indexed into FTS5 Memory");
      refreshAll();
    });
    $("btn-memory-search").addEventListener("click", async () => {
      const q = encodeURIComponent(($("memory-search-input").value || "").trim());
      const res = await api(`/api/memory/search?q=${q}`);
      renderMemoryEpisodes(res.episodes || []);
    });

    // System Mode & Emergency Flatten
    $("btn-resume-sys").addEventListener("click", async () => {
      await api("/api/system/resume", { method: "POST", body: JSON.stringify({ reason: "Observatory Resume" }) });
      toast("System resumed RUNNING");
      refreshAll();
    });
    $("btn-pause-sys").addEventListener("click", async () => {
      await api("/api/system/pause", { method: "POST", body: JSON.stringify({ reason: "Observatory Pause" }) });
      toast("System PAUSED");
      refreshAll();
    });
    $("btn-emergency-flatten").addEventListener("click", () => {
      $("flatten-confirm-input").value = "";
      $("flatten-dialog").showModal();
    });
    $("btn-exec-flatten").addEventListener("click", async () => {
      const phrase = $("flatten-confirm-input").value.trim();
      try {
        await api("/api/system/emergency-flatten", {
          method: "POST",
          body: JSON.stringify({ confirm_phrase: phrase, reason: "Observatory Emergency Flatten" }),
        });
        $("flatten-dialog").close();
        toast("Emergency Flatten executed & verified");
        refreshAll();
      } catch (err) {
        toast(err.message);
      }
    });

    // Close Position Modal
    document.querySelectorAll(".preset-btn").forEach((b) =>
      b.addEventListener("click", () => {
        document.querySelectorAll(".preset-btn").forEach((x) => x.classList.toggle("active", x === b));
        $("close-pct-input").value = b.getAttribute("data-pct");
      })
    );
    $("btn-confirm-close-pos").addEventListener("click", async () => {
      const pos = state.activeClosePos;
      if (!pos) return;
      const pct = Math.max(1, Math.min(100, Number($("close-pct-input").value || 100)));
      try {
        await api(`/api/positions/${encodeURIComponent(pos.position_id)}/close`, {
          method: "POST",
          body: JSON.stringify({ percent: pct }),
        });
        $("close-pos-dialog").close();
        toast(`Closed ${pct}% of ${pos.canonical_symbol}`);
        refreshAll();
      } catch (err) {
        toast(err.message);
      }
    });

    // Trade & Period Journal Forms
    $("btn-tj-close").addEventListener("click", () => $("trade-journal-dialog").close());
    $("tj-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const pid = $("tj-pos-id").value;
      await api(`/api/journal/trade/${encodeURIComponent(pid)}`, {
        method: "PUT",
        body: JSON.stringify({
          grade: $("tj-grade").value,
          setup_tag: $("tj-setup").value,
          emotion_tag: $("tj-emotion").value,
          session_tag: $("tj-session").value,
          notes: $("tj-notes").value,
          lessons: $("tj-lessons").value,
          reviewed: $("tj-reviewed").checked,
        }),
      });
      $("trade-journal-dialog").close();
      toast("Trade journal saved");
      refreshObservatoryData();
    });

    $("btn-pj-close").addEventListener("click", () => $("period-journal-dialog").close());
    $("pj-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const ptype = $("pj-type").value;
      const pkey = $("pj-key").value;
      await api(`/api/journal/period/${ptype}/${encodeURIComponent(pkey)}`, {
        method: "PUT",
        body: JSON.stringify({
          mood: $("pj-mood").value,
          plan_followed: $("pj-plan").checked,
          notes: $("pj-notes").value,
        }),
      });
      $("period-journal-dialog").close();
      toast("Period reflection saved");
      refreshObservatoryData();
    });

    // Reset dialog.returnValue on close per Modern Web Guidance
    document.querySelectorAll("dialog").forEach((d) =>
      d.addEventListener("close", () => {
        d.returnValue = "";
      })
    );

    // Optional Developer Stress Drills
    document.querySelectorAll(".drill-btn").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const sc = btn.getAttribute("data-drill");
        await api("/api/stress/run", { method: "POST", body: JSON.stringify({ scenario: sc }) });
        toast(`Ran sandbox drill: ${sc}`);
        refreshAll();
      })
    );

    window.addEventListener("resize", () => {
      if (state.view === "dashboard") renderPerfChart();
      if (state.view === "observatory") renderAllMarketCharts();
    });
    window.addEventListener("storage", (e) => {
      if (e.key === "color-scheme") {
        const meta = document.querySelector('meta[name="color-scheme"]');
        if (meta) meta.content = e.newValue || "light dark";
      }
    });
  }

  installDialogLightDismissFallback();
  bindEvents();
  refreshAll();
  connectSSE();
  setInterval(refreshObservatoryData, 8000);
})();
