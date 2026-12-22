"use client";

import { type QueryKey, keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, errorText, sym } from "./api";
import type {
  AlertOut, AnalysisInfo, AnalysisOut, AuthStatus, Chart, CompanyEvents, FrameTrend, Fundamentals, Instrument, MarketRow, MyNews, NewsItem, NotificationList,
  OrderOut, PortfolioAnalytics, PortfolioHistory, PortfolioInfo, PortfolioView, RiskSettingsBody, Sentiment, SignalOut, SystemStatus,
  WatchlistRow,
} from "./api-types";

const SEC = 1000;

export const useAuth = () => useQuery({ queryKey: ["auth"], queryFn: () => api<AuthStatus>("/auth/status"), staleTime: Infinity });
export const useStatus = () => useQuery({ queryKey: ["status"], queryFn: () => api<SystemStatus>("/status"), refetchInterval: 60 * SEC });
export const useMarkets = () => useQuery({ queryKey: ["markets"], queryFn: () => api<MarketRow[]>("/markets"), refetchInterval: 60 * SEC });
export const useWatchlist = () => useQuery({ queryKey: ["watchlist"], queryFn: () => api<WatchlistRow[]>("/watchlist"), refetchInterval: 60 * SEC });
export const useSentiment = () => useQuery({ queryKey: ["sentiment"], queryFn: () => api<Sentiment[]>("/sentiment"), refetchInterval: 300 * SEC });
export const useInstrument = (symbol: string) =>
  useQuery({ queryKey: ["instrument", symbol], queryFn: () => api<MarketRow>(`/instruments/${sym(symbol)}`), refetchInterval: 60 * SEC, enabled: !!symbol });
export const useChart = (symbol: string, timeframe: string) =>
  useQuery({
    queryKey: ["chart", symbol, timeframe],
    queryFn: ({ signal }) => api<Chart>(`/instruments/${sym(symbol)}/chart?timeframe=${timeframe}`, { signal }),
    refetchInterval: ["1m", "5m"].includes(timeframe) ? 20 * SEC : 60 * SEC,
    enabled: !!symbol,
  });
export const useFrames = (symbol: string) =>
  useQuery({ queryKey: ["frames", symbol], queryFn: () => api<FrameTrend[]>(`/instruments/${sym(symbol)}/timeframes`), refetchInterval: 300 * SEC });
export const useFundamentals = (symbol: string, enabled: boolean) =>
  useQuery({
    queryKey: ["fundamentals", symbol],
    queryFn: () => api<Fundamentals>(`/instruments/${sym(symbol)}/fundamentals`),
    enabled,
    staleTime: 3600 * SEC,
  });
export const useNews = (symbol?: string) =>
  useQuery({
    queryKey: ["news", symbol ?? null],
    queryFn: () => api<NewsItem[]>(symbol ? `/news?symbol=${sym(symbol)}` : "/news"),
    refetchInterval: 600 * SEC,
  });

/** Meldungen und Berichtstermine zu Depot und Watchlist. */
export const useMyNews = () => useQuery({ queryKey: ["my-news"], queryFn: () => api<MyNews>("/news/mine"), refetchInterval: 600 * SEC, staleTime: 120 * SEC });
export const useEvents = (symbol: string, enabled: boolean) =>
  useQuery({ queryKey: ["events", symbol], queryFn: () => api<CompanyEvents>(`/instruments/${sym(symbol)}/events`), enabled, staleTime: 3600 * SEC, retry: false });

export interface SignalFilter {
  scope?: string;
  symbol?: string;
  timeframe?: string;
  direction?: string;
  min_quality?: number;
  limit?: number;
}
export function useSignals(filter: SignalFilter) {
  const query = new URLSearchParams(Object.entries(filter).flatMap(([k, v]) => (v === undefined || v === "" ? [] : [[k, String(v)]])));
  return useQuery({
    queryKey: ["signals", filter],
    queryFn: () => api<SignalOut[]>(`/signals?${query}`),
    refetchInterval: 120 * SEC,
    placeholderData: keepPreviousData,
  });
}

