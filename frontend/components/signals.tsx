"use client";

import { ArrowDownRight, ArrowUpRight, ChevronDown, Minus } from "lucide-react";
import { useState } from "react";
import type { Instrument, SignalOut } from "@/lib/api-types";
import { number, percent, price, TF_LABEL, when } from "@/lib/format";
import { useMarkets } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { DemoBadge, QualityBadge, SymbolLink, TimeAgo } from "./market";
import { OrderTicket, type TicketDraft } from "./order-ticket";
import { Button } from "./ui/button";
import { Badge } from "./ui/misc";

const DIRECTION = {
  long: ["Long", ArrowUpRight, "up"],
  short: ["Short", ArrowDownRight, "down"],
  neutral: ["Neutral", Minus, "neutral"],
} as const;

export function DirectionBadge({ direction }: { direction: string }) {
  const [label, Icon, tone] = DIRECTION[direction as keyof typeof DIRECTION] ?? DIRECTION.neutral;
  return (
    <Badge tone={tone}>
      <Icon aria-hidden /> {label}
    </Badge>
  );
}

export function QualityMeter({ value }: { value: number }) {
  return (
    <span className="inline-flex items-center gap-2" title={`Signalqualität ${value} von 100`}>
      <span className="flex gap-0.5" aria-hidden>
        {[20, 40, 60, 80, 100].map((step) => (
          <span key={step} className={cn("h-3 w-1 rounded-xs", value >= step - 10 ? "bg-foreground" : "bg-line")} />
        ))}
      </span>
      <span className="num w-6 text-right font-medium">{value}</span>
      <span className="sr-only">von 100</span>
    </span>
  );
}

const Level = ({ label, value }: { label: string; value: string }) => (
  <div>
    <dt className="text-xs text-muted-foreground">{label}</dt>
    <dd className="num font-medium">{value}</dd>
  </div>
);

export function SignalDetails({ signal, onTrade }: { signal: SignalOut; onTrade?: () => void }) {
  const p = (v: number | null) => price(v, signal.currency, signal.asset_class);
  const hasSetup = signal.entry_low !== null && signal.stop_loss !== null;
  const record = signal.track_record;
  return (
    <div className="grid gap-5 text-sm md:grid-cols-2">
      <div className="flex flex-col gap-3">
        <p>{signal.reason}</p>
        {hasSetup ? (
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4 md:grid-cols-2 xl:grid-cols-4">
            <Level label="Einstiegszone" value={signal.entry_low === signal.entry_high ? p(signal.entry_low) : `${price(signal.entry_low, undefined, signal.asset_class)} – ${p(signal.entry_high)}`} />
            <Level label="Stop-Loss" value={p(signal.stop_loss)} />
            <Level label="Take-Profit" value={p(signal.take_profit)} />
            <Level label="Chance/Risiko" value={signal.risk_reward ? `${number(signal.risk_reward, 1)} : 1` : "–"} />
          </dl>
        ) : (
          <p className="text-muted-foreground">Kein Handels-Setup, nur ein Hinweis.</p>
        )}
        <p className="text-muted-foreground">
          {signal.risk_level && <b className="font-medium text-foreground">Risiko {signal.risk_level}. </b>}
          {signal.risk_note}
        </p>
        {hasSetup && signal.direction === "short" && <p className="text-xs text-muted-foreground">Leerverkäufe sind im Paper-Konto nicht vorgesehen. Das Signal kann ein Anlass sein, bestehende Positionen zu prüfen.</p>}
        {hasSetup && signal.direction === "long" && onTrade && (
          <Button size="sm" className="self-start" onClick={onTrade}>
            Paper-Order vorbereiten
          </Button>
        )}
      </div>
      <div>
        <h4 className="mb-2 text-xs font-medium text-muted-foreground">So setzt sich die Qualität {signal.quality} zusammen</h4>
        <ul className="flex flex-col gap-1.5">
          {signal.quality_parts.map((part) => (
            <li key={part.label} className="grid grid-cols-[1fr_auto] gap-x-3">
              <span>
                {part.label} <span className="text-xs text-muted-foreground">{part.note}</span>
              </span>
              <span className="num text-right">
                {number(part.points, 0)}/{number(part.maximum, 0)}
              </span>
            </li>
          ))}
        </ul>
        {record && (
          <p className="mt-3 border-t pt-3 text-xs text-muted-foreground">
            {record.trades > 0
              ? `Gleiche Regel in der geladenen Historie: ${record.trades} Fälle, Trefferquote ${percent((record.hit_rate ?? 0) * 100, { digits: 0 })}, im Mittel ${number(record.average_r, 2)} R. Vergangene Ergebnisse sagen nichts Sicheres über die Zukunft aus.`
              : "Für diese Regel gibt es in der geladenen Historie keine auswertbaren Fälle."}
          </p>
        )}
        <p className="mt-2 text-xs text-muted-foreground">
          Kerze: {when(signal.bar_time)} · Quelle: {signal.source}
        </p>
      </div>
    </div>
  );
}

