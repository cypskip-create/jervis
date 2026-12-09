/* Jervis TradingView-Grade Interactive Chart Engine v2 (tv_chart_engine.js)
 *
 * Authentic TradingView / Quantower chart interactivity across EVERY SVG chart in the terminal:
 *  - Infinite left-scroll historical pagination via onReachLeftEdge(vp) + shiftViewport(svgEl, added)
 *  - Smooth cursor-anchored mouse-wheel zoom (in/out) with optional right-edge future whitespace
 *  - Click-and-drag horizontal pan across historical bars (yields to active drawing tools)
 *  - TradingView-style Y-axis vertical drag scaling (grab right price axis to stretch/compress)
 *  - Double-click anywhere to reset zoom/pan/Y-scale cleanly
 *  - Viewport preservation when live ticks append bars or history prepends bars (never jumps!)
 *  - Precision vertical + horizontal dashed crosshairs + axis pills + collision-aware dark tooltip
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
    if (!vp || vp.dataKey !== dataKey) {
      vp = {
        dataKey,
        totalLen,
        start: Math.max(0, totalLen - vis),
        end: totalLen,
        rightPad: 0,
        yScale: 1.0,
      };
      viewports.set(svgEl, vp);
    } else {
      const prevTotal = vp.totalLen || totalLen;
      const wasPinnedRight = vp.end >= prevTotal - 1;
      vp.totalLen = totalLen;
      if (wasPinnedRight && totalLen > prevTotal) {
        const span = Math.max(12, vp.end - vp.start);
        vp.end = totalLen;
        vp.start = Math.max(0, totalLen - span);
      } else {
        vp.start = Math.max(0, Math.min(Math.max(0, totalLen - 10), vp.start));
        vp.end = Math.max(vp.start + Math.min(10, totalLen), Math.min(totalLen, vp.end));
      }
      if (!Number.isFinite(vp.yScale) || vp.yScale <= 0) vp.yScale = 1.0;
      if (!Number.isFinite(vp.rightPad)) vp.rightPad = 0;
    }
    return vp;
  }

  /**
   * Shift an active viewport right by `addedCount` bars after prepending older historical bars
   * so the user's current view and active drag never jump or flicker!
   */
  function shiftViewport(svgEl, addedCount, newTotalLen) {
    if (!svgEl || !addedCount) return;
    const vp = viewports.get(svgEl);
    if (vp) {
      vp.start = Math.max(0, vp.start + addedCount);
      vp.end = Math.min(newTotalLen, vp.end + addedCount);
      vp.totalLen = newTotalLen;
    }
    const st = dragStates.get(svgEl);
    if (st && st.active) {
      st.startStart += addedCount;
      st.startEnd += addedCount;
    }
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
   * mouse-wheel zoom, click-and-drag pan, Y-axis drag scaling, infinite left-edge history backfill,
   * and double-click reset to any time-series SVG chart.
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
      onReachLeftEdge = null,
      loadingHistory = false,
      canZoomPan = () => true,
      minBars = 14,
      barCentered = false,
      maxRightPad = 14,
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
    const yPillW = Math.max(48, Math.min(76, pad.r - 2));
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
      width: 96,
      height: 16,
      rx: 2,
      fill: "#111827",
      stroke: "#ff9900",
      "stroke-width": 0.9,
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

    // Loading older history indicator pill on left edge
    if (loadingHistory) {
      const ld = svgCreate("g", { class: "jtv-hist-pill", "pointer-events": "none" });
      ld.append(
        svgCreate("rect", { x: pad.l + 6, y: pad.t + 6, width: 138, height: 18, rx: 3, fill: "rgba(10,14,22,0.92)", stroke: "#38bdf8", "stroke-width": 0.9 }),
        Object.assign(svgCreate("text", { x: pad.l + 13, y: pad.t + 18, fill: "#38bdf8", "font-size": 8.8, "font-weight": 700, "font-family": "var(--font-mono)" }), { textContent: "◂ LOADING HISTORY…" })
      );
      svgEl.appendChild(ld);
    }

    // Subtle zoom/scroll badge + clickable "Jump to Live ->" button when scrolled back
    const vpCur = viewports.get(svgEl);
    const isScrolledBack = vpCur && vpCur.end < totalLen - 1;
    if (onViewportChange && totalLen > 0 && (sliceLen < totalLen || isScrolledBack || (vpCur && Math.abs((vpCur.yScale || 1) - 1) > 0.04))) {
      const badge = svgCreate("g", { class: "jtv-zoom-badge", "pointer-events": "none" });
      const bRect = svgCreate("rect", {
        x: pad.l + 6,
        y: height - pad.b - 20,
        width: 178,
        height: 16,
        rx: 3,
        fill: "rgba(8,12,20,0.88)",
        stroke: "rgba(255,153,0,0.45)",
      });
      const bTxt = svgCreate("text", {
        x: pad.l + 12,
        y: height - pad.b - 9,
        fill: "#fbbf24",
        "font-size": 8.5,
        "font-family": "var(--font-mono)",
      });
      const yLbl = vpCur && Math.abs((vpCur.yScale || 1) - 1) > 0.04 ? ` · Y ${(vpCur.yScale).toFixed(1)}x` : "";
      bTxt.textContent = `${sliceLen}/${totalLen}b${yLbl} · Dbl-click reset`;
      badge.append(bRect, bTxt);
      svgEl.appendChild(badge);
    }

    if (onViewportChange && isScrolledBack) {
      const liveBtn = svgCreate("g", { class: "jtv-live-jump", style: "cursor:pointer" });
      const lx = width - pad.r - 92;
      const ly = height - pad.b - 22;
      liveBtn.append(
        svgCreate("rect", { x: lx, y: ly, width: 86, height: 18, rx: 3, fill: "rgba(255,153,0,0.92)", stroke: "#fff", "stroke-width": 0.6 }),
        Object.assign(svgCreate("text", { x: lx + 43, y: ly + 12, "text-anchor": "middle", fill: "#05070b", "font-size": 8.8, "font-weight": 800, "font-family": "var(--font-mono)" }), { textContent: "LIVE EDGE →" })
      );
      liveBtn.addEventListener("pointerdown", (ev) => {
        ev.stopPropagation();
        const vp = getViewport(svgEl, dataKey, totalLen);
        const span = Math.max(minBars, vp.end - vp.start);
        vp.end = totalLen;
        vp.start = Math.max(0, totalLen - span);
        vp.rightPad = 0;
        onViewportChange(vp);
      });
      svgEl.appendChild(liveBtn);
    }

    const existingDrag = dragStates.get(svgEl);
    let dragging = Boolean(existingDrag && existingDrag.active);
    let dragMode = existingDrag ? existingDrag.mode : "pan"; // pan | yscale
    let dragStartX = existingDrag ? existingDrag.startX : 0;
    let dragStartY = existingDrag ? existingDrag.startY : 0;
    let dragStartStart = existingDrag ? existingDrag.startStart : 0;
    let dragStartEnd = existingDrag ? existingDrag.startEnd : 0;
    let dragStartRightPad = existingDrag ? existingDrag.startRightPad : 0;
    let dragStartYScale = existingDrag ? existingDrag.startYScale : 1.0;
    let didPanMove = existingDrag ? existingDrag.didPanMove : false;

    const toSvgCoords = (e) => {
      const rect = svgEl.getBoundingClientRect();
      const sx = ((e.clientX - rect.left) / Math.max(rect.width, 1)) * width;
      const sy = ((e.clientY - rect.top) / Math.max(rect.height, 1)) * height;
      return { sx, sy, rect };
    };

    const maybeTriggerLeftBackfill = (vp) => {
      if (typeof onReachLeftEdge === "function" && vp.start <= 18) {
        onReachLeftEdge(vp);
      }
    };

    const onPointerMove = (e) => {
      if (dragging && e.buttons === 0) {
        onPointerUp(e);
        return;
      }
      const { sx, sy, rect } = toSvgCoords(e);
      if (dragging && onViewportChange && totalLen > minBars) {
        const st = dragStates.get(svgEl);
        if (dragMode === "yscale") {
          const dyPx = e.clientY - dragStartY;
          if (Math.abs(dyPx) > 2) {
            didPanMove = true;
            if (st) st.didPanMove = true;
          }
          const vp = getViewport(svgEl, dataKey, totalLen);
          const nextScale = Math.max(0.35, Math.min(4.0, dragStartYScale * Math.exp(dyPx * 0.006)));
          if (Math.abs(nextScale - (vp.yScale || 1.0)) > 0.01) {
            vp.yScale = nextScale;
            hideTooltip();
            onViewportChange(vp);
          }
          return;
        }

        const dxPx = e.clientX - dragStartX;
        if (Math.abs(dxPx) > 3) {
          didPanMove = true;
          if (st) st.didPanMove = true;
        }
        const curStartStart = st ? st.startStart : dragStartStart;
        const curStartEnd = st ? st.startEnd : dragStartEnd;
        const span = Math.max(minBars, curStartEnd - curStartStart);
        const barsPerPx = span / Math.max(rect.width * (iw / width), 40);
        const shift = Math.round(-dxPx * barsPerPx);
        let ns = curStartStart + shift;
        let ne = curStartEnd + shift;
        let nextRightPad = dragStartRightPad;

        if (ne > totalLen) {
          const overflow = ne - totalLen;
          nextRightPad = Math.min(maxRightPad, Math.max(0, overflow));
          ne = totalLen;
          ns = Math.max(0, totalLen - span);
        } else {
          nextRightPad = 0;
        }
        if (ns < 0) {
          ne -= ns;
          ns = 0;
        }
        ns = Math.max(0, ns);
        ne = Math.min(totalLen, Math.max(ns + minBars, ne));
        const vp = getViewport(svgEl, dataKey, totalLen);
        if (ns !== vp.start || ne !== vp.end || nextRightPad !== (vp.rightPad || 0)) {
          vp.start = ns;
          vp.end = ne;
          vp.rightPad = nextRightPad;
          hideTooltip();
          maybeTriggerLeftBackfill(vp);
          onViewportChange(vp);
        } else if (ns <= 18) {
          maybeTriggerLeftBackfill(vp);
        }
        return;
      }

      // Hover cursor hint over right price axis
      if (onViewportChange && canZoomPan()) {
        svgEl.style.cursor = sx >= width - pad.r ? "ns-resize" : "grab";
      }

      if (sliceLen <= 0) return;
      const clampedX = Math.max(pad.l, Math.min(width - pad.r, sx));
      const clampedY = Math.max(pad.t, Math.min(height - pad.b, sy));
      const fracX = (clampedX - pad.l) / iw;
      const effLen = sliceLen + Math.max(0, Math.round((vpCur?.rightPad || 0)));
      const localIdx = barCentered
        ? Math.max(0, Math.min(sliceLen - 1, Math.floor(fracX * effLen)))
        : Math.max(0, Math.min(sliceLen - 1, Math.round(fracX * Math.max(1, effLen - 1))));
      const snapX = barCentered
        ? pad.l + ((localIdx + 0.5) / Math.max(1, effLen)) * iw
        : effLen > 1
        ? pad.l + (localIdx / (effLen - 1)) * iw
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
      const xW = Math.max(58, Math.min(128, xLbl.length * 5.8 + 12));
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
      const { sx } = toSvgCoords(e);
      const vp = getViewport(svgEl, dataKey, totalLen);
      dragging = true;
      didPanMove = false;
      dragMode = sx >= width - pad.r ? "yscale" : "pan";
      dragStartX = e.clientX;
      dragStartY = e.clientY;
      dragStartStart = vp.start;
      dragStartEnd = vp.end;
      dragStartRightPad = vp.rightPad || 0;
      dragStartYScale = vp.yScale || 1.0;
      dragStates.set(svgEl, {
        active: true,
        mode: dragMode,
        startX: e.clientX,
        startY: e.clientY,
        startStart: vp.start,
        startEnd: vp.end,
        startRightPad: dragStartRightPad,
        startYScale: dragStartYScale,
        didPanMove: false,
      });
      svgEl.style.cursor = dragMode === "yscale" ? "ns-resize" : "grabbing";
      window.addEventListener("pointerup", onPointerUp);
      window.addEventListener("blur", onPointerUp);
      try {
        svgEl.setPointerCapture(e.pointerId);
      } catch (_) {}
    };

    const onPointerUp = (e) => {
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("blur", onPointerUp);
      if (!dragging) return;
      dragging = false;
      const st = dragStates.get(svgEl);
      const moved = didPanMove || Boolean(st && st.didPanMove);
      dragStates.delete(svgEl);
      svgEl.style.cursor = canZoomPan() ? "grab" : "crosshair";
      try {
        if (e && e.pointerId != null) svgEl.releasePointerCapture(e.pointerId);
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
      if (nextSpan === curSpan) {
        if (e.deltaY > 0 && vp.start <= 18) maybeTriggerLeftBackfill(vp);
        return;
      }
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
      maybeTriggerLeftBackfill(vp);
      onViewportChange(vp);
    };

    const onDblClick = () => {
      if (!onViewportChange || !canZoomPan()) return;
      dragStates.delete(svgEl);
      resetViewport(svgEl);
      const vp = getViewport(svgEl, dataKey, totalLen);
      onViewportChange(vp);
      window.JervisApp?.toast?.("Chart zoom, pan & Y-scale reset");
    };

    svgEl.style.cursor = dragging ? (dragMode === "yscale" ? "ns-resize" : "grabbing") : onViewportChange && canZoomPan() ? "grab" : "crosshair";
    svgEl.style.userSelect = "none";
    if (dragging) {
      window.addEventListener("pointerup", onPointerUp);
      window.addEventListener("blur", onPointerUp);
    }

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
      window.removeEventListener("blur", onPointerUp);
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
      const hit = findNearest(e);
      activePt = hit;
      if (!hit) {
        ring.setAttribute("visibility", "hidden");
        hideTooltip();
        return;
      }
      ring.setAttribute("cx", hit.x.toFixed(1));
      ring.setAttribute("cy", hit.y.toFixed(1));
      ring.setAttribute("visibility", "visible");
      if (hit.html) {
        const tip = getOrCreateTooltip();
        tip.innerHTML = hit.html;
        positionTooltip(tip, e.clientX, e.clientY);
      }
    };

    const onLeave = () => {
      activePt = null;
      ring.setAttribute("visibility", "hidden");
      hideTooltip();
    };

    const onClickFn = (e) => {
      if (typeof onClick === "function") {
        const hit = activePt || findNearest(e);
        if (hit) onClick(hit);
      }
    };

    svgEl.style.cursor = typeof onClick === "function" ? "pointer" : "crosshair";
    svgEl.addEventListener("pointermove", onMove);
    svgEl.addEventListener("pointerleave", onLeave);
    if (typeof onClick === "function") svgEl.addEventListener("click", onClickFn);

    cleanupFns.set(svgEl, () => {
      svgEl.removeEventListener("pointermove", onMove);
      svgEl.removeEventListener("pointerleave", onLeave);
      svgEl.removeEventListener("click", onClickFn);
    });
  }

  window.JervisChartFX = {
    getViewport,
    shiftViewport,
    resetViewport,
    attachInteractiveViewport,
    attachPointTooltip,
    hideTooltip,
    fmtTs,
  };
})();
