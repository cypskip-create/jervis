/* Jervis Rearrangeable Multi-Pane Tiling Workbench (Kenya-First Gloomberb Engine)
 * Supports:
 * - Drag-and-drop widget rearrangement (swap/move to any corner/row) + keyboard/arrow reorder
 * - Width (4/6/8/12 cols) & height (normal/tall) resizing, maximize, close, + Add Widget
 * - Named layouts persisted to localStorage (Research, Kenya NSE, Global Macro, Trading Monitor)
 * - Color-coded Pane Linking (Amber / Cyan / Unlinked): clicking any ticker syncs all linked panes
 * - Full 11-widget suite: Security Research (Overview/Chart/Financials/Analysts/Options/Events/Filings/Peers),
 *   Linked Chart, World & African Indices, Sector & Themes, Linked Ticker News, Economic Calendar,
 *   NSE Market Movers, Prediction Markets, Macro Desk (Fear & Greed / Kenya MMF / RRG / Kelly),
 *   177-Country World Macro Map, and Live Bots & FX Crosses.
 */
(() => {
  "use strict";

  const STORAGE_KEY = "jervis_workbench_layout_v1";

  const WIDGET_CATALOG = {
    research: { type: "research", title: "Security Research", code: "DES/FA", defaultSpan: 6, defaultTall: 1, linkable: true },
    indices: { type: "indices", title: "World & African Indices", code: "WEI", defaultSpan: 6, defaultTall: 0, linkable: false },
    chart: { type: "chart", title: "Linked Chart", code: "GP", defaultSpan: 6, defaultTall: 0, linkable: true },
    sectors: { type: "sectors", title: "NSE Sectors & Themes", code: "SECP", defaultSpan: 6, defaultTall: 0, linkable: false },
    news: { type: "news", title: "Linked Ticker News", code: "CN", defaultSpan: 6, defaultTall: 0, linkable: true },
    calendar: { type: "calendar", title: "Economic Calendar", code: "ECO", defaultSpan: 6, defaultTall: 0, linkable: false },
    movers: { type: "movers", title: "NSE & Global Movers", code: "MOST", defaultSpan: 6, defaultTall: 0, linkable: false },
    macro_desk: { type: "macro_desk", title: "Macro Desk (FG/MMF/RRG/Kelly)", code: "MMF", defaultSpan: 6, defaultTall: 1, linkable: false },
    poly: { type: "poly", title: "Prediction Markets", code: "POLY", defaultSpan: 6, defaultTall: 0, linkable: false },
    maps: { type: "maps", title: "World Macro Map (177 Nations)", code: "MAPS", defaultSpan: 12, defaultTall: 1, linkable: false },
    fixed_income: { type: "fixed_income", title: "Fixed Income & Sovereign CDS", code: "FI/SOVR", defaultSpan: 6, defaultTall: 0, linkable: false },
    commodities: { type: "commodities", title: "Commodities & Chokepoints", code: "CHOKE", defaultSpan: 6, defaultTall: 0, linkable: false },
    directory: { type: "directory", title: "Function Directory & Watchlists", code: "DOCS", defaultSpan: 6, defaultTall: 0, linkable: false },
    bots: { type: "bots", title: "Live Bots & FX Crosses", code: "BOTS", defaultSpan: 6, defaultTall: 0, linkable: false },
    altd: { type: "altd", title: "Alternative Data (ALTD)", code: "ALTD", defaultSpan: 6, defaultTall: 0, linkable: true },
    imap_tree: { type: "imap_tree", title: "Weighted IMAP Treemap", code: "IMAP", defaultSpan: 6, defaultTall: 0, linkable: false },
    myq: { type: "myq", title: "FX Swaps Ladder (MYQ)", code: "MYQ", defaultSpan: 6, defaultTall: 0, linkable: false },
    debate: { type: "debate", title: "Hedge Fund Debate Desk", code: "DEBATE", defaultSpan: 6, defaultTall: 0, linkable: true },
    flow: { type: "flow", title: "Order Flow & 3/3 Confluence", code: "FLOW", defaultSpan: 6, defaultTall: 0, linkable: true },
    fan_sim: { type: "fan_sim", title: "1k-Path Forecast & Replay", code: "FAN", defaultSpan: 6, defaultTall: 0, linkable: true },
    perp_monitor: { type: "perp_monitor", title: "Hyperliquid & Multi-Asset Monitor", code: "MON", defaultSpan: 6, defaultTall: 1, linkable: false },
    order_book: { type: "order_book", title: "L2 Order Book & Large Tape", code: "BOOK/BIG", defaultSpan: 6, defaultTall: 0, linkable: true },
    vol_surface: { type: "vol_surface", title: "Options Vol, VRP & BSM Theo", code: "OVOL", defaultSpan: 6, defaultTall: 0, linkable: true },
    trading_pit: { type: "trading_pit", title: "AI Trading Pit (Cited Agents)", code: "PIT", defaultSpan: 6, defaultTall: 1, linkable: false },
    vcp_scanner: { type: "vcp_scanner", title: "Weekly VCP & Base Scanner", code: "VCP", defaultSpan: 6, defaultTall: 0, linkable: false },
    prop_optimizer: { type: "prop_optimizer", title: "Prop-Firm 2-Bullet Optimizer", code: "PROP", defaultSpan: 6, defaultTall: 0, linkable: false },
    pine_confluence: { type: "pine_confluence", title: "6-Pair Closed-Candle Desk (PineTS)", code: "PINE", defaultSpan: 6, defaultTall: 1, linkable: false },
    coach_autopsy: { type: "coach_autopsy", title: "Coach Autopsy & 6 Kill Switches", code: "AUTOPSY", defaultSpan: 6, defaultTall: 0, linkable: false },
  };

  const PRESETS = {
    research: [
      { id: "w_res", type: "research", span: 6, tall: 1, link: "amber" },
      { id: "w_wei", type: "indices", span: 6, tall: 0, link: "none" },
      { id: "w_cht", type: "chart", span: 6, tall: 0, link: "amber" },
      { id: "w_sec", type: "sectors", span: 6, tall: 0, link: "none" },
      { id: "w_nws", type: "news", span: 6, tall: 0, link: "amber" },
      { id: "w_eco", type: "calendar", span: 6, tall: 0, link: "none" },
    ],
    kenya_nse: [
      { id: "w_res", type: "research", span: 6, tall: 1, link: "amber" },
      { id: "w_mov", type: "movers", span: 6, tall: 1, link: "none" },
      { id: "w_mdk", type: "macro_desk", span: 6, tall: 1, link: "none" },
      { id: "w_cht", type: "chart", span: 6, tall: 0, link: "amber" },
      { id: "w_nws", type: "news", span: 6, tall: 0, link: "amber" },
      { id: "w_sec", type: "sectors", span: 6, tall: 0, link: "none" },
    ],
    macro: [
      { id: "w_map", type: "maps", span: 12, tall: 1, link: "none" },
      { id: "w_fi", type: "fixed_income", span: 6, tall: 0, link: "none" },
      { id: "w_com", type: "commodities", span: 6, tall: 0, link: "none" },
      { id: "w_wei", type: "indices", span: 4, tall: 0, link: "none" },
      { id: "w_eco", type: "calendar", span: 4, tall: 0, link: "none" },
      { id: "w_ply", type: "poly", span: 4, tall: 0, link: "none" },
    ],
    monitor: [
      { id: "w_bot", type: "bots", span: 6, tall: 0, link: "none" },
      { id: "w_cht", type: "chart", span: 6, tall: 0, link: "amber" },
      { id: "w_mov", type: "movers", span: 6, tall: 0, link: "none" },
      { id: "w_ply", type: "poly", span: 6, tall: 0, link: "none" },
      { id: "w_nws", type: "news", span: 12, tall: 0, link: "amber" },
    ],
    wallst: [
      { id: "w_altd", type: "altd", span: 6, tall: 0, link: "amber" },
      { id: "w_deb", type: "debate", span: 6, tall: 0, link: "cyan" },
      { id: "w_flw", type: "flow", span: 6, tall: 0, link: "cyan" },
      { id: "w_fan", type: "fan_sim", span: 6, tall: 0, link: "cyan" },
      { id: "w_myq", type: "myq", span: 6, tall: 0, link: "none" },
      { id: "w_trm", type: "imap_tree", span: 6, tall: 0, link: "none" },
    ],
    hyperliquid: [
      { id: "w_mon", type: "perp_monitor", span: 6, tall: 1, link: "none" },
      { id: "w_pine", type: "pine_confluence", span: 6, tall: 1, link: "none" },
      { id: "w_cht_hl", type: "chart", span: 6, tall: 0, link: "cyan" },
      { id: "w_book", type: "order_book", span: 6, tall: 0, link: "cyan" },
      { id: "w_ovol", type: "vol_surface", span: 6, tall: 0, link: "cyan" },
      { id: "w_prop", type: "prop_optimizer", span: 6, tall: 0, link: "none" },
    ],
    trading_pit: [
      { id: "w_pit", type: "trading_pit", span: 6, tall: 1, link: "none" },
      { id: "w_autopsy", type: "coach_autopsy", span: 6, tall: 0, link: "none" },
      { id: "w_ovol_p", type: "vol_surface", span: 6, tall: 0, link: "amber" },
      { id: "w_vcp_p", type: "vcp_scanner", span: 6, tall: 0, link: "none" },
      { id: "w_mon_p", type: "perp_monitor", span: 6, tall: 1, link: "none" },
      { id: "w_prop_p", type: "prop_optimizer", span: 6, tall: 0, link: "none" },
    ],
  };

  const wbState = {
    preset: "research",
    widgets: [],
    maximizedId: null,
    linkedSymbols: { amber: "SCOM", cyan: "EURUSD" },
    dragSrcId: null,
    initialized: false,
    cache: {
      security: {},
      chart: {},
      indices: null,
      sectors: null,
      movers: null,
      poly: null,
      macroDesk: null,
      maps: null,
      worldPaths: null,
      fixedIncome: null,
      directory: null,
      watchlists: null,
      news: {},
      state: null,
    },
    widgetState: {
      researchTab: "financials",
      finSubTab: "income",
      finPeriod: "annual",
      chartRange: "3M",
      chartMode: "candle",
      sectorMode: "sectors",
      newsQuery: "",
      calImpact: "ALL",
      calRegion: "ALL",
      moversScope: "NSE",
      moversTab: "gainers",
      macroTab: "mmf",
      mapLayer: "policy",
      fiTab: "sovr",
      commTab: "prices",
      dirTab: "funcs",
      dirQuery: "",
    },
  };

  function esc(v) {
    return String(v ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function clsPnl(v) {
    const n = Number(v || 0);
    return n > 0 ? "pos" : n < 0 ? "neg" : "muted";
  }

  function fmtPct(v) {
    if (v == null || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    return `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;
  }

  function fmtNum(v, d = 2) {
    if (v == null || Number.isNaN(Number(v))) return "—";
    return Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
  }

  function nairobiTime(iso) {
    if (!iso) return "—";
    try {
      const dt = new Date(iso);
      return dt.toLocaleTimeString("en-KE", { timeZone: "Africa/Nairobi", hour: "2-digit", minute: "2-digit", hour12: false });
    } catch (_) {
      return String(iso).slice(11, 16) || "—";
    }
  }

  async function apiGet(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  }

  function saveLayout() {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          preset: wbState.preset,
          widgets: wbState.widgets,
          linkedSymbols: wbState.linkedSymbols,
        })
      );
    } catch (_) {}
  }

  function loadLayout() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed.widgets) && parsed.widgets.length > 0) {
          wbState.preset = parsed.preset || "research";
          wbState.widgets = parsed.widgets.filter((w) => WIDGET_CATALOG[w.type]);
          if (parsed.linkedSymbols && parsed.linkedSymbols.amber) {
            wbState.linkedSymbols = { amber: "SCOM", cyan: "EURUSD", ...parsed.linkedSymbols };
          }
          if (wbState.widgets.length > 0) return;
        }
      }
    } catch (_) {}
    wbState.preset = "research";
    wbState.widgets = PRESETS.research.map((w) => ({ ...w }));
  }

  function symbolForWidget(w) {
    if (w.link === "cyan") return wbState.linkedSymbols.cyan || "EURUSD";
    return wbState.linkedSymbols.amber || "SCOM";
  }

  function setLinkedSymbol(sym, group = "amber") {
    const clean = String(sym || "").toUpperCase().trim();
    if (!clean) return;
    wbState.linkedSymbols[group] = clean;
    saveLayout();
    updateLinkedBadge();
    refreshLinkedWidgets(group);
  }

  function updateLinkedBadge() {
    const pill = document.getElementById("wb-linked-ticker-pill");
    if (pill) {
      const s = wbState.linkedSymbols.amber || "SCOM";
      const exch = ["EURUSD", "GBPUSD", "USDJPY", "USDKES", "XAUUSD", "NAS100", "BTCUSDT", "ETHUSDT"].includes(s) ? "GLOBAL" : "NSE";
      pill.textContent = `🔗 ${s}:${exch}`;
    }
  }

  function renderPresetButtons() {
    document.querySelectorAll("#wb-layout-presets .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.preset === wbState.preset);
    });
  }

  function renderAddMenu() {
    const menu = document.getElementById("wb-add-menu");
    if (!menu) return;
    menu.innerHTML = Object.values(WIDGET_CATALOG)
      .map(
        (c) =>
          `<button type="button" class="wb-add-item" data-add-type="${c.type}">
            <span>+ ${esc(c.title)}</span>
            <span class="muted">${esc(c.code)}</span>
          </button>`
      )
      .join("");
    menu.querySelectorAll(".wb-add-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tp = btn.dataset.addType;
        const cat = WIDGET_CATALOG[tp];
        if (!cat) return;
        const nw = {
          id: `w_${tp}_${Date.now().toString(36)}`,
          type: tp,
          span: cat.defaultSpan,
          tall: cat.defaultTall,
          link: cat.linkable ? "amber" : "none",
        };
        wbState.widgets.unshift(nw);
        saveLayout();
        menu.classList.add("hidden");
        renderGrid();
        loadWidgetData(nw);
      });
    });
  }

  function renderGrid() {
    const grid = document.getElementById("wb-grid");
    if (!grid) return;
    updateLinkedBadge();
    renderPresetButtons();

    grid.innerHTML = wbState.widgets
      .map((w, idx) => {
        const cat = WIDGET_CATALOG[w.type] || { title: w.type, code: "", linkable: false };
        const isMax = wbState.maximizedId === w.id;
        const linkCls = w.link === "amber" ? "linked-amber" : w.link === "cyan" ? "linked-cyan" : "";
        const linkLbl = w.link === "amber" ? "🔗 A" : w.link === "cyan" ? "🔗 B" : "○";
        const symTag = w.link !== "none" ? ` · ${symbolForWidget(w)}` : "";
        return `
          <article class="wb-widget ${isMax ? "maximized" : ""}" data-wid="${esc(w.id)}" data-wtype="${esc(w.type)}" data-span="${w.span || 6}" data-tall="${w.tall ? 1 : 0}" draggable="false">
            <header class="wb-whead" draggable="true" data-drag-wid="${esc(w.id)}" title="Drag header onto another widget to rearrange">
              <div class="wb-whead-left">
                <span class="wb-drag-grip" aria-hidden="true">⋮⋮</span>
                <span class="wb-wtitle">:: ${esc(cat.title)}${esc(symTag)}</span>
              </div>
              <div class="wb-wctrls">
                <span class="wb-scroll-pct muted mono" data-spct="${esc(w.id)}" style="font-size:9.5px;margin-right:2px"></span>
                ${
                  cat.linkable
                    ? `<button type="button" class="wb-btn ${linkCls}" data-act="link" data-wid="${esc(w.id)}" title="Cycle pane ticker link (Amber / Cyan / Unlinked)">${linkLbl}</button>`
                    : ""
                }
                <button type="button" class="wb-btn" data-act="left" data-wid="${esc(w.id)}" title="Move left / up" ${idx === 0 ? "disabled" : ""}>◀</button>
                <button type="button" class="wb-btn" data-act="right" data-wid="${esc(w.id)}" title="Move right / down" ${idx === wbState.widgets.length - 1 ? "disabled" : ""}>▶</button>
                <button type="button" class="wb-btn" data-act="span" data-wid="${esc(w.id)}" title="Cycle width (4 / 6 / 8 / 12 cols)">${w.span || 6}/12</button>
                <button type="button" class="wb-btn" data-act="tall" data-wid="${esc(w.id)}" title="Toggle tall height">⇕</button>
                <button type="button" class="wb-btn" data-act="max" data-wid="${esc(w.id)}" title="Maximize / Restore">${isMax ? "⤡" : "⤢"}</button>
                <button type="button" class="wb-btn" data-act="close" data-wid="${esc(w.id)}" title="Remove widget">×</button>
              </div>
              <div class="wb-pane-scroll-bar" data-sbar="${esc(w.id)}"></div>
            </header>
            <div class="wb-wbody" id="wb-body-${esc(w.id)}">
              <div class="muted mono" style="font-size:11px;padding:12px 2px">Loading ${esc(cat.title)}…</div>
            </div>
          </article>
        `;
      })
      .join("");

    // Bind controls, drag-and-drop & per-pane scroll progress bars
    grid.querySelectorAll(".wb-btn[data-act]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        handleWidgetAction(btn.dataset.wid, btn.dataset.act);
      });
    });

    grid.querySelectorAll(".wb-whead[data-drag-wid]").forEach((head) => {
      const wid = head.dataset.dragWid;
      const card = head.closest(".wb-widget");
      head.addEventListener("dragstart", (e) => {
        wbState.dragSrcId = wid;
        card?.classList.add("dragging");
        try {
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData("text/plain", wid);
        } catch (_) {}
      });
      head.addEventListener("dragend", () => {
        wbState.dragSrcId = null;
        grid.querySelectorAll(".wb-widget").forEach((c) => c.classList.remove("dragging", "drag-over"));
      });
    });

    grid.querySelectorAll(".wb-widget").forEach((card) => {
      const targetId = card.dataset.wid;
      card.addEventListener("dragover", (e) => {
        if (!wbState.dragSrcId || wbState.dragSrcId === targetId) return;
        e.preventDefault();
        card.classList.add("drag-over");
      });
      card.addEventListener("dragleave", () => card.classList.remove("drag-over"));
      card.addEventListener("drop", (e) => {
        e.preventDefault();
        card.classList.remove("drag-over");
        const srcId = wbState.dragSrcId || e.dataTransfer?.getData("text/plain");
        if (!srcId || srcId === targetId) return;
        const i = wbState.widgets.findIndex((w) => w.id === srcId);
        const j = wbState.widgets.findIndex((w) => w.id === targetId);
        if (i >= 0 && j >= 0) {
          const tmp = wbState.widgets[i];
          wbState.widgets[i] = wbState.widgets[j];
          wbState.widgets[j] = tmp;
          saveLayout();
          renderGrid();
          loadAllWidgets();
        }
      });

      const body = card.querySelector(".wb-wbody");
      const sbar = card.querySelector(`[data-sbar="${targetId}"]`);
      const spct = card.querySelector(`[data-spct="${targetId}"]`);
      if (body && sbar) {
        body.addEventListener("scroll", () => {
          const max = body.scrollHeight - body.clientHeight;
          const pct = max > 4 ? Math.min(100, Math.round((body.scrollTop / max) * 100)) : 0;
          sbar.style.width = `${pct}%`;
          if (spct) spct.textContent = pct > 0 ? `${pct}%` : "";
        });
      }
    });
  }

  function handleWidgetAction(wid, act) {
    const idx = wbState.widgets.findIndex((w) => w.id === wid);
    if (idx < 0) return;
    const w = wbState.widgets[idx];
    if (act === "close") {
      wbState.widgets.splice(idx, 1);
      if (wbState.maximizedId === wid) wbState.maximizedId = null;
    } else if (act === "span") {
      const order = [4, 6, 8, 12];
      const next = order[(order.indexOf(w.span || 6) + 1) % order.length];
      w.span = next;
    } else if (act === "tall") {
      w.tall = w.tall ? 0 : 1;
    } else if (act === "max") {
      wbState.maximizedId = wbState.maximizedId === wid ? null : wid;
    } else if (act === "left" && idx > 0) {
      [wbState.widgets[idx - 1], wbState.widgets[idx]] = [wbState.widgets[idx], wbState.widgets[idx - 1]];
    } else if (act === "right" && idx < wbState.widgets.length - 1) {
      [wbState.widgets[idx + 1], wbState.widgets[idx]] = [wbState.widgets[idx], wbState.widgets[idx + 1]];
    } else if (act === "link") {
      const order = ["amber", "cyan", "none"];
      w.link = order[(order.indexOf(w.link || "none") + 1) % order.length];
    }
    saveLayout();
    renderGrid();
    loadAllWidgets();
  }

  function refreshLinkedWidgets(group) {
    wbState.widgets.forEach((w) => {
      if (w.link === group) {
        const titleEl = document.querySelector(`.wb-widget[data-wid="${w.id}"] .wb-wtitle`);
        const cat = WIDGET_CATALOG[w.type];
        if (titleEl && cat) titleEl.textContent = `:: ${cat.title} · ${symbolForWidget(w)}`;
        loadWidgetData(w, true);
      }
    });
  }

  async function loadAllWidgets(force = false) {
    await Promise.all(wbState.widgets.map((w) => loadWidgetData(w, force)));
  }

  async function loadWidgetData(w, force = false) {
    const body = document.getElementById(`wb-body-${w.id}`);
    if (!body) return;
    try {
      if (w.type === "research") await renderResearchWidget(w, body, force);
      else if (w.type === "chart") await renderChartWidget(w, body, force);
      else if (w.type === "indices") await renderIndicesWidget(body, force);
      else if (w.type === "sectors") await renderSectorsWidget(body, force);
      else if (w.type === "news") await renderNewsWidget(w, body, force);
      else if (w.type === "calendar") await renderCalendarWidget(body, force);
      else if (w.type === "movers") await renderMoversWidget(body, force);
      else if (w.type === "poly") await renderPolyWidget(body, force);
      else if (w.type === "macro_desk") await renderMacroDeskWidget(body, force);
      else if (w.type === "maps") await renderMapsWidget(body, force);
      else if (w.type === "fixed_income") await renderFixedIncomeWidget(body, force);
      else if (w.type === "commodities") await renderCommoditiesWidget(body, force);
      else if (w.type === "directory") await renderDirectoryWidget(body, force);
      else if (w.type === "bots") await renderBotsWidget(body, force);
      else if (w.type === "altd") await renderAltdWidget(w, body);
      else if (w.type === "imap_tree") await renderImapTreeWidget(body);
      else if (w.type === "myq") await renderMyqWidget(body);
      else if (w.type === "debate") await renderDebateWidget(w, body);
      else if (w.type === "flow") await renderFlowWidget(w, body);
      else if (w.type === "fan_sim") await renderFanWidget(w, body);
      else if (w.type === "perp_monitor") await renderPerpMonitorWidget(body);
      else if (w.type === "order_book") await renderOrderBookWidget(w, body);
      else if (w.type === "vol_surface") await renderVolSurfaceWidget(w, body);
      else if (w.type === "trading_pit") await renderTradingPitWidget(body);
      else if (w.type === "vcp_scanner") await renderVcpScannerWidget(body);
      else if (w.type === "prop_optimizer") await renderPropOptimizerWidget(body);
      else if (w.type === "pine_confluence") await renderPineConfluenceWidget(body);
      else if (w.type === "coach_autopsy") await renderCoachAutopsyWidget(body);
    } catch (err) {
      body.innerHTML = `<div class="neg mono" style="font-size:11px;padding:8px">Widget error: ${esc(err.message || err)}</div>`;
    }
  }

  // ==================== 1. SECURITY RESEARCH WIDGET (Image 4 Flagship) ====================
  async function renderResearchWidget(w, body, force = false) {
    const sym = symbolForWidget(w);
    const period = wbState.widgetState.finPeriod || "annual";
    const cacheKey = `${sym}:${period}`;
    let data = !force ? wbState.cache.security[cacheKey] : null;
    if (!data) {
      const res = await apiGet(`/api/terminal/gloom/security/${encodeURIComponent(sym)}?period=${encodeURIComponent(period)}`);
      data = res.research;
      wbState.cache.security[cacheKey] = data;
    }

    const tab = wbState.widgetState.researchTab || "financials";
    const tabs = [
      ["overview", "Overview"],
      ["chart", "Chart"],
      ["financials", "Financials"],
      ["analysts", "Analysts"],
      ["options", "Options"],
      ["events", "Events"],
      ["filings", "Filings"],
      ["peers", "Peers"],
      ["holders", "Holders & Chain"],
    ];

    const quickSyms = ["SCOM", "EQTY", "KCB", "EABL", "SCBK", "COOP", "EURUSD", "XAUUSD", "BTCUSDT"];
    const ccyPrefix = data.currency === "KES" ? "KES " : data.currency === "USD" ? "$" : "";

    let tabHtml = "";
    if (tab === "overview") {
      const rets = data.returns || {};
      const retCells = Object.entries(rets)
        .map(([k, v]) => `<div class="nse-ret-cell"><div class="muted">${esc(k)}</div><div class="${clsPnl(v)}">${fmtPct(v)}</div></div>`)
        .join("");
      const histRows = (data.history || [])
        .slice(0, 8)
        .map(
          (h) => `<tr><td class="mono">${esc(h.date)}</td><td class="num mono">${fmtNum(h.close, data.digits)}</td><td class="num mono ${clsPnl(h.change_pct)}">${fmtPct(h.change_pct)}</td><td class="num mono">${fmtNum(h.volume, 0)}</td></tr>`
        )
        .join("");
      tabHtml = `
        <div class="wb-kpi-grid">
          <div class="wb-kpi"><div class="wb-kpi-lbl">Market Cap</div><div class="wb-kpi-val">${esc(data.market_cap_label || "—")}</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">P/E Ratio</div><div class="wb-kpi-val">${data.pe_ratio ? `${Number(data.pe_ratio).toFixed(2)}x` : "—"}</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">Div Yield</div><div class="wb-kpi-val pos">${data.dividend_yield_pct ? `${Number(data.dividend_yield_pct).toFixed(2)}%` : "—"}</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">EPS</div><div class="wb-kpi-val">${data.eps != null ? `${ccyPrefix}${Number(data.eps).toFixed(2)}` : "—"}</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">DPS</div><div class="wb-kpi-val">${data.dps != null ? `${ccyPrefix}${Number(data.dps).toFixed(2)}` : "—"}</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">ISIN / Sector</div><div class="wb-kpi-val">${esc(data.isin || data.sector || "—")}</div></div>
        </div>
        ${retCells ? `<div class="nse-returns-strip">${retCells}</div>` : ""}
        <p class="muted" style="font-size:11px;line-height:1.45;margin:8px 0">${esc(data.profile || "")}</p>
        ${
          histRows
            ? `<table class="data-table compact-tbl"><thead><tr><th>Date</th><th class="num">Close</th><th class="num">Chg%</th><th class="num">Vol</th></tr></thead><tbody>${histRows}</tbody></table>`
            : ""
        }
      `;
    } else if (tab === "chart") {
      tabHtml = `<div id="wb-res-chart-box-${esc(w.id)}" style="min-height:220px"><div class="muted mono" style="font-size:11px">Loading ${esc(sym)} candles…</div></div>`;
    } else if (tab === "financials") {
      const fin = data.financials || {};
      const sub = wbState.widgetState.finSubTab || "income";
      const subTabs = [
        ["income", "Income"],
        ["cashflow", "Cash Flow"],
        ["balance", "Balance Sheet"],
        ["ratios", "Ratios"],
      ];
      const lbls = fin.fy_labels || ["FY2026", "FY2025", "FY2024"];
      let contentHtml = "";
      if (sub === "ratios") {
        const rRows = (fin.ratios || [])
          .map(
            (r) =>
              `<tr><td>${esc(r.metric)}</td><td class="num mono">${esc(r.value)}</td><td><span class="tag">${esc(r.signal)}</span></td></tr>`
          )
          .join("");
        contentHtml = `<table class="data-table compact-tbl"><thead><tr><th>Metric</th><th class="num">Value</th><th>Signal</th></tr></thead><tbody>${rRows}</tbody></table>`;
      } else {
        const rows = fin[sub] || [];
        const trs = rows
          .map(
            (r) => `
            <tr style="${r.is_total ? "font-weight:700;background:rgba(255,153,0,0.05)" : ""}">
              <td style="${String(r.line).startsWith("  ") ? "padding-left:14px;color:var(--text-muted)" : ""}">${esc(r.line.trim())}</td>
              <td class="num mono">${fmtNum(r.fy2026, 1)}</td>
              <td class="num mono ${clsPnl(r.yoy_2026_pct)}">${r.yoy_2026_pct != null ? `${r.yoy_2026_pct >= 0 ? "+" : ""}${r.yoy_2026_pct}%` : "—"}</td>
              <td class="num mono">${fmtNum(r.fy2025, 1)}</td>
              <td class="num mono ${clsPnl(r.yoy_2025_pct)}">${r.yoy_2025_pct != null ? `${r.yoy_2025_pct >= 0 ? "+" : ""}${r.yoy_2025_pct}%` : "—"}</td>
              <td class="num mono">${fmtNum(r.fy2024, 1)}</td>
            </tr>`
          )
          .join("");
        contentHtml = `
          <div class="muted mono" style="font-size:10px;margin-bottom:4px">Currency: ${esc(fin.currency || "KES BN")} · Period: ${esc((fin.period || "annual").toUpperCase())}</div>
          <table class="data-table compact-tbl">
            <thead><tr><th>Line Item</th><th class="num">${esc(lbls[0])}</th><th class="num">YoY</th><th class="num">${esc(lbls[1])}</th><th class="num">YoY</th><th class="num">${esc(lbls[2])}</th></tr></thead>
            <tbody>${trs}</tbody>
          </table>`;
      }
      tabHtml = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;margin-bottom:6px">
          <div class="seg-group">
            ${subTabs.map(([k, l]) => `<button type="button" class="seg-btn ${sub === k ? "active" : ""}" data-finsub="${k}">${l}</button>`).join("")}
          </div>
          <div class="seg-group">
            <button type="button" class="seg-btn ${period === "annual" ? "active" : ""}" data-finper="annual">Annual</button>
            <button type="button" class="seg-btn ${period === "quarterly" ? "active" : ""}" data-finper="quarterly">Quarterly</button>
          </div>
        </div>
        ${contentHtml}
      `;
    } else if (tab === "analysts") {
      const anr = data.analysts || {};
      const tot = Math.max(1, (anr.buy || 0) + (anr.hold || 0) + (anr.sell || 0));
      const bPct = ((anr.buy || 0) / tot) * 100;
      const hPct = ((anr.hold || 0) / tot) * 100;
      const sPct = ((anr.sell || 0) / tot) * 100;
      const notes = (anr.rms_notes || [])
        .map(
          (n) => `<div class="wb-kpi" style="margin-top:5px"><div class="wb-kpi-lbl">${esc(n.stance)} · ${esc(n.conviction)} · ${esc((n.updated_at || "").slice(0, 10))}</div><div style="font-size:11px;font-weight:600">${esc(n.title)}</div><div class="muted" style="font-size:10.5px">${esc((n.thesis || "").slice(0, 160))}</div></div>`
        )
        .join("");
      tabHtml = `
        <div class="wb-kpi-grid">
          <div class="wb-kpi"><div class="wb-kpi-lbl">Consensus</div><div class="wb-kpi-val pos">${esc(anr.consensus || "BUY")}</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">Target Mean</div><div class="wb-kpi-val">${ccyPrefix}${fmtNum(anr.target_mean, data.digits)}</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">Implied Upside</div><div class="wb-kpi-val ${clsPnl(anr.upside_pct)}">${fmtPct(anr.upside_pct)}</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">Target Low</div><div class="wb-kpi-val">${ccyPrefix}${fmtNum(anr.target_low, data.digits)}</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">Target High</div><div class="wb-kpi-val">${ccyPrefix}${fmtNum(anr.target_high, data.digits)}</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">Reverse DCF Implied g</div><div class="wb-kpi-val">${fmtNum(anr.implied_growth_dcf_pct, 1)}%</div></div>
        </div>
        <div class="muted mono" style="font-size:10.5px;display:flex;justify-content:space-between">
          <span class="pos">BUY: ${anr.buy || 0}</span>
          <span class="warn">HOLD: ${anr.hold || 0}</span>
          <span class="neg">SELL: ${anr.sell || 0}</span>
        </div>
        <div class="wb-anr-bar">
          <div style="width:${bPct}%;background:var(--pos)"></div>
          <div style="width:${hPct}%;background:var(--warn)"></div>
          <div style="width:${sPct}%;background:var(--neg)"></div>
        </div>
        <div class="sub-head" style="margin-top:8px">Desk RMS Thesis Notes (${(anr.rms_notes || []).length})</div>
        ${notes || '<div class="muted" style="font-size:11px">No saved RMS thesis notes for this ticker yet.</div>'}
      `;
    } else if (tab === "options") {
      const oc = data.options_chain || {};
      const rows = (oc.strikes || [])
        .map(
          (st) => `
          <tr class="${st.is_atm ? "wb-atm-row" : ""}">
            <td class="num mono pos">${fmtNum(st.call_price, 2)}</td>
            <td class="num mono muted">${fmtNum(st.call_delta, 2)}</td>
            <td class="num mono" style="color:var(--amber);font-weight:700">${fmtNum(st.strike, data.digits)}${st.is_atm ? " ★" : ""}</td>
            <td class="num mono muted">${fmtNum(st.iv_pct, 1)}%</td>
            <td class="num mono neg">${fmtNum(st.put_price, 2)}</td>
            <td class="num mono muted">${fmtNum(st.put_delta, 2)}</td>
          </tr>`
        )
        .join("");
      tabHtml = `
        <div class="muted mono" style="font-size:10.5px;margin-bottom:5px">30D BSM Synthetic Chain (OMON) · Base IV: ${fmtNum(oc.base_iv_pct, 1)}% · r: ${fmtNum(oc.rate_pct, 2)}%</div>
        <table class="data-table compact-tbl">
          <thead><tr><th class="num">Call Px</th><th class="num">Call Δ</th><th class="num">Strike</th><th class="num">IV%</th><th class="num">Put Px</th><th class="num">Put Δ</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      `;
    } else if (tab === "events") {
      const evs = (data.events || [])
        .map((e) => `<tr><td class="mono">${esc(e.date || "—")}</td><td class="mono" style="color:var(--amber)">${esc(e.symbol || sym)}</td><td>${esc(e.action || "")}</td></tr>`)
        .join("");
      tabHtml = `<table class="data-table compact-tbl"><thead><tr><th>Date</th><th>Ticker</th><th>Corporate Action / Dividend</th></tr></thead><tbody>${evs || '<tr><td colspan="3" class="muted">No scheduled corporate actions.</td></tr>'}</tbody></table>`;
    } else if (tab === "filings") {
      const fils = (data.filings || [])
        .map((f) => `<tr><td><span class="tag">${esc(f.form)}</span></td><td class="mono">${esc(f.date)}</td><td>${esc(f.title)}</td></tr>`)
        .join("");
      tabHtml = `<table class="data-table compact-tbl"><thead><tr><th>Form</th><th>Date</th><th>Disclosure (CMA / NSE)</th></tr></thead><tbody>${fils}</tbody></table>`;
    } else if (tab === "peers") {
      const prs = (data.peers || [])
        .map(
          (p) => `
          <tr class="wb-clickable-row ${p.is_target ? "wb-atm-row" : ""}" data-pick-sym="${esc(p.symbol)}">
            <td class="mono" style="color:var(--amber);font-weight:600">${esc(p.symbol)}</td>
            <td>${esc(p.name)}</td>
            <td class="num mono">${fmtNum(p.price, 2)}</td>
            <td class="num mono ${clsPnl(p.change_pct)}">${fmtPct(p.change_pct)}</td>
            <td class="num mono">${p.pe_ratio ? `${Number(p.pe_ratio).toFixed(1)}x` : "—"}</td>
            <td class="num mono pos">${p.dividend_yield_pct ? `${Number(p.dividend_yield_pct).toFixed(1)}%` : "—"}</td>
          </tr>`
        )
        .join("");
      tabHtml = `<table class="data-table compact-tbl"><thead><tr><th>Ticker</th><th>Name</th><th class="num">Last</th><th class="num">1D%</th><th class="num">P/E</th><th class="num">Yield</th></tr></thead><tbody>${prs}</tbody></table>`;
    } else if (tab === "holders") {
      const own = data.ownership || {};
      const hRows = (own.holders || [])
        .map((h) => `<tr><td>${esc(h.holder)}</td><td><span class="tag">${esc(h.type)}</span></td><td class="num mono pos">${fmtNum(h.stake_pct, 2)}%</td></tr>`)
        .join("");
      const scRows = (own.supply_chain || [])
        .map((s) => `<tr><td style="font-weight:600">${esc(s.entity)}</td><td class="muted">${esc(s.relation)}</td><td class="mono" style="font-size:10px;color:var(--amber)">${esc(s.geo)}</td><td style="font-size:10.5px">${esc(s.impact)}</td></tr>`)
        .join("");
      const geoStrip = (own.geo_revenue || [])
        .map((g) => `<div class="wb-kpi"><div class="wb-kpi-lbl">${esc(g.region)}</div><div class="wb-kpi-val">${fmtNum(g.pct, 1)}% Rev</div></div>`)
        .join("");
      const seasCells = (data.seasonality || [])
        .map((s) => `<div class="nse-ret-cell"><div class="muted">${esc(s.month)}</div><div class="${clsPnl(s.avg_ret_pct)}">${s.avg_ret_pct >= 0 ? "+" : ""}${s.avg_ret_pct}%</div></div>`)
        .join("");
      tabHtml = `
        <div class="sub-head" style="margin-top:0">Major Shareholders (HDS)</div>
        <table class="data-table compact-tbl"><thead><tr><th>Holder</th><th>Type</th><th class="num">Stake</th></tr></thead><tbody>${hRows}</tbody></table>
        <div class="sub-head" style="margin-top:8px">Geographic Revenue Exposure (EXPO)</div>
        <div class="wb-kpi-grid">${geoStrip}</div>
        <div class="sub-head" style="margin-top:6px">Supply Chain &amp; Strategic Ecosystem (SPLC)</div>
        <table class="data-table compact-tbl"><thead><tr><th>Entity</th><th>Role</th><th>Geo</th><th>Impact</th></tr></thead><tbody>${scRows}</tbody></table>
        <div class="sub-head" style="margin-top:8px">Monthly Seasonality Pattern (SEAS)</div>
        <div class="nse-returns-strip" style="grid-template-columns:repeat(6,minmax(0,1fr))">${seasCells}</div>
      `;
    }

    body.innerHTML = `
      <div class="wb-sec-banner">
        <div>
          <span class="wb-sec-sym">${esc(data.symbol)}:${esc(data.exchange)}</span>
          <span class="muted" style="font-size:11px;margin-left:6px">${esc(data.name)} · ${esc(data.sector)}</span>
        </div>
        <div class="wb-sec-px">
          <span>${ccyPrefix}${fmtNum(data.price, data.digits)}</span>
          <span class="${clsPnl(data.change_pct)}" style="font-size:11.5px;margin-left:5px">${fmtPct(data.change_pct)}</span>
        </div>
      </div>
      <div class="cmd-chips" style="margin-bottom:6px;gap:4px">
        ${quickSyms.map((s) => `<button type="button" class="wb-btn ${s === data.symbol ? "linked-amber" : ""}" data-pick-sym="${s}">${s}</button>`).join("")}
      </div>
      <div class="wb-tabs">
        ${tabs.map(([k, l]) => `<button type="button" class="wb-tab ${tab === k ? "active" : ""}" data-rtab="${k}">${l}</button>`).join("")}
      </div>
      <div>${tabHtml}</div>
    `;

    body.querySelectorAll("[data-rtab]").forEach((b) => {
      b.addEventListener("click", () => {
        wbState.widgetState.researchTab = b.dataset.rtab;
        renderResearchWidget(w, body, false);
      });
    });
    body.querySelectorAll("[data-finsub]").forEach((b) => {
      b.addEventListener("click", () => {
        wbState.widgetState.finSubTab = b.dataset.finsub;
        renderResearchWidget(w, body, false);
      });
    });
    body.querySelectorAll("[data-finper]").forEach((b) => {
      b.addEventListener("click", () => {
        wbState.widgetState.finPeriod = b.dataset.finper;
        renderResearchWidget(w, body, true);
      });
    });
    body.querySelectorAll("[data-pick-sym]").forEach((el) => {
      el.addEventListener("click", () => setLinkedSymbol(el.dataset.pickSym, w.link === "cyan" ? "cyan" : "amber"));
    });

    if (tab === "chart") {
      const box = document.getElementById(`wb-res-chart-box-${w.id}`);
      if (box) await renderMiniCandleChart(sym, box, wbState.widgetState.chartRange);
    }
  }

  // ==================== 2. LINKED CHART WIDGET (GP) ====================
  async function renderMiniCandleChart(sym, container, rangeKey = "3M") {
    const tfMap = { "1D": ["M15", 64], "1W": ["H1", 80], "1M": ["H4", 90], "3M": ["D1", 90], "6M": ["D1", 120], "1Y": ["D1", 160] };
    const [tf, cnt] = tfMap[rangeKey] || ["D1", 90];
    const cacheKey = `${sym}:${tf}:${cnt}`;
    let data = wbState.cache.chart[cacheKey];
    if (!data) {
      data = await apiGet(`/api/terminal/chart/${encodeURIComponent(sym)}?timeframe=${tf}&count=${cnt}`);
      wbState.cache.chart[cacheKey] = data;
    }
    const fullBars = data.bars || [];
    const q = data.quote || {};
    if (fullBars.length < 2) {
      container.innerHTML = `<div class="muted mono" style="font-size:11px;padding:12px">No chart bars for ${esc(sym)}</div>`;
      return;
    }
    const digs = q.digits != null ? q.digits : 2;
    const mode = wbState.widgetState.chartMode || "candle";
    const W = 540, H = 210, padL = 10, padR = 56, padT = 12, padB = 26;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const dataKey = `wb:${sym}:${rangeKey}:${fullBars.length}`;

    container.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;margin-bottom:6px">
        <div class="mono wb-chart-hud" style="font-size:11px"></div>
        <div style="display:flex;gap:4px">
          <div class="seg-group">
            ${["1D", "1W", "1M", "3M", "6M", "1Y"].map((rk) => `<button type="button" class="seg-btn ${rangeKey === rk ? "active" : ""}" data-crng="${rk}">${rk}</button>`).join("")}
          </div>
          <div class="seg-group">
            <button type="button" class="seg-btn ${mode === "candle" ? "active" : ""}" data-cmode="candle">Candle</button>
            <button type="button" class="seg-btn ${mode === "area" ? "active" : ""}" data-cmode="area">Area</button>
          </div>
        </div>
      </div>
      <svg class="wb-interactive-svg" viewBox="0 0 ${W} ${H}" style="width:100%;height:205px;display:block;background:var(--bg);border:1px solid var(--border);border-radius:4px"></svg>
    `;

    const svgEl = container.querySelector(".wb-interactive-svg");
    const hudEl = container.querySelector(".wb-chart-hud");

    const drawSlice = () => {
      if (!svgEl || fullBars.length < 2) return;
      const FX = window.JervisChartFX;
      const vp = FX && fullBars.length >= 16 ? FX.getViewport(svgEl, dataKey, fullBars.length) : { start: 0, end: fullBars.length };
      const bars = fullBars.slice(vp.start, vp.end);
      const highs = bars.map((b) => Number(b.high));
      const lows = bars.map((b) => Number(b.low));
      const maxP = Math.max(...highs), minP = Math.min(...lows);
      const span = Math.max(maxP - minP, 1e-6);
      const xOf = (i) => padL + (i / Math.max(1, bars.length - 1)) * plotW;
      const yOf = (p) => padT + ((maxP - p) / span) * plotH;

      let svgBody = "";
      for (let g = 0; g <= 4; g++) {
        const py = padT + (g / 4) * plotH;
        const pv = maxP - (g / 4) * span;
        svgBody += `<line x1="${padL}" y1="${py}" x2="${W - padR}" y2="${py}" stroke="rgba(255,255,255,0.06)" />`;
        svgBody += `<text x="${W - padR + 4}" y="${py + 3}" fill="#8b949e" font-size="9" font-family="monospace">${pv.toFixed(digs)}</text>`;
      }
      if (mode === "area") {
        const pts = bars.map((b, i) => `${xOf(i).toFixed(1)},${yOf(Number(b.close)).toFixed(1)}`).join(" ");
        const firstC = Number(bars[0].close), lastC = Number(bars[bars.length - 1].close);
        const col = lastC >= firstC ? "#00d26a" : "#ff3b30";
        svgBody += `<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="1.8" />`;
        svgBody += `<polygon points="${padL},${padT + plotH} ${pts} ${xOf(bars.length - 1).toFixed(1)},${padT + plotH}" fill="${col}" fill-opacity="0.12" />`;
      } else {
        const cw = Math.max(2, Math.min(8, plotW / bars.length - 1.2));
        bars.forEach((b, i) => {
          const cx = xOf(i);
          const o = Number(b.open), h = Number(b.high), l = Number(b.low), c = Number(b.close);
          const col = c >= o ? "#00d26a" : "#ff3b30";
          svgBody += `<line x1="${cx.toFixed(1)}" y1="${yOf(h).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${yOf(l).toFixed(1)}" stroke="${col}" stroke-width="1" />`;
          const top = Math.min(yOf(o), yOf(c));
          const bh = Math.max(1.2, Math.abs(yOf(c) - yOf(o)));
          svgBody += `<rect x="${(cx - cw / 2).toFixed(1)}" y="${top.toFixed(1)}" width="${cw.toFixed(1)}" height="${bh.toFixed(1)}" fill="${col}" />`;
        });
      }
      const vols = bars.map((b) => Number(b.volume || 0));
      const maxV = Math.max(...vols, 1);
      const vBase = H - 6, vH = 20;
      const vw = Math.max(1.5, plotW / bars.length - 1);
      bars.forEach((b, i) => {
        const vh = (Number(b.volume || 0) / maxV) * vH;
        const col = Number(b.close) >= Number(b.open) ? "rgba(0,210,106,0.35)" : "rgba(255,59,48,0.35)";
        svgBody += `<rect x="${(xOf(i) - vw / 2).toFixed(1)}" y="${(vBase - vh).toFixed(1)}" width="${vw.toFixed(1)}" height="${vh.toFixed(1)}" fill="${col}" />`;
      });
      svgEl.innerHTML = svgBody;

      const last = bars[bars.length - 1], first = bars[0];
      const rngPct = ((Number(last.close) - Number(first.close)) / Math.max(Number(first.close), 1e-9)) * 100;
      const setHud = (b) => {
        if (!hudEl || !b) return;
        hudEl.innerHTML = `<strong style="color:var(--amber)">${esc(sym)}</strong> <span style="margin-left:4px">${fmtNum(b.close, digs)}</span> <span class="${clsPnl(rngPct)}" style="margin-left:4px">${fmtPct(rngPct)} (${esc(rangeKey)})</span>`;
      };
      setHud(last);

      if (FX) {
        FX.attachInteractiveViewport(svgEl, {
          dataKey,
          totalLen: fullBars.length,
          sliceStart: vp.start,
          sliceLen: bars.length,
          width: W,
          height: H,
          pad: { l: padL, r: padR, t: padT, b: padB },
          minVal: minP,
          maxVal: maxP,
          formatY: (v) => Number(v).toFixed(digs),
          getXLabel: (idx) => (bars[idx] ? FX.fmtTs(bars[idx].ts) || `#${vp.start + idx + 1}` : ""),
          getTooltipHtml: (idx) => {
            const b = bars[idx];
            if (!b) return "";
            const chg = Number(b.open) > 0 ? ((Number(b.close) - Number(b.open)) / Number(b.open)) * 100 : 0;
            return `<div class="jtv-tt-head"><span>${esc(sym)}</span><span>${esc(FX.fmtTs(b.ts) || `#${vp.start + idx + 1}`)}</span></div>
              <div class="jtv-tt-row"><span>O → C</span><strong class="${chg >= 0 ? "pos" : "neg"}">${Number(b.open).toFixed(digs)} → ${Number(b.close).toFixed(digs)} (${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%)</strong></div>
              <div class="jtv-tt-row"><span>H / L</span><strong>${Number(b.high).toFixed(digs)} / ${Number(b.low).toFixed(digs)}</strong></div>
              <div class="jtv-tt-row"><span>Vol</span><strong>${Math.round(Number(b.volume || 0)).toLocaleString()}</strong></div>`;
          },
          onHover: (idx) => setHud(bars[idx]),
          onLeave: () => setHud(last),
          onViewportChange: () => drawSlice(),
        });
      }
    };

    drawSlice();

    container.querySelectorAll("[data-crng]").forEach((b) => {
      b.addEventListener("click", () => {
        wbState.widgetState.chartRange = b.dataset.crng;
        renderMiniCandleChart(sym, container, b.dataset.crng);
      });
    });
    container.querySelectorAll("[data-cmode]").forEach((b) => {
      b.addEventListener("click", () => {
        wbState.widgetState.chartMode = b.dataset.cmode;
        renderMiniCandleChart(sym, container, rangeKey);
      });
    });
  }

  async function renderChartWidget(w, body, force = false) {
    const sym = symbolForWidget(w);
    if (force) {
      Object.keys(wbState.cache.chart).forEach((k) => {
        if (k.startsWith(`${sym}:`)) delete wbState.cache.chart[k];
      });
    }
    await renderMiniCandleChart(sym, body, wbState.widgetState.chartRange || "3M");
  }

  // ==================== 3. WORLD & AFRICAN INDICES (WEI) ====================
  async function renderIndicesWidget(body, force = false) {
    if (force || !wbState.cache.indices) {
      wbState.cache.indices = await apiGet("/api/terminal/gloom/indices");
    }
    const groups = wbState.cache.indices.groups || [];
    body.innerHTML = groups
      .map(
        (g) => `
        <div class="sub-head" style="margin:6px 0 3px;color:var(--amber)">${esc(g.region)}</div>
        <table class="data-table compact-tbl">
          <tbody>
            ${(g.items || [])
              .map(
                (it) => `
                <tr class="${it.clickable ? "wb-clickable-row" : ""}" ${it.clickable ? `data-pick-sym="${esc(it.symbol)}"` : ""}>
                  <td class="mono" style="font-weight:600;color:${it.clickable ? "var(--amber)" : "var(--text)"}">${esc(it.symbol)}</td>
                  <td>${esc(it.name)}</td>
                  <td class="num mono">${fmtNum(it.last, 2)}</td>
                  <td class="num mono ${clsPnl(it.chg_pct)}">${fmtPct(it.chg_pct)}</td>
                </tr>`
              )
              .join("")}
          </tbody>
        </table>`
      )
      .join("");
    body.querySelectorAll("[data-pick-sym]").forEach((el) => {
      el.addEventListener("click", () => setLinkedSymbol(el.dataset.pickSym, "amber"));
    });
  }

  // ==================== 4. NSE SECTORS & THEMES (SECP) ====================
  async function renderSectorsWidget(body, force = false) {
    if (force || !wbState.cache.sectors) {
      wbState.cache.sectors = await apiGet("/api/terminal/gloom/sectors");
    }
    const mode = wbState.widgetState.sectorMode || "sectors";
    const list = mode === "themes" ? wbState.cache.sectors.themes || [] : wbState.cache.sectors.sectors || [];
    body.innerHTML = `
      <div class="seg-group" style="margin-bottom:6px">
        <button type="button" class="seg-btn ${mode === "sectors" ? "active" : ""}" data-smode="sectors">NSE Sectors</button>
        <button type="button" class="seg-btn ${mode === "themes" ? "active" : ""}" data-smode="themes">Macro Themes</button>
      </div>
      <table class="data-table compact-tbl">
        <thead><tr><th>${mode === "themes" ? "Theme" : "Sector"}</th><th class="num">N</th><th class="num">1D%</th><th class="num">Breadth</th><th class="num">${mode === "themes" ? "Leader" : "Avg Yld"}</th></tr></thead>
        <tbody>
          ${list
            .map(
              (r) => `
              <tr class="wb-clickable-row" data-pick-sym="${esc(r.leader || "SCOM")}">
                <td>${esc(r.name)}</td>
                <td class="num mono">${r.count}</td>
                <td class="num mono ${clsPnl(r.chg_1d_pct)}">${fmtPct(r.chg_1d_pct)}</td>
                <td class="num mono">${Math.round(r.breadth_pct || 0)}%</td>
                <td class="num mono" style="color:var(--amber)">${mode === "themes" ? esc(r.leader) : r.avg_yield_pct ? `${Number(r.avg_yield_pct).toFixed(1)}%` : esc(r.leader)}</td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
    body.querySelectorAll("[data-smode]").forEach((b) => {
      b.addEventListener("click", () => {
        wbState.widgetState.sectorMode = b.dataset.smode;
        renderSectorsWidget(body, false);
      });
    });
    body.querySelectorAll("[data-pick-sym]").forEach((el) => {
      el.addEventListener("click", () => setLinkedSymbol(el.dataset.pickSym, "amber"));
    });
  }

  // ==================== 5. LINKED TICKER NEWS (CN) ====================
  async function renderNewsWidget(w, body, force = false) {
    const sym = symbolForWidget(w);
    if (force || !wbState.cache.news[sym]) {
      let res = await apiGet(`/api/terminal/news?ticker=${encodeURIComponent(sym)}&limit=18`);
      let items = res.headlines || [];
      if (items.length < 4) {
        const keRes = await apiGet("/api/terminal/news?category=NSE_KENYA&limit=15");
        const seen = new Set(items.map((x) => x.headline_id));
        (keRes.headlines || []).forEach((h) => {
          if (!seen.has(h.headline_id)) items.push(h);
        });
      }
      wbState.cache.news[sym] = items;
    }
    const q = (wbState.widgetState.newsQuery || "").toLowerCase();
    const filtered = (wbState.cache.news[sym] || []).filter(
      (h) => !q || String(h.title || "").toLowerCase().includes(q) || String(h.source || "").toLowerCase().includes(q)
    );
    body.innerHTML = `
      <div style="display:flex;gap:6px;align-items:center;margin-bottom:6px">
        <input type="search" class="ctrl-input mono wb-news-filter" style="flex:1;padding:3px 7px;font-size:11px" value="${esc(wbState.widgetState.newsQuery)}" placeholder="Filter ${esc(sym)} & Kenya headlines…" />
        <span class="muted mono" style="font-size:10px">TIME EAT</span>
      </div>
      <table class="data-table compact-tbl">
        <thead><tr><th>Time</th><th>Sent</th><th>Headline</th><th>Source</th></tr></thead>
        <tbody>
          ${filtered
            .slice(0, 18)
            .map((h) => {
              const s = String(h.sentiment || "NEUTRAL").toUpperCase();
              const sc = s === "BULLISH" || s === "POSITIVE" ? "pos" : s === "BEARISH" || s === "NEGATIVE" ? "neg" : "muted";
              const sl = s === "BULLISH" || s === "POSITIVE" ? "pos" : s === "BEARISH" || s === "NEGATIVE" ? "neg" : "neu";
              const link = h.url ? `<a href="${esc(h.url)}" target="_blank" rel="noopener" style="color:var(--text);text-decoration:none">${esc(h.title)}</a>` : esc(h.title);
              return `<tr><td class="mono muted">${nairobiTime(h.published_at)}</td><td class="mono ${sc}">${sl}</td><td style="font-size:11px">${link}</td><td class="muted" style="font-size:10px;white-space:nowrap">${esc(h.source || "")}</td></tr>`;
            })
            .join("")}
        </tbody>
      </table>
    `;
    const inp = body.querySelector(".wb-news-filter");
    if (inp) {
      inp.addEventListener("input", () => {
        wbState.widgetState.newsQuery = inp.value;
        renderNewsWidget(w, body, false);
        const nextInp = body.querySelector(".wb-news-filter");
        if (nextInp) {
          nextInp.focus();
          nextInp.setSelectionRange(nextInp.value.length, nextInp.value.length);
        }
      });
    }
  }

  // ==================== 6. ECONOMIC CALENDAR (ECO) ====================
  async function renderCalendarWidget(body, force = false) {
    if (force || !wbState.cache.state) {
      wbState.cache.state = await apiGet("/api/state");
    }
    const evsRaw = (wbState.cache.state?.ops?.news?.upcoming_events || []).slice();
    // Always ensure Kenya CBK MPC / T-Bill weekly auction anchors are present alongside live macro calendar
    const keAnchors = [
      { title: "CBK Weekly 91/182/364-Day T-Bill Auction", currency: "KES", impact: "HIGH", scheduled_utc: new Date(Date.now() + 86400e3).toISOString(), forecast: "8.75%", previous: "8.75%" },
      { title: "KNBS Kenya Monthly CPI Inflation Release", currency: "KES", impact: "HIGH", scheduled_utc: new Date(Date.now() + 3 * 86400e3).toISOString(), forecast: "4.4%", previous: "4.6%" },
      { title: "CBK Monetary Policy Committee (MPC) Rate Decision", currency: "KES", impact: "HIGH", scheduled_utc: new Date(Date.now() + 7 * 86400e3).toISOString(), forecast: "8.75%", previous: "8.75%" },
    ];
    const allEvs = [...keAnchors, ...evsRaw].sort((a, b) => String(a.scheduled_utc || "").localeCompare(String(b.scheduled_utc || "")));

    const impF = wbState.widgetState.calImpact || "ALL";
    const regF = wbState.widgetState.calRegion || "ALL";
    const filtered = allEvs.filter((e) => {
      const imp = String(e.impact || "MEDIUM").toUpperCase();
      const ccy = String(e.currency || "").toUpperCase();
      if (impF !== "ALL" && !imp.startsWith(impF)) return false;
      if (regF === "KE" && !["KES", "ZAR", "NGN", "EGP"].includes(ccy)) return false;
      if (regF === "US" && ccy !== "USD") return false;
      if (regF === "EU" && !["EUR", "GBP", "CHF"].includes(ccy)) return false;
      return true;
    });

    const nowIso = new Date().toISOString();
    let nowInserted = false;
    const rowsHtml = filtered
      .slice(0, 18)
      .map((e) => {
        let sep = "";
        if (!nowInserted && String(e.scheduled_utc || "") >= nowIso) {
          nowInserted = true;
          sep = `<tr><td colspan="5"><div class="wb-now-divider">NOW · ${nairobiTime(nowIso)} EAT</div></td></tr>`;
        }
        const imp = String(e.impact || "MED").toUpperCase();
        const ic = imp.startsWith("HIGH") ? "neg" : imp.startsWith("MED") ? "warn" : "muted";
        return `${sep}<tr>
          <td class="mono muted">${esc(String(e.scheduled_utc || "").slice(5, 16).replace("T", " "))}</td>
          <td class="mono" style="color:var(--amber)">${esc(e.currency || "—")}</td>
          <td class="mono ${ic}">${esc(imp.slice(0, 4))}</td>
          <td style="font-size:11px">${esc(e.title || "")}</td>
          <td class="num mono muted">${esc(e.forecast || "—")} / ${esc(e.previous || "—")}</td>
        </tr>`;
      })
      .join("");

    body.innerHTML = `
      <div style="display:flex;justify-content:space-between;gap:6px;flex-wrap:wrap;margin-bottom:6px">
        <div class="seg-group">
          ${[["ALL", "All"], ["HIGH", "High"], ["MED", "Med"], ["LOW", "Low"]].map(([k, l]) => `<button type="button" class="seg-btn ${impF === k ? "active" : ""}" data-cimp="${k}">${l}</button>`).join("")}
        </div>
        <div class="seg-group">
          ${[["ALL", "Global"], ["KE", "KE/AF"], ["US", "US"], ["EU", "EU/UK"]].map(([k, l]) => `<button type="button" class="seg-btn ${regF === k ? "active" : ""}" data-creg="${k}">${l}</button>`).join("")}
        </div>
      </div>
      <table class="data-table compact-tbl">
        <thead><tr><th>UTC</th><th>CCY</th><th>Imp</th><th>Event</th><th class="num">Fcst / Prev</th></tr></thead>
        <tbody>${rowsHtml || '<tr><td colspan="5" class="muted">No events match filter.</td></tr>'}</tbody>
      </table>
    `;
    body.querySelectorAll("[data-cimp]").forEach((b) =>
      b.addEventListener("click", () => {
        wbState.widgetState.calImpact = b.dataset.cimp;
        renderCalendarWidget(body, false);
      })
    );
    body.querySelectorAll("[data-creg]").forEach((b) =>
      b.addEventListener("click", () => {
        wbState.widgetState.calRegion = b.dataset.creg;
        renderCalendarWidget(body, false);
      })
    );
  }

  // ==================== 7. NSE & GLOBAL MOVERS (MOST) ====================
  async function renderMoversWidget(body, force = false) {
    const scope = wbState.widgetState.moversScope || "NSE";
    const tab = wbState.widgetState.moversTab || "gainers";
    const key = `${scope}:${tab}`;
    if (force || !wbState.cache.movers || wbState.cache.movers._key !== key) {
      const res = await apiGet(`/api/terminal/movers?scope=${encodeURIComponent(scope)}&tab=${encodeURIComponent(tab)}&limit=16`);
      const mv = res.movers || res;
      wbState.cache.movers = { ...mv, _key: key };
    }
    const rows = wbState.cache.movers.rows || [];
    body.innerHTML = `
      <div style="display:flex;justify-content:space-between;gap:6px;flex-wrap:wrap;margin-bottom:6px">
        <div class="seg-group">
          ${[["gainers", "Gainers"], ["losers", "Losers"], ["active", "Active"], ["yield", "Yield"]].map(([k, l]) => `<button type="button" class="seg-btn ${tab === k ? "active" : ""}" data-mtab="${k}">${l}</button>`).join("")}
        </div>
        <div class="seg-group">
          ${[["NSE", "NSE KE"], ["ALL", "All"], ["FOREX", "FX"], ["CRYPTO", "Crypto"]].map(([k, l]) => `<button type="button" class="seg-btn ${scope === k ? "active" : ""}" data-mscp="${k}">${l}</button>`).join("")}
        </div>
      </div>
      <table class="data-table compact-tbl">
        <thead><tr><th>#</th><th>Ticker</th><th>Name</th><th class="num">Last</th><th class="num">Chg%</th><th class="num">Yld%</th></tr></thead>
        <tbody>
          ${rows
            .map(
              (r) => `
              <tr class="wb-clickable-row" data-pick-sym="${esc(r.symbol)}">
                <td class="mono muted">${r.rank}</td>
                <td class="mono" style="color:var(--amber);font-weight:600">${esc(r.symbol)}</td>
                <td>${esc(r.name)}</td>
                <td class="num mono">${fmtNum(r.price, r.digits || 2)}</td>
                <td class="num mono ${clsPnl(r.change_pct)}">${fmtPct(r.change_pct)}</td>
                <td class="num mono pos">${r.dividend_yield_pct ? `${Number(r.dividend_yield_pct).toFixed(1)}%` : "—"}</td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
    body.querySelectorAll("[data-mtab]").forEach((b) =>
      b.addEventListener("click", () => {
        wbState.widgetState.moversTab = b.dataset.mtab;
        renderMoversWidget(body, true);
      })
    );
    body.querySelectorAll("[data-mscp]").forEach((b) =>
      b.addEventListener("click", () => {
        wbState.widgetState.moversScope = b.dataset.mscp;
        renderMoversWidget(body, true);
      })
    );
    body.querySelectorAll("[data-pick-sym]").forEach((el) =>
      el.addEventListener("click", () => setLinkedSymbol(el.dataset.pickSym, "amber"))
    );
  }

  // ==================== 8. PREDICTION MARKETS (POLY) ====================
  async function renderPolyWidget(body, force = false) {
    if (force || !wbState.cache.poly) {
      const res = await apiGet("/api/terminal/predictions");
      wbState.cache.poly = res.predictions || res;
    }
    const items = wbState.cache.poly.markets || [];
    body.innerHTML = items
      .slice(0, 10)
      .map((m) => {
        const yes = Math.round(Number(m.yes_pct ?? m.yes_prob_pct ?? 50));
        const vol24 = Number(m.volume_24h_usd ?? m.volume_24h ?? 0);
        return `
          <div class="wb-kpi" style="margin-bottom:6px">
            <div style="display:flex;justify-content:space-between;gap:8px;font-size:11px;font-weight:600">
              <span>${esc(m.question || m.title)}</span>
              <span class="mono pos" style="white-space:nowrap">YES ${yes}%</span>
            </div>
            <div class="poly-odds-bar"><div class="poly-yes-fill" style="width:${yes}%"></div></div>
            <div class="muted mono" style="font-size:10px;display:flex;justify-content:space-between">
              <span>${esc(m.category || "Macro")}</span>
              <span>24h Vol: $${fmtNum(vol24 / 1e6, 2)}M</span>
            </div>
          </div>`;
      })
      .join("") || '<div class="muted mono" style="font-size:11px">No active prediction markets loaded.</div>';
  }

  // ==================== 9. MACRO DESK (FG / KENYA MMF / RRG / KELLY) ====================
  async function renderMacroDeskWidget(body, force = false) {
    if (force || !wbState.cache.macroDesk) {
      wbState.cache.macroDesk = await apiGet("/api/terminal/gloom/macro-desk");
    }
    const md = wbState.cache.macroDesk;
    const tab = wbState.widgetState.macroTab || "mmf";

    let inner = "";
    if (tab === "mmf") {
      const tb = md.cbk_tbills || {};
      const rows = (md.kenya_mmf || [])
        .map(
          (r) => `
          <tr>
            <td style="font-weight:500">${esc(r.fund)}</td>
            <td class="num mono">${fmtNum(r.gross_yield_pct, 2)}%</td>
            <td class="num mono pos" style="font-weight:700">${fmtNum(r.net_yield_pct, 2)}%</td>
            <td class="num mono">KES ${fmtNum(r.min_kes, 0)}</td>
            <td class="muted" style="font-size:10px">${esc(r.liquidity)}</td>
          </tr>`
        )
        .join("");
      inner = `
        <div class="wb-kpi-grid">
          <div class="wb-kpi"><div class="wb-kpi-lbl">CBK Rate (CBR)</div><div class="wb-kpi-val">${fmtNum(tb.cbr_pct ?? tb.cbk_rate_pct ?? 8.75, 2)}%</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">91D / 182D T-Bill</div><div class="wb-kpi-val pos">${fmtNum(tb.tbill_91d ?? tb.tbill_91d_pct ?? 7.75, 2)}% / ${fmtNum(tb.tbill_182d ?? tb.tbill_182d_pct ?? 7.80, 2)}%</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">364D T-Bill</div><div class="wb-kpi-val pos">${fmtNum(tb.tbill_364d ?? tb.tbill_364d_pct ?? 8.85, 2)}%</div></div>
        </div>
        <table class="data-table compact-tbl">
          <thead><tr><th>Kenya MMF (CMA Licensed)</th><th class="num">Gross</th><th class="num">Net (15% WHT)</th><th class="num">Min</th><th>Liq</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      `;
    } else if (tab === "fg") {
      const fg = md.fear_greed || { score: 50, label: "NEUTRAL", nse_breadth_pct: 50, crypto_momentum_score: 50 };
      const ang = -90 + (Math.max(0, Math.min(100, fg.score)) / 100) * 180;
      const col = fg.score >= 58 ? "#00d26a" : fg.score <= 42 ? "#ff3b30" : "#ff9900";
      inner = `
        <div style="text-align:center;padding:6px 0">
          <svg viewBox="0 0 220 125" style="width:220px;height:125px;display:inline-block">
            <path d="M20,108 A90,90 0 0,1 200,108" fill="none" stroke="rgba(255,255,255,0.1)" stroke-width="14" stroke-linecap="round"/>
            <path d="M20,108 A90,90 0 0,1 200,108" fill="none" stroke="${col}" stroke-width="14" stroke-linecap="round" stroke-dasharray="${(fg.score / 100) * 283} 283"/>
            <g transform="translate(110,108) rotate(${ang})">
              <line x1="0" y1="0" x2="0" y2="-74" stroke="#ffffff" stroke-width="2.5" stroke-linecap="round"/>
              <circle cx="0" cy="0" r="5" fill="${col}"/>
            </g>
            <text x="110" y="88" text-anchor="middle" fill="${col}" font-size="22" font-family="monospace" font-weight="700">${fg.score}</text>
            <text x="110" y="106" text-anchor="middle" fill="#c9d1d9" font-size="10" font-family="monospace">${esc(fg.label)}</text>
          </svg>
        </div>
        <div class="wb-kpi-grid" style="grid-template-columns:repeat(2,minmax(0,1fr))">
          <div class="wb-kpi"><div class="wb-kpi-lbl">NSE Kenya Breadth</div><div class="wb-kpi-val">${fmtNum(fg.nse_breadth_pct, 1)}% Adv</div></div>
          <div class="wb-kpi"><div class="wb-kpi-lbl">Crypto Risk Momentum</div><div class="wb-kpi-val">${fmtNum(fg.crypto_momentum_score, 1)} / 100</div></div>
        </div>
      `;
    } else if (tab === "rrg") {
      const pts = md.rrg || [];
      const W = 440, H = 220;
      const toX = (r) => 20 + ((r - 92) / 16) * (W - 40);
      const toY = (m) => H - 20 - ((m - 92) / 16) * (H - 40);
      const qCol = { LEADING: "#00d26a", WEAKENING: "#ff9900", IMPROVING: "#38bdf8", LAGGING: "#ff3b30" };
      const dots = pts
        .map((p) => {
          const x = toX(p.rs_ratio), y = toY(p.rs_momentum), c = qCol[p.quadrant] || "#fff";
          return `<g class="wb-clickable-row" data-pick-sym="${esc(p.symbol)}">
            <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" fill="${c}" stroke="#0b0d10" stroke-width="1"/>
            <text x="${(x + 7).toFixed(1)}" y="${(y + 3).toFixed(1)}" fill="${c}" font-size="9.5" font-family="monospace" font-weight="600">${esc(p.symbol)}</text>
          </g>`;
        })
        .join("");
      inner = `
        <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:220px;background:var(--bg);border:1px solid var(--border);border-radius:4px">
          <rect x="${W / 2}" y="0" width="${W / 2}" height="${H / 2}" fill="rgba(0,210,106,0.06)"/>
          <rect x="0" y="0" width="${W / 2}" height="${H / 2}" fill="rgba(56,189,248,0.06)"/>
          <rect x="${W / 2}" y="${H / 2}" width="${W / 2}" height="${H / 2}" fill="rgba(255,153,0,0.06)"/>
          <rect x="0" y="${H / 2}" width="${W / 2}" height="${H / 2}" fill="rgba(255,59,48,0.06)"/>
          <line x1="${W / 2}" y1="0" x2="${W / 2}" y2="${H}" stroke="rgba(255,255,255,0.18)" stroke-dasharray="3,3"/>
          <line x1="0" y1="${H / 2}" x2="${W}" y2="${H / 2}" stroke="rgba(255,255,255,0.18)" stroke-dasharray="3,3"/>
          <text x="${W - 8}" y="14" text-anchor="end" fill="#00d26a" font-size="9" font-family="monospace">LEADING</text>
          <text x="8" y="14" fill="#38bdf8" font-size="9" font-family="monospace">IMPROVING</text>
          <text x="${W - 8}" y="${H - 6}" text-anchor="end" fill="#ff9900" font-size="9" font-family="monospace">WEAKENING</text>
          <text x="8" y="${H - 6}" fill="#ff3b30" font-size="9" font-family="monospace">LAGGING</text>
          ${dots}
        </svg>
      `;
    } else if (tab === "kelly") {
      const rows = (md.quarter_kelly_table || [])
        .map(
          (r) => `<tr><td class="mono" style="color:var(--amber)">${r.win_rate_pct}%</td><td class="num mono">${r["rr_1.5"]}%</td><td class="num mono">${r["rr_2.0"]}%</td><td class="num mono pos">${r["rr_2.5"]}%</td><td class="num mono pos">${r["rr_3.0"]}%</td></tr>`
        )
        .join("");
      inner = `
        <div class="muted mono" style="font-size:10.5px;margin-bottom:5px">Quarter-Kelly (0.25× f*) Institutional Risk-Per-Trade Matrix</div>
        <table class="data-table compact-tbl">
          <thead><tr><th>Win Rate</th><th class="num">1.5R</th><th class="num">2.0R</th><th class="num">2.5R</th><th class="num">3.0R</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      `;
    }

    body.innerHTML = `
      <div class="wb-tabs">
        <button type="button" class="wb-tab ${tab === "mmf" ? "active" : ""}" data-mt="mmf">Kenya MMF &amp; T-Bills</button>
        <button type="button" class="wb-tab ${tab === "fg" ? "active" : ""}" data-mt="fg">Fear &amp; Greed</button>
        <button type="button" class="wb-tab ${tab === "rrg" ? "active" : ""}" data-mt="rrg">RRG Rotation</button>
        <button type="button" class="wb-tab ${tab === "kelly" ? "active" : ""}" data-mt="kelly">Kelly Sizer</button>
      </div>
      ${inner}
    `;
    body.querySelectorAll("[data-mt]").forEach((b) =>
      b.addEventListener("click", () => {
        wbState.widgetState.macroTab = b.dataset.mt;
        renderMacroDeskWidget(body, false);
      })
    );
    body.querySelectorAll("[data-pick-sym]").forEach((el) =>
      el.addEventListener("click", () => setLinkedSymbol(el.dataset.pickSym, "amber"))
    );
  }

  // ==================== 10. EMBEDDED 177-COUNTRY WORLD MACRO MAP (MAPS) ====================
  const WB_EUROZONE = new Set(["DEU", "FRA", "ITA", "ESP", "NLD", "BEL", "AUT", "PRT", "FIN", "IRL", "GRC", "SVK", "EST", "LVA", "LTU", "SVN", "HRV", "LUX"]);

  async function renderMapsWidget(body, force = false) {
    if (force || !wbState.cache.maps) {
      wbState.cache.maps = await apiGet("/api/terminal/maps");
    }
    if (!wbState.cache.worldPaths) {
      wbState.cache.worldPaths = await apiGet("/static/world-110m-paths.json");
    }
    const layer = wbState.widgetState.mapLayer || "policy";
    const mapObj = wbState.cache.maps.maps || wbState.cache.maps || {};
    const markers = mapObj.markers || [];
    const byIso3 = {};
    const byIso = {};
    let euMarker = null;
    markers.forEach((m) => {
      if (m.iso3) byIso3[m.iso3] = m;
      if (m.iso) byIso[m.iso] = m;
      if (m.iso === "EU") euMarker = m;
    });
    const fillOf = (m, isKe) => {
      if (isKe) return "rgba(255,153,0,0.58)";
      if (!m) return "#161d29";
      if (layer === "equity") return m.benchmark_chg_pct >= 0.4 ? "rgba(0,210,106,0.52)" : m.benchmark_chg_pct < -0.2 ? "rgba(255,59,48,0.48)" : "rgba(56,189,248,0.28)";
      if (layer === "gdp") return m.gdp_growth_pct >= 4.5 ? "rgba(0,210,106,0.52)" : m.gdp_growth_pct >= 2.0 ? "rgba(56,189,248,0.34)" : "rgba(255,153,0,0.28)";
      if (layer === "real") return m.real_rate_pct >= 4 ? "rgba(0,210,106,0.50)" : m.real_rate_pct >= 1.5 ? "rgba(255,153,0,0.42)" : "rgba(255,59,48,0.42)";
      return m.policy_rate_pct >= 9 ? "rgba(255,153,0,0.48)" : m.policy_rate_pct >= 4 ? "rgba(56,189,248,0.36)" : "rgba(0,210,106,0.30)";
    };

    const landPaths = (wbState.cache.worldPaths.countries || [])
      .map((f) => {
        const m = byIso3[f.id] || (WB_EUROZONE.has(f.id) ? euMarker : null);
        const isKe = f.id === "KEN";
        return `<path d="${f.d}" fill="${fillOf(m, isKe)}" stroke="${isKe ? "#ff9900" : "#263244"}" stroke-width="${isKe ? "1.3" : "0.45"}"><title>${esc(f.n || f.id)}${m ? ` · Rate ${m.policy_rate_pct}% · Real ${m.real_rate_pct}% · GDP ${m.gdp_growth_pct}%` : ""}</title></path>`;
      })
      .join("");

    const arcs = (mapObj.flow_corridors || [])
      .map((c) => {
        const a = byIso[c.from];
        const b = byIso[c.to];
        if (!a || !b) return "";
        const mx = (Number(a.x) + Number(b.x)) / 2;
        const my = Math.min(Number(a.y), Number(b.y)) - 26;
        const isKe = c.from === "KE" || c.to === "KE";
        return `<path d="M${a.x},${a.y} Q${mx.toFixed(1)},${my.toFixed(1)} ${b.x},${b.y}" fill="none" stroke="${isKe ? "rgba(255,153,0,0.52)" : "rgba(56,189,248,0.30)"}" stroke-width="${isKe ? "1.1" : "0.8"}" stroke-dasharray="3,3" />`;
      })
      .join("");

    const nodes = markers
      .filter((m) => !["TZ", "UG", "GH", "MA"].includes(m.iso))
      .map((m) => {
        const val = layer === "equity" ? `${m.benchmark_chg_pct >= 0 ? "+" : ""}${m.benchmark_chg_pct}%` : layer === "gdp" ? `${m.gdp_growth_pct}%` : layer === "real" ? `${m.real_rate_pct}%` : `${m.policy_rate_pct}%`;
        const isKe = m.iso === "KE";
        return `<g class="wb-clickable-row" data-pick-sym="${esc(m.benchmark_symbol || "SCOM")}">
          <circle cx="${m.x}" cy="${m.y}" r="${isKe ? 6.5 : 4.2}" fill="${isKe ? "#ff9900" : "#38bdf8"}" stroke="#0b0d10" stroke-width="1.2"/>
          <text x="${(Number(m.x) + 8).toFixed(1)}" y="${(Number(m.y) + 3).toFixed(1)}" fill="${isKe ? "#ff9900" : "#e6edf3"}" font-size="${isKe ? 10 : 8.5}" font-family="monospace" font-weight="${isKe ? "700" : "500"}">${esc(m.iso)} ${val}</text>
        </g>`;
      })
      .join("");

    body.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:6px;flex-wrap:wrap">
        <span class="muted mono" style="font-size:10.5px">Natural Earth 110m (177 Nations) · Kenya (KE) highlighted · Click any hub to link</span>
        <div class="seg-group">
          ${[["policy", "Policy Rate"], ["real", "Real Rate"], ["equity", "Equity 1D%"], ["gdp", "GDP %"]].map(([k, l]) => `<button type="button" class="seg-btn ${layer === k ? "active" : ""}" data-mlay="${k}">${l}</button>`).join("")}
        </div>
      </div>
      <svg viewBox="0 0 1000 480" style="width:100%;height:390px;background:#080c13;border:1px solid var(--border);border-radius:4px;display:block">
        ${landPaths}
        ${arcs}
        ${nodes}
      </svg>
    `;
    body.querySelectorAll("[data-mlay]").forEach((b) =>
      b.addEventListener("click", () => {
        wbState.widgetState.mapLayer = b.dataset.mlay;
        renderMapsWidget(body, false);
      })
    );
    body.querySelectorAll("[data-pick-sym]").forEach((el) =>
      el.addEventListener("click", () => setLinkedSymbol(el.dataset.pickSym, "amber"))
    );
  }

  // ==================== 11. FIXED INCOME & SOVEREIGN CDS (FI / SOVR / CRD) ====================
  async function renderFixedIncomeWidget(body, force = false) {
    if (force || !wbState.cache.fixedIncome) {
      wbState.cache.fixedIncome = await apiGet("/api/terminal/gloom/fixed-income");
    }
    const fi = wbState.cache.fixedIncome || {};
    const tab = wbState.widgetState.fiTab || "sovr";
    let inner = "";
    if (tab === "sovr") {
      inner = `<table class="data-table compact-tbl">
        <thead><tr><th>Country</th><th>Eurobond</th><th class="num">Yld%</th><th class="num">5Y CDS</th><th class="num">1M bp</th><th>Rating</th></tr></thead>
        <tbody>${(fi.sovereign_cds || [])
          .map(
            (r) => `<tr style="${r.iso === "KE" ? "background:rgba(255,153,0,0.08);font-weight:600" : ""}">
              <td style="color:${r.iso === "KE" ? "var(--amber)" : "var(--text)"}">${esc(r.country)}</td>
              <td class="mono muted" style="font-size:10px">${esc(r.eurobond)}</td>
              <td class="num mono">${fmtNum(r.yield_pct, 2)}%</td>
              <td class="num mono">${r.cds_5y_bps}</td>
              <td class="num mono ${r.chg_1m_bps <= 0 ? "pos" : "neg"}">${r.chg_1m_bps > 0 ? "+" : ""}${r.chg_1m_bps}</td>
              <td class="mono muted" style="font-size:10px">${esc(r.rating)}</td>
            </tr>`
          )
          .join("")}</tbody></table>`;
    } else if (tab === "cbk") {
      inner = `<table class="data-table compact-tbl">
        <thead><tr><th>Kenya Treasury Issue</th><th>Tenor</th><th class="num">Rate%</th><th>Tax</th><th class="num">Bid/Cov</th></tr></thead>
        <tbody>${(fi.cbk_bonds || [])
          .map(
            (b) => `<tr><td>${esc(b.issue)}</td><td class="mono">${esc(b.tenor)}</td><td class="num mono pos">${fmtNum(b.coupon_pct, 2)}%</td><td><span class="tag">${esc(b.tax_status)}</span></td><td class="num mono">${esc(b.bid_cover)}</td></tr>`
          )
          .join("")}</tbody></table>`;
    } else {
      inner = `<table class="data-table compact-tbl">
        <thead><tr><th>Credit Spread Index</th><th>Code</th><th class="num">OAS bp</th><th class="num">1W bp</th><th>Regime</th></tr></thead>
        <tbody>${(fi.credit_spreads || [])
          .map(
            (c) => `<tr><td>${esc(c.index)}</td><td class="mono" style="color:var(--amber)">${esc(c.code)}</td><td class="num mono">${c.oas_bps}</td><td class="num mono ${c.chg_1w_bps <= 0 ? "pos" : "neg"}">${c.chg_1w_bps > 0 ? "+" : ""}${c.chg_1w_bps}</td><td><span class="tag">${esc(c.regime)}</span></td></tr>`
          )
          .join("")}</tbody></table>`;
    }
    body.innerHTML = `
      <div class="wb-tabs">
        <button type="button" class="wb-tab ${tab === "sovr" ? "active" : ""}" data-fitab="sovr">Africa Eurobonds &amp; CDS</button>
        <button type="button" class="wb-tab ${tab === "cbk" ? "active" : ""}" data-fitab="cbk">CBK Bonds &amp; Auctions</button>
        <button type="button" class="wb-tab ${tab === "crd" ? "active" : ""}" data-fitab="crd">Global Credit OAS</button>
      </div>
      ${inner}
    `;
    body.querySelectorAll("[data-fitab]").forEach((b) =>
      b.addEventListener("click", () => {
        wbState.widgetState.fiTab = b.dataset.fitab;
        renderFixedIncomeWidget(body, false);
      })
    );
  }

  // ==================== 12. COMMODITIES & MARITIME CHOKEPOINTS (FUT / CHOKE) ====================
  async function renderCommoditiesWidget(body, force = false) {
    if (force || !wbState.cache.fixedIncome) {
      wbState.cache.fixedIncome = await apiGet("/api/terminal/gloom/fixed-income");
    }
    const fi = wbState.cache.fixedIncome || {};
    const tab = wbState.widgetState.commTab || "prices";
    const inner =
      tab === "choke"
        ? `<table class="data-table compact-tbl">
            <thead><tr><th>Corridor / Chokepoint</th><th>Status</th><th class="num">Flow</th><th>East Africa / Macro Exposure</th></tr></thead>
            <tbody>${(fi.chokepoints || [])
              .map(
                (c) => `<tr>
                  <td style="font-weight:600">${esc(c.corridor)}</td>
                  <td><span class="tag">${esc(c.status)}</span></td>
                  <td class="num mono" style="color:var(--amber)">${esc(c.transit_index)}</td>
                  <td class="muted" style="font-size:10.5px">${esc(c.exposure)}</td>
                </tr>`
              )
              .join("")}</tbody></table>`
        : `<table class="data-table compact-tbl">
            <thead><tr><th>Code</th><th>Commodity / Benchmark</th><th class="num">Price</th><th class="num">1D%</th><th>Unit</th></tr></thead>
            <tbody>${(fi.commodities || [])
              .map(
                (c) => `<tr class="${c.clickable ? "wb-clickable-row" : ""}" ${c.clickable ? `data-pick-sym="${esc(c.symbol)}"` : ""}>
                  <td class="mono" style="color:var(--amber);font-weight:600">${esc(c.symbol)}</td>
                  <td>${esc(c.name)}</td>
                  <td class="num mono">${fmtNum(c.price, 2)}</td>
                  <td class="num mono ${clsPnl(c.chg_pct)}">${fmtPct(c.chg_pct)}</td>
                  <td class="muted mono" style="font-size:10px">${esc(c.unit)}</td>
                </tr>`
              )
              .join("")}</tbody></table>`;
    body.innerHTML = `
      <div class="wb-tabs">
        <button type="button" class="wb-tab ${tab === "prices" ? "active" : ""}" data-ctab="prices">Metals, Oil &amp; KE Tea/Coffee</button>
        <button type="button" class="wb-tab ${tab === "choke" ? "active" : ""}" data-ctab="choke">Maritime Chokepoints (CHOKE)</button>
      </div>
      ${inner}
    `;
    body.querySelectorAll("[data-ctab]").forEach((b) =>
      b.addEventListener("click", () => {
        wbState.widgetState.commTab = b.dataset.ctab;
        renderCommoditiesWidget(body, false);
      })
    );
    body.querySelectorAll("[data-pick-sym]").forEach((el) =>
      el.addEventListener("click", () => setLinkedSymbol(el.dataset.pickSym, "amber"))
    );
  }

  // ==================== 13. FUNCTION DIRECTORY & WATCHLISTS (DOCS / WL) ====================
  async function renderDirectoryWidget(body, force = false) {
    if (force || !wbState.cache.directory) {
      wbState.cache.directory = await apiGet("/api/terminal/gloom/directory");
    }
    if (force || !wbState.cache.watchlists) {
      wbState.cache.watchlists = await apiGet("/api/terminal/watchlists");
    }
    const tab = wbState.widgetState.dirTab || "funcs";
    let inner = "";
    if (tab === "wl") {
      const wls = wbState.cache.watchlists.watchlists || {};
      inner = Object.entries(wls)
        .map(
          ([name, rows]) => `
          <div class="sub-head" style="margin:6px 0 3px;color:var(--amber)">${esc(name)}</div>
          <table class="data-table compact-tbl"><tbody>
            ${(rows || [])
              .map(
                (q) => `<tr class="wb-clickable-row" data-pick-sym="${esc(q.symbol)}">
                  <td class="mono" style="color:var(--amber);font-weight:600">${esc(q.symbol)}</td>
                  <td>${esc(q.name)}</td>
                  <td class="num mono">${fmtNum(q.price, q.digits || 2)}</td>
                  <td class="num mono ${clsPnl(q.change_pct)}">${fmtPct(q.change_pct)}</td>
                </tr>`
              )
              .join("")}
          </tbody></table>`
        )
        .join("");
    } else {
      const q = (wbState.widgetState.dirQuery || "").toLowerCase();
      const fns = (wbState.cache.directory.functions || []).filter(
        (f) => !q || `${f.code} ${f.category} ${f.name}`.toLowerCase().includes(q)
      );
      inner = `
        <input type="search" class="ctrl-input mono wb-dir-search" style="width:100%;padding:3px 7px;font-size:11px;margin-bottom:6px" value="${esc(wbState.widgetState.dirQuery)}" placeholder="Search all <GO> functions (e.g. OMON, SOVR, MMF, HDS)…" />
        <table class="data-table compact-tbl">
          <thead><tr><th>Code</th><th>Domain</th><th>Capability (Click to launch)</th></tr></thead>
          <tbody>${fns
            .map(
              (f) => `<tr class="wb-clickable-row" data-run-go="${esc(f.example)}">
                <td class="mono" style="color:var(--amber);font-weight:700">${esc(f.code)}</td>
                <td class="muted" style="font-size:10px">${esc(f.category)}</td>
                <td style="font-size:11px">${esc(f.name)}</td>
              </tr>`
            )
            .join("")}</tbody>
        </table>
      `;
    }
    body.innerHTML = `
      <div class="wb-tabs">
        <button type="button" class="wb-tab ${tab === "funcs" ? "active" : ""}" data-dtab="funcs">All &lt;GO&gt; Functions (DOCS)</button>
        <button type="button" class="wb-tab ${tab === "wl" ? "active" : ""}" data-dtab="wl">Watchlists (WL)</button>
      </div>
      ${inner}
    `;
    body.querySelectorAll("[data-dtab]").forEach((b) =>
      b.addEventListener("click", () => {
        wbState.widgetState.dirTab = b.dataset.dtab;
        renderDirectoryWidget(body, false);
      })
    );
    body.querySelectorAll("[data-pick-sym]").forEach((el) =>
      el.addEventListener("click", () => setLinkedSymbol(el.dataset.pickSym, "amber"))
    );
    body.querySelectorAll("[data-run-go]").forEach((el) =>
      el.addEventListener("click", () => {
        const cmd = el.dataset.runGo;
        const inp = document.getElementById("global-go-input");
        const frm = document.getElementById("global-go-form");
        if (inp && frm && cmd) {
          inp.value = cmd;
          frm.dispatchEvent(new Event("submit", { cancelable: true }));
        }
      })
    );
    const sInp = body.querySelector(".wb-dir-search");
    if (sInp) {
      sInp.addEventListener("input", () => {
        wbState.widgetState.dirQuery = sInp.value;
        renderDirectoryWidget(body, false);
        const nxt = body.querySelector(".wb-dir-search");
        if (nxt) {
          nxt.focus();
          nxt.setSelectionRange(nxt.value.length, nxt.value.length);
        }
      });
    }
  }

  // ==================== 14. LIVE BOTS & FX CROSSES (BOTS / FXC) ====================
  async function renderBotsWidget(body, force = false) {
    if (force || !wbState.cache.state) {
      wbState.cache.state = await apiGet("/api/state");
    }
    const st = wbState.cache.state || {};
    const acct = st.account || {};
    const fleet = Object.values(st.fleet || {});
    const pos = st.positions || [];
    body.innerHTML = `
      <div class="wb-kpi-grid">
        <div class="wb-kpi"><div class="wb-kpi-lbl">MT5 Equity</div><div class="wb-kpi-val">$${fmtNum(acct.equity || 0, 2)}</div></div>
        <div class="wb-kpi"><div class="wb-kpi-lbl">Floating P&amp;L</div><div class="wb-kpi-val ${clsPnl(acct.floating_pnl)}">$${fmtNum(acct.floating_pnl || 0, 2)}</div></div>
        <div class="wb-kpi"><div class="wb-kpi-lbl">Open Positions</div><div class="wb-kpi-val">${pos.length}</div></div>
      </div>
      <table class="data-table compact-tbl">
        <thead><tr><th>Bot</th><th>Status</th><th class="num">Risk %</th><th>Stage</th></tr></thead>
        <tbody>
          ${fleet
            .map(
              (b) => `<tr><td class="mono">${esc(b.display_name || b.bot_id)}</td><td class="${b.enabled ? "pos" : "muted"} mono">${b.enabled ? "LIVE" : "PAUSED"}</td><td class="num mono">${fmtNum(b.effective_risk_pct ?? b.base_risk_pct ?? 0, 2)}%</td><td class="mono muted">${esc(st.lab?.promotion_stages?.[b.bot_id] || "FULL_LIVE")}</td></tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;
  }

  // ==================== 15-20. TERMINAL v3 WALL STREET DESK WIDGETS ====================
  function openFullDesk(cmd) {
    if (window.JervisDesksPro?.routeGoCommand) window.JervisDesksPro.routeGoCommand(cmd);
  }

  async function renderAltdWidget(w, body) {
    const sym = symbolForWidget(w);
    const data = await apiGet(`/api/terminal/v3/altd?symbol=${encodeURIComponent(sym)}`);
    body.innerHTML = `
      <div class="item-head" style="margin-bottom:6px"><strong style="font-size:11px">${esc(data.title)}</strong><button type="button" class="btn-secondary wb-open-desk" data-dcmd="ALTD">Open ALTD</button></div>
      <table class="data-table compact-tbl mono">
        <thead><tr><th>Peer</th><th class="num">Foot YoY</th><th class="num">Web YoY</th><th class="num">Spread</th><th>Signal</th></tr></thead>
        <tbody>${(data.divergence_table || []).map((r) => `<tr><td><strong>${esc(r.symbol)}</strong></td><td class="num ${clsPnl(r.foot_yoy)}">${r.foot_yoy}%</td><td class="num ${clsPnl(r.web_yoy)}">${r.web_yoy}%</td><td class="num ${clsPnl(r.web_minus_foot)}">${r.web_minus_foot}pp</td><td>${esc(r.signal)}</td></tr>`).join("")}</tbody>
      </table>`;
    body.querySelector(".wb-open-desk")?.addEventListener("click", () => openFullDesk(`${sym} ALTD`));
  }

  async function renderImapTreeWidget(body) {
    const data = await apiGet("/api/terminal/v3/imap-treemap?universe=ALL");
    body.innerHTML = `
      <div class="item-head" style="margin-bottom:6px"><span class="mono muted">${data.tile_count} weighted tiles</span><button type="button" class="btn-secondary wb-open-desk" data-dcmd="ALTD">Full Treemap</button></div>
      <table class="data-table compact-tbl mono">
        <thead><tr><th>Sector</th><th class="num">Assets</th><th class="num">Wtd Chg %</th></tr></thead>
        <tbody>${(data.sectors || []).map((s) => `<tr><td><strong>${esc(s.sector)}</strong></td><td class="num">${s.count}</td><td class="num ${clsPnl(s.avg_change_pct)}">${fmtPct(s.avg_change_pct)}</td></tr>`).join("")}</tbody>
      </table>`;
    body.querySelector(".wb-open-desk")?.addEventListener("click", () => openFullDesk("ALTD"));
  }

  async function renderMyqWidget(body) {
    const data = await apiGet("/api/terminal/v3/myq?pair=USDKES");
    body.innerHTML = `
      <div class="item-head" style="margin-bottom:6px"><span class="mono"><strong>${esc(data.pair)}</strong> Spot ${data.spot} (${data.rate_diff_bps >= 0 ? "+" : ""}${data.rate_diff_bps} bps)</span><button type="button" class="btn-secondary wb-open-desk" data-dcmd="MYQ">Open MYQ</button></div>
      <table class="data-table compact-tbl mono">
        <thead><tr><th>Tenor</th><th class="num">Bid Pts</th><th class="num">Ask Pts</th><th class="num">Outright</th></tr></thead>
        <tbody>${(data.standard_swaps || []).slice(0, 7).map((s) => `<tr><td><strong>${esc(s.tenor)}</strong></td><td class="num pos">${s.bid_pts}</td><td class="num neg">${s.ask_pts}</td><td class="num">${s.outright_bid}/${s.outright_ask}</td></tr>`).join("")}</tbody>
      </table>`;
    body.querySelector(".wb-open-desk")?.addEventListener("click", () => openFullDesk("USDKES MYQ"));
  }

  async function renderDebateWidget(w, body) {
    const sym = symbolForWidget(w) || "XAUUSD";
    const resp = await fetch("/api/terminal/v3/debate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ symbol: sym }) });
    if (!resp.ok) throw new Error(`Debate HTTP ${resp.status}`);
    const d = await resp.json();
    body.innerHTML = `
      <div class="item-head" style="margin-bottom:6px"><span class="pill ${d.verdict === "GO" ? "green" : d.verdict === "NO-GO" ? "red" : "amber"}">${esc(d.verdict)}</span> <strong class="mono">${esc(d.symbol)} ${esc(d.side)} (${d.conviction_score}/100)</strong><button type="button" class="btn-secondary wb-open-desk">Full Debate</button></div>
      <div class="wb-kpi-grid">
        <div class="wb-kpi"><div class="wb-kpi-lbl">Entry / Stop</div><div class="wb-kpi-val mono">${d.trade_plan?.entry} / ${d.trade_plan?.stop}</div></div>
        <div class="wb-kpi"><div class="wb-kpi-lbl">TP1 / TP2</div><div class="wb-kpi-val mono pos">${d.trade_plan?.tp1_1_5r} / ${d.trade_plan?.tp2_3_0r}</div></div>
        <div class="wb-kpi"><div class="wb-kpi-lbl">TimesFM Scalar</div><div class="wb-kpi-val mono">${d.vol_sizing?.vol_scalar}x ($${d.vol_sizing?.recommended_notional_usd})</div></div>
      </div>`;
    body.querySelector(".wb-open-desk")?.addEventListener("click", () => openFullDesk(`${sym} DEBATE`));
  }

  async function renderFlowWidget(w, body) {
    const sym = symbolForWidget(w) || "BTCUSDT";
    const d = await apiGet(`/api/terminal/v3/order-flow/${encodeURIComponent(sym)}`);
    body.innerHTML = `
      <div class="item-head" style="margin-bottom:6px"><span class="mono"><strong>${esc(d.symbol)}</strong> Imb <b class="${clsPnl(d.book_imbalance_pct)}">${d.book_imbalance_pct >= 0 ? "+" : ""}${d.book_imbalance_pct}%</b></span><button type="button" class="btn-secondary wb-open-desk">Open FLOW</button></div>
      <div class="muted mono" style="font-size:10px;margin-bottom:4px">Naked Levels: ${(d.naked_levels || []).slice(0, 3).map((l) => `${l.type} ${l.price}`).join(" · ") || "None"}</div>
      <table class="data-table compact-tbl mono">
        <thead><tr><th>Wall</th><th>Level</th><th class="num">Peak $</th></tr></thead>
        <tbody>${(d.wall_events || []).slice(0, 5).map((ev) => `<tr><td><span class="pill ${ev.status === "PULLED" ? "red" : ev.status === "EATEN" ? "green" : "amber"}">${esc(ev.status)}</span></td><td>${esc(ev.side)} @ ${ev.price}</td><td class="num">$${Number(ev.peak_usd).toLocaleString()}</td></tr>`).join("")}</tbody>
      </table>`;
    body.querySelector(".wb-open-desk")?.addEventListener("click", () => openFullDesk(`${sym} FLOW`));
  }

  async function renderFanWidget(w, body) {
    const sym = symbolForWidget(w) || "BTCUSDT";
    const resp = await fetch("/api/terminal/v3/fan-replay", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ symbol: sym }) });
    if (!resp.ok) throw new Error(`Fan replay HTTP ${resp.status}`);
    const d = await resp.json();
    const rp = d.replay || {};
    body.innerHTML = `
      <div class="item-head" style="margin-bottom:6px"><span class="pill ${rp.verdict === "PASS" ? "green" : rp.verdict === "BLOCK" ? "red" : "amber"}">REPLAY: ${esc(rp.verdict)}</span> <span class="mono">${d.pct_ending_higher}% Up</span><button type="button" class="btn-secondary wb-open-desk">Open FAN</button></div>
      <div class="wb-kpi-grid">
        <div class="wb-kpi"><div class="wb-kpi-lbl">1k Sim Target 1st</div><div class="wb-kpi-val pos">${rp.simulated_1000?.target_first_pct}%</div></div>
        <div class="wb-kpi"><div class="wb-kpi-lbl">1k Sim Stop 1st</div><div class="wb-kpi-val neg">${rp.simulated_1000?.stop_first_pct}%</div></div>
        <div class="wb-kpi"><div class="wb-kpi-lbl">Expected R</div><div class="wb-kpi-val ${clsPnl(rp.simulated_1000?.expected_r)}">${rp.simulated_1000?.expected_r}R</div></div>
      </div>`;
    body.querySelector(".wb-open-desk")?.addEventListener("click", () => openFullDesk(`${sym} FAN`));
  }

  // ==================== BLOOMBERG PRO SUITE WIDGETS (L6/L7) ====================
  async function renderPerpMonitorWidget(body) {
    const sector = wbState.widgetState.monSector || "ALL";
    const d = await apiGet(`/api/terminal/suite/mon?sector=${encodeURIComponent(sector)}&limit=18`);
    const tabs = (d.available_sectors || ["ALL", "PERPS", "CRYPTO", "NSE", "FX"])
      .map((s) => `<button type="button" class="wb-chip ${s === sector ? "active" : ""}" data-mon-sec="${esc(s)}">${esc(s)}</button>`)
      .join("");
    const rows = (d.rows || [])
      .map(
        (r) =>
          `<tr class="wb-click-row" data-sym="${esc(r.symbol)}"><td><b>${esc(r.symbol)}</b></td><td class="muted">${esc(r.venue || r.sector)}</td><td class="mono">${fmtNum(r.last, r.last < 10 ? 4 : 2)}</td><td class="mono ${clsPnl(r.change_24h_pct)}">${fmtPct(r.change_24h_pct)}</td><td class="mono">${r.funding_ann_pct ? fmtPct(r.funding_ann_pct) : "—"}</td></tr>`
      )
      .join("");
    body.innerHTML = `<div class="wb-tabs" style="margin-bottom:6px">${tabs}</div><table class="tbl-compact" style="width:100%"><thead><tr><th>Symbol</th><th>Venue</th><th>Last</th><th>24H</th><th>Fund Ann</th></tr></thead><tbody>${rows}</tbody></table>`;
    body.querySelectorAll("[data-mon-sec]").forEach((btn) =>
      btn.addEventListener("click", () => {
        wbState.widgetState.monSector = btn.dataset.monSec;
        renderPerpMonitorWidget(body);
      })
    );
    body.querySelectorAll(".wb-click-row").forEach((tr) =>
      tr.addEventListener("click", () => setLinkedSymbol(tr.dataset.sym, "cyan"))
    );
  }

  async function renderOrderBookWidget(w, body) {
    const sym = symbolForWidget(w) || "BTCUSDT";
    const d = await apiGet(`/api/terminal/suite/book/${encodeURIComponent(sym)}`);
    const bids = (d.bids || []).slice(0, 6).map((b) => `<tr><td class="pos mono">${b.price}</td><td class="mono">${b.size}</td><td class="mono muted">$${Math.round(b.notional_usd || 0).toLocaleString()}</td></tr>`).join("");
    const asks = (d.asks || []).slice(0, 6).map((a) => `<tr><td class="neg mono">${a.price}</td><td class="mono">${a.size}</td><td class="mono muted">$${Math.round(a.notional_usd || 0).toLocaleString()}</td></tr>`).join("");
    body.innerHTML = `<div class="mono" style="font-size:11px;margin-bottom:6px"><b>${esc(sym)}</b> · Microprice <b>${d.microprice}</b> · Spread <b>${d.spread_bps} bps</b> · OBI <b>${d.obi?.obi ?? 0}</b></div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
        <table class="tbl-compact"><thead><tr><th>Bid</th><th>Qty</th><th>Notional</th></tr></thead><tbody>${bids}</tbody></table>
        <table class="tbl-compact"><thead><tr><th>Ask</th><th>Qty</th><th>Notional</th></tr></thead><tbody>${asks}</tbody></table>
      </div>`;
  }

  async function renderVolSurfaceWidget(w, body) {
    const sym = symbolForWidget(w) || "SPY";
    const d = await apiGet(`/api/terminal/suite/ovol/${encodeURIComponent(sym)}`);
    const rows = (d.bsm_theo_chain || [])
      .map((c) => `<tr><td><b>${c.strike}</b></td><td class="mono">${c.iv_pct}%</td><td class="mono">${c.call_bsm_theo}</td><td class="mono">${c.put_bsm_theo}</td><td class="mono">${c.finish_prob_pct}% / ${c.touch_prob_pct}%</td></tr>`)
      .join("");
    body.innerHTML = `<div class="mono" style="font-size:11px;margin-bottom:6px"><b>${esc(sym)}</b> Spot ${d.spot} · RV21 <b>${d.realized_vol_21d_pct}%</b> · IV <b>${d.iv_back_pct}%</b> · VRP <b>${d.vrp_spread_pts}pts</b> (${esc(d.vrp_signal)}) · FwdVol <b>${d.forward_vol_pct}%</b> · 1σ/d <b>±${d.daily_1sigma_rule_pct}%</b></div>
      <table class="tbl-compact" style="width:100%"><thead><tr><th>Strike</th><th>IV</th><th>Call</th><th>Put</th><th>Fin / Touch</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  async function renderTradingPitWidget(body) {
    const d = await apiGet("/api/terminal/suite/pit");
    const items = (d.posts || [])
      .map(
        (p) =>
          `<div style="padding:6px 0;border-bottom:1px solid var(--border);font-size:11px"><div class="mono"><b>${esc(p.headline)}</b> <span class="pos">[Verified: ${p.quote_verification?.quote_verified ? "YES" : "NO"}]</span></div><div class="muted">${esc(p.thesis)}</div></div>`
      )
      .join("");
    body.innerHTML = items || `<div class="muted mono">No Trading Pit posts yet.</div>`;
  }

  async function renderVcpScannerWidget(body) {
    const d = await apiGet("/api/terminal/suite/vcp?scope=ALL&limit=10");
    const rows = (d.setups || [])
      .map(
        (s) =>
          `<tr class="wb-click-row" data-sym="${esc(s.symbol)}"><td><b>${esc(s.symbol)}</b></td><td class="mono">${s.pivot_price} (${fmtPct(s.dist_to_pivot_pct)})</td><td class="mono">${s.base_depth_pct}%</td><td class="mono">${s.vol_multiple}×</td><td><b>${esc(s.stage)}</b></td><td class="mono">${s.vcp_score}</td></tr>`
      )
      .join("");
    body.innerHTML = `<table class="tbl-compact" style="width:100%"><thead><tr><th>Sym</th><th>Pivot (Dist)</th><th>Depth</th><th>Vol×</th><th>Stage</th><th>Score</th></tr></thead><tbody>${rows}</tbody></table>`;
    body.querySelectorAll(".wb-click-row").forEach((tr) =>
      tr.addEventListener("click", () => setLinkedSymbol(tr.dataset.sym, "amber"))
    );
  }

  async function renderPropOptimizerWidget(body) {
    const d = await apiGet("/api/terminal/suite/prop?n_sims=1000");
    const rows = (d.tiers || [])
      .map(
        (t) =>
          `<tr><td><b>${t.bullets}b</b> ($${t.risk_per_trade_usd})</td><td class="mono">${t.pass_rate_pct}%</td><td class="mono">${t.avg_trades_to_finish}</td><td class="mono">$${t.cost_per_funded_usd}</td><td class="mono">${t.funded_per_100_trades}</td><td class="mono ${clsPnl(t.expected_value_per_ticket_usd)}">$${t.expected_value_per_ticket_usd}</td></tr>`
      )
      .join("");
    body.innerHTML = `<div class="mono" style="font-size:11px;margin-bottom:6px">Best: <b>${d.recommended_bullets} bullets ($${d.recommended_risk_usd}/trade)</b> · Target $${d.profit_target_usd} / DD $${d.max_drawdown_usd}</div>
      <table class="tbl-compact" style="width:100%"><thead><tr><th>Sizing</th><th>Pass</th><th>Trds</th><th>$/Fund</th><th>F/100T</th><th>EV/Tkt</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  async function renderPineConfluenceWidget(body) {
    const tf = wbState.widgetState.pineTf || "M15";
    const d = await apiGet(`/api/terminal/suite/pine?timeframe=${encodeURIComponent(tf)}`);
    const tfBtns = ["M15", "H1", "H4", "D1"]
      .map((t) => `<button type="button" class="wb-chip ${t === tf ? "active" : ""}" data-pine-tf="${t}">${t}</button>`)
      .join("");
    const rows = (d.setups || [])
      .map((s) => {
        const sig = String(s.signal || "SKIP");
        const pillCls = sig === "LONG" ? "green" : sig === "SHORT" ? "red" : "amber";
        const tp = s.trade_plan || {};
        return `<tr class="wb-click-row" data-sym="${esc(s.symbol)}">
          <td><b>${esc(s.symbol)}</b><div class="muted" style="font-size:10px">${esc(s.candle_json_packet?.body_wick?.candle_type || "")}</div></td>
          <td><span class="pill ${pillCls}">${esc(sig)}</span></td>
          <td class="mono"><b>${s.confluence_score ?? 0}</b>/100 (${esc(s.factors_passed || "0/5")})</td>
          <td class="mono">${tp.entry ?? "—"}</td>
          <td class="mono neg">${tp.stop_loss_1r ?? "—"}</td>
          <td class="mono pos">${tp.t1_be_trail ?? "—"} / ${tp.t2_runner ?? "—"}</td>
        </tr>`;
      })
      .join("");
    const topJson = d.top_setup?.candle_json_packet ? JSON.stringify(d.top_setup.candle_json_packet, null, 2) : "";
    body.innerHTML = `<div class="wb-tabs" style="margin-bottom:6px;display:flex;align-items:center;gap:6px;flex-wrap:wrap">
        ${tfBtns}
        <span class="mono muted" style="font-size:10.5px;margin-left:auto">Gate ≥${d.threshold ?? 70} · ${d.actionable_count ?? 0}/${d.pairs_scanned ?? 6} Active · Auto-BE @ T1</span>
      </div>
      <table class="tbl-compact" style="width:100%">
        <thead><tr><th>Pair</th><th>Signal</th><th>Score</th><th>Entry</th><th>1R Stop</th><th>T1 (BE) / T2</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
      ${topJson ? `<details style="margin-top:6px"><summary class="mono muted" style="font-size:10.5px;cursor:pointer">Closed-Candle JSON Packet (${esc(d.top_setup.symbol)})</summary><pre class="mono" style="font-size:10px;max-height:130px;overflow:auto;margin:4px 0 0;padding:6px;background:rgba(0,0,0,0.25);border-radius:6px">${esc(topJson)}</pre></details>` : ""}`;
    body.querySelectorAll("[data-pine-tf]").forEach((btn) =>
      btn.addEventListener("click", () => {
        wbState.widgetState.pineTf = btn.dataset.pineTf;
        renderPineConfluenceWidget(body);
      })
    );
    body.querySelectorAll(".wb-click-row").forEach((tr) =>
      tr.addEventListener("click", () => setLinkedSymbol(tr.dataset.sym, "cyan"))
    );
  }

  async function renderCoachAutopsyWidget(body) {
    const [autopsy, killsw] = await Promise.all([
      apiGet("/api/quant-os/research/autopsy"),
      apiGet("/api/quant-os/wall/kill-switches"),
    ]);
    const checks = (killsw.checks || [])
      .map(
        (c) =>
          `<div style="display:flex;justify-content:space-between;font-size:11px;padding:3px 0;border-bottom:1px solid var(--border)">
            <span>${esc(c.label)}</span>
            <span class="mono ${c.tripped ? "neg" : "pos"}">${c.value}${esc(c.unit)} / ${c.limit}${esc(c.unit)} ${c.tripped ? "TRIPPED" : "OK"}</span>
          </div>`
      )
      .join("");
    body.innerHTML = `<div class="mono" style="font-size:11px;margin-bottom:6px">
        Coach Autopsy (${autopsy.trades_analyzed ?? 0} trades): WR <b>${autopsy.win_rate_pct ?? 0}%</b> · PF <b>${autopsy.profit_factor ?? 0}</b> · Slip Gap <b>${autopsy.avg_slippage_gap_pct ?? 0}%</b> · Exam ≥ <b>${esc(autopsy.exam_cutoff_date || "2026-11-01")}</b>
      </div>
      <div style="font-size:11px;padding:6px 8px;border-left:2px solid var(--accent);margin-bottom:6px;background:rgba(255,255,255,0.03)">
        <b>Lesson:</b> ${esc(autopsy.lesson_of_the_day || "—")}
      </div>
      <div class="mono" style="font-size:10.5px;margin-bottom:4px"><b>6-Trigger Kill Switches</b> (${killsw.tripped_count ?? 0} tripped · MT5 Insulated)</div>
      ${checks}`;
  }

  // ==================== INIT & PUBLIC HOOKS ====================
  function bindToolbar() {
    document.querySelectorAll("#wb-layout-presets .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        const key = b.dataset.preset;
        if (!PRESETS[key]) return;
        wbState.preset = key;
        wbState.maximizedId = null;
        wbState.widgets = PRESETS[key].map((w) => ({ ...w }));
        saveLayout();
        renderGrid();
        loadAllWidgets();
      });
    });

    const addBtn = document.getElementById("btn-wb-add-widget");
    const addMenu = document.getElementById("wb-add-menu");
    if (addBtn && addMenu) {
      addBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        addMenu.classList.toggle("hidden");
      });
      document.addEventListener("click", () => addMenu.classList.add("hidden"));
    }

    const refBtn = document.getElementById("btn-wb-refresh");
    if (refBtn) refBtn.addEventListener("click", () => loadAllWidgets(true));

    const rstBtn = document.getElementById("btn-wb-reset");
    if (rstBtn) {
      rstBtn.addEventListener("click", () => {
        wbState.preset = "research";
        wbState.maximizedId = null;
        wbState.widgets = PRESETS.research.map((w) => ({ ...w }));
        wbState.linkedSymbols = { amber: "SCOM", cyan: "EURUSD" };
        saveLayout();
        renderGrid();
        loadAllWidgets(true);
      });
    }

    const jumpForm = document.getElementById("wb-ticker-jump-form");
    const jumpInp = document.getElementById("wb-ticker-jump-input");
    if (jumpForm && jumpInp) {
      jumpForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const raw = jumpInp.value.trim().split(/\s+/)[0];
        if (raw) {
          setLinkedSymbol(raw, "amber");
          jumpInp.value = "";
        }
      });
    }
  }

  function initWorkbench() {
    if (wbState.initialized) {
      loadAllWidgets(false);
      return;
    }
    wbState.initialized = true;
    loadLayout();
    renderAddMenu();
    bindToolbar();
    renderGrid();
    loadAllWidgets(false);
  }

  window.loadWorkbenchView = initWorkbench;

  window.openWorkbenchPreset = function openWorkbenchPreset(presetKey) {
    if (!wbState.initialized) {
      wbState.initialized = true;
      loadLayout();
      renderAddMenu();
      bindToolbar();
    }
    if (PRESETS[presetKey]) {
      wbState.preset = presetKey;
      wbState.maximizedId = null;
      wbState.widgets = PRESETS[presetKey].map((w) => ({ ...w }));
      saveLayout();
      renderGrid();
    }
    if (typeof window.switchView === "function") {
      window.switchView("workbench");
    } else {
      document.querySelector('.nav-btn[data-view="workbench"]')?.click();
    }
    loadAllWidgets(true);
  };

  window.openWorkbenchCommand = function openWorkbenchCommand(fn, ticker) {
    if (!wbState.initialized) {
      wbState.initialized = true;
      loadLayout();
      renderAddMenu();
      bindToolbar();
    }
    if (ticker) wbState.linkedSymbols.amber = String(ticker).toUpperCase().trim();
    const tabMap = {
      ANR: "analysts",
      RDCF: "analysts",
      OMON: "options",
      RV: "peers",
      ERN: "events",
      FIL: "filings",
      FA: "financials",
      DES: "overview",
      HDS: "holders",
      SPLC: "holders",
      EXPO: "holders",
      SEAS: "holders",
    };
    const macroMap = { FG: "fg", FNG: "fg", MMF: "mmf", AUCT: "mmf", RRG: "rrg", KELLY: "kelly" };
    if (tabMap[fn]) {
      wbState.widgetState.researchTab = tabMap[fn];
      if (!wbState.widgets.some((w) => w.type === "research")) {
        wbState.preset = "research";
        wbState.widgets = PRESETS.research.map((w) => ({ ...w }));
      }
    } else if (macroMap[fn]) {
      wbState.widgetState.macroTab = macroMap[fn];
      if (!wbState.widgets.some((w) => w.type === "macro_desk")) {
        wbState.preset = "kenya_nse";
        wbState.widgets = PRESETS.kenya_nse.map((w) => ({ ...w }));
      }
    } else if (["FI", "SOVR", "CDS", "CDX", "CRD"].includes(fn)) {
      wbState.widgetState.fiTab = fn === "CRD" || fn === "CDX" ? "crd" : "sovr";
      if (!wbState.widgets.some((w) => w.type === "fixed_income")) {
        wbState.preset = "macro";
        wbState.widgets = PRESETS.macro.map((w) => ({ ...w }));
      }
    } else if (["CHOKE", "FUT"].includes(fn)) {
      wbState.widgetState.commTab = fn === "CHOKE" ? "choke" : "prices";
      if (!wbState.widgets.some((w) => w.type === "commodities")) {
        wbState.preset = "macro";
        wbState.widgets = PRESETS.macro.map((w) => ({ ...w }));
      }
    } else if (["DOCS", "HELP"].includes(fn)) {
      if (!wbState.widgets.some((w) => w.type === "directory")) {
        wbState.widgets.unshift({ id: `w_dir_${Date.now().toString(36)}`, type: "directory", span: 6, tall: 0, link: "none" });
      }
    } else if (fn === "SECP") {
      wbState.widgetState.sectorMode = "sectors";
    }
    saveLayout();
    renderGrid();
    const alreadyWorkbench = document.getElementById("view-workbench") && !document.getElementById("view-workbench").classList.contains("hidden");
    if (!alreadyWorkbench) {
      if (typeof window.switchView === "function") {
        window.switchView("workbench");
      } else if (window.JervisApp?.switchView) {
        window.JervisApp.switchView("workbench");
      } else {
        const btn = document.querySelector('.nav-btn[data-view="workbench"]');
        btn?.click();
      }
    } else {
      loadAllWidgets(true);
    }
  };
})();
