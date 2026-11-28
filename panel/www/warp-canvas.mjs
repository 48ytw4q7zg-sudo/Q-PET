// True optical-flow geometry transition fallback for Canvas2D (non-WebGL).
//
// Contract (frozen, owned by the parent renderer):
//   drawWarpCanvas(ctx, images, uvs, clip, weights, columns, rows, width, height)
//     images   : 4 loaded DOM Image elements (any that are not loaded are skipped)
//     uvs      : 4 Float32Arrays, interleaved normalized UV (top-down), row-major
//                (columns + 1) x (rows + 1) vertices, common regular rest mesh
//     clip     : interleaved deformed GL clip positions (x right, y up, -1..1),
//                already includes aspect fit
//     weights  : 4 premultiplied blend weights, sum ~ 1
//     width    : target pixel width of ctx
//     height   : target pixel height of ctx
//
// Behaviour:
//   * Each source is rasterized into a clean offscreen layer (source-over, so
//     neighbouring triangles of one source overwrite instead of accumulating),
//     then all layers are summed in premultiplied space with `lighter` and
//     blitted once. No double-alpha darkening from repeated weighted draws.
//   * Zero weights are skipped. Sources with identical UVs AND identical image
//     are merged into one layer pass (weights added).
//   * If a source's deformed vertices coincide with its rest UV grid (idle) it
//     takes a single drawImage fast path.
//   * Otherwise an adaptive coarse sub-mesh of affine triangles is used: coarse
//     cells on small windows, finer on large ones, bounded to a work budget.

const IDLE_EPS = 0.25; // px
const LAYER_CACHE = new WeakMap(); // ctx -> { layer, result, w, h }

function getBuffers(ctx, width, height) {
  let b = LAYER_CACHE.get(ctx);
  if (!b || b.w < width || b.h < height) {
    if (b && b.w === width && b.h === height) return b;
    b = { layer: ctx.canvas.ownerDocument.createElement('canvas'), result: null, w: width, h: height };
    b.layer.width = width;
    b.layer.height = height;
    b.result = b.layer.cloneNode(false);
    LAYER_CACHE.set(ctx, b);
  }
  return b;
}

// Adaptive cell size in fine-mesh steps.
function pickStep(columns, rows, width, height) {
  const area = width * height;
  const targetPx = area <= 65536 ? 24 : area <= 262144 ? 40 : area <= 1048576 ? 56 : 80;
  const basePx = Math.min(width / Math.max(1, columns), height / Math.max(1, rows));
  let step = Math.floor(targetPx / Math.max(0.001, basePx));
  step = Math.max(1, Math.min(step, Math.max(1, Math.floor(columns / 2)), Math.max(1, Math.floor(rows / 2))));
  return step;
}

function isIdle(uv, cl, count, width, height) {
  for (let k = 0; k < count; k++) {
    const px = uv[k * 2] * width;
    const py = uv[k * 2 + 1] * height;
    const cx = ((cl[k * 2] + 1) * 0.5) * width;
    const cy = ((1 - cl[k * 2 + 1]) * 0.5) * height;
    if (Math.abs(px - cx) > IDLE_EPS || Math.abs(py - cy) > IDLE_EPS) return false;
  }
  return count > 0;
}

// Draw one affine texture-mapped triangle: src pixel coords -> dst canvas coords.
function drawTriangle(g, img, iw, ih, s, d) {
  const s0x = s[0], s0y = s[1], s1x = s[2], s1y = s[3], s2x = s[4], s2y = s[5];
  const d0x = d[0], d0y = d[1], d1x = d[2], d1y = d[3], d2x = d[4], d2y = d[5];
  const e1x = s1x - s0x, e1y = s1y - s0y, e2x = s2x - s0x, e2y = s2y - s0y;
  const det = e1x * e2y - e2x * e1y;
  if (Math.abs(det) < 1e-6) return;
  const f1x = d1x - d0x, f1y = d1y - d0y, f2x = d2x - d0x, f2y = d2y - d0y;
  const m11 = (f1x * e2y - f2x * e1y) / det;
  const m12 = (f2x * e1x - f1x * e2x) / det;
  const m21 = (f1y * e2y - f2y * e1y) / det;
  const m22 = (f2y * e1x - f1y * e2x) / det;
  const dx = d0x - m11 * s0x - m12 * s0y;
  const dy = d0y - m21 * s0x - m22 * s0y;

  // Bounding box in destination space, cull if fully outside.
  const minx = Math.min(d0x, d1x, d2x), maxx = Math.max(d0x, d1x, d2x);
  const miny = Math.min(d0y, d1y, d2y), maxy = Math.max(d0y, d1y, d2y);
  const W = g.canvas.width, H = g.canvas.height;
  if (maxx < 0 || miny < 0 || minx >= W || maxy >= H + 1e6) return;
  if (minx >= W || miny >= H || maxx < -1e6) return;

  // Expand the clip triangle slightly from its centroid to hide affine seams.
  const cx = (d0x + d1x + d2x) / 3, cy = (d0y + d1y + d2y) / 3;
  const pad = 0.5;
  const ex = (x) => x + (x - cx === 0 ? 0 : Math.sign(x - cx) * pad);
  const ey = (y) => y + (y - cy === 0 ? 0 : Math.sign(y - cy) * pad);
  g.save();
  g.beginPath();
  g.moveTo(ex(d0x), ey(d0y));
  g.lineTo(ex(d1x), ey(d1y));
  g.lineTo(ex(d2x), ey(d2y));
  g.closePath();
  g.clip();
  g.transform(m11, m21, m12, m22, dx, dy);
  // Source-space bounding box, expanded 1px, clamped.
  const bx = Math.max(0, Math.floor(Math.min(s0x, s1x, s2x) - 1));
  const by = Math.max(0, Math.floor(Math.min(s0y, s1y, s2y) - 1));
  const bw = Math.min(iw, Math.ceil(Math.max(s0x, s1x, s2x) + 1)) - bx;
  const bh = Math.min(ih, Math.ceil(Math.max(s0y, s1y, s2y) + 1)) - by;
  if (bw > 0 && bh > 0) g.drawImage(img, bx, by, bw, bh, bx, by, bw, bh);
  g.restore();
}

