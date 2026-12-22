import type { ReactNode } from "react";
import { percent } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Tip } from "../ui/overlays";

export interface Part {
  key: string;
  label: string;
  pct: number;
  color: string;
  detail?: ReactNode;
}

/** Aufteilung als gestapelter Balken mit Legende. Werte stehen ausgeschrieben daneben. */
export function ShareBar({ parts, label }: { parts: Part[]; label: string }) {
  const shown = parts.filter((p) => p.pct > 0.05);
  return (
    <div>
      <div className="flex h-5 gap-0.5" role="img" aria-label={`${label}: ${shown.map((p) => `${p.label} ${percent(p.pct, { digits: 1 })}`).join(", ")}`}>
        {shown.map((p) => (
          <Tip key={p.key} content={<><b className="font-medium">{p.label}</b> {percent(p.pct, { digits: 1 })}{p.detail && <>, {p.detail}</>}</>}>
            <div className="min-w-1 first:rounded-l last:rounded-r hover:brightness-125" style={{ width: `${p.pct}%`, background: p.color }} />
          </Tip>
        ))}
      </div>
      <ul className="mt-3 grid gap-x-6 gap-y-1.5 text-sm">
        {shown.map((p) => (
          <li key={p.key} className="flex items-center gap-2">
            <span className="size-2.5 shrink-0 rounded-xs" style={{ background: p.color }} aria-hidden />
            <span className="min-w-0 flex-1 truncate">{p.label}</span>
            {p.detail && <span className="num text-xs text-muted-foreground">{p.detail}</span>}
            <span className="num w-16 text-right">{percent(p.pct, { digits: 1 })}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Eine Messgröße über mehrere Kategorien: eine Farbe, Länge trägt den Wert. */
export function BarList({ items, color = "var(--color-ice)" }: { items: { key: string; label: string; pct: number; detail?: ReactNode }[]; color?: string }) {
  const max = Math.max(...items.map((i) => i.pct), 1);
  return (
    <ul className="grid gap-2.5 text-sm">
      {items.map((item) => (
        <li key={item.key}>
          <div className="mb-1 flex items-baseline gap-2">
            <span className="min-w-0 flex-1 truncate">{item.label}</span>
            {item.detail && <span className="num text-xs text-muted-foreground">{item.detail}</span>}
            <span className="num w-16 text-right">{percent(item.pct, { digits: 1 })}</span>
          </div>
          <div className="h-1.5 rounded-r bg-raised">
            <div className="h-full rounded-r" style={{ width: `${(Math.max(0, item.pct) / max) * 100}%`, background: color }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Auslastung eines Limits. */
export function LimitBar({ label, value, limit, format = (v) => percent(v), hint }: { label: string; value: number | null | undefined; limit: number; format?: (v: number) => string; hint?: string }) {
  const share = value == null || limit <= 0 ? 0 : Math.min(1, Math.max(0, value / limit));
  const over = value != null && value > limit + 1e-6;
  const near = !over && share >= 0.8;
  return (
    <div title={hint}>
      <div className="mb-1.5 flex items-baseline justify-between gap-3 text-sm">
        <span className="text-muted-foreground">{label}</span>
        <span className="num">
          <b className={cn("font-medium", over ? "text-destructive" : near ? "text-warning" : "text-foreground")}>{value == null ? "–" : format(value)}</b>
          <span className="text-muted-foreground"> von {format(limit)}</span>
        </span>
      </div>
      <div className="h-1.5 rounded-full bg-raised" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={limit} aria-valuenow={value ?? 0}>
        <div className={cn("h-full rounded-full", over ? "bg-destructive" : near ? "bg-warning" : "bg-primary")} style={{ width: `${share * 100}%` }} />
      </div>
    </div>
  );
}

/** Skala von negativ über neutral nach positiv (0–100 oder −100…100). */
export function ToneScale({ value, min = 0, max = 100, label }: { value: number; min?: number; max?: number; label: string }) {
  const pos = ((Math.min(max, Math.max(min, value)) - min) / (max - min)) * 100;
  return (
    <div className="relative h-1.5 rounded-full" style={{ background: "linear-gradient(90deg, var(--color-down), var(--color-line) 50%, var(--color-up))" }} role="meter" aria-label={label} aria-valuemin={min} aria-valuemax={max} aria-valuenow={value}>
      <span className="absolute top-1/2 h-3.5 w-1 -translate-x-1/2 -translate-y-1/2 rounded-full bg-foreground ring-2 ring-card" style={{ left: `${pos}%` }} aria-hidden />
    </div>
  );
}

const mix = (value: number) => {
  // Divergierend: Blau (gegenläufig) – neutral – Orange (gleichläufig).
  const amount = Math.min(1, Math.abs(value));
  return `color-mix(in oklab, ${value >= 0 ? "#dd7b36" : "#286cab"} ${Math.round(amount * 85)}%, #1f2022)`;
};

export function CorrelationMatrix({ symbols, matrix }: { symbols: string[]; matrix: (number | null)[][] }) {
  return (
    <div className="scroll-thin overflow-x-auto">
      <table className="border-separate border-spacing-0.5 text-xs">
        <caption className="sr-only">Korrelation der Tagesrenditen</caption>
        <thead>
          <tr>
            <td />
            {symbols.map((s) => (
              <th key={s} scope="col" className="max-w-16 truncate px-1 pb-1 font-medium text-muted-foreground">
                {s}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {symbols.map((row, i) => (
            <tr key={row}>
              <th scope="row" className="pr-2 text-left font-medium text-muted-foreground">
                {row}
              </th>
              {symbols.map((column, j) => {
                const value = matrix[i]?.[j] ?? null;
                return (
                  <td key={column} title={`${row} / ${column}`} className="num h-9 min-w-14 rounded-xs text-center" style={{ background: i === j || value === null ? "var(--color-raised)" : mix(value) }}>
                    {value === null ? "–" : i === j ? "1" : value.toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
