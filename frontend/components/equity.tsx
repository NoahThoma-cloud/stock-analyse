"use client";

import { LineChart } from "lucide-react";
import type { PortfolioHistory } from "@/lib/api-types";
import { useMoney } from "@/lib/currency";
import { percent } from "@/lib/format";
import { TimeChart } from "./charts/time-chart";
import { C } from "./charts/theme";
import { Empty } from "./ui/misc";

/** Wertverlauf des Depots. Aufzeichnung beginnt mit der ersten Bewertung. */
export function EquityChart({ history, className }: { history: PortfolioHistory; className?: string }) {
  const money = useMoney();
  if (history.points.length < 2) {
    return (
      <Empty icon={LineChart} title="Der Verlauf entsteht gerade" className={className}>
        Atlas hält den Depotwert regelmäßig fest. Nach der nächsten Bewertung erscheint hier die Kurve.
      </Empty>
    );
  }
  const intraday = history.points.at(-1)!.time - history.points[0]!.time < 5 * 86400;
  return <TimeChart time={history.points.map((p) => p.time)} values={history.points.map((p) => p.equity)} label="Depotwert" format={(v) => money(v)} intraday={intraday} className={className} />;
}

export function DrawdownChart({ time, curve, label = "Rückgang vom Höchststand", className }: { time: number[]; curve: number[]; label?: string; className?: string }) {
  let peak = -Infinity;
  const values = curve.map((v) => {
    peak = Math.max(peak, v);
    return (v / peak - 1) * 100;
  });
  return <TimeChart time={time} values={values} label={label} format={(v) => percent(v, { digits: 1 })} color={C.down} invert className={className} />;
}
