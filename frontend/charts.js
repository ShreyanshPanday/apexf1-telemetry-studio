/**
 * ApexF1 HiDPI Canvas Charting & Live Track Map Renderer
 */
window.ApexCharts = (() => {
  function setupCanvas(canvas) {
    const rect = canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(200, Math.floor(rect.width));
    const h = Math.max(120, Math.floor(rect.height));
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h };
  }

  function rotatePoint(x, y, deg) {
    const rad = (deg * Math.PI) / 180;
    const c = Math.cos(rad);
    const s = Math.sin(rad);
    return [x * c - y * s, x * s + y * c];
  }

  function computeTrackBounds(xs, ys, rotationDeg, w, h, pad = 34) {
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    const rx = [], ry = [];
    for (let i = 0; i < xs.length; i++) {
      if (xs[i] == null || ys[i] == null) continue;
      const [px, py] = rotatePoint(xs[i], ys[i], rotationDeg);
      rx.push(px);
      ry.push(py);
      if (px < minX) minX = px;
      if (px > maxX) maxX = px;
      if (py < minY) minY = py;
      if (py > maxY) maxY = py;
    }
    const spanX = Math.max(1, maxX - minX);
    const spanY = Math.max(1, maxY - minY);
    const scale = Math.min((w - pad * 2) / spanX, (h - pad * 2) / spanY);
    const ox = (w - spanX * scale) / 2 - minX * scale;
    const oy = (h - spanY * scale) / 2 + maxY * scale; // flip Y so north is up
    return {
      toCanvas(x, y) {
        const [px, py] = rotatePoint(x, y, rotationDeg);
        return [ox + px * scale, oy - py * scale];
      },
      scale,
    };
  }

  function drawTrackMap(canvas, track, cars, opts = {}) {
    const { ctx, w, h } = setupCanvas(canvas);
    ctx.clearRect(0, 0, w, h);

    if (!track || !track.x || track.x.length < 5) {
      ctx.fillStyle = "#8b98b0";
      ctx.font = "13px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Load a session to render the live circuit map", w / 2, h / 2);
      return [];
    }

    const rot = track.rotation || 0;
    const proj = computeTrackBounds(track.x, track.y, rot, w, h, 38);

    // Track surface outer glow based on flag status
    const flagCol = opts.flagStatus === "5"
      ? "rgba(225, 6, 0, 0.35)"
      : opts.flagStatus === "4" || opts.flagStatus === "6"
      ? "rgba(245, 158, 11, 0.32)"
      : "rgba(0, 229, 255, 0.12)";

    ctx.lineJoin = "round";
    ctx.lineCap = "round";

    // Outer kerb/glow
    ctx.beginPath();
    track.x.forEach((x, i) => {
      const [cx, cy] = proj.toCanvas(x, track.y[i]);
      if (i === 0) ctx.moveTo(cx, cy);
      else ctx.lineTo(cx, cy);
    });
    ctx.closePath();
    ctx.strokeStyle = flagCol;
    ctx.lineWidth = 14;
    ctx.stroke();

    // Asphalt centerline
    ctx.beginPath();
    track.x.forEach((x, i) => {
      const [cx, cy] = proj.toCanvas(x, track.y[i]);
      if (i === 0) ctx.moveTo(cx, cy);
      else ctx.lineTo(cx, cy);
    });
    ctx.closePath();
    ctx.strokeStyle = "#2b364d";
    ctx.lineWidth = 7;
    ctx.stroke();

    // Inner racing line
    ctx.strokeStyle = "#48587a";
    ctx.lineWidth = 2;
    ctx.stroke();

    // DRS zones
    if (opts.showDrs !== false && Array.isArray(track.drs_segments)) {
      ctx.strokeStyle = "#22c55e";
      ctx.lineWidth = 3.5;
      for (const [s0, s1] of track.drs_segments) {
        ctx.beginPath();
        for (let i = s0; i <= s1 && i < track.x.length; i++) {
          const [cx, cy] = proj.toCanvas(track.x[i], track.y[i]);
          if (i === s0) ctx.moveTo(cx, cy);
          else ctx.lineTo(cx, cy);
        }
        ctx.stroke();
      }
    }

    // Start/Finish marker
    if (track.x.length > 2) {
      const [sx0, sy0] = proj.toCanvas(track.x[0], track.y[0]);
      const [sx1, sy1] = proj.toCanvas(track.x[1], track.y[1]);
      const ang = Math.atan2(sy1 - sy0, sx1 - sx0) + Math.PI / 2;
      ctx.save();
      ctx.translate(sx0, sy0);
      ctx.rotate(ang);
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(-8, -2, 16, 4);
      ctx.fillStyle = "#e10600";
      ctx.fillRect(-8, -2, 8, 2);
      ctx.fillRect(0, 0, 8, 2);
      ctx.restore();
    }

    // Corner numbers
    if (opts.showCorners !== false && Array.isArray(track.corners)) {
      ctx.font = "600 9px JetBrains Mono, monospace";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      for (const c of track.corners) {
        if (c.x == null || c.y == null) continue;
        const [cx, cy] = proj.toCanvas(c.x, c.y);
        ctx.fillStyle = "rgba(15, 20, 30, 0.85)";
        ctx.beginPath();
        ctx.arc(cx, cy, 7.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = "#3b4a69";
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.fillStyle = "#9fb0cc";
        ctx.fillText(String(c.number), cx, cy + 0.5);
      }
    }

    // Wind compass widget (top-right)
    if (opts.weather && opts.weather.wind_speed != null) {
      const wx = w - 34, wy = 32;
      ctx.save();
      ctx.translate(wx, wy);
      ctx.beginPath();
      ctx.arc(0, 0, 16, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(15, 20, 30, 0.8)";
      ctx.fill();
      ctx.strokeStyle = "#2b364d";
      ctx.lineWidth = 1;
      ctx.stroke();
      const wd = ((opts.weather.wind_dir || 0) * Math.PI) / 180;
      ctx.rotate(wd);
      ctx.beginPath();
      ctx.moveTo(0, -11);
      ctx.lineTo(4, 4);
      ctx.lineTo(0, 1);
      ctx.lineTo(-4, 4);
      ctx.closePath();
      ctx.fillStyle = "#00e5ff";
      ctx.fill();
      ctx.restore();
      ctx.fillStyle = "#8b98b0";
      ctx.font = "9px JetBrains Mono, monospace";
      ctx.textAlign = "center";
      ctx.fillText(`${opts.weather.wind_speed}m/s`, wx, wy + 25);
    }

    // Draw cars (non-selected first, selected on top)
    const hitTargets = [];
    const sortedCars = [...(cars || [])].sort((a, b) => {
      if (a.code === opts.selectedCode) return 1;
      if (b.code === opts.selectedCode) return -1;
      return b.pos - a.pos;
    });

    for (const car of sortedCars) {
      if (car.x == null || car.y == null || !car.active) continue;
      const [cx, cy] = proj.toCanvas(car.x, car.y);
      const isSel = car.code === opts.selectedCode;

      if (isSel) {
        ctx.beginPath();
        ctx.arc(cx, cy, 12, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(0, 229, 255, 0.22)";
        ctx.fill();
        ctx.strokeStyle = "#00e5ff";
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }

      ctx.beginPath();
      ctx.arc(cx, cy, isSel ? 6.5 : 5, 0, Math.PI * 2);
      ctx.fillStyle = car.color || "#38bdf8";
      ctx.fill();
      ctx.strokeStyle = car.inPit ? "#f59e0b" : "#0b0e14";
      ctx.lineWidth = isSel ? 2 : 1.3;
      ctx.stroke();

      if (opts.showLabels !== false || isSel) {
        ctx.font = `${isSel ? "800 10px" : "700 9px"} JetBrains Mono, monospace`;
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        const lx = cx + 8;
        const ly = cy - 6;
        ctx.fillStyle = "rgba(8, 11, 16, 0.78)";
        const tw = ctx.measureText(car.code).width + 4;
        ctx.fillRect(lx - 2, ly - 6, tw, 12);
        ctx.fillStyle = isSel ? "#00e5ff" : "#e6edf7";
        ctx.fillText(car.code, lx, ly);
      }

      hitTargets.push({ code: car.code, cx, cy });
    }

    return hitTargets;
  }

  function drawMiniSectorsTrack(canvas, miniSectors, drvA, colA, drvB, colB) {
    const { ctx, w, h } = setupCanvas(canvas);
    ctx.clearRect(0, 0, w, h);
    if (!miniSectors || !miniSectors.length) return;

    const allX = [], allY = [];
    for (const ms of miniSectors) {
      allX.push(...ms.x);
      allY.push(...ms.y);
    }
    const proj = computeTrackBounds(allX, allY, 0, w, h, 28);

    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    for (const ms of miniSectors) {
      ctx.beginPath();
      ms.x.forEach((x, idx) => {
        const [cx, cy] = proj.toCanvas(x, ms.y[idx]);
        if (idx === 0) ctx.moveTo(cx, cy);
        else ctx.lineTo(cx, cy);
      });
      ctx.strokeStyle = ms.winner === drvA ? colA : colB;
      ctx.lineWidth = 6;
      ctx.stroke();
    }

    // Legend
    ctx.font = "700 11px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    ctx.fillStyle = colA;
    ctx.fillText(`● ${drvA} Faster`, 12, 18);
    ctx.fillStyle = colB;
    ctx.fillText(`● ${drvB} Faster`, 12, 34);
  }

  function drawMultiLineChart(canvas, seriesList, xValues, opts = {}) {
    const { ctx, w, h } = setupCanvas(canvas);
    ctx.clearRect(0, 0, w, h);

    if (!seriesList || !seriesList.length || !xValues || !xValues.length) {
      ctx.fillStyle = "#8b98b0";
      ctx.font = "12px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("No data loaded", w / 2, h / 2);
      return;
    }

    const pad = { l: 48, r: 16, t: 16, b: 24 };
    const pw = Math.max(40, w - pad.l - pad.r);
    const ph = Math.max(40, h - pad.t - pad.b);

    let yMin = opts.yMin ?? Infinity;
    let yMax = opts.yMax ?? -Infinity;
    if (opts.yMin == null || opts.yMax == null) {
      for (const s of seriesList) {
        for (const v of s.data) {
          if (v == null || Number.isNaN(v)) continue;
          if (opts.yMin == null && v < yMin) yMin = v;
          if (opts.yMax == null && v > yMax) yMax = v;
        }
      }
      if (!Number.isFinite(yMin) || !Number.isFinite(yMax)) { yMin = 0; yMax = 1; }
      if (yMax === yMin) { yMin -= 1; yMax += 1; }
      const margin = (yMax - yMin) * 0.08;
      if (opts.yMin == null) yMin -= margin;
      if (opts.yMax == null) yMax += margin;
    }

    const xMin = xValues[0];
    const xMax = xValues[xValues.length - 1] || 1;
    const mapX = (x) => pad.l + ((x - xMin) / Math.max(1e-6, xMax - xMin)) * pw;
    const mapY = (y) => pad.t + ph - ((y - yMin) / Math.max(1e-6, yMax - yMin)) * ph;

    // Grid lines
    ctx.strokeStyle = "rgba(35, 45, 66, 0.7)";
    ctx.lineWidth = 1;
    ctx.font = "10px JetBrains Mono, monospace";
    ctx.fillStyle = "#8b98b0";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let g = 0; g <= 4; g++) {
      const val = yMin + (g / 4) * (yMax - yMin);
      const cy = mapY(val);
      ctx.beginPath();
      ctx.moveTo(pad.l, cy);
      ctx.lineTo(w - pad.r, cy);
      ctx.stroke();
      ctx.fillText(val.toFixed(opts.yDecimals ?? 1), pad.l - 6, cy);
    }

    // Zero reference line
    if (opts.zeroLine && yMin < 0 && yMax > 0) {
      const zy = mapY(0);
      ctx.strokeStyle = "rgba(255, 255, 255, 0.3)";
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(pad.l, zy);
      ctx.lineTo(w - pad.r, zy);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // X labels
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let g = 0; g <= 4; g++) {
      const xv = xMin + (g / 4) * (xMax - xMin);
      const cx = mapX(xv);
      ctx.fillText(`${Math.round(xv)}${opts.xUnit || ""}`, cx, h - pad.b + 5);
    }

    // Series
    for (const s of seriesList) {
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < s.data.length; i++) {
        const yv = s.data[i];
        if (yv == null) { started = false; continue; }
        const cx = mapX(xValues[i]);
        const cy = mapY(yv);
        if (!started) { ctx.moveTo(cx, cy); started = true; }
        else ctx.lineTo(cx, cy);
      }
      ctx.strokeStyle = s.color || "#00e5ff";
      ctx.lineWidth = s.width || 1.8;
      if (s.dashed) ctx.setLineDash([4, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // Legend top-left
    let lx = pad.l + 8;
    ctx.font = "700 10px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    for (const s of seriesList) {
      if (!s.label) continue;
      ctx.fillStyle = s.color || "#00e5ff";
      ctx.fillText(s.label, lx, 4);
      lx += ctx.measureText(s.label).width + 14;
    }

    // Hover crosshair
    if (opts.hoverIdx != null && opts.hoverIdx >= 0 && opts.hoverIdx < xValues.length) {
      const hx = mapX(xValues[opts.hoverIdx]);
      ctx.strokeStyle = "rgba(255,255,255,0.45)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(hx, pad.t);
      ctx.lineTo(hx, pad.t + ph);
      ctx.stroke();

      let ty = pad.t + 4;
      for (const s of seriesList) {
        const val = s.data[opts.hoverIdx];
        if (val == null) continue;
        const cy = mapY(val);
        ctx.fillStyle = s.color || "#00e5ff";
        ctx.beginPath();
        ctx.arc(hx, cy, 3.5, 0, Math.PI * 2);
        ctx.fill();
        if (s.label) {
          const txt = `${s.label}: ${Number(val).toFixed(opts.yDecimals ?? 2)}`;
          ctx.fillStyle = "rgba(8, 11, 16, 0.85)";
          const tw = ctx.measureText(txt).width + 6;
          const bx = hx + 8 + tw > w ? hx - tw - 8 : hx + 8;
          ctx.fillRect(bx, ty, tw, 13);
          ctx.fillStyle = s.color || "#fff";
          ctx.fillText(txt, bx + 3, ty + 1);
          ty += 15;
        }
      }
    }
  }

  function drawFrictionCircle(canvas, latA, longA, colA, latB, longB, colB, lblA, lblB) {
    const { ctx, w, h } = setupCanvas(canvas);
    ctx.clearRect(0, 0, w, h);
    if (!latA || !latA.length) return;

    const cx = w / 2, cy = h / 2;
    const maxG = 5.5;
    const R = Math.min(w, h) / 2 - 26;
    const scale = R / maxG;

    // Concentric G rings
    ctx.font = "9px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    for (let g = 1; g <= 5; g++) {
      ctx.beginPath();
      ctx.arc(cx, cy, g * scale, 0, Math.PI * 2);
      ctx.strokeStyle = g === 5 ? "rgba(225, 6, 0, 0.35)" : "rgba(35, 45, 66, 0.85)";
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.fillStyle = "#8b98b0";
      ctx.fillText(`${g}G`, cx, cy - g * scale - 3);
    }

    // Cross axes
    ctx.strokeStyle = "rgba(139, 152, 176, 0.25)";
    ctx.beginPath();
    ctx.moveTo(cx - R, cy); ctx.lineTo(cx + R, cy);
    ctx.moveTo(cx, cy - R); ctx.lineTo(cx, cy + R);
    ctx.stroke();

    const plotPts = (lx, ly, col) => {
      ctx.fillStyle = col;
      ctx.globalAlpha = 0.55;
      for (let i = 0; i < lx.length; i++) {
        const px = cx + lx[i] * scale;
        const py = cy - ly[i] * scale;
        ctx.beginPath();
        ctx.arc(px, py, 2.2, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1.0;
    };

    plotPts(latB, longB, colB);
    plotPts(latA, longA, colA);

    ctx.font = "700 10px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    ctx.fillStyle = colA;
    ctx.fillText(`● ${lblA}`, 10, 14);
    ctx.fillStyle = colB;
    ctx.fillText(`● ${lblB}`, 10, 28);
    ctx.fillStyle = "#8b98b0";
    ctx.textAlign = "center";
    ctx.fillText("ACCEL (+G)", cx, 12);
    ctx.fillText("BRAKE (-G)", cx, h - 12);
  }

  function drawDegradationChart(canvas, degCurves, driverFilterCodes) {
    const { ctx, w, h } = setupCanvas(canvas);
    ctx.clearRect(0, 0, w, h);
    const curves = (degCurves || []).filter(
      (c) => !driverFilterCodes || driverFilterCodes.includes(c.code)
    );
    if (!curves.length) {
      ctx.fillStyle = "#8b98b0";
      ctx.font = "12px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("No clean stint degradation data available", w / 2, h / 2);
      return;
    }

    let xMax = 1, yMin = Infinity, yMax = -Infinity;
    for (const c of curves) {
      for (const p of c.points) {
        if (p.tyre_age > xMax) xMax = p.tyre_age;
        if (p.fuel_corrected < yMin) yMin = p.fuel_corrected;
        if (p.fuel_corrected > yMax) yMax = p.fuel_corrected;
      }
    }
    const pad = { l: 52, r: 16, t: 18, b: 26 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    yMin -= 0.4;
    yMax += 0.4;

    const mapX = (x) => pad.l + (x / Math.max(1, xMax)) * pw;
    const mapY = (y) => pad.t + ph - ((y - yMin) / Math.max(0.1, yMax - yMin)) * ph;

    ctx.strokeStyle = "rgba(35, 45, 66, 0.7)";
    ctx.fillStyle = "#8b98b0";
    ctx.font = "10px JetBrains Mono, monospace";
    ctx.textAlign = "right";
    for (let g = 0; g <= 4; g++) {
      const yv = yMin + (g / 4) * (yMax - yMin);
      const cy = mapY(yv);
      ctx.beginPath(); ctx.moveTo(pad.l, cy); ctx.lineTo(w - pad.r, cy); ctx.stroke();
      ctx.fillText(yv.toFixed(1) + "s", pad.l - 6, cy + 3);
    }

    ctx.textAlign = "center";
    for (let g = 0; g <= 4; g++) {
      const xv = Math.round((g / 4) * xMax);
      ctx.fillText(`Age ${xv}`, mapX(xv), h - 10);
    }

    for (const c of curves) {
      ctx.strokeStyle = c.color || c.compound_color;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      c.points.forEach((p, idx) => {
        const cx = mapX(p.tyre_age);
        const cy = mapY(p.fuel_corrected);
        if (idx === 0) ctx.moveTo(cx, cy);
        else ctx.lineTo(cx, cy);
      });
      ctx.stroke();

      ctx.fillStyle = c.compound_color;
      for (const p of c.points) {
        ctx.beginPath();
        ctx.arc(mapX(p.tyre_age), mapY(p.fuel_corrected), 2.5, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  function drawPaceBoxPlot(canvas, paceDrivers) {
    const { ctx, w, h } = setupCanvas(canvas);
    ctx.clearRect(0, 0, w, h);
    const items = (paceDrivers || []).filter((d) => d.stats).slice(0, 20);
    if (!items.length) return;

    let yMin = Infinity, yMax = -Infinity;
    for (const d of items) {
      if (d.stats.min < yMin) yMin = d.stats.min;
      if (d.stats.max > yMax) yMax = d.stats.max;
    }
    yMin -= 0.3;
    yMax += 0.3;

    const pad = { l: 52, r: 16, t: 16, b: 30 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const mapY = (y) => pad.t + ph - ((y - yMin) / Math.max(0.1, yMax - yMin)) * ph;

    ctx.strokeStyle = "rgba(35,45,66,0.7)";
    ctx.fillStyle = "#8b98b0";
    ctx.font = "10px JetBrains Mono, monospace";
    ctx.textAlign = "right";
    for (let g = 0; g <= 4; g++) {
      const yv = yMin + (g / 4) * (yMax - yMin);
      const cy = mapY(yv);
      ctx.beginPath(); ctx.moveTo(pad.l, cy); ctx.lineTo(w - pad.r, cy); ctx.stroke();
      ctx.fillText(yv.toFixed(1) + "s", pad.l - 6, cy + 3);
    }

    const colW = pw / items.length;
    items.forEach((d, idx) => {
      const s = d.stats;
      const cx = pad.l + (idx + 0.5) * colW;
      const bw = Math.min(18, colW * 0.55);

      ctx.strokeStyle = d.color;
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.moveTo(cx, mapY(s.min));
      ctx.lineTo(cx, mapY(s.max));
      ctx.stroke();

      const yQ3 = mapY(s.q3);
      const yQ1 = mapY(s.q1);
      ctx.fillStyle = d.color + "55";
      ctx.fillRect(cx - bw / 2, yQ3, bw, Math.max(2, yQ1 - yQ3));
      ctx.strokeRect(cx - bw / 2, yQ3, bw, Math.max(2, yQ1 - yQ3));

      // Median line
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(cx - bw / 2, mapY(s.median));
      ctx.lineTo(cx + bw / 2, mapY(s.median));
      ctx.stroke();

      ctx.fillStyle = "#e6edf7";
      ctx.font = "700 9px JetBrains Mono, monospace";
      ctx.textAlign = "center";
      ctx.fillText(d.code, cx, h - 14);
    });
  }

  return {
    drawTrackMap,
    drawMiniSectorsTrack,
    drawMultiLineChart,
    drawFrictionCircle,
    drawDegradationChart,
    drawPaceBoxPlot,
  };
})();
