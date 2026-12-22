import type { IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, Logical, SeriesAttachedParameter, SeriesType, Time } from "lightweight-charts";

export interface Segment {
  t1: number;
  p1: number;
  t2: number;
  p2: number;
  color: string;
  dash?: number[];
  width?: number;
  /** Bis zum rechten Rand verlängern. */
  extend?: boolean;
  label?: string;
}

/** Position eines Zeitpunkts auf der Kerzenachse. Zwischen und außerhalb der Kerzen wird interpoliert. */
export function barIndex(times: number[], t: number): number {
  const n = times.length;
  if (n < 2) return 0;
  const first = times[0]!;
  const last = times[n - 1]!;
  if (t <= first) return (t - first) / (times[1]! - first);
  if (t >= last) return n - 1 + (t - last) / (last - times[n - 2]!);
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (times[mid]! <= t) lo = mid;
    else hi = mid;
  }
  return lo + (t - times[lo]!) / (times[hi]! - times[lo]!);
}

/** Zeichnet Trendlinien und Fibonacci-Stufen direkt auf die Preisachse, ohne die Zeitachse zu verändern. */
export class LinesPrimitive implements ISeriesPrimitive<Time> {
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private update: (() => void) | null = null;
  private segments: Segment[] = [];
  private times: number[] = [];
  private readonly views: IPrimitivePaneView[];

  constructor() {
    const renderer: IPrimitivePaneRenderer = { draw: (target) => target.useMediaCoordinateSpace(({ context, mediaSize }) => this.draw(context, mediaSize.width)) };
    this.views = [{ zOrder: () => "normal", renderer: () => renderer }];
  }

  attached({ chart, series, requestUpdate }: SeriesAttachedParameter<Time>) {
    this.chart = chart as IChartApi;
    this.series = series as ISeriesApi<SeriesType>;
    this.update = requestUpdate;
  }

  detached() {
    this.chart = this.series = this.update = null;
  }

  paneViews() {
    return this.views;
  }

  set(segments: Segment[], times: number[]) {
    this.segments = segments;
    this.times = times;
    this.update?.();
  }

  private draw(ctx: CanvasRenderingContext2D, width: number) {
    const { chart, series } = this;
    if (!chart || !series || this.times.length < 2) return;
    const scale = chart.timeScale();
    ctx.save();
    ctx.font = '11px "IBM Plex Sans Variable", sans-serif';
    for (const s of this.segments) {
      const x1 = scale.logicalToCoordinate(barIndex(this.times, s.t1) as Logical);
      let x2: number | null = scale.logicalToCoordinate(barIndex(this.times, s.t2) as Logical);
      const y1 = series.priceToCoordinate(s.p1);
      let y2: number | null = series.priceToCoordinate(s.p2);
      if (x1 === null || x2 === null || y1 === null || y2 === null) continue;
      if (s.extend && x2 < width && x2 !== x1) {
        y2 = y1 + ((y2 - y1) * (width - x1)) / (x2 - x1);
        x2 = width;
      }
      ctx.strokeStyle = ctx.fillStyle = s.color;
      ctx.lineWidth = s.width ?? 1.5;
      ctx.setLineDash(s.dash ?? []);
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
      if (s.label) ctx.fillText(s.label, Math.max(6, x1 + 6), y1 - 4);
    }
    ctx.restore();
  }
}
