"use client";

import { BellPlus, BrainCircuit, ChevronDown, Minus, PencilLine, Settings2, ShoppingCart, Trash2, TrendingUp, Undo2 } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { ToneScale } from "@/components/charts/bars";
import { DEFAULT_INDICATORS, type Drawing, type Indicator, INDICATORS, type Tool } from "@/components/charts/indicators";
import { Delta, DemoBadge, LiveDelta, LivePrice, LiveQuality, QualityBadge, TimeAgo, WatchButton } from "@/components/market";
import { NewsStory, newsKey } from "@/components/news";
import { OrderTicket } from "@/components/order-ticket";
import { DirectionBadge, QualityMeter, SignalDetails } from "@/components/signals";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Badge, Empty, ErrorNote, Load, Loading, Segments, Skeleton } from "@/components/ui/misc";
import { Popover, Tabs, TabsContent, TabsList, TabsTrigger, Tip } from "@/components/ui/overlays";
import type { Chart, Fundamentals, MarketRow, SignalOut } from "@/lib/api-types";
import { ASSET_LABEL, compact, money, number, percent, price, TF_LABEL, TF_LONG, TIMEFRAMES, when } from "@/lib/format";
import { useQuote } from "@/lib/live";
import { stories } from "@/lib/news";
import { useChart, useEvents, useFrames, useFundamentals, useInstrument, useNews, useSignals, useWatchlist } from "@/lib/queries";
import { cn } from "@/lib/utils";

// Die Chart-Bibliothek benötigt den Browser und wird nur auf dieser Seite geladen.
const PriceChart = dynamic(() => import("@/components/charts/price-chart").then((m) => m.PriceChart), { ssr: false, loading: () => <Skeleton className="h-full" /> });

const TOOLS: [Tool, string, typeof TrendingUp, string][] = [
  ["line", "Trendlinie", TrendingUp, "Zwei Punkte im Chart anklicken"],
  ["fib", "Fibonacci", PencilLine, "Anfang und Ende der Bewegung anklicken"],
  ["level", "Horizontale", Minus, "Kursniveau im Chart anklicken"],
];