export const usePortfolios = () => useQuery({ queryKey: ["portfolios"], queryFn: () => api<PortfolioInfo[]>("/portfolios") });
export const usePortfolio = (id: string | undefined) =>
  useQuery({ queryKey: ["portfolio", id], queryFn: () => api<PortfolioView>(`/portfolios/${id}`), enabled: !!id, refetchInterval: 20 * SEC });
export const useHistory = (id: string | undefined) =>
  useQuery({ queryKey: ["portfolio", id, "history"], queryFn: () => api<PortfolioHistory>(`/portfolios/${id}/history`), enabled: !!id, refetchInterval: 60 * SEC });
export const useAnalytics = (id: string | undefined) =>
  useQuery({
    queryKey: ["portfolio", id, "analytics"],
    queryFn: () => api<PortfolioAnalytics>(`/portfolios/${id}/analytics`),
    enabled: !!id,
    refetchInterval: 120 * SEC,
  });
export const useRiskSettings = () => useQuery({ queryKey: ["risk-settings"], queryFn: () => api<RiskSettingsBody>("/risk/settings") });
export const useOrders = (portfolioId?: string) =>
  useQuery({
    queryKey: ["orders", portfolioId ?? null],
    queryFn: () => api<OrderOut[]>(portfolioId ? `/orders?portfolio_id=${portfolioId}` : "/orders"),
    refetchInterval: 30 * SEC,
  });
export const useAlerts = () => useQuery({ queryKey: ["alerts"], queryFn: () => api<AlertOut[]>("/alerts") });
export const useNotifications = () =>
  useQuery({ queryKey: ["notifications"], queryFn: () => api<NotificationList>("/notifications"), refetchInterval: 60 * SEC });
export const useAnalyses = () => useQuery({ queryKey: ["analyses"], queryFn: () => api<AnalysisInfo[]>("/analyses") });
export const useAnalysis = (id: string | null | undefined) =>
  useQuery({
    queryKey: ["analysis", id],
    queryFn: () => api<AnalysisOut>(`/analyses/${id}`),
    enabled: !!id,
    refetchInterval: (query) => (query.state.data?.status === "running" ? 4 * SEC : false),
  });
export const useSearch = (term: string) =>
  useQuery({
    queryKey: ["search", term],
    queryFn: ({ signal }) => api<Instrument[]>(`/search?q=${sym(term)}`, { signal }),
    enabled: term.length > 0,
    placeholderData: keepPreviousData,
    staleTime: 300 * SEC,
  });

interface ActionOptions<T> {
  /** Abfragen, die danach neu geladen werden. */
  refresh?: QueryKey[];
  success?: string | ((data: T) => string);
  /** Fehler nicht als Toast zeigen, weil das Formular sie selbst anzeigt. */
  quiet?: boolean;
  onSuccess?: (data: T) => void;
}

/** Schreibende Aktion mit einheitlicher Rückmeldung und Aktualisierung. */
export function useAction<V, T = unknown>(run: (input: V) => Promise<T>, options: ActionOptions<T> = {}) {
  const client = useQueryClient();
  return useMutation<T, Error, V>({
    mutationFn: run,
    onSuccess: async (data) => {
      if (options.success) toast.success(typeof options.success === "string" ? options.success : options.success(data));
      options.onSuccess?.(data);
      await Promise.all((options.refresh ?? []).map((queryKey) => client.invalidateQueries({ queryKey })));
    },
    onError: (err) => {
      if (!options.quiet) toast.error(errorText(err));
    },
  });
}

export const useWatchToggle = () =>
  useAction(
    ({ symbol, watched }: { symbol: string; watched: boolean }) =>
      watched ? api(`/watchlist/${sym(symbol)}`, { method: "DELETE" }) : api("/watchlist", { body: { symbol } }),
    { refresh: [["watchlist"], ["markets"]] },
  );
