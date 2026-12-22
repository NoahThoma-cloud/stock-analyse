import type { AnalysisInput } from "./api-types";

export type ReportKind = AnalysisInput["kind"];
export type Stance = "bullish" | "neutral" | "bearish";
export interface Scenario {
  thesis: string;
  trigger: string;
  target_price: number | null;
  probability_pct: number | null;
}
interface Base {
  headline: string;
  executive_summary: string;
  missing_data: string[];
  confidence: number | null;
  confidence_reason: string;
  web_sources: { title: string; url: string }[];
  system_notes?: string[];
}
export interface AssetReport extends Base {
  stance: Stance;
  market_status: string;
  technical_analysis: string;
  fundamental_analysis: string;
  news_summary: string;
  macro_context: string;
  bull_case: Scenario;
  base_case: Scenario;
  bear_case: Scenario;
  setup: {
    direction: "long" | "short" | "none";
    timeframe: string;
    rationale: string;
    entry_low: number | null;
    entry_high: number | null;
    stop_loss: number | null;
    take_profit: number | null;
    risk_reward?: number | null;
  };
  invalidation: string;
  key_risks: string[];
}
export interface PortfolioReport extends Base {
  allocation: string;
  risk_assessment: string;
  currency_risk: string;
  strengths: string[];
  weaknesses: string[];
  ideas: { title: string; detail: string; priority: "hoch" | "mittel" | "niedrig" }[];
  scenarios: string;
}
export interface MarketReport extends Base {
  sections: { title: string; stance: Stance; text: string }[];
  bull_case: string;
  base_case: string;
  bear_case: string;
  watch_next: string[];
}
export interface CompareReport extends Base {
  assets: { symbol: string; stance: Stance; strengths: string[]; weaknesses: string[]; fit: string; score: number }[];
  conclusion: string;
  key_risks: string[];
}
export const KIND_LABEL: Record<ReportKind, string> = { asset: "Einzelanalyse", portfolio: "Portfolioanalyse", market: "Marktüberblick", compare: "Vergleich" };
