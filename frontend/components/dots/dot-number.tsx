"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { fillMask, heroLayout, labelTop, onTrail, type Point, priceTrail, random, trailDots } from "@/lib/dots";
import type { HeroDots } from "@/lib/story";
import { cn } from "@/lib/utils";

const FONT = '600 400px "Instrument Sans Variable"';
const FLIGHT_MS = 1500;

interface Glyphs {
  key: string;
  /** Punkte bei Schriftgröße 1, Grundlinie bei 0. */
  points: Point[];
  spacing: number;
  ratio: number;
}

/** Zeichnet den Text unsichtbar und verteilt n Punkte auf seine Fläche. */
function rasterize(text: string, n: number): Glyphs | null {
  const canvas = document.createElement("canvas");
  const g = canvas.getContext("2d", { willReadFrequently: true });
  if (!g) return null;
  g.font = FONT;
  const m = g.measureText(text);
  const left = Math.ceil(m.actualBoundingBoxLeft);
  const width = Math.ceil(m.actualBoundingBoxRight) + left;
  const height = 420;
  canvas.width = width;
  canvas.height = height;
  g.font = FONT;
  g.fillText(text, left, 320);
  const pixels = g.getImageData(0, 0, width, height).data;
  const { points, spacing } = fillMask({ width, height, ink: (x, y) => pixels[(y * width + x) * 4 + 3]! > 127 }, n, random(7));
  return { key: `${text}|${n}`, points: points.map(([x, y]) => [x / 400, (y - 320) / 400]), spacing: spacing / 400, ratio: width / 400 };
}

function paint(g: CanvasRenderingContext2D, points: Point[], radius: number, color: string) {
  g.fillStyle = color;
  g.beginPath();
  for (const [x, y] of points) {
    g.moveTo(x + radius, y);
    g.arc(x, y, radius, 0, 7);
  }
  g.fill();
}

function star(g: CanvasRenderingContext2D, [x, y]: Point, r: number, scale: number) {
  const s = r * scale;
  const k = s * 0.115;
  g.fillStyle = "#fff";
  g.beginPath();
  g.moveTo(x, y - s);
  g.quadraticCurveTo(x + k, y - k, x + s, y);
  g.quadraticCurveTo(x + k, y + k, x, y + s);
  g.quadraticCurveTo(x - k, y + k, x - s, y);
  g.quadraticCurveTo(x - k, y - k, x, y - s);
  g.fill();
}

interface Props {
  dots: HeroDots;
  /** Schlusskurse der größten Position; ohne Kurse bleibt es bei der Zahl. */
  closes?: number[];
  /** Kurse laden noch: Platz für die Spur freihalten. */
  waiting?: boolean;
  last?: number | null;
  /** Beschriftung am Ende der Spur. */
  label?: string;
  description: string;
  className?: string;
}

