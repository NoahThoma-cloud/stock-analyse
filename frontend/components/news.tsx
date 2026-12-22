"use client";

import { ArrowUpRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import type { NewsItem, ReportDate } from "@/lib/api-types";
import { when } from "@/lib/format";
import { calendar, inDays, outletText, type Story, symbolOf } from "@/lib/news";
import { cn } from "@/lib/utils";
import { chartHref, DemoBadge, TimeAgo } from "./market";

export const newsKey = (item: NewsItem) => `${item.url ?? item.title}${item.published_at}`;

export function Headline({ item, className }: { item: NewsItem; className?: string }) {
  if (!item.url) return <span className={cn("font-medium", className)}>{item.title}</span>;
  // Der Pfeil bleibt beim letzten Wort und rutscht nie allein in eine neue Zeile.
  const cut = item.title.lastIndexOf(" ") + 1;
  return (
    <a href={item.url} target="_blank" rel="noreferrer noopener" className={cn("font-medium hover:text-accent", className)}>
      {item.title.slice(0, cut)}
      <span className="whitespace-nowrap">
        {item.title.slice(cut)}
        <ArrowUpRight className="ml-1 inline size-[0.8em] align-baseline text-muted-foreground" aria-label="öffnet die Quelle in einem neuen Tab" />
      </span>
    </a>
  );
}

/** Quelle und Alter, amtliche Meldungen sind benannt. */
export const Origin = ({ item, className }: { item: NewsItem; className?: string }) => (
  <p className={cn("flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground", className)}>
    <span>
      {item.official && "Pflichtmeldung bei der "}
      {outletText(item)}, <TimeAgo value={item.published_at} />
    </span>
    <DemoBadge show={item.is_demo} />
  </p>
);

/** Eine Meldung. Links steht, welchen Wert sie betrifft und worum es geht, rechts die Nachricht samt Einordnung. */
export function NewsStory({ story, names, large }: { story: Story; names?: Record<string, string>; large?: boolean }) {
  const { lead, more } = story;
  const symbol = symbolOf(lead);
  return (
    <li className={cn("grid gap-x-8 gap-y-1.5 border-t py-5", names && "sm:grid-cols-[9.5rem_minmax(0,1fr)]", large && "lg:py-7")}>
      {names && (
        <p className="flex flex-wrap gap-x-2 text-sm sm:block sm:pt-0.5">
          {symbol && (
            <Link href={chartHref(symbol)} className="font-medium hover:text-accent sm:block">
              {names[symbol] ?? symbol}
            </Link>
          )}
          <span className="text-muted-foreground">{lead.topic_label}</span>
        </p>
      )}
      <div>
        <Headline item={lead} className={large ? "text-lg leading-snug tracking-tight lg:text-xl" : "text-base"} />
        {(lead.note || lead.summary) && (large || !names) && (
          <p className="mt-1.5 max-w-prose text-sm text-muted-foreground">
            {!names && lead.topic !== "general" && lead.topic_label && <span className="text-foreground">{lead.topic_label}. </span>}
            {lead.note} {lead.official && lead.summary}
          </p>
        )}
        <Origin item={lead} className="mt-1.5" />
        {more.length > 0 && (
          <details className="mt-2 text-sm">
            <summary className="w-fit py-1 font-medium hover:text-accent">{more.length === 1 ? "Ein weiterer Bericht dazu" : `${more.length} weitere Berichte dazu`}</summary>
            <ul className="mt-1 space-y-3 border-l pl-4">
              {more.map((item) => (
                <li key={newsKey(item)}>
                  <Headline item={item} className="font-normal" />
                  <Origin item={item} className="text-xs" />
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </li>
  );
}

const Mark = ({ kind, className }: { kind: "sure" | "maybe" | "none" | "past"; className?: string }) => (
  <span
    aria-hidden
    className={cn(
      "block size-3 rounded-full",
      { sure: "bg-foreground", maybe: "border-2 border-foreground", none: "scale-50 bg-idle", past: "scale-50 bg-border" }[kind],
      className,
    )}
  />
);

/** Quartalszahlen der eigenen Aktien: jeder Punkt ist ein Handelstag, jede Spalte eine Woche. */
export function Reports({ reports, undated, today }: { reports: ReportDate[]; undated: string[]; today: string }) {
  if (!reports.length) return <p className="max-w-sm text-muted-foreground">In den nächsten Wochen ist für deine Aktien kein Termin bekannt.</p>;
  const weeks = calendar(reports, today);
  const estimated = reports.some((r) => r.estimated);
  const confirmed = reports.some((r) => !r.estimated);
  return (
    <>
      <div className="flex max-w-sm justify-between" aria-hidden>
        {weeks.map((week, i) => (
          <div key={week.days[0]!.date} className="flex flex-col items-center gap-2.5">
            <span className={cn("flex h-5 w-3 text-xs whitespace-nowrap text-muted-foreground", i === weeks.length - 1 && "justify-end")}>{week.month}</span>
            {week.days.map((day) => (
              <span key={day.date} title={[when(day.date, "day"), ...day.reports.map((r) => r.name)].join(", ")}>
                <Mark kind={day.reports.length ? (day.reports.some((r) => !r.estimated) ? "sure" : "maybe") : day.past ? "past" : "none"} />
              </span>
            ))}
          </div>
        ))}
      </div>
      <ul className="mt-6">
        {reports.map((r) => (
          <li key={r.symbol} className="flex items-baseline justify-between gap-4 border-t py-3">
            <Link href={chartHref(r.symbol)} className="min-w-0 truncate font-medium hover:text-accent">
              {r.name}
            </Link>
            <span className="num text-right" title={r.basis ?? undefined}>
              {when(r.next_report, "day")} <span className="block text-xs text-muted-foreground">{r.estimated ? "geschätzt" : "bestätigt"}, {inDays(r.days)}</span>
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-3 space-y-1.5 border-t pt-4 text-xs text-muted-foreground">
        {undated.length > 0 && <p className="mb-3">Kein Termin bekannt: {undated.join(", ")}.</p>}
        {confirmed && <Legend kind="sure">Termin bestätigt</Legend>}
        {estimated && <Legend kind="maybe">Geschätzt: Termin des Vorjahres plus 52 Wochen. Firmen weichen davon oft um einige Tage ab.</Legend>}
      </div>
    </>
  );
}

const Legend = ({ kind, children }: { kind: "sure" | "maybe"; children: ReactNode }) => (
  <p className="flex gap-2.5">
    <Mark kind={kind} className="mt-0.5 shrink-0" />
    <span>{children}</span>
  </p>
);
