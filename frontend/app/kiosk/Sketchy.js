// Hand-drawn ("sketch style") border for option buttons. Colour comes from CSS `color`.
// shape: "rect" | "upper" (top-left triangle) | "lower" (bottom-right triangle)
const SHAPES = {
  rect: [[3, 3], [97, 3], [97, 97], [3, 97]],
  upper: [[4, 4], [93, 4], [4, 93]],
  lower: [[96, 7], [96, 96], [7, 96]],
};

function rng(seed) { let s = seed * 9301 + 49297; return () => ((s = (s * 9301 + 49297) % 233280) / 233280); }

function strokes(points, seed, wobble) {
  const r = rng(seed); const j = () => (r() - 0.5) * wobble;
  let d = "";
  points.forEach((a, i) => {
    const b = points[(i + 1) % points.length];
    const dx = b[0] - a[0], dy = b[1] - a[1], len = Math.hypot(dx, dy) || 1;
    const over = 1.6 + r() * 1.6; // lines run past the corners, like a pencil
    const ax = a[0] - dx / len * over + j(), ay = a[1] - dy / len * over + j();
    const bx = b[0] + dx / len * over + j(), by = b[1] + dy / len * over + j();
    const mx = (ax + bx) / 2 + j() * 1.4, my = (ay + by) / 2 + j() * 1.4;
    d += `M${ax.toFixed(2)} ${ay.toFixed(2)}Q${mx.toFixed(2)} ${my.toFixed(2)} ${bx.toFixed(2)} ${by.toFixed(2)}`;
  });
  return d;
}

export default function Sketchy({ shape = "rect", seed = 1, fill = false }) {
  const pts = SHAPES[shape];
  return <svg className="sketchy" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
    {fill && <polygon points={pts.map((p) => p.join(",")).join(" ")} className="fill" />}
    <path d={strokes(pts, seed, 1.6)} />
    <path d={strokes(pts, seed + 11, 2.2)} className="second" />
  </svg>;
}
