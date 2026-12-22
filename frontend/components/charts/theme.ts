import { type ChartOptions, ColorType, CrosshairMode, type DeepPartial, LineStyle, TickMarkType, type Time } from "lightweight-charts";

export const C = {
  card: "#000000",
  raised: "#17181a",
  grid: "#1b1c1e",
  border: "#2c2d2f",
  line: "#3a3c3e",
  text: "#f6f6f4",
  muted: "#a2a4a6",
  up: "#cfe4ee",
  down: "#ffb072",
  // Reihenfarben: auf Schwarz geprüft, auch bei Farbfehlsichtigkeit unterscheidbar.
  cyan: "#01aac6",
  orange: "#dd7b36",
  blue: "#286cab",
  rose: "#e26c8c",
  olive: "#6c8e03",
  gray: "#6c6f73",
};

const fmt = (options: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("de-DE", options);
const utc = { timeZone: "UTC" } as const;
const intradayTick = {
  [TickMarkType.Year]: fmt({ year: "numeric" }),
  [TickMarkType.Month]: fmt({ month: "short" }),
  [TickMarkType.DayOfMonth]: fmt({ day: "numeric", month: "short" }),
  [TickMarkType.Time]: fmt({ hour: "2-digit", minute: "2-digit" }),
  [TickMarkType.TimeWithSeconds]: fmt({ hour: "2-digit", minute: "2-digit", second: "2-digit" }),
};
const dailyTick = {
  [TickMarkType.Year]: fmt({ year: "numeric", ...utc }),
  [TickMarkType.Month]: fmt({ month: "short", ...utc }),
  [TickMarkType.DayOfMonth]: fmt({ day: "numeric", month: "short", ...utc }),
  [TickMarkType.Time]: fmt({ day: "numeric", month: "short", ...utc }),
  [TickMarkType.TimeWithSeconds]: fmt({ day: "numeric", month: "short", ...utc }),
};
const intradayFull = fmt({ day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" });
const dailyFull = fmt({ day: "2-digit", month: "2-digit", year: "numeric", ...utc });

export const formatTime = (time: number, intraday: boolean) => (intraday ? intradayFull : dailyFull).format(time * 1000);

/** Gemeinsames Aussehen. Intraday-Zeiten in Ortszeit, Tages- und Wochenkerzen als Handelsdatum. */
export function chartOptions(intraday: boolean): DeepPartial<ChartOptions> {
  return {
    autoSize: true,
    layout: {
      background: { type: ColorType.Solid, color: "transparent" },
      textColor: C.muted,
      fontFamily: '"Instrument Sans Variable", "Helvetica Neue", sans-serif',
      fontSize: 12,
      attributionLogo: true,
      panes: { separatorColor: C.border, separatorHoverColor: C.line, enableResize: true },
    },
    grid: { vertLines: { visible: false }, horzLines: { color: C.grid } },
    crosshair: {
      mode: CrosshairMode.Normal,
      vertLine: { color: C.muted, width: 1, style: LineStyle.Dashed, labelBackgroundColor: C.line },
      horzLine: { color: C.muted, width: 1, style: LineStyle.Dashed, labelBackgroundColor: C.line },
    },
    rightPriceScale: { borderVisible: false, entireTextOnly: true },
    timeScale: {
      borderColor: C.border,
      timeVisible: intraday,
      secondsVisible: false,
      rightOffset: 6,
      tickMarkFormatter: (time: Time, type: TickMarkType) => (intraday ? intradayTick : dailyTick)[type].format((time as number) * 1000),
    },
    localization: { locale: "de-DE", timeFormatter: (time: Time) => formatTime(time as number, intraday) },
  };
}
