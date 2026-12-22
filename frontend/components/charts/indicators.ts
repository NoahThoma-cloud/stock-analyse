/** Auswahl und Farben der Chart-Indikatoren, ohne Abhängigkeit zur Chart-Bibliothek. */
export const INDICATORS = [
  ["ema9", "EMA 9", "#338ced"],
  ["ema20", "EMA 20", "#d28e05"],
  ["ema50", "EMA 50", "#e24d8b"],
  ["ema200", "EMA 200", "#9887ef"],
  ["vwap", "VWAP", "#00a888"],
  ["bb", "Bollinger 20/2", "#66758a"],
  ["volume", "Volumen", null],
  ["levels", "Unterstützung / Widerstand", null],
  ["trend", "Trendlinien (automatisch)", null],
  ["fib", "Fibonacci (automatisch)", null],
  ["signals", "Signale", null],
  ["rsi", "RSI 14", null],
  ["macd", "MACD 12/26/9", null],
  ["atr", "ATR 14", null],
] as const;
export type Indicator = (typeof INDICATORS)[number][0];
export const DEFAULT_INDICATORS: Indicator[] = ["ema20", "ema50", "ema200", "volume", "levels", "rsi", "macd"];

export type Tool = "line" | "fib" | "level";
export interface Drawing {
  id: string;
  tool: Tool;
  points: { t: number; p: number }[];
}
