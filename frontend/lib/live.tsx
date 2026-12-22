"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useContext, useEffect, useMemo, useSyncExternalStore } from "react";
import { toast } from "sonner";
import type { NotificationOut, Quote } from "./api-types";

export type Connection = "connecting" | "open" | "offline";
interface AnalysisEvent {
  id: string;
  status: "running" | "done" | "failed";
  message: string;
}
type ServerEvent =
  | { type: "quote"; data: Quote }
  | { type: "signals"; data: { count: number } }
  | { type: "notification"; data: NotificationOut }
  | { type: "analysis"; data: AnalysisEvent }
  | { type: "ping" };

const SILENCE_MS = 50_000;

/** WebSocket mit automatischem Wiederaufbau. Abonniert nur Symbole, die gerade sichtbar sind. */
export class LiveFeed {
  connection: Connection = "connecting";
  private socket: WebSocket | null = null;
  private quotes = new Map<string, Quote>();
  private progress = new Map<string, AnalysisEvent>();
  private wanted = new Map<string, number>();
  private listeners = new Set<() => void>();
  private retry = 0;
  private timers: { reconnect?: ReturnType<typeof setTimeout>; watchdog?: ReturnType<typeof setTimeout>; subscribe?: ReturnType<typeof setTimeout> } = {};
  private stopped = false;

  constructor(private onEvent: (event: ServerEvent) => void) {}

  start() {
    this.stopped = false;
    this.connect();
  }

  stop() {
    this.stopped = true;
    Object.values(this.timers).forEach(clearTimeout);
    this.socket?.close();
  }

  private connect = () => {
    if (this.stopped) return;
    const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/ws`);
    this.socket = socket;
    socket.onopen = () => {
      this.retry = 0;
      this.setConnection("open");
      this.subscribe();
      this.guard();
    };
    socket.onmessage = (message) => {
      this.guard();
      const event = JSON.parse(message.data as string) as ServerEvent;
      if (event.type === "quote") this.quotes.set(event.data.symbol, event.data);
      if (event.type === "analysis") this.progress.set(event.data.id, event.data);
      this.onEvent(event);
      this.emit();
    };
    socket.onclose = (event) => {
      if (this.socket !== socket || this.stopped) return;
      this.setConnection("offline");
      if (event.code === 4401) {
        window.dispatchEvent(new Event("atlas:unauthorized"));
        return;
      }
      this.timers.reconnect = setTimeout(this.connect, Math.min(30_000, 1000 * 2 ** this.retry++) * (0.7 + Math.random() * 0.6));
    };
  };

  /** Der Server meldet sich mindestens alle 20 s. Bleibt er stumm, ist die Leitung tot. */
  private guard() {
    clearTimeout(this.timers.watchdog);
    this.timers.watchdog = setTimeout(() => this.socket?.close(), SILENCE_MS);
  }

  private subscribe() {
    clearTimeout(this.timers.subscribe);
    this.timers.subscribe = setTimeout(() => {
      if (this.socket?.readyState === WebSocket.OPEN) {
        this.socket.send(JSON.stringify({ type: "subscribe", symbols: [...this.wanted.keys()] }));
      }
    }, 60);
  }

  watch(symbols: string[]): () => void {
    for (const s of symbols) this.wanted.set(s, (this.wanted.get(s) ?? 0) + 1);
    this.subscribe();
    return () => {
      for (const s of symbols) {
        const left = (this.wanted.get(s) ?? 1) - 1;
        if (left > 0) this.wanted.set(s, left);
        else this.wanted.delete(s);
      }
      this.subscribe();
    };
  }

  private setConnection(value: Connection) {
    this.connection = value;
    this.emit();
  }

  private emit() {
    this.listeners.forEach((fn) => fn());
  }

  listen = (fn: () => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  quote = (symbol: string) => this.quotes.get(symbol);
  analysis = (id: string) => this.progress.get(id);
}

const FeedContext = createContext<LiveFeed | null>(null);

export function LiveProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const feed = useMemo(
    () =>
      new LiveFeed((event) => {
        if (event.type === "signals") void client.invalidateQueries({ queryKey: ["signals"] });
        if (event.type === "analysis" && event.data.status !== "running") {
          void client.invalidateQueries({ queryKey: ["analysis", event.data.id] });
          void client.invalidateQueries({ queryKey: ["analyses"] });
        }
        if (event.type === "notification") {
          const { title, body, severity, kind } = event.data;
          (severity === "critical" ? toast.error : severity === "warning" ? toast.warning : toast.message)(title, { description: body });
          void client.invalidateQueries({ queryKey: ["notifications"] });
          if (kind === "order") ["portfolio", "orders"].forEach((key) => void client.invalidateQueries({ queryKey: [key] }));
          if (document.hidden && "Notification" in window && Notification.permission === "granted") new Notification(title, { body });
        }
      }),
    [client],
  );
  useEffect(() => {
    feed.start();
    return () => feed.stop();
  }, [feed]);
  return <FeedContext.Provider value={feed}>{children}</FeedContext.Provider>;
}

export function useFeed(): LiveFeed {
  const feed = useContext(FeedContext);
  if (!feed) throw new Error("LiveProvider fehlt");
  return feed;
}

export function useConnection(): Connection {
  const feed = useFeed();
  return useSyncExternalStore(feed.listen, () => feed.connection, () => "connecting" as const);
}

export function useAnalysisProgress(id: string | null | undefined): AnalysisEvent | undefined {
  const feed = useFeed();
  return useSyncExternalStore(feed.listen, () => (id ? feed.analysis(id) : undefined), () => undefined);
}

/** Neuester Kurs: Live-Strom, sofern er nicht älter ist als der zuletzt geladene Stand. */
export function useQuote(symbol: string, loaded?: Quote | null): Quote | null {
  const feed = useFeed();
  useEffect(() => (symbol ? feed.watch([symbol]) : undefined), [feed, symbol]);
  const live = useSyncExternalStore(feed.listen, () => feed.quote(symbol), () => undefined);
  if (!live) return loaded ?? null;
  return loaded && Date.parse(loaded.as_of) > Date.parse(live.as_of) ? loaded : live;
}