/** Depotwert aus Punkten. Die größte Position löst sich und folgt ihrem Kurs bis heute. */
export function DotNumber({ dots, closes, waiting, last, label, description, className }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const flown = useRef(false);
  const [width, setWidth] = useState(0);
  const [glyphs, setGlyphs] = useState<Glyphs | null>(null);
  const ready = last != null && (closes?.length ?? 0) > 5;
  const hasTrail = dots.trail > 0 && (ready || !!waiting);
  const inText = dots.cash + dots.others + dots.kept + (hasTrail ? 0 : dots.trail);

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry!.contentRect.width)));
    observer.observe(host.current!);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    let live = true;
    void document.fonts.load(FONT, dots.text).then(() => live && setGlyphs(rasterize(dots.text, inText)));
    return () => void (live = false);
  }, [dots.text, inText]);

  const layout = glyphs && width ? heroLayout(width, glyphs.ratio, hasTrail) : null;
  const box = layout?.trail;
  const boxKey = box && JSON.stringify(box);
  const closesKey = closes?.join();
  const trail = useMemo(() => (box && ready ? priceTrail(closesKey!.split(",").map(Number), last, box) : null), [boxKey, closesKey, last, ready]); // eslint-disable-line react-hooks/exhaustive-deps
  const loose = useMemo(() => trailDots(dots.trail, random(11)), [dots.trail]);

  useEffect(() => {
    const el = canvas.current;
    const g = el?.getContext("2d");
    if (!el || !g || !layout || !glyphs) return;
    const ratio = Math.min(3, window.devicePixelRatio || 1);
    el.width = width * ratio;
    el.height = layout.height * ratio;
    const f = layout.fontSize;
    const radius = Math.max(0.36, glyphs.spacing * f * (width < 600 ? 0.31 : 0.27));
    // Wenige, große Punkte füllen die Zahl; auf der Spur blieben sie sonst zu schwer.
    const fine = Math.min(radius, 1.5);

    // Die Zahl steht still und wird deshalb nur einmal gezeichnet.
    const still = document.createElement("canvas");
    still.width = el.width;
    still.height = el.height;
    const s = still.getContext("2d")!;
    s.setTransform(ratio, 0, 0, ratio, 0, 0);
    const rand = random(3);
    const placed = glyphs.points.map(([x, y]) => [layout.x + x * f, layout.base + y * f] as Point);
    // Anlagen sitzen rechts in der Zahl, dort wo sich die Spur löst.
    const order = placed.map((p) => ({ p, k: p[0] + (rand() - 0.5) * f * 0.3 })).sort((a, b) => b.k - a.k);
    const lead = order.slice(0, inText - dots.cash - dots.others).map((o) => o.p);
    const others = order.slice(lead.length, lead.length + dots.others).map((o) => o.p);
    const cash = order.slice(lead.length + others.length).map((o) => o.p);
    paint(s, lead, radius, "#ffb072");
    paint(s, others, radius, "#ffd9b8");
    paint(s, cash.filter((_, i) => i % 10 < 7), radius, "#ffffff");
    paint(s, cash.filter((_, i) => i % 10 >= 7), radius, "rgb(207 228 238 / 0.9)");

    const groups = [
      { from: 0, to: 0.55, size: 1.05, color: "#ffb072" },
      { from: 0.55, to: 0.85, size: 1.35, color: "#ffd9b8" },
      { from: 0.85, to: 1.01, size: 0.75, color: "#ffb072" },
    ];
    const draw = (progress: number) => {
      g.setTransform(1, 0, 0, 1, 0, 0);
      g.clearRect(0, 0, el.width, el.height);
      g.drawImage(still, 0, 0);
      if (!trail) return;
      g.setTransform(ratio, 0, 0, ratio, 0, 0);
      const eased = 1 - (1 - progress) ** 3;
      for (const group of groups) {
        const points = loose.filter((d) => d.tint >= group.from && d.tint < group.to).map((d) => onTrail(trail, d.t * eased, d.off, layout.wide, 4));
        paint(g, points, fine * group.size, group.color);
      }
      star(g, trail.end, layout.stacked ? 9 : 13, Math.max(0, (progress - 0.7) / 0.3));
    };
    if (flown.current || !trail || matchMedia("(prefers-reduced-motion: reduce)").matches || document.hidden) {
      draw(1);
      return;
    }
    let frame = 0;
    const begin = performance.now();
    const step = (now: number) => {
      const progress = Math.min(1, Math.max(0, (now - begin) / FLIGHT_MS));
      draw(progress);
      if (progress < 1) frame = requestAnimationFrame(step);
      else flown.current = true;
    };
    draw(0);
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [glyphs, width, layout?.height, trail, loose, dots.cash, dots.others, inText]); // eslint-disable-line react-hooks/exhaustive-deps

  let top = 0;
  if (trail && layout && label) {
    const wide = label.length * (layout.stacked ? 7.6 : 8.6);
    const right = layout.stacked ? width - 20 : trail.end[0] + wide / 2;
    const bottom = layout.stacked ? layout.base - layout.fontSize * 0.74 : layout.height;
    top = labelTop(trail, { from: right - wide - 14, to: right, height: layout.stacked ? 22 : 26, gap: layout.stacked ? 11 : 17, bottom });
  }
  return (
    <div ref={host} role="img" aria-label={description} className={cn("pointer-events-none relative", className)} style={{ height: layout?.height ?? "min(34.7vw, 500px)" }}>
      <canvas ref={canvas} className="absolute inset-0 size-full" />
      {trail && layout && label && (
        <span
          aria-hidden
          className="num absolute max-w-60 truncate text-sm font-semibold [text-shadow:0_0_4px_#000,0_0_8px_#000,0_0_12px_#000] min-[860px]:text-base"
          style={{ top, ...(layout.stacked ? { right: 20 } : { left: trail.end[0], translate: "-50%" }) }}
        >
          {label}
        </span>
      )}
    </div>
  );
}