export function drawWarpCanvas(ctx, images, uvs, clip, weights, columns, rows, width, height) {
  if (!ctx || !images || !uvs || !clip || !weights) return;
  width = width | 0;
  height = height | 0;
  if (width <= 0 || height <= 0 || columns < 1 || rows < 1) return;
  const vx = columns + 1, vy = rows + 1;
  const count = vx * vy;

  // Collect active sources; merge identical (image + UV) sources.
  const active = [];
  for (let i = 0; i < 4; i++) {
    const w = weights[i];
    if (!(w > 0)) continue;
    const img = images[i];
    if (!img || !(img.naturalWidth > 0 || img.width > 0)) continue;
    const uv = uvs[i], cl = clip;
    if (!uv || !cl || uv.length < count * 2 || cl.length < count * 2) continue;
    let merged = false;
    for (const a of active) {
      if (a.img !== img || a.uv !== uv) continue;
      a.w += w; merged = true; break;
    }
    if (!merged) active.push({ img, uv, cl, w, iw: img.naturalWidth || img.width, ih: img.naturalHeight || img.height });
  }
  if (!active.length) return;

  const bufs = getBuffers(ctx, width, height);
  const layer = bufs.layer.getContext('2d');
  const result = bufs.result.getContext('2d');
  const useResult = active.length > 1;
  const sum = useResult ? result : layer;

  // Precompute rest (uv) and deformed (clip) positions in pixels.
  for (const a of active) {
    const px = new Float32Array(count * 2), py = new Float32Array(count * 2);
    for (let k = 0; k < count; k++) {
      px[k * 2] = a.uv[k * 2] * a.iw;
      px[k * 2 + 1] = a.uv[k * 2 + 1] * a.ih;
      py[k * 2] = ((a.cl[k * 2] + 1) * 0.5) * width;
      py[k * 2 + 1] = ((1 - a.cl[k * 2 + 1]) * 0.5) * height;
    }
    a.sx = px; a.sy = py;
    a.idle = isIdle(a.uv, a.cl, count, width, height);
  }

  layer.setTransform(1, 0, 0, 1, 0, 0);
  layer.globalCompositeOperation = 'source-over';
  layer.globalAlpha = 1;
  layer.imageSmoothingEnabled = true;
  if ('imageSmoothingQuality' in layer) layer.imageSmoothingQuality = 'low';

  if (useResult) {
    result.setTransform(1, 0, 0, 1, 0, 0);
    result.globalCompositeOperation = 'source-over';
    result.clearRect(0, 0, width, height);
    result.globalCompositeOperation = 'lighter';
  } else {
    layer.clearRect(0, 0, width, height);
  }

  const step = pickStep(columns, rows, width, height);
  const s = [0, 0, 0, 0, 0, 0], d = [0, 0, 0, 0, 0, 0];

  for (const a of active) {
    layer.clearRect(0, 0, width, height);
    if (a.idle) {
      layer.drawImage(a.img, 0, 0, a.iw, a.ih, 0, 0, width, height);
    } else {
      for (let j = 0; j < rows; j += step) {
        const j2 = Math.min(rows, j + step);
        for (let i = 0; i < columns; i += step) {
          const i2 = Math.min(columns, i + step);
          const i00 = j * vx + i, i10 = j * vx + i2, i01 = j2 * vx + i, i11 = j2 * vx + i2;
          // two triangles: (00,10,11) and (00,11,01)
          s[0] = a.sx[i00 * 2]; s[1] = a.sx[i00 * 2 + 1];
          s[2] = a.sx[i10 * 2]; s[3] = a.sx[i10 * 2 + 1];
          s[4] = a.sx[i11 * 2]; s[5] = a.sx[i11 * 2 + 1];
          d[0] = a.sy[i00 * 2]; d[1] = a.sy[i00 * 2 + 1];
          d[2] = a.sy[i10 * 2]; d[3] = a.sy[i10 * 2 + 1];
          d[4] = a.sy[i11 * 2]; d[5] = a.sy[i11 * 2 + 1];
          drawTriangle(layer, a.img, a.iw, a.ih, s, d);
          s[2] = a.sx[i11 * 2]; s[3] = a.sx[i11 * 2 + 1];
          s[4] = a.sx[i01 * 2]; s[5] = a.sx[i01 * 2 + 1];
          d[2] = a.sy[i11 * 2]; d[3] = a.sy[i11 * 2 + 1];
          d[4] = a.sy[i01 * 2]; d[5] = a.sy[i01 * 2 + 1];
          drawTriangle(layer, a.img, a.iw, a.ih, s, d);
        }
      }
    }
    sum.globalAlpha = Math.min(1, a.w);
    if (useResult) sum.drawImage(bufs.layer, 0, 0);
    else break;
  }

  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalCompositeOperation = 'copy';
  ctx.globalAlpha = 1;
  ctx.drawImage(useResult ? bufs.result : bufs.layer, 0, 0);
  ctx.restore();
}

export default drawWarpCanvas;
