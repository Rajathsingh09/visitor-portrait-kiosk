// Home-made pencil-sketch filter (independent of the backend styles). Draft 2: lines only.
// Smooth the photo, find edges (Sobel), keep only the strong main edges as graphite lines on
// plain paper — no tone or fill. Cheap enough for a Raspberry Pi 4 at ~240 px wide, 15 fps.

let gray = null, soft = null, mags = null;
const hist = new Uint32Array(512);
// Self-adjusting to the room's light: only edges stronger than ~80% of the frame become lines.
const KEEP = 0.80;      // raise (e.g. 0.85) for fewer, bigger edges; lower for more detail
const DARKNESS = 290;   // line darkness

export function pencilize(image) {
  const { data, width: w, height: h } = image;
  const n = w * h;
  if (!gray || gray.length !== n) { gray = new Float32Array(n); soft = new Float32Array(n); }
  for (let i = 0, p = 0; i < n; i++, p += 4) gray[i] = data[p] * 0.299 + data[p + 1] * 0.587 + data[p + 2] * 0.114;
  // 5x5-ish blur (two 3x3 box passes) removes skin texture and noise so only main edges remain
  for (let pass = 0; pass < 2; pass++) {
    const src = pass ? soft : gray, dst = pass ? gray : soft;
    for (let y = 0; y < h; y++) {
      const y0 = y > 0 ? y - 1 : 0, y1 = y < h - 1 ? y + 1 : h - 1;
      for (let x = 0; x < w; x++) {
        const x0 = x > 0 ? x - 1 : 0, x1 = x < w - 1 ? x + 1 : w - 1;
        dst[y * w + x] = (src[y0 * w + x0] + src[y0 * w + x] + src[y0 * w + x1] + src[y * w + x0] + src[y * w + x]
          + src[y * w + x1] + src[y1 * w + x0] + src[y1 * w + x] + src[y1 * w + x1]) / 9;
      }
    }
  }
  const g = gray;
  if (!mags || mags.length !== n) mags = new Float32Array(n);
  hist.fill(0);
  for (let y = 0; y < h; y++) {
    const ym = y > 0 ? y - 1 : 0, yp = y < h - 1 ? y + 1 : h - 1;
    for (let x = 0; x < w; x++) {
      const xm = x > 0 ? x - 1 : 0, xp = x < w - 1 ? x + 1 : w - 1;
      const a = g[ym * w + xm], b = g[ym * w + x], c = g[ym * w + xp];
      const d = g[y * w + xm], f = g[y * w + xp];
      const k = g[yp * w + xm], l = g[yp * w + x], m = g[yp * w + xp];
      const gx = c + 2 * f + m - a - 2 * d - k;
      const gy = k + 2 * l + m - a - 2 * b - c;
      const mag = Math.sqrt(gx * gx + gy * gy);
      mags[y * w + x] = mag;
      hist[mag > 511 ? 511 : mag | 0]++;
    }
  }
  const pick = (q) => { let acc = 0; const target = n * q; for (let i = 0; i < 512; i++) { acc += hist[i]; if (acc >= target) return i; } return 511; };
  const floor = Math.max(18, pick(KEEP)), top = pick(0.98);
  const gain = DARKNESS / Math.max(40, top - floor);
  for (let i = 0, p = 0; i < n; i++, p += 4) {
    let edge = (mags[i] - floor) * gain;
    edge = edge < 0 ? 0 : edge > 225 ? 225 : edge;
    const v = 250 - edge;
    data[p] = v * 0.985; data[p + 1] = v * 0.97; data[p + 2] = v * 0.94; // graphite on warm paper
    data[p + 3] = 255;
  }
  return image;
}

// Draw a source (video or image) into ctx with CSS "object-fit: cover" maths, optionally mirrored.
export function drawCover(ctx, source, sw, sh, width, height, mirror = false) {
  const scale = Math.max(width / sw, height / sh);
  const dw = sw * scale, dh = sh * scale;
  ctx.save();
  if (mirror) { ctx.translate(width, 0); ctx.scale(-1, 1); }
  ctx.drawImage(source, (width - dw) / 2, (height - dh) / 2, dw, dh);
  ctx.restore();
}

// One-off pencil version of a still photo (used while the real sketch is being made).
export function pencilFromImage(src, width = 420) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const height = Math.round(width * img.naturalHeight / img.naturalWidth);
      const canvas = document.createElement("canvas");
      canvas.width = width; canvas.height = height;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(img, 0, 0, width, height);
      ctx.putImageData(pencilize(ctx.getImageData(0, 0, width, height)), 0, 0);
      resolve(canvas.toDataURL("image/jpeg", 0.85));
    };
    img.onerror = () => resolve(null);
    img.src = src;
  });
}
