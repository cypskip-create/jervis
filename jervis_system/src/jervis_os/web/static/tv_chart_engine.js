/* Jervis TradingView-Grade Interactive Chart Engine (tv_chart_engine.js)
 *
 * Provides authentic TradingView chart interactivity across EVERY SVG chart in the terminal:
 *  - Smooth cursor-anchored mouse-wheel zoom (in/out)
 *  - Click-and-drag horizontal pan across historical bars (yields to active drawing tools)
 *  - Double-click anywhere to reset zoom/pan cleanly
 *  - Precision vertical + horizontal dashed crosshairs
 *  - Floating right-axis Price/Value Pill + bottom-axis Date/Time Pill
 *  - Collision-aware rich dark tooltip following the pointer
 *  - Scatter / Histogram / Bar / Q-Q / Graph nearest-point interactive inspection
 */
(() => {
  "use strict";

  const viewports = new WeakMap();
  const cleanupFns = new WeakMap();
  const dragStates = new WeakMap();

  window.addEventListener("scroll", hideTooltip, true);

  function getOrCreateTooltip() {
    let tip = document.getElementById("jtv-global-tooltip");
    if (!tip) {
      tip = document.createElement("div");
      tip.id = "jtv-global-tooltip";
      tip.className = "jtv-tooltip hidden";
      document.body.appendChild(tip);
    }
    return tip;
  }

  function hideTooltip() {
    const tip = document.getElementById("jtv-global-tooltip");
    if (tip) tip.classList.add("hidden");
  }

  function positionTooltip(tip, clientX, clientY) {
    tip.classList.remove("hidden");
    const pad = 14;
    const rect = tip.getBoundingClientRect();
    let left = clientX + pad;
    let top = clientY - rect.height / 2;
    if (left + rect.width > window.innerWidth - 10) {
      left = Math.max(8, clientX - rect.width - pad);
    }
    if (top < 8) top = 8;
    if (top + rect.height > window.innerHeight - 10) {
      top = Math.max(8, window.innerHeight - rect.height - 10);
    }
    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
  }

  function fmtTs(ts) {
    if (!ts) return "";
    if (typeof ts === "string") return ts;
    const n = Number(ts);
    if (!Number.isFinite(n) || n <= 0) return "";
    if (n > 1e8) return new Date(n * 1000).toISOString().slice(0, 16).replace("T", " ");
    return `#${n}`;
  }

  function getViewport(svgEl, dataKey, totalLen, defaultVisible = null) {
    let vp = viewports.get(svgEl);
    const vis = Math.min(totalLen, Math.max(12, defaultVisible || totalLen));
    if (!vp || vp.dataKey !== dataKey || vp.totalLen !== totalLen) {
      vp = {
        dataKey,
        totalLen,
        start: Math.max(0, totalLen - vis),
        end: totalLen,
      };
      viewports.set(svgEl, vp);
    } else {
      vp.start = Math.max(0, Math.min(totalLen - 10, vp.start));
      vp.end = Math.max(vp.start + Math.min(10, totalLen), Math.min(totalLen, vp.end));
    }
    return vp;
  }

  function resetViewport(svgEl) {
    viewports.delete(svgEl);
  }

  function svgCreate(tag, attrs = {}) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, String(v)));
    return el;
  }

  /**
   * Attach TradingView-style crosshair, Y-axis price pill, X-axis date pill, floating tooltip,
   * mouse-wheel zoom, click-and-drag pan, and double-click reset to any time-series SVG chart.
   */
  function attachInteractiveViewport(svgEl, opts) {
    if (!svgEl) return;
    if (cleanupFns.has(svgEl)) {
      try {
        cleanupFns.get(svgEl)();
      } catch (_) {}
    }

    const {
      dataKey = "default",
      totalLen = 0,
      sliceStart = 0,
      sliceLen = 0,
      width = 900,
      height = 340,
      pad = { l: 14, r: 62, t: 14, b: 22 },
      minVal = 0,
      maxVal = 1,
      formatY = (v) => Number(v).toFixed(2),
      getXLabel = (localIdx) => `Bar ${sliceStart + localIdx + 1}`,
      getTooltipHtml = null,
      onHover = null,
      onLeave = null,
      onViewportChange = null,
      canZoomPan = () => true,
      minBars = 14,
      barCentered = false,
    } = opts;

    const iw = Math.max(1, width - pad.l - pad.r);
    const ih = Math.max(1, height - pad.t - pad.b);

    // Inject crisp crosshair + axis-pill SVG overlay group
    let ov = svgEl.querySelector("g.jtv-overlay");
    if (ov) ov.remove();
    ov = svgCreate("g", { class: "jtv-overlay", "pointer-events": "none", visibility: "hidden" });

    const vLine = svgCreate("line", {
      x1: 0,
      y1: pad.t,
      x2: 0,
      y2: height - pad.b,
      stroke: "#ff9900",
      "stroke-width": 1,
      "stroke-dasharray": "3,3",
      opacity: 0.85,
    });
    const hLine = svgCreate("line", {
      x1: pad.l,
      y1: 0,
      x2: width - pad.r,
      y2: 0,
      stroke: "#ff9900",
      "stroke-width": 1,
      "stroke-dasharray": "3,3",
      opacity: 0.72,
    });
    const yPillW = Math.max(46, Math.min(72, pad.r - 2));
    const yPillRect = svgCreate("rect", {
      x: width - pad.r + 1,
      y: 0,
      width: yPillW,
      height: 16,
      rx: 2,
      fill: "#ff9900",
    });
    const yPillText = svgCreate("text", {
      x: width - pad.r + 4,
      y: 0,
      fill: "#05070b",
      "font-size": 9,
      "font-weight": 700,
      "font-family": "var(--font-mono)",
    });
    const xPillRect = svgCreate("rect", {
      x: 0,
      y: height - pad.b + 1,
      width: 92,
      height: 16,
      rx: 2,
      fill: "#1e293b",
      stroke: "#ff9900",
      "stroke-width": 0.8,
    });
    const xPillText = svgCreate("text", {
      x: 0,
      y: height - pad.b + 12,
      "text-anchor": "middle",
      fill: "#f8fafc",
      "font-size": 8.5,
      "font-weight": 700,
      "font-family": "var(--font-mono)",
    });

    ov.append(vLine, hLine, yPillRect, yPillText, xPillRect, xPillText);
    svgEl.appendChild(ov);

    // Subtle zoom badge if zoomed in
    if (onViewportChange && totalLen > 0 && sliceLen < totalLen) {
      const badge = svgCreate("g", { class: "jtv-zoom-badge", "pointer-events": "none" });
      const bRect = svgCreate("rect", {
        x: pad.l + 6,
        y: height - pad.b - 20,
        width: 148,
        height: 16,
        rx: 3,
        fill: "rgba(15,23,42,0.85)",
        stroke: "rgba(255,153,0,0.45)",
      });
      const bTxt = svgCreate("text", {
        x: pad.l + 12,
        y: height - pad.b - 9,
        fill: "#fbbf24",
        "font-size": 8.5,
        "font-family": "var(--font-mono)",
      });
      bTxt.textContent = `ZOOM ${sliceLen}/${totalLen} · Dbl-click reset`;
      badge.append(bRect, bTxt);
      svgEl.appendChild(badge);
    }

    const existingDrag = dragStates.get(svgEl);
    let dragging = Boolean(existingDrag && existingDrag.active);
    let dragStartX = existingDrag ? existingDrag.startX : 0;
    let dragStartStart = existingDrag ? existingDrag.startStart : 0;
    let dragStartEnd = existingDrag ? existingDrag.startEnd : 0;
    let didPanMove = existingDrag ? existingDrag.didPanMove : false;

    const toSvgCoords = (e) => {
      const rect = svgEl.getBoundingClientRect();
      const sx = ((e.clientX - rect.left) / Math.max(rect.width, 1)) * width;
      const sy = ((e.clientY - rect.top) / Math.max(rect.height, 1)) * height;
      return { sx, sy, rect };
    };

    const onPointerMove = (e) => {
      const { sx, sy, rect } = toSvgCoords(e);
      if (dragging && onViewportChange && totalLen > minBars) {
        const dxPx = e.clientX - dragStartX;
        if (Math.abs(dxPx) > 3) {
          didPanMove = true;
          const st = dragStates.get(svgEl);
          if (st) st.didPanMove = true;
        }
        const span = Math.max(minBars, dragStartEnd - dragStartStart);
        const barsPerPx = span / Math.max(rect.width * (iw / width), 40);
        const shift = Math.round(-dxPx * barsPerPx);
        let ns = dragStartStart + shift;
        let ne = dragStartEnd + shift;
        if (ns < 0) {
          ne -= ns;
          ns = 0;
        }
        if (ne > totalLen) {
          ns -= ne - totalLen;
          ne = totalLen;
        }
        ns = Math.max(0, ns);
        ne = Math.min(totalLen, Math.max(ns + minBars, ne));
        const vp = getViewport(svgEl, dataKey, totalLen);
        if (ns !== vp.start || ne !== vp.end) {
          vp.start = ns;
          vp.end = ne;
          hideTooltip();
          onViewportChange(vp);
        }
        return;
      }

      if (sliceLen <= 0) return;
      const clampedX = Math.max(pad.l, Math.min(width - pad.r, sx));
      const clampedY = Math.max(pad.t, Math.min(height - pad.b, sy));
      const fracX = (clampedX - pad.l) / iw;
      const localIdx = barCentered
        ? Math.max(0, Math.min(sliceLen - 1, Math.floor(fracX * sliceLen)))
        : Math.max(0, Math.min(sliceLen - 1, Math.round(fracX * Math.max(1, sliceLen - 1))));
      const snapX = barCentered
        ? pad.l + ((localIdx + 0.5) / Math.max(1, sliceLen)) * iw
        : sliceLen > 1
        ? pad.l + (localIdx / (sliceLen - 1)) * iw
        : pad.l + iw / 2;
      const valAtY = maxVal - ((clampedY - pad.t) / ih) * (maxVal - minVal);

      vLine.setAttribute("x1", snapX.toFixed(1));
      vLine.setAttribute("x2", snapX.toFixed(1));
      hLine.setAttribute("y1", clampedY.toFixed(1));
      hLine.setAttribute("y2", clampedY.toFixed(1));

      yPillRect.setAttribute("y", Math.max(pad.t, Math.min(height - pad.b - 16, clampedY - 8)).toFixed(1));
      yPillText.setAttribute("y", Math.max(pad.t + 11, Math.min(height - pad.b - 5, clampedY + 3)).toFixed(1));
      yPillText.textContent = String(formatY(valAtY)).slice(0, 10);

      const xLbl = String(getXLabel(localIdx) || "");
      const xW = Math.max(54, Math.min(122, xLbl.length * 5.8 + 12));
      const xBoxX = Math.max(pad.l, Math.min(width - pad.r - xW, snapX - xW / 2));
      xPillRect.setAttribute("x", xBoxX.toFixed(1));
      xPillRect.setAttribute("width", xW.toFixed(1));
      xPillText.setAttribute("x", (xBoxX + xW / 2).toFixed(1));
      xPillText.textContent = xLbl;

      ov.setAttribute("visibility", "visible");

      if (typeof onHover === "function") onHover(localIdx, valAtY, e);
      if (typeof getTooltipHtml === "function") {
        const html = getTooltipHtml(localIdx, valAtY);
        if (html) {
          const tip = getOrCreateTooltip();
          tip.innerHTML = html;
          positionTooltip(tip, e.clientX, e.clientY);
        }
      }
    };

    const onPointerLeave = () => {
      ov.setAttribute("visibility", "hidden");
      hideTooltip();
      if (!dragging && typeof onLeave === "function") onLeave();
    };

    const onPointerDown = (e) => {
      if (e.button !== 0 || !onViewportChange || !canZoomPan() || totalLen <= minBars) return;
      const vp = getViewport(svgEl, dataKey, totalLen);
      dragging = true;
      didPanMove = false;
      dragStartX = e.clientX;
      dragStartStart = vp.start;
      dragStartEnd = vp.end;
      dragStates.set(svgEl, {
        active: true,
        startX: e.clientX,
        startStart: vp.start,
        startEnd: vp.end,
        didPanMove: false,
      });
      svgEl.style.cursor = "grabbing";
      window.addEventListener("pointerup", onPointerUp);
      try {
        svgEl.setPointerCapture(e.pointerId);
      } catch (_) {}
    };

    const onPointerUp = (e) => {
      window.removeEventListener("pointerup", onPointerUp);
      if (!dragging) return;
      dragging = false;
      const st = dragStates.get(svgEl);
      const moved = didPanMove || Boolean(st && st.didPanMove);
      dragStates.delete(svgEl);
      svgEl.style.cursor = canZoomPan() ? "grab" : "crosshair";
      try {
        svgEl.releasePointerCapture(e.pointerId);
      } catch (_) {}
      if (moved) {
        svgEl.dataset.jtvJustPanned = "1";
        setTimeout(() => delete svgEl.dataset.jtvJustPanned, 80);
      }
    };

    const onWheel = (e) => {
      if (!onViewportChange || !canZoomPan() || totalLen <= minBars) return;
      e.preventDefault();
      const { sx } = toSvgCoords(e);
      const anchor = Math.max(0.05, Math.min(0.95, (sx - pad.l) / iw));
      const vp = getViewport(svgEl, dataKey, totalLen);
      const curSpan = vp.end - vp.start;
      const factor = e.deltaY > 0 ? 1.18 : 0.84;
      const nextSpan = Math.max(minBars, Math.min(totalLen, Math.round(curSpan * factor)));
      if (nextSpan === curSpan) return;
      const anchorIdx = vp.start + curSpan * anchor;
      let ns = Math.round(anchorIdx - nextSpan * anchor);
      let ne = ns + nextSpan;
      if (ns < 0) {
        ne -= ns;
        ns = 0;
      }
      if (ne > totalLen) {
        ns -= ne - totalLen;
        ne = totalLen;
      }
      vp.start = Math.max(0, ns);
      vp.end = Math.min(totalLen, Math.max(vp.start + minBars, ne));
      onViewportChange(vp);
    };

    const onDblClick = () => {
      if (!onViewportChange || !canZoomPan()) return;
      dragStates.delete(svgEl);
      resetViewport(svgEl);
      const vp = getViewport(svgEl, dataKey, totalLen);
      onViewportChange(vp);
      window.JervisApp?.toast?.("Chart zoom & pan reset");
    };

    svgEl.style.cursor = dragging ? "grabbing" : onViewportChange && canZoomPan() ? "grab" : "crosshair";
    svgEl.style.userSelect = "none";
    svgEl.addEventListener("pointermove", onPointerMove);
    svgEl.addEventListener("pointerleave", onPointerLeave);
    svgEl.addEventListener("pointerdown", onPointerDown);
    svgEl.addEventListener("pointerup", onPointerUp);
    svgEl.addEventListener("pointercancel", onPointerUp);
    svgEl.addEventListener("wheel", onWheel, { passive: false });
    svgEl.addEventListener("dblclick", onDblClick);

    cleanupFns.set(svgEl, () => {
      svgEl.removeEventListener("pointermove", onPointerMove);
      svgEl.removeEventListener("pointerleave", onPointerLeave);
      svgEl.removeEventListener("pointerdown", onPointerDown);
      svgEl.removeEventListener("pointerup", onPointerUp);
      svgEl.removeEventListener("pointercancel", onPointerUp);
      window.removeEventListener("pointerup", onPointerUp);
      svgEl.removeEventListener("wheel", onWheel);
      svgEl.removeEventListener("dblclick", onDblClick);
    });
  }

  /**
   * Attach nearest-point / bar interactive highlight & floating tooltip to scatter,
   * histogram, yearly bar, Q-Q plot, or knowledge-graph SVGs.
   */
  function attachPointTooltip(svgEl, points, opts = {}) {
    if (!svgEl) return;
    if (cleanupFns.has(svgEl)) {
      try {
        cleanupFns.get(svgEl)();
      } catch (_) {}
      cleanupFns.delete(svgEl);
    }
    if (!points?.length) return;
    const { width = 400, height = 200, maxDist = 42, onClick = null } = opts;

    let ring = svgEl.querySelector("circle.jtv-pt-ring");
    if (ring) ring.remove();
    ring = svgCreate("circle", {
      class: "jtv-pt-ring",
      cx: 0,
      cy: 0,
      r: 7,
      fill: "rgba(255,153,0,0.22)",
      stroke: "#ff9900",
      "stroke-width": 1.6,
      "pointer-events": "none",
      visibility: "hidden",
    });
    svgEl.appendChild(ring);

    let activePt = null;

    const findNearest = (e) => {
      const rect = svgEl.getBoundingClientRect();
      const sx = ((e.clientX - rect.left) / Math.max(rect.width, 1)) * width;
      const sy = ((e.clientY - rect.top) / Math.max(rect.height, 1)) * height;
      let best = null;
      let bestD = maxDist;
      for (const p of points) {
        const d = Math.hypot(sx - p.x, sy - p.y);
        if (d < bestD) {
          bestD = d;
          best = p;
        }
      }
      return best;
    };

    const onMove = (e) => {
      const pt = findNearest(e);
      activePt = pt;
      if (!pt) {
        ring.setAttribute("visibility", "hidden");
        hideTooltip();
        return;
      }
      ring.setAttribute("cx", pt.x.toFixed(1));
      ring.setAttribute("cy", pt.y.toFixed(1));
      ring.setAttribute("visibility", "visible");
      const tip = getOrCreateTooltip();
      tip.innerHTML = pt.html;
      positionTooltip(tip, e.clientX, e.clientY);
    };
    const onLeave = () => {
      activePt = null;
      ring.setAttribute("visibility", "hidden");
      hideTooltip();
    };
    const onClk = () => {
      if (activePt && typeof onClick === "function") onClick(activePt);
    };

    svgEl.style.cursor = "crosshair";
    svgEl.addEventListener("pointermove", onMove);
    svgEl.addEventListener("pointerleave", onLeave);
    if (onClick) svgEl.addEventListener("click", onClk);

    cleanupFns.set(svgEl, () => {
      svgEl.removeEventListener("pointermove", onMove);
      svgEl.removeEventListener("pointerleave", onLeave);
      if (onClick) svgEl.removeEventListener("click", onClk);
    });
  }

  window.JervisChartFX = {
    getViewport,
    resetViewport,
    attachInteractiveViewport,
    attachPointTooltip,
    fmtTs,
    hideTooltip,
  };
})();
