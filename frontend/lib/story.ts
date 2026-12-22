/** Aussagen der Übersicht: aus Zahlen werden Sätze, Punkte und Vorschläge. Nur feste Regeln, keine Prognosen. */
import type { PortfolioView, PositionView, RiskSettingsBody, SignalOut } from "./api-types";
import { money, number, price } from "./format";

/** Kurs ohne überflüssige Nullen: 41.450 € statt 41.450,00 €. */
export const level = (value: number | null | undefined, currency?: string, assetClass?: string) => price(value, currency, assetClass).replace(/,00(?=\D|$)/, "");

/** Auf Stellen gerundet nach unten, z. B. 42.451 auf zwei Stellen: 42.000. */
export function floorTo(value: number, digits: number): number {
  if (!(value > 0)) return 0;
  const step = 10 ** (Math.floor(Math.log10(value)) - digits + 1);
  return Number((Math.floor(value / step + 1e-9) * step).toPrecision(digits + 1));
}

/** Überschrift: zuerst die größte Position, dann das Depot. */
export function headline(p: PortfolioView): string {
  if (p.equity <= 0) return "Dein Depot ist noch leer.";
  if (!p.positions.length) return "Dein Kapital liegt bereit. Investiert ist noch nichts.";
  const top = biggest(p.positions)!;
  const move = top.day_change_pct;
  let first = "";
  if (top.price !== null && move !== null) {
    const now = level(top.price >= 1000 ? Math.round(top.price) : top.price, top.currency, top.asset_class);
    first = move >= 0.75 ? `${top.name} steigt auf ${now}.` : move <= -0.75 ? `${top.name} fällt auf ${now}.` : `${top.name} hält sich über ${level(floorTo(top.price, 2), top.currency, top.asset_class)}.`;
  }
  const day = p.day_pnl_pct;
  const second = day === null ? "" : Math.abs(day) < 0.02 ? "Dein Depot bleibt stabil." : day > 0 ? (day < 1 ? "Dein Depot legt leicht zu." : "Dein Depot legt deutlich zu.") : day > -1 ? "Dein Depot gibt leicht nach." : "Dein Depot gibt deutlich nach.";
  return [first, second].filter(Boolean).join(" ") || "Für dein Depot fehlen gerade aktuelle Kurse.";
}

export const biggest = (positions: PositionView[]): PositionView | undefined => positions.reduce<PositionView | undefined>((a, b) => (a && a.value >= b.value ? a : b), undefined);

/** Wert eines Punkts: 1, 2 oder 5 mal Zehnerpotenz, sodass höchstens `most` Punkte entstehen. */
export function dotValue(amount: number, most = 6250): number {
  if (!(amount > 0)) return 1;
  const need = amount / most;
  const power = 10 ** Math.floor(Math.log10(need));
  const step = [1, 2, 5, 10].find((s) => s * power >= need * (1 - 1e-9))!;
  return Number((step * power).toPrecision(1));
}

const COIN: Record<string, [string, string]> = { EUR: ["ein Euro", "Cent"], CHF: ["ein Franken", "Rappen"], USD: ["ein Dollar", "Cent"] };
/** „ein Euro“, „5 €“, „2 Rappen“. */
export function dotName(value: number, currency = "EUR"): string {
  const [one, small] = COIN[currency] ?? [`1 ${currency}`, "Hundertstel"];
  return value === 1 ? one : value < 1 ? `${number(value * 100, 2)} ${small}` : money(value, currency, { digits: 0 });
}

export interface HeroDots {
  text: string;
  value: number;
  cash: number;
  others: number;
  /** Punkte der größten Position, die in der Zahl bleiben, damit sie lesbar ist. */
  kept: number;
  trail: number;
}
/** Teilt das Depot in Punkte. Die größte Position löst sich aus der Zahl, höchstens aber 45 % aller Punkte. */
export function heroDots(p: PortfolioView): HeroDots {
  const equity = Math.max(0, p.equity);
  const value = dotValue(equity);
  const total = Math.round(equity / value);
  const top = biggest(p.positions);
  const lead = Math.min(total, Math.round((top?.value ?? 0) / value));
  const others = Math.min(total - lead, Math.round(p.positions.reduce((sum, x) => sum + (x === top ? 0 : x.value), 0) / value));
  const trail = Math.min(lead, Math.round(total * 0.45));
  return { text: number(Math.round(equity), 0), value, cash: total - lead - others, others, kept: lead - trail, trail };
}

const PHRASES: Record<string, Partial<Record<string, string>>> = {
  breakout: { long: "bricht nach oben aus", short: "bricht nach unten aus" },
  level_break: { long: "überwindet einen Widerstand", short: "verliert eine Unterstützung" },
  momentum: { long: "gewinnt an Schwung", short: "verliert an Schwung" },
  reversal: { long: "dreht nach oben", short: "dreht nach unten" },
  volume_spike: { long: "steigt bei hohem Volumen", short: "fällt bei hohem Volumen" },
  golden_cross: { long: "dreht langfristig nach oben", short: "dreht langfristig nach unten" },
  trend_change: { long: "wechselt in den Aufwärtstrend", short: "wechselt in den Abwärtstrend" },
  rsi_extreme: { neutral: "steht an einem Extremwert" },
};
export function signalPhrase(s: Pick<SignalOut, "name" | "kind" | "direction" | "label">): string {
  const phrase = PHRASES[s.kind]?.[s.direction];
  return phrase ? `${s.name} ${phrase}` : `${s.name}: ${s.label}`;
}

