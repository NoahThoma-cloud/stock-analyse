import { type ChartOptions, ColorType, CrosshairMode, type DeepPartial, LineStyle, TickMarkType, type Time } from "lightweight-charts";

export const C = {
  card: "#111720",
  raised: "#1a222d",
  grid: "#1a222d",
  border: "#202a36",
  line: "#2f3c4c",
  text: "#f4f7fa",
  muted: "#8995a5",
  up: "#00d69a",
  down: "#ff5364",
  blue: "#338ced",
  amber: "#d28e05",
  pink: "#e24d8b",
  violet: "#9887ef",
  teal: "#00a888",
  gray: "#66758a",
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
      fontFamily: '"IBM Plex Sans Variable", "Segoe UI", sans-serif',
      fontSize: 11,
      attributionLogo: true,
      panes: { separatorColor: C.border, separatorHoverColor: C.line, enableResize: true },
    },
    grid: { vertLines: { visible: false }, horzLines: { color: C.grid } },
    crosshair: {
      mode: CrosshairMode.Normal,
      vertLine: { color: C.muted, width: 1, style: LineStyle.Dashed, labelBackgroundColor: C.line },
      horzLine: { color: C.muted, width: 1, style: LineStyle.Dashed, labelBackgroundColor: C.line },
    },
    rightPriceScale: { borderVisible: false },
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