/** Zustand, der im Browser erhalten bleibt. Fehlerhafte Einträge werden ignoriert. */
function useStored<T>(key: string, fallback: T) {
  const [value, setValue] = useState(fallback);
  useEffect(() => {
    try {
      const raw = localStorage.getItem(key);
      setValue(raw ? (JSON.parse(raw) as T) : fallback);
    } catch {
      setValue(fallback);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const store = useCallback(
    (next: T) => {
      setValue(next);
      localStorage.setItem(key, JSON.stringify(next));
    },
    [key],
  );
  return [value, store] as const;
}

export default function ChartPage() {
  return (
    <Suspense>
      <ChartView />
    </Suspense>
  );
}

function ChartView() {
  const params = useSearchParams();
  const router = useRouter();
  const symbol = params.get("symbol") ?? "BTC-EUR";
  const raw = params.get("tf") ?? "1d";
  const timeframe = (TIMEFRAMES as readonly string[]).includes(raw) ? raw : "1d";
  const info = useInstrument(symbol);
  const go = (tf: string) => router.replace(`/chart?symbol=${encodeURIComponent(symbol)}&tf=${tf}`, { scroll: false });
  if (info.error && !info.data) return <ErrorNote error={info.error} retry={() => void info.refetch()} />;
  if (!info.data) return <Loading rows={8} />;
  return <Workspace key={symbol} info={info.data} timeframe={timeframe} onTimeframe={go} />;
}

function Workspace({ info, timeframe, onTimeframe }: { info: MarketRow; timeframe: string; onTimeframe: (tf: string) => void }) {
  const { instrument } = info;
  const chart = useChart(instrument.symbol, timeframe);
  const quote = useQuote(instrument.symbol, info.quote);
  const watchlist = useWatchlist();
  const signals = useSignals({ symbol: instrument.symbol });
  const [show, setShow] = useStored<Indicator[]>("atlas:indicators", DEFAULT_INDICATORS);
  const [drawings, setDrawings] = useStored<Drawing[]>(`atlas:drawings:${instrument.symbol}`, []);
  const [tool, setTool] = useState<Tool | null>(null);
  const [ticket, setTicket] = useState(false);
  const onDraw = useCallback(
    (drawing: Omit<Drawing, "id">) => {
      setDrawings([...drawings, { ...drawing, id: crypto.randomUUID() }]);
      setTool(null);
    },
    [drawings, setDrawings],
  );
  useEffect(() => {
    const cancel = (e: KeyboardEvent) => e.key === "Escape" && setTool(null);
    window.addEventListener("keydown", cancel);
    return () => window.removeEventListener("keydown", cancel);
  }, []);
  const support = chart.data?.levels.filter((l) => l.kind === "support").at(0);
  const activeTool = TOOLS.find(([key]) => key === tool);

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-x-8 gap-y-3">
        <div className="flex flex-wrap items-center gap-x-10 gap-y-3">
          <div>
            <h1 className="text-3xl font-medium tracking-tight">{instrument.name}</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {instrument.symbol}, {ASSET_LABEL[instrument.asset_class]}{instrument.exchange && `, ${instrument.exchange}`}. {info.market_open ? "Markt geöffnet" : "Markt geschlossen"}
            </p>
          </div>
          {quote ? (
            <div className="flex items-center gap-3">
              <LivePrice instrument={instrument} quote={info.quote} className="text-3xl font-medium tracking-tight" />
              <LiveDelta symbol={instrument.symbol} quote={info.quote} />
              <LiveQuality symbol={instrument.symbol} quote={info.quote} />
            </div>
          ) : (
            <span className="text-sm text-warning">{info.error}</span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <WatchButton label symbol={instrument.symbol} watched={!!watchlist.data?.some((w) => w.instrument.symbol === instrument.symbol)} />
          <Button size="sm" asChild>
            <Link href={`/alarme?symbol=${encodeURIComponent(instrument.symbol)}`}>
              <BellPlus /> Alarm
            </Link>
          </Button>
          <Button size="sm" asChild>
            <Link href={`/analyst?symbol=${encodeURIComponent(instrument.symbol)}`}>
              <BrainCircuit /> Analysieren
            </Link>
          </Button>
          <Button size="sm" variant="primary" onClick={() => setTicket(true)}>
            <ShoppingCart /> Paper-Order
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_21rem]">
        <div className="grid min-w-0 content-start gap-4">
          <Card>
            <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2.5">
              <Segments label="Zeiteinheit" value={timeframe} onChange={onTimeframe} options={TIMEFRAMES.map((tf) => [tf, <span key={tf} title={TF_LONG[tf]}>{TF_LABEL[tf]}</span>] as const)} />
              <Popover
                align="start"
                className="w-72 p-2"
                trigger={
                  <Button size="sm" variant="ghost">
                    <Settings2 /> Indikatoren <ChevronDown />
                  </Button>
                }
              >
                <div role="group" aria-label="Indikatoren">
                  {INDICATORS.map(([key, label, color]) => (
                    <label key={key} className="flex cursor-pointer items-center gap-2.5 rounded px-2 py-1.5 hover:bg-raised">
                      <input type="checkbox" className="size-4 accent-primary" checked={show.includes(key)} onChange={(e) => setShow(e.target.checked ? [...show, key] : show.filter((k) => k !== key))} />
                      <span className="flex-1">{label}</span>
                      {color && <span className="h-0.5 w-4" style={{ background: color }} aria-hidden />}
                    </label>
                  ))}
                </div>
              </Popover>
              <div className="ml-auto flex items-center gap-1" role="group" aria-label="Zeichnen">
                {TOOLS.map(([key, label, Icon, help]) => (
                  <Tip key={key} content={<>{label}: {help}</>}>
                    <Button size="icon" variant="ghost" aria-label={label} aria-pressed={tool === key} className={cn(tool === key && "bg-line text-foreground")} onClick={() => setTool(tool === key ? null : key)}>
                      <Icon />
                    </Button>
                  </Tip>
                ))}
                <Button size="icon" variant="ghost" aria-label="Letzte Zeichnung entfernen" title="Letzte Zeichnung entfernen" disabled={!drawings.length} onClick={() => setDrawings(drawings.slice(0, -1))}>
                  <Undo2 />
                </Button>
                <Button size="icon" variant="ghost" aria-label="Alle Zeichnungen löschen" title="Alle Zeichnungen löschen" disabled={!drawings.length} onClick={() => setDrawings([])}>
                  <Trash2 />
                </Button>
              </div>
            </div>
            <div className="relative h-[max(30rem,calc(100dvh-17rem))]">
              {chart.data ? (
                <PriceChart data={chart.data} assetClass={instrument.asset_class} show={show} quote={quote} signals={signals.data ?? []} tool={tool} drawings={drawings} onDraw={onDraw} className="h-full" />
              ) : chart.error ? (
                <div className="p-4">
                  <ErrorNote error={chart.error} retry={() => void chart.refetch()} />
                </div>
              ) : (
                <Skeleton className="h-full rounded-none" />
              )}
              {activeTool && (
                <p role="status" className="absolute bottom-10 left-1/2 z-10 -translate-x-1/2 rounded-md border border-line bg-raised px-3 py-1.5 text-xs shadow-lg">
                  {activeTool[3]}. Esc bricht ab.
                </p>
              )}
            </div>
            {chart.data && <ChartFooter chart={chart.data} />}
          </Card>
          <Details info={info} />
        </div>
        <aside className="grid content-start gap-4 md:grid-cols-2 xl:grid-cols-1" aria-label="Analyse">
          <TrendCard symbol={instrument.symbol} timeframe={timeframe} onTimeframe={onTimeframe} />
          {chart.data && <LevelsCard chart={chart.data} last={quote?.price ?? chart.data.series.close.at(-1)} assetClass={instrument.asset_class} />}
          <SignalsCard signals={signals.data} assetName={instrument.name} onTrade={() => setTicket(true)} />
        </aside>
      </div>
      <OrderTicket open={ticket} onOpenChange={setTicket} draft={{ instrument, stop: support?.price ?? null }} />
    </>
  );
}

function ChartFooter({ chart }: { chart: Chart }) {
  const { series } = chart;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t px-5 py-3 text-xs text-muted-foreground">
      <QualityBadge data={series} />
      <span>
        {series.source}, Stand {when(series.as_of)}
      </span>
      {!series.has_ohlc && <span>Nur Referenzkurse vorhanden, daher Linie statt Kerzen. ATR, Volumen und VWAP entfallen.</span>}
      {!series.last_closed && <span>Die letzte Kerze läuft noch.</span>}
      {chart.trend_lines.length === 0 && <span>Keine gültige automatische Trendlinie gefunden.</span>}
    </div>
  );
}

const trendTone = (label: string) => (label === "aufwärts" ? "up" : label === "abwärts" ? "down" : "neutral");

function TrendCard({ symbol, timeframe, onTimeframe }: { symbol: string; timeframe: string; onTimeframe: (tf: string) => void }) {
  const frames = useFrames(symbol);
  const current = frames.data?.find((f) => f.timeframe === timeframe)?.trend ?? frames.data?.find((f) => f.trend)?.trend;
  const shown = frames.data?.find((f) => f.trend === current);
  return (
    <Card>
      <CardHeader title="Trend je Zeiteinheit" />
      <CardBody>
        <Load query={frames} rows={5}>
          {(rows) => (
            <>
              <ul className="flex flex-col gap-1">
                {rows.map((row) => (
                  <li key={row.timeframe}>
                    <button type="button" onClick={() => onTimeframe(row.timeframe)} className={cn("grid w-full grid-cols-[2.5rem_5.5rem_1fr_2.5rem] items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-raised", row.timeframe === timeframe && "bg-raised")}>
                      <span className="font-medium">{TF_LABEL[row.timeframe]}</span>
                      {row.trend && row.trend.score !== null ? (
                        <>
                          <span>
                            <Badge tone={trendTone(row.trend.label)}>{row.trend.label}</Badge>
                          </span>
                          <ToneScale value={row.trend.score} min={-100} max={100} label={`Trend ${TF_LABEL[row.timeframe]}`} />
                          <span className="num text-right">{row.trend.score > 0 ? `+${row.trend.score}` : row.trend.score}</span>
                        </>
                      ) : (
                        <span className="col-span-3 truncate text-xs text-muted-foreground" title={row.error ?? undefined}>
                          {row.error ?? "zu wenig Daten"}
                        </span>
                      )}
                    </button>
                  </li>
                ))}
              </ul>
              {current && shown && (
                <div className="mt-3 border-t pt-3">
                  <h3 className="mb-2 text-xs text-muted-foreground">
                    Kriterien {TF_LABEL[shown.timeframe]}
                    {current.rsi !== null && `, RSI ${number(current.rsi, 0)}`}
                  </h3>
                  <ul className="grid gap-1 text-xs">
                    {current.checks.map((check) => (
                      <li key={check.label} className="flex justify-between gap-3">
                        <span>{check.label}</span>
                        <span className={check.met ? "text-up" : "text-down"}>{check.met ? "ja" : "nein"}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}
        </Load>
      </CardBody>
    </Card>
  );
}

function LevelsCard({ chart, last, assetClass }: { chart: Chart; last: number | undefined; assetClass: string }) {
  const levels = [...chart.levels].sort((a, b) => b.price - a.price);
  const currency = chart.series.currency;
  const splitAt = levels.findIndex((l) => l.price < (last ?? 0));
  const atr = chart.overlay.atr.at(-1);
  const line = (
    <li key="now" className="my-1 flex items-center justify-between rounded-md bg-raised px-2 py-1.5">
      <span className="text-muted-foreground">Kurs</span>
      <span className="num font-medium">{price(last, currency, assetClass)}</span>
    </li>
  );
  return (
    <Card>
      <CardHeader title="Unterstützung und Widerstand" />
      <CardBody>
        {levels.length ? (
          <ul className="text-sm">
            {levels.map((level, i) => [
              i === splitAt && line,
              <li key={level.price} className="flex items-center justify-between gap-3 px-2 py-1">
                <span className={level.kind === "support" ? "text-up" : "text-down"}>{level.kind === "support" ? "Unterstützung" : "Widerstand"}</span>
                <span className="text-xs text-muted-foreground">{level.touches}× berührt</span>
                <span className="num">{price(level.price, undefined, assetClass)}</span>
              </li>,
            ])}
            {splitAt === -1 && line}
          </ul>
        ) : (
          <p className="text-muted-foreground">In diesem Zeitraum sind keine mehrfach bestätigten Zonen erkennbar.</p>
        )}
        {atr != null && last && (
          <p className="mt-3 border-t pt-3 text-xs text-muted-foreground">
            Übliche Schwankung je Kerze (ATR 14): {price(atr, currency, assetClass)} oder {percent((atr / last) * 100)}
          </p>
        )}
      </CardBody>
    </Card>
  );
}

function SignalsCard({ signals, assetName, onTrade }: { signals: SignalOut[] | undefined; assetName: string; onTrade: () => void }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Card>
      <CardHeader title="Signale" hint={signals ? `${signals.length} aktiv` : undefined} />
      {!signals ? (
        <CardBody>
          <Loading rows={2} />
        </CardBody>
      ) : signals.length ? (
        <ul className="divide-y border-t">
          {signals.slice(0, 8).map((s) => (
            <li key={s.id} className="px-5 py-3.5 sm:px-6">
              <button type="button" className="w-full text-left" aria-expanded={open === s.id} onClick={() => setOpen(open === s.id ? null : (s.id ?? null))}>
                <span className="flex items-center justify-between gap-2">
                  <span className="font-medium">{s.label}</span>
                  <QualityMeter value={s.quality} />
                </span>
                <span className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                  <DirectionBadge direction={s.direction} />
                  <Badge>{TF_LABEL[s.timeframe]}</Badge>
                  <DemoBadge show={s.is_demo} />
                  <TimeAgo value={s.bar_time} />
                </span>
              </button>
              {open === s.id && (
                <div className="mt-3 [&>div]:md:grid-cols-1">
                  <SignalDetails signal={s} onTrade={onTrade} />
                </div>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <CardBody>
          <p className="text-muted-foreground">Für {assetName} liegt gerade kein Signal vor.</p>
        </CardBody>
      )}
    </Card>
  );
}

/** Kennzahl mit passender Einheit: Anteile als Prozent, große Beträge gekürzt. */
function metric({ value, unit }: Fundamentals["metrics"][number]): string {
  if (typeof value !== "number") return value ?? "–";
  if (unit === "ratio") return percent(value * 100, { digits: 1 });
  if (unit === "%") return percent(value);
  const currency = unit?.length === 3 ? ` ${unit}` : "";
  return Math.abs(value) >= 1e6 ? `${compact(value)}${currency}` : currency ? money(value, unit!) : number(value);
}

function Details({ info }: { info: MarketRow }) {
  const [tab, setTab] = useState("news");
  const { instrument, quote } = info;
  const company = instrument.asset_class === "stock" || instrument.asset_class === "etf";
  const news = useNews(instrument.symbol);
  const events = useEvents(instrument.symbol, instrument.asset_class === "stock");
  const fundamentals = useFundamentals(instrument.symbol, company && tab === "fundamentals");
  const stats: [string, string][] = [
    ["Eröffnung", price(quote?.open, instrument.currency, instrument.asset_class)],
    ["Tageshoch", price(quote?.high, instrument.currency, instrument.asset_class)],
    ["Tagestief", price(quote?.low, instrument.currency, instrument.asset_class)],
    ["Volumen", quote?.volume ? `${compact(quote.volume)}${quote.volume_unit ? ` ${quote.volume_unit}` : ""}` : "–"],
    ["Sektor", instrument.sector ?? "–"],
    ["Handelswährung", instrument.currency],
  ];
  return (
    <Card>
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="px-5 sm:px-6">
          <TabsTrigger value="news">Nachrichten</TabsTrigger>
          <TabsTrigger value="stats">Handelsdaten</TabsTrigger>
          {company && <TabsTrigger value="fundamentals">Fundamentaldaten</TabsTrigger>}
        </TabsList>
        <TabsContent value="news" className="p-5 sm:p-6">
          {events.data?.next_report && (
            <p className="mb-5 text-base">
              Nächste Quartalszahlen {events.data.estimated ? "voraussichtlich um" : "am"} {when(events.data.next_report, "day")} <span className="text-sm text-muted-foreground">({events.data.basis})</span>
            </p>
          )}
          <Load query={news} rows={3}>
            {(items) =>
              items.length ? (
                <ul className="grid gap-x-12 lg:grid-cols-2">
                  {stories(items).slice(0, 8).map((s) => (
                    <NewsStory key={newsKey(s.lead)} story={s} />
                  ))}
                </ul>
              ) : (
                <p className="text-muted-foreground">Zu diesem Wert gibt es gerade keine Nachrichten.</p>
              )
            }
          </Load>
        </TabsContent>
        <TabsContent value="stats" className="p-5 sm:p-6">
          <dl className="grid grid-cols-2 gap-4 md:grid-cols-3">
            {stats.map(([label, value]) => (
              <div key={label}>
                <dt className="text-xs text-muted-foreground">{label}</dt>
                <dd className="num mt-0.5">{value}</dd>
              </div>
            ))}
            <div>
              <dt className="text-xs text-muted-foreground">Veränderung</dt>
              <dd className="mt-0.5">
                <Delta value={quote?.change_pct} />
              </dd>
            </div>
          </dl>
        </TabsContent>
        {company && (
          <TabsContent value="fundamentals" className="p-5 sm:p-6">
            <Load query={fundamentals} rows={3}>
              {(f) =>
                f.metrics.length ? (
                  <>
                    <dl className="grid grid-cols-2 gap-4 md:grid-cols-4">
                      {f.metrics.map((m) => (
                        <div key={m.key}>
                          <dt className="text-xs text-muted-foreground">{m.label}</dt>
                          <dd className="num mt-0.5">{metric(m)}</dd>
                        </div>
                      ))}
                    </dl>
                    {f.description && <p className="mt-4 max-w-prose text-muted-foreground">{f.description}</p>}
                    <p className="mt-4 text-xs text-muted-foreground">
                      Quelle: {f.source}, Stand {when(f.as_of, "dateUtc")}
                    </p>
                  </>
                ) : (
                  <Empty title="Keine Kennzahlen vorhanden" />
                )
              }
            </Load>
          </TabsContent>
        )}
      </Tabs>
    </Card>
  );
}