/** Bisherige Treffer in Worten. */
export function trackText(s: Pick<SignalOut, "track_record">): string {
  const r = s.track_record;
  return r && r.trades > 0 ? `bisher ${r.wins} von ${r.trades} richtig` : "noch ohne Vergleichsfälle";
}

/** Stärkste Signale, je Wert nur eines. */
export function topSignals(signals: SignalOut[], skip: string | undefined, count = 4): SignalOut[] {
  const seen = new Set(skip ? [skip] : []);
  return [...signals].sort((a, b) => Number(a.is_demo) - Number(b.is_demo) || b.quality - a.quality || b.bar_time - a.bar_time).filter((s) => !seen.has(s.symbol) && seen.add(s.symbol)).slice(0, count);
}

export interface StopOption {
  key: "low" | "cost";
  name: string;
  hint: string;
  stop: number;
}
export interface DayBar {
  time: number;
  low: number;
}
const day = (seconds: number) => Math.floor(seconds / 86400);

/** Vorschläge zum Nachziehen. Nur Werte über dem heutigen Stop und mit Luft zum Kurs. */
export function stopOptions(p: PositionView, bars: DayBar[], now: number): StopOption[] {
  if (p.price === null) return [];
  const highest = p.price * 0.997;
  const fits = (stop: number) => stop > (p.stop_loss ?? 0) * 1.0005 && stop < highest;
  const out: StopOption[] = [];
  const previous = bars.filter((b) => day(b.time) < day(now)).at(-1);
  if (previous) {
    const stop = floorTo(previous.low * 0.9985, 4);
    const yesterday = day(now) - day(previous.time) === 1;
    const date = new Intl.DateTimeFormat("de-DE", { day: "numeric", month: "long", timeZone: "UTC" }).format(previous.time * 1000);
    if (fits(stop)) out.push({ key: "low", name: p.stop_loss === null ? "Absichern" : "Nachziehen", hint: yesterday ? "Unter dem Tief von gestern" : `Unter dem Tief vom ${date}`, stop });
  }
  const cost = floorTo(p.avg_price, 5);
  if (fits(cost) && !out.some((o) => Math.abs(o.stop / cost - 1) < 0.002)) out.push({ key: "cost", name: "Auf den Einstand", hint: "Nahe an deinem Kaufkurs", stop: cost });
  return out;
}

/** Verlust in Depotwährung, wenn der Stop ausgelöst wird. Ohne Stop zählt der ganze Wert. */
export const riskAt = (p: PositionView, stop: number | null) => (stop === null || p.price === null ? p.value : Math.max(0, (p.price - stop) * p.quantity * p.fx));

export interface Limit {
  key: "crypto" | "risk" | "day";
  label: string;
  used: number;
  limit: number;
}
/** Grenzen in Depotwährung, die auf der Übersicht als Punktfelder stehen. */
export function limitsInMoney(p: PortfolioView, s: RiskSettingsBody): Limit[] {
  const of = (pct: number) => (Math.max(0, p.equity) * pct) / 100;
  const crypto = p.positions.filter((x) => x.asset_class === "crypto").reduce((sum, x) => sum + x.value, 0);
  return [
    { key: "crypto", label: "Krypto-Anteil", used: crypto, limit: of(s.max_crypto_pct) },
    { key: "risk", label: "Risiko bis zu den Stops", used: p.open_risk, limit: of(s.max_open_risk_pct) },
    { key: "day", label: "Tagesverlust", used: Math.max(0, -(p.day_pnl ?? 0)), limit: of(s.daily_loss_limit_pct) },
  ];
}

/** Aussage zur Grenze, die am weitesten ausgeschöpft ist. */
export function limitHeadline(limits: Limit[], currency = "EUR"): string {
  const amount = (v: number) => money(Math.floor(v), currency, { digits: 0 });
  const tightest = [...limits].filter((l) => l.limit > 0).sort((a, b) => b.used / b.limit - a.used / a.limit)[0];
  if (!tightest || tightest.used <= 0) return "Alle deine Grenzen sind frei";
  const rest = tightest.limit - tightest.used;
  if (rest < 0) return { crypto: `Dein Krypto-Anteil liegt ${amount(-rest)} über der Grenze`, risk: `Bis zu den Stops sind ${amount(-rest)} zu viel im Risiko`, day: `Dein Tagesverlust liegt ${amount(-rest)} über der Grenze` }[tightest.key];
  return { crypto: `Bei Krypto ist noch Platz für ${amount(rest)}`, risk: `Beim Risiko sind noch ${amount(rest)} frei`, day: `Bis zur Grenze beim Tagesverlust bleiben ${amount(rest)}` }[tightest.key];
}
