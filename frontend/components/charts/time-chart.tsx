"use client";

import { AreaSeries, type AutoscaleInfo, createChart, type IChartApi, type ISeriesApi, LineSeries, type Time, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { C, chartOptions, formatTime } from "./theme";

interface Props {
  time: number[];
  values: number[];
  format: (value: number) => string;
  label: string;
  color?: string;
  area?: boolean;
  intraday?: boolean;
  /** Füllt vom Wert nach oben, z. B. für Drawdowns. */
  invert?: boolean;
  className?: string;
}

/** Einzelner Verlauf mit Fadenkreuz und Ablesewert. */
export function TimeChart({ time, values, format, label, color = C.up, area = true, intraday = false, invert = false, className }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const target = useRef<{ chart: IChartApi; line: ISeriesApi<"Area"> | ISeriesApi<"Line"> } | null>(null);
  const formatRef = useRef(format);
  formatRef.current = format;
  const [hover, setHover] = useState<{ t: number; v: number } | null>(null);

  useEffect(() => {
    if (!host.current) return;
    const base = chartOptions(intraday);
    const chart = createChart(host.current, { ...base, handleScroll: false, handleScale: false, timeScale: { ...base.timeScale, rightOffset: 0, minBarSpacing: 0.05, fixLeftEdge: true, fixRightEdge: true }, rightPriceScale: { borderVisible: false, entireTextOnly: true, scaleMargins: { top: 0.1, bottom: 0.1 } } });
    const common = { lineWidth: 2 as const, priceLineVisible: false, lastValueVisible: false, priceFormat: { type: "custom" as const, formatter: (v: number) => formatRef.current(v), minMove: 0.01 } };
    // Rückgänge immer ab der Nulllinie zeigen, sonst wirkt ein kleiner Rückgang wie ein großer.
    const fromZero = (original: () => AutoscaleInfo | null) => {
      const info = original();
      return info?.priceRange ? { ...info, priceRange: { ...info.priceRange, maxValue: 0 } } : info;
    };
    const line = area
      ? chart.addSeries(AreaSeries, { ...common, lineColor: color, topColor: invert ? `${color}05` : `${color}33`, bottomColor: invert ? `${color}33` : `${color}05`, invertFilledArea: invert, ...(invert && { autoscaleInfoProvider: fromZero }) })
      : chart.addSeries(LineSeries, { ...common, color });
    target.current = { chart, line: line as ISeriesApi<"Area"> };
    chart.subscribeCrosshairMove((event) => {
      const point = event.seriesData.get(line as ISeriesApi<"Area", Time>) as { value?: number } | undefined;
      setHover(point?.value !== undefined && event.time !== undefined ? { t: event.time as number, v: point.value } : null);
    });
    return () => {
      target.current = null;
      chart.remove();
    };
  }, [area, color, intraday, invert]);

  useEffect(() => {
    target.current?.line.setData(time.map((t, i) => ({ time: t as UTCTimestamp, value: values[i]! })));
    target.current?.chart.timeScale().fitContent();
  }, [time, values, area, color, intraday, invert]);

  const last = time.length - 1;
  const shown = hover ?? { t: time[last]!, v: values[last]! };
  return (
    <div className={cn("flex flex-col", className)}>
      <p className="num flex gap-3 text-xs text-muted-foreground" aria-hidden>
        <span>{formatTime(shown.t, intraday)}</span>
        <span>
          {label} <b className="font-medium text-foreground">{format(shown.v)}</b>
        </span>
      </p>
      <div ref={host} role="img" aria-label={`${label}: von ${format(values[0]!)} bis ${format(values[last]!)}`} className="min-h-0 flex-1" />
    </div>
  );
}
