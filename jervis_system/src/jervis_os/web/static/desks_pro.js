/* Jervis Terminal v3 — Institutional Wall Street Multi-Desk Suite (desks_pro.js)
 *
 * Powers #view-desks and all Terminal v3 <GO> commands:
 *   1. ALTD <GO> + IMAP Weighted Treemap + MYQ FX Swaps + Regional WEI / 23/5 EXT + World Events Futuretests
 *   2. DEBATE <GO>: 4-Agent Hedge Fund Committee + TimesFM Vol-Scaled Sizing + Pine Script v6 + Efficient Frontier
 *   3. SMC <GO> & LENS <GO>: Waves (2.3x ATR), Liquidity Map, Hologram Volume Profiles + AI Agent Lens & Paper Ledger
 *   4. FAN <GO> & SWEEP <GO>: 1,000-Path Forecast Fan + Pre-Trade Replay + 10,000-Path Lie Detector & Fragility Grid
 *   5. FLOW <GO>: Order-Book Heatmap + Naked Levels + 3/3 Confluence + Wall Spoofing (PULLED/EATEN) + DOM & Tape
 *   6. TEAR <GO> + FACTORS <GO> + ZBOT <GO>: 5-Chart QF-Lib Tearsheet + 24-Factor Lab + Z-Score Kelly + CoinFull Neutral
 *   7. MM <GO>: Jane Street ETC '22 Market Maker + 5-Distance Fee Sweep + u(K,T) Implied Volatility Surface
 *   8. QMIND <GO>: QuantMind Financial Knowledge Graph (arXiv/News/RMS RAG) + Wall Street Leaked Playbook Vault
 */
