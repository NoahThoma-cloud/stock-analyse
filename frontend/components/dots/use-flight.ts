"use client";

import { type RefObject, useCallback, useEffect, useRef } from "react";

const COLORS = ["#ffffff", "#cfe4ee", "#ffb072", "#ffd9b8"];

/** Löst einen Betrag in Punkte auf und lässt sie zu einem Ziel fliegen. Rein dekorativ, entfällt bei reduzierter Bewegung. */
export function useFlight(box: RefObject<HTMLElement | null>, canvas: RefObject<HTMLCanvasElement | null>) {
  const frame = useRef(0);
  useEffect(() => () => cancelAnimationFrame(frame.current), []);
  return useCallback(
    (from: Element | null, to: Element | null) => {
      const area = box.current;
      const cv = canvas.current;
      const g = cv?.getContext("2d");
      if (!area || !cv || !g || !from || !to || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      const base = area.getBoundingClientRect();
      const at = (el: Element) => {
        const r = el.getBoundingClientRect();
        return { x: r.left - base.left, y: r.top - base.top, w: r.width, h: r.height };
      };
      const s = at(from);
      const t = at(to);
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      cv.width = base.width * ratio;
      cv.height = base.height * ratio;
      const tx = t.x + t.w / 2;
      const ty = t.y + t.h / 2;
      const bend = Math.min(base.width * 0.5, s.x + s.w + 170);
      const grains = Array.from({ length: 900 }, () => {
        const u = Math.random();
        return { x: s.x + u * s.w, y: s.y + Math.random() * s.h, delay: (1 - u) * 0.3 + Math.random() * 0.15, sway: (Math.random() + Math.random() - 1) * 26, r: 0.5 + Math.random() * 0.9, color: COLORS[(Math.random() * 4) | 0]! };
      });
      const begin = performance.now();
      cancelAnimationFrame(frame.current);
      const draw = (now: number) => {
        const q = (now - begin) / 1300;
        g.setTransform(ratio, 0, 0, ratio, 0, 0);
        g.clearRect(0, 0, base.width, base.height);
        if (q >= 1) return;
        for (const p of grains) {
          let v = (q - p.delay) / 0.55;
          if (v < 0 || v > 1) continue;
          v = v * v * (3 - 2 * v);
          const a = 1 - v;
          const w = p.sway * Math.sin(Math.PI * v);
          g.globalAlpha = Math.min(1, v * 8 + 0.2, a * 6);
          g.fillStyle = p.color;
          g.beginPath();
          g.arc(a ** 3 * p.x + 3 * a * a * v * bend + 3 * a * v * v * (bend - 10) + v ** 3 * tx + w * 0.5, a ** 3 * p.y + 3 * a * a * v * (s.y + s.h * 0.4) + 3 * a * v * v * (ty + 24) + v ** 3 * ty + w, p.r, 0, 7);
          g.fill();
        }
        g.globalAlpha = 1;
        frame.current = requestAnimationFrame(draw);
      };
      frame.current = requestAnimationFrame(draw);
    },
    [box, canvas],
  );
}
