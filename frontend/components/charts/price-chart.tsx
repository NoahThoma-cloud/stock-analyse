"use client";

import {
  CandlestickSeries, createChart, createSeriesMarkers, HistogramSeries, type IChartApi, type IPriceLine, type ISeriesApi, type ISeriesMarkersPluginApi, LineSeries, LineStyle, type MouseEventParams, type SeriesMarker, type SeriesType, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Chart, Quote, SignalOut } from "@/lib/api-types";
import { barIndex, LinesPrimitive, type Segment } from "@/lib/chart-lines";
import { compact, number, percent, priceDigits } from "@/lib/format";
import { cn } from "@/lib/utils";
import { type Drawing, type Indicator, INDICATORS, type Tool } from "./indicators";
import { C, chartOptions, formatTime } from "./theme";

const TF_SECONDS: Record<string, number> = { "1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800 };
const FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
const LINES = ["ema9", "ema20", "ema50", "ema200", "vwap"] as const;
const ts = (t: number) => t as UTCTimestamp;
const colorOf = (key: Indicator) => INDICATORS.find(([k]) => k === key)?.[2] ?? C.muted;
const german = (digits: number) => ({ type: "custom" as const, formatter: (value: number) => number(value, digits, digits), minMove: 10 ** -digits });
const points = (times: number[], values: (number | null)[]) => times.map((t, i) => (values[i] == null ? { time: ts(t) } : { time: ts(t), value: values[i]! }));

function fibSegments(from: { t: number; p: number }, to: { t: number; p: number }, until: number): Segment[] {
  return [
    { t1: from.t, p1: from.p, t2: to.t, p2: to.p, color: C.muted, dash: [2, 3], width: 1 },
    ...FIB.map((ratio) => {
      const level = to.p + (from.p - to.p) * ratio;
      return { t1: Math.min(from.t, to.t), p1: level, t2: until, p2: level, color: "rgb(255 217 184 / 0.5)", width: 1, extend: true, label: `${number(ratio * 100, 1)} %` };
    }),
  ];
}

interface Api {
  chart: IChartApi;
  main: ISeriesApi<"Candlestick"> | ISeriesApi<"Line">;
  extra: Map<string, ISeriesApi<SeriesType>>;
  lines: LinesPrimitive;
  markers: ISeriesMarkersPluginApi<Time>;
  levels: IPriceLine[];
}

interface Props {
  data: Chart;
  assetClass: string;
  show: Indicator[];
  quote: Quote | null;
  signals: SignalOut[];
  tool: Tool | null;
  drawings: Drawing[];
  onDraw: (drawing: Omit<Drawing, "id">) => void;
  className?: string;
}

export function PriceChart({ data, assetClass, show, quote, signals, tool, drawings, onDraw, className }: Props) {
  const { series, overlay } = data;
  const host = useRef<HTMLDivElement>(null);
  const [api, setApi] = useState<Api | null>(null);
  // Beim Umbau laufen Effekte noch einmal mit dem alten Chart; `alive` verhindert Zugriffe auf ihn.
  const alive = useRef<Api | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [pending, setPending] = useState<{ t: number; p: number } | null>(null);
  const [cursor, setCursor] = useState<{ t: number; p: number } | null>(null);
  const intraday = (TF_SECONDS[series.timeframe] ?? 0) < 86400;
  const digits = priceDigits(series.close.at(-1) ?? 1, assetClass);
  const structure = `${series.symbol}|${series.timeframe}|${series.has_ohlc}|${series.has_volume}|${digits}|${show.filter((k) => !["levels", "trend", "fib", "signals"].includes(k)).join()}`;

  // Aufbau: nur wenn sich Instrument, Zeiteinheit oder Indikatorenauswahl ändern.
  useEffect(() => {
    if (!host.current) return;
    const on = new Set(show);
    const chart = createChart(host.current, chartOptions(intraday));
    const priceFormat = german(digits);
    const main = series.has_ohlc
      ? chart.addSeries(CandlestickSeries, { upColor: C.up, downColor: C.down, borderVisible: false, wickUpColor: C.up, wickDownColor: C.down, priceFormat })
      : chart.addSeries(LineSeries, { color: C.text, lineWidth: 2, priceFormat });
    const extra = new Map<string, ISeriesApi<SeriesType>>();
    const quiet = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false } as const;
    if (on.has("volume") && series.has_volume) {
      const volume = chart.addSeries(HistogramSeries, { ...quiet, priceScaleId: "volume", priceFormat: { type: "custom", formatter: compact, minMove: 1 } });
      volume.priceScale().applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
      extra.set("volume", volume);
    }
    for (const key of LINES) {
      if (on.has(key)) extra.set(key, chart.addSeries(LineSeries, { ...quiet, color: colorOf(key), lineWidth: 2, priceFormat, lineStyle: key === "vwap" ? LineStyle.Dashed : LineStyle.Solid }));
    }
    if (on.has("bb")) {
      for (const key of ["bb_upper", "bb_middle", "bb_lower"]) {
        extra.set(key, chart.addSeries(LineSeries, { ...quiet, color: C.gray, lineWidth: 1, priceFormat, lineStyle: key === "bb_middle" ? LineStyle.Dotted : LineStyle.Solid }));
      }
    }
    let pane = 1;
    if (on.has("rsi")) {
      const rsi = chart.addSeries(LineSeries, { ...quiet, color: C.cyan, lineWidth: 2, priceFormat: german(0), autoscaleInfoProvider: () => ({ priceRange: { minValue: 10, maxValue: 90 } }) }, pane++);
      for (const price of [70, 30]) rsi.createPriceLine({ price, color: C.gray, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, axisLabelColor: C.card, axisLabelTextColor: C.muted, title: "" });
      // Die Marken 70 und 30 ersetzen die automatische Beschriftung.
      rsi.priceScale().applyOptions({ tickMarkDensity: 200, scaleMargins: { top: 0.08, bottom: 0.08 } });
      extra.set("rsi", rsi);
    }
    if (on.has("macd")) {
      const small = german(Math.max(2, digits));
      extra.set("macd_hist", chart.addSeries(HistogramSeries, { ...quiet, priceFormat: small }, pane));
      extra.set("macd", chart.addSeries(LineSeries, { ...quiet, color: C.cyan, lineWidth: 2, priceFormat: small }, pane));
      extra.set("macd_signal", chart.addSeries(LineSeries, { ...quiet, color: C.orange, lineWidth: 2, priceFormat: small }, pane++));
    }
    if (on.has("atr")) extra.set("atr", chart.addSeries(LineSeries, { ...quiet, color: C.cyan, lineWidth: 2, priceFormat }, pane++));
    chart.panes().forEach((p, i) => p.setStretchFactor(i === 0 ? 5 : 1.15));

    const lines = new LinesPrimitive();
    main.attachPrimitive(lines);
    const next: Api = { chart, main, extra, lines, markers: createSeriesMarkers(main, []), levels: [] };
    alive.current = next;
    setApi(next);
    return () => {
      alive.current = null;
      setApi(null);
      chart.remove();
    };
    // `structure` fasst alle für den Aufbau relevanten Werte zusammen.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [structure]);

  // Daten einspielen. Zoom und Position bleiben beim Nachladen erhalten.
  const fitted = useRef<Api | null>(null);
  useEffect(() => {
    if (!api || alive.current !== api || !series.time.length) return;
    const { time, open, high, low, close } = series;
    if (series.has_ohlc) (api.main as ISeriesApi<"Candlestick">).setData(time.map((t, i) => ({ time: ts(t), open: open[i]!, high: high[i]!, low: low[i]!, close: close[i]! })));
    else (api.main as ISeriesApi<"Line">).setData(time.map((t, i) => ({ time: ts(t), value: close[i]! })));
    for (const [key, target] of api.extra) {
      if (key === "volume") {
        target.setData(time.map((t, i) => ({ time: ts(t), value: series.volume[i]!, color: close[i]! >= open[i]! ? "rgb(207 228 238 / 0.24)" : "rgb(255 176 114 / 0.24)" })));
      } else if (key === "macd_hist") {
        target.setData(time.map((t, i) => (overlay.macd_hist[i] == null ? { time: ts(t) } : { time: ts(t), value: overlay.macd_hist[i]!, color: overlay.macd_hist[i]! >= 0 ? "rgb(207 228 238 / 0.5)" : "rgb(255 176 114 / 0.5)" })));
      } else {
        target.setData(points(time, overlay[key as keyof typeof overlay]));
      }
    }
    if (fitted.current !== api) {
      fitted.current = api;
      const width = api.chart.timeScale().width() || 900;
      const bars = Math.min(time.length, Math.max(60, Math.round(width / 7)));
      api.chart.timeScale().setVisibleLogicalRange({ from: time.length - bars, to: time.length + 5 });
    }
  }, [api, series, overlay]);

  // Laufende Kerze mit dem Live-Kurs fortschreiben, bis die nächste Abfrage sie bestätigt.
  useEffect(() => {
    if (!api || alive.current !== api || !quote || series.last_closed || quote.quality === "eod") return;
    const i = series.time.length - 1;
    const at = Date.parse(quote.as_of) / 1000;
    const start = series.time[i];
    if (start === undefined || at < start || at >= start + (TF_SECONDS[series.timeframe] ?? 0)) return;
    if (series.has_ohlc) {
      (api.main as ISeriesApi<"Candlestick">).update({ time: ts(start), open: series.open[i]!, high: Math.max(series.high[i]!, quote.price), low: Math.min(series.low[i]!, quote.price), close: quote.price });
    } else (api.main as ISeriesApi<"Line">).update({ time: ts(start), value: quote.price });
  }, [api, quote, series]);

  // Zonen, Linien, Fibonacci und eigene Zeichnungen.
  useEffect(() => {
    if (!api || alive.current !== api || !series.time.length) return;
    const on = new Set(show);
    api.levels.forEach((line) => api.main.removePriceLine(line));
    api.levels = on.has("levels")
      ? data.levels.map((level) =>
          api.main.createPriceLine({ price: level.price, color: level.kind === "support" ? "rgb(207 228 238 / 0.5)" : "rgb(255 176 114 / 0.5)", lineWidth: 1, lineStyle: LineStyle.LargeDashed, axisLabelVisible: true, axisLabelColor: C.raised, axisLabelTextColor: level.kind === "support" ? C.up : C.down, title: level.kind === "support" ? "U" : "W" }),
        )
      : [];
    const end = series.time.at(-1)!;
    const segments: Segment[] = [];
    if (on.has("trend")) {
      for (const line of data.trend_lines) segments.push({ ...line, color: line.kind === "support" ? C.up : C.down, extend: true });
    }
    if (on.has("fib") && data.fibonacci) {
      const f = data.fibonacci;
      segments.push(...fibSegments({ t: f.start_time, p: f.start_price }, { t: f.end_time, p: f.end_price }, end));
    }
    const all = pending && cursor && tool ? [...drawings, { id: "preview", tool, points: [pending, cursor] }] : drawings;
    for (const d of all) {
      const [a, b] = d.points;
      if (!a) continue;
      if (d.tool === "level") segments.push({ t1: series.time[0]!, p1: a.p, t2: end, p2: a.p, color: C.text, width: 1, extend: true });
      else if (b && d.tool === "line") segments.push({ t1: a.t, p1: a.p, t2: b.t, p2: b.p, color: C.text });
      else if (b) segments.push(...fibSegments(a, b, end));
    }
    api.lines.set(segments, series.time);
  }, [api, data, series, show, drawings, pending, cursor, tool]);

  useEffect(() => {
    if (!api || alive.current !== api) return;
    const marks: SeriesMarker<Time>[] = !show.includes("signals")
      ? []
      : signals
          .filter((s) => s.timeframe === series.timeframe && s.bar_time >= (series.time[0] ?? 0))
          .map((s) => ({ time: ts(s.bar_time), position: s.direction === "short" ? ("aboveBar" as const) : ("belowBar" as const), shape: s.direction === "short" ? ("arrowDown" as const) : s.direction === "long" ? ("arrowUp" as const) : ("circle" as const), color: s.direction === "short" ? C.down : s.direction === "long" ? C.up : C.orange }))
          .sort((a, b) => (a.time as number) - (b.time as number));
    api.markers.setMarkers(marks);
  }, [api, signals, series, show]);

  const locate = useCallback(
    (x: number, y: number) => {
      if (!api || alive.current !== api || y > (api.chart.panes()[0]?.getHeight() ?? 0)) return null;
      const p = api.main.coordinateToPrice(y);
      const i = api.chart.timeScale().coordinateToLogical(x) as number | null;
      if (p === null || i === null) return null;
      const last = series.time.length - 1;
      const t = i <= last ? series.time[Math.max(0, i)]! : series.time[last]! + (i - last) * (TF_SECONDS[series.timeframe] ?? 0);
      return { t, p };
    },
    [api, series],
  );

  useEffect(() => {
    const box = host.current;
    if (!api || alive.current !== api || !box) return;
    const onMove = (event: MouseEventParams<Time>) => {
      const i = event.logical === undefined ? null : Math.round(event.logical as number);
      setHover(i !== null && i >= 0 && i < series.time.length && event.point ? i : null);
      if (tool && pending && event.point && !event.paneIndex) setCursor(locate(event.point.x, event.point.y));
    };
    api.chart.subscribeCrosshairMove(onMove);
    // Eigene Klickbehandlung: Die Bibliothek verschluckt den zweiten von zwei schnellen Klicks.
    let down = { x: 0, y: 0 };
    const onDown = (event: PointerEvent) => {
      down = { x: event.clientX, y: event.clientY };
    };
    const onClick = (event: MouseEvent) => {
      if (!tool || Math.hypot(event.clientX - down.x, event.clientY - down.y) > 5) return;
      const rect = box.getBoundingClientRect();
      const at = locate(event.clientX - rect.left, event.clientY - rect.top);
      if (!at) return;
      if (tool === "level") onDraw({ tool, points: [at] });
      else if (!pending) setPending(at);
      else {
        onDraw({ tool, points: [pending, at] });
        setPending(null);
        setCursor(null);
      }
    };
    box.addEventListener("pointerdown", onDown, true);
    box.addEventListener("click", onClick);
    return () => {
      if (alive.current === api) api.chart.unsubscribeCrosshairMove(onMove);
      box.removeEventListener("pointerdown", onDown, true);
      box.removeEventListener("click", onClick);
    };
  }, [api, series, tool, pending, locate, onDraw]);

  useEffect(() => {
    if (!tool) {
      setPending(null);
      setCursor(null);
    }
  }, [tool]);

  const i = hover ?? series.time.length - 1;
  const legend = useMemo(() => {
    const items: { label: string; value: string; color?: string; dashed?: boolean }[] = [];
    const v = (key: keyof typeof overlay, d = digits) => number(overlay[key][i], d, d);
    for (const key of LINES) {
      if (show.includes(key)) items.push({ label: key === "vwap" ? (data.vwap_kind === "session" ? "VWAP (Tag)" : "VWAP (20)") : INDICATORS.find(([k]) => k === key)![1], value: v(key), color: colorOf(key) ?? undefined, dashed: key === "vwap" });
    }
    if (show.includes("bb")) items.push({ label: "BB", value: `${v("bb_lower")} / ${v("bb_upper")}`, color: C.gray });
    if (show.includes("rsi")) items.push({ label: "RSI", value: v("rsi", 1), color: C.cyan });
    if (show.includes("macd")) {
      items.push({ label: "MACD", value: v("macd", Math.max(2, digits)), color: C.cyan }, { label: "Signal", value: v("macd_signal", Math.max(2, digits)), color: C.orange });
    }
    if (show.includes("atr")) items.push({ label: "ATR", value: v("atr"), color: C.cyan });
    return items;
  }, [show, overlay, i, digits, data.vwap_kind]);
  const bar = series.time[i];
  const change = i > 0 ? (series.close[i]! / series.close[i - 1]! - 1) * 100 : null;
  const fix = (value: number | undefined) => number(value, digits, digits);

  return (
    <div className={cn("flex flex-col", className)}>
      <div className="flex min-h-11 flex-col gap-1 px-3 pt-2 text-xs">
        {bar !== undefined && (
          <p className="num flex flex-wrap gap-x-3 text-muted-foreground">
            <span>{formatTime(bar, intraday)}</span>
            {series.has_ohlc ? (
              <>
                <span>O <b className="font-medium text-foreground">{fix(series.open[i])}</b></span>
                <span>H <b className="font-medium text-foreground">{fix(series.high[i])}</b></span>
                <span>T <b className="font-medium text-foreground">{fix(series.low[i])}</b></span>
                <span>S <b className="font-medium text-foreground">{fix(series.close[i])}</b></span>
              </>
            ) : (
              <span>Kurs <b className="font-medium text-foreground">{fix(series.close[i])}</b></span>
            )}
            {change !== null && <span className={change >= 0 ? "text-up" : "text-down"}>{percent(change, { signed: true })}</span>}
            {series.has_volume && <span>Vol. {compact(series.volume[i])}</span>}
          </p>
        )}
        <p className="num flex flex-wrap gap-x-3 text-muted-foreground">
          {legend.map((item) => (
            <span key={item.label} className="inline-flex items-center gap-1.5">
              <span className="w-3 border-t-2" style={{ borderColor: item.color, borderStyle: item.dashed ? "dashed" : "solid" }} aria-hidden />
              {item.label} <b className="font-medium text-foreground">{item.value}</b>
            </span>
          ))}
        </p>
      </div>
      <div ref={host} role="img" aria-label={`Kursverlauf ${series.symbol}, ${series.time.length} Kerzen`} className={cn("min-h-0 w-full flex-1", tool && "cursor-crosshair")} />
    </div>
  );
}
