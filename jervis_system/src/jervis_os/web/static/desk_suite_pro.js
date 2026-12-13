/* Jervis Bloomberg Pro Institutional Suite (bloomberg_pro.js)
 *
 * Implements the high-density visual workstations from the Bloomberg / Vol Desk / Fincept / Gloomberg specs:
 *   1. FXIP <GO> — Live 1s SSE FX & Gold Dealing Tiles (big-figure / large-pip split Bid-Ask + tick flash)
 *   2. Fear & Greed Arc Gauge + 30-day sparkline
 *   3. VOL DESK <GO> — Interactive Draggable 3D Implied Volatility Surface (Canvas3D + thermal colormap + ATM ridge),
 *      Term Structure Curve, IV30/IV90/HV20 History, 30D Black-Scholes Greeks & Rich/Cheap Scanner
 *   4. G <GO> — Multi-Series Macro Overlay Chart with Dual Y-Axis, Normalize % & Vertical Crimson Stress/Recession Bands
 *   5. TRADE VIZ — Interactive Radial Bilateral Trade & Capital Flow Graph linked to live FX/Energy
 *   6. DRSK <GO> — Merton Credit & Default Risk Model (1Y PD%, Grade, 5Y Model CDS, live Debt stress, PD vs Price chart, Peer ranges)
 *   7. Sector Donut Wheel + Leading / Lagging Movers
 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const A = () => window.JervisApp;

  const bbg = {
    fxipPrices: {},
    volData: null,
    volYaw: -0.62,
    volPitch: 0.48,
    volDrag: null,
    tradeHub: "US",
    wheelScope: "NSE",
    loadedOnce: false,
  };

  // ================= 1. FXIP LIVE DEALING TILES (Image 11) =================
  function renderFxipTiles(data) {
    const grid = $("bbg-fxip-grid");
    if (!grid || !data?.tiles) return;
    grid.innerHTML = data.tiles
      .map((t) => {
        const up = Number(t.change_pct || 0) >= 0;
        const [bp0, bp1, bp2] = t.bid_parts || ["", t.bid, ""];
        const [ap0, ap1, ap2] = t.ask_parts || ["", t.ask, ""];
        return `<div class="fxip-tile" data-fxipsym="${A().esc(t.symbol)}">
          <div class="fxip-head">
            <strong>${A().esc(t.symbol)}</strong>
            <span class="mono ${up ? "pos" : "neg"}">${up ? "+" : ""}${Number(t.change_pct || 0).toFixed(2)}%</span>
          </div>
          <div class="fxip-ba-row">
            <div class="fxip-side fxip-bid">
              <div class="fxip-lbl">BID</div>
              <div class="fxip-px mono"><span class="fxip-pre">${A().esc(bp0)}</span><span class="fxip-big">${A().esc(bp1)}</span><sup class="fxip-pip">${A().esc(bp2)}</sup></div>
            </div>
            <div class="fxip-spr mono">${Number(t.spread_pips || 0).toFixed(1)}</div>
            <div class="fxip-side fxip-ask">
              <div class="fxip-lbl">ASK</div>
              <div class="fxip-px mono"><span class="fxip-pre">${A().esc(ap0)}</span><span class="fxip-big">${A().esc(ap1)}</span><sup class="fxip-pip">${A().esc(ap2)}</sup></div>
            </div>
          </div>
          <div class="fxip-foot mono muted">
            <span>H ${t.high_24h} · L ${t.low_24h}</span>
            ${t.open_count > 0 ? `<span class="pill amber">${t.open_count} OPEN</span>` : `<span>${A().esc(String(t.source || "").replace("venue:", ""))}</span>`}
          </div>
        </div>`;
      })
      .join("");

    grid.querySelectorAll(".fxip-tile").forEach((el) =>
      el.addEventListener("click", () => {
        const sym = el.getAttribute("data-fxipsym");
        if (sym) window.JervisTerminalPro?.openChartSymbol?.(sym);
      })
    );
  }

  async function loadFxip() {
    try {
      const res = await A().api("/api/terminal/pro/fxip");
      if (res.fxip) renderFxipTiles(res.fxip);
    } catch (_) {}
  }

  function onLiveTick(quotes) {
    if (!quotes) return;
    const grid = $("bbg-fxip-grid");
    if (!grid || !grid.children.length) return;
    grid.querySelectorAll(".fxip-tile").forEach((tile) => {
      const sym = tile.getAttribute("data-fxipsym");
      const q = quotes[sym];
      if (!q || !q.bid || !q.ask) return;
      const digs = Number(q.digits ?? 2);
      const fmtSplit = (val) => {
        const s = Number(val).toFixed(digs);
        return digs >= 3 ? [s.slice(0, -3), s.slice(-3, -1), s.slice(-1)] : [s.slice(0, -2), s.slice(-2), ""];
      };
      const [bp0, bp1, bp2] = fmtSplit(q.bid);
      const [ap0, ap1, ap2] = fmtSplit(q.ask);
      const bidEl = tile.querySelector(".fxip-bid .fxip-px");
      const askEl = tile.querySelector(".fxip-ask .fxip-px");
      if (bidEl) bidEl.innerHTML = `<span class="fxip-pre">${bp0}</span><span class="fxip-big">${bp1}</span><sup class="fxip-pip">${bp2}</sup>`;
      if (askEl) askEl.innerHTML = `<span class="fxip-pre">${ap0}</span><span class="fxip-big">${ap1}</span><sup class="fxip-pip">${ap2}</sup>`;
      const prev = bbg.fxipPrices[sym];
      if (prev != null && q.price !== prev) {
        tile.classList.remove("flash-up", "flash-dn");
        void tile.offsetWidth;
        tile.classList.add(q.price > prev ? "flash-up" : "flash-dn");
      }
      bbg.fxipPrices[sym] = q.price;
    });
  }

  // ================= 2. FEAR & GREED ARC GAUGE (Image 13) =================
  async function loadFearGreed() {
    try {
      const res = await A().api("/api/terminal/pro/fear-greed");
      const fg = res.fear_greed;
      if (!fg) return;
      if ($("bbg-fng-source")) $("bbg-fng-source").textContent = `${fg.source} · VIX ${fg.vix}`;
      const svg = $("bbg-fng-gauge-svg");
      if (svg) {
        const score = Math.max(0, Math.min(100, Number(fg.score || 50)));
        const cx = 140, cy = 128, r = 92;
        const arc = (a0, a1, col) => {
          const r0 = (a0 * Math.PI) / 180, r1 = (a1 * Math.PI) / 180;
          const x0 = cx + r * Math.cos(r0), y0 = cy + r * Math.sin(r0);
          const x1 = cx + r * Math.cos(r1), y1 = cy + r * Math.sin(r1);
          return `<path d="M${x0.toFixed(1)},${y0.toFixed(1)} A${r},${r} 0 0,1 ${x1.toFixed(1)},${y1.toFixed(1)}" fill="none" stroke="${col}" stroke-width="14" stroke-linecap="butt" />`;
        };
        const needleDeg = 180 + (score / 100) * 180;
        const nr = (needleDeg * Math.PI) / 180;
        const nx = cx + (r - 12) * Math.cos(nr), ny = cy + (r - 12) * Math.sin(nr);
        const sCol = score >= 56 ? "#00d26a" : score <= 44 ? "#ff3b30" : "#ff9900";
        svg.innerHTML =
          arc(180, 224, "#991b1b") +
          arc(226, 260, "#b45309") +
          arc(262, 278, "#475569") +
          arc(280, 314, "#15803d") +
          arc(316, 360, "#00d26a") +
          `<text x="26" y="138" fill="#f87171" font-size="8" font-family="var(--font-mono)">EXT FEAR</text>` +
          `<text x="140" y="24" text-anchor="middle" fill="#94a3b8" font-size="8" font-family="var(--font-mono)">NEUTRAL</text>` +
          `<text x="254" y="138" text-anchor="end" fill="#4ade80" font-size="8" font-family="var(--font-mono)">EXT GREED</text>` +
          `<line x1="${cx}" y1="${cy}" x2="${nx.toFixed(1)}" y2="${ny.toFixed(1)}" stroke="#ffffff" stroke-width="2.6" stroke-linecap="round" />` +
          `<circle cx="${cx}" cy="${cy}" r="18" fill="#06080d" stroke="${sCol}" stroke-width="2" />` +
          `<text x="${cx}" y="${cy + 5}" text-anchor="middle" fill="#ffffff" font-size="14" font-weight="800" font-family="var(--font-mono)">${score}</text>` +
          `<text x="${cx}" y="151" text-anchor="middle" fill="${sCol}" font-size="9.5" font-weight="800" font-family="var(--font-mono)">${A().esc(fg.label)}</text>`;
      }
      if ($("bbg-fng-stats")) {
        $("bbg-fng-stats").innerHTML = `
          <div><span>Prev Close</span><strong>${fg.previous_close}</strong></div>
          <div><span>1 Week Ago</span><strong>${fg.week_ago}</strong></div>
          <div><span>1 Month Ago</span><strong>${fg.month_ago}</strong></div>`;
      }
      const sp = $("bbg-fng-spark-svg");
      const pts = fg.sparkline || [];
      if (sp && pts.length > 2) {
        const minV = Math.min(...pts, 20), maxV = Math.max(...pts, 80);
        const poly = pts.map((v, i) => `${(10 + (i / (pts.length - 1)) * 260).toFixed(1)},${(48 - ((v - minV) / Math.max(1, maxV - minV)) * 40).toFixed(1)}`).join(" ");
        sp.innerHTML = `<polyline points="${poly}" fill="none" stroke="#00d26a" stroke-width="1.6" />`;
      }
    } catch (_) {}
  }

  // ================= 3. INTERACTIVE 3D VOLATILITY SURFACE & VOL DESK (Images 6 & 14) =================
  function _thermalColor(t) {
    const c = Math.max(0, Math.min(1, t));
    // Deep blue -> cyan -> emerald -> yellow -> orange -> crimson (Bloomberg Vol Desk palette!)
    const stops = [
      [37, 99, 235],
      [6, 182, 212],
      [16, 185, 129],
      [250, 204, 21],
      [249, 115, 22],
      [239, 68, 68],
    ];
    const scaled = c * (stops.length - 1);
    const idx = Math.min(stops.length - 2, Math.floor(scaled));
    const frac = scaled - idx;
    const a = stops[idx], b = stops[idx + 1];
    const r = Math.round(a[0] + (b[0] - a[0]) * frac);
    const g = Math.round(a[1] + (b[1] - a[1]) * frac);
    const bl = Math.round(a[2] + (b[2] - a[2]) * frac);
    return `rgb(${r},${g},${bl})`;
  }

  function renderVol3DSurface() {
    const canvas = $("bbg-vol-3d-canvas");
    const vd = bbg.volData;
    if (!canvas || !vd?.surface?.z_matrix?.length) return;
    const ctx = canvas.getContext("2d");
    const W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = "#04070d";
    ctx.fillRect(0, 0, W, H);

    const zRaw = vd.surface.z_matrix; // [expiries][deltas]
    const nE = zRaw.length, nD = zRaw[0].length;
    // Upsample bilinearly to a silky 16x16 3D mesh
    const gE = 15, gD = 15;
    const grid = [];
    let minZ = Infinity, maxZ = -Infinity;
    for (let i = 0; i <= gE; i++) {
      const row = [];
      const u = (i / gE) * (nE - 1);
      const i0 = Math.floor(u), i1 = Math.min(nE - 1, i0 + 1), fu = u - i0;
      for (let j = 0; j <= gD; j++) {
        const v = (j / gD) * (nD - 1);
        const j0 = Math.floor(v), j1 = Math.min(nD - 1, j0 + 1), fv = v - j0;
        const z00 = zRaw[i0][j0], z01 = zRaw[i0][j1], z10 = zRaw[i1][j0], z11 = zRaw[i1][j1];
        const z = (1 - fu) * ((1 - fv) * z00 + fv * z01) + fu * ((1 - fv) * z10 + fv * z11);
        row.push(z);
        if (z < minZ) minZ = z;
        if (z > maxZ) maxZ = z;
      }
      grid.push(row);
    }
    const zSpan = Math.max(1.5, maxZ - minZ);
    const cosY = Math.cos(bbg.volYaw), sinY = Math.sin(bbg.volYaw);
    const cosP = Math.cos(bbg.volPitch), sinP = Math.sin(bbg.volPitch);
    const scale = 122;

    const project = (nx, ny, nz) => {
      // Rotate around vertical Z (yaw), then tilt (pitch)
      const rx = nx * cosY - ny * sinY;
      const ry = nx * sinY + ny * cosY;
      const py = ry * cosP - nz * sinP;
      const depth = ry * sinP + nz * cosP;
      const persp = 3.2 / (3.2 - depth * 0.42);
      return {
        x: W * 0.46 + rx * scale * persp,
        y: H * 0.56 - py * scale * persp,
        depth,
      };
    };

    // Draw subtle 3D wireframe bounding cube floor + back walls
    ctx.strokeStyle = "rgba(56, 189, 248, 0.22)";
    ctx.lineWidth = 1;
    for (let k = -1; k <= 1; k += 0.5) {
      const a = project(k, -1, -0.75), b = project(k, 1, -0.75);
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      const c = project(-1, k, -0.75), d = project(1, k, -0.75);
      ctx.beginPath(); ctx.moveTo(c.x, c.y); ctx.lineTo(d.x, d.y); ctx.stroke();
    }

    // Painter's algorithm quads sorted back-to-front
    const quads = [];
    for (let i = 0; i < gE; i++) {
      for (let j = 0; j < gD; j++) {
        const pts = [
          [i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1],
        ].map(([ii, jj]) => {
          const nx = (ii / gE) * 2 - 1;
          const ny = (jj / gD) * 2 - 1;
          const zVal = grid[ii][jj];
          const nz = ((zVal - minZ) / zSpan) * 1.35 - 0.65;
          return { ...project(nx, ny, nz), zVal };
        });
        const avgD = (pts[0].depth + pts[1].depth + pts[2].depth + pts[3].depth) * 0.25;
        const avgZ = (pts[0].zVal + pts[1].zVal + pts[2].zVal + pts[3].zVal) * 0.25;
        quads.push({ pts, avgD, avgZ });
      }
    }
    quads.sort((a, b) => a.avgD - b.avgD);

    quads.forEach((q) => {
      const t = (q.avgZ - minZ) / zSpan;
      ctx.beginPath();
      ctx.moveTo(q.pts[0].x, q.pts[0].y);
      ctx.lineTo(q.pts[1].x, q.pts[1].y);
      ctx.lineTo(q.pts[2].x, q.pts[2].y);
      ctx.lineTo(q.pts[3].x, q.pts[3].y);
      ctx.closePath();
      ctx.fillStyle = _thermalColor(t);
      ctx.globalAlpha = 0.88;
      ctx.fill();
      ctx.globalAlpha = 0.45;
      ctx.strokeStyle = "#060a12";
      ctx.lineWidth = 0.7;
      ctx.stroke();
    });
    ctx.globalAlpha = 1.0;

    // Glowing ATM Ridge Line (Delta = middle column)
    const midJ = Math.floor(gD / 2);
    ctx.beginPath();
    for (let i = 0; i <= gE; i++) {
      const nx = (i / gE) * 2 - 1;
      const zVal = grid[i][midJ];
      const nz = ((zVal - minZ) / zSpan) * 1.35 - 0.65;
      const p = project(nx, 0, nz + 0.03);
      if (i === 0) ctx.moveTo(p.x, p.y); else ctx.lineTo(p.x, p.y);
    }
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 2.4;
    ctx.stroke();

    // Axis Labels & Thermal Colorbar
    ctx.font = "bold 10px monospace";
    ctx.fillStyle = "#38bdf8";
    const lblExp = project(0, -1.18, -0.78);
    ctx.fillText("EXPIRY (9D → 2Y)", lblExp.x - 42, lblExp.y + 12);
    const lblDel = project(-1.18, 0, -0.78);
    ctx.fillText("DELTA (10P–10C)", lblDel.x - 36, lblDel.y + 10);
    ctx.fillStyle = "#ffffff";
    const atmTop = project(1.02, 0, ((grid[gE][midJ] - minZ) / zSpan) * 1.35 - 0.6);
    ctx.fillText(`ATM ${vd.iv30}%`, atmTop.x + 6, atmTop.y);

    // Right thermal legend bar
    const bx = W - 44, by = 36, bw = 10, bh = 210;
    for (let y = 0; y < bh; y++) {
      ctx.fillStyle = _thermalColor(1 - y / bh);
      ctx.fillRect(bx, by + y, bw, 1.5);
    }
    ctx.fillStyle = "#cbd5e1";
    ctx.font = "9.5px monospace";
    ctx.fillText(`${maxZ.toFixed(0)}%`, bx + 14, by + 8);
    ctx.fillText(`${((minZ + maxZ) / 2).toFixed(0)}%`, bx + 14, by + bh / 2 + 3);
    ctx.fillText(`${minZ.toFixed(0)}%`, bx + 14, by + bh);
  }

  function renderVolDesk(vd) {
    bbg.volData = vd;
    if ($("bbg-vol-meta")) {
      $("bbg-vol-meta").textContent = `${vd.symbol} Spot ${vd.spot} · IV30 ${vd.iv30}% · IVR ${vd.ivr}% · IVP ${vd.ivp}% · 3M/30D ${vd.ratio_3m_30d}x (${vd.structure})`;
    }
    if ($("bbg-vol-struct-badge")) {
      const b = $("bbg-vol-struct-badge");
      b.textContent = `${vd.structure} (${vd.spread_3m_30d >= 0 ? "+" : ""}${vd.spread_3m_30d} pts)`;
      b.className = `pill ${vd.structure === "Contango" ? "green" : vd.structure === "Backwardation" ? "red" : "amber"}`;
    }
    renderVol3DSurface();

    // Term Structure SVG
    const termSvg = $("bbg-vol-term-svg");
    const tc = vd.term_curve || [];
    if (termSvg && tc.length) {
      const w = 360, h = 138, p = { l: 34, r: 16, t: 12, b: 22 };
      const vals = tc.map((x) => Number(x.iv_pct));
      const minV = Math.min(...vals) * 0.92, maxV = Math.max(...vals) * 1.06;
      const xAt = (i) => p.l + (i / Math.max(1, tc.length - 1)) * (w - p.l - p.r);
      const yAt = (v) => p.t + ((maxV - v) / Math.max(0.5, maxV - minV)) * (h - p.t - p.b);
      let s = "";
      [minV, (minV + maxV) / 2, maxV].forEach((gv) => {
        const y = yAt(gv);
        s += `<line x1="${p.l}" y1="${y.toFixed(1)}" x2="${w - p.r}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="2,2" />`;
        s += `<text x="${p.l - 4}" y="${(y + 3).toFixed(1)}" text-anchor="end" fill="var(--muted)" font-size="8.5" font-family="var(--font-mono)">${gv.toFixed(1)}</text>`;
      });
      s += `<polyline points="${tc.map((x, i) => `${xAt(i).toFixed(1)},${yAt(x.iv_pct).toFixed(1)}`).join(" ")}" fill="none" stroke="#00d26a" stroke-width="2" />`;
      tc.forEach((x, i) => {
        s += `<circle cx="${xAt(i).toFixed(1)}" cy="${yAt(x.iv_pct).toFixed(1)}" r="3" fill="#00d26a" stroke="#000" stroke-width="0.8" />`;
        s += `<text x="${xAt(i).toFixed(1)}" y="${h - 6}" text-anchor="middle" fill="var(--muted)" font-size="8.5" font-family="var(--font-mono)">${x.tenor}</text>`;
      });
      termSvg.innerHTML = s;
    }

    // IV30 / IV90 / HV20 History SVG
    const histSvg = $("bbg-vol-hist-svg");
    const hs = vd.history || [];
    if (histSvg && hs.length > 2) {
      const w = 360, h = 132, p = { l: 34, r: 12, t: 10, b: 18 };
      const allV = hs.flatMap((x) => [x.iv30, x.iv90, x.hv20]);
      const minV = Math.min(...allV) * 0.9, maxV = Math.max(...allV) * 1.08;
      const xAt = (i) => p.l + (i / (hs.length - 1)) * (w - p.l - p.r);
      const yAt = (v) => p.t + ((maxV - v) / Math.max(1, maxV - minV)) * (h - p.t - p.b);
      const line = (key, col) => `<polyline points="${hs.map((x, i) => `${xAt(i).toFixed(1)},${yAt(x[key]).toFixed(1)}`).join(" ")}" fill="none" stroke="${col}" stroke-width="1.4" />`;
      histSvg.innerHTML =
        `<line x1="${p.l}" y1="${yAt(minV)}" x2="${w - p.r}" y2="${yAt(minV)}" stroke="var(--chart-grid)" />` +
        `<text x="${p.l + 4}" y="12" fill="#facc15" font-size="8.2" font-family="var(--font-mono)">● IV30 ${vd.iv30}%</text>` +
        `<text x="${p.l + 82}" y="12" fill="#38bdf8" font-size="8.2" font-family="var(--font-mono)">● IV90 ${vd.iv90}%</text>` +
        `<text x="${p.l + 160}" y="12" fill="#00d26a" font-size="8.2" font-family="var(--font-mono)">● HV20 ${vd.hv20}%</text>` +
        line("hv20", "#00d26a") + line("iv90", "#38bdf8") + line("iv30", "#facc15");
    }

    // 30D ATM Greeks + Gamma P&L & 1D Breakeven Move Panel
    const gBox = $("bbg-vol-greeks-box");
    const gk = vd.atm_30d_call || {};
    const gm = vd.gamma_metrics || {};
    if (gBox) {
      const gpnl = Number(gm.gamma_pnl_1d_per_100 ?? 0);
      gBox.innerHTML = `
        <div class="item-card"><div class="item-head"><span>ATM Call (30D)</span><strong class="pos">${gk.price}</strong></div></div>
        <div class="item-card"><div class="item-head"><span>IV30 / HV20</span><strong>${vd.iv30}% / ${vd.hv20}%</strong></div></div>
        <div class="item-card"><div class="item-head"><span>IV / HV Ratio</span><strong class="${vd.iv_hv_ratio >= 1.15 ? "neg" : "pos"}">${vd.iv_hv_ratio}x</strong></div></div>
        <div class="item-card"><div class="item-head"><span>1D Breakeven Move</span><strong class="mono">±${gm.breakeven_1d_px ?? "—"} (±${gm.breakeven_1d_pct ?? "—"}%)</strong></div></div>
        <div class="item-card"><div class="item-head"><span>1D Gamma P&amp;L (RV vs IV)</span><strong class="mono ${gpnl >= 0 ? "pos" : "neg"}">${gpnl >= 0 ? "+" : ""}${gpnl}</strong></div></div>
        <div class="item-card"><div class="item-head"><span>Delta (Δ)</span><strong>${gk.delta}</strong></div></div>
        <div class="item-card"><div class="item-head"><span>Gamma (Γ)</span><strong>${gk.gamma}</strong></div></div>
        <div class="item-card"><div class="item-head"><span>Theta (Θ / day)</span><strong class="neg">${gk.theta}</strong></div></div>
        <div class="item-card"><div class="item-head"><span>Vega (ν / 1%)</span><strong>${gk.vega}</strong></div></div>
        <div class="item-card"><div class="item-head"><span>Rho (ρ)</span><strong>${gk.rho}</strong></div></div>`;
    }

    // Rich/Cheap Scanner Table
    const sb = $("bbg-vol-scanner-body");
    if (sb) {
      sb.innerHTML = (vd.scanner || [])
        .map(
          (r) => `<tr class="vol-scan-row" data-vsym="${A().esc(r.symbol)}" style="cursor:pointer">
            <td><strong style="color:#38bdf8">${A().esc(r.symbol)}</strong></td>
            <td class="num mono">${r.spot}</td>
            <td class="num mono" style="color:#facc15">${r.iv30}%</td>
            <td class="num mono">${r.ivr}</td>
            <td class="num mono">${r.ivp}</td>
            <td><span class="pill ${r.rich_cheap === "Rich" ? "amber" : r.rich_cheap === "Cheap" ? "green" : ""}">${A().esc(r.rich_cheap)}</span></td>
            <td class="num mono ${A().clsSign(r.term_30_90)}">${r.term_30_90 >= 0 ? "+" : ""}${r.term_30_90}</td>
            <td class="num mono">${r.skew_25d}</td>
            <td class="num mono">${r.hv20}%</td>
            <td class="num mono">${r.iv_hv}</td>
          </tr>`
        )
        .join("");
      sb.querySelectorAll(".vol-scan-row").forEach((tr) =>
        tr.addEventListener("click", () => {
          const s = tr.getAttribute("data-vsym");
          if (s) {
            if ($("bbg-vol-sym")) $("bbg-vol-sym").value = s;
            loadVolDesk(s);
          }
        })
      );
    }
  }

  async function loadVolDesk(sym = $("bbg-vol-sym")?.value || "NVDA") {
    try {
      const res = await A().api(`/api/terminal/pro/vol-desk?symbol=${encodeURIComponent(sym)}`);
      if (res.vol_desk) renderVolDesk(res.vol_desk);
    } catch (_) {}
  }

  // ================= 4. BLOOMBERG G MACRO OVERLAY WITH RECESSION BANDS (Image 12) =================
  async function loadMacroOverlay() {
    const syms = ($("bbg-macrog-syms")?.value || "SPX500,XAUUSD,US10Y,DXY,WTI").trim();
    const norm = $("bbg-macrog-norm")?.checked !== false;
    try {
      const res = await A().api(`/api/terminal/pro/macro-overlay?symbols=${encodeURIComponent(syms)}&normalize=${norm}`);
      const ov = res.overlay;
      const svg = $("bbg-macrog-svg");
      if (!svg || !ov?.series?.length) return;
      const w = 640, h = 275, p = { l: 46, r: 54, t: 16, b: 22 };
      const iw = w - p.l - p.r, ih = h - p.t - p.b;
      const allPts = ov.series.flatMap((s) => s.points || []);
      const minTs = Math.min(...allPts.map((x) => x.ts));
      const maxTs = Math.max(...allPts.map((x) => x.ts));
      const xAtTs = (ts) => p.l + ((ts - minTs) / Math.max(1, maxTs - minTs)) * iw;

      const vals = norm ? allPts.map((x) => x.pct) : (ov.series[0].points || []).map((x) => x.raw);
      const minV = Math.min(...vals), maxV = Math.max(...vals);
      const yAt = (v, lo = minV, hi = maxV) => p.t + ((hi - v) / Math.max(1e-6, hi - lo)) * ih;

      let out = "";
      // Vertical Crimson Recession / Stress Bands (Bloomberg G29 style!)
      (ov.recession_bands || []).forEach((b) => {
        const x1 = Math.max(p.l, xAtTs(b.start_ts));
        const x2 = Math.min(w - p.r, xAtTs(b.end_ts));
        if (x2 > x1 + 2) {
          out += `<rect x="${x1.toFixed(1)}" y="${p.t}" width="${(x2 - x1).toFixed(1)}" height="${ih}" fill="rgba(220,38,38,0.22)" />`;
          out += `<text x="${((x1 + x2) / 2).toFixed(1)}" y="${p.t + 10}" text-anchor="middle" fill="#fca5a5" font-size="7.8" font-family="var(--font-mono)">${A().esc(b.label)}</text>`;
        }
      });

      // Grid
      for (let g = 0; g <= 4; g++) {
        const gv = minV + ((maxV - minV) * g) / 4;
        const gy = yAt(gv);
        out += `<line x1="${p.l}" y1="${gy.toFixed(1)}" x2="${w - p.r}" y2="${gy.toFixed(1)}" stroke="var(--chart-grid)" stroke-dasharray="2,2" />`;
        out += `<text x="${w - p.r + 4}" y="${(gy + 3).toFixed(1)}" fill="var(--muted)" font-size="8.5" font-family="var(--font-mono)">${norm ? `${gv >= 0 ? "+" : ""}${gv.toFixed(1)}%` : gv.toFixed(2)}</text>`;
      }

      ov.series.forEach((s) => {
        const pts = s.points || [];
        if (pts.length < 2) return;
        const sVals = norm ? pts.map((x) => x.pct) : pts.map((x) => x.raw);
        const lo = norm ? minV : Math.min(...sVals);
        const hi = norm ? maxV : Math.max(...sVals);
        const poly = pts.map((pt, i) => `${xAtTs(pt.ts).toFixed(1)},${yAt(sVals[i], lo, hi).toFixed(1)}`).join(" ");
        out += `<polyline points="${poly}" fill="none" stroke="${s.color}" stroke-width="1.6" />`;
      });
      svg.innerHTML = out;

      if ($("bbg-macrog-legend")) {
        $("bbg-macrog-legend").innerHTML = ov.series
          .map((s) => `<span style="color:${s.color}"><strong>● ${A().esc(s.symbol)}</strong> ${s.last} (${s.period_pct >= 0 ? "+" : ""}${s.period_pct}%)</span>`)
          .join("");
      }
    } catch (_) {}
  }

  // ================= 5. FINCEPT TRADE VIZ RADIAL NETWORK (Image 4) =================
  async function loadTradeViz(hub = bbg.tradeHub) {
    bbg.tradeHub = hub;
    try {
      const res = await A().api(`/api/terminal/pro/trade-viz?hub=${encodeURIComponent(hub)}`);
      const tv = res.trade_viz;
      const svg = $("bbg-trade-viz-svg");
      if (!svg || !tv?.edges?.length) return;
      const w = 560, h = 300, cx = 280, cy = 152, R = 114;
      const edges = tv.edges;
      let out = `<circle cx="${cx}" cy="${cy}" r="${R}" fill="none" stroke="rgba(148,163,184,0.14)" stroke-dasharray="3,3" />`;
      const maxTot = Math.max(1, ...edges.map((e) => Number(e.total_bn)));

      edges.forEach((e, idx) => {
        const ang = (idx / edges.length) * Math.PI * 2 - Math.PI / 2;
        const nx = cx + R * Math.cos(ang), ny = cy + R * Math.sin(ang);
        const lx = cx + (R + 28) * Math.cos(ang), ly = cy + (R + 22) * Math.sin(ang);
        const sw = 1.2 + (e.total_bn / maxTot) * 4.5;
        const c1x = cx + (nx - cx) * 0.45 - (ny - cy) * 0.14;
        const c1y = cy + (ny - cy) * 0.45 + (nx - cx) * 0.14;
        const c2x = cx + (nx - cx) * 0.45 + (ny - cy) * 0.14;
        const c2y = cy + (ny - cy) * 0.45 - (nx - cx) * 0.14;
        out += `<path d="M${cx},${cy} Q${c1x.toFixed(1)},${c1y.toFixed(1)} ${nx.toFixed(1)},${ny.toFixed(1)}" fill="none" stroke="#ff9900" stroke-width="${sw.toFixed(1)}" opacity="0.72" />`;
        out += `<path d="M${cx},${cy} Q${c2x.toFixed(1)},${c2y.toFixed(1)} ${nx.toFixed(1)},${ny.toFixed(1)}" fill="none" stroke="#d946ef" stroke-width="${(sw * 0.72).toFixed(1)}" opacity="0.62" />`;
        out += `<rect class="tviz-node" data-fxsym="${A().esc(e.fx_symbol)}" x="${(nx - 14).toFixed(1)}" y="${(ny - 8).toFixed(1)}" width="28" height="16" rx="2" fill="#111827" stroke="#475569" style="cursor:pointer" />`;
        out += `<text x="${nx.toFixed(1)}" y="${(ny + 3).toFixed(1)}" text-anchor="middle" fill="#f8fafc" font-size="8.2" font-weight="700" font-family="var(--font-mono)" pointer-events="none">${A().esc(e.to)}</text>`;
        out += `<text x="${lx.toFixed(1)}" y="${(ly + 3).toFixed(1)}" text-anchor="middle" fill="#94a3b8" font-size="7.8" font-family="var(--font-mono)">$${e.total_bn}B</text>`;
      });

      out += `<rect x="${cx - 22}" y="${cy - 14}" width="44" height="28" rx="4" fill="#ff9900" stroke="#fff" stroke-width="1" />`;
      out += `<text x="${cx}" y="${cy + 4}" text-anchor="middle" fill="#05070b" font-size="11" font-weight="900" font-family="var(--font-mono)">${A().esc(tv.hub)}</text>`;
      out += `<text x="12" y="290" fill="#ff9900" font-size="8.5" font-family="var(--font-mono)">━ Total Flow</text>`;
      out += `<text x="95" y="290" fill="#d946ef" font-size="8.5" font-family="var(--font-mono)">━ Imports · Click any country node to chart its FX</text>`;
      svg.innerHTML = out;
      svg.querySelectorAll(".tviz-node").forEach((n) =>
        n.addEventListener("click", () => {
          const sym = n.getAttribute("data-fxsym");
          if (sym) window.JervisTerminalPro?.openChartSymbol?.(sym);
        })
      );
    } catch (_) {}
  }

  // ================= 6. BLOOMBERG DRSK CREDIT & DEFAULT RISK (Image 8) =================
  async function loadDrsk() {
    const sym = $("bbg-drsk-sym")?.value || "TSLA";
    const debtMult = Number($("bbg-drsk-debt")?.value || 1.0);
    try {
      const res = await A().api(`/api/terminal/pro/drsk?symbol=${encodeURIComponent(sym)}&debt_mult=${debtMult}`);
      const d = res.drsk;
      if (!d) return;
      if ($("bbg-drsk-meta")) $("bbg-drsk-meta").textContent = `${d.name} · ${d.sector}`;
      if ($("bbg-drsk-kpis")) {
        const gCls = d.grade.startsWith("IG") ? "pos" : "neg";
        $("bbg-drsk-kpis").innerHTML = `
          <div class="sheet-kpi"><div class="sheet-kpi-k">1-Yr Default Risk</div><div class="sheet-kpi-v ${gCls}" style="font-size:18px">${A().esc(d.grade)}</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">1-Yr Default Prob</div><div class="sheet-kpi-v" style="color:#ff9900">${d.pd_1y_pct}%</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">5-Yr Model CDS</div><div class="sheet-kpi-v">${d.model_cds_5y_bps} bps</div></div>
          <div class="sheet-kpi"><div class="sheet-kpi-k">Merton DD / 1Y Vol</div><div class="sheet-kpi-v">${d.distance_to_default}σ · ${d.inputs.price_vol_1y_pct}%</div></div>`;
      }
      const svg = $("bbg-drsk-chart-svg");
      const hs = d.history || [];
      if (svg && hs.length > 2) {
        const w = 560, h = 175, p = { l: 44, r: 48, t: 14, b: 18 };
        const pds = hs.map((x) => x.pd_pct), pxs = hs.map((x) => x.price);
        const minPd = Math.min(...pds) * 0.85, maxPd = Math.max(...pds) * 1.15;
        const minPx = Math.min(...pxs) * 0.94, maxPx = Math.max(...pxs) * 1.06;
        const xAt = (i) => p.l + (i / (hs.length - 1)) * (w - p.l - p.r);
        const yPd = (v) => p.t + ((maxPd - v) / Math.max(0.01, maxPd - minPd)) * (h - p.t - p.b);
        const yPx = (v) => p.t + ((maxPx - v) / Math.max(0.01, maxPx - minPx)) * (h - p.t - p.b);
        svg.innerHTML =
          `<line x1="${p.l}" y1="${h - p.b}" x2="${w - p.r}" y2="${h - p.b}" stroke="var(--border)" />` +
          `<polyline points="${hs.map((x, i) => `${xAt(i).toFixed(1)},${yPx(x.price).toFixed(1)}`).join(" ")}" fill="none" stroke="#00d26a" stroke-width="1.35" opacity="0.72" />` +
          `<polyline points="${hs.map((x, i) => `${xAt(i).toFixed(1)},${yPd(x.pd_pct).toFixed(1)}`).join(" ")}" fill="none" stroke="#ffffff" stroke-width="1.8" />` +
          `<text x="${p.l + 4}" y="12" fill="#ffffff" font-size="8.5" font-family="var(--font-mono)">━ 1Y Default Prob (${d.pd_1y_pct}%)</text>` +
          `<text x="${p.l + 150}" y="12" fill="#00d26a" font-size="8.5" font-family="var(--font-mono)">━ Share Price (${d.spot})</text>` +
          `<text x="${w - p.r + 4}" y="${yPx(d.spot).toFixed(1)}" fill="#00d26a" font-size="8.5" font-family="var(--font-mono)">${d.spot}</text>` +
          `<text x="4" y="${yPd(d.pd_1y_pct).toFixed(1)}" fill="#ffffff" font-size="8.5" font-family="var(--font-mono)">${d.pd_1y_pct}%</text>`;
      }
      if ($("bbg-drsk-peers")) {
        $("bbg-drsk-peers").innerHTML = (d.sector_comparison || [])
          .map((m) => {
            const pct = Math.max(4, Math.min(96, ((m.value - m.p10) / Math.max(1, m.p90 - m.p10)) * 100));
            return `<div class="drsk-peer-row mono">
              <span style="width:128px">${A().esc(m.metric)}</span>
              <strong style="width:52px;text-align:right;color:#38bdf8">${m.value}</strong>
              <div class="drsk-bar"><span class="drsk-dot" style="left:${pct.toFixed(0)}%"></span></div>
              <span class="muted" style="font-size:9.5px">${m.p10} – ${m.p90}</span>
            </div>`;
          })
          .join("");
      }
    } catch (_) {}
  }

  // ================= 7. SECTOR DONUT WHEEL & MOVERS (Images 3 & 11) =================
  async function loadSectorWheel(scope = bbg.wheelScope) {
    bbg.wheelScope = scope;
    try {
      const res = await A().api(`/api/terminal/pro/sector-wheel?scope=${encodeURIComponent(scope)}`);
      const wh = res.wheel;
      if (!wh) return;
      const svg = $("bbg-sector-wheel-svg");
      const secs = wh.sectors || [];
      if (svg && secs.length) {
        const cx = 125, cy = 115, rOut = 88, rIn = 50;
        let ang = -Math.PI / 2;
        let out = "";
        secs.forEach((s) => {
          const sweep = Math.max(0.12, (Number(s.weight_pct) / 100) * Math.PI * 2);
          const a0 = ang + 0.02, a1 = ang + sweep - 0.02;
          const large = a1 - a0 > Math.PI ? 1 : 0;
          const x0 = cx + rOut * Math.cos(a0), y0 = cy + rOut * Math.sin(a0);
          const x1 = cx + rOut * Math.cos(a1), y1 = cy + rOut * Math.sin(a1);
          const ix1 = cx + rIn * Math.cos(a1), iy1 = cy + rIn * Math.sin(a1);
          const ix0 = cx + rIn * Math.cos(a0), iy0 = cy + rIn * Math.sin(a0);
          const col = s.avg_change_pct >= 0.35 ? "#00d26a" : s.avg_change_pct >= 0 ? "#15803d" : s.avg_change_pct <= -0.35 ? "#ef4444" : "#991b1b";
          out += `<path d="M${x0.toFixed(1)},${y0.toFixed(1)} A${rOut},${rOut} 0 ${large},1 ${x1.toFixed(1)},${y1.toFixed(1)} L${ix1.toFixed(1)},${iy1.toFixed(1)} A${rIn},${rIn} 0 ${large},0 ${ix0.toFixed(1)},${iy0.toFixed(1)} Z" fill="${col}" stroke="#05080e" stroke-width="1.2"><title>${A().esc(s.sector)}: ${s.weight_pct}% wt, ${s.avg_change_pct >= 0 ? "+" : ""}${s.avg_change_pct}%</title></path>`;
          ang += sweep;
        });
        out += `<text x="${cx}" y="${cy - 4}" text-anchor="middle" fill="#f8fafc" font-size="11" font-weight="800" font-family="var(--font-mono)">${A().esc(wh.scope)}</text>`;
        out += `<text x="${cx}" y="${cy + 11}" text-anchor="middle" fill="#94a3b8" font-size="9" font-family="var(--font-mono)">${secs.length} Sectors</text>`;
        svg.innerHTML = out;
      }
      if ($("bbg-sector-movers")) {
        const rows = (wh.leaders || []).slice(0, 4).concat((wh.laggards || []).slice(0, 3));
        $("bbg-sector-movers").innerHTML = `<table class="data-table compact-tbl">
          <thead><tr><th>Ticker</th><th>Sector</th><th class="num">Price</th><th class="num">1D %</th></tr></thead>
          <tbody>${rows.map((r) => `<tr class="wh-row" data-wsym="${A().esc(r.symbol)}" style="cursor:pointer">
            <td><strong>${A().esc(r.symbol)}</strong></td>
            <td class="muted">${A().esc(String(r.sector || "").slice(0, 16))}</td>
            <td class="num mono">${r.price}</td>
            <td class="num mono ${A().clsSign(r.change_pct)}">${r.change_pct >= 0 ? "+" : ""}${r.change_pct}%</td>
          </tr>`).join("")}</tbody></table>`;
        $("bbg-sector-movers").querySelectorAll(".wh-row").forEach((tr) =>
          tr.addEventListener("click", () => {
            const sym = tr.getAttribute("data-wsym");
            if (sym) window.JervisTerminalPro?.openChartSymbol?.(sym);
          })
        );
      }
    } catch (_) {}
  }

  async function loadAll() {
    await Promise.all([loadFxip(), loadFearGreed(), loadVolDesk(), loadMacroOverlay(), loadTradeViz(), loadDrsk(), loadSectorWheel()]);
    bbg.loadedOnce = true;
  }

  function bindEvents() {
    $("btn-refresh-fxip")?.addEventListener("click", loadFxip);
    $("btn-load-vol-desk")?.addEventListener("click", () => loadVolDesk($("bbg-vol-sym")?.value));
    $("bbg-vol-sym")?.addEventListener("change", (e) => loadVolDesk(e.target.value));
    $("btn-load-macrog")?.addEventListener("click", loadMacroOverlay);
    $("bbg-macrog-norm")?.addEventListener("change", loadMacroOverlay);
    $("btn-load-drsk")?.addEventListener("click", loadDrsk);
    $("bbg-drsk-sym")?.addEventListener("change", loadDrsk);
    document.querySelectorAll("#bbg-trade-hub-group .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        document.querySelectorAll("#bbg-trade-hub-group .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        loadTradeViz(b.getAttribute("data-hub"));
      })
    );
    document.querySelectorAll("#bbg-wheel-scope .seg-btn").forEach((b) =>
      b.addEventListener("click", () => {
        document.querySelectorAll("#bbg-wheel-scope .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
        loadSectorWheel(b.getAttribute("data-wscope"));
      })
    );

    // Interactive 3D Volatility Surface drag rotation!
    const canvas = $("bbg-vol-3d-canvas");
    if (canvas) {
      canvas.addEventListener("pointerdown", (e) => {
        bbg.volDrag = { x0: e.clientX, y0: e.clientY, yaw0: bbg.volYaw, pitch0: bbg.volPitch };
        canvas.style.cursor = "grabbing";
      });
      window.addEventListener("pointermove", (e) => {
        if (!bbg.volDrag) return;
        bbg.volYaw = bbg.volDrag.yaw0 + (e.clientX - bbg.volDrag.x0) * 0.012;
        bbg.volPitch = Math.max(0.12, Math.min(1.25, bbg.volDrag.pitch0 + (e.clientY - bbg.volDrag.y0) * 0.01));
        renderVol3DSurface();
      });
      window.addEventListener("pointerup", () => {
        if (!bbg.volDrag) return;
        bbg.volDrag = null;
        canvas.style.cursor = "grab";
      });
    }
  }

  bindEvents();
  window.JervisProSuite = { loadAll, onLiveTick, loadVolDesk, loadDrsk, loadFxip, loadMacroOverlay };
})();