(() => {
  "use strict";

  const A = () => window.JervisApp;
  const $ = (id) => document.getElementById(id);

  const dState = {
    activeTab: "pro_suite",
    symbol: "BTCUSDT",
    altdPreset: "US_RETAIL",
    imapUniverse: "ALL",
    myqPair: "EURUSD",
    myqRoom: "ALL",
    myqLowerTab: "history",
    eventId: "OIL_SHOCK_40",
    smcSymbol: "BTCUSDT",
    smcTf: "H1",
    lensSymbol: "EURUSD",
    lensTf: "H1",
    flowSymbol: "BTCUSDT",
    flowTimer: null,
    tearBot: "all",
    factorSym: "XAUUSD",
    factorCat: "ALL",
    lastDebate: null,
    lastMm: null,
    loaded: {},
  };

  function esc(v) {
    return A() ? A().esc(v) : String(v ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
  }

  function heatColor(pct) {
    const v = Math.max(-3.5, Math.min(3.5, Number(pct || 0)));
    if (Math.abs(v) < 0.08) return "#272c36";
    if (v > 0) {
      const t = Math.min(1, v / 3.2);
      const r = Math.round(22 - 14 * t);
      const g = Math.round(78 + 115 * t);
      const b = Math.round(52 + 28 * t);
      return `rgb(${r},${g},${b})`;
    }
    const t = Math.min(1, Math.abs(v) / 3.2);
    const r = Math.round(108 + 118 * t);
    const g = Math.round(32 - 12 * t);
    const b = Math.round(38 - 10 * t);
    return `rgb(${r},${g},${b})`;
  }

  function svgSparkline(vals, w = 84, h = 22) {
    if (!vals || vals.length < 2) return "";
    const nums = vals.map(Number);
    const lo = Math.min(...nums), hi = Math.max(...nums);
    const span = Math.max(hi - lo, 1e-9);
    const pts = nums
      .map((v, i) => `${((i / (nums.length - 1)) * w).toFixed(1)},${(h - 2 - ((v - lo) / span) * (h - 4)).toFixed(1)}`)
      .join(" ");
    const col = nums[nums.length - 1] >= nums[0] ? "#00d26a" : "#ff4d4f";
    return `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" class="spark-inline"><polyline fill="none" stroke="${col}" stroke-width="1.4" points="${pts}"/></svg>`;
  }

  function setActiveDeskTab(tabId) {
    dState.activeTab = tabId;
    document.querySelectorAll("#desks-tab-bar .seg-btn").forEach((b) =>
      b.classList.toggle("active", b.getAttribute("data-dtab") === tabId)
    );
    document.querySelectorAll("#view-desks .desk-pane").forEach((p) =>
      p.classList.toggle("hidden", p.id !== `desk-pane-${tabId}`)
    );
    stopFlowAuto();
    loadActiveDeskTab(tabId);
  }

  function stopFlowAuto() {
    if (dState.flowTimer) {
      clearInterval(dState.flowTimer);
      dState.flowTimer = null;
    }
    const btn = $("btn-flow-live");
    if (btn) {
      btn.textContent = "Live 10s: OFF";
      btn.classList.remove("active");
    }
  }

  async function loadActiveDeskTab(tabId) {
    try {
      if (tabId === "pro_suite") {
        await window.JervisProSuite?.loadAll?.();
      } else if (tabId === "altd") {
        await Promise.all([loadAltdChart(), loadImapTreemap(), loadMyqBoard(), loadRegionalWei(), loadFuturetest()]);
      } else if (tabId === "debate") {
        await runDebateDesk();
      } else if (tabId === "smc_lens") {
        await Promise.all([loadSmcDesk(), loadAiLensDesk()]);
      } else if (tabId === "forecast") {
        await Promise.all([runFanReplay(), runLieDetector()]);
      } else if (tabId === "flow") {
        await loadOrderFlowDesk(false);
      } else if (tabId === "lab") {
        await Promise.all([loadTearsheetDesk(), loadFactorLabDesk(), loadZBotDesk()]);
      } else if (tabId === "mm") {
        await runMarketMakerDesk();
      } else if (tabId === "qmind") {
        await loadQuantMindDesk();
      }
      dState.loaded[tabId] = true;
    } catch (err) {
      A()?.toast(`Desk load error (${tabId}): ${err.message}`);
    }
  }

  // =========================================================================
  // TAB 1: ALTD <GO>, IMAP WEIGHTED TREEMAP, MYQ FX SWAPS, REGIONAL WEI/EXT, EVENTS
  // =========================================================================

  async function loadAltdChart(preset = dState.altdPreset, sym = null) {
    dState.altdPreset = preset;
    const qs = sym ? `preset=${encodeURIComponent(preset)}&symbol=${encodeURIComponent(sym)}` : `preset=${encodeURIComponent(preset)}`;
    const data = await A().api(`/api/terminal/v3/altd?${qs}`);
    dState.altdPreset = data.preset_id;
    const sel = $("altd-preset-select");
    if (sel) sel.value = data.preset_id;
    if ($("altd-title-meta")) $("altd-title-meta").textContent = data.title;
    renderAltdSvg(data);
    renderAltdDivergence(data);
  }

  function renderAltdSvg(data) {
    const svg = $("altd-chart-svg");
    if (!svg || !data?.dates?.length) return;
    const W = 980, H = 430;
    const pad = { l: 18, r: 64, t: 18, b: 30 };
    const iw = W - pad.l - pad.r;
    const ih = H - pad.t - pad.b;
    const totalLen = data.dates.length;
    const FX = window.JervisChartFX;
    const dataKey = `altd:${data.preset_id}:${totalLen}:${(data.callouts || []).length}`;
    const vp = FX && totalLen >= 16 ? FX.getViewport(svg, dataKey, totalLen) : { start: 0, end: totalLen };
    const dates = data.dates.slice(vp.start, vp.end);
    const n = dates.length;
    const footSliced = (data.foot_series || []).map((s) => ({ ...s, values: s.values.slice(vp.start, vp.end) }));
    const webSliced = (data.web_series || []).map((s) => ({ ...s, values: s.values.slice(vp.start, vp.end) }));
    const visVals = [...footSliced, ...webSliced].flatMap((s) => s.values.map(Number));
    const yMin = visVals.length ? Math.floor((Math.min(...visVals) - 4) / 5) * 5 : Number(data.y_bounds.min);
    const yMax = visVals.length ? Math.ceil((Math.max(...visVals) + 6) / 5) * 5 : Number(data.y_bounds.max);
    const xAt = (i) => pad.l + (i / Math.max(1, n - 1)) * iw;
    const yAt = (v) => pad.t + ((yMax - v) / Math.max(1e-6, yMax - yMin)) * ih;

    let g = `<rect x="0" y="0" width="${W}" height="${H}" fill="#05070b" rx="4"/>`;
    const stepY = yMax - yMin > 80 ? 10 : 5;
    for (let v = Math.ceil(yMin / stepY) * stepY; v <= yMax; v += stepY) {
      const y = yAt(v);
      const isZero = Math.abs(v) < 0.01;
      g += `<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${W - pad.r}" y2="${y.toFixed(1)}" stroke="${isZero ? "#475569" : "#18202c"}" stroke-width="${isZero ? 1.2 : 0.8}"/>`;
      g += `<text x="${W - pad.r + 6}" y="${(y + 3).toFixed(1)}" fill="#94a3b8" font-size="9.5" font-family="var(--font-mono)">${v.toFixed(1)}%</text>`;
    }
    const tickStep = Math.max(1, Math.floor(n / 10));
    for (let i = 0; i < n; i += tickStep) {
      const x = xAt(i);
      g += `<line x1="${x.toFixed(1)}" y1="${pad.t}" x2="${x.toFixed(1)}" y2="${H - pad.b}" stroke="#141b25" stroke-width="0.7"/>`;
      g += `<text x="${x.toFixed(1)}" y="${H - 10}" text-anchor="middle" fill="#8b95a5" font-size="9" font-family="var(--font-mono)">${esc(String(dates[i]).slice(0, 7))}</text>`;
    }

    // Rectangular seasonal highlight windows
    (data.windows || []).forEach((win) => {
      if (win.end_index < vp.start || win.start_index >= vp.end) return;
      const x1 = xAt(Math.max(0, win.start_index - vp.start));
      const x2 = xAt(Math.min(n - 1, win.end_index - vp.start));
      const yTop = yAt(Math.min(yMax, win.y_max)), yBot = yAt(Math.max(yMin, win.y_min));
      g += `<rect x="${x1.toFixed(1)}" y="${yTop.toFixed(1)}" width="${Math.max(12, x2 - x1).toFixed(1)}" height="${Math.max(18, yBot - yTop).toFixed(1)}" fill="rgba(255,255,255,0.04)" stroke="${esc(win.color || "#f8fafc")}" stroke-width="2.2"/>`;
      g += `<text x="${((x1 + x2) / 2).toFixed(1)}" y="${Math.min(H - pad.b - 6, yBot + 15).toFixed(1)}" text-anchor="middle" fill="#f8fafc" font-size="10.5" font-weight="700">${esc(win.label)}</text>`;
    });

    // Multi-peer Foot Traffic & Web Traffic curves
    const drawSeries = (arr, sw) => {
      arr.forEach((s) => {
        const pts = s.values.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
        g += `<polyline fill="none" stroke="${esc(s.color)}" stroke-width="${sw}" points="${pts}"/>`;
      });
    };
    drawSeries(footSliced, 1.35);
    drawSeries(webSliced, 1.75);

    // Vertical dashed event callout banners
    (data.callouts || []).forEach((c, idx) => {
      const localIdx = c.point_index - vp.start;
      if (localIdx < 0 || localIdx >= n) return;
      const cx = xAt(localIdx);
      const cy = yAt(Math.max(yMin, Math.min(yMax, c.target_y)));
      const boxW = Math.min(210, Math.max(138, c.label.length * 6.2));
      const boxH = 38;
      const boxX = Math.max(pad.l + 195, Math.min(W - pad.r - boxW - 10, cx - boxW / 2));
      const boxY = pad.t + 8 + (idx % 2) * 52;
      g += `<line x1="${cx.toFixed(1)}" y1="${(boxY + boxH).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${cy.toFixed(1)}" stroke="${esc(c.color)}" stroke-width="1.8" stroke-dasharray="5,4"/>`;
      g += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4" fill="${esc(c.color)}" stroke="#05070b" stroke-width="1.5"/>`;
      g += `<rect x="${boxX.toFixed(1)}" y="${boxY.toFixed(1)}" width="${boxW.toFixed(1)}" height="${boxH}" rx="3" fill="${esc(c.color)}" opacity="0.93"/>`;
      const words = String(c.label).split(" ");
      const mid = Math.ceil(words.length / 2);
      const line1 = words.slice(0, mid).join(" ").slice(0, 32);
      const line2 = words.slice(mid).join(" ").slice(0, 32);
      g += `<text x="${(boxX + boxW / 2).toFixed(1)}" y="${(boxY + 15).toFixed(1)}" text-anchor="middle" fill="#05070b" font-size="10" font-weight="800">${esc(line1)}</text>`;
      if (line2) g += `<text x="${(boxX + boxW / 2).toFixed(1)}" y="${(boxY + 29).toFixed(1)}" text-anchor="middle" fill="#05070b" font-size="10" font-weight="800">${esc(line2)}</text>`;
    });

    g += `<text x="${W - pad.r - 12}" y="${pad.t + 20}" text-anchor="end" fill="#f8fafc" font-size="13" font-weight="800">Web Traffic</text>`;
    g += `<text x="${W - pad.r - 12}" y="${H - pad.b - 14}" text-anchor="end" fill="#e2e8f0" font-size="13" font-weight="800">Foot Traffic</text>`;

    // Top-Left Floating Bloomberg Legend Card
    const legH = 26 + ((data.foot_series?.length || 0) + (data.web_series?.length || 0)) * 15 + 16;
    g += `<rect x="${pad.l + 8}" y="${pad.t + 6}" width="186" height="${legH}" rx="3" fill="rgba(12,16,24,0.9)" stroke="#2b3545"/>`;
    let ly = pad.t + 20;
    g += `<text x="${pad.l + 15}" y="${ly}" fill="#cbd5e1" font-size="9" font-weight="700">${esc(data.primary_layer.slice(0, 28))}</text>`;
    ly += 14;
    (data.foot_series || []).forEach((s) => {
      g += `<rect x="${pad.l + 15}" y="${ly - 7}" width="7" height="7" fill="${esc(s.color)}"/>`;
      g += `<text x="${pad.l + 26}" y="${ly}" fill="#cbd5e1" font-size="8.5" font-family="var(--font-mono)">${esc(s.symbol)} ${esc(s.name.slice(0, 14))}</text>`;
      g += `<text x="${pad.l + 186}" y="${ly}" text-anchor="end" fill="${s.latest >= 0 ? "#4ade80" : "#f87171"}" font-size="8.5" font-family="var(--font-mono)">${s.latest >= 0 ? "+" : ""}${s.latest.toFixed(2)}</text>`;
      ly += 14;
    });
    ly += 5;
    g += `<text x="${pad.l + 15}" y="${ly}" fill="#cbd5e1" font-size="9" font-weight="700">${esc(data.secondary_layer.slice(0, 28))}</text>`;
    ly += 14;
    (data.web_series || []).forEach((s) => {
      g += `<rect x="${pad.l + 15}" y="${ly - 7}" width="7" height="7" fill="${esc(s.color)}"/>`;
      g += `<text x="${pad.l + 26}" y="${ly}" fill="#cbd5e1" font-size="8.5" font-family="var(--font-mono)">${esc(s.symbol)} ${esc(s.name.slice(0, 14))}</text>`;
      g += `<text x="${pad.l + 186}" y="${ly}" text-anchor="end" fill="${s.latest >= 0 ? "#4ade80" : "#f87171"}" font-size="8.5" font-family="var(--font-mono)">${s.latest >= 0 ? "+" : ""}${s.latest.toFixed(2)}</text>`;
      ly += 14;
    });

    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.innerHTML = g;

    if (FX) {
      FX.attachInteractiveViewport(svg, {
        dataKey,
        totalLen,
        sliceStart: vp.start,
        sliceLen: n,
        width: W,
        height: H,
        pad,
        minVal: yMin,
        maxVal: yMax,
        formatY: (v) => `${v >= 0 ? "+" : ""}${Number(v).toFixed(1)}%`,
        getXLabel: (localIdx) => String(dates[localIdx] || "").slice(0, 10),
        getTooltipHtml: (localIdx) => {
          const dt = String(dates[localIdx] || "");
          const wRows = webSliced
            .map((s) => {
              const v = Number(s.values[localIdx] ?? 0);
              return `<div class="tt-row"><span style="color:${esc(s.color)}">● ${esc(s.symbol)} Web</span><strong class="${v >= 0 ? "pos" : "neg"}">${v >= 0 ? "+" : ""}${v.toFixed(2)}%</strong></div>`;
            })
            .join("");
          const fRows = footSliced
            .map((s) => {
              const v = Number(s.values[localIdx] ?? 0);
              return `<div class="tt-row"><span style="color:${esc(s.color)}">● ${esc(s.symbol)} Foot</span><strong class="${v >= 0 ? "pos" : "neg"}">${v >= 0 ? "+" : ""}${v.toFixed(2)}%</strong></div>`;
            })
            .join("");
          return `<div class="tt-head"><span>ALTD YoY Divergence</span><span class="mono muted">${esc(dt)}</span></div>${wRows}${fRows}`;
        },
        onViewportChange: () => renderAltdSvg(data),
      });
    }
  }

  function renderAltdDivergence(data) {
    const el = $("altd-div-body");
    if (!el) return;
    el.innerHTML = (data.divergence_table || [])
      .map(
        (r) => `<tr>
          <td><strong>${esc(r.symbol)}</strong> <span class="muted">${esc(r.name)}</span></td>
          <td class="num mono ${r.foot_yoy >= 0 ? "pos" : "neg"}">${r.foot_yoy >= 0 ? "+" : ""}${r.foot_yoy}%</td>
          <td class="num mono ${r.web_yoy >= 0 ? "pos" : "neg"}">${r.web_yoy >= 0 ? "+" : ""}${r.web_yoy}%</td>
          <td class="num mono ${r.web_minus_foot >= 0 ? "pos" : "neg"}">${r.web_minus_foot >= 0 ? "+" : ""}${r.web_minus_foot}pp</td>
          <td class="num mono">${r.momentum_13w_web >= 0 ? "+" : ""}${r.momentum_13w_web}pp</td>
          <td><span class="pill ${r.signal === "DIGITAL_SURGE" ? "green" : r.signal === "OMNICHANNEL_STRENGTH" ? "amber" : ""}">${esc(r.signal)}</span></td>
        </tr>`
      )
      .join("");
  }

  async function loadImapTreemap(uni = dState.imapUniverse) {
    dState.imapUniverse = uni;
    const data = await A().api(`/api/terminal/v3/imap-treemap?universe=${encodeURIComponent(uni)}`);
    const box = $("imap-treemap-canvas");
    if (!box) return;
    const sectorsHtml = (data.sectors || [])
      .map((s) => {
        const r = s.rect;
        const tilesHtml = (s.tiles || [])
          .map((t) => {
            const tr = t.rect;
            // Express inner tile coords relative to sector box
            const relX = ((tr.x - r.x) / Math.max(r.w, 0.1)) * 100;
            const relY = ((tr.y - r.y) / Math.max(r.h, 0.1)) * 100;
            const relW = (tr.w / Math.max(r.w, 0.1)) * 100;
            const relH = (tr.h / Math.max(r.h, 0.1)) * 100;
            const showDetail = tr.w > 7 && tr.h > 8;
            return `<button type="button" class="tm-tile" data-tmsym="${esc(t.symbol)}"
              title="${esc(t.symbol)} (${esc(t.name)}) · ${t.price} ${esc(t.currency)} (${t.change_pct >= 0 ? "+" : ""}${t.change_pct}%)"
              style="left:${relX.toFixed(2)}%;top:${relY.toFixed(2)}%;width:${relW.toFixed(2)}%;height:${relH.toFixed(2)}%;background:${heatColor(t.change_pct)}">
              <span class="tm-sym">${esc(t.symbol)}</span>
              ${showDetail ? `<span class="tm-chg mono">${t.change_pct >= 0 ? "+" : ""}${t.change_pct}%</span>` : ""}
              ${t.news_count > 0 && showDetail ? `<span class="tm-news">N:${t.news_count}</span>` : ""}
            </button>`;
          })
          .join("");
        return `<div class="tm-sector" style="left:${r.x.toFixed(2)}%;top:${r.y.toFixed(2)}%;width:${r.w.toFixed(2)}%;height:${r.h.toFixed(2)}%">
          <div class="tm-sec-head"><span>${esc(s.sector)}</span><span class="mono ${s.avg_change_pct >= 0 ? "pos" : "neg"}">${s.avg_change_pct >= 0 ? "+" : ""}${s.avg_change_pct}%</span></div>
          ${tilesHtml}
        </div>`;
      })
      .join("");
    box.innerHTML = sectorsHtml;
    box.querySelectorAll(".tm-tile").forEach((btn) =>
      btn.addEventListener("click", () => {
        const sym = btn.getAttribute("data-tmsym");
        if (sym && window.JervisTerminalPro?.openChartSymbol) window.JervisTerminalPro.openChartSymbol(sym);
      })
    );
    if ($("imap-tree-meta")) {
      const topS = (data.outperformers || [])[0];
      const botS = (data.underperformers || [])[0];
      $("imap-tree-meta").textContent = `${data.tile_count} weighted tiles · Leader: ${topS?.sector || "—"} (${topS?.avg_change_pct ?? 0}%) · Laggard: ${botS?.sector || "—"} (${botS?.avg_change_pct ?? 0}%)`;
    }
  }

  async function loadMyqBoard(pair = dState.myqPair, room = dState.myqRoom) {
    dState.myqPair = pair;
    dState.myqRoom = room;
    const data = await A().api(`/api/terminal/v3/myq?pair=${encodeURIComponent(pair)}&room=${encodeURIComponent(room)}`);
    if ($("myq-meta")) {
      $("myq-meta").textContent = `${data.pair} Spot ${data.spot} · Base ${data.base_rate_pct}% vs Quote ${data.quote_rate_pct}% (${data.rate_diff_bps >= 0 ? "+" : ""}${data.rate_diff_bps} bps)`;
    }
    if ($("myq-swaps-body")) {
      $("myq-swaps-body").innerHTML = (data.standard_swaps || [])
        .map(
          (s) => `<tr>
            <td class="mono"><strong>${esc(s.tenor)}</strong></td>
            <td class="num mono pos">${s.bid_pts >= 0 ? "+" : ""}${s.bid_pts}</td>
            <td class="num mono neg">${s.ask_pts >= 0 ? "+" : ""}${s.ask_pts}</td>
            <td class="num mono">${s.outright_bid} / ${s.outright_ask}</td>
            <td class="num mono">${s.implied_carry_pct >= 0 ? "+" : ""}${s.implied_carry_pct}%</td>
            <td class="muted">${esc(s.bid_dealer)} / ${esc(s.ask_dealer)}</td>
          </tr>`
        )
        .join("");
    }
    const lowEl = $("myq-lower-body");
    if (lowEl) {
      if (dState.myqLowerTab === "depth") {
        lowEl.innerHTML = `<table class="data-table mono"><thead><tr><th>Lvl</th><th>Bid Dealer</th><th class="num">Size $M</th><th class="num">Bid Pts</th><th class="num">Ask Pts</th><th class="num">Size $M</th><th>Ask Dealer</th></tr></thead><tbody>${(data.market_depth || [])
          .map(
            (r) => `<tr><td>L${r.level}</td><td>${esc(r.bid_dealer)}</td><td class="num">${r.bid_size_m}M</td><td class="num pos">${r.bid_pts}</td><td class="num neg">${r.ask_pts}</td><td class="num">${r.ask_size_m}M</td><td>${esc(r.ask_dealer)}</td></tr>`
          )
          .join("")}</tbody></table>`;
      } else {
        lowEl.innerHTML = `<table class="data-table mono"><thead><tr><th>UTC</th><th>Pair</th><th>Tenor</th><th>Room</th><th class="num">Bid / Ask Pts</th><th class="num">Size</th><th>Status</th></tr></thead><tbody>${(data.history || [])
          .slice(0, 14)
          .map(
            (h) => `<tr><td>${esc(h.time_utc)}</td><td><strong>${esc(h.pair)}</strong></td><td>${esc(h.tenor)}</td><td>${esc(h.room)}</td><td class="num">${h.bid_pts} / ${h.ask_pts}</td><td class="num">$${h.notional_m}M</td><td><span class="pill ${h.status === "FIRM" ? "green" : ""}">${esc(h.status)}</span></td></tr>`
          )
          .join("")}</tbody></table>`;
      }
    }
  }

  async function loadRegionalWei() {
    const data = await A().api("/api/terminal/v3/regional-wei");
    const box = $("regional-wei-container");
    if (box) {
      box.innerHTML = (data.regions || [])
        .map(
          (reg) => `<div class="wei-reg-block">
            <div class="wei-reg-title">${esc(reg.label)}</div>
            <div class="table-wrap" tabindex="0" role="region" aria-label="${esc(reg.label)} Indices">
              <table class="data-table mono">
                <thead><tr><th>Index</th><th>2Day</th><th class="num">Value</th><th class="num">%Chg</th><th class="num">RMI</th><th class="num">%AVAT</th><th class="num">YTD%</th><th class="num">YTD%Cur</th><th class="num">Vol%</th></tr></thead>
                <tbody>${(reg.rows || [])
                  .map(
                    (r) => `<tr class="clickable-row" data-weisym="${esc(r.symbol)}">
                      <td><strong>${esc(r.symbol)}</strong> <span class="muted">${esc(r.name.slice(0, 18))}</span></td>
                      <td>${svgSparkline(r.sparkline_2d)}</td>
                      <td class="num">${r.price}</td>
                      <td class="num ${r.change_pct >= 0 ? "pos" : "neg"}">${r.change_pct >= 0 ? "+" : ""}${r.change_pct}%</td>
                      <td class="num">${r.rmi}</td>
                      <td class="num ${r.avat_pct >= 0 ? "pos" : "neg"}">${r.avat_pct >= 0 ? "+" : ""}${r.avat_pct}%</td>
                      <td class="num ${r.ytd_pct >= 0 ? "pos" : "neg"}">${r.ytd_pct >= 0 ? "+" : ""}${r.ytd_pct}%</td>
                      <td class="num ${r.ytd_cur_pct >= 0 ? "pos" : "neg"}">${r.ytd_cur_pct >= 0 ? "+" : ""}${r.ytd_cur_pct}%</td>
                      <td class="num">${r.vol_ann_pct}%</td>
                    </tr>`
                  )
                  .join("")}</tbody>
              </table>
            </div>
          </div>`
        )
        .join("");
      box.querySelectorAll("[data-weisym]").forEach((tr) =>
        tr.addEventListener("click", () => {
          const sym = tr.getAttribute("data-weisym");
          if (sym && window.JervisTerminalPro?.openChartSymbol) window.JervisTerminalPro.openChartSymbol(sym);
        })
      );
    }
    const extEl = $("ext-23-5-body");
    if (extEl) {
      extEl.innerHTML = (data.extended_23_5 || [])
        .map(
          (s) => `<tr>
            <td><strong>${esc(s.session)}</strong><div class="muted" style="font-size:10.5px">${esc(s.regime_note)}</div></td>
            <td class="num mono">${s.volume_share_pct}%</td>
            <td class="num mono">${s.avg_spread_bps} bps</td>
            <td class="num mono">${s.vol_share_pct}%</td>
            <td class="num mono pos">${s.price_discovery_pct}%</td>
            <td>${esc(s.dominant_flow)}</td>
          </tr>`
        )
        .join("");
    }
  }

  async function loadFuturetest(eventId = dState.eventId) {
    dState.eventId = eventId;
    const data = await A().api("/api/terminal/v3/futuretest", {
      method: "POST",
      body: JSON.stringify({ event_id: eventId }),
    });
    const ev = data.event;
    if ($("futuretest-summary")) {
      const cls = data.survival_verdict === "SURVIVES_CLEANLY" ? "green" : data.survival_verdict === "RISK_TRIM_REQUIRED" ? "amber" : "red";
      $("futuretest-summary").innerHTML = `
        <div class="desk-kpi-row">
          <div class="desk-kpi"><span class="muted">Precedent</span><strong>${esc(ev.date_precedent)}</strong></div>
          <div class="desk-kpi"><span class="muted">Portfolio Shock (USD)</span><strong class="mono ${data.total_impact_usd >= 0 ? "pos" : "neg"}">${data.total_impact_usd >= 0 ? "+" : ""}$${Number(data.total_impact_usd).toLocaleString()}</strong></div>
          <div class="desk-kpi"><span class="muted">Portfolio Shock (KES)</span><strong class="mono">${data.total_impact_kes >= 0 ? "+" : ""}KES ${Number(data.total_impact_kes).toLocaleString()}</strong></div>
          <div class="desk-kpi"><span class="muted">Equity Drawdown</span><strong class="mono ${data.equity_impact_pct >= 0 ? "pos" : "neg"}">${data.equity_impact_pct >= 0 ? "+" : ""}${data.equity_impact_pct}%</strong></div>
          <div class="desk-kpi"><span class="muted">Survival Gate</span><span class="pill ${cls}">${esc(data.survival_verdict)}</span></div>
        </div>
        <div class="muted" style="margin-top:6px;font-size:11.5px">${esc(ev.narrative)} ${data.is_hypothetical_basket ? "(Account currently flat — stress-tested on reference Jervis 4-asset basket.)" : ""}</div>`;
    }
    if ($("futuretest-body")) {
      $("futuretest-body").innerHTML = (data.impacts || [])
        .map(
          (r) => `<tr>
            <td><strong>${esc(r.symbol)}</strong></td>
            <td><span class="pill">${esc(r.source)}</span></td>
            <td class="mono">${esc(r.side)}</td>
            <td class="num mono">$${Number(r.notional_usd).toLocaleString()}</td>
            <td class="num mono ${r.shock_pct >= 0 ? "pos" : "neg"}">${r.shock_pct >= 0 ? "+" : ""}${r.shock_pct}%</td>
            <td class="num mono ${r.impact_usd >= 0 ? "pos" : "neg"}">${r.impact_usd >= 0 ? "+" : ""}$${Number(r.impact_usd).toLocaleString()}</td>
          </tr>`
        )
        .join("");
    }
  }

  // =========================================================================
  // TAB 2: DESK 01 — HEDGE FUND DEBATE DESK (DEBATE <GO>)
  // =========================================================================

  async function runDebateDesk(symOverride = null) {
    const sym = (symOverride || $("debate-sym")?.value || "XAUUSD").trim().toUpperCase();
    if ($("debate-sym")) $("debate-sym").value = sym;
    const tf = $("debate-tf")?.value || "H1";
    const riskPct = Number($("debate-risk")?.value || 0.5);
    const data = await A().api("/api/terminal/v3/debate", {
      method: "POST",
      body: JSON.stringify({ symbol: sym, timeframe: tf, base_risk_pct: riskPct }),
    });
    dState.lastDebate = data;

    const vCls = data.verdict === "GO" ? "green" : data.verdict === "GO SMALLER" ? "amber" : "red";
    const tp = data.trade_plan;
    const vs = data.vol_sizing;
    if ($("debate-verdict-banner")) {
      $("debate-verdict-banner").innerHTML = `
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
          <span class="verdict-stamp ${vCls}">${esc(data.verdict)}</span>
          <div>
            <div style="font-weight:700;font-size:14px">${esc(data.symbol)} · ${esc(data.side)} <span class="muted">(${esc(data.timeframe)} · Conviction ${data.conviction_score}/100 · Bull ${data.bull_score} vs Bear ${data.bear_score})</span></div>
            <div class="mono" style="font-size:11.5px;margin-top:2px">Entry <strong>${tp.entry}</strong> · Stop <strong class="neg">${tp.stop}</strong> · TP1 (1.5R) <strong class="pos">${tp.tp1_1_5r}</strong> · TP2 (3.0R) <strong class="pos">${tp.tp2_3_0r}</strong> · ATR ${tp.atr}</div>
          </div>
        </div>
        <div class="desk-kpi-row" style="margin-top:10px">
          <div class="desk-kpi"><span class="muted">1Y Median Daily RV</span><strong class="mono">${vs.median_1y_rv_pct}%</strong></div>
          <div class="desk-kpi"><span class="muted">TimesFM Vol Forecast</span><strong class="mono">${vs.forecast_rv_pct}%</strong></div>
          <div class="desk-kpi"><span class="muted">Vol Size Scalar</span><strong class="mono pos">${vs.vol_scalar}x</strong></div>
          <div class="desk-kpi"><span class="muted">Effective Risk %</span><strong class="mono">${vs.effective_risk_pct}% ($${vs.risk_budget_usd})</strong></div>
          <div class="desk-kpi"><span class="muted">Vol-Scaled Notional</span><strong class="mono">$${Number(vs.recommended_notional_usd).toLocaleString()}</strong></div>
        </div>`;
    }

    const ag = data.agents;
    if ($("debate-agents-grid")) {
      $("debate-agents-grid").innerHTML = `
        <div class="agent-card"><div class="agent-role">1 · NEON — QUANT THESIS</div><p>${esc(ag.neon_thesis.summary)}</p></div>
        <div class="agent-card"><div class="agent-role">2 · HYDROGEN — WALK-FORWARD &amp; VOL</div><p>${esc(ag.hydrogen_backtest.summary)}</p></div>
        <div class="agent-card"><div class="agent-role">3 · ARGON — ADVERSARIAL COMMITTEE</div>
          <p><strong class="pos">BULL:</strong> ${esc(ag.argon_committee.bull_case)}</p>
          <p><strong class="neg">BEAR:</strong> ${esc(ag.argon_committee.bear_case)}</p>
          <p><strong class="amber">RISK:</strong> ${esc(ag.argon_committee.risk_officer)}</p>
        </div>
        <div class="agent-card"><div class="agent-role">4 · CARBON — FINAL JUDGE</div><p><strong>${esc(ag.carbon_judge.verdict)}</strong> — ${esc(ag.carbon_judge.rationale)}</p><p class="muted">${esc(tp.invalidation)}</p></div>`;
    }
    if ($("debate-pine-code")) $("debate-pine-code").textContent = data.pine_script_v6;

    // Efficient Frontier Risk-Return Scatter SVG
    const fSvg = $("debate-frontier-svg");
    if (fSvg && data.efficient_frontier?.length) {
      const W = 420, H = 220, pad = { l: 42, r: 16, t: 16, b: 28 };
      const pts = data.efficient_frontier;
      const maxX = Math.max(25, ...pts.map((p) => p.ann_vol_pct)) * 1.12;
      const minY = Math.min(-10, ...pts.map((p) => p.ann_return_pct)) - 5;
      const maxY = Math.max(25, ...pts.map((p) => p.ann_return_pct)) + 8;
      const xAt = (v) => pad.l + (v / maxX) * (W - pad.l - pad.r);
      const yAt = (v) => pad.t + ((maxY - v) / Math.max(1, maxY - minY)) * (H - pad.t - pad.b);
      let s = `<rect x="0" y="0" width="${W}" height="${H}" fill="#06090f" rx="4"/>`;
      s += `<line x1="${pad.l}" y1="${yAt(0).toFixed(1)}" x2="${W - pad.r}" y2="${yAt(0).toFixed(1)}" stroke="#334155" stroke-dasharray="3,3"/>`;
      const best = [...pts].sort((a, b) => b.sharpe - a.sharpe)[0];
      const usedY = [];
      const tipPts = [];
      pts.forEach((p) => {
        const cx = xAt(p.ann_vol_pct), cy = yAt(p.ann_return_pct);
        const isBest = p.symbol === best.symbol;
        let ly = cy + 3;
        for (const uy of usedY) {
          if (Math.abs(ly - uy) < 11) ly += 11;
        }
        ly = Math.max(pad.t + 9, Math.min(H - pad.b - 4, ly));
        usedY.push(ly);
        const rightSide = cx < W - 115;
        s += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${isBest ? 6 : 4.5}" fill="${isBest ? "#ef4444" : "#38bdf8"}" stroke="#fff" stroke-width="1"/>`;
        s += `<text x="${(rightSide ? cx + 7 : cx - 7).toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="${rightSide ? "start" : "end"}" fill="${isBest ? "#fca5a5" : "#e2e8f0"}" font-size="9.5" font-family="var(--font-mono)">${esc(p.symbol)} (SR ${p.sharpe})</text>`;
        tipPts.push({
          x: cx,
          y: cy,
          symbol: p.symbol,
          html: `<div class="tt-head"><span>${esc(p.symbol)}${isBest ? " ★ TOP SHARPE" : ""}</span><span class="mono pos">SR ${p.sharpe}</span></div>
            <div class="tt-row"><span>Annualized Return</span><strong class="${p.ann_return_pct >= 0 ? "pos" : "neg"}">${p.ann_return_pct >= 0 ? "+" : ""}${p.ann_return_pct}%</strong></div>
            <div class="tt-row"><span>Annualized Vol</span><strong>${p.ann_vol_pct}%</strong></div>
            <div class="tt-row"><span class="muted">Click dot</span><strong style="color:var(--amber)">Open Pro Chart →</strong></div>`,
        });
      });
      s += `<text x="${W / 2}" y="${H - 6}" text-anchor="middle" fill="#94a3b8" font-size="9">Annualized Volatility (%)</text>`;
      s += `<text x="12" y="${H / 2}" transform="rotate(-90 12 ${H / 2})" text-anchor="middle" fill="#94a3b8" font-size="9">Return (%)</text>`;
      fSvg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      fSvg.innerHTML = s;
      if (window.JervisChartFX && tipPts.length) {
        window.JervisChartFX.attachPointTooltip(fSvg, tipPts, {
          width: W,
          height: H,
          maxDist: 42,
          onClick: (pt) => {
            if (pt.symbol && window.JervisTerminalPro?.openChartSymbol) {
              window.JervisTerminalPro.openChartSymbol(pt.symbol);
            }
          },
        });
      }
    }
  }

  // =========================================================================
  // TAB 3: DESK 03 SMC (WAVES + LIQUIDITY + HOLOGRAM) & DESK 04 AI AGENT LENS
  // =========================================================================

  async function loadSmcDesk(symOverride = null) {
    const sym = (symOverride || $("smc-sym")?.value || dState.smcSymbol).trim().toUpperCase();
    dState.smcSymbol = sym;
    if ($("smc-sym")) $("smc-sym").value = sym;
    const tf = $("smc-tf")?.value || dState.smcTf;
    dState.smcTf = tf;
    const data = await A().api(`/api/terminal/v3/smc/${encodeURIComponent(sym)}?timeframe=${encodeURIComponent(tf)}&count=120`);
    renderSmcSvg(data);

    const conf = data.confluence;
    if ($("smc-confluence-hud")) {
      $("smc-confluence-hud").innerHTML = `
        <span class="pill ${conf.score === 3 ? "green" : conf.score === 2 ? "amber" : ""}">${esc(conf.status)}</span>
        <span class="mono">Waves(2.3×ATR): <strong class="${conf.wave_bias === "BULL" ? "pos" : "neg"}">${esc(conf.wave_bias)}</strong> · Targets: ${(data.waves.targets_2atr || []).join(" / ")}</span>
        <span class="mono">Hologram POC: <strong>${data.hologram.latest_poc}</strong> (${esc(conf.hologram_bias)})</span>
        <span class="mono">Liquidity Pools: <strong>${data.liquidity_map.untouched_pools.length} untouched</strong> / ${data.liquidity_map.swept_pools.length} swept</span>`;
    }
    if ($("smc-signal-log")) {
      $("smc-signal-log").innerHTML = (data.signal_log || [])
        .map(
          (s) => `<tr>
            <td><span class="pill ${s.side === "BULL" ? "green" : "red"}">${esc(s.type)}</span></td>
            <td class="mono">${esc(s.side)}</td>
            <td class="num mono">${s.price}</td>
            <td>${esc(s.detail)}</td>
          </tr>`
        )
        .join("") || `<tr><td colspan="4" class="muted">No closed-candle SMC events in window.</td></tr>`;
    }
  }

  function renderSmcSvg(data) {
    const svg = $("smc-chart-svg");
    if (!svg || !data?.bars?.length) return;
    const fullBars = data.bars;
    const totalLen = fullBars.length;
    const FX = window.JervisChartFX;
    const dataKey = `smc:${data.symbol || dState.smcSymbol}:${data.timeframe || dState.smcTf}:${totalLen}`;
    const vp = FX && totalLen >= 16 ? FX.getViewport(svg, dataKey, totalLen) : { start: 0, end: totalLen };
    const bars = fullBars.slice(vp.start, vp.end);
    const n = bars.length;
    const W = 940, H = 370, pad = { l: 12, r: 66, t: 14, b: 22 };
    const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
    const visBand = (data.waves?.band || []).slice(vp.start, vp.end);
    const visDirs = (data.waves?.directions || []).slice(vp.start, vp.end);
    const allP = bars.flatMap((b) => [Number(b.high), Number(b.low)]).concat(visBand);
    const minP = Math.min(...allP) * 0.999, maxP = Math.max(...allP) * 1.001;
    const xAt = (i) => pad.l + ((i + 0.5) / n) * iw;
    const yAt = (v) => pad.t + ((maxP - v) / Math.max(1e-9, maxP - minP)) * ih;
    const digs = Number(data.digits || 2);

    let g = `<rect x="0" y="0" width="${W}" height="${H}" fill="#070a10" rx="4"/>`;
    // 1) Hologram overlapping volume profiles
    (data.hologram?.blocks || []).forEach((blk, bi) => {
      if (blk.end_index < vp.start || blk.start_index >= vp.end) return;
      const x1 = xAt(Math.max(0, blk.start_index - vp.start));
      const x2 = xAt(Math.min(n - 1, blk.end_index - vp.start));
      const bw = Math.max(10, x2 - x1);
      const col = bi % 2 === 0 ? "rgba(217,70,239,0.18)" : "rgba(56,189,248,0.18)";
      (blk.profile || []).forEach((row) => {
        if (row.price < minP || row.price > maxP) return;
        const py = yAt(row.price);
        const rw = bw * Math.max(0.1, Number(row.norm_vol));
        g += `<rect x="${x1.toFixed(1)}" y="${(py - 2.5).toFixed(1)}" width="${rw.toFixed(1)}" height="5" fill="${col}"/>`;
      });
      if (blk.poc >= minP && blk.poc <= maxP) {
        const pocY = yAt(blk.poc);
        g += `<line x1="${x1.toFixed(1)}" y1="${pocY.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${pocY.toFixed(1)}" stroke="#e879f9" stroke-width="1" stroke-dasharray="2,2" opacity="0.7"/>`;
      }
    });

    // 2) Unmitigated FVG Zones
    (data.fvgs || []).slice(-6).forEach((f) => {
      if (f.index >= vp.end) return;
      const fx = xAt(Math.max(0, f.index - vp.start));
      const fy1 = yAt(Math.max(minP, Math.min(maxP, f.top))), fy2 = yAt(Math.max(minP, Math.min(maxP, f.bottom)));
      const fill = f.side === "BULL_FVG" ? "rgba(34,197,94,0.12)" : "rgba(239,68,68,0.12)";
      g += `<rect x="${fx.toFixed(1)}" y="${Math.min(fy1, fy2).toFixed(1)}" width="${(W - pad.r - fx).toFixed(1)}" height="${Math.max(3, Math.abs(fy2 - fy1)).toFixed(1)}" fill="${fill}"/>`;
    });

    // 3) Untouched Liquidity Pools
    (data.liquidity_map?.untouched_pools || []).forEach((p) => {
      if (p.index >= vp.end || p.price < minP || p.price > maxP) return;
      const px = xAt(Math.max(0, p.index - vp.start)), py = yAt(p.price);
      const col = p.type === "BSL" ? "#f59e0b" : "#2dd4bf";
      const op = Math.min(0.95, 0.35 + Number(p.intensity || 1) * 0.25);
      g += `<line x1="${px.toFixed(1)}" y1="${py.toFixed(1)}" x2="${W - pad.r}" y2="${py.toFixed(1)}" stroke="${col}" stroke-width="${p.intensity > 1.5 ? 1.8 : 1.0}" stroke-dasharray="4,3" opacity="${op.toFixed(2)}"/>`;
    });

    // 4) Closed Candles
    const cw = Math.max(2, Math.min(10, (iw / n) * 0.62));
    bars.forEach((b, i) => {
      const cx = xAt(i), o = Number(b.open), c = Number(b.close);
      const col = c >= o ? "#00d26a" : "#ff4d4f";
      const top = yAt(Math.max(o, c)), bot = yAt(Math.min(o, c));
      g += `<line x1="${cx.toFixed(1)}" y1="${yAt(b.high).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${yAt(b.low).toFixed(1)}" stroke="${col}" stroke-width="1"/>`;
      g += `<rect x="${(cx - cw / 2).toFixed(1)}" y="${top.toFixed(1)}" width="${cw.toFixed(1)}" height="${Math.max(1.2, bot - top).toFixed(1)}" fill="${col}"/>`;
    });

    // 5) Waves 2.3x ATR Trailing Band
    for (let i = 1; i < visBand.length; i++) {
      const col = visDirs[i] === 1 ? "#22c55e" : "#ef4444";
      g += `<line x1="${xAt(i - 1).toFixed(1)}" y1="${yAt(visBand[i - 1]).toFixed(1)}" x2="${xAt(i).toFixed(1)}" y2="${yAt(visBand[i]).toFixed(1)}" stroke="${col}" stroke-width="2"/>`;
    }

    // 6) Sweep Reclaim Markers
    (data.liquidity_map?.reclaim_signals || []).forEach((r) => {
      const li = r.index - vp.start;
      if (li < 0 || li >= n) return;
      const rx = xAt(li), ry = yAt(r.close);
      const isLong = r.side === "LONG_RECLAIM";
      g += `<circle cx="${rx.toFixed(1)}" cy="${ry.toFixed(1)}" r="4.5" fill="${isLong ? "#4ade80" : "#fb7185"}" stroke="#070a10" stroke-width="1.2"/>`;
    });

    // Right price labels & subtle horizontal gridlines
    for (let k = 0; k <= 5; k++) {
      const v = minP + ((maxP - minP) * k) / 5;
      const y = yAt(v);
      g += `<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${W - pad.r}" y2="${y.toFixed(1)}" stroke="#141b25" stroke-dasharray="2,2"/>`;
      g += `<text x="${W - pad.r + 5}" y="${(y + 3).toFixed(1)}" fill="#94a3b8" font-size="9" font-family="var(--font-mono)">${v.toFixed(digs)}</text>`;
    }

    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.innerHTML = g;

    if (FX) {
      FX.attachInteractiveViewport(svg, {
        dataKey,
        totalLen,
        sliceStart: vp.start,
        sliceLen: n,
        width: W,
        height: H,
        pad,
        minVal: minP,
        maxVal: maxP,
        formatY: (v) => Number(v).toFixed(digs),
        barCentered: true,
        getXLabel: (localIdx) => {
          const b = bars[localIdx];
          return b && Number(b.ts) > 1e8 ? FX.fmtTs(b.ts) : `Bar #${vp.start + localIdx + 1}`;
        },
        getTooltipHtml: (localIdx) => {
          const b = bars[localIdx];
          if (!b) return "";
          const dt = Number(b.ts) > 1e8 ? FX.fmtTs(b.ts) : `Bar #${vp.start + localIdx + 1}`;
          const o = Number(b.open), c = Number(b.close), hi = Number(b.high), lo = Number(b.low);
          const chg = o > 0 ? ((c - o) / o) * 100 : 0;
          const wb = visBand[localIdx];
          const wDir = visDirs[localIdx] === 1 ? "BULL" : "BEAR";
          return `<div class="tt-head"><span>${esc(data.symbol || dState.smcSymbol)} SMC</span><span class="mono muted">${esc(dt)}</span></div>
            <div class="tt-row"><span>Open → Close</span><strong class="${chg >= 0 ? "pos" : "neg"}">${o.toFixed(digs)} → ${c.toFixed(digs)} (${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%)</strong></div>
            <div class="tt-row"><span>High / Low</span><strong>${hi.toFixed(digs)} / ${lo.toFixed(digs)}</strong></div>
            ${wb != null ? `<div class="tt-row"><span>Waves 2.3×ATR</span><strong class="${wDir === "BULL" ? "pos" : "neg"}">${Number(wb).toFixed(digs)} (${wDir})</strong></div>` : ""}
            <div class="tt-row"><span>Hologram POC</span><strong>${data.hologram?.latest_poc ?? "—"}</strong></div>`;
        },
        onViewportChange: () => renderSmcSvg(data),
      });
    }
  }

  async function loadAiLensDesk(symOverride = null) {
    const sym = (symOverride || $("lens-sym")?.value || dState.lensSymbol).trim().toUpperCase();
    dState.lensSymbol = sym;
    if ($("lens-sym")) $("lens-sym").value = sym;
    const tf = $("lens-tf")?.value || dState.lensTf;
    dState.lensTf = tf;

    const [pkt, scan, decs] = await Promise.all([
      A().api(`/api/terminal/v3/lens/${encodeURIComponent(sym)}?timeframe=${encodeURIComponent(tf)}`),
      A().api(`/api/terminal/v3/lens-scan?timeframe=${encodeURIComponent(tf)}`),
      A().api("/api/terminal/v3/lens/decisions?limit=20"),
    ]);

    const decCls = pkt.decision === "LONG" ? "green" : pkt.decision === "SHORT" ? "red" : "amber";
    if ($("lens-packet-summary")) {
      $("lens-packet-summary").innerHTML = `
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
          <span class="verdict-stamp ${decCls}">${esc(pkt.decision)}</span>
          <div>
            <div style="font-weight:700">${esc(pkt.symbol)} (${esc(pkt.timeframe)}) · Regime <span class="pill">${esc(pkt.regime)}</span> · HTF Bias <strong>${esc(pkt.trend.htf_bias)}</strong></div>
            <div class="muted" style="font-size:11.5px;margin-top:2px">${esc(pkt.missing_condition)}</div>
          </div>
        </div>
        <div class="desk-kpi-row" style="margin-top:8px">
          <div class="desk-kpi"><span class="muted">Long Score</span><strong class="mono pos">${pkt.long_score}/100</strong></div>
          <div class="desk-kpi"><span class="muted">Short Score</span><strong class="mono neg">${pkt.short_score}/100</strong></div>
          <div class="desk-kpi"><span class="muted">RSI / ADX</span><strong class="mono">${pkt.momentum.rsi14} / ${pkt.momentum.adx14}</strong></div>
          <div class="desk-kpi"><span class="muted">VWAP / PDH / PDL</span><strong class="mono">${pkt.levels.vwap} / ${pkt.levels.pdh} / ${pkt.levels.pdl}</strong></div>
          <div class="desk-kpi"><span class="muted">Entry / SL / TP1 / TP2</span><strong class="mono">${pkt.risk_map.entry} / ${pkt.risk_map.stop} / ${pkt.risk_map.tp1_1_5r} / ${pkt.risk_map.tp2_3_0r}</strong></div>
        </div>`;
    }
    if ($("lens-candles-body")) {
      $("lens-candles-body").innerHTML = (pkt.last_5_candles || [])
        .map(
          (c, idx) => `<tr>
            <td class="mono">C-${5 - idx}</td>
            <td class="mono ${c.dir === "BULL" ? "pos" : "neg"}">${esc(c.dir)}</td>
            <td class="num mono">${c.body_pct}%</td>
            <td class="num mono">${c.upper_wick_pct}% / ${c.lower_wick_pct}%</td>
            <td class="num mono">${c.range_vs_atr}×</td>
            <td class="num mono">${c.close_in_range_pct}%</td>
            <td><span class="pill">${esc(c.pattern)}</span></td>
          </tr>`
        )
        .join("");
    }
    if ($("lens-scan-body")) {
      $("lens-scan-body").innerHTML = (scan.rows || [])
        .map(
          (r) => `<tr class="clickable-row" data-lensrow="${esc(r.symbol)}">
            <td><strong>${esc(r.symbol)}</strong></td>
            <td><span class="pill ${r.decision === "LONG" ? "green" : r.decision === "SHORT" ? "red" : "amber"}">${esc(r.decision)}</span></td>
            <td class="num mono"><strong>${r.score}</strong></td>
            <td class="mono">${esc(r.regime)}</td>
            <td class="mono">${esc(r.htf_bias)}</td>
            <td class="num mono">${r.entry} / ${r.stop}</td>
          </tr>`
        )
        .join("");
      $("lens-scan-body").querySelectorAll("[data-lensrow]").forEach((tr) =>
        tr.addEventListener("click", () => loadAiLensDesk(tr.getAttribute("data-lensrow")))
      );
    }
    renderLensLedger(decs.decisions || []);
  }

  function renderLensLedger(rows) {
    const el = $("lens-ledger-body");
    if (!el) return;
    el.innerHTML = rows.length
      ? rows
          .map(
            (r) => `<tr>
              <td class="mono muted">${esc(String(r.created_at).slice(0, 16).replace("T", " "))}</td>
              <td><strong>${esc(r.symbol)}</strong></td>
              <td><span class="pill ${r.decision === "LONG" ? "green" : r.decision === "SHORT" ? "red" : "amber"}">${esc(r.decision)}</span></td>
              <td class="num mono">${r.score}</td>
              <td class="num mono">${r.entry} / ${r.stop} / ${r.tp1}</td>
              <td class="muted">${esc(String(r.reason).slice(0, 48))}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="muted">No paper decisions logged yet — click "Log to Paper Ledger".</td></tr>`;
  }

  // =========================================================================
  // TAB 4: DESK 06 — 1,000-PATH FAN + REPLAY & 10,000-PATH LIE DETECTOR + SWEEP
  // =========================================================================

  async function runFanReplay(symOverride = null) {
    const sym = (symOverride || $("fan-sym")?.value || "BTCUSDT").trim().toUpperCase();
    if ($("fan-sym")) $("fan-sym").value = sym;
    const payload = {
      symbol: sym,
      timeframe: $("fan-tf")?.value || "H1",
      horizon: Number($("fan-horizon")?.value || 48),
      n_paths: 1000,
      side: $("fan-side")?.value || "LONG",
      entry: $("fan-entry")?.value ? Number($("fan-entry").value) : null,
      stop: $("fan-stop")?.value ? Number($("fan-stop").value) : null,
      target: $("fan-target")?.value ? Number($("fan-target").value) : null,
    };
    const data = await A().api("/api/terminal/v3/fan-replay", { method: "POST", body: JSON.stringify(payload) });
    renderFanSvg(data);

    const rp = data.replay;
    const vCls = rp.verdict === "PASS" ? "green" : rp.verdict === "CAUTION" ? "amber" : "red";
    if ($("fan-replay-summary")) {
      $("fan-replay-summary").innerHTML = `
        <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:8px">
          <span class="verdict-stamp ${vCls}">REPLAY: ${esc(rp.verdict)}</span>
          <div class="mono"><strong>${esc(data.symbol)}</strong> Spot ${data.spot} · <strong>${data.pct_ending_higher}%</strong> of 1,000 paths end higher · Median ${data.terminal_summary.median} (${data.terminal_summary.median_chg_pct >= 0 ? "+" : ""}${data.terminal_summary.median_chg_pct}%) · P10 ${data.terminal_summary.p10} / P90 ${data.terminal_summary.p90}</div>
        </div>
        <div class="table-wrap" tabindex="0" role="region" aria-label="Pre-Trade Replay Comparison">
          <table class="data-table mono">
            <thead><tr><th>Replay Engine (${esc(rp.side)} · R:R ${rp.reward_risk_ratio}:1)</th><th class="num">Target First %</th><th class="num">Stop First %</th><th class="num">Still Open %</th><th class="num">Expected R</th></tr></thead>
            <tbody>
              <tr><td><strong>1,000 Simulated Futures</strong> (entry ${rp.entry}, SL ${rp.stop}, TP ${rp.target})</td><td class="num pos">${rp.simulated_1000.target_first_pct}%</td><td class="num neg">${rp.simulated_1000.stop_first_pct}%</td><td class="num">${rp.simulated_1000.still_open_pct}%</td><td class="num ${rp.simulated_1000.expected_r >= 0 ? "pos" : "neg"}"><strong>${rp.simulated_1000.expected_r >= 0 ? "+" : ""}${rp.simulated_1000.expected_r}R</strong></td></tr>
              <tr><td><strong>Real Historical Bars</strong> (${rp.historical_real_bars.samples} windows)</td><td class="num pos">${rp.historical_real_bars.target_first_pct}%</td><td class="num neg">${rp.historical_real_bars.stop_first_pct}%</td><td class="num">${rp.historical_real_bars.still_open_pct}%</td><td class="num ${rp.historical_real_bars.expected_r >= 0 ? "pos" : "neg"}"><strong>${rp.historical_real_bars.expected_r >= 0 ? "+" : ""}${rp.historical_real_bars.expected_r}R</strong></td></tr>
            </tbody>
          </table>
        </div>`;
    }
  }

  function renderFanSvg(data) {
    const svg = $("fan-chart-svg");
    if (!svg) return;
    const hist = data.history_tail || [];
    const q = data.quantiles || {};
    const hLen = hist.length, fLen = (q.p50 || []).length;
    const tot = hLen + fLen;
    if (tot < 2) return;
    const FX = window.JervisChartFX;
    const dataKey = `fan:${data.symbol}:${tot}:${data.spot}`;
    const vp = FX && tot >= 16 ? FX.getViewport(svg, dataKey, tot) : { start: 0, end: tot };
    const sliceLen = vp.end - vp.start;
    const W = 940, H = 310, pad = { l: 14, r: 68, t: 16, b: 22 };
    const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;

    const visVals = [data.replay.stop, data.replay.target];
    for (let gi = vp.start; gi < vp.end; gi++) {
      if (gi < hLen) visVals.push(Number(hist[gi]));
      else {
        const fi = gi - hLen;
        if (q.p10?.[fi] != null) visVals.push(Number(q.p10[fi]));
        if (q.p90?.[fi] != null) visVals.push(Number(q.p90[fi]));
      }
    }
    const minV = Math.min(...visVals) * 0.998, maxV = Math.max(...visVals) * 1.002;
    const xAtG = (globalIdx) => pad.l + ((globalIdx - vp.start) / Math.max(1, sliceLen - 1)) * iw;
    const yAt = (v) => pad.t + ((maxV - v) / Math.max(1e-9, maxV - minV)) * ih;
    const digs = data.spot >= 100 ? 2 : 4;

    let g = `<rect x="0" y="0" width="${W}" height="${H}" fill="#060910" rx="4"/>`;
    for (let k = 0; k <= 4; k++) {
      const v = minV + ((maxV - minV) * k) / 4;
      const y = yAt(v);
      g += `<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${W - pad.r}" y2="${y.toFixed(1)}" stroke="#141b25" stroke-dasharray="2,2"/>`;
    }

    // P10-P90 & P25-P75 forecast clouds (clipped to visible range)
    const fStart = Math.max(hLen - 1, vp.start);
    const fEnd = Math.min(tot - 1, vp.end - 1);
    const polyBand = (upper, lower, fill) => {
      const idxs = [];
      for (let gi = fStart; gi <= fEnd; gi++) {
        if (gi >= hLen - 1) idxs.push(gi);
      }
      if (idxs.length < 2) return "";
      const valAt = (arr, gi) => (gi < hLen ? data.spot : arr[Math.min(arr.length - 1, gi - hLen)]);
      const topPts = idxs.map((gi) => `${xAtG(gi).toFixed(1)},${yAt(valAt(upper, gi)).toFixed(1)}`).join(" ");
      const botPts = [...idxs].reverse().map((gi) => `${xAtG(gi).toFixed(1)},${yAt(valAt(lower, gi)).toFixed(1)}`).join(" ");
      return `<polygon points="${topPts} ${botPts}" fill="${fill}"/>`;
    };
    g += polyBand(q.p90 || [], q.p10 || [], "rgba(56,189,248,0.12)");
    g += polyBand(q.p75 || [], q.p25 || [], "rgba(56,189,248,0.22)");

    // Sample paths
    (data.sample_paths || []).forEach((path) => {
      const pts = [];
      for (let gi = fStart; gi <= fEnd; gi++) {
        const v = gi < hLen ? data.spot : path[gi - hLen];
        if (v != null) pts.push(`${xAtG(gi).toFixed(1)},${yAt(v).toFixed(1)}`);
      }
      if (pts.length >= 2) g += `<polyline fill="none" stroke="rgba(168,85,247,0.24)" stroke-width="0.9" points="${pts.join(" ")}"/>`;
    });

    // History tail + Median P50
    const hPts = [];
    for (let gi = vp.start; gi < Math.min(hLen, vp.end); gi++) {
      hPts.push(`${xAtG(gi).toFixed(1)},${yAt(hist[gi]).toFixed(1)}`);
    }
    if (hPts.length >= 2) g += `<polyline fill="none" stroke="#f8fafc" stroke-width="2" points="${hPts.join(" ")}"/>`;

    const mPts = [];
    for (let gi = fStart; gi <= fEnd; gi++) {
      const v = gi < hLen ? data.spot : q.p50?.[gi - hLen];
      if (v != null) mPts.push(`${xAtG(gi).toFixed(1)},${yAt(v).toFixed(1)}`);
    }
    if (mPts.length >= 2) g += `<polyline fill="none" stroke="#38bdf8" stroke-width="2.4" points="${mPts.join(" ")}"/>`;

    // NOW divider
    const nowX = xAtG(hLen - 1);
    if (hLen - 1 >= vp.start && hLen - 1 < vp.end) {
      g += `<line x1="${nowX.toFixed(1)}" y1="${pad.t}" x2="${nowX.toFixed(1)}" y2="${H - pad.b}" stroke="#f59e0b" stroke-dasharray="4,3"/>`;
    }
    // Target & Stop horizontal replay lines
    const lineStartX = Math.max(pad.l, Math.min(W - pad.r, nowX));
    const yTp = yAt(data.replay.target), ySl = yAt(data.replay.stop);
    g += `<line x1="${lineStartX.toFixed(1)}" y1="${yTp.toFixed(1)}" x2="${W - pad.r}" y2="${yTp.toFixed(1)}" stroke="#00d26a" stroke-width="1.4" stroke-dasharray="5,3"/>`;
    g += `<line x1="${lineStartX.toFixed(1)}" y1="${ySl.toFixed(1)}" x2="${W - pad.r}" y2="${ySl.toFixed(1)}" stroke="#ff4d4f" stroke-width="1.4" stroke-dasharray="5,3"/>`;
    g += `<text x="${W - pad.r + 4}" y="${(yTp + 3).toFixed(1)}" fill="#00d26a" font-size="9" font-family="var(--font-mono)">TP ${data.replay.target}</text>`;
    g += `<text x="${W - pad.r + 4}" y="${(ySl + 3).toFixed(1)}" fill="#ff4d4f" font-size="9" font-family="var(--font-mono)">SL ${data.replay.stop}</text>`;
    g += `<text x="${W - pad.r + 4}" y="${(yAt(data.terminal_summary.median) + 3).toFixed(1)}" fill="#38bdf8" font-size="9" font-family="var(--font-mono)">P50 ${data.terminal_summary.median}</text>`;

    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.innerHTML = g;

    if (FX) {
      FX.attachInteractiveViewport(svg, {
        dataKey,
        totalLen: tot,
        sliceStart: vp.start,
        sliceLen,
        width: W,
        height: H,
        pad,
        minVal: minV,
        maxVal: maxV,
        formatY: (v) => Number(v).toFixed(digs),
        getXLabel: (localIdx) => {
          const gi = vp.start + localIdx;
          if (gi < hLen - 1) return `Hist -${hLen - 1 - gi}`;
          if (gi === hLen - 1) return "NOW";
          return `+${gi - hLen + 1} bars`;
        },
        getTooltipHtml: (localIdx) => {
          const gi = vp.start + localIdx;
          if (gi < hLen) {
            return `<div class="tt-head"><span>${esc(data.symbol)} History</span><span class="mono muted">${gi === hLen - 1 ? "NOW (Spot)" : `T - ${hLen - 1 - gi}`}</span></div>
              <div class="tt-row"><span>Price</span><strong>${Number(hist[gi]).toFixed(digs)}</strong></div>
              <div class="tt-row"><span>TP / SL</span><strong>${data.replay.target} / ${data.replay.stop}</strong></div>`;
          }
          const fi = gi - hLen;
          return `<div class="tt-head"><span>${esc(data.symbol)} Forecast</span><span class="mono muted">+${fi + 1} bars</span></div>
            <div class="tt-row"><span>P90 / P75</span><strong class="pos">${Number(q.p90?.[fi] ?? 0).toFixed(digs)} / ${Number(q.p75?.[fi] ?? 0).toFixed(digs)}</strong></div>
            <div class="tt-row"><span>Median P50</span><strong style="color:#38bdf8">${Number(q.p50?.[fi] ?? 0).toFixed(digs)}</strong></div>
            <div class="tt-row"><span>P25 / P10</span><strong class="neg">${Number(q.p25?.[fi] ?? 0).toFixed(digs)} / ${Number(q.p10?.[fi] ?? 0).toFixed(digs)}</strong></div>`;
        },
        onViewportChange: () => renderFanSvg(data),
      });
    }
  }

  async function runLieDetector() {
    const payload = {
      symbol: ($("sweep-sym")?.value || "BTCUSDT").trim().toUpperCase(),
      ma_window: Number($("sweep-ma")?.value || 200),
      fee_pct: Number($("sweep-fee")?.value || 0.05),
      n_paths: 10000,
      block_days: Number($("sweep-block")?.value || 5),
    };
    const data = await A().api("/api/terminal/v3/lie-detector", { method: "POST", body: JSON.stringify(payload) });
    const cmp = data.risk_desk_comparison;
    const rule = cmp.rule, bh = cmp.buy_and_hold;
    if ($("sweep-rule-banner")) {
      $("sweep-rule-banner").innerHTML = `<div class="mono" style="font-size:11.5px"><strong>PLAIN-ENGLISH RULE:</strong> ${esc(data.plain_english_rule)}</div>`;
    }
    if ($("sweep-risk-body")) {
      $("sweep-risk-body").innerHTML = `
        <tr><td>CAGR %</td><td class="num pos"><strong>${rule.cagr_pct}%</strong></td><td class="num">${bh.cagr_pct}%</td></tr>
        <tr><td>Sharpe Ratio</td><td class="num pos"><strong>${rule.sharpe}</strong></td><td class="num">${bh.sharpe}</td></tr>
        <tr><td>Worst Max Drawdown</td><td class="num ${rule.max_dd_pct > bh.max_dd_pct ? "pos" : "neg"}"><strong>${rule.max_dd_pct}%</strong></td><td class="num neg">${bh.max_dd_pct}%</td></tr>
        <tr><td>Days in Market</td><td class="num">${rule.time_in_market_pct}% (${rule.switches} switches)</td><td class="num">100.0%</td></tr>
        <tr><td><strong>MC 10k · P(DD &gt; 50%)</strong></td><td class="num pos"><strong>${rule.p_dd_over_50_pct}%</strong></td><td class="num neg">${bh.p_dd_over_50_pct}%</td></tr>
        <tr><td><strong>MC 10k · P(Losing Year)</strong></td><td class="num">${rule.p_losing_year_pct}%</td><td class="num">${bh.p_losing_year_pct}%</td></tr>
        <tr><td>MC 10k · 1Y P5 / Median / P95</td><td class="num">${rule.p5_ret_pct}% / <strong>${rule.median_ret_pct}%</strong> / ${rule.p95_ret_pct}%</td><td class="num">${bh.p5_ret_pct}% / ${bh.median_ret_pct}% / ${bh.p95_ret_pct}%</td></tr>`;
    }

    // Fragility Sweep Grid (MA Windows x 8 Start Years)
    const sw = data.fragility_sweep;
    if ($("sweep-fragility-meta")) {
      const cls = sw.fragility_verdict === "ROBUST_PLATEAU" ? "green" : sw.fragility_verdict === "MODERATE_SENSITIVITY" ? "amber" : "red";
      $("sweep-fragility-meta").innerHTML = `<span class="pill ${cls}">${esc(sw.fragility_verdict)} (${sw.robustness_pct}% robust cells)</span>`;
    }
    if ($("sweep-grid-table")) {
      const head = `<thead><tr><th>MA</th>${(sw.start_years || []).map((y) => `<th class="num">${y}</th>`).join("")}</tr></thead>`;
      const body = `<tbody>${(sw.rows || [])
        .map(
          (row) => `<tr><td><strong>${row.ma_window}d</strong></td>${row.cells
            .map((c) => {
              const bg = c.max_dd_pct > -20 ? "rgba(0,210,106,0.28)" : c.max_dd_pct > -35 ? "rgba(245,158,11,0.24)" : "rgba(239,68,68,0.34)";
              return `<td class="num mono" style="background:${bg}" title="MA ${row.ma_window}d from ${c.start_year}: MaxDD ${c.max_dd_pct}%, Sharpe ${c.sharpe}, CAGR ${c.cagr_pct}%">${c.max_dd_pct.toFixed(0)}%</td>`;
            })
            .join("")}</tr>`
        )
        .join("")}</tbody>`;
      $("sweep-grid-table").innerHTML = head + body;
    }
  }

  // =========================================================================
  // TAB 5: DESK 07 — INSTITUTIONAL ORDER FLOW (FLOW <GO>)
  // =========================================================================

  async function loadOrderFlowDesk(force = false, symOverride = null) {
    const sym = (symOverride || $("flow-sym")?.value || dState.flowSymbol).trim().toUpperCase();
    dState.flowSymbol = sym;
    if ($("flow-sym")) $("flow-sym").value = sym;
    const data = await A().api(`/api/terminal/v3/order-flow/${encodeURIComponent(sym)}?force=${force}`);
    if ($("flow-meta")) {
      $("flow-meta").innerHTML = `<strong>${esc(data.symbol)}</strong> Spot ${data.spot} · Step ${data.row_step} · Imbalance <strong class="${data.book_imbalance_pct >= 0 ? "pos" : "neg"}">${data.book_imbalance_pct >= 0 ? "+" : ""}${data.book_imbalance_pct}%</strong> · Source <span class="pill">${esc(data.source)}</span>`;
    }

    // Order-Book Heatmap / DOM Ladder (Asks Purple, Bids Teal, Major Walls Solid)
    const domEl = $("flow-dom-heatmap");
    if (domEl) {
      const asksRows = [...(data.dom_asks || [])].reverse().map((a) => {
        const wPct = Math.max(6, Math.round(a.intensity * 100));
        const bg = a.is_wall ? "rgba(192,132,252,0.85)" : `rgba(168,85,247,${(0.18 + a.intensity * 0.45).toFixed(2)})`;
        return `<div class="dom-row">
          <span class="mono" style="color:#d8b4fe">${a.price}</span>
          <div class="dom-bar-wrap"><div class="dom-bar" style="width:${wPct}%;background:${bg}"></div></div>
          <span class="mono num">$${Math.round(a.size_usd).toLocaleString()} ${a.is_wall ? '<b class="wall-tag">WALL</b>' : ""}</span>
        </div>`;
      });
      const bidsRows = (data.dom_bids || []).map((b) => {
        const wPct = Math.max(6, Math.round(b.intensity * 100));
        const bg = b.is_wall ? "rgba(45,212,191,0.88)" : `rgba(20,184,166,${(0.18 + b.intensity * 0.45).toFixed(2)})`;
        return `<div class="dom-row">
          <span class="mono" style="color:#5eead4">${b.price}</span>
          <div class="dom-bar-wrap"><div class="dom-bar" style="width:${wPct}%;background:${bg}"></div></div>
          <span class="mono num">$${Math.round(b.size_usd).toLocaleString()} ${b.is_wall ? '<b class="wall-tag bid">WALL</b>' : ""}</span>
        </div>`;
      });
      domEl.innerHTML = `${asksRows.join("")}<div class="dom-mid mono">SPOT ${data.spot} · BID $${Math.round(data.bid_liquidity_usd).toLocaleString()} vs ASK $${Math.round(data.ask_liquidity_usd).toLocaleString()}</div>${bidsRows.join("")}`;
    }

    // Delta / OI / Volume Closed-Candle 3/3 Confluence SVG (TradingView interactive)
    const fSvg = $("flow-delta-svg");
    const drawFlowDeltaSvg = () => {
      if (!fSvg || !data.flow_series?.length) return;
      const fullSer = data.flow_series;
      const FX = window.JervisChartFX;
      const dataKey = `flow:${data.symbol}:${fullSer.length}`;
      const vp = FX && fullSer.length >= 16 ? FX.getViewport(fSvg, dataKey, fullSer.length) : { start: 0, end: fullSer.length };
      const ser = fullSer.slice(vp.start, vp.end);
      const W = 540, H = 200, pad = { l: 12, r: 54, t: 16, b: 22 };
      const maxX = Math.max(4.5, ...ser.map((r) => Math.max(Math.abs(r.delta_x), r.vol_x, r.oi_x)));
      const midY = pad.t + (H - pad.t - pad.b) / 2;
      const scale = (H - pad.t - pad.b) / (2 * maxX);
      const bw = Math.max(3, (W - pad.l - pad.r) / ser.length - 2);
      let s = `<rect x="0" y="0" width="${W}" height="${H}" fill="#060910" rx="4"/>`;
      const yPos325 = midY - 3.25 * scale, yNeg325 = midY + 3.25 * scale;
      s += `<line x1="${pad.l}" y1="${midY.toFixed(1)}" x2="${W - pad.r}" y2="${midY.toFixed(1)}" stroke="#334155"/>`;
      s += `<line x1="${pad.l}" y1="${yPos325.toFixed(1)}" x2="${W - pad.r}" y2="${yPos325.toFixed(1)}" stroke="#f59e0b" stroke-dasharray="3,3"/>`;
      s += `<line x1="${pad.l}" y1="${yNeg325.toFixed(1)}" x2="${W - pad.r}" y2="${yNeg325.toFixed(1)}" stroke="#f59e0b" stroke-dasharray="3,3"/>`;
      s += `<text x="${W - pad.r + 4}" y="${(yPos325 + 3).toFixed(1)}" fill="#f59e0b" font-size="8.5" font-family="var(--font-mono)">+3.25×</text>`;
      s += `<text x="${W - pad.r + 4}" y="${(yNeg325 + 3).toFixed(1)}" fill="#f59e0b" font-size="8.5" font-family="var(--font-mono)">-3.25×</text>`;
      ser.forEach((r, i) => {
        const x = pad.l + i * ((W - pad.l - pad.r) / ser.length);
        const hBar = Math.abs(r.delta_x) * scale;
        const y = r.delta_x >= 0 ? midY - hBar : midY;
        const col = r.badge === "3/3" ? "#facc15" : r.delta_x >= 0 ? "#2dd4bf" : "#c084fc";
        s += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1.5, hBar).toFixed(1)}" fill="${col}"/>`;
        if (r.badge) s += `<text x="${(x + bw / 2).toFixed(1)}" y="${(r.delta_x >= 0 ? y - 3 : y + hBar + 9).toFixed(1)}" text-anchor="middle" fill="#facc15" font-size="8" font-weight="700">${esc(r.badge)}</text>`;
      });
      fSvg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      fSvg.innerHTML = s;
      if (FX) {
        FX.attachInteractiveViewport(fSvg, {
          dataKey,
          totalLen: fullSer.length,
          sliceStart: vp.start,
          sliceLen: ser.length,
          width: W,
          height: H,
          pad,
          minVal: -maxX,
          maxVal: maxX,
          formatY: (v) => `${v >= 0 ? "+" : ""}${Number(v).toFixed(2)}×`,
          barCentered: true,
          getXLabel: (localIdx) => `Bar #${vp.start + localIdx + 1}`,
          getTooltipHtml: (localIdx) => {
            const r = ser[localIdx];
            if (!r) return "";
            return `<div class="tt-head"><span>${esc(data.symbol)} Flow</span><span class="mono muted">${r.badge ? `★ ${esc(r.badge)}` : `Bar #${vp.start + localIdx + 1}`}</span></div>
              <div class="tt-row"><span>Close</span><strong>${r.close}</strong></div>
              <div class="tt-row"><span>Delta Z-Mult</span><strong class="${r.delta_x >= 0 ? "pos" : "neg"}">${r.delta_x >= 0 ? "+" : ""}${r.delta_x}×</strong></div>
              <div class="tt-row"><span>OI / Volume Mult</span><strong>${r.oi_x}× / ${r.vol_x}×</strong></div>`;
          },
          onViewportChange: drawFlowDeltaSvg,
        });
      }
    };
    drawFlowDeltaSvg();

    if ($("flow-naked-levels")) {
      $("flow-naked-levels").innerHTML = (data.naked_levels || []).length
        ? data.naked_levels.map((l) => `<span class="pill amber">${esc(l.type)} (D-${l.day_ago}): <strong>${l.price}</strong></span>`).join(" ")
        : `<span class="muted">All prior daily POC/High/Low levels swept.</span>`;
    }
    if ($("flow-walls-body")) {
      $("flow-walls-body").innerHTML = (data.wall_events || [])
        .map(
          (w) => `<tr>
            <td><span class="pill ${w.status === "PULLED" ? "red" : w.status === "EATEN" ? "green" : "amber"}">${esc(w.status)}</span></td>
            <td class="mono">${esc(w.side)} @ ${w.price}</td>
            <td class="num mono">$${Number(w.peak_usd).toLocaleString()}</td>
            <td class="muted">${esc(w.detail)}</td>
          </tr>`
        )
        .join("");
    }
    if ($("flow-alerts-body")) {
      $("flow-alerts-body").innerHTML = (data.confluence_alerts || []).length
        ? data.confluence_alerts
            .map(
              (a) => `<tr>
                <td><span class="pill ${a.badge === "3/3" ? "green" : "amber"}">${esc(a.badge)}</span></td>
                <td>${esc(a.direction)}</td>
                <td class="num mono">${a.close}</td>
                <td class="num mono">Δ${a.delta_x}× / OI ${a.oi_x}× / V${a.vol_x}×</td>
              </tr>`
            )
            .join("")
        : `<tr><td colspan="4" class="muted">No 3.25× closed-candle confluence spikes in last 48 bars.</td></tr>`;
    }
    if ($("flow-tape-body")) {
      $("flow-tape-body").innerHTML = (data.tape || [])
        .slice(0, 16)
        .map(
          (t) => `<tr>
            <td class="mono ${t.side === "BUY" ? "pos" : "neg"}">${esc(t.side)}</td>
            <td class="num mono">${t.price}</td>
            <td class="num mono">${t.qty}</td>
            <td class="num mono">$${Number(t.notional_usd).toLocaleString()}</td>
          </tr>`
        )
        .join("");
    }
  }

  // =========================================================================
  // TAB 6: DESK 08 — QF-LIB 5-CHART TEARSHEET + 24-FACTOR LAB + ZBOT + COINFULL
  // =========================================================================

  async function loadTearsheetDesk() {
    const botId = $("tear-bot-select")?.value || dState.tearBot;
    dState.tearBot = botId;
    const isBench = botId.startsWith("SYM:");
    const qs = isBench ? `strategy_symbol=${encodeURIComponent(botId.slice(4))}` : `bot_id=${encodeURIComponent(botId)}`;
    const data = await A().api(`/api/terminal/v3/tearsheet?${qs}`);
    const k = data.kpis;
    if ($("tear-kpi-strip")) {
      $("tear-kpi-strip").innerHTML = `
        <div class="desk-kpi"><span class="muted">Source</span><strong>${esc(data.source)}</strong></div>
        <div class="desk-kpi"><span class="muted">Total Return / CAGR</span><strong class="mono ${k.total_return_pct >= 0 ? "pos" : "neg"}">${k.total_return_pct >= 0 ? "+" : ""}${k.total_return_pct}% / ${k.cagr_pct}%</strong></div>
        <div class="desk-kpi"><span class="muted">Sharpe / Sortino / Calmar</span><strong class="mono">${k.sharpe} / ${k.sortino} / ${k.calmar}</strong></div>
        <div class="desk-kpi"><span class="muted">Max DD / +Months</span><strong class="mono neg">${k.max_drawdown_pct}%</strong> / <strong class="mono pos">${k.positive_months_pct}%</strong></div>
        <div class="desk-kpi"><span class="muted">Skew / Excess Kurtosis</span><strong class="mono">${k.skewness} / ${k.excess_kurtosis}</strong></div>`;
    }

    // 1) Cumulative Equity Curve SVG (TradingView interactive zoom/pan/crosshair)
    const eqSvg = $("tear-equity-svg");
    const drawTearEquity = () => {
      if (!eqSvg || !data.equity_curve?.length) return;
      const fullPts = data.equity_curve;
      const FX = window.JervisChartFX;
      const dataKey = `teareq:${botId}:${fullPts.length}`;
      const vp = FX && fullPts.length >= 16 ? FX.getViewport(eqSvg, dataKey, fullPts.length) : { start: 0, end: fullPts.length };
      const pts = fullPts.slice(vp.start, vp.end);
      const W = 520, H = 190, pad = { l: 12, r: 54, t: 12, b: 22 };
      const vals = pts.map((p) => Number(p.equity_idx));
      const minV = Math.min(...vals) * 0.985, maxV = Math.max(...vals) * 1.015;
      const xAt = (i) => pad.l + (i / Math.max(1, pts.length - 1)) * (W - pad.l - pad.r);
      const yAt = (v) => pad.t + ((maxV - v) / Math.max(1e-6, maxV - minV)) * (H - pad.t - pad.b);
      const line = vals.map((v, i) => `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`).join(" ");
      const area = `${pad.l},${H - pad.b} ${line} ${W - pad.r},${H - pad.b}`;
      eqSvg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      eqSvg.innerHTML = `<rect x="0" y="0" width="${W}" height="${H}" fill="#060910" rx="4"/>
        <polygon points="${area}" fill="rgba(56,189,248,0.14)"/>
        <polyline fill="none" stroke="#38bdf8" stroke-width="2" points="${line}"/>
        <text x="${W - pad.r + 4}" y="${pad.t + 8}" fill="#94a3b8" font-size="9" font-family="var(--font-mono)">${maxV.toFixed(2)}x</text>
        <text x="${W - pad.r + 4}" y="${H - pad.b}" fill="#94a3b8" font-size="9" font-family="var(--font-mono)">${minV.toFixed(2)}x</text>`;
      if (FX) {
        FX.attachInteractiveViewport(eqSvg, {
          dataKey,
          totalLen: fullPts.length,
          sliceStart: vp.start,
          sliceLen: pts.length,
          width: W,
          height: H,
          pad,
          minVal: minV,
          maxVal: maxV,
          formatY: (v) => `${Number(v).toFixed(2)}x`,
          getXLabel: (localIdx) => String(pts[localIdx]?.date || `#${vp.start + localIdx + 1}`).slice(0, 10),
          getTooltipHtml: (localIdx) => {
            const p = pts[localIdx];
            if (!p) return "";
            const mult = Number(p.equity_idx || 1);
            const pct = (mult - 1) * 100;
            return `<div class="tt-head"><span>QF-Lib Equity</span><span class="mono muted">${esc(String(p.date || `#${vp.start + localIdx + 1}`).slice(0, 10))}</span></div>
              <div class="tt-row"><span>Multiple</span><strong class="${pct >= 0 ? "pos" : "neg"}">${mult.toFixed(3)}x (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)</strong></div>
              ${p.drawdown_pct != null ? `<div class="tt-row"><span>Drawdown</span><strong class="neg">${Number(p.drawdown_pct).toFixed(2)}%</strong></div>` : ""}`;
          },
          onViewportChange: drawTearEquity,
        });
      }
    };
    drawTearEquity();

    // 2) Year x Month Heatmap Table
    const hmEl = $("tear-monthly-heatmap");
    if (hmEl) {
      const mos = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
      const head = `<thead><tr><th>Year</th>${mos.map((m) => `<th class="num">${m}</th>`).join("")}<th class="num">YTD</th></tr></thead>`;
      const body = `<tbody>${(data.monthly_heatmap || [])
        .map(
          (row) => `<tr><td><strong>${row.year}</strong></td>${row.months
            .map((v) =>
              v == null
                ? `<td class="num muted">—</td>`
                : `<td class="num mono" style="background:${heatColor(v / 2.2)};color:#f8fafc">${v >= 0 ? "+" : ""}${v.toFixed(1)}%</td>`
            )
            .join("")}<td class="num mono ${row.ytd_pct >= 0 ? "pos" : "neg"}"><strong>${row.ytd_pct >= 0 ? "+" : ""}${row.ytd_pct.toFixed(1)}%</strong></td></tr>`
        )
        .join("")}</tbody>`;
      hmEl.innerHTML = head + body;
    }

    // 3) Yearly Returns Horizontal Bar Chart + Mean Line
    const yrSvg = $("tear-yearly-svg");
    if (yrSvg && data.yearly_bars?.length) {
      const bars = data.yearly_bars;
      const W = 380, H = 175, pad = { l: 76, r: 48, t: 14, b: 22 };
      const maxAbs = Math.max(10, ...bars.map((b) => Math.abs(b.return_pct)), Math.abs(data.mean_yearly_pct)) * 1.15;
      const zeroX = pad.l + (W - pad.l - pad.r) * (maxAbs / (2 * maxAbs));
      const xAt = (v) => zeroX + (v / maxAbs) * ((W - pad.l - pad.r) / 2);
      const rowH = (H - pad.t - pad.b) / bars.length;
      let s = `<rect x="0" y="0" width="${W}" height="${H}" fill="#060910" rx="4"/>`;
      s += `<line x1="${zeroX.toFixed(1)}" y1="${pad.t}" x2="${zeroX.toFixed(1)}" y2="${H - pad.b}" stroke="#475569"/>`;
      const meanX = xAt(data.mean_yearly_pct);
      s += `<line x1="${meanX.toFixed(1)}" y1="${pad.t}" x2="${meanX.toFixed(1)}" y2="${H - pad.b}" stroke="#f59e0b" stroke-dasharray="4,3"/>`;
      const yrTipPts = [];
      bars.forEach((b, i) => {
        const y = pad.t + i * rowH + 4;
        const bh = Math.max(10, rowH - 8);
        const bx = b.return_pct >= 0 ? zeroX : xAt(b.return_pct);
        const bw = Math.max(2, Math.abs(xAt(b.return_pct) - zeroX));
        s += `<text x="6" y="${(y + bh * 0.72).toFixed(1)}" fill="#cbd5e1" font-size="9.5" font-family="var(--font-mono)">${b.year}</text>`;
        s += `<rect x="${bx.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" fill="${b.return_pct >= 0 ? "#22c55e" : "#ef4444"}" rx="2"/>`;
        s += `<text x="${(b.return_pct >= 0 ? bx + bw + 4 : bx - 4).toFixed(1)}" y="${(y + bh * 0.72).toFixed(1)}" text-anchor="${b.return_pct >= 0 ? "start" : "end"}" fill="#e2e8f0" font-size="9" font-family="var(--font-mono)">${b.return_pct >= 0 ? "+" : ""}${b.return_pct}%</text>`;
        yrTipPts.push({
          x: bx + bw / 2,
          y: y + bh / 2,
          html: `<div class="tt-head"><span>Year ${b.year}</span><span class="mono ${b.return_pct >= 0 ? "pos" : "neg"}">${b.return_pct >= 0 ? "+" : ""}${b.return_pct}%</span></div>
            <div class="tt-row"><span>vs Mean</span><strong>${(b.return_pct - data.mean_yearly_pct) >= 0 ? "+" : ""}${(b.return_pct - data.mean_yearly_pct).toFixed(2)}pp</strong></div>`,
        });
      });
      s += `<text x="${meanX.toFixed(1)}" y="${H - 6}" text-anchor="middle" fill="#f59e0b" font-size="8.5" font-family="var(--font-mono)">Mean ${data.mean_yearly_pct}%</text>`;
      yrSvg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      yrSvg.innerHTML = s;
      if (window.JervisChartFX && yrTipPts.length) {
        window.JervisChartFX.attachPointTooltip(yrSvg, yrTipPts, { width: W, height: H, maxDist: 48 });
      }
    }

    // 4) Monthly Return Histogram SVG
    const histSvg = $("tear-hist-svg");
    if (histSvg && data.histogram?.length) {
      const bins = data.histogram;
      const W = 380, H = 175, pad = { l: 28, r: 12, t: 14, b: 24 };
      const maxC = Math.max(1, ...bins.map((b) => b.count));
      const bw = (W - pad.l - pad.r) / bins.length;
      let s = `<rect x="0" y="0" width="${W}" height="${H}" fill="#060910" rx="4"/>`;
      const hTipPts = [];
      bins.forEach((b, i) => {
        const bh = (b.count / maxC) * (H - pad.t - pad.b);
        const x = pad.l + i * bw + 2;
        const y = H - pad.b - bh;
        s += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(4, bw - 4).toFixed(1)}" height="${Math.max(1, bh).toFixed(1)}" fill="${b.bin_mid >= 0 ? "#38bdf8" : "#f43f5e"}" rx="1.5"/>`;
        const lblVal = Math.abs(b.bin_mid) < 0.5 ? 0 : Math.round(b.bin_mid);
        if (i % 2 === 0) s += `<text x="${(x + bw / 2).toFixed(1)}" y="${H - 7}" text-anchor="middle" fill="#94a3b8" font-size="8" font-family="var(--font-mono)">${lblVal}%</text>`;
        hTipPts.push({
          x: x + Math.max(4, bw - 4) / 2,
          y,
          html: `<div class="tt-head"><span>Monthly Return Bin</span><span class="mono">${Number(b.bin_mid).toFixed(1)}%</span></div>
            <div class="tt-row"><span>Months in Bucket</span><strong>${b.count}</strong></div>`,
        });
      });
      histSvg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      histSvg.innerHTML = s;
      if (window.JervisChartFX && hTipPts.length) {
        window.JervisChartFX.attachPointTooltip(histSvg, hTipPts, { width: W, height: H, maxDist: 44 });
      }
    }

    // 5) Normal Q-Q Plot SVG
    const qqSvg = $("tear-qq-svg");
    if (qqSvg && data.qq_plot?.length) {
      const pts = data.qq_plot;
      const W = 380, H = 175, pad = { l: 34, r: 14, t: 12, b: 24 };
      const xs = pts.map((p) => p.theoretical), ys = pts.map((p) => p.sample);
      const minX = Math.min(...xs) - 0.3, maxX = Math.max(...xs) + 0.3;
      const minY = Math.min(...ys) - 1, maxY = Math.max(...ys) + 1;
      const xAt = (v) => pad.l + ((v - minX) / Math.max(1e-6, maxX - minX)) * (W - pad.l - pad.r);
      const yAt = (v) => pad.t + ((maxY - v) / Math.max(1e-6, maxY - minY)) * (H - pad.t - pad.b);
      let s = `<rect x="0" y="0" width="${W}" height="${H}" fill="#060910" rx="4"/>`;
      s += `<line x1="${xAt(minX).toFixed(1)}" y1="${yAt(minY).toFixed(1)}" x2="${xAt(maxX).toFixed(1)}" y2="${yAt(maxY).toFixed(1)}" stroke="#ef4444" stroke-dasharray="4,3"/>`;
      const qqTipPts = [];
      pts.forEach((p) => {
        const cx = xAt(p.theoretical), cy = yAt(p.sample);
        s += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="3" fill="#38bdf8" opacity="0.85"/>`;
        qqTipPts.push({
          x: cx,
          y: cy,
          html: `<div class="tt-head"><span>Normal Q-Q Point</span><span class="mono">z = ${Number(p.theoretical).toFixed(2)}</span></div>
            <div class="tt-row"><span>Sample Return</span><strong class="${p.sample >= 0 ? "pos" : "neg"}">${p.sample >= 0 ? "+" : ""}${Number(p.sample).toFixed(2)}%</strong></div>`,
        });
      });
      s += `<text x="${W / 2}" y="${H - 6}" text-anchor="middle" fill="#94a3b8" font-size="8.5">Theoretical Normal Quantiles (z)</text>`;
      qqSvg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      qqSvg.innerHTML = s;
      if (window.JervisChartFX && qqTipPts.length) {
        window.JervisChartFX.attachPointTooltip(qqSvg, qqTipPts, { width: W, height: H, maxDist: 36 });
      }
    }
  }

  async function loadFactorLabDesk() {
    const sym = ($("factor-sym")?.value || dState.factorSym).trim().toUpperCase();
    dState.factorSym = sym;
    const cat = $("factor-cat")?.value || dState.factorCat;
    dState.factorCat = cat;
    const data = await A().api(`/api/terminal/v3/factor-lab?symbol=${encodeURIComponent(sym)}&timeframe=H4&fee_pct=0.05`);
    const sm = data.summary;
    if ($("factor-lab-meta")) {
      $("factor-lab-meta").innerHTML = `<span class="pill green">${sm.validated_count} DATA VALIDATED</span> <span class="pill amber">${sm.tradeoff_count} TRADE-OFF</span> <span class="pill red">${sm.rejected_count} NO EDGE</span> · <span class="muted">${esc(sm.exit_protocol)}</span>`;
    }
    const rows = (data.factors || []).filter((f) => cat === "ALL" || f.category === cat);
    if ($("factor-lab-body")) {
      $("factor-lab-body").innerHTML = rows
        .map(
          (f) => `<tr>
            <td><strong>${esc(f.id)}</strong><div class="muted" style="font-size:10.5px">${esc(f.description)}</div></td>
            <td><span class="pill">${esc(f.category)}</span></td>
            <td class="num mono ${f.is_return_pct >= 0 ? "pos" : "neg"}">${f.is_return_pct}% (SR ${f.is_sharpe})</td>
            <td class="num mono ${f.oos_return_pct >= 0 ? "pos" : "neg"}"><strong>${f.oos_return_pct}% (SR ${f.oos_sharpe})</strong></td>
            <td class="num mono">${f.total_trades}</td>
            <td class="mono pos" style="font-size:10.5px">${esc(f.lookahead_audit)}</td>
            <td><span class="pill ${f.verdict === "DATA VALIDATED" ? "green" : f.verdict === "TRADE-OFF" ? "amber" : "red"}">${esc(f.verdict)}</span></td>
          </tr>`
        )
        .join("");
    }
    if ($("coinfull-neutral-body")) {
      $("coinfull-neutral-body").innerHTML = (data.cross_sectional_neutral?.legs || [])
        .map(
          (r) => `<tr>
            <td><strong>${esc(r.symbol)}</strong></td>
            <td><span class="pill ${r.leg === "LONG" ? "green" : r.leg === "SHORT" ? "red" : ""}">${esc(r.leg)}</span></td>
            <td class="num mono"><strong>${r.composite_z >= 0 ? "+" : ""}${r.composite_z}</strong></td>
            <td class="num mono">${r.z_mom_4_8_15}</td>
            <td class="num mono">${r.z_ma20_dev}</td>
            <td class="num mono">${r.z_rev_1d}</td>
            <td class="num mono">${r.z_vol_vol_10d}</td>
          </tr>`
        )
        .join("");
    }
  }

  async function loadZBotDesk() {
    const data = await A().api("/api/terminal/v3/zbot", {
      method: "POST",
      body: JSON.stringify({
        risk_per_trade_pct: Number($("zbot-risk")?.value || 0.57),
        z_threshold: Number($("zbot-zthr")?.value || 1.65),
      }),
    });
    const m = data.metrics;
    if ($("zbot-kpi-strip")) {
      $("zbot-kpi-strip").innerHTML = `
        <div class="desk-kpi"><span class="muted">1R Risk Unit</span><strong class="mono">$${data.risk_1r_usd} (${data.risk_per_trade_pct}%)</strong></div>
        <div class="desk-kpi"><span class="muted">Full vs Deployed Kelly</span><strong class="mono pos">${m.full_kelly_pct}% → ${esc(m.deployed_kelly_fraction)}</strong></div>
        <div class="desk-kpi"><span class="muted">Win Rate / Payoff</span><strong class="mono">${m.win_rate_pct}% / ${m.payoff_r}R</strong></div>
        <div class="desk-kpi"><span class="muted">Profit Factor / Expectancy</span><strong class="mono ${m.expectancy_usd >= 0 ? "pos" : "neg"}">PF ${m.profit_factor} · ${m.expectancy_usd >= 0 ? "+" : ""}$${m.expectancy_usd}/tr</strong></div>`;
    }
    if ($("zbot-trace-body")) {
      $("zbot-trace-body").innerHTML = (data.decision_trace || [])
        .map(
          (t) => `<tr>
            <td class="mono muted">${esc(t.time_utc)}</td>
            <td><strong>${esc(t.symbol)}</strong></td>
            <td><span class="pill ${t.stage === "EXECUTE" ? "green" : t.stage === "SIGNAL" ? "amber" : ""}">${esc(t.stage)}</span></td>
            <td class="mono">${esc(t.action)}</td>
            <td class="mono">${esc(t.detail)}</td>
          </tr>`
        )
        .join("");
    }
  }

  // =========================================================================
  // TAB 7: DESK 05 — JANE STREET MARKET MAKER & VOL SURFACE (MM <GO>)
  // =========================================================================

  async function runMarketMakerDesk(symOverride = null) {
    const sym = (symOverride || $("mm-sym")?.value || "BTCUSDT").trim().toUpperCase();
    if ($("mm-sym")) $("mm-sym").value = sym;
    const payload = {
      symbol: sym,
      offset_bps: Number($("mm-offset")?.value || 4),
      order_size: Number($("mm-size")?.value || 0.005),
      max_inventory: Number($("mm-maxinv")?.value || 0.03),
      fee_bps: Number($("mm-fee")?.value || 1.0),
    };
    const data = await A().api("/api/terminal/v3/mm-sim", { method: "POST", body: JSON.stringify(payload) });
    dState.lastMm = data;
    const js = data.jane_street_mm, pmm = data.simple_pmm_benchmark, asq = data.avellaneda_stoikov || {};
    if ($("mm-kpi-strip")) {
      $("mm-kpi-strip").innerHTML = `
        <div class="desk-kpi"><span class="muted">Jane Street MM Net P&amp;L</span><strong class="mono ${js.net_pnl_usd >= 0 ? "pos" : "neg"}">${js.net_pnl_usd >= 0 ? "+" : ""}$${js.net_pnl_usd}</strong></div>
        <div class="desk-kpi"><span class="muted">vs simple_pmm Net P&amp;L</span><strong class="mono ${pmm.net_pnl_usd >= 0 ? "pos" : "neg"}">${pmm.net_pnl_usd >= 0 ? "+" : ""}$${pmm.net_pnl_usd}</strong></div>
        <div class="desk-kpi"><span class="muted">Avellaneda-Stoikov Res / Spread</span><strong class="mono">${asq.reservation_price ?? "—"} · ${asq.optimal_spread_bps ?? "—"} bps</strong></div>
        <div class="desk-kpi"><span class="muted">Fills / Fees / P&amp;L/Fill</span><strong class="mono">${js.fills_count} / $${js.fees_paid_usd} / $${js.pnl_per_fill}</strong></div>
        <div class="desk-kpi"><span class="muted">Guards (Vol Widens / Cap Halts)</span><strong class="mono">${js.vol_widens} / ${js.inv_halts} · MaxDD $${js.max_drawdown_usd}</strong></div>`;
    }
    if ($("mm-sweep-body")) {
      $("mm-sweep-body").innerHTML = (data.fee_breakeven_sweep || [])
        .map(
          (r) => `<tr>
            <td class="mono"><strong>${r.offset_bps} bps</strong></td>
            <td class="num mono">${r.fills}</td>
            <td class="num mono">$${r.gross_pnl_usd}</td>
            <td class="num mono neg">-$${r.fees_usd}</td>
            <td class="num mono ${r.net_pnl_usd >= 0 ? "pos" : "neg"}"><strong>${r.net_pnl_usd >= 0 ? "+" : ""}$${r.net_pnl_usd}</strong></td>
            <td><span class="pill ${r.beats_fees ? "green" : "red"}">${r.beats_fees ? "BEATS FEES" : "FEE DRAG"}</span></td>
          </tr>`
        )
        .join("");
    }
    if ($("mm-surface-table") && data.vol_surface) {
      const vs = data.vol_surface;
      const head = `<thead><tr><th>Tenor</th>${vs.strikes.map((m) => `<th class="num">${Math.round(m * 100)}%</th>`).join("")}</tr></thead>`;
      const body = `<tbody>${vs.grid
        .map(
          (row) => `<tr><td><strong>${esc(row.tenor)}</strong></td>${row.points
            .map((p) => {
              const t = Math.min(1, Math.max(0, (p.iv_pct - vs.atm_iv_pct * 0.8) / Math.max(15, vs.atm_iv_pct * 0.5)));
              const bg = `rgba(${Math.round(70 + 150 * t)},${Math.round(40 + 40 * (1 - t))},${Math.round(140 + 80 * t)},0.55)`;
              return `<td class="num mono" style="background:${bg}" title="Strike ${p.strike}">${p.iv_pct.toFixed(1)}%</td>`;
            })
            .join("")}</tr>`
        )
        .join("")}</tbody>`;
      $("mm-surface-table").innerHTML = head + body;
    }
    if ($("mm-fills-body")) {
      $("mm-fills-body").innerHTML = (js.recent_fills || [])
        .map(
          (f) => `<tr>
            <td class="mono">#${f.bar}</td>
            <td class="mono ${f.side === "BUY" ? "pos" : "neg"}">${esc(f.side)}</td>
            <td class="num mono">${f.price}</td>
            <td class="num mono">${f.qty}</td>
            <td class="num mono">${f.inv}</td>
            <td class="num mono muted">$${f.fee}</td>
          </tr>`
        )
        .join("");
    }
  }

  // =========================================================================
  // TAB 8: QUANTMIND KNOWLEDGE GRAPH & WALL ST LEAKED PLAYBOOK VAULT (QMIND <GO>)
  // =========================================================================

  async function loadQuantMindDesk() {
    const q = ($("qmind-query-input")?.value || "").trim();
    const src = $("qmind-source-select")?.value || "ALL";
    const data = await A().api(`/api/terminal/v3/quantmind?q=${encodeURIComponent(q)}&source=${encodeURIComponent(src)}&limit=14`);
    renderQuantMindData(data);
  }

  function renderQuantMindData(data) {
    if ($("qmind-rag-box")) {
      $("qmind-rag-box").innerHTML = `<div style="font-size:12px"><strong>QuantMind DeepResearch Synthesis (${data.total_indexed} indexed docs):</strong> ${esc(data.rag_synthesis)}</div>`;
    }
    // Render Entity-Factor Knowledge Graph SVG
    const gSvg = $("qmind-graph-svg");
    if (gSvg && data.graph?.nodes?.length) {
      const nodes = data.graph.nodes, edges = data.graph.edges || [];
      const W = 540, H = 250;
      const pos = {};
      const byKind = { DOC: [], TICKER: [], FACTOR: [] };
      nodes.forEach((nd) => {
        if (nd.kind === "TICKER") byKind.TICKER.push(nd);
        else if (nd.kind === "FACTOR") byKind.FACTOR.push(nd);
        else byKind.DOC.push(nd);
      });
      const placeCol = (arr, x) => {
        arr.forEach((nd, i) => {
          pos[nd.id] = { x, y: 26 + ((i + 0.5) / Math.max(1, arr.length)) * (H - 44), kind: nd.kind, label: nd.label };
        });
      };
      placeCol(byKind.DOC, 105);
      placeCol(byKind.TICKER, 285);
      placeCol(byKind.FACTOR, 455);
      let s = `<rect x="0" y="0" width="${W}" height="${H}" fill="#060910" rx="4"/>`;
      s += `<text x="105" y="14" text-anchor="middle" fill="#94a3b8" font-size="9">DOCUMENTS</text><text x="285" y="14" text-anchor="middle" fill="#94a3b8" font-size="9">TICKERS</text><text x="455" y="14" text-anchor="middle" fill="#94a3b8" font-size="9">FACTORS</text>`;
      edges.forEach((e) => {
        const a = pos[e.source], b = pos[e.target];
        if (a && b) s += `<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="rgba(148,163,184,0.28)" stroke-width="1"/>`;
      });
      const gTipPts = [];
      Object.values(pos).forEach((p) => {
        const col = p.kind === "TICKER" ? "#22c55e" : p.kind === "FACTOR" ? "#a855f7" : "#38bdf8";
        s += `<circle cx="${p.x}" cy="${p.y}" r="4.5" fill="${col}"/>`;
        s += `<text x="${p.x + (p.kind === "FACTOR" ? -7 : 7)}" y="${p.y + 3}" text-anchor="${p.kind === "FACTOR" ? "end" : "start"}" fill="#e2e8f0" font-size="8.5" font-family="var(--font-mono)">${esc(p.label.slice(0, 24))}</text>`;
        const actionHint = p.kind === "TICKER" ? "Click to open Pro Chart →" : p.kind === "FACTOR" ? "Click to search factor →" : "Research node";
        gTipPts.push({
          x: p.x,
          y: p.y,
          kind: p.kind,
          label: p.label,
          html: `<div class="tt-head"><span>${esc(p.kind)}</span><span class="mono muted">${esc(p.label.slice(0, 28))}</span></div>
            <div class="tt-row"><span>Action</span><strong style="color:var(--amber)">${actionHint}</strong></div>`,
        });
      });
      gSvg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      gSvg.innerHTML = s;
      if (window.JervisChartFX && gTipPts.length) {
        window.JervisChartFX.attachPointTooltip(gSvg, gTipPts, {
          width: W,
          height: H,
          maxDist: 38,
          onClick: (pt) => {
            if (pt.kind === "TICKER" && window.JervisTerminalPro?.openChartSymbol) {
              window.JervisTerminalPro.openChartSymbol(pt.label);
            } else if (pt.kind === "FACTOR") {
              if ($("qmind-query-input")) $("qmind-query-input").value = pt.label;
              loadQuantMindDesk();
            }
          },
        });
      }
    }
    if ($("qmind-docs-list")) {
      $("qmind-docs-list").innerHTML = (data.results || [])
        .map(
          (d) => `<div class="item-card">
            <div class="item-head">
              <strong>${esc(d.title)}</strong>
              <span class="pill">${esc(d.source_type)}</span>
            </div>
            <div class="muted" style="font-size:11px;margin:3px 0">${esc(d.citation)} · ${esc(d.published_at)}</div>
            <div style="font-size:11.5px">${esc(d.summary)}</div>
            <div style="margin-top:5px;display:flex;gap:4px;flex-wrap:wrap">${(d.tickers || []).map((t) => `<span class="pill green">${esc(t)}</span>`).join("")}${(d.factors || []).map((f) => `<span class="pill amber">${esc(f)}</span>`).join("")}</div>
          </div>`
        )
        .join("");
    }
    if ($("qmind-playbooks-grid")) {
      $("qmind-playbooks-grid").innerHTML = (data.playbooks || [])
        .map(
          (pb) => `<div class="agent-card">
            <div class="item-head"><strong>${esc(pb.desk)}</strong><button type="button" class="btn-secondary pb-go-btn" data-pbcmd="${esc(pb.go_command)}">${esc(pb.go_command)} &lt;GO&gt;</button></div>
            <div class="muted mono" style="font-size:10px;margin:3px 0">${esc((pb.repos || []).join(" + "))}</div>
            <p style="font-size:11.5px;margin:4px 0">${esc(pb.summary)}</p>
            <div style="display:flex;justify-content:flex-end;margin-top:6px"><button type="button" class="btn-secondary pb-copy-btn" data-pbprompt="${esc(pb.prompt)}">Copy Desk Prompt</button></div>
          </div>`
        )
        .join("");
      $("qmind-playbooks-grid").querySelectorAll(".pb-go-btn").forEach((b) =>
        b.addEventListener("click", () => {
          const cmd = b.getAttribute("data-pbcmd");
          if (cmd && window.JervisDesksPro?.routeGoCommand) window.JervisDesksPro.routeGoCommand(cmd);
        })
      );
      $("qmind-playbooks-grid").querySelectorAll(".pb-copy-btn").forEach((b) =>
        b.addEventListener("click", () => {
          A()?.copyText(b.getAttribute("data-pbprompt") || "", b, "Desk prompt copied to clipboard");
        })
      );
    }
  }

  // =========================================================================
  // BIND EVENTS & PUBLIC ROUTER
  // =========================================================================

  function bindDesksEvents() {
    const subBtn = (formId) => document.querySelector(`#${formId} button[type="submit"]`);

    document.querySelectorAll("#desks-tab-bar .seg-btn").forEach((btn) =>
      btn.addEventListener("click", () => setActiveDeskTab(btn.getAttribute("data-dtab")))
    );
    $("altd-preset-select")?.addEventListener("change", (e) => loadAltdChart(e.target.value));
    $("altd-callout-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const inp = $("altd-callout-label");
      const label = (inp?.value || "").trim();
      if (!label) {
        inp?.focus();
        A()?.toast("Enter a catalyst label first (e.g. 'Earnings beat')");
        return;
      }
      A().withButtonFeedback(
        subBtn("altd-callout-form"),
        "Adding…",
        async () => {
          const res = await A().api("/api/terminal/v3/altd/callout", {
            method: "POST",
            body: JSON.stringify({
              preset_id: dState.altdPreset,
              label,
              date_frac: Number($("altd-callout-pos")?.value || 0.78),
              target_symbol: ($("altd-callout-sym")?.value || "AEO").trim().toUpperCase(),
              target_layer: $("altd-callout-layer")?.value || "web",
            }),
          });
          if (inp) inp.value = "";
          renderAltdSvg(res.chart);
        },
        `Annotated catalyst "${label}" on ALTD chart`
      );
    });
    document.querySelectorAll("#imap-uni-tabs .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        document.querySelectorAll("#imap-uni-tabs .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        loadImapTreemap(b.getAttribute("data-uni"));
      })
    );
    $("myq-pair-select")?.addEventListener("change", (e) => loadMyqBoard(e.target.value, dState.myqRoom));
    $("myq-room-select")?.addEventListener("change", (e) => loadMyqBoard(dState.myqPair, e.target.value));
    document.querySelectorAll("#myq-lower-tabs .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        document.querySelectorAll("#myq-lower-tabs .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        dState.myqLowerTab = b.getAttribute("data-myqtab");
        loadMyqBoard(dState.myqPair, dState.myqRoom);
      })
    );
    $("futuretest-select")?.addEventListener("change", (e) => loadFuturetest(e.target.value));

    $("debate-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(
        subBtn("debate-form"),
        "Debating…",
        () => runDebateDesk(),
        () =>
          dState.lastDebate
            ? `Hedge Fund Desk: ${dState.lastDebate.symbol} → ${dState.lastDebate.verdict} (${dState.lastDebate.conviction_score}/100)`
            : "Debate complete"
      );
    });
    $("btn-copy-pine")?.addEventListener("click", async () => {
      if (!dState.lastDebate?.pine_script_v6) await runDebateDesk();
      if (!dState.lastDebate?.pine_script_v6) return A()?.toast("Run debate first");
      A().copyText(dState.lastDebate.pine_script_v6, $("btn-copy-pine"), "TradingView Pine Script v6 copied");
    });
    $("btn-debate-emsx")?.addEventListener("click", async () => {
      if (!dState.lastDebate) await runDebateDesk();
      const d = dState.lastDebate;
      if (!d) return A()?.toast("Run Hedge Fund Debate first");
      if ($("emsx-symbol")) $("emsx-symbol").value = d.symbol;
      if ($("emsx-dir")) $("emsx-dir").value = d.side === "SHORT" ? "SELL" : "BUY";
      if ($("emsx-sl")) $("emsx-sl").value = d.trade_plan.stop;
      if ($("emsx-tp")) $("emsx-tp").value = d.trade_plan.tp1_1_5r;
      if ($("emsx-reason")) $("emsx-reason").value = `Hedge Fund Desk (${d.verdict}) · Vol Scalar ${d.vol_sizing.vol_scalar}x`;
      $("emsx-dialog")?.showModal();
      $("btn-emsx-preview")?.click();
    });

    $("smc-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(
        subBtn("smc-form"),
        "Analyzing…",
        () => loadSmcDesk(),
        `Updated closed-candle SMC (${($("smc-sym")?.value || dState.smcSymbol).toUpperCase()} ${$("smc-tf")?.value || dState.smcTf})`
      );
    });
    $("lens-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(
        subBtn("lens-form"),
        "Scoring…",
        () => loadAiLensDesk(),
        `Scored ${($("lens-sym")?.value || dState.lensSymbol).toUpperCase()} (${$("lens-tf")?.value || dState.lensTf}) closed candle`
      );
    });
    $("btn-lens-log")?.addEventListener("click", () =>
      A().withButtonFeedback(
        $("btn-lens-log"),
        "Logging…",
        async () => {
          const sym = ($("lens-sym")?.value || dState.lensSymbol).trim().toUpperCase();
          const tf = $("lens-tf")?.value || dState.lensTf;
          dState.lensSymbol = sym;
          dState.lensTf = tf;
          const res = await A().api(`/api/terminal/v3/lens/log?symbol=${encodeURIComponent(sym)}&timeframe=${encodeURIComponent(tf)}`, { method: "POST" });
          renderLensLedger(res.decisions || []);
          return res.logged;
        },
        (lg) => (lg ? `Logged ${lg.symbol} (${lg.decision} · ${lg.score}/100) to Paper Ledger` : "Logged to Paper Ledger")
      )
    );
    $("btn-lens-csv")?.addEventListener("click", () =>
      A().withButtonFeedback(
        $("btn-lens-csv"),
        "Exporting…",
        () => A().downloadUrlAsFile("/api/terminal/v3/lens/decisions.csv", "jervis_ai_lens_decisions.csv")
      )
    );

    $("fan-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(
        subBtn("fan-form"),
        "Simulating…",
        () => runFanReplay(),
        `Simulated 1,000 futures & pre-trade replay on ${($("fan-sym")?.value || "BTCUSDT").toUpperCase()}`
      );
    });
    $("sweep-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(
        subBtn("sweep-form"),
        "Running 10k…",
        () => runLieDetector(),
        `10,000-path Lie Detector & fragility sweep complete (${($("sweep-sym")?.value || "BTCUSDT").toUpperCase()})`
      );
    });

    $("flow-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(
        subBtn("flow-form"),
        "Refreshing…",
        () => loadOrderFlowDesk(true),
        `Refreshed Order Book & Wall Monitor (${($("flow-sym")?.value || dState.flowSymbol).toUpperCase()})`
      );
    });
    $("btn-flow-live")?.addEventListener("click", () => {
      const btn = $("btn-flow-live");
      if (dState.flowTimer) {
        stopFlowAuto();
        if (btn) {
          btn.textContent = "Live 10s: OFF";
          btn.classList.remove("active");
        }
        A()?.toast("Order Flow live auto-refresh stopped");
      } else {
        loadOrderFlowDesk(true);
        dState.flowTimer = setInterval(() => loadOrderFlowDesk(true), 10000);
        if (btn) {
          btn.textContent = "Live 10s: ON";
          btn.classList.add("active");
        }
        A()?.toast("Order Flow live 10s auto-refresh enabled");
      }
    });

    $("tear-bot-select")?.addEventListener("change", loadTearsheetDesk);
    $("factor-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(
        subBtn("factor-form"),
        "Scanning…",
        () => loadFactorLabDesk(),
        `Scanned 24 factors across 6 categories (${($("factor-sym")?.value || dState.factorSym).toUpperCase()})`
      );
    });
    $("factor-cat")?.addEventListener("change", loadFactorLabDesk);
    $("zbot-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(subBtn("zbot-form"), "Running…", () => loadZBotDesk(), "Z-Score Fractional Kelly scan complete");
    });

    $("mm-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(
        subBtn("mm-form"),
        "Simulating…",
        () => runMarketMakerDesk(),
        () =>
          dState.lastMm
            ? `Jane St MM (${dState.lastMm.symbol}): ${dState.lastMm.jane_street_mm.fills_count} fills, Net $${dState.lastMm.jane_street_mm.net_pnl_usd}`
            : "Market maker simulation complete"
      );
    });
    $("btn-mm-csv")?.addEventListener("click", async () => {
      if (!dState.lastMm) await runMarketMakerDesk();
      const fills = dState.lastMm?.jane_street_mm?.recent_fills || [];
      if (!fills.length) return A()?.toast("No fills at this offset — lower Offset bps (e.g. 2-4 bps) and re-run");
      A().downloadCsvRows("jane_street_mm_fills.csv", ["bar", "side", "price", "qty", "inv", "fee"], fills.map((f) => [f.bar, f.side, f.price, f.qty, f.inv, f.fee]));
    });

    $("qmind-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      A().withButtonFeedback(subBtn("qmind-form"), "Searching…", () => loadQuantMindDesk(), "QuantMind RAG synthesis updated");
    });
    $("qmind-source-select")?.addEventListener("change", loadQuantMindDesk);
    $("btn-qmind-ingest")?.addEventListener("click", () =>
      A().withButtonFeedback(
        $("btn-qmind-ingest"),
        "Ingesting…",
        async () => {
          const res = await A().api("/api/terminal/v3/quantmind/ingest", { method: "POST", body: JSON.stringify({}) });
          renderQuantMindData(res.kb);
          return res;
        },
        (r) => (r ? `QuantMind indexed +${r.ingested_arxiv} arXiv, +${r.ingested_news} news, +${r.ingested_rms} RMS` : "QuantMind ingested")
      )
    );
  }

  window.JervisDesksPro = {
    stopFlowAuto,
    onViewActivated() {
      loadActiveDeskTab(dState.activeTab);
    },
    routeGoCommand(rawCmd) {
      const parts = String(rawCmd || "").trim().toUpperCase().split(/\s+/);
      const first = parts[0] || "";
      const second = parts[1] || "";
      const v3Map = {
        ALTD: "altd",
        MYQ: "altd",
        SWAPS: "altd",
        EXT: "altd",
        EVENTS: "altd",
        FUTURETEST: "altd",
        DEBATE: "debate",
        DESK: "debate",
        DESKS: "altd",
        SMC: "smc_lens",
        WAVES: "smc_lens",
        HOLOGRAM: "smc_lens",
        LENS: "smc_lens",
        MM: "mm",
        JANESTREET: "mm",
        FAN: "forecast",
        SIM: "forecast",
        KRONOS: "forecast",
        SWEEP: "forecast",
        LIEDETECTOR: "forecast",
        FLOW: "flow",
        BOOKMAP: "flow",
        TEAR: "lab",
        QFLIB: "lab",
        FACTORS: "lab",
        RDAGENT: "lab",
        ZBOT: "lab",
        QMIND: "qmind",
        QUANTMIND: "qmind",
        PROSUITE: "pro_suite",
        VOLDESK: "pro_suite",
        VOL3D: "pro_suite",
        OVDV: "pro_suite",
        DRSK: "pro_suite",
        FXIP: "pro_suite",
        MACROG: "pro_suite",
        TRADEVIZ: "pro_suite",
        FEAR: "pro_suite",
        SECTORWHEEL: "pro_suite",
      };
      let cmd = null, sym = null;
      if (v3Map[first]) {
        cmd = first;
        sym = second || null;
      } else if (v3Map[second]) {
        cmd = second;
        sym = first;
      }
      if (!cmd) return false;
      const tab = v3Map[cmd];
      dState.activeTab = tab;
      document.querySelectorAll("#desks-tab-bar .seg-btn").forEach((b) =>
        b.classList.toggle("active", b.getAttribute("data-dtab") === tab)
      );
      document.querySelectorAll("#view-desks .desk-pane").forEach((p) =>
        p.classList.toggle("hidden", p.id !== `desk-pane-${tab}`)
      );
      stopFlowAuto();
      if (tab === "pro_suite") {
        if (sym && cmd === "DRSK" && $("bbg-drsk-sym")) {
          $("bbg-drsk-sym").value = sym;
        } else if (sym && ["VOLDESK", "VOL3D", "OVDV"].includes(cmd) && $("bbg-vol-sym")) {
          $("bbg-vol-sym").value = sym;
        }
        A().switchView("desks");
      } else {
        A().switchView("desks");
        if (sym) {
          if (tab === "altd" && cmd === "ALTD") loadAltdChart(dState.altdPreset, sym);
          else if (tab === "altd" && cmd === "MYQ") loadMyqBoard(sym, "ALL");
          else if (tab === "debate") runDebateDesk(sym);
          else if (tab === "smc_lens" && cmd === "LENS") loadAiLensDesk(sym);
          else if (tab === "smc_lens") loadSmcDesk(sym);
          else if (tab === "forecast") {
            if ($("fan-sym")) $("fan-sym").value = sym;
            if ($("sweep-sym")) $("sweep-sym").value = sym;
            loadActiveDeskTab("forecast");
          } else if (tab === "flow") loadOrderFlowDesk(true, sym);
          else if (tab === "mm") runMarketMakerDesk(sym);
          else if (tab === "lab" && cmd === "FACTORS") {
            if ($("factor-sym")) $("factor-sym").value = sym;
            loadActiveDeskTab("lab");
          }
        }
      }
      return true;
    },
  };

  bindDesksEvents();
})();
