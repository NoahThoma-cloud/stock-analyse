/** Geometrie der Punktbilder: Zahl aus Punkten und Punktspur entlang eines Kurses. Reine Rechnung, ohne DOM. */

export type Point = [x: number, y: number];

/** Zufall mit festem Startwert, damit Punkte bei jeder Aktualisierung an ihrem Platz bleiben. */
export function random(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const gauss = (rand: () => number) => Math.sqrt(-2 * Math.log(1 - rand())) * Math.cos(2 * Math.PI * rand());

export interface Mask {
  width: number;
  height: number;
  /** Gehört das Pixel zur Schrift? */
  ink: (x: number, y: number) => boolean;
}

/** Verteilt genau n Punkte gleichmäßig auf die Fläche der Maske. */
export function fillMask(mask: Mask, n: number, rand: () => number, jitter = 0.11): { points: Point[]; spacing: number } {
  const grid = (s: number) => {
    const out: Point[] = [];
    for (let row = 0, y = s / 2; y < mask.height; row++, y += s * 0.866) {
      for (let x = row % 2 ? s : s / 2; x < mask.width; x += s) if (mask.ink(Math.floor(x), Math.floor(y))) out.push([x, y]);
    }
    return out;
  };
  if (n <= 0) return { points: [], spacing: 0 };
  let fine = 1;
  let coarse = Math.max(mask.width, mask.height);
  for (let i = 0; i < 32; i++) {
    const s = (fine + coarse) / 2;
    if (grid(s).length >= n) fine = s;
    else coarse = s;
  }
  const points = grid(fine);
  // Das Raster trifft n selten genau: Überzählige verteilt entfernen, nicht am Ende abschneiden.
  while (points.length > n) points.splice(Math.floor(rand() * points.length), 1);
  return { points: points.map(([x, y]) => [x + gauss(rand) * jitter * fine, y + gauss(rand) * jitter * fine]), spacing: fine };
}

export interface TrailBox {
  x0: number;
  x1: number;
  top: number;
  bottom: number;
  /** Höhenbereich, in dem die Spur beginnen muss, damit sie sich aus der Ziffer löst. */
  start?: [top: number, bottom: number];
}
export interface Trail {
  xs: number[];
  ys: number[];
  nx: number[];
  ny: number[];
  end: Point;
}

const STEPS = 400;

/** Bahn entlang der Schlusskurse. Die Höhe folgt linear dem Kurs, geglättet wird nur die Zeichnung. */
export function priceTrail(closes: number[], last: number, box: TrailBox): Trail {
  const raw = [...closes.slice(0, -1), last];
  const at = (values: number[], i: number) => values[Math.min(values.length - 1, Math.max(0, i))]!;
  const smooth = (values: number[], reach: number) =>
    values.map((_, i) => {
      let sum = 0;
      let weight = 0;
      for (let k = -reach; k <= reach; k++) {
        const w = 1 + Math.cos((Math.PI * k) / (reach + 1));
        sum += w * at(values, i + k);
        weight += w;
      }
      return sum / weight;
    });
  const rough = smooth(raw, 2);
  rough[rough.length - 1] = last;
  const curve = smooth(
    Array.from({ length: STEPS }, (_, i) => {
      const u = (i / (STEPS - 1)) * (rough.length - 1);
      const k = Math.floor(u);
      return at(rough, k) + (at(rough, k + 1) - at(rough, k)) * (u - k);
    }),
    14,
  );
  const first = curve[0]!;
  // Ruhige Kurse bleiben ruhig: Erst ab 1,5 % Spanne wird die ganze Höhe genutzt.
  const floor = (Math.abs(last) || 1) * 0.0075;
  const up = Math.max(Math.max(...curve, last) - first, floor);
  const down = Math.max(first - Math.min(...curve, last), floor);
  const ideal = box.top + (up / (up + down)) * (box.bottom - box.top);
  const y0 = box.start ? Math.min(box.start[1], Math.max(box.start[0], ideal)) : ideal;
  const scale = Math.min((y0 - box.top) / up, (box.bottom - y0) / down);
  const y = (price: number) => y0 - (price - first) * scale;
  const X = curve.map((_, i) => box.x0 + ((box.x1 - box.x0) * i) / (STEPS - 1));
  const Y = curve.map(y);

  // Nach Bogenlänge neu abtasten, sonst werden steile Stücke dünn.
  const length = [0];
  for (let i = 1; i < STEPS; i++) length.push(length[i - 1]! + Math.hypot(X[i]! - X[i - 1]!, Y[i]! - Y[i - 1]!));
  const total = length[STEPS - 1]!;
  const xs: number[] = [];
  const ys: number[] = [];
  for (let i = 0, k = 0; i < STEPS; i++) {
    const goal = (total * i) / (STEPS - 1);
    while (k < STEPS - 2 && length[k + 1]! < goal) k++;
    const f = (goal - length[k]!) / (length[k + 1]! - length[k]! || 1);
    xs.push(X[k]! + (X[k + 1]! - X[k]!) * f);
    ys.push(Y[k]! + (Y[k + 1]! - Y[k]!) * f);
  }
  const wx = smooth(xs, 12);
  const wy = smooth(ys, 12);
  const nx: number[] = [];
  const ny: number[] = [];
  for (let i = 0; i < STEPS; i++) {
    const dx = at(wx, i + 1) - at(wx, i - 1);
    const dy = at(wy, i + 1) - at(wy, i - 1);
    const l = Math.hypot(dx, dy) || 1;
    nx.push(-dy / l);
    ny.push(dx / l);
  }
  return { xs, ys, nx, ny, end: [box.x1, y(last)] };
}

/** Punkt auf der Spur: t von 0 (Zahl) bis 1 (heute), off quer dazu in Vielfachen der Breite. */
export function onTrail(trail: Trail, t: number, off: number, wide: number, narrow: number): Point {
  const i = Math.min(STEPS - 1, Math.max(0, Math.round(t * (STEPS - 1))));
  const w = off * (wide + (narrow - wide) * t ** 0.8);
  return [trail.xs[i]! + trail.nx[i]! * w, trail.ys[i]! + trail.ny[i]! * w];
}

/** Oberkante der Beschriftung am Stern: so nah wie möglich, ohne die Spur zu berühren und ohne aus dem Bild zu laufen. */
export function labelTop(trail: Trail, space: { from: number; to: number; height: number; gap: number; bottom: number }): number {
  const near = [trail.end[1], ...trail.ys.filter((_, i) => trail.xs[i]! >= space.from && trail.xs[i]! <= space.to)];
  const below = Math.max(...near) + space.gap;
  const above = Math.min(...near) - space.gap - space.height;
  const fits = below + space.height <= space.bottom;
  if (above < 0) return fits ? below : Math.max(0, above);
  return fits && below - trail.end[1] <= trail.end[1] - above - space.height ? below : above;
}

export interface TrailDot {
  t: number;
  off: number;
  /** Farbton und Größe, 0 bis 1. */
  tint: number;
}
export function trailDots(n: number, rand: () => number): TrailDot[] {
  return Array.from({ length: n }, () => ({ t: rand(), off: gauss(rand) * 0.42 * (rand() < 0.05 ? 2.4 : 1), tint: rand() }));
}

export interface HeroLayout {
  height: number;
  fontSize: number;
  /** Linke Kante und Grundlinie der Zahl. */
  x: number;
  base: number;
  /** Zahl und Spur übereinander (Handy) statt nebeneinander. */
  stacked: boolean;
  trail: TrailBox | null;
  wide: number;
}

/** Aufteilung des Bilds. ratio = Breite der Zahl bei Schriftgröße 1. */
export function heroLayout(width: number, ratio: number, hasTrail: boolean): HeroLayout {
  const stacked = width < 860;
  const x = Math.max(20, (width - 1160) / 2 + 20);
  if (stacked) {
    const fontSize = Math.min(width * 0.313, (width - 40) / ratio);
    const band = hasTrail ? Math.min(210, width * 0.31) : 0;
    const base = band + 8 + fontSize * 0.72;
    return { height: Math.ceil(base + fontSize * 0.04 + 6), fontSize, x, base, stacked, wide: fontSize * 0.14, trail: hasTrail ? { x0: width * 0.12, x1: width - 40, top: 18, bottom: band - 26 } : null };
  }
  const fontSize = Math.min(width * 0.21, ((hasTrail ? 0.545 : 0.86) * (width - 40)) / ratio);
  const height = Math.round(width * 0.347);
  const base = height * 0.892;
  const right = x + ratio * fontSize;
  return {
    height, fontSize, x, base, stacked, wide: fontSize * 0.245,
    trail: hasTrail ? { x0: right - fontSize * 0.15, x1: width - 130, top: height * 0.1, bottom: height * 0.9, start: [base - fontSize * 0.62, base - fontSize * 0.06] } : null,
  };
}
