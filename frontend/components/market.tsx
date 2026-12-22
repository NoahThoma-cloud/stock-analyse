"use client";

import { ArrowDown, ArrowUp, FlaskConical, Star } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useEffect, useRef, useState } from "react";
import type { Instrument, Quality, Quote } from "@/lib/api-types";
import { useCurrency } from "@/lib/currency";
import { ago, ASSET_LABEL, money, percent, price, when } from "@/lib/format";
import { useQuote } from "@/lib/live";
import { useWatchToggle } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { Button } from "./ui/button";
import { Badge, type Tone } from "./ui/misc";
import { Tip } from "./ui/overlays";

const QUALITY: Record<Quality, [string, Tone, string]> = {
  realtime: ["Echtzeit", "up", "Der Anbieter liefert diesen Kurs in Echtzeit."],
  delayed: ["Verzögert", "warning", "Der Kurs kann um einige Minuten verzögert sein."],
  eod: ["Tageskurs", "neutral", "Schluss- oder Referenzkurs, kein laufender Handelskurs."],
  demo: ["Demo", "info", "Künstlich erzeugte Werte zum Ausprobieren. Kein realer Marktpreis."],
};

interface DataInfo {
  quality: Quality | string;
  source?: string;
  as_of?: string | null;
  stale?: boolean;
}

/** Herkunft und Aktualität eines Werts – steht überall, wo Marktdaten erscheinen. */
export function QualityBadge({ data, short }: { data: DataInfo; short?: boolean }) {
  const [label, tone, help] = QUALITY[data.quality as Quality] ?? ["Unbekannt", "neutral", ""];
  return (
    <Tip
      content={
        <>
          <p>{data.stale ? "Der Anbieter antwortet gerade nicht. Angezeigt wird der letzte bekannte Stand." : help}</p>
          {data.source && <p className="mt-1 text-muted-foreground">Quelle: {data.source}</p>}
          {data.as_of && <p className="text-muted-foreground">Stand: {when(data.as_of)}</p>}
        </>
      }
    >
      <Badge tone={data.stale ? "warning" : tone} tabIndex={0}>
        {data.quality === "realtime" && !data.stale && <span className="size-1.5 rounded-full bg-up" aria-hidden />}
        {data.stale ? "Veraltet" : label}
        {!short && data.as_of && data.quality !== "realtime" && data.quality !== "demo" && <span className="font-normal opacity-80">{when(data.as_of, data.quality === "eod" ? "date" : "time")}</span>}
      </Badge>
    </Tip>
  );
}

export const DemoBadge = ({ show = true }: { show?: boolean }) => (show ? <QualityBadge data={{ quality: "demo" }} /> : null);

export function DemoNotice({ children }: { children?: ReactNode }) {
  return (
    <p className="flex items-start gap-2 text-xs text-info">
      <FlaskConical className="mt-0.5 size-3.5 shrink-0" aria-hidden />
      <span>{children ?? "Beruht auf Demo-Daten und sagt nichts über reale Märkte aus."}</span>
    </p>
  );
}

export const tone = (value: number | null | undefined) => (!value ? "text-muted-foreground" : value > 0 ? "text-up" : "text-down");

/** Veränderung mit Pfeil, Vorzeichen und Farbe. */
export function Delta({ value, amount, currency, className }: { value?: number | null; amount?: number | null; currency?: string; className?: string }) {
  const depot = useCurrency();
  const exact = value ?? amount;
  // Was gerundet als 0,00 erscheint, bekommt weder Farbe noch Pfeil.
  const basis = exact == null ? exact : Math.round(exact * 100) / 100;
  const Arrow = (basis ?? 0) > 0 ? ArrowUp : ArrowDown;
  return (
    <span className={cn("num inline-flex items-center gap-1", tone(basis), className)}>
      {!!basis && <Arrow className="size-[0.85em] shrink-0" aria-hidden />}
      {amount != null && <span>{money(amount, currency ?? depot, { signed: true })}</span>}
      {value != null && <span>{amount != null ? `(${percent(value, { signed: true })})` : percent(value, { signed: true })}</span>}
      {basis == null && "–"}
    </span>
  );
}

