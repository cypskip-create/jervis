/* Kenyan Stocks Portfolio Tracker, Homepage Mini Performance Chart,
 * Simply Wall St 5-Axis Snowflake, Multi-Benchmark Comparison (NASI/NSE20/S&P 500/NASDAQ/T-Bill),
 * Deep Dividend Calendar, Rebalancer & Stock Discovery Opportunity Radar.
 */
(function () {
  "use strict";

  const kpState = {
    portfolio: null,
    benchmark: "NASI",
    range: "6M",
    chartMode: "return", // "return" | "value"
    homeMode: "value", // "value" | "NASI" | "SPX500" | "TBILL364"
    editingId: null,
    initialized: false,
  };

  function el(id) {
    return document.getElementById(id);
  }

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtNum(v, d = 2) {
    if (v == null || Number.isNaN(Number(v))) return "N/A";
    return Number(v).toLocaleString("en-KE", { minimumFractionDigits: d, maximumFractionDigits: d });
  }

  function fmtInt(v) {
    if (v == null || Number.isNaN(Number(v))) return "0";
    return Math.round(Number(v)).toLocaleString("en-KE");
  }

  function fmtKes(v, d = 2) {
    if (v == null || Number.isNaN(Number(v))) return "KES 0";
    return `KES ${fmtNum(v, d)}`;
  }

  function fmtSignedKes(v, d = 0) {
    const n = Number(v || 0);
    return `${n >= 0 ? "+" : "-"}KES ${fmtNum(Math.abs(n), d)}`;
  }

  function fmtPct(v, sign = false) {
    if (v == null || Number.isNaN(Number(v))) return "N/A";
    const n = Number(v);
    return `${sign && n > 0 ? "+" : ""}${n.toFixed(2)}%`;
  }

  function toneCls(v) {
    const n = Number(v || 0);
    return n > 0 ? "ks-pos" : n < 0 ? "ks-neg" : "ks-muted";
  }

  async function req(url, opts) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...(opts || {}),
    });
    const data = await res.json();
    if (!res.ok || data.ok === false) {
      throw new Error(data.detail || data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  // -------------------------------------------------------------------------
  // Simply Wall St 5-Axis Snowflake SVG Renderer (Value/Future/Past/Health/Div)
  // -------------------------------------------------------------------------
  function renderSnowflakeSvg(snowflake, size = 210) {
    const axes = (snowflake && snowflake.axes) || { value: 0, future: 0, past: 0, health: 0, dividend: 0 };
    const total = Number((snowflake && snowflake.total) || 0);
    const cx = size / 2;
    const cy = size / 2 + 4;
    const maxR = size * 0.34;
    const labels = [
      { key: "value", text: "VALUE" },
      { key: "future", text: "FUTURE" },
      { key: "past", text: "PAST" },
      { key: "health", text: "HEALTH" },
      { key: "dividend", text: "DIVIDEND" },
    ];
    const color = total >= 20 ? "#22c58b" : total >= 13 ? "#e5a00d" : "#f05252";
    const fill = total >= 20 ? "rgba(34,197,139,0.28)" : total >= 13 ? "rgba(229,160,13,0.26)" : "rgba(240,82,82,0.24)";

    function polar(idx, ratio) {
      const ang = -Math.PI / 2 + (idx * 2 * Math.PI) / 5;
      return [cx + Math.cos(ang) * maxR * ratio, cy + Math.sin(ang) * maxR * ratio];
    }

    const rings = [0.33, 0.66, 1.0]
      .map((r) => {
        const pts = labels.map((_, i) => polar(i, r).map((n) => n.toFixed(1)).join(",")).join(" ");
        return `<polygon points="${pts}" fill="none" stroke="var(--border)" stroke-width="1" />`;
      })
      .join("");

    const spokes = labels
      .map((lbl, i) => {
        const [x2, y2] = polar(i, 1.0);
        const [lx, ly] = polar(i, 1.26);
        const score = Number(axes[lbl.key] || 0);
        return `
          <line x1="${cx}" y1="${cy}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="var(--border)" stroke-width="1" />
          <text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="middle" dominant-baseline="middle" fill="var(--text-muted)" font-size="9" font-weight="700">${lbl.text}</text>
          <text x="${lx.toFixed(1)}" y="${(ly + 11).toFixed(1)}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="9.5" font-weight="700" font-family="var(--font-mono)">${score.toFixed(1)}/6</text>
        `;
      })
      .join("");

    const dataPts = labels
      .map((lbl, i) => {
        const val = Math.max(0.4, Math.min(6.0, Number(axes[lbl.key] || 0)));
        return polar(i, val / 6.0).map((n) => n.toFixed(1)).join(",");
      })
      .join(" ");

    return `
      <svg viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" style="display:block;margin:0 auto">
        ${rings}
        ${spokes}
        <polygon points="${dataPts}" fill="${fill}" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" />
        <circle cx="${cx}" cy="${cy}" r="14" fill="var(--bg)" stroke="${color}" stroke-width="1.5" />
        <text x="${cx}" y="${cy + 1}" text-anchor="middle" dominant-baseline="middle" fill="${color}" font-size="10.5" font-weight="700" font-family="var(--font-mono)">${Math.round(total)}</text>
      </svg>
    `;
  }

  // -------------------------------------------------------------------------
  // Smooth SVG Line Chart (Supports Value Curve OR Dual-Line % Benchmark Overlay)
  // -------------------------------------------------------------------------
  function renderPerformanceChartSvg(svgId, series, opts) {
    const svg = el(svgId);
    if (!svg) return;
    const width = opts.width || 620;
    const height = opts.height || 175;
    const padL = 52;
    const padR = 14;
    const padT = 14;
    const padB = 24;
    const innerW = width - padL - padR;
    const innerH = height - padT - padB;

    if (!Array.isArray(series) || series.length < 2) {
      svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
      svg.innerHTML = `<text x="${width / 2}" y="${height / 2}" text-anchor="middle" fill="var(--text-dim)" font-size="12">Add an NSE stock holding to track live equity &amp; benchmark curves</text>`;
      return;
    }

    const mode = opts.mode || "return"; // "return" | "value"
    const pVals = series.map((pt) => (mode === "value" ? Number(pt.portfolio_value_kes || 0) : Number(pt.portfolio_return_pct || 0)));
    const bVals = series.map((pt) => (mode === "value" ? Number(pt.cost_basis_kes || 0) : Number(pt.benchmark_return_pct || 0)));
    const allVals = [...pVals, ...bVals];
    let minV = Math.min(...allVals);
    let maxV = Math.max(...allVals);
    if (Math.abs(maxV - minV) < 1e-6) {
      minV -= 1;
      maxV += 1;
    } else {
      const pad = (maxV - minV) * 0.12;
      minV -= pad;
      maxV += pad;
    }

    const xOf = (i) => padL + (i / Math.max(1, series.length - 1)) * innerW;
    const yOf = (v) => padT + innerH - ((v - minV) / (maxV - minV)) * innerH;

    const pPath = pVals.map((v, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(" ");
    const bPath = bVals.map((v, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(v).toFixed(1)}`).join(" ");
    const areaPath = `${pPath} L${xOf(series.length - 1).toFixed(1)},${(padT + innerH).toFixed(1)} L${xOf(0).toFixed(1)},${(padT + innerH).toFixed(1)} Z`;

    const lastP = pVals[pVals.length - 1];
    const lastB = bVals[bVals.length - 1];
    const isPos = mode === "value" ? lastP >= lastB : lastP >= 0;
    const lineColor = isPos ? "#22c58b" : "#f05252";
    const gradId = `${svgId}_grad`;

    // Horizontal grid lines (3 levels)
    const ticks = [maxV, (maxV + minV) / 2, minV];
    const gridHtml = ticks
      .map((tv) => {
        const y = yOf(tv);
        const lbl = mode === "value" ? `${(tv / 1000).toFixed(0)}k` : `${tv >= 0 ? "+" : ""}${tv.toFixed(1)}%`;
        return `
          <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-width="1" />
          <text x="${padL - 6}" y="${(y + 3).toFixed(1)}" text-anchor="end" fill="var(--text-dim)" font-size="10" font-family="var(--font-mono)">${lbl}</text>
        `;
      })
      .join("");

    // X-axis date ticks (start, mid, end)
    const dIdxs = [0, Math.floor(series.length / 2), series.length - 1];
    const dateHtml = dIdxs
      .map((idx) => {
        const x = xOf(idx);
        const txt = String(series[idx].date || "").slice(5);
        return `<text x="${x.toFixed(1)}" y="${height - 6}" text-anchor="middle" fill="var(--text-dim)" font-size="10" font-family="var(--font-mono)">${esc(txt)}</text>`;
      })
      .join("");

    const zeroLine =
      mode === "return" && minV < 0 && maxV > 0
        ? `<line x1="${padL}" y1="${yOf(0).toFixed(1)}" x2="${width - padR}" y2="${yOf(0).toFixed(1)}" stroke="var(--border-strong)" stroke-dasharray="3,3" stroke-width="1" />`
        : "";

    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.innerHTML = `
      <defs>
        <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${lineColor}" stop-opacity="0.25" />
          <stop offset="100%" stop-color="${lineColor}" stop-opacity="0.01" />
        </linearGradient>
      </defs>
      ${gridHtml}
      ${zeroLine}
      <path d="${areaPath}" fill="url(#${gradId})" />
      <path d="${bPath}" fill="none" stroke="#e5a00d" stroke-width="1.6" stroke-dasharray="4,3" />
      <path d="${pPath}" fill="none" stroke="${lineColor}" stroke-width="2.2" stroke-linejoin="round" />
      <circle cx="${xOf(series.length - 1).toFixed(1)}" cy="${yOf(lastP).toFixed(1)}" r="3.5" fill="${lineColor}" />
      ${dateHtml}
    `;

    // Interactive hover HUD
    const hud = opts.hudId ? el(opts.hudId) : null;
    if (hud) {
      svg.onmousemove = (ev) => {
        const rect = svg.getBoundingClientRect();
        const relX = ((ev.clientX - rect.left) / Math.max(1, rect.width)) * width;
        const frac = Math.max(0, Math.min(1, (relX - padL) / Math.max(1, innerW)));
        const idx = Math.round(frac * (series.length - 1));
        const pt = series[idx];
        if (!pt) return;
        const bmLbl = opts.benchmarkLabel || "Benchmark";
        hud.innerHTML =
          mode === "value"
            ? `<span class="mono">${esc(pt.date)} · Value <strong>${fmtKes(pt.portfolio_value_kes, 0)}</strong> · Cost ${fmtKes(pt.cost_basis_kes, 0)}</span>`
            : `<span class="mono">${esc(pt.date)} · Portfolio <strong class="${toneCls(pt.portfolio_return_pct)}">${fmtPct(pt.portfolio_return_pct, true)}</strong> · ${esc(bmLbl)} <strong class="ks-warn">${fmtPct(pt.benchmark_return_pct, true)}</strong></span>`;
      };
      svg.onmouseleave = () => {
        hud.innerHTML = opts.defaultHudHtml || "";
      };
      hud.innerHTML = opts.defaultHudHtml || "";
    }
  }

  // -------------------------------------------------------------------------
  // 1. Compact Homepage Stock Portfolio Performance Card (view-dashboard)
  // -------------------------------------------------------------------------
  async function refreshHomeWidget() {
    const card = el("home-stock-perf-card");
    if (!card) return;
    const bm = kpState.homeMode === "value" ? "NASI" : kpState.homeMode;
    try {
      const data = await req(`/api/kenya-stocks/portfolio?benchmark=${encodeURIComponent(bm)}&range=6M&include_news=false`);
      kpState.portfolio = data;
      renderHomeWidget(data);
    } catch (_) {
      // ignore background error on dashboard boot
    }
  }

  function renderHomeWidget(d) {
    if (!d) return;
    const sum = d.summary || {};
    const div = d.dividends || {};
    const perf = d.performance || {};
    const valNode = el("home-stock-val");
    const subNode = el("home-stock-sub");
    const stripNode = el("home-stock-holdings-strip");

    if (valNode) {
      valNode.innerHTML = d.has_holdings
        ? `<strong>${fmtKes(sum.total_value_kes, 0)}</strong> <span class="ks-dim mono">($${fmtNum(sum.total_value_usd, 0)})</span>`
        : `<span class="ks-dim">KES 0</span>`;
    }
    if (subNode) {
      if (!d.has_holdings) {
        subNode.innerHTML = `<span class="ks-dim">Add your Kenyan NSE stocks &amp; avg buy prices to track live returns, dividends &amp; market alpha</span>`;
      } else {
        const bmCmp =
          kpState.homeMode === "value"
            ? `Net Divs <strong class="ks-pos">${fmtKes(div.annual_net_kes, 0)}/yr</strong> (${fmtPct(div.yield_net_pct)})`
            : `vs ${esc(perf.benchmark_label)}: <strong class="${toneCls(perf.alpha_pct)}">${fmtPct(perf.alpha_pct, true)} alpha</strong>`;
        subNode.innerHTML = `
          <span class="${toneCls(sum.total_return_kes)} mono"><strong>${fmtSignedKes(sum.total_return_kes, 0)} (${fmtPct(sum.total_return_pct, true)})</strong></span>
          <span class="ks-dim">· Today <span class="${toneCls(sum.day_pnl_kes)} mono">${fmtSignedKes(sum.day_pnl_kes, 0)}</span> · ${bmCmp}</span>
        `;
      }
    }

    const mode = kpState.homeMode === "value" ? "value" : "return";
    const defaultHud = d.has_holdings
      ? mode === "value"
        ? `<span class="mono ks-dim">Solid = Portfolio Value (KES) · Dashed = Cost Basis (${fmtKes(sum.total_cost_kes, 0)})</span>`
        : `<span class="mono ks-dim">Solid = Your NSE Portfolio (${fmtPct(perf.twr_pct, true)}) · Dashed = ${esc(perf.benchmark_label)} (${fmtPct(perf.benchmark_return_pct, true)})</span>`
      : `<span class="mono ks-dim">Click "+ Add NSE Holding" to start automatic live tracking</span>`;

    renderPerformanceChartSvg("home-stock-chart-svg", d.has_holdings ? perf.series : [], {
      width: 640,
      height: 138,
      mode,
      benchmarkLabel: perf.benchmark_label,
      hudId: "home-stock-scrub-hud",
      defaultHudHtml: defaultHud,
    });

    if (stripNode) {
      if (!d.has_holdings) {
        stripNode.innerHTML = `<button type="button" class="btn-primary ks-btn-xs" id="home-btn-add-first">+ Add Your First NSE Stock Holding</button>`;
        el("home-btn-add-first")?.addEventListener("click", () => jumpToKenyaPortfolio());
      } else {
        stripNode.innerHTML = (d.holdings || [])
          .slice(0, 6)
          .map(
            (h) => `
            <button type="button" class="ks-home-pill" data-sym="${esc(h.symbol)}">
              <strong class="mono">${esc(h.symbol)}</strong>
              <span class="mono">${fmtNum(h.current_price_kes, 2)}</span>
              <span class="mono ${toneCls(h.unrealized_pnl_pct)}">${fmtPct(h.unrealized_pnl_pct, true)}</span>
            </button>`
          )
          .join("");
        stripNode.querySelectorAll(".ks-home-pill").forEach((btn) => {
          btn.addEventListener("click", () => {
            const sym = btn.getAttribute("data-sym");
            document.querySelector('.nav-btn[data-view="kenya-stocks"]')?.click();
            setTimeout(() => window.JervisKenyaStocks?.openCompanyDeepDive(sym), 60);
          });
        });
      }
    }
  }

  function jumpToKenyaPortfolio(prefillSymbol) {
    document.querySelector('.nav-btn[data-view="kenya-stocks"]')?.click();
    setTimeout(() => {
      document.querySelector('#ks-subtabs .seg-btn[data-ks-tab="portfolio"]')?.click();
      if (prefillSymbol && el("kp-add-symbol")) {
        el("kp-add-symbol").value = prefillSymbol;
        prefillBuyPriceForSymbol(prefillSymbol);
        el("kp-add-shares")?.focus();
      }
    }, 60);
  }

  // -------------------------------------------------------------------------
  // 2. Full Kenyan Stocks Portfolio Tab (Simply Wall St + IBKR + Snowball)
  // -------------------------------------------------------------------------
  async function loadPortfolio(refreshNews = false) {
    const url = `/api/kenya-stocks/portfolio?benchmark=${encodeURIComponent(kpState.benchmark)}&range=${encodeURIComponent(kpState.range)}&include_news=true&refresh_news=${refreshNews}`;
    const data = await req(url);
    kpState.portfolio = data;
    renderPortfolioTab(data);
    renderDiscoveryTab(data.discovery, data.has_holdings);
    renderHomeWidget(data);
  }

  async function prefillBuyPriceForSymbol(sym) {
    try {
      const c = await req(`/api/kenya-stocks/company/${encodeURIComponent(sym)}?include_news=false`);
      if (c && c.price_kes && el("kp-add-price")) {
        el("kp-add-price").value = c.price_kes;
      }
    } catch (_) {}
  }

  async function populatePortfolioSymbolDropdown() {
    const sel = el("kp-add-symbol");
    const master = el("ks-active-symbol");
    if (!sel) return;
    if (master && master.options.length > 1 && sel.options.length !== master.options.length) {
      const prev = sel.value || "SCOM";
      sel.innerHTML = master.innerHTML;
      sel.value = prev;
      return;
    }
    if (sel.options.length <= 1) {
      try {
        const res = await req("/api/kenya-stocks/symbols");
        const list = (res.symbols || []).slice().sort((a, b) => a.symbol.localeCompare(b.symbol));
        if (list.length > 0) {
          const prev = sel.value || "SCOM";
          sel.innerHTML = list
            .map((r) => `<option value="${esc(r.symbol)}">${esc(r.symbol)} — ${esc(r.name)} (${esc(r.sector)})${r.is_ipo ? " [IPO]" : ""}</option>`)
            .join("");
          sel.value = [...sel.options].some((o) => o.value === prev) ? prev : list[0].symbol;
        }
      } catch (_) {}
    }
  }

  function renderPortfolioTab(d) {
    populatePortfolioSymbolDropdown();
    const root = el("kp-dashboard-content");
    if (!root || !d) return;
    const sum = d.summary || {};
    const val = d.valuation || {};
    const perf = d.performance || {};
    const risk = perf.risk || {};
    const div = d.dividends || {};
    const disc = d.diversification || {};
    const sf = d.snowflake || {};
    const holdings = d.holdings || [];

    // Benchmark selector options
    const bmOpts = (perf.available_benchmarks || [])
      .map((b) => `<option value="${esc(b.id)}" ${b.id === kpState.benchmark ? "selected" : ""}>vs ${esc(b.label)}</option>`)
      .join("");

    // Alerts
    const alertsHtml = (d.alerts || [])
      .map((a) => {
        const cls = a.tone === "pos" ? "ks-pos-box" : a.tone === "neg" ? "ks-neg-box" : a.tone === "warn" ? "ks-warn-box" : "";
        return `<div class="ks-thesis-block ${cls}"><strong>${esc(a.title)}</strong><div class="ks-dim" style="margin-top:2px">${esc(a.detail)}</div></div>`;
      })
      .join("");

    // Holdings Table
    const holdingsRows = holdings.length
      ? holdings
          .map(
            (h) => `
          <tr>
            <td>
              <button type="button" class="ks-ticker-chip kp-open-dd" data-sym="${esc(h.symbol)}">${esc(h.symbol)}</button>
              <div class="ks-subcell">${esc(h.name)}</div>
            </td>
            <td class="mono num">${fmtNum(h.shares, 0)}</td>
            <td class="mono num">${fmtNum(h.avg_buy_price_kes, 2)}</td>
            <td class="mono num"><strong>${fmtNum(h.current_price_kes, 2)}</strong><div class="ks-subcell ${toneCls(h.day_change_pct)}">${fmtPct(h.day_change_pct, true)}</div></td>
            <td class="mono num"><strong>${fmtKes(h.market_value_kes, 0)}</strong><div class="ks-subcell">${fmtPct(h.weight_pct)} wt</div></td>
            <td class="mono num ${toneCls(h.unrealized_pnl_kes)}"><strong>${fmtSignedKes(h.unrealized_pnl_kes, 0)}</strong><div class="ks-subcell">${fmtPct(h.unrealized_pnl_pct, true)}</div></td>
            <td class="mono num"><strong>${fmtNum(h.fair_value_per_share_kes, 2)}</strong><div class="ks-subcell ${toneCls(h.margin_of_safety_pct)}">${fmtPct(h.margin_of_safety_pct, true)} MoS</div></td>
            <td class="mono num"><span class="ks-badge ${h.snowflake.tone === "pos" ? "ks-badge-pos" : h.snowflake.tone === "neg" ? "ks-badge-neg" : "ks-badge-warn"}">${h.snowflake.total}/30</span></td>
            <td class="mono num ks-pos"><strong>${fmtKes(h.annual_div_net_kes, 0)}</strong><div class="ks-subcell">YoC ${fmtPct(h.yield_on_cost_net_pct)}</div></td>
            <td>
              <div style="display:flex;gap:4px;flex-wrap:wrap">
                <button type="button" class="btn-secondary ks-btn-xs kp-btn-edit" data-id="${esc(h.holding_id)}" data-sym="${esc(h.symbol)}" data-shares="${h.shares}" data-avg="${h.avg_buy_price_kes}">Edit</button>
                <button type="button" class="btn-secondary ks-btn-xs kp-btn-sell" data-sym="${esc(h.symbol)}" data-shares="${h.shares}" data-px="${h.current_price_kes}">Sell</button>
                <button type="button" class="btn-secondary ks-btn-xs kp-btn-div" data-sym="${esc(h.symbol)}" data-div="${h.annual_div_gross_kes}">+Div</button>
                <button type="button" class="btn-secondary ks-btn-xs kp-btn-del" data-id="${esc(h.holding_id)}" title="Delete holding">✕</button>
              </div>
            </td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="10" class="ks-empty">No Kenyan stock holdings added yet. Use the "+ Add / Buy NSE Stock" bar above to enter your shares and average buy price.</td></tr>`;

    // 12-Month Forward Dividend Bar Chart
    const cal = div.monthly_calendar || [];
    const maxMoDiv = Math.max(1, ...cal.map((m) => Number(m.net_kes || 0)));
    const divBarsHtml = cal
      .map((m) => {
        const hPct = Math.round((Number(m.net_kes || 0) / maxMoDiv) * 100);
        const payers = (m.payers || []).map((p) => `${p.symbol} (${fmtKes(p.net_kes, 0)})`).join(", ");
        return `
          <div class="kp-div-col" title="${esc(m.label)}: ${fmtKes(m.net_kes, 0)} net ${payers ? `· ${esc(payers)}` : ""}">
            <div class="kp-div-val mono">${m.net_kes > 0 ? `${(m.net_kes / 1000).toFixed(1)}k` : ""}</div>
            <div class="kp-div-track"><div class="kp-div-fill" style="height:${hPct}%"></div></div>
            <div class="kp-div-lbl mono">${esc(m.label)}</div>
          </div>`;
      })
      .join("");

    const divContribHtml = (div.contributors || []).length
      ? (div.contributors || [])
          .map(
            (c) => `
          <tr>
            <td><strong>${esc(c.symbol)}</strong> <span class="ks-dim">${esc(c.name)}</span></td>
            <td class="mono num ks-pos"><strong>${fmtKes(c.annual_net_kes, 0)}</strong></td>
            <td class="mono num">${fmtPct(c.share_of_income_pct)}</td>
            <td class="mono num">${fmtPct(c.div_yield_net_pct)}</td>
            <td class="mono num ks-pos">${fmtPct(c.yield_on_cost_net_pct)}</td>
            <td class="mono num">${fmtPct(c.payout_ratio_pct)}</td>
            <td><span class="ks-pill">${esc(c.safety)}</span></td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="7" class="ks-empty">Add dividend-paying NSE stocks to see your income breakdown &amp; safety checks.</td></tr>`;

    // Sector Allocation & Rebalancer
    const sectorHtml = (disc.sectors || []).length
      ? (disc.sectors || [])
          .map(
            (s) => `
          <div class="ks-pillar-row">
            <div class="ks-pillar-top"><span><strong>${esc(s.sector)}</strong> (${s.symbols.join(", ")})</span><strong class="mono">${fmtPct(s.weight_pct)} · ${fmtKes(s.value_kes, 0)}</strong></div>
            <div class="ks-bar-track"><div class="ks-bar-fill" style="width:${Math.min(100, s.weight_pct).toFixed(0)}%"></div></div>
          </div>`
          )
          .join("")
      : `<div class="ks-empty">Sector weights will appear once you add holdings.</div>`;

    const rebalHtml = (disc.rebalance || []).length
      ? (disc.rebalance || [])
          .map(
            (r) => `
          <tr>
            <td class="mono"><strong>${esc(r.symbol)}</strong></td>
            <td class="mono num">${fmtPct(r.current_weight_pct)}</td>
            <td class="mono num">${fmtPct(r.target_weight_pct)}</td>
            <td class="mono num ${toneCls(-r.drift_pct)}">${fmtPct(r.drift_pct, true)}</td>
            <td><span class="ks-badge ${r.action === "BUY" ? "ks-badge-pos" : r.action === "TRIM" ? "ks-badge-warn" : "ks-badge-muted"}">${esc(r.action)}</span></td>
            <td class="mono num">${r.action === "ON TARGET" ? "—" : `${fmtKes(r.amount_kes, 0)} (~${fmtInt(r.shares_est)} sh)`}</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="ks-empty">Add 2+ holdings to generate automatic rebalancing suggestions.</td></tr>`;

    // Holdings News
    const hNewsHtml = (d.holdings_news || []).length
      ? (d.holdings_news || [])
          .slice(0, 10)
          .map(
            (n) => `
          <div class="ks-news-item">
            <div class="ks-news-meta">
              ${(n.tickers || []).slice(0, 2).map((t) => `<span class="ks-ticker-chip">${esc(t)}</span>`).join("")}
              <span class="ks-pill">${esc(n.event_type || "MARKET")}</span>
              <span class="ks-dim">${esc(n.source)} · ${esc(String(n.published_at || "").slice(0, 16))}</span>
            </div>
            <div class="ks-news-title">${n.url ? `<a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)} ↗</a>` : esc(n.title)}</div>
            ${n.summary ? `<div class="ks-news-desc">${esc(n.summary)}</div>` : ""}
          </div>`
          )
          .join("")
      : `<div class="ks-empty">Add holdings to automatically track earnings, revenue &amp; dividend news for your owned NSE companies.</div>`;

    // Transaction History
    const txHtml = (d.transactions || []).length
      ? (d.transactions || [])
          .slice(0, 20)
          .map(
            (t) => `
          <tr>
            <td class="mono">${esc(t.tx_date)}</td>
            <td><span class="ks-badge ${t.tx_type === "BUY" ? "ks-badge-pos" : t.tx_type === "SELL" ? "ks-badge-warn" : "ks-badge-muted"}">${esc(t.tx_type)}</span></td>
            <td class="mono"><strong>${esc(t.symbol)}</strong></td>
            <td class="mono num">${t.shares ? fmtNum(t.shares, 0) : "—"}</td>
            <td class="mono num">${t.price_kes ? fmtNum(t.price_kes, 2) : "—"}</td>
            <td class="mono num">${fmtKes(t.fee_kes, 2)}</td>
            <td class="mono num"><strong>${fmtKes(t.amount_kes, 2)}</strong></td>
            <td class="mono num ${toneCls(t.realized_pnl_kes)}">${t.realized_pnl_kes ? fmtSignedKes(t.realized_pnl_kes, 2) : "—"}</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="8" class="ks-empty">No transactions recorded yet.</td></tr>`;

    root.innerHTML = `
      <!-- Top Portfolio KPI Ribbon -->
      <div class="ks-hero-kpis">
        <div class="ks-kpi">
          <div class="ks-kpi-lbl">Portfolio Value</div>
          <div class="ks-kpi-val mono">${fmtKes(sum.total_value_kes, 0)}</div>
          <div class="ks-kpi-sub mono">$${fmtNum(sum.total_value_usd, 0)} · Cost ${fmtKes(sum.total_cost_kes, 0)}</div>
        </div>
        <div class="ks-kpi">
          <div class="ks-kpi-lbl">Total Return (Cap + Divs)</div>
          <div class="ks-kpi-val mono ${toneCls(sum.total_return_kes)}">${fmtSignedKes(sum.total_return_kes, 0)}</div>
          <div class="ks-kpi-sub mono ${toneCls(sum.total_return_pct)}">${fmtPct(sum.total_return_pct, true)} · Today ${fmtSignedKes(sum.day_pnl_kes, 0)}</div>
        </div>
        <div class="ks-kpi">
          <div class="ks-kpi-lbl">TWR vs ${esc(perf.benchmark)} Alpha</div>
          <div class="ks-kpi-val mono ${toneCls(perf.alpha_pct)}">${fmtPct(perf.alpha_pct, true)}</div>
          <div class="ks-kpi-sub mono">TWR ${fmtPct(perf.twr_pct, true)} · XIRR ${sum.xirr_pct != null ? fmtPct(sum.xirr_pct, true) : "—"}</div>
        </div>
        <div class="ks-kpi">
          <div class="ks-kpi-lbl">One Portfolio Fair Value</div>
          <div class="ks-kpi-val mono ks-pos">${fmtKes(val.portfolio_fair_value_kes, 0)}</div>
          <div class="ks-kpi-sub mono ${toneCls(val.margin_of_safety_pct)}">${esc(val.verdict)} (${fmtPct(val.margin_of_safety_pct, true)} MoS)</div>
        </div>
        <div class="ks-kpi">
          <div class="ks-kpi-lbl">Net Annual Dividends</div>
          <div class="ks-kpi-val mono ks-pos">${fmtKes(div.annual_net_kes, 0)}</div>
          <div class="ks-kpi-sub mono">${fmtKes(div.monthly_avg_net_kes, 0)}/mo · YoC ${fmtPct(div.yield_on_cost_net_pct)}</div>
        </div>
      </div>

      <!-- Benchmark Performance Chart + Simply Wall St Portfolio Snowflake -->
      <div class="ks-hero-grid">
        <div class="ks-card">
          <div class="ks-card-head">
            <h3>Performance vs Market Benchmark (IBKR / Simply Wall St Style)</h3>
            <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center">
              <select id="kp-bm-select" class="ks-select" style="min-height:28px;font-size:11.5px">${bmOpts}</select>
              <div class="seg-group" id="kp-range-pills">
                ${["1M", "3M", "6M", "YTD", "1Y", "ALL"]
                  .map((rk) => `<button type="button" class="seg-btn ${kpState.range === rk ? "active" : ""}" data-rk="${rk}">${rk}</button>`)
                  .join("")}
              </div>
              <div class="seg-group" id="kp-cmode-pills">
                <button type="button" class="seg-btn ${kpState.chartMode === "return" ? "active" : ""}" data-cm="return">% vs Market</button>
                <button type="button" class="seg-btn ${kpState.chartMode === "value" ? "active" : ""}" data-cm="value">KES Value</button>
              </div>
            </div>
          </div>
          <div id="kp-chart-hud" class="ks-dim mono" style="margin-bottom:6px;min-height:16px"></div>
          <svg id="kp-perf-svg" style="width:100%;height:190px;display:block"></svg>
          <div class="ks-metric-grid" style="margin-top:10px">
            <div class="ks-m"><span class="ks-m-k">Portfolio Beta</span><strong class="ks-m-v mono">${fmtNum(risk.beta, 2)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Annual Volatility</span><strong class="ks-m-v mono">${fmtPct(risk.annual_volatility_pct)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Sharpe / Sortino</span><strong class="ks-m-v mono">${fmtNum(risk.sharpe_ratio, 2)} / ${fmtNum(risk.sortino_ratio, 2)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Max Drawdown</span><strong class="ks-m-v mono ks-neg">-${fmtPct(risk.max_drawdown_pct)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Up / Down Capture</span><strong class="ks-m-v mono">${fmtNum(risk.upside_capture_pct, 0)}% / ${fmtNum(risk.downside_capture_pct, 0)}%</strong></div>
            <div class="ks-m"><span class="ks-m-k">Diversification</span><strong class="ks-m-v mono">${disc.score}/100</strong></div>
          </div>
        </div>

        <div class="ks-card">
          <div class="ks-card-head">
            <h3>Portfolio Snowflake (Simply Wall St)</h3>
            <span class="ks-pill mono">${sf.total || 0}/30 · Wt P/E ${fmtNum(val.weighted_pe, 1)}x · ROE ${fmtPct(val.weighted_roe_pct)}</span>
          </div>
          ${renderSnowflakeSvg(sf, 200)}
          <div style="margin-top:10px">${alertsHtml}</div>
        </div>
      </div>

      <!-- Holdings Table -->
      <div class="ks-card">
        <div class="ks-card-head">
          <h3>My Kenyan Stock Holdings (${holdings.length}) · Auto-Tracked Live</h3>
          <div class="ks-dim mono">Realized P&amp;L: <strong class="${toneCls(sum.realized_pnl_kes)}">${fmtSignedKes(sum.realized_pnl_kes, 0)}</strong> · Logged Divs: <strong class="ks-pos">${fmtKes(sum.received_dividends_kes, 0)}</strong> · 0% NSE CGT</div>
        </div>
        <div class="table-wrap">
          <table class="data-table ks-table">
            <thead>
              <tr>
                <th>Stock</th><th class="num">Shares</th><th class="num">Avg Buy</th><th class="num">Live Price</th>
                <th class="num">Value &amp; Wt</th><th class="num">Unrealized P&amp;L</th><th class="num">Fair Value</th>
                <th class="num">Snowflake</th><th class="num">Net Div/Yr</th><th>Actions</th>
              </tr>
            </thead>
            <tbody>${holdingsRows}</tbody>
          </table>
        </div>
      </div>

      <!-- Deep Dividend Analysis & 12-Month NSE Dividend Calendar -->
      <div class="ks-grid-2">
        <div class="ks-card">
          <div class="ks-card-head">
            <h3>12-Month NSE Dividend Calendar (Net after ${div.wht_rate_pct}% WHT)</h3>
            <span class="ks-pill mono">${fmtKes(div.annual_net_kes, 0)}/yr · ${fmtPct(div.spread_vs_tbill_net_pct, true)} vs T-Bill</span>
          </div>
          <div class="kp-goal-box">
            <div class="ks-pillar-top">
              <span>Passive Income Goal: <strong class="mono">${fmtKes(div.monthly_avg_net_kes, 0)} / ${fmtKes(div.monthly_goal_kes, 0)}</strong> per month</span>
              <strong class="mono ks-pos">${fmtPct(div.goal_progress_pct)}</strong>
            </div>
            <div class="ks-bar-track"><div class="ks-bar-fill" style="width:${div.goal_progress_pct}%"></div></div>
            <div style="display:flex;gap:8px;align-items:center;margin-top:8px;flex-wrap:wrap">
              <input type="number" id="kp-goal-input" class="ks-input" style="max-width:150px;min-width:120px" value="${div.monthly_goal_kes}" step="5000" />
              <label class="ks-check"><input type="checkbox" id="kp-wht-res" ${d.settings.resident_wht ? "checked" : ""} /> Resident 5% WHT</label>
              <button type="button" id="kp-btn-save-settings" class="btn-secondary ks-btn-xs">Save Goal</button>
            </div>
          </div>
          <div class="kp-div-chart">${divBarsHtml}</div>
        </div>

        <div class="ks-card">
          <div class="ks-card-head">
            <h3>Dividend Contributors &amp; Safety Checks</h3>
            <span class="ks-dim">Yield on Cost (YoC) + Payout Safety</span>
          </div>
          <div class="table-wrap">
            <table class="data-table ks-table">
              <thead>
                <tr><th>Stock</th><th class="num">Net/Yr</th><th class="num">Share</th><th class="num">Yield</th><th class="num">YoC</th><th class="num">Payout</th><th>Safety</th></tr>
              </thead>
              <tbody>${divContribHtml}</tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- Sector Allocation, Rebalancer & Owned Holdings News -->
      <div class="ks-grid-2">
        <div class="ks-card">
          <div class="ks-card-head"><h3>Sector Allocation &amp; Rebalancing Plan</h3><span class="ks-pill">Diversification ${disc.score}/100</span></div>
          <div class="ks-pillars" style="margin-bottom:12px">${sectorHtml}</div>
          <div class="table-wrap">
            <table class="data-table ks-table">
              <thead><tr><th>Stock</th><th class="num">Now</th><th class="num">Target</th><th class="num">Drift</th><th>Action</th><th class="num">Est Trade</th></tr></thead>
              <tbody>${rebalHtml}</tbody>
            </table>
          </div>
        </div>

        <div class="ks-card">
          <div class="ks-card-head">
            <h3>Updates &amp; Announcements for Your Holdings</h3>
            <button type="button" id="kp-btn-refresh-hnews" class="btn-secondary ks-btn-xs">↻ Refresh Live</button>
          </div>
          <div class="ks-news-list">${hNewsHtml}</div>
        </div>
      </div>

      <!-- Transaction Ledger -->
      <details class="ks-card ks-gloss-details">
        <summary class="ks-gloss-summary">Transaction &amp; Dividend Ledger (${(d.transactions || []).length} entries · Click to expand)</summary>
        <div class="table-wrap" style="margin-top:10px">
          <table class="data-table ks-table">
            <thead><tr><th>Date</th><th>Type</th><th>Stock</th><th class="num">Shares</th><th class="num">Price</th><th class="num">Fees/WHT</th><th class="num">Net Amount</th><th class="num">Realized P&amp;L</th></tr></thead>
            <tbody>${txHtml}</tbody>
          </table>
        </div>
      </details>
    `;

    // Render chart now that SVG is in DOM
    const defaultHud = d.has_holdings
      ? kpState.chartMode === "value"
        ? `Solid = Portfolio Value (${fmtKes(sum.total_value_kes, 0)}) · Dashed = Cost Basis (${fmtKes(sum.total_cost_kes, 0)})`
        : `Solid = Your Portfolio (${fmtPct(perf.twr_pct, true)}) · Dashed = ${perf.benchmark_label} (${fmtPct(perf.benchmark_return_pct, true)}) · Alpha ${fmtPct(perf.alpha_pct, true)}`
      : "Add your first Kenyan stock above to chart live equity & benchmark alpha.";

    renderPerformanceChartSvg("kp-perf-svg", d.has_holdings ? perf.series : [], {
      width: 640,
      height: 190,
      mode: kpState.chartMode,
      benchmarkLabel: perf.benchmark_label,
      hudId: "kp-chart-hud",
      defaultHudHtml: defaultHud,
    });

    // Wire dynamic listeners
    el("kp-bm-select")?.addEventListener("change", (e) => {
      kpState.benchmark = e.target.value;
      loadPortfolio(false);
    });
    document.querySelectorAll("#kp-range-pills .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        kpState.range = b.getAttribute("data-rk") || "6M";
        loadPortfolio(false);
      });
    });
    document.querySelectorAll("#kp-cmode-pills .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        kpState.chartMode = b.getAttribute("data-cm") || "return";
        renderPortfolioTab(kpState.portfolio);
      });
    });
    el("kp-btn-save-settings")?.addEventListener("click", async () => {
      await req("/api/kenya-stocks/portfolio/settings", {
        method: "PATCH",
        body: JSON.stringify({
          monthly_dividend_goal_kes: parseFloat(el("kp-goal-input")?.value || "25000"),
          resident_wht: !!el("kp-wht-res")?.checked,
          default_benchmark: kpState.benchmark,
        }),
      });
      await loadPortfolio(false);
    });
    el("kp-btn-refresh-hnews")?.addEventListener("click", () => loadPortfolio(true));

    root.querySelectorAll(".kp-open-dd").forEach((b) => {
      b.addEventListener("click", () => window.JervisKenyaStocks?.openCompanyDeepDive(b.getAttribute("data-sym")));
    });
    root.querySelectorAll(".kp-btn-del").forEach((b) => {
      b.addEventListener("click", async () => {
        const id = b.getAttribute("data-id");
        if (!id || !confirm("Remove this stock holding from your portfolio?")) return;
        await req(`/api/kenya-stocks/portfolio/holdings/${encodeURIComponent(id)}`, { method: "DELETE" });
        await loadPortfolio(false);
      });
    });
    root.querySelectorAll(".kp-btn-edit").forEach((b) => {
      b.addEventListener("click", async () => {
        const id = b.getAttribute("data-id");
        const sym = b.getAttribute("data-sym");
        const newSh = prompt(`Edit total shares for ${sym}:`, b.getAttribute("data-shares") || "");
        if (newSh === null) return;
        const newAvg = prompt(`Edit average buy price (KES) for ${sym}:`, b.getAttribute("data-avg") || "");
        if (newAvg === null) return;
        await req(`/api/kenya-stocks/portfolio/holdings/${encodeURIComponent(id)}`, {
          method: "PATCH",
          body: JSON.stringify({ shares: parseFloat(newSh), avg_buy_price_kes: parseFloat(newAvg) }),
        });
        await loadPortfolio(false);
      });
    });
    root.querySelectorAll(".kp-btn-sell").forEach((b) => {
      b.addEventListener("click", async () => {
        const sym = b.getAttribute("data-sym");
        const qty = prompt(`How many shares of ${sym} did you sell?`, b.getAttribute("data-shares") || "");
        if (qty === null) return;
        const px = prompt(`Sell price per share (KES) for ${sym}:`, b.getAttribute("data-px") || "");
        if (px === null) return;
        await req("/api/kenya-stocks/portfolio/sell", {
          method: "POST",
          body: JSON.stringify({ symbol: sym, shares: parseFloat(qty), sell_price_kes: parseFloat(px), include_nse_fees: true }),
        });
        await loadPortfolio(false);
      });
    });
    root.querySelectorAll(".kp-btn-div").forEach((b) => {
      b.addEventListener("click", async () => {
        const sym = b.getAttribute("data-sym");
        const amt = prompt(`Gross dividend received for ${sym} (KES — 5%/15% WHT auto-deducted):`, b.getAttribute("data-div") || "");
        if (amt === null || !parseFloat(amt)) return;
        await req("/api/kenya-stocks/portfolio/dividend", {
          method: "POST",
          body: JSON.stringify({ symbol: sym, gross_amount_kes: parseFloat(amt) }),
        });
        await loadPortfolio(false);
      });
    });
  }

  // -------------------------------------------------------------------------
  // 3. Stock Discovery & Opportunity Radar ("What Stock to Look Into Next")
  // -------------------------------------------------------------------------
  function renderDiscoveryTab(discovery, hasHoldings) {
    const box = el("kp-discovery-content");
    if (!box || !discovery) return;
    const picks = discovery.picks || [];
    box.innerHTML = `
      <div class="ks-card" style="border-color:var(--pos-border)">
        <div class="ks-card-head">
          <h3>Stock Discovery &amp; Opportunity Radar — What to Look Into Next</h3>
          <span class="ks-badge ks-badge-pos">${picks.length} Ranked NSE Ideas</span>
        </div>
        <div class="ks-dim" style="line-height:1.45">
          Automatically scans all NSE public companies (74+ &amp; auto-detected IPOs) for undervalued bargains, high future EPS/revenue compounding, T-Bill-beating dividends,
          ${hasHoldings ? "missing sectors that diversify YOUR portfolio, and stocks that fill empty months in YOUR dividend calendar." : "and top 30-check Simply Wall St Snowflake quality."}
        </div>
      </div>

      <div class="ks-grid-2">
        ${picks
          .map(
            (p) => `
          <div class="ks-card kp-disc-card">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
              <div>
                <div class="ks-ticker-line">
                  <strong class="mono" style="font-size:17px">${esc(p.symbol)}</strong>
                  <span class="ks-badge ${p.signal === "STRONG BUY IDEA" ? "ks-badge-pos" : "ks-badge-warn"}">${esc(p.signal)}</span>
                  <span class="ks-pill mono">Conviction ${p.conviction_score}/100</span>
                </div>
                <div style="font-weight:600;margin-top:3px">${esc(p.name)} <span class="ks-dim">· ${esc(p.sector)}</span></div>
              </div>
              <div class="ks-badge ${p.snowflake_total >= 20 ? "ks-badge-pos" : "ks-badge-warn"} mono">❄ ${p.snowflake_total}/30</div>
            </div>

            <div style="display:flex;gap:5px;flex-wrap:wrap;margin:8px 0">
              ${(p.tags || []).map((t) => `<span class="ks-pill">${esc(t)}</span>`).join("")}
            </div>

            <div class="ks-metric-grid" style="margin-bottom:8px">
              <div class="ks-m"><span class="ks-m-k">Spot → Fair Value</span><strong class="ks-m-v mono">${fmtNum(p.price_kes, 2)} → <span class="ks-pos">${fmtNum(p.fair_value_kes, 2)}</span></strong></div>
              <div class="ks-m"><span class="ks-m-k">Margin of Safety</span><strong class="ks-m-v mono ${toneCls(p.margin_of_safety_pct)}">${fmtPct(p.margin_of_safety_pct, true)}</strong></div>
              <div class="ks-m"><span class="ks-m-k">5Y Base Target</span><strong class="ks-m-v mono">${fmtKes(p.target_5y_base_kes, 2)} (${fmtPct(p.cagr_5y_total_pct, true)})</strong></div>
              <div class="ks-m"><span class="ks-m-k">Net Div / ROE</span><strong class="ks-m-v mono">${fmtPct(p.div_yield_net_pct)} / ${fmtPct(p.roe_pct)}</strong></div>
            </div>

            <div class="ks-thesis-block ks-pos-box" style="margin-bottom:8px"><strong>Why Look Into ${esc(p.symbol)}:</strong> ${esc(p.why_look_into)}</div>

            <div style="display:flex;gap:8px;flex-wrap:wrap">
              <button type="button" class="btn-primary ks-btn-xs kp-disc-analyze" data-sym="${esc(p.symbol)}">1-Click Deep Dive →</button>
              <button type="button" class="btn-secondary ks-btn-xs kp-disc-buy" data-sym="${esc(p.symbol)}">+ Add to My Portfolio</button>
            </div>
          </div>`
          )
          .join("")}
      </div>
    `;

    box.querySelectorAll(".kp-disc-analyze").forEach((b) => {
      b.addEventListener("click", () => window.JervisKenyaStocks?.openCompanyDeepDive(b.getAttribute("data-sym")));
    });
    box.querySelectorAll(".kp-disc-buy").forEach((b) => {
      b.addEventListener("click", () => jumpToKenyaPortfolio(b.getAttribute("data-sym")));
    });
  }

  // -------------------------------------------------------------------------
  // Boot & Static Control Wiring
  // -------------------------------------------------------------------------
  function bindStaticEvents() {
    if (kpState.initialized) return;
    kpState.initialized = true;

    // Homepage widget controls
    document.querySelectorAll("#home-stock-mode-group .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        document.querySelectorAll("#home-stock-mode-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        kpState.homeMode = b.getAttribute("data-hmode") || "value";
        refreshHomeWidget();
      });
    });
    el("btn-home-open-kport")?.addEventListener("click", () => jumpToKenyaPortfolio());
    el("btn-home-add-kholding")?.addEventListener("click", () => jumpToKenyaPortfolio("SCOM"));

    // Portfolio Add/Buy form
    el("kp-add-symbol")?.addEventListener("change", (e) => prefillBuyPriceForSymbol(e.target.value));
    el("kp-add-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const sym = el("kp-add-symbol")?.value || "SCOM";
      const shares = parseFloat(el("kp-add-shares")?.value || "0");
      const avgPx = parseFloat(el("kp-add-price")?.value || "0");
      const dt = el("kp-add-date")?.value || "";
      const incFees = !!el("kp-add-fees")?.checked;
      const mode = el("kp-add-mode")?.value || "buy";
      if (shares <= 0 || avgPx <= 0) {
        alert("Please enter positive Shares and Average Buy Price (KES).");
        return;
      }
      try {
        await req("/api/kenya-stocks/portfolio/holdings", {
          method: "POST",
          body: JSON.stringify({
            symbol: sym,
            shares,
            avg_buy_price_kes: avgPx,
            purchase_date: dt || null,
            include_nse_fees: incFees,
            mode,
          }),
        });
        if (el("kp-add-shares")) el("kp-add-shares").value = "";
        await loadPortfolio(false);
      } catch (err) {
        alert(err.message || "Failed to save holding");
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindStaticEvents();
    refreshHomeWidget();
    // Auto-refresh homepage stock portfolio live prices every 45s while visible
    setInterval(() => {
      const dash = el("view-dashboard");
      if (dash && dash.classList.contains("active")) refreshHomeWidget();
    }, 45_000);
  });

  window.JervisKenyaPortfolio = {
    loadPortfolio,
    refreshHomeWidget,
    jumpToKenyaPortfolio,
    renderSnowflakeSvg,
  };
})();
