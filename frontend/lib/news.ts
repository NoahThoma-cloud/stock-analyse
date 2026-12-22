/** Ordnet Meldungen für die Anzeige. Bewertung und Themen kommen aus dem Backend (newsdesk.py). */
import type { NewsItem, ReportDate } from "./api-types";

/** Ab dieser Bedeutung schickt Atlas für gehaltene Werte auch einen Hinweis. */
export const IMPORTANT = 70;
const DAY = 86_400_000;

export const symbolOf = (item: NewsItem): string | undefined => item.symbols?.[0];

/** Themen ohne gemeinsames Ereignis. */
const LOOSE = new Set(["general", "context"]);

export interface Story {
  lead: NewsItem;
  /** Weitere Berichte über dasselbe Ereignis. */
  more: NewsItem[];
}

/** Fasst Berichte zum selben Thema desselben Werts zusammen, wenn sie höchstens 60 Stunden auseinanderliegen. */
export function stories(items: NewsItem[]): Story[] {
  const out: Story[] = [];
  for (const item of items) {
    const same =
      item.topic && !LOOSE.has(item.topic)
        ? out.find((s) => s.lead.topic === item.topic && symbolOf(s.lead) === symbolOf(item) && Math.abs(Date.parse(s.lead.published_at) - Date.parse(item.published_at)) <= 2.5 * DAY)
        : undefined;
    if (same) same.more.push(item);
    else out.push({ lead: item, more: [] });
  }
  return out;
}

export const isImportant = (item: NewsItem, now = Date.now()) => item.importance >= IMPORTANT && now - Date.parse(item.published_at) < 7 * DAY;

/** Überschrift der Nachrichtenseite. */
export function newsHeadline(important: Story[], names: Record<string, string>): string {
  const symbols = [...new Set(important.map((s) => symbolOf(s.lead)).filter((s): s is string => !!s))];
  const named = symbols.slice(0, 2).map((s) => names[s] ?? s);
  if (!important.length) return "Diese Woche nichts Wichtiges zu deinen Werten";
  const count = important.length === 1 ? "Eine wichtige Meldung" : `${important.length} wichtige Meldungen`;
  if (!named.length) return count;
  return symbols.length > 2 ? `${count} zu deinen Werten` : `${count} zu ${named.join(" und ")}`;
}

/** „Cash“ oder „Cash und 2 weitere Medien“. */
export const outletText = (item: NewsItem) => (item.outlets > 1 ? `${item.source} und ${item.outlets === 2 ? "ein weiteres Medium" : `${item.outlets - 1} weitere Medien`}` : item.source);

export interface CalendarWeek {
  /** Monatsname, wenn in dieser Woche ein Monat beginnt oder der Kalender anfängt. */
  month: string | null;
  days: { date: string; past: boolean; reports: ReportDate[] }[];
}

/** Handelswochen (Montag bis Freitag) ab heute, mit den Berichtsterminen je Tag. */
export function calendar(reports: ReportDate[], today: string, weeks = 11): CalendarWeek[] {
  const start = Date.parse(today);
  const weekday = (new Date(start).getUTCDay() + 6) % 7;
  // Am Wochenende beginnt der Kalender mit der nächsten Woche.
  const monday = start + (weekday > 4 ? 7 - weekday : -weekday) * DAY;
  const name = new Intl.DateTimeFormat("de-DE", { month: "short", timeZone: "UTC" });
  let shown = "";
  return Array.from({ length: weeks }, (_, w) => {
    const days = Array.from({ length: 5 }, (_, d) => {
      const date = new Date(monday + (w * 7 + d) * DAY).toISOString().slice(0, 10);
      return { date, past: date < today, reports: reports.filter((r) => r.next_report === date) };
    });
    const month = name.format(new Date(days.at(-1)!.date));
    const fresh = month !== shown;
    shown = month;
    return { month: fresh ? month : null, days };
  });
}

/** „heute“, „morgen“, „in 5 Tagen“. */
export const inDays = (days: number) => (days <= 0 ? "heute" : days === 1 ? "morgen" : `in ${days} Tagen`);
