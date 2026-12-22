import type { AssetClass } from "./api-types";

const LOCALE = "de-DE";
const cache = new Map<string, Intl.NumberFormat>();

function nf(options: Intl.NumberFormatOptions): Intl.NumberFormat {
  const key = JSON.stringify(options);
  let hit = cache.get(key);
  if (!hit) cache.set(key, (hit = new Intl.NumberFormat(LOCALE, options)));
  return hit;
}

type Maybe = number | null | undefined;
const missing = (v: Maybe): v is null | undefined => v == null || !Number.isFinite(v);
export const DASH = "–";

/** Nachkommastellen passend zur Größenordnung: Devisen 4, Kleinstkurse bis 6, sonst 2. */
export function priceDigits(value: number, assetClass?: AssetClass | string): number {
  const abs = Math.abs(value);
  if (assetClass === "forex") return abs >= 20 ? 2 : 4;
  if (abs >= 10) return 2;
  if (abs >= 0.1) return assetClass === "crypto" ? 4 : 2;
  return 6;
}

/** Auf die Genauigkeit gerundet, mit der Atlas den Kurs anzeigt. */
export const roundPrice = (value: number, assetClass?: AssetClass | string) => Number(value.toFixed(priceDigits(value, assetClass)));

export function price(value: Maybe, currency?: string, assetClass?: AssetClass | string): string {
  if (missing(value)) return DASH;
  const digits = priceDigits(value, assetClass);
  const base = { minimumFractionDigits: digits, maximumFractionDigits: digits };
  return currency && assetClass !== "forex"
    ? nf({ ...base, style: "currency", currency }).format(value)
    : nf(base).format(value);
}

export function money(value: Maybe, currency = "EUR", options: { signed?: boolean; digits?: number } = {}): string {
  if (missing(value)) return DASH;
  const digits = options.digits ?? 2;
  return nf({
    style: "currency",
    currency,
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
    signDisplay: options.signed ? "exceptZero" : "negative",
  }).format(value);
}

export function percent(value: Maybe, options: { signed?: boolean; digits?: number } = {}): string {
  if (missing(value)) return DASH;
  const digits = options.digits ?? 2;
  return `${nf({
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
    signDisplay: options.signed ? "exceptZero" : "negative",
  }).format(value)} %`;
}

export function number(value: Maybe, digits = 2, minimum = 0): string {
  return missing(value) ? DASH : nf({ minimumFractionDigits: minimum, maximumFractionDigits: digits }).format(value);
}

export function compact(value: Maybe): string {
  return missing(value) ? DASH : nf({ notation: "compact", maximumFractionDigits: 1 }).format(value);
}

/** Stückzahlen abrunden statt runden, damit nie mehr angezeigt wird als erlaubt. */
export function quantity(value: Maybe): string {
  return missing(value) ? DASH : nf({ maximumFractionDigits: 6, roundingMode: "trunc" } as Intl.NumberFormatOptions).format(value);
}

const dt = (options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(LOCALE, options);
const formats = {
  time: dt({ hour: "2-digit", minute: "2-digit" }),
  timeSec: dt({ hour: "2-digit", minute: "2-digit", second: "2-digit" }),
  date: dt({ day: "2-digit", month: "2-digit", year: "numeric" }),
  dateUtc: dt({ day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" }),
  day: dt({ weekday: "short", day: "numeric", month: "long", timeZone: "UTC" }),
  dateTime: dt({ day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }),
  full: dt({ day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }),
};

export function when(value: string | number | Date | null | undefined, format: keyof typeof formats = "full"): string {
  if (value == null) return DASH;
  const date = typeof value === "number" ? new Date(value * 1000) : new Date(value);
  return Number.isNaN(date.getTime()) ? DASH : formats[format].format(date);
}

export function ago(value: string | number, now = Date.now()): string {
  const seconds = Math.max(0, (now - new Date(typeof value === "number" ? value * 1000 : value).getTime()) / 1000);
  if (seconds < 60) return "gerade eben";
  if (seconds < 3600) return `vor ${Math.floor(seconds / 60)} Min.`;
  if (seconds < 86400) return `vor ${Math.floor(seconds / 3600)} Std.`;
  const days = Math.floor(seconds / 86400);
  return days === 1 ? "vor 1 Tag" : `vor ${days} Tagen`;
}

export interface ParsedNumber {
  value: number | null;
  /** Gesetzt, wenn die Eingabe auch anders gelesen werden könnte, z. B. „1.234“. */
  ambiguous: boolean;
}

/** Liest deutsche und englische Schreibweise. Ein einzelner Punkt gilt als Dezimaltrennzeichen. */
export function parseNumber(input: string): ParsedNumber {
  const text = input.replace(/[\s\u00a0\u202f'’]/g, "");
  if (!/^-?[\d.,]*\d$/.test(text) && !/^-?\d[\d.,]*[.,]$/.test(text)) return { value: null, ambiguous: false };
  const comma = text.lastIndexOf(",");
  const dot = text.lastIndexOf(".");
  const decimal = comma >= 0 && dot >= 0 ? (comma > dot ? "," : ".") : text.split(/[.,]/).length > 2 ? "" : text.charAt(Math.max(comma, dot));
  const cut = decimal ? text.lastIndexOf(decimal) : text.length;
  const whole = text.slice(0, cut).replace("-", "");
  // Tausendertrennzeichen nur in Dreiergruppen: „1.2,5“ ist ein Tippfehler, keine 12,5.
  if (/[.,]/.test(whole) && !/^\d{1,3}(\.\d{3})+$|^\d{1,3}(,\d{3})+$/.test(whole)) return { value: null, ambiguous: false };
  const clean = `${text.startsWith("-") ? "-" : ""}${whole.replace(/[.,]/g, "")}.${text.slice(cut + 1)}`;
  const value = Number(clean);
  return {
    value: Number.isFinite(value) ? value : null,
    ambiguous: /^-?[1-9]\d{0,2}[.,]\d{3}$/.test(text),
  };
}

/** Zahl für ein Eingabefeld: deutsches Komma, keine Tausenderpunkte, keine Exponenten. */
export function toInput(value: Maybe, digits = 6): string {
  return missing(value) ? "" : nf({ useGrouping: false, maximumFractionDigits: digits }).format(value);
}

export const ASSET_LABEL: Record<string, string> = {
  stock: "Aktien",
  etf: "ETFs",
  crypto: "Krypto",
  forex: "Devisen",
  cash: "Bargeld",
};
export const ASSET_COLOR: Record<string, string> = {
  stock: "var(--color-stock)",
  etf: "var(--color-etf)",
  crypto: "var(--color-crypto)",
  forex: "var(--color-forex)",
  cash: "var(--color-cash)",
};
export const TIMEFRAMES = ["1m", "5m", "15m", "1h", "4h", "1d", "1w"] as const;
export const TF_LABEL: Record<string, string> = { "1m": "1m", "5m": "5m", "15m": "15m", "1h": "1H", "4h": "4H", "1d": "1D", "1w": "1W" };
export const TF_LONG: Record<string, string> = {
  "1m": "1 Minute", "5m": "5 Minuten", "15m": "15 Minuten", "1h": "1 Stunde", "4h": "4 Stunden", "1d": "1 Tag", "1w": "1 Woche",
};
