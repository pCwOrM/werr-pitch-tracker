/**
 * WERR Pitch Renderer (60fps HTML5 Canvas2D)
 * Supports 2D Top-Down Tactical & 2.5D Isometric Projection,
 * parabolic ball height (z) + shadow, velocity trail, Voronoi pitch control,
 * ball heatmap, WERR Z/9Z attack-cone glow, and animated event banners.
 */

export class PitchRenderer {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.mode = "2d"; // "2d" | "2.5d"
    this.layers = {
      werrRadar: true,
      heatmap: false,
      voronoi: false,
      trail: true,
    };
    this.ballTrail = [];
    this.heatmapBins = new Float32Array(21 * 14); // 21x14 FIFA grid
    this.activeBanner = null;
    this.bannerUntil = 0;
  }

  setMode(mode) {
    this.mode = mode === "2.5d" ? "2.5d" : "2d";
  }

  setLayer(name, enabled) {
    if (name in this.layers) this.layers[name] = Boolean(enabled);
  }

  triggerBanner(text, color = "#10b981", durationMs = 2200) {
    this.activeBanner = { text, color };
    this.bannerUntil = performance.now() + durationMs;
  }

  resetOverlays() {
    this.ballTrail = [];
    this.heatmapBins.fill(0);
    this.activeBanner = null;
  }

  /**
   * Projects normalized pitch coordinates [0..100, 0..100] to canvas pixels.
   */
  project(nx, ny, nz = 0) {
    const w = this.canvas.width;
    const h = this.canvas.height;
    const padX = w * 0.055;
    const padY = h * 0.085;
    const pw = w - padX * 2;
    const ph = h - padY * 2;

    if (this.mode === "2d") {
      return {
        x: padX + (nx / 100.0) * pw,
        y: padY + (ny / 100.0) * ph - nz * 4.5,
        groundY: padY + (ny / 100.0) * ph,
        scale: 1.0,
      };
    }

    // 2.5D Isometric / Broadcast Perspective
    const yNorm = ny / 100.0;
    const xNorm = (nx - 50.0) / 50.0;
    const depth = 0.72 + yNorm * 0.38; // narrower at top, wider at bottom
    const px = w * 0.5 + xNorm * (pw * 0.52) * depth;
    const py = padY + 0.04 * ph + yNorm * (ph * 0.88);
    return {
      x: px,
      y: py - nz * 6.5 * depth,
      groundY: py,
      scale: depth,
    };
  }

  resizeIfNeeded() {
    const rect = this.canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const targetW = Math.max(320, Math.floor(rect.width * dpr));
    const targetH = Math.max(200, Math.floor(rect.height * dpr));
    if (this.canvas.width !== targetW || this.canvas.height !== targetH) {
      this.canvas.width = targetW;
      this.canvas.height = targetH;
    }
  }

  drawPitch() {
    const ctx = this.ctx;
    const w = this.canvas.width;
    const h = this.canvas.height;

    ctx.clearRect(0, 0, w, h);

    // Outer stadium apron
    const bgGrad = ctx.createLinearGradient(0, 0, 0, h);
    bgGrad.addColorStop(0, "#07131a");
    bgGrad.addColorStop(1, "#0a1d24");
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, w, h);

    // Draw grass stripes
    const stripes = 10;
    for (let i = 0; i < stripes; i++) {
      const x0 = (i / stripes) * 100;
      const x1 = ((i + 1) / stripes) * 100;
      const pTL = this.project(x0, 0);
      const pTR = this.project(x1, 0);
      const pBR = this.project(x1, 100);
      const pBL = this.project(x0, 100);

      ctx.beginPath();
      ctx.moveTo(pTL.x, pTL.y);
      ctx.lineTo(pTR.x, pTR.y);
      ctx.lineTo(pBR.x, pBR.y);
      ctx.lineTo(pBL.x, pBL.y);
      ctx.closePath();
      ctx.fillStyle = i % 2 === 0 ? "#123e2a" : "#154730";
      ctx.fill();
    }

    const lineStroke = (x1, y1, x2, y2) => {
      const a = this.project(x1, y1);
      const b = this.project(x2, y2);
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
    };

    const drawPoly = (pts) => {
      ctx.beginPath();
      pts.forEach(([x, y], idx) => {
        const p = this.project(x, y);
        if (idx === 0) ctx.moveTo(p.x, p.y);
        else ctx.lineTo(p.x, p.y);
      });
      ctx.closePath();
      ctx.stroke();
    };

    ctx.strokeStyle = "rgba(230, 245, 238, 0.72)";
    ctx.lineWidth = Math.max(1.4, w * 0.0018);

    // Outer boundary & halfway line
    drawPoly([
      [0, 0],
      [100, 0],
      [100, 100],
      [0, 100],
    ]);
    lineStroke(50, 0, 50, 100);

    // Center circle (sampled polygon for 2.5D perspective accuracy)
    const circlePts = [];
    for (let a = 0; a < 36; a++) {
      const rad = (a / 36) * Math.PI * 2;
      circlePts.push([50 + Math.cos(rad) * 8.7, 50 + Math.sin(rad) * 13.4]);
    }
    drawPoly(circlePts);

    // Penalty boxes & 6-yard boxes
    drawPoly([
      [0, 21.1],
      [15.7, 21.1],
      [15.7, 78.9],
      [0, 78.9],
    ]);
    drawPoly([
      [0, 36.8],
      [5.2, 36.8],
      [5.2, 63.2],
      [0, 63.2],
    ]);
    drawPoly([
      [100, 21.1],
      [84.3, 21.1],
      [84.3, 78.9],
      [100, 78.9],
    ]);
    drawPoly([
      [100, 36.8],
      [94.8, 36.8],
      [94.8, 63.2],
      [100, 63.2],
    ]);

    // Goals
    ctx.strokeStyle = "rgba(255, 255, 255, 0.9)";
    drawPoly([
      [-1.5, 44.6],
      [0, 44.6],
      [0, 55.4],
      [-1.5, 55.4],
    ]);
    drawPoly([
      [100, 44.6],
      [101.5, 44.6],
      [101.5, 55.4],
      [100, 55.4],
    ]);
  }

  drawHeatmap() {
    if (!this.layers.heatmap) return;
    const ctx = this.ctx;
    let maxVal = 1;
    for (let i = 0; i < this.heatmapBins.length; i++) {
      if (this.heatmapBins[i] > maxVal) maxVal = this.heatmapBins[i];
    }
    const cols = 21;
    const rows = 14;
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const val = this.heatmapBins[r * cols + c];
        if (val <= 0.1) continue;
        const intensity = Math.min(1, val / maxVal);
        const cx = ((c + 0.5) / cols) * 100;
        const cy = ((r + 0.5) / rows) * 100;
        const p = this.project(cx, cy);
        const rad = this.canvas.width * 0.04 * p.scale;
        const grad = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, rad);
        grad.addColorStop(0, `rgba(245, 158, 11, ${0.42 * intensity})`);
        grad.addColorStop(1, "rgba(245, 158, 11, 0)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(p.x, p.y, rad, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  drawVoronoi(players) {
    if (!this.layers.voronoi || !players || players.length === 0) return;
    const ctx = this.ctx;
    const cols = 24;
    const rows = 16;
    const dx = 100 / cols;
    const dy = 100 / rows;
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const gx = (c + 0.5) * dx;
        const gy = (r + 0.5) * dy;
        let bestDist = Infinity;
        let bestTeam = "home";
        for (const pl of players) {
          const d = (pl.x - gx) * (pl.x - gx) + (pl.y - gy) * (pl.y - gy);
          if (d < bestDist) {
            bestDist = d;
            bestTeam = pl.team;
          }
        }
        const pTL = this.project(c * dx, r * dy);
        const pTR = this.project((c + 1) * dx, r * dy);
        const pBR = this.project((c + 1) * dx, (r + 1) * dy);
        const pBL = this.project(c * dx, (r + 1) * dy);
        ctx.beginPath();
        ctx.moveTo(pTL.x, pTL.y);
        ctx.lineTo(pTR.x, pTR.y);
        ctx.lineTo(pBR.x, pBR.y);
        ctx.lineTo(pBL.x, pBL.y);
        ctx.closePath();
        ctx.fillStyle =
          bestTeam === "home" ? "rgba(59, 130, 246, 0.14)" : "rgba(239, 68, 68, 0.14)";
        ctx.fill();
      }
    }
  }

  drawWerrRadar(ball, werr) {
    if (!this.layers.werrRadar || !werr) return;
    const ctx = this.ctx;
    const p = this.project(ball.x, ball.y);
    const regime = werr.regime_mod9;
    const color =
      regime === 0
        ? "244, 63, 94"
        : regime === 6
          ? "245, 158, 11"
          : "16, 185, 129";

    const radius = this.canvas.width * (0.055 + 0.065 * (werr.danger_index || 0.2)) * p.scale;
    const grad = ctx.createRadialGradient(p.x, p.groundY, 2, p.x, p.groundY, radius);
    grad.addColorStop(0, `rgba(${color}, 0.36)`);
    grad.addColorStop(0.65, `rgba(${color}, 0.14)`);
    grad.addColorStop(1, `rgba(${color}, 0)`);

    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(p.x, p.groundY, radius, 0, Math.PI * 2);
    ctx.fill();

    // Attack direction cone
    const attackRight = (werr.pressure_home || 0.5) >= (werr.pressure_away || 0.5);
    const dir = attackRight ? 1 : -1;
    const tip = this.project(Math.max(0, Math.min(100, ball.x + dir * 14)), ball.y);
    ctx.strokeStyle = `rgba(${color}, 0.55)`;
    ctx.lineWidth = Math.max(1.5, this.canvas.width * 0.0022);
    ctx.setLineDash([5, 5]);
    ctx.beginPath();
    ctx.moveTo(p.x, p.groundY);
    ctx.lineTo(tip.x, tip.groundY);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  drawPlayers(players, ball) {
    if (!players) return;
    const ctx = this.ctx;
    const baseR = Math.max(6, this.canvas.width * 0.0115);

    // Sort by y for clean 2.5D overlap
    const sorted = [...players].sort((a, b) => a.y - b.y);
    for (const pl of sorted) {
      const p = this.project(pl.x, pl.y);
      const r = baseR * p.scale;
      const distBall = Math.hypot(pl.x - ball.x, pl.y - ball.y);

      if (distBall < 4.5) {
        ctx.strokeStyle = "rgba(255, 255, 255, 0.75)";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(p.x, p.y, r + 4, 0, Math.PI * 2);
        ctx.stroke();
      }

      ctx.fillStyle = pl.team === "home" ? "#2563eb" : "#dc2626";
      ctx.beginPath();
      ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
      ctx.fill();

      ctx.strokeStyle = "#f8fafc";
      ctx.lineWidth = 1.4;
      ctx.stroke();

      ctx.fillStyle = "#ffffff";
      ctx.font = `700 ${Math.max(9, Math.round(r * 0.95))}px Inter, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(String(pl.num), p.x, p.y + 0.5);
    }
  }

  drawBall(ball) {
    const ctx = this.ctx;
    this.ballTrail.push({ x: ball.x, y: ball.y, z: ball.z || 0 });
    if (this.ballTrail.length > 28) this.ballTrail.shift();

    // Update heatmap
    const hc = Math.min(20, Math.max(0, Math.floor((ball.x / 100) * 21)));
    const hr = Math.min(13, Math.max(0, Math.floor((ball.y / 100) * 14)));
    this.heatmapBins[hr * 21 + hc] += 1;

    if (this.layers.trail && this.ballTrail.length > 1) {
      for (let i = 1; i < this.ballTrail.length; i++) {
        const a = this.project(this.ballTrail[i - 1].x, this.ballTrail[i - 1].y, this.ballTrail[i - 1].z);
        const b = this.project(this.ballTrail[i].x, this.ballTrail[i].y, this.ballTrail[i].z);
        const alpha = (i / this.ballTrail.length) * 0.75;
        ctx.strokeStyle = `rgba(103, 232, 249, ${alpha})`;
        ctx.lineWidth = Math.max(1.5, (i / this.ballTrail.length) * 4);
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
      }
    }

    const bp = this.project(ball.x, ball.y, ball.z || 0);
    const br = Math.max(5, this.canvas.width * 0.0078) * bp.scale;

    // Ground shadow
    ctx.fillStyle = "rgba(0, 0, 0, 0.42)";
    ctx.beginPath();
    ctx.ellipse(bp.x, bp.groundY + 2, br * 1.1, br * 0.65, 0, 0, Math.PI * 2);
    ctx.fill();

    // Ball body
    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.arc(bp.x, bp.y, br, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }

  drawBanner() {
    if (!this.activeBanner || performance.now() > this.bannerUntil) {
      this.activeBanner = null;
      return;
    }
    const ctx = this.ctx;
    const w = this.canvas.width;
    const h = this.canvas.height;
    const boxW = Math.min(w * 0.56, 420);
    const boxH = 44;
    const x = (w - boxW) / 2;
    const y = h * 0.08;

    ctx.fillStyle = "rgba(7, 11, 18, 0.88)";
    ctx.strokeStyle = this.activeBanner.color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.roundRect(x, y, boxW, boxH, 10);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#f8fafc";
    ctx.font = "800 15px Inter, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(this.activeBanner.text, w / 2, y + boxH / 2);
  }

  render(frame) {
    this.resizeIfNeeded();
    this.drawPitch();
    this.drawVoronoi(frame.players);
    this.drawHeatmap();
    this.drawWerrRadar(frame.ball, frame.werr);
    this.drawPlayers(frame.players, frame.ball);
    this.drawBall(frame.ball);
    this.drawBanner();
  }
}