export function draftFromSignal(signal: SignalOut, instrument: Instrument | undefined): TicketDraft {
  return { instrument, side: "buy", stop: signal.stop_loss, target: signal.take_profit };
}

/** Signalliste mit aufklappbaren Details. */
export function SignalList({ signals, compact }: { signals: SignalOut[]; compact?: boolean }) {
  const [openId, setOpenId] = useState<string | null>(null);
  const [ticket, setTicket] = useState<TicketDraft | null>(null);
  const markets = useMarkets();
  const find = (symbol: string) => markets.data?.find((m) => m.instrument.symbol === symbol)?.instrument;
  return (
    <>
      <ul className="divide-y">
        {signals.map((signal) => {
          const id = signal.id ?? `${signal.symbol}-${signal.kind}-${signal.timeframe}-${signal.bar_time}`;
          const open = openId === id;
          return (
            <li key={id}>
              <div className={cn("grid items-center gap-x-4 gap-y-1.5 px-4 py-3", compact ? "grid-cols-[minmax(0,1fr)_auto]" : "grid-cols-[minmax(0,1fr)_auto] md:grid-cols-[minmax(9rem,1.1fr)_minmax(0,2fr)_6.5rem_6rem_5.5rem_2rem]")}>
                <SymbolLink symbol={signal.symbol} name={signal.name} timeframe={signal.timeframe} />
                {compact ? (
                  <span className="flex items-center justify-end gap-2">
                    <DemoBadge show={signal.is_demo} />
                    <DirectionBadge direction={signal.direction} />
                    <Badge>{TF_LABEL[signal.timeframe]}</Badge>
                  </span>
                ) : null}
                <span className={cn("min-w-0", !compact && "max-md:order-3 max-md:col-span-2")}>
                  <span className="flex flex-wrap items-center gap-2">
                    <span className={compact ? "text-sm" : "font-medium"}>{signal.label}</span>
                    {!compact && (
                      <>
                        <DirectionBadge direction={signal.direction} />
                        <Badge>{TF_LABEL[signal.timeframe]}</Badge>
                        <QualityBadge data={{ quality: signal.data_quality, source: signal.source }} short />
                      </>
                    )}
                  </span>
                  {!compact && <span className="mt-0.5 block truncate text-xs text-muted-foreground">{signal.reason}</span>}
                </span>
                {!compact && (
                  <>
                    <span className="num text-right max-md:hidden">{price(signal.price, signal.currency, signal.asset_class)}</span>
                    <span className="text-right max-md:hidden">
                      <QualityMeter value={signal.quality} />
                    </span>
                    <span className="text-right text-xs text-muted-foreground max-md:hidden">
                      <TimeAgo value={signal.bar_time} />
                    </span>
                    <Button variant="ghost" size="icon" aria-expanded={open} aria-label={`Details zu ${signal.name}`} onClick={() => setOpenId(open ? null : id)} className="max-md:row-start-1 max-md:col-start-2">
                      <ChevronDown className={cn("transition-transform", open && "rotate-180")} />
                    </Button>
                  </>
                )}
                {compact && (
                  <span className="flex items-center justify-end">
                    <QualityMeter value={signal.quality} />
                  </span>
                )}
              </div>
              {open && (
                <div className="border-t bg-background/50 px-4 py-4">
                  <SignalDetails signal={signal} onTrade={() => setTicket(draftFromSignal(signal, find(signal.symbol)))} />
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <OrderTicket open={!!ticket} onOpenChange={(o) => !o && setTicket(null)} draft={ticket ?? {}} />
    </>
  );
}
