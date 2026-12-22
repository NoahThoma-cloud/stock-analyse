/** Auswahl und Farben der Chart-Indikatoren, ohne Abhängigkeit zur Chart-Bibliothek. */
export const INDICATORS = [
  ["ema9", "EMA 9", "#01aac6"],
  ["ema20", "EMA 20", "#dd7b36"],
  ["ema50", "EMA 50", "#286cab"],
  ["ema200", "EMA 200", "#e26c8c"],
  ["vwap", "VWAP", "#6c8e03"],
  ["bb", "Bollinger 20/2", "#6c6f73"],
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
