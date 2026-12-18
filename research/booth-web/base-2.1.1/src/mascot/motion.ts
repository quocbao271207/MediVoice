// Mascot coordinates are the left edge and the baseline under the feet.
// The SVG shadow occupies the last 7% below that line.
export interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}
export type Point = { x: number; y: number };

export const clamp = (v: number, low: number, high: number) => Math.max(low, Math.min(high, v));
export const smooth = (u: number) => u * u * (3 - 2 * u);
export const baseline = (size: number) => size * 0.93;

export function limits(view: Box, size: number): Box {
  return {
    left: view.left + 4,
    right: view.right - size - 4,
    top: view.top + baseline(size) + 4,
    bottom: view.bottom - (size - baseline(size)) - 4,
  };
}

export function constrain(x: number, y: number, bounds: Box): Point {
  return { x: clamp(x, bounds.left, bounds.right), y: clamp(y, bounds.top, bounds.bottom) };
}

export function inside(x: number, y: number, bounds: Box): boolean {
  return x >= bounds.left && x <= bounds.right && y >= bounds.top && y <= bounds.bottom;
}

/** Interpolate the hop between visible points. A ledge at the top of the
 * viewport has no headroom for the old fixed 34px lift. */
export function hop(from: Point, to: Point, u: number, bounds: Box): Point {
  const x = from.x + (to.x - from.x) * smooth(u);
  const y = from.y + (to.y - from.y) * u;
  const lift = Math.min(68, 26 + Math.abs(to.y - from.y) * 0.28, Math.max(0, y - bounds.top));
  return constrain(x, y - lift * 4 * u * (1 - u), bounds);
}

/** Subtract occupied horizontal intervals instead of sampling the lane in
 * fixed increments. Small controls and narrow gaps still count. */
export function freeRanges(left: number, right: number, y: number, size: number, obstacles: Box[]): [number, number][] {
  if (right < left) return [];
  const top = y - baseline(size);
  const bottom = top + size;
  let ranges: [number, number][] = [[left, right]];
  for (const o of obstacles) {
    if (o.bottom + 2 <= top || o.top - 2 >= bottom || o.right + 2 <= left || o.left - 2 >= right + size) continue;
    const start = o.left - size - 2;
    const end = o.right + 2;
    const next: [number, number][] = [];
    for (const [a, b] of ranges) {
      if (b <= start || a >= end) next.push([a, b]);
      else {
        if (a <= start) next.push([a, start]);
        if (b >= end) next.push([end, b]);
      }
    }
    ranges = next;
    if (!ranges.length) break;
  }
  return ranges;
}

export function wantsDrag(dx: number, dy: number, pointerType: string): boolean {
  return Math.hypot(dx, dy) >= (pointerType === "touch" ? 12 : 6);
}
