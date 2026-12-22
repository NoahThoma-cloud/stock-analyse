"use client";

import { type ReactNode, useEffect, useId, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { PortfolioView, PositionView, SignalOut } from "@/lib/api-types";
import { useMoney } from "@/lib/currency";
import { percent, when } from "@/lib/format";
import { useAction, useChart, useSignals } from "@/lib/queries";
import { biggest, level, riskAt, signalPhrase, stopOptions } from "@/lib/story";
import { cn } from "@/lib/utils";
import { useFlight } from "./dots/use-flight";
import { DemoBadge } from "./market";
import { Button } from "./ui/button";
import { NumberField, Select } from "./ui/field";
import { ErrorNote } from "./ui/misc";

const STORAGE = "atlas:stop-decided";
type Pick = "keep" | "low" | "cost" | "own";

/** Merkt sich im Browser, für welche Position heute schon entschieden wurde. */
function useDecided() {
  const [map, setMap] = useState<Record<string, string>>({});
  useEffect(() => {
    try {
      setMap(JSON.parse(localStorage.getItem(STORAGE) ?? "{}") as Record<string, string>);
    } catch {
      localStorage.removeItem(STORAGE);
    }
  }, []);
  const save = (next: Record<string, string>) => {
    setMap(next);
    localStorage.setItem(STORAGE, JSON.stringify(next));
  };
  return [map, save] as const;
}

/** Entscheidung zum Stop-Loss: So lassen, nachziehen oder eigener Wert. Gespeichert wird erst nach Klick. */
export function StopSection({ portfolio }: { portfolio: PortfolioView }) {
  const [chosen, setChosen] = useState<string | null>(null);
  const position = portfolio.positions.find((p) => p.id === chosen) ?? portfolio.positions.find((p) => p.stop_loss === null) ?? biggest(portfolio.positions);
  const [decided, setDecided] = useDecided();
  const signals = useSignals({ symbol: position?.symbol, min_quality: 50, limit: 40 });
  if (!position) return null;
  // Maßgeblich ist das jüngste brauchbare Signal mit Richtung, egal ob es für oder gegen die Position spricht.
  const signal = signals.data?.filter((s) => s.symbol === position.symbol && s.direction !== "neutral").sort((a, b) => b.bar_time - a.bar_time || b.quality - a.quality)[0];
  const mark = `${new Date().toDateString()}|${signal?.id ?? ""}`;
  const done = decided[position.id] === mark;
  const settle = (value: string | null) => {
    const { [position.id]: _, ...rest } = decided;
    setDecided(value ? { ...rest, [position.id]: value } : rest);
  };
  return (
    <section className="page flex flex-wrap items-center gap-x-20 gap-y-10">
      <div className="min-w-0 flex-[1_1_20rem]">
        <Reason position={position} signal={signal} done={done} />
        {portfolio.positions.length > 1 && (
          <Select aria-label="Position" className="mt-6 w-auto max-w-full" value={position.id} onChange={(e) => setChosen(e.target.value)}>
            {portfolio.positions.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.stop_loss === null ? ", ohne Stop-Loss" : ""}
              </option>
            ))}
          </Select>
        )}
      </div>
      <div className="min-w-0 flex-[1.3_1_21rem]">
        {done ? <Settled position={position} onChange={() => settle(null)} /> : <Choice key={`${position.id}-${position.stop_loss}`} portfolio={portfolio} position={position} onSettled={() => settle(mark)} />}
      </div>
    </section>
  );
}

function Reason({ position: p, signal, done }: { position: PositionView; signal?: SignalOut; done: boolean }) {
  const money = useMoney();
  const gap = p.stop_loss !== null && p.price ? (1 - p.stop_loss / p.price) * 100 : null;
  const record = signal?.track_record;
  const title = done && p.stop_loss !== null ? `Dein Stop-Loss bei ${p.name} liegt bei ${level(p.stop_loss, p.currency, p.asset_class)}` : p.stop_loss === null ? `${p.name} hat keinen Stop-Loss` : signal ? signalPhrase(signal) : `Dein Stop-Loss bei ${p.name} liegt ${percent(gap, { digits: 1 })} unter dem Kurs`;
  return (
    <>
      <h2 className="title-2">{title}</h2>
      <div className="mt-5 max-w-md text-base text-muted-foreground">
        {signal ? (
          <>
            <p>
              {signal.reason} Das spricht eher für {signal.direction === "short" ? "fallende" : "steigende"} Kurse.
              {record && record.trades > 0 && ` Die Regel lag bisher in ${record.wins} von ${record.trades} Fällen richtig, eine sichere Prognose ist sie nicht.`}
            </p>
            <p className="mt-3 flex items-center gap-2 text-sm">
              Signal vom {when(signal.bar_time, "dateTime")} <DemoBadge show={signal.is_demo} />
            </p>
          </>
        ) : p.stop_loss === null ? (
          <p>Ohne Stop-Loss zählt der volle Wert von {money(p.value)} zum Risiko deines Depots.</p>
        ) : (
          <p>Gerade gibt es kein neues Signal zu {p.name}. Du kannst den Stop-Loss trotzdem nachziehen, um Gewinne zu sichern oder den Verlust zu verkleinern.</p>
        )}
      </div>
    </>
  );
}

function Total({ value, refer, children }: { value: number | null; refer?: React.Ref<HTMLParagraphElement>; children: ReactNode }) {
  const money = useMoney();
  return (
    <div className="mt-6 flex flex-wrap items-center justify-between gap-x-5 gap-y-3 px-1">
      <div>
        <p className="text-sm text-muted-foreground">Noch im Risiko</p>
        <p ref={refer} aria-live="polite" className="num inline-block text-[1.625rem] leading-tight font-semibold">
          {money(value)}
        </p>
      </div>
      {children}
    </div>
  );
}