/** Blinkt kurz, wenn sich der Wert ändert. */
export function Ticking({ value, children, className }: { value: number | null | undefined; children: ReactNode; className?: string }) {
  const previous = useRef(value);
  const [flash, setFlash] = useState<{ up: boolean; id: number } | null>(null);
  useEffect(() => {
    const before = previous.current;
    previous.current = value;
    if (before != null && value != null && before !== value) setFlash((f) => ({ up: value > before, id: (f?.id ?? 0) + 1 }));
  }, [value]);
  return (
    <span key={flash?.id} className={cn("num -mx-1 rounded px-1", flash && (flash.up ? "animate-tick-up" : "animate-tick-down"), className)}>
      {children}
    </span>
  );
}

export function LivePrice({ instrument, quote, className }: { instrument: Instrument; quote: Quote | null | undefined; className?: string }) {
  const live = useQuote(instrument.symbol, quote);
  return (
    <Ticking value={live?.price} className={className}>
      {price(live?.price, live?.currency ?? instrument.currency, instrument.asset_class)}
    </Ticking>
  );
}

export function LiveDelta({ symbol, quote, className }: { symbol: string; quote: Quote | null | undefined; className?: string }) {
  return <Delta value={useQuote(symbol, quote)?.change_pct} className={className} />;
}

export function LiveQuality({ symbol, quote, short }: { symbol: string; quote: Quote | null | undefined; short?: boolean }) {
  const live = useQuote(symbol, quote);
  return live ? <QualityBadge data={live} short={short} /> : null;
}

export const chartHref = (symbol: string, timeframe?: string) => `/chart?symbol=${encodeURIComponent(symbol)}${timeframe ? `&tf=${timeframe}` : ""}`;

export function SymbolLink({ symbol, name, assetClass, timeframe }: { symbol: string; name: string; assetClass?: string; timeframe?: string }) {
  return (
    <Link href={chartHref(symbol, timeframe)} className="group flex min-w-0 flex-col">
      <span className="truncate font-medium group-hover:text-accent">{name}</span>
      <span className="truncate text-xs text-muted-foreground">
        {symbol}
        {assetClass && `, ${ASSET_LABEL[assetClass]}`}
      </span>
    </Link>
  );
}

export function WatchButton({ symbol, watched, label }: { symbol: string; watched: boolean; label?: boolean }) {
  const toggle = useWatchToggle();
  const text = watched ? "Von der Watchlist entfernen" : "Zur Watchlist hinzufügen";
  return (
    <Button variant={label ? "secondary" : "ghost"} size={label ? "sm" : "icon"} aria-label={text} title={text} aria-pressed={watched} disabled={toggle.isPending} onClick={() => toggle.mutate({ symbol, watched })}>
      <Star className={cn(watched && "fill-warning text-warning")} />
      {label && (watched ? "Beobachtet" : "Beobachten")}
    </Button>
  );
}

/** Kleine Verlaufslinie; die Zahl daneben trägt die Aussage. */
export function Sparkline({ values, width = 96, height = 28 }: { values: number[]; width?: number; height?: number }) {
  if (values.length < 2) return <span className="text-muted-foreground">–</span>;
  const min = Math.min(...values);
  const span = Math.max(...values) - min || 1;
  const points = values.map((v, i) => `${((i / (values.length - 1)) * (width - 2) + 1).toFixed(1)},${(height - 3 - ((v - min) / span) * (height - 6)).toFixed(1)}`);
  const rising = values[values.length - 1]! >= values[0]!;
  return (
    <svg width={width} height={height} aria-hidden className="block">
      <polyline points={points.join(" ")} fill="none" stroke={rising ? "var(--color-up)" : "var(--color-down)"} strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

export function TimeAgo({ value }: { value: string | number }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);
  return (
    <time dateTime={new Date(typeof value === "number" ? value * 1000 : value).toISOString()} title={when(value)}>
      {ago(value, now)}
    </time>
  );
}
