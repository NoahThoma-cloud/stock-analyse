import { describe, expect, it } from "vitest";
import type { NewsItem, ReportDate } from "@/lib/api-types";
import { when } from "@/lib/format";
import { calendar, inDays, isImportant, newsHeadline, outletText, stories } from "@/lib/news";

const NOW = Date.parse("2026-12-22T12:00:00Z");
const item = (over: Partial<NewsItem> = {}): NewsItem => ({
  title: "Meldung", url: null, source: "Cash", published_at: "2026-12-22T08:00:00Z", symbols: ["NVS"], is_demo: false, official: false, outlets: 1, topic: "trial", topic_label: "Studie oder Zulassung", importance: 76, ...over,
});
const report = (next_report: string, over: Partial<ReportDate> = {}): ReportDate => ({ symbol: "AAPL", name: "Apple", next_report, last_report: null, estimated: true, basis: null, source: "SEC", held: true, days: 37, ...over });
const names = { NVS: "Novartis", AAPL: "Apple", SAP: "SAP" };

describe("Nachrichten", () => {
  it("fasst Berichte über dasselbe Ereignis zusammen, allgemeine Meldungen nicht", () => {
    const list = stories([item(), item({ published_at: "2026-12-21T08:00:00Z" }), item({ published_at: "2026-12-15T08:00:00Z" }), item({ symbols: ["AAPL"] }), item({ topic: "general" }), item({ topic: "general" })]);
    expect(list.map((s) => s.more.length)).toEqual([1, 0, 0, 0, 0]);
  });
  it("hält nur frische Meldungen für wichtig", () => {
    expect(isImportant(item(), NOW)).toBe(true);
    expect(isImportant(item({ importance: 69 }), NOW)).toBe(false);
    expect(isImportant(item({ published_at: "2026-12-10T08:00:00Z" }), NOW)).toBe(false);
  });
  it("sagt in der Überschrift, wen es betrifft", () => {
    const of = (...symbols: string[]) => newsHeadline(stories(symbols.map((s, i) => item({ symbols: [s], topic: `t${i}` }))), names);
    expect(newsHeadline([], names)).toBe("Diese Woche nichts Wichtiges zu deinen Werten");
    expect(of("NVS")).toBe("Eine wichtige Meldung zu Novartis");
    expect(of("NVS", "NVS", "SAP")).toBe("3 wichtige Meldungen zu Novartis und SAP");
    expect(of("NVS", "AAPL", "SAP")).toBe("3 wichtige Meldungen zu deinen Werten");
  });
  it("nennt die Zahl der Medien", () => {
    expect(outletText(item())).toBe("Cash");
    expect(outletText(item({ outlets: 2 }))).toBe("Cash und ein weiteres Medium");
    expect(outletText(item({ outlets: 4 }))).toBe("Cash und 3 weitere Medien");
  });
});

describe("Kalender für Quartalszahlen", () => {
  it("zeigt Handelswochen und setzt Termine auf den richtigen Tag", () => {
    const weeks = calendar([report("2027-01-28"), report("2026-12-24", { symbol: "SAP" })], "2026-12-22");
    expect(weeks).toHaveLength(11);
    expect(weeks[0]!.days.map((d) => d.date)).toEqual(["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25"]);
    expect(weeks[0]!.days.map((d) => d.past)).toEqual([true, false, false, false, false]);
    expect(weeks[0]!.days[3]!.reports).toHaveLength(1);
    expect(weeks[5]!.days[3]!.reports[0]!.name).toBe("Apple");
    expect(weeks.map((w) => w.month).filter(Boolean)).toEqual(["Dez", "Jan", "Feb", "Mär"]);
  });
  it("beginnt am Wochenende mit der nächsten Woche", () => expect(calendar([], "2026-12-26")[0]!.days[0]!.date).toBe("2026-12-28"));
  it("schreibt Tage unabhängig von der Zeitzone", () => {
    expect(when("2027-01-28", "day")).toBe("Do., 28. Januar");
    expect([0, 1, 5].map(inDays)).toEqual(["heute", "morgen", "in 5 Tagen"]);
  });
});
