/* Kenyan Stocks Research & Valuation Workstation (NSE 1000x Suite)
 * 1-Click Fundamentals, 26 1000x Ratios, Kenya Bank KPIs, Triangulated Fair Value,
 * Multi-Horizon Bear/Base/Bull Predictor (Q+1 / 1Y / 3Y / 5Y / 10Y),
 * 3-Stock Side-by-Side Comparison, Live Company News & NSE Corporate Announcements,
 * KES Compound Wealth Calculator vs CBK T-Bill/MMF, and Exact 2026 NSE Fee Calculator.
 */
(function () {
  "use strict";

  const ksState = {
    initialized: false,
    tab: "screener",
    symbol: "SCOM",
    screener: null,
    company: null,
    projection: null,
    compare: null,
    marketNews: null,
    compound: null,
    fees: null,
    filters: {
      sector: "ALL",
      sortBy: "score",
      undervaluedOnly: false,
      beatTbillOnly: false,
      iposOnly: false,
      search: "",
    },
    newsFilter: {
      symbol: "ALL",
      eventType: "ALL",
    },
    compareSymbols: ["SCOM", "EQTY", "KCB"],
    projHorizon: 5.0,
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
    return Number(v).toLocaleString("en-KE", {
      minimumFractionDigits: d,
      maximumFractionDigits: d,
    });
  }

  function fmtInt(v) {
    if (v == null || Number.isNaN(Number(v))) return "—";
    return Math.round(Number(v)).toLocaleString("en-KE");
  }

  function fmtPct(v, showSign = false) {
    if (v == null || Number.isNaN(Number(v))) return "N/A";
    const n = Number(v);
    const sign = showSign && n > 0 ? "+" : "";
    return `${sign}${n.toFixed(1)}%`;
  }

  function fmtX(v) {
    if (v == null || Number.isNaN(Number(v))) return "N/A";
    return `${Number(v).toFixed(2)}x`;
  }

  function fmtKes(v, d = 2) {
    if (v == null || Number.isNaN(Number(v))) return "N/A";
    return `KES ${fmtNum(v, d)}`;
  }

  function toneClass(v) {
    if (v == null || Number.isNaN(Number(v))) return "ks-muted";
    return Number(v) > 0 ? "ks-pos" : Number(v) < 0 ? "ks-neg" : "ks-muted";
  }

  function verdictBadge(verdict, tone) {
    const cls = tone === "pos" ? "ks-badge-pos" : tone === "neg" ? "ks-badge-neg" : "ks-badge-warn";
    return `<span class="ks-badge ${cls}">${esc(verdict)}</span>`;
  }

  function ipoBadge(item) {
    if (!item || !item.is_ipo) return "";
    const tag = item.is_auto_discovered_ipo ? "AUTO IPO" : `IPO ${item.ipo_year || 2026}`;
    return ` <span class="ks-badge ks-badge-warn" style="font-size:10px;padding:1px 5px">${esc(tag)}</span>`;
  }

  function sentBadge(sent) {
    const s = String(sent || "NEUTRAL").toUpperCase();
    const cls = s === "BULLISH" ? "ks-badge-pos" : s === "BEARISH" ? "ks-badge-neg" : "ks-badge-muted";
    return `<span class="ks-badge ${cls}">${esc(s)}</span>`;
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

  function setStatus(msg) {
    const node = el("ks-status-line");
    if (node) node.textContent = msg;
  }

  // -------------------------------------------------------------------------
  // Render Macro Header Strip & Global Stock Selector
  // -------------------------------------------------------------------------
  function renderMacroStrip(macro) {
    const box = el("ks-macro-strip");
    if (!box || !macro) return;
    const idxHtml = (macro.nse_indices || [])
      .slice(0, 3)
      .map(
        (ix) =>
          `<div class="ks-macro-pill"><span class="ks-dim">${esc(ix.symbol)}</span> <strong class="mono">${fmtNum(ix.value, 2)}</strong> <span class="${toneClass(ix.change_pct)} mono">${fmtPct(ix.change_pct, true)}</span></div>`
      )
      .join("");
    box.innerHTML = `
      ${idxHtml}
      <div class="ks-macro-pill"><span class="ks-dim">NSE Listed</span> <strong class="mono">${macro.covered_companies || 74}</strong> <span class="ks-muted mono">(${macro.ipo_count || 0} IPOs)</span></div>
      <div class="ks-macro-pill"><span class="ks-dim">364d T-Bill</span> <strong class="mono">${fmtNum(macro.tbill_364d_pct, 2)}%</strong> <span class="ks-muted mono">(${fmtNum(macro.tbill_364d_net_pct, 2)}% net)</span></div>
      <div class="ks-macro-pill"><span class="ks-dim">CBK CBR</span> <strong class="mono">${fmtNum(macro.cbk_cbr_pct, 2)}%</strong></div>
      <div class="ks-macro-pill"><span class="ks-dim">KE Tax Edge</span> <strong class="ks-pos mono">5% Div WHT · 0% CGT</strong></div>
      <div class="ks-macro-pill"><span class="ks-dim">USD/KES</span> <strong class="mono">${fmtNum(macro.usdkes, 2)}</strong></div>
    `;
  }

  function populateSymbolSelectors(rows) {
    const selects = [
      el("ks-active-symbol"),
      el("kp-add-symbol"),
      el("ks-cmp-1"),
      el("ks-cmp-2"),
      el("ks-cmp-3"),
      el("ks-news-sym-filter"),
    ].filter(Boolean);
    if (!rows || !rows.length) return;
    const sorted = [...rows].sort((a, b) => a.symbol.localeCompare(b.symbol));
    selects.forEach((sel) => {
      const prev = sel.value;
      const isNews = sel.id === "ks-news-sym-filter";
      const opts = isNews
        ? `<option value="ALL">All ${sorted.length} NSE Companies</option>` +
          sorted.map((r) => `<option value="${esc(r.symbol)}">${esc(r.symbol)} — ${esc(r.name)}${r.is_ipo ? " [IPO]" : ""}</option>`).join("")
        : sorted.map((r) => `<option value="${esc(r.symbol)}">${esc(r.symbol)} — ${esc(r.name)} (${esc(r.sector)})${r.is_ipo ? " [IPO]" : ""}</option>`).join("");
      sel.innerHTML = opts;
      if (prev && [...sel.options].some((o) => o.value === prev)) {
        sel.value = prev;
      }
    });
    if (el("ks-active-symbol")) el("ks-active-symbol").value = ksState.symbol;
    if (el("ks-cmp-1")) el("ks-cmp-1").value = ksState.compareSymbols[0];
    if (el("ks-cmp-2")) el("ks-cmp-2").value = ksState.compareSymbols[1];
    if (el("ks-cmp-3")) el("ks-cmp-3").value = ksState.compareSymbols[2];
  }

  // -------------------------------------------------------------------------
  // Tab 1: Screener & Fair Value Leaderboard
  // -------------------------------------------------------------------------
  async function loadScreener() {
    const f = ksState.filters;
    const params = new URLSearchParams({
      sector: f.sector,
      sort_by: f.sortBy,
      undervalued_only: String(f.undervaluedOnly),
      beat_tbill_only: String(f.beatTbillOnly),
      ipos_only: String(f.iposOnly),
      search: f.search,
    });
    setStatus("Loading all NSE listed companies, Fair Value rankings & IPOs…");
    const data = await req(`/api/kenya-stocks/screener?${params.toString()}`);
    ksState.screener = data;
    renderMacroStrip(data.macro);

    // Populate sector dropdown dynamically whenever new sectors appear
    const secSel = el("ks-sector-filter");
    if (secSel && Array.isArray(data.sectors) && secSel.options.length !== data.sectors.length) {
      secSel.innerHTML = data.sectors
        .map((s) => `<option value="${esc(s)}">${s === "ALL" ? "All NSE Sectors" : esc(s)}</option>`)
        .join("");
      secSel.value = f.sector;
    }
    if (f.sector === "ALL" && !f.undervaluedOnly && !f.beatTbillOnly && !f.iposOnly && !f.search) {
      populateSymbolSelectors(data.rows);
    }

    const sum = data.summary || {};
    const kpiBox = el("ks-screener-kpis");
    if (kpiBox) {
      kpiBox.innerHTML = `
        <div class="ks-kpi"><div class="ks-kpi-lbl">Covered NSE Securities</div><div class="ks-kpi-val mono">${sum.total_companies || data.count || 74}</div><div class="ks-kpi-sub">All NSE · ${sum.ipo_count ?? 0} New IPOs · Auto-Detect</div></div>
        <div class="ks-kpi"><div class="ks-kpi-lbl">Undervalued (MoS ≥10%)</div><div class="ks-kpi-val mono ks-pos">${sum.undervalued_count ?? 0}</div><div class="ks-kpi-sub">Discounted @ KES Ke</div></div>
        <div class="ks-kpi"><div class="ks-kpi-lbl">Beat 364d T-Bill (Div Only)</div><div class="ks-kpi-val mono ks-pos">${sum.beats_tbill_count ?? 0}</div><div class="ks-kpi-sub">&gt;7.65% Net Div Yield</div></div>
        <div class="ks-kpi"><div class="ks-kpi-lbl">Avg Net Div Yield</div><div class="ks-kpi-val mono">${fmtPct(sum.avg_div_yield_net_pct)}</div><div class="ks-kpi-sub">After 5% Resident WHT</div></div>
        <div class="ks-kpi"><div class="ks-kpi-lbl">Top Ranked Pick</div><div class="ks-kpi-val mono ks-accent">${esc(sum.top_pick || "—")}</div><div class="ks-kpi-sub">Click any row to analyze</div></div>
      `;
    }

    const tbody = el("ks-screener-tbody");
    if (tbody) {
      if (!data.rows || !data.rows.length) {
        tbody.innerHTML = `<tr><td colspan="14" class="ks-empty">No NSE stocks match your current filters.</td></tr>`;
      } else {
        tbody.innerHTML = data.rows
          .map(
            (r) => `
          <tr class="ks-click-row ${r.symbol === ksState.symbol ? "ks-row-active" : ""}" data-sym="${esc(r.symbol)}">
            <td><strong>${esc(r.symbol)}</strong>${ipoBadge(r)}<div class="ks-subcell">${esc(r.name)}</div></td>
            <td><span class="ks-pill">${esc(r.sector)}</span></td>
            <td class="mono num"><strong>${fmtNum(r.price_kes, 2)}</strong><div class="ks-subcell ${toneClass(r.change_pct)}">${fmtPct(r.change_pct, true)}</div></td>
            <td class="mono num"><strong>${fmtNum(r.fair_value_kes, 2)}</strong></td>
            <td class="mono num ${toneClass(r.margin_of_safety_pct)}"><strong>${fmtPct(r.margin_of_safety_pct, true)}</strong></td>
            <td>${verdictBadge(r.verdict, r.verdict_tone)}</td>
            <td class="mono num"><strong>${r.score}</strong> <span class="ks-dim">(${esc(r.grade)})</span></td>
            <td class="mono num">${fmtX(r.ttm_pe)}<div class="ks-subcell">Fwd ${fmtX(r.forward_pe)}</div></td>
            <td class="mono num">${fmtX(r.pb_ratio)}</td>
            <td class="mono num">${fmtPct(r.roe_pct)}</td>
            <td class="mono num ${r.beats_tbill ? "ks-pos" : ""}"><strong>${fmtPct(r.div_yield_net_pct)}</strong><div class="ks-subcell">${r.beats_tbill ? "Beats T-Bill" : `${fmtPct(r.spread_vs_tbill_net_pct, true)} vs TB`}</div></td>
            <td class="mono num ${toneClass(r.ntm_eps_growth_pct)}">${fmtPct(r.ntm_eps_growth_pct, true)}</td>
            <td class="mono num"><strong>${fmtNum(r.target_5y_base_kes, 2)}</strong><div class="ks-subcell ks-pos">${fmtPct(r.cagr_5y_total_pct, true)} CAGR</div></td>
            <td><button type="button" class="btn-secondary ks-btn-xs ks-analyze-row" data-sym="${esc(r.symbol)}">Analyze →</button></td>
          </tr>`
          )
          .join("");

        tbody.querySelectorAll("tr.ks-click-row").forEach((tr) => {
          tr.addEventListener("click", () => {
            const sym = tr.getAttribute("data-sym");
            if (sym) openCompanyDeepDive(sym);
          });
        });
      }
    }
    setStatus(`Loaded ${data.count} NSE companies · Click any stock for instant 1-click Fair Value, Ratios, Forecast & News.`);
  }

  // -------------------------------------------------------------------------
  // Tab 2: 1-Click Company Deep Dive (26 Ratios, Bank KPIs, Fair Value, News)
  // -------------------------------------------------------------------------
  async function openCompanyDeepDive(symbol, refreshNews = false) {
    ksState.symbol = String(symbol || "SCOM").toUpperCase();
    if (el("ks-active-symbol")) el("ks-active-symbol").value = ksState.symbol;
    switchTab("deepdive");
    await loadCompanyDeepDive(ksState.symbol, refreshNews);
  }

  async function loadCompanyDeepDive(symbol, refreshNews = false) {
    const sym = String(symbol || ksState.symbol || "SCOM").toUpperCase();
    ksState.symbol = sym;
    setStatus(`Analyzing ${sym} fundamentals, Fair Value models, multi-horizon targets & live news…`);
    const data = await req(`/api/kenya-stocks/company/${encodeURIComponent(sym)}?include_news=true&refresh_news=${refreshNews}`);
    ksState.company = data;
    renderMacroStrip(data.macro);
    renderDeepDive(data);
    // Sync predictor defaults and fee calculator price automatically!
    syncPredictorInputsFromCompany(data);
    if (el("ks-fee-price")) el("ks-fee-price").value = data.price_kes;
    setStatus(`${data.symbol} (${data.name}) analyzed · Fair Value ${fmtKes(data.fair_value.composite_kes)} (${data.fair_value.verdict}).`);
  }

  function renderDeepDive(c) {
    const root = el("ks-deepdive-content");
    if (!root || !c) return;
    const fv = c.fair_value || {};
    const sc = c.scorecard || {};
    const r = c.ratios || {};
    const bs = c.balance_sheet || {};
    const bk = c.bank_kpis;
    const news = c.news || {};
    const newsItems = news.items || [];
    const sentSum = news.sentiment_summary || {};
    const isBank = c.model_type === "bank";

    const pillarsHtml = (sc.pillars || [])
      .map((p) => {
        const pct = Math.min(100, Math.max(0, (p.score / p.max) * 100));
        return `
          <div class="ks-pillar-row">
            <div class="ks-pillar-top"><span>${esc(p.name)}</span><strong class="mono">${p.score}/${p.max}</strong></div>
            <div class="ks-bar-track"><div class="ks-bar-fill" style="width:${pct.toFixed(0)}%"></div></div>
          </div>`;
      })
      .join("");

    const modelsHtml = (fv.models || [])
      .map(
        (m) => `
      <tr>
        <td><strong>${esc(m.model)}</strong><div class="ks-subcell">${esc(m.detail)}</div></td>
        <td class="mono num">${fmtPct(m.weight_pct)}</td>
        <td class="mono num"><strong>${fmtKes(m.fair_value_kes)}</strong></td>
        <td class="mono num ${toneClass(m.upside_pct)}"><strong>${fmtPct(m.upside_pct, true)}</strong></td>
      </tr>`
      )
      .join("");

    const horizonHtml = (c.multi_horizon || [])
      .map(
        (h) => `
      <tr>
        <td><strong>${esc(h.horizon)}</strong></td>
        <td class="mono num"><div>${fmtKes(h.bear.price_kes)}</div><div class="ks-subcell ${toneClass(h.bear.total_cagr_pct)}">${fmtPct(h.bear.total_cagr_pct, true)} tot</div></td>
        <td class="mono num ks-col-base"><div><strong>${fmtKes(h.base.price_kes)}</strong></div><div class="ks-subcell ks-pos">${fmtPct(h.base.total_cagr_pct, true)} tot (+${fmtKes(h.base.cum_net_divs_kes)} div)</div></td>
        <td class="mono num"><div>${fmtKes(h.bull.price_kes)}</div><div class="ks-subcell ${toneClass(h.bull.total_cagr_pct)}">${fmtPct(h.bull.total_cagr_pct, true)} tot</div></td>
        <td class="mono num">${fmtKes(h.base.eps_kes)}</td>
      </tr>`
      )
      .join("");

    const bankKpiHtml = bk
      ? `
      <div class="ks-card">
        <div class="ks-card-head">
          <h3>Kenya Bank-Specific Health KPIs (CBK Regulated)</h3>
          <span class="ks-pill">CBK Min CAR: 10.5% · Industry NPL: 15.4%</span>
        </div>
        <div class="ks-metric-grid">
          <div class="ks-m"><span class="ks-m-k">Net Interest Margin (NIM)</span><strong class="ks-m-v mono">${fmtPct(bk.nim_pct)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">Cost-to-Income (CIR)</span><strong class="ks-m-v mono ${bk.cost_to_income_pct <= 48 ? "ks-pos" : "ks-warn"}">${fmtPct(bk.cost_to_income_pct)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">NPL Ratio (vs 15.4% Avg)</span><strong class="ks-m-v mono ${bk.npl_ratio_pct <= 12 ? "ks-pos" : bk.npl_ratio_pct <= 15.4 ? "ks-warn" : "ks-neg"}">${fmtPct(bk.npl_ratio_pct)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">Core Capital / RWA</span><strong class="ks-m-v mono ks-pos">${fmtPct(bk.core_capital_rwa_pct)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">Loan-to-Deposit (LDR)</span><strong class="ks-m-v mono">${fmtPct(bk.ldr_pct)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">Non-Funded Income %</span><strong class="ks-m-v mono">${fmtPct(bk.nfi_share_pct)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">Digital Transactions %</span><strong class="ks-m-v mono ks-pos">${fmtPct(bk.digital_tx_pct)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">Regional Subs PBT %</span><strong class="ks-m-v mono">${fmtPct(bk.subsidiary_pbt_pct)}</strong></div>
        </div>
      </div>`
      : "";

    const histRowsHtml = (c.history || [])
      .map(
        (h) => `
      <tr>
        <td class="mono"><strong>${esc(h.period)}</strong></td>
        <td class="mono num">${fmtNum(h.revenue_bn, 1)}B</td>
        <td class="mono num">${fmtNum(h.operating_profit_bn, 1)}B</td>
        <td class="mono num"><strong>${fmtNum(h.net_income_bn, 2)}B</strong></td>
        <td class="mono num">${fmtNum(h.eps, 2)}</td>
        <td class="mono num ks-pos">${fmtNum(h.dps, 2)}</td>
        <td class="mono num">${fmtNum(h.total_assets_bn, 1)}B</td>
        <td class="mono num">${fmtNum(h.total_liabilities_bn, 1)}B</td>
        <td class="mono num"><strong>${fmtNum(h.equity_bn, 1)}B</strong></td>
        <td class="mono num">${fmtNum(h.cash_bn, 1)}B</td>
        <td class="mono num">${fmtNum(h.total_debt_bn, 1)}B</td>
        <td class="mono num">${isBank ? "N/A" : `${fmtNum(h.fcf_bn, 1)}B`}</td>
      </tr>`
      )
      .join("");

    const companyNewsHtml = newsItems.length
      ? newsItems
          .map(
            (n) => `
          <div class="ks-news-item">
            <div class="ks-news-meta">
              <span class="ks-pill">${esc(n.event_type || "MARKET")}</span>
              ${sentBadge(n.sentiment)}
              <span class="ks-dim">${esc(n.source)} · ${esc(String(n.published_at || "").slice(0, 16))}</span>
              ${n.is_live ? `<span class="ks-live-dot">LIVE</span>` : `<span class="ks-dim">FILING</span>`}
            </div>
            <div class="ks-news-title">
              ${n.url ? `<a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)} ↗</a>` : esc(n.title)}
            </div>
            ${n.summary ? `<div class="ks-news-desc">${esc(n.summary)}</div>` : ""}
          </div>`
          )
          .join("")
      : `<div class="ks-empty">No news items yet. Click Refresh Live News to fetch latest NSE headlines.</div>`;

    const actionsHtml = (news.corporate_actions || []).length
      ? `<div class="ks-actions-banner"><strong>Upcoming / Recent Corporate Actions:</strong> ${(news.corporate_actions || [])
          .map((a) => `${esc(a.action)} (${esc(a.date)})`)
          .join(" · ")}</div>`
      : "";

    const glossaryHtml = (c.glossary || [])
      .map(
        (g) => `
      <div class="ks-gloss-item">
        <div class="ks-gloss-head"><strong>${esc(g.name)}</strong> <span class="ks-pill">${esc(g.category)}</span></div>
        <div class="ks-gloss-formula mono">${esc(g.formula)}</div>
        <div class="ks-gloss-body">${esc(g.kenya_guide)}</div>
      </div>`
      )
      .join("");

    root.innerHTML = `
      <!-- Hero Fair Value & Scorecard -->
      <div class="ks-hero-grid">
        <div class="ks-card ks-hero-main">
          <div class="ks-hero-top">
            <div>
              <div class="ks-ticker-line">
                <span class="ks-ticker-big mono">${esc(c.symbol)}</span>
                ${ipoBadge(c)}
                <span class="ks-pill">${esc(c.sector)}</span>
                <span class="ks-pill">${esc(c.reporting_cadence)}</span>
                ${verdictBadge(fv.verdict, fv.verdict_tone)}
              </div>
              <h2 class="ks-comp-name">${esc(c.name)}</h2>
              <div class="ks-dim">${esc(c.industry)} · ISIN ${esc(c.isin)} · Market Cap KES ${fmtNum(c.market_cap_bn, 1)}B · KES Ke ${fmtPct(c.cost_of_equity_pct)}</div>
            </div>
            <div class="ks-hero-actions">
              <button type="button" class="btn-primary" id="ks-dd-open-pred">Open Interactive Predictor →</button>
              <button type="button" class="btn-secondary" id="ks-dd-add-cmp">Compare vs Peers</button>
              <button type="button" class="btn-secondary" id="ks-dd-refresh-news">↻ Refresh News</button>
            </div>
          </div>

          <div class="ks-hero-kpis">
            <div class="ks-kpi"><div class="ks-kpi-lbl">Market Price</div><div class="ks-kpi-val mono">${fmtKes(c.price_kes)}</div><div class="ks-kpi-sub ${toneClass(c.quote.change_pct)}">${fmtPct(c.quote.change_pct, true)} today</div></div>
            <div class="ks-kpi"><div class="ks-kpi-lbl">Triangulated Fair Value</div><div class="ks-kpi-val mono ks-pos">${fmtKes(fv.composite_kes)}</div><div class="ks-kpi-sub ${toneClass(fv.upside_pct)}">${fmtPct(fv.upside_pct, true)} implied upside</div></div>
            <div class="ks-kpi"><div class="ks-kpi-lbl">Margin of Safety</div><div class="ks-kpi-val mono ${toneClass(fv.margin_of_safety_pct)}">${fmtPct(fv.margin_of_safety_pct, true)}</div><div class="ks-kpi-sub">20% MoS Buy Zone ≤ ${fmtKes(fv.buy_zone_kes)}</div></div>
            <div class="ks-kpi"><div class="ks-kpi-lbl">Net Div Yield (5% WHT)</div><div class="ks-kpi-val mono ${r.beats_tbill_on_div_alone ? "ks-pos" : ""}">${fmtPct(r.dividend_yield_net_resident_pct)}</div><div class="ks-kpi-sub">Gross ${fmtPct(r.dividend_yield_gross_pct)} · ${fmtPct(r.spread_vs_tbill_net_pct, true)} vs T-Bill</div></div>
          </div>
          <p class="ks-summary-txt">${esc(c.thesis.summary)}</p>
        </div>

        <div class="ks-card ks-score-card">
          <div class="ks-score-head">
            <div>
              <div class="ks-kpi-lbl">1000x Kenya Quality Score</div>
              <div class="ks-score-big mono">${sc.total}<span class="ks-dim">/100</span></div>
            </div>
            <div class="ks-grade-badge mono">${esc(sc.grade)}</div>
          </div>
          <div class="ks-pillars">${pillarsHtml}</div>
        </div>
      </div>

      <!-- Multi-Horizon Fair Value Forecast (Q+1, 1Y, 3Y, 5Y, 10Y) + Triangulated Models -->
      <div class="ks-grid-2">
        <div class="ks-card">
          <div class="ks-card-head">
            <h3>Auto-Calculated Future Price Forecast (Bear / Base / Bull)</h3>
            <span class="ks-dim">Includes 5% Resident WHT Net Dividends</span>
          </div>
          <div class="table-wrap">
            <table class="data-table ks-table">
              <thead>
                <tr><th>Horizon</th><th class="num">Bear Target</th><th class="num">Base Target</th><th class="num">Bull Target</th><th class="num">Base EPS</th></tr>
              </thead>
              <tbody>${horizonHtml}</tbody>
            </table>
          </div>
        </div>

        <div class="ks-card">
          <div class="ks-card-head">
            <h3>Triangulated Intrinsic Value Models</h3>
            <span class="ks-dim">Discounted @ KES Ke ${fmtPct(fv.cost_of_equity_pct)}</span>
          </div>
          <div class="table-wrap">
            <table class="data-table ks-table">
              <thead>
                <tr><th>Valuation Model</th><th class="num">Wt</th><th class="num">Fair Value</th><th class="num">Upside</th></tr>
              </thead>
              <tbody>${modelsHtml}</tbody>
            </table>
          </div>
        </div>
      </div>

      ${bankKpiHtml}

      <!-- All 26 1000x Stocks Ratios + Balance Sheet Health -->
      <div class="ks-grid-2">
        <div class="ks-card">
          <div class="ks-card-head"><h3>Valuation Multiples (1000x Core)</h3><span class="ks-pill">${isBank ? "Bank-Calibrated" : "Corporate"}</span></div>
          <div class="ks-metric-grid">
            <div class="ks-m"><span class="ks-m-k">TTM P/E</span><strong class="ks-m-v mono">${fmtX(r.ttm_pe)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Forward P/E (1Y)</span><strong class="ks-m-v mono">${fmtX(r.forward_pe)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">2-Year Forward P/E</span><strong class="ks-m-v mono">${fmtX(r.two_year_forward_pe)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">PEG Ratio</span><strong class="ks-m-v mono ${r.peg_ratio && r.peg_ratio < 1 ? "ks-pos" : ""}">${fmtNum(r.peg_ratio, 2)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Forward PEG</span><strong class="ks-m-v mono">${fmtNum(r.forward_peg, 2)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Price-to-Book (P/B)</span><strong class="ks-m-v mono">${fmtX(r.pb_ratio)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">TTM P/S</span><strong class="ks-m-v mono">${fmtX(r.ttm_ps)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Forward P/S</span><strong class="ks-m-v mono">${fmtX(r.forward_ps)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">EV / EBITDA</span><strong class="ks-m-v mono">${r.ev_ebitda != null ? fmtX(r.ev_ebitda) : "Excl. (Bank/Ins)"}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Book Value / Share</span><strong class="ks-m-v mono">${fmtKes(r.bvps_kes)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Earnings Yield</span><strong class="ks-m-v mono">${fmtPct(r.earnings_yield_pct)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">FCF Yield</span><strong class="ks-m-v mono">${r.fcf_yield_pct != null ? fmtPct(r.fcf_yield_pct) : "Excl. (Bank/Ins)"}</strong></div>
          </div>
        </div>

        <div class="ks-card">
          <div class="ks-card-head"><h3>Growth Stacks (1000x Accelerators)</h3><span class="ks-dim">Next: ${esc(c.estimates.next_period_label)}</span></div>
          <div class="ks-metric-grid">
            <div class="ks-m"><span class="ks-m-k">TTM EPS Growth</span><strong class="ks-m-v mono ${toneClass(r.ttm_eps_growth_pct)}">${fmtPct(r.ttm_eps_growth_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Next Year EPS Growth</span><strong class="ks-m-v mono ${toneClass(r.next_year_eps_growth_pct)}">${fmtPct(r.next_year_eps_growth_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">2Y Stack EPS Growth</span><strong class="ks-m-v mono ks-pos">${fmtPct(r.two_year_stack_eps_growth_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Next Period EPS YoY</span><strong class="ks-m-v mono ${toneClass(r.current_period_eps_growth_pct)}">${fmtPct(r.current_period_eps_growth_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Last Year EPS Growth</span><strong class="ks-m-v mono ${toneClass(r.last_year_eps_growth_pct)}">${fmtPct(r.last_year_eps_growth_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">NTM vs TTM EPS Δ</span><strong class="ks-m-v mono ${toneClass(r.ttm_vs_ntm_eps_growth_diff_pct)}">${fmtPct(r.ttm_vs_ntm_eps_growth_diff_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">TTM Rev Growth</span><strong class="ks-m-v mono ${toneClass(r.ttm_rev_growth_pct)}">${fmtPct(r.ttm_rev_growth_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Next Year Rev Growth</span><strong class="ks-m-v mono ${toneClass(r.next_year_rev_growth_pct)}">${fmtPct(r.next_year_rev_growth_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">2Y Stack Rev Growth</span><strong class="ks-m-v mono ks-pos">${fmtPct(r.two_year_stack_rev_growth_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Next Period Rev YoY</span><strong class="ks-m-v mono ${toneClass(r.current_period_rev_growth_pct)}">${fmtPct(r.current_period_rev_growth_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">3Y EPS CAGR</span><strong class="ks-m-v mono ${toneClass(r.eps_cagr_3y_pct)}">${fmtPct(r.eps_cagr_3y_pct, true)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">3Y Rev CAGR</span><strong class="ks-m-v mono ${toneClass(r.rev_cagr_3y_pct)}">${fmtPct(r.rev_cagr_3y_pct, true)}</strong></div>
          </div>
        </div>
      </div>

      <div class="ks-grid-2">
        <div class="ks-card">
          <div class="ks-card-head"><h3>Profitability, Returns &amp; Efficiency</h3></div>
          <div class="ks-metric-grid">
            <div class="ks-m"><span class="ks-m-k">Return on Equity (ROE)</span><strong class="ks-m-v mono ks-pos">${fmtPct(r.roe_pct)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Return on Assets (ROA)</span><strong class="ks-m-v mono">${fmtPct(r.roa_pct)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">ROIC (Non-Banks)</span><strong class="ks-m-v mono">${r.roic_pct != null ? fmtPct(r.roic_pct) : "Excl. (Bank/Ins)"}</strong></div>
            <div class="ks-m"><span class="ks-m-k">${isBank ? "NII / Total Income" : "Gross Margin"}</span><strong class="ks-m-v mono">${fmtPct(r.gross_margin_pct)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">${isBank ? "PBT Margin" : "Operating Margin"}</span><strong class="ks-m-v mono">${fmtPct(r.operating_margin_pct)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Net Profit Margin</span><strong class="ks-m-v mono">${fmtPct(r.net_margin_pct)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Trailing EPS</span><strong class="ks-m-v mono">${fmtKes(r.eps_kes)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Forward 1Y EPS</span><strong class="ks-m-v mono">${fmtKes(r.forward_eps_1y_kes)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Annual DPS</span><strong class="ks-m-v mono ks-pos">${fmtKes(r.dps_kes)}</strong></div>
          </div>
        </div>

        <div class="ks-card">
          <div class="ks-card-head"><h3>Balance Sheet, Liabilities &amp; Dividend Safety (${esc(bs.period)})</h3></div>
          <div class="ks-metric-grid">
            <div class="ks-m"><span class="ks-m-k">Total Assets</span><strong class="ks-m-v mono">KES ${fmtNum(bs.total_assets_bn, 1)}B</strong></div>
            <div class="ks-m"><span class="ks-m-k">Total Liabilities</span><strong class="ks-m-v mono">KES ${fmtNum(bs.total_liabilities_bn, 1)}B</strong></div>
            <div class="ks-m"><span class="ks-m-k">Shareholders' Equity</span><strong class="ks-m-v mono ks-pos">KES ${fmtNum(bs.equity_bn, 1)}B</strong></div>
            <div class="ks-m"><span class="ks-m-k">Cash &amp; Equivalents</span><strong class="ks-m-v mono">KES ${fmtNum(bs.cash_bn, 1)}B</strong></div>
            <div class="ks-m"><span class="ks-m-k">Total Debt</span><strong class="ks-m-v mono">KES ${fmtNum(bs.total_debt_bn, 1)}B</strong></div>
            <div class="ks-m"><span class="ks-m-k">Debt / Equity</span><strong class="ks-m-v mono">${fmtX(r.debt_to_equity)}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Current Ratio</span><strong class="ks-m-v mono">${r.current_ratio != null ? fmtX(r.current_ratio) : "Excl. (Bank/Ins)"}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Interest Coverage</span><strong class="ks-m-v mono">${r.interest_coverage != null ? fmtX(r.interest_coverage) : "Excl. (Bank/Ins)"}</strong></div>
            <div class="ks-m"><span class="ks-m-k">Dividend Payout Ratio</span><strong class="ks-m-v mono">${fmtPct(r.payout_ratio_pct)}</strong></div>
          </div>
        </div>
      </div>

      <!-- Company-Specific News, Earnings & Corporate Announcements -->
      <div class="ks-card">
        <div class="ks-card-head">
          <h3>${esc(c.symbol)} Company News, Revenue Releases &amp; Dividend Announcements</h3>
          <div class="ks-news-stats mono">
            ${sentBadge(sentSum.overall)}
            <span class="ks-pos">${sentSum.bullish || 0} Bullish</span> ·
            <span class="ks-muted">${sentSum.neutral || 0} Neutral</span> ·
            <span class="ks-neg">${sentSum.bearish || 0} Bearish</span>
          </div>
        </div>
        ${actionsHtml}
        <div class="ks-news-list">${companyNewsHtml}</div>
      </div>

      <!-- 5-Year Historical Financials Table -->
      <div class="ks-card">
        <div class="ks-card-head">
          <h3>5-Year Financial Performance &amp; Balance Sheet History (KES Billions; EPS/DPS in KES)</h3>
        </div>
        <div class="table-wrap">
          <table class="data-table ks-table">
            <thead>
              <tr>
                <th>Period</th><th class="num">Revenue</th><th class="num">${isBank ? "PBT" : "Op Profit"}</th>
                <th class="num">Net Profit</th><th class="num">EPS</th><th class="num">DPS</th>
                <th class="num">Assets</th><th class="num">Liabilities</th><th class="num">Equity</th>
                <th class="num">Cash</th><th class="num">Debt</th><th class="num">FCF</th>
              </tr>
            </thead>
            <tbody>${histRowsHtml}</tbody>
          </table>
        </div>
      </div>

      <!-- Thesis + Kenya vs US Tool Applicability -->
      <div class="ks-grid-2">
        <div class="ks-card">
          <div class="ks-card-head"><h3>Investment Thesis &amp; Kenya Risk Map</h3></div>
          <div class="ks-thesis-block"><strong>Economic Moat:</strong> ${esc(c.thesis.moat)}</div>
          <div class="ks-thesis-block ks-pos-box"><strong>Bull Case:</strong> ${esc(c.thesis.bull_case)}</div>
          <div class="ks-thesis-block ks-neg-box"><strong>Bear Case:</strong> ${esc(c.thesis.bear_case)}</div>
          <div class="ks-thesis-block ks-warn-box"><strong>Kenya-Specific Risks:</strong> ${esc(c.thesis.kenya_risks)}</div>
        </div>

        <div class="ks-card">
          <div class="ks-card-head"><h3>1000x Tools Applied vs Excluded for ${esc(c.symbol)} (NSE)</h3></div>
          <div class="ks-fit-title ks-pos">✓ Active Kenya-Adapted Models &amp; Metrics</div>
          <ul class="ks-fit-list">${(c.kenya_tool_fit.applicable || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
          <div class="ks-fit-title ks-warn" style="margin-top:10px">✕ Excluded / Adapted US-Only Tools</div>
          <ul class="ks-fit-list">${(c.kenya_tool_fit.excluded_us_tools || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
        </div>
      </div>

      <!-- Plain-English 1000x Kenya Metric Guide -->
      <details class="ks-card ks-gloss-details">
        <summary class="ks-gloss-summary">Plain-English 1000x Kenya Metric &amp; Formula Guide (Click to expand)</summary>
        <div class="ks-gloss-grid">${glossaryHtml}</div>
      </details>
    `;

    el("ks-dd-open-pred")?.addEventListener("click", () => {
      switchTab("predictor");
      runProjection();
    });
    el("ks-dd-add-cmp")?.addEventListener("click", () => {
      const peers = isBank ? ["EQTY", "KCB", "COOP"] : ["SCOM", "EABL", "EQTY"];
      const set = [c.symbol, ...peers.filter((p) => p !== c.symbol)].slice(0, 3);
      ksState.compareSymbols = set;
      if (el("ks-cmp-1")) el("ks-cmp-1").value = set[0];
      if (el("ks-cmp-2")) el("ks-cmp-2").value = set[1];
      if (el("ks-cmp-3")) el("ks-cmp-3").value = set[2];
      switchTab("compare");
      loadCompare();
    });
    el("ks-dd-refresh-news")?.addEventListener("click", () => loadCompanyDeepDive(c.symbol, true));
  }

  // -------------------------------------------------------------------------
  // Tab 3: Interactive Bear / Base / Bull Fair Value Predictor
  // -------------------------------------------------------------------------
  function syncPredictorInputsFromCompany(c) {
    if (!c || !c.default_projection_inputs) return;
    const d = c.default_projection_inputs;
    if (el("ks-proj-rev-g")) el("ks-proj-rev-g").value = d.rev_growth_pct;
    if (el("ks-proj-nm")) el("ks-proj-nm").value = d.net_margin_pct;
    if (el("ks-proj-mult")) el("ks-proj-mult").value = d.exit_multiple;
    if (el("ks-proj-mtype")) el("ks-proj-mtype").value = d.multiple_type || "PE";
    if (el("ks-proj-dilution")) el("ks-proj-dilution").value = d.share_change_pct || 0;
    if (el("ks-proj-payout")) el("ks-proj-payout").value = d.payout_ratio_pct;
    if (el("ks-proj-reinv")) el("ks-proj-reinv").checked = !!d.reinvest_dividends;
    if (el("ks-proj-wht")) el("ks-proj-wht").value = d.resident_wht ? "resident" : "nonresident";
  }

  async function runProjection() {
    const sym = ksState.symbol || "SCOM";
    const mtype = el("ks-proj-mtype")?.value || "PE";
    const payload = {
      symbol: sym,
      horizon_years: ksState.projHorizon,
      rev_growth_pct: parseFloat(el("ks-proj-rev-g")?.value || "10"),
      net_margin_pct: parseFloat(el("ks-proj-nm")?.value || "20"),
      exit_multiple: parseFloat(el("ks-proj-mult")?.value || "8"),
      multiple_type: mtype,
      share_change_pct: parseFloat(el("ks-proj-dilution")?.value || "0"),
      payout_ratio_pct: parseFloat(el("ks-proj-payout")?.value || "45"),
      reinvest_dividends: !!el("ks-proj-reinv")?.checked,
      resident_wht: (el("ks-proj-wht")?.value || "resident") === "resident",
    };
    setStatus(`Calculating Bear / Base / Bull ${payload.horizon_years}Y price projection for ${sym}…`);
    const data = await req("/api/kenya-stocks/project", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    ksState.projection = data;
    renderProjection(data);
    setStatus(`${sym} ${payload.horizon_years}Y Base Target: ${fmtKes(data.scenarios.base.target_price_kes)} (${fmtPct(data.scenarios.base.total_cagr_pct, true)} Total CAGR).`);
  }

  function renderProjection(p) {
    const box = el("ks-proj-results");
    if (!box || !p) return;
    const sc = p.scenarios || {};
    const cardsHtml = ["bear", "base", "bull"]
      .map((k) => {
        const s = sc[k];
        if (!s) return "";
        const cls = k === "bull" ? "ks-sc-bull" : k === "bear" ? "ks-sc-bear" : "ks-sc-base";
        return `
          <div class="ks-card ks-sc-card ${cls}">
            <div class="ks-sc-head">
              <strong>${esc(s.label)}</strong>
              <span class="ks-pill mono">${fmtPct(s.rev_growth_pct)} rev · ${fmtPct(s.net_margin_pct)} NM · ${fmtX(s.exit_multiple)}</span>
            </div>
            <div class="ks-sc-price mono">${fmtKes(s.target_price_kes)}</div>
            <div class="ks-sc-sub">
              <span class="${toneClass(s.price_upside_pct)} mono">Price ${fmtPct(s.price_upside_pct, true)}</span> ·
              <span class="${toneClass(s.total_cagr_pct)} mono"><strong>${fmtPct(s.total_cagr_pct, true)} Total CAGR</strong></span>
            </div>
            <div class="ks-sc-meta">
              <div>End EPS: <strong class="mono">${fmtKes(s.end_eps_kes)}</strong> · End Rev: <strong class="mono">KES ${fmtNum(s.end_revenue_bn, 1)}B</strong></div>
              <div>Cum Net Divs: <strong class="mono ks-pos">${fmtKes(s.cum_net_divs_kes)}</strong> · Total Value: <strong class="mono">${fmtKes(s.total_value_kes)}</strong></div>
              <div>vs 364d T-Bill (${fmtKes(s.tbill_equivalent_kes)}): <strong class="${s.beats_tbill ? "ks-pos" : "ks-neg"} mono">${fmtPct(s.alpha_vs_tbill_pct, true)} alpha</strong></div>
            </div>
          </div>`;
      })
      .join("");

    const baseYearly = (sc.base && sc.base.yearly) || [];
    const bearYearly = (sc.bear && sc.bear.yearly) || [];
    const bullYearly = (sc.bull && sc.bull.yearly) || [];
    const tableRows = baseYearly
      .map((by, i) => {
        const br = bearYearly[i] || by;
        const bl = bullYearly[i] || by;
        return `
        <tr>
          <td class="mono"><strong>${esc(by.year_label)}</strong></td>
          <td class="mono num">KES ${fmtNum(by.revenue_bn, 1)}B</td>
          <td class="mono num">${fmtKes(by.eps_kes)}</td>
          <td class="mono num ks-pos">${fmtKes(by.net_dps_kes)}</td>
          <td class="mono num">${fmtKes(br.price_kes)}</td>
          <td class="mono num ks-col-base"><strong>${fmtKes(by.price_kes)}</strong></td>
          <td class="mono num">${fmtKes(bl.price_kes)}</td>
          <td class="mono num"><strong>${fmtKes(by.total_value_kes)}</strong></td>
        </tr>`;
      })
      .join("");

    box.innerHTML = `
      <div class="ks-proj-banner">
        <strong>${esc(p.symbol)} — ${esc(p.name)}</strong>
        <span class="mono">Spot: ${fmtKes(p.current_price_kes)} · Intrinsic Fair Value: ${fmtKes(p.fair_value_kes)} · Horizon: ${p.inputs.horizon_years < 1 ? "Next Quarter (Q+1)" : `${p.inputs.horizon_years} Years`}</span>
      </div>
      <div class="ks-sc-grid">${cardsHtml}</div>
      <div class="ks-card">
        <div class="ks-card-head"><h3>Year-by-Year Fair Value Trajectory (${esc(p.symbol)})</h3></div>
        <div class="table-wrap">
          <table class="data-table ks-table">
            <thead>
              <tr>
                <th>Period</th><th class="num">Base Revenue</th><th class="num">Base EPS</th><th class="num">Net Div/Sh</th>
                <th class="num">Bear Price</th><th class="num">Base Price</th><th class="num">Bull Price</th><th class="num">Base Total Value</th>
              </tr>
            </thead>
            <tbody>${tableRows}</tbody>
          </table>
        </div>
      </div>
    `;
  }

  // -------------------------------------------------------------------------
  // Tab 4: 3-Stock Side-by-Side Comparison
  // -------------------------------------------------------------------------
  async function loadCompare() {
    const syms = [
      el("ks-cmp-1")?.value || ksState.compareSymbols[0],
      el("ks-cmp-2")?.value || ksState.compareSymbols[1],
      el("ks-cmp-3")?.value || ksState.compareSymbols[2],
    ].filter(Boolean);
    ksState.compareSymbols = syms;
    setStatus(`Comparing ${syms.join(" vs ")} across 25 1000x Kenya metrics…`);
    const data = await req(`/api/kenya-stocks/compare?symbols=${encodeURIComponent(syms.join(","))}`);
    ksState.compare = data;
    renderCompare(data);
    setStatus(`Comparison complete · Overall Metric Leader: ${data.overall_winner || "—"}.`);
  }

  function fmtCompareCell(val, fmt) {
    if (val == null) return "N/A";
    if (fmt === "kes") return fmtKes(val);
    if (fmt === "pct") return fmtPct(val);
    if (fmt === "x") return fmtX(val);
    if (fmt === "score") return `${val}/100`;
    return String(val);
  }

  function renderCompare(d) {
    const box = el("ks-compare-result");
    if (!box || !d) return;
    const comps = d.companies || [];
    const headerCards = comps
      .map(
        (c) => `
      <div class="ks-card ${c.symbol === d.overall_winner ? "ks-winner-card" : ""}">
        <div class="ks-ticker-line">
          <strong class="mono" style="font-size:16px">${esc(c.symbol)}</strong>
          ${c.symbol === d.overall_winner ? `<span class="ks-badge ks-badge-pos">★ WINNER (${c.metric_wins} wins)</span>` : `<span class="ks-pill">${c.metric_wins} wins</span>`}
        </div>
        <div style="font-weight:600;margin-top:4px">${esc(c.name)}</div>
        <div class="ks-dim">${esc(c.sector)} · Score ${c.score}/100 (${esc(c.grade)})</div>
        <div class="mono" style="margin-top:6px">Price <strong>${fmtKes(c.price_kes)}</strong> · FV <strong class="ks-pos">${fmtKes(c.fair_value_kes)}</strong></div>
      </div>`
      )
      .join("");

    const theadCols = comps.map((c) => `<th class="num">${esc(c.symbol)}</th>`).join("");
    const rowsHtml = (d.rows || [])
      .map((r) => {
        const tds = comps
          .map((c) => {
            const v = r.values[c.symbol];
            const isWin = r.winner === c.symbol;
            return `<td class="mono num ${isWin ? "ks-cell-win" : ""}">${isWin ? "★ " : ""}${fmtCompareCell(v, r.format)}</td>`;
          })
          .join("");
        return `<tr><td><strong>${esc(r.metric)}</strong> <span class="ks-dim">· ${esc(r.category)}</span></td>${tds}</tr>`;
      })
      .join("");

    box.innerHTML = `
      <div class="ks-sc-grid">${headerCards}</div>
      <div class="ks-card">
        <div class="table-wrap">
          <table class="data-table ks-table">
            <thead><tr><th>Metric (★ = Row Winner)</th>${theadCols}</tr></thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      </div>
    `;
  }

  // -------------------------------------------------------------------------
  // Tab 5: Live NSE News & Corporate Announcements Hub
  // -------------------------------------------------------------------------
  async function loadMarketNews(refresh = false) {
    const sym = ksState.newsFilter.symbol;
    const qs = new URLSearchParams({ refresh: String(refresh), limit: "30" });
    if (sym && sym !== "ALL") qs.set("symbol", sym);
    setStatus(refresh ? "Refreshing live Kenyan markets RSS & corporate filings…" : "Loading NSE news & announcements…");
    const data = await req(`/api/kenya-stocks/news?${qs.toString()}`);
    ksState.marketNews = data;
    renderMarketNews(data);
    setStatus(`Loaded ${data.count} Kenyan stock news & corporate announcements (${data.live_count || 0} live).`);
  }

  function renderMarketNews(d) {
    const list = el("ks-news-feed-list");
    const cal = el("ks-corp-actions-list");
    if (!d) return;
    const evFilter = ksState.newsFilter.eventType;
    const items = (d.items || []).filter((it) => evFilter === "ALL" || String(it.event_type || "").toUpperCase() === evFilter);

    if (list) {
      list.innerHTML = items.length
        ? items
            .map(
              (n) => `
          <div class="ks-news-item">
            <div class="ks-news-meta">
              ${(n.tickers || []).slice(0, 3).map((t) => `<button type="button" class="ks-ticker-chip" data-sym="${esc(t)}">${esc(t)}</button>`).join("")}
              <span class="ks-pill">${esc(n.event_type || "MARKET")}</span>
              ${sentBadge(n.sentiment)}
              <span class="ks-dim">${esc(n.source)} · ${esc(String(n.published_at || "").slice(0, 16))}</span>
              ${n.is_live ? `<span class="ks-live-dot">LIVE</span>` : `<span class="ks-dim">FILING</span>`}
            </div>
            <div class="ks-news-title">
              ${n.url ? `<a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)} ↗</a>` : esc(n.title)}
            </div>
            ${n.summary ? `<div class="ks-news-desc">${esc(n.summary)}</div>` : ""}
          </div>`
            )
            .join("")
        : `<div class="ks-empty">No announcements match this filter.</div>`;

      list.querySelectorAll(".ks-ticker-chip").forEach((b) => {
        b.addEventListener("click", () => {
          const t = b.getAttribute("data-sym");
          if (t && t !== "NASI" && t !== "NSE20" && t !== "USDKES") openCompanyDeepDive(t);
        });
      });
    }

    if (cal) {
      const actions = d.corporate_actions || [];
      cal.innerHTML = actions.length
        ? actions
            .map(
              (a) => `
          <div class="ks-cal-row">
            <button type="button" class="ks-ticker-chip" data-sym="${esc(a.symbol)}">${esc(a.symbol)}</button>
            <div class="ks-cal-desc">${esc(a.action)}</div>
            <div class="ks-cal-date mono">${esc(a.date)}</div>
          </div>`
            )
            .join("")
        : `<div class="ks-empty">No upcoming book closures returned.</div>`;

      cal.querySelectorAll(".ks-ticker-chip").forEach((b) => {
        b.addEventListener("click", () => {
          const t = b.getAttribute("data-sym");
          if (t) openCompanyDeepDive(t);
        });
      });
    }
  }

  // -------------------------------------------------------------------------
  // Tab 6: KES Compound Wealth Calculator & NSE Brokerage Fee Calculator
  // -------------------------------------------------------------------------
  async function runCompoundCalc() {
    const payload = {
      initial_kes: parseFloat(el("ks-cmpd-init")?.value || "100000"),
      monthly_kes: parseFloat(el("ks-cmpd-mo")?.value || "20000"),
      years: parseInt(el("ks-cmpd-yrs")?.value || "10", 10),
      annual_return_pct: parseFloat(el("ks-cmpd-ret")?.value || "16"),
      variance_pct: parseFloat(el("ks-cmpd-var")?.value || "4"),
    };
    const data = await req("/api/kenya-stocks/compound", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    ksState.compound = data;
    const s = data.summary || {};
    const box = el("ks-cmpd-result");
    if (box) {
      const rows = (data.yearly || [])
        .filter((y) => y.year === 1 || y.year % Math.max(1, Math.floor(payload.years / 8)) === 0 || y.year === payload.years)
        .map(
          (y) => `
        <tr>
          <td class="mono">Yr ${y.year}</td>
          <td class="mono num">KES ${fmtInt(y.contributed_kes)}</td>
          <td class="mono num">KES ${fmtInt(y.low_kes)}</td>
          <td class="mono num ks-col-base"><strong>KES ${fmtInt(y.base_kes)}</strong></td>
          <td class="mono num ks-pos">KES ${fmtInt(y.high_kes)}</td>
          <td class="mono num ks-dim">KES ${fmtInt(y.tbill_net_kes)}</td>
        </tr>`
        )
        .join("");

      box.innerHTML = `
        <div class="ks-hero-kpis" style="margin-top:10px">
          <div class="ks-kpi"><div class="ks-kpi-lbl">Contributed</div><div class="ks-kpi-val mono">KES ${fmtInt(s.total_contributed_kes)}</div></div>
          <div class="ks-kpi"><div class="ks-kpi-lbl">Base Wealth (${payload.annual_return_pct}%)</div><div class="ks-kpi-val mono ks-pos">KES ${fmtInt(s.base_final_kes)}</div><div class="ks-kpi-sub">Profit +KES ${fmtInt(s.base_profit_kes)}</div></div>
          <div class="ks-kpi"><div class="ks-kpi-lbl">High Case (${data.inputs.high_return_pct}%)</div><div class="ks-kpi-val mono ks-accent">KES ${fmtInt(s.high_final_kes)}</div><div class="ks-kpi-sub">Low: KES ${fmtInt(s.low_final_kes)}</div></div>
          <div class="ks-kpi"><div class="ks-kpi-lbl">Edge Over 364d T-Bill</div><div class="ks-kpi-val mono ${toneClass(s.edge_over_tbill_kes)}">+KES ${fmtInt(s.edge_over_tbill_kes)}</div><div class="ks-kpi-sub">T-Bill Net: KES ${fmtInt(s.tbill_final_kes)}</div></div>
        </div>
        <div class="ks-dim" style="margin:8px 0">${esc(s.nse_cgt_saved_note)}</div>
        <div class="table-wrap">
          <table class="data-table ks-table">
            <thead><tr><th>Year</th><th class="num">Invested</th><th class="num">Low</th><th class="num">Base</th><th class="num">High</th><th class="num">T-Bill Net</th></tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      `;
    }
  }

  async function runFeesCalc() {
    const amount = parseFloat(el("ks-fee-amt")?.value || "50000");
    const price = parseFloat(el("ks-fee-price")?.value || "32.85");
    const cdsc = !!el("ks-fee-cdsc")?.checked;
    const data = await req(`/api/kenya-stocks/fees?amount_kes=${amount}&share_price_kes=${price}&include_proposed_cdsc_hike=${cdsc}`);
    ksState.fees = data;
    const b = data.breakdown_one_side || {};
    const box = el("ks-fee-result");
    if (box) {
      box.innerHTML = `
        <div class="ks-hero-kpis" style="margin-top:10px">
          <div class="ks-kpi"><div class="ks-kpi-lbl">Estimated Shares</div><div class="ks-kpi-val mono">${fmtInt(data.shares_estimated)}</div><div class="ks-kpi-sub">Gross KES ${fmtNum(data.gross_trade_kes, 2)}</div></div>
          <div class="ks-kpi"><div class="ks-kpi-lbl">Total Buy Outlay</div><div class="ks-kpi-val mono">KES ${fmtNum(data.total_buy_outlay_kes, 2)}</div><div class="ks-kpi-sub">1-Side Fees: ${fmtNum(b.total_one_side_pct, 2)}%</div></div>
          <div class="ks-kpi"><div class="ks-kpi-lbl">Breakeven Sell Price</div><div class="ks-kpi-val mono ks-warn">${fmtKes(data.breakeven_sell_price_kes)}</div><div class="ks-kpi-sub">+${fmtNum(data.breakeven_move_pct, 2)}% round-trip</div></div>
        </div>
        <div class="ks-metric-grid" style="margin-top:10px">
          <div class="ks-m"><span class="ks-m-k">Brokerage (${b.brokerage_pct}%)</span><strong class="ks-m-v mono">KES ${fmtNum(b.brokerage_kes, 2)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">NSE Levy (0.12%)</span><strong class="ks-m-v mono">KES ${fmtNum(b.nse_levy_kes, 2)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">CMA Levy (0.12%)</span><strong class="ks-m-v mono">KES ${fmtNum(b.cma_levy_kes, 2)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">CDSC Fee</span><strong class="ks-m-v mono">KES ${fmtNum(b.cdsc_fee_kes, 2)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">ICF + Guarantee</span><strong class="ks-m-v mono">KES ${fmtNum(b.icf_gf_levy_kes, 2)}</strong></div>
          <div class="ks-m"><span class="ks-m-k">Stamp Duty</span><strong class="ks-m-v mono">KES ${fmtNum(b.stamp_duty_kes, 2)}</strong></div>
        </div>
        <div class="ks-thesis-block ks-pos-box" style="margin-top:10px">${esc(data.note)}</div>
      `;
    }
  }

  // -------------------------------------------------------------------------
  // Tab Switching & Event Wiring
  // -------------------------------------------------------------------------
  function switchTab(tab) {
    ksState.tab = tab;
    document.querySelectorAll("#ks-subtabs .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-ks-tab") === tab);
    });
    document.querySelectorAll(".ks-pane").forEach((p) => {
      p.classList.toggle("active", p.id === `ks-pane-${tab}`);
    });
    if (tab === "portfolio" || tab === "discovery") {
      if (window.JervisKenyaPortfolio?.loadPortfolio) window.JervisKenyaPortfolio.loadPortfolio(false);
    } else if (tab === "deepdive" && (!ksState.company || ksState.company.symbol !== ksState.symbol)) {
      loadCompanyDeepDive(ksState.symbol);
    } else if (tab === "predictor") {
      if (!ksState.company || ksState.company.symbol !== ksState.symbol) {
        loadCompanyDeepDive(ksState.symbol).then(() => runProjection());
      } else {
        runProjection();
      }
    } else if (tab === "compare" && !ksState.compare) {
      loadCompare();
    } else if (tab === "news" && !ksState.marketNews) {
      loadMarketNews(false);
    } else if (tab === "calc") {
      if (!ksState.compound) runCompoundCalc();
      if (!ksState.fees) runFeesCalc();
    }
  }

  function bindEvents() {
    document.querySelectorAll("#ks-subtabs .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-ks-tab")));
    });

    el("ks-active-symbol")?.addEventListener("change", (e) => {
      ksState.symbol = e.target.value;
      if (ksState.tab === "deepdive") loadCompanyDeepDive(ksState.symbol);
      else if (ksState.tab === "predictor") loadCompanyDeepDive(ksState.symbol).then(() => runProjection());
    });

    el("ks-btn-quick-analyze")?.addEventListener("click", () => {
      const sym = el("ks-active-symbol")?.value || ksState.symbol || "SCOM";
      openCompanyDeepDive(sym, false);
    });

    el("ks-btn-sync-ipos")?.addEventListener("click", async () => {
      const btn = el("ks-btn-sync-ipos");
      if (btn) btn.disabled = true;
      setStatus("Scanning AFX Kwayisi & official nse.co.ke directory for live prices and new Kenyan IPOs…");
      try {
        const res = await req("/api/kenya-stocks/sync-universe?force=true", { method: "POST" });
        const found = res.newly_discovered_ipos || [];
        if (found.length > 0) {
          const syms = found.map((x) => `${x.symbol} (${x.name})`).join(", ");
          setStatus(`🎉 Auto-added ${found.length} new NSE IPO(s): ${syms} · Total universe: ${res.total_companies} securities.`);
        } else {
          setStatus(`NSE Universe synced (${res.total_companies} public listings · ${res.updated_prices || 0} live prices refreshed · ${(res.all_ipos || []).length} recent IPOs tracked).`);
        }
        await loadScreener();
      } catch (err) {
        setStatus(`Sync error: ${err.message}`);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    el("ks-btn-refresh-all")?.addEventListener("click", async () => {
      await loadScreener();
      if (ksState.tab === "deepdive") await loadCompanyDeepDive(ksState.symbol, true);
      if (ksState.tab === "news") await loadMarketNews(true);
    });

    // Screener Filters
    el("ks-sector-filter")?.addEventListener("change", (e) => {
      ksState.filters.sector = e.target.value;
      loadScreener();
    });
    el("ks-sort-filter")?.addEventListener("change", (e) => {
      ksState.filters.sortBy = e.target.value;
      loadScreener();
    });
    el("ks-chk-undervalued")?.addEventListener("change", (e) => {
      ksState.filters.undervaluedOnly = e.target.checked;
      loadScreener();
    });
    el("ks-chk-tbill")?.addEventListener("change", (e) => {
      ksState.filters.beatTbillOnly = e.target.checked;
      loadScreener();
    });
    el("ks-chk-ipos")?.addEventListener("change", (e) => {
      ksState.filters.iposOnly = e.target.checked;
      loadScreener();
    });
    let searchTimer = null;
    el("ks-search-input")?.addEventListener("input", (e) => {
      ksState.filters.search = e.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadScreener, 180);
    });

    // Predictor Controls
    document.querySelectorAll("#ks-horizon-pills .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        document.querySelectorAll("#ks-horizon-pills .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        ksState.projHorizon = parseFloat(b.getAttribute("data-yrs") || "5");
        runProjection();
      });
    });
    el("ks-btn-run-proj")?.addEventListener("click", () => runProjection());
    el("ks-btn-proj-reset")?.addEventListener("click", () => {
      if (ksState.company) syncPredictorInputsFromCompany(ksState.company);
      runProjection();
    });
    el("ks-proj-mtype")?.addEventListener("change", () => {
      if (ksState.company && ksState.company.estimates) {
        const mtype = el("ks-proj-mtype").value;
        el("ks-proj-mult").value =
          mtype === "PB" ? ksState.company.estimates.target_exit_pb : ksState.company.estimates.target_exit_pe;
      }
      runProjection();
    });

    // Compare Controls
    el("ks-btn-run-cmp")?.addEventListener("click", () => loadCompare());
    document.querySelectorAll(".ks-cmp-preset").forEach((b) => {
      b.addEventListener("click", () => {
        const syms = String(b.getAttribute("data-syms") || "").split(",");
        if (syms.length >= 2) {
          if (el("ks-cmp-1")) el("ks-cmp-1").value = syms[0];
          if (el("ks-cmp-2")) el("ks-cmp-2").value = syms[1];
          if (el("ks-cmp-3") && syms[2]) el("ks-cmp-3").value = syms[2];
          loadCompare();
        }
      });
    });

    // News Controls
    el("ks-news-sym-filter")?.addEventListener("change", (e) => {
      ksState.newsFilter.symbol = e.target.value;
      loadMarketNews(false);
    });
    el("ks-news-type-filter")?.addEventListener("change", (e) => {
      ksState.newsFilter.eventType = e.target.value;
      renderMarketNews(ksState.marketNews);
    });
    el("ks-btn-refresh-news")?.addEventListener("click", () => loadMarketNews(true));

    // Compound & Fee Calculators
    el("ks-btn-run-cmpd")?.addEventListener("click", () => runCompoundCalc());
    el("ks-btn-run-fee")?.addEventListener("click", () => runFeesCalc());
    el("ks-btn-fee-fill-active")?.addEventListener("click", () => {
      if (ksState.company && el("ks-fee-price")) {
        el("ks-fee-price").value = ksState.company.price_kes;
        runFeesCalc();
      }
    });
  }

  async function activate(symbolToOpen) {
    if (!ksState.initialized) {
      ksState.initialized = true;
      bindEvents();
      await loadScreener();
      if (symbolToOpen) {
        await openCompanyDeepDive(symbolToOpen, false);
      } else {
        // Pre-warm default company in background for instant tab switch
        loadCompanyDeepDive(ksState.symbol, false).catch(() => {});
      }
    } else if (symbolToOpen) {
      await openCompanyDeepDive(symbolToOpen, false);
    }
  }

  window.JervisKenyaStocks = {
    activate,
    openCompanyDeepDive,
    loadScreener,
    runProjection,
  };
})();
