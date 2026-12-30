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
      stock: { sym: "SCOM", data: null },
    },
    moversScope: "NSE",
    moversTab: "gainers",
    moversData: null,
    polySelectedId: null,
    lastTapePrices: {},
    lastClosedTradesCount: null,
    lastFeedRefreshAt: "",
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

  // ---- Three-State Theme Toggle synced with [data-theme] & <meta name="color-scheme"> ----
  function getRenderedScheme() {
    const attr = document.documentElement.getAttribute("data-theme");
    if (attr === "light" || attr === "dark" || attr === "terminal") return attr;
    return "terminal";
  }

  function syncThemeBadge() {
    const cur = getRenderedScheme();
    const lbl = $("theme-label");
    if (lbl) lbl.textContent = cur === "terminal" ? "TERM" : cur === "dark" ? "DARK" : "LIGHT";
  }

  function toggleTheme() {
    const order = ["terminal", "dark", "light"];
    const idx = order.indexOf(getRenderedScheme());
    const target = order[(idx + 1) % order.length];
    document.documentElement.setAttribute("data-theme", target);
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.content = target === "light" ? "light" : "dark";
    try {
      localStorage.setItem("color-scheme", target);
    } catch (_) {}
    syncThemeBadge();
    renderPerfChart();
    if (window.JervisTerminalPro?.onThemeChange) window.JervisTerminalPro.onThemeChange();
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

  // ---- Live SSE Stream (100% Automatic MT5 & Feed Sync — Zero Manual Clicking) ----
  let _autoRefreshPending = false;
  function scheduleAutoObservatoryRefresh() {
    if (_autoRefreshPending) return;
    _autoRefreshPending = true;
    setTimeout(async () => {
      _autoRefreshPending = false;
      await refreshObservatoryData();
    }, 350);
  }

  function connectSSE() {
    const es = new EventSource("/api/stream");
    const onStateEvent = (ev) => {
      try {
        const snap = JSON.parse(ev.data);
        state.live = snap;
        if (!state.isChartDragging) {
          renderLiveState();
        }
        const sys = snap.system || {};
        const closedCnt = Number(sys.closed_trades_count ?? -1);
        const feedTs = String(sys.last_feed_refresh_at || "");
        if (state.lastClosedTradesCount !== null && closedCnt >= 0 && closedCnt !== state.lastClosedTradesCount) {
          scheduleAutoObservatoryRefresh();
        }
        if (closedCnt >= 0) state.lastClosedTradesCount = closedCnt;
        if (state.lastFeedRefreshAt && feedTs && feedTs !== state.lastFeedRefreshAt) {
          scheduleAutoObservatoryRefresh();
        }
        if (feedTs) state.lastFeedRefreshAt = feedTs;
        const badge = $("autosync-status-badge");
        if (badge) {
          const hm = String(sys.last_auto_sync_at || snap.timestamp || "").slice(11, 19);
          badge.innerHTML = `<span class="dot ${snap.account?.connected ? "green" : "amber"}"></span> AUTO-SYNC ${hm ? hm + "Z" : "LIVE"}`;
        }
      } catch (_) {}
    };
    es.addEventListener("state", onStateEvent);
    es.addEventListener("quotes_tick", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        const quotes = msg.quotes || {};
        const livePositions = msg.open_positions || null;
        if (livePositions && state.live) {
          state.live.positions = livePositions;
        }
        window.JervisTerminalPro?.onLiveTick?.(quotes, livePositions);
        window.JervisProSuite?.onLiveTick?.(quotes, livePositions);
        Object.entries(quotes).forEach(([sym, q]) => {
          const chip = document.querySelector(`#live-ticker-tape .tape-chip[data-tapesym="${sym}"]`);
          if (chip) {
            const prev = state.lastTapePrices[sym];
            const px = Number(q.price);
            const chg = Number(q.change_pct || 0);
            const spans = chip.querySelectorAll("span");
            if (spans.length >= 2) {
              const pfx = q.currency === "KES" && sym !== "NASI" ? "KES " : sym.endsWith("USDT") ? "$" : "";
              spans[0].textContent = `${pfx}${px.toLocaleString(undefined, { maximumFractionDigits: q.digits ?? 2 })}`;
              spans[1].textContent = `${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%`;
              spans[1].className = clsSign(chg);
            }
            if (prev != null && px !== prev) {
              chip.classList.remove("flash-up", "flash-dn");
              void chip.offsetWidth;
              chip.classList.add(px > prev ? "flash-up" : "flash-dn");
            }
            state.lastTapePrices[sym] = px;
          }
        });
      } catch (_) {}
    });
    es.addEventListener("news_tick", (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        const heads = msg.headlines || [];
        if (heads.length && state.terminalHome) {
          state.terminalHome.top_news = heads;
          const wire = $("obs-news-wire");
          if (wire) {
            const globalNews = heads.filter((n) => n.category !== "NSE_KENYA");
            const showNews = globalNews.length ? globalNews : heads;
            wire.innerHTML = showNews
              .slice(0, 8)
              .map(
                (n) => `<div class="item-card"><div class="item-head"><span class="pill">${esc(n.category)}</span><span class="pill ${n.sentiment === "BULLISH" ? "green" : n.sentiment === "BEARISH" ? "red" : ""}">${esc(n.sentiment)}</span></div><div>${n.url ? `<a href="${esc(n.url)}" target="_blank" rel="noopener" style="color:var(--text);text-decoration:none"><strong>${esc(n.title)}</strong></a>` : `<strong>${esc(n.title)}</strong>`}</div><div class="muted">${esc(n.source)} · ${(n.tickers || []).join(", ")}</div></div>`
              )
              .join("");
          }
        }
      } catch (_) {}
    });
    es.onmessage = onStateEvent;
    es.onerror = () => {
      if ($("conn-dot")) $("conn-dot").className = "dot amber";
      if ($("conn-label")) $("conn-label").textContent = "Reconnecting…";
      if (es.readyState === EventSource.CLOSED) {
        try { es.close(); } catch (_) {}
        setTimeout(connectSSE, 3000);
      }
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
    const haltDetail = sys.mode_reason ? ` — ${sys.mode_reason}` : "";
    const haltTag =
      sys.halt_reason && sys.halt_reason !== "NONE"
        ? `${sys.mode || "PAUSED"} (${sys.halt_reason})`
        : sys.mode || "PAUSED";
    if (p0 > 0) {
      pill.className = "ap-pill crit";
      pillDot.className = "dot red";
      pillTxt.textContent = `P0 · ${p0}`;
      $("p0-banner").classList.remove("hidden");
      $("p0-banner-text").textContent =
        sys.mode !== "RUNNING"
          ? `${haltTag}${haltDetail} · ${p0} P0 alert(s) open.`
          : `${p0} P0 Critical Escalation(s) require immediate human review.`;
    } else if (sys.mode && sys.mode !== "RUNNING") {
      pill.className = sys.mode === "HALTED_RISK" ? "ap-pill crit" : "ap-pill warn";
      pillDot.className = sys.mode === "HALTED_RISK" ? "dot red" : "dot amber";
      pillTxt.textContent = haltTag;
      $("p0-banner").classList.remove("hidden");
      $("p0-banner-text").textContent = `${haltTag}${haltDetail || " — trading entries paused."}`;
    } else if (!ap.enabled) {
      pill.className = "ap-pill warn";
      pillDot.className = "dot amber";
      pillTxt.textContent = "Manual Mode";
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
      modePill.title = sys.mode_reason || modePill.textContent;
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
    const fullBars = pack.bars || [];
    const sym = pack.symbol || q.symbol || "—";
    const chgPct = Number(q.change_pct || 0);
    const px = Number(q.price || (fullBars.length ? fullBars[fullBars.length - 1].close : 0));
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
    const h = 148;
    const pad = { l: 10, r: 54, t: 10, b: 18 };
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);

    if (fullBars.length < 2) {
      svg.innerHTML = `<text x="${w / 2}" y="${h / 2}" text-anchor="middle" fill="var(--muted)" font-size="11">Loading chart…</text>`;
      return;
    }

    const FX = window.JervisChartFX;
    const dataKey = `mkt:${svgId}:${sym}:${fullBars.length}`;
    const vp = FX && fullBars.length >= 16 ? FX.getViewport(svg, dataKey, fullBars.length) : { start: 0, end: fullBars.length };
    const bars = fullBars.slice(vp.start, vp.end);

    const closes = bars.map((b) => Number(b.close));
    let minV = Math.min(...closes);
    let maxV = Math.max(...closes);
    if (Math.abs(maxV - minV) < 1e-9) {
      minV *= 0.999;
      maxV *= 1.001;
    }
    const span = maxV - minV;
    minV -= span * 0.04;
    maxV += span * 0.04;

    const iw = w - pad.l - pad.r;
    const ih = h - pad.t - pad.b;
    const xAt = (i) => pad.l + (i / Math.max(1, closes.length - 1)) * iw;
    const yAt = (v) => pad.t + ((maxV - v) / (maxV - minV)) * ih;

    const isUp = closes[closes.length - 1] >= closes[0];
    const stroke = isUp ? "var(--pos)" : "var(--neg)";
    const gid = `grad_${svgId}`;

    let body = `<defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${stroke}" stop-opacity="0.22"/><stop offset="100%" stop-color="${stroke}" stop-opacity="0.01"/></linearGradient></defs>`;
    for (let g = 0; g <= 2; g++) {
      const gv = minV + ((maxV - minV) * g) / 2;
      const gy = yAt(gv);
      body += `<line x1="${pad.l}" y1="${gy.toFixed(1)}" x2="${w - pad.r}" y2="${gy.toFixed(1)}" stroke="var(--border)" stroke-dasharray="2,2" />`;
      body += `<text x="${w - pad.r + 4}" y="${(gy + 3).toFixed(1)}" fill="var(--muted)" font-size="9" font-family="var(--font-mono)">${gv.toFixed(digs > 2 ? 3 : 1)}</text>`;
    }
    const pts = closes.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
    const baseY = h - pad.b;
    body += `<polygon points="${pad.l},${baseY} ${pts} ${xAt(closes.length - 1).toFixed(1)},${baseY}" fill="url(#${gid})" />`;
    body += `<polyline points="${pts}" fill="none" stroke="${stroke}" stroke-width="1.6" stroke-linejoin="round" />`;
    svg.innerHTML = body;

    if (FX) {
      FX.attachInteractiveViewport(svg, {
        dataKey,
        totalLen: fullBars.length,
        sliceStart: vp.start,
        sliceLen: bars.length,
        width: w,
        height: h,
        pad,
        minVal: minV,
        maxVal: maxV,
        formatY: (v) => Number(v).toFixed(digs > 2 ? 3 : 2),
        getXLabel: (localIdx) => {
          const b = bars[localIdx];
          return b && Number(b.ts) > 1e8 ? FX.fmtTs(b.ts).slice(5) : `#${vp.start + localIdx + 1}`;
        },
        onHover: (localIdx) => {
          const b = bars[localIdx];
          if (!b) return;
          const tsStr = Number(b.ts) > 1e8 ? FX.fmtTs(b.ts).slice(5) : `Bar ${vp.start + localIdx + 1}`;
          const barPct = closes[0] ? ((closes[localIdx] - closes[0]) / closes[0]) * 100 : chgPct;
          renderHead(closes[localIdx], barPct, tsStr);
        },
        onLeave: () => renderHead(px, chgPct, q.name || ""),
        getTooltipHtml: (localIdx) => {
          const b = bars[localIdx];
          if (!b) return "";
          const dt = Number(b.ts) > 1e8 ? FX.fmtTs(b.ts) : `Bar #${vp.start + localIdx + 1}`;
          const c = Number(b.close), o = Number(b.open ?? c), hi = Number(b.high ?? c), lo = Number(b.low ?? c);
          const barChg = o > 0 ? ((c - o) / o) * 100 : 0;
          return `<div class="tt-head"><span>${esc(sym)}</span><span class="mono muted">${esc(dt)}</span></div>
            <div class="tt-row"><span>Open → Close</span><strong class="${barChg >= 0 ? "pos" : "neg"}">${curPrefix}${o.toFixed(digs)} → ${curPrefix}${c.toFixed(digs)}</strong></div>
            <div class="tt-row"><span>High / Low</span><strong>${curPrefix}${hi.toFixed(digs)} / ${curPrefix}${lo.toFixed(digs)}</strong></div>`;
        },
        onViewportChange: () => renderMarketChart(svgId, headId, pack),
      });
    }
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
      const res = await api(`/api/terminal/chart/${encodeURIComponent(sym)}?count=120`);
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
    if (!state.marketCharts.stock.data && (mc.nse || mc.stocks)) state.marketCharts.stock.data = mc.nse || mc.stocks;
    renderAllMarketCharts();
    renderLiveTickerTape(m);
    renderObservatoryMovers(h.nse_movers, m.nse_kenya);
    renderPredictionMarkets(h.prediction_markets);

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
    const fullSpark = b.sparkline || [];
    const sSvg = $("obs-bots-spark-svg");
    const drawBotSpark = () => {
      if (!sSvg) return;
      if (fullSpark.length < 2) {
        sSvg.innerHTML = `<text x="210" y="48" text-anchor="middle" fill="var(--muted)" font-size="11">Awaiting closed bot trades for sparkline…</text>`;
        return;
      }
      const FX = window.JervisChartFX;
      const W = 420, H = 86, pad = { l: 8, r: 52, t: 8, b: 14 };
      const dataKey = `obsspark:${fullSpark.length}`;
      const vp = FX && fullSpark.length >= 16 ? FX.getViewport(sSvg, dataKey, fullSpark.length) : { start: 0, end: fullSpark.length };
      const spark = fullSpark.slice(vp.start, vp.end);
      const vals = spark.map((x) => Number(x.cum_pnl));
      const mn = Math.min(...vals, 0);
      const mx = Math.max(...vals, 0) + 1e-6;
      const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
      const pts = spark
        .map((x, i) => {
          const px = pad.l + (i / Math.max(1, spark.length - 1)) * iw;
          const py = pad.t + ((mx - Number(x.cum_pnl)) / (mx - mn)) * ih;
          return `${px.toFixed(1)},${py.toFixed(1)}`;
        })
        .join(" ");
      const col = vals[vals.length - 1] >= 0 ? "var(--green)" : "var(--red)";
      sSvg.innerHTML = `<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="2" />`;
      if (FX) {
        FX.attachInteractiveViewport(sSvg, {
          dataKey,
          totalLen: fullSpark.length,
          sliceStart: vp.start,
          sliceLen: spark.length,
          width: W,
          height: H,
          pad,
          minVal: mn,
          maxVal: mx,
          formatY: (v) => fmtMoney(v, true),
          getXLabel: (localIdx) => String(spark[localIdx]?.date || `#${vp.start + localIdx + 1}`).slice(5, 16),
          getTooltipHtml: (localIdx) => {
            const pt = spark[localIdx];
            if (!pt) return "";
            return `<div class="tt-head"><span>Bot Fleet Equity</span><span class="mono muted">${esc(String(pt.date || `#${vp.start + localIdx + 1}`).slice(0, 16))}</span></div>
              <div class="tt-row"><span>Cumulative P&amp;L</span><strong class="${clsSign(pt.cum_pnl)}">${fmtMoney(pt.cum_pnl, true)}</strong></div>`;
          },
          onViewportChange: drawBotSpark,
        });
      }
    };
    drawBotSpark();

    // 2. Unified Portfolio Summary (USD & KES — Live MT5 Equity + Real User Holdings Only)
    if ($("obs-port-summary")) {
      const hasPersonal = Number(ps.personal_holdings_usd || 0) > 0;
      $("obs-port-summary").innerHTML = `
        <div class="item-card">
          <div class="item-head"><strong>${hasPersonal ? "Total Net Worth (Live MT5 + Holdings)" : "Live MT5 Account Equity"}</strong><span class="mono"><strong>${fmtMoney(ps.total_nav_usd, false)}</strong></span></div>
          <div class="mono muted">KES ${Number(ps.total_nav_kes || 0).toLocaleString()} @ USD/KES ${ps.usdkes_rate}</div>
        </div>
        <div class="item-card">
          <div class="item-head"><span>1-Day 95% VaR / CVaR</span><span class="mono">${fmtMoney(pr.var_95_1d_usd, false)} (${pr.var_95_1d_pct}%)</span></div>
          <div class="muted">${hasPersonal ? `Est. Passive Yield: ${fmtMoney(ps.projected_annual_income_usd, false)}/yr` : "Zero demo holdings · Click + Add Holding to track real equities, bonds, or spot assets"}</div>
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
      $("obs-nse-sub").textContent = `${nse.session?.phase || "NSE"} · ${nse.total_mcap_kes || ""} · ${nse.source === "afx_nse_live" ? "LIVE" : "BASE"}`;
    }
    if ($("obs-nse-macro")) {
      const cbk = nse.cbk_macro || {};
      const nasi = (nse.indices || []).find((x) => x.symbol === "NASI");
      $("obs-nse-macro").textContent = `NASI ${nasi ? nasi.price : "—"} (${nse.nasi_ytd || ""}) · CBK CBR ${cbk.cbr_pct}% · 91d T-Bill ${cbk.tbill_91d_pct}% · USD/KES ${cbk.usdkes_indicative}`;
    }
    const nseRows = (nse.stocks || []).slice(0, 10);
    if ($("obs-nse-body")) {
      $("obs-nse-body").innerHTML = nseRows
        .map(
          (q) => `<tr class="clickable-row" data-tk="${esc(q.symbol)}"><td><strong>${esc(q.symbol)}</strong> <span class="muted">${esc(q.sector.slice(0, 9))}</span></td><td class="num mono">${q.price}</td><td class="num mono ${clsSign(q.change_pct)}">${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%</td><td class="num mono">${q.dividend_yield_pct != null ? q.dividend_yield_pct + "%" : "—"}</td></tr>`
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

    // 4. Dedicated Kenya NSE News & Corporate Actions + Global Macro Wire
    const keNews = h.kenya_news || [];
    const corpActs = nse.corporate_actions || [];
    if ($("obs-ke-news-badge")) {
      $("obs-ke-news-badge").textContent = `${keNews.length} KE Stories · ${corpActs.length} Divs`;
    }
    if ($("obs-nse-corp-actions")) {
      $("obs-nse-corp-actions").innerHTML = corpActs
        .slice(0, 5)
        .map((a) => `<span class="corp-chip"><strong style="color:var(--amber)">${esc(a.symbol)}</strong> ${esc(a.action.slice(0, 38))} <span class="muted">(${esc(a.date)})</span></span>`)
        .join("");
    }
    if ($("obs-kenya-news-wire")) {
      $("obs-kenya-news-wire").innerHTML = keNews.length
        ? keNews
            .slice(0, 10)
            .map(
              (n) => `<div class="item-card">
                <div class="item-head">
                  <span class="pill amber">${esc(n.source)}</span>
                  <span class="pill ${n.sentiment === "BULLISH" ? "green" : n.sentiment === "BEARISH" ? "red" : ""}">${esc(n.sentiment)}</span>
                </div>
                <div style="margin-top:3px">${n.url ? `<a href="${esc(n.url)}" target="_blank" rel="noopener" style="color:var(--text);text-decoration:none"><strong>${esc(n.title)}</strong></a>` : `<strong>${esc(n.title)}</strong>`}</div>
                <div class="mono muted" style="font-size:10.5px;margin-top:2px">${esc((n.tickers || []).join(", "))}</div>
              </div>`
            )
            .join("")
        : `<div class="muted">Live Kenyan stock market headlines will populate automatically.</div>`;
    }

    if ($("obs-news-wire")) {
      const globalNews = (h.top_news || []).filter((n) => n.category !== "NSE_KENYA");
      const showNews = globalNews.length ? globalNews : (h.top_news || []);
      $("obs-news-wire").innerHTML = showNews
        .slice(0, 8)
        .map(
          (n) => `<div class="item-card"><div class="item-head"><span class="pill">${esc(n.category)}</span><span class="pill ${n.sentiment === "BULLISH" ? "green" : n.sentiment === "BEARISH" ? "red" : ""}">${esc(n.sentiment)}</span></div><div>${n.url ? `<a href="${esc(n.url)}" target="_blank" rel="noopener" style="color:var(--text);text-decoration:none"><strong>${esc(n.title)}</strong></a>` : `<strong>${esc(n.title)}</strong>`}</div><div class="muted">${esc(n.source)} · ${(n.tickers || []).join(", ")}</div></div>`
        )
        .join("");
    }
    if ($("obs-indices-strip")) {
      const gIdx = [
        ...(m.global_indices || []).slice(0, 5),
        ...(m.us_equities || []).slice(0, 5),
        ...(m.commodities || []).slice(0, 4),
      ];
      $("obs-indices-strip").innerHTML = gIdx
        .map(
          (q) => `<div class="item-card clickable-row" data-idxsym="${esc(q.symbol)}"><div class="item-head"><strong>${esc(q.symbol)} · ${esc(q.name)}</strong><span class="mono ${clsSign(q.change_pct)}">${q.price} (${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%)</span></div></div>`
        )
        .join("");
      $("obs-indices-strip").querySelectorAll("[data-idxsym]").forEach((row) =>
        row.addEventListener("click", () => {
          const sym = row.getAttribute("data-idxsym");
          if (sym && window.JervisTerminalPro?.openChartSymbol) window.JervisTerminalPro.openChartSymbol(sym);
        })
      );
    }
  }

  function renderLiveTickerTape(markets) {
    const tape = $("live-ticker-tape");
    if (!tape || !markets) return;
    const bySym = {};
    [
      ...(markets.nse_kenya?.indices || []),
      ...(markets.nse_kenya?.stocks || []),
      ...(markets.forex?.quotes || []),
      ...(markets.global_indices || []),
      ...(markets.us_equities || []),
      ...(markets.commodities || []),
      ...(markets.rates || []),
      ...(markets.crypto?.quotes || []),
    ].forEach((q) => {
      if (q && q.symbol) bySym[q.symbol] = q;
    });
    const order = [
      "NASI", "SCOM", "EQTY", "KCB", "USDKES",
      "EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "BRENT", "WTI",
      "NAS100", "NVDA", "AAPL", "MSFT", "TSLA", "US10Y", "CA10Y", "BTCUSDT", "ETHUSDT",
    ];
    const keSet = new Set(["NASI", "SCOM", "EQTY", "KCB", "EABL", "SCBK", "USDKES"]);
    tape.innerHTML = order
      .map((s) => bySym[s])
      .filter(Boolean)
      .map((q) => {
        const prev = state.lastTapePrices[q.symbol];
        let flash = "";
        if (prev != null && q.price !== prev) flash = q.price > prev ? "flash-up" : "flash-dn";
        state.lastTapePrices[q.symbol] = q.price;
        const pfx = q.currency === "KES" && q.symbol !== "NASI" ? "KES " : q.market === "CRYPTO" ? "$" : "";
        return `<button type="button" class="tape-chip ${keSet.has(q.symbol) ? "ke" : ""} ${flash}" data-tapesym="${esc(q.symbol)}" title="${esc(q.name)} — Click to open Pro Chart">
          <strong style="${keSet.has(q.symbol) ? "color:var(--amber)" : ""}">${esc(q.symbol)}</strong>
          <span>${pfx}${Number(q.price).toLocaleString(undefined, { maximumFractionDigits: q.digits ?? 2 })}</span>
          <span class="${clsSign(q.change_pct)}">${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%</span>
        </button>`;
      })
      .join("");
    tape.querySelectorAll(".tape-chip").forEach((btn) =>
      btn.addEventListener("click", () => {
        const sym = btn.getAttribute("data-tapesym");
        if (sym && window.JervisTerminalPro?.openChartSymbol) {
          window.JervisTerminalPro.openChartSymbol(sym);
        }
      })
    );
  }

  async function loadObservatoryMovers(scope = state.moversScope, tab = state.moversTab) {
    state.moversScope = scope;
    state.moversTab = tab;
    try {
      const res = await api(`/api/terminal/movers?scope=${encodeURIComponent(scope)}&tab=${encodeURIComponent(tab)}&limit=16`);
      state.moversData = res.movers;
      renderObservatoryMovers(res.movers, state.terminalHome?.markets?.nse_kenya);
    } catch (_) {}
  }

  function renderObservatoryMovers(moversPack, nseMeta) {
    const pack = state.moversData || moversPack;
    const tbody = $("obs-movers-body");
    const bBar = $("obs-nse-breadth-bar");
    if (bBar && nseMeta) {
      const br = nseMeta.breadth || { total: 0, advancers: 0, decliners: 0, unchanged: 0 };
      const tot = Math.max(1, Number(br.total || 1));
      const advW = ((Number(br.advancers || 0) / tot) * 100).toFixed(1);
      const decW = ((Number(br.decliners || 0) / tot) * 100).toFixed(1);
      bBar.innerHTML = `
        <span style="color:var(--amber)"><strong>NSE BREADTH</strong></span>
        <span class="pos">▲ ${br.advancers || 0} Adv</span>
        <span class="neg">▼ ${br.decliners || 0} Dec</span>
        <span class="muted">■ ${br.unchanged || 0} Unch</span>
        <div class="breadth-bar"><div class="breadth-adv" style="width:${advW}%"></div><div class="breadth-dec" style="width:${decW}%"></div></div>
        <span class="muted">${esc(nseMeta.total_mcap_kes || "")} ${nseMeta.nasi_ytd ? `· YTD ${esc(nseMeta.nasi_ytd)}` : ""}</span>`;
    }
    if (!tbody || !pack) return;
    if ($("obs-movers-meta")) {
      $("obs-movers-meta").textContent = `${pack.scope} · ${pack.tab.toUpperCase()} (${pack.count})`;
    }
    tbody.innerHTML = (pack.rows || [])
      .map((r) => {
        const extra = r.dividend_yield_pct != null ? `${r.dividend_yield_pct}% div` : r.pe_ratio != null ? `${r.pe_ratio}x PE` : r.sector;
        return `<tr class="clickable-row" data-msym="${esc(r.symbol)}">
          <td class="num mono muted">${r.rank}</td>
          <td><strong style="color:var(--amber)">${esc(r.symbol)}</strong></td>
          <td class="muted">${esc(String(r.name || "").slice(0, 22))}</td>
          <td class="num mono">${r.currency === "KES" ? "KES " : ""}${r.price}</td>
          <td class="num mono ${clsSign(r.change_pct)}"><strong>${r.change_pct >= 0 ? "+" : ""}${r.change_pct}%</strong></td>
          <td class="num mono muted">${fmtCompactNum(r.volume)}</td>
          <td class="num mono ${r.vol_ratio >= 1.8 ? "pos" : "muted"}">${r.vol_ratio}x</td>
          <td class="num mono muted">${esc(extra || "—")}</td>
        </tr>`;
      })
      .join("");
    tbody.querySelectorAll("tr[data-msym]").forEach((tr) =>
      tr.addEventListener("click", () => {
        const sym = tr.getAttribute("data-msym");
        if (sym) runTerminalCommand(`${sym} FA`);
      })
    );
  }

  function renderPredictionMarkets(polyPack) {
    const listEl = $("obs-poly-list");
    const detEl = $("obs-poly-detail");
    if (!listEl || !polyPack) return;
    const mkts = polyPack.markets || [];
    if ($("obs-poly-meta")) {
      $("obs-poly-meta").textContent = `${polyPack.source === "polymarket_live" ? "POLYMARKET LIVE" : "CACHED"} · ${mkts.length} mkts`;
    }
    if (!mkts.length) {
      if (detEl) detEl.innerHTML = `<div class="muted">No prediction markets loaded.</div>`;
      listEl.innerHTML = "";
      return;
    }
    const sel = mkts.find((m) => m.id === state.polySelectedId) || mkts[0];
    state.polySelectedId = sel.id;
    if (detEl && sel) {
      detEl.innerHTML = `
        <div class="item-head">
          <span class="pill amber">${esc(sel.category)}</span>
          <span class="mono muted" style="font-size:10px">24h Vol $${fmtCompactNum(sel.volume_24h_usd)} · Tot $${fmtCompactNum(sel.total_volume_usd)}</span>
        </div>
        <div style="margin:5px 0 4px"><strong>${esc(sel.question)}</strong></div>
        <div style="display:flex;justify-content:space-between;font-family:var(--font-mono);font-size:11.5px">
          <span class="pos">YES <strong>${sel.yes_pct}¢</strong></span>
          <span class="muted">Spread ${sel.spread_cents}¢ · Liq $${fmtCompactNum(sel.liquidity_usd)}</span>
          <span class="neg">NO <strong>${sel.no_pct}¢</strong></span>
        </div>
        <div class="poly-odds-bar"><div class="poly-yes-fill" style="width:${sel.yes_pct}%"></div><div class="poly-no-fill" style="width:${sel.no_pct}%"></div></div>
        ${sel.description ? `<div class="muted" style="font-size:10.5px;line-height:1.35">${esc(sel.description.slice(0, 170))}</div>` : ""}`;
    }
    listEl.innerHTML = mkts
      .map(
        (m) => `<div class="item-card clickable-row" data-polyid="${esc(m.id)}" style="${m.id === sel.id ? "border-color:var(--amber)" : ""}">
          <div class="item-head">
            <span class="mono" style="font-size:10.5px;color:var(--amber)">${esc(m.category)}</span>
            <span class="mono"><strong class="pos">${m.yes_pct}% YES</strong> <span class="muted">· $${fmtCompactNum(m.volume_24h_usd)}</span></span>
          </div>
          <div style="font-size:11.5px;margin-top:2px">${esc(m.question)}</div>
        </div>`
      )
      .join("");
    listEl.querySelectorAll("[data-polyid]").forEach((row) =>
      row.addEventListener("click", () => {
        state.polySelectedId = row.getAttribute("data-polyid");
        renderPredictionMarkets(polyPack);
      })
    );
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

  function fmtCompactNum(v) {
    const n = Number(v || 0);
    if (Math.abs(n) >= 1e12) return `${(n / 1e12).toFixed(2)}T`;
    if (Math.abs(n) >= 1e9) return `${(n / 1e9).toFixed(2)}B`;
    if (Math.abs(n) >= 1e6) return `${(n / 1e6).toFixed(2)}M`;
    if (Math.abs(n) >= 1e3) return `${(n / 1e3).toFixed(1)}K`;
    return n.toLocaleString();
  }

  async function downloadCsvRows(filename, headers, rows) {
    const cell = (x) => `"${String(x ?? "").replaceAll('"', '""')}"`;
    const lines = [headers.map(cell).join(","), ...rows.map((r) => r.map(cell).join(","))];
    const csvText = lines.join("\n");
    if (window.pywebview?.api?.save_text_file) {
      try {
        const res = await window.pywebview.api.save_text_file(filename, csvText);
        if (res?.ok) toast(`Saved ${filename} → ${res.path}`);
        else if (!res?.cancelled) toast(`Export error: ${res?.error || "Could not save file"}`);
        return;
      } catch (err) {
        toast(`Export error: ${err.message || err}`);
        return;
      }
    }
    const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1200);
    toast(`Downloaded ${filename}`);
  }

  async function downloadUrlAsFile(url, filename) {
    try {
      const resp = await fetch(url);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const text = await resp.text();
      if (window.pywebview?.api?.save_text_file) {
        const res = await window.pywebview.api.save_text_file(filename, text);
        if (res?.ok) toast(`Saved ${filename} → ${res.path}`);
        else if (!res?.cancelled) toast(`Export error: ${res?.error || "Could not save file"}`);
        return;
      }
      const blob = new Blob([text], { type: "text/csv;charset=utf-8;" });
      const blobUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = blobUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(blobUrl), 1200);
      toast(`Downloaded ${filename}`);
    } catch (err) {
      toast(`Download failed: ${err.message || err}`);
    }
  }

  async function copyText(text, btn = null, label = "Copied to clipboard") {
    let copied = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(String(text || ""));
        copied = true;
      }
    } catch (_) {}
    if (!copied) {
      try {
        const ta = document.createElement("textarea");
        ta.value = String(text || "");
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        copied = document.execCommand("copy");
        ta.remove();
      } catch (_) {}
    }
    if (btn) {
      const orig = btn.dataset.origLabel || btn.textContent;
      btn.dataset.origLabel = orig;
      btn.textContent = copied ? "✓ Copied!" : "Copy failed";
      btn.classList.remove("btn-flash-ok");
      void btn.offsetWidth;
      if (copied) btn.classList.add("btn-flash-ok");
      setTimeout(() => {
        btn.textContent = orig;
        btn.classList.remove("btn-flash-ok");
      }, 1400);
    }
    toast(copied ? label : "Clipboard copy blocked by browser");
    return copied;
  }

  async function withButtonFeedback(btn, busyLabel, asyncFn, doneToast = null) {
    const orig = btn ? btn.textContent : null;
    if (btn) {
      btn.disabled = true;
      btn.classList.add("btn-busy");
      if (busyLabel) btn.textContent = busyLabel;
    }
    try {
      const result = await asyncFn();
      if (btn) {
        btn.classList.remove("btn-flash-ok");
        void btn.offsetWidth;
        btn.classList.add("btn-flash-ok");
        setTimeout(() => btn.classList.remove("btn-flash-ok"), 600);
      }
      if (typeof doneToast === "function") {
        const msg = doneToast(result);
        if (msg) toast(msg);
      } else if (typeof doneToast === "string" && doneToast) {
        toast(doneToast);
      }
      return result;
    } catch (err) {
      toast(`Action failed: ${err?.message || err}`);
      return null;
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.classList.remove("btn-busy");
        if (orig !== null) btn.textContent = orig;
      }
    }
  }

  function renderTearsheetSvg(svgEl, hudEl, fullBars, q) {
    if (!svgEl) return;
    const w = Math.max(360, svgEl.parentElement?.clientWidth || 720);
    const h = 195;
    const pad = { l: 58, r: 58, t: 12, b: 22 };
    svgEl.setAttribute("viewBox", `0 0 ${w} ${h}`);
    if (!fullBars || fullBars.length < 2) {
      svgEl.innerHTML = `<text x="${w / 2}" y="${h / 2}" text-anchor="middle" fill="var(--muted)" font-size="11">No price history available.</text>`;
      return;
    }
    const FX = window.JervisChartFX;
    const dataKey = `ts:${q?.symbol || "SYM"}:${fullBars.length}`;
    const vp = FX && fullBars.length >= 16 ? FX.getViewport(svgEl, dataKey, fullBars.length) : { start: 0, end: fullBars.length };
    const bars = fullBars.slice(vp.start, vp.end);

    const digs = Number(q?.digits != null ? q.digits : 2);
    const closes = bars.map((b) => Number(b.close));
    let minV = Math.min(...bars.map((b) => Number(b.low || b.close)));
    let maxV = Math.max(...bars.map((b) => Number(b.high || b.close)));
    if (Math.abs(maxV - minV) < 1e-9) {
      minV *= 0.999;
      maxV *= 1.001;
    }
    const iw = w - pad.l - pad.r;
    const ih = h - pad.t - pad.b;
    const xAt = (i) => pad.l + ((i + 0.5) / bars.length) * iw;
    const yAt = (v) => pad.t + ((maxV - v) / (maxV - minV)) * ih;

    let body = "";
    for (let g = 0; g <= 4; g++) {
      const gv = minV + ((maxV - minV) * g) / 4;
      const gy = yAt(gv);
      body += `<line x1="${pad.l}" y1="${gy}" x2="${w - pad.r}" y2="${gy}" stroke="var(--chart-grid)" stroke-dasharray="2,2" />`;
      body += `<text x="${w - pad.r + 5}" y="${gy + 3.5}" fill="var(--muted)" font-size="9.5" font-family="var(--font-mono)">${gv.toFixed(digs)}</text>`;
    }
    const cw = Math.max(2.2, Math.min(10, (iw / bars.length) * 0.62));
    bars.forEach((b, i) => {
      const cx = xAt(i);
      const o = Number(b.open ?? b.close);
      const hi = Number(b.high ?? b.close);
      const lo = Number(b.low ?? b.close);
      const c = Number(b.close);
      const col = c >= o ? "var(--pos)" : "var(--neg)";
      const top = yAt(Math.max(o, c));
      const bot = yAt(Math.min(o, c));
      const bh = Math.max(1.2, bot - top);
      body += `<line x1="${cx.toFixed(1)}" y1="${yAt(hi).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${yAt(lo).toFixed(1)}" stroke="${col}" stroke-width="1" />`;
      body += `<rect x="${(cx - cw / 2).toFixed(1)}" y="${top.toFixed(1)}" width="${cw.toFixed(1)}" height="${bh.toFixed(1)}" fill="${col}" />`;
    });
    // EMA 20 overlay line
    let ema = closes[0];
    const k = 2 / 21;
    const emaPts = closes.map((v, i) => {
      ema = i === 0 ? v : v * k + ema * (1 - k);
      return `${xAt(i).toFixed(1)},${yAt(ema).toFixed(1)}`;
    }).join(" ");
    body += `<polyline points="${emaPts}" fill="none" stroke="var(--amber)" stroke-width="1.3" opacity="0.9" />`;
    svgEl.innerHTML = body;

    const showBar = (idx) => {
      if (!hudEl || !bars[idx]) return;
      const b = bars[idx];
      const dt = b.ts > 1e8 ? new Date(b.ts * 1000).toISOString().slice(0, 16).replace("T", " ") : `Bar #${vp.start + idx + 1}`;
      hudEl.innerHTML =
        `<span>${esc(dt)}</span>` +
        `<span>O <strong>${Number(b.open).toFixed(digs)}</strong></span>` +
        `<span>H <strong>${Number(b.high).toFixed(digs)}</strong></span>` +
        `<span>L <strong>${Number(b.low).toFixed(digs)}</strong></span>` +
        `<span>C <strong>${Number(b.close).toFixed(digs)}</strong></span>` +
        `<span>Vol <strong>${fmtCompactNum(b.volume)}</strong></span>`;
    };
    showBar(bars.length - 1);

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
        getXLabel: (idx) => (bars[idx] ? FX.fmtTs(bars[idx].ts) || `#${vp.start + idx + 1}` : ""),
        getTooltipHtml: (idx) => {
          const b = bars[idx];
          if (!b) return "";
          const chg = Number(b.open) > 0 ? ((Number(b.close) - Number(b.open)) / Number(b.open)) * 100 : 0;
          return `<div class="jtv-tt-head"><span>${esc(q?.symbol || "Chart")}</span><span>${esc(FX.fmtTs(b.ts) || `#${vp.start + idx + 1}`)}</span></div>
            <div class="jtv-tt-row"><span>O → C</span><strong class="${chg >= 0 ? "pos" : "neg"}">${Number(b.open).toFixed(digs)} → ${Number(b.close).toFixed(digs)} (${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%)</strong></div>
            <div class="jtv-tt-row"><span>H / L</span><strong>${Number(b.high).toFixed(digs)} / ${Number(b.low).toFixed(digs)}</strong></div>
            <div class="jtv-tt-row"><span>Vol</span><strong>${fmtCompactNum(b.volume)}</strong></div>`;
        },
        onHover: (idx) => showBar(idx),
        onLeave: () => showBar(bars.length - 1),
        onViewportChange: () => renderTearsheetSvg(svgEl, hudEl, fullBars, q),
      });
    }
  }

  function renderNewsListHtml(items) {
    if (!items || !items.length) return `<div class="muted" style="padding:8px 0">No recent news headlines matched this asset.</div>`;
    return `<div style="border:1px solid var(--border);border-radius:5px;overflow:hidden">${items
      .map((n) => {
        const sc = n.sentiment === "BULLISH" ? "green" : n.sentiment === "BEARISH" ? "red" : "";
        const titleHtml = n.url
          ? `<a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)}</a>`
          : `<strong>${esc(n.title)}</strong>`;
        return `<div class="news-row">
          <div class="item-head">
            <span><span class="pill">${esc(n.category || "MARKET")}</span> <span class="pill ${sc}">${esc(n.sentiment || "NEUTRAL")}</span></span>
            <span class="muted mono" style="font-size:10.5px">${esc(String(n.published_at || "").slice(0, 16).replace("T", " "))}</span>
          </div>
          <div>${titleHtml}</div>
          <div class="muted" style="font-size:11px">${esc(n.source || "")}${n.tickers && n.tickers.length ? " · " + esc(n.tickers.join(", ")) : ""}</div>
        </div>`;
      })
      .join("")}</div>`;
  }

  function buildExcelTableHtml(headers, rows, numCols = new Set()) {
    if (!rows || !rows.length) return `<div class="muted" style="padding:8px 0">No rows available.</div>`;
    return `<div class="table-wrap"><table class="excel-grid">
      <thead><tr>${headers.map((h, i) => `<th class="${numCols.has(i) ? "num" : ""}">${esc(h)}</th>`).join("")}</tr></thead>
      <tbody>${rows
        .map(
          (r) =>
            `<tr>${r
              .map((cell, i) => {
                if (cell && typeof cell === "object" && "html" in cell) {
                  return `<td class="${numCols.has(i) ? "num" : ""} ${cell.cls || ""}">${cell.html}</td>`;
                }
                return `<td class="${numCols.has(i) ? "num" : ""}">${esc(cell)}</td>`;
              })
              .join("")}</tr>`
        )
        .join("")}</tbody>
    </table></div>`;
  }

  function renderStructuredCommandOutput(res) {
    const out = $("terminal-cmd-output");
    if (!out) return;
    const fn = String(res.function || "").toUpperCase();
    const p = res.payload || {};
    let headerPriceHtml = "";
    let bodyHtml = "";
    let csvExport = null; // { filename, headers, rows }

    if ((fn === "DES" || fn === "GP" || fn === "FA") && p.quote) {
      const q = p.quote;
      const f = p.fundamentals || {};
      const tech = p.technicals || {};
      const dual = p.dual_currency || {};
      const ctx = p.jervis_context || {};
      const cur = q.currency === "KES" ? "KES " : q.currency === "USD" ? "$" : "";
      const digs = Number(q.digits != null ? q.digits : 2);
      headerPriceHtml = `
        <div class="cmd-sheet-price">
          <span class="big">${cur}${Number(q.price).toLocaleString(undefined, { minimumFractionDigits: digs, maximumFractionDigits: digs })}</span>
          <span class="${clsSign(q.change_pct)}">${q.change >= 0 ? "+" : ""}${Number(q.change).toFixed(digs)} (${q.change_pct >= 0 ? "+" : ""}${Number(q.change_pct).toFixed(2)}%)</span>
        </div>`;

      const fundRows = [
        ["Exchange", f.exchange || q.market, "Sector", f.sector || "—"],
        ["Prev Close", `${cur}${Number(q.prev_close).toFixed(digs)}`, "24h Range", `${Number(q.low_24h).toFixed(digs)} – ${Number(q.high_24h).toFixed(digs)}`],
        ["Volume", fmtCompactNum(q.volume), "Market Cap (USD)", f.market_cap_usd ? `$${fmtCompactNum(f.market_cap_usd)}` : "—"],
        ["P/E Ratio", f.pe_ratio != null ? `${Number(f.pe_ratio).toFixed(2)}x` : "—", "Dividend Yield", f.dividend_yield_pct != null ? `${Number(f.dividend_yield_pct).toFixed(2)}%` : "—"],
        ["EPS", f.eps != null ? `${cur}${Number(f.eps).toFixed(2)}` : "—", "Dual Currency", `$${Number(dual.price_usd || 0).toFixed(4)} / KES ${Number(dual.price_kes || 0).toLocaleString()}`],
      ];

      const techRows = [
        ["Trend Bias", { html: `<span class="pill ${tech.trend_bias === "BULLISH" ? "green" : tech.trend_bias === "BEARISH" ? "red" : ""}">${esc(tech.trend_bias || "NEUTRAL")}</span>` }, "RSI (14)", `${tech.rsi_14 ?? "—"}`],
        ["SMA (20)", `${Number(tech.sma_20 || 0).toFixed(digs)}`, "SMA (50)", `${Number(tech.sma_50 || 0).toFixed(digs)}`],
        ["Bot Closed Trades", `${ctx.closed_trades_count ?? 0} (${ctx.closed_win_rate ?? 0}% WR)`, "Bot Net P&L", { html: `<span class="${clsSign(ctx.closed_net_pnl_usd)}">${fmtMoney(ctx.closed_net_pnl_usd || 0, true)}</span>` }],
        ["Open Bot Positions", `${(ctx.open_positions || []).length}`, "Market Regime", tech.regime?.regime || "—"],
      ];

      csvExport = {
        filename: `${q.symbol}_tearsheet.csv`,
        headers: ["Metric", "Value", "Metric 2", "Value 2"],
        rows: [...fundRows, ...techRows].map((r) => r.map((c) => (c && typeof c === "object" ? (c.html || "").replace(/<[^>]+>/g, "") : c))),
      };

      bodyHtml = `
        <div class="ts-chart-hud" id="cmd-ts-hud"></div>
        <div class="ts-chart-wrap"><svg id="cmd-ts-svg" preserveAspectRatio="none"></svg></div>
        <div class="sheet-2col">
          <div>
            <div class="sub-head" style="margin-top:0">Fundamentals &amp; Market Data</div>
            ${buildExcelTableHtml(["Field", "Value", "Field", "Value"], fundRows, new Set([1, 3]))}
          </div>
          <div>
            <div class="sub-head" style="margin-top:0">Technicals &amp; Bot Exposure</div>
            ${buildExcelTableHtml(["Indicator", "Value", "Indicator", "Value"], techRows, new Set([1, 3]))}
          </div>
        </div>
        <div class="sub-head">News &amp; Catalysts (${(p.news || []).length})</div>
        ${renderNewsListHtml(p.news || [])}
      `;
    } else if (fn === "MACRO") {
      const kpis = [
        ["Risk Regime", p.risk_regime || "—"],
        ["Risk Score", `${p.risk_score >= 0 ? "+" : ""}${p.risk_score ?? 0}`],
        ["US 2s10s", `${p.us_2s10s_spread_bps ?? 0} bps (${p.us_curve_regime || "NORMAL"})`],
        ["US 10Y Yield", `${p.us10y_pct ?? "—"}%`],
        ["CBK CBR", `${p.cbk_cbr_pct ?? "—"}%`],
        ["Kenya Real Rate", `${p.cbk_real_rate_pct >= 0 ? "+" : ""}${p.cbk_real_rate_pct ?? 0}%`],
      ];
      const ratesRows = Object.entries(p.central_bank_rates || {}).map(([ccy, r]) => [ccy, `${Number(r).toFixed(2)}%`]);
      const carryRows = (p.fx_carry_rankings || []).map((r) => [
        r.pair,
        r.price,
        { html: `${r.carry_spread_pct >= 0 ? "+" : ""}${r.carry_spread_pct}%`, cls: clsSign(r.carry_spread_pct) },
        r.favored_direction,
        { html: `${r.change_pct >= 0 ? "+" : ""}${r.change_pct}%`, cls: clsSign(r.change_pct) },
      ]);
      csvExport = {
        filename: "macro_carry.csv",
        headers: ["Pair", "Price", "Carry Spread %", "Bias", "24h %"],
        rows: (p.fx_carry_rankings || []).map((r) => [r.pair, r.price, r.carry_spread_pct, r.favored_direction, r.change_pct]),
      };
      bodyHtml = `
        <div class="sheet-kpi-strip">${kpis.map(([k, v]) => `<div class="sheet-kpi"><div class="sheet-kpi-k">${esc(k)}</div><div class="sheet-kpi-v">${esc(v)}</div></div>`).join("")}</div>
        <div class="sheet-2col">
          <div>
            <div class="sub-head" style="margin-top:0">Central Bank Policy Rates</div>
            ${buildExcelTableHtml(["Currency", "Policy Rate"], ratesRows, new Set([1]))}
          </div>
          <div>
            <div class="sub-head" style="margin-top:0">FX Carry Rankings</div>
            ${buildExcelTableHtml(["Pair", "Price", "Carry", "Bias", "24h %"], carryRows, new Set([1, 2, 4]))}
          </div>
        </div>`;
    } else if (fn === "VOL") {
      const cones = p.volatility_cones || [];
      const rows = cones.map((c) => [
        c.symbol,
        c.market,
        `${c.vol_10_pct}%`,
        `${c.vol_20_pct}%`,
        `${c.vol_40_pct}%`,
        `${c.vol_60_pct}%`,
        `${c.percentile_rank}%`,
        `${c.price_z_score >= 0 ? "+" : ""}${c.price_z_score}σ`,
        { html: c.squeeze_active ? '<span class="pill green">SQUEEZE</span>' : esc(c.vol_regime) },
      ]);
      csvExport = {
        filename: "volatility_cones.csv",
        headers: ["Symbol", "Market", "10b Vol %", "20b Vol %", "40b Vol %", "60b Vol %", "Rank %", "Z-Score", "State"],
        rows: cones.map((c) => [c.symbol, c.market, c.vol_10_pct, c.vol_20_pct, c.vol_40_pct, c.vol_60_pct, c.percentile_rank, c.price_z_score, c.vol_regime]),
      };
      bodyHtml = buildExcelTableHtml(["Symbol", "Market", "10b Vol", "20b Vol", "40b Vol", "60b Vol", "Rank %", "Z-Score", "State"], rows, new Set([2, 3, 4, 5, 6, 7]));
    } else if (fn === "HRP") {
      const allocs = p.allocations || [];
      const rows = allocs.map((a) => [a.symbol, `${a.hrp_weight_pct}%`, `${a.risk_contribution_pct}%`, a.mctr_bps, `${a.annualized_vol_pct}%`]);
      csvExport = {
        filename: "hrp_allocation.csv",
        headers: ["Symbol", "HRP Weight %", "Risk Contrib %", "MCTR bps", "Ann Vol %"],
        rows: allocs.map((a) => [a.symbol, a.hrp_weight_pct, a.risk_contribution_pct, a.mctr_bps, a.annualized_vol_pct]),
      };
      bodyHtml = `
        <div class="sheet-kpi-strip">
          <div class="sheet-kpi"><div class="sheet-kpi-k">Portfolio Ann Vol</div><div class="sheet-kpi-v">${p.portfolio_annualized_vol_pct ?? "—"}%</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Avg Pairwise Corr</div><div class="sheet-kpi-v">${p.avg_pairwise_correlation ?? "—"}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Contagion Alert</div><div class="sheet-kpi-v ${p.contagion_warning ? "neg" : "pos"}">${p.contagion_warning ? "ELEVATED" : "NORMAL"}</div></div>
        </div>
        ${buildExcelTableHtml(["Symbol", "HRP Weight %", "Risk Contrib %", "MCTR (bps)", "Ann Vol %"], rows, new Set([1, 2, 3, 4]))}`;
    } else if (fn === "FXC") {
      const fxm = p.fxc_matrix || {};
      const ccys = fxm.currencies || [];
      const mat = fxm.matrix || {};
      const matRows = ccys.map((b) => [b, ...ccys.map((q) => (mat[b] && mat[b][q] != null ? mat[b][q] : "—"))]);
      const qRows = (p.quotes || []).map((q) => [
        q.symbol,
        q.name,
        q.price,
        { html: `${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%`, cls: clsSign(q.change_pct) },
        `${q.low_24h} – ${q.high_24h}`,
      ]);
      csvExport = { filename: "forex_matrix.csv", headers: ["Base/Quote", ...ccys], rows: matRows };
      bodyHtml = `
        <div class="sub-head" style="margin-top:0">8×8 Currency Cross-Rate Matrix</div>
        ${buildExcelTableHtml(["Base / Quote", ...ccys], matRows, new Set(ccys.map((_, i) => i + 1)))}
        <div class="sub-head">Forex Pairs</div>
        ${buildExcelTableHtml(["Pair", "Name", "Price", "24h %", "24h Range"], qRows, new Set([2, 3]))}`;
    } else if (fn === "NSE") {
      const cbk = p.cbk_macro || {};
      const idxRows = (p.indices || []).map((q) => [q.symbol, q.name, q.price, { html: `${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%`, cls: clsSign(q.change_pct) }]);
      const stRows = (p.stocks || []).map((q) => [
        q.symbol,
        q.name,
        q.sector,
        q.price,
        { html: `${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%`, cls: clsSign(q.change_pct) },
        fmtCompactNum(q.volume),
        q.pe_ratio != null ? `${q.pe_ratio}x` : "—",
        q.dividend_yield_pct != null ? `${q.dividend_yield_pct}%` : "—",
      ]);
      csvExport = {
        filename: "nse_kenya.csv",
        headers: ["Symbol", "Name", "Sector", "Price KES", "Chg %", "Volume", "P/E", "Yield %"],
        rows: (p.stocks || []).map((q) => [q.symbol, q.name, q.sector, q.price, q.change_pct, q.volume, q.pe_ratio ?? "", q.dividend_yield_pct ?? ""]),
      };
      bodyHtml = `
        <div class="sheet-kpi-strip">
          <div class="sheet-kpi"><div class="sheet-kpi-k">NSE Session</div><div class="sheet-kpi-v">${esc(p.session?.phase || "—")}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">CBK CBR</div><div class="sheet-kpi-v">${cbk.cbr_pct ?? "—"}%</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">91d T-Bill</div><div class="sheet-kpi-v">${cbk.tbill_91d_pct ?? "—"}%</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">364d T-Bill</div><div class="sheet-kpi-v">${cbk.tbill_364d_pct ?? "—"}%</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">USD / KES</div><div class="sheet-kpi-v">${cbk.usdkes_indicative ?? "—"}</div></div>
        </div>
        <div class="sub-head">Indices</div>
        ${buildExcelTableHtml(["Index", "Name", "Level", "Chg %"], idxRows, new Set([2, 3]))}
        <div class="sub-head">Equities</div>
        ${buildExcelTableHtml(["Ticker", "Company", "Sector", "KES", "Chg %", "Volume", "P/E", "Yield %"], stRows, new Set([3, 4, 5, 6, 7]))}`;
    } else if (fn === "CRYP") {
      const g = p.global || {};
      const rows = (p.quotes || []).map((q) => [
        q.symbol,
        q.name,
        `$${Number(q.price).toLocaleString()}`,
        { html: `${q.change_pct >= 0 ? "+" : ""}${q.change_pct}%`, cls: clsSign(q.change_pct) },
        `$${fmtCompactNum(q.volume)}`,
        `$${fmtCompactNum(q.market_cap_usd)}`,
      ]);
      csvExport = {
        filename: "crypto_market.csv",
        headers: ["Symbol", "Name", "Price USD", "24h %", "24h Volume", "Market Cap"],
        rows: (p.quotes || []).map((q) => [q.symbol, q.name, q.price, q.change_pct, q.volume, q.market_cap_usd]),
      };
      bodyHtml = `
        <div class="sheet-kpi-strip">
          <div class="sheet-kpi"><div class="sheet-kpi-k">Total Market Cap</div><div class="sheet-kpi-v">$${fmtCompactNum(g.total_market_cap_usd)}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">24h Volume</div><div class="sheet-kpi-v">$${fmtCompactNum(g.total_volume_24h_usd)}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">BTC Dominance</div><div class="sheet-kpi-v">${g.btc_dominance_pct ?? "—"}%</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">ETH Dominance</div><div class="sheet-kpi-v">${g.eth_dominance_pct ?? "—"}%</div></div>
        </div>
        ${buildExcelTableHtml(["Asset", "Name", "Price", "24h %", "24h Volume", "Market Cap"], rows, new Set([2, 3, 4, 5]))}`;
    } else if (fn === "CORR") {
      const syms = p.symbols || [];
      const mat = p.matrix || {};
      const rows = syms.map((s1) => [
        s1,
        ...syms.map((s2) => {
          const v = Number((mat[s1] && mat[s1][s2]) ?? 0);
          const bg = s1 === s2 ? "background:var(--bg-active)" : v >= 0.4 ? "background:var(--pos-soft);color:var(--pos)" : v <= -0.4 ? "background:var(--neg-soft);color:var(--neg)" : "";
          return { html: `<span style="display:block;${bg};padding:1px 4px;border-radius:3px">${v.toFixed(2)}</span>` };
        }),
      ]);
      csvExport = {
        filename: "correlation_matrix.csv",
        headers: ["Symbol", ...syms],
        rows: syms.map((s1) => [s1, ...syms.map((s2) => (mat[s1] && mat[s1][s2]) ?? 0)]),
      };
      bodyHtml = buildExcelTableHtml(["Symbol", ...syms], rows, new Set(syms.map((_, i) => i + 1)));
    } else if (fn === "PORT") {
      const sum = p.summary || {};
      const rk = p.risk_metrics || {};
      const hRows = (p.holdings || []).map((h) => [
        h.symbol,
        h.name,
        h.market,
        h.quantity,
        `${h.currency} ${h.live_price ?? h.current_price ?? h.avg_cost}`,
        fmtMoney(h.market_value_usd, false),
        { html: `${h.unrealized_pnl_pct >= 0 ? "+" : ""}${h.unrealized_pnl_pct}%`, cls: clsSign(h.unrealized_pnl_pct) },
      ]);
      const stRows = (p.stress_tests || []).map((s) => [
        s.scenario,
        { html: fmtMoney(s.impact_usd, true), cls: clsSign(s.impact_usd) },
        `${s.impact_pct >= 0 ? "+" : ""}${s.impact_pct}%`,
        `KES ${Number(s.impact_kes || 0).toLocaleString()}`,
      ]);
      const holdingsHtml = hRows.length
        ? buildExcelTableHtml(["Symbol", "Asset", "Market", "Qty", "Price", "Value (USD)", "Return %"], hRows, new Set([3, 4, 5, 6]))
        : `<div class="item-card muted" style="padding:10px 12px">No personal holdings added yet — portfolio reflects 100% live MT5 account equity (${fmtMoney(sum.bot_equity_usd, false)}). Use <strong>+ Add Holding</strong> to add real equities, sovereign bonds, or spot crypto.</div>`;
      bodyHtml = `
        <div class="sheet-kpi-strip">
          <div class="sheet-kpi"><div class="sheet-kpi-k">Total NAV (USD)</div><div class="sheet-kpi-v">${fmtMoney(sum.total_nav_usd, false)}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Total NAV (KES)</div><div class="sheet-kpi-v">KES ${Number(sum.total_nav_kes || 0).toLocaleString()}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">1D 95% VaR</div><div class="sheet-kpi-v">${fmtMoney(rk.var_95_1d_usd, false)} (${rk.var_95_1d_pct}%)</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Projected Yield/Yr</div><div class="sheet-kpi-v">${fmtMoney(sum.projected_annual_income_usd, false)}</div></div>
        </div>
        <div class="sub-head">Personal Holdings (Live Only)</div>
        ${holdingsHtml}
        <div class="sub-head">Stress Tests</div>
        ${buildExcelTableHtml(["Scenario", "Impact (USD)", "Impact %", "Impact (KES)"], stRows, new Set([1, 2, 3]))}`;
    } else if (fn === "TOP" || fn === "CN") {
      bodyHtml = renderNewsListHtml(p.headlines || p.news || []);
    } else if (fn === "CONTAGION") {
      const imp = p.portfolio_impact || {};
      const rows = (p.asset_impacts || []).map((r) => [
        r.symbol,
        r.market,
        { html: `${r.shock_pct >= 0 ? "+" : ""}${r.shock_pct}%`, cls: clsSign(r.shock_pct) },
        r.current_price,
        r.projected_price,
        r.transmission_channel,
      ]);
      bodyHtml = `
        <div class="sheet-kpi-strip">
          <div class="sheet-kpi"><div class="sheet-kpi-k">Bots Impact</div><div class="sheet-kpi-v ${clsSign(imp.open_bots_impact_usd)}">${fmtMoney(imp.open_bots_impact_usd, true)}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Holdings Impact</div><div class="sheet-kpi-v ${clsSign(imp.personal_holdings_impact_usd)}">${fmtMoney(imp.personal_holdings_impact_usd, true)}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Total USD</div><div class="sheet-kpi-v ${clsSign(imp.total_impact_usd)}">${fmtMoney(imp.total_impact_usd, true)}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Total KES</div><div class="sheet-kpi-v">KES ${Number(imp.total_impact_kes || 0).toLocaleString()}</div></div>
        </div>
        ${buildExcelTableHtml(["Asset", "Market", "Shock %", "Current", "Projected", "Transmission Channel"], rows, new Set([2, 3, 4]))}`;
    } else if (fn === "ALPHA") {
      const sigRows = (p.signals || []).map((s) => [s.type, s.symbol, s.market, s.conviction, s.detail]);
      const pulseRows = Object.entries(p.news_sentiment_pulse || {}).map(([desk, v]) => [desk, v.articles, v.bullish, v.bearish, v.score, v.bias]);
      bodyHtml = `
        <div class="sub-head" style="margin-top:0">Cross-Asset Signals</div>
        ${buildExcelTableHtml(["Signal", "Symbol", "Market", "Conviction", "Detail"], sigRows)}
        <div class="sub-head">News Sentiment Pulse</div>
        ${buildExcelTableHtml(["Desk", "Articles", "Bullish", "Bearish", "Score", "Bias"], pulseRows, new Set([1, 2, 3, 4]))}`;
    } else if (fn === "BQL") {
      const cols = p.columns || [];
      const rows = (p.rows || []).map((r) => cols.map((c) => r[c] ?? "—"));
      csvExport = { filename: "bql_results.csv", headers: cols, rows };
      bodyHtml = `<div class="muted mono" style="margin-bottom:8px">${esc(p.query || "")}</div>` + buildExcelTableHtml(cols, rows);
    } else if (fn === "TREN") {
      const tRows = (p.trending_tickers || []).map((t) => [t.ticker, t.mentions, t.high_impact, t.sentiment_score, t.bias]);
      bodyHtml = buildExcelTableHtml(["Ticker", "Mentions", "High Impact", "NLP Score", "Bias"], tRows, new Set([1, 2, 3]));
    } else if (fn === "INDX") {
      const iRows = (p.indices || []).map((x) => [x.index_id, x.name, x.theme, x.level, { html: `${x.change_pct >= 0 ? "+" : ""}${x.change_pct}%`, cls: clsSign(x.change_pct) }]);
      bodyHtml = buildExcelTableHtml(["Index", "Name", "Theme", "Level", "1D %"], iRows, new Set([3, 4]));
    } else if (fn === "BECO") {
      const wRows = (p.wirp || []).map((r) => [r.bank, `${r.current_rate_pct}%`, r.next_meeting_bias, `${r.prob_cut_pct}%`, `${r.prob_hold_pct}%`, `${r.prob_hike_pct}%`, `${r.implied_6m_bps >= 0 ? "+" : ""}${r.implied_6m_bps}`]);
      bodyHtml = buildExcelTableHtml(["Central Bank", "Rate", "Bias", "Cut", "Hold", "Hike", "6M bps"], wRows, new Set([1, 3, 4, 5, 6]));
    } else if (fn === "RMS") {
      const nRows = (p.notes || []).map((n) => [n.ticker, n.stance, n.conviction, n.title, n.target_price ?? "—", n.upside_to_target_pct != null ? `${n.upside_to_target_pct}%` : "—"]);
      bodyHtml = buildExcelTableHtml(["Ticker", "Stance", "Conviction", "Title", "Target", "Upside"], nRows, new Set([4, 5]));
    } else if (fn === "POLY") {
      const mRows = (p.markets || []).map((m) => [
        m.category,
        m.question,
        { html: `${m.yes_pct}¢`, cls: "pos" },
        { html: `${m.no_pct}¢`, cls: "neg" },
        `$${fmtCompactNum(m.volume_24h_usd)}`,
        `$${fmtCompactNum(m.total_volume_usd)}`,
      ]);
      bodyHtml = buildExcelTableHtml(["Category", "Contract", "YES", "NO", "24h Vol", "Total Vol"], mRows, new Set([2, 3, 4, 5]));
    } else if (fn === "MOST") {
      const mRows = (p.rows || []).map((r) => [
        r.rank,
        r.symbol,
        r.name,
        `${r.currency === "KES" ? "KES " : ""}${r.price}`,
        { html: `${r.change_pct >= 0 ? "+" : ""}${r.change_pct}%`, cls: clsSign(r.change_pct) },
        fmtCompactNum(r.volume),
        `${r.vol_ratio}x`,
      ]);
      bodyHtml = buildExcelTableHtml(["#", "Ticker", "Name", "Last", "Chg %", "Volume", "V/Avg"], mRows, new Set([0, 3, 4, 5, 6]));
    } else if (fn === "WAREHOUSE") {
      const st = p.status || {};
      const uRows = (p.universe_h1 || []).map((u) => [u.symbol, u.bar_count, u.period_low, u.period_high, u.last_close, `${u.period_return_pct >= 0 ? "+" : ""}${u.period_return_pct}%`]);
      bodyHtml = `
        <div class="sheet-kpi-strip">
          <div class="sheet-kpi"><div class="sheet-kpi-k">Engine</div><div class="sheet-kpi-v">${esc(st.engine || "—")}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">DuckDB</div><div class="sheet-kpi-v">${esc(st.duckdb_version || "—")}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Parquet Files</div><div class="sheet-kpi-v">${st.dataset_files ?? 0}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Total Bars</div><div class="sheet-kpi-v">${st.total_bars ?? 0}</div></div>
        </div>
        ${buildExcelTableHtml(["Symbol", "Bars", "Low", "High", "Last", "Return %"], uRows, new Set([1, 2, 3, 4, 5]))}`;
    } else {
      // Structured key-value table fallback (never raw JSON)
      const kvRows = Object.entries(p).map(([k, v]) => [
        k,
        Array.isArray(v)
          ? `${v.length} item(s)`
          : v && typeof v === "object"
          ? Object.entries(v)
              .slice(0, 5)
              .map(([sk, sv]) => `${sk}: ${typeof sv === "object" ? "…" : sv}`)
              .join(" · ")
          : String(v ?? "—"),
      ]);
      bodyHtml = buildExcelTableHtml(["Field", "Value"], kvRows);
    }

    const titleClean = String(res.title || res.raw_command || "Result").replace(/\s*\(DES \/ GP \/ FA\)/g, "");
    out.classList.remove("hidden");
    out.innerHTML = `
      <div class="cmd-sheet">
        <div class="cmd-sheet-head">
          <div class="cmd-sheet-title">
            <h3>${esc(titleClean)}</h3>
            ${headerPriceHtml}
          </div>
          <div class="head-actions">
            ${csvExport ? `<button type="button" class="btn-secondary" id="btn-export-cmd-csv">Export CSV</button>` : ""}
            <button type="button" class="btn-secondary" id="btn-close-cmd-out">Close</button>
          </div>
        </div>
        <div class="cmd-sheet-body">${bodyHtml}</div>
      </div>`;

    $("btn-close-cmd-out")?.addEventListener("click", () => out.classList.add("hidden"));
    if (csvExport) {
      $("btn-export-cmd-csv")?.addEventListener("click", () =>
        downloadCsvRows(csvExport.filename, csvExport.headers, csvExport.rows)
      );
    }
    if ((fn === "DES" || fn === "GP" || fn === "FA") && p.bars) {
      renderTearsheetSvg($("cmd-ts-svg"), $("cmd-ts-hud"), p.bars, p.quote);
    }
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
      renderStructuredCommandOutput(res);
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

  // ---- Interactive 4-Mode SVG Chart with TradingView Zoom, Pan, Crosshair & Axis Pills ----
  function renderPerfChart() {
    const svg = $("perf-chart-svg");
    const wrap = $("perf-chart-wrap");
    if (!svg || !wrap || !state.analytics) return;

    const w = Math.max(320, wrap.clientWidth || 680);
    const h = 250;
    const pad = { l: 16, r: 62, t: 16, b: 26 };
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`);

    const initBal = Number(state.analytics?.kpis?.initial_balance || state.live?.account?.day_start_balance || 100000);
    const fullCurve =
      state.chartMode === "daily"
        ? (state.analytics.daily_series || []).map((d, i) => ({
            idx: i,
            label: d.date,
            val:
              state.unit === "R"
                ? d.total_r
                : state.unit === "%"
                ? (Number(d.net_pnl || 0) / Math.max(1, initBal)) * 100
                : d.net_pnl,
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

    if (!fullCurve.length) {
      svg.innerHTML = `<text x="${w / 2}" y="${h / 2}" text-anchor="middle" fill="var(--muted)" font-size="12">No closed trades yet for this filter.</text>`;
      return;
    }

    const FX = window.JervisChartFX;
    const dataKey = `perf:${state.chartMode}:${state.unit}:${fullCurve.length}`;
    const vp = FX && fullCurve.length >= 16 ? FX.getViewport(svg, dataKey, fullCurve.length) : { start: 0, end: fullCurve.length };
    const curve = fullCurve.slice(vp.start, vp.end);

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

    const fmtAxis = (gv) =>
      state.chartMode === "drawdown" || state.unit === "%"
        ? `${Number(gv).toFixed(1)}%`
        : state.unit === "R"
        ? `${Number(gv).toFixed(1)}R`
        : state.privacy
        ? "•••"
        : `$${Number(gv).toFixed(0)}`;

    let body = "";
    for (let g = 0; g <= 4; g++) {
      const gv = minV + ((maxV - minV) * g) / 4;
      const gy = yAt(gv);
      body += `<line x1="${pad.l}" y1="${gy.toFixed(1)}" x2="${w - pad.r}" y2="${gy.toFixed(1)}" stroke="var(--border)" stroke-dasharray="3,3" />`;
      body += `<text x="${w - pad.r + 5}" y="${(gy + 3.5).toFixed(1)}" fill="var(--muted)" font-size="9.5" font-family="var(--font-mono)">${fmtAxis(gv)}</text>`;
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
        body += `<rect x="${cx.toFixed(1)}" y="${top.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="${fill}" opacity="0.85" />`;
      });
    } else {
      const pts = curve.map((c, i) => `${xAt(i).toFixed(1)},${yAt(c.val).toFixed(1)}`).join(" ");
      const isPos = state.chartMode !== "drawdown" && curve[curve.length - 1].val >= (state.chartMode === "balance" ? curve[0].val : 0);
      const stroke = isPos ? "var(--pos)" : "var(--neg)";
      const baseY = yAt(state.chartMode === "balance" ? minV : 0);
      const area = `${pad.l},${baseY.toFixed(1)} ${pts} ${xAt(curve.length - 1).toFixed(1)},${baseY.toFixed(1)}`;
      body += `<defs><linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${stroke}" stop-opacity="0.24"/><stop offset="100%" stop-color="${stroke}" stop-opacity="0.01"/></linearGradient></defs>`;
      body += `<polygon points="${area}" fill="url(#eqGrad)" />`;
      body += `<polyline points="${pts}" fill="none" stroke="${stroke}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" />`;
    }
    svg.innerHTML = body;
    $("chart-tooltip")?.classList.add("hidden");

    if (FX) {
      FX.attachInteractiveViewport(svg, {
        dataKey,
        totalLen: fullCurve.length,
        sliceStart: vp.start,
        sliceLen: curve.length,
        width: w,
        height: h,
        pad,
        minVal: minV,
        maxVal: maxV,
        formatY: fmtAxis,
        getXLabel: (localIdx) => String(curve[localIdx]?.label || "").slice(5, 16) || `#${vp.start + localIdx + 1}`,
        onHover: (localIdx) => {
          const pt = curve[localIdx];
          if (!pt || state.chartMode === "daily") return;
          const r = pt.raw;
          if ($("chart-scrub-hud")) {
            $("chart-scrub-hud").innerHTML =
              `<span>${esc(String(r.date || "").slice(0, 16))}</span>` +
              `<strong>#${r.index} · ${esc(r.symbol)} ${esc(r.direction || "")}</strong>` +
              `<span>Trade <strong class="${clsSign(r.trade_pnl)}">${fmtMoney(r.trade_pnl, true)} (${r.trade_r >= 0 ? "+" : ""}${Number(r.trade_r || 0).toFixed(2)}R)</strong></span>` +
              `<span>Cum P&amp;L <strong class="${clsSign(r.cum_pnl)}">${fmtMoney(r.cum_pnl, true)}</strong></span>` +
              `<span>Balance <strong>${fmtMoney(r.balance, false)}</strong></span>` +
              `<span>DD <strong>-${Math.abs(Number(r.drawdown_pct || 0)).toFixed(2)}%</strong></span>`;
          }
        },
        getTooltipHtml: (localIdx) => {
          const pt = curve[localIdx];
          if (!pt) return "";
          return state.chartMode === "daily"
            ? `<div class="tt-head"><span>${esc(pt.label)}</span><span>${pt.raw.trades}t</span></div>
               <div class="tt-row"><span>Daily Net</span><strong class="${clsSign(pt.raw.net_pnl)}">${fmtMoney(pt.raw.net_pnl, true)}</strong></div>
               <div class="tt-row"><span>Win Rate</span><strong>${pt.raw.wins}W · ${pt.raw.total_r}R</strong></div>`
            : `<div class="tt-head"><span>#${pt.raw.index} · ${esc(pt.raw.symbol)} ${esc(pt.raw.direction || "")}</span><span class="muted">${esc(String(pt.label).slice(5, 16))}</span></div>
               <div class="tt-row"><span>Trade P&amp;L</span><strong class="${clsSign(pt.raw.trade_pnl)}">${fmtMoney(pt.raw.trade_pnl, true)}</strong></div>
               <div class="tt-row"><span>R-Multiple</span><strong>${Number(pt.raw.trade_r || 0) >= 0 ? "+" : ""}${Number(pt.raw.trade_r || 0).toFixed(2)}R</strong></div>
               <div class="tt-row"><span>Cumulative</span><strong class="${clsSign(pt.raw.cum_pnl)}">${fmtMoney(pt.raw.cum_pnl, true)} (${Number(pt.raw.cum_return_pct || 0) >= 0 ? "+" : ""}${Number(pt.raw.cum_return_pct || 0).toFixed(2)}%)</strong></div>
               <div class="tt-row"><span>Balance</span><strong>${fmtMoney(pt.raw.balance, false)}</strong></div>
               <div class="tt-row"><span>Drawdown</span><strong>-${Math.abs(Number(pt.raw.drawdown_pct || 0)).toFixed(2)}%</strong></div>`;
        },
        onViewportChange: () => renderPerfChart(),
      });
    }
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
    const radarPts = [];
    pillars.forEach((p, i) => {
      const [x, y] = pt(i, Math.max(0.05, p.score / 100));
      const [ox, oy] = pt(i, 1.0);
      out += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.5" fill="var(--accent)"></circle>`;
      const tipHtml = `<div class="tt-head"><span>${esc(p.label)}</span><span class="mono pos">${Number(p.score).toFixed(1)}/100</span></div>
          <div class="tt-row"><span>Pillar Weight</span><strong>${p.weight}%</strong></div>
          <div class="tt-row"><span>Weighted Contrib</span><strong>${((Number(p.score) * Number(p.weight)) / 100).toFixed(1)} pts</strong></div>`;
      radarPts.push({ x, y, html: tipHtml });
      if (Math.hypot(ox - x, oy - y) > 10) {
        radarPts.push({ x: ox, y: oy, html: tipHtml });
      }
    });
    svg.innerHTML = out;
    if (window.JervisChartFX && radarPts.length) {
      window.JervisChartFX.attachPointTooltip(svg, radarPts, { width: 260, height: 220, maxDist: 56 });
    }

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
          const calInitBal = Number(state.live?.account?.day_start_balance || 100000);
          const dayCells = wk.days
            .map((d) => {
              const cls =
                "cal-cell" +
                (!d.in_month ? " out" : "") +
                (d.trades > 0 && d.net_pnl > 5 ? " win" : d.trades > 0 && d.net_pnl < -5 ? " loss" : "");
              return `<div class="${cls}" data-date="${esc(d.date)}">
                <div class="cal-day-num"><span>${d.day}</span><span>${d.has_note ? "●" : ""}</span></div>
                <div class="cal-pnl ${clsSign(d.net_pnl)}">${d.trades ? fmtUnit(d.net_pnl, d.total_r, calInitBal, true) : "—"}</div>
                <div class="cal-sub">${d.trades ? `${d.trades}t · ${d.win_rate}%` : ""}</div>
              </div>`;
            })
            .join("");
          const r = wk.rollup;
          const wkCell = `<div class="cal-cell wk">
            <div class="cal-day-num"><span>W${wk.week_num}</span></div>
            <div class="cal-pnl ${clsSign(r.net_pnl)}">${r.trades ? fmtUnit(r.net_pnl, r.total_r, calInitBal, true) : "—"}</div>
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
          <td class="mono">${esc(String(t.open_time || "").slice(0, 16).replace("T", " "))}</td>
          <td class="mono">${esc(String(t.close_time || "").slice(0, 16).replace("T", " "))}</td>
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
    const tipPts = [];
    rows.forEach((r, i) => {
      const val = Number(r.net_pnl || 0);
      const bh = (Math.abs(val) / maxAbs) * halfH;
      const x = padL + i * step + (step - bw) / 2;
      const y = val >= 0 ? midY - bh : midY;
      const col = val >= 0 ? "var(--green)" : "var(--red)";
      out += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, bh).toFixed(1)}" rx="2" fill="${col}" opacity="0.85"></rect>`;
      tipPts.push({
        x: x + bw / 2,
        y: val >= 0 ? y : y + Math.max(1, bh),
        html: `<div class="tt-head"><span>${esc(r[labelKey])}</span><span class="mono muted">${r.trades}t</span></div>
          <div class="tt-row"><span>Net P&amp;L</span><strong class="${clsSign(val)}">${fmtMoney(val, true)}</strong></div>
          <div class="tt-row"><span>Win Rate</span><strong>${r.win_rate}%</strong></div>`,
      });
      if (rows.length <= 8 || i % 3 === 0) {
        out += `<text x="${(x + bw / 2).toFixed(1)}" y="${h - 8}" text-anchor="middle" fill="var(--muted)" font-size="9">${esc(String(r[labelKey]).slice(0, 5))}</text>`;
      }
    });
    svg.innerHTML = out;
    if (window.JervisChartFX && tipPts.length) {
      window.JervisChartFX.attachPointTooltip(svg, tipPts, { width: w, height: h, maxDist: 44 });
    }
  }

  function renderMaeMfeScatter() {
    const svg = $("mae-mfe-svg");
    const box = $("excursion-insights");
    if (!svg || !box) return;
    const pts = state.trades.slice(0, 100);
    const w = 460, h = 220, pad = { l: 42, r: 16, t: 16, b: 30 };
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
    const scPts = [];
    pts.forEach((p) => {
      const cx = pad.l + (Number(p.mae_r || 0) / maxX) * iw;
      const cy = h - pad.b - (Number(p.mfe_r || 0) / maxY) * ih;
      const col = p.outcome === "WIN" ? "var(--green)" : "var(--red)";
      out += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4" fill="${col}" opacity="0.78"></circle>`;
      scPts.push({
        x: cx,
        y: cy,
        trade: p,
        html: `<div class="tt-head"><span>${esc(p.canonical_symbol)} ${esc(p.direction || "")}</span><span class="${p.outcome === "WIN" ? "pos" : "neg"}">${esc(p.outcome)}</span></div>
          <div class="tt-row"><span>Net / R</span><strong class="${clsSign(p.net_pnl)}">${fmtMoney(p.net_pnl, true)} (${p.r_multiple}R)</strong></div>
          <div class="tt-row"><span>MAE / MFE</span><strong>${p.mae_r}R / ${p.mfe_r}R</strong></div>`,
      });
    });
    svg.innerHTML = out;
    if (window.JervisChartFX && scPts.length) {
      window.JervisChartFX.attachPointTooltip(svg, scPts, {
        width: w,
        height: h,
        maxDist: 36,
        onClick: (pt) => {
          if (pt.trade) openTradeJournalModal(pt.trade);
        },
      });
    }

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

  // ---- View 5: Autopilot, Risk Governor Guardrails, Scanner Feed, Desk Briefing, Regime/DI, Bandit, Tournament, Memory ----
  function renderAutopilotView(s) {
    // 1. Live Risk Governor Guardrails & Currency Net Exposure
    const health = s.health || {};
    const pol = s.policy || {};
    const exp = health.exposure || {};
    const thr = health.throttle || {};
    if ($("ap-health-badge")) {
      const hb = health.hard_breach;
      $("ap-health-badge").textContent = hb ? "HARD BREACH" : `THROTTLE ${(thr.multiplier ?? 1).toFixed(2)}x (${thr.tier_label || "NORMAL"})`;
      $("ap-health-badge").className = `pill ${hb ? "red" : Number(thr.multiplier ?? 1) < 1 ? "amber" : "green"}`;
    }
    if ($("ap-guardrails-grid")) {
      const dailyPct = Math.max(0, Number(health.daily_loss_pct ?? 0));
      const dailyMax = Math.max(0.1, Number(pol.max_daily_loss_pct ?? 3.0));
      const weeklyPct = Math.max(0, Number(health.weekly_loss_pct ?? 0));
      const weeklyMax = Math.max(0.1, Number(pol.max_weekly_loss_pct ?? 6.0));
      const ddPct = Math.max(0, Number(thr.drawdown_pct ?? 0));
      const ddMax = Math.max(0.1, Number(pol.max_drawdown_pct ?? 10.0));
      const riskPct = Math.max(0, Number(exp.total_open_risk_pct ?? 0));
      const riskMax = Math.max(0.1, Number(pol.max_total_open_risk_pct ?? 3.0));
      const bar = (label, cur, lim) => {
        const pct = Math.min(100, (cur / lim) * 100);
        const col = pct >= 80 ? "var(--neg)" : pct >= 50 ? "var(--amber)" : "var(--pos)";
        return `<div class="guard-box">
          <div class="item-head"><span class="muted">${label}</span><span class="mono"><strong>${cur.toFixed(2)}%</strong> / ${lim.toFixed(1)}%</span></div>
          <div class="guard-track"><div class="guard-fill" style="width:${pct.toFixed(1)}%;background:${col}"></div></div>
        </div>`;
      };
      $("ap-guardrails-grid").innerHTML =
        bar("Daily Loss Used", dailyPct, dailyMax) +
        bar("Weekly Loss Used", weeklyPct, weeklyMax) +
        bar("Peak Drawdown", ddPct, ddMax) +
        bar("Total Open Risk", riskPct, riskMax);
    }
    if ($("ap-ccy-exposure")) {
      const ccyMap = exp.currency_net_risk_pct || {};
      const blocked = new Set(exp.blocked_currencies || []);
      const ccys = ["USD", "EUR", "GBP", "JPY", "CAD", "XAU"];
      $("ap-ccy-exposure").innerHTML = ccys
        .map((c) => {
          const val = Number(ccyMap[c] ?? 0);
          const isBlk = blocked.has(c);
          return `<div class="ccy-exp-pill" style="${isBlk ? "border-color:var(--neg)" : ""}">
            <strong>${c}</strong>
            <span class="${isBlk ? "neg" : val !== 0 ? "pos" : "muted"}">${val >= 0 ? "+" : ""}${val.toFixed(2)}%${isBlk ? " BLK" : ""}</span>
          </div>`;
        })
        .join("");
    }

    // 2. Desk AI Briefing + Live Scanner Decisions ("Why No Trade?")
    const briefs = s.intelligence?.recent_briefings || [];
    if ($("ap-desk-briefing-box")) {
      if (briefs.length) {
        const b0 = briefs[0];
        const recs = (b0.recommendations || [])
          .slice(0, 2)
          .map((r) =>
            typeof r === "string"
              ? `<li>${esc(r)}</li>`
              : `<li><span class="pill ${r.priority === "HIGH" ? "red" : "amber"}" style="margin-right:4px">${esc(r.priority || "INFO")}</span><strong>${esc(r.title || "")}</strong> — ${esc(r.rationale || "")}</li>`
          )
          .join("");
        $("ap-desk-briefing-box").innerHTML = `
          <div class="item-head">
            <span><span class="pill amber">${esc(b0.posture || "BALANCED")}</span> <strong>${esc(b0.headline || "Desk Briefing")}</strong></span>
            <span class="mono muted" style="font-size:10px">${esc(String(b0.generated_at || "").slice(11, 19))}Z</span>
          </div>
          ${b0.executive_summary ? `<div class="muted" style="margin-top:4px;font-size:11.5px">${esc(b0.executive_summary)}</div>` : ""}
          ${recs ? `<ul style="margin:6px 0 0 14px;padding:0;font-size:11px;display:flex;flex-direction:column;gap:3px">${recs}</ul>` : ""}`;
      } else {
        $("ap-desk-briefing-box").innerHTML = `<div class="muted">Click <strong>Generate AI Briefing</strong> to synthesize live regime, drift, exposure &amp; macro desk posture.</div>`;
      }
    }
    const scanFeed = s.scanner_feed || [];
    if ($("ap-scanner-feed")) {
      $("ap-scanner-feed").innerHTML = scanFeed.length
        ? scanFeed
            .slice(0, 12)
            .map(
              (sc) => `<div class="item-card">
                <div class="item-head">
                  <span><span class="pill ${sc.action === "ENTER" ? "green" : sc.action === "BLOCKED" ? "red" : "amber"}">${esc(sc.action)}</span> <strong>${esc(sc.canonical_symbol)}</strong> <span class="muted">${esc(sc.engine || sc.bot_id)}</span></span>
                  <span class="mono muted" style="font-size:10px">${esc(sc.reason_code || "")} · ${esc(String(sc.timestamp || "").slice(11, 19))}Z</span>
                </div>
                <div class="muted" style="font-size:11px">${esc(sc.detail || "")}</div>
              </div>`
            )
            .join("")
        : `<div class="muted">Live EA scanner evaluations (entry gates, spread/news/DI filters) appear here automatically during active sessions.</div>`;
    }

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
  const ENGINE_LABELS = {
    h1_donchian: "H1 Donchian(20)",
    crabel: "Crabel NY Breakout",
    connors: "Connors D1 RSI(2)",
    donchian: "H1 Donchian",
    asia_gold_volexp: "Asia/SGE Gold (00–07 UTC)",
    london_jpy_volexp: "London USDJPY (07–12:30 UTC)",
    ny_volexp: "NY/COMEX VolExp (13–20 UTC)",
    trend_breakout: "Trend Breakout",
    orb_momentum: "ORB Momentum",
  };

  function renderFleetView(s) {
    const grid = $("fleet-cards-grid");
    if (!grid) return;
    // Do not wipe in-progress edits while the user is typing in Bot Controls inputs
    if (document.activeElement && document.activeElement.closest("#fleet-cards-grid") &&
        ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) {
      return;
    }
    const stages = s.lab?.promotion_stages || {};
    grid.innerHTML = (s.fleet || [])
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
          ? `<div class="sub-head" style="margin:8px 0 4px">Engines / Sessions</div><div style="display:flex;flex-wrap:wrap;gap:6px">${engs
              .map(
                ([eng, on]) =>
                  `<label class="inline-check"><input type="checkbox" class="cb-bot-eng" data-bot="${esc(b.bot_id)}" data-eng="${esc(eng)}" ${on ? "checked" : ""} /> ${esc(ENGINE_LABELS[eng] || eng)}</label>`
              )
              .join("")}</div>`
          : "";
        const routing = s.intelligence?.bot_routing?.[b.bot_id];
        const sysMode = s.system?.mode || "RUNNING";
        const stage = stages[b.bot_id] || "FULL_LIVE";
        let pillCls = "amber";
        let pillTxt = "PAUSED";
        if (!b.enabled) {
          pillCls = "amber";
          pillTxt = "PAUSED";
        } else if (sysMode !== "RUNNING") {
          pillCls = "red";
          pillTxt = sysMode;
        } else if (stage === "SHADOW" || stage === "RESEARCH" || stage === "BACKTEST") {
          pillCls = "amber";
          pillTxt = stage;
        } else if (routing && Number(routing.regime_multiplier) <= 0) {
          pillCls = "amber";
          pillTxt = `REGIME: ${routing.dominant_regime}`;
        } else {
          pillCls = "green";
          pillTxt = "ACTIVE";
        }
        const hbTxt = b.heartbeat?.last_message
          ? `EA Live: ${b.heartbeat.last_message}`
          : routing?.reason || "Synced via MT5 Common Bridge";
        const baseRisk = Number(b.base_risk_pct ?? 0.5).toFixed(2);
        const maxOpen = Number(b.max_open_positions ?? 2);
        return `<div class="card" style="padding:14px 16px">
          <div class="item-head">
            <strong>${esc(b.display_name)}</strong>
            <span class="pill ${pillCls}">${esc(pillTxt)}</span>
          </div>
          <div class="mono muted" style="font-size:11px">${esc(b.bot_id)} · ${esc(stage)} · Eff Risk ${b.effective_risk_pct}% · ${esc(b.session_window_utc || "")}</div>
          <div class="muted" style="font-size:11px;margin-top:3px">${esc(hbTxt)}</div>
          <div style="display:flex;gap:8px;align-items:center;margin-top:8px;flex-wrap:wrap">
            <label class="mono muted" style="font-size:11px;display:inline-flex;align-items:center;gap:4px">Risk%
              <input type="number" class="ctrl-input inp-bot-risk" data-bot="${esc(b.bot_id)}" min="0.1" max="3.0" step="0.05" value="${baseRisk}" style="width:62px;padding:2px 6px;font-size:11px" />
            </label>
            <label class="mono muted" style="font-size:11px;display:inline-flex;align-items:center;gap:4px">MaxOpen
              <input type="number" class="ctrl-input inp-bot-maxopen" data-bot="${esc(b.bot_id)}" min="1" max="10" step="1" value="${maxOpen}" style="width:50px;padding:2px 6px;font-size:11px" />
            </label>
            <button type="button" class="btn-secondary btn-save-bot-risk" data-bot="${esc(b.bot_id)}" style="padding:2px 8px;font-size:11px">Apply</button>
          </div>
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
    $("fleet-cards-grid").querySelectorAll(".btn-save-bot-risk").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const bid = btn.getAttribute("data-bot");
        const riskEl = $("fleet-cards-grid").querySelector(`.inp-bot-risk[data-bot="${bid}"]`);
        const openEl = $("fleet-cards-grid").querySelector(`.inp-bot-maxopen[data-bot="${bid}"]`);
        const base_risk_pct = Number(riskEl?.value || 0.5);
        const max_open_positions = parseInt(openEl?.value || "2", 10);
        await api(`/api/bots/${bid}`, {
          method: "PATCH",
          body: JSON.stringify({ base_risk_pct, max_open_positions }),
        });
        toast(`${fmtBot(bid)} risk=${base_risk_pct.toFixed(2)}% maxOpen=${max_open_positions} synced to MT5`);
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
    document.querySelectorAll("#close-pos-dialog .preset-btn").forEach((b) =>
      b.classList.toggle("active", b.getAttribute("data-pct") === "100")
    );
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

  function isoWeekKeyFromIso(isoStr) {
    const dt = new Date(String(isoStr || ""));
    if (Number.isNaN(dt.getTime())) return "";
    const d = new Date(Date.UTC(dt.getUTCFullYear(), dt.getUTCMonth(), dt.getUTCDate()));
    const dayNum = d.getUTCDay() || 7;
    d.setUTCDate(d.getUTCDate() + 4 - dayNum);
    const yearStart = new Date(Date.UTC(d.getUTCFullYear(), 0, 1));
    const weekNo = Math.ceil(((d - yearStart) / 86400000 + 1) / 7);
    return `${d.getUTCFullYear()}-W${String(weekNo).padStart(2, "0")}`;
  }

  function openPeriodModal(periodType, periodKey) {
    $("pj-type").value = periodType;
    $("pj-key").value = periodKey;
    $("pj-title").textContent = `${periodType.toUpperCase()} Reflection · ${periodKey}`;
    const periodTrades = state.trades.filter((t) =>
      periodType === "daily"
        ? String(t.close_time || "").startsWith(periodKey)
        : periodType === "monthly"
        ? String(t.close_time || "").startsWith(periodKey)
        : periodType === "weekly"
        ? isoWeekKeyFromIso(t.close_time) === periodKey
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
    // Global Tactile Press Feedback for EVERY interactive button across the entire app
    document.addEventListener(
      "pointerdown",
      (e) => {
        const target = e.target?.closest?.(
          "button, .btn-primary, .btn-secondary, .btn-danger, .seg-btn, .nav-btn, .gloom-ws-btn, .scope-btn, .unit-btn, .cmd-chip, .askb-pill, .ap-pill, .go-btn, .icon-btn, .mkt-tab, .wb-btn, .wb-tab, .preset-btn, .tape-chip, .imap-tile, .tm-tile"
        );
        if (!target || target.disabled) return;
        target.classList.add("btn-pressed");
        const clear = () => target.classList.remove("btn-pressed");
        setTimeout(clear, 160);
      },
      { passive: true }
    );

    // Live Scroll-Position HUD (rAF-throttled, fixed-width badge -> zero footer reflow/jitter!)
    const contentEl = document.querySelector("main.content");
    let hudRaf = 0;
    let lastHudText = "";
    function updateScrollHud() {
      hudRaf = 0;
      const rail = $("scroll-progress-rail");
      const pill = $("scroll-pos-pill");
      if (!contentEl || !rail || !pill) return;
      const maxScroll = Math.max(0, contentEl.scrollHeight - contentEl.clientHeight);
      const st = contentEl.scrollTop;
      const pct = maxScroll > 4 ? Math.min(100, Math.round((st / maxScroll) * 100)) : 0;
      rail.style.width = `${pct}%`;
      const nextText = maxScroll <= 4 ? "↕ ALL" : pct === 0 ? "↕ TOP" : pct >= 99 ? "↕ END" : `↕ ${pct}%`;
      if (nextText !== lastHudText) {
        lastHudText = nextText;
        pill.textContent = nextText;
      }
      pill.title = `Workspace scroll position: ${pct}%`;
    }
    function scheduleScrollHud() {
      if (!hudRaf) hudRaf = requestAnimationFrame(updateScrollHud);
    }
    if (contentEl) {
      contentEl.addEventListener("scroll", scheduleScrollHud, { passive: true });
      window.addEventListener("resize", scheduleScrollHud, { passive: true });
      setTimeout(scheduleScrollHud, 250);
    }

    // Sidebar navigation
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.view = btn.getAttribute("data-view");
        document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${state.view}`));
        if (contentEl) contentEl.scrollTop = 0;
        if (state.view === "dashboard") {
          renderPerfChart();
          if (window.JervisKenyaPortfolio?.refreshHomeWidget) window.JervisKenyaPortfolio.refreshHomeWidget();
        }
        if (state.view === "observatory") renderAllMarketCharts();
        if (state.view === "kenya-stocks" && window.JervisKenyaStocks?.activate) window.JervisKenyaStocks.activate();
        if (window.JervisTerminalPro?.onViewActivated) window.JervisTerminalPro.onViewActivated(state.view);
        setTimeout(updateScrollHud, 80);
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
    $("btn-refresh-markets")?.addEventListener("click", () =>
      withButtonFeedback(
        $("btn-refresh-markets"),
        "Refreshing…",
        async () => {
          await api("/api/terminal/markets/refresh", { method: "POST" });
          await refreshObservatoryData();
        },
        "Refreshed market data, NSE Kenya & news feeds"
      )
    );
    document.querySelectorAll("#movers-scope-group .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        document.querySelectorAll("#movers-scope-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        loadObservatoryMovers(b.getAttribute("data-scope") || "NSE", state.moversTab);
      })
    );
    document.querySelectorAll("#movers-tab-group .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        document.querySelectorAll("#movers-tab-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        loadObservatoryMovers(state.moversScope, b.getAttribute("data-tab") || "gainers");
      })
    );
    $("btn-refresh-poly")?.addEventListener("click", async () => {
      try {
        const res = await api("/api/terminal/predictions?force=true");
        renderPredictionMarkets(res.predictions);
        toast("Refreshed live Prediction Markets");
      } catch (err) {
        toast(`Prediction markets error: ${err.message}`);
      }
    });
    $("btn-gen-desk-briefing")?.addEventListener("click", async () => {
      const btn = $("btn-gen-desk-briefing");
      if (btn) { btn.disabled = true; btn.textContent = "Generating…"; }
      try {
        await api("/api/intelligence/briefing", { method: "POST", body: JSON.stringify({ allow_llm_call: false }) });
        toast("Generated Desk Analyst AI Briefing");
        await refreshAll();
      } catch (err) {
        toast(`Briefing error: ${err.message}`);
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = "Generate AI Briefing"; }
      }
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
    $("btn-export-csv").addEventListener("click", () =>
      withButtonFeedback(
        $("btn-export-csv"),
        "Exporting…",
        () =>
          downloadUrlAsFile(
            `/api/observatory/export/csv?bot=${encodeURIComponent(state.botScope)}`,
            `jervis_trades_${state.botScope}.csv`
          )
      )
    );
    $("btn-view-all-trades").addEventListener("click", () =>
      document.querySelector('.nav-btn[data-view="tradelog"]').click()
    );
    $("btn-jump-inbox").addEventListener("click", () =>
      document.querySelector('.nav-btn[data-view="autopilot"]').click()
    );

    // Autopilot & Evolution Actions
    $("btn-run-rollover").addEventListener("click", () =>
      withButtonFeedback(
        $("btn-run-rollover"),
        "Running…",
        async () => {
          await api("/api/autopilot/rollover", { method: "POST" });
          await refreshAll();
        },
        "Daily Rollover + Nightly Dreamer completed"
      )
    );
    $("btn-run-evolution").addEventListener("click", () =>
      withButtonFeedback(
        $("btn-run-evolution"),
        "Evolving…",
        async () => {
          await api("/api/autopilot/evolution", { method: "POST" });
          await refreshAll();
        },
        "Weekend Evolution 5-Gate Gauntlet completed"
      )
    );
    $("btn-run-dream").addEventListener("click", () =>
      withButtonFeedback(
        $("btn-run-dream"),
        "Dreaming…",
        async () => {
          await api("/api/memory/dream", { method: "POST", body: JSON.stringify({ allow_llm: false }) });
          await refreshAll();
        },
        "Dream consolidation indexed into FTS5 Memory"
      )
    );
    $("btn-memory-search").addEventListener("click", () =>
      withButtonFeedback(
        $("btn-memory-search"),
        "Searching…",
        async () => {
          const q = encodeURIComponent(($("memory-search-input").value || "").trim());
          const res = await api(`/api/memory/search?q=${q}`);
          renderMemoryEpisodes(res.episodes || []);
          return res.episodes?.length || 0;
        },
        (n) => `Found ${n} matching memory episode(s)`
      )
    );

    // System Mode & Emergency Flatten
    $("btn-resume-sys").addEventListener("click", () =>
      withButtonFeedback(
        $("btn-resume-sys"),
        "Resuming…",
        async () => {
          await api("/api/system/resume", { method: "POST", body: JSON.stringify({ reason: "Observatory Resume" }) });
          await refreshAll();
        },
        "System resumed RUNNING"
      )
    );
    $("btn-pause-sys").addEventListener("click", () =>
      withButtonFeedback(
        $("btn-pause-sys"),
        "Pausing…",
        async () => {
          await api("/api/system/pause", { method: "POST", body: JSON.stringify({ reason: "Observatory Pause" }) });
          await refreshAll();
        },
        "System PAUSED"
      )
    );
    if ($("btn-watchdog-reset")) {
      $("btn-watchdog-reset").addEventListener("click", () =>
        withButtonFeedback(
          $("btn-watchdog-reset"),
          "Resetting…",
          async () => {
            await api("/api/ops/watchdog/reset", { method: "POST" });
            await refreshAll();
          },
          "Watchdog recovery budget reset"
        )
      );
    }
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
      if (e.key === "color-scheme" && e.newValue) {
        const theme = e.newValue === "light" ? "light" : e.newValue === "dark" ? "dark" : "terminal";
        document.documentElement.setAttribute("data-theme", theme);
        const meta = document.querySelector('meta[name="color-scheme"]');
        if (meta) meta.content = theme === "light" ? "light" : "dark";
        if (typeof syncThemeBadge === "function") syncThemeBadge();
      }
    });
  }

  window.JervisApp = {
    api,
    esc,
    toast,
    fmtMoney,
    clsSign,
    downloadCsvRows,
    downloadUrlAsFile,
    copyText,
    withButtonFeedback,
    runTerminalCommand,
    refreshObservatoryData,
    switchView(viewId) {
      const btn = document.querySelector(`.nav-btn[data-view="${viewId}"]`);
      if (btn) btn.click();
    },
    getState: () => state,
  };
  window.switchView = window.JervisApp.switchView;

  syncThemeBadge();
  installDialogLightDismissFallback();
  bindEvents();

  // Desktop App integration (PyWebView native bridge + ?view= deep-link for detached multi-monitor windows)
  (function initDesktopFeatures() {
    const params = new URLSearchParams(window.location.search);
    const isDesktop = params.get("desktop") === "1" || Boolean(window.pywebview);
    const reqView = params.get("view");
    if (reqView) {
      setTimeout(() => {
        const btn = document.querySelector(`.nav-btn[data-view="${reqView}"]`);
        if (btn) btn.click();
      }, 60);
    }
    const showDesktopBar = () => {
      const bar = $("desktop-controls");
      if (bar) bar.classList.remove("hidden");
    };
    if (isDesktop) showDesktopBar();
    window.addEventListener("pywebviewready", showDesktopBar);

    $("btn-desk-popout")?.addEventListener("click", async () => {
      const curView = state.view || "workbench";
      try {
        if (window.pywebview?.api?.open_detached_window) {
          await window.pywebview.api.open_detached_window(curView, `Jervis Terminal — ${curView.toUpperCase()}`);
          toast(`Opened detached ${curView.toUpperCase()} desktop window`);
        } else {
          window.open(`${window.location.origin}/?desktop=1&view=${encodeURIComponent(curView)}`, "_blank", "width=1280,height=820");
          toast(`Opened ${curView.toUpperCase()} in new window`);
        }
      } catch (err) {
        toast(`Pop Out failed: ${err?.message || err}`);
      }
    });
    $("btn-desk-pin")?.addEventListener("click", async () => {
      if (!window.pywebview?.api?.toggle_always_on_top) return toast("Always-on-top requires Desktop App mode");
      try {
        const res = await window.pywebview.api.toggle_always_on_top();
        const btn = $("btn-desk-pin");
        btn?.classList.toggle("active", Boolean(res?.always_on_top));
        btn?.setAttribute("aria-pressed", res?.always_on_top ? "true" : "false");
        toast(res?.always_on_top ? "Window pinned Always-on-Top" : "Window unpinned");
      } catch (err) {
        toast(`Pin failed: ${err?.message || err}`);
      }
    });
    $("btn-desk-fullscreen")?.addEventListener("click", async () => {
      const btn = $("btn-desk-fullscreen");
      try {
        if (window.pywebview?.api?.toggle_fullscreen) {
          await window.pywebview.api.toggle_fullscreen();
          btn?.classList.toggle("active");
          toast("Toggled fullscreen mode");
        } else if (!document.fullscreenElement) {
          await document.documentElement.requestFullscreen?.();
          btn?.classList.add("active");
          toast("Entered fullscreen");
        } else {
          await document.exitFullscreen?.();
          btn?.classList.remove("active");
          toast("Exited fullscreen");
        }
      } catch (err) {
        toast(`Fullscreen error: ${err?.message || err}`);
      }
    });
  })();

  refreshAll();
  connectSSE();
  // Lightweight periodic fallback pulse (30s, only when tab visible); real-time updates push immediately via SSE
  setInterval(() => {
    if (!document.hidden && !state.isChartDragging) refreshObservatoryData();
  }, 30000);
})();