function Settled({ position: p, onChange }: { position: PositionView; onChange: () => void }) {
  return (
    <div className="rounded-lg border border-line px-5 py-5 sm:px-6">
      <p className="text-muted-foreground">Für heute entschieden. Meldet der Scanner etwas Neues zu {p.name}, fragt Atlas wieder.</p>
      <Total value={p.open_risk}>
        <Button onClick={onChange}>Stop-Loss ändern</Button>
      </Total>
    </div>
  );
}

function Row({ value, picked, onPick, title, hint, price, children }: { value: Pick; picked: boolean; onPick: (value: Pick) => void; title: string; hint: string; price?: string; children?: ReactNode }) {
  const name = useId();
  return (
    <div className="group/row px-5">
      <label className="flex cursor-pointer items-center gap-4">
        <input type="radio" name="stop-loss" value={value} checked={picked} onChange={() => onPick(value)} aria-describedby={`${name}-hint`} />
        <span className="flex min-w-0 flex-1 items-center justify-between gap-3 border-b py-4 group-last/row:border-0">
          <span className="min-w-0">
            <span className="block text-base font-semibold">{title}</span>
            <span id={`${name}-hint`} className="block text-sm text-muted-foreground">
              {hint}
            </span>
          </span>
          {price && <span className="num text-base font-medium">{price}</span>}
        </span>
      </label>
      {children}
    </div>
  );
}

function Choice({ portfolio, position: p, onSettled }: { portfolio: PortfolioView; position: PositionView; onSettled: () => void }) {
  const daily = useChart(p.symbol, "1d");
  const [pick, setPick] = useState<Pick>("keep");
  const [own, setOwn] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const sum = useRef<HTMLParagraphElement>(null);
  const fly = useFlight(box, canvas);
  const options = useMemo(() => {
    const s = daily.data?.series;
    return s?.has_ohlc ? stopOptions(p, s.time.map((time, i) => ({ time, low: s.low[i]! })), Date.now() / 1000) : [];
  }, [daily.data, p]);
  const option = options.find((o) => o.key === pick);
  const active: Pick = pick === "low" || pick === "cost" ? (option ? pick : "keep") : pick;
  const stop = active === "keep" ? p.stop_loss : active === "own" ? own : option!.stop;
  const tooHigh = active === "own" && own !== null && p.price !== null && own >= p.price;
  const save = useAction(() => api(`/portfolios/${portfolio.id}/positions/${p.id}`, { method: "PATCH", body: { stop_loss: stop } }), {
    quiet: true,
    refresh: [["portfolio"]],
    success: `Stop-Loss für ${p.name} liegt jetzt bei ${level(stop, p.currency, p.asset_class)}`,
    onSuccess: onSettled,
  });
  const choose = (next: Pick) => {
    save.reset();
    setPick(next);
    fly(sum.current, box.current?.querySelector(`input[value="${next}"]`) ?? null);
  };
  const label = active === "keep" ? (p.stop_loss === null ? "Ohne Stop-Loss lassen" : "Stop-Loss behalten") : p.stop_loss === null ? "Stop-Loss setzen" : active === "own" && own !== null && own < p.stop_loss ? "Stop-Loss senken" : "Stop-Loss nachziehen";
  return (
    <div ref={box} className="relative">
      <h3 className="px-1 pb-3.5 text-lg font-semibold tracking-tight">Dein Stop-Loss</h3>
      <div role="radiogroup" aria-label={`Stop-Loss für ${p.name}`} className="rounded-lg border border-line">
        <Row value="keep" picked={active === "keep"} onPick={choose} title="So lassen" hint={p.stop_loss === null ? "Der volle Wert bleibt im Risiko" : "Dein Stop-Loss von heute"} price={p.stop_loss === null ? "ohne" : level(p.stop_loss, p.currency, p.asset_class)} />
        {options.map((o) => (
          <Row key={o.key} value={o.key} picked={active === o.key} onPick={choose} title={o.name} hint={o.hint} price={level(o.stop, p.currency, p.asset_class)} />
        ))}
        <Row value="own" picked={active === "own"} onPick={choose} title="Eigener Wert" hint={p.price === null ? "Du legst den Kurs selbst fest" : `Unter dem Kurs von ${level(p.price, p.currency, p.asset_class)}`}>
          {active === "own" && (
            <div className="pb-5 pl-10">
              <NumberField label={`Stop-Loss für ${p.name}`} unit={p.currency} value={own} onChange={setOwn} error={tooHigh ? "Der Stop-Loss muss unter dem Kurs liegen." : undefined} />
            </div>
          )}
        </Row>
      </div>
      {save.error && <ErrorNote error={save.error} className="mt-4" />}
      <Total refer={sum} value={active === "keep" ? p.open_risk : stop === null || tooHigh ? null : riskAt(p, stop)}>
        <Button variant="primary" size="lg" className={cn("relative z-10 max-sm:px-5")} loading={save.isPending} disabled={active !== "keep" && (stop === null || tooHigh)} onClick={() => (active === "keep" ? onSettled() : save.mutate(undefined))}>
          {label}
        </Button>
      </Total>
      {portfolio.kind === "manual" && <p className="mt-4 px-1 text-sm text-muted-foreground">Atlas merkt sich den Wert und warnt dich. An deinen Broker geht nichts, dort musst du den Stop selbst setzen.</p>}
      <canvas ref={canvas} aria-hidden className="pointer-events-none absolute inset-0 size-full" />
    </div>
  );
}
